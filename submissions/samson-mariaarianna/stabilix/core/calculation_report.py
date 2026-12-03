"""Build a calculation report from accepted solver snapshots and diagnostic records."""
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from uuid import uuid4

import numpy as np

from analysis.frame3d_adapter import SOLVER_FILE
from core.dashboard_load_analysis import member_force_extrema
from core.load_system import GRAVITY
from core.model_checks import catalog_findings, fingerprint, inspect_model
from core.solver_benchmarks import UNITS
from core.structural_response import ABS, REL, StructuralResponse, level_chord
from rendering.bridge_displacement_geometry import references, relative_movement

DOFS = ("UX", "UY", "UZ", "RX", "RY", "RZ")
ACTIONS = ("FX", "FY", "FZ", "MX", "MY", "MZ")
CUTS = ("N", "Vy", "Vz", "T", "My", "Mz")
FORCE_UNITS = ("kN",)*3 + ("kN·m",)*3
MOTION_UNITS = ("m",)*3 + ("rad",)*3
MISSING = "Not available"
CAPACITY = (
    "Member capacity and demand/capacity verification are not included because a verified "
    "member-design module is not available or has not been executed. The presented results "
    "are structural analysis results and should not be interpreted as a complete structural design certification."
)


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def solver_version():
    return sha256(SOLVER_FILE.read_bytes()).hexdigest()


@dataclass
class RunIdentity:
    id: str
    selection: tuple
    revision: int
    stamp: str
    started: str
    solver: str
    status: str = "RUNNING"
    ended: str = ""
    reason: str = ""

    @classmethod
    def start(cls, model, selection):
        return cls(str(uuid4()), selection, model.revision, fingerprint(model, "static", selection),
                   timestamp(), solver_version())

    def finish(self, status, reason=""):
        self.status, self.ended, self.reason = status, timestamp(), reason


def load_label(key):
    kind, name = key or ("", "")
    return f"{kind.title()} / {name or 'Direct loads'}" if kind else MISSING


def current_record(model, key, run, record, stamp):
    if (run and run.status == "CURRENT" and record and run.revision == model.revision
            and stamp == run.stamp == fingerprint(model, "static", key)):
        result, snapshot, _ = record
        if snapshot.revision == run.revision and (hasattr(snapshot, "vehicle") or (
                result.ok and result.equilibrium_ok and result.revision == run.revision)):
            return record
    return None


@dataclass
class Table:
    title: str
    columns: tuple
    rows: list
    detailed: bool = False


@dataclass
class Report:
    status: str
    id: str = field(default_factory=lambda: str(uuid4()))
    created: str = field(default_factory=timestamp)
    sections: list = field(default_factory=list)
    figures: list = field(default_factory=list)
    cover: tuple = ()

    def section(self, title, *blocks):
        self.sections.append((title, blocks))


def table(title, columns, rows, detailed=False):
    return Table(title, tuple(columns), list(rows), detailed)


def restraints(flags):
    return ", ".join(name for name, held in zip(DOFS,flags) if held) or "None"


def named_model_tables(model):
    data = model.to_dict()
    return (
        table("Material properties", ("Material", "E (GPa)", "G (GPa)", "Density (kg/m³)", "α (1/K)"),
              ((name, e/1e9, g/1e9, density, f"{alpha[0]:.3e}" if alpha and alpha[0] is not None else None)
               for name,(e,g,density,*alpha) in sorted(data["materials"].items())), True),
        table("Analytical sections", ("Section", "Area (m²)", "Iy (×10⁻⁶ m⁴)", "Iz (×10⁻⁶ m⁴)", "J (×10⁻⁶ m⁴)"),
              ((name,a,iy*1e6,iz*1e6,j*1e6) for name,(a,iy,iz,j) in sorted(data["sections"].items())), True),
        table("Joint geometry", ("Node", "X (m)", "Y (m)", "Z (m)", "Restrained DOFs"),
              ((nid,*n.coords(),restraints(model.supports.get(nid,()))) for nid,n in sorted(model.nodes.items())), True),
        table("Member connectivity and connection idealizations",
              ("Member", "End i", "End j", "Material", "Section", "β (°)", "Released i", "Released j", "Group", "Behavior"),
              ((mid,i,j,mat,sec,beta,restraints(m.effective_releases("i")),restraints(m.effective_releases("j")),m.group,m.behavior)
               for mid,m in model.members.items()
               for i,j,mat,sec,beta in [(m.node_i,m.node_j,m.material,m.section,m.beta)]), True),
    )


