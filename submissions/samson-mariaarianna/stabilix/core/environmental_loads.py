"""Mechanics for project-supplied bridge wind and equivalent static earthquake actions."""
import hashlib
import json
import math

import numpy as np

from core.load_system import GRAVITY
from core.structural_model import DEFAULT_MATERIAL, DEFAULT_SECTION

UNVERIFIED = "UNVERIFIED — REQUIRES CODE REFERENCE CONFIRMATION"
REFERENCES = {
    "WIND": "For DPWH DGCS Volume 5 review, identify the adopted wind provision and "
            "document the directional wind-on-structure (WS) loads. This tool applies "
            "horizontal member line loads. Review wind on traffic (WL), vertical wind, "
            "load eccentricity and long-span aerodynamic effects separately.",
    "SEISMIC": "DPWH LRFD BSDS 2013 with 2019 Interim Revisions (D.O. 18 s. 2020). "
               "Confirm seismic classification, site spectrum, analysis method and directional effects.",

}


def model_signature(model):
    data = model.to_dict()
    fields = ("nodes", "members", "materials", "sections", "supports")
    basis = [data[key] for key in fields]
    widths = model.project_metadata.get("transport_deck_widths")
    if widths:
        basis.append(widths)
    return hashlib.sha256(json.dumps(basis, sort_keys=True).encode()).hexdigest()


def scalar(value, label, *, positive=False, nonnegative=False):
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Enter a number for {label}.") from None
    if not math.isfinite(result) or (positive and result <= 0) or (nonnegative and result < 0):
        raise ValueError(f"Invalid value for {label}.")
    return result


def horizontal(degrees):
    radians = math.radians(scalar(degrees, "direction"))
    return np.array((math.cos(radians), math.sin(radians), 0.))


def nscp_velocity_exposure(exposure, height):
    """NSCP 2015 Table 207D.3-1 and terrain constants from Table 207A.9-1."""
    constants = {"B": (7., 365.76), "C": (9.5, 274.32), "D": (11.5, 213.36)}
    exposure = exposure.strip().upper()
    if exposure not in constants:
        raise ValueError("Automatic Kz requires exposure B, C, or D.")
    alpha, gradient_height = constants[exposure]
    height = scalar(height, "member height above the wind datum", nonnegative=True)
    if height > gradient_height:
        raise ValueError("Member height exceeds the NSCP terrain gradient height.")
    return 2.01 * (max(height, 4.57) / gradient_height)**(2 / alpha)


def wind_actions(model, inputs, members):
    """Return reference pressure and member actions for the adopted wind procedure."""
    basic = scalar(inputs["basic_speed"], "basic design wind speed", positive=True)
    nscp = bool(inputs.get("kd") or inputs.get("kzt"))
    datum = inputs.get("height_datum", "")
    automatic_kz = bool(nscp and datum is not None and str(datum).strip())
    if automatic_kz:
        datum = scalar(datum, "global Z wind datum")
    if nscp:
        kd = scalar(inputs.get("kd"), "NSCP directionality factor Kd", positive=True)
        kzt = scalar(inputs.get("kzt"), "NSCP topographic factor Kzt", positive=True)
        q = .613 * kd * kzt * basic**2
    else:
        speed = scalar(inputs["speed"], "adopted site wind speed", positive=True)
        density = scalar(inputs["density"], "air density", positive=True)
        q = .5 * density * speed**2
    gust = scalar(inputs["gust"], "adopted pressure multiplier", positive=True)
    direction = horizontal(inputs["direction"])
    results = []
    for mid, breadth, area_factor, coefficient, *height_factors in members:
        m = model.members.get(mid)
        if m is None:
            raise ValueError(f"Unknown member {mid}.")
        kz = 1.
        if automatic_kz:
            if height_factors:
                raise ValueError("Omit row Kz when a global Z wind datum is entered.")
            midpoint_z = (model.nodes[m.node_i].z + model.nodes[m.node_j].z)/2
            kz = nscp_velocity_exposure(inputs["exposure"], midpoint_z - datum)
        elif nscp:
            if len(height_factors) != 1:
                raise ValueError("Each NSCP wind row needs a height exposure coefficient Kz.")
            kz = scalar(height_factors[0], "member Kz", positive=True)
        breadth = scalar(breadth, "projected breadth", positive=True)
        area_factor = scalar(area_factor, "effective-area factor", nonnegative=True)
        if area_factor > 1:
            raise ValueError("The effective-area factor must be between zero and one.")
        coefficient = scalar(coefficient, "net force coefficient")
        axis = np.subtract(model.nodes[m.node_j].coords(), model.nodes[m.node_i].coords())
        length = np.linalg.norm(axis)
        if not length:
            raise ValueError(f"Member {mid} has zero length.")
        area = breadth * np.linalg.norm(np.cross(axis, direction)) * area_factor
        pressure = q * kz * gust * coefficient
        force = pressure * area
        results.append((mid, float(area), pressure, float(force), float(force / length)))
    if not results or not all(math.isfinite(value) for row in results for value in row[1:]):
        raise ValueError("Wind requires finite input and at least one selected member.")
    return q, direction, results


