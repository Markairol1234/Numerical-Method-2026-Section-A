import unittest
from types import SimpleNamespace

import numpy as np

from core.load_system import GRAVITY
from core.response_spectrum import cqc_correlation, orthogonal_bounds, solve_response_spectrum
from core.structural_model import FIXED, StructuralModel


class ResponseSpectrumTests(unittest.TestCase):
    def test_axial_oscillator_with_deck_mass(self):
        model = StructuralModel()
        model.add_material("Steel", 200e9, 80e9, 7850.)
        model.add_section("Bar", .01, 1e-4, 1e-4, 1e-4)
        model.add_node(1, 0., 0., 0.)
        model.add_node(2, 3., 0., 0.)
        model.add_member(1, 1, 2, material="Steel", section="Bar")
        model.set_support(1, FIXED)
        model.set_support(2, (False, True, True, True, True, True))
        spectrum = SimpleNamespace(acceleration=lambda period: .4)
        response = solve_response_spectrum(model, spectrum, 1, {2: 100.})
        mass = 7850 * .01 + 100.
        force = mass * .4 * GRAVITY
        self.assertAlmostEqual(response.modal_mass[0, 0], mass)
        self.assertAlmostEqual(response.base_reactions[0, 0], force)
        self.assertAlmostEqual(response.translations[1, 0, 0], force / (200e9 * .01 / 3))
        self.assertAlmostEqual(response.end_actions[0, 6, 0], force)

    def test_cqc_is_symmetric_and_preserves_equal_modes(self):
        rho = cqc_correlation(np.array([1., 1., 2.]))
        np.testing.assert_allclose(rho, rho.T)
        np.testing.assert_allclose(rho.diagonal(), 1.)
        self.assertAlmostEqual(rho[0, 1], 1.)
        self.assertLess(rho[0, 2], 1.)

    def test_extreme_event_bounds_keep_the_sign_of_gravity(self):
        bounds = orthogonal_bounds(np.array([7., -4.]), np.array([[10., 4.], [4., 10.]]))
        np.testing.assert_allclose(bounds, [[-4.2, 18.2, 1.], [-15.2, 7.2, 0.]])