def load_tables(model, snapshot, selected, status_by_key):
    loads = model.dashboard_loads or {}
    cases = loads.get("cases", {})
    combinations = loads.get("combinations", [])
    assignments = loads.get("assignments", [])
    combo = next((c for c in combinations if selected == ("combo", c["name"])), {})
    factors = {selected[1]:1} if selected and selected[0] == "case" else combo.get("factors", {})
    definitions = table("Basic cases and applied load IDs", ("ID", "Name", "Category", "Active", "Auto weight", "Basis", "Applied IDs", "Analysis"),
        ((key, row.get("name"), row.get("category"), row.get("active"), row.get("self_weight"),
          row.get("description"), ", ".join(a["uid"] for a in assignments
                                            if a["case_id"] == key and a["status"] in ("applied","converted")),
          status_by_key.get(("case",key),"Not analyzed in this session")) for key,row in cases.items()), True)
    combos = table("Factored combinations", ("Combination", "Category", "Equation", "Reference", "Applicability", "Direction", "Reference status", "Analysis"),
        ((c["name"], c.get("type"), " + ".join([*(f"{v:.3f} × {k}" for k,v in c["factors"].items()),
                                    *([f"{c.get('vehicle_factor',1):.3f} × {c['vehicle']}"] if c.get("vehicle") else [])]),
          c.get("source"), c.get("applicability"), c.get("direction"), c.get("verification") or "Confirm adopted bridge provisions",
          status_by_key.get(("combo",c["name"]),"Not analyzed in this session")) for c in combinations), True)
    source = table("Load definitions and recorded calculation inputs",
                  ("Case", "ID", "Description", "Type", "Magnitude", "Unit", "Direction", "Axes", "Target",
                   "Status", "Selected factor", "Source", "Calculation data"),
                  ((a["case_id"],a["uid"],a.get("label"),a["kind"],a.get("magnitude"),a.get("unit"),
                    a.get("direction"),a.get("system"),a.get("target_members") or a.get("target") or a.get("target_group"),
                    a["status"],factors.get(a["case_id"]),a.get("source"),a.get("meta")) for a in assignments), True)
    blocks = [definitions, combos, source]
    for key,title in (("thermal","Thermal strain definitions"),("vehicles","Moving vehicle definitions")):
        if loads.get(key):
            blocks.append(table(title, ("Definition", "Saved inputs"),
                                ((row.get("name") or row.get("case_id"),row) for row in loads[key]), True))
    if snapshot is None:
        return blocks
    label = load_label(selected)
    blocks.extend((
        table("Applied joint loads (global)", ("Load set","Node",*(f"{n} ({u})" for n,u in zip(ACTIONS,FORCE_UNITS))),
              ((label,nid,*(v/1000 for v in vec)) for nid,vec in sorted(snapshot.nodal_loads.items())), True),
        table("Applied member line loads", ("Load set","Member","Axes",*(f"q{a} (kN/m)" for a in "xyz")),
              ((label,mid,axes,fx/1000,fy/1000,fz/1000) for mid,fx,fy,fz,axes in snapshot.uniform_loads), True),
        table("Applied member point loads", ("Load set","Member","x from i (m)","Axes",*(f"F{a} (kN)" for a in "xyz")),
              ((label,mid,x,axes,fx/1000,fy/1000,fz/1000) for mid,x,fx,fy,fz,axes in snapshot.point_loads), True),
        table("Applied initial axial strains", ("Load set","Member","Strain (µε)"),
              ((label,mid,strain*1e6) for mid,strain in getattr(snapshot,"thermal_strains",{}).items()), True),
    ))
    if getattr(snapshot,"report_self_weight",None):
        blocks.extend((
            f"Automatic weight uses w = ρ A g and W = w L (g = {GRAVITY} m/s²). The negative sign indicates global −Z.",
            table("Automatic self-weight calculations",
                  ("Load set","Basic case","Member","Length (m)","Area (m²)","Density (kg/m³)",
                   "Unfactored w (kN/m)","Unfactored W (kN)","Weight multiplier","Case factor","Applied qz (kN/m)"),
                  ((label,c,row["member_id"],row["length_m"],row["area_m2"],row["density_kg_m3"],
                    row["line_load_N_per_m"]/1000,row["weight_N"]/1000,m,f,-row["line_load_N_per_m"]*m*f/1000)
                   for c,row,m,f in snapshot.report_self_weight),True),
        ))
    return blocks


