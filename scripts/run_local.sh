#!/usr/bin/env bash
# scripts/run_local.sh — Start the app locally for development
# Usage: bash scripts/run_local.sh

set -euo pipefail

# Activate virtual environment if it exists
if [ -d ".venv" ]; then
  source .venv/bin/activate
fi

# Verify .env exists
if [ ! -f ".env" ]; then
  echo "ERROR: .env file not found. Run: bash scripts/setup.sh"
  exit 1
fi

echo "=== Starting JobSeeker Genie (local) ==="

# Free port 8501 if something is already using it
PORT=8501
EXISTING_PID=$(lsof -ti tcp:${PORT} 2>/dev/null || true)
if [ -n "$EXISTING_PID" ]; then
  echo "⚠️  Port ${PORT} is in use (PID ${EXISTING_PID}) — stopping it first…"
  kill -TERM $EXISTING_PID 2>/dev/null || true
  sleep 1
  # Force-kill if it didn't exit cleanly
  kill -KILL $EXISTING_PID 2>/dev/null || true
  echo "✓  Port ${PORT} is now free."
fi

echo "Open http://localhost:${PORT} in your browser."
echo "Press Ctrl+C to stop."
echo ""

# Ensure the project root is on PYTHONPATH so 'import app' works
export PYTHONPATH="${PYTHONPATH:-}:$(pwd)"

streamlit run app/main.py \
  --server.port=8501 \
  --server.address=localhost \
  --server.headless=false \
  --logger.level=info
