#!/bin/sh
set -e

echo "Waiting for MySQL at ${MYSQL_HOST:-mysql}:${MYSQL_PORT:-3306}..."
python - <<'PY'
import os, socket, time

host = os.getenv("MYSQL_HOST", "mysql")
port = int(os.getenv("MYSQL_PORT", "3306"))

for attempt in range(60):
    try:
        with socket.create_connection((host, port), timeout=2):
            print("MySQL TCP connection succeeded.")
            break
    except OSError:
        time.sleep(2)
else:
    raise SystemExit("Timed out waiting for MySQL")
PY

echo "Running Alembic database migrations..."
alembic upgrade head

echo "Starting InterviewFlow FastAPI server..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
