# Chef

**Chef** is a multi-agent AI software engineer. Describe the software you want, by typing or by
voice, and four collaborating agents plan it, design its integration contract, write every file,
check the result, and repair what fails. Afterwards you can keep refining the same project with
follow-up requests.

Chef is a multi-user service: people register, connect their own OpenAI API key, and get a
private workspace. Administrators run on the platform key and get a live analytics and
user-management dashboard.

Built with **LangGraph**, **OpenAI**, **FastAPI**, **PostgreSQL**, **React 19** and **React Three Fiber**.

---

## How it works

```mermaid
graph LR
  START([request]) --> planner
  planner --> architect
  architect --> coder
  coder -. next task .-> coder
  coder -. queue empty .-> validator
  validator -. blocking issues, rounds left .-> coder
  validator -. passed / out of rounds .-> finalize
  finalize --> END([project + run record])
```

| Agent | Responsibility | Output (strict JSON schema) |
|---|---|---|
| **Planner** | Turns the request into the smallest complete project. For follow-ups it plans only the delta. | `Plan`: files, features, `changed_files`, run instructions, assumptions |
| **Architect** | Writes the **integration contract** (exports, signatures, routes, DOM ids) and orders one task per file with explicit dependencies | `TaskPlan` |
| **Coder** | Writes one complete file per graph step, given the plan, the contract, the interfaces of the files already written, and the full source of its dependencies | `CodeArtifact`: content + public-interface summary |
| **Validator** | Runs deterministic static checks first (syntax via `ast`, JSON and `node --check`, missing files, broken HTML, JS, CSS and Python references). If those pass, it does an LLM code review against the contract and the request. Blocking issues become **repair tasks** that go back to the Coder | `ReviewReport` |

Every structured output is checked semantically (safe paths, no duplicates, every changed file
has a task, dependencies exist). If a check fails, the agent is re-prompted with the specific
problems.

### Real-time events

Nodes publish events through LangGraph's custom stream (`get_stream_writer`). The runner consumes
`graph.stream(stream_mode=["custom", "updates"])` and the server forwards those events over a
WebSocket: `agent_started`, `plan_ready`, `tasks_ready`, `task_started` / `task_completed`,
`validation_report`, `repair_scheduled`, `handoff`, `llm_call` (with real token usage),
`llm_retry`, `run_completed` and `error`. The agent network, the timeline, the task board and the
progress bar are all driven by these events, never by timers.

### Accounts, keys and projects

* **Roles.** `user` (default for everyone who signs up) and `admin` (provisioned with the CLI or
  promoted by another admin). The role is read from the database on every request.
* **Which OpenAI key runs.** `app/credentials.py::resolve_credential` is the only place that decides.
  Admins use the platform key `OPENAI_API`. Users use their own key, saved under **Settings → API key**,
  checked with OpenAI and stored with AES-256-GCM. No request parameter can change the choice.
* **Projects.** Metadata, conversation history, runs, agent executions and token usage live in
  PostgreSQL. Files live in `workspaces/<user_id>/<project_id>/files/`. Every lookup is scoped to the
  signed-in owner, and composite foreign keys stop rows from mixing across users.
* **Follow-ups.** Reopening a project and sending a request runs the same pipeline in *modify*
  mode, with the plan, contract, file interfaces and earlier requests loaded.

---

## Setup (Windows, PowerShell)

Prerequisites: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 20+, Docker Desktop (for PostgreSQL).

```powershell
cd C:\path\to\Chef

# 1. Backend dependencies
uv sync

# 2. PostgreSQL 16 in Docker (creates databases "chef" and "chef_test")
docker compose up -d db

# 3. Configuration: copy .env.example to .env if you don't have one, then set at least
#    CHEF_ENCRYPTION_KEY=<output of: .\.venv\Scripts\python.exe -m chef_admin generate-encryption-key>
#    OPENAI_API=sk-...            (platform key, used only by admin accounts)
#    DATABASE_URL is optional locally; the default matches docker-compose.yml

# 4. Database schema
.\.venv\Scripts\alembic.exe upgrade head

# 5. First administrator (never overwrites an existing account; you'll set a new password at first sign-in)
.\.venv\Scripts\python.exe -m chef_admin create-admin

# 6. Frontend dependencies
cd frontend
npm install
```

### Run

Terminal 1, backend:

```powershell
cd C:\path\to\Chef
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Terminal 2, frontend:

```powershell
cd C:\path\to\Chef\frontend
npm run dev
```

Open <http://localhost:5173>. Vite proxies `/api` and `/ws` to the backend at `VITE_API_URL`
(default `http://127.0.0.1:8000`), so the browser stays on one origin and the session cookie is
first-party. Voice input needs microphone permission, which browsers allow on `localhost`.

