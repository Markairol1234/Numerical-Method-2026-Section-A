"""Sydney Harbour Bridge main-span transport cross-section for the study model."""
from collections import defaultdict
from math import isclose, isfinite
from bisect import bisect_right
from itertools import combinations, product

# West to east. The conservation plan records the cycleway at 2.5 m.
# Other individual widths are adjustable study dimensions.
FACILITIES = (
    ("cycleway",2.5),("west_fence",.4),("rail_1",4.2),("rail_2",4.2),
    ("rail_barrier",.8),("road_west_clearance",1.),
    *((f"lane_{i}",3.6) for i in range(1,7)),
    ("median_6_7",.8),("lane_7",3.6),("lane_8",3.6),
    ("road_east_clearance",1.1),("footway_barrier",.5),("footway",4.4),
    ("east_fence",.3),
)
WIDTH = 49.
RAIL_GAUGE_M = 1.435
def cross_section(overrides=None):
    overrides = overrides or {}
    names = {key for key,_ in FACILITIES}
    if set(overrides) - names:
        raise ValueError("Unknown deck facility in width overrides.")
    widths = {key:float(overrides.get(key,width)) for key,width in FACILITIES}
    if any(not isfinite(w) or w<=0 for w in widths.values()):
        raise ValueError("Every deck facility width must be finite and positive.")
    if not isclose(sum(widths.values()),WIDTH,abs_tol=.001,rel_tol=0):
        raise ValueError("The transverse facility widths must total 49.000 m.")
    if any(widths[f"lane_{i}"]<1 for i in range(1,9)):
        raise ValueError("Road lane widths must accommodate their displayed markings.")
    if any(widths[key]<1.7 for key in ("rail_1","rail_2")):
        raise ValueError("Each track corridor must accommodate the displayed rails.")
    y = -WIDTH/2
    bounds = {}
    for key,width in widths.items():
        bounds[key] = (y,y+width)
        y += width
    return bounds


def deck_receiving_lines(model):
    """Return transverse coordinates and station-matched longitudinal members."""
    rows = defaultdict(list)
    for mid,member in model.members.items():
        if member.group.upper()!="DECK_CHORD":
            continue
        a,b = sorted(model.nodes[nid].coords() for nid in (member.node_i,member.node_j))
        if a[0]<b[0] and isclose(a[1],b[1],abs_tol=1e-4) and isclose(a[2],b[2],abs_tol=1e-4):
            rows[(round(a[2],4),round(a[1],4))].append((a[0],b[0],mid))
    if not rows:
        raise ValueError("No straight DECK_CHORD load-transfer lines were found.")
    top = max(z for z,_ in rows)
    receivers = sorted((y,sorted(row)) for (z,y),row in rows.items() if z==top)
    if len(receivers)<2:
        raise ValueError("At least two coplanar deck chords are required.")
    stations = [(a,b) for a,b,_ in receivers[0][1]]
    if any([(a,b) for a,b,_ in row]!=stations for _,row in receivers):
        raise ValueError("The top deck chords must have matching longitudinal stations.")
    return receivers


SOURCE = (
    "NSCP 2015 Sections 204.1–204.2 and ASCE 7-02 Sections 3.1–3.3 support accounting for permanent weights. "
    "DPWH DGCS 2015 Volume 5, bridge permanent loads; wearing surface (DW). "
    "DPWH bridge-plan Section 1.2.1 precedent, 1.050 kPa roadway wearing course. "
    "Classroom allowance using modeled lanes 1-8. Confirm actual surfacing and limits. "
    "Deck slab, rail infrastructure, barriers, railings and services are outside this assignment."
)
WEARING_PRESSURE_KPA = 1.050
ASSIGNMENT_KEY = "roadway_wearing_course"


def roadway_pressure_loads(model, pressure_kpa, strip_width=None, lanes=range(1, 9)):
    return deck_pressure_loads(model, pressure_kpa, (f"lane_{i}" for i in lanes), strip_width)


