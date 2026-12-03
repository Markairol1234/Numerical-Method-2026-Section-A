"""Read-only solid bridge and connection inspection workspace."""
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

import numpy as np
from PyQt6.QtCore import QProcess, QTimer, Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QMenu, QMessageBox, QSpinBox, QTextBrowser,
                             QToolButton, QVBoxLayout, QWidget)
from vispy import scene
from rendering.bridge_scene_canvas import BridgeSceneCanvas

from core.dashboard_load_analysis import member_force_profile
from editors.result_display import fixed_result_number
from editors.result_mapping import MEMBER
from rendering.bridge_connection_geometry import bearing_kind, connection_kind
from rendering.bridge_model_export import export_bridge
from rendering.blender_viewport import BlenderViewport
from rendering.structural_blender_generator import STEEL_FINISHES
from rendering.bridge_presentation import deck_details, deck_mesh, deck_panels, deck_shadow_segments, reference_outlines, steel_surface_grain
from rendering.result_palette import action,color
from rendering.force_diagrams import force_ribbon
from rendering.presentation_layers import PresentationLayers, LAYERS, TEACHING
from rendering.solid_bridge_geometry import catalog, member_mesh, section_rectangles, solver_axes


STEEL = {"ARCH_CHORD": (.33,.355,.37), "HANGER": (.31,.33,.34),
         "SPANDREL_POST": (.32,.34,.35), "DECK_CHORD": (.37,.385,.39),
         "FLOOR_BEAM": (.34,.36,.37)}
TITLE = "3D MODEL PRESENTATION"


