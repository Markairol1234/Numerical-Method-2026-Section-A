"""Geometry fingerprint (SHA-256) for analysis inputs and results (2026-11-06).

Identifies the exact geometry an analysis was run on, so a results file can only be
shown on the same geometry.  Used by workbench_analysis_runner (written into
`inputs.geometry_digest`) and by workbench_results_file (recomputed from the loaded
geometry).  Standard library only; no solver, no Qt.

Algorithm (scheme "bridge-geometry-digest/1")
  digest = SHA-256 of the canonical text below, encoded as UTF-8 (the text is pure
  ASCII), written as 64 lowercase hexadecimal characters.

Canonical text: lines separated by a single LF ("\\n"), including after the last line;
fields separated by a single TAB ("\\t"); no other whitespace.
    bridge-geometry-digest/1
    frame<TAB><frame name>                          e.g. frame	BRIDGE_ZUP
    nodes<TAB><count>
    N<TAB><id><TAB><x><TAB><y><TAB><z>              one per node, ascending node ID
    members<TAB><count>
    M<TAB><id><TAB><start><TAB><end><TAB><group>    one per member, ascending member ID

  - IDs and counts: base-10 integers, no sign for non-negative values, no leading zeros
    (Python str(int)).  Booleans are rejected.
  - Coordinates: float.hex() of the IEEE-754 double, e.g. 16.0 -> 0x1.0000000000000p+4.
    Exact (no rounding) and a fixed, documented format.  Integers are converted to float
    first (16 and 16.0 give the same text).  NaN and infinities are rejected.
  - Negative zero: -0.0 is normalised to 0.0 before formatting (it is the same point;
    a source written "-0" must not change the identity).
  - Member group: JSON string encoding with ASCII escapes (json.dumps(group,
    ensure_ascii=True)), so any text is quoted and unambiguous (a TAB, LF or quote inside
    a name cannot be confused with a delimiter); a missing group (None) is written null.
  - Member start / end node order is kept (it defines the member's direction).
  - Sorting by ID makes the digest independent of row order in the source.
  - Members must refer to nodes that are present; the frame name must be non-empty text
    without TAB or LF.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import List, Mapping, Optional, Sequence

SCHEME = "bridge-geometry-digest/1"
BRIDGE_FRAME = "BRIDGE_ZUP"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class DigestError(ValueError):
    """The geometry cannot be fingerprinted (invalid IDs, coordinates or references)."""


def _int(v, what: str) -> int:
    if not isinstance(v, int) or isinstance(v, bool):
        raise DigestError(f"{what} must be an integer, got {v!r}")
    return v


def _coord(v, what: str) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise DigestError(f"{what} must be a number, got {v!r}")
    f = float(v)
    if not math.isfinite(f):
        raise DigestError(f"{what} must be finite, got {v!r}")
    if f == 0.0:
        f = 0.0                                            # -0.0 -> 0.0
    return f.hex()


def canonical_lines(nodes: Mapping[int, Sequence[float]], members: Mapping[int, Sequence[int]],
                    groups: Mapping[int, Optional[str]], frame: str = BRIDGE_FRAME) -> List[str]:
    """The canonical lines (without the final LF), see the module docstring."""
    if not (isinstance(frame, str) and frame and "\t" not in frame and "\n" not in frame
            and "\r" not in frame):
        raise DigestError(f"frame must be non-empty text without TAB / line breaks, got {frame!r}")
    out = [SCHEME, f"frame\t{frame}", f"nodes\t{len(nodes)}"]
    for nid in sorted(nodes, key=lambda k: _int(k, "node ID")):
        p = nodes[nid]
        if not (isinstance(p, (list, tuple)) and len(p) == 3):
            raise DigestError(f"node {nid}: coordinates must be (x, y, z)")
        out.append("N\t" + "\t".join([str(nid)] + [_coord(c, f"node {nid} coordinate") for c in p]))
    out.append(f"members\t{len(members)}")
    for mid in sorted(members, key=lambda k: _int(k, "member ID")):
        ends = members[mid]
        if not (isinstance(ends, (list, tuple)) and len(ends) == 2):
            raise DigestError(f"member {mid}: ends must be (start, end)")
        i, j = (_int(e, f"member {mid} end node") for e in ends)
        if i not in nodes or j not in nodes:
            raise DigestError(f"member {mid} refers to a missing node ({i}, {j})")
        g = groups.get(mid) if groups is not None else None
        if g is not None and not isinstance(g, str):
            raise DigestError(f"member {mid}: group must be text or None, got {g!r}")
        out.append(f"M\t{mid}\t{i}\t{j}\t{json.dumps(g, ensure_ascii=True)}")
    return out


def canonical_text(nodes, members, groups, frame: str = BRIDGE_FRAME) -> str:
    return "\n".join(canonical_lines(nodes, members, groups, frame)) + "\n"


def compute(nodes: Mapping[int, Sequence[float]], members: Mapping[int, Sequence[int]],
            groups: Mapping[int, Optional[str]], frame: str = BRIDGE_FRAME) -> str:
    """SHA-256 (64 lowercase hex characters) of the canonical text."""
    return hashlib.sha256(canonical_text(nodes, members, groups, frame).encode("utf-8")).hexdigest()


def from_rows(node_rows: Mapping[int, dict], member_rows: Mapping[int, dict],
              frame: str = BRIDGE_FRAME) -> str:
    """Digest of workbench_core.BridgeData rows ({x, y, z} / {start, end, group})."""
    nodes = {n: (r["x"], r["y"], r["z"]) for n, r in node_rows.items()}
    members = {m: (r["start"], r["end"]) for m, r in member_rows.items()}
    groups = {m: r.get("group") for m, r in member_rows.items()}
    return compute(nodes, members, groups, frame)


def is_digest(value) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))
