"""Excel-backed databases (ported from REV4, same behaviour, tolerant file lookup).

    UnitDatabase       Units_Imperial_Metric.xlsx        (conversion definitions / factors)
    MaterialDatabase   RISA_Materials_Library_*.xlsx     ('All Materials' sheet)
    SectionDatabase    aisc-shapes-database-v16.0.xlsx   ('Database v16.0' sheet; REV4 'MemberSizeDatabase')

File lookup order for every database: explicit folder argument -> $GG_DATA -> ./data -> REV4's sub-folders
(units/, materials/, member_size/) -> the folder of this file -> current directory.  Workbooks may also
sit flat in one folder.

get_material() / get_section() return objects ALREADY CONVERTED to the solver's internal units (m, kN, kPa).
"""
from __future__ import annotations

import glob
import math
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

import openpyxl

from . import units as U

HERE = os.path.dirname(os.path.abspath(__file__))


class DataNotFoundError(Exception):
    """Raised when the Excel workbooks don't contain what the solver needs."""


def _search_dirs(sub):
    dirs = []
    if os.environ.get("GG_DATA"):
        dirs += [os.path.join(os.environ["GG_DATA"], sub), os.environ["GG_DATA"]]
    for base in (os.getcwd(), os.path.dirname(HERE), HERE):
        dirs += [os.path.join(base, "data", sub), os.path.join(base, "data"), os.path.join(base, sub), base]
    return dirs


def _find_workbook(folder, sub, must_contain=(), any_of=()):
    folders = [folder] if folder else _search_dirs(sub)
    for f in folders:
        for c in sorted(glob.glob(os.path.join(f, "*.xlsx"))):
            n = os.path.basename(c).lower()
            if all(k in n for k in must_contain) and (not any_of or any(k in n for k in any_of)):
                return c
    raise DataNotFoundError(f"No workbook matching {must_contain or any_of} found (looked in {folders[:4]}...). "
                            f"Put the Excel files in ./data or set GG_DATA.")


# =============================================================================
class UnitDatabase:
    def __init__(self, folder=None):
        self.path = _find_workbook(folder, "units", must_contain=("unit",))
        self.systems: List[str] = []
        self.quantity_units: Dict[str, dict] = {}
        self.factors: Dict[tuple, dict] = {}
        self.base_definitions: List[tuple] = []
        self._load()

    @staticmethod
    def _header_row(ws, first, second=None):
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row):
            v0 = row[0].value
            if isinstance(v0, str) and v0.strip() == first:
                if second is None or (len(row) > 1 and isinstance(row[1].value, str) and row[1].value.strip() == second):
                    return row[0].row
        raise DataNotFoundError(f"No header row starting with {first!r} in sheet {ws.title!r}.")

    def _load(self):
        wb = openpyxl.load_workbook(self.path, data_only=True)
        for need in ("Unit Systems", "Conversion Factors"):
            if need not in wb.sheetnames:
                raise DataNotFoundError(f"{self.path} is missing the {need!r} sheet.")
        ws = wb["Unit Systems"]
        hr = self._header_row(ws, "Quantity")
        heads = [c.value.strip() if isinstance(c.value, str) else c.value for c in ws[hr]]
        self.systems = [heads[1], heads[2]]
        for row in ws.iter_rows(min_row=hr + 1, max_row=ws.max_row):
            q = row[0].value
            if isinstance(q, str) and q.strip():
                self.quantity_units[q.strip()] = {self.systems[0]: row[1].value, self.systems[1]: row[2].value,
                                                  "internal": row[3].value}
        ws = wb["Conversion Factors"]
        hr = self._header_row(ws, "Quantity", "Imperial unit")
        for row in ws.iter_rows(min_row=1, max_row=hr - 1):
            d, v, u = row[0].value, row[1].value, row[2].value
            if isinstance(d, str) and isinstance(v, (int, float)):
                self.base_definitions.append((d.strip(), float(v), u))
        for row in ws.iter_rows(min_row=hr + 1, max_row=ws.max_row):
            q, iu, mu, a, b = (row[k].value for k in range(5))
            if isinstance(q, str) and isinstance(a, (int, float)):
                self.factors[(iu, mu)] = {"quantity": q.strip(), "imperial_to_metric": float(a),
                                          "metric_to_imperial": float(b) if isinstance(b, (int, float)) else 1.0 / float(a)}

    def factor_pair(self, imperial_unit, metric_unit):
        k = (imperial_unit, metric_unit)
        if k not in self.factors:
            raise DataNotFoundError(f"No conversion factor for unit pair {k} in {self.path}.")
        return self.factors[k]

    def base_definition(self, keyword):
        for d, v, _ in self.base_definitions:
            if keyword.lower() in d.lower():
                return v
        raise DataNotFoundError(f"No base definition containing {keyword!r}.")


