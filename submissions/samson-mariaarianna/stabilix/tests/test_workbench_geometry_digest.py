"""Geometry fingerprint (workbench_geometry_digest), 2026-11-06."""
from __future__ import annotations

import ast
import hashlib
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_geometry_digest as gd  # noqa: E402

NODES = {1: (0.0, 0.0, 0.0), 2: (3.0, 0.0, 0.0), 3: (3.0, -1.5, 2.25)}
MEMBERS = {10: (1, 2), 11: (2, 3)}
GROUPS = {10: "CHORD", 11: "WEB"}


def d(nodes=None, members=None, groups=None, frame="BRIDGE_ZUP"):
    return gd.compute(NODES if nodes is None else nodes, MEMBERS if members is None else members,
                      GROUPS if groups is None else groups, frame)


class Algorithm(unittest.TestCase):
    def test_exact_canonical_text(self):
        self.assertEqual(gd.canonical_text(NODES, MEMBERS, GROUPS), (
            "bridge-geometry-digest/1\n"
            "frame\tBRIDGE_ZUP\n"
            "nodes\t3\n"
            "N\t1\t0x0.0p+0\t0x0.0p+0\t0x0.0p+0\n"
            "N\t2\t0x1.8000000000000p+1\t0x0.0p+0\t0x0.0p+0\n"
            "N\t3\t0x1.8000000000000p+1\t-0x1.8000000000000p+0\t0x1.2000000000000p+1\n"
            "members\t2\n"
            "M\t10\t1\t2\t\"CHORD\"\n"
            "M\t11\t2\t3\t\"WEB\"\n"))
        self.assertEqual(d(), hashlib.sha256(gd.canonical_text(NODES, MEMBERS, GROUPS)
                                             .encode("utf-8")).hexdigest())
        self.assertTrue(gd.is_digest(d()))

    def test_identical_geometry_identical_digest(self):
        self.assertEqual(d(), d(dict(NODES), dict(MEMBERS), dict(GROUPS)))
        self.assertEqual(d(), d({k: list(v) for k, v in NODES.items()}))       # list vs tuple

    def test_reordered_rows_identical_digest(self):
        self.assertEqual(d(), d(dict(reversed(list(NODES.items()))), dict(reversed(list(MEMBERS.items()))),
                                dict(reversed(list(GROUPS.items())))))

    def test_integer_and_float_coordinates_equal(self):
        self.assertEqual(d(), d({1: (0, 0, 0), 2: (3, 0, 0), 3: (3, -1.5, 2.25)}))

    def test_negative_zero_is_normalised(self):
        neg = {**NODES, 1: (-0.0, -0.0, -0.0)}
        self.assertEqual(d(neg), d())
        self.assertNotIn("-0x0", gd.canonical_text(neg, MEMBERS, GROUPS))
        self.assertEqual(d(neg), d(neg))                                      # deterministic

    def test_every_change_changes_the_digest(self):
        base = d()
        changes = {
            "coordinate (tiny)": d({**NODES, 3: (3.0, -1.5, 2.25 + 1e-12)}),
            "coordinate swapped axes": d({**NODES, 3: (3.0, 2.25, -1.5)}),
            "connectivity": d(members={10: (1, 3), 11: (2, 3)}),
            "member direction": d(members={10: (2, 1), 11: (2, 3)}),
            "member ID": d(members={12: (1, 2), 11: (2, 3)}, groups={12: "CHORD", 11: "WEB"}),
            "node ID": d({1: NODES[1], 2: NODES[2], 4: NODES[3]}, {10: (1, 2), 11: (2, 4)}),
            "group": d(groups={10: "CHORD", 11: "HANGER"}),
            "missing group": d(groups={10: "CHORD"}),
            "extra node": d({**NODES, 9: (9.0, 9.0, 9.0)}),
            "frame": d(frame="REV03_YUP"),
        }
        for name, value in changes.items():
            self.assertNotEqual(value, base, name)
        self.assertEqual(len(set(changes.values())), len(changes))

    def test_group_text_cannot_imitate_delimiters(self):
        a = d(groups={10: "A\tB", 11: "WEB"})
        b = d(groups={10: "A", 11: "WEB"})
        self.assertNotEqual(a, b)
        self.assertIn('"A\\tB"', gd.canonical_text(NODES, MEMBERS, {10: "A\tB", 11: "WEB"}))
        self.assertNotEqual(d(groups={10: "null", 11: "WEB"}), d(groups={10: None, 11: "WEB"}))
        self.assertTrue(gd.canonical_text(NODES, MEMBERS, {10: "É", 11: "WEB"}).isascii())

    def test_rejects_invalid_geometry(self):
        bad = [dict(nodes={**NODES, 1: (float("nan"), 0, 0)}), dict(nodes={**NODES, 1: (float("inf"), 0, 0)}),
               dict(nodes={**NODES, 1: (True, 0, 0)}), dict(nodes={**NODES, 1: ("0", 0, 0)}),
               dict(nodes={**NODES, 1: (0, 0)}), dict(nodes={"1": (0, 0, 0)}),
               dict(members={10: (1, 99), 11: (2, 3)}), dict(members={10: (1, True), 11: (2, 3)}),
               dict(members={10: (1,), 11: (2, 3)}), dict(groups={10: 5, 11: "WEB"}),
               dict(frame=""), dict(frame="A\tB"), dict(frame=None)]
        for kw in bad:
            with self.assertRaises(gd.DigestError, msg=kw):
                d(**kw)
        self.assertTrue(issubclass(gd.DigestError, ValueError))

    def test_is_digest(self):
        self.assertTrue(gd.is_digest("a" * 64))
        for v in ("A" * 64, "a" * 63, "a" * 65, "g" * 64, None, 5, ""):
            self.assertFalse(gd.is_digest(v), v)

    def test_from_rows_matches_compute(self):
        node_rows = {n: {"x": p[0], "y": p[1], "z": p[2]} for n, p in NODES.items()}
        member_rows = {m: {"start": i, "end": j, "group": GROUPS[m], "length": 1.0}
                       for m, (i, j) in MEMBERS.items()}
        self.assertEqual(gd.from_rows(node_rows, member_rows), d())

    def test_stdlib_only(self):
        tree = ast.parse((DEV / "workbench_geometry_digest.py").read_text(encoding="utf-8"))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertLessEqual(mods, {"__future__", "hashlib", "json", "math", "re", "typing"})


class BridgeDigest(unittest.TestCase):
    def test_bridge_digest_is_stable_and_matches_the_runner_geometry_route(self):
        import workbench_core as wc
        data = wc.load_bridge()
        a = gd.from_rows(data.node_rows, data.member_rows)
        self.assertEqual(a, gd.from_rows(wc.load_bridge().node_rows, wc.load_bridge().member_rows))
        # the runner's bridge_geometry() builds the same values (float x/y/z, start/end, group)
        nodes = {n: (float(r["x"]), float(r["y"]), float(r["z"])) for n, r in data.node_rows.items()}
        members = {m: (r["start"], r["end"]) for m, r in data.member_rows.items()}
        groups = {m: r["group"] for m, r in data.member_rows.items()}
        self.assertEqual(gd.compute(nodes, members, groups), a)


if __name__ == "__main__":
    unittest.main()
