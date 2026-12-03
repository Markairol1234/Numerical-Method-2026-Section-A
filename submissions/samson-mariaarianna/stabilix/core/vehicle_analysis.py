"""Sample axle positions on a connected frame path and envelope the solves."""
from bisect import bisect_right
from copy import copy
from dataclasses import dataclass
import math

import numpy as np

from analysis.frame3d_adapter import solve_static
from core.dashboard_load_analysis import member_force_extrema

MEMBER_COMPONENTS = ("Axial force (kN)", "Shear force Y (Vy)", "Shear force Z (Vz)",
                     "Torsional moment (T)", "Bending moment Y (My)", "Bending moment Z (Mz)")
NODE_COMPONENTS = ("Displacement magnitude", "UX", "UY", "UZ", "RX", "RY", "RZ",
                   "Reaction FX", "Reaction FY", "Reaction FZ", "Reaction MX", "Reaction MY", "Reaction MZ")


def travel_path(model, ids, reverse=False):
    if not ids or len(set(ids)) != len(ids) or any(mid not in model.members for mid in ids):
        raise ValueError("Enter a sequence of distinct, existing member IDs.")
    members = [model.members[mid] for mid in ids]
    first = members[0]
    if len(members) > 1:
        second = members[1]
        shared = {first.node_i, first.node_j} & {second.node_i, second.node_j}
        if len(shared) != 1:
            raise ValueError("Successive path members must share exactly one node.")
        current = next(iter({first.node_i, first.node_j} - shared))
    else:
        current = first.node_i
    oriented = []
    for member in members:
        if current not in (member.node_i, member.node_j):
            raise ValueError("Path members must connect in the order entered.")
        end = member.node_j if current == member.node_i else member.node_i
        oriented.append((member.id, current, end))
        current = end
    if reverse:
        oriented = [(mid, b, a) for mid, a, b in reversed(oriented)]
    ends = [0.]
    for _, a, b in oriented:
        length = math.dist(model.nodes[a].coords(), model.nodes[b].coords())
        if length <= 0 or not math.isfinite(length):
            raise ValueError("The path includes a zero-length or invalid member.")
        ends.append(ends[-1] + length)
    return oriented, ends


def configuration(model, data):
    path, ends = travel_path(model, data["path"], data["reverse"])
    axles = data["axles"]
    if not axles or axles[0][0] != 0 or any(
        not math.isfinite(offset) or not math.isfinite(force) or offset < 0 or force <= 0
        for offset, force in axles
    ) or any(b[0] <= a[0] for a, b in zip(axles, axles[1:])):
        raise ValueError("Axle offsets must start at zero and strictly increase. Loads must be positive.")
    start, end, step = (float(data[k]) for k in ("start", "end", "step"))
    if not all(map(math.isfinite, (start, end, step))) or step <= 0 or end < start:
        raise ValueError("Enter finite stations, an end at or after the start, and a positive increment.")
    if start < 0 or end > ends[-1] + axles[-1][0] + 1e-9:
        raise ValueError("Front-axle stations must be between zero and path length plus rear-axle offset.")
    intervals = (end - start) / step
    if not math.isfinite(intervals) or intervals > 10000:
        raise ValueError('Choose an increment that produces at most 10,001 positions per run.')
    count = math.ceil(intervals)
    stations = [start + i * step for i in range(count)] + [end]
    return path, ends, stations


def axle_positions(model, path, ends, axles, front):
    """Return member, local-i station, force in N and the world coordinate."""
    for offset, force in axles:
        station = front - offset
        if not 0 <= station <= ends[-1]:
            continue
        idx = min(bisect_right(ends, station) - 1, len(path) - 1)
        mid, a, b = path[idx]
        member = model.members[mid]
        start = np.array(model.nodes[a].coords())
        delta = np.array(model.nodes[b].coords()) - start
        fraction = float(np.clip((station - ends[idx]) / (ends[idx + 1] - ends[idx]), 0, 1))
        member_length = float(np.linalg.norm(delta))
        position = member_length * (fraction if a == member.node_i else 1 - fraction)
        xyz = start + fraction * delta
        yield mid, position, force * 1000, tuple(xyz)


