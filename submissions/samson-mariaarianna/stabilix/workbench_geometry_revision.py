"""Sydney Harbour Bridge conceptual geometry revision R1 (2026-11-06).

Derives a `bridge-geometry/1` file and a `bridge-geometry-revision/1` manifest from the
ORIGINAL bridge source (read only, through workbench_core / the importer) and the approved
correction register (Geometry Revision Proposal R1).  The source CSVs are never written.

Approved R1 change (and nothing else)
  The 12 ARCH_WEB members that run lower chord -> upper chord through a deck node, whose
  lower part exactly duplicates a SPANDREL_POST, are retired.  Each is replaced by a new
  ARCH_WEB from the deck node to the same upper-chord node.  The SPANDREL_POST (lower
  chord -> deck node) is kept unchanged.  New IDs 853-864 are allocated from max + 1 in
  ascending order of the retired ID; retired IDs are never reused.  No node is added or
  moved.  Deck chords and floor beams already end at the deck nodes, so they connect to
  the new members without change.  The 84 DECK_PLAN_BRACE crossings and the 16
  arch-through-deck crossings stay unconnected.  Supports stay at the four source
  locations with restraint TBD.  No material, section or beta is assigned.

Every change is checked against the source before anything is produced (RevisionError).
Output is deterministic: sorted IDs, json.dumps(indent=2, ensure_ascii=True), LF line
endings, no timestamps.

Command line (writes only into geometry_revisions/ of this project)
  python -B workbench_geometry_revision.py write     create the files (refuses to change
                                                     existing files that differ)
  python -B workbench_geometry_revision.py verify    regenerate in memory, compare with
                                                     the files, run every R1 validation
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import workbench_core as core
import workbench_geometry_digest as gd

REVISION_ID = "R1"
GEOMETRY_FORMAT = "bridge-geometry/1"
MANIFEST_FORMAT = "bridge-geometry-revision/1"
FRAME = "BRIDGE_ZUP"
PROJECT_DIR = Path(__file__).resolve().parent
OUT_DIR = PROJECT_DIR / "geometry_revisions"
GEOMETRY_NAME = "sydney_harbour_bridge_R1.geometry.json"
MANIFEST_NAME = "sydney_harbour_bridge_R1.manifest.json"
PROPOSAL_DATE = "2026-11-06"

# Approved correction register: (retired ARCH_WEB, kept SPANDREL_POST, deck node, new ID)
CORRECTIONS: Tuple[Tuple[int, int, int, int], ...] = (
    (511, 512, 30, 853), (514, 515, 31, 854), (517, 518, 32, 855),
    (589, 590, 56, 856), (592, 593, 57, 857), (595, 596, 58, 858),
    (653, 654, 88, 859), (656, 657, 89, 860), (659, 660, 90, 861),
    (731, 732, 114, 862), (734, 735, 115, 863), (737, 738, 116, 864),
)
NEW_GROUP = "ARCH_WEB"

APPROVED = (
    "New member IDs 853-864; retired IDs are never reused.",
    "Derived bridge-geometry/1 file plus a separate revision manifest.",
    "The 12 ARCH_WEB / SPANDREL_POST overlap corrections exactly as in R1: split each "
    "ARCH_WEB at its deck node, keep the lower segment as the existing SPANDREL_POST, the "
    "upper segment becomes a new ARCH_WEB, remove the duplicated lower ARCH_WEB segment.",
    "Deck chord and floor beam ends connect at the shared deck nodes (no deck member changes).",
    "The 84 DECK_PLAN_BRACE crossings stay unconnected.",
    "The 16 arch-through-deck crossings stay unconnected.",
    "Original source CSVs and geometry files are preserved.",
)
UNRESOLVED = (
    "Support restraints at nodes 204, 232, 262, 290 (TBD; not assigned).",
    "Whether the 16 arch-through-deck crossings should be connected (separate engineering "
    "justification required).",
    "Actual horizontal deck restraint (deck ends, approach spans, pylons); R1 holds the "
    "deck only through 58 vertical members (gravity-only, vertical-connection idealisation; "
    "not a claim about real horizontal restraint).",
    "Materials, sections and beta values.",
    "Hanger and bracing end fixity (the Stage 4 solver has rigid joints only).",
)
DEFERRED = (
    "BRIDGE_REVISED results classification (results checker unchanged).",
    "Workbench launch mode for revised geometry.",
    "Support conditions; materials, sections, beta; any bridge analysis; test-only "
    "properties or supports.",
)
DESCRIPTION = ("Sydney Harbour Bridge conceptual geometry revision R1, derived from the original "
               "source by workbench_geometry_revision.py: the 12 ARCH_WEB / SPANDREL_POST overlaps "
               "are corrected (see " + MANIFEST_NAME + "). Still landmark-specific conceptual "
               "geometry, NOT AS-BUILT / NOT ANALYSIS READY. Supports (TBD) are listed in the "
               "manifest, not in this file.")


class RevisionError(ValueError):
    pass


# ---------------------------------------------------------------- helpers
def _sub(a, b): return tuple(a[k] - b[k] for k in range(3))
def _dot(a, b): return sum(a[k] * b[k] for k in range(3))
def _norm(a): return math.sqrt(_dot(a, a))


def _text(doc) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _on_segment(p, a, b, tol=1e-6) -> float:
    """Fraction t of p along a->b if p lies strictly inside the segment, else -1."""
    d = _sub(b, a)
    t = _dot(_sub(p, a), d) / _dot(d, d)
    if not (1e-9 < t < 1 - 1e-9):
        return -1.0
    q = tuple(a[k] + d[k] * t for k in range(3))
    return t if _norm(_sub(p, q)) <= tol else -1.0


# ---------------------------------------------------------------- the revision
def _source():
    data = core.load_bridge()                              # read only, hash-checked importer
    nodes = {n: (r["x"], r["y"], r["z"]) for n, r in data.node_rows.items()}
    members = {m: (r["start"], r["end"], r["group"]) for m, r in data.member_rows.items()}
    return data, nodes, members


def _check_register(nodes, members) -> None:
    probs = []
    if max(members) + 1 != CORRECTIONS[0][3] or [c[3] for c in CORRECTIONS] != \
            list(range(CORRECTIONS[0][3], CORRECTIONS[0][3] + len(CORRECTIONS))):
        probs.append("new IDs are not max(existing)+1 ... in order")
    if [c[0] for c in CORRECTIONS] != sorted(c[0] for c in CORRECTIONS):
        probs.append("new IDs must follow ascending retired-ID order")
    for web, post, deck, new in CORRECTIONS:
        if new in members:
            probs.append(f"new ID {new} already exists")
        if web not in members or post not in members or deck not in nodes:
            probs.append(f"register entry {web}/{post}/{deck} not in the source")
            continue
        (wl, wu, wg), (pl, pd, pg) = members[web], members[post]
        if (wg, pg) != ("ARCH_WEB", "SPANDREL_POST"):
            probs.append(f"{web}/{post}: groups {wg}/{pg}")
        if pl != wl or pd != deck:
            probs.append(f"post {post} must run {wl} -> {deck}, got {pl} -> {pd}")
        if _on_segment(nodes[deck], nodes[wl], nodes[wu]) < 0:
            probs.append(f"deck node {deck} does not lie inside ARCH_WEB {web}")
    if probs:
        raise RevisionError("; ".join(probs))


def build() -> Tuple[dict, dict, str, str]:
    """(geometry document, manifest, geometry text, manifest text), all from the source."""
    data, nodes, members = _source()
    _check_register(nodes, members)
    retired = {c[0] for c in CORRECTIONS}
    revised = {m: v for m, v in members.items() if m not in retired}
    for web, post, deck, new in CORRECTIONS:
        revised[new] = (deck, members[web][1], NEW_GROUP)

    geo = {"format": GEOMETRY_FORMAT, "frame": FRAME, "units": {"length": "m"},
           "name": "Sydney Harbour Bridge — conceptual geometry revision R1",
           "description": DESCRIPTION,
           "nodes": [{"id": n, "xyz": list(nodes[n])} for n in sorted(nodes)],
           "members": [{"id": m, "i": revised[m][0], "j": revised[m][1], "group": revised[m][2]}
                       for m in sorted(revised)]}
    geo_text = _text(geo)

    def length(i, j): return math.dist(nodes[i], nodes[j])
    original_digest = gd.compute(nodes, {m: v[:2] for m, v in members.items()},
                                 {m: v[2] for m, v in members.items()}, FRAME)
    r1_digest = gd.compute(nodes, {m: v[:2] for m, v in revised.items()},
                           {m: v[2] for m, v in revised.items()}, FRAME)
    m = data.model
    manifest = {
        "format": MANIFEST_FORMAT, "revision": REVISION_ID, "date": PROPOSAL_DATE,
        "status": "CONCEPTUAL GEOMETRY REVISION — NOT AS-BUILT / NOT ANALYSIS READY",
        "generator": "workbench_geometry_revision.py",
        "source": {"folder": str(core.BRIDGE_DIR), "identity": f"bridge source {core.BRIDGE_DIR.name}",
                   "file_sha256": dict(sorted(m.source_hashes_before.items())),
                   "geometry_digest": original_digest, "nodes": len(nodes), "members": len(members),
                   "classification": (data.metadata or {}).get("classification")},
        "revised": {"file": GEOMETRY_NAME, "file_sha256": _sha(geo_text), "geometry_digest": r1_digest,
                    "digest_scheme": gd.SCHEME, "nodes": len(nodes), "members": len(revised),
                    "group_counts": dict(sorted(Counter(v[2] for v in revised.values()).items())),
                    "total_member_length_m": math.fsum(length(i, j) for i, j, _ in revised.values())},
        "id_policy": "Retired IDs are never reused. New IDs are allocated from max(source ID) + 1 "
                     "in ascending order of the retired ID they replace.",
        "retired_members": [{"id": w, "start": members[w][0], "end": members[w][1], "group": members[w][2],
                             "length_m": length(*members[w][:2]), "replaced_by": new}
                            for w, post, deck, new in CORRECTIONS],
        "added_members": [{"id": new, "start": deck, "end": members[w][1], "group": NEW_GROUP,
                           "length_m": length(deck, members[w][1]), "replaces": w,
                           "kept_spandrel_post": post}
                          for w, post, deck, new in CORRECTIONS],
        "supports": [{"node": s.node_id, "restraint": s.restraint_raw, "status": s.status_raw}
                     for s in m.support_locations],
        "unconnected_crossings_kept": crossings(nodes, revised),
        "decisions": {"approved": list(APPROVED), "unresolved": list(UNRESOLVED), "deferred": list(DEFERRED)},
    }
    return geo, manifest, geo_text, _text(manifest)


# ---------------------------------------------------------------- topology
def crossings(nodes, members) -> List[dict]:
    """Every pair of members with no shared node whose segments meet (distance < 1e-6 m)."""
    ids = sorted(members)
    ends = {m: (nodes[members[m][0]], nodes[members[m][1]]) for m in ids}
    box = {m: [(min(ends[m][0][k], ends[m][1][k]), max(ends[m][0][k], ends[m][1][k])) for k in range(3)]
           for m in ids}
    out = []
    for ai, a in enumerate(ids):
        for b in ids[ai + 1:]:
            if set(members[a][:2]) & set(members[b][:2]):
                continue
            if any(box[a][k][0] > box[b][k][1] + 1e-6 or box[b][k][0] > box[a][k][1] + 1e-6 for k in range(3)):
                continue
            p1, q1 = ends[a]
            p2, q2 = ends[b]
            d1, d2, r = _sub(q1, p1), _sub(q2, p2), _sub(p1, p2)
            aa, e, f, c, bb = _dot(d1, d1), _dot(d2, d2), _dot(d2, r), _dot(d1, r), _dot(d1, d2)
            den = aa * e - bb * bb
            s = min(max((bb * f - c * e) / den, 0), 1) if den > 1e-12 else 0.0
            t = (bb * s + f) / e
            if t < 0:
                t, s = 0, min(max(-c / aa, 0), 1)
            elif t > 1:
                t, s = 1, min(max((bb - c) / aa, 0), 1)
            pa = tuple(p1[k] + d1[k] * s for k in range(3))
            pb = tuple(p2[k] + d2[k] * t for k in range(3))
            if _norm(_sub(pa, pb)) < 1e-6:
                out.append({"members": [a, b], "groups": [members[a][2], members[b][2]],
                            "point": [round(v, 6) for v in pa]})
    return out


def topology(nodes, members) -> dict:
    """Counts used by the R1 validations."""
    inc = defaultdict(list)
    for m, (i, j, _) in members.items():
        inc[i].append(m)
        inc[j].append(m)
    overlaps = 0
    for n, ms in inc.items():
        dirs = []
        for m in ms:
            other = members[m][1] if members[m][0] == n else members[m][0]
            v = _sub(nodes[other], nodes[n])
            dirs.append(tuple(c / _norm(v) for c in v))
        overlaps += sum(1 for a in range(len(dirs)) for b in range(a + 1, len(dirs))
                        if _dot(dirs[a], dirs[b]) > 1 - 1e-9)
    inside = sum(1 for n in nodes for (i, j, _) in members.values()
                 if n not in (i, j) and _on_segment(nodes[n], nodes[i], nodes[j]) >= 0)
    parent = {n: n for n in nodes}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for i, j, _ in members.values():
        parent[find(i)] = find(j)
    pairs = Counter(tuple(sorted((i, j))) for i, j, _ in members.values())
    cross = crossings(nodes, members)
    return {"nodes": len(nodes), "members": len(members),
            "collinear_overlaps": overlaps, "nodes_inside_members": inside,
            "unconnected_crossings": len(cross),
            "crossing_kinds": dict(sorted(Counter(tuple(sorted(c["groups"])) for c in cross).items())),
            "components": len({find(n) for n in nodes}),
            "isolated_nodes": len(set(nodes) - set(inc)),
            "duplicate_pairs": sum(1 for v in pairs.values() if v > 1),
            "zero_length": sum(1 for i, j, _ in members.values() if math.dist(nodes[i], nodes[j]) == 0.0),
            "group_counts": dict(sorted(Counter(g for _, _, g in members.values()).items())),
            "total_length_m": math.fsum(math.dist(nodes[i], nodes[j]) for i, j, _ in members.values())}


def read_geometry(doc) -> Tuple[Dict[int, tuple], Dict[int, tuple]]:
    nodes = {n["id"]: tuple(n["xyz"]) for n in doc["nodes"]}
    members = {m["id"]: (m["i"], m["j"], m["group"]) for m in doc["members"]}
    return nodes, members


# ---------------------------------------------------------------- files
def write(out_dir: Path = OUT_DIR) -> Tuple[Path, Path]:
    """Write the two files; an existing file is left alone if identical and refused if not."""
    _, _, geo_text, man_text = build()
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, text in ((GEOMETRY_NAME, geo_text), (MANIFEST_NAME, man_text)):
        p = out_dir / name
        if p.exists():
            if p.read_bytes() != text.encode("utf-8"):
                raise RevisionError(f"{p} exists with different content; not overwritten")
        else:
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_bytes(text.encode("utf-8"))
            tmp.replace(p)
        paths.append(p)
    return paths[0], paths[1]


def verify(out_dir: Path = OUT_DIR) -> List[str]:
    """Regenerate and compare with the files on disk; returns problems (empty = OK)."""
    _, _, geo_text, man_text = build()
    probs = []
    for name, text in ((GEOMETRY_NAME, geo_text), (MANIFEST_NAME, man_text)):
        p = out_dir / name
        if not p.exists():
            probs.append(f"{p} missing")
        elif p.read_bytes() != text.encode("utf-8"):
            probs.append(f"{p} differs from a fresh regeneration")
    return probs


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_geometry_revision.py write|verify")
        return 2
    try:
        if args == ["write"]:
            g, m = write()
            print(f"written (or already identical): {g}\n  {m}")
        probs = verify()
    except RevisionError as exc:
        print(f"REVISION ERROR: {exc}")
        return 1
    geo = json.loads((OUT_DIR / GEOMETRY_NAME).read_text(encoding="utf-8")) if not probs else None
    if probs:
        print("\n".join(probs))
        return 1
    man = json.loads((OUT_DIR / MANIFEST_NAME).read_text(encoding="utf-8"))
    t = topology(*read_geometry(geo))
    print(f"R1 matches a fresh regeneration. digest {man['revised']['geometry_digest']}  "
          f"file SHA-256 {man['revised']['file_sha256']}")
    for k, v in t.items():
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
