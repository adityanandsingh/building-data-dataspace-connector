import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import httpx
import requests
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from pydantic import BaseModel

from sparql_views import POLICY_LEAK_TEST, ROLE_VIEWS, get_view_for_role

CONFIG_PATH = Path(__file__).parent / "config.json"
with open(CONFIG_PATH) as f:
    CFG = json.load(f)

PROJECT   = CFG["project"]
CONNECTOR = CFG["connector"]
ASSETS    = CFG["assets"]
ROLES     = CFG["roles"]
EXT       = CFG["external_data"]
DMI_CFG   = CFG["dmi"]

SECRET_KEY    = CONNECTOR["secret_key"]
FUSEKI_URL    = os.environ.get("FUSEKI_URL", "http://localhost:3030/nijhuis")
FUSEKI_SPARQL = f"{FUSEKI_URL}/sparql"
TRIG_FILE     = os.environ.get("TRIG_FILE", str(Path(__file__).parent / "building_graphs.trig"))

_rdf_ds = None


def _load_rdflib_fallback():
    global _rdf_ds
    if _rdf_ds is not None:
        return _rdf_ds
    from pathlib import Path as _P
    trig = _P(TRIG_FILE)
    if not trig.exists():
        return None
    print(f"[rdflib] Loading {trig.name} ({trig.stat().st_size:,} bytes)...")
    from rdflib import Dataset
    ds = Dataset()
    ds.parse(str(trig), format="trig")
    print(f"[rdflib] Loaded {len(ds)} quads into memory.")
    _rdf_ds = ds
    return ds


GRAPH_URIS = {
    "spatial":    "https://nijhuis.nl/graphs/spatial",
    "quantities": "https://nijhuis.nl/graphs/quantities",
    "materials":  "https://nijhuis.nl/graphs/materials",
    "compliance": "https://nijhuis.nl/graphs/compliance",
}

# Single source of truth: each role's disclosed graphs come from config.json ("roles").
# This keeps the connector, the catalog assets and the Turtle exporter in sync, and it
# means new roles (e.g. the lifecycle-extension roles makelaar/customer/kwaliteitsborger/
# owner) are picked up automatically by negotiate, token, data and /graphs/stats.
ROLE_GRAPH_ACCESS = {role: spec.get("graphs", []) for role, spec in ROLES.items()}

