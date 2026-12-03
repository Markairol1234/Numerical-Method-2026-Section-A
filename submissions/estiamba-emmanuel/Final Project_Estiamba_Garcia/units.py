"""Unit handling.  The Excel workbook 'Units_Imperial_Metric.xlsx' is the standard.

SOLVER INTERNAL UNITS (one consistent set, as the workbook recommends: F, L):
    length m | force kN | moment kN*m | stress / modulus kPa (kN/m^2) | unit weight kN/m^3
    distributed load kN/m | temperature change degC | rotation rad

Every quantity that enters the solver from an Excel database (MPa, mm^2, mm^4, ksi, in, ...) passes
through the converters below.  The constants come from the workbook's exact base definitions
(1 in = 25.4 mm, 1 lbf = 4.4482216152605 N, kip = 1000 lbf, ft = 12 in); databases.UnitDatabase
re-reads them from the workbook, and benchmarks.py cross-checks every factor against the workbook.
"""
from __future__ import annotations

IN_MM = 25.4
LBF_N = 4.4482216152605
KIP_LBF = 1000.0
FT_IN = 12.0
G_STD = 9.80665

_M = {"m": 1.0, "mm": 1e-3, "cm": 1e-2, "km": 1e3, "in": IN_MM * 1e-3, "ft": FT_IN * IN_MM * 1e-3}
_KN = {"kN": 1.0, "N": 1e-3, "MN": 1e3, "lbf": LBF_N * 1e-3, "kip": KIP_LBF * LBF_N * 1e-3, "kgf": G_STD * 1e-3}


def length(v, unit="m"):
    return v * _M[unit]


def force(v, unit="kN"):
    return v * _KN[unit]


def area(v, unit="m2"):
    """unit: m2, mm2, in2, ft2"""
    return v * {"m2": 1.0, "mm2": 1e-6, "in2": _M["in"] ** 2, "ft2": _M["ft"] ** 2}[unit]


def inertia(v, unit="m4"):
    """unit: m4, mm4, in4"""
    return v * {"m4": 1.0, "mm4": 1e-12, "in4": _M["in"] ** 4}[unit]


def modulus(v, unit="kPa"):
    """stress / modulus -> kPa. unit: kPa, MPa, GPa, psi, ksi"""
    return v * {"kPa": 1.0, "MPa": 1e3, "GPa": 1e6, "psi": LBF_N / (_M["in"] ** 2) * 1e-3,
                "ksi": KIP_LBF * LBF_N / (_M["in"] ** 2) * 1e-3}[unit]


def unit_weight(v, unit="kN/m3"):
    """-> kN/m^3. unit: kN/m3, pcf, k/ft3"""
    return v * {"kN/m3": 1.0, "pcf": LBF_N * 1e-3 / _M["ft"] ** 3, "k/ft3": KIP_LBF * LBF_N * 1e-3 / _M["ft"] ** 3}[unit]


def line_load(v, unit="kN/m"):
    return v * {"kN/m": 1.0, "N/m": 1e-3, "kip/ft": KIP_LBF * LBF_N * 1e-3 / _M["ft"], "plf": LBF_N * 1e-3 / _M["ft"]}[unit]


def area_load(v, unit="kPa"):
    return v * {"kPa": 1.0, "Pa": 1e-3, "psf": LBF_N * 1e-3 / _M["ft"] ** 2, "ksf": KIP_LBF * LBF_N * 1e-3 / _M["ft"] ** 2}[unit]


def moment(v, unit="kN*m"):
    return v * {"kN*m": 1.0, "N*m": 1e-3, "kip*ft": KIP_LBF * LBF_N * 1e-3 * _M["ft"],
                "kip*in": KIP_LBF * LBF_N * 1e-3 * _M["in"]}[unit]


def speed_ms(v, unit="m/s"):
    return v * {"m/s": 1.0, "kph": 1000.0 / 3600.0, "mph": 0.44704}[unit]


def thermal_coeff(v, unit="1e-6/C"):
    """-> 1/degC"""
    return v * {"1e-6/C": 1e-6, "1e-5/F": 1e-5 * 1.8, "1/C": 1.0}[unit]


def f_to_c(deg_f):
    return (deg_f - 32.0) / 1.8