def deck_pressure_loads(model, pressure_kpa, facilities, strip_width=None):
    """Transfer deck strips to adjacent chords, preserving load and transverse moment."""
    lines = deck_receiving_lines(model)
    origin = (lines[0][0] + lines[-1][0]) / 2
    layout = cross_section(model.project_metadata.get("transport_deck_widths"))
    strips = [(origin + a, origin + b) for a, b in (layout[name] for name in facilities)]
    if strip_width is not None:
        if any(b - a < strip_width - 1e-8 for a, b in strips):
            raise ValueError("A modeled lane is too narrow for the design load strip.")
        strips = [((a + b - strip_width) / 2, (a + b + strip_width) / 2) for a, b in strips]
    if any(a < lines[0][0] - 1e-8 or b > lines[-1][0] + 1e-8 for a, b in strips):
        raise ValueError("The loaded strip extends beyond the analytical deck chords.")
    widths = [0.] * len(lines)
    for i, ((left, _), (right, _)) in enumerate(zip(lines, lines[1:])):
        for a, b in strips:
            low, high = max(left, a), min(right, b)
            if low < high:
                fraction = ((low + high) / 2 - left) / (right - left)
                widths[i] += (high - low) * (1 - fraction)
                widths[i + 1] += (high - low) * fraction
    return [(mid, pressure_kpa * width, end - start)
            for (_, row), width in zip(lines, widths) if width > 0
            for start, end, mid in row]


HL93_LANE_KN_M = 9.34
HL93_STRIP_M = 3.0
ROADWAY_LIVE_SOURCE = (
    "DPWH DGCS 2015 Volume 5, HL-93 nominal lane component (9.340 kN/m), "
    "as documented in DPWH plan 25A00300. Preliminary full-span pattern: "
    "eight centered 3.000 m strips on modeled roadway lanes. "
    "NSCP 2015 Section 205 and ASCE 7-02 Chapter 4 do not set the bridge traffic model. "
    "Use the separate HL-93 moving cases for truck and tandem sweeps. "
    "This lane-only pattern does not establish the governing roadway envelope."
)


def wearing_course_loads(model):
    return roadway_pressure_loads(model, WEARING_PRESSURE_KPA)


def assign_wearing_course(system):
    return assign_roadway_pressure(system, "SDL", WEARING_PRESSURE_KPA, "Roadway wearing course", SOURCE,
                                   "sdl_item", ASSIGNMENT_KEY)


def assign_bridge_sdl(system):
    """Preserve the roadway surfacing and include the four retained steel rails."""
    from core.environmental_loads import model_signature
    from core.load_system import GRAVITY

    if not any(load.case_id == "SDL" for load in system.assignments):
        system, _ = assign_wearing_course(system)
    if not system.model.project_metadata.get("deck_use") or "SDL_RAIL" in system.cases:
        return system, None
    legacy_rails = [load for load in system.assignments if load.case_id == "SDL"
                    and load.meta.get("sdl_item") == "steel_rails" and load.origin == "environmental"]
    if legacy_rails:
        source = legacy_rails[0].source
        case = system.add_case("SDL_RAIL", "SDL", description=source)
        case.name = "SDL — permanent steel rails (DC)"
        for load in legacy_rails:
            load.case_id = case.id
        system.cases["SDL"].description = system.cases["SDL"].description.removesuffix("\n\n" + source)
        for combo in system.combinations:
            if "SDL" in combo["factors"]:
                combo["factors"].setdefault(case.id, combo["factors"]["SDL"])
        return system, None

    model = system.model
    lines = deck_receiving_lines(model)
    ys = [y for y, _ in lines]
    center = (ys[0] + ys[-1]) / 2
    layout = cross_section(model.project_metadata.get("transport_deck_widths"))
    loads = defaultdict(float)
    for track in ("rail_1", "rail_2"):
        y = center + sum(layout[track])/2
        for rail_y in (y-RAIL_GAUGE_M/2, y+RAIL_GAUGE_M/2):
            for path, share in deck_load_paths(lines, ys, rail_y):
                for mid in path:
                    loads[mid] += share * 60.21 * GRAVITY
    source = (
        "Four 60E1 rails assumed for the retained two-track deck. Each rail is 60.21 kg/m "
        "per ArcelorMittal EN 13674-1 profile data. Rail centerlines use the 1.435 m LRT gauge. "
        "Steel rails only. Fasteners, sleepers or track slab, ballast and fixed services require their own inventory. "
        "https://rails.arcelormittal.com/profiles/transport-rails/european-standards/rail-uic60-60e1/"
    )
    case = system.add_case("SDL_RAIL", "SDL", description=source)
    case.name = "SDL — permanent steel rails (DC)"
    signature = model_signature(model)
    for mid, intensity in sorted(loads.items()):
        system.add_assignment(case.id, "member_uniform", "60E1 steel rails", source, intensity, "N/m",
                              target=mid, origin="environmental",
                              meta={"sdl_item": "steel_rails", "model_signature": signature})
    return system, None


