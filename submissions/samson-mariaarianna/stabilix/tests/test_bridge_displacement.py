"""Displacement geometry preserves steel sections and uses solved translations."""
import unittest

import numpy as np

from analysis.frame3d_adapter import solve_static
from core.structural_model import FIXED, StructuralModel
from rendering.bridge_displacement_geometry import arrow, deform_solid, joint_motion, member_motion, relative_movement, translations
from rendering.solid_bridge_geometry import generate_steel_member


class BridgeDisplacementTests(unittest.TestCase):
    def test_solid_cross_sections_follow_solving_endpoints(self):
        model = StructuralModel()
        model.add_node(1,0,0,0)
        model.add_node(2,4,0,0)
        model.add_member(40,1,2,beta=34)
        model.set_support(1,FIXED)
        model.set_nodal_load(2,(0,0,-3000,0,0,0))
        result = solve_static(model)
        self.assertTrue(result.ok, result.message)
        before = result.U.copy()
        u = translations(result)
        node_vector, magnitude, rotations = joint_motion(result, 2)
        row = result.U.reshape(-1,6)[result.index[2]]
        np.testing.assert_array_equal(node_vector, row[:3])
        self.assertAlmostEqual(magnitude, np.linalg.norm(row[:3]))
        self.assertGreater(magnitude, abs(row[2]))
        self.assertLess(node_vector[2], 0)
        np.testing.assert_array_equal(rotations, row[3:])
        local, change, angles = member_motion(result, result.members[0], u)
        np.testing.assert_allclose(change, local[1]-local[0])
        np.testing.assert_allclose(angles[1], result.members[0]["R"]@row[3:])
        a,b = (np.asarray(model.nodes[n].coords()) for n in (1,2))
        mesh,_ = generate_steel_member(a,b,[(0.,0.,.3,.2)],34)
        # Unit-length local shell can interleave stations, so choose by undeformed x.
        shifted = deform_solid(mesh,a,b,50*u[1],50*u[2])
        for index, end in ((1,a),(2,b)):
            mask = np.isclose(mesh[:,0],end[0])
            np.testing.assert_allclose(shifted[mask].mean(axis=0),end+50*u[index],atol=1e-10)
            distances = lambda points: np.linalg.norm(points[:,None]-points[None,:],axis=2)
            np.testing.assert_allclose(distances(shifted[mask]),distances(mesh[mask]),atol=1e-10)
        np.testing.assert_array_equal(before,result.U)

    def test_horizontal_relative_movement_and_arrow(self):
        xyz = {7: np.array((0.,0.,3.)), 9: np.array((0.,0.,8.))}
        vectors = {7: np.array((.01,.02,0)), 9: np.array((.04,-.01,0))}
        lower, upper, delta, height, slopes = relative_movement(xyz,vectors,9,7)
        self.assertEqual((lower,upper,height),(7,9,5))
        np.testing.assert_allclose(delta,(.03,-.03,0))
        np.testing.assert_allclose(slopes,(.006,-.006))
        self.assertIsNone(relative_movement(xyz,vectors,7,7)[-1])
        lines = arrow(xyz[9],xyz[9]+100*vectors[9],60)
        np.testing.assert_allclose(lines[1],xyz[9]+100*vectors[9])
