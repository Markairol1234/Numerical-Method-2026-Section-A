"""Solver-result mapping for the structural results page."""
import numpy as np

from core.dashboard_load_analysis import member_force_profile

MEMBER = (
    ("Axial force (kN)", 0, "kN"), ("Shear force Y (Vy)", 1, "kN"),
    ("Shear force Z (Vz)", 2, "kN"), ("Bending moment Y (My)", 4, "kN·m"),
    ("Bending moment Z (Mz)", 5, "kN·m"), ("Torsional moment (T)", 3, "kN·m"),
    ("Axial stress", 0, "kPa"),
)
NODE = (
    ("Translational displacements (UX, UY, UZ)", "displacement", None, "m"),
    *((f"Translational displacement ({axis})", "displacement", i, "m")
      for i, axis in enumerate(("UX", "UY", "UZ"))),
    ("Rotational displacements (RX, RY, RZ)", "displacement", -1, "rad"),
    *((f"Rotational displacement ({axis})", "displacement", i + 3, "rad")
      for i, axis in enumerate(("RX", "RY", "RZ"))),
    ("Support reactions (FX, FY, FZ, MX, MY, MZ)", "reaction", None, "kN"),
    *((f"Support reaction ({axis})", "reaction", i, "kN" if i < 3 else "kN·m")
      for i, axis in enumerate(("FX", "FY", "FZ", "MX", "MY", "MZ"))),
)


def member_profiles(model, result):
    """Recover only members with a complete, finite solver end-action pair."""
    profiles = {}
    for member in result.members:
        key = member["id"]
        actions = np.asarray(result.end_forces.get(key, ()))
        if actions.shape != (12,) or not np.all(np.isfinite(actions)):
            continue
        profiles[key] = member_force_profile(model, result, key, member=member, subdivisions=8)
    return profiles


def node_values(result, kind, component):
    vector = result.U if kind == "displacement" else result.reactions
    for nid, index in result.index.items():
        start = 6 * index
        row = vector[start:start+6]
        if len(row) != 6:
            continue
        if kind == "reaction":
            mask = result.fixed[start:start+6]
            if len(mask) != 6 or not (np.any(mask) if component is None else mask[component]):
                continue
            row = np.where(mask, row, 0.)
        if component is None:
            value = np.linalg.norm(row[:3])
        elif component == -1:
            value = np.linalg.norm(row[3:])
        else:
            value = row[component]
        if np.isfinite(value):
            yield nid, float(value)


def signed_colors(values, limit):
    """Use a shared, zero-centred blue/neutral/red scale."""
    shape = np.asarray(values, dtype=float)
    magnitude = np.clip(np.abs(shape) / limit, 0, 1) if limit else np.zeros_like(shape)
    base = np.array([.74, .74, .74, 1.])
    negative = np.array([.13, .34, .88, 1.])
    positive = np.array([.87, .21, .13, 1.])
    tip = np.where((shape < 0)[..., None], negative, positive)
    return base + magnitude[..., None] * (tip - base)


def force_red_colors(values, limit):
    """Distinguish positive scarlet and negative burgundy on the same scale."""
    values = np.asarray(values, dtype=float)
    weight = np.clip(np.abs(values) / limit, 0, 1) if limit else np.zeros_like(values)
    zero = np.array([.67, .61, .62, 1.])
    red = np.where((values < 0)[:, None], [.43,.045,.19,1.], [.92,.19,.15,1.])
    return zero + weight[:, None] * (red - zero)