def static_sections(report, key, result, snapshot, transfers, origin, custom_levels, joint_pair):
    from core.member_deflection import transverse_extrema

    label = load_label(key)
    audit = StructuralResponse(snapshot,result)
    if any(state in ("active","slack") for state in result.member_states.values()):
        report.section("Tension-only active set",
                       f"Converged in {result.active_set_iterations} stiffness solves.",
                       table("Tension-only member state",("Load set","Member","State"),
                             ((label,mid,state) for mid,state in result.member_states.items() if state in ("active","slack"))))
    rows = [(label,nid," ".join(name for name,flag in zip(DOFS,audit.restraints[nid]) if flag),
             *(v/1000 if fixed else None for v,fixed in zip(vec,audit.restraints[nid])))
            for nid,vec in sorted(audit.reactions.items())]
    report.section("Support reactions", "Global signed actions at restrained degrees of freedom.",
        table("Support reactions", ("Load set","Support","Restrained DOFs",*(f"{n} ({u})" for n,u in zip(ACTIONS,FORCE_UNITS))),
              rows, True))
    governing = {}

    def consider(component, value, unit, entity, location=None, vehicle=None):
        old = governing.get(component)
        if old is None or abs(value) > abs(old[2]):
            governing[component] = (label, component, value, unit, entity, location, vehicle)

    for nid,vec in audit.reactions.items():
        for name,value,unit,fixed in zip(ACTIONS,vec,FORCE_UNITS,audit.restraints[nid]):
            if fixed:
                consider(f"Reaction {name}",value/1000,unit,f"Support {nid}")
    end_rows, extrema, deflections = [], [], []
    for member in result.members:
        mid = member["id"]
        end = result.end_forces[mid]
        for offset,name,nid,x in ((0,"i",member["ni"],0.),(6,"j",member["nj"],member["L"])):
            end_rows.append((label,mid,name,nid,x,*(v/1000 for v in end[offset:offset+6])))
        low,high,x_low,x_high = member_force_extrema(snapshot,result,mid,member=member)
        for name,unit,lo,hi,xl,xh in zip(CUTS,FORCE_UNITS,low,high,x_low,x_high):
            extrema.append((label,mid,name,unit,lo/1000,xl,hi/1000,xh))
            value, location = (lo,xl) if abs(lo)>abs(hi) else (hi,xh)
            consider(name,value/1000,unit,f"Member {mid}",location)
        for axis, (lo, xl, hi, xh) in transverse_extrema(snapshot, result, member).items():
            deflections.append((label,mid,axis,lo,xl,hi,xh))
            value, location = (lo,xl) if abs(lo)>abs(hi) else (hi,xh)
            consider(f"Chord-relative {axis}",value,"m",f"Member {mid}",location)
    report.section("Member forces",
        "End rows use solver-local action signs. Internal cut extrema use the application's signed cut convention "
        "(positive axial tension), including point-load jumps. Local x runs from end i to j.",
        table("Local end actions", ("Load set","Member","End","Node","x (m)",*(f"{n} ({u})" for n,u in zip(ACTIONS,FORCE_UNITS))),end_rows,True),
        table("Local internal-force extrema", ("Load set","Member","Component","Unit","Min","Min x (m)","Max","Max x (m)"),extrema,True))
    joints = []
    for nid,index in sorted(result.index.items()):
        u = result.U[6*index:6*index+6]
        magnitude = np.linalg.norm(u[:3])
        joints.append((label,nid,*u,magnitude,*audit.coords[nid],*(audit.coords[nid]+u[:3])))
        consider("|U|",magnitude,"m",f"Joint {nid}")
        for name,value,unit in zip(DOFS,u,MOTION_UNITS):
            consider(name,value,unit,f"Joint {nid}")
    levels = [(name,audit.coords[nid][2],tuple(n for n in audit.coords
                if n in result.index and abs(audit.coords[n][2]-audit.coords[nid][2]) <= 1e-8))
              for name,nid in references(snapshot,audit.coords)]
    levels += [(level.name,level.elevation,tuple(n for n in level.joints if n in result.index
                and abs(audit.coords[n][2]-level.elevation) <= 1e-6)) for level in custom_levels]
    movements = []
    for name,z,ids in levels:
        ids = tuple(n for n in ids if n in result.index)
        if ids:
            def motion(nid):
                start = 6*result.index[nid]
                return result.U[start:start+3]
            node = max(ids,key=lambda nid: np.linalg.norm(motion(nid)))
            chord = level_chord(audit.coords,result,ids)
            movements.append((label,name,z,node,*motion(node),
                              *( (chord[0],chord[1],*(chord[3]-chord[2]),chord[5]) if chord else (None,)*5 )))
    pair_rows = []
    if joint_pair and joint_pair[0] != joint_pair[1] and all(n in result.index for n in joint_pair):
        vectors = {n:result.U[6*result.index[n]:6*result.index[n]+3] for n in joint_pair}
        first, second, delta, rise, ratios = relative_movement(audit.coords,vectors,*joint_pair)
        pair_rows.append((label,first,second,rise,*delta,*(ratios if ratios is not None else (None,None))))
    report.section("Displacement, deflection and bridge movement",
        "Physical translations are reported at scale 1.000. Local transverse deflections are recovered by integrating "
        "Euler–Bernoulli curvature relative to each displaced end chord. A tension-only bar or a released transverse "
        "translation has no reported deflection in the affected direction. Joint-pair ratios describe relative bridge "
        "movement. Code displacement amplification and serviceability limits require a verified project basis.",
        table("Global nodal displacement", ("Load set","Node",*(f"{n} ({u})" for n,u in zip(DOFS,MOTION_UNITS)),
               "|U| (m)","X₀ (m)","Y₀ (m)","Z₀ (m)","Xd (m)","Yd (m)","Zd (m)"),joints,True),
        table("Reference-level movement and widest horizontal chord",
              ("Load set","Level","Z (m)","Peak joint","UX (m)","UY (m)","UZ (m)","Chord i","Chord j","ΔUX (m)","ΔUY (m)","Rotation (rad)"),movements),
        table("Selected joint-pair movement",
              ("Load set","Lower joint","Upper joint","Rise (m)","ΔUX (m)","ΔUY (m)","ΔUZ (m)","ΔUX/rise","ΔUY/rise"),pair_rows),
        table("Member transverse deflection extrema",
              ("Load set","Member","Local component","Min (m)","Min x (m)","Max (m)","Max x (m)"),deflections,True))
    if transfers:
        report.section("Area-load transfer",
                       table("Factored area-load joint contributions", ("Load set","Node",*(f"{n} ({u})" for n,u in zip(ACTIONS,FORCE_UNITS))),
                             ((label,n,*(v/1000 for v in a)) for n,a in sorted(transfers.items())),True))
    applied,reactions,residual,limit,_,assembled = audit.balance(np.asarray(origin))
    passed = bool(np.all(np.abs(residual) <= limit))
    report.section("Global equilibrium verification",
        f"{'PASS' if passed else 'CHECK REQUIRED'}. Global reference (m) {tuple(origin)}. "
        f"Component limit = {ABS:.3e} N or N·m + {REL:.3e} × sum of absolute action contributions.",
        *audit.notes,
        table("Independent action balance", ("Load set","Component","Unit","Applied","Reactions","Residual","Limit","Assembled residual"),
              ((label,n,u,a/1000,r/1000,b/1000,t/1000,assembled[i]/1000 if assembled is not None else None)
               for i,(n,u,a,r,b,t) in enumerate(zip(ACTIONS,FORCE_UNITS,applied,reactions,residual,limit)))))
    return governing, passed, audit
