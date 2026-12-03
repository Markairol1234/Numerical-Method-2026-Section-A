"""Independent reference solutions for the response and equilibrium audit."""
import unittest
from types import SimpleNamespace

import numpy as np

from analysis.frame3d_adapter import solve_static
from core.structural_model import FIXED, StructuralModel
from core.structural_response import StructuralResponse, level_chord
from core.response_verification import level_kinematics, model_input_checks, structural_benchmarks


class StructuralResponseTests(unittest.TestCase):
    def test_verification_checks_benchmarks_and_distinguishes_level_distortion(self):
        self.assertTrue(all(row[-1] == "PASS" for row in structural_benchmarks()))
        coords = {1:np.array((0.,0.,5.)),2:np.array((4.,0.,5.)),3:np.array((0.,3.,5.))}
        u = np.zeros(18)
        yaw = .003
        for nid, (x,y,_) in coords.items():
            u[6*(nid-1):6*(nid-1)+2] = (.020-y*yaw,.015+x*yaw)
        result = SimpleNamespace(U=u,index={1:0,2:1,3:2})
        fit = level_kinematics(coords,result,tuple(coords))
        np.testing.assert_allclose(fit,(yaw,0.,0.),atol=1e-12)
        result.U[12] += .004
        self.assertGreater(level_kinematics(coords,result,tuple(coords))[2],.001)
        self.assertIsNone(level_kinematics(coords,result,(1,2)))

    def test_input_verification_detects_isolated_joints_and_missing_restraints(self):
        model = StructuralModel()
        for nid in (1,2,3):
            model.add_node(nid,nid,0,0)
        model.add_member(1,1,2)
        model.set_support(1,FIXED)
        self.assertEqual(model_input_checks(model),(2,["Joint 3 is isolated."]))
        model.set_support(1,(1,1,1,0,0,0))
        self.assertTrue(any("3/6" in issue for issue in model_input_checks(model)[1]))

    def test_level_uses_real_joint_motion_without_diaphragm_assumption(self):
        coords = {1:np.array((0.,0.,5.)),2:np.array((4.,0.,5.))}
        u = np.zeros(12)
        u[1],u[7] = .03,.13
        result = SimpleNamespace(U=u,index={1:0,2:1})
        pair = level_chord(coords,result,(1,2))
        self.assertEqual(pair[:2],(1,2))
        self.assertAlmostEqual(pair[-1],np.arctan2(.1,4.))
        self.assertIsNone(level_chord(coords,result,(1,)))

    def test_vertical_member_cut_and_reaction_with_distributed_and_point_loads(self):
        for reverse in (False,True):
            with self.subTest(reverse=reverse):
                model = StructuralModel()
                model.add_node(1,0,0,0)
                model.add_node(2,0,0,4)
                model.add_member(10,2 if reverse else 1,1 if reverse else 2,beta=32)
                model.set_support(1,FIXED)
                model.set_nodal_load(2,(1000.,0.,0.,0.,300.,0.))
                model.add_uniform_load(10,wx=100.,system="global")
                model.add_point_load(10,2.,500.,0.,0.,system="global")
                result = solve_static(model)
                audit = StructuralResponse(model,result)
                app,react,err,*_ = audit.balance(np.zeros(3))
                np.testing.assert_allclose(app,(1900,0,0,0,6100,0))
                np.testing.assert_allclose(react,-app,atol=1e-8)
                np.testing.assert_allclose(err,0,atol=1e-8)
                nodal,_,above,_,cut,error,*_ = audit.level(2.)
                np.testing.assert_allclose(nodal,0)
                self.assertAlmostEqual(above[0],1700.)
                self.assertAlmostEqual(above[4],2500.)
                np.testing.assert_allclose(cut,-above,atol=1e-8)
                np.testing.assert_allclose(error,0,atol=1e-8)
                self.assertTrue(audit.transforms[0][-1])
                self.assertTrue(all(np.all(np.abs(r)<=audit.joint_limit[n]) for n,r in audit.joint_residual.items()))
                result.reactions[0] += 123.0
                altered = StructuralResponse(model,result)
                p = np.asarray((5.,-2.,7.))
                first, second = (altered.balance(q)[2] for q in (np.zeros(3),p))
                np.testing.assert_allclose(second[:3],first[:3],atol=1e-8)
                np.testing.assert_allclose(second[3:],first[3:]-np.cross(p,first[:3]),atol=1e-8)
                self.assertGreater(abs(second[0]),altered.balance(p)[3][0])

    def test_simply_supported_uniform_load_and_no_restrained_moment(self):
        model = StructuralModel()
        model.add_node(1,0,0,0)
        model.add_node(2,4,0,0)
        model.add_member(10,1,2)
        model.set_support(1,(1,1,1,1,0,0))
        model.set_support(2,(0,1,1,0,0,0))
        model.add_uniform_load(10,wz=-1000,system="local")
        audit = StructuralResponse(model,solve_static(model))
        self.assertAlmostEqual(audit.reactions[1][2],2000)
        self.assertAlmostEqual(audit.reactions[2][2],2000)
        self.assertFalse(audit.restraints[2][4])
        np.testing.assert_allclose(audit.balance(np.zeros(3))[2],0,atol=1e-8)

    def test_simple_axial_stiffness_and_rotated_axis_error(self):
        model = StructuralModel()
        model.add_node(1,0,0,0)
        model.add_node(2,3,0,4)
        model.add_member(10,1,2,beta=21)
        model.set_support(1,FIXED)
        axis = np.asarray((.6,0,.8))
        force = 4000.
        model.set_nodal_load(2,(*tuple(axis*force),0,0,0))
        solved = solve_static(model)
        member = model.members[10]
        axial = force*5/(model.sections[member.section].A*model.materials[member.material].E)
        np.testing.assert_allclose(solved.U[6:9],axis*axial,atol=1e-10)
        np.testing.assert_allclose(StructuralResponse(model,solved).balance(np.zeros(3))[2],0,atol=1e-8)
        solved.members[0]["R"] = solved.members[0]["R"][[1,0,2],:]
        self.assertFalse(StructuralResponse(model,solved).transforms[0][-1])
