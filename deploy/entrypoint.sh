#!/bin/sh
# Container entrypoint: apply migrations, optionally provision the first admin, start the server.
set -eu

python -m alembic upgrade head

# One-time admin provisioning. Never overwrites an existing account; prints no credentials.
if [ -n "${ADMIN_EMAIL:-}" ] && [ -n "${ADMIN_INITIAL_PASSWORD:-}" ]; then
  python -m chef_admin create-admin
fi

# Behind a reverse proxy, set FORWARDED_ALLOW_IPS to the proxy's address so client IPs
# (used for rate limiting and audit) are taken from X-Forwarded-For.
exec python -m uvicorn server:app --host 0.0.0.0 --port 8000 \
  --proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
  --workers "${WEB_CONCURRENCY:-1}"
