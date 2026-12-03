"""Prepare an isolated SI load set for the existing linear frame solver."""
from copy import deepcopy
import math

import numpy as np

from core.load_system import LoadSystem, case_group, remove_retired_cases
from core.structural_model import DEFAULT_MATERIAL, DEFAULT_SECTION, StructuralModel


def restore_loads(model, data):
    if data is None:
        system = LoadSystem(model)
        system.combinations = []
        for case in system.cases.values():
            case.description = ""
        system.removed_cases = []
        system.vehicles = []
        system.thermal = []
        return system

    data, retired = remove_retired_cases(deepcopy(data))
    system = LoadSystem.from_dict(model, data)
    system.cases = {key: system.cases[key] for key in data["cases"]}
    system.combinations = data.get("combinations", [])
    system.vehicles = data.get("vehicles", [])
    system.thermal = data.get("thermal", [])
    system.removed_cases = sorted(retired)
    return system


def serialize_loads(system):
    return dict(system.to_dict(), vehicles=system.vehicles, thermal=system.thermal)


def geometry_snapshot(live):
    snapshot = StructuralModel.from_dict(live.to_dict())
    source_revision = live.revision
    snapshot.revision = source_revision
    if not snapshot.members or not any(any(flags) for flags in snapshot.supports.values()):
        raise ValueError("Analysis requires members and restrained supports.")
    for member in snapshot.members.values():
        if (member.material == DEFAULT_MATERIAL or member.section == DEFAULT_SECTION
                or member.material not in snapshot.materials or member.section not in snapshot.sections):
            raise ValueError(f"Member {member.id} needs an assigned material and section.")
        values = (*snapshot.materials[member.material].as_tuple(),
                  *snapshot.sections[member.section].as_tuple())
        if not all(math.isfinite(v) and v > 0 for v in values):
            raise ValueError(f"Member {member.id} has invalid section or material properties.")
    return snapshot


def permanent_case_factors(system, group, activated=()):
    return {key: 1.0 for key, case in system.cases.items()
            if case_group(case) == group and (case.active or key in activated)}


