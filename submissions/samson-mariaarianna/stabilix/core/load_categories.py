"""Plan and validate category runs against the existing bridge load definitions."""
import math

from core.load_system import UNIT_GROUPS, case_group


REFERENCE_CASES = {
    "Dead": {"DEAD": 0},
    "SDL": {"SDL": 84, "SDL_RAIL": 84},
    "Live": {"LIVE": 84, "LIVE_FOOTWAY": 56, "LIVE_CYCLEWAY": 56,
             "BR_ROAD_POS_X": 174, "BR_ROAD_NEG_X": 116},
    "Wind": {
        "WIND": 292, "WIND_NEG_Y": 292,
        **{f"WIND_WS_{side}_Y_{along}_X_{angle}": 292
           for side in ("POS", "NEG") for along in ("POS", "NEG") for angle in (15, 30, 45, 60)},
        "WIND_WL_POS_Y": 58, "WIND_WL_NEG_Y": 58,
        "WIND_UPLIFT_POS_Y": 56, "WIND_UPLIFT_NEG_Y": 56,
    },
    "Temp": {"TEMPERATURE": 1, "TEMP_COOLING": 1},
    "Seismic": {key: 319 for key in ("SEISMIC", "SEISMIC_NEG_X", "SEISMIC_POS_Y", "SEISMIC_NEG_Y")},
}

LOAD_DIMENSIONS = {"nodal": "force", "nodal_moment": "moment", "member_point": "force",
                   "member_uniform": "line", "area": "area"}


def compile_category(system, group):
    """Return the temporary analysis sources, counts, and preflight errors."""
    model = system.model
    reference = len(model.nodes) == 319 and len(model.members) == 852
    expected = REFERENCE_CASES[group] if reference else {}
    keys = list(dict.fromkeys((*expected, *(key for key, case in system.cases.items()
                                           if case_group(case) == group))))
    counts, errors = {}, {}
    for key in keys:
        case = system.cases.get(key)
        if case is None or case.id != key or case_group(case) != group:
            errors[key] = ["Missing or invalid case definition."]
            continue
        loads = [a for a in system.assignments if a.case_id == key
                 and a.origin in ("manual", "environmental") and a.status in ("applied", "converted")]
        thermal = [t for t in system.thermal if t["case_id"] == key]
        counts[key] = len(loads) + len(thermal)
        issues = []
        if key in expected and counts[key] != expected[key]:
            issues.append(f"Expected {expected[key]} assignments; found {counts[key]}.")
        if not counts[key] and not case.self_weight:
            issues.append("No applicable assignments or self-weight.")
        seen = set()
        for load in loads:
            try:
                direction = tuple(float(value) for value in load.direction)
                if len(direction) != 3 or not all(map(math.isfinite, direction)) or math.hypot(*direction) < 1e-12:
                    raise ValueError("invalid direction")
                if not math.isfinite(load.magnitude) or load.system not in ("global", "local"):
                    raise ValueError("invalid magnitude or coordinate system")
                if load.unit not in UNIT_GROUPS.get(LOAD_DIMENSIONS.get(load.kind), ()):
                    raise ValueError("invalid load type or unit")
                if load.kind in ("nodal", "nodal_moment") and load.target not in model.nodes:
                    raise ValueError(f"missing node {load.target}")
                if load.kind in ("member_point", "member_uniform"):
                    targets = load.target_members or [load.target]
                    if any(target not in model.members for target in targets) or len(set(targets)) != len(targets):
                        raise ValueError(f"missing or duplicate member targets {targets}")
                signature = (load.kind, load.target, tuple(load.target_members), direction, load.system,
                             load.magnitude, repr(load.meta.get("region")), load.meta.get("position"))
                if signature in seen:
                    raise ValueError("duplicate load assignment")
                seen.add(signature)
            except (ValueError, TypeError) as error:
                issues.append(f"{load.uid}: {error}")
        for thermal_load in thermal:
            try:
                from core.dashboard_load_analysis import thermal_strains
                strains = thermal_strains(model, thermal_load)
                if not strains or not all(map(math.isfinite, strains.values())):
                    raise ValueError("missing or invalid thermal strain")
            except (ValueError, TypeError, KeyError) as error:
                issues.append(f"{thermal_load.get('label', 'Thermal assignment')}: {error}")
        if issues:
            errors[key] = issues
    sources = [("case", key) for key in keys if key not in errors]
    if group in ("Dead", "SDL") and len(sources) > 1 and not errors:
        sources.append(("permanent", group))
    return sources, counts, errors
