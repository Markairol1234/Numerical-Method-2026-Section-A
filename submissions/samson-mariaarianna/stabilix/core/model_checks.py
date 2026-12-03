"""Structural preflight and deterministic analysis identity."""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from numbers import Real
from zipfile import BadZipFile

import numpy as np
from scipy.spatial import cKDTree

from core.response_verification import finite_numbers, model_input_checks
from core.structural_model import DEFAULT_MATERIAL, DEFAULT_SECTION, DOF_NAMES


@dataclass(frozen=True)
class Finding:
    severity: str
    area: str
    message: str


def fingerprint(model, mode="static", options=None):
    data = model.to_dict()
    data.pop("model_check_history", None)
    data.pop("project_metadata", None)
    data["legacy_area_loads"] = getattr(model,"area_loads",{})
    data["thermal_strains"] = getattr(model,"thermal_strains",{})
    data["legacy_self_weight"] = (model.self_weight_active, model.self_weight_multiplier,
                                  sorted((key,repr(value)) for key,value in model.self_weight_info.items()))
    return sha256(json.dumps([mode,options,data],sort_keys=True,separators=(",",":"),
                             default=lambda item:item.tolist()).encode()).hexdigest()


def flags_ok(flags):
    return isinstance(flags,(tuple,list)) and len(flags)==6 and all(
        isinstance(flag,(Real,np.bool_)) and flag in (0,1) for flag in flags)


def support_kind(flags):
    if not flags_ok(flags):
        return "Invalid flags"
    pattern = tuple(flags)
    if pattern == (1,)*6:
        return "Fixed"
    if pattern == (1,1,1,0,0,0):
        return "Pinned"
    if not any(pattern):
        return "Free"
    if sum(pattern[:3])==1 and not any(pattern[3:]):
        return "Single directional restraint / roller idealization"
    return "Custom"


def release_kind(flags):
    if not flags_ok(flags):
        return "Invalid flags"
    if not any(flags):
        return "Continuous end"
    if tuple(flags) == (0,0,0,1,1,1):
        return "Pinned end"
    return "Custom releases"


def safe_aliases(model):
    """Propose canonical references only when case/whitespace identifies one existing entry."""
    choices = []
    for mid,m in model.members.items():
        for key, library in (("material", model.materials), ("section",model.sections)):
            original = getattr(m,key)
            if not isinstance(original,str) or not original.strip() or original in library:
                continue
            matches = [name for name in library if name.strip().casefold()==original.strip().casefold()]
            if len(matches)==1:
                choices.append((mid,key,original,matches[0]))
    return choices


