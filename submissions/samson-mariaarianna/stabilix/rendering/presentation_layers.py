"""Display-only layers hosted by the existing solid VisPy canvas."""
import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QInputDialog, QLabel, QMenu, QToolButton
from vispy import scene

from core.calculation_report import current_record, load_label
from core.drawing_sheets import inferred_grid
from core.structural_response import StructuralResponse
from rendering.bridge_connection_geometry import bearing_mesh, connection_kind, joint_mesh
from rendering.bridge_displacement_geometry import arrow, deform_solid, moment_arrow, translations
from rendering.result_palette import color,rgb
from rendering.bridge_presentation import deck_details, deck_mesh, deck_warp, pylon_envelopes

ONLY = "VISUALIZATION ONLY – NOT INCLUDED IN STRUCTURAL ANALYSIS"
TEACHING = "ILLUSTRATIVE TEACHING EXAMPLE – NOT AN ACTUAL SOLVER RESULT"
LAYERS = {
    "deck": ("Deck / roadway surface", "Nonstructural physical component", "Modeled deck chords and floor beam top faces"),
    "walk": ("Pedestrian surface strips", "Illustrative / teaching-only component", "Presentation strips within modeled deck bays"),
    "rails": ("Railings", "Nonstructural physical component", "Illustrative rails aligned to the modeled deck edges"),
    "paint": ("Road markings", "Architectural / decorative component", "Illustrative lane markings on modeled deck bays"),
    "cladding": ("Pylon envelopes", "Illustrative / teaching-only component", "Closed envelopes derived from visual_context.csv"),
    "reference": ("Pylon reference outlines", "Illustrative / teaching-only component", "Linework from visual_context.csv"),
}
OVERLAYS = ("nodes","connections","supports","member IDs","node IDs","grid","loads","reactions","displacement")
FINISHES = ("Asphalt", "Concrete", "Simplified")


