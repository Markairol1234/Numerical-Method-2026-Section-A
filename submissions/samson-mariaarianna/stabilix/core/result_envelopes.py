"""Traceable governing values from independently solved bridge load sets."""
from dataclasses import dataclass
import math

from core.dashboard_load_analysis import member_force_extrema, permanent_case_factors
from core.vehicle_analysis import VehicleResult, rail_braking_ratio, travel_path
from editors.result_mapping import node_values
from editors.result_display import result_number


@dataclass(frozen=True)
class Governing:
    source: tuple
    value: float
    position: tuple | float
    vehicle_station: float | None
    direction: str


def direction_summary(system, selection, snapshot, activated=()):
    kind, key = selection
    factors = {key: 1.} if kind == "case" else {}
    if kind == "permanent":
        factors = permanent_case_factors(system, key, activated)
    entry = None
    if kind == "combo":
        entry = next(c for c in system.combinations if c["name"] == key)
        factors = entry["factors"]
    directions = set()
    for load in system.assignments:
        factor = factors.get(load.case_id, 0)
        if factor and load.status in ("applied", "converted") and load.magnitude and load.origin in ("manual", "environmental"):
            sign = -1 if factor * load.magnitude < 0 else 1
            unit = load.direction_unit()
            vector = ", ".join(result_number(sign * value) for value in unit)
            directions.add(f"{load.case_id} {load.system} ({vector})")
    for cid, factor in factors.items():
        if factor and system.cases[cid].self_weight:
            directions.add(f"{cid} {'-Z' if factor > 0 else '+Z'} self-weight")
    if getattr(snapshot, "thermal_strains", {}):
        directions.add("Thermal strain along member local X")
    vehicle = getattr(snapshot, "vehicle", None)
    if vehicle:
        path, _ = travel_path(snapshot, vehicle["path"], vehicle["reverse"])
        directions.add(f"Vehicle travels node {path[0][1]} toward node {path[-1][2]}; "
                       f"axles {'-Z' if vehicle.get('load_factor', 1.) > 0 else '+Z'}")
        if vehicle.get("opposing_paths"):
            directions.add("Opposing carriageway travels in the reverse direction")
        brake = rail_braking_ratio(vehicle) * vehicle.get("load_factor", 1.)
        if brake:
            directions.add(f"Rail braking {'+X' if brake > 0 else '-X'}")
        if vehicle.get("rail_roll"):
            sides = ", ".join(f"track {track+1} {'+Y' if sign > 0 else '-Y'}"
                              for track, sign in vehicle["rail_roll"])
            directions.add(f"Rail roll toward {sides}")
    if entry and entry.get("direction"):
        directions.add(entry["direction"])
    return "; ".join(sorted(directions)) or "Direction not separately specified"


def member_data(snapshot, result):
    if isinstance(result, VehicleResult):
        return result.member_locations
    return {m["id"]: member_force_extrema(snapshot, result, m["id"], member=m)
            for m in result.members if m["id"] in result.end_forces}


def envelope_values(records, metric):
    """Yield per-entity minima and maxima with source and location."""
    kind, component, units = metric
    extrema = {}
    for source, (result, snapshot, direction, members) in records.items():
        moving = isinstance(result, VehicleResult)
        if kind == "member":
            entities = members.items()
        elif moving:
            index = (13 if component == -1 else (0 if component is None else 1 + component)) if kind == "displacement" else (None if component is None else 7 + component)
            if index is None:
                continue
            entities = ((nid, values) for nid, values in result.nodes.items()
                        if kind != "reaction" or snapshot.supports.get(nid, (False,) * 6)[component])
        else:
            entities = node_values(result, kind, component)
        for key, data in entities:
            vehicle = (None, None)
            if kind == "member":
                if moving:
                    low, high, first, last = result.members[key]
                    low_x, high_x = data
                    vehicle = (float(first[component]), float(last[component]))
                else:
                    low, high, low_x, high_x = data
                vals = (low[component], high[component])
                pos = (float(low_x[component]), float(high_x[component]))
                if units == "kPa":
                    area = snapshot.sections[snapshot.members[key].section].A
                    vals = tuple(v / area for v in vals)
            else:
                position = tuple(snapshot.nodes[key].coords())
                pos = (position, position)
                if moving:
                    low, high, first, last = data
                    vals = (low[index], high[index])
                    vehicle = (float(first[index]), float(last[index]))
                else:
                    vals = (data, data)
            if not all(math.isfinite(v) for v in vals):
                continue
            pair = tuple(Governing(source, float(v), x, station, direction)
                         for v, x, station in zip(vals, pos, vehicle))
            if key in extrema:
                prior = extrema[key]
                pair = (min(prior[0], pair[0], key=lambda g: g.value),
                        max(prior[1], pair[1], key=lambda g: g.value))
            extrema[key] = pair
    return extrema
