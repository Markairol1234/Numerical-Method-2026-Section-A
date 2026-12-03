"""Coordinated analytical drawing data in global SI model coordinates."""
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import groupby
from math import isclose, isfinite
from uuid import uuid4

import numpy as np

from core.calculation_report import current_record, timestamp
from core.dashboard_load_analysis import member_force_profile
from core.materials_sections_lib import load_sections
from core.model_checks import fingerprint
from core.structural_response import StructuralResponse

TOL = 1e-6
PLAN = ((1,0,0),(0,1,0))
LONG = ((1,0,0),(0,0,1))
TRANS = ((0,1,0),(0,0,1))
ISO = ((.8660254,-.8660254,0),(.5,.5,1))
NOTICE = "PRELIMINARY STRUCTURAL ANALYSIS DRAWING — NOT FOR CONSTRUCTION"
LIMITS = ("These drawings represent modeled geometry and available analysis information. "
          "Connection detailing, fabrication requirements, construction specifications and "
          "professional engineering approval must be completed and verified before construction use.")
DOFS = ("UX","UY","UZ","RX","RY","RZ")


@dataclass
class View:
    projection: tuple
    nodes: dict
    members: tuple
    supports: dict = field(default_factory=dict)
    crossings: list = field(default_factory=list)
    cuts: list = field(default_factory=list)
    axes: tuple = (0,1)
    plane: tuple | None = None

    def project(self, xyz):
        return np.asarray(xyz) @ np.asarray(self.projection).T

    def bounds(self):
        points = list(self.nodes.values()) + [xyz for _,xyz in self.crossings]
        if not points:
            return np.zeros(2),np.zeros(2)
        projected = self.project(points)
        return projected.min(axis=0),projected.max(axis=0)


@dataclass
class Sheet:
    title: str
    view: View | None = None
    note: str = ""
    kind: str = ""
    rows: tuple = ()
    columns: tuple = ()
    widths: tuple = ()
    overlay: object = None
    number: str = ""


@dataclass
class Package:
    model: object
    project: dict
    grids: dict
    levels: dict
    sheets: list
    stamp: str
    run: object = None
    analysis_status: str = "Not selected"
    id: str = field(default_factory=lambda:str(uuid4()))
    generated: str = field(default_factory=timestamp)


def alphabetic(index):
    label = ""
    while index >= 0:
        label = chr(65+index%26)+label
        index = index//26-1
    return label


def inferred_grid(coords, members, axis):
    # A grid coordinate needs a run of aligned members. Coincident scalar
    # coordinates within an irregular group alone are insufficient evidence.
    other = 1-axis
    candidates = defaultdict(set)
    for member in members:
        a,b = (coords[i] for i in (member.node_i,member.node_j))
        if abs(a[axis]-b[axis]) <= TOL and abs(a[other]-b[other]) > TOL and abs(a[2]-b[2]) <= TOL:
            candidates[round(float(a[axis]),6)].update((round(float(a[other]),6),round(float(b[other]),6)))
    common = defaultdict(list)
    for station,span in candidates.items():
        common[(min(span),max(span))].append(station)
    if not common:
        return []
    stations = max(common.values(),key=len)
    if len(stations)<2 or len(stations)*2<=len(candidates):
        return []
    return [(number+1 if axis==0 else alphabetic(number),value) for number,value in enumerate(sorted(stations))]


def parse_grid(text):
    values, names = set(),set()
    result = []
    for line in text.splitlines():
        if not line.strip():
            continue
        name, sep, raw = line.partition("=")
        name = name.strip()
        if not sep or not name or len(name)>12:
            raise ValueError("Enter each grid as label = global coordinate (m). Labels can have up to 12 characters.")
        value = float(raw)
        if not isfinite(value) or name.casefold() in names or round(value,6) in values:
            raise ValueError("Each grid needs a unique label and finite distinct coordinate.")
        names.add(name.casefold())
        values.add(round(value,6))
        result.append((name,value))
    return sorted(result,key=lambda item:item[1])


