"""Project controller: the single object the GUI (and main.py --nogui) talks to.  No Qt imports here (testable headless)."""
from __future__ import annotations

import datetime
import os
import pickle
import time
import traceback
import zipfile
import json
from typing import Dict, List, Optional

from . import combos as C, codecheck as CC, dynamics as D
from .model3d import (Model3D, LoadCase, LoadCombination, NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad)
from .unitsys import UnitSystem
from .solver3d import analyze, ModelError, station_map

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_data_dir():
    for d in (os.environ.get("GG_DATA"), os.path.join(ROOT, "data"), os.path.join(os.getcwd(), "data")):
        if d and os.path.isdir(d):
            return d
    return os.path.join(ROOT, "data")


class Project:
    def __init__(self, system="Standard Metric", data_dir=None):
        os.environ.setdefault("GG_DATA", data_dir or default_data_dir())
        self.system = system
        self._catalog = None
        self.model: Optional[Model3D] = None
        self.case_results: Dict[int, object] = {}
        self.combo_results: Dict[str, object] = {}
        self.combo_table: List[dict] = []
        self.method_of: Dict[str, str] = {}
        self.checks: Dict[int, CC.MemberCheck] = {}
        self.method = "LRFD"
        self.path: Optional[str] = None
        self.solved_revision = None
        self.checked_revision = None
        self.report_members: List[int] = []
        self.log_lines: List[str] = []
        self.timings: Dict[str, float] = {}
        self.units = UnitSystem.preset("Metric (kN, m, mm)")
        CC.set_units(self.units)
        self.last_error: Optional[str] = None
        self.modal: Optional[D.ModalResult] = None
        self.rsa_info: Dict[str, D.RSAInfo] = {}
        self.spectrum = D.SpectrumInput()
        self.n_modes = 30
        self._mode_sys = None
        self._mode_cache: Dict[int, object] = {}

    # ---- housekeeping ------------------------------------------------------------------------------------
    @property
    def catalog(self):
        if self._catalog is None:
            from .databases import Catalog
            self._catalog = Catalog(self.system)
        return self._catalog

    def log(self, msg, level="INFO"):
        line = f"[{datetime.datetime.now():%H:%M:%S}] {level}: {msg}"
        self.log_lines.append(line)
        return line

    @property
    def has_model(self):
        return self.model is not None

    def is_stale(self):
        return self.model is not None and self.solved_revision != self.model.revision

    def checks_stale(self):
        return self.model is not None and self.checked_revision != self.model.revision

    def _reset_results(self):
        self.case_results, self.combo_results, self.combo_table, self.method_of, self.checks = {}, {}, [], {}, {}
        self.solved_revision = self.checked_revision = None
        self.modal, self.rsa_info, self._mode_sys, self._mode_cache = None, {}, None, {}
        st = (self.model.analysis_settings if self.model is not None else {}) or {}
        self.spectrum = D.SpectrumInput.from_dict(st.get("spectrum"))
        self.n_modes = int((st.get("modal") or {}).get("n_modes", 30))

    # ---- models --------------------------------------------------------------------------------------------
    def new_bridge(self, dimension="3D", wind=True, params=None):
        from .bridge_model import build_bridge, add_bridge_cases
        t = time.perf_counter()
        self.model = build_bridge(dimension, self.catalog, params)
        add_bridge_cases(self.model, params, wind=dict(V=45.0) if (wind and dimension == "3D") else None)
        C.build_combinations(self.model, methods=("LRFD", "ASD"), service=True)
        self._reset_results()
        self.path = None
        self.log(f"Golden Gate Bridge {dimension} model built: {len(self.model.nodes)} nodes, {len(self.model.members)} members, "
                 f"{len(self.model.cases)} load cases, {len(self.model.combinations)} combinations ({time.perf_counter() - t:.1f} s)")
        return self.model

    def new_demo_building(self):
        from .examples import build_demo_building
        from . import nscp2015 as N
        m = build_demo_building(self.catalog)
        for c in N.make_wind_cases(m, N.WindInput(V=50.0, exposure="B"), 100):
            m.add_case(c)
        for c in N.make_seismic_cases(m, N.SeismicInput(Z=0.4, soil="SD"), 200):
            m.add_case(c)
        C.build_combinations(m, methods=("LRFD", "ASD"), service=True)
        self.model = m
        self._reset_results()
        self.path = None
        self.log(f"Demo building built: {len(m.nodes)} nodes, {len(m.members)} members, {len(m.cases)} cases")
        return m

    def set_dimension(self, dim):
        """Bridge models are rebuilt in the requested mode; other models only flip the solver flag (nodes must suit it)."""
        if self.model is None:
            return
        if getattr(self.model, "bridge", None) is not None:
            self.new_bridge(dim)
        else:
            self.model.set_dimension(dim)
            self._reset_results()
            self.log(f"dimension set to {dim}")

    def open_model(self, path):
        self.model = Model3D.load(path)
        self._reset_results()
        self.path = path
        if not self.model.combinations:
            C.build_combinations(self.model)
        self.log(f"opened {path}: {len(self.model.nodes)} nodes, {len(self.model.members)} members")
        return self.model

    def save_model(self, path=None):
        path = path or self.path
        if not path:
            raise ValueError("no file name")
        self.model.save(path)
        self.path = path
        self.log(f"model saved to {path}")
        return path

    def autosave(self, folder=None):
        folder = folder or os.path.join(ROOT, "backups")
        os.makedirs(folder, exist_ok=True)
        name = "".join(c if c.isalnum() else "_" for c in self.model.name)[:40]
        path = os.path.join(folder, f"{name}_{datetime.datetime.now():%Y%m%d_%H%M%S}.json")
        self.model.save(path)
        self.log(f"backup written: {path}")
        return path

    @staticmethod
    def list_backups(folder=None):
        folder = folder or os.path.join(ROOT, "backups")
        if not os.path.isdir(folder):
            return []
        return sorted((os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(".json")), reverse=True)

    def save_session(self, path):
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("model.json", json.dumps(self.model.to_dict()))
            z.writestr("meta.json", json.dumps({"method": self.method, "saved": datetime.datetime.now().isoformat(),
                                                "revision": self.model.revision, "solved": not self.is_stale() and bool(self.case_results)}))
            z.writestr("results.pkl", pickle.dumps({"case": self.case_results, "combo": self.combo_results, "table": self.combo_table,
                                                    "method_of": self.method_of, "checks": self.checks, "modal": self.modal, "rsa": self.rsa_info}))
        self.log(f"session saved to {path}")
        return path

    def load_session(self, path):
        with zipfile.ZipFile(path) as z:
            self.model = Model3D.from_dict(json.loads(z.read("model.json")))
            meta = json.loads(z.read("meta.json"))
            self._reset_results()
            if meta.get("solved"):                                   # only trust results that belong to this model state
                r = pickle.loads(z.read("results.pkl"))
                self.case_results, self.combo_results, self.combo_table = r["case"], r["combo"], r["table"]
                self.method_of, self.checks = r["method_of"], r["checks"]
                self.modal, self.rsa_info = r.get("modal"), r.get("rsa", {})
                if self.modal is not None:
                    self.modal.model_revision = self.model.revision
                self.solved_revision = self.checked_revision = self.model.revision
                for res in list(self.case_results.values()) + list(self.combo_results.values()):
                    res.model_revision = self.model.revision
            self.method = meta.get("method", "LRFD")
        self.path = path
        self.log(f"session opened: {path}")
        return self.model

    # ---- analysis -----------------------------------------------------------------------------------------------
    def solve(self, progress=None, n_stations=21, only_cases=None):
        """Solve all ENABLED load cases and all combinations (or only `only_cases`, no combinations).
        Results are computed into local variables and stored only if everything succeeded: a failed solve keeps the model,
        the loads and the previous results untouched."""
        if self.model is None:
            raise ModelError("no model")
        if not any(c.enabled for c in self.model.cases.values()):
            raise ModelError("no enabled load case: create or enable a load case first")
        t = time.perf_counter()
        self.log("solving ..." if only_cases else "solving all enabled load cases ...")
        self.last_error = None
        try:
            case_results = C.run_cases(self.model, n_stations, case_ids=list(only_cases) if only_cases else None, progress=progress)
            modal_new, rsa_new = self.modal, self.rsa_info
            spec_cases = [] if only_cases else [c for c in self.model.cases.values() if c.spectrum and c.enabled]
            if spec_cases:
                if progress:
                    progress(len(case_results), len(case_results) + 1, "modal analysis and response spectrum")
                modal_new = self.modal if not self.modal_stale() else D.modal_analysis(self.model, self.n_modes, self._mass_source())
                self._log_modal(modal_new)
                dirs = sorted({c.spectrum["direction"] for c in spec_cases}, key="XYZ".index)
                res, rsa_new = D.response_spectrum(self.model, modal_new, self.spectrum, dirs, stations=station_map(self.model, n_stations))
                for c in spec_cases:
                    case_results[c.id] = res[(c.spectrum["direction"], int(c.spectrum["sign"]))]
                for d_, i_ in rsa_new.items():
                    self.log(f"RSA {d_}: {i_.n_modes} mode(s), CQC, damping {self.spectrum.damping:.0%}, {100 * i_.mass_ratio:.1f}% of the mass, "
                             f"{'scaled' if i_.scale_factor != 1.0 else 'unscaled'} base shear {i_.base_shear:,.2f} kN")
            combo_results, table = ({}, []) if only_cases else C.run_combinations(self.model, case_results)
        except Exception as e:                                       # ModelError (unstable / invalid) or numerical failure
            self.last_error = f"{type(e).__name__}: {e}"
            self.log(self.last_error, "ERROR")
            raise
        self.case_results, self.combo_results, self.combo_table = case_results, combo_results, table
        if not only_cases:
            if modal_new is not self.modal:
                self._mode_sys, self._mode_cache = None, {}
            self.modal, self.rsa_info = modal_new, rsa_new
        self.method_of = {t_["label"]: t_["method"] for t_ in table}
        self.solved_revision = self.model.revision
        self.checks, self.checked_revision = {}, None
        warns = sorted({w for r in case_results.values() for w in r.warnings})
        self.timings["solve"] = time.perf_counter() - t
        self.log(f"solved {len(case_results)} cases and {len(combo_results)} combinations in {self.timings['solve']:.1f} s")
        for w in warns:
            self.log(w, "WARNING")
        notes = []
        for r in case_results.values():
            for n in r.notes:
                if n not in notes:
                    notes.append(n)
        for n in notes:
            self.log(n)
        return self.case_results

    def run_checks(self, method=None, groups=None):
        if not self.combo_results:
            raise ModelError("solve first (no results)")
        self.method = method or self.method
        t = time.perf_counter()
        self.checks = CC.check_all(self.model, self.combo_results, self.method, method_of=self.method_of, groups=groups)
        self.checked_revision = self.model.revision
        s = CC.summary(self.checks)
        self.timings["check"] = time.perf_counter() - t
        self.log(f"code check ({self.method}, AISC 360-10 / NSCP 2015): {s['checked']} members checked, {s['pass']} pass, "
                 f"{s['fail']} fail, {s['not_checked']} not checked, max unity {s['max_unity']:.2f} ({self.timings['check']:.1f} s)")
        return self.checks

    def check_member(self, mid, method=None):
        if not self.combo_results:
            raise ModelError("solve first (no results)")
        mc = CC.check_member(self.model, mid, self.combo_results, method or self.method, method_of=self.method_of)
        self.checks[mid] = mc
        return mc

    # ---- result access -----------------------------------------------------------------------------------------
    def result_keys(self):
        out = [(f"case:{cid}", f"Case {cid}: {self.model.cases[cid].name}") for cid in self.case_results]
        out += [(f"combo:{lbl}", lbl) for lbl in self.combo_results]
        if self.modal is not None and not self.modal_stale():
            out += [(f"mode:{k + 1}", f"Mode {k + 1}: T = {T:.4f} s, f = {f:.4f} Hz") for k, (T, f) in enumerate(zip(self.modal.period, self.modal.freq))]
        return out

    def result_for(self, key):
        if key is None:
            return None
        kind, _, val = key.partition(":")
        if kind == "mode":
            return self.mode_result(int(val))
        if kind == "case":
            return self.case_results.get(int(val))
        return self.combo_results.get(val)

    def design_unity(self):
        return {mid: c.unity for mid, c in self.checks.items() if c.supported}

    # ---- units ---------------------------------------------------------------------------------------------------
    def set_units(self, units):
        """Switch the DISPLAY units (model and solver stay in m, kN, kPa).  The derivation text of the code check is regenerated."""
        if isinstance(units, str):
            units = UnitSystem.preset(units)
        self.units = units
        CC.set_units(units)
        had = bool(self.checks)
        self.checks, self.checked_revision = {}, None
        if had and self.combo_results and not self.is_stale():
            self.run_checks(self.method)
        self.log(f"display units: {units!r}")

    # ---- loads, cases, combinations (all values in SOLVER units: kN, kN*m, kN/m, fractions of member length) -----------
    def _changed(self, msg):
        self.model.touch()
        self.checks, self.checked_revision = {}, None
        self.log(msg + (" - results are STALE, solve again" if self.case_results else ""))

    def _case(self, cid):
        if cid not in self.model.cases:
            raise ValueError(f"load case {cid} does not exist")
        return self.model.cases[cid]

    def new_case(self, name, category="D", self_weight=0.0):
        if not str(name).strip():
            raise ValueError("a load case needs a name")
        cid = max(self.model.cases, default=0) + 1
        self.model.cases[cid] = LoadCase(cid, str(name).strip(), category, "user-defined", float(self_weight), [], "user", True)
        self._changed(f"load case {cid} '{name}' ({category}) created")
        return cid

    def rename_case(self, cid, name, category=None):
        c = self._case(cid)
        if not str(name).strip():
            raise ValueError("a load case needs a name")
        c.name = str(name).strip()
        if category:
            c.category = category
        self._changed(f"load case {cid} renamed '{c.name}'")

    def set_self_weight(self, cid, factor):
        self._case(cid).self_weight_factor = float(factor)
        self._changed(f"load case {cid}: self-weight factor {factor}")

    def set_case_enabled(self, cid, on):
        self._case(cid).enabled = bool(on)
        self._changed(f"load case {cid} {'enabled' if on else 'disabled'}")

    def delete_case(self, cid):
        c = self._case(cid)
        refs = [k.name for k in self.model.combinations if f"case:{cid}" in k.factors]
        del self.model.cases[cid]
        for k in self.model.combinations:
            k.factors.pop(f"case:{cid}", None)
        self._changed(f"load case {cid} '{c.name}' deleted" + (f" (removed from combinations: {', '.join(refs)})" if refs else ""))

    def _check_node(self, n):
        if n not in self.model.nodes:
            raise ValueError(f"node {n} does not exist")

    def _check_member(self, m):
        if m not in self.model.members:
            raise ValueError(f"member {m} does not exist")

    def make_nodal_load(self, node, fx=0.0, fy=0.0, fz=0.0, mx=0.0, my=0.0, mz=0.0):
        self._check_node(int(node))
        v = [float(x) for x in (fx, fy, fz, mx, my, mz)]
        if not all(map(lambda t: t == t and abs(t) < 1e12, v)):
            raise ValueError("load values must be finite numbers")
        if self.model.dimension == "2D" and (v[2] or v[3] or v[4]):
            raise ValueError("2D model: only Fx, Fy and Mz are active (Fz, Mx, My are not allowed)")
        return NodalLoad(int(node), *v)

    def make_member_load(self, kind, member, direction="Y", magnitude=0.0, direction_factor=-1.0, coord="global", projected=False,
                         start=0.0, end=1.0, magnitude_end=None, location=0.5):
        """kind: 'udl' (uniform), 'linear' (magnitude at start -> magnitude_end at end), 'point' (magnitude at `location`).
        direction_factor = -1 means the positive magnitude acts DOWN (-Y) for direction 'Y' (gravity convention of REV4)."""
        self._check_member(int(member))
        d = str(direction)
        if coord == "global" and d.upper() not in ("X", "Y", "Z"):
            raise ValueError("global direction must be X, Y or Z")
        if coord == "local" and d.lower() not in ("x", "y", "z"):
            raise ValueError("local direction must be x, y or z")
        if self.model.dimension == "2D" and d.upper() == "Z":
            raise ValueError("2D model: direction Z is not available")
        if kind in ("udl", "linear"):
            if not (0.0 <= start < end <= 1.0):
                raise ValueError("start and end must satisfy 0 <= start < end <= 1 (fractions of the member length)")
            if kind == "linear" and magnitude_end is None:
                raise ValueError("a linearly varying load needs the end magnitude")
            return MemberDistributedLoad(int(member), d, float(magnitude), float(direction_factor), coord, bool(projected), float(start), float(end),
                                         "udl", None if kind == "udl" else float(magnitude_end))
        if kind == "point":
            if not (0.0 <= location <= 1.0):
                raise ValueError("point-load location must be between 0 and 1 (fraction of the member length)")
            return MemberPointLoad(int(member), d, float(magnitude), float(direction_factor), float(location), coord)
        raise ValueError(f"unknown member load type '{kind}'")

    def add_load(self, cid, load):
        c = self._case(cid)
        c.loads.append(load)
        self._changed(f"load added to case {cid} '{c.name}': {load.kind}")
        return len(c.loads) - 1

    def update_load(self, cid, index, load):
        c = self._case(cid)
        c.loads[index] = load
        self._changed(f"load {index} of case {cid} changed")

    def delete_load(self, cid, index):
        c = self._case(cid)
        del c.loads[index]
        self._changed(f"load {index} of case {cid} deleted")

    def add_combination(self, name, method, factors, cid=None):
        if not str(name).strip():
            raise ValueError("a combination needs a name")
        for k in factors:
            if k.startswith("case:") and int(k[5:]) not in self.model.cases:
                raise ValueError(f"{k}: load case does not exist")
            if not k.startswith("case:") and not any(c.category == k for c in self.model.cases.values()):
                raise ValueError(f"no load case has category '{k}'")
        cid = cid or max((c.id for c in self.model.combinations), default=0) + 1
        self.model.combinations.append(LoadCombination(cid, str(name).strip(), method, {k: float(v) for k, v in factors.items()}, "user-defined", False))
        self._changed(f"combination {cid} '{name}' ({method}) added")
        return cid

    def update_combination(self, cid, name=None, method=None, factors=None):
        k = next((c for c in self.model.combinations if c.id == cid), None)
        if k is None:
            raise ValueError(f"combination {cid} does not exist")
        if name:
            k.name = name
        if method:
            k.design_method = method
        if factors is not None:
            k.factors = {a: float(b) for a, b in factors.items()}
        self._changed(f"combination {cid} changed")

    def delete_combination(self, cid):
        self.model.combinations = [c for c in self.model.combinations if c.id != cid]
        self._changed(f"combination {cid} deleted")

    def regenerate_code_combinations(self, methods=("LRFD", "ASD"), service=True):
        """Replace ALL combinations by the REV4 / ASCE 7-type list (flagged UNVERIFIED against NSCP 2015)."""
        C.build_combinations(self.model, methods=methods, service=service)
        self._changed(f"{len(self.model.combinations)} basic combinations generated (UNVERIFIED against the approved NSCP 2015 copy)")

    # ---- modal analysis / response spectrum -------------------------------------------------------------------------
    def modal_stale(self):
        return self.modal is None or self.model is None or self.modal.model_revision != self.model.revision

    def _mass_source(self):
        src = ((self.model.analysis_settings or {}).get("modal") or {}).get("mass_source")
        if src:
            return {"self_weight": bool(src.get("self_weight")), "cases": {int(k): float(v) for k, v in src.get("cases", {}).items()}}
        return D.default_mass_source(self.model)

    def set_mass_source(self, cases: dict, self_weight: bool):
        for cid in cases:
            self._case(cid)
        self.model.analysis_settings.setdefault("modal", {})["mass_source"] = {"self_weight": bool(self_weight), "cases": {str(k): float(v) for k, v in cases.items()}}
        self._changed("mass source changed: " + ", ".join(f"{self.model.cases[c].name} x{f:g}" for c, f in cases.items()) + (" + self-weight" if self_weight else ""))

    def _log_modal(self, md):
        self.log(f"Mass source ({md.mass_description}): {md.mass_total:,.1f} t lumped at {md.n_mass_nodes} nodes")
        self.log(f"Modal analysis: {md.n_modes} mode(s), f1 = {md.freq[0]:.4f} Hz (T1 = {md.period[0]:.3f} s); cumulative mass "
                 + ", ".join(f"{d} {100 * md.cum_ratio[d][-1]:.1f}%" for d in "XYZ"))

    def run_modal(self, n_modes=None, progress=None):
        """Modal analysis only (no static solve).  Raises ModelError for unstable models; keeps the previous results on failure."""
        if self.model is None:
            raise ModelError("no model")
        if n_modes:
            self.n_modes = int(n_modes)
            self.model.analysis_settings.setdefault("modal", {})["n_modes"] = self.n_modes
        t = time.perf_counter()
        try:
            md = D.modal_analysis(self.model, self.n_modes, self._mass_source())
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {e}"
            self.log(self.last_error, "ERROR")
            raise
        self.modal, self._mode_sys, self._mode_cache = md, None, {}
        self._log_modal(md)
        self.timings["modal"] = time.perf_counter() - t
        return md

    def mode_result(self, k):
        if self.modal is None or not (1 <= k <= self.modal.n_modes):
            return None
        if k not in self._mode_cache:
            if self._mode_sys is None:
                self._mode_sys = D.mode_system(self.model)
            self._mode_cache[k] = D.mode_result(self.model, self.modal, k, self._mode_sys, station_map(self.model, 21))
        return self._mode_cache[k]

    def set_spectrum_input(self, spec):
        self.spectrum = spec
        self.model.analysis_settings["spectrum"] = spec.to_dict()
        self.checks, self.checked_revision = {}, None
        self.model.touch()
        self.log("response spectra changed: Solve again to update the SX/SY/SZ combinations" if self.case_results else "response spectrum input set")

    def enable_response_spectrum(self, spec=None, directions=None):
        """Create the response-spectrum cases RSX/RSY/RSZ (+ and - alternatives, category E) and the E combinations; Solve computes them."""
        if spec is not None:
            self.set_spectrum_input(spec)
        dirs = directions or (("X", "Y", "Z") if self.model.dimension == "3D" else ("X", "Y"))
        have = {(c.spectrum["direction"], c.spectrum["sign"]) for c in self.model.cases.values() if c.spectrum}
        for d in dirs:
            for sign in (1, -1):
                if (d, sign) in have:
                    continue
                cid = max(self.model.cases, default=0) + 1
                self.model.cases[cid] = LoadCase(id=cid, name=f"RS{d} ({'+' if sign > 0 else '-'})", category="E",
                                                 description=f"response spectrum {d}, CQC (UNVERIFIED NSCP spectrum)", source="dynamics", verified=False,
                                                 alternative=True, spectrum={"direction": d, "sign": sign})
        old = list(self.model.combinations)
        fresh = C.build_combinations(self.model, methods=("LRFD", "ASD"), service=False)
        names = {c.name for c in old}
        merged = old + [c for c in fresh if "E" in c.factors and c.name not in names]
        for i, c in enumerate(merged, 1):
            c.id = i
        self.model.combinations = merged
        self._changed(f"response-spectrum cases created for {', '.join(dirs)} (E category, +/- alternatives); {len(merged) - len(old)} E combinations added (UNVERIFIED factors)")

    def remove_response_spectrum(self):
        for cid in [c.id for c in self.model.cases.values() if c.spectrum]:
            self.delete_case(cid)
        self.modal, self.rsa_info = None, {}

    # ---- materials: the Excel database is the single source of truth ----------------------------------------------------
    def material_list(self):
        """[(label, category, usable)] of EVERY material of the Excel database (RISA_Materials_Library workbook).
        usable = False when the database row has no elastic modulus (e.g. the wood rows): such a material cannot be analysed."""
        db = self.catalog.materials
        out = []
        for lab, row in db.materials.items():
            E, _ = db.value(row, "E")
            out.append((lab, row["Category"], isinstance(E, (int, float)) and E > 0))
        return out

    def material_props(self, label):
        """MaterialProps read from the Excel database and converted to solver units (kPa, kN/m3)."""
        return self.catalog.material(label)

    def assign_material(self, member_ids, label, whole_group=False):
        """Assign an Excel-database material to the members (and optionally to every member of their group).
        E, G, nu, alpha, unit weight, Fy and Fu all come from the database row; section and releases are untouched; results become stale."""
        ids = [i for i in member_ids]
        if not ids:
            raise ValueError("select at least one member first")
        for i in ids:
            self._check_member(i)
        try:
            mat = self.material_props(label)                     # the Excel database row, converted to solver units
        except Exception as ex:
            raise ValueError(str(ex)) from None
        if whole_group:
            groups = {self.model.members[i].group for i in ids}
            ids = [m.id for m in self.model.members.values() if m.group in groups]
        self.model.materials[mat.label] = mat                    # same label: replaced by the database values
        for i in ids:
            self.model.members[i].material = mat.label
        used = {m.material for m in self.model.members.values()}
        for lab in [k for k in self.model.materials if k not in used]:
            del self.model.materials[lab]
        self._changed(f"material '{mat.label}' ({mat.category}) assigned to {len(ids)} member(s): E = {self.units.fmt('stress', mat.E)}, "
                      f"Fy = {self.units.fmt('stress', mat.fy)}, unit weight = {self.units.fmt('unit_weight', mat.gamma)}")
        return len(ids)
