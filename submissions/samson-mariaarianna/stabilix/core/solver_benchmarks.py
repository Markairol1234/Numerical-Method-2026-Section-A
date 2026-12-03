"""Reproducible comparison of the production frame solver with independent fixtures."""
from dataclasses import asdict, dataclass
from hashlib import sha256

import numpy as np

from analysis.frame3d_adapter import SOLVER_FILE, solve_static
from core.benchmark_references import beam_reference, portal_reference
from core.dashboard_load_analysis import member_force_extrema, member_force_profile
from core.model_checks import inspect_model
from core.structural_model import FIXED, StructuralModel


E, G, A, I, J = 200e9, 80e9, .015, 8e-5, 3e-5
SPAN, HEIGHT = 6., 4.
SCENARIOS = {
    "Simply supported beam": ("Midspan point","Uniform span","Eccentric point"),
    "Cantilever beam": ("Tip force","Uniform cantilever","Tip moment"),
    "Portal frame": ("Symmetric gravity","Asymmetric gravity and sway"),
}
DEFAULTS = {"reaction_N":1e-4,"reaction_Nm":1e-4,"internal_N":1e-4,"internal_Nm":1e-4,
            "translation_m":1e-8,"rotation_rad":1e-8,"deflection_m":1e-8,
            "equilibrium_N":1e-4,"equilibrium_Nm":1e-4}
PROVISIONAL_RELATIVE = 1e-6


@dataclass(frozen=True)
class Measurement:
    name: str
    category: str
    reference: float
    solver: float

    def compare(self, tolerances):
        absolute, relative = tolerances[self.category]
        diff = abs(self.solver-self.reference)
        zero = abs(self.reference)<=absolute
        limit = absolute if zero else absolute+relative*abs(self.reference)
        return dict(asdict(self),absolute_error=diff,relative_percent=None if zero else 100*diff/abs(self.reference),
                    absolute_tolerance=absolute,relative_tolerance=relative,limit=limit,
                    status="PASS" if np.isfinite(diff) and diff<=limit else "FAIL")


def fixture():
    model=StructuralModel()
    model.add_material("Benchmark steel",E,G,7850.)
    model.add_section("Benchmark section",A,I,I,J)
    return model


def add_element(model, key, i, j):
    model.add_member(key,i,j,material="Benchmark steel",section="Benchmark section")

UNITS = {"reaction_N":"N","reaction_Nm":"N·m","internal_N":"N","internal_Nm":"N·m",
         "translation_m":"m","rotation_rad":"rad","deflection_m":"m","equilibrium_N":"N","equilibrium_Nm":"N·m"}


def benchmark_configuration(case, scenario, scale, elements):
    portal = case=="Portal frame"
    simple = case=="Simply supported beam"
    if portal:
        load = f"Left top FZ = {-14000*scale:g} N. Right top FZ = {-14000*scale if scenario=='Symmetric gravity' else -9000*scale:g} N."
        if scenario!="Symmetric gravity":
            load += f" Left top FX = {6000*scale:g} N."
        loading, boundary = load, "Fixed bases; rigid corners; planar XZ action."
    else:
        base = (3000 if "Uniform" in scenario else 12000)
        unit = "N/m" if "Uniform" in scenario else "N·m" if scenario=="Tip moment" else "N"
        at = ("over span" if "Uniform" in scenario else "at midspan" if scenario=="Midspan point"
              else "at 0.35L" if scenario=="Eccentric point" else "at free end")
        loading = f"{base*scale:g} {unit} {at}; downward vertical force or positive global MY."
        boundary = ("Pin I, roller J free in X; one twist restraint stabilizes the 3D embedding."
                    if simple else "Fixed I, free J.")
    return dict(case=case,scenario=scenario,span_m=SPAN,height_m=HEIGHT if portal else None,
                elastic_modulus_Pa=E,shear_modulus_Pa=G,area_m2=A,Iy_m4=I,Iz_m4=I,J_m4=J,
                loads=loading,supports=boundary,subdivision_target=elements,
                assumptions="Small-displacement linear elasticity, Euler–Bernoulli bending, axial extension included, no shear deformation or self-weight.",
                moment_origin_m=[0,0,0])