def moving_sections(report, key, result, snapshot):
    from core.vehicle_analysis import rail_braking_ratio

    label = load_label(key)
    ratio = rail_braking_ratio(snapshot.vehicle) if hasattr(snapshot, "vehicle") else 0.
    report.section("Moving-load analysis",
        f"{len(result.stations)} solved vehicle positions. Bounds are component-wise and may occur at different vehicle positions.",
        table("Sampled vehicle positions", ("Load set","Vehicle station (m)","Member","Local x (m)","Downward axle force (kN)",
                                            "Global FX (kN)"),
              ((label,station,mid,x,force/1000,ratio*force/1000) for station,axles in zip(result.stations,result.positions)
               for mid,x,force,_ in axles),True))
    governing = {}

    def rows(records, components, units, scales, entity, locations=None):
        for eid,(lo,hi,lo_pos,hi_pos) in sorted(records.items()):
            for i,(name,unit,scale) in enumerate(zip(components,units,scales)):
                if name.startswith("Reaction") and not snapshot.supports.get(eid,(False,)*6)[i-7]:
                    continue
                xl,xh = (array[i] for array in locations[eid]) if locations is not None else (None,None)
                row = (label,eid,name,unit,lo[i]*scale,lo_pos[i],xl,hi[i]*scale,hi_pos[i],xh)
                value, station, local = (row[4],row[5],xl) if abs(lo[i])>abs(hi[i]) else (row[7],row[8],xh)
                if name not in governing or abs(value)>abs(governing[name][2]):
                    governing[name] = (label,name,value,unit,f"{entity} {eid}",local,station)
                yield row

    columns = ("Load set","ID","Component","Unit","Minimum","Vehicle at min (m)","Local min x (m)",
               "Maximum","Vehicle at max (m)","Local max x (m)")
    report.section("Moving-load response envelopes",
        table("Member envelopes",columns,rows(result.members,CUTS,FORCE_UNITS,[.001]*6,"Member",result.member_locations),True),
        table("Joint movement and support reaction envelopes",columns,
              rows(result.nodes,("|U|",*DOFS,*(f"Reaction {name}" for name in ACTIONS),"|R| rotation"),
                   ("m",*MOTION_UNITS,*FORCE_UNITS,"rad"),[1]*7+[.001]*6+[1],"Joint"),True),
        "The moving-load solver checks each position before accepting the envelope. Concurrent global balance vectors "
        "and deformed shapes require a saved position-specific solve.")
    return governing


