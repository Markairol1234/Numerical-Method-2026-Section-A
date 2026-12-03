"""DPWH BSDS 2019 interim §3.4.1 Level 1 spectrum ordinates."""
from math import isfinite
from dataclasses import dataclass

from numpy import interp


SOURCE = (
    "DPWH BSDS 2019 Interim Revisions, equations 3.4.1-1 and 3.4.1-2, "
    "Tables 3.4.1-1 and 3.4.1-2. "
    "https://www.dpwh.gov.ph/DPWH/sites/default/files/Interim%20Revisions%20for%20LRFD%20Bridge%20Seismic%20Design%20Specifications.pdf#page=21"
)

# Short-period limit, plateau end, short-period coefficient, printed floor,
# plateau acceleration and long-period numerator, respectively.
PARAMETERS = {
    "I": (.10, 1.10, .439, .16, .204, .224),
    "II": (.20, 1.30, .435, .20, .255, .331),
    "III": (.34, 1.50, .438, .34, .306, .459),
}

LEVEL_TWO_SOURCE = (
    "DPWH BSDS §§3.5.3 and 3.6.2, with the 2019 interim revisions. "
    "https://www.dpwh.gov.ph/DPWH/sites/default/files/BSDS%20Design%20Standard%20Guide%20Manual.pdf#page=26"
)
PGA_POINTS = (.10, .20, .30, .40, .50, .80)
SS_POINTS = (.25, .50, .75, 1.00, 1.25, 2.00)
SHORT_FACTORS = {
    "I": (1.2, 1.2, 1.1, 1.0, 1.0, 1.0),
    "II": (1.6, 1.4, 1.2, 1.0, .9, .85),
    "III": (2.5, 1.7, 1.2, .9, .8, .75),
}
LONG_FACTORS = {
    "I": (1.7, 1.6, 1.5, 1.4, 1.4, 1.4),
    "II": (2.4, 2.0, 1.8, 1.6, 1.5, 1.5),
    "III": (3.5, 3.2, 2.8, 2.4, 2.4, 2.0),
}


@dataclass(frozen=True)
class LevelTwoSpectrum:
    fpga: float
    fa: float
    fv: float
    a_s: float
    s_ds: float
    s_d1: float
    t_0: float
    t_s: float

    def acceleration(self, period):
        if not isfinite(period) or period < 0:
            raise ValueError("Periods must be finite and nonnegative.")
        if period <= self.t_0:
            return self.a_s + (self.s_ds - self.a_s) * period / self.t_0
        if period <= self.t_s:
            return self.s_ds
        return self.s_d1 / period


def level_two_spectrum(ground_type, pga, ss, s1):
    """Build the five-percent-damped Level 2 spectrum from mapped rock coefficients."""
    if ground_type not in PARAMETERS:
        raise ValueError("Select DPWH Ground Type I, II or III.")
    if any(value is None or not isfinite(value) or value <= 0 for value in (pga, ss, s1)):
        raise ValueError("Level 2 requires positive mapped rock PGA, Ss, and S1 values in g.")
    fpga = float(interp(pga, PGA_POINTS, SHORT_FACTORS[ground_type]))
    fa = float(interp(ss, SS_POINTS, SHORT_FACTORS[ground_type]))
    fv = float(interp(s1, PGA_POINTS, LONG_FACTORS[ground_type]))
    a_s, s_ds, s_d1 = fpga * pga, fa * ss, fv * s1
    t_s = s_d1 / s_ds
    t_0 = .2 * t_s
    if not all(isfinite(value) for value in (a_s, s_ds, s_d1, t_s)) or t_0 <= 0:
        raise ValueError("The supplied hazard coefficients produce an invalid spectrum.")
    return LevelTwoSpectrum(fpga, fa, fv, a_s, s_ds, s_d1, t_0, t_s)


def level_one_spectrum(ground_type, periods, s1=None, damping=.05):
    """Return zone factor, damping factor and (T, S0, S) rows in seconds and g."""
    if ground_type not in PARAMETERS:
        raise ValueError("Select DPWH Ground Type I, II or III.")
    if not isfinite(damping) or not 0 <= damping <= 1:
        raise ValueError("Damping must be between 0% and 100%.")
    if s1 is not None and (not isfinite(s1) or s1 < 0):
        raise ValueError("Enter a finite, nonnegative Level 2 S1, or leave it blank.")
    zone = 1. if s1 is None or s1 > .35 else (.85 if s1 > .25 else .70)
    damping_factor = 1.5 / (40 * damping + 1.) + .5
    start, end, scale, floor, plateau, tail = PARAMETERS[ground_type]

    rows = []
    for period in periods:
        if not isfinite(period) or period < 0:
            raise ValueError("Periods must be finite and nonnegative.")
        if period < start:
            standard = max(floor, scale * period**(1/3))
        elif period <= end:
            standard = plateau
        else:
            standard = tail / period
        rows.append((period, standard, zone * damping_factor * standard))
    return zone, damping_factor, rows
