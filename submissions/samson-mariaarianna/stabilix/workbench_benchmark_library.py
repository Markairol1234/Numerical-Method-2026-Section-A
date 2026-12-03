"""Benchmark library (Phase 4.3; revised in Phase 4.3A and hardened in Phase 4.3B): small
structural models with independently derived reference results.

Each benchmark is a set of Phase 4.2 analysis definitions (`workbench_analysis_model`)
plus its own node coordinates and a list of expected results. Every expected result
records its equation, its derivation steps, its sign convention, its tolerance, its
reference provenance, its input dependencies and the values of those inputs when the
reference was derived.

Design rules
- Definitions and references only. No solver is imported, initialised or run here,
  and nothing here produces a solver result. Every expected value comes from
  closed-form beam theory or from equilibrium worked by hand; the steps are stored
  with the value.
- All inputs are ILLUSTRATIVE. BM01-BM05 come from the Phase 4.3 specification;
  BM06-BM07 reuse the inputs of existing `rev03_verification` cases (read as text).
  None of them is a real structure, and none may be transferred to the Sydney
  Harbour Bridge.
- Unknown stays unknown. Properties the schema needs for completeness but the
  reference calculation does not use are PLACEHOLDERS. Each placeholder records its
  value, why it is required, why it is inactive and the machine-checked conditions
  that keep it inactive.
- Provenance says where each item came from (`provenance_class`). Restraints and
  releases that only represent the idealisation are listed separately from the
  physical supports and the specified joints.
- Consistent SI units: N, m, Pa, m2, m4, N/m, N*m, rad.
- Pure and deterministic; nothing here reads or writes files.

Validation (Phase 4.3B, "option A"): `validate_benchmark` returns a report with
- `status`: UNCHANGED meaning since Phase 4.3 - Phase 4.2 schema completeness plus
  benchmark-record completeness (BL and BA rules). `status == COMPLETE` does NOT mean
  the idealisation is consistent or that the reference records are intact.
- `schema_status`: the Phase 4.2 schema result alone.
- `idealization_status`: CONSISTENT / INCONSISTENT (BB1xx-BB4xx, BB7xx; Phase 4.3D
  BD1xx, BD4xx): physical vs modelling-only restraints, the planar idealisation, truss
  behaviour, placeholder inactivity (including member orientation), load directions,
  parallel members and source-provenance origin.
- `reference_status`: INTACT / BROKEN (BB5xx-BB6xx; Phase 4.3D BD2xx-BD3xx): declared
  dependencies (including topology), their recorded input values, the approved-reference
  register, and structured cross-checks evaluated independently from the approved
  source registry.
None of these is a solver-readiness verdict.

Phase 4.3D also made BA302 deliberately stricter (an intentional change to `status`):
free-text cross-checks no longer satisfy the structured-reference requirement.

Approved-reference register (`APPROVED_REFERENCES`): the approved value, an input
fingerprint and (Phase 4.3F) the comparison metadata for every result - component,
location, kind, quantity, unit, absolute / relative tolerance and tolerance unit, and the
full canonical equation and sign-convention text (BF codes, in `reference_status`); the
tests pin its SHA-256. It detects accidental or
unreviewed changes (a changed value, re-recorded inputs, a topology change); it cannot
prevent a deliberate, coordinated edit of both the register and its pinned hash.

Restricted formula grammar (`FORMULA_GRAMMAR`, `evaluate_formula`): numbers, registered
names, + - * / **, unary +/- and parentheses only. It evaluates registered formulas with
registered constants; it is not a Python evaluator and uses no eval, exec or ast.

Global frame (`Benchmark.frame`): every benchmark is defined in REV03_YUP, global Y
vertical (user decision, 2026-10-30). Alternative interpretations in another frame
are recorded in `Benchmark.alternatives` for comparison only; they are never
references.

Local-axis convention (REV03_YUP; the Phase 4.2 schema stores `beta` but does not
define the axes). REV03's convention (cube_6m_Rev2.calculate_local_axes, read but
not imported), written out again here:
  x = unit(j - i);
  ref = global Y, or global Z when |x . Y| >= 0.95;
  y = unit(ref - (ref . x) x), then rotated by beta about x (towards z);
  z = x cross y.
Section axes: bending about local y uses I_weak and bending about local z uses
I_strong (REV03_YUP mapping in the adapter's conventions text; the schema does not
define this mapping).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional, Tuple

import workbench_analysis_model as am

LIBRARY_VERSION = "4.3.3"
DISCLAIMER = ("Benchmark definitions and independently derived reference results only. "
              "No solver has been run, no solver output is verified, and nothing here is "
              "a property of the Sydney Harbour Bridge.")

INDEPENDENT = "independent hand derivation (closed form / equilibrium)"
PLACEHOLDER_TAG = "PLACEHOLDER"
ILLUSTRATIVE_TAG = "ILLUSTRATIVE"
IDEALISATION_TAG = "IDEALISATION"
SPEC_SOURCE = "Phase 4.3 specification"
USER_DECISION_SOURCE = "User decision"
EXISTING_REF_SOURCE = "rev03_verification"

# Provenance classes (by the start of Provenance.source)
SPECIFIED, USER_DECISION, IDEALISATION = "SPECIFIED", "USER_DECISION", "IDEALISATION"
ILLUSTRATIVE, PLACEHOLDER, EXISTING_REF_INPUT = "ILLUSTRATIVE", "PLACEHOLDER", "EXISTING_REF_INPUT"
UNKNOWN_STATE = "UNKNOWN"
_CLASS_PREFIXES = ((SPEC_SOURCE, SPECIFIED), (USER_DECISION_SOURCE, USER_DECISION),
                   (IDEALISATION_TAG, IDEALISATION), (ILLUSTRATIVE_TAG, ILLUSTRATIVE),
                   (PLACEHOLDER_TAG, PLACEHOLDER), (EXISTING_REF_SOURCE, EXISTING_REF_INPUT))
MODELLING_CLASSES = (IDEALISATION, EXISTING_REF_INPUT)       # allowed for modelling-only items
PHYSICAL_CLASSES = (SPECIFIED, USER_DECISION, EXISTING_REF_INPUT)

# Global frames
REV03_YUP, PROF_ZUP = "REV03_YUP", "PROF_ZUP"
FRAMES: Dict[str, str] = {
    REV03_YUP: ("Global Y vertical (up). Planar benchmarks lie in the X-Y plane. Local axes: "
                "REV03 convention (module docstring). Bending about local z uses I_strong, "
                "about local y I_weak."),
    PROF_ZUP: ("Global Z vertical (up), as stated in Structural_Project_References/"
               "frame3d_analysis/frame3d_analysis.py (read as text). Local y = Z x x (global X "
               "as reference for vertical members); bending about local y uses I_strong. Used "
               "here only for documented alternative interpretations, never for references."),
}
BENCHMARK_FRAMES = (REV03_YUP,)
COMPARISON_ONLY = "COMPARISON ONLY - NOT A REFERENCE"

# Analysis planes and the components that leave them
PLANE_XY = "XY"
PLANES = {PLANE_XY: {"out_dofs": ("UZ", "RX", "RY"), "out_loads": ("FZ", "MX", "MY")}}

# Physical support kinds (DOFs they restrain); planar kinds are in-plane only
SUPPORT_KINDS: Dict[str, Tuple[str, ...]] = {"pin": ("UX", "UY"), "roller_y": ("UY",),
                                            "fixed": am.DOF_NAMES}
TRUSS = "truss"
ELEMENT_KINDS = (TRUSS,)

# Validation status values (option A)
CONSISTENT, INCONSISTENT = "CONSISTENT", "INCONSISTENT"
INTACT, BROKEN = "INTACT", "BROKEN"

# Reference methods
HAND, CLOSED_FORM = "HAND", "CLOSED_FORM"
REFERENCE_METHODS = (HAND, CLOSED_FORM)

# One SI unit per quantity (stored values must use exactly these)
SI_UNITS: Dict[str, str] = {"stress": "Pa", "density": "kg/m3", "area": "m2", "inertia": "m4",
                            "angle": "rad", "length": "m", "force": "N", "moment": "N*m",
                            "line_force": "N/m"}
RESULT_UNITS: Dict[str, str] = {"force": "N", "moment": "N*m", "displacement": "m",
                                "rotation": "rad"}
RESULT_UNIT_KIND = {"force": "force", "moment": "moment", "displacement": "length",
                    "rotation": "angle"}
_NODAL_KIND = {"FX": "force", "FY": "force", "FZ": "force",
               "MX": "moment", "MY": "moment", "MZ": "moment"}

R, F = am.RESTRAINED, am.FREE
C, X = am.CONNECTED, am.RELEASED
CONN = (C,) * 6
PLANAR_DOFS = ("UZ", "RX", "RY")

PLANAR_NOTE = ("UZ, RX and RY are restrained at every node (planar idealisation of a "
               "6-DOF-per-node definition); these restraints carry no reaction under in-plane load")

# Existing references (read as text by the tests; never imported here)
_T06 = "rev03_verification/test_06_prof_analysis.py"
_T03 = "rev03_verification/test_03_benchmarks.py"
_REFB = "rev03_verification/independent_refs_b.py"
SS_UDL, CANTILEVER_TIP = "simply_supported_udl", "cantilever_tip_load"
# (file, function/class) -> (case type, unit system, {quantity: formula as ast.unparse prints it})
REFERENCE_SOURCES: Dict[Tuple[str, str], Tuple[str, str, Dict[str, str]]] = {
    (_REFB, "ss_udl"): (SS_UDL, "kN, m", {"R": "w * L / 2", "M_mid": "w * L ** 2 / 8",
                                          "v_mid": "5 * w * L ** 4 / (384 * EI)",
                                          "theta_end": "w * L ** 3 / (24 * EI)"}),
    (_T03, "B2_Cantilever"): (CANTILEVER_TIP, "kN, m", {
        "R_y = P": "P", "M_support = +PL": "P * L",
        "v_tip = -PL^3/3EI": "-P * L ** 3 / (3 * EI)",
        "theta_tip = -PL^2/2EI": "-P * L ** 2 / (2 * EI)"}),
}
# (file, class) holding the input constants -> case type
INPUT_SOURCES: Dict[Tuple[str, str], str] = {(_T06, "VerifySimplySupportedUDL"): SS_UDL,
                                             (_T03, "B2_Cantilever"): CANTILEVER_TIP}
MATCHED = "MATCHED_INPUTS_CLOSED_FORM"
CROSS_STATUSES = (MATCHED,)

# Phase 4.3D: approved source constants (value, unit, conversion quantity) per input source,
# exactly as the source files state them (read as text by the tests, never imported)
INPUT_CONSTANTS: Dict[Tuple[str, str], Dict[str, Tuple[float, str, str]]] = {
    (_T06, "VerifySimplySupportedUDL"): {
        "E": (2.0e8, "kN/m2", "stress"), "G": (7.7e7, "kN/m2", "stress"),
        "A": (1.0e-2, "m2", "area"), "I": (1.0e-4, "m4", "inertia"),
        "J": (1.0e-4, "m4", "inertia"), "L": (6.0, "m", "length"),
        "W": (10.0, "kN/m", "line_force")},
    (_T03, "B2_Cantilever"): {
        "E": (2.0e8, "kN/m2", "stress"), "G": (7.7e7, "kN/m2", "stress"),
        "A": (1.0e-2, "m2", "area"), "I": (1.0e-4, "m4", "inertia"),
        "J": (1.0e-4, "m4", "inertia"), "L": (6.0, "m", "length"),
        "P": (10.0, "kN", "force")},
}
# Formula variables in terms of the source constants (how the source passes them in)
FORMULA_VARIABLES: Dict[Tuple[str, str], Dict[str, str]] = {
    (_REFB, "ss_udl"): {"w": "W", "L": "L", "EI": "E * I"},        # ss_udl(W, L, EI) in test_06
    (_T03, "B2_Cantilever"): {"P": "P", "L": "L", "EI": "E * I"},   # module constants of test_03
}
# Approved cross-check mapping per result: (formula file, symbol, quantity, source unit, sign)
APPROVED_CROSS_CHECKS: Dict[str, Tuple[str, str, str, str, float]] = {
    "B06_R1_FY": (_REFB, "ss_udl", "R", "kN", 1.0),
    "B06_R3_FY": (_REFB, "ss_udl", "R", "kN", 1.0),
    "B06_M_MID": (_REFB, "ss_udl", "M_mid", "kN*m", 1.0),
    "B06_UY_MID": (_REFB, "ss_udl", "v_mid", "m", -1.0),          # downward magnitude -> -Y
    "B06_RZ1": (_REFB, "ss_udl", "theta_end", "rad", -1.0),       # Z-up RY1 -> Y-up RZ1
    "B06_RZ3": (_REFB, "ss_udl", "theta_end", "rad", 1.0),
    "B07_R1_FY": (_T03, "B2_Cantilever", "R_y = P", "kN", 1.0),
    "B07_R1_MZ": (_T03, "B2_Cantilever", "M_support = +PL", "kN*m", 1.0),
    "B07_UY_TIP": (_T03, "B2_Cantilever", "v_tip = -PL^3/3EI", "m", 1.0),
    "B07_RZ_TIP": (_T03, "B2_Cantilever", "theta_tip = -PL^2/2EI", "rad", 1.0),
}


# ---------------------------------------------------------------- restricted formula evaluator
class FormulaError(ValueError):
    """A formula outside the restricted grammar, or one that cannot be evaluated."""


MAX_FORMULA_LENGTH = 500      # characters
MAX_FORMULA_TOKENS = 200
MAX_FORMULA_DEPTH = 32        # nested parentheses, unary signs and exponents

FORMULA_GRAMMAR = """
expression := term (("+" | "-") term)*
term       := unary (("*" | "/") unary)*
unary      := ("+" | "-") unary | power
power      := atom ("**" unary)?          (right-associative, binds tighter than unary minus)
atom       := NUMBER | NAME | "(" expression ")"
NUMBER     := (digits ["." digits] | "." digits) [("e" | "E") ["+" | "-"] digits]
              (a decimal point must be followed by at least one digit: "1." is rejected,
               "1.0" and ".5" are accepted)
NAME       := a registered constant or formula variable (letters, digits, "_")
Limits: at most 500 characters, 200 tokens and nesting depth 32.
Nothing else is accepted: no function calls, attributes, indexing, comparisons, strings,
keywords or other operators. Unknown names, malformed input, division by zero (including
0 ** negative), overflow, excessive nesting and non-finite results raise FormulaError;
no other exception escapes. This is not a Python evaluator.
"""


def _formula_tokens(text: str) -> List[Tuple[str, str]]:
    if not isinstance(text, str) or not text.strip():
        raise FormulaError("empty formula")
    if len(text) > MAX_FORMULA_LENGTH:
        raise FormulaError(f"formula longer than {MAX_FORMULA_LENGTH} characters")
    out: List[Tuple[str, str]] = []
    k, n = 0, len(text)
    while k < n:
        ch = text[k]
        if ch in " \t":
            k += 1
        elif ch == "*" and text[k:k + 2] == "**":
            out.append(("op", "**"))
            k += 2
        elif ch in "+-*/()":
            out.append(("op", ch))
            k += 1
        elif ch.isdigit() or (ch == "." and k + 1 < n and text[k + 1].isdigit()):
            j = k
            while j < n and text[j].isdigit():
                j += 1
            if j < n and text[j] == ".":
                j += 1
                if not (j < n and text[j].isdigit()):
                    raise FormulaError(f"malformed number at position {k}: a decimal point "
                                       "must be followed by a digit")
                while j < n and text[j].isdigit():
                    j += 1
            if j < n and text[j] in "eE":
                j2 = j + 1
                if j2 < n and text[j2] in "+-":
                    j2 += 1
                if not (j2 < n and text[j2].isdigit()):
                    raise FormulaError(f"malformed number at position {k}")
                while j2 < n and text[j2].isdigit():
                    j2 += 1
                j = j2
            out.append(("num", text[k:j]))
            k = j
        elif ch.isalpha() or ch == "_":
            j = k
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            out.append(("name", text[k:j]))
            k = j
        else:
            raise FormulaError(f"unsupported character {ch!r} at position {k}")
        if len(out) > MAX_FORMULA_TOKENS:
            raise FormulaError(f"formula has more than {MAX_FORMULA_TOKENS} tokens")
    return out


class _FormulaReader:
    """Recursive-descent evaluation of FORMULA_GRAMMAR over numbers only."""

    def __init__(self, tokens, env):
        self.t, self.k, self.env, self.depth = tokens, 0, env, 0

    def _deeper(self):
        self.depth += 1
        if self.depth > MAX_FORMULA_DEPTH:
            raise FormulaError(f"nesting deeper than {MAX_FORMULA_DEPTH}")

    def _shallower(self):
        self.depth -= 1

    def _peek(self):
        return self.t[self.k] if self.k < len(self.t) else ("end", "")

    def _take(self):
        tok = self._peek()
        self.k += 1
        return tok

    def expression(self):
        v = self.term()
        while self._peek() in (("op", "+"), ("op", "-")):
            op = self._take()[1]
            w = self.term()
            v = v + w if op == "+" else v - w
        return v

    def term(self):
        v = self.unary()
        while self._peek() in (("op", "*"), ("op", "/")):
            op = self._take()[1]
            w = self.unary()
            if op == "/":
                if w == 0:
                    raise FormulaError("division by zero")
                v = v / w
            else:
                v = v * w
        return v

    def unary(self):
        if self._peek() in (("op", "+"), ("op", "-")):
            op = self._take()[1]
            self._deeper()
            v = self.unary()
            self._shallower()
            return -v if op == "-" else v
        return self.power()

    def power(self):
        base = self.atom()
        if self._peek() == ("op", "**"):
            self._take()
            self._deeper()
            exponent = self.unary()
            self._shallower()
            if base == 0 and exponent < 0:
                raise FormulaError("division by zero (zero to a negative power)")
            try:
                return base ** exponent
            except ZeroDivisionError:
                raise FormulaError("division by zero (zero to a negative power)") from None
        return base

    def atom(self):
        kind, val = self._take()
        if kind == "num":
            return float(val)
        if kind == "name":
            if self._peek() == ("op", "("):
                raise FormulaError(f"function calls are not supported ({val}(...))")
            if val not in self.env:
                raise FormulaError(f"unknown name {val!r}")
            v = self.env[val]
            if not isinstance(v, float) or not math.isfinite(v):
                raise FormulaError(f"name {val!r} is not a finite number")
            return v
        if (kind, val) == ("op", "("):
            self._deeper()
            v = self.expression()
            self._shallower()
            if self._take() != ("op", ")"):
                raise FormulaError("missing closing parenthesis")
            return v
        raise FormulaError(f"unexpected token {val!r}" if val else "unexpected end of formula")


def evaluate_formula(text: str, env: Dict[str, float]) -> float:
    """Evaluate a registered formula under FORMULA_GRAMMAR with registered constants only."""
    reader = _FormulaReader(_formula_tokens(text), {k: float(v) for k, v in env.items()
                                                    if isinstance(v, (int, float))
                                                    and not isinstance(v, bool)})
    try:
        v = reader.expression()
    except FormulaError:
        raise
    except OverflowError as exc:
        raise FormulaError(f"overflow: {exc}") from None
    except ZeroDivisionError as exc:
        raise FormulaError(f"division by zero: {exc}") from None
    except RecursionError:
        raise FormulaError("nesting too deep") from None
    except (ArithmeticError, TypeError, ValueError) as exc:
        raise FormulaError(f"cannot evaluate: {exc}") from None
    if reader._peek() != ("end", ""):
        raise FormulaError(f"unexpected token {reader._peek()[1]!r}")
    if not (isinstance(v, float) and math.isfinite(v)):
        raise FormulaError("result is not a finite number")
    return v


def registered_source_value(source_file: str, symbol: str, quantity: str,
                            constants_file: str, constants_symbol: str) -> float:
    """Independent source value: the registered formula evaluated with the registered
    constants (never fields of a benchmark record)."""
    reg = REFERENCE_SOURCES.get((source_file, symbol))
    consts = INPUT_CONSTANTS.get((constants_file, constants_symbol))
    variables = FORMULA_VARIABLES.get((source_file, symbol))
    if reg is None or consts is None or variables is None or quantity not in reg[2]:
        raise FormulaError("source, inputs or quantity not registered")
    base = {name: v[0] for name, v in consts.items()}
    env = {var: evaluate_formula(expr, base) for var, expr in variables.items()}
    return evaluate_formula(reg[2][quantity], env)


def input_fingerprint(inputs) -> str:
    """Deterministic 64-bit FNV-1a fingerprint of recorded input values (change detection,
    not cryptography; the register itself is pinned by a SHA-256 test)."""
    h = 0xcbf29ce484222325
    for byte in repr(tuple(inputs)).encode("utf-8"):
        h ^= byte
        h = (h * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


# Comparison metadata protected by the register (Phase 4.3F): (field, diagnostic if it differs)
METADATA_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("component", "BF201"), ("location", "BF202"), ("kind", "BF203"), ("quantity", "BF204"),
    ("unit", "BF205"), ("abs_tol", "BF206"), ("rel_tol", "BF207"), ("tol_unit", "BF208"),
    ("equation", "BF209"), ("sign_convention", "BF210"))
_METADATA_TYPES = {"abs_tol": float, "rel_tol": float}


def result_metadata(r: "ExpectedResult") -> Dict[str, object]:
    """The comparison metadata of a result, in the register's field names."""
    t = r.tolerance
    return {"component": r.component, "location": r.location, "kind": r.kind,
            "quantity": r.quantity, "unit": r.unit,
            "abs_tol": getattr(t, "abs_tol", None), "rel_tol": getattr(t, "rel_tol", None),
            "tol_unit": getattr(t, "unit", None), "equation": r.equation,
            "sign_convention": r.sign_convention}


