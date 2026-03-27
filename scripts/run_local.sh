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
echo "Open http://localhost:8501 in your browser."
echo "Press Ctrl+C to stop."
echo ""

streamlit run app/main.py \
  --server.port=8501 \
  --server.address=localhost \
  --server.headless=false \
  --logger.level=info
