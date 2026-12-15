#!/usr/bin/env bash
# =====================================================================
#  ONE COMMAND to run the whole project:      bash run.sh
#
#  Starts Kafka, PostgreSQL, the backend API, the detector, the SMS
#  notifier, the dashboard, Kafka UI and Adminer, creates the admin
#  account and starts the monitoring agent for this machine.
#  Stop everything with:                       bash stop.sh
# =====================================================================
set -uo pipefail
cd "$(dirname "$0")"
LOG=logs/run.log
mkdir -p logs
say() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }

# ---------- 1. settings (.env) ----------
if [ ! -f .env ]; then
  cp .env.example .env
  DB_PW=$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")
  JWT=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  sed -i "s/change_me_db_password/${DB_PW}/g; s/change_me_to_a_long_random_string/${JWT}/" .env
  say "Created .env with a random database password and secret"
fi
grep -q '^ADMIN_EMAIL=' .env || printf '\n# Dashboard admin, created automatically by run.sh\nADMIN_EMAIL=admin@demo.com\nADMIN_PASSWORD=admin12345\nADMIN_NAME=Administrator\nADMIN_PHONE=\n' >> .env
set -a; . ./.env; set +a

# ---------- 2. Python packages for the Docker images ----------
if [ ! -d backend/wheels ] || [ ! -d detector/wheels ] || [ ! -d notifier/wheels ]; then
  say "Downloading Python packages (first run only, about 2 minutes)"
  bash scripts/download_wheels.sh || { echo "Package download failed. Run bash run.sh again."; exit 1; }
fi

# ---------- 3. start every container ----------
start_stack() { docker compose up -d --build >>"$LOG" 2>&1; }
say "Starting Kafka, PostgreSQL, backend, detector, notifier, dashboard, Kafka UI, Adminer"
if ! start_stack; then
  say "Docker hit a problem; cleaning up and retrying (your data is kept)"
  tail -5 "$LOG"
  docker compose down --remove-orphans >>"$LOG" 2>&1
  docker builder prune -af >>"$LOG" 2>&1
  if ! start_stack; then
    echo "Docker could not start the services. Last lines of logs/run.log:"; tail -20 "$LOG"
    echo "Try: stop and restart the Codespace, then bash run.sh"
    exit 1
  fi
fi

say "Waiting for the backend to be ready"
for _ in $(seq 1 90); do
  curl -fsS http://localhost:8000/api/health >/dev/null 2>&1 && break
  printf '.'; sleep 2
done
echo
curl -fsS http://localhost:8000/api/health >/dev/null 2>&1 || { echo "Backend did not start: docker compose logs backend --tail 40"; exit 1; }

# ---------- 4. admin account + this machine ----------
ADMIN_MSG=$(docker compose exec -T backend python -m api.bootstrap admin | tail -1 | tr -d '\r')
KEY=$(docker compose exec -T backend python -m api.bootstrap host codespace | tail -1 | tr -d '\r\n')

# ---------- 5. monitoring agent for this machine (runs in the background) ----------
python3 -c "import psutil, requests" 2>/dev/null || python3 -m pip install -q --user psutil requests
pkill -f "agent/agent.py" 2>/dev/null || true
nohup python3 agent/agent.py --server http://localhost:3000 --api-key "$KEY" \
      --watch-log logs/backend.log > logs/agent.log 2>&1 &
sleep 3

# ---------- 6. make the dashboard reachable from other devices (Codespaces) ----------
if [ -n "${CODESPACE_NAME:-}" ]; then
  gh codespace ports visibility 3000:public -c "$CODESPACE_NAME" >/dev/null 2>&1 || true
  base="https://${CODESPACE_NAME}-PORT.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
  url() { echo "${base/PORT/$1}"; }
else
  url() { echo "http://localhost:$1"; }
fi

cat <<INFO

=====================================================================
  EVERYTHING IS RUNNING
=====================================================================
  Dashboard ........ $(url 3000)
$(if [[ "$ADMIN_MSG" == *"already exists"* ]]; then
    echo "      login: the admin account you already created"
  else
    echo "      login: ${ADMIN_EMAIL}   password: ${ADMIN_PASSWORD}   (change it in My Profile)"
  fi)

  Database (Adminer) $(url 8081)/?pgsql=postgres&username=${POSTGRES_USER}&db=${POSTGRES_DB}&ns=public
      password: ${POSTGRES_PASSWORD}

  Kafka UI ......... $(url 8080)
  API docs ......... $(url 8000)/api/docs

  Agent for this machine is running in the background.
      live output: tail -f logs/agent.log
  Stop everything:   bash stop.sh
=====================================================================
INFO
