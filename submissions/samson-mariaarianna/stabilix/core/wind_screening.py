"""Bridge wind reference actions on the modeled steel frame and deck."""
from collections import defaultdict
import numpy as np
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QPainterPath, QPolygonF
from scipy.spatial import ConvexHull

from core.environmental_loads import model_signature
from core.roadway_sdl import WIDTH, deck_load_paths, deck_receiving_lines

SOURCE = (
    "Preliminary transverse wind-on-structure screening. FHWA NHI-15-047 Table 3.5.1.2-2, "
    "nominal 100 mph base pressures (0.075 ksf arch/truss; 0.050 ksf deck girders). "
    "Overlapping steel projections counted once, assigned by windward member depth. "
    "NSCP 2015 Section 207D and ASCE 7-02 Section 6.5 explain velocity pressure and force "
    "coefficients. Their generic coefficients are not adopted for this arch. "
    "Confirm site wind, shielding, wind on traffic, deck uplift and aeroelastic response."
)
SKEW_PRESSURES = {
    15: ((.070, .012), (.044, .006)),
    30: ((.065, .028), (.041, .012)),
    45: ((.047, .041), (.033, .016)),
    60: ((.024, .050), (.017, .019)),
}


def projected_area(path):
    total = 0.
    for polygon in path.toFillPolygons():
        points = np.asarray([(point.x(), point.y()) for point in polygon])
        x, z = points.T
        total += abs(x @ np.roll(z, -1) - z @ np.roll(x, -1)) / 2
    return total


def assign_shielded_wind(system, case_id="WIND", sign=1):
    from core.dashboard_load_analysis import restore_loads, serialize_loads
    from rendering.solid_bridge_geometry import member_mesh, section_rectangles

    model = system.model
    deck_receiving_lines(model)
    if not any(member.group.upper() == "ARCH_CHORD" for member in model.members.values()):
        raise ValueError("The nominal WS study requires a steel arch model.")
    profiles = {key: section_rectangles(section) for key, section in model.sections.items()}
    projections = []
    for mid, member in model.members.items():
        profile, description = profiles.get(member.section, (None, ""))
        if not profile or "simplified" in description:
            raise ValueError("Nominal WS requires documented section profiles.")
        vertices, _ = member_mesh(model, member, profile)
        points = vertices[:, [0, 2]]
        hull = ConvexHull(points)
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(*point) for point in points[hull.vertices]]))
        path.closeSubpath()
        a, b = (np.asarray(model.nodes[n].coords()) for n in (member.node_i, member.node_j))
        pressure = (.050 if member.group.upper() in {"DECK_CHORD", "FLOOR_BEAM"} else .075) * 47.88025898033584
        projections.append(((a[1] + b[1]) / 2, mid, path, pressure, np.linalg.norm(b - a)))
    updated = restore_loads(model, serialize_loads(system))
    case = updated.cases.get(case_id) or updated.add_case(case_id, "WIND")
    axis = "+Y" if sign > 0 else "−Y"
    case.name = f"WIND {axis} — transverse screening"
    case.description = f"{SOURCE} Applied direction {axis}."
    signature = model_signature(model)
    covered = QPainterPath()
    for _, mid, path, pressure, length in sorted(projections, key=lambda row: (sign * row[0], row[1])):
        visible = projected_area(path.subtracted(covered))
        if visible <= 1e-8:
            continue
        covered = covered.united(path)
        updated.add_assignment(
            case_id, "member_uniform", f"Shielded transverse WS {axis}", case.description,
            pressure * visible / length, "kN/m", (0, sign, 0), target=mid,
            origin="environmental",
            meta={"environmental_kind": "WIND", "model_signature": signature,
                  "projected_area_m2": visible, "pressure_kpa": pressure, "reference_wind": True},
        )
    return updated, None