def prepare(system, selection, *, activated=()):
    live = system.model
    snapshot = geometry_snapshot(live)
    source_revision = live.revision
    connected = {nid for m in snapshot.members.values() for nid in (m.node_i, m.node_j)}
    working = restore_loads(snapshot, serialize_loads(system))
    for case_id in activated:
        working.cases[case_id].active = True
    kind, key = selection
    transfers = {}
    if kind == "legacy":
        if live.area_loads or (live.self_weight_active and live.self_weight_info):
            raise ValueError("Recreate legacy area or self-weight loads in Load Assignment before analysis.")
        if not (snapshot.nodal_loads or snapshot.uniform_loads or snapshot.point_loads):
            raise ValueError('No existing direct loads are assigned.')
        return snapshot, transfers
    vehicle_name, vehicle_factor = None, 1.
    if kind == "case":
        factors = {key: 1.0}
    elif kind == "permanent" and key in ("Dead", "SDL"):
        factors = permanent_case_factors(working, key)
    elif kind == "moving":
        factors, vehicle_name = {}, key
    elif kind == "combo":
        entry = next((c for c in working.combinations if c["name"] == key), None)
        if not entry or not entry.get("active", True):
            raise ValueError(f"Combination {key} is missing or inactive.")
        factors = entry["factors"]
        vehicle_name = entry.get("vehicle")
        vehicle_factor = entry.get("vehicle_factor", 1.)
    else:
        raise ValueError("Select a supported basic case or combination.")
    if vehicle_name:
        if not math.isfinite(vehicle_factor) or vehicle_factor == 0:
            raise ValueError("The moving vehicle factor must be finite and nonzero.")
        vehicle = next((v for v in working.vehicles if v["name"] == vehicle_name), None)
        if vehicle is None or not vehicle.get("active", True):
            raise ValueError(f"Moving configuration {vehicle_name} is missing or inactive.")
        snapshot.vehicle = dict(vehicle, name=key, load_factor=vehicle_factor)
    for case_id, factor in factors.items():
        if not math.isfinite(factor):
            raise ValueError("Combination factors must be finite.")
        if factor and (case_id not in working.cases or not working.cases[case_id].active):
            raise ValueError(f"Case {case_id} is missing or inactive.")
    working.assignments = [a for a in working.assignments if a.origin in ("manual", "environmental")]
    generated = [a for a in working.assignments if a.origin == "environmental"
                 and factors.get(a.case_id) and a.status == "applied"]
    if kind == "combo" and any(a.meta.get("reference_seismic") for a in generated):
        raise ValueError("The SEISMIC case contains a reference load. Replace it with an adopted design load before using it in a combination.")
    wind_actions = {a.meta.get("wind_action") for a in generated}
    if "uplift" in wind_actions and wind_actions & {"WL", "WS_skew"}:
        raise ValueError("Pair deck uplift with perpendicular wind on structure, omitting wind on traffic and skew WS.")
    if generated:
        from core.environmental_loads import deck_sdl_seismic_mass, model_signature, seismic_mass_signature
        signature = model_signature(live)
        if any(a.meta.get("model_signature") != signature for a in generated):
            raise ValueError("Recalculate and apply the environmental loads for the edited model.")
        mass_signatures = {a.meta["wearing_mass_signature"] for a in generated if "wearing_mass_signature" in a.meta}
        if mass_signatures and mass_signatures != {seismic_mass_signature(deck_sdl_seismic_mass(working))}:
            raise ValueError("The generated deck permanent mass changed. Recalculate the seismic loads before solving.")
    auto_cases = {key for key, factor in factors.items()
                  if factor and working.cases[key].self_weight}
    if len(auto_cases) > 1:
        raise ValueError("Automatic self-weight is enabled in multiple contributing cases.")
    for load in working.assignments:
        included = factors.get(load.case_id, 0) and load.status == "applied"
        if load.includes_self_weight and auto_cases and included and load.case_id not in auto_cases:
            raise ValueError("Manual self-weight and automatic self-weight must share the same load case.")
        load.includes_self_weight = bool(load.includes_self_weight and included and load.case_id in auto_cases)
    for load in list(working.assignments):
        factor = factors.get(load.case_id, 0)
        if not factor or load.status not in ("applied", "converted"):
            continue
        if load.kind in ("nodal", "nodal_moment") and load.target not in connected:
            raise ValueError(f"{load.uid} targets a node without a connected member.")
        if load.kind in ("member_point", "member_uniform"):
            targets = load.target_members or [load.target]
            if any(mid not in snapshot.members for mid in targets):
                raise ValueError(f"{load.uid} references a deleted member.")
        if load.kind == "area":
            result = tributary(working, load)
            for nid, vector in result.nodal_loads.items():
                transfers[nid] = transfers.get(nid, np.zeros(6)) + factor * vector
    snapshot.nodal_loads, snapshot.uniform_loads, snapshot.point_loads = working.combination_loads(
        {"factors": {k: v for k, v in factors.items() if v}}
    )
    if vehicle_name and "model_signature" in vehicle:
        from core.environmental_loads import model_signature

        if vehicle["model_signature"] != model_signature(live):
            raise ValueError("Regenerate the deck paths and moving loads for the edited bridge.")
    if vehicle_name and "lane_loads" in vehicle:
        if factors.get("LIVE"):
            raise ValueError("The selected HL-93 vehicle includes its lane load. Omit LIVE to avoid double counting.")
        snapshot.uniform_loads.extend((mid, 0., 0., -1000 * q * vehicle_factor, "global")
                                      for mid, q in vehicle["lane_loads"])
    snapshot.report_self_weight = []
    for case_id in sorted(auto_cases):
        case = working.cases[case_id]
        marker = working._self_weight_assignment(case_id)
        multiplier = case.self_weight_factor or 1.
        if marker is not None:
            multiplier = float(marker.meta.get("factor", multiplier))
        excluded = set(working._self_weight_excluded(case_id))
        for mid in snapshot.members:
            if mid not in excluded:
                snapshot.report_self_weight.append((case_id, working.member_self_weight(mid),
                                                    multiplier, factors[case_id]))
    snapshot.thermal_strains = {}
    for record in working.thermal:
        factor = factors.get(record["case_id"], 0)
        if factor:
            for mid, strain in thermal_strains(snapshot, record).items():
                snapshot.thermal_strains[mid] = snapshot.thermal_strains.get(mid, 0) + factor * strain
    if not (snapshot.nodal_loads or snapshot.uniform_loads or snapshot.point_loads
            or snapshot.thermal_strains or vehicle_name):
        raise ValueError("The selected case or combination has no active loads.")
    snapshot.revision = source_revision
    return snapshot, transfers