def equilibrium(model,result,applied):
    force = np.zeros(3)
    moment = np.zeros(3)
    for xyz,F,M in applied:
        force += F
        moment += M+np.cross(xyz,F)
    for key in model.supports:
        i = 6*result.index[key]
        row = result.reactions[i:i+6]
        force += row[:3]
        moment += row[3:]+np.cross(model.nodes[key].coords(),row[:3])
    return [Measurement(f"Σ{axis} about global origin","equilibrium_N" if i<3 else "equilibrium_Nm",0.,actual)
            for i,(axis,actual) in enumerate(zip(("FX","FY","FZ","MX","MY","MZ"),np.r_[force,moment]))]


def beam(case,scenario,scale,elements):
    L=SPAN
    load=(3000 if "Uniform" in scenario else 12000)*scale
    RA,RB,MA,V,M,xmax,delta,theta,method=beam_reference(scenario,L,E,I,load)
    simple = case=="Simply supported beam"
    stations = sorted({*(round(x,12) for x in np.linspace(0,L,elements+1)),L/4,L/2,round(xmax,12)})
    model=fixture()
    for i,x in enumerate(stations,1):
        model.add_node(i,x,0,0)
    for i in range(1,len(stations)):
        add_element(model,i,i,i+1)
    last=len(stations)
    model.set_support(1,(1,1,1,1,0,0) if simple else FIXED)
    if simple:
        model.set_support(last,(0,1,1,0,0,0))
    line = "Uniform" in scenario
    couple = scenario=="Tip moment"
    point_x = L*(.35 if scenario=="Eccentric point" else .5 if simple else 1.)
    if line:
        for m in model.members:
            model.add_uniform_load(m,wz=-load,system="global")
        physical=[((L/2,0,0),(0,0,-load*L),(0,0,0))]
    elif couple:
        model.set_nodal_load(last,(0,0,0,0,load,0))
        physical=[((L,0,0),(0,0,0),(0,load,0))]
    else:
        i=int(np.searchsorted(stations,point_x,side="right"))-1
        i=min(i,last-2)
        model.add_point_load(i+1,point_x-stations[i],0,0,-load,system="global")
        physical=[((point_x,0,0),(0,0,-load),(0,0,0))]
    r=solve_static(model)
    start,end=r.reactions[:6],r.reactions[6*r.index[last]:6*r.index[last]+6]
    rows=[]
    def add(name,category,target,actual):
        rows.append(Measurement(name,category,target,float(actual)))
    for label,vector,known in (("I support",start,(0,0,RA,0,MA,0)),("J support",end,(0,0,RB,0,0,0))):
        if label.startswith("J") and not simple:
            continue
        for i,(axis,t,v) in enumerate(zip(("FX","FY","FZ","MX","MY","MZ"),known,vector)):
            add(f"{label} {axis}","reaction_N" if i<3 else "reaction_Nm",t,v)
    for x in sorted({0.,L/4,L/2,L,round(xmax,12)}):
        i=stations.index(x)+1
        label = "Peak UZ" if x==round(xmax,12) else "UZ"
        add(f"{label} at x={x:.6g} m","deflection_m",delta(x),r.U[6*r.index[i]+2])
    add("I restrained UX","translation_m",0.,r.U[0])
    if theta is not None:
        add("Tip global RY","rotation_rad",theta,r.U[6*r.index[last]+4])
    extrema=[member_force_extrema(model,r,m["id"],member=m) for m in r.members]
    maxima=np.max([abs(v) for row in extrema for v in row[:2]],axis=0)
    for title,category,target,component in (("Peak axial","internal_N",0.,0),("Peak shear VZ","internal_N",V,2),
       ("Peak bending MY","internal_Nm",M,4),("Peak torsion","internal_Nm",0.,3)):
        add(title,category,target,maxima[component])
    for x in (L/4,L/2):
        # At a shared node select the left limit of the element cut.
        i=int(np.searchsorted(stations,x,side="left"))-1
        member=r.members[i]
        _,actions=member_force_profile(model,r,member["id"],member=member)[-1]
        shear=-RA+(load*x if line else load if not couple and x>point_x else 0.)
        moment=-MA-RA*x+(load*x*x/2 if line else load*max(0.,x-point_x) if not couple else 0.)
        add(f"VZ at x={x:g} m (left limit)","internal_N",shear,actions[-1,2])
        add(f"MY at x={x:g} m (left limit)","internal_Nm",moment,actions[-1,4])
    rows.extend(equilibrium(model,r,physical))
    return rows,method,len(model.members)