def slice_view(coords, members, supports, axis, station, projection, axes):
    nodes = {nid:p for nid,p in coords.items() if abs(p[axis]-station)<=TOL}
    lines, intersections = [],[]
    for member in members:
        a,b = (coords[nid] for nid in (member.node_i,member.node_j))
        ai,bi = a[axis]-station,b[axis]-station
        if member.node_i in nodes and member.node_j in nodes:
            lines.append(member.id)
        elif ai*bi < 0 and min(abs(ai),abs(bi))>TOL:
            intersections.append((member.id,a+(b-a)*(-ai/(bi-ai))))
    return View(projection,nodes,tuple(lines),{n:f for n,f in supports.items() if n in nodes},
                intersections,axes=axes,plane=(axis,station))


def choose_cut(coords,members,supports,axis,projection,axes):
    stations = sorted({round(float(p[axis]),6) for p in coords.values()})
    if not stations or stations[-1]-stations[0]<=TOL:
        return None
    # Prefer the best connected actual centerline plane, breaking ties near midspan.
    interior = stations[1:-1] or [(stations[0]+stations[-1])/2]
    counts = defaultdict(int)
    for member in members:
        a,b = coords[member.node_i][axis],coords[member.node_j][axis]
        if abs(a-b)<=TOL:
            counts[round(float(a),6)] += 1
    midpoint = (stations[0]+stations[-1])/2
    station = max(interior,key=lambda value:(counts[value],-abs(value-midpoint)))
    view = slice_view(coords,members,supports,axis,station,projection,axes)
    return view if view.members or view.crossings else None


@lru_cache(maxsize=1)
def section_library():
    try:
        return load_sections()
    except (OSError,KeyError,ValueError):
        return {}


def schedule(model,coords,members):
    ordered = sorted(members,key=lambda m:(m.section,m.material,m.group,m.id))
    catalog = section_library()
    summary, detail = [],[]
    tags = {}
    for index,(key,group) in enumerate(groupby(ordered,key=lambda m:(m.section,m.material,m.group)),1):
        section,material,family = key
        group = list(group)
        tag = f"S{index:02}"
        actual = model.sections.get(section)
        entry = catalog.get(section)
        match = actual and entry and all(isclose(v,getattr(entry,k),rel_tol=1e-6,abs_tol=1e-14)
                                        for v,k in zip(actual.as_tuple(),("A","Iy","Iz","J")))
        dimensions = tuple((getattr(entry,k)*1000) or None for k in ("depth","bf","tw","tf")) if match else (None,)*4
        summary.append((tag,section,material,family,len(group),entry.aisc_type if match else "Unknown",*dimensions,
                        actual.A if actual else None,"Catalog match" if match else "Dimensions unavailable"))
        for m in group:
            tags[m.id] = tag
            length = float(np.linalg.norm(coords[m.node_j]-coords[m.node_i]))
            detail.append((m.id,m.node_i,m.node_j,tag,length,m.beta,
                           " ".join(n for n,on in zip(DOFS,m.effective_releases("i")) if on),
                           " ".join(n for n,on in zip(DOFS,m.effective_releases("j")) if on)))
    return tags,summary,sorted(detail)


def analysis_sheets(result_record, longitudinal):
    result,snapshot,_ = result_record
    if hasattr(snapshot,"vehicle"):
        return []
    audit = StructuralResponse(snapshot,result)
    layers = [
        Sheet("Applied load resultants",longitudinal,"Global actions, shown as projected vectors. Distributed loads act at their centroids in this view.","loads",
              overlay=[(a.where,a.force,a.moment,a.label) for a in [*audit.applied,*audit.distributed()]]),
        Sheet("Support reactions",longitudinal,"Global support resultants. Symbols and values belong to restrained joints.","reactions",
              overlay=[(audit.coords[n],v[:3],v[3:],str(n)) for n,v in audit.reactions.items()]),
    ]
    profiles = [(m["id"],member_force_profile(snapshot,result,m["id"],member=m,subdivisions=8)) for m in result.members]
    for index,name in enumerate(("Axial force (N)","Shear force Y (Vy)","Shear force Z (Vz)",
                                 "Torsional moment (T)","Bending moment Y (My)","Bending moment Z (Mz)")):
        layers.append(Sheet(name,longitudinal,"Signed local member cut actions. Positive ordinates use the projected i-to-j left normal.",
                            "forces",overlay=(index,profiles)))
    motion = {nid:result.U[6*i:6*i+3] for nid,i in result.index.items()}
    layers.append(Sheet("Deformed structural shape",longitudinal,"Physical translations accompany a magnified drawing of displaced joint chords.",
                        "motion",overlay=motion))
    return layers


