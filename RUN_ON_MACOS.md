# Running the PoC on macOS

The PoC is written in Python (FastAPI + rdflib) and packaged with Docker, both of
which are cross-platform. The only Windows-specific file is `START.bat`; macOS
equivalents are provided. Nothing in the code depends on Windows.

## Option 1 - Docker (recommended, matches the Windows setup)
1. Install Docker Desktop for Mac (Apple-silicon or Intel build to match your machine).
2. In Terminal: `chmod +x START.command` (first time only), then double-click
   `START.command` in Finder, or run `./START.command`.
   - This runs `docker compose up --build` (Compose v2, bundled with Docker Desktop).
3. Open http://localhost:8000 (dashboard) and http://localhost:8000/docs (API).

## Option 2 - Local Python, no Docker
1. Install Python 3.12: `brew install python@3.12`.
2. Double-click `START_local.command` (or run `./START_local.command`). It creates a
   virtual environment, installs `requirements.txt`, and starts uvicorn on port 8000.
   Manual equivalent:
   ```
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn connector_v2:app --port 8000
   ```

## Notes
- `ifcopenshell` ships macOS wheels (Intel and Apple-silicon) for Python 3.12, so
  `pip install -r requirements.txt` works without compilation.
- Gatekeeper may warn the first time you double-click a `.command` file. Allow it via
  System Settings > Privacy & Security, or run it from Terminal instead.
- Everything else (SPARQL views, named-graph partition, role simulator, policy-leak
  test, the live DMI/PDOK endpoints) behaves identically to Windows.
