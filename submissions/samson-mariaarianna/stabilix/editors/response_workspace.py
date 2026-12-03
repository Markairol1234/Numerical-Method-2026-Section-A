"""Response and equilibrium workspace for selected solved load sets."""
from dataclasses import dataclass

import numpy as np
from PyQt6.QtCore import QSignalBlocker, QTimer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel,
                             QInputDialog, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from core.structural_response import StructuralResponse, level_chord
from core.response_verification import level_kinematics, model_input_checks, structural_benchmarks
from editors.result_display import compact_result_font, result_number
from rendering.bridge_displacement_geometry import arrow, moment_arrow, references
from rendering.result_palette import rgb


COMPONENTS = ("FX","FY","FZ","MX","MY","MZ")
UNITS = ("kN",)*3 + ("kN·m",)*3


def display(value):
    return result_number(value/1000,signed=True)


def status(passed):
    return "PASS" if passed else "CHECK"


@dataclass(frozen=True)
class Level:
    name: str
    elevation: float
    joints: tuple


class ResponseWorkspace:
    def __init__(self, window):
        from editors.load_assignment import table

        self.window = window
        self.audit = self.record = None
        self.selected = None
        self.levels = []
        self.custom = []
        self.visuals = []
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.page = QWidget()
        layout = QVBoxLayout(self.page)
        self.caption = QLabel()
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.reference = QComboBox()
        self.reference.addItem("Global origin",None)
        self.reference.addItem("Custom coordinates","custom")
        self.reference.currentIndexChanged.connect(self.update_results)
        row.addWidget(QLabel("Moment reference"))
        row.addWidget(self.reference)
        self.coordinates = []
        for name in "XYZ":
            coordinate = QDoubleSpinBox()
            coordinate.setDecimals(3)
            coordinate.setRange(-1e7,1e7)
            coordinate.setPrefix(name+" ")
            coordinate.setSuffix(" m")
            coordinate.setKeyboardTracking(False)
            coordinate.valueChanged.connect(self.update_results)
            row.addWidget(coordinate)
            self.coordinates.append(coordinate)
        add = QPushButton("Define reference level")
        add.clicked.connect(self.define_level)
        row.addWidget(add)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs,1)
        self.tables = {}
        for name, headers in (
            ("Global equilibrium",("Quantity","Applied","Restrained reactions","Independent residual","Tolerance","Assembled residual")),
            ("Reference levels",("Level","Z (m)","Joint loads FX/FY/FZ","Member loads FX/FY/FZ","Level total FX/FY/FZ","Applied above FX/FY","Upper reactions FX/FY",
                                "Cut demand FX/FY","Solved cut FX/FY","Force residual FX/FY/FZ","Moment residual MX/MY/MZ","Cut check")),
            ("Supports",("Joint","Load set",*COMPONENTS,"Restrained DOFs")),
            ("Level movement",("Level","Joint pair","First UX / UY (mm)","Second UX / UY (mm)","Relative UX / UY (mm)","Chord (m)","Chord yaw (mrad)","Planar fit yaw (mrad)","Fit RMS / max (mm)")),
            ("Transformations",("Member","Local x (global)","Orthogonality","Handedness","Axes","T blocks","DOF map","U round trip (SI)",
                                "Force rel.","Work rel.","Release rel.","Status")),
            ("Joint residuals",("Joint",*COMPONENTS,"Equilibrium")),
            ("Benchmarks",("Fixture","Quantity and unit","Closed-form","Solver","Status")),
            ("Verification",("Check","Status","Basis"))):
            grid = table(headers)
            grid.setAlternatingRowColors(True)
            compact_result_font(grid, grid.horizontalHeader())
            self.tables[name] = grid
            self.tabs.addTab(grid,name)
            if name == "Verification":
                grid.setColumnWidth(0,180)
                grid.setColumnWidth(1,200)
                grid.horizontalHeader().setStretchLastSection(True)
        for name in ("Supports","Transformations","Reference levels","Level movement","Joint residuals"):
            self.tables[name].cellClicked.connect(lambda row,_,source=name:self.pick(source,row))
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        overlay = QHBoxLayout()
        layout.addLayout(overlay)
        self.controls = {}
        for key, label in (("applied","External forces"),("reaction","Reaction forces"),("moment","Reaction moments"),
                           ("section","Reference cuts"),("shear","Cut shear"),("axis","Reference and member axes"),("chord","Level chord")):
            box = QCheckBox(label)
            box.toggled.connect(self.draw)
            overlay.addWidget(box)
            self.controls[key] = box
        window.analysis_tabs.addTab(self.page,"Building Response and Equilibrium")
        window.analysis_tabs.currentChanged.connect(self.queue)
        window.analysis_dock.visibilityChanged.connect(self.queue)
        window.load_assignment.selection.currentIndexChanged.connect(self.queue)
        window.structural_viewport.node_selected.connect(self.select_support)
        window.structural_viewport.member_selected.connect(self.select_member)

    def open(self):
        self.window.analysis_dock.show()
        self.window.analysis_tabs.setCurrentWidget(self.page)
        self.queue()

    def queue(self,*_):
        self.timer.start(0)

    def active(self):
        w = self.window
        return w.analysis_dock.isVisible() and w.analysis_tabs.currentWidget() is self.page

    def refresh(self):
        if not self.active():
            self.clear_visuals()
            return
        w = self.window
        selection = w.load_assignment.selection.currentData()
        record = (w.load_assignment.audit_results.get(selection) or w.load_assignment.result_sets.get(selection))
        if record is None or not hasattr(record[0],"fixed") or record[0].revision != w.model.revision:
            self.clear("Solve the selected static load case or combination. A moving-load envelope cannot supply one concurrent force system.")
            return
        if self.record is not record:
            try:
                self.audit = StructuralResponse(record[1],record[0])
            except (ValueError,KeyError,TypeError) as error:
                self.clear(f"NOT VERIFIED · {error}")
                return
            self.record = record
            self.completeness = model_input_checks(record[1])
            with QSignalBlocker(self.reference):
                current = self.reference.currentData()
                while self.reference.count()>2:
                    self.reference.removeItem(2)
                for nid in sorted(self.audit.reactions):
                    self.reference.addItem(f"Support {nid}",nid)
                self.reference.setCurrentIndex(max(0,self.reference.findData(current)))
        self.load_name = f"{w.load_assignment.selection.currentText()} [{selection[0]}: {selection[1] or 'direct'}]"
        self.update_results()

    def clear(self,message):
        self.audit = self.record = None
        self.caption.setText(message)
        self.detail.clear()
        for table in self.tables.values():
            table.setRowCount(0)
        self.clear_visuals()

    def origin(self):
        reference = self.reference.currentData()
        if reference == "custom":
            return np.asarray([field.value() for field in self.coordinates])
        return self.audit.coords[reference] if reference is not None else np.zeros(3)

    def define_level(self):
        if self.audit is None:
            return
        name, ok = QInputDialog.getText(self.page,"Reference level","Level name")
        if not ok or not name.strip():
            return
        z, ok = QInputDialog.getDouble(self.page,"Reference level","Elevation Z (m)",0,-1e7,1e7,6)
        if not ok:
            return
        ids, ok = QInputDialog.getText(self.page,"Reference level","Associated joint IDs separated by commas (optional)")
        if not ok:
            return
        try:
            joints = tuple(dict.fromkeys(int(x.strip()) for x in ids.split(",") if x.strip()))
            if any(n not in self.audit.coords or abs(self.audit.coords[n][2]-z)>1e-6 for n in joints):
                raise ValueError()
        except ValueError:
            self.detail.setText("CHECK · Associated joints must exist at the declared elevation.")
            return
        self.custom = [level for level in self.custom if level.name != name.strip()] + [Level(name.strip(),z,joints)]
        self.update_results()

    def update_results(self,*_):
        if not self.active() or self.audit is None:
            return
        from editors.load_assignment import fill

        audit = self.audit
        origin = self.origin()
        for field in self.coordinates:
            field.setEnabled(self.reference.currentData()=="custom")
        app,react,res,limit,normalized,assembled = audit.balance(origin)
        base = -react[:2]
        self.caption.setText(
            f"{self.load_name} | O = ({origin[0]:+.3f}, {origin[1]:+.3f}, {origin[2]:+.3f}) m global\n"
            f"Applied FX/FY/FZ {' / '.join(map(display,app[:3]))} kN · Support total {' / '.join(map(display,react[:3]))} kN\n"
            f"Base shear at supports (−reaction) X {display(base[0])}, Y {display(base[1])}, resultant {display(np.linalg.norm(base))} kN "
            f"· Applied overturning MX/MY {display(app[3])} / {display(app[4])} kN·m")
        fill(self.tables["Global equilibrium"],((f"{n} ({unit})",display(a),display(b),display(c),display(t),
                                                 display(assembled[i]) if assembled is not None else "Unavailable")
              for i,(n,unit,a,b,c,t) in enumerate(zip(COMPONENTS,UNITS,app,react,res,limit))))
        fill(self.tables["Supports"],((nid,self.load_name,
             *(display(value) if held else "—" for value,held in zip(vec,audit.restraints[nid])),
             "/".join(name for name,held in zip(("UX","UY","UZ","RX","RY","RZ"),audit.restraints[nid]) if held))
             for nid,vec in sorted(audit.reactions.items())))
        bridge = [Level(name,audit.coords[key][2],tuple(n for n,p in audit.coords.items() if abs(p[2]-audit.coords[key][2])<=1e-8))
                  for name,key in references(audit.model,audit.coords)]
        self.levels = sorted([*bridge,*self.custom],key=lambda level:(level.elevation,level.name))
        cut_rows, demands, movements = [], [], []
        fitted = chord_count = 0
        level_issues = []
        self.chords = {}
        self.cut_demands = {}
        for level in self.levels:
            valid = tuple(n for n in level.joints if n in audit.coords and abs(audit.coords[n][2]-level.elevation)<=1e-6)
            if len(valid)!=len(level.joints):
                level_issues.append(f"{level.name} has missing or off-elevation associated joints.")
            nodal,member,above,r,cut,error,tol,count = audit.level(level.elevation,valid)
            demand = above+r
            demands.append(demand)
            if count:
                self.cut_demands[len(cut_rows)] = np.r_[demand[:2],0.]
            values = (nodal,member,nodal+member,above[:2],r[:2],demand[:2],-cut[:2],error[:3],error[3:])
            cut_rows.append((level.name,f"{level.elevation:.3f}",*(" / ".join(map(display,v)) for v in values),
                             status(np.all(np.abs(error)<=tol)) if count else "NOT VERIFIED · no intersecting member"))
            pair = level_chord(audit.coords,audit.result,tuple(n for n in valid if n in audit.result.index))
            fit = level_kinematics(audit.coords,audit.result,tuple(n for n in valid if n in audit.result.index))
            fitted += fit is not None
            fit_summary = (f"{fit[0]*1000:+.3f}",f"{fit[1]*1000:.3f} / {fit[2]*1000:.3f}") if fit else ("NOT VERIFIED","—")
            if pair is None:
                movements.append((level.name,"NOT VERIFIED","—","—","—","—","—",*fit_summary))
            else:
                chord_count += 1
                ni,nj,u,v,length,yaw = pair
                fmt = lambda move: " / ".join(result_number(value*1000,signed=True) for value in move)
                self.chords[len(movements)] = ni,nj
                movements.append((level.name,f"{ni} → {nj}",fmt(u),fmt(v),fmt(v-u),f"{length:.3f}",
                                  result_number(yaw*1000,signed=True),*fit_summary))
        fill(self.tables["Reference levels"],cut_rows)
        fill(self.tables["Level movement"],movements)
        fill(self.tables["Transformations"],((mid," / ".join(f"{n:+.3f}" for n in axis),
              *(f"{value:.3e}" for value in errors),status(ok)) for mid,axis,errors,ok in audit.transforms))
        joints = {key: bool(np.all(np.abs(vec)<=audit.joint_limit[key])) for key,vec in audit.joint_residual.items()}
        fill(self.tables["Joint residuals"],((key,*(display(x) for x in row),status(joints[key]))
             for key,row in sorted(audit.joint_residual.items(),key=lambda pair:(joints[pair[0]],pair[0]))))
        normalized_text = lambda i: f"{normalized[i]:.3e}" if normalized[i] is not None else "Unavailable at zero scale"
        support_u = [abs(audit.result.U[6*audit.result.index[k]+i]) for k,flags in audit.restraints.items()
                     for i,held in enumerate(flags) if held]
        benchmark = structural_benchmarks()
        passed = sum(row[-1]=="PASS" for row in benchmark)
        fill(self.tables["Benchmarks"],((fixture,quantity,*("—" if value is None else result_number(value,signed=True)
             for value in (expected,actual)),outcome) for fixture,quantity,expected,actual,outcome in benchmark))
        components, input_issues = self.completeness
        checks = [
            ("Force equilibrium",status(np.all(np.abs(res[:3])<=limit[:3])),
             f"Resultant {display(np.linalg.norm(res[:3]))} kN · normalized {normalized_text(0)}"),
            ("Moment equilibrium",status(np.all(np.abs(res[3:])<=limit[3:])),
             f"Resultant {display(np.linalg.norm(res[3:]))} kN·m · normalized {normalized_text(1)} · reacting MX/MY {display(react[3])} / {display(react[4])} kN·m"),
            ("Tolerance", "Numerical", "Each component uses 0.0001 N or N·m plus 1e−7 times the sum of absolute contributions. Normalization uses the norm of those absolute sums."),
            ("Base shear and overturning","Calculated",f"Largest horizontal cut resultant {display(max(np.linalg.norm(v[:2]) for v in demands))} kN across declared levels. Applied horizontal overturning resultant {display(np.linalg.norm(app[3:5]))} kN·m about O." if demands else "No declared cuts."),
            ("Local/global transformations",status(bool(audit.transforms) and all(row[-1] for row in audit.transforms)),
             "Geometry and beta reconstruction, orthogonality, handedness, 12-DOF block matrix, round trips, virtual work and release actions."),
            ("Solver run","COMPLETED",f"Solver emitted a static solution and reported its assembled equilibrium as {status(audit.result.equilibrium_ok)}. Convergence history and stiffness conditioning are NOT VERIFIED."),
            ("Joint residuals",status(all(joints.values())),f"{sum(joints.values())}/{len(joints)} joints inside tolerance from transformed member actions, direct loads and reactions."),
            ("Restrained displacements",status(max(support_u,default=0.)<=1e-9) if support_u else "NOT VERIFIED","Maximum absolute restrained DOF displacement checked against 1e−9 in solver SI units."),
            ("Structural benchmarks",status(passed==len(benchmark)),f"{passed}/{len(benchmark)} closed-form comparisons. Fixture results are under Benchmarks."),
            ("Model completeness · available inputs",status(not input_issues),f"{components} connected component(s), {len(audit.coords)} joints and {len(audit.members)} solved members. Connectivity, recorded section/material properties, restraints and load targets checked."),
            ("Project model validation","NOT VERIFIED","As-built dimensions, bearing behavior, construction stages and permanent load inventory require project evidence. The restraint rank check alone cannot detect internal mechanisms."),
            ("Level and torsion properties","CHECK" if level_issues else "CALCULATED" if chord_count else "NOT VERIFIED",
             f"{chord_count}/{len(self.levels)} level chords and {fitted}/{len(self.levels)} noncollinear planar fits. RMS/max residuals measure motion outside the fit."),
            ("Diaphragm and torsion centers","NOT VERIFIED","Mass center, rigidity center and rigid-diaphragm behavior require model definitions and data."),
        ]
        checks.extend(("Model input diagnostic","CHECK",issue) for issue in input_issues)
        checks.extend(("Level diagnostic","CHECK",issue) for issue in level_issues)
        checks.extend(("Snapshot diagnostic","REVIEW",note) for note in audit.notes)
        fill(self.tables["Verification"],checks)
        self.update_detail()
        self.draw()

    def pick(self, source, row):
        table = self.tables[source]
        if table.item(row,0) is None:
            return
        key = table.item(row,0).text()
        if source in ("Reference levels","Level movement"):
            self.selected = ("level",row)
        else:
            key = int(key)
            node = source != "Transformations"
            self.selected = ("joint" if node else "member",key)
            viewport = self.window.structural_viewport
            (viewport.select_node if node else viewport.select_member)(key)
        self.update_detail()
        self.draw()

    def select_support(self,key):
        if self.active():
            self.selected = ("joint",key)
            self.update_detail()
            self.draw()

    def select_member(self,key):
        if self.active():
            self.selected = ("member",key)
            self.update_detail()
            self.draw()

    def update_detail(self):
        if not self.audit or not self.selected:
            self.detail.setText("Reference-level force columns use kN. Cut moment residuals use kN·m. Demand includes upper support actions.")
            return
        kind,key = self.selected
        a = self.audit
        if kind == "joint" and key in a.joint_residual:
            msg = f"Joint {key} | global residual in kN and kN·m " + " / ".join(map(display,a.joint_residual[key]))
            if key in a.reactions:
                msg += " | Global support reactions " + " / ".join(f"{name} {display(value)} {unit}"
                    for name,value,unit,held in zip(COMPONENTS,a.reactions[key],UNITS,a.restraints[key]) if held)
            self.detail.setText(msg)
        elif kind == "member" and key in a.members:
            self.detail.setText(f"Member {key} | local axes as global direction cosines  " +
                                " · ".join(f"{axis} {np.array2string(vector,precision=3)}" for axis,vector in zip("xyz",a.members[key]["R"])))
        elif kind == "level" and key < len(self.levels):
            level = self.levels[key]
            ids = [n for n in level.joints if n in a.coords and abs(a.coords[n][2]-level.elevation)<=1e-6]
            if ids:
                center = np.mean([a.coords[n] for n in ids],axis=0)
                self.detail.setText(f"{level.name} | geometric center ({center[0]:.3f}, {center[1]:.3f}, {center[2]:.3f}) m from {len(ids)} associated joints. Mass and rigidity centers unavailable.")
            else:
                self.detail.setText(f"{level.name} | cut only. Define associated joints to evaluate an applied nodal level force.")

    def clear_visuals(self):
        for visual in self.visuals:
            visual.parent = None
        self.visuals.clear()

    def draw(self):
        self.clear_visuals()
        if not self.active() or self.audit is None or not any(box.isChecked() for box in self.controls.values()):
            return
        from vispy.scene.visuals import Line

        w = self.window
        solid = getattr(getattr(w,"workspace",None),"solid_bridge",None)
        vp = solid if solid is not None and solid.isVisible() else w.structural_viewport
        audit = self.audit
        coords = np.asarray(list(audit.coords.values()))
        span = float(np.linalg.norm(np.ptp(coords,axis=0)))
        def add(segments,color,width=1.7):
            if len(segments):
                self.visuals.append(Line(pos=np.asarray(segments),connect="segments",color=color,width=width,parent=vp.view.scene))

        def forces(actions, color):
            peak = max((np.linalg.norm(a.force) for a in actions),default=0.)
            if peak:
                segments = [point for a in actions for point in arrow(a.where,a.where+.055*span*a.force/peak,span)]
                add(segments,color)
        def moments(actions,key):
            peak = max((np.linalg.norm(a.moment) for a in actions),default=0.)
            if peak:
                add([p for entry in actions for p in moment_arrow(
                    entry.where,entry.moment,.055*span*np.linalg.norm(entry.moment)/peak)],(*rgb(key),1.))
        if self.controls["applied"].isChecked():
            forces(audit.applied,(*rgb("point"),1.))
            forces(audit.distributed(),(*rgb("distributed"),1.))
            moments(audit.applied,"couple")
        chosen = [a for a in audit.supports if self.selected is None or self.selected[0]!="joint"
                  or a.label==f"Support {self.selected[1]}"]
        if self.controls["reaction"].isChecked():
            forces(chosen,(*rgb("reaction"),1.))
        if self.controls["moment"].isChecked():
            moments(chosen,"reaction_moment")
        if self.controls["section"].isChecked():
            selected = self.levels
            if self.selected and self.selected[0]=="level" and self.selected[1]<len(self.levels):
                selected = [self.levels[self.selected[1]]]
            low,high = coords.min(axis=0),coords.max(axis=0)
            add([(x,low[1],level.elevation) for level in selected for x in (low[0],high[0])],(.33,.51,.53,.8))
            for level in selected:
                locations = [audit.coords[n] for n in level.joints if n in audit.coords and abs(audit.coords[n][2]-level.elevation)<=1e-6]
                if locations:
                    center = np.mean(locations,axis=0)
                    add([p for axis in np.eye(3) for p in (center-.009*span*axis,center+.009*span*axis)],(.16,.42,.44,.9))
        if self.controls["axis"].isChecked():
            origin = self.origin()
            axes = np.eye(3)
            if self.selected and self.selected[0]=="member" and self.selected[1] in audit.members:
                m = audit.members[self.selected[1]]
                origin = (audit.coords[m["ni"]]+audit.coords[m["nj"]])/2
                axes = m["R"]
            for vector,color in zip(axes,((.84,.19,.18,1),(.12,.55,.24,1),(.14,.35,.82,1))):
                add(arrow(origin,origin+.05*span*vector,span),color)
        if self.controls["chord"].isChecked() and self.selected and self.selected[0]=="level":
            pair = self.chords.get(self.selected[1])
            if pair:
                add([audit.coords[n] for n in pair],(.64,.36,.19,1.),2.4)
        if self.controls["shear"].isChecked():
            peak = max((np.linalg.norm(v) for v in self.cut_demands.values()),default=0.)
            if peak:
                center = np.mean(coords,axis=0)
                for row,vector in self.cut_demands.items():
                    if self.selected and self.selected[0]=="level" and self.selected[1]!=row:
                        continue
                    point = np.array((*center[:2],self.levels[row].elevation))
                    add(arrow(point,point+.065*span*vector/peak,span),(.35,.17,.72,1.),2.3)
        vp.canvas.update()

    def connect_view(self):
        solid = getattr(getattr(self.window,"workspace",None),"solid_bridge",None)
        if solid is not None:
            solid.parentWidget().parentWidget().currentChanged.connect(self.queue)
            solid.entity.currentIndexChanged.connect(
                lambda: self.select_support(solid.entity.currentData()) if solid.mode.currentIndex() else None)
