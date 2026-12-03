"""Bridge displacement inspection for the dashboard's analysis dock."""
import numpy as np
from PyQt6.QtCore import QSignalBlocker, QTimer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QLabel, QPushButton, QWidget)
from vispy.scene.visuals import Line, Markers, Mesh, Text

from rendering.bridge_displacement_geometry import (arrow, deform_solid, joint_motion, member_motion,
                                                     references, relative_movement, translations)


def components(names, values, unit, factor=1.):
    return " | ".join(f"{name} {value*factor:+.3f} {unit}" for name,value in zip(names,values))


NAVY = (.13,.22,.32,1.)
from rendering.result_palette import color,rgb



class DisplacementScene:
    def __init__(self, viewport, solid=False):
        self.viewport = viewport
        self.solid = solid
        parent = viewport.view.scene
        self.deformed = (Mesh(shading="flat", color=(*rgb("deformation"),.63), parent=parent) if solid
                         else Line(connect="segments", color=color("deformation"), width=2, parent=parent))
        if solid:
            self.deformed.set_gl_state("translucent", depth_test=True, depth_func="lequal", cull_face=False)
        self.arrows = Line(connect="segments", color=color("deformation"), width=2, parent=parent)
        self.levels = Line(connect="segments", color=(.42,.5,.57,.52), width=1, parent=parent)
        self.starts = Markers(parent=parent)
        self.ends = Markers(parent=parent)
        self.selection = (Mesh(color="#c89232", shading="flat", parent=parent) if solid else
                          Line(connect="segments", color="#c89232", width=3, parent=parent))
        if solid:
            self.selection.set_gl_state("opaque", depth_test=True, depth_func="lequal", cull_face=False)
        self.labels = Text(face="Segoe UI", font_size=6.5, color=color("deformation"), anchor_x="left",
                           anchor_y="bottom", parent=parent)
        self.elevations = Text(face="Segoe UI", font_size=6.5, color="#546779", anchor_x="left",
                               anchor_y="top", parent=parent)
        self.visuals = (self.deformed,self.arrows,self.levels,self.starts,self.ends,
                        self.selection,self.labels,self.elevations)
        for order,visual in enumerate(self.visuals, 10):
            visual.order = order
            visual.visible = False
        self.prior = None
        self.annotations = []
        viewport.view.camera.transform.changed.connect(self.layout_annotations)

    def clear(self):
        self.annotations.clear()
        for visual in self.visuals:
            visual.visible = False
        if self.prior is not None:
            for visual, state in self.prior:
                if not self.solid and self.viewport._results is None and visual in (
                        self.viewport._deformed_line, self.viewport._reaction_line):
                    state = False
                visual.visible = state
            self.prior = None
            if self.solid and self.viewport.isVisible():
                self.viewport.refresh_results()
            self.viewport.canvas.update()

    def draw(self, model, xyz, vectors, offsets, options):
        show_base, show_deformed, arrows, labels, levels, selected, refs, direction, member_id = options
        vp = self.viewport
        if self.prior is None:
            if self.solid:
                other = (vp.surface, vp.deck, *vp.shadows, vp.highlight, vp.force_fill, vp.force_lines, vp.force_labels)
            else:
                other = (vp._member_line, vp._deformed_line, vp._reaction_line,
                         vp._grid_minor, vp._grid_major, vp._grid_center)
            self.prior = [(visual,visual.visible) for visual in other]
        for visual in self.visuals:
            visual.visible = False
        self.annotations.clear()
        if self.solid:
            vp.surface.visible = show_base and any(vp.presentation.visible_member(model.members[mid]) for mid in vp.solids)
            vp.deck.visible = show_base and vp.presentation.arch_visible("deck")
            for visual in (vp.highlight, vp.force_fill, vp.force_lines, vp.force_labels, *vp.shadows):
                visual.visible = False
        else:
            for visual,_ in self.prior:
                visual.visible = False
            vp._member_line.visible = show_base

        displaced, triangles = [], []
        for mid,m in model.members.items():
            ni,nj = m.node_i,m.node_j
            if ni not in xyz or nj not in xyz:
                continue
            a,b = xyz[ni],xyz[nj]
            if not self.solid:
                displaced.extend((a+offsets[ni],b+offsets[nj]))
            elif show_deformed and vp.presentation.visible_member(m) and mid in vp.solids:
                vertices, faces = vp.solids[mid]
                shifted = deform_solid(vertices,a,b,offsets[ni],offsets[nj])
                if shifted is not None:
                    triangles.extend(faces+len(displaced))
                    displaced.extend(shifted)
        if show_deformed and displaced:
            if self.solid:
                self.deformed.set_data(vertices=np.asarray(displaced), faces=np.asarray(triangles), color=(*rgb("deformation"),.63))
            else:
                self.deformed.set_data(pos=np.asarray(displaced),color=color("deformation"))
            self.deformed.visible = True

        if member_id is not None and (show_base or show_deformed):
            m = model.members[member_id]
            a,b = xyz[m.node_i],xyz[m.node_j]
            da,db = offsets[m.node_i],offsets[m.node_j]
            if self.solid and member_id in vp.solids and m.group not in vp.hidden_groups:
                vertices, faces = vp.solids[member_id]
                mesh = deform_solid(vertices,a,b,da,db) if show_deformed else vertices
                if mesh is not None:
                    self.selection.set_data(vertices=mesh, faces=faces)
                    self.selection.visible = True
            elif not self.solid:
                self.selection.set_data(pos=np.asarray([a+da,b+db] if show_deformed else [a,b]))
                self.selection.visible = True

        low, high = np.min(list(xyz.values()),axis=0), np.max(list(xyz.values()),axis=0)
        span = np.linalg.norm(high-low)
        starts, ends, lines, texts, anchors = [],[],[],[],[]
        for nid in selected:
            a = xyz[nid]
            delta = offsets[nid]
            b = a + delta
            actual = vectors[nid] * 1000
            starts.append(a)
            ends.append(b)
            lines.extend(arrow(a,b,span))
            if direction == 3:
                reading = "  ".join(f"{axis} {x:+.3f}" for axis,x in zip(("UX","UY","UZ"),actual))
                reading += f"  |U| {np.linalg.norm(actual):.3f}"
            else:
                reading = f"U{'XYZ'[direction]} {actual[direction]:+.3f}"
            texts.append(f"  J{nid} {reading} mm")
            anchors.append(b)
        if arrows and starts:
            if lines:
                self.arrows.set_data(pos=np.asarray(lines),color=color("deformation"))
                self.arrows.visible = True
            self.starts.set_data(np.asarray(starts), size=7, face_color=NAVY, edge_width=0)
            self.ends.set_data(np.asarray(ends), size=4, face_color=color("deformation"), edge_width=0)
            self.starts.visible = self.ends.visible = True
        if labels and texts:
            self.annotations.append((self.labels, np.asarray(anchors), texts))
        if levels and refs:
            lines, labels, anchors = [], [], []
            for name,nid in refs:
                a = xyz[nid]
                b = a + (.025*span,0,0)
                lines.extend((a,b))
                anchors.append(b)
                labels.append(f"  {name}  Z {a[2]:+.3f} m")
            self.levels.set_data(pos=np.asarray(lines))
            self.annotations.append((self.elevations, np.asarray(anchors), labels))
            self.levels.visible = True
        self.layout_annotations()
        vp.canvas.update()

    def layout_annotations(self, *_args):
        if not self.annotations:
            return
        view = self.viewport.view
        width, height = view.size
        if min(width,height) < 40:
            return
        transform = view.scene.transform
        occupied = []
        for visual, anchors, captions in self.annotations:
            mapped = np.asarray(transform.map(anchors))
            positions, text = [], []
            for p, caption in zip(mapped,captions):
                if not np.all(np.isfinite(p)) or p[3] <= 0:
                    continue
                x,y = p[:2] / p[3]
                if not (0 <= x <= width and 0 <= y <= height):
                    continue
                label_width = min(width-18, max(65,len(caption)*8.2))
                x = float(np.clip(x+8, 8, width-label_width-8))
                offsets = (0, -20, 20, -40, 40, -60, 60, -80, 80, -100, 100, -120, 120)
                for offset in offsets:
                    baseline = float(np.clip(y + offset, 17, height-17))
                    if all(abs(level-baseline) >= 18 or x+label_width<=left or x>=right
                           for left,right,level in occupied):
                        break
                occupied.append((x,x+label_width,baseline))
                shifted = p.copy()
                shifted[:2] = (x*p[3],baseline*p[3])
                world = transform.imap(shifted)
                if np.all(np.isfinite(world)) and world[3]:
                    positions.append(world[:3]/world[3])
                    text.append(caption)
            visual.visible = bool(positions)
            if positions:
                visual.pos, visual.text = np.asarray(positions), text


