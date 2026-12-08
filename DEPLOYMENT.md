# Deploying Chef

Chef has **not** been deployed. This guide is what an operator needs to run it as a
multi-user service. Read the security checklist before exposing it to the internet.

## 1. Architecture

```
browser ──HTTPS──▶ reverse proxy (TLS) ──▶ FastAPI app (uvicorn) ──▶ PostgreSQL 16
                                             │  serves frontend/dist
                                             │  WebSocket /ws streams agent runs
                                             └─ /data/workspaces/<user_id>/<project_id>/files
```

* One container image (`Dockerfile`) builds the React app and runs FastAPI, which serves it.
  The browser only talks to its own origin, so the session cookie is first-party.
* PostgreSQL holds users, sessions, encrypted API keys, projects, runs, agent executions,
  usage and the audit log. Generated source files live on a volume.
* Agents call OpenAI with the key chosen by the server from the user's role:
  admins use the platform key `OPENAI_API`; everyone else uses their own saved key.

## 2. Required configuration

All configuration comes from environment variables (see `.env.example` for the full list).

| Variable | Notes |
|---|---|
| `CHEF_ENV=production` | Secure cookies, HSTS, API docs disabled, frontend served by FastAPI. If unset, production is assumed on hosting platforms or with a non-localhost `CHEF_PUBLIC_URL`; unknown values also mean production |
| `CHEF_PUBLIC_URL` | e.g. `https://chef.example.com`. Used for origin checks and email links |
| `DATABASE_URL` | `postgresql+psycopg://user:password@host:5432/chef` |
| `CHEF_ENCRYPTION_KEY` | `python -m chef_admin generate-encryption-key`. Store it in a secret manager, **separately from database backups** |
| `OPENAI_API`, `OPENAI_MODEL` | Platform key, used only for admin accounts. Optional if no admin needs to run Chef |
| `ADMIN_EMAIL`, `ADMIN_INITIAL_PASSWORD` | First boot only (see §4) |
| `FORWARDED_ALLOW_IPS` | Address of your reverse proxy, so real client IPs reach rate limiting and audit |

Optional: SMTP settings (email verification), `CHEF_MODEL_PRICING` (cost estimates),
capacity limits, and session and lockout tuning.

## 3. Build and start

```bash
# Generate secrets once
python -m chef_admin generate-encryption-key     # → CHEF_ENCRYPTION_KEY
openssl rand -base64 24                          # → POSTGRES_PASSWORD

# deploy/.env.prod (never commit it) holds POSTGRES_PASSWORD, CHEF_PUBLIC_URL,
# CHEF_ENCRYPTION_KEY, OPENAI_API, ADMIN_EMAIL, ADMIN_INITIAL_PASSWORD, …
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod up -d --build
```

The container entrypoint (`deploy/entrypoint.sh`):

1. Runs `alembic upgrade head`. Migrations are idempotent and safe to re-run.
2. Runs `python -m chef_admin create-admin` if `ADMIN_EMAIL` and `ADMIN_INITIAL_PASSWORD` are set.
3. Starts uvicorn on port 8000 with proxy headers enabled.

Put a TLS-terminating reverse proxy in front of port 8000. It must pass WebSocket upgrades for
`/ws` and allow long-lived connections (runs take one to a few minutes). Caddy example:

