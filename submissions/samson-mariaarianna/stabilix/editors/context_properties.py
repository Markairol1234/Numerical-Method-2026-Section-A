"""Context-sensitive inspection and run-linked member reports."""
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PyQt6.QtCore import Qt, QTimer, QSignalBlocker
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea,
                             QStackedWidget, QStyle, QToolButton, QVBoxLayout, QWidget)

from core.calculation_report import Report, current_record, table
from core.dashboard_load_analysis import member_force_extrema
from core.materials_sections_lib import load_materials
from core.structural_model import DOF_NAMES
from editors.calculation_report_export import export_report
from rendering.bridge_connection_geometry import bearing_kind, connection_kind
from rendering.solid_bridge_geometry import catalog, solver_axes

DESIGN = ("Member design verification is not available. Internal forces and displacements "
          "are presented for analysis purposes only.")
NO_RESULT = "Analysis results unavailable. Solve the structure to view member results."
COMPONENTS = ("N","Vy","Vz","T","My","Mz")
UNITS = ("kN","kN","kN","kN·m","kN·m","kN·m")


def flags(values):
    return ", ".join(n for n,v in zip(DOF_NAMES,values) if v) or "None"


def vector(values):
    return " / ".join(f"{v:.3e}" if 0 < abs(v) < .0005 else f"{v:.3f}" for v in values)


@lru_cache(maxsize=1)
def materials():
    try:
        return load_materials()
    except (OSError,KeyError,ValueError):
        return {}


def material_note(model,name):
    actual = model.materials.get(name)
    if not actual:
        return "Assigned material is unavailable."
    ref = materials().get(name)
    if not ref or not np.allclose(actual.as_tuple(),(ref.E,ref.G,ref.density),rtol=1e-6,atol=0):
        return "Catalog material type, Poisson ratio and strength are unavailable for this definition."
    return (f"{ref.category} · catalog grade {ref.name}\nPoisson ratio {ref.Nu:.3f} · "
            f"Fy {ref.yield_strength/1e6:.3f} MPa · Fu {ref.ultimate_strength/1e6:.3f} MPa")


def section_note(model,name):
    shape = catalog().get(name.upper().replace(" ","")) if name in model.sections else None
    if not shape:
        return "Catalog section dimensions unavailable."
    parts = []
    for label,keys,power,unit in (("Depth",("d","Ht","OD"),1,"m"),("Width",("bf","B","b","OD"),1,"m"),
                                  ("Web",("tw",),1,"m"),("Flange",("tf",),1,"m"),("Wall",("tdes",),1,"m"),
                                  ("Sx",("Sx",),3,"m³"),("Sy",("Sy",),3,"m³")):
        value = next((shape.get(k) for k in keys if isinstance(shape.get(k),(float,int)) and shape[k]>0),None)
        if value is not None:
            reading = value*.0254**power
            parts.append(f"{label} {vector([reading])} {unit}")
    return f"Catalog {shape.get('Type','')}: " + (" · ".join(parts) if parts else "dimensions unavailable")


