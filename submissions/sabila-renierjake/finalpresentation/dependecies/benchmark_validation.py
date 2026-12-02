"""Week 2 independent regression benchmarks for HOWRAH_R03.

No bridge assignments/CSV inputs are loaded or changed. Reference beam values
are elementary Euler-Bernoulli closed forms; portal reference is a separately
implemented planar (UX,UZ,-RY) Euler-Bernoulli stiffness derivation with fixed
bases, not the application's 3D element/assembly/solve functions.
"""
from __future__ import annotations
import csv
import io
import json
import math
from pathlib import Path
import zipfile
import numpy as np

E, G, A, I, J, DENSITY = 200e9, 77e9, 0.01, 8e-5, 1e-5, 7850.0
REL_TOL = 1e-7
ABS_TOL = {"N": 1e-5, "N.m": 1e-5, "m": 1e-10, "rad": 1e-10, "dimensionless": 1e-10}


def make_case(nodes, edges, supports, nodal_loads, name):
    model = {"nodes": nodes, "members": [
        {"id": k, "i": i, "j": j, "group": "BENCH", "section_id": "SEC",
         "material_id": "MAT", "length": math.dist(nodes[i], nodes[j])}
        for k, (i, j) in enumerate(edges, 1)],
        "supports": [{"node_id": nid, "restraint": "BENCH", "status": "BENCH"} for nid in supports],
        "node_status": {nid: "BENCH" for nid in nodes}, "metadata": {}}
    data = {"materials": {"MAT": {"E_MPa": E/1e6, "G_MPa": G/1e6,
            "density_kg_m3": DENSITY}},
        "sections": {"SEC": {"A_mm2": A*1e6, "Iy_mm4": I*1e12,
            "Iz_mm4": I*1e12, "J_mm4": J*1e12}},
        "group_assignments": {"BENCH": {"material_id": "MAT", "section_id": "SEC",
            "element_type": "FRAME", "beta_deg": 0, "release_i": "000000",
            "release_j": "000000"}},
        "support_restraints": {str(n): mask for n, mask in supports.items()},
        "load_cases": [{"id": 1, "name": name, "self_weight_factor": 0.0,
            "nodal_loads": nodal_loads, "uniform_member_loads": [], "point_member_loads": []}],
        "combinations": [], "member_overrides": {}, "support_springs": {}}
    return model, data


def _get(result, nid, dof, kind="U"):
    a = result["U"] if kind == "U" else result["reactions"]
    return float(a[6 * result["index"][nid] + dof])


def _end(result, member_id, component):
    return float(next(x for x in result["member_results"] if x["member_id"] == member_id)
                 ["end_forces_local"][component])


def _reference_portal(nodes, edges, supports, loads):
    """Independent 2D Euler-Bernoulli frame reference via cubic Hermite bending.

    Uses 3 planar DOFs/node (UX, UZ, theta about -Y), direction cosines and
    conventional [EA/L, 12EI/L^3, 6EI/L^2, 4EI/L] energy Hessian.
    Never imports/calls the production stiffness or transformation functions.
    Returns local planar end actions [axial_i, shear_i, moment_i, ...].
    """
    ids = sorted(nodes); idx = {n:k for k,n in enumerate(ids)}
    K = np.zeros((3*len(ids), 3*len(ids))); F = np.zeros(len(K))
    records = []
    for mid, (ni, nj) in enumerate(edges, 1):
        x1, _, z1 = nodes[ni]; x2, _, z2 = nodes[nj]
        dx, dz = x2-x1, z2-z1; L = math.hypot(dx,dz)
        c, s = dx/L, dz/L
        # local q = [axial along (c,s), transverse along (-s,c), theta]
        rot = np.array([[c,s,0],[-s,c,0],[0,0,1]], float)
        T = np.zeros((6,6)); T[:3,:3] = rot; T[3:,3:] = rot
        ka, kb = E*A/L, E*I/L**3
        kl = np.array([
            [ka,0,0,-ka,0,0],
            [0,12*kb,6*L*kb,0,-12*kb,6*L*kb],
            [0,6*L*kb,4*L*L*kb,0,-6*L*kb,2*L*L*kb],
            [-ka,0,0,ka,0,0],
            [0,-12*kb,-6*L*kb,0,12*kb,-6*L*kb],
            [0,6*L*kb,2*L*L*kb,0,-6*L*kb,4*L*L*kb]], float)
        d = np.array([3*idx[ni],3*idx[ni]+1,3*idx[ni]+2,
                      3*idx[nj],3*idx[nj]+1,3*idx[nj]+2])
        K[np.ix_(d,d)] += T.T @ kl @ T
        records.append((mid,d,T,kl))
    for load in loads:
        i = idx[load["node_id"]]
        F[3*i] += load.get("fx_N",0)
        F[3*i+1] += load.get("fz_N",0)
        F[3*i+2] -= load.get("my_Nm",0)
    fixed = []
    for nid, mask in supports.items():
        for j, dof in enumerate((0,2,4)):
            if mask[dof]: fixed.append(3*idx[nid]+j)
    free = np.array([i for i in range(len(K)) if i not in fixed])
    U = np.zeros(len(K)); U[free] = np.linalg.solve(K[np.ix_(free,free)], F[free])
    R = K@U-F
    forces = {mid: kl@T@U[d] for mid,d,T,kl in records}
    return U.reshape(-1,3), R.reshape(-1,3), forces, idx