def assign_deck_wind(system):
    """Add the FHWA transverse traffic-wind and eccentric uplift reference patterns."""
    from core.dashboard_load_analysis import restore_loads, serialize_loads

    model = system.model
    lines = deck_receiving_lines(model)
    ys = [y for y, _ in lines]
    center = (ys[0] + ys[-1])/2
    signature = model_signature(model)
    updated = restore_loads(model, serialize_loads(system))
    reference = " https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=124"
    for axis, sign in (("POS", 1), ("NEG", -1)):
        direction = "+Y" if sign > 0 else "−Y"
        traffic = f"WIND_WL_{axis}_Y"
        uplift = f"WIND_UPLIFT_{axis}_Y"
        if traffic not in updated.cases:
            source = (f"FHWA NHI-15-047 §3.5.1.3. Nominal perpendicular road-traffic wind {direction}, "
                      "0.10 klf over the modeled span. The centerline transfer includes "
                      "the overturning couple from the 1.8288 m height above the modeled deck. "
                      "Pair with compatible traffic and wind-on-structure conditions." + reference)
            case = updated.add_case(traffic, "WIND", description=source)
            case.name = f"WIND WL — road traffic {direction}"
            nodal = defaultdict(float)
            line_load = .10 * 4.4482216152605 / .3048
            for path, fraction in deck_load_paths(lines, ys, center):
                for mid in path:
                    member = model.members[mid]
                    length = updated.member_length(mid)
                    for nid in (member.node_i, member.node_j):
                        nodal[nid] += line_load * fraction * length / 2
            for nid, force in sorted(nodal.items()):
                meta = {"model_signature": signature, "wind_action": "WL"}
                updated.add_assignment(traffic, "nodal", "Wind on roadway traffic", source,
                                       force, "kN", (0, sign, 0), target=nid, origin="environmental", meta=meta)
                updated.add_assignment(traffic, "nodal_moment", "Traffic wind height couple", source,
                                       1.8288*force, "kN*m", (-sign, 0, 0), target=nid, origin="environmental", meta=meta)
        if uplift not in updated.cases:
            source = (f"FHWA NHI-15-047 §3.5.2. Nominal upward pressure of 0.020 ksf over the modeled "
                      f"{WIDTH:g} m deck width, transferred as a line load at the windward quarter point "
                      f"for wind toward {direction}. Pair with perpendicular wind on structure. "
                      "Keep separate from wind on live load." + reference)
            case = updated.add_case(uplift, "WIND", description=source)
            case.name = f"WIND — deck uplift for {direction}"
            line_load = .020 * 47.88025898033584 * WIDTH
            for path, fraction in deck_load_paths(lines, ys, center-sign*WIDTH/4):
                for mid in path:
                    updated.add_assignment(
                        uplift, "member_uniform", "Windward quarter-point uplift", source,
                        line_load*fraction, "kN/m", (0, 0, 1), target=mid, origin="environmental",
                        meta={"model_signature": signature, "wind_action": "uplift"},
                    )
    return updated


def assign_skew_wind(system):
    """Apply paired longitudinal and transverse nominal wind pressures."""
    from core.dashboard_load_analysis import restore_loads, serialize_loads
    from core.structural_model import StructuralModel

    model = system.model
    signature = model_signature(model)
    added = False
    for case_id, side, y_sign in (("WIND", "POS", 1), ("WIND_NEG_Y", "NEG", -1)):
        case = system.cases.get(case_id)
        if case is None or not case.active:
            continue
        base = [load for load in system.assignments if load.case_id == case_id and load.status == "applied"
                and load.meta.get("model_signature") == signature and "projected_area_m2" in load.meta
                and (load.meta.get("reference_wind") or load.label == "Shielded transverse WS")]
        if not base:
            continue
        for angle, pressures in SKEW_PRESSURES.items():
            for along, x_sign in (("POS", 1), ("NEG", -1)):
                key = f"WIND_WS_{side}_Y_{along}_X_{angle}"
                if key in system.cases:
                    continue
                if not added:
                    system = restore_loads(StructuralModel.from_dict(model.to_dict()), serialize_loads(system))
                signs = f"{'+' if x_sign > 0 else '−'}X / {'+' if y_sign > 0 else '−'}Y"
                source = (
                    "FHWA NHI-15-047 Table 3.5.1.2-2, 100 mph nominal paired base pressures at "
                    f"{angle}° skew from transverse. {signs}. Both components act on the same "
                    "exposed side-elevation area. Member-centreline transfer preserves resultant force. "
                    "Site speed, height profile, minimums and long-span aerodynamic checks are separate. "
                    "https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=123"
                )
                generated = system.add_case(key, "WIND", description=source)
                generated.name = f"WIND WS — {angle}° {signs}"
                added = True
                for load in base:
                    mid = load.target
                    group = system.model.members[mid].group.upper()
                    lateral, longitudinal = pressures[int(group in {"DECK_CHORD", "FLOOR_BEAM"})]
                    area = load.meta["projected_area_m2"]
                    # The same area receives the nominal pair simultaneously.
                    vector = (x_sign*longitudinal, y_sign*lateral, 0.)
                    magnitude = np.linalg.norm(vector) * 47.88025898033584 * area / system.member_length(mid)
                    system.add_assignment(
                        key, "member_uniform", "Paired skew wind pressure", source,
                        magnitude, "kN/m", vector, target=mid, origin="environmental",
                        meta={"model_signature": signature, "wind_action": "WS_skew", "skew_deg": angle,
                              "projected_area_m2": area, "lateral_pressure_ksf": lateral,
                              "longitudinal_pressure_ksf": longitudinal},
                    )
    if added:
        system.model = model
    return system, added