def portal(scenario,scale,elements):
    points=[(0.,0.),(0.,HEIGHT),(SPAN,HEIGHT),(SPAN,0.)]
    main=[(0,1),(1,2),(2,3)]
    loads=np.zeros(12)
    loads[4]=-14000*scale
    loads[7]=(-14000 if scenario=="Symmetric gravity" else -9000)*scale
    if scenario!="Symmetric gravity":
        loads[3]=6000*scale
    U,R,ends=portal_reference(points,main,E,A,I,loads)
    resultant = R+loads.reshape(-1,3)
    reference_moment = sum(row[2]+x*row[1]-z*row[0] for (x,z),row in zip(points,resultant))
    if max(*abs(resultant[:,:2].sum(axis=0)),abs(reference_moment))>1e-6*scale:
        raise ValueError("The independent frame reference did not satisfy global balance.")
    model=fixture()
    for n,(x,z) in enumerate(points,1):
        model.add_node(n,x,0,z)
    model.set_support(1,FIXED)
    model.set_support(4,FIXED)
    mid, next_node = 1,5
    outer_segments=[]
    for a,b in main:
        left=a+1
        first=mid
        for j in range(1,elements+1):
            right=b+1 if j==elements else next_node
            if j!=elements:
                x,z=np.array(points[a])+j*(np.subtract(points[b],points[a]))/elements
                model.add_node(right,x,0,z)
                next_node+=1
            add_element(model,mid,left,right)
            left=right
            mid+=1
        outer_segments.append((first,mid-1))
    physical=[]
    for i,(fx,fz,rot) in enumerate(loads.reshape(-1,3),1):
        if fx or fz or rot:
            model.set_nodal_load(i,(fx,0,fz,0,-rot,0))
            physical.append((model.nodes[i].coords(),(fx,0,fz),(0,-rot,0)))
    r=solve_static(model)
    rows=[]
    def add(name,type,expected,actual):
        rows.append(Measurement(name,type,float(expected),float(actual)))
    def planar(values):
        return values[[0,2,4]]*(1,1,-1)
    for n in range(1,5):
        offset=6*r.index[n]
        calc=planar(r.U[offset:offset+6])
        for i,label in enumerate(("UX","UZ","−RY")):
            add(f"Joint {n} {label}","rotation_rad" if i==2 else "translation_m",U[n-1,i],calc[i])
        if n in (1,4):
            actual=r.reactions[offset:offset+6]
            expected=np.array((R[n-1,0],0,R[n-1,1],0,-R[n-1,2],0))
            for i,(label,reference,value) in enumerate(zip(("FX","FY","FZ","MX","MY","MZ"),expected,actual)):
                add(f"Support {n} {label}","reaction_N" if i<3 else "reaction_Nm",reference,value)
    add("Mean top sway UX","translation_m",np.mean(U[1:3,0]),
        np.mean([r.U[6*r.index[n]] for n in (2,3)]))
    for i,((a,b),(first,last),reference) in enumerate(zip(main,outer_segments,ends),1):
        tangent=np.subtract(points[b],points[a]); tangent/=np.linalg.norm(tangent)
        transverse=np.array((-tangent[1],tangent[0]))
        for k,(segment,end) in enumerate(((first,0),(last,1))):
            member=r.members[segment-1]
            actual=planar((member["T"].T@r.end_forces[segment]).reshape(2,6)[end])
            ref=reference.reshape(2,3)[k]
            for label,axis in (("axial",tangent),("shear",transverse)):
                add(f"Frame member {i} end {'IJ'[k]} {label}","internal_N",ref[:2]@axis,actual[:2]@axis)
            add(f"Frame member {i} end {'IJ'[k]} global MY","internal_Nm",-ref[2],-actual[2])
    rows.extend(equilibrium(model,r,physical))
    return rows,"Independent planar basic-flexibility assembly: integrate unit force fields, invert flexibility, enforce joint compatibility.",len(model.members)


