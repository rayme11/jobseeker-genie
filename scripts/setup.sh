#!/usr/bin/env bash
# scripts/setup.sh — One-time local development setup
# Usage: bash scripts/setup.sh

set -euo pipefail

echo "=== JobSeeker Genie — Local Setup ==="

# 1. Python version check
REQUIRED_PYTHON="3.10"
PYTHON=$(command -v python3 || command -v python)

if ! "$PYTHON" -c "import sys; assert sys.version_info >= (3,10)" 2>/dev/null; then
  echo "ERROR: Python $REQUIRED_PYTHON or newer is required."
  exit 1
fi
echo "✓ Python: $("$PYTHON" --version)"

# 2. Virtual environment
if [ ! -d ".venv" ]; then
  echo "Creating virtual environment…"
  "$PYTHON" -m venv .venv
fi
source .venv/bin/activate
echo "✓ Virtual environment: .venv"

# 3. Install dependencies
echo "Installing Python dependencies…"
pip install --upgrade pip -q
pip install -r requirements.txt -q
echo "✓ Dependencies installed."

# 4. Playwright browsers
echo "Installing Playwright browsers (Chromium)…"
playwright install chromium
echo "✓ Playwright ready."

# 5. .env file
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "✓ .env created from .env.example — fill in your credentials."
else
  echo "✓ .env already exists."
fi

# 6. Directory structure
mkdir -p uploads logs
echo "✓ uploads/ and logs/ directories ready."

echo ""
echo "=== Setup complete! ==="
echo "Next steps:"
echo "  1. Edit .env and add your credentials."
echo "  2. Run: bash scripts/run_local.sh"