def assign_live_roadway(system):
    return assign_roadway_pressure(system, "LIVE", HL93_LANE_KN_M / HL93_STRIP_M,
                                   "HL-93 nominal lane component", ROADWAY_LIVE_SOURCE,
                                   "live_item", "hl93_lane", strip_width=HL93_STRIP_M,
                                   supersedes="static_roadway")


def assign_active_transport(system):
    """Add independent footway and cycleway cases for the retained bridge facilities."""
    footway_basis = "DPWH bridge plan 25A00300 uses 3.60 kPa for bridge pedestrian loading."
    cycleway_basis = (
        "Project adopts the 3.60 kPa footway pressure for the cycleway as a uniform occupancy assumption. "
        "Confirm maintenance vehicles, concentrated actions and vibration criteria separately."
    )
    for facility, source in (("footway", footway_basis), ("cycleway", cycleway_basis)):
        key = f"LIVE_{facility.upper()}"
        if key in system.cases:
            continue
        system, _ = assign_roadway_pressure(
            system, key, 3.60, f"{facility.title()} distributed live load", source,
            "live_item", facility, facilities=(facility,), category="LIVE",
        )
        system.cases[key].name = f"LIVE — {facility} (3.60 kPa)"
    return system


def assign_deck_slab(system, thickness, unit_weight, coverage, source):
    """Represent a slab outside the frame member inventory as a permanent DC load."""
    from core.dashboard_load_analysis import restore_loads, serialize_loads
    from core.environmental_loads import model_signature, scalar
    from core.structural_model import StructuralModel

    thickness = scalar(thickness, "slab thickness", positive=True)
    unit_weight = scalar(unit_weight, "slab unit weight", positive=True)
    if not source.strip() or coverage not in {"full", "road"}:
        raise ValueError("Record the slab source and choose the areas covered by it.")
    case = system.cases.get("DEAD")
    if case is None or not case.active or case.category != "DEAD":
        raise ValueError("Enable the DEAD case before adding permanent slab loads.")
    facilities = (key for key, _ in FACILITIES if coverage == "full" or key.startswith("lane_"))
    pressure = thickness * unit_weight
    model = system.model
    loads = deck_pressure_loads(model, pressure, facilities)
    updated = restore_loads(StructuralModel.from_dict(model.to_dict()), serialize_loads(system))
    updated.assignments = [a for a in updated.assignments
                           if not (a.case_id == "DEAD" and a.meta.get("sdl_item") == "deck_slab")]
    meta = dict(sdl_item="deck_slab", model_signature=model_signature(model),
                slab_thickness_m=thickness, unit_weight_kn_m3=unit_weight, coverage=coverage,
                pressure_kpa=pressure)
    for mid, intensity, _ in loads:
        updated.add_assignment("DEAD", "member_uniform", "Permanent deck slab (DC)", source.strip(),
                               intensity, "kN/m", target=mid, origin="environmental", meta=meta)
    updated.model = model
    return updated, sum(q*length for _, q, length in loads)


