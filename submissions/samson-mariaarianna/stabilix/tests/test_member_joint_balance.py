"""Checks against solved 3D joint actions and independent free-body totals."""
import unittest

import numpy as np

from analysis.frame3d_adapter import solve_static
from core.member_joint_balance import joint_balance
from core.structural_model import FIXED, StructuralModel


class JointBalanceTests(unittest.TestCase):
    def test_rotated_member_load_and_released_end(self):
        model = StructuralModel()
        model.add_node(1, 0, 0, 0)
        model.add_node(2, 3, 0, 4)
        # Local y is global Y for this inclined element.
        model.add_member(11, 1, 2, releases_j=(0, 0, 0, 0, 1, 0))
        model.set_support(1, FIXED)
        model.add_uniform_load(11, wy=100, system="local")
        applied = np.array((-200, 300, -900, 25, 0, 40))
        model.set_nodal_load(2, applied)
        result = solve_static(model)

        tip = joint_balance(model, result, 2)
        np.testing.assert_allclose(tip.applied, applied)
        np.testing.assert_allclose(tip.reaction, 0)
        self.assertEqual([(action.member_id, action.end) for action in tip.member_actions], [(11, "J")])
        np.testing.assert_allclose(tip.member_actions[0].global_action, -applied, atol=1e-7)
        # Distributed loading enters the assembled vector but is already
        # accounted for by the member end actions in the joint balance.
        self.assertNotEqual(result.F[6 + 1], tip.applied[1])
        self.assertEqual(tip.member_actions[0].global_action[4], 0)
        self.assertTrue(tip.balanced)

        support = joint_balance(model, result, 1)
        expected = np.array((200, -800, 900, 2175, -1900, -1690))
        np.testing.assert_allclose(support.reaction, expected, atol=1e-7)
        np.testing.assert_allclose(support.member_total, -expected, atol=1e-7)
        np.testing.assert_allclose(support.applied, 0)
        self.assertTrue(support.balanced)

    def test_multiple_member_actions_and_residual_flag(self):
        model = StructuralModel()
        for node_id, x in enumerate((0, 2, 4), start=1):
            model.add_node(node_id, x, 0, 0)
        model.add_member(11, 1, 2)
        model.add_member(12, 2, 3)
        model.set_support(1, FIXED)
        model.add_point_load(12, 1, 0, 0, -200)
        model.set_nodal_load(2, (100, 400, 0, 0, 0, 0))
        result = solve_static(model)
        joint = joint_balance(model, result, 2)

        self.assertEqual([(action.member_id, action.end) for action in joint.member_actions],
                         [(11, "J"), (12, "I")])
        self.assertTrue(joint.balanced)
        np.testing.assert_allclose(joint.residual, 0, atol=1e-7)

        result.end_forces[12][2] += 1
        joint = joint_balance(model, result, 2)
        self.assertAlmostEqual(joint.residual[2], -1)
        self.assertFalse(joint.balanced)
