"""Solver-backed regressions for the filled member diagrams."""
import unittest
import numpy as np

from analysis.frame3d_adapter import solve_static
from core.dashboard_load_analysis import member_force_profile
from core.structural_model import StructuralModel
from rendering.force_diagrams import NEGATIVE, POSITIVE, force_ribbon


class ForceRibbonTests(unittest.TestCase):
    def model(self, uniform=True):
        model = StructuralModel()
        model.add_node(1,0,0,0)
        model.add_node(2,4,0,0)
        model.add_member(10,1,2)
        model.set_support(1,(1,1,1,1,0,0))
        model.set_support(2,(0,1,1,0,0,0))
        if uniform:
            model.add_uniform_load(10,wz=-1000,system="local")
        else:
            model.add_point_load(10,1,0,0,-1000,system="local")
        solved = solve_static(model)
        self.assertTrue(solved.ok, solved.message)
        return member_force_profile(model, solved, 10, subdivisions=3, include_zeros=True)

    def ribbon(self, profile, component, scale):
        return force_ribbon(np.zeros(3),np.array((4,0,0)),4,np.array((0,0,1)),
                            profile,component,scale,2000)

    def test_uniform_force_signs_and_parabolic_station_values(self):
        profile = self.model()
        stations, values = profile[0]
        np.testing.assert_allclose(values[:,2], -2000+1000*stations, atol=1e-8)
        np.testing.assert_allclose(values[:,4], -2000*stations+500*stations**2, atol=1e-8)
        self.assertTrue(np.any(np.isclose(stations,2.)))
        faces, colors, _, _ = self.ribbon(profile,2,.001)
        self.assertEqual({color[:3] for color in colors}, {POSITIVE,NEGATIVE})
        self.assertTrue(all(np.all(np.asarray(triangle)[:,2] >= 0) or np.all(np.asarray(triangle)[:,2] <= 0)
                            for triangle in faces))
        _, _, outline, _ = self.ribbon(profile,4,.001)
        _, _, scaled, _ = self.ribbon(profile,4,.002)
        np.testing.assert_allclose(np.asarray(scaled)[:,2], 2*np.asarray(outline)[:,2])
        self.assertAlmostEqual(np.asarray(outline)[:,2].min(), -2.)

    def test_point_load_keeps_both_limiting_values(self):
        profile = self.model(uniform=False)
        self.assertEqual(profile[0][0][-1], profile[1][0][0])
        faces, _, lines, _ = self.ribbon(profile,2,.001)
        self.assertFalse(any(np.asarray(face)[:,0].min() < 1 < np.asarray(face)[:,0].max() for face in faces))
        jump = next((a,b) for a,b in zip(lines[::2],lines[1::2]) if a[0] == b[0] == 1)
        np.testing.assert_allclose([jump[0][2],jump[1][2]], [-.75,.25],atol=1e-8)

    def test_fixed_beam_moment_includes_both_exact_zero_crossings(self):
        model = StructuralModel()
        model.add_node(1, 0, 0, 0)
        model.add_node(2, 4, 0, 0)
        model.add_member(10, 1, 2)
        for node in (1,2):
            model.set_support(node, (1,1,1,1,1,1))
        model.add_uniform_load(10, wz=-1000, system="local")
        result = solve_static(model)
        (stations, values), = member_force_profile(model, result, 10, include_zeros=True)
        zeros = stations[np.isclose(values[:,4], 0., atol=1e-8)]
        np.testing.assert_allclose(zeros, 2*(1+np.array([-1.,1.])/np.sqrt(3)))
