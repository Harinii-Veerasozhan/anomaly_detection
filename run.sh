#!/usr/bin/env bash
# =====================================================================
#  ONE COMMAND to run the whole project:      bash run.sh
#
#  Starts Kafka, PostgreSQL, the backend API, the detector, the SMS
#  notifier, the dashboard, Kafka UI and Adminer, creates the bootstrap
#  account and starts the monitoring agent for this machine.
#  Stop everything with:                       bash stop.sh
# =====================================================================
set -uo pipefail
cd "$(dirname "$0")"
LOG=logs/run.log
say() { printf '\n\033[1;34m==>\033[0m %s\n' "$*"; }

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker is required. Install it on Linux, then log out and back in:"
  echo "  curl -fsSL https://get.docker.com | sh"
  echo "  sudo usermod -aG docker \$USER"
  echo "  Log out and back in, then run bash run.sh again."
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  echo "Docker Compose v2 is required. Install or enable the Docker Compose plugin, then run bash run.sh again."
  exit 1
fi

if [[ -n "${CODESPACE_NAME:-}" ]]; then
  HOST_ID=codespace
else
  HOST_ID=$(hostname 2>/dev/null | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9-]/-/g; s/^-*//; s/-*$//' | cut -c1-40)
  if [[ -z "$HOST_ID" ]]; then
    HOST_ID=this-machine
  fi
fi

mkdir -p logs

# ---------- 1. settings (.env) ----------
if [ ! -f .env ]; then
  cp .env.example .env
  DB_PW=$(python3 -c "import secrets; print(secrets.token_urlsafe(18))")
  JWT=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  sed -i "s/change_me_db_password/${DB_PW}/g; s/change_me_to_a_long_random_string/${JWT}/" .env
  say "Created .env with a random database password and secret"
fi
if ! grep -q '^ADMIN_EMAIL=' .env; then
  printf '\n# Bootstrap dashboard account, created automatically by run.sh\nADMIN_EMAIL=admin@demo.com\n' >> .env
fi
if ! grep -q '^ADMIN_PASSWORD=' .env; then printf 'ADMIN_PASSWORD=admin\n' >> .env; fi
if ! grep -q '^ADMIN_NAME=' .env; then printf 'ADMIN_NAME=Administrator\n' >> .env; fi
if ! grep -q '^ADMIN_PHONE=' .env; then printf 'ADMIN_PHONE=\n' >> .env; fi
# Keep the automatically detected host available to the backend.
if grep -q '^PRIMARY_HOST=' .env; then
  sed -i "s/^PRIMARY_HOST=.*/PRIMARY_HOST=$HOST_ID/" .env
else
  printf 'PRIMARY_HOST=%s\n' "$HOST_ID" >> .env
fi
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

# ---------- 4. bootstrap account + this machine ----------
ADMIN_MSG=$(docker compose exec -T backend python -m api.bootstrap admin | tail -1 | tr -d '\r')
KEY=$(docker compose exec -T backend python -m api.bootstrap host "$HOST_ID" | tail -1 | tr -d '\r\n')

# ---------- 5. monitoring agent for this machine (runs in the background) ----------
python3 -c "import psutil, requests" 2>/dev/null || python3 -m pip install -q --user psutil requests
for pid in $(pgrep -f '[a]gent/agent.py' 2>/dev/null || true); do
  kill "$pid" 2>/dev/null || true
done
AGENT_AS_ROOT=0
if [[ "$(uname -s)" == "Linux" && -z "${CODESPACE_NAME:-}" &&
      -e /var/log/auth.log && ! -r /var/log/auth.log ]]; then
  if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
    AGENT_AS_ROOT=1
  else
    echo "[run] /var/log/auth.log is unreadable; grant access or configure passwordless sudo to monitor auth logs."
  fi
fi
if [[ "$AGENT_AS_ROOT" == 1 ]]; then
  nohup sudo -n python3 agent/agent.py --server http://localhost:3000 --api-key "$KEY" \
        --watch-log logs/backend.log > logs/agent.log 2>&1 &
else
  nohup python3 agent/agent.py --server http://localhost:3000 --api-key "$KEY" \
        --watch-log logs/backend.log > logs/agent.log 2>&1 &
fi
sleep 3

# ---------- 6. make the dashboard reachable from other devices (Codespaces) ----------
if [ -n "${CODESPACE_NAME:-}" ]; then
  for attempt in 1 2 3; do
    gh codespace ports visibility 8000:public 3000:public -c "$CODESPACE_NAME" >/dev/null 2>&1 && break
    sleep 2
  done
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
  Backend URL for Netlify (VITE_API_URL): $(url 8000)
  Host ............. ${HOST_ID}
$(if [[ "$ADMIN_MSG" == *"already exists"* ]]; then
    echo "      login: the account you already created"
  else
    echo "      login: ${ADMIN_EMAIL}   password: ${ADMIN_PASSWORD}   (change it in My Profile)"
  fi)

  Database (Adminer) $(url 8081)/?pgsql=postgres&username=${POSTGRES_USER}&db=${POSTGRES_DB}&ns=app
      password: ${POSTGRES_PASSWORD}

  Check from a phone: $(url 8000)/api/health must show {"status":"ok"}

  Kafka UI ......... $(url 8080)
  API docs ......... $(url 8000)/api/docs

  Agent for this machine is running in the background.
      live output: tail -f logs/agent.log
  Stop everything:   bash stop.sh
=====================================================================
INFO