def _comparison(rows, benchmark, label, expected, computed, unit, method):
    expected, computed = float(expected), float(computed)
    err = abs(computed-expected)
    atol = ABS_TOL[unit]
    tolerance = atol + REL_TOL*abs(expected)
    relative = err/abs(expected) if abs(expected) > atol else None
    rows.append({"benchmark":benchmark, "parameter":label, "unit":unit,
       "reference":expected,"computed":computed,"absolute_error":err,
       "relative_error":relative,"absolute_tolerance":atol,
       "relative_tolerance":REL_TOL,"allowed_absolute_error":tolerance,
       "status":"PASS" if math.isfinite(err) and err<=tolerance else "FAIL",
       "reference_method":method})


def _equilibrium(rows, case, result, scale_force, scale_moment):
    for j,axis in enumerate("XYZ"):
        _comparison(rows, case, "Force equilibrium "+axis, 0,
                    result["sum_force_N"][j], "N", "Sigma F = 0")
        _comparison(rows, case, "Moment equilibrium "+axis, 0,
                    result["sum_moment_Nm"][j], "N.m", "Sigma M_origin = 0")
    _comparison(rows,case,"Linear solve relative residual",0,
                result["solve_relative_residual"],"dimensionless","||Kff u - Ff|| / max(||Ff||, 1)")


def _run_beam(solver, rows, kind):
    if kind == "simply_supported":
        L, P = 6.0, 12000.0
        nodes = {1:(0.,0.,0.),2:(L/2,0.,0.),3:(L,0.,0.)}
        edges=[(1,2),(2,3)]
        supports={1:[True,True,True,True,False,False],
                  3:[False,True,True,False,False,False]}
        load=[{"node_id":2,"fz_N":-P}]
        method="Simple-beam statics and Euler-Bernoulli: R=P/2, Mmax=PL/4, delta=-PL^3/(48EI)"
        model,data=make_case(nodes,edges,supports,load,"Simply supported central point load")
        r=solver.analyze(model,data,{"id":1,"kind":"case"})
        name="Simply supported beam"
        for nid in (1,3): _comparison(rows,name,f"Rz at node {nid}",P/2,_get(r,nid,2,"R"),"N",method)
        _comparison(rows,name,"Midspan UZ node 2",-P*L**3/(48*E*I),_get(r,2,2),"m",method)
        # Local member actions for downward central nodal load: shear +P/2 at
        # left i, -P/2 at left j; moment at left j = -PL/4 about +Y.
        for mid in (1,2):
            _comparison(rows,name,f"Member {mid} |Vz_i|",P/2,abs(_end(r,mid,2)),"N",method)
            _comparison(rows,name,f"Member {mid} |Vz_j|",P/2,abs(_end(r,mid,8)),"N",method)
        for mid,comp in ((1,10),(2,4)):
            _comparison(rows,name,f"Member {mid} midspan |My|",P*L/4,abs(_end(r,mid,comp)),"N.m",method)
        _equilibrium(rows,name,r,P,P*L)
    else:
        L,P=3.0,5000.0
        nodes={1:(0.,0.,0.),2:(L,0.,0.)}; edges=[(1,2)]
        supports={1:[True]*6}; load=[{"node_id":2,"fz_N":-P}]
        model,data=make_case(nodes,edges,supports,load,"Cantilever tip point load")
        r=solver.analyze(model,data,{"id":1,"kind":"case"})
        name="Cantilever beam"
        method="Cantilever free-body and Euler-Bernoulli: R=P, M=-PL about Y, w=-PL^3/(3EI), theta_Y=+PL^2/(2EI)"
        for label,expect,actual,unit in [
            ("Fixed Rz",P,_get(r,1,2,"R"),"N"),
            ("Fixed My",-P*L,_get(r,1,4,"R"),"N.m"),
            ("Tip UZ",-P*L**3/(3*E*I),_get(r,2,2),"m"),
            ("Tip RY",P*L**2/(2*E*I),_get(r,2,4),"rad"),
            ("Member 1 Vz_i",P,_end(r,1,2),"N"),
            ("Member 1 My_i",-P*L,_end(r,1,4),"N.m"),
            ("Member 1 Vz_j",-P,_end(r,1,8),"N"),
            ("Member 1 My_j",0,_end(r,1,10),"N.m")]:
            _comparison(rows,name,label,expect,actual,unit,method)
        _equilibrium(rows,name,r,P,P*L)
    return model,data,r