def validation_sections(report, validations, solver):
    if not validations:
        report.section("Independent solver validation", "No validation has been executed in this session. Run Independent Solver Validation to include evidence.")
    checks, cases, refinement, invalid = [], [], [], []
    for run in validations:
        if run.get("software",{}).get("solver_sha256") != solver:
            continue
        op = run["operation"]
        checks.append((op,run.get("tolerance_status"),run.get("tolerance_source"),
                       run.get("load_multiplier"),run.get("summary")))
        for bench in run["benchmarks"]:
            config = dict(bench["configuration"], reference_method=bench.get("method"))
            if "error" in bench:
                cases.append((op,config,bench["error"],None,None,None,None,None,None,None,None,"FAIL"))
            for row in bench["rows"]:
                cases.append((op,config,row["name"],UNITS[row["category"]],row["reference"],row["solver"],
                              row["absolute_error"],row["relative_percent"],row["absolute_tolerance"],100*row["relative_tolerance"],row["limit"],row["status"]))
        refinement.extend((run.get("refinement_method"),row) for row in run["refinement"])
        invalid.extend(run["invalid_models"])
    if checks:
        report.section("Independent solver validation",
            "These benchmark checks apply to the solver fixtures. Validation of the analytical bridge model requires its own evidence.",
            table("Benchmark runs",("Operation","Tolerance status","Source","Load multiplier","Outcome"),checks),
            table("Benchmark comparisons",("Operation","Fixture and assumptions","Measurement","Unit","Reference","Solver",
                 "Absolute error","Relative error (%)","Absolute tolerance","Relative tolerance (%)","Applied limit","Status"),cases,True),
            table("Invalid model benchmarks",("Defect","Expected","Actual","Diagnostic","Status"),
                 ([row[k] for k in ("defect","expected","actual","diagnostic","status")] for row in invalid),True))
    elif validations:
        report.section("Independent solver validation", "Recorded validation runs refer to a different solver fingerprint.")
    report.section("Refinement and convergence",
        table("Recorded fixture refinement",("Method","Evidence"),refinement,True) if refinement
        else "No matching refinement study was executed. Convergence has not been established.",
        "The independent workspace's refinement evidence applies to benchmark fixtures." if refinement else "")
    return checks, cases