def seismic_actions(model, inputs, extra_mass, pattern, *, reference_shear_n=None):
    """Lump member mass at its ends and distribute an adopted equivalent static base shear."""
    if reference_shear_n is None:
        coefficient = scalar(inputs["coefficient"], "adopted base-shear coefficient", positive=True)
        period = scalar(inputs["period"], "adopted period", positive=True)
    else:
        period = None
    offset = scalar(inputs["offset"], "signed eccentricity")
    direction = horizontal(inputs["direction"])
    masses = dict.fromkeys(model.nodes, 0.)
    connected = set()
    for m in model.members.values():
        material, section = model.materials.get(m.material), model.sections.get(m.section)
        if (material is None or section is None or m.material == DEFAULT_MATERIAL or m.section == DEFAULT_SECTION):
            raise ValueError(f"Member {m.id} requires an assigned material and section.")
        length = math.dist(model.nodes[m.node_i].coords(), model.nodes[m.node_j].coords())
        if not math.isfinite(length) or length <= 0:
            raise ValueError(f"Invalid length for member {m.id}.")
        half = scalar(material.density, "material density", positive=True) * scalar(section.A, "section area", positive=True) * length / 2
        masses[m.node_i] += half
        masses[m.node_j] += half
        connected.update((m.node_i, m.node_j))
    structural_mass = sum(masses.values())
    for nid, mass in extra_mass.items():
        if nid not in connected:
            raise ValueError(f"Additional mass node {nid} must be connected.")
        masses[nid] += scalar(mass, "additional permanent mass", nonnegative=True)
    if pattern and set(pattern) != {nid for nid, mass in masses.items() if mass > 0}:
        raise ValueError("Supply a distribution factor for every node with mass, or leave the pattern blank.")
    weight = GRAVITY * sum(masses.values())
    shear = (coefficient * weight if reference_shear_n is None else
             scalar(reference_shear_n, "reference base shear", positive=True))
    factors = {nid: mass * scalar(pattern.get(nid, 1.), "distribution factor", nonnegative=True)
               for nid, mass in masses.items() if mass > 0}
    denominator = sum(factors.values())
    if not denominator or not math.isfinite(shear) or not math.isfinite(denominator):
        raise ValueError("The project requires finite seismic weight and a nonzero force distribution.")
    rows = [(nid, masses[nid], float(shear * factor / denominator),
             float(-offset * shear * factor / denominator)) for nid, factor in factors.items()]
    if not all(math.isfinite(value) for row in rows for value in row[1:]):
        raise ValueError("The resulting seismic force or moment is outside the numerical range.")
    return structural_mass, weight, period, shear, direction, rows


