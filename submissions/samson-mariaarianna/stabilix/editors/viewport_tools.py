"""Compact camera and analysis controls for the bridge workspace."""
from collections import defaultdict
from html import escape
from math import dist

import numpy as np
import qtawesome as qta
from PyQt6.QtCore import QSignalBlocker, QTimer, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QColorDialog, QComboBox, QDoubleSpinBox, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox,
                             QScrollArea, QTableWidget, QTableWidgetItem, QToolButton, QWidget)
from vispy.scene.visuals import Line,Text

from core.calculation_report import current_record
from editors.load_case_picker import CATEGORY_ROLE, LoadCasePicker
from editors.result_display import display_value
from editors.result_mapping import MEMBER, NODE, member_profiles, node_values
from rendering.deformed_overlay import DeformedOverlay,automatic_scale
from rendering.result_palette import case_key,color,gradient,result_key
from rendering.orientation_cube import OrientationCube, VIEWS

MODES = ("Results","Deflected","Reactions","Axial","Shear","Moment","Torque","Design","Contour")
DEFORMATION_MODES = ("None", "With Undeformed Shadow", "Without Undeformed Shadow")
KINDS = {"case":"Load Case","combo":"Load Combination","moving":"Moving Load","legacy":"Direct Loads"}
FORCES = {name:[("member",i,unit,label) for label,i,unit in MEMBER if i in components and unit!="kPa"]
          for name,components in (("Axial",(0,)),("Shear",(1,2)),("Moment",(4,5)),("Torque",(3,)))}
CONTOURS = [("member",i,u,label) for label,i,u in MEMBER] + [(kind,c,u,label) for label,kind,c,u in NODE]


