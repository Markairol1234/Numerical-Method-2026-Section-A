"""Check bridge seismic screening input units and case independence."""
import unittest

import numpy as np

from core.dashboard_load_analysis import prepare, restore_loads
from core.environmental_loads import assign_reference_seismic, deck_sdl_seismic_mass, model_signature
from core.load_system import GRAVITY
from core.roadway_sdl import assign_bridge_sdl
from core.structural_model import FIXED, StructuralModel


class BridgeLoadBasisTests(unittest.TestCase):
    def test_wearing_mass_and_four_reference_directions(self):
        model = StructuralModel()
        model.add_material("Fixture steel", 200e9, 80e9, 7850.)
        model.add_section("Fixture section", .01, 1e-5, 1e-5, 2e-5)
        model.add_node(1, 0., 0., 0.)
        model.add_node(2, 2., 0., 0.)
        model.add_member(1, 1, 2, group="ARCH_CHORD", material="Fixture steel", section="Fixture section")
        model.set_support(1, FIXED)
        system = restore_loads(model, None)
        system.add_assignment("SDL", "member_uniform", "Wearing course", "Fixture", 5., "kN/m",
                              target=1, origin="environmental",
                              meta={"sdl_item": "roadway_wearing_course", "model_signature": model_signature(model)})
        masses = deck_sdl_seismic_mass(system)
        self.assertAlmostEqual(masses[1], 5000 / GRAVITY)
        self.assertAlmostEqual(masses[1], masses[2])
        system, _ = assign_reference_seismic(system)
        for case, expected in (
            ("SEISMIC", (1e6, 0., 0.)), ("SEISMIC_NEG_X", (-1e6, 0., 0.)),
            ("SEISMIC_POS_Y", (0., 1e6, 0.)), ("SEISMIC_NEG_Y", (0., -1e6, 0.)),
        ):
            snapshot, _ = prepare(system, ("case", case))
            net_force = np.sum(list(snapshot.nodal_loads.values()), axis=0)[:3]
            np.testing.assert_allclose(net_force, expected)
        system.cases["SDL"].active = False
        with self.assertRaisesRegex(ValueError, "deck permanent mass changed"):
            prepare(system, ("case", "SEISMIC"))

    def test_legacy_rail_weight_keeps_existing_combination_factor(self):
        model = StructuralModel()
        model.project_metadata["deck_use"] = "Two rail tracks"
        model.add_node(1, 0., 0., 0.)
        model.add_node(2, 2., 0., 0.)
        model.add_member(1, 1, 2)
        system = restore_loads(model, None)
        rail = system.add_assignment("SDL", "member_uniform", "Steel rail", "Legacy source", 2., "kN/m",
                                     target=1, origin="environmental",
                                     meta={"sdl_item": "steel_rails", "model_signature": model_signature(model)})
        system.add_assignment("SDL", "member_uniform", "Wearing course", "Fixture", 5., "kN/m",
                              target=1, origin="environmental",
                              meta={"sdl_item": "roadway_wearing_course", "model_signature": model_signature(model)})
        system.combinations.append({"name": "Existing service case", "factors": {"SDL": 1.1}})
        before = deck_sdl_seismic_mass(system)
        system, _ = assign_bridge_sdl(system)
        system, _ = assign_bridge_sdl(system)
        self.assertEqual(rail.case_id, "SDL_RAIL")
        self.assertEqual(system.combinations[0]["factors"]["SDL_RAIL"], 1.1)
        self.assertEqual(deck_sdl_seismic_mass(system), before)