def inspect_model(model, tolerance=1e-5, numerical=True):
    findings = []
    def add(level,area,message):
        findings.append(Finding(level,area,message))
    for nid,flags in model.supports.items():
        if nid not in model.nodes or not flags_ok(flags):
            add("ERROR","Support",f"Joint {nid}: expected an existing joint and six binary global restraint flags; found {flags!r}.")
        elif not any(flags):
            add("WARNING","Support",f"Joint {nid}: all six DOFs are free. Confirm this support is intentionally inactive.")
    incidence = {n:[] for n in model.nodes}
    endpoints = set()
    for mid,m in model.members.items():
        for name,library in (("material",model.materials),("section",model.sections)):
            reference = getattr(m,name)
            if not isinstance(reference,str) or reference not in library:
                add("ERROR","Properties",f"Member {mid}: {name} reference {reference!r} is missing from the project properties.")
        if m.material == DEFAULT_MATERIAL or m.section == DEFAULT_SECTION:
            add("WARNING","Properties",f"Member {mid} uses a placeholder material or section; assign project properties for static analysis.")
        if m.behavior not in ("frame","pin_ended","tension_only"):
            add("ERROR","Behavior",f"Member {mid}: unsupported behavior {m.behavior!r}.")
        if m.behavior=="tension_only" and any((*m.releases_i,*m.releases_j)):
            add("ERROR","Behavior",f"Member {mid}: tension-only axial bars cannot have custom end releases.")
        if not flags_ok(m.releases_i) or not flags_ok(m.releases_j):
            add("ERROR","Releases",f"Member {mid} I {m.node_i} / J {m.node_j}: each end requires six binary local flags, 1 = released.")
        elif all(m.releases_i) or all(m.releases_j):
            add("WARNING","Releases",f"Member {mid} I {m.node_i} / J {m.node_j}: fully released end. Review transfer and stability.")
        if not all(n in incidence for n in (m.node_i,m.node_j)):
            add("ERROR","Connectivity",f"Member {mid}: missing endpoint at I {m.node_i} or J {m.node_j}.")
            continue
        for n in (m.node_i,m.node_j):
            incidence[n].append(mid)
        pair = tuple(sorted((m.node_i,m.node_j)))
        if pair in endpoints:
            add("WARNING","Connectivity",f"Member {mid}: shared endpoint pair {pair}; verify intentional parallel members.")
        endpoints.add(pair)
        length = np.linalg.norm(np.subtract(model.nodes[m.node_i].coords(),model.nodes[m.node_j].coords()))
        if not np.isfinite(length) or length <= tolerance:
            add("ERROR","Geometry",f"Member {mid}, I {m.node_i} / J {m.node_j}: length {length:.6g} m, tolerance {tolerance:.6g} m.")
    ids = sorted(model.nodes)
    coordinates = np.asarray([model.nodes[n].coords() for n in ids]).reshape(-1,3)
    if not np.isfinite(coordinates).all():
        add("ERROR","Geometry","Nonfinite coordinates at " + ", ".join(str(n) for n,p in zip(ids,coordinates) if not np.isfinite(p).all()))
    elif ids:
        for i,j in sorted(cKDTree(coordinates).query_pairs(tolerance)):
            a,b = ids[i],ids[j]
            add("WARNING","Geometry",f"Joints {a} {tuple(coordinates[i].tolist())} and {b} {tuple(coordinates[j].tolist())}: "
                f"{np.linalg.norm(coordinates[i]-coordinates[j]):.6g} m apart. Members {incidence[a]} / {incidence[b]}. Confirm incidence before merging.")
    components, issues = model_input_checks(model)
    for issue in issues:
        add("WARNING" if " is isolated." in issue else "ERROR","Recorded inputs",issue)
    if components>1:
        add("WARNING","Connectivity",f"{components} connected components including isolated joints. Review independently supported systems.")
    for nid,load in model.nodal_loads.items():
        if not isinstance(load,(tuple,list,np.ndarray)) or not finite_numbers(load) or np.shape(load)!=(6,):
            add("ERROR","Loads",f"Joint {nid}: expected six finite global load components.")
    if model.area_loads:
        add("NOT VERIFIED","Loads","Direct area loads require conversion in Load Assignment before static analysis.")
    if not findings:
        add("PASS","Recorded inputs","Connectivity, restraints, release flags, and assigned properties pass input checks.")
    if numerical and not any(issue.severity=="ERROR" for issue in findings):
        findings.extend(stability(model))
    return findings


@lru_cache(maxsize=4)
def _catalog_properties(material_version, section_version):
    from core.materials_sections_lib import load_materials,load_sections

    return load_materials(),load_sections()


def catalog_findings(model):
    from core.materials_sections_lib import MATERIALS_XLSX, SECTIONS_XLSX

    try:
        materials, sections = _catalog_properties(MATERIALS_XLSX.stat().st_mtime_ns,
                                                 SECTIONS_XLSX.stat().st_mtime_ns)
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        return [Finding("NOT VERIFIED","Excel libraries",f"Workbook comparison unavailable: {error}.")]
    findings = []
    for key,library,project,attributes in (
        ("material",materials,model.materials,("E","G","density")),
        ("section",sections,model.sections,("A","Iy","Iz","J"))):
        used = {}
        for member in model.members.values():
            name = getattr(member,key)
            if isinstance(name,str):
                used.setdefault(name,[]).append(member.id)
        matches = 0
        for name, members in sorted(used.items()):
            if name not in project:
                continue
            if name not in library:
                findings.append(Finding("NOT VERIFIED","Excel libraries",f"{key.title()} {name!r}, {len(members)} member(s) including {members[:8]}: project input with no matching workbook row."))
                continue
            mismatch = [column for column in attributes if not finite_numbers(getattr(project[name],column)) or
                        not np.isclose(getattr(library[name],column),getattr(project[name],column),rtol=1e-8,atol=0.)]
            if mismatch:
                findings.append(Finding("WARNING","Excel libraries",f"{key.title()} {name!r} differs from its workbook in {', '.join(mismatch)}. Members {members[:8]} ({len(members)} total). Review any intentional overrides."))
            else:
                matches += len(members)
        if matches:
            findings.append(Finding("PASS","Excel libraries",f"{key.title()} properties match the workbook for {matches} assigned members."))
    return findings