def _run_portal(solver,rows):
    nodes={1:(0.,0.,0.),2:(0.,0.,3.),3:(4.,0.,3.),4:(4.,0.,0.)}
    edges=[(1,2),(2,3),(4,3)]
    supports={1:[True]*6,4:[True]*6}
    loads=[{"node_id":2,"fx_N":8000.}, {"node_id":3,"fz_N":-3000.}]
    model,data=make_case(nodes,edges,supports,loads,"Fixed-base planar portal")
    r=solver.analyze(model,data,{"id":1,"kind":"case"})
    u,react,forces,idx=_reference_portal(nodes,edges,supports,loads)
    name="Portal frame"
    method="Independent planar 3-DOF Euler-Bernoulli/Hermite energy stiffness assembly, fixed-base matrix solve (not production 3D solver)"
    for nid in (1,4):
        for dof,pi,unit,letter in ((0,0,"N","Fx"),(2,1,"N","Fz"),(4,2,"N.m","My")):
            expect=react[idx[nid],pi] * (-1 if dof==4 else 1)
            _comparison(rows,name,f"Base {nid} reaction {letter}",expect,_get(r,nid,dof,"R"),unit,method)
    for nid in (2,3):
        for dof,pi,unit,letter in ((0,0,"m","UX"),(2,1,"m","UZ"),(4,2,"rad","RY")):
            expect=u[idx[nid],pi] * (-1 if dof==4 else 1)
            _comparison(rows,name,f"Node {nid} {letter}",expect,_get(r,nid,dof),unit,method)
    # 2D end actions are axial, transverse, moment about -Y. Compare
    # global end-action vectors by mapping planar local actions to 3D global;
    # robust to the production 3D local-axis orientation for columns.
    for mid,(ni,nj) in enumerate(edges,1):
        x1,_,z1=nodes[ni]; x2,_,z2=nodes[nj]
        dx,dz=x2-x1,z2-z1; L=math.hypot(dx,dz); c,s=dx/L,dz/L
        local=forces[mid]
        for k,nid in enumerate((ni,nj)):
            axial,shear,moment=local[3*k:3*k+3]
            # reference global nodal action at member end
            fX=c*axial-s*shear; fZ=s*axial+c*shear; my=-moment
            e=next(e for e in r["elements"] if e["id"]==mid)
            fend=next(m["end_forces_local"] for m in r["member_results"] if m["member_id"]==mid)
            global_force=e["T"].T@np.asarray(fend)
            for letter,component,expected,unit in (("FX",0,fX,"N"),("FZ",2,fZ,"N"),("MY",4,my,"N.m")):
                _comparison(rows,name,f"Member {mid} end {k+1} global {letter}",expected,
                            global_force[6*k+component],unit,method)
    _equilibrium(rows,name,r,8000,32000)
    return model,data,r


