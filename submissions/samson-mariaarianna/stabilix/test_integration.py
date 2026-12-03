"""test_integration.py

Tests the live structural modeling integration (core logic, no GUI).
Run: python test_integration.py
"""
import sys
import os
import json
import tempfile

# Make local modules importable
sys.path.insert(0, os.path.dirname(__file__))

from core.structural_model import StructuralModel, DEFAULT_MATERIAL, DEFAULT_SECTION, PINNED, FIXED
from analysis.frame3d_adapter import solve_static, solve_modal


def test_node_crud():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 1, 0, 0)
    m.add_node(3, 0, 1, 0)
    assert len(m.nodes) == 3
    assert m.nodes[1].x == 0.0
    # move node
    m.move_node(1, 5.0, 5.0, 5.0)
    assert m.nodes[1].x == 5.0
    assert m.nodes[1].y == 5.0
    assert m.nodes[1].z == 5.0
    assert m.revision > 0
    # delete node
    m.delete_node(3)
    assert len(m.nodes) == 2
    assert 3 not in m.nodes
    print("PASS test_node_crud")


def test_member_crud():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 1, 0, 0)
    m.add_node(3, 0, 1, 0)
    m.add_member(10, 1, 2)
    m.add_member(20, 2, 3)
    assert len(m.members) == 2
    assert m.members[10].node_i == 1
    assert m.members[10].node_j == 2
    # change connectivity
    m.set_member_connectivity(10, 1, 3)
    assert m.members[10].node_i == 1
    assert m.members[10].node_j == 3
    # delete member
    m.delete_member(20)
    assert len(m.members) == 1
    assert 20 not in m.members
    print("PASS test_member_crud")


def test_member_properties():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 1, 0, 0)
    m.add_member(10, 1, 2, material="STEEL", section="W12", beta=15.0)
    assert m.members[10].material == "STEEL"
    assert m.members[10].section == "W12"
    assert m.members[10].beta == 15.0
    m.set_member_properties(10, material="CONCRETE", beta=30.0)
    assert m.members[10].material == "CONCRETE"
    assert m.members[10].beta == 30.0
    # section still W12 (unchanged)
    assert m.members[10].section == "W12"
    # releases
    m.set_member_releases(10, (1, 0, 0, 0, 0, 0), (0, 1, 0, 0, 0, 0))
    assert m.members[10].releases_i == (1, 0, 0, 0, 0, 0)
    assert m.members[10].releases_j == (0, 1, 0, 0, 0, 0)
    print("PASS test_member_properties")


def test_supports():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.set_support(1, PINNED)
    assert m.supports[1] == PINNED
    m.set_support(1, FIXED)
    assert m.supports[1] == FIXED
    m.delete_support(1)
    assert 1 not in m.supports
    print("PASS test_supports")


def test_loads():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.set_nodal_load(1, (100.0, 0.0, -500.0, 0.0, 0.0, 0.0))
    assert m.nodal_loads[1] == (100.0, 0.0, -500.0, 0.0, 0.0, 0.0)
    try:
        m.add_uniform_load(999, 0.0, 0.0, -1000.0, "global")
        assert False, "should have raised"
    except ValueError:
        pass
    print("PASS test_loads")


def test_undo_redo():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    rev_before = m.revision
    assert m.can_undo()
    m.undo()
    assert len(m.nodes) == 0
    assert m.can_redo()
    m.redo()
    assert len(m.nodes) == 1
    assert m.revision > rev_before
    # After redo, the op is back in _undo, so can_undo is True
    assert m.can_undo()
    print("PASS test_undo_redo")


def test_save_load():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 3, 4, 0)
    m.add_member(10, 1, 2, material="STEEL", section="W12")
    m.set_support(1, PINNED)
    m.set_nodal_load(2, (0.0, 0.0, -1000.0, 0.0, 0.0, 0.0))
    rev = m.revision

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
        path = f.name
    try:
        m.save_json(path)
        m2 = StructuralModel.load_json(path)
        assert len(m2.nodes) == 2
        assert len(m2.members) == 1
        assert m2.nodes[1].x == 0.0
        assert m2.nodes[2].x == 3.0
        assert m2.members[10].material == "STEEL"
        assert m2.members[10].section == "W12"
        assert m2.supports[1] == PINNED
        assert m2.nodal_loads[2] == (0.0, 0.0, -1000.0, 0.0, 0.0, 0.0)
        assert m2.revision == 0  # reset on load
    finally:
        os.unlink(path)
    print("PASS test_save_load")