def stability(model):
    """Inspect restrained stiffness using the solver assembly, without changing its solve."""
    from scipy.sparse import diags
    from scipy.sparse.linalg import ArpackError, LinearOperator, eigsh, onenormest, splu
    from analysis.frame3d_adapter import _load_solver, build_solver_input

    def report(level,msg):
        return Finding(level,"Stiffness",msg)
    try:
        ids,index,members,_,loads,*_ = build_solver_input(model)
        K,F,_ = _load_solver().assemble(members,6*len(ids))
    except (ValueError,KeyError,RuntimeError,np.linalg.LinAlgError) as error:
        return [report("ERROR",f"Assembly failed: {error}. Review release patterns and referenced properties.")]
    diag = K.diagonal()
    fixed = np.array([flag for n in ids for flag in model.supports.get(n,(0,)*6)],dtype=bool)
    for nid,values in loads.items():
        F[6*index[nid]:6*index[nid]+6] += values
    free = np.flatnonzero(~fixed)
    detached = free[diag[free]==0]
    def locate(dofs):
        shown = list(dofs)[:8]
        related = {int(d)//6 for d in shown}
        mids = [m["id"] for m in members if index[m["ni"]] in related or index[m["nj"]] in related]
        return ", ".join(f"J{ids[int(d)//6]} {DOF_NAMES[int(d)%6]}" for d in shown) + f" · incident members {mids[:14]}"
    findings = []
    if any(m["behavior"]=="tension_only" for m in members):
        findings.append(report("WARNING","Preflight assumes tension-only members are taut. Static analysis checks stiffness again as they slacken."))
    if any(m["behavior"]!="frame" or m["released"].any() for m in members):
        incidence = {n for m in members for n in (m["ni"],m["nj"])}
        mechanisms = [d for d in detached if d%6<3 and ids[d//6] in incidence]
        if mechanisms:
            findings.append(report("ERROR",f"Free translation without stiffness: {locate(mechanisms)}. Review supports and triangulation."))
    if len(detached):
        loaded = [d for d in detached if F[d]!=0]
        if loaded:
            findings.append(report("ERROR",f"Load on unattached free DOF: {locate(loaded)}. Review restraints, incidence and local releases."))
        else:
            findings.append(report("WARNING",f"{len(detached)} unloaded free DOF(s) have zero stiffness and are omitted by the static solver: {locate(detached)}. Review intentional releases."))
    active = free[diag[free]!=0]
    if not len(active):
        return findings+[report("NOT VERIFIED","No active free stiffness DOFs remain to factor.")]
    if np.any(diag[active]<0):
        return findings+[report("ERROR",f"Negative diagonal stiffness at {locate(active[diag[active]<0])}.")]
    D = diags(1/np.sqrt(diag[active]))
    S = (D @ K[active][:,active] @ D).tocsc()
    n = len(active)
    try:
        if n<=180:
            vals,vectors = np.linalg.eigh(S.toarray())
            lowest = float(vals[0])
            mode = vectors[:,0]
            condition = abs(vals[-1]/lowest) if lowest!=0 else np.inf
        else:
            lu = splu(S)
            inverse = LinearOperator(S.shape,matvec=lu.solve,rmatvec=lambda x:lu.solve(x,"T"))
            condition = float(np.asarray(np.abs(S).sum(axis=0)).max()*onenormest(inverse))
            vals,vectors = eigsh(S,k=1,sigma=0.,OPinv=inverse,tol=1e-5,maxiter=500)
            lowest,mode = float(vals[0]),vectors[:,0]
    except ArpackError as error:
        return findings+[report("NOT VERIFIED",f"Sparse mode estimate did not converge: {error}.")]
    except RuntimeError as error:
        return findings+[report("ERROR",f"Scaled stiffness factorization failed ({error}). Review connected supports and releases; an exact mode was unavailable.")]
    except (ValueError,np.linalg.LinAlgError) as error:
        return findings+[report("NOT VERIFIED",f"Numerical mode estimate unavailable: {error}.")]
    if lowest <= 1e-12:
        dominant = active[np.argsort(np.abs(mode))[-6:][::-1]]
        findings.append(report("ERROR",f"Singular or near-zero stiffness mode (scaled eigenvalue {lowest:.3e}): {locate(dominant)}. Review support/load paths and end releases."))
    elif condition >= 1e8:
        dominant = active[np.argsort(np.abs(mode))[-6:][::-1]]
        findings.append(report("WARNING",f"Poor scaled stiffness conditioning ≈ {condition:.3e}; smallest screened mode {lowest:.3e}: {locate(dominant)}. Review unit/property contrasts and releases."))
    else:
        findings.append(report("PASS",f"{n} active free DOFs. Scaled stiffness estimate {condition:.3e}; screened eigenvalue {lowest:.3e}."))
    return findings
