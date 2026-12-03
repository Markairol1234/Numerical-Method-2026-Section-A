"""Exercise report traceability against solved load snapshots and exported files."""
from csv import DictReader
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

import numpy as np
from PyQt6.QtWidgets import QApplication

from analysis.frame3d_adapter import solve_static
from core.calculation_report import CAPACITY, RunIdentity, Table, build_report, current_record
from core.dashboard_load_analysis import prepare, restore_loads, serialize_loads
from core.solver_benchmarks import DEFAULTS, PROVISIONAL_RELATIVE, SCENARIOS, run_benchmark
from core.structural_model import FIXED, StructuralModel
from core.structural_response import StructuralResponse
from core.vehicle_analysis import solve_vehicle
from editors.calculation_report_export import export_report


def loaded_frame(count=3):
    model = StructuralModel()
    model.add_material("Steel fixture",200e9,77e9,7850.)
    model.add_section("Report fixture",.02,2e-4,1e-4,3e-5)
    for i in range(count):
        model.add_node(i+1,4*i,0,0)
        if i:
            model.add_member(i,i,i+1,material="Steel fixture",section="Report fixture",group="DECK_CHORD")
    model.set_support(1,FIXED)
    model.set_support(count,FIXED)
    system = restore_loads(model,None)
    system.cases["DEAD"].self_weight = True
    system.add_assignment("DEAD","nodal","Fixture load","Test input",12,"kN",(0,0,-1),target=2)
    system.combinations.append(dict(name="Example strength",type="strength",source="Test inputs",
                                     applicability="Regression fixture",direction="-Z",factors={"DEAD":1.5}))
    model.dashboard_loads = serialize_loads(system)
    return model,system


def make_run(model,system,key):
    run = RunIdentity.start(model,key)
    snapshot,transfers = prepare(system,key)
    result = solve_static(snapshot)
    run.finish("CURRENT")
    assert result.ok and result.equilibrium_ok
    return run,(result,snapshot,transfers)


def find(report,title):
    return next(block for _,items in report.sections for block in items
                if isinstance(block,Table) and block.title==title)


class CalculationReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def report(self,model,key,run,record,validations=()):
        valid = current_record(model,key,run,record,run.stamp)
        return build_report(model,key,run,valid,{key:run.status},validations,1e-5,
                            (1,2,3),(),{"name":"Fixture project","id":"F1"})

    def test_case_combo_and_validation_data(self):
        model,system = loaded_frame()
        key = ("case","DEAD")
        run,record = make_run(model,system,key)
        tolerances = {kind:(value,PROVISIONAL_RELATIVE) for kind,value in DEFAULTS.items()}
        benchmarks = [run_benchmark(family,scenarios[0],tolerances) for family,scenarios in SCENARIOS.items()]
        checks = dict(operation="suite",software={"solver_sha256":run.solver},benchmarks=benchmarks,
                      refinement=[],invalid_models=[],tolerance_status="Provisional")
        report = self.report(model,key,run,record,[checks])
        self.assertEqual(report.status,"CURRENT")
        self.assertIn(("Project ID","F1"),find(report,"Traceability").rows)
        result,snapshot,_ = record
        rx = find(report,"Support reactions").rows
        self.assertEqual({row[1] for row in rx},{1,3})
        for row in rx:
            offset = 6*result.index[row[1]]
            np.testing.assert_allclose(row[3:],result.reactions[offset:offset+6]/1000)
        end = find(report,"Local end actions").rows
        self.assertEqual(len(end),4)
        np.testing.assert_allclose(end[0][5:],result.end_forces[1][:6]/1000)
        np.testing.assert_allclose(find(report,"Global nodal displacement").rows[1][2:8],
                                   result.U[6*result.index[2]:6*result.index[2]+6])
        deflection = next(row for row in find(report,"Member transverse deflection extrema").rows
                          if row[1:3] == (1,"uz"))
        self.assertLess(deflection[3], 0.)
        self.assertTrue(0. < deflection[4] < 4.)
        independently = StructuralResponse(snapshot,result).balance(np.array([1,2,3]))
        np.testing.assert_allclose([row[5] for row in find(report,"Independent action balance").rows],
                                   independently[2]/1000)
        self.assertEqual(len(find(report,"Benchmark comparisons").rows),sum(len(b["rows"]) for b in benchmarks))
        self.assertTrue(find(report,"Automatic self-weight calculations").rows)
        self.assertTrue(report.figures)
        ckey = ("combo","Example strength")
        combo_run,combo_record = make_run(model,system,ckey)
        combo = self.report(model,ckey,combo_run,combo_record)
        self.assertNotEqual(run.id,combo_run.id)
        self.assertTrue(all("Example strength" in caption for caption,_ in combo.figures))
        self.assertAlmostEqual(find(combo,"Support reactions").rows[0][5],1.5*rx[0][5])

    def test_invalid_warning_and_stale_exclude_structural_results(self):
        model,system = loaded_frame()
        key = ("case","DEAD")
        run,record = make_run(model,system,key)
        model.add_node(99,20,20,20)
        stale = self.report(model,key,run,record)
        self.assertEqual(stale.status,"STALE")
        self.assertFalse(stale.figures)
        self.assertTrue(any("99" in row[2] for row in find(stale,"Diagnostic findings").rows))
        self.assertRaises(StopIteration,find,stale,"Support reactions")
        model.set_support(1,(False,)*6)
        model.set_support(3,(False,)*6)
        failed = RunIdentity.start(model,key)
        with self.assertRaises(ValueError) as error:
            prepare(system,key)
        failed.finish("FAILED",str(error.exception))
        diagnostic = self.report(model,key,failed,None)
        self.assertEqual(diagnostic.status,"FAILED")
        self.assertTrue(any(row[0]=="Critical" for row in find(diagnostic,"Diagnostic findings").rows))
        self.assertIn(("Member design and capacity",(CAPACITY,)),diagnostic.sections)

    def test_moving_envelope_preserves_governing_vehicle_positions(self):
        model,system = loaded_frame()
        system.vehicles.append(dict(name="Test vehicle",path=[1,2],reverse=False,axles=[(0.,20.)],
                                    start=0.,end=8.,step=2.))
        model.dashboard_loads = serialize_loads(system)
        key = ("moving","Test vehicle")
        run = RunIdentity.start(model,key)
        snapshot,transfers = prepare(system,key)
        result = solve_vehicle(snapshot,snapshot.vehicle,lambda _message:None,lambda:False)
        run.finish("CURRENT")
        report = self.report(model,key,run,(result,snapshot,transfers))
        self.assertEqual(report.status,"CURRENT")
        row = next(row for row in find(report,"Member envelopes").rows if row[1:3]==(1,"My"))
        low,high,lower_station,upper_station = result.members[1]
        np.testing.assert_allclose([row[4],row[5],row[7],row[8]],
                                  [low[4]/1000,lower_station[4],high[4]/1000,upper_station[4]])
        self.assertRaises(StopIteration,find,report,"Independent action balance")

    def test_large_numerical_tables_and_export_formats(self):
        model,system = loaded_frame(160)
        key = ("case","DEAD")
        run,record = make_run(model,system,key)
        report = self.report(model,key,run,record)
        with TemporaryDirectory() as temp:
            for suffix,kind in (("pdf","PDF"),("docx","DOCX"),("zip","CSV archive")):
                export_report(Path(temp)/f"out.{suffix}",report,kind)
            data = (Path(temp)/"out.pdf").read_bytes()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertIn(b"/Subtype /Image",data)
            with ZipFile(Path(temp)/"out.docx") as archive:
                self.assertIsNone(archive.testzip())
                document = ElementTree.fromstring(archive.read("word/document.xml"))
                self.assertIn(run.id," ".join(document.itertext()))
                self.assertTrue(any(name.endswith(".png") for name in archive.namelist()))
            with ZipFile(Path(temp)/"out.zip") as archive:
                name = next(name for name in archive.namelist() if "Local_end_actions" in name)
                rows = list(DictReader(archive.read(name).decode("utf-8-sig").splitlines()))
                self.assertEqual(len(rows),318)
                self.assertTrue(all(row["Report ID"]==report.id and row["Load set"]=="Case / DEAD" for row in rows))
                self.assertEqual(float(rows[0]["FZ (kN)"]),find(report,"Local end actions").rows[0][7])


if __name__ == "__main__":
    unittest.main()