# =============================================================================
class MaterialDatabase:
    """RISA materials library ('All Materials' sheet).  load('Standard Metric'|'Imperial')."""

    def __init__(self, folder=None):
        self.folder = folder
        self.system = None
        self.path = None
        self.materials: Dict[str, dict] = {}
        self.units: Dict[str, str] = {}

    def load(self, system="Standard Metric"):
        self.system = system
        tag = "metric" if system.lower().startswith(("metric", "standard")) else "imperial"
        self.path = _find_workbook(self.folder, "materials", must_contain=("material", tag))
        wb = openpyxl.load_workbook(self.path, data_only=True)
        if "All Materials" not in wb.sheetnames:
            raise DataNotFoundError(f"{self.path} is missing the 'All Materials' sheet.")
        ws = wb["All Materials"]
        hr = next((r[0].row for r in ws.iter_rows(min_row=1, max_row=ws.max_row)
                   if r[0].value == "Category" and r[1].value == "Label"), None)
        if hr is None:
            raise DataNotFoundError(f"No 'Category'/'Label' header row in {self.path}.")
        heads = [c.value for c in ws[hr]]
        for h in heads:
            if isinstance(h, str):
                m = re.search(r"\[([^\]]+)\]", h)
                if m:
                    self.units[h] = m.group(1)
        self.materials = {}
        for row in ws.iter_rows(min_row=hr + 1, max_row=ws.max_row):
            cat, label = row[0].value, row[1].value
            if isinstance(label, str) and label.strip() and isinstance(cat, str) and cat.strip():
                props = {"Category": cat}
                for h, cell in zip(heads[2:], row[2:]):
                    props[h] = cell.value
                self.materials[label.strip()] = props
        if not self.materials:
            raise DataNotFoundError(f"No materials parsed from {self.path}.")
        return self

    def labels(self, category=None):
        return [k for k, v in self.materials.items() if category is None or v["Category"] == category]

    def value(self, material, prefix):
        for h, v in material.items():
            if isinstance(h, str) and (h.startswith(prefix + " ") or h.startswith(prefix + " [")):
                return v, self.units.get(h, "")
        for h, v in material.items():
            if isinstance(h, str) and h.startswith(prefix):
                return v, self.units.get(h, "")
        return None, ""

    def thermal_coefficient(self, material):
        """1/degC (workbook stores micro-strain per degC)."""
        for h, v in material.items():
            if isinstance(h, str) and "Therm" in h and isinstance(v, (int, float)):
                return float(v) * 1e-6
        return 11.7e-6

    def density(self, material):
        for h, v in material.items():
            if isinstance(h, str) and h.startswith("Density") and isinstance(v, (int, float)):
                return float(v)
        return None


@dataclass
class MaterialProps:
    """Isotropic material in SOLVER UNITS."""
    label: str
    category: str
    E: float            # kPa
    G: float            # kPa
    nu: float
    alpha: float        # 1/degC
    gamma: float        # kN/m^3 (unit weight)
    fy: float = 0.0     # kPa
    fu: float = 0.0     # kPa
    source: str = ""