### CLI

Runs as a registered account. Its role decides the key, and its projects show up in the web app.

```powershell
.\.venv\Scripts\python.exe main.py --email you@example.com "Build a todo app in HTML, CSS and JS"
.\.venv\Scripts\python.exe main.py --email you@example.com --project <id> "Add dark mode"
```

---

## Pages

| Area | Pages |
|---|---|
| Public | Landing `/`, sign in `/login`, register `/register`, email verification `/verify-email` |
| Signed in | Workspace `/app`, my projects `/projects`, profile `/profile`, API key `/settings/api-key`, account and security `/account` |
| Admin | Overview `/admin`, user analytics `/admin/registrations`, user management `/admin/users`, platform usage `/admin/usage`, agent executions `/admin/agents`, activity `/admin/activity`, admin settings `/admin/settings` |

Dashboard figures are SQL aggregates over real rows, bucketed in UTC. Cost is only estimated when
`CHEF_MODEL_PRICING` is configured; otherwise the dashboard says so.

## Configuration

All settings come from environment variables or `.env`. `.env.example` documents every one. The main ones:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | local Docker Postgres | PostgreSQL connection |
| `CHEF_ENCRYPTION_KEY` | (none) | 32-byte base64 key for users' API keys. Required for users to save keys |
| `OPENAI_API` / `OPENAI_MODEL` | (none) / `gpt-4.1` | Platform key (admins only) and the model all agents use |
| `CHEF_ENV` / `CHEF_PUBLIC_URL` | `development` / `http://localhost:5173` | Cookie security, allowed origins, email links |
| `CHEF_MAX_CONCURRENT_RUNS` / `CHEF_MAX_RUNS_PER_USER` | `8` / `1` | Capacity limits |
| `SMTP_*`, `CHEF_REQUIRE_EMAIL_VERIFICATION` | off | Email verification, only when SMTP is configured |
| `CHEF_MODEL_PRICING` | off | USD per 1M tokens for cost estimates |
| `CHEF_MAX_REPAIR_ROUNDS` / `CHEF_MAX_FILES` | `2` / `25` | Agent limits |

## Tests

```powershell
docker compose up -d db                               # tests use the chef_test database
.\.venv\Scripts\python.exe -m pytest -q               # no OpenAI calls: scripted fake LLM
.\.venv\Scripts\python.exe scripts\verify_openai.py   # live: real OpenAI, all agents + voice round trip
cd frontend; npm run build                            # type-check + production build
```

The suite rebuilds the test schema from the migrations, then covers authentication, sessions,
CSRF, lockout, authorization and escalation attempts, API-key encryption and leakage,
multi-user isolation and concurrency, admin analytics accuracy, and the original agent workflow.

## Security

See [DEPLOYMENT.md](DEPLOYMENT.md#7-security-checklist) for the full list. In short:

* Argon2id passwords. Server-side sessions in HttpOnly cookies, with no tokens in browser storage. CSRF header plus Origin checks. Lockout and rate limits.
* The platform key never leaves the server. Users' keys are encrypted and never returned.
* Generated code is **never executed**. Validation only parses it (`node --check` reads stdin, with no shell and a timeout).
* Every file path is confined to its project folder. "Open folder" is limited to admins in local development.
* Clients receive sanitised error codes and messages. The audit log never stores passwords, keys, tokens or prompts.

## Deployment

Not deployed. `Dockerfile`, `deploy/docker-compose.prod.yml` and [DEPLOYMENT.md](DEPLOYMENT.md)
cover production configuration, migrations, the first admin, scaling, backups and the security checklist.

## Project layout

```
agent/        LangGraph workflow: config, llm (per-run credentials), prompts, states, graph, checks, workspace, runner, voice
app/          SaaS layer: config, db, models, security, auth, account, credentials, runs, admin, audit, usage, ratelimit, emailer
migrations/   Alembic migrations (schema is reproducible from these)
server.py     FastAPI app: routers, WebSocket run stream, projects, voice, SPA serving
chef_admin.py Admin CLI: create-admin, generate-encryption-key, rotate-credentials
main.py       CLI runner
tests/        pytest suite (PostgreSQL, no OpenAI calls)
scripts/      verify_openai.py (live check)
frontend/     React + Vite + Tailwind 4 + React Three Fiber + React Router
deploy/       entrypoint, production compose file, dev DB init
```