def tributary(system, load, *, apply=True):
    result = system.compute_tributary(load.uid, groups=("FLOOR_BEAM",), apply_to_case=False)
    region = result.region
    expected = load.si_magnitude() * (region["x1"] - region["x0"]) * (region["y1"] - region["y0"])
    for row in result.member_loads:
        if not math.isclose(row["length_m"], system.member_length(row["member_id"]), rel_tol=1e-8):
            raise ValueError("Partial-span deck pressure cannot be represented by the existing uniform-load solver.")
    if not result.member_loads or not math.isclose(result.total_applied, expected, rel_tol=1e-8, abs_tol=1e-6):
        raise ValueError("The region must be fully covered by transverse floor beams.")
    if apply:
        return system.compute_tributary(load.uid, groups=("FLOOR_BEAM",), apply_to_case=True)
    return result


def member_loads_local(snapshot, member):
    """Return the full-span line load and point loads in the solver's local axes."""
    member_id, rotation = member["id"], member["R"]
    uniform = np.zeros(3)
    points = {}
    for key, x, y, z, system in snapshot.uniform_loads:
        if key == member_id:
            vector = np.array((x, y, z))
            uniform += rotation @ vector if system == "global" else vector
    for key, station, x, y, z, system in snapshot.point_loads:
        if key == member_id:
            vector = np.array((x, y, z))
            load = rotation @ vector if system == "global" else vector
            points[station] = points.get(station, np.zeros(3)) + load
    return uniform, points


def member_force_profile(snapshot, result, member_id, *, member=None, subdivisions=1, include_zeros=False, stations=()):
    """Evaluate signed local cut actions by equilibrium, including point-load jumps."""
    if member is None:
        member = next(m for m in result.members if m["id"] == member_id)
    length = member["L"]
    left = result.end_forces[member_id][:6]
    axis = np.array([1., 0., 0.])
    uniform, points = member_loads_local(snapshot, member)

    def action(station, include_point):
        forces = left[:3] + station * uniform
        lever = station * left[:3] + station**2 / 2 * uniform
        for position, load in points.items():
            if position < station or (include_point and position == station):
                forces += load
                lever += (station - position) * load
        return np.r_[-forces, -left[3:] + np.cross(axis, lever)]

    boundaries = sorted({0., length, *points})
    segments = []
    requested = stations
    for a, b in zip(boundaries, boundaries[1:]):
        stations = set(np.linspace(a, b, subdivisions + 1))
        stations.update(x for x in requested if a <= x <= b)
        constant = left[:3] + sum((load for x, load in points.items() if x <= a), np.zeros(3))
        for component in (1, 2):
            if uniform[component]:
                root = -constant[component] / uniform[component]
                if a < root < b:
                    stations.add(root)
        if include_zeros:
            start, middle, end = action(a, True), action((a + b)/2, False), action(b, False)
            quadratic = 2 * (start + end - 2*middle)
            linear = end - start - quadratic
            for c, m, q in zip(start, linear, quadratic):
                scale = max(abs(c), abs(m), abs(q))
                if scale == 0:
                    continue
                coefficients = np.trim_zeros(np.where(np.abs((c,m,q)) > scale*1e-12, (c,m,q), 0), "b")
                if len(coefficients) > 1:
                    for root in np.polynomial.polynomial.polyroots(coefficients / scale):
                        if np.isreal(root) and 0 < root.real < 1:
                            stations.add(a + (b-a)*float(root.real))
        locations = np.array(sorted(stations))
        segments.append((locations, np.array([action(x, x == a) for x in locations])))
    return segments


def member_force_range(snapshot, result, member_id, *, member=None):
    low, high, _, _ = member_force_extrema(snapshot, result, member_id, member=member)
    return low, high


