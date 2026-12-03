"""Read-only model inspection for the bridge workbench (Phase 3.3).

Connectivity, member endpoints / lengths and a data-integrity report,
computed from plain node and member records.  Nothing here modifies, repairs,
renumbers or drops source records, and nothing imports a solver.

Data-integrity checks are NOT a structural validation: passing them does not
make the model analysis-ready (it remains GEOMETRY ONLY).

Records
    nodes:   (node_id, x, y, z)
    members: (member_id, start_node, end_node[, group, section_id, material_id])

Duplicate IDs: the first record is the one used for look-ups (the same rule
as the importer); later duplicates are reported, never silently merged.
Zero length: classified ERROR, following the importer's established rule
(bridge_importer ZERO_LENGTH_TOL_M = 1e-9, check "zero_length").
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

ZERO_LENGTH_TOL = 1.0e-9          # same tolerance as bridge_importer.importer.ZERO_LENGTH_TOL_M
UNKNOWN_UNITS = "units unknown (not stated in the source data)"


@dataclass(frozen=True)
class Finding:
    severity: str                 # "ERROR" | "WARNING" | "INFO"
    check: str                    # short check code
    kind: str                     # "node" | "member" | "dataset"
    record_id: Optional[int]      # source ID when known
    message: str
    source: str = "inspection"    # "inspection" (this module) or "importer" (recorded at load)


def _finite(v) -> bool:
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


def _is_id(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


class ModelInspector:
    """Read-only views over node / member records.  Derived data (index,
    connectivity) is cached; call refresh() if the record sources change."""

    def __init__(self, nodes: Iterable, members: Iterable, units: Optional[str] = None,
                 units_basis: Optional[str] = None, importer_issues: Sequence = ()):
        self._node_src, self._member_src = nodes, members
        self.units = units if units and str(units).upper() != "UNKNOWN" else None
        self.units_basis = units_basis
        self.importer_issues = list(importer_issues)
        self.refresh()

    # ------------------------------------------------------------ construction
    @classmethod
    def from_bridge(cls, data) -> "ModelInspector":
        """Records straight from the importer's GeometryModel (not copied or
        changed); its load-time issues are carried into the report."""
        m = data.model
        nodes = [(n.node_id, n.x, n.y, n.z) for n in m.nodes.values()]
        members = [(e.member_id, e.start_node, e.end_node, e.group, e.section_id, e.material_id)
                   for e in m.members.values()]
        conv = data.conventions or {}
        return cls(nodes, members, conv.get("length_unit"), conv.get("length_unit_basis"),
                   getattr(m, "issues", ()))

    def refresh(self) -> None:
        """Rebuild the index and connectivity cache from the record sources."""
        self._node_records = self._as_list(self._node_src)
        self._member_records = self._as_list(self._member_src)
        self._nodes: Dict[int, tuple] = {}
        self._members: Dict[int, tuple] = {}
        self._malformed: List[Finding] = []
        self._dup: List[Finding] = []
        for i, rec in enumerate(self._node_records):
            if not (isinstance(rec, (tuple, list)) and len(rec) >= 4 and _is_id(rec[0])):
                self._malformed.append(Finding("ERROR", "malformed_node_record", "node", None,
                                               f"node record #{i + 1} is malformed: {rec!r}"))
                continue
            if rec[0] in self._nodes:
                self._dup.append(Finding("ERROR", "duplicate_node_id", "node", rec[0],
                                         f"node ID {rec[0]} appears more than once "
                                         f"(record #{i + 1}); the first record is used"))
                continue
            self._nodes[rec[0]] = tuple(rec)
        for i, rec in enumerate(self._member_records):
            if not (isinstance(rec, (tuple, list)) and len(rec) >= 3 and _is_id(rec[0])):
                self._malformed.append(Finding("ERROR", "malformed_member_record", "member", None,
                                               f"member record #{i + 1} is malformed: {rec!r}"))
                continue
            if rec[0] in self._members:
                self._dup.append(Finding("ERROR", "duplicate_member_id", "member", rec[0],
                                         f"member ID {rec[0]} appears more than once "
                                         f"(record #{i + 1}); the first record is used"))
                continue
            self._members[rec[0]] = tuple(rec)
        self._conn: Dict[int, List[int]] = {nid: [] for nid in self._nodes}
        for mid, rec in self._members.items():
            for end in (rec[1], rec[2]):
                if end in self._conn and mid not in self._conn[end]:
                    self._conn[end].append(mid)
        for lst in self._conn.values():
            lst.sort()

    @staticmethod
    def _as_list(src) -> list:
        if src is None:
            return []
        try:
            return list(src)
        except TypeError:
            return [src]                       # reported as malformed

    # ------------------------------------------------------------ queries
    @property
    def units_label(self) -> str:
        if not self.units:
            return UNKNOWN_UNITS
        return f"{self.units} (source-defined: {self.units_basis})" if self.units_basis \
            else f"{self.units} (source-defined)"

    @property
    def unit_symbol(self) -> str:
        return self.units or "(units unknown)"

    def node_ids(self) -> List[int]:
        return sorted(self._nodes)

    def member_ids(self) -> List[int]:
        return sorted(self._members)

    def connectivity(self, node_id: int) -> Optional[List[int]]:
        """Member IDs that reference the node (from member endpoints), or None
        if the node is not in the data."""
        lst = self._conn.get(node_id)
        return None if lst is None else list(lst)

    def node_info(self, node_id: int) -> Optional[dict]:
        rec = self._nodes.get(node_id)
        if rec is None:
            return None
        coords = tuple(rec[1:4])
        return {"id": node_id, "coords": coords, "finite": all(_finite(c) for c in coords),
                "members": self.connectivity(node_id)}

    def _endpoint(self, node_id) -> dict:
        rec = self._nodes.get(node_id) if _is_id(node_id) else None
        if rec is None:
            return {"id": node_id, "coords": None, "status": "missing",
                    "text": f"node {node_id} not found in the node data"}
        coords = tuple(rec[1:4])
        if not all(_finite(c) for c in coords):
            return {"id": node_id, "coords": coords, "status": "non-finite",
                    "text": f"node {node_id} has non-finite coordinates"}
        return {"id": node_id, "coords": tuple(float(c) for c in coords), "status": "ok", "text": ""}

    def member_info(self, member_id: int) -> Optional[dict]:
        rec = self._members.get(member_id)
        if rec is None:
            return None
        start, end = self._endpoint(rec[1]), self._endpoint(rec[2])
        length, status = None, ""
        if start["status"] == "ok" and end["status"] == "ok":
            length = math.dist(start["coords"], end["coords"])     # unrounded source values
            if length <= ZERO_LENGTH_TOL:
                status = "zero length"
        else:
            bad = start if start["status"] != "ok" else end
            status = f"not computed: {bad['text']}"
        pad = list(rec) + [None] * (6 - len(rec))
        return {"id": member_id, "group": pad[3], "start": start, "end": end,
                "length": length, "length_status": status,
                "section": pad[4] if pad[4] is not None else "UNASSIGNED",
                "material": pad[5] if pad[5] is not None else "UNASSIGNED"}

    # ------------------------------------------------------------ integrity
    def integrity(self) -> List[Finding]:
        out: List[Finding] = []
        if not self._node_records:
            out.append(Finding("WARNING", "empty_nodes", "dataset", None, "the dataset has no node records"))
        if not self._member_records:
            out.append(Finding("WARNING", "empty_members", "dataset", None, "the dataset has no member records"))
        out += self._malformed + self._dup
        for nid, rec in sorted(self._nodes.items()):
            bad = [a for a, v in zip("XYZ", rec[1:4]) if not _finite(v)]
            if bad:
                out.append(Finding("ERROR", "non_finite_node", "node", nid,
                                   f"node {nid} has non-finite {'/'.join(bad)} coordinate(s): {rec[1:4]!r}"))
        for mid in sorted(self._members):
            info = self.member_info(mid)
            for which in ("start", "end"):
                e = info[which]
                if e["status"] == "missing":
                    out.append(Finding("ERROR", "unresolved_endpoint", "member", mid,
                                       f"member {mid} {which} node {e['id']} does not resolve"))
                elif e["status"] == "non-finite":
                    out.append(Finding("ERROR", "non_finite_endpoint", "member", mid,
                                       f"member {mid} {which} node {e['id']} has non-finite coordinates"))
            if info["length"] is not None and info["length"] <= ZERO_LENGTH_TOL:
                out.append(Finding("ERROR", "zero_length", "member", mid,
                                   f"member {mid} has zero length ({info['length']:.3e}; nodes "
                                   f"{info['start']['id']}, {info['end']['id']}); ERROR per the "
                                   f"importer's established rule"))
        for i in self.importer_issues:
            out.append(Finding(getattr(i, "severity", "INFO"), getattr(i, "check", "importer"),
                               "dataset", None, getattr(i, "message", str(i)), source="importer"))
        return out

    def counts(self, findings: Optional[List[Finding]] = None) -> Dict[str, int]:
        f = self.integrity() if findings is None else findings
        return {s: sum(1 for x in f if x.severity == s) for s in ("ERROR", "WARNING", "INFO")}