class DisplacementWorkspace:
    def __init__(self, window, layout):
        self.window = window
        self.scenes = {}
        self.shape = None
        self.initial_scale = True
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        controls = QWidget()
        grid = QGridLayout(controls)
        self.checks = []
        for column, title in enumerate(("Undeformed", "Deformed", "Joint arrows", "Displacement labels", "Reference elevations (m)")):
            toggle = QCheckBox(title)
            toggle.setChecked(column != 4)
            toggle.toggled.connect(self.queue)
            grid.addWidget(toggle,0,column)
            self.checks.append(toggle)
        grid.addWidget(QLabel("Displayed magnification"),1,0)
        self.scale = QDoubleSpinBox()
        self.scale.setRange(.001,1000000)
        self.scale.setDecimals(3)
        self.scale.setValue(100)
        self.scale.setSuffix("×")
        self.scale.valueChanged.connect(self.queue)
        grid.addWidget(self.scale,1,1)
        automatic = QPushButton("Auto magnification")
        automatic.clicked.connect(self.auto_scale)
        grid.addWidget(automatic,1,4)
        self.direction = QComboBox()
        self.direction.addItems(("Global X (UX)","Global Y (UY)","Global Z (UZ)","Global XYZ"))
        self.direction.setCurrentIndex(3)
        self.direction.currentIndexChanged.connect(self.queue)
        grid.addWidget(self.direction,1,2)
        self.reference_arrows = QCheckBox("Include reference joints")
        self.reference_arrows.toggled.connect(self.queue)
        grid.addWidget(self.reference_arrows,1,3)
        self.joint = QComboBox()
        self.other_joint = QComboBox()
        for column, (caption, picker) in enumerate((("Joint",self.joint),("Compare to",self.other_joint))):
            grid.addWidget(QLabel(caption),2,column*2)
            grid.addWidget(picker,2,column*2+1)
            picker.currentIndexChanged.connect(self.joint_changed if picker is self.joint else self.queue)
        self.fit = QPushButton("Fit both shapes")
        self.fit.clicked.connect(self.fit_shapes)
        grid.addWidget(self.fit,2,4)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.member = QComboBox()
        self.member.addItem("Inspect joints", None)
        self.member.currentIndexChanged.connect(self.queue)
        grid.addWidget(QLabel("Inspect member"),3,0)
        grid.addWidget(self.member,3,1,1,2)
        self.show_positions = QCheckBox("Show joint positions (m)")
        self.show_positions.toggled.connect(self.queue)
        grid.addWidget(self.show_positions,3,3,1,2)
        grid.addWidget(self.summary,4,0,1,5)
        layout.addWidget(controls)

    def connect(self):
        w = self.window
        w.analysis_tabs.currentChanged.connect(self.queue)
        w.analysis_dock.visibilityChanged.connect(self.queue)
        w.load_assignment.selection.currentIndexChanged.connect(self.queue)
        w.structural_viewport.node_selected.connect(self.select_joint)
        w.structural_viewport.member_selected.connect(self.select_member)
        solid = getattr(getattr(w,"workspace",None),"solid_bridge",None)
        if solid is not None:
            solid.parentWidget().parentWidget().currentChanged.connect(self.queue)
            solid.entity.currentIndexChanged.connect(
                lambda: self.select_joint(solid.entity.currentData()) if solid.mode.currentIndex()==1 else None)
            solid.force.currentIndexChanged.connect(self.queue)
            solid.presentation.controls["deck"].toggled.connect(self.queue)
            solid.presentation.mode_changed.connect(self.queue)

    def open(self):
        w = self.window
        w.analysis_dock.show()
        w.analysis_tabs.setCurrentWidget(w.displacements_page)
        self.queue()

    def queue(self, *_args):
        self.timer.start(0)

    def select_joint(self, key):
        if self.joint.findData(key) >= 0:
            self.member.setCurrentIndex(0)
            self.joint.setCurrentIndex(self.joint.findData(key))

    def joint_changed(self):
        self.member.setCurrentIndex(0)
        self.queue()

    def select_member(self, key):
        index = self.member.findData(key)
        if index >= 0 and self.window.analysis_tabs.currentWidget() is self.window.displacements_page:
            self.member.setCurrentIndex(index)

    def refresh(self):
        w = self.window
        toolbar = getattr(getattr(w,"workspace",None),"viewport_tools",None)
        if toolbar is not None and toolbar.has_display:
            for scene in self.scenes.values():
                scene.clear()
            self.summary.setText("The viewport results toolbar controls the current overlay.")
            return
        if not w.analysis_dock.isVisible() or w.analysis_tabs.currentWidget() is not w.displacements_page:
            for scene in self.scenes.values():
                scene.clear()
            return
        record = w.load_assignment.result_sets.get(w.load_assignment.selection.currentData())
        data = record[0] if record else None
        if data is None or getattr(data,"revision",None) != w.model.revision or getattr(data,"U",None) is None:
            self.shape = None
            for scene in self.scenes.values():
                scene.clear()
            self.summary.setText("Solve the selected static load case or combination to display displacements.")
            return
        vectors = translations(data)
        xyz = {key: np.asarray(w.model.nodes[key].coords()) for key in vectors if key in w.model.nodes}
        if not xyz:
            return
        refs = references(w.model,xyz)
        members = {m["id"]: m for m in data.members if m["ni"] in xyz and m["nj"] in xyz}
        if tuple(self.member.itemData(i) for i in range(1,self.member.count())) != tuple(sorted(members)):
            prior = self.member.currentData()
            with QSignalBlocker(self.member):
                self.member.clear()
                self.member.addItem("Inspect joints", None)
                for key in sorted(members):
                    self.member.addItem(str(key),key)
                self.member.setCurrentIndex(max(0,self.member.findData(prior)))
        active_member = members.get(self.member.currentData())
        for picker, default in ((self.joint, refs[0][1] if refs else next(iter(xyz))),
                                (self.other_joint, refs[-1][1] if refs else next(reversed(xyz)))):
            if tuple(picker.itemData(i) for i in range(picker.count())) != tuple(sorted(xyz)):
                prior = picker.currentData()
                with QSignalBlocker(picker):
                    picker.clear()
                    for key in sorted(xyz):
                        caption = ", ".join(n for n,k in refs if k == key)
                        picker.addItem(f"{key}  {caption}" if caption else str(key),key)
                    index = picker.findData(prior)
                    picker.setCurrentIndex(index if index >= 0 else picker.findData(default))
        joint, other = self.joint.currentData(), self.other_joint.currentData()
        direction = self.direction.currentIndex()
        scale = self.scale.value()
        mask = np.eye(3)[direction] if direction < 3 else np.ones(3)
        if self.initial_scale:
            self.initial_scale = False
            self.set_auto_scale(xyz, vectors, mask)
            scale = self.scale.value()
        offsets = {key: vectors[key]*scale*mask for key in xyz}
        primary = [active_member["ni"],active_member["nj"]] if active_member else [joint,other]
        selected = list(dict.fromkeys([*primary,*([key for _,key in refs] if self.reference_arrows.isChecked() else [])]))
        flags = [box.isChecked() for box in self.checks]
        solid = getattr(getattr(w,"workspace",None),"solid_bridge",None)
        viewport = solid if solid is not None and solid.isVisible() else w.structural_viewport
        for key,state in self.scenes.items():
            if key is not viewport:
                state.clear()
        if viewport not in self.scenes:
            self.scenes[viewport] = DisplacementScene(viewport,viewport is solid)
        self.scenes[viewport].draw(w.model,xyz,vectors,offsets,(*flags,selected,refs,direction,self.member.currentData()))
        self.shape = viewport, xyz, offsets
        self.auto_data = xyz, vectors
        lower,upper,delta,height,slopes = relative_movement(xyz,vectors,joint,other)
        delta *= 1000
        ratio = (f" | ΔUX/ΔZ {slopes[0]*100:+.3f}% | ΔUY/ΔZ {slopes[1]*100:+.3f}%" if slopes is not None
                 else " | Ratio unavailable at equal elevations")
        load_id = w.load_assignment.selection.currentData()
        load_label = f"{w.load_assignment.selection.currentText()} [{load_id[1] or load_id[0]}]"
        details = self.describe_member(data, active_member, vectors, record[1]) if active_member else self.describe_joint(data, joint, xyz)
        self.summary.setText(
            f"{load_label} | Original structure · Displaced ×{scale:.3f} ({self.direction.currentText()})\n"
            + details + ("" if active_member else
            f"\nComparison J{upper} − J{lower} · ΔUX {delta[0]:+.3f} mm | ΔUY {delta[1]:+.3f} mm"
            f" | ΔZ {height:.3f} m{ratio}"))

    def describe_joint(self, result, key, xyz):
        vector, total, rotation = joint_motion(result, key)
        text = f"Joint {key} · Actual global displacement · {components(('UX','UY','UZ'),vector,'mm',1000)} | Resultant {total*1000:.3f} mm"
        if rotation is not None:
            text += "\nGlobal rotation · " + components(("RX","RY","RZ"),rotation,"mrad",1000)
        if self.show_positions.isChecked():
            for label, points in (("Original position",xyz[key]),("Actual displaced position",xyz[key]+vector)):
                text += f"\n{label} · " + components(("X","Y","Z"),points,"m")
        return text

    def describe_member(self, result, member, vectors, snapshot=None):
        from core.member_deflection import transverse_extrema

        local, change, rotations = member_motion(result, member, vectors)
        text = (f"Member {member['id']} · Nodal displacement-based deformation · Axial end change {change[0]*1000:+.3f} mm\n"
                f"Local transverse end change · {components(('Δuy','Δuz'),change[1:],'mm',1000)}")
        for i, (end, node) in enumerate((("I",member["ni"]),("J",member["nj"]))):
            text += (f"\n{end} node {node} · {components(('ux','uy','uz'),local[i],'mm',1000)}"
                     f" | Global vertical UZ {vectors[node][2]*1000:+.3f} mm")
            if rotations[i] is not None:
                text += " | " + components(("rx","ry","rz"),rotations[i],"mrad",1000)
        extrema = transverse_extrema(snapshot, result, member) if snapshot is not None else {}
        for axis, (low, x_low, high, x_high) in extrema.items():
            text += (f"\nChord-relative {axis} · Min {low*1000:+.3f} mm at x={x_low:.3f} m"
                     f" | Max {high*1000:+.3f} mm at x={x_high:.3f} m")
        if extrema:
            return text + "\nLocal x starts at end i. The viewport displays nodal chords at the selected scale."
        return text + "\nChord-relative bending is unavailable for this member or result."

    def fit_shapes(self):
        if self.shape is None:
            return
        viewport, xyz, offsets = self.shape
        points = np.asarray([*xyz.values(),*(xyz[key]+offsets[key] for key in xyz)])
        if hasattr(viewport,"fit_points"):
            viewport.fit_points(points)
        else:
            low,high = points.min(axis=0), points.max(axis=0)
            viewport.view.camera.set_range(x=(low[0],high[0]),y=(low[1],high[1]),z=(low[2],high[2]),margin=.10)

    def auto_scale(self):
        if self.shape is not None:
            direction = self.direction.currentIndex()
            mask = np.eye(3)[direction] if direction < 3 else np.ones(3)
            self.set_auto_scale(*self.auto_data, mask)

    def set_auto_scale(self, xyz, vectors, mask):
        peak = max((np.linalg.norm(vectors[key]*mask) for key in xyz),default=0.)
        span = np.linalg.norm(np.ptp(list(xyz.values()),axis=0))
        self.scale.setValue(.06*span/peak if peak and span else 1.)