class ViewportTools:
    def __init__(self,workspace):
        self.workspace = workspace
        self.window = workspace.window
        self.panel = self.window.load_assignment
        self.active = None
        self.deformation_mode = 0
        self.result_identity = None
        self.profiles = {}
        self.label_rows = []
        self.top,top = self.bar()
        self.bottom,bottom = self.bar()
        self.turn = QDoubleSpinBox()
        self.turn.setRange(.25,180)
        self.turn.setDecimals(2)
        self.turn.setValue(11.25)
        self.turn.setSuffix("°")
        for field,name in (("azimuth","Orbit horizontally"),("elevation","Orbit vertically"),("roll","Roll the camera")):
            for sign in (-1,1):
                b = self.button(top,"",lambda _,f=field,s=sign:self.rotate(f,s))
                b.setIcon(qta.icon("fa6s.rotate-left" if sign<0 else "fa6s.rotate-right"))
                b.setToolTip(f"{name} {'−' if sign<0 else '+'} by the selected angle")
        top.addWidget(self.turn)
        self.orientations = {}
        for key,(_,description) in VIEWS.items():
            button = self.button(top,key,lambda _,k=key:self.orient(k),True)
            button.setToolTip(description)
            self.orientations[key] = button
        self.deformation_buttons = []
        for mode, label in enumerate(DEFORMATION_MODES):
            button = self.button(top,label,lambda _,m=mode:self.set_deformation_mode(m),True)
            button.setIcon(self.beam_icon(mode))
            button.setToolTip(label)
            button.setAccessibleName(label)
            button.setChecked(mode == self.deformation_mode)
            self.deformation_buttons.append(button)
        top.addWidget(QLabel("Type"))
        self.kind = QComboBox()
        self.selection = LoadCasePicker()
        self.selection.setMinimumWidth(155)
        self.selection.setMaximumWidth(255)
        top.addWidget(self.kind)
        top.addWidget(self.selection,1)
        self.visibility = {name:self.button(top,name,lambda checked,n=name:self.toggle(n,checked),True)
                           for name in ("Nodes","Labels","Supports")}
        self.grid = self.button(top, "Grid", self.window._on_grid_toggled, True)
        self.grid.setToolTip("Show the blueprint ground grid")
        nav = self.button(top,"Navigate")
        menu = QMenu(nav)
        nav.setMenu(menu)
        nav.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu.addAction("Zoom to selected",lambda:self.focus_selection())
        menu.addAction("Zoom to selected member",lambda:self.focus_selection("member"))
        menu.addAction("Zoom to selected node or connection",lambda:self.focus_selection("node"))
        menu.addAction("Orbit around selected",lambda:self.focus_selection(pivot_only=True))
        menu.addSeparator()
        menu.addAction("Fit entire model",lambda:self.workspace.active_camera("fit_camera",None))
        menu.addAction("Reset camera",lambda:self.reset_camera())
        menu.addAction("Navigation help",self.navigation_help)
        nav.setToolTip("Wheel zooms toward the cursor · Middle-drag orbits · Right-drag pans")
        reset = self.button(top,"Reset Camera",lambda _:self.reset_camera())
        reset.setToolTip("Restore the starting camera position, angle and zoom")
        self.buttons = {name:self.button(bottom,name,lambda checked,n=name:self.activate(n),name not in ("Results","Design"))
                        for name in MODES}
        descriptions = {
            "Results":"Open the existing analysis results summary",
            "Deflected":"Show solved translation with adjustable visual amplification",
            "Reactions":"Show signed global support forces or moments",
            "Axial":"Show local axial force, positive in tension",
            "Shear":"Select local Vy or Vz diagrams",
            "Moment":"Select local My or Mz bending diagrams",
            "Torque":"Show local torsional moment (T) diagrams",
            "Design":"Check availability of verified member design results",
            "Contour":"Color by the selected solver quantity on a signed shared scale",
        }
        for name,description in descriptions.items():
            self.buttons[name].setToolTip(description)
        self.component = QComboBox()
        self.component.setMaximumWidth(330)
        self.component.currentIndexChanged.connect(self.render)
        bottom.addWidget(self.component)
        self.component.hide()
        self.amp = QDoubleSpinBox()
        self.amp.setRange(.001,1e6)
        self.amp.setDecimals(3)
        self.amp.setValue(self.window.displacement_workspace.scale.value())
        self.amp.setPrefix("×")
        self.amp.setToolTip("Visual deformation amplification. Labels show unamplified translations.")
        self.amp.valueChanged.connect(self.set_scale)
        self.window.displacement_workspace.scale.valueChanged.connect(self.sync_scale)
        self.amp.setMaximumWidth(110)
        bottom.addWidget(self.amp)
        self.deformed_options = self.button(bottom,"Deformation")
        options = QMenu(self.deformed_options)
        self.deformed_options.setMenu(options)
        self.deformed_options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        options.addAction("Overlay Color",self.choose_deformed_color)
        options.addAction("Overlay Opacity",lambda:self.set_deformed_number("shape_opacity","Opacity (%)",1,100))
        options.addAction("Line Thickness",lambda:self.set_deformed_number("shape_width","Line thickness",1,6))
        styles = options.addMenu("Display Style")
        for style in ("Auto","Centerlines"):
            styles.addAction(style,lambda _=False,s=style:self.set_shape_style(s))
        options.addAction("Reset Deformation Display",self.reset_deformation)
        self.deformed_options.hide()
        self.shape_color = QColor(color("deformation"))
        self.shape_opacity = 58.
        self.shape_width = 1.6
        self.shape_style = "Auto"
        self.auto_deformation = True
        bottom.addStretch()
        self.amp.hide()
        self.legend = QLabel()
        self.legend.setWordWrap(True)
        self.legend.setFixedHeight(2 * self.legend.fontMetrics().lineSpacing())
        self.legend.hide()
        self.kind.currentIndexChanged.connect(self.fill_cases)
        self.selection.currentIndexChanged.connect(self.choose_case)
        self.panel.selection.currentIndexChanged.connect(self.queue)
        for signal in (self.panel.selection.model().rowsInserted,self.panel.selection.model().rowsRemoved):
            signal.connect(self.queue)
        self.timer = QTimer(self.top)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.label_timer = QTimer(self.top)
        self.label_timer.setSingleShot(True)
        self.label_timer.setInterval(32)
        self.label_timer.timeout.connect(self.place_labels)
        self.window.model.add_listener(self.model_changed)
        self.panel.result_type.currentIndexChanged.connect(self.queue)
        self.workspace.model_views.currentChanged.connect(self.change_view)
        self.cubes = {}
        self.text = {}
        self.deformations = {}
        self.contours = {}
        for view in (self.window.structural_viewport,self.workspace.solid_bridge):
            view.deformed_overlay = self.deformations[view] = DeformedOverlay(view)
            contour = Line(connect="segments",width=3,parent=view.view.scene)
            contour.set_gl_state("translucent",depth_test=False,depth_mask=False)
            contour.order = 4
            contour.visible = False
            self.contours[view] = contour
            self.cubes[view] = OrientationCube(
                view,lambda key,v=view:self.orient(key,v),lambda _=False,v=view:self.reset_camera(v))
            self.text[view] = Text(face="Segoe UI",font_size=6,color="#80374b",
                                   parent=view.view.scene,anchor_y="bottom")
            self.text[view].visible = False
            view.view.camera.transform.changed.connect(self.camera_changed)
        self.sync_cases()
        self.change_view()

    @staticmethod
    def beam_icon(mode):
        image = QPixmap(20,20)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if mode != 2:
            p.setPen(QColor("#48667c"))
            p.drawLine(5,3,5,17)
            p.drawLine(14,3,14,17)
            p.drawLine(5,3,14,3)
            p.drawLine(5,10,14,10)
        if mode:
            p.setPen(QColor("#48667c" if mode == 2 else color("deformation")))
            p.drawLine(7,3,4,17)
            p.drawLine(17,3,14,17)
            p.drawLine(7,3,17,3)
            p.drawLine(5,10,15,10)
        p.end()
        return QIcon(image)

    @staticmethod
    def bar():
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        strip = QWidget()
        row = QHBoxLayout(strip)
        row.setContentsMargins(4,2,4,2)
        row.setSpacing(3)
        scroll.setWidget(strip)
        scroll.setFixedHeight(40)
        return scroll,row

    @staticmethod
    def button(layout,label,slot=None,checkable=False):
        b = QToolButton()
        b.setText(label)
        b.setMinimumSize(28,25)
        b.setAutoRaise(True)
        b.setCheckable(checkable)
        if slot is not None:
            b.clicked.connect(slot)
        layout.addWidget(b)
        return b

    def queue(self,*_):
        if hasattr(self,"timer"):
            self.timer.start(0)

    @property
    def has_display(self):
        return self.active is not None or self.deformation_mode != 0

    def model_changed(self, operation, *_args, **_kwargs):
        if operation == "load_model":
            self.set_deformation_mode(0)
        self.queue()

    def refresh(self):
        self.sync_cases()
        if self.has_display:
            self.render()

    def sync_cases(self,*_):
        source = self.panel.selection
        selected = source.currentData()
        previous = self.kind.currentData()
        available = {data[0] for i in range(source.count()) if (data:=source.itemData(i))}
        with QSignalBlocker(self.kind):
            self.kind.clear()
            for key,title in KINDS.items():
                if key in available:
                    self.kind.addItem(title,key)
            wanted = selected[0] if selected else previous
            if wanted == "category":
                wanted = "case"
            self.kind.setCurrentIndex(max(0,self.kind.findData(wanted)))
        self.fill_cases(sync=True)

    def fill_cases(self,*_,sync=False):
        key = self.kind.currentData()
        source = self.panel.selection
        selected = source.currentData()
        with QSignalBlocker(self.selection):
            self.selection.clear()
            for i in range(source.count()):
                data = source.itemData(i)
                if data and (data[0] == key or (key == "case" and data[0] == "category")):
                    case = self.panel.system.cases.get(data[1]) if data[0]=="case" else None
                    if case and getattr(self.window,"show_result_case_colors",False):
                        swatch = QPixmap(12,12)
                        swatch.fill(QColor(color(case_key(case.category))))
                        self.selection.addItem(QIcon(swatch),source.itemText(i),data)
                    else:
                        self.selection.addItem(source.itemText(i),data)
                    if key == "case":
                        self.selection.setItemData(self.selection.count()-1,
                                                   source.itemData(i, CATEGORY_ROLE), CATEGORY_ROLE)
                    if data==selected:
                        self.selection.setCurrentIndex(self.selection.count()-1)
        if not sync:
            self.choose_case()

    def choose_case(self,*_):
        if not self.panel.selection.isEnabled():
            self.sync_cases()
            return
        wanted = self.selection.currentData()
        if wanted is not None:
            source = self.panel.selection
            for i in range(source.count()):
                if source.itemData(i)==wanted:
                    source.setCurrentIndex(i)
                    break

    def navigation_help(self):
        QMessageBox.information(self.window,"3D navigation",
            "Scroll toward the point under the cursor. Middle-drag or left-drag to orbit. "
            "Right-drag or Shift-drag to pan.\n\n"
            "Use Navigate to focus on a selected member, node or connection. "
            "Home restores the initial camera view. The orientation buttons and cube provide standard views.")

    def focus_selection(self,kind=None,pivot_only=False):
        vp = self.window.structural_viewport
        view = self.workspace.active_view()
        camera = view.view.camera
        kind = kind or ("node" if vp._selected_node is not None else "member")
        nodes = self.window.model.nodes
        members = self.window.model.members
        if kind=="member":
            member = members.get(vp._selected_member)
            if not member or member.node_i not in nodes or member.node_j not in nodes:
                self.window.statusBar().showMessage("Select a structural member.",3500)
                return
            a,b = (np.asarray(nodes[n].coords()) for n in (member.node_i,member.node_j))
            center,scale = (a+b)/2,max(.15,np.linalg.norm(b-a)*1.45)
        else:
            node = nodes.get(vp._selected_node)
            if node is None:
                self.window.statusBar().showMessage("Select a structural node or connection.",3500)
                return
            center = np.asarray(node.coords())
            lengths = [dist(center,nodes[other].coords()) for m in members.values()
                       if node.node_id in (m.node_i,m.node_j)
                       for other in (m.node_j if m.node_i==node.node_id else m.node_i,)
                       if other in nodes]
            scale = np.clip(min(lengths,default=4)*.45,.25,5.)
        if pivot_only:
            camera.clear_pivot()
            camera.pivot = center
            camera.user_navigated = True
        else:
            camera.focus(center,scale)

    def rotate(self,field,sign):
        cam = self.workspace.active_view().view.camera
        value = getattr(cam,field)+sign*self.turn.value()
        if field=="elevation":
            value = float(np.clip(value,-90,90))
        cam.user_navigated = True
        cam._wheel_point = cam._wheel_anchor = None
        setattr(cam,field,value)

    def starting_pose(self,view):
        cam = view.view.camera
        if not hasattr(cam,"starting_pose"):
            if view is self.workspace.solid_bridge:
                cam.roll = 0.
                view.camera((-30,27))
            else:
                view.reset_camera()
            cam.starting_pose = cam.get_state()
        return cam.starting_pose.copy()

    def reset_camera(self,view=None):
        view = view or self.workspace.active_view()
        self.apply_camera_pose(view,self.starting_pose(view))

    def apply_camera_pose(self,view,pose):
        cam = view.view.camera
        cam.clear_pivot()
        cam.user_navigated = True
        cam.set_state(pose)
        if view is self.workspace.solid_bridge:
            with QSignalBlocker(view.projection):
                view.projection.setCurrentIndex(int(bool(cam.fov)))
        self.camera_changed()

    def orient(self,key,view=None):
        view = view or self.workspace.active_view()
        pose = self.starting_pose(view)
        pose.update(zip(("azimuth","elevation","roll"),VIEWS[key][0]))
        if key!="ISO":
            pose["fov"] = 0.
        self.apply_camera_pose(view,pose)

    def camera_changed(self,*_):
        cam = self.workspace.active_view().view.camera
        state = np.array((cam.azimuth,cam.elevation,cam.roll))
        for key,button in self.orientations.items():
            difference=(state-np.asarray(VIEWS[key][0])+180)%360-180
            button.setChecked(bool(np.max(np.abs(difference))<.05))
        if self.has_display and not self.label_timer.isActive():
            self.label_timer.start()

    def change_view(self,*_):
        on_view = self.workspace.model_views.currentIndex()<2
        self.grid.setChecked(self.window.structural_viewport.grid_visible)
        for widget in (self.top,self.bottom,self.legend):
            widget.setVisible(on_view and (widget is not self.legend or bool(self.legend.text())))
        if on_view:
            view = self.workspace.active_view()
            solid = view is self.workspace.solid_bridge
            states = (view.presentation.checked("nodes"),
                      view.presentation.checked("member IDs"),view.presentation.checked("supports")) if solid else (
                      view._node_marker.visible,view._show_member_labels,view._support_marker.visible)
            for button,state in zip(self.visibility.values(),states):
                button.setChecked(state)
            self.camera_changed()
            if self.has_display:
                self.render()

    def toggle(self,name,checked):
        view = self.workspace.active_view()
        if name=="Labels" and self.has_display:
            self.place_labels()
            return
        if view is self.workspace.solid_bridge:
            for key in {"Nodes":("nodes",),"Labels":("member IDs","node IDs"),"Supports":("supports",)}[name]:
                view.presentation.controls[key].setChecked(checked)
        elif name=="Nodes":
            view._node_marker.visible = checked
        elif name=="Supports":
            view._support_marker.visible = checked
        else:
            view._show_node_labels = view._show_member_labels = checked
            view._update_labels()
        self.place_labels()
        view.canvas.update()

    def set_scale(self,value):
        self.auto_deformation = False
        self.window.displacement_workspace.scale.setValue(value)
        self.render()

    def sync_scale(self,value):
        self.auto_deformation = False
        with QSignalBlocker(self.amp):
            self.amp.setValue(value)
        self.render()

    def set_deformation_mode(self, mode):
        self.deformation_mode = mode
        for index, button in enumerate(self.deformation_buttons):
            button.setChecked(index == mode)
        self.buttons["Deflected"].setChecked(bool(mode))
        self.amp.setVisible(bool(mode))
        self.deformed_options.setVisible(mode == 1)
        if self.has_display:
            for scene in self.window.displacement_workspace.scenes.values():
                scene.clear()
            self.render()
        else:
            self.clear()
            self.set_note("")

    def reset_deformation(self):
        self.shape_color = QColor(color("deformation"))
        self.shape_opacity,self.shape_width = 58.,1.6
        self.shape_style = "Auto"
        self.auto_deformation = True
        self.render()

    def choose_deformed_color(self):
        color = QColorDialog.getColor(self.shape_color,self.window,"Deformed overlay color")
        if color.isValid():
            self.shape_color = color
            self.render()

    def set_deformed_number(self,attr,label,minimum,maximum):
        value,accepted = QInputDialog.getDouble(self.window,"Deformation display",label,
                                                 getattr(self,attr),minimum,maximum,1)
        if accepted:
            setattr(self,attr,value)
            self.render()

    def set_shape_style(self,style):
        self.shape_style = style
        self.render()

    def activate(self,name):
        if name=="Deflected":
            self.set_deformation_mode(0 if self.deformation_mode else 1)
            return
        if name=="Results":
            self.window.analysis_dock.show()
            self.window.analysis_tabs.setCurrentWidget(self.window.results_page)
            return
        if name=="Design":
            self.active = None
            self.clear()
            self.set_note("Verified member design results are unavailable.")
            QMessageBox.information(self.window,"Member design","The project has no verified member design result. Internal forces are available through Axial, Shear, Moment and Torque.")
        else:
            self.active = None if self.active==name else name
        self.clear()
        with QSignalBlocker(self.component):
            self.component.clear()
            entries = CONTOURS if self.active=="Contour" else FORCES.get(self.active,[])
            if self.active=="Reactions":
                entries = [(k,c,u,l if c is not None else "Resultant support force") for l,k,c,u in NODE if k=="reaction"]
            for kind,component,unit,label in entries:
                self.component.addItem(label,(kind,component,unit))
        self.component.setVisible(self.component.count()>1)
        for key,button in self.buttons.items():
            if key != "Deflected":
                button.setChecked(self.active==key)
        if self.has_display:
            for scene in self.window.displacement_workspace.scenes.values():
                scene.clear()
            self.render()
        elif name!="Design":
            self.set_note("")

    def set_note(self,note):
        tone = getattr(self,"legend_color",None)
        swatch = f'<span style="color:{tone}">&#9632;</span> ' if tone and note else ""
        self.legend.setText(swatch+escape(note))
        self.legend.setVisible(bool(note) and self.workspace.model_views.currentIndex()<2)

    def clear(self):
        vp = self.window.structural_viewport
        solid = self.workspace.solid_bridge
        restore_analytic_nodes = bool(getattr(vp, "result_display_positions", {}))
        restore_solid_selection = bool(getattr(solid, "result_display_positions", {}))
        vp.result_display_positions = {}
        solid.result_display_positions = {}
        self.panel.toolbar_managed = self.has_display
        solid.toolbar_managed = self.has_display
        self.panel.clear_overlay(showing_loads=self.has_display)
        vp.set_deformation(False)
        vp.set_reactions(False)
        for overlay in self.deformations.values():
            overlay.hide()
        solid.presentation.set_deck_deformation()
        vp._refresh_selection()
        if restore_analytic_nodes:
            vp._draw_nodes()
        if restore_solid_selection:
            solid.inspect()
            solid.presentation.draw_labels()
        for contour in self.contours.values():
            contour.visible = False
        solid.toolbar_scale = None
        solid.toolbar_force_record = None
        for key in ("loads","reactions","displacement"):
            action = solid.presentation.controls[key]
            with QSignalBlocker(action):
                action.setChecked(False)
        for visual in (solid.presentation.lines["loads"],solid.presentation.lines["reactions"],
                       solid.presentation.meshes["displacement"],*self.text.values()):
            visual.visible = False
        solid.force.setCurrentIndex(0)
        self.label_rows = []
        self.legend_color = None

    def render(self,*_):
        if not self.has_display or self.workspace.model_views.currentIndex()>1 or getattr(self,"refreshing",False):
            return
        self.refreshing = True
        try:
            self.render_result()
        finally:
            self.refreshing = False

    def render_result(self):
        self.clear()
        self.panel.toolbar_managed = True
        display = self.active or "Deflected"
        kind,component,unit = self.component.currentData() or ("displacement",None,"m")
        source = self.panel.selection
        key = source.currentData()
        run = self.panel.report_runs.get(key)
        record = current_record(self.window.model,key,run,self.panel.result_sets.get(key),self.panel.result_stamps.get(key))
        provenance = f"run {run.id[:8]}" if run else ""
        if key and key[0] == "category" and (self.deformation_mode or display in FORCES):
            solved = self.panel.envelopes.viewport_source(key[1], component if display in FORCES else None)
            if solved is not None:
                case, result, snapshot = solved
                record = result, snapshot, None
                provenance = f"{key[1]} combined" if case[0] == "permanent" else f"Case {case[1]}"
        if not record or not hasattr(record[0],"end_forces"):
            self.set_note(f"{DEFORMATION_MODES[self.deformation_mode] if self.deformation_mode else display} · {source.currentText()} · Solve the structure to display current results.")
            return
        result,snapshot,_ = record
        view = self.workspace.active_view()
        solid = view is self.workspace.solid_bridge
        if not solid:
            view.set_results(dict(U=result.U,reactions=result.reactions,fixed=result.fixed,
                                  index=result.index,end_forces=result.end_forces))
        displaced = {}
        if self.deformation_mode:
            if self.auto_deformation:
                with QSignalBlocker(self.amp):
                    self.amp.setValue(automatic_scale(snapshot,result))
            overlay = self.deformations[view]
            overlay.draw(snapshot,result,self.amp.value(),self.shape_color,self.shape_opacity/100,
                         self.shape_width,self.shape_style,True,
                         original_finish=self.deformation_mode == 2)
            overlay.show_base(self.deformation_mode == 1)
            displaced = overlay.positions
            if solid:
                view.presentation.set_deck_deformation(displaced)
            if self.deformation_mode == 2:
                view.result_display_positions = displaced
        positions_by_node = view.result_display_positions
        if positions_by_node:
            if solid:
                view.inspect()
                view.presentation.draw_labels()
            else:
                view._draw_nodes()
                view._refresh_selection()

        palette_key = result_key(kind,component)
        self.legend_color = ("#48667c" if self.deformation_mode == 2 else self.shape_color.name()) if display=="Deflected" else color(palette_key)
        self.text[view].color = self.legend_color
        if display in FORCES or display=="Contour" and kind=="member":
            if self.result_identity is not result:
                self.profiles = member_profiles(snapshot,result)
                self.result_identity = result
            extrema = {}
            limits = []
            for mid,profile in self.profiles.items():
                member = snapshot.members[mid]
                if solid and not view.presentation.visible_member(member):
                    continue
                a,b = (np.array(positions_by_node.get(n,snapshot.nodes[n].coords())) for n in (member.node_i,member.node_j))
                stations = np.concatenate([x for x,_ in profile])
                factor = 1/snapshot.sections[member.section].A if unit=="kPa" else 1
                values = np.concatenate([y[:,component] for _,y in profile])*factor/1000
                limits.extend((values.min(),values.max()))
                i = np.abs(values).argmax()
                extrema[mid] = (values[i],a+(b-a)*stations[i]/stations[-1])
                self.label_rows.append((extrema[mid][1],values[i]))
            peak = max((abs(v) for v,p in extrema.values()),default=0.)
            if display=="Contour":
                colors = {mid:tuple(gradient(v,peak,palette_key)) for mid,(v,p) in extrema.items()}
                positions,rgba = [],[]
                for mid,tone in colors.items():
                    member = snapshot.members[mid]
                    positions.extend(positions_by_node.get(n,snapshot.nodes[n].coords()) for n in (member.node_i,member.node_j))
                    rgba.extend((tone,tone))
                if positions:
                    contour = self.contours[view]
                    contour.set_data(pos=np.asarray(positions),color=np.asarray(rgba))
                    contour.visible = True
            elif solid:
                view.toolbar_force_record = provenance, record
                for i in range(view.force.count()):
                    if view.force.itemData(i)==(component,unit):
                        view.force.setCurrentIndex(i)
                        break
            else:
                for i in range(self.panel.result_type.count()):
                    if self.panel.result_type.itemData(i)==(kind,component,unit):
                        with QSignalBlocker(self.panel.result_type):
                            self.panel.result_type.setCurrentIndex(i)
                        self.panel.draw_results(show_overlay=True, record=record)
                        break
            values = limits
        else:
            data = {nid:display_value(value,unit) for nid,value in node_values(result,kind,component)}
            self.label_rows = [(positions_by_node.get(n,snapshot.nodes[n].coords()),v) for n,v in data.items()]
            values = list(data.values())
            if display=="Contour":
                from vispy.scene.visuals import Markers
                if data:
                    self.panel.result_geometry = Markers(parent=view.view.scene)
                    self.panel.result_geometry.set_data(np.array([p for p,_ in self.label_rows]),
                        face_color=gradient(values,max(map(abs,values),default=0),palette_key),size=9,edge_width=0)
            elif display=="Deflected":
                self.label_rows = [(displaced.get(nid,snapshot.nodes[nid].coords()),value)
                                   for nid,value in data.items()]
            elif solid:
                view.toolbar_reaction_component = component
                view.presentation.controls["reactions"].setChecked(True)
            else:
                view.set_reactions(True,component)
        component_name = self.component.currentText() if self.component.count() else "Displacement magnitude"
        legend = f"{source.currentText()} · {component_name} · {provenance}"
        if values:
            legend += f" · {min(values):+.3f} to {max(values):+.3f} {unit}"
        if display=="Axial":
            legend += " · + tension / − compression"
        if display=="Contour":
            peak=max(map(abs,values),default=0.)
            legend += f" · Blue −{peak:.3f} / gray 0.000 / red +{peak:.3f} {unit}"
        if display in FORCES:
            legend += " · Signed ordinates in member-local axes"
        if self.deformation_mode:
            legend += f" · {DEFORMATION_MODES[self.deformation_mode]} · Display scale ×{self.amp.value():.3f}"
        self.set_note(legend)
        self.place_labels()
        view.canvas.update()

    def place_labels(self):
        for visual in self.text.values():
            visual.visible = False
        if (not self.has_display or self.workspace.model_views.currentIndex()>1 or not self.label_rows
                or not self.visibility["Labels"].isChecked()):
            return
        view = self.workspace.active_view()
        extent = np.linalg.norm(np.ptp([n.coords() for n in self.window.model.nodes.values()],axis=0))
        zoom = extent/max(1e-12,view.view.camera.scale_factor or 1.)
        if zoom<2.2:
            return
        points = np.array([pos for pos,_ in self.label_rows])
        projected = view.view.scene.transform.map(points)
        w,h = view.view.size
        occupied,indices = [],[]
        for i,(x,y,z,scale) in enumerate(projected):
            if not np.isfinite([x,y,scale]).all() or scale<=0:
                continue
            x,y = x/scale,y/scale
            if not (0<=x<=w and 0<=y<=h) or (x<max(self.cubes[view].geometry().right(),self.cubes[view].reset_button.geometry().right())+7
                                                  and y<self.cubes[view].geometry().bottom()+7):
                continue
            if all(abs(x-px)>78 or abs(y-py)>25 for px,py in occupied):
                occupied.append((x,y))
                indices.append(i)
        if indices:
            visual = self.text[view]
            visual.font_size = min(5.5,3.8+zoom*.19)
            visual.pos = points[indices]
            values = (self.label_rows[i][1] for i in indices)
            visual.text = [f"{value:+.3e}" if self.active is None and self.deformation_mode and 0<abs(value)<.0005 else f"{value:+.3f}"
                           for value in values]
            visual.visible = True
        view.canvas.update()