# =============================================================================
class SectionDatabase:
    """AISC shapes database (REV4 'MemberSizeDatabase')."""

    # AISC metric columns are tabulated in scaled units; factor -> base mm units (verified in benchmarks)
    _METRIC_SCALE = {"Ix": 1e6, "Iy": 1e6, "Iz": 1e6, "J": 1e3, "Sx": 1e3, "Sy": 1e3, "Zx": 1e3, "Zy": 1e3, "Cw": 1e9}

    def __init__(self, folder=None, sheet="Database v16.0"):
        self.sheet_name = sheet
        self.path = _find_workbook(folder, "member_size", must_contain=("shape",))
        self.imperial_idx: Dict[str, int] = {}
        self.metric_idx: Dict[str, int] = {}
        self._rows: list = []
        self._by_label: Dict[str, tuple] = {}
        self._load()

    def _load(self):
        wb = openpyxl.load_workbook(self.path, data_only=True, read_only=True)
        if self.sheet_name not in wb.sheetnames:
            raise DataNotFoundError(f"{self.path} is missing the {self.sheet_name!r} sheet.")
        ws = wb[self.sheet_name]
        it = ws.iter_rows(values_only=True)
        header = list(next(it))
        if "EDI_Std_Nomenclature" not in header:
            raise DataNotFoundError("No 'EDI_Std_Nomenclature' column in the AISC database.")
        first = header.index("EDI_Std_Nomenclature")
        second = header.index("EDI_Std_Nomenclature", first + 1)
        self.imperial_idx = {n: i for i, n in enumerate(header[1:second], start=1)}
        self.metric_idx = {n: i for i, n in enumerate(header[second:], start=second)}
        self._rows = [r for r in it if r and r[0]]
        li = self.imperial_idx["AISC_Manual_Label"]
        lm = self.metric_idx.get("AISC_Manual_Label")
        for r in self._rows:
            if r[li]:
                self._by_label[str(r[li]).strip().upper()] = r          # imperial label, e.g. W14X90
            if lm is not None and r[lm]:
                self._by_label.setdefault(str(r[lm]).strip().upper(), r)  # metric label, e.g. W360X134

    def rows_of_type(self, shape_type="W"):
        return [r for r in self._rows if r[0] == shape_type]

    def types(self):
        return sorted({r[0] for r in self._rows})

    def labels(self, shape_type=None, system="Standard Metric"):
        idx = self.metric_idx if system.lower().startswith(("metric", "standard")) else self.imperial_idx
        col = idx["AISC_Manual_Label"]
        return [r[col] for r in self._rows if shape_type is None or r[0] == shape_type]

    def row(self, label):
        r = self._by_label.get(str(label).strip().upper())
        if r is None:
            raise DataNotFoundError(f"Section {label!r} not found in the AISC database.")
        return r

    @staticmethod
    def _num(v):
        return float(v) if isinstance(v, (int, float)) else None

    def get(self, label, system="Standard Metric") -> "SectionProps":
        """Section properties in SOLVER UNITS.  System selects which block of the workbook is read
        (metric block in mm-based units, imperial block in inch-based units); both end in m / m^2 / m^4."""
        r = self.row(label)
        metric = system.lower().startswith(("metric", "standard"))
        idx = self.metric_idx if metric else self.imperial_idx
        g = lambda name: self._num(r[idx[name]]) if name in idx else None
        L = (lambda v: U.length(v, "mm")) if metric else (lambda v: U.length(v, "in"))
        A = (lambda v: U.area(v, "mm2")) if metric else (lambda v: U.area(v, "in2"))
        I = (lambda v, n: U.inertia(v * self._METRIC_SCALE.get(n, 1.0), "mm4")) if metric else (lambda v, n: U.inertia(v, "in4"))
        conv = lambda name, f: (f(g(name)) if g(name) is not None else None)
        W = g("W")
        cw_f = (lambda v: v * 1e9 * 1e-18) if metric else (lambda v: v * U.length(1, "in") ** 6)
        c_f = (lambda v: v * 1e3 * 1e-9) if metric else (lambda v: v * U.length(1, "in") ** 3)
        return SectionProps(
            label=r[self.imperial_idx["AISC_Manual_Label"]], shape_type=r[0],
            A=conv("A", A), Iz=I(g("Ix"), "Ix"), Iy=I(g("Iy"), "Iy"),
            J=I(g("J"), "J") if g("J") is not None else None,
            d=conv("d", L), bf=conv("bf", L), tf=conv("tf", L), tw=conv("tw", L),
            Ht=conv("Ht", L), B=conv("B", L), OD=conv("OD", L), tdes=conv("tdes", L),
            Sx=(g("Sx") * (1e3 * 1e-9 if metric else U.length(1, "in") ** 3)) if g("Sx") is not None else None,
            Sy=(g("Sy") * (1e3 * 1e-9 if metric else U.length(1, "in") ** 3)) if g("Sy") is not None else None,
            Zx=(g("Zx") * (1e3 * 1e-9 if metric else U.length(1, "in") ** 3)) if g("Zx") is not None else None,
            Zy=(g("Zy") * (1e3 * 1e-9 if metric else U.length(1, "in") ** 3)) if g("Zy") is not None else None,
            weight_per_length=(W * (U.force(1, "lbf") / U.length(1, "ft")) if not metric else W * U.G_STD * 1e-3) if W is not None else None,
            source=f"AISC Shapes Database v16.0 ({'metric' if metric else 'imperial'} block)",
            kdes=conv("kdes", L), ho=conv("ho", L), rts=conv("rts", L),
            Cw=(cw_f(g("Cw")) if g("Cw") is not None else None), C=(c_f(g("C")) if g("C") is not None else None),
            rx=conv("rx", L), ry=conv("ry", L))