```
chef.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

### Without Docker

```bash
uv sync --frozen                    # or: pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
export CHEF_ENV=production …        # all variables from §2
alembic upgrade head
python -m chef_admin create-admin
uvicorn server:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
```

## 4. The first administrator

* There is no public admin sign-up, and the first registered user is **not** made an admin.
* `create-admin` reads `ADMIN_EMAIL` and `ADMIN_INITIAL_PASSWORD` (or prompts interactively). If that
  email already exists it changes nothing. It never prints credentials.
* The admin must change the initial password at first sign-in. Afterwards, **remove
  `ADMIN_INITIAL_PASSWORD` from the environment** and restart.
* More admins: promote an existing account from **Admin → User management**. This needs the
  user's email typed as confirmation, signs them out, and is audit-logged.
  Admins' runs use the platform key and are billed to you, so promote sparingly.

## 5. Scaling notes

* **Run concurrency.** A run occupies a worker thread for its whole duration.
  `CHEF_MAX_CONCURRENT_RUNS` (per process, default 8) and `CHEF_MAX_RUNS_PER_USER` (default 1) cap
  load. Project locks live in PostgreSQL, so they hold across processes.
* **Multiple processes or hosts.** Set `CHEF_SINGLE_INSTANCE=false` so startup recovery only clears
  runs older than 3 hours. Workspaces must be on shared storage. Rate limits (per IP and per
  user) and account lockout are stored in PostgreSQL, so they are shared by every process and
  survive restarts. An edge rate limit at the proxy is still recommended to absorb floods
  before they reach the database.
* **Code execution.** Chef never executes generated projects on the server. The only subprocess
  is `node --check` (a syntax check with no execution, 15 s timeout) on generated JavaScript.
  Keep it that way unless you add a real sandbox.

## 6. Backups

| What | How | Notes |
|---|---|---|
| PostgreSQL | `pg_dump -Fc chef > chef-$(date +%F).dump` (daily), WAL archiving or managed backups for point-in-time recovery | Contains encrypted API keys, which are useless without the encryption key |
| Workspaces volume | Snapshot or `tar` `/data/workspaces` alongside the DB dump | Projects reference these paths; restore both from the same point in time |
| `CHEF_ENCRYPTION_KEY` | Secret manager, separate from DB backups | Losing it means every user must re-enter their API key. Nothing else is lost |

Test a restore into a scratch environment periodically: `pg_restore -d chef_restore chef.dump`, then `alembic current`.

**Key rotation:** set `CHEF_ENCRYPTION_KEYS_OLD="1:<old key>"`, set a new `CHEF_ENCRYPTION_KEY` with
`CHEF_ENCRYPTION_KEY_VERSION=2`, restart, then run `python -m chef_admin rotate-credentials`.

## 7. Security checklist

Before going live:

- [ ] `CHEF_ENV=production`, served only over HTTPS; `CHEF_PUBLIC_URL` uses `https://`
- [ ] `CHEF_ENCRYPTION_KEY` generated randomly, stored in a secret manager, not in the repo or image
- [ ] Strong unique `POSTGRES_PASSWORD`; database not reachable from the internet
- [ ] `ADMIN_INITIAL_PASSWORD` removed after the first admin changed it
- [ ] `FORWARDED_ALLOW_IPS` set to the proxy address only (otherwise clients could spoof their IP)
- [ ] Proxy-level rate limit on `/api/auth/*` and request size limit (Chef caps audio at 20 MB)
- [ ] OpenAI usage limits and alerts set on the platform key's OpenAI project
- [ ] `CHEF_MODEL_PRICING` set from OpenAI's current price list if you want cost estimates
- [ ] SMTP configured and `CHEF_REQUIRE_EMAIL_VERIFICATION=true` if you need verified emails
- [ ] Backups scheduled and a restore tested (§6)
- [ ] Log retention configured. Logs contain no passwords, keys, tokens or prompts, but do contain emails and IPs
- [ ] Decide whether public registration is open (Admin → Admin settings)

Built-in protections, for reference:

* **Passwords:** Argon2id; a strength policy enforced on the server; per-account lockout (5
  failures → 15 min) plus per-IP rate limits; no account enumeration on sign-in.
* **Sessions:** random 256-bit tokens, stored only as SHA-256 digests; HttpOnly, SameSite=Lax and
  (in production) Secure cookies; idle and absolute expiry. Password changes and role or status
  changes revoke sessions.
* **CSRF:** a per-session token required in `X-CSRF-Token` on every state-changing request, plus Origin checks.
* **Authorization:** role read from the database on every request; every project query is scoped
  to the owner (foreign projects return 404). Composite foreign keys make cross-user rows impossible at the schema level.
* **API keys:** AES-256-GCM with the user id as associated data; only the last four
  characters are shown; never returned, logged or audited. The platform key never leaves the server.
* **Responses:** security headers (nosniff, frame-deny, HSTS in production), `no-store` on API
  responses, generic error messages with internals redacted.

## Never upload `.env`

The Vercel CLI (and similar "deploy this folder" tools) upload files git ignores. `.vercelignore` excludes `.env` and other secrets; keep it, and prefer deploying from the Git repository. Set secrets only as server-side environment variables, never with a `VITE_` prefix (those are compiled into public JavaScript).