def member_report(mid,run,record,title):
    result,snapshot,_ = record
    m = snapshot.members[mid]
    element = next(item for item in result.members if item["id"]==mid)
    low,high,xlo,xhi = member_force_extrema(snapshot,result,mid,member=element)
    ends = result.end_forces[mid].reshape(2,6)/1000
    force_rows = [(n,u,*end,lo/1000,a,hi/1000,b)
                  for n,u,end,lo,a,hi,b in zip(COMPONENTS,UNITS,ends.T,low,xlo,high,xhi)]
    motion = []
    for n in (m.node_i,m.node_j):
        start = 6*result.index[n]
        row = result.U[start:start+6]
        motion.append((n,*row,np.linalg.norm(row[:3])))
    report = Report("CURRENT")
    report.cover = (f"Member {mid} · {title}",f"Analysis run {run.id}")
    report.section("Member identification",
        table("Current solver snapshot",("Property","Value"),[
            ("Member",mid),("Group",m.group),("Behavior",m.behavior),("Solved state",result.member_states.get(mid)),
            ("Joints",f"{m.node_i} → {m.node_j}"),("Length (m)",element["L"]),("Material",m.material),
            ("Section",m.section),("Area (m²)",snapshot.sections[m.section].A),("Case or combination",title),
            ("Model revision",run.revision),("Fingerprint",run.stamp),("Solver SHA-256",run.solver),
            ("Effective local i releases",flags(m.effective_releases("i"))),("Effective local j releases",flags(m.effective_releases("j")))]))
    weights = [(case,-row["line_load_N_per_m"]*multiplier*factor/1000)
               for case,row,multiplier,factor in getattr(snapshot,"report_self_weight",())
               if row["member_id"]==mid]
    if weights:
        report.section("Automatic member self-weight",
                       table("Factored contribution in this load set",("Case","Global Z (kN/m)"),weights))
    report.section("Member local actions",
        "The i/j columns use the solver's raw member-end action signs. Internal cut extrema use positive axial tension and station x measured from end i.",
        table("End actions and governing signed extrema",("Action","Unit","i","j","Min","x min (m)","Max","x max (m)"),force_rows))
    report.section("Global nodal displacement",
        "Physical joint values at magnification 1.000. Inspect chord-relative member bending in the displacement workspace.",
        table("End-node movement",("Joint","UX (m)","UY (m)","UZ (m)","RX (rad)","RY (rad)","RZ (rad)","|U| (m)"),motion))
    report.section("Design verification","NOT CHECKED",DESIGN)
    governing = [(n,u,lo/1000,a) if abs(lo)>abs(hi) else (n,u,hi/1000,b)
                 for n,u,lo,a,hi,b in zip(COMPONENTS,UNITS,low,xlo,high,xhi)]
    report.section("Governing demand and limitations",
        table("Highest absolute demand by component",("Action","Unit","Signed value","x from i (m)"),governing),
        "Each component is reported for this solved load set. Serviceability verification requires the adopted limits and load basis.")

    return report,force_rows,motion


def fold(layout,title,content,expanded=False):
    toggle = QToolButton()
    toggle.setText(title)
    toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    toggle.setCheckable(True)

    def change(state):
        content.setVisible(state)
        toggle.setArrowType(Qt.ArrowType.DownArrow if state else Qt.ArrowType.RightArrow)
    toggle.toggled.connect(change)
    layout.addWidget(toggle)
    layout.addWidget(content)
    toggle.setChecked(expanded)
    change(expanded)
    return toggle


