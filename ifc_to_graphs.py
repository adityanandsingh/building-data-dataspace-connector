"""Improved converter: also reads IFC material *associations* (IfcMaterial/LayerSet)
and includes all storeys. Works for IFC2x3 (property-set materials) and IFC4
(material associations). Usage: python ifc_to_graphs_v2.py <ifc> [building_graphs.trig]"""
import sys, ifcopenshell
import ifcopenshell.util.element as eu
from rdflib import Dataset, Namespace, URIRef, Literal, RDF, RDFS, XSD

BOT=Namespace("https://w3id.org/bot#"); PROPS=Namespace("https://nijhuis.nl/props/")
MAT=Namespace("https://nijhuis.nl/materials/"); QUANT=Namespace("https://nijhuis.nl/quantities/")
COMP=Namespace("https://nijhuis.nl/compliance/")
G_S=URIRef("https://nijhuis.nl/graphs/spatial"); G_Q=URIRef("https://nijhuis.nl/graphs/quantities")
G_M=URIRef("https://nijhuis.nl/graphs/materials"); G_C=URIRef("https://nijhuis.nl/graphs/compliance")
MATERIAL_KEYS={'structural material','material','finish','absorptance','roughness','rebar cover','coarse scale fill','stabiliteitswand'}
COMPLIANCE_KEYS={'isexternal','loadbearing','function','structural usage','assembly code','assembly description','phase','combustible','thermaltransmittance','fire'}
QUANTITY_KEYS={'area','length','volume','width','height','netvolume','grossvolume','netarea','grossarea','perimeter'}

def mat_names(el):
    names=[]
    try:
        for m in (eu.get_materials(el) or []):
            n=getattr(m,'Name',None)
            if n: names.append(n)
    except Exception: pass
    return names

def convert(p):
    ifc=ifcopenshell.open(p)
    pid=ifc.by_type("IfcProject")[0].Name or "unknown"
    EX=Namespace(f"https://nijhuis.nl/project/{pid}/")
    ds=Dataset(); g_s=ds.graph(G_S); g_q=ds.graph(G_Q); g_m=ds.graph(G_M); g_c=ds.graph(G_C)
    b=ifc.by_type("IfcBuilding")[0]; bu=EX["building"]
    g_s.add((bu,RDF.type,BOT.Building)); g_s.add((bu,RDFS.label,Literal(b.Name or b.LongName or "Unnamed Building")))
    g_s.add((bu,PROPS.projectNumber,Literal(pid)))
    site=ifc.by_type("IfcSite")
    if site and site[0].RefLatitude:
        la=site[0].RefLatitude; lo=site[0].RefLongitude
        g_s.add((bu,PROPS.latitude,Literal(round(la[0]+la[1]/60+la[2]/3600+la[3]/3600000000,6),datatype=XSD.decimal)))
        g_s.add((bu,PROPS.longitude,Literal(round(lo[0]+lo[1]/60+lo[2]/3600+lo[3]/3600000000,6),datatype=XSD.decimal)))
    storeys=ifc.by_type("IfcBuildingStorey")            # ALL storeys
    for s in storeys:
        su=EX[f"storey_{s.GlobalId}"]
        g_s.add((bu,BOT.hasStorey,su)); g_s.add((su,RDF.type,BOT.Storey)); g_s.add((su,RDFS.label,Literal(s.Name or "storey")))
        if s.Elevation is not None: g_q.add((su,QUANT.elevationMetres,Literal(round(s.Elevation/1000,3),datatype=XSD.decimal)))
    g_q.add((bu,QUANT.numberOfStoreys,Literal(len(storeys),datatype=XSD.integer)))
    walls=ifc.by_type("IfcWall"); ext=0
    for w in walls:
        wu=EX[f"wall_{w.GlobalId}"]; ps=eu.get_psets(w)
        if ps.get('Pset_WallCommon',{}).get('IsExternal',False): ext+=1
        # materials via association
        for nm in mat_names(w):
            g_m.add((wu,RDF.type,BOT.Element)); g_m.add((wu,MAT.material,Literal(nm)))
        # property-set routing
        for pn,pr in ps.items():
            for k,v in pr.items():
                if v is None or k=='id': continue
                kl=k.lower(); sk=k.replace(' ','_').replace('-','_').replace('/','_')
                if any(x in kl for x in MATERIAL_KEYS): g_m.add((wu,RDF.type,BOT.Element)); g_m.add((wu,MAT[sk],Literal(str(v))))
                elif any(x in kl for x in COMPLIANCE_KEYS): g_c.add((wu,RDF.type,BOT.Element)); g_c.add((wu,COMP[sk],Literal(str(v))))
                elif any(x in kl for x in QUANTITY_KEYS) and isinstance(v,(int,float)): g_q.add((wu,RDF.type,BOT.Element)); g_q.add((wu,QUANT[sk],Literal(v,datatype=XSD.float)))
    g_q.add((bu,QUANT.totalWalls,Literal(len(walls),datatype=XSD.integer)))
    g_q.add((bu,QUANT.externalWalls,Literal(ext,datatype=XSD.integer)))
    g_q.add((bu,QUANT.totalSlabs,Literal(len(ifc.by_type("IfcSlab")),datatype=XSD.integer)))
    g_q.add((bu,QUANT.totalColumns,Literal(len(ifc.by_type("IfcColumn")),datatype=XSD.integer)))
    return ds

if __name__=="__main__":
    out=sys.argv[2] if len(sys.argv)>2 else "building_graphs.trig"
    print(f"Converting {sys.argv[1]} ...")
    d=convert(sys.argv[1]); d.serialize(out,format="trig")
    from collections import Counter
    print(f"Written to {out}")