def build_package(model, project, grids, record, run, analysis_status):
    coords = {nid:np.asarray(node.coords()) for nid,node in model.nodes.items()
              if all(isfinite(v) for v in node.coords())}
    if not coords:
        raise ValueError("The model has no finite joint coordinates to draw.")
    members = [m for _,m in sorted(model.members.items()) if m.node_i in coords and m.node_j in coords]
    supports = {nid:f for nid,f in model.supports.items() if nid in coords and any(f)}
    grids = {axis:(tuple(grids[axis]) if grids[axis] is not None else tuple(inferred_grid(coords,members,axis)))
             for axis in (0,1)}
    all_ids = tuple(m.id for m in members)
    plan = View(PLAN,coords,all_ids,supports)
    long = View(LONG,coords,all_ids,supports,axes=(0,2))
    trans = View(TRANS,coords,all_ids,supports,axes=(1,2))
    deck = [m for m in members if m.group.upper() in ("DECK_CHORD","FLOOR_BEAM","DECK_WEB","DECK_PLAN_BRACE")]
    deck_nodes = {n:coords[n] for m in deck for n in (m.node_i,m.node_j)}
    levels = {}
    for name,ids in (("Support",supports),("Deck",deck_nodes)):
        for z in sorted({round(float(coords[n][2]),6) for n in ids}):
            levels[z] = f'{levels[z]} / {name}' if z in levels else name
    arc = [coords[n][2] for m in members if m.group.upper()=="ARCH_CHORD" for n in (m.node_i,m.node_j)]
    if arc:
        for name,z in (("Arch springing",min(arc)),("Arch crown",max(arc))):
            z = round(float(z),6)
            levels[z] = f"{levels[z]} / {name}" if z in levels else name
    if not deck:
        # Discover horizontal framing from modeled horizontal spans. No use labels
        # such as roof or floor are assigned without identifying project metadata.
        horizontal = defaultdict(list)
        for m in members:
            a,b = coords[m.node_i],coords[m.node_j]
            if abs(a[2]-b[2])<=TOL and np.linalg.norm(a[:2]-b[:2])>TOL:
                horizontal[round(float(a[2]),6)].append(m)
        for z in horizontal:
            levels.setdefault(z,"Modeled framing")
    sheets = [
        Sheet("General arrangement · analytical isometric",View(ISO,coords,all_ids,supports,axes=()),
              f"{len(coords)} drawn joints · {len(members)} drawn members · {len(supports)} restrained joints. {LIMITS}"
              + (f" Omitted {len(model.members)-len(members)} members with missing or invalid endpoints." if len(members)!=len(model.members) else "")),
        Sheet("Overall framing plan · global XY",plan,"All analytical levels projected onto global XY. Members at different elevations may overlap."),
    ]
    if supports:
        sheets.append(Sheet("Support arrangement · global XY",
                            View(PLAN,{nid:coords[nid] for nid in supports},
                                 tuple(m.id for m in members if m.node_i in supports and m.node_j in supports),supports),
                            "Symbols identify modeled joint restraints. Foundation sizes and embedment are unavailable."))
    if deck_nodes:
        sheets.append(Sheet("Deck framing plan · global XY",
                            View(PLAN,deck_nodes,tuple(m.id for m in deck),{n:f for n,f in supports.items() if n in deck_nodes}),
                            "Selection uses the model's deck framing groups. Elevations can vary across the deck."))
    else:
        for z,group in sorted(horizontal.items()):
            nodes = {n:coords[n] for m in group for n in (m.node_i,m.node_j)}
            sheets.append(Sheet(f"Framing plan at Z {z:+.3f} m",
                                View(PLAN,nodes,tuple(m.id for m in group),{n:f for n,f in supports.items() if n in nodes}),
                                "Projection of horizontal members at this modeled elevation."))
    sheets.extend((Sheet("Longitudinal elevation · global XZ",long),Sheet("Transverse elevation · global YZ",trans)))
    sections = []
    for axis,proj,axes,title in ((0,TRANS,(1,2),"Transverse section"),(1,LONG,(0,2),"Longitudinal section")):
        view = choose_cut(coords,members,supports,axis,proj,axes)
        if view is not None:
            letter = alphabetic(len(sections))
            ident = f"{letter}–{letter}"
            sheet = Sheet(f"{ident} · {title}",view,
                          f"Schematic analytical section at global {'XYZ'[axis]} = {view.plane[1]:.3f} m. "
                          "Dashed marks identify crossing member centerlines. Cutting plane shown on S-02.")
            sheets.append(sheet)
            sections.append((ident,sheet))
    references = [
        *((f"Grid {'XY'[axis]}",label,value,"Global grid coordinate") for axis in (0,1) for label,value in grids[axis]),
        *(("Level",name,z,"Global Z elevation") for z,name in sorted(levels.items())),
    ]
    restraints = [(nid,*p," ".join(name for name,on in zip(DOFS,supports[nid]) if on))
                  for nid,p in sorted(coords.items()) if nid in supports]
    for start in range(0,len(references),24):
        sheets.append(Sheet("Drawing grids and reference elevations",note="View labels can be thinned to fit at the selected scale. "
                            "This register lists every coordinated grid and reference elevation.",
                            rows=tuple(references[start:start+24]),columns=("Reference","Label","Coordinate (m)","Basis"),
                            widths=(18,25,18,39)))
    for start in range(0,len(restraints),24):
        sheets.append(Sheet("Support restraint schedule",note="Restraints use global degrees of freedom. Fixed symbol indicates all six DOFs. "
                            "Open triangle indicates partial restraint. Refer to the listed DOFs for the actual boundary condition.",
                            rows=tuple(restraints[start:start+24]),columns=("Support joint","X (m)","Y (m)","Z (m)","Restrained DOFs"),
                            widths=(17,18,18,18,29)))
    tags,groups,items = schedule(model,coords,members)
    for start in range(0,len(groups),15):
        sheets.append(Sheet("Section references and member groups",note="Catalog dimensions appear only when the assigned analytical properties match the library. "
                            "Dimensions are nominal, in mm. Custom and unavailable dimensions are identified in the remarks.",
                            rows=tuple(groups[start:start+15]),
                            columns=("Tag","Section","Material","Group","Qty","Type","d","bf","tw","tf","A (m²)","Remarks"),
                            widths=(5,11,11,15,5,6,6,6,6,6,7,16)))
    for start in range(0,len(items),24):
        sheets.append(Sheet("Member identification and assignment schedule",note="IDs and end joints are the original analytical identifiers. "
                            "Section tags are coordinated with the section reference sheets. End releases are listed by local DOF.",
                            rows=tuple(items[start:start+24]),
                            columns=("Member","Joint i","Joint j","Tag","Length (m)","β (°)","i releases","j releases"),
                            widths=(10,10,10,9,14,10,18,18)))
    if record:
        record = current_record(model,run.selection,run,record,run.stamp) if run else None
        if record:
            sheets.extend(analysis_sheets(record,long))
        else:
            analysis_status = "Stale"
    for i,sheet in enumerate(sheets,1):
        sheet.number = f"S-{i:02}"
    plan.cuts[:] = [(ident,sheet.number,*sheet.view.plane) for ident,sheet in sections]
    package = Package(model,project,grids,levels,sheets,fingerprint(model,"drawing"),run,analysis_status)
    return package,tags
