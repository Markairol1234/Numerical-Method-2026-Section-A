"""Focused tests for the Blender interchange contract (Blender is optional)."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from core.structural_model import Material, Member, Node, Section, StructuralModel
from rendering.solid_bridge_geometry import member_mesh, section_rectangles
from rendering.structural_blender_export import export_structural_model
from rendering.structural_blender_generator import validate_model_data


class StructuralBlenderExportTests(unittest.TestCase):
    def snapshot(self, section_name="W14X90"):
        model = StructuralModel()
        model.nodes = {4: Node(4, 3., 4., 5.), 17: Node(17, 8., 7., 10.)}
        model.materials = {"A992": Material("A992")}
        model.sections = {section_name: Section(section_name)}
        model.members = {9: Member(9, 4, 17, "A992", section_name, 23,
                                   releases_j=(0, 0, 0, 1, 1, 1))}
        model.supports = {4: (0, 1, 1, 0, 0, 0)}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bridge.json"
            export_structural_model(path, model)
            return model, json.loads(path.read_text(encoding="utf-8"))

    def test_profile_extrusion_matches_viewport_with_rotation(self):
        model, data = self.snapshot()
        self.assertEqual(validate_model_data(data), {})
        member = data["members"]["9"]
        section = data["sections"][member["section"]]
        self.assertEqual(data["nodes"]["17"]["ends"][0]["releases"], [0, 0, 0, 1, 1, 1])
        self.assertEqual(data["supports"]["4"]["restraints"], [0, 1, 1, 0, 0, 0])
        profile = section["profile_mesh"]
        original, faces = member_mesh(model, model.members[9], section_rectangles(model.sections["W14X90"])[0])
        transformed = (np.array(profile["vertices"]) * [member["length_m"], 1, 1]
                       @ np.array(member["local_axes"]) + model.nodes[4].coords())
        np.testing.assert_allclose(transformed, original)
        np.testing.assert_array_equal(profile["faces"], faces)

    def test_missing_profile_does_not_export_guessed_dimensions(self):
        _, data = self.snapshot("Test custom section without profile")
        self.assertEqual(validate_model_data(data), {"Test custom section without profile": ["9"]})
        self.assertIsNone(data["sections"]["Test custom section without profile"]["profile_mesh"])

    def test_invalid_references_and_axes_are_rejected(self):
        _, data = self.snapshot()
        data["members"]["9"]["node_j"] = 99
        with self.assertRaisesRegex(ValueError, "Member 9.*missing endpoint"):
            validate_model_data(data)
        data["members"]["9"]["node_j"] = 17
        data["members"]["9"]["local_axes"][2] = [-x for x in data["members"]["9"]["local_axes"][2]]
        with self.assertRaisesRegex(ValueError, "Member 9.*reflected"):
            validate_model_data(data)
