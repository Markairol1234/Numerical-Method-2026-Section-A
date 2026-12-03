"""core/materials_sections_lib.py

Centralised material and section libraries for the Sydney Harbour Bridge
(NSCP 2015, Volume I, 7th Edition).

Materials from: materials/RISA_Materials_Library_Metric.xlsx
Sections from:  member_sizes/aisc-shapes-database-v160-2.xlsx
All units SI (Pa, m, kg/m^3, m^2, m^4, m^3).
"""
from __future__ import annotations
import openpyxl
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

BASE_DIR = Path(__file__).resolve().parent.parent  # Go up from core/ to project root
MATERIALS_XLSX = BASE_DIR / "materials" / "RISA_Materials_Library_Metric.xlsx"
SECTIONS_XLSX = BASE_DIR / "member_sizes" / "aisc-shapes-database-v160-2.xlsx"

IN_TO_M = 0.0254
IN2_TO_M2 = IN_TO_M ** 2
IN4_TO_M4 = IN_TO_M ** 4
IN3_TO_M3 = IN_TO_M ** 3


@dataclass
class MaterialData:
    name: str
    E: float          # Pa
    G: float          # Pa
    Nu: float
    density: float    # kg/m^3
    yield_strength: float  # Pa
    ultimate_strength: float  # Pa
    category: str
    ultimate_strength_recorded: bool = False


@dataclass
class SectionData:
    name: str
    A: float          # m^2
    Iy: float         # m^4 (about local y = weak axis for W shapes)
    Iz: float         # m^4 (about local z = strong axis for W shapes)
    J: float          # m^4 (torsional constant)
    Sx: float         # m^3 (elastic section modulus, strong axis)
    Sy: float         # m^3 (elastic section modulus, weak axis)
    depth: float      # m
    bf: float         # m
    tw: float         # m
    tf: float         # m
    weight_lb_ft: float
    aisc_type: str

def load_materials(path: Path = MATERIALS_XLSX) -> Dict[str, MaterialData]:
    """Load all materials from the RISA Metric workbook (All Materials sheet)."""
    wb = openpyxl.load_workbook(str(path), read_only=True)
    ws = wb["All Materials"]
    materials: Dict[str, MaterialData] = {}
    for row in ws.iter_rows(min_row=5, values_only=True):
        if row is None or len(row) < 9:
            continue
        category = row[0]
        label = row[1]
        if category is None or label is None:
            continue
        category = str(category).strip()
        label = str(label).strip()
        if not label or label == "Label":
            continue
        try:
            E = float(row[2]) * 1e6      # MPa -> Pa
            G = float(row[3]) * 1e6      # MPa -> Pa
            Nu = float(row[4])
            density_kN_m3 = float(row[6])
            yield_mpa = float(row[7])
            fu_mpa = float(row[8]) if row[8] is not None else yield_mpa
            mass_density = density_kN_m3 * 1000.0 / 9.80665
        except (ValueError, TypeError):
            continue
        materials[label] = MaterialData(
            name=label, E=E, G=G, Nu=Nu, density=mass_density,
            yield_strength=yield_mpa * 1e6,
            ultimate_strength=fu_mpa * 1e6, category=category, ultimate_strength_recorded=row[8] is not None,
        )
    wb.close()
    return materials
def load_sections(path: Path = SECTIONS_XLSX) -> Dict[str, SectionData]:
    """Load W and HSS sections from the AISC database (Database v16.0 sheet)."""
    wb = openpyxl.load_workbook(str(path), read_only=True)
    ws = wb["Database v16.0"]

    def safe_float(v, default=0.0):
        try:
            return float(v) if v is not None else default
        except (ValueError, TypeError):
            return default

    sections: Dict[str, SectionData] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if row is None or len(row) <= 49:
            continue
        aisc_type = str(row[0]).strip() if row[0] is not None else ""
        label = str(row[1]).strip() if row[1] is not None else ""
        if not label or aisc_type not in ("W", "HSS"):
            continue

        area = safe_float(row[5])
        Ix = safe_float(row[38])
        Iy = safe_float(row[42])
        Iz = safe_float(row[46])
        J = safe_float(row[49])
        Sx = safe_float(row[40])
        Sy = safe_float(row[44])
        depth = safe_float(row[6])
        bf = safe_float(row[11])
        tw = safe_float(row[16])
        tf = safe_float(row[19])

        sections[label] = SectionData(
            name=label,
            A=area * IN2_TO_M2,
            Iy=Iy * IN4_TO_M4,
            Iz=Ix * IN4_TO_M4,
            J=J * IN4_TO_M4,
            Sx=Sx * IN3_TO_M3,
            Sy=Sy * IN3_TO_M3,
            depth=depth * IN_TO_M,
            bf=bf * IN_TO_M,
            tw=tw * IN_TO_M,
            tf=tf * IN_TO_M,
            weight_lb_ft=safe_float(row[4]),
            aisc_type=aisc_type,
        )
    wb.close()
    return sections