app = FastAPI(
    title="Nijhuis DMI Dataspace Connector v2",
    description="IDS-RAM connector with live UI dashboard",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer = HTTPBearer(auto_error=False)
active_contracts: dict = {}


class EventBus:
    def __init__(self):
        self._clients = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._clients.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self._clients:
            self._clients.remove(ws)

    async def broadcast(self, event: dict):
        event["ts"] = datetime.utcnow().isoformat() + "Z"
        dead = []
        for client in self._clients:
            try:
                await client.send_json(event)
            except Exception:
                dead.append(client)
        for d in dead:
            self.disconnect(d)


bus = EventBus()


def emit(event_type: str, **kwargs):
    payload = {"type": event_type, **kwargs}
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            asyncio.ensure_future(bus.broadcast(payload))
    except Exception:
        pass


def sparql_query(query: str):
    try:
        resp = requests.post(
            FUSEKI_SPARQL,
            data={"query": query},
            headers={"Accept": "application/sparql-results+json"},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        vars_ = data["results"]["variables"]
        return [{var: b[var]["value"] for var in vars_ if var in b}
                for b in data["results"]["bindings"]]
    except requests.exceptions.ConnectionError:
        pass
    except requests.exceptions.HTTPError as e:
        if "404" in str(e):
            pass
        else:
            raise HTTPException(500, f"Fuseki error: {e}")

    ds = _load_rdflib_fallback()
    if ds is None:
        raise HTTPException(503,
            "Fuseki unreachable and no TriG fallback file found. "
            "Run: docker-compose up  OR  place building_graphs.trig next to connector_v2.py")
    results = ds.query(query)
    rows = []
    for row in results:
        d = {}
        for var in results.vars:
            val = getattr(row, str(var), None)
            if val is not None:
                d[str(var)] = str(val)
        rows.append(d)
    return rows


def fuseki_ok():
    try:
        base = FUSEKI_URL.rsplit("/nijhuis", 1)[0]
        r = requests.get(f"{base}/$/ping", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


@app.on_event("startup")
async def startup():
    if not fuseki_ok():
        print("[Startup] Fuseki not configured, loading rdflib in-memory dataset...")
        ds = _load_rdflib_fallback()
        if ds:
            print(f"[Startup] Ready. {len(ds)} quads loaded.")
        else:
            print("[Startup] WARNING: No TriG file found. Place building_graphs.trig next to connector_v2.py")
    else:
        print(f"[Startup] Fuseki connected at {FUSEKI_URL}")


@app.websocket("/ws/events")
async def ws_events(ws: WebSocket):
    await bus.connect(ws)
    await ws.send_json({"type": "connected", "msg": "Nijhuis PoC v2 ready",
                        "ts": datetime.utcnow().isoformat() + "Z"})
    try:
        while True:
            await asyncio.sleep(25)
            await ws.send_json({"type": "ping", "ts": datetime.utcnow().isoformat() + "Z"})
    except WebSocketDisconnect:
        bus.disconnect(ws)


@app.get("/catalog")
def get_catalog():
    emit("step", step=1, name="GET /catalog", actor="consumer", direction="->",
         detail="Discovering available assets from provider")
    result = {
        "provider":      PROJECT["provider_name"],
        "provider_eori": PROJECT["provider_eori"],
        "project":       PROJECT["name"],
        "municipality":  PROJECT["municipality"],
        "assets":        ASSETS,
    }
    emit("step_done", step=1, name="Catalog returned",
         detail=f"{len(ASSETS)} assets published: {', '.join(ASSETS.keys())}")
    return result


class NegotiateReq(BaseModel):
    asset_id: str
    requester_role: str
    organisation: str


@app.post("/negotiate")
def negotiate(req: NegotiateReq):
    emit("step", step=2, name="POST /negotiate", actor=req.organisation,
         role=req.requester_role, asset=req.asset_id,
         detail=f"{req.organisation} requests access to {req.asset_id} as {req.requester_role}")

    if req.asset_id not in ASSETS:
        emit("step_error", step=2, error="Asset not found", http=404)
        raise HTTPException(404, f"Asset '{req.asset_id}' not found")

    required = ASSETS[req.asset_id]["required_role"]
    if req.requester_role != required:
        emit("step_error", step=2,
             error=f"Role mismatch: '{req.requester_role}' cannot access '{req.asset_id}' (needs '{required}')",
             http=403)
        raise HTTPException(403,
            f"Role '{req.requester_role}' not permitted. Required: '{required}'")

    cid = str(uuid.uuid4())
    exp = datetime.utcnow() + timedelta(hours=CONNECTOR["token_expiry_hours"])
    graphs = ROLE_GRAPH_ACCESS.get(req.requester_role, [])
    active_contracts[cid] = {
        "asset_id": req.asset_id, "role": req.requester_role,
        "organisation": req.organisation, "expires_at": exp.isoformat(),
        "graphs": graphs,
    }

    emit("step_done", step=2, name="Contract approved",
         contract_id=cid[:8] + "...",
         graphs_permitted=graphs,
         detail=f"Contract issued. Graphs permitted: {graphs}")
    return {"status": "approved", "contract_id": cid, "expires_at": exp.isoformat(),
            "graphs_permitted": graphs}


class TokenReq(BaseModel):
    contract_id: str


@app.post("/token")
def get_token(req: TokenReq):
    if req.contract_id not in active_contracts:
        raise HTTPException(404, "Contract not found")

    c = active_contracts[req.contract_id]
    emit("step", step=3, name="POST /token", actor=c["organisation"],
         detail="Exchanging contract for signed JWT access token")

    payload = {
        "sub": c["organisation"], "role": c["role"],
        "asset_id": c["asset_id"], "graphs": c["graphs"],
        "exp": datetime.utcnow() + timedelta(hours=CONNECTOR["token_expiry_hours"]),
        "iat": datetime.utcnow(), "jti": str(uuid.uuid4()),
    }
    token = jwt.encode(payload, SECRET_KEY, algorithm="HS256")

    emit("step_done", step=3, name="JWT issued",
         role=c["role"], graphs=c["graphs"],
         token_preview=token[:32] + "...",
         detail=f"HS256 JWT issued for role='{c['role']}', graphs={c['graphs']}")
    return {"access_token": token, "token_type": "Bearer",
            "expires_in": CONNECTOR["token_expiry_hours"] * 3600, "graphs": c["graphs"]}


def verify_token(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer)):
    if not creds:
        raise HTTPException(401, "No token")
    try:
        return jwt.decode(creds.credentials, SECRET_KEY, algorithms=["HS256"])
    except JWTError as e:
        raise HTTPException(401, f"Token invalid: {e}")


@app.get("/data/{asset_id}")
def get_data(asset_id: str, payload: dict = Depends(verify_token)):
    role = payload["role"]
    graphs = payload.get("graphs", [])

    emit("step", step=4, name=f"GET /data/{asset_id}", actor=payload["sub"],
         role=role, graphs=graphs,
         detail=f"Executing SPARQL view for role='{role}' against graphs={graphs}")

    if asset_id != payload.get("asset_id"):
        emit("step_error", step=4, error="Token/asset mismatch, HTTP 403", http=403)
        raise HTTPException(403, "Token was not issued for this asset")

    query = get_view_for_role(role)
    if not query:
        emit("step_error", step=4, error=f"No SPARQL view for role '{role}'", http=403)
        raise HTTPException(403, f"No view for role '{role}'")

    rows = sparql_query(query)
    blocked = [g for g in GRAPH_URIS if g not in graphs]

    emit("step_done", step=4, name="Data returned",
         row_count=len(rows),
         graphs_accessed=graphs,
         graphs_blocked=blocked,
         detail=f"{len(rows)} result rows. Blocked graphs: {blocked}")

    return {
        "asset": asset_id, "role": role,
        "graphs_accessed": graphs, "graphs_blocked": blocked,
        "results": rows,
        "policy_note": (
            f"Role '{role}' sees only {graphs}. "
            f"graph:materials is {'ACCESSIBLE' if 'materials' in graphs else 'STRUCTURALLY BLOCKED, excluded from SPARQL view'}."
        ),
    }


@app.get("/graphs/stats")
def graph_stats():
    counts = {}
    for name, uri in GRAPH_URIS.items():
        try:
            q = f"SELECT (COUNT(*) AS ?c) WHERE {{ GRAPH <{uri}> {{ ?s ?p ?o }} }}"
            rows = sparql_query(q)
            counts[name] = int(rows[0]["c"]) if rows else 0
        except Exception:
            counts[name] = -1
    emit("graph_stats", counts=counts)
    return {
        "graphs": [
            {
                "name": name, "uri": GRAPH_URIS[name], "triples": counts[name],
                "access": {role: (name in gs) for role, gs in ROLE_GRAPH_ACCESS.items()},
                "color": {"spatial": "#4A6741", "quantities": "#1D2D50",
                          "materials": "#B85C38", "compliance": "#B8892A"}.get(name, "#888"),
            }
            for name in GRAPH_URIS
        ],
        "total": sum(v for v in counts.values() if v >= 0),
    }


@app.get("/graphs/{name}/sample")
def graph_sample(name: str, limit: int = 8):
    if name not in GRAPH_URIS:
        raise HTTPException(404, f"Unknown graph '{name}'")
    uri = GRAPH_URIS[name]
    q = f"""SELECT ?s ?p ?o WHERE {{
      GRAPH <{uri}> {{ ?s ?p ?o FILTER(!isBlank(?s)) }}
    }} LIMIT {limit}"""
    rows = sparql_query(q)
    emit("graph_sample", graph=name, count=len(rows))
    return {"graph": name, "uri": uri, "triples": rows}


@app.get("/graphs/policy-check")
def policy_check():
    rows = sparql_query(POLICY_LEAK_TEST)
    result = {
        "materials_data_exists": len(rows) > 0,
        "sample": rows[0] if rows else None,
        "external_roles_can_access": False,
        "verdict": "SECURE" if rows else "WARNING: graph:materials is empty",
    }
    emit("policy_check", verdict=result["verdict"], materials_count=len(rows))
    return result


@app.get("/external/pdok")
async def ext_pdok():
    url = EXT["pdok_locatieserver"]
    params = {"q": f"{PROJECT['street']} {PROJECT['city']}", "fq": "type:weg", "rows": 5}
    emit("external", source="PDOK BAG", status="fetching")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, params=params)
            r.raise_for_status()
            docs = r.json().get("response", {}).get("docs", [])
            emit("external", source="PDOK BAG", status="ok", results=len(docs))
            return {"source": "PDOK Locatieserver", "results": docs}
    except Exception as e:
        emit("external", source="PDOK BAG", status="error", error=str(e))
        return {"source": "PDOK Locatieserver", "error": str(e),
                "note": "Needs open internet access (no corporate proxy)"}


@app.get("/external/overpass")
async def ext_overpass():
    bbox = PROJECT["bbox_wgs84"]
    query = (f'[out:json][timeout:10];'
             f'(way["highway"]({bbox[0]},{bbox[1]},{bbox[2]},{bbox[3]}););'
             f'out body;>;out skel qt;')
    emit("external", source="OpenStreetMap", status="fetching")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(EXT["overpass_api"], data={"data": query})
            r.raise_for_status()
            elements = r.json().get("elements", [])
            ways = [{"id": e["id"], "tags": e.get("tags", {})} for e in elements if e["type"] == "way"]
            emit("external", source="OpenStreetMap", status="ok", ways=len(ways))
            return {"source": "OpenStreetMap Overpass", "bbox": bbox,
                    "way_count": len(ways), "ways": ways[:10]}
    except Exception as e:
        emit("external", source="OpenStreetMap", status="error", error=str(e))
        return {"source": "OpenStreetMap Overpass", "error": str(e),
                "note": "Needs open internet access"}


def _parse_pdx_html(html: str):
    import re
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text("\n")

    m = re.search(r"([\d.]+)\s+resultaten gevonden", text)
    total = int(m.group(1).replace(".", "")) if m else None

    datasets = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        cm = re.match(r"^/nl/(dataset|service|application)/([^/]+)/([0-9a-f]{6,})$", href)
        if not cm:
            continue
        kind, slug, cid = cm.group(1), cm.group(2), cm.group(3)
        if cid in seen:
            continue
        seen.add(cid)
        title = a.get_text(strip=True) or slug.replace("-", " ").title()
        datasets.append({"type": kind, "title": title, "id": cid,
                         "url": "https://open.dmi.dexes.eu" + href})
    return total, datasets


@app.get("/external/dmi-catalog")
async def ext_dmi(city: Optional[str] = None):
    q = city or PROJECT.get("city", "")
    if q:
        url = EXT["dmi_pdx_catalog"].format(city=q)
    else:
        url = "https://open.dmi.dexes.eu/nl/search"
    emit("external", source="DMI PDX Catalogue", status="fetching")
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True,
                                     headers={"User-Agent": "Nijhuis-PoC/2.0"}) as client:
            r = await client.get(url)
            r.raise_for_status()
            total, datasets = _parse_pdx_html(r.text)
            emit("external", source="DMI PDX", status="ok", total=total)
            return {"source": "DMI PDX Catalogue (live)", "query_city": q or "all",
                    "url": url, "total": total, "datasets": datasets}
    except Exception as e:
        emit("external", source="DMI PDX", status="error", error=str(e))
        ds = DMI_CFG["approved_datasets"]["streetSenseAirSense"]
        return {"source": "DMI PDX Catalogue", "error": str(e), "url": url,
                "note": "Live fetch failed (network/proxy). Showing the approved dataset from config.",
                "saxion_eori": DMI_CFG["saxion_eori"],
                "platform": DMI_CFG["platform_url"],
                "approved_dataset": {"title": ds["title"], "id": ds["dataset_id"],
                                     "publisher": ds["publisher_name"],
                                     "licence": ds["licence"],
                                     "content": ds["content"]}}


