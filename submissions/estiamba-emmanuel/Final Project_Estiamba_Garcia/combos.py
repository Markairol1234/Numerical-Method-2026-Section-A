"""Load combinations (REV4 lists, NSCP 2015), batch analysis, envelopes (PDF p.12).

Rules implemented
  * Basic load CASES are solved once each (shared stations).  Factored COMBINATIONS are formed by linear
    superposition (valid only inside the linear-analysis assumptions of solver3d).
  * Categories  D, L, T ... : all cases of the category act together (summed).
    Categories  W, E (directional / alternative effects): every case of the category generates its OWN combination
    (one combination per wind or earthquake case/direction).
  * Every combination keeps explicit factors, its design method and a 'verified' flag.  Factors taken from REV4 are
    ASCE 7-10-type basic combinations; they are flagged UNVERIFIED until compared with the instructor-approved
    NSCP 2015 copy (PDF p.11: 'Flag unverified code items').
  * Envelopes keep the governing combination ID, member and station (PDF p.12).
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .model3d import LoadCombination, Model3D
from .solver3d import analyze, combine, station_map, Result, MemberResult

ALTERNATIVE_CATEGORIES = ("W", "E")

# --- REV4 lists, unchanged (name, factors) -----------------------------------------------------------------
LRFD_COMBINATIONS = [
    ("1.4D", {"D": 1.4}), ("1.2D+1.6L", {"D": 1.2, "L": 1.6}), ("1.2D+1.0W+1.0L", {"D": 1.2, "W": 1.0, "L": 1.0}),
    ("1.2D+1.0E+1.0L", {"D": 1.2, "E": 1.0, "L": 1.0}), ("0.9D+1.0W", {"D": 0.9, "W": 1.0}), ("0.9D+1.0E", {"D": 0.9, "E": 1.0}),
]
ASD_COMBINATIONS = [
    ("D", {"D": 1.0}), ("D+L", {"D": 1.0, "L": 1.0}), ("D+W", {"D": 1.0, "W": 1.0}), ("D+E", {"D": 1.0, "E": 1.0}),
    ("D+0.75L+0.75W", {"D": 1.0, "L": 0.75, "W": 0.75}), ("D+0.75L+0.75E", {"D": 1.0, "L": 0.75, "E": 0.75}),
    ("0.6D+W", {"D": 0.6, "W": 1.0}), ("0.6D+E", {"D": 0.6, "E": 1.0}),
]
LRFD_TEMP_COMBINATIONS = [("1.2D+1.0T", {"D": 1.2, "T": 1.0}), ("1.2D+1.0T+1.0L", {"D": 1.2, "T": 1.0, "L": 1.0})]
ASD_TEMP_COMBINATIONS = [("D+T", {"D": 1.0, "T": 1.0}), ("D+T+L", {"D": 1.0, "T": 1.0, "L": 1.0})]
# --- additional ASCE 7-10 / NSCP-type combinations involving roof live load (not in REV4) ----------------
LRFD_EXTRA = [
    ("1.2D+1.6L+0.5Lr", {"D": 1.2, "L": 1.6, "Lr": 0.5}), ("1.2D+1.6Lr+1.0L", {"D": 1.2, "Lr": 1.6, "L": 1.0}),
    ("1.2D+1.6Lr+0.5W", {"D": 1.2, "Lr": 1.6, "W": 0.5}), ("1.2D+1.0W+1.0L+0.5Lr", {"D": 1.2, "W": 1.0, "L": 1.0, "Lr": 0.5}),
]
SERVICE_COMBINATIONS = [("D", {"D": 1.0}), ("D+L", {"D": 1.0, "L": 1.0}), ("D+0.6W", {"D": 1.0, "W": 0.6}),
                        ("D+0.7E", {"D": 1.0, "E": 0.7})]
REFERENCE = ("REV4 / ASCE 7-10-type basic combinations. UNVERIFIED against the instructor-approved NSCP 2015 "
             "(Section 203). Do not claim code compliance until checked.")


def build_combinations(model: Model3D, methods=("LRFD", "ASD"), include_temperature=True, include_extra=False, service=True,
                       start_id=1) -> List[LoadCombination]:
    """REV4-style builder: keeps only combinations whose load categories all exist in the model."""
    cats = {c.category for c in model.cases.values()}
    groups = []
    if "LRFD" in methods:
        groups.append(("LRFD", LRFD_COMBINATIONS + (LRFD_TEMP_COMBINATIONS if include_temperature else []) + (LRFD_EXTRA if include_extra else [])))
    if "ASD" in methods:
        groups.append(("ASD", ASD_COMBINATIONS + (ASD_TEMP_COMBINATIONS if include_temperature else [])))
    if service:
        groups.append(("SERVICE", SERVICE_COMBINATIONS))
    out, cid = [], start_id
    for method, lst in groups:
        for name, f in lst:
            if set(f) <= cats:
                out.append(LoadCombination(cid, name, method, dict(f), REFERENCE, False)); cid += 1
    model.combinations = out
    model.touch()
    return out


def expand_combination(model: Model3D, combo: LoadCombination):
    """-> list of (label, {case_id: factor}) honouring 'case:<id>' keys and the W/E 'alternative' rule."""
    fixed, alts = {}, []
    for key, f in combo.factors.items():
        if key.startswith("case:"):
            cid_ = int(key[5:])
            c_ = model.cases.get(cid_)
            if c_ is not None and getattr(c_, "enabled", True):          # a disabled / deleted case contributes nothing
                fixed[cid_] = f
            continue
        ids = [c.id for c in model.cases.values() if c.category == key and getattr(c, "enabled", True)]
        if not ids:
            continue
        if key in ALTERNATIVE_CATEGORIES or any(model.cases[i].alternative for i in ids):
            alts.append((key, ids, f))
        else:
            for i in ids:
                fixed[i] = f
    if not alts:
        return [(combo.name, fixed)]
    out = [(combo.name, fixed)]
    for key, ids, f in alts:
        out = [(f"{lbl} [{model.cases[i].name}]", {**fx, i: f}) for lbl, fx in out for i in ids]
    return out


def run_cases(model: Model3D, n_stations=21, case_ids=None, N0=None, progress=None) -> Dict[int, Result]:
    """Solve every basic load case once with a common station set."""
    st = station_map(model, n_stations)
    ids = case_ids or [cid for cid, c in model.cases.items() if getattr(c, "enabled", True) and not getattr(c, "spectrum", None)]
    out = {}
    for k, cid in enumerate(ids):
        out[cid] = analyze(model, cid, N0=N0, stations=st)
        if progress:
            progress(k + 1, len(ids), model.cases[cid].name)
    return out


def run_combinations(model: Model3D, results: Dict[int, Result], combos=None):
    """-> dict label -> Result (combined), plus a table of explicit factors for the report."""
    out, table = {}, []
    for combo in (combos or model.combinations):
        for label, factors in expand_combination(model, combo):
            key = f"C{combo.id}: {label}"
            out[key] = combine(results, factors, label=key)
            table.append({"id": combo.id, "label": key, "method": combo.design_method, "case_factors": dict(factors),
                          "factors": {model.cases[i].name: f for i, f in factors.items()}, "verified": combo.verified,
                          "reference": combo.reference})
    return out, table


# --- envelopes ---------------------------------------------------------------------------------------------
QUANTITIES = ("N", "Vy", "Vz", "T", "My", "Mz", "v", "w")


def envelope(results: Dict[str, Result], quantity: str, members=None):
    """Per member and station: max / min over combinations + the governing combination label."""
    labels = list(results)
    first = results[labels[0]]
    env = {}
    for mid in (members or list(first.members)):
        stack = np.vstack([getattr(results[l].members[mid], quantity) for l in labels])
        imax, imin = stack.argmax(axis=0), stack.argmin(axis=0)
        cols = np.arange(stack.shape[1])
        env[mid] = {"x": first.members[mid].x, "max": stack[imax, cols], "min": stack[imin, cols],
                    "max_combo": [labels[i] for i in imax], "min_combo": [labels[i] for i in imin]}
    return env


def governing(env: dict):
    """Largest |value| over all members: -> dict(value, member, x, combo, kind)."""
    best = None
    for mid, e in env.items():
        for kind in ("max", "min"):
            a = e[kind]
            i = int(np.argmax(np.abs(a)))
            if best is None or abs(a[i]) > abs(best["value"]):
                best = {"value": float(a[i]), "member": mid, "x": float(e["x"][i]), "combo": e[f"{kind}_combo"][i], "kind": kind}
    return best


def displacement_envelope(results: Dict[str, Result], dof: int):
    """Max/min of one global displacement component over combinations, per node (with combo labels)."""
    labels = list(results)
    nodes = list(results[labels[0]].disp)
    out = {}
    for n in nodes:
        vals = np.array([results[l].disp[n][dof] for l in labels])
        out[n] = {"max": float(vals.max()), "max_combo": labels[int(vals.argmax())],
                  "min": float(vals.min()), "min_combo": labels[int(vals.argmin())]}
    return out


def reaction_envelope(results: Dict[str, Result], dof: int):
    labels = list(results)
    out = {}
    for n in results[labels[0]].reactions:
        vals = np.array([results[l].reactions[n][dof] for l in labels])
        out[n] = {"max": float(vals.max()), "max_combo": labels[int(vals.argmax())],
                  "min": float(vals.min()), "min_combo": labels[int(vals.argmin())]}
    return out


# --- drift (PDF p.14-15) -----------------------------------------------------------------------------------
def story_drifts(model: Model3D, result: Result, direction="X"):
    """Inter-story displacement and drift ratio per level (uses the level's master node if defined, else the mean of
    its nodes).  Displacements are the ELASTIC (unamplified) values - state any code amplification separately."""
    k = {"X": 0, "Y": 1, "Z": 2}[direction.upper()]
    lv = sorted(model.levels, key=lambda l: l["y"])
    rows, prev_u, prev_y = [], 0.0, 0.0
    for l in lv:
        u = result.disp[l["master"]][k] if l.get("master") in result.disp else float(np.mean([result.disp[n][k] for n in l["nodes"]]))
        h = l["y"] - prev_y
        rows.append({"level": l["name"], "y": l["y"], "displacement": u, "interstory": u - prev_u,
                     "story_height": h, "drift_ratio": (u - prev_u) / h if h else 0.0})
        prev_u, prev_y = u, l["y"]
    return rows


# --- load summary (REV4 'validate_load_cases' report) ------------------------------------------------------
def load_summary(model: Model3D):
    """One row per load case: counts and totals, so the user can verify the input before solving."""
    from .model3d import NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad
    rows = []
    for c in model.cases.values():
        fx = sum(l.fx for l in c.loads if isinstance(l, NodalLoad)); fy = sum(l.fy for l in c.loads if isinstance(l, NodalLoad))
        fz = sum(l.fz for l in c.loads if isinstance(l, NodalLoad))
        udl = sum(l.magnitude * l.direction_factor * model.member_length(model.members[l.member]) * (l.end - l.start)
                  for l in c.loads if isinstance(l, MemberDistributedLoad) and l.member in model.members)
        sw = sum(c.self_weight_factor * model.materials[m.material].gamma * model.sections[m.section].A * model.member_length(m)
                 for m in model.members.values()) if c.self_weight_factor else 0.0
        rows.append({"id": c.id, "name": c.name, "category": c.category, "nodal": sum(isinstance(l, NodalLoad) for l in c.loads),
                     "udl": sum(isinstance(l, MemberDistributedLoad) for l in c.loads),
                     "point": sum(isinstance(l, MemberPointLoad) for l in c.loads),
                     "temperature": sum(isinstance(l, TemperatureLoad) for l in c.loads), "sum_Fx": fx, "sum_Fy": fy, "sum_Fz": fz,
                     "sum_udl_force": udl, "self_weight_total": sw, "verified": c.verified})
    return rows