class MaterialTakeOff(QTableWidget):
    def __init__(self,model):
        super().__init__(0,6)
        self.model = model
        self.setHorizontalHeaderLabels(("Material","Section","Members","Length (m)","Volume (m³)","Mass (kg)"))
        self.horizontalHeader().setStretchLastSection(True)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.dirty = True
        model.add_listener(self.changed)

    def changed(self,*_,**__):
        self.dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self,event):
        super().showEvent(event)
        self.refresh()

    def refresh(self):
        if not self.dirty:
            return
        self.dirty = False
        rows = defaultdict(lambda:[0,0.,0.,0.])
        for member in self.model.members.values():
            if member.node_i not in self.model.nodes or member.node_j not in self.model.nodes:
                continue
            length = dist(self.model.nodes[member.node_i].coords(),self.model.nodes[member.node_j].coords())
            section = self.model.sections.get(member.section)
            material = self.model.materials.get(member.material)
            row = rows[member.material,member.section]
            row[0] += 1
            row[1] += length
            row[2] = row[2]+length*section.A if section and row[2] is not None else None
            row[3] = row[3]+length*section.A*material.density if section and material and row[3] is not None else None
        self.setRowCount(len(rows))
        for i,((material,section),(n,length,volume,mass)) in enumerate(sorted(rows.items())):
            for j,value in enumerate((material,section,n,length,volume,mass)):
                self.setItem(i,j,QTableWidgetItem("Unavailable" if value is None else f"{value:.3f}" if isinstance(value,float) else str(value)))