# Approved-reference register (Phase 4.3D; metadata added in Phase 4.3F): benchmark ->
# result -> (approved value, approved input fingerprint, approved comparison metadata with
# the full canonical equation and sign-convention text). Revising an approved reference
# requires a deliberate edit here AND of the SHA-256 pinned in tests/test_workbench_phase43d.py.
# This detects accidental or unreviewed changes; it cannot prevent a deliberate, coordinated
# edit of both.
APPROVED_REFERENCES: Dict[str, Dict[str, tuple]] = {
    "BM01": {
        "B01_R1_FY": (30000.0, "cdd453f1735c3d4a", {
            "component": 'FY',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1 = wL/2',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B01_R2_FY": (30000.0, "cdd453f1735c3d4a", {
            "component": 'FY',
            "location": 'node 2',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R2 = wL/2',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B01_R1_FX": (0.0, "cdd453f1735c3d4a", {
            "component": 'FX',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1x = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B01_MMAX": (45000.0, "cdd453f1735c3d4a", {
            "component": 'M',
            "location": 'member 1 at x = 3.0 m (midspan)',
            "kind": 'moment',
            "quantity": 'bending moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'Mmax = wL^2/8',
            "sign_convention": 'Beam bending moment M(x): sagging positive (bottom fibre, -Y side, in tension); x measured from node 1.',
        }),
        "B01_UY_MID": (-0.10546875, "d9f160631427567c", {
            "component": 'UY',
            "location": 'member 1 at x = 3.0 m (midspan)',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'delta_max = 5wL^4/(384EI)',
            "sign_convention": 'Displacement positive along +Y; negative = downward.',
        }),
    },
    "BM02": {
        "B02_R1_FY": (10000.0, "f24fdfcc2659e84a", {
            "component": 'FY',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1y = P',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B02_R1_FX": (0.0, "f24fdfcc2659e84a", {
            "component": 'FX',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1x = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B02_R1_MZ": (30000.0, "f24fdfcc2659e84a", {
            "component": 'MZ',
            "location": 'node 1',
            "kind": 'moment',
            "quantity": 'support reaction',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M1 = P L',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B02_M_FIXED": (-30000.0, "f24fdfcc2659e84a", {
            "component": 'M',
            "location": 'member 1 at x = 0 (fixed end)',
            "kind": 'moment',
            "quantity": 'bending moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M(0) = -P L',
            "sign_convention": 'Beam bending moment M(x): sagging positive (bottom fibre, -Y side, in tension); x measured from node 1.',
        }),
        "B02_UY_TIP": (-0.05625, "56545db1e6a7eeaa", {
            "component": 'UY',
            "location": 'node 2',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'delta_tip = P L^3 / (3 E I)',
            "sign_convention": 'Displacement positive along +Y; negative = downward.',
        }),
    },
    "BM03": {
        "B03_R1_FY": (5000.0, "51d2a9666c84addb", {
            "component": 'FY',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1y = P/2',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B03_R2_FY": (5000.0, "51d2a9666c84addb", {
            "component": 'FY',
            "location": 'node 2',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R2y = P * 2/4',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B03_R1_FX": (0.0, "51d2a9666c84addb", {
            "component": 'FX',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1x = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B03_N2": (-6009.252125773316, "51d2a9666c84addb", {
            "component": 'N',
            "location": 'member 2 (nodes 1-3)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N = -(P/2) / sin(theta), sin(theta) = 3/sqrt(13)',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B03_N3": (-6009.252125773316, "51d2a9666c84addb", {
            "component": 'N',
            "location": 'member 3 (nodes 2-3)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N = -(P/2) / sin(theta), sin(theta) = 3/sqrt(13)',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B03_N1": (3333.3333333333335, "51d2a9666c84addb", {
            "component": 'N',
            "location": 'member 1 (nodes 1-2)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N1 = -N3 cos(theta) = (P/2) cot(theta), cot(theta) = 2/3',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
    },
    "BM04": {
        "B04_RA_FX": (-7500.0, "72d49824cb82e063", {
            "component": 'FX',
            "location": 'node 1 (A)',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'Ax = -P - Dx',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B04_RA_FY": (-3750.0, "72d49824cb82e063", {
            "component": 'FY',
            "location": 'node 1 (A)',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'Ay = -Dy',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B04_RD_FX": (-2500.0, "72d49824cb82e063", {
            "component": 'FX',
            "location": 'node 5 (D)',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'Dx = -2 Dy / 3 (hinge condition)',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B04_RD_FY": (3750.0, "72d49824cb82e063", {
            "component": 'FY',
            "location": 'node 5 (D)',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'Dy = P * 3 / 8',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B04_H_FX": (2500.0, "72d49824cb82e063", {
            "component": 'FX',
            "location": 'node 3 (H), on the right part',
            "kind": 'force',
            "quantity": 'internal hinge force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'H = -(Dx, Dy)',
            "sign_convention": 'Force exerted on the right part (H-C-D) by the left part at H; global components.',
        }),
        "B04_H_FY": (-3750.0, "72d49824cb82e063", {
            "component": 'FY',
            "location": 'node 3 (H), on the right part',
            "kind": 'force',
            "quantity": 'internal hinge force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'H = -(Dx, Dy)',
            "sign_convention": 'Force exerted on the right part (H-C-D) by the left part at H; global components.',
        }),
        "B04_H_M": (0.0, "72d49824cb82e063", {
            "component": 'Mz_global',
            "location": 'node 3 (H)',
            "kind": 'moment',
            "quantity": 'bending moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_H = 0 (internal hinge)',
            "sign_convention": 'Member end moment: moment about global +Z exerted ON the member end BY the joint (counter-clockwise positive). Bending-moment magnitude = |end moment|.',
        }),
        "B04_N1": (8250.0, "72d49824cb82e063", {
            "component": 'N',
            "location": 'member 1 (A-B)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N1 = F_B . x1',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B04_N2": (-2500.0, "72d49824cb82e063", {
            "component": 'N',
            "location": 'member 2 (B-H)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N2 = F_H . x2',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B04_N3": (-2500.0, "72d49824cb82e063", {
            "component": 'N',
            "location": 'member 3 (H-C)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N3 = F_C . x3',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B04_N4": (-3750.0, "72d49824cb82e063", {
            "component": 'N',
            "location": 'member 4 (C-D)',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N4 = F_D . x4',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B04_M1_B": (7500.0, "72d49824cb82e063", {
            "component": 'Mz_global',
            "location": 'member 1 end j (B)',
            "kind": 'moment',
            "quantity": 'member end moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_B = -(r_A - r_B) x F_A',
            "sign_convention": 'Member end moment: moment about global +Z exerted ON the member end BY the joint (counter-clockwise positive). Bending-moment magnitude = |end moment|.',
        }),
        "B04_M2_B": (-7500.0, "72d49824cb82e063", {
            "component": 'Mz_global',
            "location": 'member 2 end i (B)',
            "kind": 'moment',
            "quantity": 'member end moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_B = -(r_H - r_B) x F_H',
            "sign_convention": 'Member end moment: moment about global +Z exerted ON the member end BY the joint (counter-clockwise positive). Bending-moment magnitude = |end moment|.',
        }),
        "B04_M3_C": (-7500.0, "72d49824cb82e063", {
            "component": 'Mz_global',
            "location": 'member 3 end j (C)',
            "kind": 'moment',
            "quantity": 'member end moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_C = -(r_H - r_C) x F_H',
            "sign_convention": 'Member end moment: moment about global +Z exerted ON the member end BY the joint (counter-clockwise positive). Bending-moment magnitude = |end moment|.',
        }),
        "B04_M4_C": (7500.0, "72d49824cb82e063", {
            "component": 'Mz_global',
            "location": 'member 4 end i (C)',
            "kind": 'moment',
            "quantity": 'member end moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_C = -(r_D - r_C) x F_D',
            "sign_convention": 'Member end moment: moment about global +Z exerted ON the member end BY the joint (counter-clockwise positive). Bending-moment magnitude = |end moment|.',
        }),
    },
    "BM05": {
        "B05_R1_FX": (-10000.0, "2961be03b51a80b0", {
            "component": 'FX',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1x = -P',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed; Z is the member axis here.',
        }),
        "B05_R1_FY": (0.0, "2961be03b51a80b0", {
            "component": 'FY',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1y = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed; Z is the member axis here.',
        }),
        "B05_R1_FZ": (0.0, "2961be03b51a80b0", {
            "component": 'FZ',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1z = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed; Z is the member axis here.',
        }),
        "B05_R1_MX": (0.0, "2961be03b51a80b0", {
            "component": 'MX',
            "location": 'node 1',
            "kind": 'moment',
            "quantity": 'support reaction',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M1x = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed; Z is the member axis here.',
        }),
        "B05_R1_MY": (-30000.0, "2961be03b51a80b0", {
            "component": 'MY',
            "location": 'node 1',
            "kind": 'moment',
            "quantity": 'support reaction',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M1y = -P L',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed; Z is the member axis here.',
        }),
        "B05_R1_MZ": (0.0, "2961be03b51a80b0", {
            "component": 'MZ',
            "location": 'node 1',
            "kind": 'moment',
            "quantity": 'support reaction',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M1z = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed; Z is the member axis here.',
        }),
        "B05_N": (0.0, "2961be03b51a80b0", {
            "component": 'N',
            "location": 'member 1',
            "kind": 'force',
            "quantity": 'axial force',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'N = F . x = 0',
            "sign_convention": 'Axial force N: tension positive (N = force at end j . local x).',
        }),
        "B05_T": (0.0, "2961be03b51a80b0", {
            "component": 'T',
            "location": 'member 1',
            "kind": 'moment',
            "quantity": 'torsional moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'T = (r x F) . x = 0',
            "sign_convention": 'Torsion T: moment about local x (right-hand rule).',
        }),
        "B05_M_BASE": (30000.0, "2961be03b51a80b0", {
            "component": 'M_local_y',
            "location": 'member 1 at node 1 (base)',
            "kind": 'moment',
            "quantity": 'bending moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": '|M| = P L',
            "sign_convention": 'Magnitude of the bending moment about local y (= global +Y); its direction is that of the support reaction B05_R1_MY.',
        }),
        "B05_UX_TIP": (0.08999999999999998, "5cb33308b5a26938", {
            "component": 'UX',
            "location": 'node 2',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'delta_tip = P L^3 / (3 E I_weak)',
            "sign_convention": 'Displacement positive along +X.',
        }),
        "B05_UY_TIP": (0.0, "d9ce26d0886f0be2", {
            "component": 'UY',
            "location": 'node 2',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'UY = 0',
            "sign_convention": 'Displacement positive along +Y.',
        }),
        "B05_UZ_TIP": (0.0, "af7c64755d7528e1", {
            "component": 'UZ',
            "location": 'node 2',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'UZ = 0',
            "sign_convention": 'Displacement positive along +Z.',
        }),
    },
    "BM06": {
        "B06_R1_FY": (30000.0, "148edea49b72f75d", {
            "component": 'FY',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R = wL/2',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B06_R3_FY": (30000.0, "148edea49b72f75d", {
            "component": 'FY',
            "location": 'node 3',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R = wL/2',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B06_R1_FX": (0.0, "148edea49b72f75d", {
            "component": 'FX',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R1x = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B06_M_MID": (45000.0, "148edea49b72f75d", {
            "component": 'M',
            "location": 'node 2 (midspan, x = 3.0 m)',
            "kind": 'moment',
            "quantity": 'bending moment',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_mid = wL^2/8',
            "sign_convention": 'Beam bending moment M(x): sagging positive (bottom fibre, -Y side, in tension); x measured from node 1.',
        }),
        "B06_UY_MID": (-0.0084375, "e635b81195a1d31f", {
            "component": 'UY',
            "location": 'node 2 (midspan)',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'v_mid = -5wL^4/(384EI)',
            "sign_convention": 'Displacement positive along +Y; negative = downward.',
        }),
        "B06_RZ1": (-0.0045, "e635b81195a1d31f", {
            "component": 'RZ',
            "location": 'node 1',
            "kind": 'rotation',
            "quantity": 'rotation',
            "unit": 'rad',
            "abs_tol": 1e-12,
            "rel_tol": 1e-05,
            "tol_unit": 'rad',
            "equation": 'RZ1 = -wL^3/(24EI)',
            "sign_convention": 'Rotation RZ about global +Z (right-hand rule): for a member along +X, RZ = dv/dx (positive when the member turns towards +Y).',
        }),
        "B06_RZ3": (0.0045, "e635b81195a1d31f", {
            "component": 'RZ',
            "location": 'node 3',
            "kind": 'rotation',
            "quantity": 'rotation',
            "unit": 'rad',
            "abs_tol": 1e-12,
            "rel_tol": 1e-05,
            "tol_unit": 'rad',
            "equation": 'RZ3 = +wL^3/(24EI)',
            "sign_convention": 'Rotation RZ about global +Z (right-hand rule): for a member along +X, RZ = dv/dx (positive when the member turns towards +Y).',
        }),
    },
    "BM07": {
        "B07_R1_FY": (10000.0, "a83c81458d185fe6", {
            "component": 'FY',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R_y = P',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B07_R1_FX": (0.0, "a83c81458d185fe6", {
            "component": 'FX',
            "location": 'node 1',
            "kind": 'force',
            "quantity": 'support reaction',
            "unit": 'N',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N',
            "equation": 'R_x = 0',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B07_R1_MZ": (60000.0, "a83c81458d185fe6", {
            "component": 'MZ',
            "location": 'node 1',
            "kind": 'moment',
            "quantity": 'support reaction',
            "unit": 'N*m',
            "abs_tol": 0.001,
            "rel_tol": 1e-06,
            "tol_unit": 'N*m',
            "equation": 'M_support = +PL',
            "sign_convention": 'Reaction = force or moment exerted BY the support ON the structure (global components). Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of plane. Forces and displacements are positive along +X/+Y/+Z; moments and rotations positive by the right-hand rule.',
        }),
        "B07_UY_TIP": (-0.036, "073efde0e7a684e1", {
            "component": 'UY',
            "location": 'node 2',
            "kind": 'displacement',
            "quantity": 'displacement',
            "unit": 'm',
            "abs_tol": 1e-09,
            "rel_tol": 1e-05,
            "tol_unit": 'm',
            "equation": 'v_tip = -PL^3/(3EI)',
            "sign_convention": 'Displacement positive along +Y; negative = downward.',
        }),
        "B07_RZ_TIP": (-0.009, "073efde0e7a684e1", {
            "component": 'RZ',
            "location": 'node 2',
            "kind": 'rotation',
            "quantity": 'rotation',
            "unit": 'rad',
            "abs_tol": 1e-12,
            "rel_tol": 1e-05,
            "tol_unit": 'rad',
            "equation": 'theta_tip = -PL^2/(2EI)',
            "sign_convention": 'Rotation RZ about global +Z (right-hand rule): for a member along +X, RZ = dv/dx (positive when the member turns towards +Y).',
        }),
    },
}


# ---------------------------------------------------------------- records
@dataclass(frozen=True)
class Tolerance:
    """Allowed difference when a later result is compared with the reference:
    |value - reference| <= max(abs_tol, rel_tol * |reference|)."""
    abs_tol: float
    rel_tol: float
    unit: str
    reason: str

    def allows(self, reference: float, value: float) -> bool:
        return abs(value - reference) <= max(self.abs_tol, self.rel_tol * abs(reference))


TOL_FORCE = Tolerance(1e-3, 1e-6, "N",
                      "Statically determinate: the value follows from equilibrium alone, so a "
                      "correct linear analysis matches it to round-off. 1e-6 relative leaves room "
                      "for floating-point error only; the 1 mN floor (1e-7 of the 10 kN load) lets "
                      "zero-valued components be checked without a meaningless relative test.")
TOL_MOMENT = Tolerance(1e-3, 1e-6, "N*m",
                       "Statically determinate: from equilibrium alone, so only round-off is "
                       "allowed. The 1 mN*m floor makes zero-valued moments testable.")
TOL_DISP = Tolerance(1e-9, 1e-5, "m",
                     "Closed-form Euler-Bernoulli result (no shear deformation). The same "
                     "theory reproduces it exactly at nodes, apart from round-off in a stiffness "
                     "matrix whose axial and bending terms differ by several orders of magnitude; "
                     "1e-5 relative (about 1 micrometre here) allows that and no more. A 1 "
                     "nanometre floor covers zero-valued components. Shear-deformable elements "
                     "are not covered by this tolerance.")
TOL_ROT = Tolerance(1e-12, 1e-5, "rad",
                    "Closed-form Euler-Bernoulli nodal rotation; same reasoning as for "
                    "displacements (round-off only). The 1e-12 rad floor covers zero values.")
_TOL_BY_KIND = {"force": TOL_FORCE, "moment": TOL_MOMENT, "displacement": TOL_DISP,
                "rotation": TOL_ROT}


@dataclass(frozen=True)
class ReferenceProvenance:
    """Where an expected value comes from and how it was checked (never a solver)."""
    method: str                  # HAND or CLOSED_FORM
    source: str                  # where the derivation lives
    checks: Tuple[str, ...]      # independent checks, e.g. tests, audits, existing references


@dataclass(frozen=True)
class ExpectedResult:
    id: str
    quantity: str            # e.g. "support reaction", "axial force", "bending moment"
    location: str            # e.g. "node 1", "member 2 end j", "member 1 at x = 3.0 m"
    component: str           # e.g. "FY", "UY", "N", "M", "Mz_global"
    value: float             # SI value
    unit: str
    kind: str                # "force", "moment", "displacement" or "rotation"
    equation: str
    steps: Tuple[str, ...]
    sign_convention: str
    tolerance: Tolerance
    depends_on: Tuple[str, ...] = ()   # declared input keys (see declared_inputs)
    derivation: str = INDEPENDENT
    spec_stated: str = ""    # note when the specification stated a different value
    reference: Optional[ReferenceProvenance] = None
    inputs: Tuple[Tuple[str, tuple], ...] = ()   # input values when the reference was derived


@dataclass(frozen=True)
class InactivityCondition:
    """A modelling condition that keeps a placeholder physically inactive.
    kind "restrained": target = node id, detail = DOF name.
    kind "released": target = member id, detail = "i:T" / "j:Mz" ...
    kind "no_load": target = None, detail = "FZ,MX,MY" (global components that must carry
                    no load anywhere; member loads count by their global direction).
    kind "no_member_load": target = member id, detail = "" (no member load on it)."""
    kind: str
    target: Optional[int]
    detail: str


@dataclass(frozen=True)
class PlaceholderNote:
    """A schema-required property that is not physically active in the reference."""
    location: str            # "material B01_STEEL" or "section B01_SEC"
    prop: str                # "G", "I_weak", "J", ...
    reason: str              # why it is required
    value: Optional[float] = None                  # the placeholder value (must match the model)
    inactive_because: str = ""                     # why it is physically inactive
    conditions: Tuple[InactivityCondition, ...] = ()
    excluded_results: Tuple[str, ...] = ()         # results that must not depend on it

    @property
    def key(self) -> str:
        return f"{self.location}.{self.prop}"


@dataclass(frozen=True)
class ModellingRestraint:
    """Restrained DOFs at a node that represent the idealisation, not a physical support."""
    node_id: int
    dofs: Tuple[str, ...]
    reason: str
    provenance: Optional[am.Provenance]


@dataclass(frozen=True)
class PhysicalSupport:
    """A physical support condition: its kind fixes exactly which DOFs it restrains."""
    node_id: int
    kind: str                # one of SUPPORT_KINDS
    dofs: Tuple[str, ...]
    provenance: Optional[am.Provenance]


@dataclass(frozen=True)
class ModellingRelease:
    """A member-end release that only encodes the idealisation (not a specified joint)."""
    member_id: int
    end: str                 # "i" or "j"
    component: str           # one of am.END_FORCE_NAMES
    reason: str
    provenance: Optional[am.Provenance]


@dataclass(frozen=True)
class RepresentationNote:
    """A representation choice that changes the model layout (e.g. a member split)."""
    target: str
    text: str
    provenance: Optional[am.Provenance]


@dataclass(frozen=True)
class AlternativeResult:
    """The same quantity under another interpretation. COMPARISON ONLY, never a reference."""
    id: str
    frame: str
    component: str
    value: float
    unit: str
    steps: Tuple[str, ...]
    status: str = COMPARISON_ONLY


@dataclass(frozen=True)
class CrossConstant:
    """An input constant of an existing reference case, mapped to a benchmark input."""
    name: str                # as written in the source, e.g. "E"
    value: float             # in the source's units
    unit: str                # source unit, e.g. "kN/m2"
    kind: str                # am.UNITS quantity used for the conversion, e.g. "stress"
    input_key: str           # benchmark input it must equal after conversion
    magnitude: bool = False  # compare |benchmark value| (load direction handled by the frame)


@dataclass(frozen=True)
class CrossCheck:
    """A structured cross-check of one expected result against an existing reference."""
    result_id: str
    source_file: str         # file with the formula
    symbol: str              # function or test class with the formula
    quantity: str            # dictionary key or check label in the source
    formula: str             # expression as ast.unparse prints it
    constants_file: str      # file with the input constants
    constants_symbol: str    # test class that uses them
    constants: Tuple[CrossConstant, ...]
    unit_system: str         # e.g. "kN, m"
    source_unit: str         # unit of the formula result in the source
    source_value: float      # formula result with the source constants
    sign: float              # +1 / -1 frame mapping of the component
    conversion: str          # how the value maps to the benchmark (units, sign)
    status: str = MATCHED

    def summary(self) -> str:
        return (f"{self.source_file}::{self.symbol} [{self.quantity}] = {self.formula} "
                f"({self.unit_system}); inputs {self.constants_file}::{self.constants_symbol}")

    def __contains__(self, text: str) -> bool:
        return text in self.summary()


@dataclass(frozen=True)
class Benchmark:
    id: str
    name: str
    description: str
    idealization: str
    nodes: Tuple[Tuple[int, Tuple[float, float, float]], ...]
    node_labels: Tuple[Tuple[int, str], ...]
    members: Tuple[Tuple[int, int, int], ...]          # (member id, node i, node j)
    model: am.AnalysisModel
    assumptions: Tuple[str, ...]
    sign_conventions: Tuple[str, ...]
    limitations: Tuple[str, ...]
    input_provenance: Optional[am.Provenance]
    expected: Tuple[ExpectedResult, ...]
    placeholders: Tuple[PlaceholderNote, ...] = ()
    orientation: Tuple[str, ...] = ()                  # per-member axis derivations
    units: Tuple[Tuple[str, str], ...] = tuple(SI_UNITS.items())
    frame: str = ""                                    # global frame (FRAMES)
    modelling_restraints: Tuple[ModellingRestraint, ...] = ()
    modelling_releases: Tuple[ModellingRelease, ...] = ()
    representation: Tuple[RepresentationNote, ...] = ()
    alternatives: Tuple[AlternativeResult, ...] = ()
    variant_of: str = ""                               # matching-input case of this benchmark
    cross_check: Tuple[CrossCheck, ...] = ()           # structured existing-reference checks
    physical_supports: Tuple[PhysicalSupport, ...] = ()
    analysis_plane: str = ""                           # "XY" for planar benchmarks, "" for 3D
    out_of_plane_loads_permitted: bool = False
    element_kinds: Tuple[Tuple[int, str], ...] = ()    # (member id, "truss")
    source_frame: str = ""                             # frame of the existing source case
    reference_case: str = ""                           # case type of the existing source

    def node_xyz(self) -> Dict[int, Tuple[float, float, float]]:
        return dict(self.nodes)

    def result(self, result_id: str) -> ExpectedResult:
        for r in self.expected:
            if r.id == result_id:
                return r
        raise KeyError(result_id)

    def modelling_dofs(self, node_id: int) -> Tuple[str, ...]:
        out: List[str] = []
        for mr in self.modelling_restraints:
            if mr.node_id == node_id:
                out.extend(d for d in mr.dofs if d not in out)
        return tuple(out)

    def physical_dofs(self, node_id: int) -> Tuple[str, ...]:
        """Restrained DOFs at a node that are not declared modelling-only."""
        modelling = set(self.modelling_dofs(node_id))
        for s in self.model.supports:
            if s.node_id == node_id and isinstance(s.restraints, tuple) and len(s.restraints) == 6:
                return tuple(d for d, r in zip(am.DOF_NAMES, s.restraints)
                             if r == R and d not in modelling)
        return ()

    def declared_physical_dofs(self, node_id: int) -> Tuple[str, ...]:
        out: List[str] = []
        for ps in self.physical_supports:
            if ps.node_id == node_id:
                out.extend(d for d in ps.dofs if d not in out)
        return tuple(out)


# ---------------------------------------------------------------- provenance helpers
def provenance_class(p) -> Optional[str]:
    """SPECIFIED / USER_DECISION / IDEALISATION / ILLUSTRATIVE / PLACEHOLDER /
    EXISTING_REF_INPUT, or None when the source is missing or not recognised."""
    if not (isinstance(p, am.Provenance) and isinstance(p.source, str)):
        return None
    for prefix, cls in _CLASS_PREFIXES:
        if p.source.startswith(prefix):
            return cls
    return None


def property_states(bm: Benchmark) -> Dict[str, str]:
    """State of every stored engineering value, e.g. {"section B01_SEC.J": "PLACEHOLDER"}."""
    out = {}
    for loc, lab, _kind, v in _model_values(bm.model):
        known = isinstance(v, am.SourcedValue) and v.known
        out[f"{loc}.{lab}"] = (provenance_class(v.provenance) or "UNRECOGNISED") if known \
            else UNKNOWN_STATE
    return out


# ---------------------------------------------------------------- vector helpers
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(_dot(a, a))
    if n == 0.0:
        raise ValueError("zero-length vector")
    return (a[0] / n, a[1] / n, a[2] / n)


def local_axes(start, end, beta_rad: float):
    """Local (x, y, z) unit vectors under the REV03_YUP convention (module docstring)."""
    x = _unit(_sub(end, start))
    ref = (0.0, 1.0, 0.0) if abs(_dot(x, (0.0, 1.0, 0.0))) < 0.95 else (0.0, 0.0, 1.0)
    d = _dot(ref, x)
    y0 = _unit((ref[0] - d * x[0], ref[1] - d * x[1], ref[2] - d * x[2]))
    z0 = _cross(x, y0)
    c, s = math.cos(beta_rad), math.sin(beta_rad)
    y = _unit(tuple(c * y0[k] + s * z0[k] for k in range(3)))
    z = _unit(_cross(x, y))
    return x, y, z


def geometry(bm: Benchmark) -> am.GeometryRef:
    """Read-only geometry view (lengths from the node coordinates)."""
    xyz = bm.node_xyz()
    members = {}
    for mid, i, j in bm.members:
        L = None
        if i in xyz and j in xyz:
            L = math.sqrt(_dot(_sub(xyz[j], xyz[i]), _sub(xyz[j], xyz[i])))
        members[mid] = (i, j, L)
    return am.GeometryRef(frozenset(xyz), members)


# ---------------------------------------------------------------- declared inputs
NOT_DECLARED = ("NOT DECLARED",)


def declared_inputs(bm: Benchmark) -> Tuple[str, ...]:
    """Every input key a result may depend on: stored values ("section S.I_strong",
    "load L1.value", "member 1.beta"), "node N", "member N", "member N.releases",
    "support N", "distance A-B" (between two existing nodes, independent of the node-list
    order), "load set", "support set" and "topology" (the node set with coordinates and the
    member set with connectivity: any added, removed or changed node or member)."""
    keys = [f"{loc}.{lab}" for loc, lab, _k, _v in _model_values(bm.model)]
    keys += [f"node {nid}" for nid, _ in bm.nodes]
    keys += [f"member {mid}" for mid, _, _ in bm.members]
    keys += [f"member {md.member_id}.releases" for md in bm.model.members]
    keys += [f"support {s.node_id}" for s in bm.model.supports]
    ids = sorted(nid for nid, _ in bm.nodes)
    keys += [f"distance {a}-{b}" for a in ids for b in ids if a < b]
    return tuple(keys) + ("load set", "support set", "topology")


def _load_signature(ld) -> tuple:
    v = ld.value
    return (ld.id, ld.case, ld.kind, ld.direction, ld.target, ld.system,
            (v.value, v.unit) if isinstance(v, am.SourcedValue) else repr(v),
            (ld.position.value, ld.position.unit) if isinstance(ld.position, am.SourcedValue) else None)


def input_value(bm: Benchmark, key: str) -> tuple:
    """Current value of a declared input (NOT_DECLARED when the key does not exist)."""
    for loc, lab, _k, v in _model_values(bm.model):
        if f"{loc}.{lab}" == key:
            return (v.value, v.unit) if isinstance(v, am.SourcedValue) and v.known else ("UNKNOWN",)
    if key == "load set":                      # every load: adding or changing one is a change
        return tuple(sorted((_load_signature(ld) for ld in bm.model.loads), key=repr))
    if key == "support set":                   # every boundary condition, physical or modelling
        return tuple(sorted(((s.node_id, tuple(s.restraints) if isinstance(s.restraints, (tuple, list))
                              else repr(s.restraints)) for s in bm.model.supports), key=repr))
    if key == "topology":                      # node set + member set (order-independent)
        return (tuple(sorted(bm.nodes, key=repr)), tuple(sorted(bm.members, key=repr)))
    kind, _, rest = key.partition(" ")
    if kind == "distance":
        a, _, b = rest.partition("-")
        xyz = bm.node_xyz()
        if not (a.isdigit() and b.isdigit()) or int(a) not in xyz or int(b) not in xyz:
            return NOT_DECLARED
        d = _sub(xyz[int(b)], xyz[int(a)])
        return (math.sqrt(_dot(d, d)),)
    ident, _, sub = rest.partition(".")
    if not ident.isdigit():
        return NOT_DECLARED
    n = int(ident)
    if kind == "node" and not sub:
        return tuple(bm.node_xyz().get(n, NOT_DECLARED))
    if kind == "support" and not sub:
        for s in bm.model.supports:
            if s.node_id == n:
                return tuple(s.restraints) if isinstance(s.restraints, (tuple, list)) else ("MALFORMED",)
        return NOT_DECLARED
    if kind == "member" and not sub:
        for mid, i, j in bm.members:
            if mid == n:
                return (i, j)
        return NOT_DECLARED
    if kind == "member" and sub == "releases":
        for md in bm.model.members:
            if md.member_id == n:
                return (tuple(md.release_i), tuple(md.release_j))
    return NOT_DECLARED


# ---------------------------------------------------------------- shared inputs
def _spec(n: str) -> am.Provenance:
    return am.Provenance(f"{SPEC_SOURCE} (user-supplied illustrative inputs)",
                         f"Benchmark {n}", "Illustrative verification input; not a real "
                         "structure, not a design source, not a bridge property")


def _placeholder(n: str, why: str) -> am.Provenance:
    return am.Provenance(f"{PLACEHOLDER_TAG} - supplied by the Phase 4.3 implementation",
                         f"Benchmark {n}", "Required only for Phase 4.2 schema completeness; "
                         "not used by any reference result of this benchmark; not a physically "
                         f"verified section or material property. {why}")


def _illustrative(n: str, why: str) -> am.Provenance:
    return am.Provenance(f"{ILLUSTRATIVE_TAG} - selected by the Phase 4.3 implementation",
                         f"Benchmark {n}", why)


def _ideal(n: str, what: str) -> am.Provenance:
    return am.Provenance(f"{IDEALISATION_TAG} - Phase 4.3 implementation (corrected in Phase 4.3A)",
                         f"Benchmark {n}", what)


def _orient(n: str) -> am.Provenance:
    return _ideal(n, "beta selected under the REV03_YUP local-axis convention so the in-plane "
                     "bending axis is the intended one; derivation in Benchmark.orientation")


def _sv(v, unit, prov):
    return am.SourcedValue(float(v), unit, prov)


REF_43 = ReferenceProvenance(
    HAND, "Phase 4.3 hand derivation: equation and steps stored in this record",
    ("Phase 4.3 tests: formula recomputation and equilibrium of the recorded values",
     "Phase 4.3A audit (Claude): independent hand re-derivation, VERIFIED"))
REF_43_B05 = ReferenceProvenance(
    HAND, "Phase 4.3 hand derivation: equation and steps stored in this record",
    ("Phase 4.3 tests: formula recomputation and equilibrium of the recorded values",
     "Phase 4.3A audit (Claude): VERIFIED in the REV03_YUP frame; the Z-up interpretation is "
     "recorded as an alternative (comparison only)",
     "User decision 2026-10-30: the Y-up value is the reference"))
REQUIRED_BY_SCHEMA = ("required by Phase 4.2 schema completeness (AM610 / AM611); the "
                      "specification gives no value")


def _r(rid, quantity, location, component, value, kind, equation, steps, sign, depends_on=(),
       spec_stated="", reference=REF_43):
    return ExpectedResult(rid, quantity, location, component, float(value), RESULT_UNITS[kind],
                          kind, equation, tuple(steps), sign, _TOL_BY_KIND[kind],
                          tuple(depends_on), INDEPENDENT, spec_stated, reference)


def _planar(n: str, nodes, extra=(), why="", prov=None):
    reason = ("planar idealisation: out-of-plane DOFs of a 6-DOF-per-node definition; no "
              "reaction under in-plane load") + (f"; {why}" if why else "")
    return tuple(ModellingRestraint(k, PLANAR_DOFS + tuple(extra), reason,
                                    prov or _ideal(n, "out-of-plane restraints added to "
                                                      "represent a planar structure in 3D"))
                 for k in nodes)


def _support_note(physical: str, modelling: str) -> str:
    return (f"physical: {physical}; modelling-only: {modelling} "
            "(see Benchmark.modelling_restraints)")


def _restrained(nodes, dofs):
    return tuple(InactivityCondition("restrained", n, d) for n in nodes for d in dofs)


def _released(members, ends_components):
    return tuple(InactivityCondition("released", m, ec) for m in members for ec in ends_components)


def _no_load(components):
    return (InactivityCondition("no_load", None, ",".join(components)),)


def _axis(members):
    """In-plane bending of these members must use I_strong (local z normal to the plane),
    so the placeholder I_weak is never the active in-plane inertia (Phase 4.3D, P14)."""
    return tuple(InactivityCondition("bending_axis", m, "I_strong") for m in members)


def _ph(location, prop, value, inactive, conditions):
    return PlaceholderNote(location, prop, REQUIRED_BY_SCHEMA, float(value), inactive,
                           tuple(conditions))


def _finish(bm: Benchmark, base: Tuple[str, ...], stiff: Tuple[str, ...] = (),
            overrides: Optional[Dict[str, Tuple[str, ...]]] = None) -> Benchmark:
    """Declare every result's input dependencies, record their current values (so a
    later input change is detected), and exclude every result from every placeholder."""
    overrides = overrides or {}
    base = tuple(base) + ("load set", "support set", "topology")
    expected = []
    for r in bm.expected:
        deps = overrides.get(r.id) or (base + stiff if r.kind in ("displacement", "rotation")
                                       else base)
        if r.id in overrides:
            deps = tuple(deps) + ("load set", "support set", "topology")
        expected.append(replace(r, depends_on=tuple(deps),
                                inputs=tuple((k, input_value(bm, k)) for k in deps)))
    ids = tuple(r.id for r in expected)
    placeholders = tuple(replace(p, excluded_results=ids) for p in bm.placeholders)
    return replace(bm, expected=tuple(expected), placeholders=placeholders)


SIGN_GLOBAL = ("Global axes right-handed. B01-B04: X horizontal, Y vertical (up), Z out of "
               "plane. Forces and displacements are positive along +X/+Y/+Z; moments and "
               "rotations positive by the right-hand rule.")
SIGN_REACTION = "Reaction = force or moment exerted BY the support ON the structure (global components)."
SIGN_AXIAL = "Axial force N: tension positive (N = force at end j . local x)."
SIGN_SAGGING = ("Beam bending moment M(x): sagging positive (bottom fibre, -Y side, in tension); "
                "x measured from node 1.")
SIGN_LOAD = "Load values are signed along the stated global axis: -10 000 in Y means 10 kN downward."
SIGN_ROT = ("Rotation RZ about global +Z (right-hand rule): for a member along +X, RZ = dv/dx "
            "(positive when the member turns towards +Y).")
COMMON_ASSUMPTIONS = (
    "Linear elastic material; small displacements (first-order theory).",
    "Euler-Bernoulli bending: plane sections remain plane; no shear deformation.",
    "Doubly symmetric sections: shear centre at the centroid, no bending-torsion coupling.",
    "No self-weight: material density is UNKNOWN and is not needed.",
)
_TORSION_INACTIVE = "torsion (RX) is restrained at every node, so no twist can occur"
_WEAK_INACTIVE = ("out-of-plane bending is suppressed: UZ and RY are restrained at every node "
                  "and no out-of-plane load acts")


# ---------------------------------------------------------------- B01
def _b01() -> Benchmark:
    n, w, L, E, I = "01", 10_000.0, 6.0, 200e9, 8.0e-6
    P = _spec(n)
    ph = _placeholder(n, "Out-of-plane DOFs are restrained at both nodes, so I_weak, J and G "
                         "cannot deform under the in-plane load.")
    mat = am.Material("B01_STEEL", _sv(E, "Pa", P), _sv(77e9, "Pa", ph), am.UNKNOWN_VALUE,
                      "illustrative steel")
    sec = am.Section("B01_SEC", _sv(0.010, "m2", P), _sv(I, "m4", P), _sv(5.0e-6, "m4", ph),
                     _sv(1.0e-5, "m4", ph), "illustrative section")
    model = am.AnalysisModel(
        "B01 simply supported beam",
        materials=(mat,), sections=(sec,),
        members=(am.MemberDefinition(1, "B01_STEEL", "B01_SEC", _sv(0.0, "rad", _orient(n)),
                                     CONN, CONN, P),),
        supports=(am.SupportDefinition(1, (R, R, R, R, R, F), P,
                                       "pin; " + _support_note("UX, UY (specification)", "UZ, RX, RY")),
                  am.SupportDefinition(2, (F, R, R, R, R, F), P,
                                       "roller; " + _support_note("UY (specification)", "UZ, RX, RY"))),
        load_cases=(am.LoadCase("LC1", "uniform 10 kN/m downward", "illustrative", P),),
        loads=(am.Load("B01_W", "LC1", am.UNIFORM, "Y", _sv(-w, "N/m", P), target=1),))
    EI = E * I
    d_mid = 5 * w * L ** 4 / (384 * EI)
    sign = (SIGN_REACTION, SIGN_GLOBAL)
    exp = (
        _r("B01_R1_FY", "support reaction", "node 1", "FY", w * L / 2, "force", "R1 = wL/2",
           ("Sum of moments about node 1: R2*L - w*L*(L/2) = 0, so R2 = wL/2.",
            "Sum of vertical forces: R1 + R2 - wL = 0, so R1 = wL/2.",
            "R1 = 10 000 * 6 / 2 = 30 000 N (upward)."), " ".join(sign)),
        _r("B01_R2_FY", "support reaction", "node 2", "FY", w * L / 2, "force", "R2 = wL/2",
           ("Sum of moments about node 1: R2*L - w*L*(L/2) = 0.",
            "R2 = 10 000 * 6 / 2 = 30 000 N (upward)."), " ".join(sign)),
        _r("B01_R1_FX", "support reaction", "node 1", "FX", 0.0, "force", "R1x = 0",
           ("Sum of horizontal forces: R1x = 0 (no horizontal load; node 2 is free in X).",),
           " ".join(sign)),
        _r("B01_MMAX", "bending moment", "member 1 at x = 3.0 m (midspan)", "M", w * L ** 2 / 8,
           "moment", "Mmax = wL^2/8",
           ("M(x) = R1*x - w*x^2/2.",
            "dM/dx = R1 - w*x = 0 at x = L/2 = 3.0 m.",
            "Mmax = (wL/2)(L/2) - w(L/2)^2/2 = wL^2/8 = 10 000 * 36 / 8 = 45 000 N*m (sagging)."),
           SIGN_SAGGING),
        _r("B01_UY_MID", "displacement", "member 1 at x = 3.0 m (midspan)", "UY", -d_mid,
           "displacement", "delta_max = 5wL^4/(384EI)",
           ("EI v'' = M(x) = (w/2)(L x - x^2), with v(0) = v(L) = 0.",
            "Integrating twice: v(x) = -w x (L^3 - 2 L x^2 + x^3) / (24 EI) (downward negative).",
            "Maximum at x = L/2 by symmetry: |v| = 5 w L^4 / (384 E I).",
            "= 5 * 10 000 * 6^4 / (384 * 200e9 * 8.0e-6) = 6.48e7 / 6.144e8 = 0.10546875 m.",
            "UY(3.0 m) = -0.10546875 m (105.47 mm downward)."),
           "Displacement positive along +Y; negative = downward.", (),
           "The specification stated about 5.2734 mm. That corresponds to I = 1.6e-4 m4 (20 "
           "times the specified 8.0e-6 m4). The stated inputs were kept and the value derived "
           "from them is the reference (user decision, 2026-10-30)."),
    )
    bm = Benchmark(
        "BM01", "Simply supported beam",
        "A 6.0 m horizontal steel beam, pinned at node 1 and on a roller at node 2, under a "
        "uniform downward load of 10 kN/m.",
        "One prismatic Euler-Bernoulli frame member in the X-Y plane; pin = UX and UY restrained; "
        "roller = UY restrained; RZ free at both ends; " + PLANAR_NOTE + ".",
        ((1, (0.0, 0.0, 0.0)), (2, (6.0, 0.0, 0.0))), ((1, "A"), (2, "B")), ((1, 1, 2),),
        model,
        COMMON_ASSUMPTIONS + (
            "The specification's single I is the in-plane second moment of area. With beta = 0 "
            "the in-plane bending axis is local z, so it is stored as I_strong.",),
        (SIGN_GLOBAL, SIGN_REACTION, SIGN_SAGGING, SIGN_LOAD),
        ("Midspan moment and deflection lie inside the single member, not at a node. A later "
         "comparison must evaluate the member interior, including the uniform-load particular "
         "solution (end values alone give 0.8 of the deflection), or use BM06, which has a "
         "midspan node.",
         "Midspan deflection is L/57: large for a real beam, but this is a linear reference and "
         "geometric non-linearity is excluded.",
         "Linear theory: the reference does not include shear deformation."),
        P, exp,
        (_ph("material B01_STEEL", "G", 77e9, _TORSION_INACTIVE,
             _restrained((1, 2), ("RX",)) + _no_load(("MX",))),
         _ph("section B01_SEC", "I_weak", 5.0e-6, _WEAK_INACTIVE,
             _restrained((1, 2), ("UZ", "RY")) + _no_load(("FZ", "MY")) + _axis((1,))),
         _ph("section B01_SEC", "J", 1.0e-5, _TORSION_INACTIVE,
             _restrained((1, 2), ("RX",)) + _no_load(("MX",)))),
        ("Member 1, x = +X, beta = 0: ref = global Y (|x . Y| = 0 < 0.95); y = +Y; z = x cross y "
         "= +Z. The load in -Y bends about local z, so I_strong is the active I.",),
        frame=REV03_YUP,
        modelling_restraints=_planar(n, (1, 2)),
        physical_supports=(PhysicalSupport(1, "pin", ("UX", "UY"), P),
                           PhysicalSupport(2, "roller_y", ("UY",), P)),
        analysis_plane=PLANE_XY)
    return _finish(bm, ("load B01_W.value", "node 1", "node 2", "member 1", "member 1.releases",
                        "support 1", "support 2"),
                   ("material B01_STEEL.E", "section B01_SEC.I_strong", "member 1.beta"))


# ---------------------------------------------------------------- B02
def _b02() -> Benchmark:
    n, Pl, L, E, I = "02", 10_000.0, 3.0, 200e9, 8.0e-6
    P = _spec(n)
    ph = _placeholder(n, "Out-of-plane DOFs are restrained at both nodes, so I_weak, J and G "
                         "cannot deform under the in-plane load.")
    mat = am.Material("B02_STEEL", _sv(E, "Pa", P), _sv(77e9, "Pa", ph), am.UNKNOWN_VALUE,
                      "illustrative steel")
    sec = am.Section("B02_SEC", _sv(0.010, "m2", P), _sv(I, "m4", P), _sv(5.0e-6, "m4", ph),
                     _sv(1.0e-5, "m4", ph), "illustrative section")
    tip = _planar(n, (2,), why="the free tip has no physical support")
    model = am.AnalysisModel(
        "B02 cantilever beam",
        materials=(mat,), sections=(sec,),
        members=(am.MemberDefinition(1, "B02_STEEL", "B02_SEC", _sv(0.0, "rad", _orient(n)),
                                     CONN, CONN, P),),
        supports=(am.SupportDefinition(1, (R,) * 6, P, "fixed: all six DOFs (specification)"),
                  am.SupportDefinition(2, (F, F, R, R, R, F), tip[0].provenance,
                                       "free tip in-plane (UX, UY, RZ); " +
                                       _support_note("none", "UZ, RX, RY"))),
        load_cases=(am.LoadCase("LC1", "10 kN downward at the tip", "illustrative", P),),
        loads=(am.Load("B02_P", "LC1", am.NODAL, "FY", _sv(-Pl, "N", P), target=2),))
    d_tip = Pl * L ** 3 / (3 * E * I)
    sign = " ".join((SIGN_REACTION, SIGN_GLOBAL))
    exp = (
        _r("B02_R1_FY", "support reaction", "node 1", "FY", Pl, "force", "R1y = P",
           ("Sum of vertical forces: R1y - P = 0, so R1y = 10 000 N (upward).",), sign),
        _r("B02_R1_FX", "support reaction", "node 1", "FX", 0.0, "force", "R1x = 0",
           ("Sum of horizontal forces: R1x = 0 (no horizontal load).",), sign),
        _r("B02_R1_MZ", "support reaction", "node 1", "MZ", Pl * L, "moment", "M1 = P L",
           ("Sum of moments about node 1 (about +Z): M1 + (L)(-P) = 0, using (r x F)_z = x*Fy - y*Fx = 3 * (-10 000).",
            "M1 = +P L = 10 000 * 3 = 30 000 N*m (counter-clockwise, about +Z)."), sign),
        _r("B02_M_FIXED", "bending moment", "member 1 at x = 0 (fixed end)", "M", -Pl * L,
           "moment", "M(0) = -P L",
           ("M(x) = -P (L - x) for 0 <= x <= L (hogging along the whole span).",
            "M(0) = -10 000 * 3 = -30 000 N*m (magnitude 30 kN*m, hogging)."), SIGN_SAGGING),
        _r("B02_UY_TIP", "displacement", "node 2", "UY", -d_tip, "displacement",
           "delta_tip = P L^3 / (3 E I)",
           ("EI v'' = M(x) = -P (L - x), with v(0) = 0 and v'(0) = 0.",
            "v(x) = -P x^2 (3L - x) / (6 EI); at x = L: v = -P L^3 / (3 EI).",
            "= 10 000 * 27 / (3 * 200e9 * 8.0e-6) = 270 000 / 4.8e6 = 0.05625 m.",
            "UY(node 2) = -0.05625 m (56.25 mm downward)."),
           "Displacement positive along +Y; negative = downward.", (),
           "The specification stated about 5.625 mm. That corresponds to I = 8.0e-5 m4 (10 "
           "times the specified 8.0e-6 m4). The stated inputs were kept and the value derived "
           "from them is the reference (user decision, 2026-10-30)."),
    )
    bm = Benchmark(
        "BM02", "Cantilever beam",
        "A 3.0 m horizontal steel cantilever, fixed at node 1, with a 10 kN downward point "
        "load at the free end (node 2).",
        "One prismatic Euler-Bernoulli frame member in the X-Y plane; node 1 fixed in all six "
        "DOFs; node 2 free in-plane; " + PLANAR_NOTE + ".",
        ((1, (0.0, 0.0, 0.0)), (2, (3.0, 0.0, 0.0))), ((1, "fixed end"), (2, "tip")), ((1, 1, 2),),
        model,
        COMMON_ASSUMPTIONS + (
            "The specification's single I is the in-plane second moment of area, stored as "
            "I_strong (beta = 0, in-plane bending about local z).",),
        (SIGN_GLOBAL, SIGN_REACTION, SIGN_SAGGING, SIGN_LOAD),
        ("The tip node's UZ, RX and RY are restrained by the planar idealisation. This removes "
         "the out-of-plane DOFs of a real cantilever. They are unloaded, so the in-plane "
         "reference is unaffected.",
         "Linear theory: the reference does not include shear deformation."),
        P, exp,
        (_ph("material B02_STEEL", "G", 77e9, _TORSION_INACTIVE,
             _restrained((1, 2), ("RX",)) + _no_load(("MX",))),
         _ph("section B02_SEC", "I_weak", 5.0e-6, _WEAK_INACTIVE,
             _restrained((1, 2), ("UZ", "RY")) + _no_load(("FZ", "MY")) + _axis((1,))),
         _ph("section B02_SEC", "J", 1.0e-5, _TORSION_INACTIVE,
             _restrained((1, 2), ("RX",)) + _no_load(("MX",)))),
        ("Member 1, x = +X, beta = 0: y = +Y, z = +Z. The load in -Y bends about local z "
         "(I_strong).",),
        frame=REV03_YUP,
        modelling_restraints=tip,
        physical_supports=(PhysicalSupport(1, "fixed", am.DOF_NAMES, P),),
        analysis_plane=PLANE_XY)
    return _finish(bm, ("load B02_P.value", "node 1", "node 2", "member 1", "member 1.releases",
                        "support 1"),
                   ("material B02_STEEL.E", "section B02_SEC.I_strong", "member 1.beta"))


# ---------------------------------------------------------------- B03
def _b03() -> Benchmark:
    n, Pl = "03", 10_000.0
    P = _spec(n)
    ph = _placeholder(n, "Every member end releases My and Mz, and torsion is released at end "
                         "i, so no bending or torsional property can transfer moment.")
    mat = am.Material("B03_STEEL", _sv(200e9, "Pa", P), _sv(77e9, "Pa", ph), am.UNKNOWN_VALUE,
                      "illustrative steel")
    sec = am.Section("B03_BAR", _sv(0.001, "m2", P), _sv(8.0e-6, "m4", ph), _sv(5.0e-6, "m4", ph),
                     _sv(1.0e-5, "m4", ph), "illustrative bar (axial only)")
    rel_i = (C, C, C, X, X, X)          # T, My, Mz released at end i
    rel_j = (C, C, C, C, X, X)          # My, Mz released at end j (schema AM407 forbids T at both)
    md = lambda mid: am.MemberDefinition(mid, "B03_STEEL", "B03_BAR", _sv(0.0, "rad", _orient(n)),
                                         rel_i, rel_j, P,
                                         "pin-jointed truss bar: My, Mz released at both ends "
                                         "(specified pin joints); T at end i is modelling-only")
    rot = "rotation restraints are modelling-only (see Benchmark.modelling_restraints)"
    restraints = _planar(n, (1, 2, 3), extra=("RZ",),
                         why="RX, RY, RZ: joint rotations have no stiffness because every member "
                             "end moment is released")
    model = am.AnalysisModel(
        "B03 triangular truss",
        materials=(mat,), sections=(sec,),
        members=(md(1), md(2), md(3)),
        supports=(am.SupportDefinition(1, (R, R, R, R, R, R), P,
                                       "pin; " + _support_note("UX, UY (specification)", "UZ, RX, RY, RZ")),
                  am.SupportDefinition(2, (F, R, R, R, R, R), P,
                                       "roller, UY only in-plane; " + _support_note("UY (specification)", "UZ, RX, RY, RZ")),
                  am.SupportDefinition(3, (F, F, R, R, R, R), restraints[2].provenance,
                                       "loaded joint, no physical support; " + _support_note("none", "UZ, RX, RY, RZ") + "; " + rot)),
        load_cases=(am.LoadCase("LC1", "10 kN downward at node 3", "illustrative", P),),
        loads=(am.Load("B03_P", "LC1", am.NODAL, "FY", _sv(-Pl, "N", P), target=3),))
    L13 = math.sqrt(13.0)
    N_incl = -Pl * L13 / 6.0             # -5*sqrt(13)/3 kN
    N_bot = Pl / 3.0
    sign = " ".join((SIGN_REACTION, SIGN_GLOBAL))
    joints = ("Members: 1 = nodes 1-2 (length 4 m), 2 = nodes 1-3 and 3 = nodes 2-3 "
              "(length sqrt(2^2 + 3^2) = sqrt(13) = 3.6056 m).",
              "Joint 3: member 2 acts towards node 1 along (-2, -3)/sqrt(13); member 3 towards "
              "node 2 along (2, -3)/sqrt(13) (tension positive).",
              "Joint 3, sum Fx: -2 N2/sqrt(13) + 2 N3/sqrt(13) = 0, so N2 = N3.",
              "Joint 3, sum Fy: -3 N2/sqrt(13) - 3 N3/sqrt(13) - 10 000 = 0, so N2 = N3 = "
              "-10 000 sqrt(13)/6 = -5 sqrt(13)/3 kN = -6 009.25 N (compression).")
    exp = (
        _r("B03_R1_FY", "support reaction", "node 1", "FY", Pl / 2, "force", "R1y = P/2",
           ("Sum of moments about node 1: R2y * 4 - 10 000 * 2 = 0, so R2y = 5 000 N.",
            "Sum Fy: R1y + R2y - 10 000 = 0, so R1y = 5 000 N (upward); also follows from symmetry."),
           sign),
        _r("B03_R2_FY", "support reaction", "node 2", "FY", Pl / 2, "force", "R2y = P * 2/4",
           ("Sum of moments about node 1: R2y * 4 - 10 000 * 2 = 0, so R2y = 5 000 N (upward).",),
           sign),
        _r("B03_R1_FX", "support reaction", "node 1", "FX", 0.0, "force", "R1x = 0",
           ("Sum Fx: R1x = 0 (no horizontal load; node 2 is free in X).",), sign),
        _r("B03_N2", "axial force", "member 2 (nodes 1-3)", "N", N_incl, "force",
           "N = -(P/2) / sin(theta), sin(theta) = 3/sqrt(13)", joints, SIGN_AXIAL, (),
           "The specification stated 4.167 kN compression. That is impossible here: each "
           "inclined bar carries a vertical component of 5 kN, so |N| >= 5 kN. The value "
           "derived by the method of joints is the reference (user decision, 2026-10-30)."),
        _r("B03_N3", "axial force", "member 3 (nodes 2-3)", "N", N_incl, "force",
           "N = -(P/2) / sin(theta), sin(theta) = 3/sqrt(13)", joints, SIGN_AXIAL, (),
           "The specification stated 4.167 kN compression; see B03_N2."),
        _r("B03_N1", "axial force", "member 1 (nodes 1-2)", "N", N_bot, "force",
           "N1 = -N3 cos(theta) = (P/2) cot(theta), cot(theta) = 2/3",
           joints[:3] + ("Joint 2: member 1 acts towards node 1 along (-1, 0); member 3 towards "
                         "node 3 along (-2, 3)/sqrt(13).",
                         "Joint 2, sum Fx: -N1 - 2 N3/sqrt(13) = 0, so N1 = -2 N3/sqrt(13) = "
                         "(2/sqrt(13)) (5 sqrt(13)/3) kN = 10/3 kN = 3 333.33 N (tension).",
                         "Joint 2, sum Fy: 3 N3/sqrt(13) + R2y = 0, so R2y = 5 000 N (check)."),
           SIGN_AXIAL),
    )
    tors = _ideal(n, "torsion release encoding of a pin joint")
    bars = (1, 2, 3)
    bend = _released(bars, ("i:My", "j:My", "i:Mz", "j:Mz")) + tuple(
        InactivityCondition("no_member_load", m, "") for m in bars)
    bm = Benchmark(
        "BM03", "Statically determinate triangular truss",
        "Three pin-jointed steel bars forming a triangle (span 4 m, height 3 m), pinned at node "
        "1 and on a vertical roller at node 2, with a 10 kN downward load at the apex (node 3).",
        "Axial-only truss represented with frame members: My and Mz released at both ends and "
        "torsion released at end i, so each bar carries axial force only. Joint rotations have "
        "no stiffness and are restrained. UZ is restrained at every node (planar idealisation).",
        ((1, (0.0, 0.0, 0.0)), (2, (4.0, 0.0, 0.0)), (3, (2.0, 3.0, 0.0))),
        ((1, "left support"), (2, "right support"), (3, "apex")),
        ((1, 1, 2), (2, 1, 3), (3, 2, 3)),
        model,
        COMMON_ASSUMPTIONS[:1] + (
            "Ideal pin joints: no moment is transferred between bars or into the supports.",
            "Loads only at joints, so each bar is a two-force member.",
            "The roller at node 2 restrains only UY in-plane, as specified; UZ is also "
            "restrained there, as at every node, by the planar idealisation.",
            "No self-weight: material density is UNKNOWN and is not needed."),
        (SIGN_GLOBAL, SIGN_REACTION, SIGN_AXIAL, SIGN_LOAD),
        ("The schema has no truss element type. Axial-only behaviour is represented with end "
         "releases, and the zero-stiffness joint rotations with restraints. A later solver must "
         "accept a released member with restrained joint rotations.",
         "The bending and torsion properties of B03_BAR are PLACEHOLDERS. The releases make them "
         "inactive only if a solver honours the releases exactly; finite release springs would "
         "make them active.",
         "Torsion is released at end i only. The schema (AM407) rejects a torsion release at "
         "both ends, and one release already makes the member torque zero."),
        P, exp,
        (_ph("material B03_STEEL", "G", 77e9, "torsion is released at end i of every bar, so "
             "no bar has torsional stiffness", _released(bars, ("i:T",))),
         _ph("section B03_BAR", "I_strong", 8.0e-6, "Mz is released at both ends of every bar "
             "and no bar carries a member load, so no in-plane bending moment exists", bend),
         _ph("section B03_BAR", "I_weak", 5.0e-6, "My is released at both ends of every bar "
             "and no bar carries a member load, so no out-of-plane bending moment exists", bend),
         _ph("section B03_BAR", "J", 1.0e-5, "torsion is released at end i of every bar, so "
             "no bar has torsional stiffness", _released(bars, ("i:T",)))),
        ("All bars lie in the X-Y plane with |x . Y| < 0.95, beta = 0, so local z = +Z. The "
         "orientation does not affect axial-only bars.",),
        frame=REV03_YUP,
        modelling_restraints=restraints,
        modelling_releases=tuple(ModellingRelease(m, "i", "T", "one torsion release makes the "
                                                  "member torque zero; the schema forbids both", tors)
                                 for m in bars),
        physical_supports=(PhysicalSupport(1, "pin", ("UX", "UY"), P),
                           PhysicalSupport(2, "roller_y", ("UY",), P)),
        analysis_plane=PLANE_XY,
        element_kinds=tuple((m, TRUSS) for m in bars))
    return _finish(bm, ("load B03_P.value", "node 1", "node 2", "node 3", "member 1", "member 2",
                        "member 3", "member 1.releases", "member 2.releases", "member 3.releases",
                        "support 1", "support 2"))


# ---------------------------------------------------------------- B04
def _b04() -> Benchmark:
    n, Pl = "04", 10_000.0
    P = _spec(n)
    ill = _illustrative(n, "The specification asks for 'consistent illustrative cross-sectional "
                           "properties'; these use B01's values. The reference results are "
                           "statically determinate and do not depend on them.")
    ph = _placeholder(n, "Out-of-plane DOFs are restrained at every node, so I_weak, J and G "
                         "cannot deform under the in-plane load.")
    mat = am.Material("B04_STEEL", _sv(200e9, "Pa", P), _sv(77e9, "Pa", ph), am.UNKNOWN_VALUE,
                      "illustrative steel")
    sec = am.Section("B04_SEC", _sv(0.010, "m2", ill), _sv(8.0e-6, "m4", ill), _sv(5.0e-6, "m4", ph),
                     _sv(1.0e-5, "m4", ph), "illustrative section")
    hinge_j = (C, C, C, C, C, X)        # Mz released at end j of member 2 (the specified hinge)
    split = "half of the specified member B-C, split at the specified hinge H"
    restraints = _planar(n, (1, 2, 3, 4, 5))
    model = am.AnalysisModel(
        "B04 three-hinged portal",
        materials=(mat,), sections=(sec,),
        members=(am.MemberDefinition(1, "B04_STEEL", "B04_SEC", _sv(0.0, "rad", _orient(n)), CONN, CONN, P, "leg A-B"),
                 am.MemberDefinition(2, "B04_STEEL", "B04_SEC", _sv(0.0, "rad", _orient(n)), CONN, hinge_j, P,
                                     "beam B-H (" + split + "); specified internal hinge: Mz released at end j = H"),
                 am.MemberDefinition(3, "B04_STEEL", "B04_SEC", _sv(0.0, "rad", _orient(n)), CONN, CONN, P,
                                     "beam H-C (" + split + ")"),
                 am.MemberDefinition(4, "B04_STEEL", "B04_SEC", _sv(math.pi / 2, "rad", _orient(n)), CONN, CONN, P,
                                     "leg C-D")),
        supports=(am.SupportDefinition(1, (R, R, R, R, R, F), P,
                                       "hinged base A; " + _support_note("UX, UY (specification)", "UZ, RX, RY")),
                  am.SupportDefinition(2, (F, F, R, R, R, F), restraints[1].provenance,
                                       "joint B, no physical support; " + _support_note("none", "UZ, RX, RY")),
                  am.SupportDefinition(3, (F, F, R, R, R, F), restraints[2].provenance,
                                       "hinge node H, no physical support; " + _support_note("none", "UZ, RX, RY")),
                  am.SupportDefinition(4, (F, F, R, R, R, F), restraints[3].provenance,
                                       "joint C, no physical support; " + _support_note("none", "UZ, RX, RY")),
                  am.SupportDefinition(5, (R, R, R, R, R, F), P,
                                       "hinged base D; " + _support_note("UX, UY (specification)", "UZ, RX, RY"))),
        load_cases=(am.LoadCase("LC1", "10 kN horizontal (+X) at B", "illustrative", P),),
        loads=(am.Load("B04_P", "LC1", am.NODAL, "FX", _sv(Pl, "N", P), target=2),))

    sign = " ".join((SIGN_REACTION, SIGN_GLOBAL))
    fbd = ("Nodes: A = 1 (0,0), B = 2 (4,3), H = 3 (6,3) (hinge at the midpoint of B-C), "
           "C = 4 (8,3), D = 5 (8,0). Unknowns: Ax, Ay at A and Dx, Dy at D.",
           "Whole frame, sum Fx: Ax + Dx + 10 000 = 0.",
           "Whole frame, sum Fy: Ay + Dy = 0.",
           "Whole frame, moments about A (about +Z, (r x F)_z = x*Fy - y*Fx): "
           "8 Dy - 3 * 10 000 = 0, so Dy = 3 750 N.",
           "Right part H-C-D, moments about the hinge H (M_H = 0): with r_D - r_H = (2, -3), "
           "2 Dy + 3 Dx = 0, so Dx = -2 Dy/3 = -2 500 N.",
           "Back-substitution: Ax = -10 000 - Dx = -7 500 N; Ay = -Dy = -3 750 N.",
           "Check, left part A-B-H, moments about H: r_A - r_H = (-6, -3): "
           "-6 Ay + 3 Ax = 22 500 - 22 500 = 0; the load at B acts along the line y = 3 "
           "through H, so its moment is 0. The hinge condition is satisfied.")
    hinge = ("Right part H-C-D in equilibrium: force on it at H = -(Dx, Dy) = (+2 500, -3 750) N.",
             "By action-reaction, the force on the left part at H = (-2 500, +3 750) N.")
    mem = ("Member end forces (global; force on the member at that end): "
           "m1 A-B: A (-7 500, -3 750), B (+7 500, +3 750); "
           "m2 B-H: B (+2 500, -3 750), H (-2 500, +3 750); "
           "m3 H-C: H (+2 500, -3 750), C (-2 500, +3 750); "
           "m4 C-D: C (+2 500, -3 750), D (-2 500, +3 750).",
           "Joint B: -(m1 at B) - (m2 at B) + load = (-7 500 - 2 500 + 10 000, -3 750 + 3 750) = 0.",
           "Axial N = (force at end j) . local x: m1 x = (0.8, 0.6): 7 500*0.8 + 3 750*0.6 = "
           "+8 250 N; m2, m3 x = (1, 0): -2 500 N; m4 x = (0, -1): -3 750 N.",
           "End moments (about +Z, on the member): pinned ends and the hinge are 0; member "
           "moment balance about B for m1: (r_A - r_B) x F_A = (-4)(-3 750) - (-3)(-7 500) = "
           "-7 500, so M_B = +7 500 N*m. m2 about B: (2)(3 750) = 7 500, so M_B = -7 500 N*m. "
           "m3 about C: (-2)(-3 750) = 7 500, so M_C = -7 500 N*m. m4 about C: "
           "(0)(3 750) - (-3)(-2 500) = -7 500, so M_C = +7 500 N*m.",
           "Joints B and C: the member end moments cancel (7 500 - 7 500 = 0).")
    end_sign = ("Member end moment: moment about global +Z exerted ON the member end BY the "
                "joint (counter-clockwise positive). Bending-moment magnitude = |end moment|.")
    exp = (
        _r("B04_RA_FX", "support reaction", "node 1 (A)", "FX", -7500.0, "force",
           "Ax = -P - Dx", fbd, sign),
        _r("B04_RA_FY", "support reaction", "node 1 (A)", "FY", -3750.0, "force",
           "Ay = -Dy", fbd, sign),
        _r("B04_RD_FX", "support reaction", "node 5 (D)", "FX", -2500.0, "force",
           "Dx = -2 Dy / 3 (hinge condition)", fbd, sign),
        _r("B04_RD_FY", "support reaction", "node 5 (D)", "FY", 3750.0, "force",
           "Dy = P * 3 / 8", fbd, sign),
        _r("B04_H_FX", "internal hinge force", "node 3 (H), on the right part", "FX", 2500.0,
           "force", "H = -(Dx, Dy)", fbd + hinge,
           "Force exerted on the right part (H-C-D) by the left part at H; global components."),
        _r("B04_H_FY", "internal hinge force", "node 3 (H), on the right part", "FY", -3750.0,
           "force", "H = -(Dx, Dy)", fbd + hinge,
           "Force exerted on the right part (H-C-D) by the left part at H; global components."),
        _r("B04_H_M", "bending moment", "node 3 (H)", "Mz_global", 0.0, "moment",
           "M_H = 0 (internal hinge)", ("Member 2 releases Mz at end j: no moment passes through H.",),
           end_sign),
        _r("B04_N1", "axial force", "member 1 (A-B)", "N", 8250.0, "force", "N1 = F_B . x1",
           fbd + mem[:3], SIGN_AXIAL),
        _r("B04_N2", "axial force", "member 2 (B-H)", "N", -2500.0, "force", "N2 = F_H . x2",
           fbd + hinge + mem[:3], SIGN_AXIAL),
        _r("B04_N3", "axial force", "member 3 (H-C)", "N", -2500.0, "force", "N3 = F_C . x3",
           fbd + hinge + mem[:3], SIGN_AXIAL),
        _r("B04_N4", "axial force", "member 4 (C-D)", "N", -3750.0, "force", "N4 = F_D . x4",
           fbd + mem[:3], SIGN_AXIAL),
        _r("B04_M1_B", "member end moment", "member 1 end j (B)", "Mz_global", 7500.0, "moment",
           "M_B = -(r_A - r_B) x F_A", fbd + mem, end_sign),
        _r("B04_M2_B", "member end moment", "member 2 end i (B)", "Mz_global", -7500.0, "moment",
           "M_B = -(r_H - r_B) x F_H", fbd + hinge + mem, end_sign),
        _r("B04_M3_C", "member end moment", "member 3 end j (C)", "Mz_global", -7500.0, "moment",
           "M_C = -(r_H - r_C) x F_H", fbd + hinge + mem, end_sign),
        _r("B04_M4_C", "member end moment", "member 4 end i (C)", "Mz_global", 7500.0, "moment",
           "M_C = -(r_D - r_C) x F_D", fbd + mem, end_sign),
    )
    allnodes = (1, 2, 3, 4, 5)
    tors4 = ("torsion of the in-plane members is suppressed: RX and RY are restrained at every "
             "node and no out-of-plane moment acts")
    bm = Benchmark(
        "BM04", "Three-hinged portal frame",
        "A single-bay portal with hinged bases at A (0,0) and D (8,0), joints B (4,3) and C (8,3), "
        "and an internal hinge at H (6,3), the midpoint of beam B-C. A 10 kN horizontal load acts "
        "to the right at B. The coordinates are as specified: the left leg A-B slopes (5 m) and "
        "the right leg C-D is vertical (3 m), so the frame is NOT symmetric.",
        "Three-hinged portal: two base hinges plus the internal hinge make it statically "
        "determinate, unlike an ordinary rigid-jointed portal (statically indeterminate). B-C is "
        "split at H into members 2 (B-H) and 3 (H-C), and member 2 releases Mz at H. Joints B and "
        "C are rigid. " + PLANAR_NOTE + ".",
        ((1, (0.0, 0.0, 0.0)), (2, (4.0, 3.0, 0.0)), (3, (6.0, 3.0, 0.0)), (4, (8.0, 3.0, 0.0)),
         (5, (8.0, 0.0, 0.0))),
        ((1, "A"), (2, "B"), (3, "H (internal hinge)"), (4, "C"), (5, "D")),
        ((1, 1, 2), (2, 2, 3), (3, 3, 4), (4, 4, 5)),
        model,
        COMMON_ASSUMPTIONS + (
            "The specification calls the frame symmetric, but its coordinates are not. The "
            "coordinates were kept as given (user decision, 2026-10-30).",
            "The hinge is modelled by one Mz release (member 2, end j). Releasing both sides of "
            "H would leave its rotation without stiffness.",
            "A and I_strong are illustrative choices; the statically determinate references do "
            "not depend on any section or material property."),
        (SIGN_GLOBAL, SIGN_REACTION, SIGN_AXIAL, end_sign, SIGN_LOAD),
        ("No displacement reference is given. Displacements would depend on the illustrative "
         "A and I_strong, and they were not requested.",
         "Shear-force magnitudes follow from the end forces (m1 1 500 N, m2 and m3 3 750 N, "
         "m4 2 500 N) but are documentation only, with no tolerance record: their sign depends "
         "on the local y direction."),
        P, exp,
        (_ph("material B04_STEEL", "G", 77e9, tors4,
             _restrained(allnodes, ("RX", "RY")) + _no_load(("MX", "MY"))),
         _ph("section B04_SEC", "I_weak", 5.0e-6, "out-of-plane bending is suppressed: UZ, RX "
             "and RY are restrained at every node and no out-of-plane load acts",
             _restrained(allnodes, ("UZ", "RX", "RY")) + _no_load(("FZ", "MX", "MY")) +
             _axis((1, 2, 3, 4))),
         _ph("section B04_SEC", "J", 1.0e-5, tors4,
             _restrained(allnodes, ("RX", "RY")) + _no_load(("MX", "MY")))),
        ("Member 1, x = (0.8, 0.6, 0), beta = 0: ref Y (|x . Y| = 0.6 < 0.95); y = (-0.6, 0.8, 0); "
         "z = +Z. In-plane bending is about local z (I_strong).",
         "Members 2 and 3, x = +X, beta = 0: y = +Y, z = +Z (I_strong in-plane).",
         "Member 4, x = -Y (C to D): |x . Y| = 1 >= 0.95, so ref = Z; at beta = 0, y = +Z and "
         "z = x cross y = -X, which would put in-plane bending on I_weak. Beta = pi/2 rotates y to "
         "-X and z to -Z, so in-plane bending is about local z (I_strong), as for the other members."),
        frame=REV03_YUP,
        modelling_restraints=restraints,
        representation=(RepresentationNote(
            "members 2, 3; node 3", "The specified member B-C is split at the specified hinge H "
            "(6, 3) into members 2 (B-H) and 3 (H-C), because the schema has no mid-member hinge. "
            "The hinge itself (Mz released at end j of member 2) is specified, not modelling-only.",
            _ideal(n, "member split at the internal hinge")),),
        physical_supports=(PhysicalSupport(1, "pin", ("UX", "UY"), P),
                           PhysicalSupport(5, "pin", ("UX", "UY"), P)),
        analysis_plane=PLANE_XY)
    return _finish(bm, ("load B04_P.value",) + tuple(f"node {k}" for k in allnodes) +
                   tuple(f"member {m}" for m in (1, 2, 3, 4)) +
                   tuple(f"member {m}.releases" for m in (1, 2, 3, 4)) + ("support 1", "support 5"))


# ---------------------------------------------------------------- B05
def _b05() -> Benchmark:
    n, Pl, L, E, G = "05", 10_000.0, 3.0, 200e9, 77e9
    A, Is, Iw, J = 0.010, 8.0e-6, 5.0e-6, 1.0e-5
    P = _spec(n)
    beta_p = am.Provenance(f"{USER_DECISION_SOURCE} (2026-10-30): REV03 axes, beta = 0",
                           "Phase 4.3 question on BM05 axes; confirmed in the Phase 4.3A resolution",
                           "The Y-up result (90 mm) is the reference")
    mat = am.Material("B05_STEEL", _sv(E, "Pa", P), _sv(G, "Pa", P), am.UNKNOWN_VALUE,
                      "illustrative steel")
    sec = am.Section("B05_SEC", _sv(A, "m2", P), _sv(Is, "m4", P), _sv(Iw, "m4", P), _sv(J, "m4", P),
                     "illustrative section")
    model = am.AnalysisModel(
        "B05 3D cantilever member",
        materials=(mat,), sections=(sec,),
        members=(am.MemberDefinition(1, "B05_STEEL", "B05_SEC", _sv(0.0, "rad", beta_p),
                                     CONN, CONN, P),),
        supports=(am.SupportDefinition(1, (R,) * 6, P, "fixed: all six DOFs (specification)"),),
        load_cases=(am.LoadCase("LC1", "10 kN in global +X at node 2", "illustrative", P),),
        loads=(am.Load("B05_P", "LC1", am.NODAL, "FX", _sv(Pl, "N", P), target=2),))
    d_tip = Pl * L ** 3 / (3 * E * Iw)
    axes = ("Member 1, x = unit(node 2 - node 1) = (0, 0, 1). |x . Y| = 0 < 0.95, so ref = global Y.",
            "y = unit(Y - (Y . x) x) = (0, 1, 0); beta = 0, so no rotation.",
            "z = x cross y = (0,0,1) x (0,1,0) = (-1, 0, 0).",
            "The load (+X) = -1 times local z: it is transverse along local z, with no local-x "
            "(axial) or local-y component.",
            "A transverse load along local z bends the member in the local x-z plane, about "
            "local y, so the active second moment of area is Iy = I_weak = 5.0e-6 m4.")
    sign = " ".join((SIGN_REACTION, "Global axes right-handed; Z is the member axis here."))
    _rb = lambda *a, **k: _r(*a, reference=REF_43_B05, **k)
    exp = (
        _rb("B05_R1_FX", "support reaction", "node 1", "FX", -Pl, "force", "R1x = -P",
            ("Sum Fx: R1x + 10 000 = 0, so R1x = -10 000 N.",), sign),
        _rb("B05_R1_FY", "support reaction", "node 1", "FY", 0.0, "force", "R1y = 0",
            ("Sum Fy: no load in Y, so R1y = 0.",), sign),
        _rb("B05_R1_FZ", "support reaction", "node 1", "FZ", 0.0, "force", "R1z = 0",
            ("Sum Fz: no load in Z, so R1z = 0.",), sign),
        _rb("B05_R1_MX", "support reaction", "node 1", "MX", 0.0, "moment", "M1x = 0",
            ("Moment of the load about node 1: r x F = (0, 0, 3) x (10 000, 0, 0) = (0, 30 000, 0).",
             "Sum Mx: M1x + 0 = 0."), sign),
        _rb("B05_R1_MY", "support reaction", "node 1", "MY", -Pl * L, "moment", "M1y = -P L",
            ("Moment of the load about node 1: r x F = (0*0 - 3*0, 3*10 000 - 0*0, 0*0 - 0*10 000) "
             "= (0, 30 000, 0) N*m.",
             "Sum My: M1y + 30 000 = 0, so M1y = -30 000 N*m (30 kN*m about global Y)."), sign),
        _rb("B05_R1_MZ", "support reaction", "node 1", "MZ", 0.0, "moment", "M1z = 0",
            ("Sum Mz: the load's moment about Z is 0, so M1z = 0.",), sign),
        _rb("B05_N", "axial force", "member 1", "N", 0.0, "force", "N = F . x = 0",
            axes[:4] + ("N = (10 000, 0, 0) . (0, 0, 1) = 0.",), SIGN_AXIAL),
        _rb("B05_T", "torsional moment", "member 1", "T", 0.0, "moment", "T = (r x F) . x = 0",
            ("The load acts at node 2, on the member axis, so it has no lever arm about the axis.",
             "T = (0, 30 000, 0) . (0, 0, 1) = 0."),
            "Torsion T: moment about local x (right-hand rule)."),
        _rb("B05_M_BASE", "bending moment", "member 1 at node 1 (base)", "M_local_y", Pl * L,
            "moment", "|M| = P L",
            axes + ("At the base: |M| = P L = 10 000 * 3 = 30 000 N*m about local y (= global Y).",),
            "Magnitude of the bending moment about local y (= global +Y); its direction is that "
            "of the support reaction B05_R1_MY."),
        _rb("B05_UX_TIP", "displacement", "node 2", "UX", d_tip, "displacement",
            "delta_tip = P L^3 / (3 E I_weak)",
            axes + ("delta = P L^3 / (3 E Iy) = 10 000 * 27 / (3 * 200e9 * 5.0e-6) = 270 000 / 3.0e6 "
                    "= 0.09 m.",
                    "The tip moves along the load: UX(node 2) = +0.090 m (90.0 mm)."),
            "Displacement positive along +X."),
        _rb("B05_UY_TIP", "displacement", "node 2", "UY", 0.0, "displacement", "UY = 0",
            ("No load in Y and no coupling (doubly symmetric section), so UY = 0.",),
            "Displacement positive along +Y."),
        _rb("B05_UZ_TIP", "displacement", "node 2", "UZ", 0.0, "displacement", "UZ = 0",
            ("Axial force N = 0, so the axial shortening is 0 (first-order theory).",),
            "Displacement positive along +Z."),
    )
    alt = AlternativeResult(
        "B05_UX_TIP_ZUP", PROF_ZUP, "UX", Pl * L ** 3 / (3 * E * Is), "m",
        ("Interpretation: global Z vertical (PROF_ZUP), so the member along +Z is vertical, as the "
         "specification's wording ('one vertical member') suggests.",
         "Z-up local axes for a +Z member (rev03_verification independent_refs.expected_axes('+Z'), "
         "read as text): x = (0, 0, 1), y = (0, -1, 0), z = (1, 0, 0).",
         "The load (+X) lies along local +z, so it bends the member about local y.",
         "Z-up section mapping (adapter conventions text): Iy = I_strong = 8.0e-6 m4.",
         "delta = P L^3 / (3 E I_strong) = 270 000 / 4.8e6 = 0.05625 m (56.25 mm) in +X.",
         "NOT the reference: the benchmark is defined in REV03_YUP (user decision, 2026-10-30)."))
    bm = Benchmark(
        "BM05", "Small three-dimensional cantilever member",
        "A 3.0 m steel member along global Z, fixed in all six DOFs at node 1 and free at node 2, "
        "with a 10 kN load in global +X at node 2.",
        "One prismatic Euler-Bernoulli 3D frame member, fully fixed at node 1; node 2 has six "
        "free DOFs. Orientation beta = 0 (REV03 convention), verified in Benchmark.orientation.",
        ((1, (0.0, 0.0, 0.0)), (2, (0.0, 0.0, 3.0))), ((1, "fixed base"), (2, "free tip")),
        ((1, 1, 2),),
        model,
        COMMON_ASSUMPTIONS + (
            "Local axes: REV03 convention with beta = 0 (user decision, 2026-10-30); bending about "
            "local y uses I_weak.",
            "Global frame REV03_YUP (Y vertical; user decision, 2026-10-30): the member along Z is "
            "horizontal in this frame. The Z-up reading is recorded only as an alternative."),
        ("Global axes right-handed; forces and displacements positive along +X/+Y/+Z; moments "
         "positive by the right-hand rule.", SIGN_REACTION, SIGN_AXIAL,
         "Torsion T: moment about local x (right-hand rule)."),
        ("The schema stores beta but does not define the local axes or which local axis carries "
         "I_strong or I_weak. This benchmark relies on the REV03_YUP convention in the module "
         "docstring; a solver run in the Z-up frame with beta = 0 would select I_strong and "
         "predict 56.25 mm (see Benchmark.alternatives).",
         "In REV03's Y-up convention this member along Z is horizontal; gravity plays no part "
         "(no self-weight)."),
        P, exp, (),
        axes,
        frame=REV03_YUP,
        alternatives=(alt,),
        physical_supports=(PhysicalSupport(1, "fixed", am.DOF_NAMES, P),))
    base = ("load B05_P.value", "node 1", "node 2", "member 1", "member 1.releases", "support 1")
    return _finish(bm, base, ("material B05_STEEL.E", "section B05_SEC.I_weak", "member 1.beta"),
                   {"B05_UY_TIP": base + ("material B05_STEEL.E", "section B05_SEC.I_strong",
                                          "member 1.beta"),
                    "B05_UZ_TIP": base + ("material B05_STEEL.E", "section B05_SEC.A")})


# ---------------------------------------------------------------- matching-input cases
def _ext(file: str, what: str) -> am.Provenance:
    return am.Provenance(f"{EXISTING_REF_SOURCE} inputs (read as text, not imported)", file, what)


def _mapped(n: str, what: str) -> am.Provenance:
    return am.Provenance(f"{IDEALISATION_TAG} - mapped from the Z-up source case (Phase 4.3B)",
                         f"Benchmark {n}", what)


def _consts(key_e, key_g, key_a, keys_i, key_j, loads, load_name, load_value, load_unit,
            load_kind, span_key):
    out = [CrossConstant("E", 2.0e8, "kN/m2", "stress", key_e),
           CrossConstant("G", 7.7e7, "kN/m2", "stress", key_g),
           CrossConstant("A", 1.0e-2, "m2", "area", key_a)]
    out += [CrossConstant("I", 1.0e-4, "m4", "inertia", k) for k in keys_i]
    out += [CrossConstant("J", 1.0e-4, "m4", "inertia", key_j),
            CrossConstant("L", 6.0, "m", "length", span_key)]
    out += [CrossConstant(load_name, load_value, load_unit, load_kind, k, magnitude=True)
            for k in loads]
    return tuple(out)


def _b06() -> Benchmark:
    """BM01's case with the inputs of rev03_verification's simply supported UDL check."""
    n = "06"
    w, L, E, G, A, I, J = 10_000.0, 6.0, 2.0e11, 7.7e10, 1.0e-2, 1.0e-4, 1.0e-4
    P = _ext(_T06, "E, G, A, I, J = 2.0e8 kN/m2, 7.7e7 kN/m2, 1.0e-2 m2, 1.0e-4 m4, 1.0e-4 m4; "
                   "L = 6.0 m, W = 10.0 kN/m; class VerifySimplySupportedUDL (2 elements); "
                   "source frame Z-up (load -Z), mapped to REV03_YUP (load -Y)")
    mapped_planar = _mapped(n, "planar restraints UZ, RX, RY in the Y-up model; the source "
                               "restrains UY, RX, RZ in its Z-up frame (its PLANAR flags), which "
                               "the frame map REV03 (X, Y, Z) -> professor (X, -Z, Y) turns into "
                               "these DOFs")
    planar = tuple(ModellingRestraint(k, PLANAR_DOFS, "planar idealisation (mapped from the "
                                      "source case's PLANAR flags)", mapped_planar) for k in (1, 2, 3))
    beta_p = _mapped(n, "beta = 0 in the Y-up benchmark is a mapping choice, not a source input "
                        "(the source member is defined in the Z-up frame); I_strong = I_weak, so "
                        "the choice has no numerical effect")
    model = am.AnalysisModel(
        "B06 simply supported beam, matching rev03_verification inputs",
        materials=(am.Material("B06_STEEL", _sv(E, "Pa", P), _sv(G, "Pa", P), am.UNKNOWN_VALUE),),
        sections=(am.Section("B06_SEC", _sv(A, "m2", P), _sv(I, "m4", P), _sv(I, "m4", P), _sv(J, "m4", P)),),
        members=tuple(am.MemberDefinition(m, "B06_STEEL", "B06_SEC", _sv(0.0, "rad", beta_p), CONN, CONN, P)
                      for m in (1, 2)),
        supports=(am.SupportDefinition(1, (R, R, R, R, R, F), P, "pin; " + _support_note("UX, UY", "UZ, RX, RY")),
                  am.SupportDefinition(2, (F, F, R, R, R, F), mapped_planar,
                                       "midspan node; " + _support_note("none", "UZ, RX, RY")),
                  am.SupportDefinition(3, (F, R, R, R, R, F), P, "roller; " + _support_note("UY", "UZ, RX, RY"))),
        load_cases=(am.LoadCase("LC1", "uniform 10 kN/m downward", "illustrative", P),),
        loads=tuple(am.Load(f"B06_W{m}", "LC1", am.UNIFORM, "Y", _sv(-w, "N/m", P), target=m)
                    for m in (1, 2)))
    EI = E * I
    ref = ReferenceProvenance(CLOSED_FORM, "standard simply supported beam with uniform load "
                              "(closed form; steps stored in this record)",
                              (f"{_REFB} ss_udl (same formulas, read as text)",
                               f"{_T06} VerifySimplySupportedUDL inputs (same inputs, read as text)"))
    sign = " ".join((SIGN_REACTION, SIGN_GLOBAL))
    rot = ("v(x) = -w x (L^3 - 2 L x^2 + x^3)/(24 EI); RZ = dv/dx = -w (L^3 - 6 L x^2 + 4 x^3)/(24 EI).",
           "theta_end = w L^3 / (24 EI) = 10 000 * 216 / (24 * 2.0e7) = 4.5e-3 rad.",
           "The existing case is in the Z-up frame (load -Z, rotation RY1 = +w L^3/24EI); the "
           "proper rotation REV03 (X, Y, Z) -> professor (X, -Z, Y) maps it to RZ1 = -w L^3/24EI here.")
    exp = (
        _r("B06_R1_FY", "support reaction", "node 1", "FY", w * L / 2, "force", "R = wL/2",
           ("Sum of moments about node 1 and of vertical forces: R1 = R3 = wL/2 = 30 000 N.",),
           sign, reference=ref),
        _r("B06_R3_FY", "support reaction", "node 3", "FY", w * L / 2, "force", "R = wL/2",
           ("R3 = wL/2 = 30 000 N (upward).",), sign, reference=ref),
        _r("B06_R1_FX", "support reaction", "node 1", "FX", 0.0, "force", "R1x = 0",
           ("No horizontal load; node 3 is free in X.",), sign, reference=ref),
        _r("B06_M_MID", "bending moment", "node 2 (midspan, x = 3.0 m)", "M", w * L ** 2 / 8,
           "moment", "M_mid = wL^2/8", ("M(L/2) = wL^2/8 = 10 000 * 36 / 8 = 45 000 N*m (sagging).",),
           SIGN_SAGGING, reference=ref),
        _r("B06_UY_MID", "displacement", "node 2 (midspan)", "UY", -5 * w * L ** 4 / (384 * EI),
           "displacement", "v_mid = -5wL^4/(384EI)",
           ("EI = 2.0e11 * 1.0e-4 = 2.0e7 N*m2.",
            "5 * 10 000 * 6^4 / (384 * 2.0e7) = 6.48e7 / 7.68e9 = 8.4375e-3 m (downward)."),
           "Displacement positive along +Y; negative = downward.", reference=ref),
        _r("B06_RZ1", "rotation", "node 1", "RZ", -w * L ** 3 / (24 * EI), "rotation",
           "RZ1 = -wL^3/(24EI)", rot, SIGN_ROT, reference=ref),
        _r("B06_RZ3", "rotation", "node 3", "RZ", w * L ** 3 / (24 * EI), "rotation",
           "RZ3 = +wL^3/(24EI)", rot, SIGN_ROT, reference=ref),
    )
    consts = _consts("material B06_STEEL.E", "material B06_STEEL.G", "section B06_SEC.A",
                     ("section B06_SEC.I_strong", "section B06_SEC.I_weak"), "section B06_SEC.J",
                     ("load B06_W1.value", "load B06_W2.value"), "W", 10.0, "kN/m", "line_force",
                     "distance 1-3")
    conv = "source in kN and m; kN -> N x 1e3, kN*m -> N*m x 1e3; m and rad unchanged"

    def cc(rid, qty, unit, value, sgn, note=""):
        return CrossCheck(rid, _REFB, "ss_udl", qty, REFERENCE_SOURCES[(_REFB, "ss_udl")][2][qty],
                          _T06, "VerifySimplySupportedUDL", consts, "kN, m", unit, value, sgn,
                          conv + (f"; {note}" if note else ""))
    checks = (cc("B06_R1_FY", "R", "kN", 30.0, 1.0),
              cc("B06_R3_FY", "R", "kN", 30.0, 1.0),
              cc("B06_M_MID", "M_mid", "kN*m", 45.0, 1.0),
              cc("B06_UY_MID", "v_mid", "m", 5 * 10.0 * 6.0 ** 4 / (384 * 2.0e8 * 1.0e-4), -1.0,
                 "v_mid is a downward magnitude: UY = -v_mid"),
              cc("B06_RZ1", "theta_end", "rad", 10.0 * 6.0 ** 3 / (24 * 2.0e8 * 1.0e-4), -1.0,
                 "Z-up RY1 = +theta_end maps to RZ1 = -theta_end"),
              cc("B06_RZ3", "theta_end", "rad", 10.0 * 6.0 ** 3 / (24 * 2.0e8 * 1.0e-4), 1.0,
                 "Z-up RY3 = -theta_end maps to RZ3 = +theta_end"))
    bm = Benchmark(
        "BM06", "Simply supported beam (rev03_verification matching inputs)",
        "BM01's structure with the inputs of the existing rev03_verification simply supported "
        "uniform-load case: L = 6 m, w = 10 kN/m, EI = 2.0e7 N*m2, two elements with a midspan node.",
        "Two prismatic Euler-Bernoulli frame members in the X-Y plane (nodes at x = 0, 3, 6 m); pin "
        "at node 1, roller at node 3; " + PLANAR_NOTE + ".",
        ((1, (0.0, 0.0, 0.0)), (2, (3.0, 0.0, 0.0)), (3, (6.0, 0.0, 0.0))),
        ((1, "A"), (2, "midspan"), (3, "B")), ((1, 1, 2), (2, 2, 3)),
        model,
        COMMON_ASSUMPTIONS + ("I_strong = I_weak = 1.0e-4 m4 as in the existing case (Iy = Iz).",
                              "The existing case is defined in the Z-up frame (X-Z plane); this "
                              "case is the same structure rotated into REV03_YUP."),
        (SIGN_GLOBAL, SIGN_REACTION, SIGN_SAGGING, SIGN_LOAD, SIGN_ROT),
        ("Matching inputs give matching closed-form values; no solver output of the existing case "
         "is used as a reference.",
         "The midspan node puts the maximum moment and deflection at a node, so no interior "
         "evaluation is needed (unlike BM01)."),
        P, exp, (),
        ("Members 1 and 2, x = +X, beta = 0: y = +Y, z = +Z; in-plane bending about local z.",),
        frame=REV03_YUP, modelling_restraints=planar, variant_of="BM01", cross_check=checks,
        physical_supports=(PhysicalSupport(1, "pin", ("UX", "UY"), P),
                           PhysicalSupport(3, "roller_y", ("UY",), P)),
        analysis_plane=PLANE_XY, source_frame=PROF_ZUP, reference_case=SS_UDL)
    return _finish(bm, ("load B06_W1.value", "load B06_W2.value", "node 1", "node 2", "node 3",
                        "member 1", "member 2", "member 1.releases", "member 2.releases",
                        "support 1", "support 3"),
                   ("material B06_STEEL.E", "section B06_SEC.I_strong", "member 1.beta",
                    "member 2.beta"))


def _b07() -> Benchmark:
    """BM02's case with the inputs of rev03_verification's cantilever benchmark B2."""
    Pl, L, E, G, A, I, J = 10_000.0, 6.0, 2.0e11, 7.7e10, 1.0e-2, 1.0e-4, 1.0e-4
    P = _ext(_T03, "E, G = 2.0e8, 7.7e7 kN/m2; A, I, J = 1.0e-2 m2, 1.0e-4 m4, 1.0e-4 m4; "
                   "L = 6.0 m; P = 10.0 kN; class B2_Cantilever (one element); same Y-up frame")
    tip = (ModellingRestraint(2, PLANAR_DOFS, "planar idealisation (the existing case uses "
                              "bench_harness.with_planar)", P),)
    model = am.AnalysisModel(
        "B07 cantilever, matching rev03_verification inputs",
        materials=(am.Material("B07_STEEL", _sv(E, "Pa", P), _sv(G, "Pa", P), am.UNKNOWN_VALUE),),
        sections=(am.Section("B07_SEC", _sv(A, "m2", P), _sv(I, "m4", P), _sv(I, "m4", P), _sv(J, "m4", P)),),
        members=(am.MemberDefinition(1, "B07_STEEL", "B07_SEC", _sv(0.0, "rad", P), CONN, CONN, P),),
        supports=(am.SupportDefinition(1, (R,) * 6, P, "fixed: all six DOFs"),
                  am.SupportDefinition(2, (F, F, R, R, R, F), P, "free tip; " + _support_note("none", "UZ, RX, RY"))),
        load_cases=(am.LoadCase("LC1", "10 kN downward at the tip", "illustrative", P),),
        loads=(am.Load("B07_P", "LC1", am.NODAL, "FY", _sv(-Pl, "N", P), target=2),))
    EI = E * I
    ref = ReferenceProvenance(CLOSED_FORM, "standard cantilever with a tip load (closed form; "
                              "steps stored in this record)",
                              (f"{_T03} B2_Cantilever: same inputs, same Y-up frame and the same "
                               "formulas (read as text)",))
    sign = " ".join((SIGN_REACTION, SIGN_GLOBAL))
    curve = ("EI v'' = -P (L - x), v(0) = v'(0) = 0, so v(x) = -P x^2 (3L - x)/(6 EI).",
             "EI = 2.0e11 * 1.0e-4 = 2.0e7 N*m2.")
    exp = (
        _r("B07_R1_FY", "support reaction", "node 1", "FY", Pl, "force", "R_y = P",
           ("Sum Fy: R - P = 0, so R = 10 000 N.",), sign, reference=ref),
        _r("B07_R1_FX", "support reaction", "node 1", "FX", 0.0, "force", "R_x = 0",
           ("No horizontal load.",), sign, reference=ref),
        _r("B07_R1_MZ", "support reaction", "node 1", "MZ", Pl * L, "moment", "M_support = +PL",
           ("Sum Mz about node 1: M + 6 * (-10 000) = 0, so M = +60 000 N*m.",), sign,
           reference=ref),
        _r("B07_UY_TIP", "displacement", "node 2", "UY", -Pl * L ** 3 / (3 * EI), "displacement",
           "v_tip = -PL^3/(3EI)",
           curve + ("v(L) = -10 000 * 216 / (3 * 2.0e7) = -0.036 m.",),
           "Displacement positive along +Y; negative = downward.", reference=ref),
        _r("B07_RZ_TIP", "rotation", "node 2", "RZ", -Pl * L ** 2 / (2 * EI), "rotation",
           "theta_tip = -PL^2/(2EI)",
           curve + ("RZ = v'(L) = -P (6 L x - 3 x^2)/(6 EI) at x = L = -P L^2/(2 EI) = "
                    "-10 000 * 36 / (4.0e7) = -9.0e-3 rad.",), SIGN_ROT, reference=ref),
    )
    consts = _consts("material B07_STEEL.E", "material B07_STEEL.G", "section B07_SEC.A",
                     ("section B07_SEC.I_strong", "section B07_SEC.I_weak"), "section B07_SEC.J",
                     ("load B07_P.value",), "P", 10.0, "kN", "force", "distance 1-2")
    conv = "source in kN and m, same Y-up frame and signs; kN -> N x 1e3, kN*m -> N*m x 1e3"
    src = REFERENCE_SOURCES[(_T03, "B2_Cantilever")][2]

    def cc(rid, qty, unit, value):
        return CrossCheck(rid, _T03, "B2_Cantilever", qty, src[qty], _T03, "B2_Cantilever",
                          consts, "kN, m", unit, value, 1.0, conv)
    checks = (cc("B07_R1_FY", "R_y = P", "kN", 10.0),
              cc("B07_R1_MZ", "M_support = +PL", "kN*m", 60.0),
              cc("B07_UY_TIP", "v_tip = -PL^3/3EI", "m", -10.0 * 6.0 ** 3 / (3 * 2.0e8 * 1.0e-4)),
              cc("B07_RZ_TIP", "theta_tip = -PL^2/2EI", "rad", -10.0 * 6.0 ** 2 / (2 * 2.0e8 * 1.0e-4)))
    bm = Benchmark(
        "BM07", "Cantilever beam (rev03_verification matching inputs)",
        "BM02's structure with the inputs of the existing rev03_verification cantilever B2: "
        "L = 6 m, P = 10 kN, EI = 2.0e7 N*m2, one element.",
        "One prismatic Euler-Bernoulli frame member in the X-Y plane; node 1 fixed; node 2 free "
        "in-plane; " + PLANAR_NOTE + ".",
        ((1, (0.0, 0.0, 0.0)), (2, (6.0, 0.0, 0.0))), ((1, "fixed end"), (2, "tip")), ((1, 1, 2),),
        model,
        COMMON_ASSUMPTIONS + ("I_strong = I_weak = 1.0e-4 m4 as in the existing case (Iy = Iz).",
                              "Same Y-up X-Y frame as the existing case."),
        (SIGN_GLOBAL, SIGN_REACTION, SIGN_LOAD, SIGN_ROT),
        ("Matching inputs give matching closed-form values; no solver output of the existing case "
         "is used as a reference.",),
        P, exp, (),
        ("Member 1, x = +X, beta = 0: y = +Y, z = +Z; in-plane bending about local z.",),
        frame=REV03_YUP, modelling_restraints=tip, variant_of="BM02", cross_check=checks,
        physical_supports=(PhysicalSupport(1, "fixed", am.DOF_NAMES, P),),
        analysis_plane=PLANE_XY, source_frame=REV03_YUP, reference_case=CANTILEVER_TIP)
    return _finish(bm, ("load B07_P.value", "node 1", "node 2", "member 1", "member 1.releases",
                        "support 1"),
                   ("material B07_STEEL.E", "section B07_SEC.I_strong", "member 1.beta"))


# ---------------------------------------------------------------- library
_BUILDERS = (_b01, _b02, _b03, _b04, _b05)
_REFERENCE_BUILDERS = (_b06, _b07)


def benchmarks() -> Tuple[Benchmark, ...]:
    """The five core benchmarks, built fresh (deterministic)."""
    return tuple(b() for b in _BUILDERS)


def reference_cases() -> Tuple[Benchmark, ...]:
    """Matching-input cases that reproduce existing rev03_verification closed forms."""
    return tuple(b() for b in _REFERENCE_BUILDERS)


def all_benchmarks() -> Tuple[Benchmark, ...]:
    return benchmarks() + reference_cases()


def get(benchmark_id: str) -> Benchmark:
    for b in all_benchmarks():
        if b.id == benchmark_id:
            return b
    raise KeyError(benchmark_id)


# ---------------------------------------------------------------- validation
@dataclass(frozen=True)
class BenchmarkReport:
    """`status` keeps its Phase 4.3 meaning: schema plus record completeness (BL, BA rules).
    `status == COMPLETE` does NOT mean the idealisation is consistent or the references are
    intact - read `idealization_status` and `reference_status` for those."""
    benchmark_id: str
    status: str                              # INVALID / INCOMPLETE / COMPLETE (unchanged)
    schema: am.ValidationReport              # Phase 4.2 schema report
    diagnostics: Tuple[am.Diagnostic, ...]   # record-level (BLxxx, BAxxx) diagnostics
    disclaimer: str = DISCLAIMER
    idealization_diagnostics: Tuple[am.Diagnostic, ...] = ()   # BB1xx-BB4xx, BB7xx, BD1xx, BD4xx
    reference_diagnostics: Tuple[am.Diagnostic, ...] = ()      # BB5xx-BB6xx, BD2xx-BD3xx
    schema_status: str = ""                  # Phase 4.2 schema result alone
    idealization_status: str = ""            # CONSISTENT / INCONSISTENT
    reference_status: str = ""               # INTACT / BROKEN

    def codes(self) -> List[str]:
        return sorted({d.code for d in self.diagnostics + self.idealization_diagnostics +
                       self.reference_diagnostics} | set(self.schema.codes()))


def _model_values(model: am.AnalysisModel):
    """(location, label, kind, SourcedValue) for every stored engineering value."""
    for m in model.materials:
        for lab in ("E", "G"):
            yield f"material {m.id}", lab, "stress", getattr(m, lab)
        yield f"material {m.id}", "density", "density", m.density
    for s in model.sections:
        yield f"section {s.id}", "A", "area", s.A
        for lab in ("I_strong", "I_weak", "J"):
            yield f"section {s.id}", lab, "inertia", getattr(s, lab)
    for md in model.members:
        yield f"member {md.member_id}", "beta", "angle", md.beta
    for ld in model.loads:
        kind = {am.UNIFORM: "line_force", am.POINT: "force"}.get(
            ld.kind, _NODAL_KIND.get(ld.direction) if ld.kind == am.NODAL else None)
        if kind:
            yield f"load {ld.id}", "value", kind, ld.value
        if ld.kind == am.POINT:
            yield f"load {ld.id}", "position", "length", ld.position


def _record_provenances(bm: Benchmark):
    """(location, Provenance) for every provenance-bearing record (not values)."""
    yield f"benchmark {bm.id} inputs", bm.input_provenance
    for s in bm.model.supports:
        yield f"support at node {s.node_id}", s.provenance
    for md in bm.model.members:
        yield f"member {md.member_id}", md.provenance
    for lc in bm.model.load_cases:
        yield f"load case {lc.id}", lc.provenance
    for mr in bm.modelling_restraints:
        yield f"modelling restraint at node {mr.node_id}", mr.provenance
    for ml in bm.modelling_releases:
        yield f"modelling release member {ml.member_id}", ml.provenance
    for rn in bm.representation:
        yield f"representation {rn.target}", rn.provenance
    for ps in bm.physical_supports:
        yield f"physical support at node {ps.node_id}", ps.provenance


def _check_resolution(bm: Benchmark, add) -> None:
    """Phase 4.3A rules (BAxxx): frame, modelling-only items, provenance classes,
    reference provenance, alternatives and matching-input cases."""
    E_, M_ = am.ERROR, am.MISSING
    # --- frame and alternatives
    if bm.frame not in BENCHMARK_FRAMES:
        add("BA101", E_, f"benchmark {bm.id}", f"global frame {bm.frame!r} must be one of "
            f"{BENCHMARK_FRAMES}")
    ids = [r.id for r in bm.expected]
    for alt in bm.alternatives:
        loc = f"alternative {alt.id}"
        if alt.frame not in FRAMES or alt.frame == bm.frame:
            add("BA102", E_, loc, "an alternative must use another known frame")
        if alt.id in ids or [a.id for a in bm.alternatives].count(alt.id) > 1:
            add("BA103", E_, loc, "alternative id duplicates a result or another alternative")
        if not (alt.steps and all(isinstance(s, str) and s.strip() for s in alt.steps)
                and isinstance(alt.value, float) and math.isfinite(alt.value)
                and alt.unit in RESULT_UNITS.values() and alt.status == COMPARISON_ONLY):
            add("BA104", E_, loc, "an alternative needs steps, a finite value, an SI unit and the "
                f"status {COMPARISON_ONLY!r}")
    # --- modelling-only restraints
    supports = {s.node_id: s for s in bm.model.supports}
    seen = set()
    for mr in bm.modelling_restraints:
        loc = f"modelling restraint at node {mr.node_id}"
        if not (mr.reason.strip() and provenance_class(mr.provenance)) or not mr.dofs or \
                len(set(mr.dofs)) != len(mr.dofs) or \
                any(d not in am.DOF_NAMES or (mr.node_id, d) in seen for d in mr.dofs):
            add("BA203", E_, loc, "needs known, non-duplicate DOF names, a reason and a "
                "recognised provenance")
        seen |= {(mr.node_id, d) for d in mr.dofs}
        s = supports.get(mr.node_id)
        if s is None:
            add("BA202", M_, loc, "no support definition at this node")
            continue
        rs = s.restraints if isinstance(s.restraints, tuple) and len(s.restraints) == 6 else ()
        state = dict(zip(am.DOF_NAMES, rs))
        bad = [d for d in mr.dofs if d in am.DOF_NAMES and state.get(d) != R]
        if rs and bad:
            add("BA201", E_, loc, f"{', '.join(bad)} not restrained in the support record")
    for s in bm.model.supports:
        rs = s.restraints if isinstance(s.restraints, tuple) and len(s.restraints) == 6 else ()
        modelling = set(bm.modelling_dofs(s.node_id))
        others = [r for d, r in zip(am.DOF_NAMES, rs) if d not in modelling]
        # only modelling-only restraints: every other DOF is explicitly free (an unknown
        # DOF may be a physical restraint, so it does not count)
        if rs and modelling and all(r == F for r in others) and \
                provenance_class(s.provenance) == SPECIFIED:
            add("BA204", E_, f"support at node {s.node_id}", "only modelling-only restraints, "
                "but the provenance cites the specification")
    # --- modelling-only releases
    mdefs = {md.member_id: md for md in bm.model.members}
    for ml in bm.modelling_releases:
        loc = f"modelling release member {ml.member_id}"
        if not (ml.reason.strip() and provenance_class(ml.provenance)):
            add("BA213", E_, loc, "needs a reason and a recognised provenance")
        md = mdefs.get(ml.member_id)
        if md is None:
            add("BA212", M_, loc, "no member definition")
            continue
        rel = {"i": md.release_i, "j": md.release_j}.get(ml.end)
        if rel is None or ml.component not in am.END_FORCE_NAMES or not (
                isinstance(rel, tuple) and len(rel) == 6 and
                rel[am.END_FORCE_NAMES.index(ml.component)] == X):
            add("BA211", E_, loc, f"{ml.component!r} at end {ml.end!r} is not released in the "
                "member record")
    # --- provenance classes
    for loc, lab, _k, v in _model_values(bm.model):
        if isinstance(v, am.SourcedValue) and v.known and isinstance(v.provenance, am.Provenance) \
                and v.provenance.source.strip() and provenance_class(v.provenance) is None:
            add("BA301", E_, loc, f"{lab}: provenance source {v.provenance.source!r} is not a "
                "recognised class")
    for loc, p in _record_provenances(bm):
        if isinstance(p, am.Provenance) and p.source.strip() and provenance_class(p) is None:
            add("BA301", E_, loc, f"provenance source {p.source!r} is not a recognised class")
    # --- matching-input cases (structured cross-checks are required)
    if bm.variant_of and not (bm.cross_check and all(isinstance(c, CrossCheck)
                                                     for c in bm.cross_check)):
        add("BA302", E_, f"benchmark {bm.id}", "a matching-input case must cite its existing "
            "reference with structured CrossCheck records")
    # --- reference provenance
    for r in bm.expected:
        loc = f"result {r.id}"
        ref = r.reference
        if not isinstance(ref, ReferenceProvenance):
            add("BA401", E_, loc, "no reference provenance")
            continue
        if ref.method not in REFERENCE_METHODS or "solver" in (ref.method + ref.source).lower():
            add("BA402", E_, loc, f"reference method must be one of {REFERENCE_METHODS} and "
                "never solver output")
        if not (ref.source.strip() and ref.checks and all(c.strip() for c in ref.checks)):
            add("BA403", E_, loc, "reference provenance needs a source and at least one check")


# ---------------------------------------------------------------- Phase 4.3B semantic rules
def _restraint_state(bm: Benchmark, node_id: int, dof: str) -> Optional[str]:
    for s in bm.model.supports:
        if s.node_id == node_id:
            rs = s.restraints
            if isinstance(rs, tuple) and len(rs) == 6 and dof in am.DOF_NAMES:
                return rs[am.DOF_NAMES.index(dof)]
            return None
    return None


def _release_state(bm: Benchmark, member_id: int, end: str, comp: str) -> Optional[str]:
    for md in bm.model.members:
        if md.member_id == member_id:
            rel = {"i": md.release_i, "j": md.release_j}.get(end)
            if isinstance(rel, tuple) and len(rel) == 6 and comp in am.END_FORCE_NAMES:
                return rel[am.END_FORCE_NAMES.index(comp)]
            return None
    return None


def load_components(bm: Benchmark, ld: am.Load) -> Tuple[str, ...]:
    """Global components a load acts in ("FX" ... "MZ"); member loads by direction."""
    val = ld.value.value if isinstance(ld.value, am.SourcedValue) else None
    if not isinstance(val, (int, float)) or val == 0:
        return ()
    if ld.kind == am.NODAL:
        return (ld.direction,) if ld.direction in _NODAL_KIND else ()
    if ld.kind == am.SELF_WEIGHT or (ld.kind in (am.UNIFORM, am.POINT) and ld.system == "global"):
        return (f"F{ld.direction}",) if ld.direction in am.GLOBAL_AXES else ()
    if ld.kind in (am.UNIFORM, am.POINT) and ld.system == "local":
        xyz, beta = bm.node_xyz(), None
        for md in bm.model.members:
            if md.member_id == ld.target and isinstance(md.beta, am.SourcedValue) and md.beta.known:
                beta = float(md.beta.value) * am.UNITS["angle"].get(md.beta.unit, 1.0)
        ends = [(i, j) for mid, i, j in bm.members if mid == ld.target]
        if beta is None or not ends or ld.direction not in am.LOCAL_AXES or \
                ends[0][0] not in xyz or ends[0][1] not in xyz:
            return ("FX", "FY", "FZ")             # unknown orientation: assume any direction
        axis = local_axes(xyz[ends[0][0]], xyz[ends[0][1]], beta)[am.LOCAL_AXES.index(ld.direction)]
        return tuple(f"F{a}" for a, c in zip("XYZ", axis) if abs(c) > 1e-12)
    return ()


def _condition_holds(bm: Benchmark, c) -> Optional[bool]:
    """True / False, or None when the condition is malformed."""
    if not isinstance(c, InactivityCondition):
        return None
    if c.kind == "restrained":
        return None if c.detail not in am.DOF_NAMES or not isinstance(c.target, int) else \
            _restraint_state(bm, c.target, c.detail) == R
    if c.kind == "released":
        end, _, comp = c.detail.partition(":")
        if end not in ("i", "j") or comp not in am.END_FORCE_NAMES or not isinstance(c.target, int):
            return None
        return _release_state(bm, c.target, end, comp) == X
    if c.kind == "no_load":
        comps = {x.strip() for x in c.detail.split(",") if x.strip()}
        if not comps or not comps <= set(_NODAL_KIND):
            return None
        return not any(set(load_components(bm, ld)) & comps for ld in bm.model.loads)
    if c.kind == "no_member_load":
        if not isinstance(c.target, int):
            return None
        return not any(ld.kind in (am.UNIFORM, am.POINT) and ld.target == c.target
                       for ld in bm.model.loads)
    if c.kind == "bending_axis":
        # the member's in-plane bending uses I_strong: local z parallel to the plane normal
        normal = {PLANE_XY: (0.0, 0.0, 1.0)}.get(bm.analysis_plane)
        ends = [(i, j) for mid, i, j in bm.members if mid == c.target]
        mds = [md for md in bm.model.members if md.member_id == c.target]
        xyz = bm.node_xyz()
        if c.detail != "I_strong" or normal is None or not ends or not mds or \
                ends[0][0] not in xyz or ends[0][1] not in xyz or xyz[ends[0][0]] == xyz[ends[0][1]]:
            return None
        beta = mds[0].beta
        if not (isinstance(beta, am.SourcedValue) and beta.known and beta.unit in am.UNITS["angle"]):
            return None
        z = local_axes(xyz[ends[0][0]], xyz[ends[0][1]],
                       float(beta.value) * am.UNITS["angle"][beta.unit])[2]
        return abs(abs(_dot(z, normal)) - 1.0) < 1e-9
    return None


def _check_idealization(bm: Benchmark, add) -> None:
    """BB1xx-BB4xx, BB7xx: does the record still describe the intended idealisation?"""
    E_ = am.ERROR
    supports = {s.node_id: s for s in bm.model.supports}
    # --- BB1: physical vs modelling-only restraints
    seen_ps = set()
    for ps in bm.physical_supports:
        loc = f"physical support at node {ps.node_id}"
        if ps.node_id in seen_ps:
            add("BB108", E_, loc, "more than one physical support record at this node")
        seen_ps.add(ps.node_id)
        # order-independent (Phase 4.3D, P1): the DOF set must equal the kind's set, no repeats
        if ps.kind not in SUPPORT_KINDS or set(ps.dofs) != set(SUPPORT_KINDS[ps.kind]) or \
                len(set(ps.dofs)) != len(tuple(ps.dofs)):
            add("BB106", E_, loc, f"support kind {ps.kind!r} restrains exactly "
                f"{SUPPORT_KINDS.get(ps.kind, '?')}, not {tuple(ps.dofs)}: a modelling-only "
                "restraint must not be labelled as a physical support")
        if provenance_class(ps.provenance) not in PHYSICAL_CLASSES:
            add("BB107", E_, loc, "a physical support must cite the specification, a user "
                "decision or an existing reference input")
        for d in ps.dofs:
            if _restraint_state(bm, ps.node_id, d) != R:
                add("BB103", E_, loc, f"declared physical DOF {d} is not restrained in the "
                    "support record")
    for mr in bm.modelling_restraints:
        if provenance_class(mr.provenance) not in MODELLING_CLASSES:
            add("BB105", E_, f"modelling restraint at node {mr.node_id}", "a modelling-only "
                "restraint must carry IDEALISATION (or existing-reference) provenance, not that "
                "of a physical support")
    for s in bm.model.supports:
        rs = s.restraints if isinstance(s.restraints, tuple) and len(s.restraints) == 6 else ()
        phys, mod = set(bm.declared_physical_dofs(s.node_id)), set(bm.modelling_dofs(s.node_id))
        loc = f"support at node {s.node_id}"
        both = sorted(phys & mod)
        if both:
            add("BB102", E_, loc, f"{', '.join(both)} declared both physical and modelling-only")
        undeclared = [d for d, r in zip(am.DOF_NAMES, rs) if r == R and d not in phys | mod]
        if undeclared:
            add("BB101", E_, loc, f"restrained {', '.join(undeclared)} declared neither as a "
                "physical support nor as a modelling-only restraint")
    # --- BB4 + BB104: planar idealisation
    if bm.analysis_plane and bm.analysis_plane not in PLANES:
        add("BB402", E_, f"benchmark {bm.id}", f"unknown analysis plane {bm.analysis_plane!r}")
    plane = PLANES.get(bm.analysis_plane)
    if plane:
        for nid, _ in bm.nodes:
            declared = set(bm.declared_physical_dofs(nid)) | set(bm.modelling_dofs(nid))
            missing = [d for d in plane["out_dofs"]
                       if _restraint_state(bm, nid, d) != R or d not in declared]
            if missing:
                add("BB104", E_, f"node {nid}", f"planar benchmark: out-of-plane "
                    f"{', '.join(missing)} must be restrained and declared at every node")
        if not bm.out_of_plane_loads_permitted:
            for ld in bm.model.loads:
                out = sorted(set(load_components(bm, ld)) & set(plane["out_loads"]))
                if out:
                    add("BB401", E_, f"load {ld.id}", f"acts out of the {bm.analysis_plane} plane "
                        f"({', '.join(out)})")
    # --- BB2: truss idealisation
    mids = {mid for mid, _, _ in bm.members}
    truss = set()
    for mid, kind in bm.element_kinds:
        if mid not in mids or kind not in ELEMENT_KINDS:
            add("BB206", E_, f"member {mid}", f"unknown member or element kind {kind!r}")
        elif kind == TRUSS:
            truss.add(mid)
    mrel = {(ml.member_id, ml.end, ml.component) for ml in bm.modelling_releases}
    for mid in sorted(truss):
        loc = f"member {mid}"
        if not all(_release_state(bm, mid, e, c) == X for e in "ij" for c in ("My", "Mz")):
            add("BB201", E_, loc, "truss member: My and Mz must be released at both ends "
                "(no moment transfer)")
        tends = [e for e in "ij" if _release_state(bm, mid, e, "T") == X]
        if len(tends) != 1:
            add("BB202", E_, loc, "truss member: torsion must be released at exactly one end")
        for e in tends:
            if (mid, e, "T") not in mrel:
                add("BB203", E_, loc, f"torsion release at end {e} has no modelling-release record")
        if any(ld.kind in (am.UNIFORM, am.POINT) and ld.target == mid for ld in bm.model.loads):
            add("BB205", E_, loc, "truss member carries a member load (two-force member required)")
    if truss:
        touching: Dict[int, set] = {}
        for mid, i, j in bm.members:
            touching.setdefault(i, set()).add(mid)
            touching.setdefault(j, set()).add(mid)
        for nid, ms in sorted(touching.items()):
            if ms <= truss:
                bad = [d for d in ("RX", "RY", "RZ") if _restraint_state(bm, nid, d) != R
                       or d not in bm.modelling_dofs(nid)]
                if bad:
                    add("BB204", E_, f"node {nid}", f"truss joint: zero-stiffness rotations "
                        f"{', '.join(bad)} must be restrained as modelling-only")
    # --- BB3: placeholders
    model_values = {f"{loc}.{lab}": v for loc, lab, _k, v in _model_values(bm.model)}
    result_ids = {r.id for r in bm.expected}
    for p in bm.placeholders:
        loc = f"placeholder {p.key}"
        v = model_values.get(p.key)
        if not (isinstance(v, am.SourcedValue) and v.known and isinstance(p.value, float)
                and v.value == p.value):
            add("BB301", E_, loc, "recorded placeholder value does not match the model value")
        if not (p.inactive_because.strip() and p.conditions):
            add("BB305", E_, loc, "needs a reason it is inactive and machine-checkable conditions")
        for c in p.conditions:
            ok = _condition_holds(bm, c)
            if ok is None:
                add("BB303", E_, loc, f"malformed inactivity condition {c!r}")
            elif not ok:
                add("BB302", E_, loc, f"would become physically active: condition {c.kind} "
                    f"{c.target} {c.detail} no longer holds")
        if not result_ids <= set(p.excluded_results) or not set(p.excluded_results) <= result_ids:
            add("BB304", E_, loc, "excluded_results must list exactly the benchmark's results")
    # --- BB7: mapped values must not be attributed to a source in another frame
    if bm.source_frame and bm.source_frame not in FRAMES:
        add("BB702", E_, f"benchmark {bm.id}", f"unknown source frame {bm.source_frame!r}")
    if bm.variant_of and not bm.source_frame:
        add("BB702", E_, f"benchmark {bm.id}", "a matching-input case must state its source frame")
    if bm.source_frame and bm.source_frame != bm.frame:
        for md in bm.model.members:
            if provenance_class(md.beta.provenance if isinstance(md.beta, am.SourcedValue)
                                else None) == EXISTING_REF_INPUT:
                add("BB701", E_, f"member {md.member_id}", "beta is a mapping decision (source "
                    f"frame {bm.source_frame}), not a direct source input")
        for mr in bm.modelling_restraints:
            if provenance_class(mr.provenance) == EXISTING_REF_INPUT:
                add("BB701", E_, f"modelling restraint at node {mr.node_id}", "mapped planar "
                    f"restraints (source frame {bm.source_frame}) are an idealisation, not a "
                    "direct source input")


def _check_references(bm: Benchmark, add) -> None:
    """BB5xx-BB6xx: dependencies, recorded inputs and structured cross-checks."""
    E_ = am.ERROR
    declared = set(declared_inputs(bm))
    placeholder_keys = {p.key for p in bm.placeholders}
    for r in bm.expected:
        loc = f"result {r.id}"
        deps = tuple(r.depends_on)
        if not deps:
            add("BB501", E_, loc, "no declared input dependencies")
            continue
        invalid = [d for d in deps if d not in declared]
        if invalid:
            add("BB502", E_, loc, f"dependencies {invalid} are not declared inputs")
        ph = [d for d in deps if d in placeholder_keys]
        if ph:
            add("BB503", E_, loc, f"depends on placeholder {ph}")
        recorded = dict(r.inputs)
        if set(recorded) != set(deps):
            add("BB506", E_, loc, "recorded input values do not match the declared dependencies")
        for d in deps:
            if d in recorded and d in declared and recorded[d] != input_value(bm, d):
                add("BB504", E_, loc, f"input {d} changed since the reference was derived "
                    f"(recorded {recorded[d]!r}, now {input_value(bm, d)!r}): reference invalid")
        need = [("load", any(d.startswith("load ") for d in deps)),
                ("node", any(d.startswith("node ") for d in deps)),
                ("support", any(d.startswith("support ") for d in deps))]
        if r.kind in ("displacement", "rotation"):
            need += [("material E", any(d.startswith("material ") and d.endswith(".E") for d in deps)),
                     ("section stiffness", any(d.startswith("section ") and
                                               d.rsplit(".", 1)[-1] in ("A", "I_strong", "I_weak", "J")
                                               for d in deps))]
        missing = [what for what, ok in need if not ok]
        if missing:
            add("BB505", E_, loc, f"missing dependency category: {', '.join(missing)}")
    # --- structured cross-checks
    covered = set()
    for cc in bm.cross_check:
        if not isinstance(cc, CrossCheck):
            add("BB601", E_, f"benchmark {bm.id}", f"cross-check {cc!r} is not a structured "
                "CrossCheck record")
            continue
        loc = f"cross-check {cc.result_id}"
        covered.add(cc.result_id)
        if cc.status not in CROSS_STATUSES or not all(
                isinstance(t, str) and t.strip() for t in (cc.source_file, cc.symbol, cc.quantity,
                                                            cc.formula, cc.constants_file,
                                                            cc.constants_symbol, cc.unit_system,
                                                            cc.conversion)) or not cc.constants:
            add("BB601", E_, loc, "incomplete cross-check record or unknown comparison status")
        reg = REFERENCE_SOURCES.get((cc.source_file, cc.symbol))
        if reg is None or reg[0] != bm.reference_case or cc.unit_system != reg[1] or \
                INPUT_SOURCES.get((cc.constants_file, cc.constants_symbol)) != bm.reference_case:
            add("BB602", E_, loc, f"source {cc.source_file}::{cc.symbol} (inputs "
                f"{cc.constants_file}::{cc.constants_symbol}) is not the registered reference "
                f"for case {bm.reference_case!r}")
        elif cc.quantity not in reg[2] or cc.formula != reg[2][cc.quantity]:
            add("BB604", E_, loc, f"formula {cc.formula!r} for {cc.quantity!r} differs from the "
                "registered source formula")
        for k in cc.constants:
            factor = am.UNITS.get(getattr(k, "kind", None), {}).get(getattr(k, "unit", None))
            cur = input_value(bm, getattr(k, "input_key", ""))
            ok = factor is not None and isinstance(k.value, float) and cur and \
                isinstance(cur[0], (int, float))
            if ok:
                model_v = abs(cur[0]) if k.magnitude else cur[0]
                ok = math.isclose(k.value * factor, model_v, rel_tol=1e-12, abs_tol=0.0)
            if not ok:
                add("BB603", E_, loc, f"constant {k.name} = {k.value} {k.unit} does not convert to "
                    f"benchmark input {k.input_key} ({cur!r})")
        try:
            res = bm.result(cc.result_id)
        except KeyError:
            add("BB605", E_, loc, "cross-checks a result that does not exist")
            continue
        f = am.UNITS.get(RESULT_UNIT_KIND.get(res.kind, ""), {}).get(cc.source_unit)
        if f is None or cc.sign not in (1.0, -1.0) or not isinstance(cc.source_value, float) or \
                not math.isclose(res.value, cc.sign * cc.source_value * f, rel_tol=1e-12,
                                 abs_tol=1e-15):
            add("BB605", E_, loc, f"result {res.value!r} {res.unit} is not sign x source value x "
                f"unit factor ({cc.sign} x {cc.source_value} {cc.source_unit})")
    if bm.variant_of:
        if bm.reference_case not in {v[0] for v in REFERENCE_SOURCES.values()}:
            add("BB602", E_, f"benchmark {bm.id}", f"unknown reference case {bm.reference_case!r}")
        uncovered = [r.id for r in bm.expected if r.value != 0.0 and r.id not in covered]
        if uncovered:
            add("BB606", E_, f"benchmark {bm.id}", f"non-zero results without a structured "
                f"cross-check: {uncovered}")


def _check_43d_idealization(bm: Benchmark, add) -> None:
    """Phase 4.3D idealisation rules (BD1xx, BD4xx)."""
    E_ = am.ERROR
    # --- BD101: parallel members (two members on the same node pair)
    seen: Dict[frozenset, int] = {}
    for mid, i, j in bm.members:
        pair = frozenset((i, j))
        if pair in seen:
            add("BD101", E_, f"member {mid}", f"parallel member: same nodes as member "
                f"{seen[pair]} ({i}-{j})")
        else:
            seen[pair] = mid
    # --- BD401: rev03_verification provenance without a corresponding source case
    if not (bm.variant_of and bm.reference_case):
        items = [(f"{loc}.{lab}", v.provenance) for loc, lab, _k, v in _model_values(bm.model)
                 if isinstance(v, am.SourcedValue) and v.known]
        items += list(_record_provenances(bm))
        for loc, p in items:
            if provenance_class(p) == EXISTING_REF_INPUT:
                add("BD401", E_, loc, "cites rev03_verification, but this benchmark has no "
                    "corresponding source case")


def _check_metadata(r: ExpectedResult, meta, add) -> None:
    """Phase 4.3F: compare a result's comparison metadata with the register (BF codes)."""
    E_ = am.ERROR
    loc = f"result {r.id}"
    if not isinstance(meta, dict):
        add("BF101", E_, loc, "approved-reference register has no comparison metadata for "
            "this result")
        return
    names = [f for f, _ in METADATA_FIELDS]
    missing = [f for f in names if f not in meta]
    if missing:
        add("BF102", E_, loc, f"registered metadata is missing fields {missing}")
    unknown = sorted(str(k) for k in meta if k not in names)
    if unknown:
        add("BF103", E_, loc, f"registered metadata has unknown fields {unknown}")
    current = result_metadata(r)
    for field, code in METADATA_FIELDS:
        if field not in meta:
            continue
        approved = meta[field]
        typ = _METADATA_TYPES.get(field, str)
        if not isinstance(approved, typ) or isinstance(approved, bool) or \
                (typ is str and not approved.strip()):
            add("BF104", E_, loc, f"registered metadata field {field!r} is malformed "
                f"({approved!r})")
            continue
        now = current[field]
        if now != approved or type(now) is not type(approved):
            what = "missing" if now in (None, "") or (isinstance(now, str) and not now.strip()) \
                else "altered"
            add(code, E_, loc, f"{field} {what}: registered {approved!r}, record {now!r}")


def _check_43d_references(bm: Benchmark, add) -> None:
    """Phase 4.3D reference rules: approved-reference register (BD2xx) and independent
    cross-check evaluation against the approved registry (BD3xx)."""
    E_ = am.ERROR
    reg = APPROVED_REFERENCES.get(bm.id)
    if reg is None:
        add("BD205", E_, f"benchmark {bm.id}", "not in the approved-reference register")
    else:
        ids = {r.id for r in bm.expected}
        for r in bm.expected:
            loc = f"result {r.id}"
            if r.id not in reg:
                add("BD201", E_, loc, "not in the approved-reference register")
                continue
            entry = reg[r.id]
            value, fp = entry[0], entry[1]
            if r.value != value:
                add("BD202", E_, loc, f"value {r.value!r} differs from the approved reference "
                    f"{value!r}")
            if input_fingerprint(r.inputs) != fp:
                add("BD203", E_, loc, "recorded inputs differ from the approved inputs "
                    "(re-recording inputs does not re-derive the reference)")
            _check_metadata(r, entry[2] if len(entry) > 2 else None, add)
        for rid in sorted(set(reg) - ids):
            add("BD204", E_, f"result {rid}", "approved reference missing from the benchmark")
    # --- cross-checks against the approved registry (independent of record fields)
    approved_here = {rid: v for rid, v in APPROVED_CROSS_CHECKS.items()
                     if any(r.id == rid for r in bm.expected)}
    present = set()
    for cc in bm.cross_check:
        if not isinstance(cc, CrossCheck):
            continue                                   # BB601 / BA302 already report it
        loc = f"cross-check {cc.result_id}"
        present.add(cc.result_id)
        appr = APPROVED_CROSS_CHECKS.get(cc.result_id)
        if appr is None or (cc.source_file, cc.symbol, cc.quantity, cc.source_unit, cc.sign) != appr:
            add("BD304", E_, loc, f"source, quantity, source unit or sign {(cc.source_file, cc.symbol, cc.quantity, cc.source_unit, cc.sign)!r} "
                f"differs from the approved mapping {appr!r}")
        required = INPUT_CONSTANTS.get((cc.constants_file, cc.constants_symbol))
        if required is None:
            add("BD302", E_, loc, "input source not in the approved constant registry")
            continue
        names = {k.name for k in cc.constants if isinstance(k, CrossConstant)}
        missing = sorted(set(required) - names)
        if missing:
            add("BD301", E_, loc, f"required source constants missing: {missing}")
        for k in cc.constants:
            if not isinstance(k, CrossConstant) or k.name not in required or \
                    (k.value, k.unit, k.kind) != required[k.name]:
                add("BD302", E_, loc, f"constant {getattr(k, 'name', k)!r} = "
                    f"{getattr(k, 'value', '?')} {getattr(k, 'unit', '?')} ({getattr(k, 'kind', '?')}) "
                    "differs from the approved source registry")
        if appr is None:
            continue
        try:
            src = registered_source_value(appr[0], appr[1], appr[2], cc.constants_file,
                                          cc.constants_symbol)
        except FormulaError as exc:
            add("BD306", E_, loc, f"registered formula cannot be evaluated: {exc}")
            continue
        if not (isinstance(cc.source_value, float) and
                math.isclose(cc.source_value, src, rel_tol=1e-12, abs_tol=0.0)):
            add("BD303", E_, loc, f"source value {cc.source_value!r} differs from the "
                f"independently evaluated registered formula ({src!r})")
        try:
            res = bm.result(cc.result_id)
        except KeyError:
            continue                                   # BB605 already reports it
        factor = am.UNITS.get(RESULT_UNIT_KIND.get(res.kind, ""), {}).get(appr[3])
        if factor is None or not math.isclose(res.value, appr[4] * src * factor,
                                              rel_tol=1e-12, abs_tol=1e-15):
            add("BD305", E_, loc, f"result {res.value!r} differs from approved sign x "
                f"evaluated source value x registered unit factor "
                f"({appr[4]} x {src!r} x {factor})")
    for rid in sorted(set(approved_here) - present):
        add("BD307", E_, f"cross-check {rid}", "approved cross-check missing from the benchmark")


def validate_benchmark(bm: Benchmark) -> BenchmarkReport:
    """Phase 4.2 schema validation plus the benchmark rules (pure).

    `status` (unchanged since Phase 4.3) covers schema and record completeness only; the
    Phase 4.3B semantic rules are reported in `idealization_status` and `reference_status`."""
    c: List[am.Diagnostic] = []

    def add(code, sev, loc, msg):
        c.append(am.Diagnostic(code, sev, loc, msg))

    E_, M_ = am.ERROR, am.MISSING
    # --- record fields
    if not (isinstance(bm.id, str) and bm.id.startswith("BM") and bm.id[2:].isdigit()):
        add("BL102", E_, f"benchmark {bm.id!r}", "benchmark id must look like 'BM01'")
    for attr in ("name", "description", "idealization"):
        if not (isinstance(getattr(bm, attr), str) and getattr(bm, attr).strip()):
            add("BL601", M_, f"benchmark {bm.id}", f"{attr} is missing")
    for attr in ("assumptions", "sign_conventions", "limitations"):
        if not getattr(bm, attr):
            add("BL601", M_, f"benchmark {bm.id}", f"{attr} is missing")
    if not (isinstance(bm.input_provenance, am.Provenance) and bm.input_provenance.source.strip()):
        add("BL603", E_, f"benchmark {bm.id}", "input provenance is missing")
    # --- connectivity
    node_ids = [nid for nid, _ in bm.nodes]
    mem_ids = [mid for mid, _, _ in bm.members]
    for what, ids in (("node", node_ids), ("member", mem_ids)):
        if len(set(ids)) != len(ids):
            add("BL203", E_, f"benchmark {bm.id}", f"duplicate {what} id")
    xyz = bm.node_xyz()
    for nid, p in bm.nodes:
        if not (isinstance(p, tuple) and len(p) == 3 and all(
                isinstance(v, (int, float)) and math.isfinite(v) for v in p)):
            add("BL204", E_, f"node {nid}", "coordinates must be three finite numbers")
    for mid, i, j in bm.members:
        if i not in xyz or j not in xyz:
            add("BL201", E_, f"member {mid}", f"references a node that does not exist ({i}, {j})")
        elif xyz[i] == xyz[j]:
            add("BL202", E_, f"member {mid}", "zero-length member")
    # --- units (one SI unit per quantity)
    for loc, lab, kind, v in _model_values(bm.model):
        if isinstance(v, am.SourcedValue) and v.known and v.unit != SI_UNITS[kind]:
            add("BL301", E_, loc, f"{lab} unit {v.unit!r}; benchmarks use {SI_UNITS[kind]!r}")
    # --- placeholders
    keys = {p.key for p in bm.placeholders}
    for loc, lab, kind, v in _model_values(bm.model):
        key = f"{loc}.{lab}"
        tagged = (isinstance(v, am.SourcedValue) and isinstance(v.provenance, am.Provenance)
                  and v.provenance.source.startswith(PLACEHOLDER_TAG))
        if key in keys and not tagged:
            add("BL501", E_, loc, f"{lab} is declared a placeholder but its provenance is not "
                f"labelled {PLACEHOLDER_TAG}")
        if tagged and key not in keys:
            add("BL502", E_, loc, f"{lab} is labelled {PLACEHOLDER_TAG} but not declared in "
                "Benchmark.placeholders")
    known_keys = {f"{loc}.{lab}" for loc, lab, _, _ in _model_values(bm.model)}
    for p in bm.placeholders:
        if p.key not in known_keys:
            add("BL504", E_, p.location, f"placeholder {p.key} is not a property of this model")
        if not p.reason.strip():
            add("BL505", E_, p.location, f"placeholder {p.key} has no reason")
    # --- expected results
    if not bm.expected:
        add("BL602", M_, f"benchmark {bm.id}", "no expected results")
    rids = [r.id for r in bm.expected]
    if len(set(rids)) != len(rids):
        add("BL103", E_, f"benchmark {bm.id}", "duplicate expected-result id")
    for r in bm.expected:
        loc = f"result {r.id}"
        if not (isinstance(r.value, float) and math.isfinite(r.value)):
            add("BL405", E_, loc, f"value {r.value!r} is not a finite number")
        if r.kind not in RESULT_UNITS or r.unit != RESULT_UNITS.get(r.kind):
            add("BL302", E_, loc, f"unit {r.unit!r} for {r.kind!r}; expected {RESULT_UNITS.get(r.kind)!r}")
        if not r.equation.strip():
            add("BL401", E_, loc, "no equation")
        if not r.steps or not all(isinstance(s, str) and s.strip() for s in r.steps):
            add("BL402", E_, loc, "no calculation steps")
        if not r.sign_convention.strip():
            add("BL403", E_, loc, "no sign convention")
        t = r.tolerance
        if not (isinstance(t, Tolerance) and t.abs_tol > 0 and t.rel_tol >= 0 and t.rel_tol < 0.01
                and t.unit == r.unit and t.reason.strip()):
            add("BL404", E_, loc, "tolerance must have abs > 0, 0 <= rel < 1 %, the result's "
                "unit and a reason")
        if r.derivation != INDEPENDENT or "solver" in r.derivation.lower():
            add("BL406", E_, loc, "a reference must be an independent hand derivation, not "
                "solver output")
        for d in r.depends_on:
            if d in keys:
                add("BL503", E_, loc, f"depends on placeholder {d}")
    _check_resolution(bm, add)
    diags = tuple(sorted(c, key=am.Diagnostic.sort_key))
    schema = am.validate(bm.model, geometry(bm))
    if schema.status == am.INVALID or any(d.severity == E_ for d in diags):
        status = am.INVALID
    elif schema.status == am.INCOMPLETE or any(d.severity == M_ for d in diags):
        status = am.INCOMPLETE
    else:
        status = am.COMPLETE
    ideal: List[am.Diagnostic] = []
    refs: List[am.Diagnostic] = []
    add_ideal = lambda code, sev, loc, msg: ideal.append(am.Diagnostic(code, sev, loc, msg))
    add_ref = lambda code, sev, loc, msg: refs.append(am.Diagnostic(code, sev, loc, msg))
    _check_idealization(bm, add_ideal)
    _check_43d_idealization(bm, add_ideal)
    _check_references(bm, add_ref)
    _check_43d_references(bm, add_ref)
    ideal_t = tuple(sorted(ideal, key=am.Diagnostic.sort_key))
    refs_t = tuple(sorted(refs, key=am.Diagnostic.sort_key))
    return BenchmarkReport(bm.id, status, schema, diags, DISCLAIMER, ideal_t, refs_t,
                           schema.status, INCONSISTENT if ideal_t else CONSISTENT,
                           BROKEN if refs_t else INTACT)


def validate_library(items: Iterable[Benchmark]) -> Tuple[Tuple[am.Diagnostic, ...],
                                                          Tuple[BenchmarkReport, ...]]:
    """Library-level checks (unique ids, matching-input targets) plus one report per benchmark."""
    items = tuple(items)
    ids = [b.id for b in items]
    lib = [am.Diagnostic("BL101", am.ERROR, f"benchmark {i}", f"duplicate benchmark id {i!r}")
           for i in sorted({i for i in ids if ids.count(i) > 1})]
    lib += [am.Diagnostic("BA303", am.ERROR, f"benchmark {b.id}",
                          f"variant_of {b.variant_of!r} is not a benchmark in this library")
            for b in items if b.variant_of and b.variant_of not in ids]
    return tuple(lib), tuple(validate_benchmark(b) for b in items)