def assign_road_braking(system):
    """Place the longitudinal BR resultant on each four-lane carriageway."""
    from core.dashboard_load_analysis import restore_loads, serialize_loads
    from core.environmental_loads import model_signature

    model = system.model
    lines = deck_receiving_lines(model)
    length = sum(end-start for start, end, _ in lines[0][1])
    presence, height = .65, 1.8288
    truck, tandem = 325., 216.
    lane = HL93_LANE_KN_M * length
    per_lane = max(.25*truck, .25*tandem, .05*(truck+lane), .05*(tandem+lane))
    signature = model_signature(model)
    updated = restore_loads(model, serialize_loads(system))
    for axis, sign, lanes in (("POS", 1, range(1, 5)), ("NEG", -1, range(5, 9))):
        case_id = f"BR_ROAD_{axis}_X"
        if case_id in updated.cases:
            continue
        direction = "+X" if sign > 0 else "−X"
        source = (
            "AASHTO LRFD §3.6.4 as summarized by FHWA NHI-15-047 §3.4.10. "
            f"Assume lanes {lanes.start}–{lanes.stop-1} carry traffic toward {direction}. "
            f"Use the full modeled {length:g} m deck as the loaded length. "
            f"Per lane: max of 25% of truck or tandem weight and 5% of vehicle plus lane load = "
            f"{per_lane:.3f} kN before the 0.65 multiple presence factor. "
            f"Four lanes give {4 * presence * per_lane:.3f} kN. "
            "The roadway elevation is modeled at top-chord level. The 1.8288 m load height is represented "
            "by a deck-level axial force and equivalent global Y couple. No dynamic allowance on BR."
        )
        case = updated.add_case(case_id, "LIVE", description=source)
        case.name = f"ROAD BR — lanes {lanes.start}–{lanes.stop-1} {direction}"
        node_forces = defaultdict(float)
        for mid, intensity, span in roadway_pressure_loads(
            model, presence * per_lane / (HL93_STRIP_M * length), HL93_STRIP_M, lanes,
        ):
            member = model.members[mid]
            for node in (member.node_i, member.node_j):
                node_forces[node] += intensity * span / 2
        for node, force in sorted(node_forces.items()):
            meta = {"model_signature": signature, "live_item": "road_braking"}
            updated.add_assignment(case_id, "nodal", "Road braking force", source,
                                   force, "kN", (sign, 0, 0), target=node, origin="environmental", meta=meta)
            updated.add_assignment(case_id, "nodal_moment", "Road braking height couple", source,
                                   force * height, "kN*m", (0, sign, 0), target=node, origin="environmental", meta=meta)
    return updated


