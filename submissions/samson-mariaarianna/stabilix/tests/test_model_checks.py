"""Defective-model, numerical conditioning, and fingerprint regressions."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.model_checks import fingerprint,inspect_model,safe_aliases,stability
from core.structural_model import FIXED,StructuralModel


class ModelChecksTests(unittest.TestCase):
    def beam(self):
        m=StructuralModel()
        m.add_node(1,0,0,0)
        m.add_node(2,4,0,0)
        m.add_member(5,1,2)
        m.set_support(1,FIXED)
        return m

    def test_intentional_release_is_reported_without_modifying_model(self):
        model=self.beam()
        model.set_member_releases(5,(0,)*6,(0,0,0,1,0,0))
        before=fingerprint(model)
        results=inspect_model(model)
        self.assertTrue(any("unloaded free" in f.message for f in results))
        self.assertFalse(any(f.severity=="ERROR" for f in results))
        self.assertEqual(before,fingerprint(model))
        model.set_nodal_load(2,(0,0,0,25,0,0))
        self.assertTrue(any(f.severity=="ERROR" and "J2 RX" in f.message for f in inspect_model(model)))

    def test_reports_defective_geometry_flags_and_alias(self):
        model=self.beam()
        model.add_node(3,4+1e-6,0,0)
        model.add_member(6,2,3)
        model.supports[1]=(1,1,1,2,0,0)
        model.members[6].releases_j=(1,0)
        target=model.members[6].section
        model.members[6].section=" "+target.lower()+" "
        self.assertEqual(safe_aliases(model),[(6,"section"," "+target.lower()+" ",target)])
        messages="\n".join(f.message for f in inspect_model(model,tolerance=1e-5))
        for expected in ("six binary global","six binary local","Joints 2","Member 6, I 2 / J 3: length"):
            self.assertIn(expected,messages)
        self.assertNotEqual(model.members[6].section,target)

    def test_mechanism_is_an_error_conditioning_is_a_warning(self):
        model=self.beam()
        model.supports[1]=(1,1,1,0,0,0)
        self.assertTrue(any(f.severity=="ERROR" and "near-zero stiffness mode" in f.message for f in stability(model)))
        model=self.beam()
        model.add_node(3,8,0,0)
        model.add_material("Compliant",2e2,80.,7800.)
        model.set_member_properties(5,material="Compliant")
        model.add_member(6,2,3)
        self.assertTrue(any(f.severity=="WARNING" and "Poor scaled" in f.message for f in stability(model)))

    def test_invalid_support_does_not_mask_other_errors(self):
        model=self.beam()
        model.supports[1]=(1,1,1,0,0,0,1)
        model.sections[model.members[5].section].A=-.01
        model.uniform_loads=[(5,)]
        model.nodal_loads[2]=(0,0,"bad",0,0,0)
        findings=inspect_model(model)
        errors="\n".join(f.message for f in findings if f.severity=="ERROR")
        for text in ("six binary global", "positive finite material and section", "Invalid uniform load record", "six finite global load"):
            self.assertIn(text,errors)
        self.assertFalse(any(f.area=="Stiffness" for f in findings))

    def test_fingerprint_and_history_round_trip(self):
        m=self.beam()
        base=fingerprint(m,"static",("case","DEAD"))
        self.assertNotEqual(base,fingerprint(m,"modal",5))
        self.assertNotEqual(base,fingerprint(m,"static",("combo","Dead")))
        m.model_check_history["last_success"]={"fingerprint":base}
        self.assertEqual(base,fingerprint(m,"static",("case","DEAD")))
        with TemporaryDirectory() as root:
            path=str(Path(root)/"model.json")
            m.save_json(path)
            restored=StructuralModel.load_json(path)
            self.assertEqual(restored.model_check_history,m.model_check_history)
            self.assertEqual(fingerprint(restored,"static",("case","DEAD")),base)
        m.dashboard_loads={"combinations":[{"name":"Demo","factor":1.25}]}
        self.assertNotEqual(base,fingerprint(m,"static",("case","DEAD")))
