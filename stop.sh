#!/usr/bin/env bash
# Stops the agent and every container. All data (database, Kafka, models) is kept.
cd "$(dirname "$0")"
pkill -f "agent/agent.py" 2>/dev/null || true
docker compose stop
echo "Stopped. Start again with: bash run.sh"
