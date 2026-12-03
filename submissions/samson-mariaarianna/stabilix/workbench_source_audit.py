"""Read-only audit of the original bridge source files (Phase 3.4).

Reads nodes.csv / members.csv / model_metadata.json from the folder the
importer recorded (GeometryModel.source_dir), checks every raw row, and
compares the source records with the model currently loaded.  Files are only
opened for reading; nothing is rewritten, repaired, renumbered or reloaded,
and the importer's functions are not called (its documented rules are
mirrored and its constants read).

Importer rules mirrored (bridge_importer/importer.py, read-only reference):
  * CSV read as UTF-8 (BOM allowed) with csv.DictReader; header line = 1.
  * An ID must be a finite whole number; a coordinate a finite number.
  * Rows with an invalid ID / coordinate / endpoint are skipped at load; of
    rows with the same ID, the FIRST valid one is loaded, later ones skipped.
  * ERROR: unresolved endpoint, self-loop, zero length (<= ZERO_LENGTH_TOL_M),
    duplicate member pair, isolated node.  WARNING: coincident nodes, absent
    optional member columns.
The audit reports every occurrence of a duplicate and does not assume the
first record is the correct one.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:                                            # constants only; no importer code is run
    from bridge_importer.importer import (MEMBER_COLUMNS, MEMBER_OPTIONAL_COLUMNS, NODE_COLUMNS,
                                          ZERO_LENGTH_TOL_M)
except Exception:  # noqa: BLE001 - documented values as a fallback
    NODE_COLUMNS = ("node_id", "x_m", "y_m", "z_m")
    MEMBER_COLUMNS = ("member_id", "start_node", "end_node")
    MEMBER_OPTIONAL_COLUMNS = ("group", "section_id", "material_id")
    ZERO_LENGTH_TOL_M = 1.0e-9

NODES_FILE, MEMBERS_FILE, META_FILE = "nodes.csv", "members.csv", "model_metadata.json"

SOURCE, COMPARISON = "Source file", "Comparison"


@dataclass(frozen=True)
class AuditFinding:
    dataset: str                  # SOURCE or COMPARISON
    severity: str                 # ERROR / WARNING / INFO
    check: str
    file: str                     # source file name ("" if not file-specific)
    line: Optional[int]           # physical line in the file (header = 1)
    kind: str                     # "node" / "member" / "file"
    record_id: Optional[int]
    message: str


@dataclass
class AuditResult:
    source_dir: str
    finished_at: str
    findings: List[AuditFinding] = field(default_factory=list)
    counts: Dict[str, Dict[str, int]] = field(default_factory=dict)
    files: Dict[str, str] = field(default_factory=dict)     # file -> "read" / reason
    stale: Optional[bool] = None                              # None = could not be determined

    def by_dataset(self, dataset: str) -> List[AuditFinding]:
        return [f for f in self.findings if f.dataset == dataset]

    def severity_counts(self, dataset: str) -> Dict[str, int]:
        f = self.by_dataset(dataset)
        return {s: sum(1 for x in f if x.severity == s) for s in ("ERROR", "WARNING", "INFO")}


# ------------------------------------------------------------------ parsing (importer rules)
def _int_id(text) -> Tuple[Optional[int], str]:
    t = "" if text is None else str(text).strip()
    if t == "":
        return None, "missing"
    try:
        x = float(t)
    except ValueError:
        return None, f"'{t}' is not a number"
    if not math.isfinite(x) or x != int(x):
        return None, f"'{t}' is not an integer ID"
    return int(x), ""


def _coord(text) -> Tuple[Optional[float], str, str]:
    """(value, problem, check)"""
    t = "" if text is None else str(text).strip()
    if t == "":
        return None, "missing", "missing_field"
    try:
        x = float(t)
    except ValueError:
        return None, f"'{t}' is not numeric", "invalid_number"
    if not math.isfinite(x):
        return None, f"'{t}' is not finite", "non_finite_coordinate"
    return x, "", ""


def _clean(v) -> Optional[str]:
    return None if v is None else str(v).strip()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_rows(path: Path, out: List[AuditFinding], status: Dict[str, str]):
    """(header, [(line, row_dict)]) or None if the file cannot be audited."""
    name = path.name
    if not path.exists():
        out.append(AuditFinding(SOURCE, "ERROR", "file_missing", name, None, "file", None,
                                f"{name} not found at {path}"))
        status[name] = "missing"
        return None
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            rows = []
            for row in reader:
                rows.append((reader.line_num, row))
            header = [c.strip() for c in (reader.fieldnames or [])]
    except UnicodeDecodeError as exc:
        out.append(AuditFinding(SOURCE, "ERROR", "file_unreadable", name, None, "file", None,
                                f"{name} is not valid UTF-8 text ({exc.reason} at byte {exc.start})"))
        status[name] = "invalid encoding"
        return None
    except csv.Error as exc:
        out.append(AuditFinding(SOURCE, "ERROR", "malformed_csv", name, None, "file", None,
                                f"{name} could not be parsed as CSV: {exc}"))
        status[name] = "malformed CSV"
        return None
    except OSError as exc:
        out.append(AuditFinding(SOURCE, "ERROR", "file_unreadable", name, None, "file", None,
                                f"{name} could not be opened: {exc.strerror or exc}"))
        status[name] = "unreadable"
        return None
    if not header:
        out.append(AuditFinding(SOURCE, "ERROR", "empty_file", name, None, "file", None,
                                f"{name} is empty (no header row)"))
        status[name] = "empty"
        return None
    status[name] = "read"
    return header, rows


def _row_shape(name, line, row, ncols, out) -> bool:
    extra = row.get(None)
    missing = [k for k, v in row.items() if k is not None and v is None]
    if extra or missing:
        n = ncols + (len(extra) if extra else 0) - len(missing)
        out.append(AuditFinding(SOURCE, "ERROR", "malformed_row", name, line, "file", None,
                                f"{name} line {line}: {n} fields, header has {ncols}"))
        return False
    return True


# ------------------------------------------------------------------ audit
def audit_source(source_dir, loaded_nodes: Optional[Dict[int, tuple]] = None,
                 loaded_members: Optional[Dict[int, tuple]] = None,
                 load_hashes: Optional[Dict[str, str]] = None) -> AuditResult:
    """loaded_nodes: {id: (x, y, z)}; loaded_members: {id: (start, end, group,
    section, material)}; load_hashes: {file: sha256} recorded at model load."""
    out: List[AuditFinding] = []
    status: Dict[str, str] = {}
    src = Path(source_dir) if source_dir else None
    result = AuditResult(str(src) if src else "", time.strftime("%H:%M:%S"))
    if src is None or not src.is_dir():
        out.append(AuditFinding(SOURCE, "ERROR", "source_dir_missing", "", None, "file", None,
                                f"source folder not found: {src}"))
        result.findings, result.files = out, status
        return result

    # ---------------- nodes.csv
    node_rows = _read_rows(src / NODES_FILE, out, status)
    node_occ: Dict[int, List[Tuple[int, Optional[tuple]]]] = {}   # id -> [(line, coords or None)]
    expected_nodes: Dict[int, Tuple[int, tuple]] = {}             # importer: first fully valid row
    n_rows = 0
    if node_rows:
        header, rows = node_rows
        n_rows = len(rows)
        miss = [c for c in NODE_COLUMNS if c not in header]
        if miss:
            out.append(AuditFinding(SOURCE, "ERROR", "missing_columns", NODES_FILE, 1, "file", None,
                                    f"{NODES_FILE} header lacks required column(s) {miss}"))
        elif not rows:
            out.append(AuditFinding(SOURCE, "ERROR", "no_records", NODES_FILE, None, "file", None,
                                    f"{NODES_FILE} has a header but no data rows"))
        else:
            for line, row in rows:
                if not _row_shape(NODES_FILE, line, row, len(header), out):
                    continue
                row = {(k or "").strip(): v for k, v in row.items()}
                nid, why = _int_id(row.get("node_id"))
                if nid is None:
                    out.append(AuditFinding(SOURCE, "ERROR", "missing_field" if why == "missing"
                                            else "invalid_id", NODES_FILE, line, "node", None,
                                            f"line {line}: node_id {why}"))
                    continue
                coords, ok = [], True
                for c in ("x_m", "y_m", "z_m"):
                    v, why, check = _coord(row.get(c))
                    if v is None:
                        ok = False
                        out.append(AuditFinding(SOURCE, "ERROR", check, NODES_FILE, line, "node", nid,
                                                f"line {line}: node {nid} {c} {why}"))
                    coords.append(v)
                node_occ.setdefault(nid, []).append((line, tuple(coords) if ok else None))
                if ok and nid not in expected_nodes:
                    expected_nodes[nid] = (line, tuple(coords))
            for nid, occ in node_occ.items():
                if len(occ) > 1:
                    _dup(out, NODES_FILE, "node", nid, occ, expected_nodes.get(nid, (None,))[0])

    # ---------------- members.csv
    mem_rows = _read_rows(src / MEMBERS_FILE, out, status)
    mem_occ: Dict[int, List[Tuple[int, Optional[tuple]]]] = {}
    expected_members: Dict[int, Tuple[int, tuple]] = {}
    m_rows = 0
    if mem_rows:
        header, rows = mem_rows
        m_rows = len(rows)
        miss = [c for c in MEMBER_COLUMNS if c not in header]
        absent = [c for c in MEMBER_OPTIONAL_COLUMNS if c not in header]
        if miss:
            out.append(AuditFinding(SOURCE, "ERROR", "missing_columns", MEMBERS_FILE, 1, "file", None,
                                    f"{MEMBERS_FILE} header lacks required column(s) {miss}"))
        else:
            if absent:
                out.append(AuditFinding(SOURCE, "WARNING", "member_optional_columns", MEMBERS_FILE, 1,
                                        "file", None, f"{MEMBERS_FILE} has no {absent} column(s); "
                                        f"the importer keeps them as None"))
            if not rows:
                out.append(AuditFinding(SOURCE, "ERROR", "no_records", MEMBERS_FILE, None, "file", None,
                                        f"{MEMBERS_FILE} has a header but no data rows"))
            for line, row in rows:
                if not _row_shape(MEMBERS_FILE, line, row, len(header), out):
                    continue
                row = {(k or "").strip(): v for k, v in row.items()}
                ids, ok = {}, True
                for c in ("member_id", "start_node", "end_node"):
                    v, why = _int_id(row.get(c))
                    ids[c] = v
                    if v is None:
                        ok = False
                        out.append(AuditFinding(SOURCE, "ERROR", "missing_field" if why == "missing"
                                                else "invalid_id", MEMBERS_FILE, line, "member",
                                                ids.get("member_id"), f"line {line}: {c} {why}"))
                mid = ids["member_id"]
                if mid is None:
                    continue
                vals = (ids["start_node"], ids["end_node"], _clean(row.get("group")),
                        _clean(row.get("section_id")), _clean(row.get("material_id")))
                mem_occ.setdefault(mid, []).append((line, vals if ok else None))
                if ok and mid not in expected_members:
                    expected_members[mid] = (line, vals)
            for mid, occ in mem_occ.items():
                if len(occ) > 1:
                    _dup(out, MEMBERS_FILE, "member", mid, occ, expected_members.get(mid, (None,))[0])
            # rules applied by the importer after loading (on the records it keeps)
            src_node_ids = set(node_occ) if node_rows else None
            pairs: Dict[Tuple[int, int], List[int]] = {}
            degree = {n: 0 for n in expected_nodes}
            for mid, (line, (a, b, *_)) in expected_members.items():
                if src_node_ids is not None:
                    bad = [n for n in (a, b) if n not in src_node_ids]
                    if bad:
                        out.append(AuditFinding(SOURCE, "ERROR", "unresolved_endpoint", MEMBERS_FILE,
                                                line, "member", mid, f"line {line}: member {mid} "
                                                f"references node(s) {bad} not present in {NODES_FILE}"))
                        continue
                if a == b:
                    out.append(AuditFinding(SOURCE, "ERROR", "self_loop", MEMBERS_FILE, line, "member", mid,
                                            f"line {line}: member {mid} starts and ends at node {a}"))
                    continue
                if a in expected_nodes and b in expected_nodes:
                    L = math.dist(expected_nodes[a][1], expected_nodes[b][1])
                    if L <= ZERO_LENGTH_TOL_M:
                        out.append(AuditFinding(SOURCE, "ERROR", "zero_length", MEMBERS_FILE, line,
                                                "member", mid, f"line {line}: member {mid} has length "
                                                f"{L:.3e} (nodes {a}, {b}; importer tolerance "
                                                f"{ZERO_LENGTH_TOL_M:g})"))
                    pairs.setdefault(tuple(sorted((a, b))), []).append(mid)
                    degree[a] += 1
                    degree[b] += 1
            for (a, b), mids in pairs.items():
                if len(mids) > 1:
                    for mid in mids:
                        out.append(AuditFinding(SOURCE, "ERROR", "duplicate_member", MEMBERS_FILE,
                                                expected_members[mid][0], "member", mid,
                                                f"members {mids} all connect nodes {a} and {b}"))
            if node_rows:
                for nid, d in sorted(degree.items()):
                    if d == 0:
                        out.append(AuditFinding(SOURCE, "ERROR", "isolated_node", NODES_FILE,
                                                expected_nodes[nid][0], "node", nid,
                                                f"line {expected_nodes[nid][0]}: node {nid} is not used "
                                                f"by any member"))
    # coincident nodes (importer: WARNING, not merged)
    by_pos: Dict[tuple, List[int]] = {}
    for nid, (line, c) in expected_nodes.items():
        by_pos.setdefault(tuple(round(v, 9) for v in c), []).append(nid)
    for ids in by_pos.values():
        if len(ids) > 1:
            out.append(AuditFinding(SOURCE, "WARNING", "coincident_nodes", NODES_FILE, None, "node",
                                    ids[0], f"nodes {ids} share the same coordinates (not merged)"))

    # ---------------- metadata
    meta = src / META_FILE
    if meta.exists():
        try:
            with meta.open("r", encoding="utf-8") as fh:
                units = json.load(fh).get("units")
            status[META_FILE] = "read"
            out.append(AuditFinding(SOURCE, "INFO" if units else "WARNING", "metadata_units", META_FILE,
                                    None, "file", None, f"units = {units!r}" if units else
                                    "no 'units' entry: lengths have unknown units"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, AttributeError) as exc:
            status[META_FILE] = "unreadable"
            out.append(AuditFinding(SOURCE, "ERROR", "file_unreadable", META_FILE, None, "file", None,
                                    f"{META_FILE} could not be read as JSON: {exc}"))
    else:
        status[META_FILE] = "missing (optional)"
        out.append(AuditFinding(SOURCE, "WARNING", "file_missing", META_FILE, None, "file", None,
                                f"{META_FILE} not found (optional; units unknown)"))

    for name in (NODES_FILE, MEMBERS_FILE):
        if status.get(name) == "read":
            n = n_rows if name == NODES_FILE else m_rows
            out.append(AuditFinding(SOURCE, "INFO", "file_read", name, None, "file", None,
                                    f"{name}: {n} data row(s) read from {src / name}"))

    # ---------------- staleness (load-time hashes recorded by the importer)
    if load_hashes is not None:
        changed, checked = [], []
        for name in (NODES_FILE, MEMBERS_FILE, META_FILE):
            p = src / name
            if name in load_hashes and p.is_file():
                checked.append(name)
                try:
                    if _sha256(p) != load_hashes[name]:
                        changed.append(name)
                except OSError:
                    pass
            elif name in load_hashes and not p.is_file():
                changed.append(name)
        result.stale = bool(changed) if checked or changed else None
        if changed:
            out.append(AuditFinding(COMPARISON, "WARNING", "source_changed_since_load", "", None, "file",
                                    None, f"{', '.join(changed)} changed since the model was loaded; "
                                    f"discrepancies may reflect a stale loaded model (not reloaded "
                                    f"automatically — use File > Reload Data)"))

    # ---------------- comparison with the loaded model
    counts: Dict[str, Dict[str, int]] = {}
    for kind, fname, occ, expected, loaded, ok in (
            ("node", NODES_FILE, node_occ, expected_nodes, loaded_nodes, bool(node_rows)),
            ("member", MEMBERS_FILE, mem_occ, expected_members, loaded_members, bool(mem_rows))):
        if loaded is None:
            continue
        if not ok:
            out.append(AuditFinding(COMPARISON, "INFO", "comparison_unavailable", fname, None, "file", None,
                                    f"{kind} comparison not possible: {fname} could not be audited"))
            counts[kind] = {"loaded": len(loaded)}
            continue
        rows_total = n_rows if kind == "node" else m_rows
        src_ids, exp_ids, ld_ids = set(occ), set(expected), set(loaded)
        dups = {i for i, o in occ.items() if len(o) > 1}
        skipped = rows_total - len(expected)
        for i in sorted(src_ids - ld_ids):
            out.append(AuditFinding(COMPARISON, "ERROR" if i in exp_ids else "WARNING",
                                    "source_id_not_loaded", fname, occ[i][0][0], kind, i,
                                    f"{kind} {i} is in {fname} (line {occ[i][0][0]}) but not in the loaded model"
                                    + ("" if i in exp_ids else " (its rows are invalid, so the importer "
                                       "rule skips it)")))
        for i in sorted(ld_ids - src_ids):
            out.append(AuditFinding(COMPARISON, "ERROR", "loaded_id_not_in_source", fname, None, kind, i,
                                    f"{kind} {i} is in the loaded model but not in {fname}"))
        mism = 0
        for i in sorted(exp_ids & ld_ids):
            line, sv = expected[i]
            lv = tuple(loaded[i])
            same = (all(a == b for a, b in zip(sv, lv)) if kind == "node"
                    else tuple(sv) == lv[:len(sv)])
            if not same:
                mism += 1
                out.append(AuditFinding(COMPARISON, "ERROR", "value_mismatch", fname, line, kind, i,
                                        f"{kind} {i}: {fname} line {line} has {sv}, loaded model has {lv}"))
        for i in sorted(dups & ld_ids):
            lines = [ln for ln, _ in occ[i]]
            out.append(AuditFinding(COMPARISON, "WARNING", "duplicate_resolved_at_load", fname, lines[0], kind,
                                    i, f"{kind} {i}: {len(lines)} source rows (lines {lines}); the loaded "
                                    f"model holds the values of line {expected[i][0] if i in expected else '?'} "
                                    f"(importer: first valid row) — the other rows were not loaded"))
        counts[kind] = {"source_rows": rows_total, "source_ids": len(src_ids), "duplicate_ids": len(dups),
                        "rows_not_loaded": skipped, "loaded": len(ld_ids), "in_both": len(src_ids & ld_ids),
                        "source_only": len(src_ids - ld_ids), "loaded_only": len(ld_ids - src_ids),
                        "value_mismatches": mism}
        exact = not (src_ids ^ ld_ids) and mism == 0 and skipped == 0
        out.append(AuditFinding(COMPARISON, "INFO", "comparison_summary", fname, None, "file", None,
                                f"{kind}s: {rows_total} source rows, {len(ld_ids)} loaded, "
                                f"{len(src_ids & ld_ids)} IDs in both; "
                                + ("IDs and values match exactly" if exact else
                                   f"{len(src_ids - ld_ids)} source-only, {len(ld_ids - src_ids)} loaded-only, "
                                   f"{mism} value mismatches, {skipped} rows not loaded")))
    result.findings, result.counts, result.files = out, counts, status
    return result


def _dup(out, fname, kind, rid, occ, kept_line):
    lines = [ln for ln, _ in occ]
    values = {v for _, v in occ if v is not None}
    detail = ("identical values" if len(values) <= 1 and all(v is not None for _, v in occ)
              else "conflicting or invalid values")
    for ln, v in occ:
        out.append(AuditFinding(SOURCE, "ERROR", f"duplicate_{kind}_id", fname, ln, kind, rid,
                                f"{kind} ID {rid} occurs {len(lines)} times (lines {lines}; {detail}). "
                                f"This is line {ln}" + (f"; the importer loads line {kept_line} only"
                                                       if kept_line else "; no valid occurrence to load")
                                + " — this audit does not assume that row is correct"))


def loaded_from_bridge(data) -> Tuple[Dict[int, tuple], Dict[int, tuple], Dict[str, str], str]:
    """(nodes, members, load-time hashes, source_dir) from the loaded model;
    read-only views built from the importer's records."""
    m = data.model
    nodes = {n.node_id: (n.x, n.y, n.z) for n in m.nodes.values()}
    members = {e.member_id: (e.start_node, e.end_node, e.group, e.section_id, e.material_id)
               for e in m.members.values()}
    return nodes, members, dict(getattr(m, "source_hashes_before", {}) or {}), str(m.source_dir)
