"""Check drawing geometry, traceability, scale and native PDF output."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
import zlib

import numpy as np
from PyQt6.QtWidgets import QApplication

from core.drawing_sheets import build_package, inferred_grid, parse_grid
from rendering.drawing_sheet_pdf import Paper, export_pdf, plot_area, sheet_scale
from test_calculation_report import loaded_frame, make_run


def fixture():
    model,system = loaded_frame()
    for i,p in {4:(0,3,0),5:(4,3,0),6:(8,3,0),7:(4,0,5),8:(4,3,5),
                9:(7,2,2)}.items():
        model.add_node(i,*p)
    for i,j in [(4,5),(5,6),(1,4),(2,5),(3,6),(2,7),(5,8),(7,8),(8,9)]:
        mid = max(model.members)+1
        model.add_member(mid,i,j,material="Steel fixture",section="Report fixture",
                         group="FLOOR_BEAM" if mid<=7 else "COLUMN")
    return model,system


def build(model, record=None,run=None,grids=None):
    return build_package(model,{"name":"Fixture bridge","id":"P-1"},
                         grids or {0:None,1:None},record,run,"Current" if record else "Model only")


class DrawingSheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_projection_sections_grid_and_schedule(self):
        model,_ = fixture()
        before = model.to_dict()
        package,tags = build(model)
        self.assertEqual(before,model.to_dict())
        sheets = package.sheets
        by_number = {s.number:s for s in sheets}
        self.assertEqual(list(by_number),[f"S-{i:02}" for i in range(1,len(sheets)+1)])
        plan = by_number["S-02"].view
        self.assertEqual(set(plan.members),set(model.members))
        self.assertEqual(set(plan.nodes),set(model.nodes))
        for nid,p in plan.nodes.items():
            np.testing.assert_allclose(plan.project(p),model.nodes[nid].coords()[:2])
        long = next(s.view for s in sheets if s.title.startswith("Longitudinal elevation"))
        np.testing.assert_allclose(long.bounds()[1]-long.bounds()[0],[8,5])
        self.assertEqual(package.grids[0],((1,0.),(2,4.),(3,8.)))
        self.assertEqual(package.grids[1],(("A",0.),("B",3.)))
        for ident,number,axis,station in plan.cuts:
            target = by_number[number]
            self.assertIn(ident,target.title)
            self.assertEqual(target.view.plane,(axis,station))
            for mid,xyz in target.view.crossings:
                member = model.members[mid]
                a,b = (np.array(model.nodes[i].coords()) for i in (member.node_i,member.node_j))
                np.testing.assert_allclose(np.cross(xyz-a,b-a),0,atol=1e-9)
                self.assertAlmostEqual(xyz[axis],station)
        support = next(s for s in sheets if s.title=="Support restraint schedule")
        self.assertEqual({row[0] for row in support.rows},{1,3})
        groups = next(s for s in sheets if s.title=="Section references and member groups")
        self.assertTrue(all(row[-1]=="Dimensions unavailable" and row[6] is None for row in groups.rows))
        schedule = [row for s in sheets if s.title.startswith("Member identification") for row in s.rows]
        self.assertEqual({row[0] for row in schedule},set(model.members))
        for mid,i,j,tag,length,*_ in schedule:
            member = model.members[mid]
            self.assertEqual((i,j,tag),(member.node_i,member.node_j,tags[mid]))
            self.assertAlmostEqual(length,np.linalg.norm(np.array(model.nodes[i].coords())-model.nodes[j].coords()))

    def test_irregular_grid_and_manual_grid_validation(self):
        model,_ = fixture()
        coords = {i:np.array((i*.9,i*i*.1,i*.3)) for i in model.nodes}
        self.assertFalse(inferred_grid(coords,model.members.values(),0))
        self.assertEqual(parse_grid("Pier A=2.00\nPier B=5.5"),[("Pier A",2.),("Pier B",5.5)])
        for source in ("A=2\na=3","A=2\nB=2","A=inf","nonsense"):
            with self.assertRaises(ValueError):
                parse_grid(source)
        package,_ = build(model,grids={0:[],1:[("West",3.)]})
        self.assertEqual(package.grids,{0:(),1:(("West",3.),)})

    def test_run_selection_and_stale_analysis(self):
        model,system = loaded_frame()
        first,one = make_run(model,system,("case","DEAD"))
        second,two = make_run(model,system,("combo","Example strength"))
        p1,_ = build(model,one,first)
        p2,_ = build(model,two,second)
        self.assertNotEqual(p1.run.id,p2.run.id)
        def layer(package,kind):
            return next(s.overlay for s in package.sheets if s.kind==kind)
        np.testing.assert_allclose(layer(p2,"reactions")[0][1],1.5*layer(p1,"reactions")[0][1])
        np.testing.assert_allclose(layer(p2,"motion")[2],two[0].U[6:9])
        model.move_node(2,4.5,0,0)
        stale,_ = build(model,two,second)
        self.assertEqual(stale.analysis_status,"Stale")
        self.assertFalse(any(s.overlay is not None for s in stale.sheets))

    def test_vector_pdf_and_physical_scale(self):
        model,_ = fixture()
        package,tags = build(model)
        plan = package.sheets[1]
        paper = Paper(size="A4",landscape=True,scale="Custom",denominator=100)
        denominator,label = sheet_scale(paper,plan)
        self.assertEqual((denominator,label),(100,"1:100"))
        lo,hi = plan.view.bounds()
        self.assertAlmostEqual((hi[0]-lo[0])*1000/denominator,80)
        for options in (Paper(scale="Fit"),Paper(size="A4",landscape=False)):
            denominator,_ = sheet_scale(options,plan)
            self.assertLessEqual(np.max((hi-lo)*1000/denominator),plot_area(options,plan).width())
        with self.assertRaises(ValueError):
            sheet_scale(Paper(scale="Custom",denominator=1),plan)
        with TemporaryDirectory() as temp:
            out=Path(temp)/"package.pdf"
            export_pdf(out,paper,package,[plan,package.sheets[-1]],tags)
            data=out.read_bytes()
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertEqual(len(re.findall(rb"/Type\s*/Page\b",data)),2)
            self.assertNotIn(b"/Subtype /Image",data)
            self.assertIn(b"/Font",data)
            content = []
            for match in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream",data,re.S):
                try:
                    decoded = zlib.decompress(match[1])
                except zlib.error:
                    continue
                if b"0.283464566 0 0 -0.283464566" in decoded:
                    content.append(decoded)
            self.assertEqual(len(content),2)
            self.assertIn(b"10 0 0 10 0 0 cm",content[0])
            center = plot_area(paper,plan).center()
            x,y = center.x()-40,center.y()+15
            segments = re.findall(rb"([\d.]+) ([\d.]+) m\s+([\d.]+) ([\d.]+) l",content[0])
            self.assertTrue(any(np.allclose([float(v) for v in segment],(x,y,x+40,y),atol=1e-5)
                                for segment in segments))
            self.assertRegex(data, rb"/MediaBox\s*\[0 0 84[12](?:\.\d+)? 59[56](?:\.\d+)?\]")


if __name__=="__main__":
    unittest.main()