def add_hl93_vehicles(system):
    """Seed single-lane and simultaneous truck and tandem sweeps."""
    from core.environmental_loads import model_signature

    model = system.model
    lines = deck_receiving_lines(model)
    ys = [y for y, _ in lines]
    center = (ys[0] + ys[-1]) / 2
    layout = cross_section(model.project_metadata.get("transport_deck_widths"))
    length = sum(b - a for a, b, _ in lines[0][1])
    signature = model_signature(model)
    names = {v["name"] for v in system.vehicles}
    vehicles = []
    variants = (
        ("truck 4.30 m", ((0., 35.), (4.3, 145.), (8.6, 145.))),
        ("truck 9.10 m", ((0., 35.), (4.3, 145.), (13.4, 145.))),
        ("tandem", ((0., 108.), (1.2, 108.))),
    )
    lane_paths = {i: deck_load_paths(lines, ys, center + sum(layout[f"lane_{i}"])/2)
                  for i in range(1, 9)}
    patterns = [(f"lane {i} {axis}", (i,), (), reverse)
                for i in range(1, 9) for reverse, axis in ((False, "+X"), (True, "−X"))]
    for block, reverse, axis in ((range(1, 5), False, "+X"), (range(5, 9), True, "−X")):
        for count in (2, 3, 4):
            for lanes in combinations(block, count):
                label = ",".join(map(str, lanes))
                patterns.append((f"lanes {label} {axis}", lanes, (), reverse))
    patterns.append(("lanes 1–8 opposing", tuple(range(1, 5)), tuple(range(5, 9)), False))

    for label, forward, opposing, reverse in patterns:
        lanes = forward + opposing
        presence = {1: 1.20, 2: 1., 3: .85}.get(len(lanes), .65)
        paths = [share for lane in forward for share in lane_paths[lane]]
        lane_loads = [(mid, intensity) for mid, intensity, _ in roadway_pressure_loads(
            model, presence * HL93_LANE_KN_M / HL93_STRIP_M, HL93_STRIP_M, lanes=lanes)]
        configurations = (*variants, ("fatigue truck", variants[1][1])) if len(lanes) == 1 else variants
        for vehicle, axles in configurations:
            prefix, axis = label.rsplit(" ", 1)
            name = f"HL-93 {prefix} {vehicle} {axis}"
            if name in names:
                continue
            if vehicle == "fatigue truck":
                vehicles.append(dict(
                    name=name, case_id="LIVE", path=paths[0][0], load_paths=paths,
                    loaded_lanes=list(lanes), reverse=reverse,
                    axles=[(x, 1.15 * force) for x, force in axles],
                    start=0., end=length + axles[-1][0], step=5., model_signature=signature,
                    highway_fatigue=True,
                    source=("DPWH metric HL-93 axles and FHWA NHI-15-047 Figure 4.4.3.2.2-5. "
                            "Single truck with fixed 9.10 m rear spacing and 15% axle impact. "
                            "No lane UDL or multiple-presence factor."),
                ))
                continue
            vehicles.append(dict(
                name=name, case_id="LIVE", path=paths[0][0], load_paths=paths,
                opposing_paths=[share for lane in opposing for share in lane_paths[lane]],
                loaded_lanes=list(lanes), presence_factor=presence,
                reverse=reverse, axles=[(x, presence * 1.33 * force) for x, force in axles],
                lane_loads=lane_loads, start=0., end=length + axles[-1][0],
                step=5., model_signature=signature,
                source=(f"DPWH plan 25A00300 HL-93 and FHWA NHI-15-047. Presence factor {presence:.2f}; "
                        "33% axle impact. Vehicles use the same axle configuration and shared span position."),
            ))
    system.vehicles.extend(vehicles)


def deck_load_paths(lines, ys, y):
    right = bisect_right(ys, y)
    if not 0 < right < len(ys):
        raise ValueError("The load center must lie between the modeled deck chords.")
    fraction = (y - ys[right-1]) / (ys[right] - ys[right-1])
    return [([mid for _, _, mid in row], weight)
            for (_, row), weight in zip(lines[right-1:right+1], (1-fraction, fraction))
            if weight > 0.]


def lrt_axles(cars):
    return [(round(23.30*car + x, 3), 163.) for car in range(cars) for x in (0., 2., 15.8, 17.8)]


def concurrent_road_rail(model, name, road, cars, tracks, stationary_front):
    """Superimpose a fixed rail occupancy on a swept highway traffic pattern."""
    from core.environmental_loads import model_signature
    from core.vehicle_analysis import configuration

    signature = model_signature(model)
    if "lane_loads" not in road or road.get("model_signature") != signature:
        raise ValueError("Select a current HL-93 highway case with its matching lane load.")
    if not name.strip() or cars not in (4, 6) or tracks not in ((1,), (2,), (1, 2)):
        raise ValueError("Enter a case name and choose a four- or six-car rail occupancy.")
    lines = deck_receiving_lines(model)
    ys = [y for y, _ in lines]
    center = (ys[0] + ys[-1])/2
    layout = cross_section(model.project_metadata.get("transport_deck_widths"))
    length = sum(b-a for a, b, _ in lines[0][1])
    axles = lrt_axles(cars)
    if not isfinite(stationary_front) or not axles[-1][0] <= stationary_front <= length:
        raise ValueError(f"Stationary train front must be {axles[-1][0]:g}–{length:g} m from global X minimum.")
    paths = [
        share for track in tracks for share in deck_load_paths(lines, ys, center + sum(layout[f"rail_{track}"])/2)
    ]
    data = dict(
        road, name=name.strip(), active=True,
        stationary_vehicle=dict(paths=paths, axles=axles, front=stationary_front),
        concurrent_rail=True,
        source=(f"{road['name']} with static JICA LRT Line 2 occupancy. "
                f"{cars} cars on track(s) {', '.join(map(str, tracks))}, at front station {stationary_front:g} m "
                "from global X minimum. Highway effects use the selected HL-93 pattern. "
                "Rail axle loads are nominal and unamplified. Simultaneous occupancy pattern only."),
    )
    configuration(model, data)
    return data


