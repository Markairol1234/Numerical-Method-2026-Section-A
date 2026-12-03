"""Independent display geometry for amplified solver translations."""
import numpy as np
from vispy.scene.visuals import Line,Mesh

from rendering.bridge_presentation import steel_surface_grain
from rendering.bridge_displacement_geometry import deform_solid,translations
from rendering.member_picking import find_member,find_node

from rendering.result_palette import DEFAULTS

DEFAULT_COLOR = DEFAULTS["deformation"]


def displaced_nodes(snapshot,result,scale):
    return {nid:np.asarray(snapshot.nodes[nid].coords())+scale*u
            for nid,u in translations(result).items() if nid in snapshot.nodes}


def automatic_scale(snapshot,result):
    positions = [node.coords() for node in snapshot.nodes.values()]
    peak = max((np.linalg.norm(u) for u in translations(result).values()),default=0.)
    if not positions or peak<=1e-15:
        return 1.
    span = np.linalg.norm(np.ptp(positions,axis=0))
    return float(np.clip(.045*span/peak,.001,1e6))


class DeformedOverlay:
    def __init__(self,viewport):
        self.viewport = viewport
        self.line = Line(connect="segments",parent=viewport.view.scene)
        self.mesh = Mesh(parent=viewport.view.scene)
        self.finished_mesh = Mesh(parent=viewport.view.scene,shading="flat")
        self.finished_mesh.set_gl_state("opaque",depth_test=True,cull_face=False)
        self.finished_lit = False
        self.mesh.set_gl_state("translucent",depth_test=True,depth_mask=False,cull_face=True)
        self.line.set_gl_state("translucent",depth_test=True,depth_mask=False)
        self.line.order = self.mesh.order = 3
        self.members = []
        self.positions = {}
        self.solids = {}
        self.key = None
        self.appearance = None
        self.record = None
        self.hidden_base = {}
        self.hide()

    def base_visuals(self):
        view = self.viewport
        if hasattr(view,"surface"):
            return (view.surface,view.fallback,view.reference_context,*view.shadows,
                    view.presentation.meshes["cladding"],view.highlight,view.selected_node)
        return (view._member_line,view._sel_member,view._sel_node)

    def show_base(self,visible):
        if visible:
            for visual,state in self.hidden_base.items():
                visual.visible = state
            self.hidden_base.clear()
        else:
            for visual in self.base_visuals():
                self.hidden_base.setdefault(visual,visual.visible)
                visual.visible = False

    def hide(self):
        self.line.visible = self.mesh.visible = self.finished_mesh.visible = False
        self.show_base(True)

    def draw(self,snapshot,result,scale,color,opacity,width,style,visible,*,original_finish=False):
        view = self.viewport
        presentation = getattr(view,"presentation",None)
        visible_members = [m for m in snapshot.members.values()
                           if not presentation or presentation.visible_member(m)]
        source = getattr(view,"solids",{})
        solid_style = bool(source) and (original_finish or style!="Centerlines")
        key = (id(result),scale,solid_style,id(source) if solid_style else None,
               tuple(m.id for m in visible_members))
        rgba = (*color.getRgbF()[:3],opacity)
        geometry_changed = self.key != key
        if geometry_changed:
            self.record = result
            self.key = key
            self.positions = displaced_nodes(snapshot,result,scale)
            self.members = [m for m in visible_members if m.node_i in self.positions and m.node_j in self.positions]
            self.solids = {}
            lines,vertices,faces = [],[],[]
            self.line_ids = []
            for m in self.members:
                a,b = (np.asarray(snapshot.nodes[n].coords()) for n in (m.node_i,m.node_j))
                da,db = self.positions[m.node_i]-a,self.positions[m.node_j]-b
                if solid_style and m.id in source:
                    points,indices = source[m.id]
                    points = deform_solid(points,a,b,da,db)
                    if points is not None:
                        self.solids[m.id] = points,indices
                        faces.extend(indices+len(vertices))
                        vertices.extend(points)
                        continue
                lines.extend((a+da,b+db))
                self.line_ids.append(m.id)
            self.lines = np.asarray(lines).reshape(-1,3)
            self.vertices = np.asarray(vertices).reshape(-1,3)
            self.faces = np.asarray(faces,dtype=int).reshape(-1,3)
        finish_colors = ({m.id:view.member_finish(m.id) for m in self.members}
                         if original_finish else {})
        appearance = (rgba,width,original_finish,tuple(finish_colors.values()))
        if geometry_changed or self.appearance != appearance:
            if len(self.lines):
                ink = np.asarray([finish_colors[mid] for mid in self.line_ids for _ in range(2)]) if original_finish else rgba
                self.line.set_data(pos=self.lines,color=ink,width=width)
            if len(self.faces):
                if original_finish:
                    face_colors = np.repeat([finish_colors[mid] for mid in self.solids],
                                            [len(faces) for _,faces in self.solids.values()],axis=0)
                    self.finished_mesh.set_data(vertices=self.vertices,faces=self.faces,face_colors=face_colors)
                else:
                    self.mesh.set_data(vertices=self.vertices,faces=self.faces,color=rgba)
            self.appearance = appearance
        self.line.visible = bool(visible and len(self.lines))
        self.mesh.visible = bool(visible and len(self.faces) and not original_finish)
        self.finished_mesh.visible = bool(visible and len(self.faces) and original_finish)
        if self.finished_mesh.visible:
            source_light = view.surface.shading_filter
            light = self.finished_mesh.shading_filter
            if not self.finished_lit:
                steel_surface_grain(self.finished_mesh)
                self.finished_lit = True
            for field in ("light_dir","shininess","ambient_light","diffuse_light","specular_light"):
                value = getattr(source_light,field)
                if not np.array_equal(getattr(light,field),value):
                    setattr(light,field,value)

    def hit(self,point):
        if not (self.line.visible or self.mesh.visible or self.finished_mesh.visible):
            return None,None
        node = find_node(self.viewport.view,self.positions,point,threshold=6)
        if node is not None:
            return node,None
        return None,find_member(self.viewport.view,self.members,self.positions,point,
                                self.solids if self.mesh.visible or self.finished_mesh.visible else None)