@dataclass
class SectionProps:
    """Cross-section in SOLVER UNITS.  Iz = STRONG-axis inertia (AISC Ix), Iy = weak axis (AISC Iy)."""
    label: str
    shape_type: str
    A: float            # m^2
    Iz: float           # m^4 strong axis
    Iy: float           # m^4 weak axis
    J: Optional[float] = None
    d: Optional[float] = None
    bf: Optional[float] = None
    tf: Optional[float] = None
    tw: Optional[float] = None
    Ht: Optional[float] = None
    B: Optional[float] = None
    OD: Optional[float] = None
    tdes: Optional[float] = None
    Sx: Optional[float] = None
    Sy: Optional[float] = None
    Zx: Optional[float] = None
    Zy: Optional[float] = None
    weight_per_length: Optional[float] = None   # kN/m (catalogue mass x g)
    source: str = ""
    kdes: Optional[float] = None                # m   (rolled shapes: web-to-flange fillet, design)
    ho: Optional[float] = None                  # m   distance between flange centroids
    rts: Optional[float] = None                 # m
    Cw: Optional[float] = None                  # m^6 warping constant
    C: Optional[float] = None                   # m^3 HSS torsional constant (AISC H3)
    rx: Optional[float] = None                  # m (strong axis)
    ry: Optional[float] = None                  # m (weak axis)
    welded: bool = False                        # True: fabricated section (clear widths b = B-2t instead of B-3t)

    def torsion_J(self):
        """Torsional constant; falls back to Iy+Iz (polar) only if the catalogue has none."""
        return self.J if self.J else self.Iy + self.Iz

    def radius_x(self):
        return self.rx if self.rx else (self.Iz / self.A) ** 0.5

    def radius_y(self):
        return self.ry if self.ry else (self.Iy / self.A) ** 0.5


def fabricated_box(label, H, B, t):
    """Welded box section. H = depth (local y', strong axis), B = width, t = plate thickness [m]."""
    b, h = B - 2 * t, H - 2 * t
    A = B * H - b * h
    Iz = (B * H ** 3 - b * h ** 3) / 12.0
    Iy = (H * B ** 3 - h * b ** 3) / 12.0
    A0 = (B - t) * (H - t)
    per = 2.0 * ((B - t) + (H - t))
    J = 4.0 * A0 ** 2 * t / per
    C = 2.0 * (B - t) * (H - t) * t - 4.5 * (4.0 - math.pi) * t ** 3
    return SectionProps(label=label, shape_type="FB_BOX", A=A, Iz=Iz, Iy=Iy, J=J, d=H, bf=B, tf=t, tw=t, Ht=H, B=B, tdes=t,
                        Sx=Iz / (H / 2), Sy=Iy / (B / 2), Zx=(B * H ** 2 - b * h ** 2) / 4.0, Zy=(H * B ** 2 - h * b ** 2) / 4.0,
                        C=C, rx=(Iz / A) ** 0.5, ry=(Iy / A) ** 0.5, welded=True, weight_per_length=A * 76.98,
                        source="fabricated box (computed from H x B x t)")


def parse_fabricated(label):
    """'FB_BOX 2.40X1.20X0.025' -> H=2.40 m (depth), B=1.20 m, t=0.025 m (AISC HSS convention: depth first)."""
    m = re.match(r"^\s*FB_BOX\s+([\d.]+)\s*[Xx]\s*([\d.]+)\s*[Xx]\s*([\d.]+)\s*$", str(label))
    if not m:
        return None
    H, B, t = (float(m.group(i)) for i in (1, 2, 3))
    if t * 2 >= min(H, B):
        raise DataNotFoundError(f"{label}: plate thickness is too large for the box dimensions.")
    return fabricated_box(f"FB_BOX {H:.2f}X{B:.2f}X{t:.3f}", H, B, t)


def circular_section(label, diameter, source="user", fill=1.0):
    """Round cable / rope (main cables, suspenders). diameter in m; fill = steel area / gross circle area."""
    import math
    A = fill * math.pi * diameter ** 2 / 4.0
    I = math.pi * diameter ** 4 / 64.0
    return SectionProps(label=label, shape_type="ROUND", A=A, Iz=I, Iy=I, J=2 * I, d=diameter, OD=diameter,
                        weight_per_length=None, source=source)