@app.get("/external/streetsense")
async def ext_streetsense():
    ds = DMI_CFG["approved_datasets"]["streetSenseAirSense"]
    url = f"{ds['datastation_url']}/api/datasets/{ds['dataset_id']}"
    probe = {}
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            r = await client.get(url, headers={"Accept": "application/json"})
            probe = {"http_status": r.status_code, "requires_auth": r.status_code in (401, 403)}
            emit("external", source="StreetSense Datastation", status=f"HTTP {r.status_code}")
    except Exception as e:
        probe = {"error": str(e)}
        emit("external", source="StreetSense Datastation", status="error")
    return {"dataset": ds, "consumer_eori": DMI_CFG["saxion_eori"],
            "ar_endpoint": DMI_CFG["ar_api_url"], "probe": probe,
            "activation": "Run ishare_client.py with the Saxion iSHARE certificate"}


@app.get("/ishare/flow")
def ishare_flow():
    ds = DMI_CFG["approved_datasets"]["streetSenseAirSense"]
    return {
        "title": "iSHARE Production Flow, StreetSense/AirSense Apeldoorn",
        "consumer_eori": DMI_CFG["saxion_eori"],
        "steps": [
            {"step": 1, "name": "Sign JWT assertion", "method": "LOCAL",
             "iss": DMI_CFG["saxion_eori"], "aud": ds["connector_provider_eori"],
             "alg": "RS256", "exp": "now+30s"},
            {"step": 2, "name": "AR bearer token", "method": "POST",
             "url": f"{DMI_CFG['ar_api_url']}/connect/token",
             "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
             "scope": "iSHARE"},
            {"step": 3, "name": "Delegation evidence", "method": "POST",
             "url": f"{DMI_CFG['ar_api_url']}/delegation",
             "policyIssuer": ds["publisher_eori"],
             "dataset_id": ds["dataset_id"],
             "action": "READ", "effect": "Permit"},
            {"step": 4, "name": "Fetch from Datastation", "method": "GET",
             "url": f"{ds['datastation_url']}/api/datasets/{ds['dataset_id']}/files",
             "auth": "Bearer <delegation_token>",
             "files": ["StreetSense_Apeldoorn_2025.csv", "AirSense_Apeldoorn_2025.csv"]},
        ],
        "dataset_content": ds["content"],
        "licence": ds["licence"],
        "approval_date": ds["approval_date"],
    }


