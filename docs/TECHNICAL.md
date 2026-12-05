# Nijhuis DMI Dataspace Proof of Concept

This Proof of Concept demonstrates how a Nijhuis Bouw IFC building model can be
converted into RDF named graphs and exposed through an IDS-RAM connector that
enforces role-based selective disclosure. A consumer authenticated as a given
role receives only the named graphs permitted for that role; the materials graph
is never referenced in any external role's SPARQL view and is therefore
structurally unreachable by those roles.

## Components

| File | Purpose |
|------|---------|
| `ifc_to_graphs.py` | Converts an IFC file into four named graphs (spatial, quantities, materials, compliance) and writes a TriG file. |
| `sparql_views.py` | SPARQL SELECT views, one per role. Each view references only the named-graph URIs that role may access. |
| `connector_v2.py` | FastAPI service implementing the four-step IDS-RAM protocol (catalog, negotiate, token, data), the named-graph browser, and the live DMI PDX and open-data endpoints. Serves the dashboard. |
| `ishare_client.py` | Production iSHARE machine-to-machine client (RS256 client assertion, AR token, delegation evidence, Datastation retrieval). |
| `loader.py` | Optional helper that loads the TriG file into Apache Jena Fuseki. |
| `dashboard/index.html` | Web dashboard for the connector. |
| `config.json` | All project-specific parameters (IFC file, municipality, EORIs, bounding box, assets, roles). |

## Storage backend

The connector uses a hybrid backend. It queries an Apache Jena Fuseki endpoint
when `FUSEKI_URL` points to a running instance, and otherwise loads
`building_graphs.trig` into an in-memory rdflib store. The SPARQL is identical in
both modes.

## Prerequisites

- Docker and Docker Compose, or
- Python 3.12 with the packages in `requirements.txt`.

## Run with Docker

```
docker-compose up --build
```

Then open http://localhost:8000 for the dashboard and
http://localhost:8000/docs for the API documentation.

## Run locally without Docker

```
pip install -r requirements.txt
uvicorn connector_v2:app --port 8000
```

The connector loads `building_graphs.trig` at startup. To regenerate it from the
IFC file:

```
python ifc_to_graphs.py "sample.ifc" building_graphs.trig
```

## Dashboard

The dashboard exposes the running connector through five panels: the IDS-RAM
data-flow log, the named-graph browser with a policy check, the role simulator
that runs the full four-step protocol for any role, the external open-data panel
(PDOK BAG, OpenStreetMap, live DMI PDX catalogue), and the iSHARE flow panel.

## iSHARE data retrieval

`ishare_client.py` performs the real iSHARE machine-to-machine flow against the
DMI Authorization Registry and Datastation. It requires the Saxion iSHARE X.509
certificate and private key, supplied through environment variables:

```
REM PKCS#12 bundle
set SAXION_P12_PATH=path\to\saxion.p12
set SAXION_P12_PASSWORD=...

REM or separate PEM files
set SAXION_KEY_PATH=path\to\key.pem
set SAXION_CERT_PATH=path\to\cert-chain.pem

python ishare_client.py
```

Without a certificate the script runs in dry-run mode and prints the signed
assertion structure for inspection.

## Adapting to another project

All project-specific values are in `config.json`. To run the PoC for a different
building or municipality, edit the relevant fields; no code changes are required:

- `project`: `ifc_path`, `name`, `number`, `street`, `city`, `municipality`,
  `municipality_eori`, `bbox_wgs84`.
- `provider`: `provider_name`, `provider_eori`.
- `assets` and `roles`: the published assets and the named-graph access list for
  each role.

The keyword routing in `ifc_to_graphs.py` (`MATERIAL_KEYS`, `COMPLIANCE_KEYS`,
`QUANTITY_KEYS`) matches Nijhuis Bouw Revit property-set naming. A different
authoring template may require extending these key sets.

## Reproducibility

- Python 3.12, packages pinned in `requirements.txt`.
- Docker base image `python:3.12-slim`.
- Source IFC: a Nijhuis Bouw project model (IFC2x3), not included in this repository.
- Reference conversion output on the thesis model: 2,626 quads
  materials 898, compliance 720).
