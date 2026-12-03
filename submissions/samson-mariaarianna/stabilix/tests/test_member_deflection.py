"""Compare recovered interior deflection against closed-form beam solutions."""
import unittest

from analysis.frame3d_adapter import solve_static
from core.member_deflection import transverse_extrema
from core.structural_model import FIXED, StructuralModel


class MemberDeflectionTests(unittest.TestCase):
    def beam(self, simply_supported):
        model = StructuralModel()
        model.add_material("Steel", 200e9, 77e9, 7850.)
        model.add_section("Beam", .02, 2e-4, 1e-4, 3e-5)
        model.add_node(1, 0., 0., 0.)
        model.add_node(2, 6., 0., 0.)
        model.add_member(1, 1, 2, material="Steel", section="Beam",
                         behavior="pin_ended" if simply_supported else "frame")
        model.set_support(1, FIXED)
        if simply_supported:
            model.set_support(2, FIXED)
        return model

    def extrema(self, model, axis):
        solved = solve_static(model)
        self.assertTrue(solved.ok)
        return transverse_extrema(model, solved, solved.members[0])[axis]

    def test_uniform_load_between_pins(self):
        model = self.beam(True)
        model.add_uniform_load(1, wz=-1200., system="local")
        low, x, high, _ = self.extrema(model, "uz")
        self.assertAlmostEqual(low, -5 * 1200 * 6**4 / (384 * 200e9 * 2e-4), places=12)
        self.assertAlmostEqual(x, 3., places=10)
        self.assertAlmostEqual(high, 0.)

    def test_positive_point_load_between_pins_other_bending_axis(self):
        model = self.beam(True)
        model.add_point_load(1, 3., 0., 1200., 0., system="local")
        low, _, high, x = self.extrema(model, "uy")
        self.assertAlmostEqual(high, 1200 * 6**3 / (48 * 200e9 * 1e-4), places=12)
        self.assertAlmostEqual(x, 3., places=10)
        self.assertAlmostEqual(low, 0.)

    def test_cantilever_extremum_relative_to_rotated_chord(self):
        model = self.beam(False)
        model.set_nodal_load(2, (0., 0., -1000., 0., 0., 0.))
        low, _, high, x = self.extrema(model, "uz")
        t = 1. - (1. / 3.)**.5
        expected = -1000 * 6**3 / (6 * 200e9 * 2e-4) * (t**2 * (3 - t) - 2*t)
        self.assertAlmostEqual(high, expected, places=12)
        self.assertAlmostEqual(x, 6*t, places=10)
        self.assertAlmostEqual(low, 0.)
