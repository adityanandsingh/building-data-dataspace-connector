#!/bin/bash
# macOS launcher without Docker. Requires Python 3.12 (brew install python@3.12).
cd "$(dirname "$0")"
echo "Nijhuis DMI Dataspace PoC v2 - local (no Docker)"
if [ ! -d .venv ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt
echo "Starting connector on http://localhost:8000 ..."
uvicorn connector_v2:app --port 8000
