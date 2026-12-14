#!/usr/bin/env bash
# Starts the whole system and prints where to open everything.
# Usage: bash scripts/start.sh
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  cp .env.example .env
  DB_PW=$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")
  JWT=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  sed -i "s/change_me_db_password/${DB_PW}/g; s/change_me_to_a_long_random_string/${JWT}/" .env
  echo "Created .env with a random database password and JWT secret."
fi

[ -d backend/wheels ] && [ -d detector/wheels ] && [ -d notifier/wheels ] || bash scripts/download_wheels.sh
docker compose up -d --build

echo -n "Waiting for the backend"
for _ in $(seq 1 90); do
  if curl -fsS http://localhost:8000/api/health >/dev/null 2>&1; then echo " ready."; break; fi
  echo -n "."; sleep 2
done

if [ -n "${CODESPACE_NAME:-}" ]; then
  base="https://${CODESPACE_NAME}-PORT.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
  url() { echo "${base/PORT/$1}"; }
else
  url() { echo "http://localhost:$1"; }
fi

cat <<INFO

  Dashboard (frontend) : $(url 3000)
  Backend API docs     : $(url 8000)/api/docs
  Kafka UI             : $(url 8080)
  Adminer (database)   : $(url 8081)   System: PostgreSQL, Server: postgres, user/password/db from .env

  First time only:
    docker compose exec backend python -m api.create_admin
  Then log in, open Hosts -> Add host, and start the agent with the key:
    python agent/agent.py --server http://localhost:3000 --api-key <KEY> --watch-log logs/backend.log
INFO
