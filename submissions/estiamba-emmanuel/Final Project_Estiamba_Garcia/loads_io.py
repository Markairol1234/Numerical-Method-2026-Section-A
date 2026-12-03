"""Load input helpers shared by the GUI and the tests: parse what the user types (in the DISPLAY units) into solver-unit loads,
and describe loads / combinations as table rows.  No Qt imports."""
from __future__ import annotations

import re
from typing import Dict, List

from .model3d import NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad


def num(text, what="value"):
    try:
        v = float(str(text).replace(",", "").strip())
    except ValueError:
        raise ValueError(f"{what}: '{text}' is not a number") from None
    if v != v or abs(v) == float("inf"):
        raise ValueError(f"{what}: must be a finite number")
    return v


def nodal_from_display(project, node, fx="0", fy="0", fz="0", mx="0", my="0", mz="0"):
    u = project.units
    f = [u.from_display("force", num(t, n)) for t, n in ((fx, "Fx"), (fy, "Fy"), (fz, "Fz"))]
    m = [u.from_display("moment", num(t, n)) for t, n in ((mx, "Mx"), (my, "My"), (mz, "Mz"))]
    return project.make_nodal_load(int(node), *f, *m)


def member_from_display(project, kind, member, direction, coord="global", sense=-1, magnitude="0", magnitude_end=None, start_pct="0", end_pct="100",
                        projected=False):
    """kind 'udl' | 'linear' | 'point'.  Magnitudes in display units (force/length for udl & linear, force for point).
    sense -1: the entered magnitude acts in the NEGATIVE direction (gravity for Y); +1: positive direction.
    start/end in percent of the member length (for 'point': start_pct is the location)."""
    u = project.units
    q = "force" if kind == "point" else "dist_force"
    w1 = u.from_display(q, num(magnitude, "magnitude"))
    w2 = u.from_display(q, num(magnitude_end, "end magnitude")) if kind == "linear" else None
    a, b = num(start_pct, "start %") / 100.0, num(end_pct, "end %") / 100.0
    return project.make_member_load(kind, int(member), direction, w1, float(sense), coord, projected, a, b, w2, a)


def load_row(project, load) -> List[str]:
    """-> [type, target, direction, value(s), extent] strings in display units."""
    u = project.units
    if isinstance(load, NodalLoad):
        comps = [f"{n} = {u.fmt(q, v)}" for n, q, v in (("Fx", "force", load.fx), ("Fy", "force", load.fy), ("Fz", "force", load.fz),
                                                           ("Mx", "moment", load.mx), ("My", "moment", load.my), ("Mz", "moment", load.mz)) if v]
        return ["nodal", f"node {load.node}", "global", ", ".join(comps) or "0", ""]
    if isinstance(load, MemberDistributedLoad):
        w = u.fmt("dist_force", load.magnitude * load.direction_factor)
        if load.magnitude_end is not None:
            w += " -> " + u.fmt("dist_force", load.magnitude_end * load.direction_factor)
        return ["linear" if load.magnitude_end is not None else "udl", f"member {load.member}", f"{load.direction} ({load.coord})" + (" projected" if load.projected else ""),
                w, f"{load.start * 100:g}% - {load.end * 100:g}%"]
    if isinstance(load, MemberPointLoad):
        return ["point", f"member {load.member}", f"{load.direction} ({load.coord})", u.fmt("force", load.magnitude * load.direction_factor), f"at {load.location * 100:g}%"]
    if isinstance(load, TemperatureLoad):
        return ["temperature", "all" if load.members is None else str(load.members), "axial", u.fmt("temperature", load.temperature_change), ""]
    return [str(load.kind), "", "", "", ""]


def parse_factors(text: str) -> Dict[str, float]:
    """'1.2*D, 1.6*L, 1.0*case:3'  ->  {'D': 1.2, 'L': 1.6, 'case:3': 1.0}   (also accepts '1.2 D + 1.6 L')."""
    out = {}
    for tok in re.split(r"[,;+]", text):
        tok = tok.strip()
        if not tok:
            continue
        m = re.match(r"^([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*[*\s]\s*(case:\d+|[A-Za-z][A-Za-z0-9]*)$", tok)
        if not m:
            raise ValueError(f"cannot read '{tok}': use  factor*category  (e.g. 1.2*D) or  factor*case:3")
        out[m.group(2)] = float(m.group(1))
    if not out:
        raise ValueError("a combination needs at least one factor")
    return out


def format_factors(d: Dict[str, float]) -> str:
    return ", ".join(f"{v:g}*{k}" for k, v in d.items())