def scaled_section(sec, k, label=None):
    """k identical members acting in parallel (e.g. two cables / two trusses lumped into one plane)."""
    from dataclasses import replace
    return replace(sec, label=label or f"{sec.label} x{k:g}", A=sec.A * k, Iz=sec.Iz * k, Iy=sec.Iy * k,
                   J=(sec.J * k if sec.J else sec.J), Sx=None, Sy=None, Zx=None, Zy=None,
                   weight_per_length=(sec.weight_per_length * k if sec.weight_per_length else None),
                   source=sec.source + f" (x{k:g} in parallel)")


def equivalent_truss_section(chord, depth, n_chords=2, label=None):
    """Smeared stiffening truss: n chords (catalogue shape) at +/- depth/2.  A = n*A_c,
    Iz (vertical bending) = n*(Iz_c + A_c*(d/2)^2), Iy = n*Iy_c, J = n*J_c."""
    A = n_chords * chord.A
    Iz = n_chords * (chord.Iz + chord.A * (depth / 2.0) ** 2)
    return SectionProps(label=label or f"Truss {n_chords}x{chord.label} d={depth:g}m", shape_type="TRUSS-EQ", A=A, Iz=Iz,
                        Iy=n_chords * chord.Iy, J=n_chords * (chord.J or 0.0) or None, d=depth,
                        source=f"equivalent beam of {n_chords} x {chord.label} chords (assumed idealisation)")


def custom_section(label, A, Iz, Iy=None, J=None, source="user (assumed)"):
    """Built-up / smeared section (e.g. stiffening truss). A m^2, I m^4."""
    return SectionProps(label=label, shape_type="CUSTOM", A=A, Iz=Iz, Iy=Iy if Iy is not None else Iz,
                        J=J, source=source)


class Catalog:
    """Convenience: loads all three databases once and hands out solver-unit objects."""

    def __init__(self, system="Standard Metric", folder=None):
        self.system = system
        self.units = UnitDatabase(folder)
        self.materials = MaterialDatabase(folder).load(system)
        self.sections = SectionDatabase(folder)

    def material(self, label) -> MaterialProps:
        m = self.materials.materials.get(label)
        if m is None:
            raise DataNotFoundError(f"Material {label!r} not in {self.materials.path}.")
        metric = self.system.lower().startswith(("metric", "standard"))
        mod = (lambda v: U.modulus(v, "MPa")) if metric else (lambda v: U.modulus(v, "ksi"))
        wt = (lambda v: U.unit_weight(v, "kN/m3")) if metric else (lambda v: U.unit_weight(v, "k/ft3"))
        E, _ = self.materials.value(m, "E")
        G, _ = self.materials.value(m, "G")
        nu, _ = self.materials.value(m, "Nu")
        fy, _ = self.materials.value(m, "Yield")
        fu, _ = self.materials.value(m, "Fu")
        dens = self.materials.density(m)
        if nu is None:
            nu = 0.3
        if not isinstance(E, (int, float)) or E <= 0:
            raise DataNotFoundError(f"Material {label!r} ({m['Category']}) has no elastic modulus E in {os.path.basename(self.materials.path)}: "
                                    "it cannot be used for structural analysis (the database row is incomplete).")
        E = mod(float(E))
        G = mod(float(G)) if isinstance(G, (int, float)) else E / (2 * (1 + float(nu)))
        return MaterialProps(label=label, category=m["Category"], E=E, G=G, nu=float(nu),
                             alpha=self.materials.thermal_coefficient(m), gamma=wt(float(dens)) if dens else 0.0,
                             fy=mod(float(fy)) if isinstance(fy, (int, float)) else 0.0,
                             fu=mod(float(fu)) if isinstance(fu, (int, float)) else 0.0,
                             source=f"{os.path.basename(self.materials.path)}")

    def section(self, label) -> SectionProps:
        fb = parse_fabricated(label)
        if fb is not None:
            return fb                                   # 'FB_BOX 2.40X1.20X0.025' (depth X width X thickness, metres)
        # the imperial block of the AISC workbook converted with the exact factors is more precise than the metric block
        # (which is rounded to 3 significant figures); metric LABELS are still accepted
        return self.sections.get(label, "Imperial")