def deck_sdl_seismic_mass(system):
    """Convert explicitly generated deck permanent loads to nodal mass."""
    model = system.model
    masses = {}
    signature = model_signature(model)
    for load in system.assignments:
        if (load.case_id not in {"DEAD", "SDL", "SDL_RAIL"} or not system.cases[load.case_id].active
                or load.status != "applied" or load.meta.get("sdl_item") not in
                {"roadway_wearing_course", "steel_rails", "deck_slab"}):
            continue
        if load.meta.get("model_signature") != signature:
            raise ValueError("The generated deck SDL is stale. Update it before including it as seismic mass.")
        member = model.members[load.target]
        a, b = (model.nodes[node].coords() for node in (member.node_i, member.node_j))
        half_mass = load.si_magnitude() * math.dist(a, b) / (2 * GRAVITY)
        for node in (member.node_i, member.node_j):
            masses[node] = masses.get(node, 0.) + half_mass
    return masses


def seismic_mass_signature(wearing_masses):
    return hashlib.sha256(json.dumps(sorted(wearing_masses.items())).encode()).hexdigest()


REFERENCE_SEISMIC_DIRECTIONS = (
    ("SEISMIC", "+X", (1., 0., 0.)),
    ("SEISMIC_NEG_X", "−X", (-1., 0., 0.)),
    ("SEISMIC_POS_Y", "+Y", (0., 1., 0.)),
    ("SEISMIC_NEG_Y", "−Y", (0., -1., 0.)),
)


def assign_reference_seismic(system):
    from core.dashboard_load_analysis import restore_loads, serialize_loads

    model = system.model
    if not any(member.group.upper() == "ARCH_CHORD" for member in model.members.values()):
        raise ValueError("The reference seismic case is scoped to the arch bridge model.")
    deck_mass = deck_sdl_seismic_mass(system)
    shear_n = 1_000_000.
    inputs = {"direction": 0., "offset": 0.}
    _, weight, _, _, _, rows = seismic_actions(
        model, inputs, deck_mass, {}, reference_shear_n=shear_n
    )
    source = (
        "Reference seismic screening with 1,000 kN base shear distributed by nodal mass. "
        "NSCP 2015 Section 208 provides background. ASCE 7-02 Section 9.14.1.1 excludes vehicular "
        "and railroad bridges from its nonbuilding provisions. A bridge-specific procedure, site spectrum, "
        "verified seismic mass inventory and bearing behavior are required for design."
    )
    updated = restore_loads(model, serialize_loads(system))
    signature = model_signature(model)
    mass_signature = seismic_mass_signature(deck_mass)
    for case_id, axis, direction in REFERENCE_SEISMIC_DIRECTIONS:
        existing = [load for load in updated.assignments if load.case_id == case_id]
        case = updated.cases.get(case_id)
        if (case and (not case.active or case.category != "SEISMIC" or case.self_weight)
                or any(not load.meta.get("reference_seismic") or load.status != "applied" for load in existing)
                or any(record["case_id"] == case_id for record in updated.thermal)):
            continue
        if case is None:
            case = updated.add_case(case_id, "SEISMIC")
        case.name = f"SEISMIC {axis} — reference screening"
        case.description = (
            f"{source} Direction {axis}. Included weight {weight / 1000:,.3f} kN, "
            f"including {sum(deck_mass.values()) * GRAVITY / 1000:,.3f} kN of generated deck SDL."
        )
        updated.assignments = [load for load in updated.assignments if load.case_id != case_id]
        for node, mass, force, _ in rows:
            updated.add_assignment(
                case_id, "nodal", f"Reference seismic {axis}", case.description,
                force / 1000, "kN", direction, target=node, origin="environmental",
                meta={"environmental_kind": "SEISMIC", "reference_seismic": True,
                      "model_signature": signature, "nodal_mass_kg": mass, "mass_basis_version": 3,
                      "wearing_mass_signature": mass_signature},
            )
    return updated, shear_n / 1000