def member_force_extrema(snapshot, result, member_id, *, member=None):
    profile = member_force_profile(snapshot, result, member_id, member=member)
    stations = np.concatenate([stations for stations, _ in profile])
    values = np.concatenate([values for _, values in profile])
    columns = np.arange(values.shape[1])
    low, high = values.argmin(axis=0), values.argmax(axis=0)
    return values[low, columns], values[high, columns], stations[low], stations[high]


def thermal_strains(model, record):
    """Map one uniform temperature change to local initial axial strains."""
    delta = float(record["delta"])
    override = record.get("alpha")
    if not math.isfinite(delta):
        raise ValueError("Temperature change must be finite.")
    text = record["targets"].strip()
    try:
        ids = sorted({int(value) for value in text.split(",")})
    except ValueError:
        ids = sorted(m.id for m in model.members.values()
                     if text and m.group.casefold() == text.casefold())
    if not ids or any(mid not in model.members for mid in ids):
        raise ValueError("Select existing thermal target members or an exact member group.")
    strains = {}
    for mid in ids:
        member = model.members[mid]
        material = model.materials.get(member.material)
        coefficient = override if override is not None else getattr(material, "alpha", None)
        if coefficient is None:
            raise ValueError(f"Member {mid} has no material expansion coefficient. Enter a sourced override.")
        coefficient = float(coefficient)
        if not math.isfinite(coefficient) or not math.isfinite(delta * coefficient):
            raise ValueError(f"Member {mid} has a non-finite thermal coefficient or strain.")
        strains[mid] = delta * coefficient
    return strains


def assign_preliminary_temperature(system):
    """Seed separate uniform heating and cooling alternatives on the steel arch."""
    model = system.model
    if not any(member.group.upper() == "ARCH_CHORD" for member in model.members.values()):
        raise ValueError("The preliminary thermal range is scoped to the bridge arch model.")
    if ("TEMP_COOLING" in system.cases or any(a.case_id == "TEMP_COOLING" for a in system.assignments)
            or any(record["case_id"] == "TEMP_COOLING" for record in system.thermal)):
        raise ValueError("A separate cooling case already exists.")
    assigned, steel = [], []
    for member in model.members.values():
        material = model.materials.get(member.material)
        if material is not None and material.alpha is not None:
            assigned.append(member.id)
        elif member.material in {"A992", "A36 Gr.36"}:
            steel.append(member.id)
        else:
            raise ValueError(f"Member {member.id} needs a verified thermal expansion coefficient.")

    updated = restore_loads(model, serialize_loads(system))
    cooling = updated.add_case("TEMP_COOLING", "TEMPERATURE")
    cooling.name = "TEMP - uniform cooling (-15 C)"
    source = (
        "Uniform bridge temperature study. A Philippine steel-bridge design precedent uses 20–45 °C "
        "(JICA design study, §2.2.1.3, https://openjicareport.jica.go.jp/pdf/11667862_03.pdf#page=24). "
        "The project assumes a 30 °C installation temperature and "
        "retains the model's −15/+15 °C change, corresponding to an assumed 15–45 °C range. "
        "ASCE 7-02 Section 1.3.3 treats restrained temperature changes as self-straining actions. "
        "Confirm the bridge effective temperature range, installation temperature, bearing movement "
        "and thermal gradient. This case applies uniform axial strain only."
    )
    steel_source = (
        " Missing steel coefficients use 11.700 microstrain/C "
        "(FHWA HIF-23-003 Figure 11, 6.5 microstrain/F converted to Celsius)."
    )
    for case_id, delta, label in (("TEMPERATURE", 15., "Uniform heating"),
                                  (cooling.id, -15., "Uniform cooling")):
        updated.cases[case_id].name = f"TEMP — {label.lower()} ({delta:+g} °C)"
        updated.cases[case_id].description = source + (steel_source if steel else "")
        for ids, alpha in ((assigned, None), (steel, 11.7e-6)):
            if ids:
                record = dict(case_id=case_id, delta=delta, label=label, alpha=alpha,
                              targets=",".join(map(str, sorted(ids))),
                              source=source + (steel_source if alpha is not None else ""))
                thermal_strains(model, record)
                updated.thermal.append(record)
    return updated, None