def run_benchmark(case,scenario,tolerances,scale=1.,elements=4,equilibrium_only=False):
    config=benchmark_configuration(case,scenario,scale,elements)
    config["solver"]="bridge_dashboard 1.1 / frame3d linear static"
    config["solver_sha256"]=sha256(SOLVER_FILE.read_bytes()).hexdigest()
    try:
        measures, method, count = portal(scenario,scale,elements) if case=="Portal frame" else beam(case,scenario,scale,elements)
    except (ValueError, RuntimeError, KeyError, np.linalg.LinAlgError) as error:
        return dict(configuration=config,method="Unavailable",rows=[],status="FAIL",error=str(error))
    rows=[m.compare(tolerances) for m in measures if not equilibrium_only or m.category.startswith("equilibrium")]
    config["elements"]=count
    return dict(configuration=config,method=method,rows=rows,
                solver_status="Completed linear solve with finite displacements; no iteration history for this direct solver.",
                status="PASS" if all(row["status"]=="PASS" for row in rows) else "FAIL")


def invalid_tests():
    cases=("No supports","Missing restraint","Missing endpoint","Zero length","Missing material","Missing section",
           "Nonpositive stiffness","Loaded released DOF","Disconnected unrestrained component","Singular assembly")
    rows=[]
    for name in cases:
        m=fixture()
        m.add_node(1,0,0,0)
        m.add_node(2,4,0,0)
        add_element(m,1,1,2)
        m.set_support(1,FIXED)
        m.set_nodal_load(2,(0,0,-3000,0,0,0))
        if name=="No supports": m.supports.clear()
        if name=="Missing restraint": m.set_support(1,(1,1,1,0,0,0))
        if name=="Missing endpoint": m.members[1].node_j=99
        if name=="Zero length": m.move_node(2,0,0,0)
        if name=="Missing material": m.members[1].material="missing"
        if name=="Missing section": m.members[1].section="missing"
        if name=="Nonpositive stiffness": m.materials["Benchmark steel"].E=0
        if name=="Loaded released DOF":
            m.set_member_releases(1,(0,)*6,(0,0,0,1,0,0))
            m.set_nodal_load(2,(0,0,0,200,0,0))
        if name=="Disconnected unrestrained component":
            m.add_node(3,8,0,0); m.add_node(4,12,0,0); add_element(m,2,3,4)
        if name=="Singular assembly":
            m.add_node(3,8,0,0); add_element(m,2,2,3)
            m.set_member_releases(1,(0,)*6,(0,0,0,0,1,0))
            m.set_member_releases(2,(0,0,0,0,1,0),(0,)*6)
        errors=[i.message for i in inspect_model(m) if i.severity=="ERROR"]
        rows.append(dict(defect=name,expected="Preflight blocks solve",actual="Blocked before solving" if errors else "Accepted by preflight",
                         fixture="4 m fixed-base frame member, benchmark steel and section; downward tip force except where the defect changes it.",
                         diagnostic=" | ".join(errors),status="PASS" if errors else "FAIL"))
    return rows


def refinement(case,scenario,tolerances,scale):
    prior=None
    levels=[]
    for count in (2,4,8):
        result=run_benchmark(case,scenario,tolerances,scale,count)
        measures=[row for row in result["rows"] if row["category"].startswith(("reaction","deflection","internal","translation"))]
        previous={row["name"]:row["solver"] for row in prior} if prior else {}
        for row in measures:
            old=previous.get(row["name"])
            difference=None if old is None else abs(row["solver"]-old)
            levels.append(dict(elements=result["configuration"].get("elements",count),name=row["name"],category=row["category"],
                               reference=row["reference"],solver=row["solver"],error=row["absolute_error"],
                               change=difference,change_percent=(100*difference/abs(row["solver"])
                                   if difference is not None and abs(row["solver"])>row["absolute_tolerance"] else None),
                               status=row["status"]))
        if not measures:
            levels.append(dict(elements=count,name=result.get("error","No numerical measurements"),status="FAIL"))
        prior=measures
    return levels