def test_static_analysis():
    """Simple cantilever: 2 nodes, 1 member, FIXED at base, transverse load at tip.
    Stable because FIXED support restrains all 6 DOFs at the base."""
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 3, 0, 0)
    m.add_member(1, 1, 2)
    m.materials["STEEL"] = type(m.materials[DEFAULT_MATERIAL])("STEEL", 200e9, 77e9, 7850.0)
    m.sections["W12"] = type(m.sections[DEFAULT_SECTION])("W12", 0.1, 0.001, 0.001, 1e-4)
    m.set_member_properties(1, material="STEEL", section="W12", record=False)
    # FIXED support at base (all 6 DOFs) -> stable cantilever
    m.set_support(1, FIXED)
    # Transverse point load at tip (downward Z)
    m.set_nodal_load(2, (0.0, 0.0, -10000.0, 0.0, 0.0, 0.0))

    result = solve_static(m)
    assert result.ok
    assert result.dof == 12
    assert result.equilibrium_ok
    # Tip should move downward (negative Z)
    u2 = result.U[6:12]  # node 2 is index 1
    assert u2[2] < 0, f"tip should move down, got uz={u2[2]}"
    # Reaction at base should balance the applied load (+10000 in Z)
    r1 = result.reactions[0:6]
    assert abs(r1[2] - 10000.0) < 1.0, f"base reaction Z: {r1[2]}"
    print("PASS test_static_analysis")


def test_modal_analysis():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 1, 0, 0)
    m.add_member(1, 1, 2)
    m.materials["STEEL"] = type(m.materials[DEFAULT_MATERIAL])("STEEL", 200e9, 77e9, 7850.0)
    m.sections["W12"] = type(m.sections[DEFAULT_SECTION])("W12", 0.01, 1e-4, 1e-4, 1e-5)
    m.set_member_properties(1, material="STEEL", section="W12", record=False)
    m.set_support(1, FIXED)

    result = solve_modal(m, n_modes=3)
    assert result.ok
    assert len(result.freqs) == 3
    assert all(f > 0 for f in result.freqs)
    print("PASS test_modal_analysis")


def test_validation_report():
    m = StructuralModel()
    warns = m.validation_report()
    assert "Model is empty" in warns[0]
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 1, 0, 0)
    m.add_member(1, 1, 2)
    warns = m.validation_report()
    assert any("unassigned" in w.lower() for w in warns)
    # Assign real props -> fewer warnings
    m.materials["STEEL"] = type(m.materials[DEFAULT_MATERIAL])("STEEL", 200e9, 77e9, 7850.0)
    m.sections["W12"] = type(m.sections[DEFAULT_SECTION])("W12", 0.01, 1e-4, 1e-4, 1e-5)
    m.set_member_properties(1, material="STEEL", section="W12", record=False)
    m.set_support(1, PINNED)
    m.set_support(2, PINNED)
    warns = m.validation_report()
    assert not any("unassigned" in w.lower() for w in warns)
    assert not any("no supports" in w.lower() for w in warns)
    print("PASS test_validation_report")


def test_bridge_model_load():
    """Verify the bridge geometry seeds correctly (319 nodes, 852 members)."""
    from pathlib import Path
    import importlib.util
    spec = importlib.util.spec_from_file_location("bridge_dashboard", "bridge_dashboard.py")
    # Skip - just test the model seeds from frame3d solver directly
    spec = importlib.util.spec_from_file_location("f3d", "frame3d_analysis/frame3d_analysis_1.1.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    node_ids, index, members = mod.build_model()
    assert len(node_ids) == 319
    assert len(members) == 852
    print("PASS test_bridge_model_load")


def test_results_outdated_on_edit():
    m = StructuralModel()
    m.add_node(1, 0, 0, 0)
    m.add_node(2, 1, 0, 0)
    m.add_member(1, 1, 2)
    assert m.results.outdated
    m.move_node(1, 0.5, 0, 0)
    assert m.results.outdated
    print("PASS test_results_outdated_on_edit")


if __name__ == "__main__":
    test_node_crud()
    test_member_crud()
    test_member_properties()
    test_supports()
    test_loads()
    test_undo_redo()
    test_save_load()
    test_static_analysis()
    test_modal_analysis()
    test_validation_report()
    test_bridge_model_load()
    test_results_outdated_on_edit()
    print("\nALL TESTS PASSED")
