"""Regression tests for the independent validation suite."""
import unittest

from core.solver_benchmarks import (DEFAULTS, PROVISIONAL_RELATIVE, SCENARIOS, Measurement,
                                    invalid_tests, refinement, run_benchmark)


class IndependentSolverValidation(unittest.TestCase):
    tolerances={key:(absolute,PROVISIONAL_RELATIVE) for key,absolute in DEFAULTS.items()}

    def test_each_fixture_agrees_and_has_independent_global_balance(self):
        for family, scenarios in SCENARIOS.items():
            for scenario in scenarios:
                with self.subTest(scenario=scenario):
                    report=run_benchmark(family,scenario,self.tolerances)
                    self.assertEqual(report["status"],"PASS",report)
                    self.assertEqual(sum(row["category"].startswith("equilibrium") for row in report["rows"]),6)
                    self.assertTrue(any(row["category"].startswith("internal") for row in report["rows"]))
                    self.assertEqual(len(report["configuration"]["solver_sha256"]),64)

    def test_near_zero_uses_absolute_tolerance_only(self):
        tol={"translation_m":(1e-6,.5)}
        good=Measurement("zero","translation_m",0,1e-7).compare(tol)
        bad=Measurement("near zero","translation_m",1e-8,1.02e-6).compare(tol)
        self.assertIsNone(good["relative_percent"])
        self.assertEqual(good["status"],"PASS")
        self.assertEqual(bad["status"],"FAIL")
        self.assertEqual(bad["limit"],1e-6)

    def test_invalid_models_fail_preflight_and_refinement_reuses_physical_stations(self):
        self.assertEqual(len(invalid_tests()),10)
        self.assertTrue(all(row["status"]=="PASS" for row in invalid_tests()))
        rows=refinement("Simply supported beam","Eccentric point",self.tolerances,1.)
        self.assertEqual(len({row["elements"] for row in rows}),3)
        self.assertTrue(all(row["status"]=="PASS" for row in rows))
        peak=[row for row in rows if row["name"].startswith("Peak UZ")]
        self.assertEqual(len(peak),3)
        self.assertIsNone(peak[0]["change"])
        self.assertLess(max(row["change"] for row in peak[1:]),1e-9)
