#!/bin/bash
# macOS launcher for the Nijhuis DMI Dataspace PoC v2.
# Double-click in Finder, or run ./START.command from Terminal.
cd "$(dirname "$0")"
echo "===================================================="
echo "  Nijhuis DMI Dataspace PoC v2 (macOS)"
echo "  Dashboard: http://localhost:8000"
echo "  API docs:  http://localhost:8000/docs"
echo "===================================================="
echo
echo "Building and starting connector (Docker)..."
# Docker Desktop on macOS ships Compose v2 ('docker compose'); fall back to v1.
if docker compose version >/dev/null 2>&1; then
  docker compose up --build
else
  docker-compose up --build
fi
