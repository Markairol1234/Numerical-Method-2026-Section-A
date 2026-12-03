import unittest

import numpy as np

from analysis.frame3d_adapter import solve_static
from core.model_checks import stability
from core.structural_model import FIXED, StructuralModel
from rendering.bridge_connection_geometry import bearing_kind, bearing_mesh, connection_kind, joint_mesh


class ConnectionBehavior(unittest.TestCase):
    def beam(self,behavior):
        m = StructuralModel()
        m.add_node(1,0,0,0)
        m.add_node(2,4,0,0)
        m.add_member(1,1,2,behavior=behavior)
        return m

    def test_pin_ended_beam_support_reactions_and_zero_end_moments(self):
        m = self.beam("pin_ended")
        m.set_support(1,(1,1,1,0,0,0))
        m.set_support(2,(0,1,1,0,0,0))
        m.add_point_load(1,2,0,0,-1000,"global")
        m.set_nodal_load(2,(2400,0,0,0,0,0))
        r = solve_static(m)
        self.assertTrue(r.equilibrium_ok)
        np.testing.assert_allclose(r.reactions[[0,2,8]],[-2400,500,500],atol=1e-8)
        np.testing.assert_allclose(r.end_forces[1][[3,4,5,9,10,11]],0,atol=1e-8)
        E = next(iter(m.materials.values())).E
        A = next(iter(m.sections.values())).A
        self.assertAlmostEqual(r.U[6],2400*4/(E*A))
        self.assertAlmostEqual(r.axial[0],2400)
        self.assertEqual(connection_kind(m,1,1),"Pin")

    def test_tension_only_active_and_slack_against_parallel_frame(self):
        m = self.beam("tension_only")
        m.add_member(2,1,2)
        m.set_support(1,FIXED)
        m.set_support(2,(0,1,1,1,1,1))
        E = next(iter(m.materials.values())).E
        A = next(iter(m.sections.values())).A
        for force,state in [(1200,"active"),(-1200,"slack")]:
            m.set_nodal_load(2,(force,0,0,0,0,0))
            r = solve_static(m)
            self.assertTrue(r.equilibrium_ok)
            self.assertEqual(r.member_states[1],state)
            self.assertAlmostEqual(r.U[6],force*4/(E*A*(2 if force>0 else 1)))
            self.assertAlmostEqual(r.axial[0],max(0,force/2))
            self.assertAlmostEqual(r.axial[1],force/2 if force>0 else force)
        m.delete_member(2)
        with self.assertRaisesRegex(ValueError,r"J2 UX.*Slack members: \[1\]"):
            solve_static(m)
        m.set_nodal_load(2,(1200,0,0,0,0,0))
        m.add_uniform_load(1,wz=-10)
        with self.assertRaisesRegex(ValueError,"require nodal loading"):
            solve_static(m)

    def test_three_support_benchmark_and_visual_mapping(self):
        m = self.beam("frame")
        m.add_node(3,4,2,0)
        m.add_member(2,2,3)
        m.add_member(3,1,3)
        m.set_support(1,(1,1,1,0,0,0))
        m.set_support(2,(0,1,1,0,0,0))
        m.set_support(3,(0,0,1,0,0,0))
        m.set_nodal_load(2,(1300,750,-1500,0,0,0))
        m.set_nodal_load(3,(0,0,-2200,0,0,0))
        r=solve_static(m)
        self.assertTrue(r.equilibrium_ok)
        np.testing.assert_allclose(r.reactions[[0,2,6,7,8,12,13,14]],[-1300,0,0,-750,1500,0,0,2200],atol=1e-7)
        self.assertGreater(r.U[6],0)
        self.assertFalse(any(f.severity=="ERROR" for f in stability(m)))
        self.assertIn("free X",bearing_kind(m.supports[2]))
        self.assertIn("free X and Y",bearing_kind(m.supports[3]))
        original=m.to_dict()
        vertices,faces,colors = bearing_mesh(m,[2])
        np.testing.assert_allclose(vertices.max(axis=0)[2],m.nodes[2].z)
        self.assertEqual(len(faces),len(colors))
        xyz,_=joint_mesh(m,[2],1.,{},{2:[1,2]})
        np.testing.assert_allclose((xyz.min(axis=0)+xyz.max(axis=0))/2,m.nodes[2].coords(),atol=1e-7)
        self.assertEqual(m.to_dict(),original)

    def test_behavior_serialization_undo_and_redo(self):
        m=self.beam("frame")
        m.set_member_properties(1,behavior="pin_ended")
        self.assertEqual(StructuralModel.from_dict(m.to_dict()).members[1].behavior,"pin_ended")
        m.undo()
        self.assertEqual(m.members[1].behavior,"frame")
        m.redo()
        self.assertEqual(m.members[1].behavior,"pin_ended")
        m.delete_member(1)
        m.undo()
        self.assertEqual(m.members[1].behavior,"pin_ended")


if __name__=="__main__":
    unittest.main()