class SolidBridgeView(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.model = window.model
        self.dirty = True
        self.camera_initialized = False
        self.positions = {}
        self.profiles = {}
        self.solids = {}
        self.mesh_cache = {}
        self.hidden_groups = set()
        self.force_result = None
        self.toolbar_force_record = None
        self.force_profiles = {}
        self.force_offset = 0.
        self.blender_job = None
        self.blender_directory = None
        self.blender_executable = which("blender")
        self.deck_geometry = None
        source, _ = window._bridge()
        self.reference_nodes = {n.node_id:(n.x,n.y,n.z) for n in source.nodes.values()}
        self.reference_members = {m.member_id:(m.start_node,m.end_node) for m in source.members.values()}
        self.reference_points = reference_outlines(Path(source.source_dir) / "visual_context.csv")
        self.reference_matches = False
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        fit = QToolButton()
        fit.setText("Fit")
        fit.clicked.connect(lambda:self.camera())
        bar.addWidget(fit)
        projection = QComboBox()
        self.projection = projection
        projection.addItems(("Orthographic", "Perspective"))
        projection.currentIndexChanged.connect(lambda index: self.set_projection(index))
        bar.addWidget(projection)
        groups = QToolButton()
        self.groups_button = groups
        groups.setText("Groups")
        groups.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.group_menu = QMenu(groups)
        groups.setMenu(self.group_menu)
        bar.addWidget(groups)
        inspector = QCheckBox("Inspector")
        inspector.setChecked(False)
        bar.addWidget(inspector)
        output = QToolButton()
        output.setText("Export")
        output.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(output)
        output.setMenu(menu)
        menu.addAction("Export GLB", self.export_glb)
        menu.addAction("Export structural JSON for Blender", self.export_blender_json)
        menu.addAction("Update Blender scene", lambda: self.run_blender(".blend", update=True))
        menu.addAction("Build Blender scene", lambda: self.run_blender(".blend"))
        menu.addAction("Render in Blender", lambda: self.run_blender(".png"))
        bar.addWidget(output)
        self.blender_assets = BlenderViewport(self)
        self.blender_executable = self.blender_assets.executable or self.blender_executable
        realistic = QToolButton()
        realistic.setText("Realistic Model")
        realistic.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(realistic)
        realistic.setMenu(menu)
        menu.addAction("Generate Realistic Model", self.blender_assets.enable)
        menu.addAction("Update 3D Model", self.blender_assets.enable)
        menu.addAction("Refresh Materials", self.blender_assets.refresh_materials)
        finishes = menu.addMenu("Steel Finish")
        finishes.addAction("Project Finish", lambda: self.blender_assets.set_finish(""))
        for finish in STEEL_FINISHES:
            finishes.addAction(finish.title(), lambda _=False, value=finish: self.blender_assets.set_finish(value))
        menu.addAction("Restore Original Model Appearance", self.blender_assets.disable)
        bar.addWidget(realistic)
        bar.addStretch()
        body = QHBoxLayout()
        self.viewport_layout = body
        layout.addLayout(body, 1)
        self.canvas = BridgeSceneCanvas(bgcolor="#c5cfd7", keys="interactive", config={"samples": 4})
        self.view = self.canvas.central_widget.add_view()
        from rendering.blueprint_grid import BlueprintFloor
        self.grid_floor = BlueprintFloor(parent=self.view.scene)
        self.grid_floor.order = -1
        self.grid_floor.visible = False
        self.grid_visible = window.structural_viewport.grid_visible
        from rendering.inspection_camera import InspectionCamera
        self.view.camera = InspectionCamera(fov=0, azimuth=-30, elevation=27, up="+z")
        self.view.camera.bind(self)
        self.canvas.events.key_press.connect(self.navigation_key)
        self.reference_context = scene.visuals.Line(pos=self.reference_points, connect="segments", width=1.1,
                                                     color=(.40,.45,.48,.76), parent=self.view.scene)
        self.reference_context.visible = False
        body.addWidget(self.canvas.native, 1)
        self.surface = scene.visuals.Mesh(shading="flat", parent=self.view.scene)
        self.surface.set_gl_state("opaque", depth_test=True, depth_mask=True, cull_face=False)
        self.steel_lit = False
        self.deck = scene.visuals.Mesh(shading="flat", parent=self.view.scene)
        self.deck.visible = False
        self.deck_lit = False
        self.shadows = [scene.visuals.Line(connect="segments", width=width, color=(.06,.09,.11,alpha),
                                          parent=self.view.scene) for width, alpha in ((4,.075),(2,.12))]
        for shadow in self.shadows:
            shadow.set_gl_state("translucent", depth_test=True, depth_func="lequal")
            shadow.visible = False
        self.force_fill = scene.visuals.Mesh(parent=self.view.scene)
        self.force_fill.set_gl_state("translucent", depth_test=True, depth_func="lequal", cull_face=False)
        self.force_fill.order = 5
        self.force_fill.visible = False
        self.force_lines = scene.visuals.Line(connect="segments", width=1.55, parent=self.view.scene)
        self.force_lines.set_gl_state("translucent", depth_test=True, depth_func="lequal")
        self.force_lines.order = 6
        self.force_lines.visible = False
        self.force_labels = scene.visuals.Text(face="Segoe UI", font_size=7, color="#7a1436",
                                               anchor_y="bottom", parent=self.view.scene)
        self.force_labels.order = 7
        self.force_labels.visible = False
        self.highlight = scene.visuals.Mesh(shading="flat", color="#f0ae32", parent=self.view.scene)
        self.highlight.set_gl_state("opaque", depth_test=True, depth_func="lequal")
        self.nodes = scene.visuals.Markers(parent=self.view.scene)
        self.nodes.visible = False
        self.node_spheres = scene.visuals.Mesh(shading="smooth",parent=self.view.scene,color="#465e6e")
        self.node_spheres.visible = False
        self.node_sphere_source = None
        self.selected_node = scene.visuals.Markers(parent=self.view.scene)
        self.joint_symbol = scene.visuals.Mesh(color=(.94,.64,.18,.55), parent=self.view.scene)
        self.joint_symbol.set_gl_state("translucent", depth_test=True, cull_face=False)
        self.canvas.events.mouse_release.connect(self.pick)
        inspection = QDialog(self, Qt.WindowType.Tool)
        inspection.setWindowTitle("Model Inspector")
        side = QVBoxLayout(inspection)
        side.setContentsMargins(0, 0, 0, 0)
        inspector.toggled.connect(inspection.setVisible)
        inspection.finished.connect(lambda: inspector.setChecked(False))
        inspection.setVisible(inspector.isChecked())
        self.mode = QComboBox()
        self.mode.addItems(("Member", "Node / connection", "Presentation component"))
        side.addWidget(self.mode)
        self.entity = QComboBox()
        side.addWidget(self.entity)
        self.fit_member_button = QToolButton()
        self.fit_member_button.setText("Fit selected member")
        self.fit_member_button.clicked.connect(self.fit_selected_member)
        side.addWidget(self.fit_member_button)
        self.show_joint_symbol = QCheckBox("Illustrative joint plate")
        self.show_joint_symbol.toggled.connect(self.inspect)
        side.addWidget(self.show_joint_symbol)
        self.connection_scope = QComboBox()
        self.connection_scope.addItems(("All pin joints","Selected / isolated joint"))
        side.addWidget(self.connection_scope)
        self.connection_size = QSpinBox()
        self.connection_size.setRange(25,400)
        self.connection_size.setValue(100)
        self.connection_size.setSuffix("%")
        self.connection_size.setPrefix("Joint size ")
        side.addWidget(self.connection_size)
        self.connection_finish = QComboBox()
        self.connection_finish.addItems(("Steel joint finish","Bronze joint finish"))
        side.addWidget(self.connection_finish)
        self.force = QComboBox()
        self.force.addItem("Steel appearance", None)
        for label, component, units in MEMBER[:6]:
            self.force.addItem(label, (component, units))
        self.force.currentIndexChanged.connect(self.draw_forces)
        side.addWidget(self.force)
        self.force_options = QWidget()
        options = QHBoxLayout(self.force_options)
        options.setContentsMargins(0, 0, 0, 0)
        self.force_scale = QSpinBox()
        self.force_scale.setRange(10, 400)
        self.force_scale.setValue(100)
        self.force_scale.setKeyboardTracking(False)
        self.force_scale.setPrefix("Scale ")
        self.force_scale.setSuffix("%")
        self.force_scale.valueChanged.connect(self.draw_forces)
        options.addWidget(self.force_scale)
        self.force_scope = QComboBox()
        self.force_scope.addItems(("Visible members", "Selected member"))
        self.force_scope.currentIndexChanged.connect(self.draw_forces)
        options.addWidget(self.force_scope, 1)
        side.addWidget(self.force_options)
        self.force_options.hide()
        self.show_force_labels = QCheckBox("Label selected member extrema")
        self.show_force_labels.setChecked(True)
        self.show_force_labels.toggled.connect(self.update_force_labels)
        side.addWidget(self.show_force_labels)
        self.show_force_labels.hide()
        self.force_legend = QLabel()
        self.force_legend.setWordWrap(True)
        side.addWidget(self.force_legend)
        self.info = QTextBrowser()
        self.info.setMinimumWidth(305)
        self.info.setMaximumWidth(365)
        side.addWidget(self.info, 1)
        hint = QLabel("Middle-drag to orbit, right-drag to pan, scroll toward the cursor.\nNode markers indicate analytical joints.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.mode.currentIndexChanged.connect(self.populate)
        self.mode.currentIndexChanged.connect(self.draw_forces)
        self.entity.currentIndexChanged.connect(self.entity_changed)
        self.model.add_listener(self.model_changed)
        window.load_assignment.selection.currentIndexChanged.connect(self.refresh_results)
        window.structural_viewport.member_selected.connect(self.select_member)
        window.structural_viewport.node_selected.connect(self.select_node)
        window.structural_viewport.selection_cleared.connect(self.clear_selection)
        self.presentation = PresentationLayers(self,bar,layout)
        self.presentation.mode_changed.connect(self.blender_assets.save_view_preferences)
        self.presentation.finish.currentIndexChanged.connect(self.blender_assets.save_view_preferences)
        for key in ("nodes","connections","supports","grid","member IDs","node IDs"):
            self.presentation.controls[key].toggled.connect(self.blender_assets.save_view_preferences)
        self.connection_size.valueChanged.connect(self.presentation.draw_connections)
        self.connection_scope.currentIndexChanged.connect(self.inspect)
        self.connection_finish.currentIndexChanged.connect(self.presentation.draw_connections)
        self.fallback = scene.visuals.Line(connect="segments",color="#aa6743",width=1.35,parent=self.view.scene)
        self.fallback.visible = False

    def model_changed(self, operation, **_kwargs):
        self.dirty = True
        if operation == "load_model":
            self.blender_assets.expected.clear()
        self.blender_assets.queue()
        if self.isVisible():
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.refresh_results()
        self.blender_assets.queue()
        if not self.camera_initialized and self.positions:
            self.camera_initialized = True
            QTimer.singleShot(0,self.fit_initial_view)

    def fit_initial_view(self):
        if not self.view.camera.user_navigated:
            self.camera()
            self.view.camera.starting_pose = self.view.camera.get_state()

    def set_grid_visible(self, visible):
        self.grid_visible = bool(visible)
        self.grid_floor.visible = self.grid_visible and bool(self.positions)
        self.presentation.update_background()

    def refresh(self):
        if not self.dirty:
            return
        self.dirty = False
        self.positions = {key: n.coords() for key,n in self.model.nodes.items()}
        if self.positions:
            from rendering.blueprint_grid import nice_step
            points = np.asarray(list(self.positions.values()))
            span = float(np.ptp(points, axis=0).max()) or 1.0
            self.grid_floor.set_plane(points[:, 2].min() - .0005 * span,
                                      nice_step(span, target_divisions=65), 5)
        self.set_grid_visible(self.grid_visible)
        incidence = {key:(m.node_i,m.node_j) for key,m in self.model.members.items()}
        self.reference_matches = self.positions == self.reference_nodes and incidence == self.reference_members
        self.update_reference_visibility()
        self.profiles = {key: section_rectangles(section) for key, section in self.model.sections.items()}
        self.solids = {}
        updated_cache = {}
        self.connected = {key: [] for key in self.positions}
        for key, member in self.model.members.items():
            for nid in (member.node_i, member.node_j):
                if nid in self.connected:
                    self.connected[nid].append(key)
            profile, _ = self.profiles.get(member.section, ([], "Profile unavailable"))
            if (not profile or member.node_i not in self.positions or member.node_j not in self.positions
                    or self.positions[member.node_i] == self.positions[member.node_j]):
                continue
            signature = (self.positions[member.node_i], self.positions[member.node_j], member.beta, tuple(profile))
            cached = self.mesh_cache.get(key)
            mesh = cached[1] if cached and cached[0] == signature else member_mesh(self.model, member, profile)
            self.solids[key] = self.blender_assets.geometry("members", key) or mesh
            updated_cache[key] = signature, mesh
        self.mesh_cache = updated_cache
        self.group_menu.clear()
        for group in sorted({m.group for m in self.model.members.values()}):
            action = self.group_menu.addAction(group or "Ungrouped")
            action.setCheckable(True)
            action.setChecked(group not in self.hidden_groups)
            action.toggled.connect(lambda visible, key=group: self.toggle_group(key, visible))
        self.draw_steel()
        self.deck_anchors = {}
        panels = deck_panels(self.model, self.solids, anchors=self.deck_anchors)
        self.deck_bays = panels
        self.has_deck = bool(panels)
        self.deck_geometry = None
        if panels:
            vertices, faces, colors = deck_mesh(panels)
            self.deck_geometry = vertices, faces, colors
            self.deck.set_data(vertices=vertices, faces=faces, face_colors=colors)
            if not self.deck_lit:
                lighting = self.deck.shading_filter
                lighting.light_dir = (-.45,.32,-.83)
                lighting.ambient_light = (.92,.96,1.,.85)
                lighting.diffuse_light = (1.,.98,.93,.36)
                lighting.specular_light = (1.,1.,1.,.025)
                self.deck_lit = True
        self.draw_shadows()
        self.presentation.rebuild()
        self.populate()
        if getattr(self, "pending_member", None) is not None:
            key, self.pending_member = self.pending_member, None
            self.select_member(key)
        self.draw_forces()

    def reapply_blender_assets(self):
        self.refresh()
        updated = {mid:self.blender_assets.geometry("members",mid) or mesh
                   for mid,(_,mesh) in self.mesh_cache.items()}
        if updated.keys()!=self.solids.keys() or any(mesh is not self.solids[mid] for mid,mesh in updated.items()):
            self.solids = updated
        self.draw_steel()
        self.presentation.apply()
        self.draw_forces()
        tools = getattr(getattr(self.window,"workspace",None),"viewport_tools",None)
        if tools is not None:
            tools.queue()
        self.canvas.update()

    def member_finish(self, key):
        member = self.model.members[key]
        asset = self.blender_assets.asset("materials",member.material)
        base = STEEL.get(member.group.upper(), (.285,.31,.33))
        if asset:
            base = tuple(min(1., value**(1/2.2)*.79) for value in asset["color"])
        elif self.presentation.architectural:
            base = tuple(.73 * value + warm for value,warm in zip(base,(.135,.118,.098)))
        variation = 1 + ((key * 19) % 17 - 8) * .006
        return (*[value*variation for value in base],1.)

    def draw_steel(self):
        vertices, faces, colors, surface_settings = [], [], [], {}
        for key, (v,f) in self.solids.items():
            member = self.model.members[key]
            if not self.presentation.visible_member(member):
                continue
            faces.extend(f + len(vertices))
            vertices.extend(v)
            colors.extend([self.member_finish(key)]*len(f))
            asset = self.blender_assets.asset("materials",member.material)
            if asset:
                surface_settings[member.material] = (asset["roughness"], asset["metallic"])
        self.surface.visible = bool(vertices)
        if vertices:
            self.surface.set_data(vertices=np.asarray(vertices), faces=np.asarray(faces), face_colors=np.asarray(colors))
            if not self.steel_lit:
                lighting = self.surface.shading_filter
                lighting.light_dir = (-.45,.32,-.83)
                lighting.ambient_light = (.88,.94,1.,.59)
                lighting.diffuse_light = (1.,.98,.93,.78)
                steel_surface_grain(self.surface)
                self.steel_lit = True
            lighting = self.surface.shading_filter
            if surface_settings:
                roughness, metallic = np.mean(list(surface_settings.values()),axis=0)
                lighting.shininess = float(np.clip(8/max(.1,roughness)**2,8,110))
                lighting.specular_light = (.95,.98,1.,float(.13+.36*metallic))
            else:
                lighting.shininess = 34
                lighting.specular_light = (.95,.98,1.,.22)
        missing = [self.positions[n] for m in self.model.members.values()
                   if m.id not in self.solids and self.presentation.visible_member(m)
                   and m.node_i in self.positions and m.node_j in self.positions
                   for n in (m.node_i,m.node_j)]
        self.fallback.visible = bool(missing)
        if missing:
            self.fallback.set_data(pos=np.asarray(missing))
        tools = getattr(getattr(self.window,"workspace",None),"viewport_tools",None)
        if tools is not None and tools.deformation_mode:
            tools.queue()

    def toggle_group(self, group, visible):
        if visible:
            self.hidden_groups.discard(group)
        else:
            self.hidden_groups.add(group)
        self.presentation.refresh_members()

    def update_deck_visibility(self):
        self.deck.visible = self.presentation.arch_visible("deck")
        for shadow in self.shadows:
            shadow.visible = self.deck.visible and self.has_shadows and not self.presentation.deck_displaced

    def update_reference_visibility(self):
        self.reference_context.visible = self.reference_matches and self.presentation.arch_visible("reference")
        self.canvas.update()

    def draw_shadows(self):
        members = [self.model.members[mid] for mid in self.solids
                   if self.presentation.visible_member(self.model.members[mid])]
        points = deck_shadow_segments(self.deck_bays, members, self.positions)
        self.has_shadows = bool(len(points))
        if self.has_shadows:
            for shadow in self.shadows:
                shadow.set_data(pos=points)
        self.update_deck_visibility()

    def set_projection(self, index):
        self.view.camera.fov = 36 if index else 0

    def write_glb(self, path):
        self.refresh()
        export_bridge(path, self.model, self.solids, self.profiles, self.deck_geometry, STEEL)

    def export_glb(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export bridge meshes", "bridge.glb", "Binary glTF (*.glb)")
        if path:
            try:
                self.write_glb(Path(path).with_suffix(".glb"))
            except (OSError, ValueError) as error:
                self.window.statusBar().showMessage(str(error), 10000)
            else:
                self.window.statusBar().showMessage("Bridge mesh export complete.", 8000)

    def write_blender_json(self, path):
        from rendering.structural_blender_export import export_structural_model

        self.refresh()
        run, record = self.presentation.record()
        rails, paint, walk = deck_details(self.deck_bays)
        return export_structural_model(path, self.model, selection=self.window.load_assignment.selection.currentData(),
            run=run, record=record, surfaces={"Deck finish": self.deck_geometry, "Road markings": paint,
                                              "Walkways": walk}, rails={"Railings": rails})

    def export_blender_json(self):
        path, _ = QFileDialog.getSaveFileName(self,"Export structural JSON","bridge.structural.json","JSON (*.json)")
        if path:
            try:
                self.write_blender_json(Path(path).with_suffix(".json"))
            except (OSError, ValueError) as error:
                QMessageBox.warning(self,"Structural JSON",str(error))
            else:
                self.window.statusBar().showMessage("Structural JSON export complete.",8000)

    def run_blender(self, suffix, *, update=False):
        if self.blender_job is not None:
            self.window.statusBar().showMessage("A Blender job is already running.", 8000)
            return
        if not self.blender_executable:
            self.blender_executable, _ = QFileDialog.getOpenFileName(
                self, "Locate blender.exe", "", "Blender (blender.exe)")
        if not self.blender_executable:
            return
        source_scene = None
        if update:
            source_scene, _ = QFileDialog.getOpenFileName(self,"Select Blender scene to update","","Blender (*.blend)")
            if not source_scene:
                return
        path, _ = QFileDialog.getSaveFileName(self, "Save Blender output", f"bridge{suffix}", f"Blender output (*{suffix})")
        if not path:
            return
        target = Path(path).with_suffix(suffix)
        directory = TemporaryDirectory(prefix="bridge-blender-")
        source = Path(directory.name) / "bridge.structural.json"
        try:
            from rendering.structural_blender_generator import validate_model_data

            missing = validate_model_data(self.write_blender_json(source))
        except (OSError, ValueError) as error:
            directory.cleanup()
            self.window.statusBar().showMessage(str(error), 10000)
            return
        args = []
        if missing:
            sections = "\n".join(f"{key} ({len(ids)} members)" for key, ids in sorted(missing.items()))
            answer = QMessageBox.question(self,"Missing section dimensions",
                f"These sections have no detailed profile. Use labeled centerlines for these members?\n\n{sections}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                directory.cleanup()
                return
            args.extend(("--missing","centerline"))
        if source_scene:
            args.extend(("--update",source_scene))
        else:
            args.extend(("--presentation","architectural" if self.presentation.architectural else "structural"))
        if self.window.workspace.viewport_tools.deformation_mode:
            scale = self.window.workspace.viewport_tools.amp.value()
            args.extend(("--amplification",str(scale)))
        self.blender_directory = directory
        self.blender_job = job = QProcess(self)
        script = Path(__file__).with_name("structural_blender_generator.py")
        job.setProgram(self.blender_executable)
        job.setArguments(["--background", "--factory-startup", "--python-exit-code", "1", "--python",
                          str(script), "--", str(source), str(target), "--projection",
                          "perspective" if self.view.camera.fov else "orthographic", *args])
        job.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        job.finished.connect(lambda code, status: self.blender_finished(job,code,status,target))
        job.errorOccurred.connect(lambda _: self.finish_blender(job, job.errorString())
                                  if job.state() == QProcess.ProcessState.NotRunning else None)
        self.window.statusBar().showMessage("Building Blender output…")
        job.start()

    def blender_finished(self, job, code, status, target):
        if self.blender_job is not job:
            return
        if code == 0 and status == QProcess.ExitStatus.NormalExit and target.exists():
            self.finish_blender(job,f"Blender saved {target.name}")
        else:
            log = bytes(job.readAllStandardOutput()).decode(errors="replace")
            self.finish_blender(job,"Blender output failed.")
            QMessageBox.warning(self,"Blender output failed",log[-2400:] or "Blender returned no diagnostic output.")

    def finish_blender(self, job, message):
        if self.blender_job is job:
            self.blender_job = None
            self.blender_directory.cleanup()
            self.blender_directory = None
            self.window.statusBar().showMessage(message, 14000)
            job.deleteLater()

    def close_renderer(self):
        self.blender_assets.shutdown()
        job = self.blender_job
        if job is not None:
            job.kill()
            job.waitForFinished(1500)
            self.finish_blender(job, "Blender job stopped.")
        self.canvas.close()

    def navigation_key(self,event):
        if event.key and event.key.name.upper() in ("HOME","R"):
            self.view.camera.roll = 0
            self.camera((-30,27))

    def camera(self, angles=None):
        if angles is not None:
            self.view.camera.azimuth, self.view.camera.elevation = angles
        if self.positions:
            points = np.asarray(list(self.positions.values()))
            if self.reference_context.visible:
                points = np.vstack((points, self.reference_points))
            self.fit_points(points)

    def fit_selected_member(self):
        mesh = self.solids.get(self.entity.currentData()) if not self.mode.currentIndex() else None
        if mesh is not None:
            self.fit_points(mesh[0])

    def fit_points(self, points):
        self.view.camera.user_navigated = True
        self.view.camera.clear_pivot()
        bounds = [(float(a),float(b)) for a,b in zip(points.min(axis=0),points.max(axis=0))]
        self.view.camera.set_range(x=bounds[0], y=bounds[1], z=bounds[2], margin=.09)
        size = np.asarray(self.view.size)
        if np.min(size) <= 1:
            return
        for _ in range(2):
            projected = np.asarray(self.view.scene.transform.map(points))
            xy = projected[:,:2] / projected[:,3,None]
            edge = np.max(np.abs(xy - size/2) / (size/2))
            if np.isfinite(edge) and edge > 0:
                self.view.camera.scale_factor *= edge / .86

    def populate(self):
        key = self.entity.currentData()
        mode = self.mode.currentIndex()
        if mode == 2:
            entries = [(LAYERS[k][0],k) for k in self.presentation.available if self.presentation.architectural]
        else:
            ids = self.positions if mode else [mid for mid,m in self.model.members.items()
                                                if self.presentation.visible_member(m)]
            entries = [(str(ident),ident) for ident in ids]
        self.entity.blockSignals(True)
        self.entity.clear()
        for label,ident in sorted(entries,key=lambda item:item[1]):
            self.entity.addItem(label,ident)
        self.entity.setCurrentIndex(max(0, self.entity.findData(key)))
        self.entity.blockSignals(False)
        self.inspect()

    def select_member(self, key):
        if not self.positions:
            self.pending_member = key
            return
        self.mode.setCurrentIndex(0)
        index = self.entity.findData(key)
        if index >= 0:
            self.entity.setCurrentIndex(index)

    def select_node(self,key):
        if key not in self.positions:
            return
        self.mode.setCurrentIndex(1)
        index = self.entity.findData(key)
        if index>=0:
            self.entity.setCurrentIndex(index)

    def entity_changed(self):
        self.inspect()
        viewport = self.window.structural_viewport
        key = self.entity.currentData()
        if self.isVisible() and not self.mode.currentIndex() and key is not None and viewport._selected_member != key:
            viewport.select_member(key)
        if self.isVisible() and self.mode.currentIndex()==1 and key is not None and viewport._selected_node!=key:
            viewport.select_node(key)
        if self.force.currentData() is not None and self.force_scope.currentIndex():
            self.draw_forces()
        else:
            self.update_force_labels()

    def refresh_results(self):
        self.inspect()
        if self.isVisible():
            self.presentation.apply()
            self.draw_forces()

    def draw_forces(self):
        self.force_lines.visible = False
        self.force_fill.visible = False
        self.force_labels.visible = False
        self.force_offset = 0.
        self.force_legend.clear()
        selected = (None if self.presentation.architectural and not getattr(self,"toolbar_managed",False)
                    else self.force.currentData())
        self.force_options.setVisible(selected is not None)
        self.show_force_labels.setVisible(selected is not None)
        if selected is None:
            self.inspect()
            return
        panel = self.window.load_assignment
        if self.toolbar_force_record is not None:
            provenance, record = self.toolbar_force_record
        else:
            run, record = self.presentation.record()
            provenance = f"run {run.id}" if run else ""
        if not record:
            self.force_legend.setText("Calculate the selected static load case or combination.")
            self.inspect()
            return
        result, snapshot, _ = record
        if self.force_result is not result:
            self.force_profiles = {m["id"]: member_force_profile(snapshot, result, m["id"], member=m,
                                                               subdivisions=12, include_zeros=True)
                                   for m in result.members if m["id"] in result.end_forces}
            self.force_result = result
        component, units = selected
        faces, colors, points, line_colors = [], [], [], []
        peak = max((np.abs(segment[:, component]).max() for profile in self.force_profiles.values()
                    for _, segment in profile), default=0.)
        if peak >= .5 and self.positions:
            extent = np.linalg.norm(np.ptp(list(self.positions.values()), axis=0))
            self.force_offset = (.036 * extent / peak) * self.force_scale.value()/100
            for m in result.members:
                key = m["id"]
                if key not in self.force_profiles or not self.presentation.visible_member(self.model.members[key]):
                    continue
                if self.force_scope.currentIndex() and (self.mode.currentIndex() or key != self.entity.currentData()):
                    continue
                positions = getattr(self, "result_display_positions", {})
                a, b = (np.asarray(positions.get(m[n], self.positions[m[n]])) for n in ("ni", "nj"))
                normal = m["R"][2 if component in (2,4) else 1]
                mesh, shades, outline, ink = force_ribbon(a, b, m["L"], normal, self.force_profiles[key],
                                                          component, self.force_offset, peak)
                faces.extend(mesh)
                colors.extend(shades)
                points.extend(outline)
                line_colors.extend(ink)
        if faces:
            indices = np.arange(3*len(faces), dtype=np.uint32).reshape(-1,3)
            self.force_fill.set_data(vertices=np.asarray(faces).reshape(-1,3), faces=indices,
                                     face_colors=np.asarray(colors))
            self.force_fill.visible = True
        if points:
            self.force_lines.set_data(pos=np.asarray(points), color=np.asarray(line_colors))
            self.force_lines.visible = True
        magnitude = fixed_result_number(peak/1000)
        self.force_legend.setText(f"{panel.selection.currentText()} · {provenance}\n"
                                  f"{self.force.currentText()} ? {color(action(component))} ? signed ordinates ?{magnitude} {units}")
        self.inspect()
        self.update_force_labels()
        self.canvas.update()

    def update_force_labels(self):
        self.force_labels.visible = False
        key = self.entity.currentData()
        if (getattr(self,"toolbar_managed",False) or self.presentation.architectural or not self.force_offset or not self.show_force_labels.isChecked() or self.mode.currentIndex()
                or key not in self.force_profiles or not self.force.currentData()):
            return
        component, units = self.force.currentData()
        member = next(m for m in self.force_result.members if m["id"] == key)
        stations = np.concatenate([x for x, _ in self.force_profiles[key]])
        values = np.concatenate([y[:,component] for _, y in self.force_profiles[key]])
        first, last = int(values.argmin()), int(values.argmax())
        indices = [first, last] if not np.isclose(values[first], values[last]) else [len(values)//2]
        a, b = (np.asarray(self.positions[member[n]]) for n in ("ni", "nj"))
        normal = member["R"][2 if component in (2,4) else 1]
        self.force_labels.pos = np.asarray([a + (b-a)*stations[i]/member["L"]
                                            + normal*values[i]*self.force_offset for i in indices])
        self.force_labels.color = color(action(component))
        self.force_labels.text = [f"{fixed_result_number(values[i]/1000, signed=True)} {units}" for i in indices]
        self.force_labels.visible = True
        self.canvas.update()

    def draw_node_indicators(self):
        shown = bool(self.positions) and self.presentation.checked("nodes") and self.connection_scope.currentIndex()==0
        shape = self.blender_assets.geometry("joint","unit sphere")
        self.nodes.visible = shown and shape is None
        self.node_spheres.visible = shown and shape is not None
        if not shown:
            return
        displayed = getattr(self, "result_display_positions", {}) or self.positions
        old = self.node_sphere_source
        if old is not None and old[0] is displayed and old[1] is shape and old[2] is self.positions:
            return
        coords = np.asarray([displayed.get(nid,xyz) for nid,xyz in self.positions.items()])
        if shape is None:
            self.nodes.set_data(coords,size=4,face_color="#465e6e",edge_width=0)
        else:
            verts, faces = shape
            radius = max(np.linalg.norm(np.ptp(list(self.positions.values()),axis=0))*.00062,.008)
            points = (coords[:,None,:]+verts[None,:,:]*radius).reshape(-1,3)
            indices = (faces[None,:,:]+(np.arange(len(coords))*len(verts))[:,None,None]).reshape(-1,3)
            self.node_spheres.set_data(vertices=points,faces=indices)
        self.node_sphere_source = (displayed,shape,self.positions)

    def inspect(self):
        key = self.entity.currentData()
        self.highlight.visible = False
        self.selected_node.visible = False
        mode = self.mode.currentIndex()
        displayed = getattr(self, "result_display_positions", {})
        self.draw_node_indicators()
        for control in (self.connection_scope,self.connection_size,self.connection_finish):
            control.setVisible(mode==1)
        self.presentation.draw_connections()
        self.joint_symbol.visible = False
        self.show_joint_symbol.setEnabled(mode == 1 and not self.presentation.architectural)
        self.fit_member_button.setEnabled(not self.mode.currentIndex() and key in self.solids)
        if key is None:
            self.info.clear()
            return
        if mode == 2:
            self.info.setPlainText(self.presentation.describe(key))
        elif mode == 1:
            self.selected_node.set_data(np.asarray([displayed.get(key, self.positions[key])]), size=12,
                                        face_color="#ed9a19", edge_color="#293644", edge_width=1)
            self.selected_node.visible = True
            if self.show_joint_symbol.isChecked() and not self.presentation.architectural:
                self.illustrate_joint(key)
            self.inspect_node(key)
        else:
            member = self.model.members[key]
            selection_solids = self.deformed_overlay.solids if displayed else self.solids
            if key in selection_solids:
                v,f = selection_solids[key]
                self.highlight.set_data(vertices=v, faces=f, color="#f0ae32")
                self.highlight.visible = True
            shape, profile = self.profiles.get(member.section, ([], "Profile unavailable"))
            endpoints = member.node_i in self.positions and member.node_j in self.positions
            length = (np.linalg.norm(np.asarray(self.positions[member.node_j]) - self.positions[member.node_i])
                      if endpoints else None)
            dimensions = ""
            if shape and profile.startswith("AISC"):
                if len(shape[0])==2:
                    dimensions = f"\nOuter / inner diameter: {shape[0][0]*2:.3f} / {shape[0][1]*2:.3f} m"
                else:
                    width = max(y+w/2 for y,z,w,h in shape)-min(y-w/2 for y,z,w,h in shape)
                    depth = max(z+h/2 for y,z,w,h in shape)-min(z-h/2 for y,z,w,h in shape)
                    dimensions = f"\nSection envelope (local Y × Z): {width:.3f} × {depth:.3f} m"
                    entry = catalog().get(member.section.upper().replace(" ",""),{})
                    for label,field in (("Web","tw"),("Flange","tf"),("Wall","tdes")):
                        value = entry.get(field)
                        if isinstance(value,(int,float)) and value > 0:
                            dimensions += f" | {label} {value*.0254:.3f} m"
            axes = ""
            if length:
                _,rot = solver_axes()(self.positions[member.node_i],self.positions[member.node_j],member.beta)
                axes = "\n"+" | ".join(f"{a} ({', '.join(f'{v:.3f}' for v in row)})" for a,row in zip("xyz",rot))
            _,current = self.presentation.record()
            contribution = "\nSelf-weight and loading depend on explicit case assignments."
            if current:
                snap = current[1]
                contributions = [(c,-row["line_load_N_per_m"]*mult*factor/1000) for c,row,mult,factor in
                                 getattr(snap,"report_self_weight",()) if row["member_id"]==key]
                q = sum(row[0]==key for row in snap.uniform_loads)
                p = sum(row[0]==key for row in snap.point_loads)
                state = current[0].member_states.get(key)
                contribution = f"\nSelected run inputs: {q} member line loads · {p} point loads"
                if state in ("active","slack"):
                    contribution += f"\nTension-only state: {state}"
                for case,weight in contributions:
                    contribution += f"\n{case} self-weight: {weight:.3f} kN/m global Z"

            section = self.model.sections.get(member.section)
            material = self.model.materials.get(member.material)
            properties = (f"\nA {section.A:.3f} m²"
                          f"\nIy {section.Iy*1e6:.3f} | Iz {section.Iz*1e6:.3f} | J {section.J*1e6:.3f} (×10⁻⁶ m⁴)" if section else "")
            if material:
                properties += (f"\nE {material.E / 1e9:.3f} GPa | G {material.G / 1e9:.3f} GPa"
                               f"\nDensity {material.density:.3f} kg/m³")
            record = self.window.load_assignment.result_sets.get(self.window.load_assignment.selection.currentData())
            if self.force.currentData() and record and record[0] is self.force_result and key in self.force_profiles:
                component, units = self.force.currentData()
                values = np.concatenate([data[:, component] for _, data in self.force_profiles[key]]) / 1000
                properties += (f"\n\n{self.force.currentText()}\n"
                               f"{self.window.load_assignment.selection.currentText()}\n"
                               f"{fixed_result_number(values.min(), signed=True)} to "
                               f"{fixed_result_number(values.max(), signed=True)} {units}")
            length_text = f"{length:.3f} m" if length is not None else "Unavailable"
            self.info.setPlainText(f"Member {key}\n{member.group}\nSection {member.section}\n{profile}\n"
                                   f"Classification: analytical structural member\nBehavior: {member.behavior}\nMaterial {member.material}\nI node {member.node_i} | J node {member.node_j}\n"
                                   f"Length {length_text}\nLocal rotation {member.beta:.3f} degrees"
                                   f"{axes}{dimensions}{properties}{contribution}")
        self.canvas.update()

    def illustrate_joint(self, key):
        """Show a schematic plate in the plane of two incident centerlines."""
        displayed = getattr(self,"result_display_positions",{})
        origin = np.asarray(displayed.get(key,self.positions[key]))
        directions = []
        for mid in self.connected[key]:
            member = self.model.members[mid]
            other = member.node_j if key == member.node_i else member.node_i
            delta = np.asarray(displayed.get(other,self.positions[other])) - origin
            length = np.linalg.norm(delta)
            if length:
                directions.append(delta * min(.16, 1. / length))
        for i, first in enumerate(directions):
            for second in directions[i+1:]:
                if np.linalg.norm(np.cross(first, second)) > .2*np.linalg.norm(first)*np.linalg.norm(second):
                    self.joint_symbol.set_data(vertices=origin + np.asarray((np.zeros(3), first, second)),
                                               faces=np.asarray(((0,1,2),)))
                    self.joint_symbol.visible = True
                    return

    def inspect_node(self, key):
        flags = "UX UY UZ RX RY RZ".split()
        loads = self.window.load_assignment
        run,record = self.presentation.record()
        result = record[0] if record else None
        forces = result.end_forces if result else {}
        restraint = ", ".join(dof for dof, held in zip(flags, self.model.supports.get(key, ())) if held)
        ends = [m.effective_releases("i" if key == m.node_i else "j")
                for m in (self.model.members[mid] for mid in self.connected[key])]
        behavior = ("Shared analytical node with end releases" if any(any(end) for end in ends)
                    else "Shared analytical node with no explicit end releases")
        flags_at_node = self.model.supports.get(key,(0,)*6)
        support = bearing_kind(flags_at_node) if restraint else "None"
        freedoms = ", ".join(name for name,held in zip(flags,flags_at_node) if not held)
        kinds = ", ".join(sorted({connection_kind(self.model,mid,key) for mid in self.connected[key]}))
        lines = [f"Node {key} · global X/Y/Z (m): " + " / ".join(f"{v:.3f}" for v in self.positions[key]),
                 f"Connection ends: {kinds or 'None'}",
                 f"Support: {support}", f"Restrained global DOFs: {restraint or 'None'}",
                 f"Free global DOFs: {freedoms or 'None'}", "Bearing travel allowance: unavailable",
                 "Joint spheres and bearing blocks are illustrative representations of analytical behavior.",
                 behavior, "Physical connection classification: pending fabrication details.",
                 TEACHING,
                 "UNVERIFIED \u2014 REQUIRES ENGINEERING REVIEW",
                 "Incomplete design. Connection dimensions, bolt/weld and plate specifications, material strengths and an adopted bridge design basis are required.",
                 "NSCP 2015 applicability and bridge-specific provisions pending confirmation.",
                 "Bolt / bearing / block shear, weld, gusset yielding / rupture / buckling and bearing checks: pending.",
                 "Design capacities and demand/capacity ratios: unavailable.",
                 "", f"Selected load set: {loads.selection.currentText()}",
                 "Solved local end actions on the member [N, Vy, Vz, T, My, Mz] in kN and kN·m." if forces
                 else "Select and solve a static case or combination to view local end actions."]
        if result is not None and key in result.index:
            start = 6*result.index[key]
            u = result.U[start:start+6]
            reactions = result.reactions[start:start+6]
            lines.extend((f"Analysis run: {run.id}", "Global UX UY UZ (m): " + " / ".join(f"{v:.3e}" for v in u[:3]),
                          "Global RX RY RZ (rad): " + " / ".join(f"{v:.3e}" for v in u[3:])))
            if restraint:
                lines.append("FX FY FZ (kN) | MX MY MZ (kN·m): " +
                             " / ".join(f"{v/1000:.3f}" if fixed else "?"
                                        for v,fixed in zip(reactions,result.fixed[start:start+6])))
        for member_id in self.connected[key]:
            m = self.model.members[member_id]
            at_i = key == m.node_i
            release = ", ".join(dof for dof, free in
                                zip(flags, m.effective_releases("i" if at_i else "j")) if free)
            lines.extend(("", f"{member_id} {'I' if at_i else 'J'} | {m.group} | {m.section} | {m.material}",
                          f"Local released DOFs: {release or 'None modeled'}"))
            if member_id in forces:
                values = forces[member_id][:6] if at_i else forces[member_id][6:]
                lines.append(", ".join(fixed_result_number(v/1000, signed=True) for v in values))
        self.info.setPlainText("\n".join(lines))

    def clear_selection(self):
        with_signal = self.entity.blockSignals(True)
        self.entity.setCurrentIndex(-1)
        self.entity.blockSignals(with_signal)
        self.inspect()

    def pick(self, event):
        press = event.press_event
        if event.button!=1 or not press or np.linalg.norm(np.asarray(event.pos)-press.pos)>4:
            return
        from rendering.member_picking import find_member, find_node

        point = np.asarray(event.pos[:2])
        overlay = getattr(self,"deformed_overlay",None)
        if overlay:
            node,member = overlay.hit(point)
            viewport = self.window.structural_viewport
            if node is not None:
                viewport.select_node(node)
                return
            if member is not None:
                viewport.select_member(member)
                return
            if overlay.hidden_base:
                viewport.clear_selection()
                return
        targets = set(self.presentation.connection_ids)
        if self.presentation.supports.visible:
            targets.update(n for n,flags in self.model.supports.items() if n in self.positions and any(flags))
        if self.nodes.visible or self.node_spheres.visible or self.mode.currentIndex()==1:
            targets.update(self.positions)
        nid = find_node(self.view,{n:self.positions[n] for n in sorted(targets)},point)
        viewport = self.window.structural_viewport
        if nid is not None:
            self.mode.setCurrentIndex(1)
            self.entity.setCurrentIndex(self.entity.findData(nid))
            if viewport._selected_node!=nid:
                viewport.select_node(nid)
            return
        members = (m for m in self.model.members.values() if self.presentation.visible_member(m))
        mid = find_member(self.view,members,self.positions,point,self.solids)
        if mid is not None:
            self.select_member(mid)
            if viewport._selected_member!=mid:
                viewport.select_member(mid)
        else:
            viewport.clear_selection()
