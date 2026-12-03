"""Euler–Bernoulli transverse deflection relative to the displaced member chord."""
import numpy as np
from numpy.polynomial import Polynomial

from core.dashboard_load_analysis import member_loads_local


def transverse_extrema(snapshot, result, member):
    """Return signed minima/maxima (m) and local stations (m) for each supported axis."""
    mid, length = member["id"], member["L"]
    definition = snapshot.members[mid]
    if definition.behavior == "tension_only":
        return {}
    section = snapshot.sections[definition.section]
    elastic = snapshot.materials[definition.material].E
    left = result.end_forces[mid]
    uniform, points = member_loads_local(snapshot, member)
    breaks = sorted({0., 1., *(x / length for x in points)})
    extrema = {}
    for component, label, moment, sign, inertia in (
        (1, "uy", 5, 1., section.Iz), (2, "uz", 4, -1., section.Iy)
    ):
        if member["released"][[component, component + 6]].any():
            continue
        # Integrate curvature twice in t = x/L. The chord-relative boundary
        # values at t=0 and t=1 are zero, even with end rotation releases.
        scale = length**2 / (elastic * inertia)
        base = Polynomial([0., 0., -sign * left[moment] * scale / 2,
                           left[component] * length * scale / 6,
                           uniform[component] * length**2 * scale / 24])
        terms = [(x / length, load[component] * length * scale / 6)
                 for x, load in points.items()]
        chord_slope = base(1.) + sum(c * (1. - x)**3 for x, c in terms)
        base -= Polynomial([0., chord_slope])
        samples = [(0., 0.), (1., 0.)]
        for a, b in zip(breaks, breaks[1:]):
            segment = base + sum(c * Polynomial([-x, 1.])**3 for x, c in terms if x <= a)
            # Use a segment-local coordinate to find stationary points.
            local = segment(Polynomial([a, b - a]))
            if a:
                samples.append((a, local(0.)))
            for root in local.deriv().roots():
                if np.isreal(root) and 0 < root.real < 1:
                    samples.append((a + (b - a) * root.real, local(root.real)))
        low, high = (choose(samples, key=lambda row: row[1]) for choose in (min, max))
        extrema[label] = (low[1], low[0] * length, high[1], high[0] * length)
    return extrema