def _negative_tests(solver,rows):
    name="Invalid-model checks"
    nodes={1:(0.,0.,0.),2:(3.,0.,0.)}
    base_support={1:[True]*6}
    def check(label,model,data,expected_exception):
        try:
            solver.analyze(model,data,{"id":1,"kind":"case"})
        except expected_exception as exc:
            rows.append({"benchmark":name,"parameter":label,"unit":"behavior","reference":"reject",
               "computed":type(exc).__name__+": "+str(exc),"absolute_error":"",
               "relative_error":"","absolute_tolerance":"","relative_tolerance":"",
               "allowed_absolute_error":"","status":"PASS",
               "reference_method":"Expected explicit invalid-model rejection"})
        except Exception as exc:
            rows.append({"benchmark":name,"parameter":label,"unit":"behavior","reference":"reject",
               "computed":type(exc).__name__+": "+str(exc),"absolute_error":"",
               "relative_error":"","absolute_tolerance":"","relative_tolerance":"",
               "allowed_absolute_error":"","status":"FAIL",
               "reference_method":"Wrong exception category"})
        else:
            rows.append({"benchmark":name,"parameter":label,"unit":"behavior","reference":"reject",
               "computed":"accepted","absolute_error":"","relative_error":"",
               "absolute_tolerance":"","relative_tolerance":"","allowed_absolute_error":"",
               "status":"FAIL","reference_method":"Expected explicit invalid-model rejection"})
    def case(): return make_case(nodes,[(1,2)],base_support,[{"node_id":2,"fz_N":-1000}],"negative")
    m,d=case(); d["support_restraints"]={"1":[False]*6}; check("Insufficient restraints",m,d,(RuntimeError,ValueError))
    m,d=case(); m["nodes"][2]=(0.,0.,0.); check("Zero-length element",m,d,(ValueError,))
    m,d=case(); d["materials"]["MAT"]["E_MPa"]=0; check("Nonpositive E",m,d,(ValueError,))
    m,d=case(); d["materials"]["MAT"]["E_MPa"]=float('nan'); check("Nonfinite E",m,d,(ValueError,))
    m,d=case(); d["sections"]["SEC"]["A_mm2"]=0; check("Nonpositive area",m,d,(ValueError,))
    m,d=case(); d["sections"]["SEC"]["Iy_mm4"]=-1; check("Negative inertia",m,d,(ValueError,))
    m,d=case(); d["support_restraints"]={"1":[True,True,True,False,False,False]}
    check("Singular rotation mechanism",m,d,(RuntimeError,ValueError))


def _export_integrity(solver,rows,fixture,outdir):
    name="CSV end-force export integrity"
    model,data,r=fixture
    solver.enrich_analysis_result_for_reporting(r,model,data)
    path=outdir/"sample_member_force_export.zip"
    solver.export_results_csv_bundle(r,path)
    with zipfile.ZipFile(path) as z:
        with z.open("member_end_forces.csv") as f:
            reader=csv.DictReader(io.TextIOWrapper(f,encoding="utf-8-sig"))
            observed={int(row["member_id"]):row for row in reader}
    for m in r["member_results"]:
        for j,key in enumerate(solver.END_FORCE_NAMES):
            stored=float(m["end_forces_local"][j]); raw=observed[m["member_id"]][key]
            try: actual=float(raw)
            except (TypeError,ValueError): actual=float('nan')
            _comparison(rows,name,f"Member {m['member_id']} {key}",stored,actual,
                "N" if j%6 in (0,1,2) else "N.m",
                "Exact 12-vector value from analyze()['member_results'][...]['end_forces_local']")
    return path


