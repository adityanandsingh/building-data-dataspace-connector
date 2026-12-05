"""Export the named graphs to Turtle (.ttl) files, per graph and per role.
Usage: python export_turtle.py [trig_file] [out_dir]
       (defaults: trig_file=building_graphs.trig, out_dir=exports)
Turtle has no named graphs, so each graph / role bundle is written as its own .ttl."""
import sys
from pathlib import Path
from rdflib import Dataset, Graph, URIRef

TRIG = Path(sys.argv[1] if len(sys.argv) > 1 else "building_graphs.trig")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "exports"); OUT.mkdir(exist_ok=True)
BASE = "https://nijhuis.nl/graphs/"
GRAPHS = ["spatial", "quantities", "compliance", "materials"]
# role -> which graphs are disclosed (matches the connector's role views).
# The first block is the roles realised in the PoC; the second block is the
# lifecycle-extension roles (sale / use phase) from the ecosystem model. They are
# future work and are included here to show the partition generalises: each is
# just a union of the EXISTING named graphs, with no new design.
ROLES = {
    # --- realised in the PoC ---
    "traffic_advisor": ["spatial", "quantities"],
    "municipality":    ["spatial", "quantities", "compliance"],
    "internal":        ["spatial", "quantities", "compliance", "materials"],
    # --- lifecycle-extension roles (future work) ---
    "makelaar":        ["spatial", "quantities"],               # broker: areas, no compliance, never materials
    "customer":        ["spatial", "quantities"],               # buyer: layout + areas, never materials
    "kwaliteitsborger":["spatial", "quantities", "compliance"], # Wkb assurer: = municipality slice
    "owner":           ["spatial", "quantities", "materials"],  # owner: the one external role with a material-passport claim
}

ds = Dataset(); ds.parse(TRIG, format="trig")
ctx = {name: ds.get_context(URIRef(BASE + name)) for name in GRAPHS}

def merge(names):
    g = Graph()
    for n in names:
        for t in ctx[n]:
            g.add(t)
    # copy prefixes for readable Turtle
    for pfx, ns in ds.namespaces():
        g.bind(pfx, ns)
    return g

print("Per-graph Turtle:")
for n in GRAPHS:
    g = merge([n]); f = OUT / f"{n}.ttl"; g.serialize(f, format="turtle")
    print(f"  {f}  ({len(g)} triples)")

print("Per-role Turtle (what each role receives):")
for role, names in ROLES.items():
    g = merge(names); f = OUT / f"role_{role}.ttl"; g.serialize(f, format="turtle")
    disclosed = "+".join(names); hidden = "materials" if "materials" not in names else "-none-"
    print(f"  {f}  ({len(g)} triples)  discloses: {disclosed}  | hidden: {hidden}")

# combined (internal = full) for reference
g = merge(GRAPHS); g.serialize(OUT / "all_graphs.ttl", format="turtle")
print(f"Combined: {OUT/'all_graphs.ttl'} ({len(g)} triples)")