# NSCP 2015 material / section assignment rules

# Selected materials (from the RISA library)
MATERIAL_MAIN = "A992"       # Fy = 344.7 MPa, Fu = 399.9 MPa
MATERIAL_SECONDARY = "A36 Gr.36"  # Fy = 248.2 MPa, Fu = 399.9 MPa

# Section assignments by member group (AISC designation -> section label)
SECTION_BY_GROUP = {
    "ARCH_CHORD": "W36X925",
    "ARCH_WEB": "W24X104",
    "ARCH_DIAGONAL": "W14X90",
    "ARCH_LATERAL": "W8X24",
    "ARCH_TRANSVERSE": "W8X21",
    "DECK_CHORD": "W24X104",
    "FLOOR_BEAM": "W27X102",
    "DECK_WEB": "W14X90",
    "DECK_PLAN_BRACE": "W8X21",
    "HANGER": "W10X26",
    "SPANDREL_POST": "W14X257",
}

MATERIAL_BY_GROUP = {
    "ARCH_CHORD": MATERIAL_MAIN,
    "ARCH_WEB": MATERIAL_MAIN,
    "ARCH_DIAGONAL": MATERIAL_SECONDARY,
    "ARCH_LATERAL": MATERIAL_SECONDARY,
    "ARCH_TRANSVERSE": MATERIAL_SECONDARY,
    "DECK_CHORD": MATERIAL_MAIN,
    "FLOOR_BEAM": MATERIAL_MAIN,
    "DECK_WEB": MATERIAL_SECONDARY,
    "DECK_PLAN_BRACE": MATERIAL_SECONDARY,
    "HANGER": MATERIAL_MAIN,
    "SPANDREL_POST": MATERIAL_MAIN,
}


_SECTION_NAMES_CACHE: set[str] | None = None


def available_sections() -> set[str]:
    """Cached set of section names present in the AISC library."""
    global _SECTION_NAMES_CACHE
    if _SECTION_NAMES_CACHE is None:
        try:
            _SECTION_NAMES_CACHE = set(load_sections())
        except Exception:  # noqa: BLE001 - library unavailable
            _SECTION_NAMES_CACHE = set()
    return _SECTION_NAMES_CACHE


def get_material_for_group(group: str) -> str:
    return MATERIAL_BY_GROUP.get(group, MATERIAL_SECONDARY)


def get_section_for_group(group: str) -> str:
    """Return a section that actually exists in the AISC library.

    Falls back to the closest available W-shape when a mapping names a
    section that is absent from the library (e.g. W14X255 is not an AISC
    designation), so analysis never fails on a missing section key.
    """
    name = SECTION_BY_GROUP.get(group, "W8X21")
    available = available_sections()
    if not available or name in available:
        return name

    # Prefer the closest same-series shape by nominal weight.
    import re

    m = re.match(r"^(W\d+)X(\d+)$", name)
    if m:
        series, weight = m.group(1), int(m.group(2))
        candidates = []
        for cand in available:
            cm = re.match(r"^(W\d+)X(\d+)$", cand)
            if cm and cm.group(1) == series:
                candidates.append((abs(int(cm.group(2)) - weight), cand))
        if candidates:
            return min(candidates)[1]

    # Last resort: any available W-shape, else the requested name.
    for cand in sorted(available):
        if cand.startswith("W"):
            return cand
    return name