# Role-Based Selective Disclosure of Building Data

A dataspace connector that lets a construction firm share **exactly the part of a building model each party is allowed to see**, instead of emailing the full IFC file. This is the proof of concept for my MSc Software Engineering thesis (Saxion University of Applied Sciences, 2026), carried out as a case study at Nijhuis Bouw B.V.

## The problem

Dutch construction firms must share building data with municipalities, advisors and buyers under the Omgevingswet (DSO), DSGO agreements and the EU Data Act. Sharing a whole IFC model over-discloses proprietary material and cost data, and it gives no identity, audit trail or policy control.

## The approach

- **IFC → RDF named graphs.** `ifc_to_graphs.py` converts an IFC model (via ifcopenshell) into four named graphs: *spatial*, *quantities*, *materials* and *compliance*. These are grounded in the BOT, AiC and CB-NL ontologies.
- **A role's view is a union of whole graphs.** `sparql_views.py` defines one SPARQL view per role. A graph outside a role's set is unreachable by construction, not hidden by a filter that could be misconfigured.
- **IDS-RAM connector.** `connector_v2.py` (FastAPI) implements the four-step dataspace protocol (catalog → negotiate → token → data) with signed JWT access tokens and a configuration-driven role model.
- **Trust.** `ishare_client.py` implements the iSHARE machine-to-machine flow: RS256 client assertions, an Authorization Registry token, delegation evidence and Datastation retrieval.
- **Storage.** Apache Jena Fuseki when `FUSEKI_URL` is set, otherwise an in-memory rdflib store. The SPARQL is the same in both.
- **Dashboard.** `dashboard/index.html` shows the protocol data-flow log, a named-graph browser with a policy check, a role simulator, and open-data panels (PDOK BAG, OpenStreetMap, DMI catalogue).

## Results (thesis evaluation)

- Validated across **7 roles** (traffic advisor, municipality, internal engineer, makelaar, customer, kwaliteitsborger, owner), **2 building models** and **2 IFC schema versions**.
- A **policy-leak test** confirms that the materials graph exists in the store but is returned to no external role.
- New lifecycle roles were added purely in `config.json`, with no code change.

## Tech stack

Python 3.12 · FastAPI · rdflib · ifcopenshell · SPARQL · Apache Jena Fuseki · PyJWT / python-jose · iSHARE · Docker

## Run it

The client's building models are **not included**. Use any IFC file, for example a public [buildingSMART sample model](https://github.com/buildingSMART/Sample-Test-Files):

```bash
pip install -r requirements.txt
python ifc_to_graphs.py path/to/your_model.ifc building_graphs.trig
uvicorn connector_v2:app --port 8000
# or: docker-compose up --build
```

Then open http://localhost:8000 for the dashboard and http://localhost:8000/docs for the API. `config.json` holds placeholder organisation IDs (EORIs) and a placeholder secret key, so set your own before any real use. The property-set keywords in `ifc_to_graphs.py` match one firm's Revit naming, so other models may need them extended. See [docs/TECHNICAL.md](docs/TECHNICAL.md) for full details, including the iSHARE certificate setup.

## Author

Adityanand Singh · MSc ICT Software Engineering, Saxion