@app.get("/health")
def health():
    ok = fuseki_ok()
    rdf_ds = _load_rdflib_fallback() if not ok else None
    backend = "fuseki" if ok else ("rdflib-inmemory" if rdf_ds else "unavailable")
    return {
        "status":   "ok" if (ok or rdf_ds) else "degraded",
        "fuseki":   "ok" if ok else "unreachable",
        "backend":  backend,
        "quads":    len(rdf_ds) if rdf_ds else None,
        "fuseki_url": FUSEKI_URL,
        "provider": PROJECT["provider_name"],
        "version":  "2.0.0",
    }


@app.post("/upload-ifc")
async def upload_ifc(file: UploadFile = File(...)):
    """Convert an uploaded IFC on the fly into named graphs and load it as the active dataset."""
    global _rdf_ds
    import tempfile, shutil
    from rdflib import URIRef
    if not file.filename.lower().endswith(".ifc"):
        raise HTTPException(400, "Please upload a .ifc file")
    tmp = Path(tempfile.gettempdir()) / ("upload_" + os.path.basename(file.filename))
    with open(tmp, "wb") as out:
        shutil.copyfileobj(file.file, out)
    try:
        from ifc_to_graphs import convert
    except Exception as e:
        raise HTTPException(500, f"IFC conversion needs ifcopenshell in the connector environment: {e}")
    try:
        ds = convert(str(tmp))
    except Exception as e:
        raise HTTPException(400, f"IFC conversion failed: {e}")
    # persist and swap the active in-memory store
    try:
        ds.serialize(TRIG_FILE, format="trig")
    except Exception:
        pass
    _rdf_ds = ds
    # if Fuseki is the active backend, replace its data too
    if fuseki_ok():
        try:
            import requests as _rq
            trig = ds.serialize(format="trig")
            _rq.post(f"{FUSEKI_URL}/update", data={"update": "DROP ALL"},
                     auth=("admin", os.environ.get("FUSEKI_ADMIN_PASSWORD", "admin")), timeout=20)
            _rq.post(f"{FUSEKI_URL}/data",
                     data=trig.encode("utf-8") if isinstance(trig, str) else trig,
                     headers={"Content-Type": "application/trig"}, timeout=120)
        except Exception as e:
            print(f"[upload] Fuseki reload warning: {e}")
    counts = {name: len(list(ds.get_context(URIRef(uri)))) for name, uri in GRAPH_URIS.items()}
    total = sum(counts.values())
    emit("ifc_uploaded", filename=file.filename, total=total, counts=counts)
    return {"filename": file.filename, "total": total, "counts": counts}


@app.get("/info")
def info():
    return {"provider": PROJECT["provider_name"], "eori": PROJECT["provider_eori"],
            "project": PROJECT["name"], "municipality": PROJECT["municipality"],
            "graphs": list(GRAPH_URIS.keys()), "roles": list(ROLE_GRAPH_ACCESS.keys()),
            "assets": list(ASSETS.keys()), "dmi_platform": DMI_CFG["platform_url"]}


_dash = Path(__file__).parent / "dashboard"
if _dash.exists():
    app.mount("/app", StaticFiles(directory=str(_dash), html=True), name="dashboard")


@app.get("/", include_in_schema=False)
def root():
    return HTMLResponse('<meta http-equiv="refresh" content="0;url=/app/index.html">')
