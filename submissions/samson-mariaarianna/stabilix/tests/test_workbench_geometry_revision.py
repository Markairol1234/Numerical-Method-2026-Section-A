"""Geometry revision R1 of the Sydney Harbour Bridge conceptual model (2026-11-06).

Expected values below are written out independently from the approved proposal (R1), not
read from the generator, so a wrong register in the generator is caught.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_core as core  # noqa: E402
import workbench_geometry_digest as gd  # noqa: E402
import workbench_geometry_revision as rev  # noqa: E402

GEO = DEV / "geometry_revisions" / "sydney_harbour_bridge_R1.geometry.json"
MAN = DEV / "geometry_revisions" / "sydney_harbour_bridge_R1.manifest.json"
ORIGINAL_DIGEST = "aedd02904c23bd576a3cfc8f545055f32a19abbbf093b5fcb8dc46c27586760d"
R1_DIGEST = "d60da8855e6a484feb15041e523a0bb0326a97d9be1875d71023af38cc077d30"
# retired ARCH_WEB: (lower, upper); kept post: (lower, deck); new ARCH_WEB: id (deck, upper)
R1_TABLE = [
    (511, (204, 233), 512, (204, 30), 853, (30, 233)), (514, (205, 234), 515, (205, 31), 854, (31, 234)),
    (517, (206, 235), 518, (206, 32), 855, (32, 235)), (589, (230, 259), 590, (230, 56), 856, (56, 259)),
    (592, (231, 260), 593, (231, 57), 857, (57, 260)), (595, (232, 261), 596, (232, 58), 858, (58, 261)),
    (653, (262, 291), 654, (262, 88), 859, (88, 291)), (656, (263, 292), 657, (263, 89), 860, (89, 292)),
    (659, (264, 293), 660, (264, 90), 861, (90, 293)), (731, (288, 317), 732, (288, 114), 862, (114, 317)),
    (734, (289, 318), 735, (289, 115), 863, (115, 318)), (737, (290, 319), 738, (290, 116), 864, (116, 319)),
]
NEW_LENGTHS = {853: 21.3, 854: 29.662, 855: 37.404, 856: 37.404, 857: 29.662, 858: 21.3,
               859: 21.3, 860: 29.662, 861: 37.404, 862: 37.404, 863: 29.662, 864: 21.3}
GROUP_COUNTS = {"ARCH_CHORD": 112, "ARCH_DIAGONAL": 56, "ARCH_LATERAL": 56, "ARCH_TRANSVERSE": 58,
                "ARCH_WEB": 58, "DECK_CHORD": 196, "DECK_PLAN_BRACE": 28, "DECK_WEB": 114,
                "FLOOR_BEAM": 116, "HANGER": 46, "SPANDREL_POST": 12}
SUPPORTS = [204, 232, 262, 290]
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
    for p in list(DEV.glob("*.py")) + list((DEV / "geometry_revisions").glob("*")):
        out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def setUpModule():
    global BEFORE, SRC, R1, MANIFEST, TEXT
    BEFORE = snapshot()
    d = core.load_bridge()
    SRC = ({n: (r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()},
           {m: (r["start"], r["end"], r["group"]) for m, r in d.member_rows.items()}, d)
    TEXT = GEO.read_text(encoding="utf-8")
    R1 = rev.read_geometry(json.loads(TEXT))
    MANIFEST = json.loads(MAN.read_text(encoding="utf-8"))


class Contents(unittest.TestCase):
    def test_counts(self):
        nodes, members = R1
        self.assertEqual((len(nodes), len(members)), (319, 852))
        self.assertEqual(dict(sorted(__import__("collections").Counter(g for *_, g in members.values()).items())),
                         GROUP_COUNTS)

    def test_exact_retired_kept_and_added_members(self):
        src_nodes, src_members, _ = SRC
        nodes, members = R1
        for web, web_ends, post, post_ends, new, new_ends in R1_TABLE:
            self.assertEqual(src_members[web], (*web_ends, "ARCH_WEB"))
            self.assertNotIn(web, members, f"retired {web} must be gone")
            self.assertEqual(members[post], (*post_ends, "SPANDREL_POST"), post)
            self.assertEqual(src_members[post], members[post])
            self.assertEqual(members[new], (*new_ends, "ARCH_WEB"), new)
            self.assertNotIn(new, src_members)
            self.assertAlmostEqual(math.dist(nodes[new_ends[0]], nodes[new_ends[1]]), NEW_LENGTHS[new], 3)
        self.assertEqual(sorted(set(members) - set(src_members)), list(range(853, 865)))
        self.assertEqual(sorted(set(src_members) - set(members)), sorted(r[0] for r in R1_TABLE))

    def test_everything_else_identical(self):
        src_nodes, src_members, _ = SRC
        nodes, members = R1
        self.assertEqual(nodes, src_nodes)                              # exact floats
        retired = {r[0] for r in R1_TABLE}
        same = {m for m in src_members if m not in retired}
        self.assertEqual(len(same), 840)
        self.assertEqual({m: members[m] for m in same}, {m: src_members[m] for m in same})

    def test_retired_ids_never_reused(self):
        retired = {r[0] for r in R1_TABLE}
        self.assertFalse(retired & set(R1[1]))
        self.assertEqual({a["replaces"] for a in MANIFEST["added_members"]}, retired)

    def test_total_length(self):
        src_nodes, src_members, _ = SRC
        L = lambda ms: math.fsum(math.dist(src_nodes[i], src_nodes[j]) for i, j, _ in ms.values())  # noqa
        overlap = math.fsum(math.dist(src_nodes[r[3][0]], src_nodes[r[3][1]]) for r in R1_TABLE)
        self.assertAlmostEqual(overlap, 271.259, 3)
        self.assertAlmostEqual(L(R1[1]), L(src_members) - overlap, 9)


class Topology(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = rev.topology(*R1)
        cls.t0 = rev.topology(*SRC[:2])

    def test_source_baseline_as_in_the_register(self):
        self.assertEqual(self.t0["collinear_overlaps"], 12)
        self.assertEqual(self.t0["nodes_inside_members"], 12)
        self.assertEqual(self.t0["unconnected_crossings"], 144)

    def test_r1_validations(self):
        t = self.t
        self.assertEqual(t["collinear_overlaps"], 0)
        self.assertEqual(t["nodes_inside_members"], 0)
        self.assertEqual(t["unconnected_crossings"], 100)
        self.assertEqual(t["crossing_kinds"], {("ARCH_CHORD", "DECK_CHORD"): 4,
                                               ("ARCH_DIAGONAL", "DECK_CHORD"): 12,
                                               ("DECK_CHORD", "DECK_PLAN_BRACE"): 84})
        self.assertEqual((t["components"], t["isolated_nodes"], t["duplicate_pairs"], t["zero_length"]),
                         (1, 0, 0, 0))

    def test_kept_crossings_are_exactly_the_registered_ones(self):
        src = {tuple(c["members"]) for c in rev.crossings(*SRC[:2])}
        r1 = {tuple(c["members"]) for c in rev.crossings(*R1)}
        retired = {r[0] for r in R1_TABLE}
        self.assertEqual(r1, {p for p in src if not set(p) & retired})
        self.assertEqual(r1, {tuple(c["members"]) for c in MANIFEST["unconnected_crossings_kept"]})
        braces = {p for p in r1 if 427 <= max(p) <= 454 or 427 <= min(p) <= 454}
        self.assertEqual(len(braces), 84)
        for k in range(28):                                              # brace 427+k x chords
            for chord in (29 + k, 57 + k, 85 + k):
                self.assertIn((chord, 427 + k), r1)
        arch = r1 - braces
        self.assertEqual({max(p) for p in arch}, {457, 480, 513, 516, 519, 588, 591, 594, 599, 622,
                                                  655, 658, 661, 730, 733, 736})

    def test_deck_node_connectivity(self):
        src_nodes, src_members, _ = SRC
        _, members = R1
        for web, _, post, (_, deck), new, _ in R1_TABLE:
            before = {m for m, v in src_members.items() if deck in v[:2]}
            after = {m for m, v in members.items() if deck in v[:2]}
            self.assertEqual(after, before | {new}, deck)
            self.assertIn(post, after)
            self.assertTrue({members[m][2] for m in after - {post, new}} <= {"DECK_CHORD", "FLOOR_BEAM"})

    def test_support_nodes(self):
        _, src_members, d = SRC
        _, members = R1
        self.assertEqual(d.supports, SUPPORTS)
        retired = {r[0] for r in R1_TABLE}
        for n in SUPPORTS:
            before = {m for m, v in src_members.items() if n in v[:2]}
            after = {m for m, v in members.items() if n in v[:2]}
            self.assertEqual(after, before - retired, n)
            self.assertEqual(len(before - after), 1)
        self.assertEqual([(s["node"], s["restraint"]) for s in MANIFEST["supports"]],
                         [(n, "TBD") for n in SUPPORTS])

    def test_new_members_local_axes_as_replaced(self):
        nodes, members = R1
        src_nodes, src_members, _ = SRC
        for web, *_, new, (i, j) in R1_TABLE:
            for (a, b) in ((i, j), src_members[web][:2]):
                d = [nodes[b][k] - nodes[a][k] for k in range(3)]
                L = math.sqrt(sum(c * c for c in d))
                self.assertGreaterEqual(abs(d[2]) / L, 0.95)               # near-vertical branch
                self.assertGreater(d[2], 0)                                # upward, as before
                self.assertEqual((d[0], d[1]), (0.0, 0.0))


class DigestAndManifest(unittest.TestCase):
    def test_digests(self):
        nodes, members = R1
        r1 = gd.compute(nodes, {m: v[:2] for m, v in members.items()}, {m: v[2] for m, v in members.items()})
        self.assertEqual(r1, R1_DIGEST)
        self.assertEqual(MANIFEST["revised"]["geometry_digest"], R1_DIGEST)
        _, _, d = SRC
        self.assertEqual(gd.from_rows(d.node_rows, d.member_rows), ORIGINAL_DIGEST)
        self.assertEqual(MANIFEST["source"]["geometry_digest"], ORIGINAL_DIGEST)
        self.assertNotEqual(R1_DIGEST, ORIGINAL_DIGEST)
        g = core.load_geometry_file(GEO)                                  # strict independent reader
        self.assertEqual(gd.from_rows(g.node_rows, g.member_rows), R1_DIGEST)

    def test_manifest_contents(self):
        m = MANIFEST
        self.assertEqual((m["format"], m["revision"]), ("bridge-geometry-revision/1", "R1"))
        self.assertEqual(m["revised"]["file"], GEO.name)
        self.assertEqual(m["revised"]["file_sha256"], hashlib.sha256(GEO.read_bytes()).hexdigest())
        self.assertEqual((m["revised"]["nodes"], m["revised"]["members"]), (319, 852))
        self.assertEqual(m["revised"]["group_counts"], GROUP_COUNTS)
        self.assertEqual([(r["id"], r["start"], r["end"], r["replaced_by"]) for r in m["retired_members"]],
                         [(w, *we, n) for w, we, _, _, n, _ in R1_TABLE])
        self.assertEqual([(a["id"], a["start"], a["end"], a["group"], a["replaces"], a["kept_spandrel_post"])
                          for a in m["added_members"]],
                         [(n, *ne, "ARCH_WEB", w, p) for w, _, p, _, n, ne in R1_TABLE])
        self.assertEqual(m["source"]["identity"], f"bridge source {core.BRIDGE_DIR.name}")
        self.assertEqual(m["source"]["file_sha256"], dict(sorted(SRC[2].model.source_hashes_before.items())))
        self.assertIn("never reused", m["id_policy"])
        dec = m["decisions"]
        self.assertTrue(any("Support restraints" in u for u in dec["unresolved"]))
        self.assertTrue(any("16 arch-through-deck" in u for u in dec["unresolved"]))
        self.assertTrue(any("Materials, sections and beta" in u for u in dec["unresolved"]))
        self.assertTrue(any("84 DECK_PLAN_BRACE" in a for a in dec["approved"]))
        self.assertTrue(any("BRIDGE_REVISED" in x for x in dec["deferred"]))
        self.assertIn("NOT AS-BUILT", m["status"])

    def test_geometry_file_header(self):
        doc = json.loads(TEXT)
        self.assertEqual(list(doc), ["format", "frame", "units", "name", "description", "nodes", "members"])
        self.assertEqual((doc["format"], doc["frame"], doc["units"]), ("bridge-geometry/1", "BRIDGE_ZUP", {"length": "m"}))
        self.assertIn("NOT AS-BUILT", doc["description"])
        self.assertEqual([n["id"] for n in doc["nodes"]], sorted(n["id"] for n in doc["nodes"]))
        self.assertEqual([m["id"] for m in doc["members"]], sorted(m["id"] for m in doc["members"]))
        self.assertTrue(TEXT.isascii())
        self.assertNotIn("\r", TEXT)


class Generator(unittest.TestCase):
    def test_deterministic_and_matches_files(self):
        a = rev.build()
        b = rev.build()
        self.assertEqual(a[2:], b[2:])
        self.assertEqual(rev.verify(), [])
        self.assertEqual(a[2], TEXT)

    def test_write_into_temp_folder(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t)
            g, m = rev.write(out)
            self.assertEqual(g.read_bytes(), GEO.read_bytes())
            self.assertEqual(m.read_bytes(), MAN.read_bytes())
            rev.write(out)                                               # identical: no-op
            g.write_text("changed", encoding="utf-8")
            with self.assertRaises(rev.RevisionError):
                rev.write(out)
            self.assertEqual(g.read_text(encoding="utf-8"), "changed")   # never overwritten
            self.assertEqual(rev.verify(out)[0].endswith("differs from a fresh regeneration"), True)
            self.assertEqual(sorted(p.name for p in out.iterdir()), sorted([GEO.name, MAN.name]))

    def test_register_is_checked_against_the_source(self):
        bad = ((511, 515, 30, 853),) + rev.CORRECTIONS[1:]               # wrong post
        with mock.patch.object(rev, "CORRECTIONS", bad):
            with self.assertRaises(rev.RevisionError):
                rev.build()
        bad = ((511, 512, 31, 853),) + rev.CORRECTIONS[1:]               # deck node not on the web
        with mock.patch.object(rev, "CORRECTIONS", bad):
            with self.assertRaises(rev.RevisionError):
                rev.build()
        bad = ((511, 512, 30, 852),) + rev.CORRECTIONS[1:]               # ID reuse / collision
        with mock.patch.object(rev, "CORRECTIONS", bad):
            with self.assertRaises(rev.RevisionError):
                rev.build()

    def test_cli(self):
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(rev.main(["verify"]), 0)
            self.assertEqual(rev.main([]), 2)
        self.assertIn(R1_DIGEST, out.getvalue())

    def test_imports_no_solver(self):
        tree = ast.parse((DEV / "workbench_geometry_revision.py").read_text(encoding="utf-8"))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertLessEqual(mods, {"__future__", "hashlib", "json", "math", "sys", "collections",
                                    "pathlib", "typing", "workbench_core", "workbench_geometry_digest"})


class RunnerCompatibility(unittest.TestCase):
    def test_runner_reads_r1_and_rejects_the_template_without_solving(self):
        import frame_solver_model as fsm
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(GEO)
        self.assertEqual((len(geo.nodes), len(geo.members)), (319, 852))
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(DEV / "definitions" / "sydney_harbour_bridge.template.json", geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIsNone(doc["results"])
        self.assertIn("RN101", {d["code"] for d in doc["diagnostics"]})
        self.assertEqual(doc["inputs"]["geometry_digest"], R1_DIGEST)
        self.assertEqual(doc["inputs"]["geometry_sha256"], hashlib.sha256(GEO.read_bytes()).hexdigest())


class ZZNoWrites(unittest.TestCase):
    def test_source_and_protected_unchanged(self):
        self.assertEqual(snapshot(), BEFORE)
        _, _, d = SRC
        self.assertEqual(core.load_bridge().model.source_hashes_before, d.model.source_hashes_before)


if __name__ == "__main__":
    unittest.main()