def reading():
    label = QLabel()
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class ContextProperties(QStackedWidget):
    def __init__(self,window):
        super().__init__()
        self.window = window
        self.model = window.model
        self.editor = window.properties_editor
        self.target = None
        self.report = None
        self.setMinimumWidth(285)
        self.empty = reading()
        self.empty.setText("Select a structural member in the 3D viewport to inspect its properties.")
        self.empty.setContentsMargins(10,12,10,0)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.addWidget(self.empty)
        self.addWidget(self.editor)
        self.node_text = reading()
        node = QWidget()
        nl = QVBoxLayout(node)
        nl.addWidget(self.node_text)
        edit_node = QPushButton("Edit node restraints")
        edit_node.clicked.connect(lambda:window.node_conn_dock.show())
        nl.addWidget(edit_node)
        nl.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(node)
        self.addWidget(scroll)
        self.node_page = scroll
        for field in (self.editor.sec_A,self.editor.sec_Iy,self.editor.sec_Iz,self.editor.sec_J):
            field.setReadOnly(True)
            field.setToolTip("Analytical property of the selected section. Choose a complete section to change it.")
        layout = self.editor.page_layout
        layout.insertWidget(1,self.make_details())
        self.editor.mat_name.currentTextChanged.connect(self.preview_properties)
        self.editor.sec_name.currentTextChanged.connect(self.preview_properties)
        self.editor.member_selected.connect(self.editor_changed)
        self.setCurrentWidget(self.empty)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.model.add_listener(self.queue)

    def make_details(self):
        editor = self.editor
        details = QWidget()
        details.setObjectName("propertiesRows")
        details.setStyleSheet("""
            QWidget#propertiesRows QToolButton { padding: 2px; }
            QWidget#propertiesRows QComboBox { min-height: 19px; }
        """)
        layout = QVBoxLayout(details)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(3)
        editor.sel_label.hide()
        editor.findChild(QLabel,"panelTitle").hide()
        self.selection = QComboBox()
        self.selection.activated.connect(self.show_selected)
        layout.addWidget(self.selection)

        def form():
            widget = QWidget()
            rows = QFormLayout(widget)
            rows.setContentsMargins(4,2,4,4)
            rows.setVerticalSpacing(3)
            rows.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            return widget,rows

        def move(group,field):
            group.layout().removeWidget(field)
            return field

        def display(text=""):
            combo = QComboBox()
            combo.addItem(text)
            combo.setEnabled(False)
            return combo

        def more(field,callback=None):
            box = QWidget()
            row = QHBoxLayout(box)
            row.setContentsMargins(0,0,0,0)
            row.setSpacing(3)
            row.addWidget(field,1)
            button = QToolButton()
            button.setText("?")
            button.setToolTip("Show details")
            button.setEnabled(callback is not None)
            if callback is not None:
                button.clicked.connect(callback)
            row.addWidget(button)
            return box

        widget,rows = form()
        self.member_label,self.length_label = reading(),reading()
        rows.addRow("Label",self.member_label)
        rows.addRow("Length",self.length_label)
        fold(layout,"Member",widget,True)

        widget,rows = form()
        self.member_type = QComboBox()
        self.member_type.setEditable(True)
        self.member_type.currentTextChanged.connect(editor.group_name.setText)
        rows.addRow("Member Type",self.member_type)
        self.material_type = display()
        rows.addRow("Material Type",self.material_type)
        self.release_fields = [display(),display()]
        for end,field in enumerate(self.release_fields):
            rows.addRow(("I Release","J Release")[end],more(field,lambda _=False,i=end:self.edit_release(i)))
        self.section_source = display()
        rows.addRow("Section/Shape",self.section_source)
        rows.addRow("Shape",more(move(editor.sec_group,editor.sec_name),lambda:self.show_reference("Section")))
        rows.addRow("Material",more(move(editor.mat_group,editor.mat_name),lambda:self.show_reference("Material")))
        for combo in (self.member_type,editor.sec_name,editor.mat_name,*self.release_fields):
            combo.setMinimumContentsLength(12)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        rows.addRow("Design List",display("N/A"))
        rows.addRow("Design Rule",more(display("Unavailable")))
        fold(layout,"General Properties",widget,True)

        widget,rows = form()
        self.summary,self.connection,self.analysis = (reading() for _ in range(3))
        rows.addRow(self.summary)
        rows.addRow(self.connection)
        rows.addRow("Roll angle",move(editor.mem_group,editor.mem_beta))
        rows.addRow("Behavior",move(editor.mem_group,editor.behavior))
        for label,group,field in (
                ("E",editor.mat_group,editor.mat_E),("G",editor.mat_group,editor.mat_G),
                ("Density",editor.mat_group,editor.mat_rho),("Area",editor.sec_group,editor.sec_A),
                ("Iy",editor.sec_group,editor.sec_Iy),("Iz",editor.sec_group,editor.sec_Iz),
                ("J",editor.sec_group,editor.sec_J)):
            rows.addRow(label,move(group,field))
        fit = QPushButton("Show and fit selected member")
        fit.clicked.connect(self.fit_selected)
        rows.addRow(fit)
        fold(layout,"Additional Properties",widget)

        widget,rows = form()
        self.connection_fields = [display(),display()]
        rows.addRow("Start Conn",self.connection_fields[0])
        rows.addRow("End Conn",self.connection_fields[1])
        fold(layout,"Connection Properties",widget,True)
        design = reading()
        design.setText("NOT CHECKED\n"+DESIGN)
        fold(layout,"Design Properties",design)
        fold(layout,"Analysis Results",self.analysis)
        self.export_button = QPushButton("Export selected member PDF")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export)
        fold(layout,"Member Analysis Report",self.export_button)
        for group in (editor.mem_group,editor.mat_group,editor.sec_group,editor.rel_group):
            group.hide()
        return details

    def show_selected(self,index):
        key = self.selection.itemData(index)
        if key is not None:
            self.window.structural_viewport.select_member(key)

    def show_reference(self,kind):
        if kind=="Material":
            note = material_note(self.model,self.editor.mat_name.currentText())
        else:
            note = section_note(self.model,self.editor.sec_name.currentText())
        QMessageBox.information(self,kind+" reference",note)

    def edit_release(self,end):
        if self.target is None or self.target[0]!="member":
            return
        fields = (self.editor.rel_releases_i,self.editor.rel_releases_j)[end]
        dialog = QDialog(self)
        dialog.setWindowTitle(("I","J")[end]+"-end local releases")
        layout = QVBoxLayout(dialog)
        controls = []
        for name,current in zip(DOF_NAMES,fields):
            check = QCheckBox(name)
            check.setChecked(current.isChecked())
            controls.append(check)
            layout.addWidget(check)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            for control,field in zip(controls,fields):
                field.setChecked(control.isChecked())
            self.release_fields[end].setItemText(0,flags(control.isChecked() for control in controls))

    def fit_selected(self):
        if not self.target or self.target[0]!="member":
            return
        member = self.model.members.get(self.target[1])
        if not member or any(n not in self.model.nodes for n in (member.node_i,member.node_j)):
            return
        workspace = getattr(self.window,"workspace",None)
        solid = getattr(workspace,"solid_bridge",None)
        if solid is not None and solid.isVisible():
            points = solid.solids.get(member.id)
            if points is not None:
                presentation = solid.presentation
                if not presentation.visible_member(member):
                    presentation.hidden.discard(member.id)
                    solid.hidden_groups.discard(member.group)
                    presentation.isolated = None
                    presentation.refresh_members()
                    for action in solid.group_menu.actions():
                        if action.text() == (member.group or "Ungrouped"):
                            action.setChecked(True)
                            break
                solid.select_member(member.id)
                solid.fit_points(points[0])
                return
        vp = self.window.structural_viewport
        a,b = [np.asarray(self.model.nodes[n].coords()) for n in (member.node_i,member.node_j)]
        vp.view.camera.focus((a+b)/2,max(1.,float(np.linalg.norm(a-b))*1.35))

    def install_title_bar(self,dock):
        header = QWidget(dock)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(7,2,3,2)
        layout.setSpacing(2)
        layout.addWidget(QLabel("Properties"),1)
        style = header.style()
        icon = QStyle.StandardPixmap
        collapse = QToolButton()
        collapse.setIcon(style.standardIcon(icon.SP_TitleBarMinButton))
        collapse.setAccessibleName("Minimize Properties")
        collapse.setCheckable(True)
        collapse.setToolTip("Collapse or expand the properties panel")
        collapse.toggled.connect(lambda hidden:self.setVisible(not hidden))
        layout.addWidget(collapse)
        collapse.toggled.connect(lambda hidden: collapse.setIcon(style.standardIcon(
            icon.SP_TitleBarUnshadeButton if hidden else icon.SP_TitleBarMinButton)))
        floating = QToolButton()
        floating.setIcon(style.standardIcon(icon.SP_TitleBarMaxButton))
        floating.setAccessibleName("Resize or dock Properties")
        floating.setToolTip("Float or dock Properties")
        floating.clicked.connect(lambda:dock.setFloating(not dock.isFloating()))
        dock.allowedAreasChanged.connect(
            lambda areas: floating.setVisible(areas != Qt.DockWidgetArea.NoDockWidgetArea))
        dock.topLevelChanged.connect(lambda floated: floating.setIcon(style.standardIcon(
            icon.SP_TitleBarNormalButton if floated else icon.SP_TitleBarMaxButton)))
        layout.addWidget(floating)
        close = QToolButton()
        close.setIcon(style.standardIcon(icon.SP_TitleBarCloseButton))
        close.setAccessibleName("Close Properties")
        close.setToolTip("Close Properties")
        close.clicked.connect(dock.close)
        layout.addWidget(close)
        dock.setTitleBarWidget(header)
        self.collapse_button = collapse

    def bind(self):
        vp = self.window.structural_viewport
        vp.member_selected.connect(self.select_member)
        vp.node_selected.connect(self.select_node)
        vp.selection_cleared.connect(self.clear)
        self.window.load_assignment.selection.currentIndexChanged.connect(self.queue)

    def queue(self,*_,**__):
        self.timer.start(0)

    def editor_changed(self,key):
        if key>=0:
            self.target = ("member",key)
            self.setCurrentWidget(self.editor)
            self.refresh()

    def select_member(self,mid):
        if mid not in self.model.members:
            return
        if self.target!=("member",mid) or self.editor._member_ids!=[mid]:
            self.editor.select_member(mid)
        self.collapse_button.setChecked(False)
        self.window.props_dock.show()

    def select_node(self,nid):
        if nid not in self.model.nodes:
            return
        self.target = ("node",nid)
        self.setCurrentWidget(self.node_page)
        self.refresh()
        self.collapse_button.setChecked(False)
        self.window.props_dock.show()

    def clear(self):
        self.target = None
        self.report = None
        self.setCurrentWidget(self.empty)

    def preview_properties(self,*_):
        name = self.editor.mat_name.currentText()
        record = materials().get(name) if name else None
        self.material_type.setItemText(0,record.category if record else "Unavailable")
        name = self.editor.sec_name.currentText()
        shape = catalog().get(name.upper().replace(" ","")) if name in self.model.sections else None
        self.section_source.setItemText(0,"Shape Database" if shape else "Project section" if name in self.model.sections else "Unavailable")

    def capture(self):
        panel = self.window.load_assignment
        key = panel.selection.currentData()
        run = panel.report_runs.get(key)
        data = current_record(self.model,key,run,panel.result_sets.get(key),panel.result_stamps.get(key))
        if data and hasattr(data[0],"end_forces"):
            return key,run,data,panel.selection.currentText()
        return key,run,None,panel.selection.currentText()

    def refresh(self):
        if not self.target:
            return
        kind,key = self.target
        if kind=="node":
            node = self.model.nodes.get(key)
            if node is None:
                self.clear()
                return
            connected = [m.id for m in self.model.members.values() if key in (m.node_i,m.node_j)]
            support = self.model.supports.get(key,(0,)*6)
            self.node_text.setText(f"Node {key}\n\nGlobal X / Y / Z (m)\n{vector(node.coords())}\n\n"
                                   f"Connected members ({len(connected)})\n"+
                                   (", ".join(map(str,sorted(connected))) or "None")+
                                   f"\n\nRestraints: {flags(support)}\n"+
                                   (bearing_kind(support) if any(support) else "Unrestrained joint"))
            return
        m = self.model.members.get(key)
        if m is None:
            self.clear()
            return
        selection = self.editor._member_ids
        with QSignalBlocker(self.selection),QSignalBlocker(self.member_type):
            self.selection.clear()
            self.selection.addItem(f"All Selected Elements ({len(selection)})")
            for mid in selection:
                self.selection.addItem(f"Member {mid}",mid)
            self.member_type.clear()
            self.member_type.addItems(sorted({item.group for item in self.model.members.values() if item.group}))
            self.member_type.setCurrentText(self.editor.group_name.text())
        self.member_label.setText(f"{m.group}-{key}" if m.group else str(key))
        for i,(end,nid) in enumerate((("i",m.node_i),("j",m.node_j))):
            releases = {flags(self.model.members[mid].effective_releases(end))
                        for mid in selection if mid in self.model.members}
            self.release_fields[i].setItemText(0,next(iter(releases)) if len(releases)==1 else "Various")
            self.connection_fields[i].setItemText(0,connection_kind(self.model,key,nid))
        section = self.model.sections.get(m.section)
        axes = ""
        if all(n in self.model.nodes for n in (m.node_i,m.node_j)):
            a,b = (self.model.nodes[n].coords() for n in (m.node_i,m.node_j))
            length = math.dist(a,b)
            if length>0:
                _,basis = solver_axes()(a,b,m.beta)
                axes = "\n" + "\n".join(f"Local {name}: {vector(v)}" for name,v in zip("xyz",basis))
            geometry = f"Length {length:.3f} m"
        else:
            geometry = "Member endpoint unavailable"
        area = f"Area {section.A:.3f} m²" if section else "Section unavailable"
        self.length_label.setText(geometry.removeprefix("Length "))
        self.summary.setText(f"Member {key} · {m.group or 'Unclassified'}\n"
                             f"{geometry} · {area}\n{m.material} / {m.section}\n{m.behavior}{axes}")
        self.connection.setText("\n".join(f"{end.upper()} · node {n} · {connection_kind(self.model,key,n)}\n"
                                           f"Effective local releases: {flags(m.effective_releases(end))}"
                                           for end,n in (("i",m.node_i),("j",m.node_j))))
        self.preview_properties()
        _,run,data,title = self.capture()
        self.report = None
        self.export_button.setEnabled(False)
        if not data or key not in data[0].end_forces:
            self.analysis.setText(NO_RESULT if not run else f"{NO_RESULT}\n{title} · current member result unavailable.")
            return
        report,forces,motion = member_report(key,run,data,title)
        self.report = report
        self.export_button.setEnabled(True)
        lines = [f"{title} · current · revision {run.revision}\nRun {run.id}",
                 "Local i / j actions and internal signed extrema"]
        lines += [f"{n} ({u}): {a:.3f} / {b:.3f}\n  {lo:.3f} at {xlo:.3f} m to {hi:.3f} at {xhi:.3f} m"
                  for n,u,a,b,lo,xlo,hi,xhi in forces]
        lines += [f"Joint {n} · UX / UY / UZ = {vector(v[:3])} m\n"
                  f"RX / RY / RZ = {vector(v[3:6])} rad · |U| {vector([v[6]])} m" for n,*v in motion]
        for case,row,multiplier,factor in getattr(data[1],"report_self_weight",()):
            if row["member_id"]==key:
                weight = -row["line_load_N_per_m"]*multiplier*factor/1000
                lines.append(f"Automatic self-weight from {case}: {weight:.3f} kN/m along global Z.")
        lines.append("For chord-relative member bending, open Displacement, Deflection and Drift.")
        self.analysis.setText("\n\n".join(lines))

    def export(self):
        self.refresh()
        if not self.report:
            return
        target = self.target
        key,run,_,_ = self.capture()
        name,_ = QFileDialog.getSaveFileName(self,"Export current member report",
                                              f"Member-{target[1]}-{run.id[:8]}.pdf","PDF (*.pdf)")
        if not name:
            return
        _,current,data,_ = self.capture()
        if not data or current.id!=run.id or self.target!=target:
            self.refresh()
            QMessageBox.information(self,"Member report","The selected result changed. Export the current member again.")
            return
        try:
            export_report(Path(name).with_suffix(".pdf"),self.report,"PDF")
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,"Member report",str(error))
