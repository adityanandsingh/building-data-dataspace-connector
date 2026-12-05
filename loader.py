import os, sys, time, requests
from pathlib import Path

FUSEKI_URL  = os.environ.get("FUSEKI_URL", "http://localhost:3030/nijhuis")
ADMIN_PASS  = os.environ.get("FUSEKI_ADMIN_PASSWORD", os.environ.get("ADMIN_PASSWORD", "admin"))
TRIG_FILE   = Path(__file__).parent / "building_graphs.trig"
IFC_FILE    = Path(__file__).parent / "sample.ifc"
BASE_URL    = FUSEKI_URL.rsplit("/nijhuis", 1)[0]

def wait_for_fuseki(timeout=60):
    print("Waiting for Fuseki to be ready...")
    for i in range(timeout):
        try:
            r = requests.get(f"{BASE_URL}/$/ping", timeout=3)
            if r.status_code == 200:
                print(f"Fuseki ready after {i}s")
                return True
        except Exception:
            pass
        time.sleep(1)
    return False

def dataset_exists():
    try:
        r = requests.get(f"{FUSEKI_URL}/sparql",
            params={"query": "SELECT (COUNT(*) AS ?c) WHERE { ?s ?p ?o }"},
            headers={"Accept": "application/sparql-results+json"}, timeout=10)
        if r.status_code == 200:
            count = int(r.json()["results"]["bindings"][0]["c"]["value"])
            return count > 100
    except Exception:
        pass
    return False

def create_dataset():
    print("Creating Fuseki dataset 'nijhuis'...")
    r = requests.post(f"{BASE_URL}/$/datasets",
        auth=("admin", ADMIN_PASS),
        data={"dbName": "nijhuis", "dbType": "tdb2"},
        timeout=15)
    if r.status_code in (200, 201, 409):
        print(f"  Dataset ready (HTTP {r.status_code})")
        return True
    print(f"  Warning: HTTP {r.status_code}: {r.text[:200]}")
    return False

def ensure_trig():
    if TRIG_FILE.exists() and TRIG_FILE.stat().st_size > 10000:
        print(f"TriG file already exists: {TRIG_FILE.stat().st_size:,} bytes")
        return True
    if not IFC_FILE.exists():
        print(f"ERROR: IFC file not found: {IFC_FILE}")
        return False
    print(f"Converting IFC → RDF: {IFC_FILE.name}")
    import ifc_to_graphs
    ifc_to_graphs.main(str(IFC_FILE), str(TRIG_FILE))
    return TRIG_FILE.exists()

def upload_trig():
    print(f"Uploading {TRIG_FILE.name} to Fuseki...")
    with open(TRIG_FILE, "rb") as f:
        data = f.read()
    r = requests.put(f"{FUSEKI_URL}/data",
        auth=("admin", ADMIN_PASS),
        data=data,
        headers={"Content-Type": "application/trig"},
        timeout=60)
    if r.status_code in (200, 201, 204):
        print(f"  Upload success (HTTP {r.status_code})")
        return True
    print(f"  Upload failed (HTTP {r.status_code}): {r.text[:200]}")
    return False

def verify():
    r = requests.get(f"{FUSEKI_URL}/sparql",
        params={"query": "SELECT ?g (COUNT(*) AS ?c) WHERE { GRAPH ?g { ?s ?p ?o } } GROUP BY ?g"},
        headers={"Accept": "application/sparql-results+json"}, timeout=10)
    rows = r.json()["results"]["bindings"]
    total = 0
    for row in rows:
        g = row["g"]["value"].split("/")[-1]
        c = int(row["c"]["value"])
        total += c
        print(f"  graph:{g}: {c:,} triples")
    print(f"  TOTAL: {total:,} quads")

if __name__ == "__main__":
    if not wait_for_fuseki():
        print("ERROR: Fuseki did not start in time")
        sys.exit(1)

    if dataset_exists():
        print("Dataset already loaded — skipping upload.")
        verify()
        sys.exit(0)

    create_dataset()
    time.sleep(2)

    if not ensure_trig():
        sys.exit(1)

    if not upload_trig():
        sys.exit(1)

    time.sleep(1)
    verify()
    print("\nLoader complete. Connector can now serve data.")