class PresentationLayers(QObject):
    mode_changed = pyqtSignal(int)

    def __init__(self,view,bar,layout):
        super().__init__(view)
        self.view = view
        self.model = view.model
        self.mode_index = 0
        self.deck_displaced = False
        self.display_deck = None
        self.finish = QComboBox()
        self.finish.addItems(FINISHES)
        bar.insertWidget(0,self.finish)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.insertWidget(1,self.status)
        self.hidden = set()
        self.isolated = None
        self.audit_cache = (None,None)
        button = QToolButton()
        button.setText("Visibility")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        bar.insertWidget(1,button)
        self.menu = QMenu(button)
        button.setMenu(self.menu)
        self.controls = {}
        for key,(name,_,_) in LAYERS.items():
            self.check(key,name)
        self.menu.addSeparator()
        for name in OVERLAYS:
            self.check(name,name.title())
        self.force_menu = self.menu.addMenu("Member force diagrams")
        for index in range(view.force.count()):
            self.force_menu.addAction(view.force.itemText(index),
                                      lambda _checked,index=index:view.force.setCurrentIndex(index))
        self.menu.addSeparator()
        self.menu.addAction("Hide selected member",self.hide_selected)
        self.menu.addAction("Show hidden member by ID",self.reveal)
        self.menu.addAction("Isolate selected member",lambda:self.isolate(False))
        self.menu.addAction("Isolate selected group",lambda:self.isolate(True))
        self.menu.addAction("Show all",lambda:self.visibility(True))
        self.menu.addAction("Hide all",lambda:self.visibility(False))
        self.menu.addAction("Restore defaults",self.restore)
        parent = view.view.scene
        self.meshes = {k:scene.visuals.Mesh(shading="flat",parent=parent) for k in ("cladding","walk","paint","displacement")}
        self.lines = {k:scene.visuals.Line(connect="segments",parent=parent,width=1.4) for k in ("rails","grid","loads","reactions")}
        self.cladding_lit = False
        self.supports = scene.visuals.Mesh(shading="flat",parent=parent)
        self.connections = scene.visuals.Mesh(shading="smooth",parent=parent)
        self.connection_ids = []
        self.connections.visible = False
        self.labels = {k:scene.visuals.Text(parent=parent,face="Segoe UI",font_size=7,color="#1d3b50",anchor_y="bottom")
                       for k in ("member IDs","node IDs")}
        for visual in (*self.meshes.values(),*self.lines.values(),self.supports,*self.labels.values()):
            visual.visible = False
        self.available = set()
        self.mode_changed.connect(self.switch)
        self.finish.currentIndexChanged.connect(self.apply)
        view.canvas.bgcolor = "#e7e8e6"
        self.restore()

    def check(self,key,label):
        action = self.menu.addAction(label)
        action.setCheckable(True)
        action.toggled.connect(self.apply)
        self.controls[key] = action

    def checked(self,key):
        return self.controls[key].isChecked()

    @property
    def architectural(self):
        return self.mode_index == 0

    def set_mode(self, index):
        if index in (0, 1) and index != self.mode_index:
            self.mode_index = index
            self.mode_changed.emit(index)

    def visible_member(self,member):
        if member.id in self.hidden or member.group in self.view.hidden_groups:
            return False
        if self.isolated is None:
            return True
        kind,key = self.isolated
        return (member.id if kind=="member" else member.group)==key

    def hide_selected(self):
        if not self.view.mode.currentIndex() and self.view.entity.currentData() in self.model.members:
            self.hidden.add(self.view.entity.currentData())
            self.refresh_members()

    def reveal(self):
        if not self.hidden:
            return
        mid,accepted = QInputDialog.getItem(self.view,"Show hidden member","Member ID",
                                            [str(mid) for mid in sorted(self.hidden)],0,False)
        if accepted:
            self.hidden.discard(int(mid))
            self.refresh_members()

    def isolate(self,group):
        mid = self.view.entity.currentData()
        if not self.view.mode.currentIndex() and mid in self.model.members:
            member = self.model.members[mid]
            self.isolated = ("group",member.group) if group else ("member",mid)
            self.hidden.discard(mid)
            self.view.hidden_groups.discard(member.group)
            self.refresh_members()

    def visibility(self,visible):
        self.hidden = set() if visible else set(self.model.members)
        self.isolated = None
        self.view.hidden_groups.clear()
        for action in self.view.group_menu.actions():
            action.blockSignals(True)
            action.setChecked(True)
            action.blockSignals(False)
        for action in self.controls.values():
            action.blockSignals(True)
            action.setChecked(visible)
            action.blockSignals(False)
        if not visible:
            self.view.force.setCurrentIndex(0)
            self.view.show_joint_symbol.setChecked(False)
        self.refresh_members()

    def restore(self):
        self.hidden.clear()
        self.isolated = None
        self.view.hidden_groups.clear()
        for action in self.view.group_menu.actions():
            action.blockSignals(True)
            action.setChecked(True)
            action.blockSignals(False)
        for key,action in self.controls.items():
            action.blockSignals(True)
            action.setChecked(key in ("deck","walk","rails","paint","cladding","connections","supports"))
            action.blockSignals(False)
        self.finish.setCurrentIndex(0)
        self.view.force.setCurrentIndex(0)
        self.view.show_joint_symbol.setChecked(False)
        self.refresh_members()

    def update_background(self):
        from theme_manager import get_theme_manager
        from rendering.blueprint_grid import grid_palette

        dark = bool(self.view.window.property("bridgeDarkMode"))
        self.view.canvas.bgcolor = (get_theme_manager().viewport_bg if self.view.grid_visible else
                                    "#303e4d" if dark else ("#e7e8e6" if self.architectural else "#e3ebf2"))
        self.view.grid_floor.set_palette(grid_palette(dark), 0.65)
        for visual in self.labels.values():
            visual.color = "#d7ebfa" if dark else "#1d3b50"
        self.view.canvas.update()

    def switch(self):
        self.update_background()
        self.finish.setEnabled(self.architectural)
        self.view.draw_steel()
        self.view.populate()
        self.apply()
        self.view.draw_forces()

    def refresh_members(self):
        view = self.view
        if not hasattr(view,"presentation") or not hasattr(view,"deck_bays"):
            return
        view.draw_steel()
        view.draw_shadows()
        view.populate()
        view.draw_forces()
        self.apply()

    def rebuild(self):
        view = self.view
        self.available.clear()
        if view.deck_bays:
            self.available.update(("deck","rails","paint","walk"))
        self.set_deck_deformation(force=True)
        if view.reference_matches:
            vertices,faces = pylon_envelopes(view.reference_points)
            if len(vertices):
                self.meshes["cladding"].set_data(vertices=vertices,faces=faces,color="#ab9e88")
                if not self.cladding_lit:
                    # VisPy computes normals when lighting changes.
                    light = self.meshes["cladding"].shading_filter
                    light.light_dir = (-.45,.32,-.83)
                    light.ambient_light = (1.,.98,.93,.79)
                    light.diffuse_light = (1.,.98,.93,.42)
                    light.specular_light = (1.,1.,1.,.02)
                    self.cladding_lit = True
                self.available.add("cladding")
            if len(view.reference_points):
                self.available.add("reference")
        self.apply()

    def set_deck_deformation(self, displaced=None, *, force=False):
        view = self.view
        if not hasattr(view, "deck_bays") or (not displaced and not self.deck_displaced and not force):
            return
        self.deck_displaced = bool(displaced)
        warp = deck_warp(view.deck_anchors, view.positions, displaced) if displaced else None
        self.display_deck = deck_mesh(view.deck_bays, warp=warp) if warp and view.deck_bays else view.deck_geometry
        if view.deck_bays:
            rails, paint, walk = deck_details(view.deck_bays, warp=warp)
            self.lines["rails"].set_data(pos=rails, color="#535f64")
            for key, (vertices, faces), ink in (("paint", paint, "#d5d1ad"), ("walk", walk, "#8a8276")):
                self.meshes[key].set_data(vertices=vertices, faces=faces, color=ink)
        self.draw_deck_finish()
        view.update_deck_visibility()

    def draw_deck_finish(self):
        if self.display_deck is None:
            return
        finish = (id(self.display_deck), self.finish.currentIndex())
        if getattr(self, "deck_finish", None) == finish:
            return
        vertices, faces, colors = self.display_deck
        if self.finish.currentIndex():
            colors = np.array(colors, copy=True)
            colors[:, :3] = (.52, .57, .58) if self.finish.currentText() == "Simplified" else (.61, .59, .54)
        self.view.deck.set_data(vertices=vertices, faces=faces, face_colors=colors)
        self.deck_finish = finish

    def record(self):
        panel = self.view.window.load_assignment
        key = panel.selection.currentData()
        run = panel.report_runs.get(key)
        record = current_record(self.model,key,run,panel.result_sets.get(key),panel.result_stamps.get(key))
        if record and hasattr(record[0],"end_forces"):
            return run,record
        return None,None

    def apply(self,*_):
        view = self.view
        if not hasattr(view,"presentation") or not hasattr(view,"deck_bays"):
            return
        simple = self.finish.currentText()=="Simplified"
        for key,action in self.controls.items():
            if key in LAYERS:
                action.setEnabled(self.architectural and key in self.available)
            elif key in ("loads","reactions","displacement"):
                action.setEnabled(not self.architectural)
        self.force_menu.setEnabled(not self.architectural)
        view.force.setEnabled(not self.architectural)
        for key in ("cladding","walk","paint"):
            self.meshes[key].visible = self.arch_visible(key) and (not simple or key=="cladding")
        self.lines["rails"].visible = self.arch_visible("rails") and not simple
        self.draw_deck_finish()
        view.update_deck_visibility()
        view.update_reference_visibility()
        self.draw_guides()
        run,record = self.record() if not self.architectural or getattr(view,"toolbar_managed",False) else (None,None)
        note = ("Architectural surfaces are visualization only." if self.architectural else
                "Structural members use the shared analytical model.")
        if self.architectural and self.arch_visible("cladding"):
            note += " Pylon envelopes are illustrative."
        if record:
            note += f" {load_label(run.selection)} · run {run.id}"
        if not record and not self.architectural and any(self.checked(x) for x in ("loads","reactions","displacement")):
            note += " Solve the selected static load case or combination for result overlays."
        scale = self.draw_results(record)
        if scale is not None:
            note += f" · Displaced geometry magnified ×{scale:.3f}"
        if self.lines["loads"].visible or self.lines["reactions"].visible:
            note += " · Force and moment vectors are scaled separately."
        if self.lines["loads"].visible:
            note += f" · Applied: point {color('point')} · line {color('distributed')} · couple {color('couple')}"
        if self.lines["reactions"].visible:
            note += f" · Reactions: force {color('reaction')} (kN) · moment {color('reaction_moment')} (kN·m)"
        if view.blender_assets.asset("joint","unit sphere"):
            note += " Blender-generated assets active."
        self.status.setText(note)
        view.inspect()
        view.canvas.update()

    def arch_visible(self,key):
        return self.architectural and key in self.available and self.checked(key)

    def draw_guides(self):
        view = self.view
        xyz = view.positions
        coords = {k:np.asarray(v) for k,v in xyz.items()}
        if not xyz:
            for visual in (self.supports,self.connections,self.lines["grid"],*self.labels.values()):
                visual.visible = False
            return
        lo,hi = np.min(list(xyz.values()),axis=0),np.max(list(xyz.values()),axis=0)
        self.supports.visible = False
        supports = [n for n,flags in self.model.supports.items() if n in xyz and any(flags)]
        if self.checked("supports") and supports:
            vertices,faces,colors = bearing_mesh(self.model,supports)
            imported = [view.blender_assets.geometry("supports", nid) for nid in supports]
            if all(asset is not None for asset in imported):
                points, indices, offset = [], [], 0
                for verts, faces_at_node in imported:
                    points.append(verts)
                    indices.append(faces_at_node+offset)
                    offset += len(verts)
                vertices,faces = np.concatenate(points),np.concatenate(indices)
            self.supports.set_data(vertices=vertices,faces=faces,face_colors=colors)
            self.supports.visible = True
        self.draw_connections()
        self.draw_labels(coords)
        points = []
        if self.checked("grid"):
            configured = getattr(self.view.window,"drawing_sheets",None)
            grids = configured.parse_axes(configured.grid_text) if configured else {0:None,1:None}
            members = [m for m in self.model.members.values() if m.node_i in coords and m.node_j in coords]
            for axis in (0,1):
                rows = inferred_grid(coords,members,axis) if grids[axis] is None else grids[axis]
                for _,location in rows:
                    a,b = lo.copy(),hi.copy()
                    a[axis]=b[axis]=location
                    b[2]=a[2]
                    points.extend((a,b))
        self.lines["grid"].visible = bool(points)
        if points:
            self.lines["grid"].set_data(pos=np.asarray(points),color="#6e95a3")

    def draw_labels(self,coords=None):
        view = self.view
        if coords is None:
            coords = {nid:np.asarray(xyz) for nid,xyz in view.positions.items()}
        displayed = getattr(view,"result_display_positions",{})
        if displayed:
            coords = {nid:displayed.get(nid,xyz) for nid,xyz in coords.items()}
        for key,visual in self.labels.items():
            visual.visible = False
            if not self.checked(key):
                continue
            data = [(mid,(coords[m.node_i]+coords[m.node_j])/2) for mid,m in self.model.members.items()
                    if self.visible_member(m) and m.node_i in coords and m.node_j in coords] if key=="member IDs" else list(coords.items())
            if data:
                visual.text = [str(k) for k,_ in data]
                visual.pos = np.asarray([p for _,p in data])
                visual.visible = True

    def draw_connections(self,*_):
        view = self.view
        self.connections.visible = False
        self.connection_ids = []
        shape = view.blender_assets.geometry("joint","unit sphere")
        displayed = getattr(view,"result_display_positions",{})
        if not self.checked("connections") or (shape is None and not self.checked("nodes")) or not hasattr(view,"connected"):
            return
        chosen = view.entity.currentData() if view.mode.currentIndex()==1 else None
        scope = view.connection_scope.currentIndex()
        ids = [nid for nid,members in view.connected.items() if (scope==0 or nid==chosen) and members]
        if shape is not None:
            points, indices, shades, offset = [], [], [], 0
            verts, faces = shape
            xyz = np.array(list(view.positions.values()))
            if not len(xyz):
                return
            radius = max(np.linalg.norm(np.ptp(xyz,axis=0))*.0012,.015)*view.connection_size.value()/100
            for nid in ids:
                kinds = {connection_kind(self.model,mid,nid) for mid in view.connected[nid]}
                if len(view.connected[nid])<2 and "Pin" not in kinds:
                    continue
                pinned = kinds=={"Pin"}
                color = (.66,.48,.29,1.) if pinned else (.38,.57,.63,1.) if kinds!={"Continuous"} else (.46,.53,.58,1.)
                points.append(verts*radius*(1 if pinned else .65)+displayed.get(nid,view.positions[nid]))
                indices.append(faces+offset)
                shades.extend([color]*len(faces))
                self.connection_ids.append(nid)
                offset += len(verts)
            if points:
                self.connections.set_data(vertices=np.concatenate(points),faces=np.concatenate(indices),face_colors=shades)
                self.connections.visible = True
            return
        self.connection_ids = [nid for nid in ids
            if all(connection_kind(self.model,mid,nid)=="Pin" for mid in view.connected[nid])]
        if self.connection_ids:
            vertices,faces = joint_mesh(self.model,self.connection_ids,view.connection_size.value()/100,
                                        view.solids,view.connected,displayed=displayed)
            self.connections.set_data(vertices=vertices,faces=faces,
                                      color=("#8695a2" if view.connection_finish.currentIndex()==0 else "#ac8957"))
            self.connections.visible = True

    def draw_results(self,record):
        for visual in (self.lines["loads"],self.lines["reactions"],self.meshes["displacement"]):
            visual.visible = False
        view = self.view
        managed = getattr(view, "toolbar_managed", False)
        if not managed and (not record or not self.checked("displacement")):
            self.set_deck_deformation()
        if not record or not any(self.checked(k) for k in ("loads","reactions","displacement")):
            return
        result,snapshot,_ = record
        if self.audit_cache[0] is not result:
            self.audit_cache = result,StructuralResponse(snapshot,result)
        audit = self.audit_cache[1]
        extent = np.linalg.norm(np.ptp(list(view.positions.values()),axis=0))
        distributed = audit.distributed()
        for key,actions in (("loads",audit.applied+distributed),("reactions",audit.supports)):
            if not self.checked(key):
                continue
            segments,colors = [],[]
            component = getattr(view,"toolbar_reaction_component",None)
            vectors_by_type = (([a.force for a in actions],False),([a.moment for a in actions],True))
            if key=="reactions" and getattr(view,"toolbar_managed",False):
                if component is None:
                    vectors_by_type = vectors_by_type[:1]
                else:
                    vectors,flavor = vectors_by_type[int(component>=3)]
                    axis = np.eye(3)[component%3]
                    vectors_by_type = (([axis*(v@axis) for v in vectors],flavor),)
            for vectors,flavor in vectors_by_type:
                peak = max((np.linalg.norm(v) for v in vectors),default=0)
                if peak:
                    for entry,v in zip(actions,vectors):
                        direction = v*.058*extent/peak
                        if not np.any(direction):
                            continue
                        origin = entry.where
                        positions = getattr(view, "result_display_positions", {})
                        if key == "reactions" and positions:
                            origin = positions.get(int(entry.label.rsplit(" ", 1)[-1]), origin)
                        if flavor:
                            part = moment_arrow(origin,direction,np.linalg.norm(direction))
                        elif key=="loads":
                            part = arrow(entry.where-direction,entry.where,extent)
                        else:
                            part = arrow(origin,origin+direction,extent)
                        tone = ("reaction_moment" if flavor else "reaction") if key=="reactions" else (
                            "couple" if flavor else "distributed" if any(entry is a for a in distributed) else "point")
                        segments.extend(part)
                        colors.extend([(*rgb(tone),1.)]*len(part))
            if segments:
                self.lines[key].set_data(pos=np.asarray(segments),color=np.asarray(colors))
                self.lines[key].visible = True
        if self.checked("displacement") and not managed:
            vectors = translations(result)
            peak = max((np.linalg.norm(p) for p in vectors.values()),default=0)
            scale = getattr(view,"toolbar_scale",None)
            if scale is None:
                scale = min(1e6,.038*extent/peak) if peak else 1.
            vertices,faces = [],[]
            for mid,(points,indices) in view.solids.items():
                m = self.model.members[mid]
                if not self.visible_member(m) or any(n not in vectors for n in (m.node_i,m.node_j)):
                    continue
                deformed = deform_solid(points,view.positions[m.node_i],view.positions[m.node_j],
                                        scale*vectors[m.node_i],scale*vectors[m.node_j])
                if deformed is not None:
                    faces.extend(indices+len(vertices))
                    vertices.extend(deformed)
            if vertices:
                self.set_deck_deformation({nid: np.asarray(view.positions[nid]) + scale * vector
                                           for nid, vector in vectors.items() if nid in view.positions})
                self.meshes["displacement"].set_data(vertices=np.asarray(vertices),faces=np.asarray(faces),color=color("deformation"))
                self.meshes["displacement"].visible = True
                return scale
            self.set_deck_deformation()
        return None

    def describe(self,key):
        name,category,source = LAYERS[key]
        return (f"Component ID: visual:{key}\n{name}\nClassification: {category}\n{ONLY}\n"
                f"Geometry source: {source}\n"
                "Analytical stiffness: none\nAnalytical mass: none\nAssociated solver load: none"
                + (f"\n\n{TEACHING}" if "Illustrative" in category else ""))