def lrt_derailment(model, name, cars, track, offset, stationary_front, reverse, step):
    """Build a global-frame accidental pattern with one moving derailed train."""
    from core.environmental_loads import model_signature
    from core.vehicle_analysis import configuration

    if cars not in (4, 6) or track not in (1, 2):
        raise ValueError("Select four or six cars and derailed track one or two.")
    if not name.strip() or not isfinite(offset) or offset == 0:
        raise ValueError("Enter a case name and a finite, nonzero transverse wheel-path offset.")
    lines = deck_receiving_lines(model)
    ys = [y for y, _ in lines]
    center = (ys[0] + ys[-1])/2
    layout = cross_section(model.project_metadata.get("transport_deck_widths"))
    length = sum(b-a for a, b, _ in lines[0][1])
    axle_rows = lrt_axles(cars)
    if not isfinite(stationary_front) or not axle_rows[-1][0] <= stationary_front <= length:
        raise ValueError(f"Stationary train front must be {axle_rows[-1][0]:g}–{length:g} m from global X minimum.")
    track_y = center + sum(layout[f"rail_{track}"])/2
    other_y = center + sum(layout[f"rail_{3-track}"])/2
    moving = deck_load_paths(lines, ys, track_y + offset)
    stationary = deck_load_paths(lines, ys, other_y)
    data = dict(
        name=name.strip(), path=moving[0][0], load_paths=moving, reverse=reverse,
        axles=[(x, 1.30*force) for x, force in axle_rows], start=0., end=length+axle_rows[-1][0],
        step=step, model_signature=model_signature(model), rail_model="JICA_LRT2",
        derailment_track=track, derailment_offset_m=offset,
        stationary_vehicle=dict(paths=stationary, axles=axle_rows, front=stationary_front),
        source=("JICA LRT Line 2 §3.5.1.1(5), 1.30 times derailed wheel loads for the global superstructure. "
                f"Track {track} displaced {offset:+g} m in global Y. Track {3-track} carries an unamplified "
                f"{cars}-car train fixed at front station {stationary_front:g} m from global X minimum. "
                "Transverse offset and stationary position require the adopted project geometry. "
                "The separate 2.0 deck-slab factor requires a deck element model. "
                "https://openjicareport.jica.go.jp/pdf/1000023378_01.pdf#page=149"),
    )
    configuration(model, data)
    return data


