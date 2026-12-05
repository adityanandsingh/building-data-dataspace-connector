_PREFIXES = """
PREFIX bot:   <https://w3id.org/bot#>
PREFIX props: <https://nijhuis.nl/props/>
PREFIX mat:   <https://nijhuis.nl/materials/>
PREFIX quant: <https://nijhuis.nl/quantities/>
PREFIX comp:  <https://nijhuis.nl/compliance/>
PREFIX rdfs:  <http://www.w3.org/2000/01/rdf-schema#>
"""

G_SPATIAL    = "https://nijhuis.nl/graphs/spatial"
G_QUANTITIES = "https://nijhuis.nl/graphs/quantities"
G_MATERIALS  = "https://nijhuis.nl/graphs/materials"
G_COMPLIANCE = "https://nijhuis.nl/graphs/compliance"


TRAFFIC_ADVISOR_VIEW = _PREFIXES + f"""
SELECT ?building ?label ?lat ?lon
       ?storeys ?totalWalls ?externalWalls ?totalSlabs ?totalColumns
WHERE {{
  GRAPH <{G_SPATIAL}> {{
    ?building a bot:Building ;
              rdfs:label      ?label ;
              props:latitude  ?lat ;
              props:longitude ?lon .
  }}
  GRAPH <{G_QUANTITIES}> {{
    ?building quant:numberOfStoreys ?storeys ;
              quant:totalWalls      ?totalWalls ;
              quant:externalWalls   ?externalWalls ;
              quant:totalSlabs      ?totalSlabs ;
              quant:totalColumns    ?totalColumns .
  }}
}}
"""


MUNICIPALITY_VIEW = _PREFIXES + f"""
SELECT ?building ?label ?lat ?lon ?storeys
       (COUNT(DISTINCT ?lbWall) AS ?loadBearingWallCount)
WHERE {{
  GRAPH <{G_SPATIAL}> {{
    ?building a bot:Building ;
              rdfs:label      ?label ;
              props:latitude  ?lat ;
              props:longitude ?lon .
  }}
  GRAPH <{G_QUANTITIES}> {{
    ?building quant:numberOfStoreys ?storeys .
  }}
  GRAPH <{G_COMPLIANCE}> {{
    OPTIONAL {{ ?lbWall comp:Structural_Usage "Bearing" . }}
  }}
}}
GROUP BY ?building ?label ?lat ?lon ?storeys
"""


INTERNAL_VIEW = _PREFIXES + f"""
SELECT ?building ?label ?lat ?lon
       ?storeys ?totalWalls ?externalWalls ?totalSlabs ?totalColumns
       ?wall ?materialProp ?materialValue
       ?compProp ?compValue
WHERE {{
  GRAPH <{G_SPATIAL}> {{
    ?building a bot:Building ;
              rdfs:label      ?label ;
              props:latitude  ?lat ;
              props:longitude ?lon .
  }}
  GRAPH <{G_QUANTITIES}> {{
    ?building quant:numberOfStoreys ?storeys ;
              quant:totalWalls      ?totalWalls ;
              quant:externalWalls   ?externalWalls ;
              quant:totalSlabs      ?totalSlabs ;
              quant:totalColumns    ?totalColumns .
  }}
  OPTIONAL {{
    GRAPH <{G_MATERIALS}> {{
      ?wall a bot:Element ;
            ?materialProp ?materialValue .
      FILTER(?materialProp != <http://www.w3.org/1999/02/22-rdf-syntax-ns#type>)
    }}
  }}
  OPTIONAL {{
    GRAPH <{G_COMPLIANCE}> {{
      ?wall ?compProp ?compValue .
      FILTER(?compProp != <http://www.w3.org/1999/02/22-rdf-syntax-ns#type>)
    }}
  }}
}}
LIMIT 50
"""


POLICY_LEAK_TEST = _PREFIXES + f"""
SELECT ?wall ?prop ?value WHERE {{
  GRAPH <{G_MATERIALS}> {{
    ?wall ?prop ?value .
    FILTER(?prop != <http://www.w3.org/1999/02/22-rdf-syntax-ns#type>)
  }}
}}
LIMIT 1
"""


FEDERATED_BAG_VIEW = _PREFIXES + f"""
SELECT ?label ?lat ?lon ?bagAddress ?postcode
WHERE {{
  GRAPH <{G_SPATIAL}> {{
    ?building a bot:Building ;
              rdfs:label      ?label ;
              props:latitude  ?lat ;
              props:longitude ?lon .
  }}
  SERVICE <https://bag.basisregistraties.overheid.nl/sparql> {{
    ?addr <http://www.opengis.net/ont/geosparql#hasGeometry> ?geom .
    OPTIONAL {{
      ?addr <https://bag.basisregistraties.overheid.nl/def/bag#postcode> ?postcode
    }}
    BIND("Example street, Example city" AS ?bagAddress)
  }}
}}
LIMIT 5
"""


# --- Owner view: spatial + quantities + materials (the material passport) ---
# The owner is the one external role that may legitimately receive part of the
# materials data. This view references ONLY spatial, quantities and materials, so
# it structurally excludes the compliance graph, consistent with the role table.
OWNER_VIEW = _PREFIXES + f"""
SELECT ?building ?label ?lat ?lon
       ?storeys ?totalWalls ?externalWalls ?totalSlabs ?totalColumns
       ?wall ?materialProp ?materialValue
WHERE {{
  GRAPH <{G_SPATIAL}> {{
    ?building a bot:Building ;
              rdfs:label      ?label ;
              props:latitude  ?lat ;
              props:longitude ?lon .
  }}
  GRAPH <{G_QUANTITIES}> {{
    ?building quant:numberOfStoreys ?storeys ;
              quant:totalWalls      ?totalWalls ;
              quant:externalWalls   ?externalWalls ;
              quant:totalSlabs      ?totalSlabs ;
              quant:totalColumns    ?totalColumns .
  }}
  OPTIONAL {{
    GRAPH <{G_MATERIALS}> {{
      ?wall a bot:Element ;
            ?materialProp ?materialValue .
      FILTER(?materialProp != <http://www.w3.org/1999/02/22-rdf-syntax-ns#type>)
    }}
  }}
}}
LIMIT 50
"""


# Lifecycle-extension roles (future work) reuse the same graph partition with no new
# design: makelaar and customer receive the advisor's spatial+quantities view; the
# Wkb quality assurer receives the municipality's spatial+quantities+compliance view;
# the owner receives the materials-passport view above.
ROLE_VIEWS = {
    "traffic_advisor":  TRAFFIC_ADVISOR_VIEW,
    "municipality":     MUNICIPALITY_VIEW,
    "internal":         INTERNAL_VIEW,
    "makelaar":         TRAFFIC_ADVISOR_VIEW,
    "customer":         TRAFFIC_ADVISOR_VIEW,
    "kwaliteitsborger": MUNICIPALITY_VIEW,
    "owner":            OWNER_VIEW,
}


def get_view_for_role(role: str):
    return ROLE_VIEWS.get(role)
