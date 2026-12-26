#!/usr/bin/env bash
# Run CareerBunker locally: API (serving the web app) + worker + scheduler in one process.
#   ./scripts/run.sh            → http://localhost:8000
#   PORT=9000 ./scripts/run.sh
set -euo pipefail
cd "$(dirname "$0")/../backend"

PORT="${PORT:-8000}"
export SERVE_FRONTEND="${SERVE_FRONTEND:-true}"
export EMBEDDED_WORKER="${EMBEDDED_WORKER:-true}"

python3 -m app.cli migrate
exec python3 -m uvicorn app.main:app --host "${HOST:-0.0.0.0}" --port "$PORT"
