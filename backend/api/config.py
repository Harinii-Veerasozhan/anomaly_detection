"""Settings read from environment variables (.env via docker compose)."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://anomaly:anomaly@localhost:5432/anomaly")
KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP", "localhost:9092")
TOPIC_METRICS = os.environ.get("TOPIC_METRICS", "system-logs")
TOPIC_AUTH = os.environ.get("TOPIC_AUTH", "auth-logs")
JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret-change-me")
JWT_EXPIRE_MINUTES = int(os.environ.get("JWT_EXPIRE_MINUTES", "120"))
OFFLINE_AFTER_SECONDS = int(os.environ.get("OFFLINE_AFTER_SECONDS", "30"))
LOG_DIR = os.environ.get("LOG_DIR", "/app/logs")

if JWT_SECRET.startswith("change_me") or JWT_SECRET == "dev-secret-change-me":
    print("[backend] WARNING: JWT_SECRET is still the default. Set a long random value in .env.")