def add_lrt_vehicles(system):
    """Add static vertical train sweeps based on the Philippine LRT Line 2 design train."""
    from core.environmental_loads import model_signature

    model = system.model
    lines = deck_receiving_lines(model)
    ys = [y for y, _ in lines]
    center = (ys[0] + ys[-1]) / 2
    layout = cross_section(model.project_metadata.get("transport_deck_widths"))
    length = sum(b-a for a, b, _ in lines[0][1])
    track_centers = [center + sum(layout[key])/2 for key in ("rail_1", "rail_2")]
    track_paths = [deck_load_paths(lines, ys, y) for y in track_centers]
    gauge = RAIL_GAUGE_M
    wheel_paths = [(deck_load_paths(lines, ys, y-gauge/2), deck_load_paths(lines, ys, y+gauge/2))
                   for y in track_centers]
    signature = model_signature(model)
    source = (
        "JICA LRT Line 2 East and West Extension, §3.5.1.1 and Figure 3.5-1. "
        "163 kN per axle. Four-car axle layout uses the static load diagram; the six-car case repeats "
        "the same 23.30 m car pitch and four-axle pattern. No dynamic or load factors. "
        "For both tracks, the trains are abreast and travel in the same direction. "
        "https://openjicareport.jica.go.jp/pdf/1000023378_01.pdf#page=149 "
    )
    existing = {v["name"] for v in system.vehicles}
    for cars in (4, 6):
        axles = lrt_axles(cars)
        for label, tracks in (("track 1", (0,)), ("track 2", (1,)), ("both tracks", (0, 1))):
            paths = [share for track in tracks for share in track_paths[track]]
            for reverse, direction in ((False, "+X"), (True, "−X")):
                base_name = f"LRT {cars}-car {label} {direction}"
                for action, ratio in (("", 0.), ("normal braking", .15), ("emergency braking", .30)):
                    name = f"{base_name} · {action}" if action else base_name
                    if name not in existing:
                        action_basis = (f" Concurrent vertical load and {ratio:.0%} longitudinal {action} "
                                        "at the modeled top-deck level." if action else " Vertical loads only.")
                        system.vehicles.append(dict(
                            name=name, path=paths[0][0], load_paths=paths, reverse=reverse, axles=axles,
                            start=0., end=length + axles[-1][0], step=5., model_signature=signature,
                            rail_model="JICA_LRT2", rail_braking=ratio, source=source + action_basis,
                        ))
                for signs in product((-1, 1), repeat=len(tracks)):
                    options = " / ".join(f"T{track+1} {'+Y' if sign > 0 else '−Y'}"
                                         for track, sign in zip(tracks, signs))
                    name = f"{base_name} · roll {options}"
                    if name in existing:
                        continue
                    roll_paths = [
                        (route, fraction * wheel_share)
                        for track, sign in zip(tracks, signs)
                        for shares, wheel_share in zip(wheel_paths[track], (.5-.1*sign, .5+.1*sign))
                        for route, fraction in shares
                    ]
                    system.vehicles.append(dict(
                        name=name, path=paths[0][0], load_paths=roll_paths, reverse=reverse, axles=axles,
                        start=0., end=length + axles[-1][0], step=5., model_signature=signature,
                        rail_model="JICA_LRT2", rail_roll=list(zip(tracks, signs)),
                        source=source + "Rolling load from §3.5.1.1(3). Shift 10% of the axle weight "
                        "from one rail to the other. Rail spacing 1.435 m per Table 3.6-2. "
                        f"Heavier rails: {options}.",
                    ))


def assign_roadway_pressure(system, case_id, pressure, label, source, item_key, item_value,
                            *, strip_width=None, supersedes=None, facilities=None, category=None):
    from core.dashboard_load_analysis import restore_loads, serialize_loads
    from core.environmental_loads import model_signature

    model = system.model
    loads = (roadway_pressure_loads(model, pressure, strip_width) if facilities is None
             else deck_pressure_loads(model, pressure, facilities, strip_width))
    updated = restore_loads(model, serialize_loads(system))
    category = category or case_id
    case = updated.cases.get(case_id) or updated.add_case(case_id, category)
    if case.self_weight or case.category != category:
        raise ValueError(f"{case_id} must be a separate load case without self-weight.")
    accepted_items = {item_value} if supersedes is None else {item_value, supersedes}
    if any(a.case_id == case_id and a.meta.get(item_key) not in accepted_items
           for a in updated.assignments):
        raise ValueError(f"{case_id} already has assignments. Review them for overlapping roadway loads first.")
    updated.assignments = [a for a in updated.assignments if a.case_id != case_id]
    case.active = True
    case.description = source
    signature = model_signature(model)
    for member, intensity, _ in loads:
        updated.add_assignment(case_id, "member_uniform", label, source,
                               intensity, "kN/m", target=member, origin="environmental",
                               meta={item_key: item_value, "model_signature": signature,
                                     "pressure_kpa": pressure,
                                     "effective_strip_width_m": intensity / pressure})
    return updated, sum(intensity * length for _, intensity, length in loads)