@dataclass
class VehicleResult:
    name: str
    stations: list
    positions: list
    members: dict
    nodes: dict
    member_locations: dict


def vehicle_position_snapshot(snapshot, axles, longitudinal_ratio=0.):
    """Use the exact sampled axle positions and forces with the factored base case."""
    job = copy(snapshot)
    job.point_loads = [
        *snapshot.point_loads,
        *((mid, x, longitudinal_ratio * force, 0., -force, "global") for mid, x, force, _ in axles),
    ]
    return job


def solve_vehicle(snapshot, vehicle, progress, cancelled):
    path, ends, stations = configuration(snapshot, vehicle)
    routes = [(path, ends, 1.)]
    if "load_paths" in vehicle:
        routes = [(*travel_path(snapshot, ids, vehicle["reverse"]), weight)
                  for ids, weight in vehicle["load_paths"]]
    opposing = [(*travel_path(snapshot, ids, not vehicle["reverse"]), weight)
                for ids, weight in vehicle.get("opposing_paths", ())]
    fixed_vehicle = vehicle.get("stationary_vehicle")
    fixed_axles = []
    if fixed_vehicle:
        for ids, weight in fixed_vehicle["paths"]:
            route, boundaries = travel_path(snapshot, ids)
            fixed_axles.extend((mid, x, force*weight, xyz) for mid, x, force, xyz in axle_positions(
                snapshot, route, boundaries, fixed_vehicle["axles"], fixed_vehicle["front"]))
    axle_span = vehicle["axles"][-1][0]
    positions = []
    members, nodes, member_locations = {}, {}, {}
    for index, station in enumerate(stations):
        if cancelled():
            raise RuntimeError("Calculation cancelled.")
        factor = vehicle.get("load_factor", 1.)
        axles = [(mid, x, force * factor * weight, xyz)
                 for route, boundaries, weight in routes
                 for mid, x, force, xyz in axle_positions(snapshot, route, boundaries, vehicle["axles"], station)]
        axles.extend((mid, x, force * factor * weight, xyz)
                     for route, boundaries, weight in opposing
                     for mid, x, force, xyz in axle_positions(
                         snapshot, route, boundaries, vehicle["axles"], boundaries[-1] + axle_span - station))
        axles.extend((mid, x, force * factor, xyz) for mid, x, force, xyz in fixed_axles)
        positions.append(axles)
        job = vehicle_position_snapshot(snapshot, axles, rail_braking_ratio(vehicle))
        result = solve_static(job)
        if not result.ok or not result.equilibrium_ok:
            raise ValueError(f"Solver equilibrium check failed at station {station:g} m.")
        for member in result.members:
            mid = member["id"]
            low, high, low_x, high_x = member_force_extrema(job, result, mid, member=member)
            below = low < members[mid][0] if mid in members else np.ones_like(low, dtype=bool)
            above = high > members[mid][1] if mid in members else np.ones_like(high, dtype=bool)
            locations = member_locations.setdefault(mid, (low_x.copy(), high_x.copy()))
            locations[0][below], locations[1][above] = low_x[below], high_x[above]
            envelope(members, mid, low, high, station)
        for nid, i in result.index.items():
            sub = slice(6*i, 6*i+6)
            u = result.U[sub]
            row = np.r_[np.linalg.norm(u[:3]), u, result.reactions[sub], np.linalg.norm(u[3:])]
            envelope(nodes, nid, row, row, station)
        progress(f"Vehicle position {index + 1}/{len(stations)} · {station:g} m")
    return VehicleResult(vehicle["name"], stations, positions, members, nodes, member_locations)


def rail_braking_ratio(vehicle):
    """Signed global X force transferred to the bridge per unit axle weight."""
    return (-1 if vehicle["reverse"] else 1) * vehicle.get("rail_braking", 0.)


def envelope(records, key, low, high, station):
    if key not in records:
        records[key] = (low.copy(), high.copy(), np.full_like(low, station), np.full_like(high, station))
        return
    lower, upper, lower_station, upper_station = records[key]
    below, above = low < lower, high > upper
    lower[below], upper[above] = low[below], high[above]
    lower_station[below], upper_station[above] = station, station