def build_report(model, key, run, record, status_by_key, validations, tolerance, origin, custom_levels, project, joint_pair=None):
    if record:
        status = "CURRENT"
    elif run:
        status = "STALE" if run.status == "CURRENT" else run.status
    else:
        status = "NOT ANALYZED"
    report = Report(status)
    report.cover = (project.get("name") or "Active analytical model", load_label(key),
                    f"Analysis run {run.id}" if run else "Analysis run unavailable")
    last = model.model_check_history.get("last_success",{})
    result, snapshot, transfers = record or (None,None,{})
    solver = run.solver if run else solver_version()
    report.section("Project and analysis identification",
        table("Traceability",("Field","Recorded value"),(
            ("Project",project.get("name") or "Not specified"),("Description",project.get("description") or "Not specified"),
            ("Design site", model.project_metadata.get("design_site") or "Not specified"),
            ("Deck use", model.project_metadata.get("deck_use") or "Not specified"),
            ("Seismic ground type", model.project_metadata.get("seismic_ground_type") or "Not specified"),
            ("Seismic ground type basis", model.project_metadata.get("seismic_ground_type_basis") or "Not specified"),
            ("Model",project.get("model") or "Live analytical frame"),("Project ID",project.get("id") or "Not specified"),
            ("Project file",project.get("path") or "Unsaved"),
            ("Report ID",report.id),("Generated",report.created),
            ("Selected load set",load_label(key)),("Run ID",run.id if run else None),
            ("Analysis started",run.started if run else None),("Analysis completed",run.ended if run else None),
            ("Application","Bridge Dashboard 1.1"),("Solver",SOLVER_FILE.name),("Solver SHA-256",solver),
            ("Current model revision",model.revision),("Run model revision",run.revision if run else None),
            ("Analysis fingerprint",run.stamp if run else None),("Last successful analysis on file",last or None),("Status",status),("Run diagnostic",run.reason if run else None),
        )),
        "Review the active model and rerun analysis to obtain a current results report." if not record else "")
    report.section("Structural model, assumptions and units",
        f"{len(model.nodes)} nodes, {len(model.members)} members and "
        f"{sum(any(flags) for flags in model.supports.values())} restrained joints. "
        "Analytical 3D member-and-joint frame, global Z vertical. The solver uses SI N, m, Pa, kg and radians. "
        "Report forces and moments use kN and kN·m. Local x is i to j and β rotates the local section axes.",
        "The analytical section data contain area, second moments and torsional constant. "
        "Physical section dimensions are unavailable in the analytical model. Realistic render meshes are presentation geometry.",
        *named_model_tables(model))
    report.section("Applied loads, load cases and combinations",
        "Source data and factors are recorded as entered. The applied load rows are the final factored solver input.",
        *load_tables(model,snapshot,key,status_by_key))
    report.section("Engineering references and applicability",
        "Analysis uses the implemented direct stiffness formulation. Load sources and adopted provisions, when supplied, "
        "are listed alongside the load definitions and combinations. User-entered references require verification against "
        "the adopted bridge design basis. NSCP 2015 is referenced by the project for model guidance. This report documents "
        "the implemented diagnostics and does not establish NSCP 2015 design compliance. "
        "Independent reference results and assumptions are identified in the benchmark evidence.")
    report.section("Solution methodology",
        "Geometrically linear 3D frame formulation with six degrees of freedom per joint. Tension-only bars use a load-specific unilateral active set.  The solver transforms local member "
        "stiffness and consistent loads into global axes, condenses released member DOFs, imposes the recorded "
        "nodal restraints, and solves the sparse reduced system Kff uf = Ff. Reactions are recovered from R = K u − F. "
        "Zero-stiffness unloaded DOFs are omitted by the solver. Thermal input is applied as initial member strain. "
        "Moving loads use separate static solves at sampled positions. This report covers static and moving results. "
        "The solver does not perform geometric nonlinearity, cable sag or buckling design checks.")
    governing, balance = {}, None
    if record:
        if hasattr(snapshot,"vehicle"):
            governing = moving_sections(report,key,result,snapshot)
        else:
            governing,balance,audit = static_sections(report,key,result,snapshot,transfers,origin,custom_levels,joint_pair)
            from rendering.calculation_report_figures import member_figures, structure_figures
            report.figures = [(f"{load_label(key)} ? {caption}", graphic)
                              for caption,graphic in [*structure_figures(audit),*member_figures(audit,governing)]]
    if governing:
        report.section("Governing response by component",
            "Largest absolute magnitudes retain their original signs. Governing values refer to the selected solved load set.",
            table("Governing response",("Load set","Component","Signed value","Unit","Entity","Local x (m)","Vehicle station (m)"),
                  governing.values()))
    _,cases = validation_sections(report,validations,solver)
    findings = inspect_model(model,tolerance,numerical=True) + catalog_findings(model)
    if snapshot is not None:
        existing = set(findings)
        findings.extend(f for f in inspect_model(snapshot,tolerance,numerical=True) if f not in existing)
    report.section("Supports and model checks",
        f"Duplicate joint tolerance {tolerance:.3e} m. Diagnostics are generated using the same model checks as the dashboard.",
        table("Diagnostic findings",("Severity","Check","Finding"),
              (({"ERROR":"Critical","WARNING":"Warning","PASS":"Informational","NOT VERIFIED":"Informational / unverified"}.get(f.severity,f.severity),
                f.area,f.message) for f in findings),True))
    interpretation = []
    for key in ("N","Vy","Vz","My","Mz","T","|U|"):
        if key in governing:
            label,name,value,unit,entity,loc,station = governing[key]
            interpretation.append(f"{name} governs at {entity} under {label} with {value:.3f} {unit}" +
                                  (f" at member station {loc:.3f} m" if loc is not None else "") +
                                  (f" at vehicle station {station:.3f} m" if station is not None else "") + ".")
    if balance is not None:
        interpretation.append("Independent global equilibrium passed." if balance else
                              "Independent global equilibrium requires review before relying on these results.")
    if cases:
        interpretation.append(f"Independent benchmark comparison statuses include "
                              f"{sum(row[-1]=='PASS' for row in cases)} pass and {sum(row[-1]=='FAIL' for row in cases)} fail.")
    outstanding = sum(f.severity in ("WARNING","ERROR","NOT VERIFIED") for f in findings)
    if outstanding:
        interpretation.append(f"Review the {outstanding} critical, warning or unverified diagnostics before interpreting the reported values.")
    report.section("Engineering interpretation", *(interpretation or ["A current solved response is required to interpret structural demand."]))
    report.section("Member design and capacity", CAPACITY)
    return report