def run(solver, output_dir: Path):
    output_dir=Path(output_dir).resolve(); output_dir.mkdir(parents=True,exist_ok=True)
    rows=[]; models=[]
    for kind in ("simply_supported","cantilever"):
        models.append(_run_beam(solver,rows,kind))
    models.append(_run_portal(solver,rows))
    _negative_tests(solver,rows)
    _export_integrity(solver,rows,models[0],output_dir)
    fields=["benchmark","parameter","unit","reference","computed","absolute_error",
            "relative_error","absolute_tolerance","relative_tolerance",
            "allowed_absolute_error","status","reference_method"]
    with (output_dir/"benchmark_comparisons.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
    bnames=["Simply supported beam","Cantilever beam","Portal frame","Invalid-model checks","CSV end-force export integrity"]
    counts={n:{"PASS":sum(r["status"]=="PASS" for r in rows if r["benchmark"]==n),
               "FAIL":sum(r["status"]=="FAIL" for r in rows if r["benchmark"]==n)} for n in bnames}
    details=[
        "BENCHMARK 1: Simply supported beam: nodes x=0,3,6 m. Two FRAME elements; pin at node 1 (UX UY UZ RX fixed), roller at node 3 (UY UZ fixed). Downward point load 12,000 N at midspan node 2. Both beam elements are unreleased; rotations are freely continuous at supports and midspan. Reference statics Rz=P/2, |V|=P/2, |Mmid|=PL/4 and wmid=-PL^3/(48 E Iy).",
        "BENCHMARK 2: Cantilever beam: length 3 m; fully fixed at node 1; node 2 free; downward tip force 5,000 N. Reference Rz=P, My=-PL, wtip=-PL^3/(3 E Iy), RYtip=+PL^2/(2 E Iy).",
        "BENCHMARK 3: Portal frame in global X-Z plane: nodes (X,Z)=(0,0),(0,3),(4,3),(4,0) m; fixed bases nodes 1,4. Three unreleased FRAME elements, horizontal +8,000 N at top left node 2, vertical -3,000 N at top right node 3. Reference: independently coded 2D planar Euler-Bernoulli frame (3 DOFs/node, Hermite interpolation, classical strain-energy Hessian and coordinate rotations); compare support reactions, nodal UX/UZ/RY, and global-coordinate recovered member end actions.",
        "MATERIAL/SECTION IN ALL BENCHMARKS: E=200 GPa, G=77 GPa, rho=7850 kg/m^3, A=0.01 m^2, Iy=Iz=8e-5 m^4, J=1e-5 m^4. Self-weight=0. All loads in N and N.m, displacements m, rotations rad; linear small-displacement Euler-Bernoulli formulation.",
        "TOLERANCES: pass iff |computed-reference| <= 1e-7*|reference| + absolute floor: 1e-5 N, 1e-5 N.m, 1e-10 m, 1e-10 rad. Relative error is suppressed when |reference| <= absolute floor. Equilibrium residuals compare to 0 using corresponding absolute floor. Numerical solve residual limit 1e-10 absolute (dimensionless).",
        "SIGN CONVENTIONS: external force +X,+Y,+Z; moment right-hand positive. Local exported force vector order: N_i,Vy_i,Vz_i,T_i,My_i,Mz_i,N_j,Vy_j,Vz_j,T_j,My_j,Mz_j. CSV values remain N and N.m, not kN. Benchmark member forces are element end actions, not an in-span maximum-moment diagram.",
        "LIMITATIONS: Euler-Bernoulli linear first-order frame/truss; no shear deformation, geometric nonlinearity, P-Delta, nonlinear supports, member capacity, fatigue or actual bridge verification. Portal reference is an independent planar stiffness derivation, not an external published solution; it shares Euler-Bernoulli modeling assumptions with the production solver. Symmetric/ill-conditioned mechanisms can evade the solver's diagonal-based inactive-DOF filter or its sparse singularity warning. Equilibrium via assembled equivalent nodal loads is a numerical closure check, not an external distributed-load resultant audit. Some load/section/geometric problems may need separate checks. GUI launch/display depends on desktop/Tk environment."
    ]
    lines=["HOWRAH_R03 — WEEK 2 SOLVER VALIDATION REPORT","="*90,
           "Generated from fresh actual solver calls; no Howrah model CSV/assignment modifications.",
           "Overall status: "+("PASS" if all(r["status"]=="PASS" for r in rows) else "FAIL"),
           "Results: "+str(sum(r["status"]=="PASS" for r in rows))+" PASS; "+str(sum(r["status"]=="FAIL" for r in rows))+" FAIL",""]
    lines+=details+["","SUMMARY"]
    for n,v in counts.items(): lines.append(f"{n}: {v['PASS']} PASS, {v['FAIL']} FAIL")
    lines.extend(["","FULL NUMERICAL COMPARISONS (SI)","-"*90])
    for r in rows:
        lines.append(f"{r['benchmark']} | {r['parameter']} | ref={r['reference']} | computed={r['computed']} | "
                     f"absolute_error={r['absolute_error']} | relative_error={r['relative_error']} | "
                     f"tolerance={r['allowed_absolute_error']} | {r['unit']} | {r['status']}")
    (output_dir/"week2_validation_report.txt").write_text("\n".join(lines)+"\n",encoding="utf-8")
    (output_dir/"benchmark_summary.json").write_text(json.dumps({"version":"HOWRAH_R03",
           "overall":"PASS" if all(r["status"]=="PASS" for r in rows) else "FAIL",
           "counts":counts,"number_of_comparisons":len(rows),"limitations":details[-1]},indent=2),encoding="utf-8")
    print("WEEK 2 VALIDATION:",counts)
    print("Report directory:", output_dir)
    return 0 if all(r["status"]=="PASS" for r in rows) else 1
