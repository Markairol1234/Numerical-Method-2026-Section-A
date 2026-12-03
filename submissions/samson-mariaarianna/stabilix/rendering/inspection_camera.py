"""Cursor-anchored navigation for the existing VisPy turntable views."""
import numpy as np
from vispy.scene.cameras import TurntableCamera
from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtWidgets import QSizePolicy

from rendering.orientation_cube import orientations


def screen_world(transform, point, depth_point):
    """Intersect a cursor ray with the screen-parallel plane through depth_point."""
    depth = np.asarray(transform.map(depth_point),dtype=float)
    world = np.asarray(transform.imap((point[0],point[1],depth[2]/depth[3],1.)),dtype=float)
    return world[:3]/world[3]


def ray_hit(origin, direction, triangles):
    """Return the nearest forward intersection with a two-sided triangle mesh."""
    a,b,c = triangles.transpose(1,0,2)
    u,v = b-a,c-a
    p = np.cross(direction,v)
    det = np.einsum("ij,ij->i",u,p)
    valid = np.abs(det)>1e-10
    inv = np.divide(1.,det,out=np.zeros_like(det),where=valid)
    delta = origin-a
    beta = np.einsum("ij,ij->i",delta,p)*inv
    q = np.cross(delta,u)
    gamma = q @ direction * inv
    distance = np.einsum("ij,ij->i",v,q)*inv
    hits = valid & (beta>=-1e-8) & (gamma>=-1e-8) & (beta+gamma<=1+1e-8) & (distance>=0.)
    if hits.any():
        return origin + direction * distance[hits].min()
    return None


class CanvasNavigation(QObject):
    """Route navigation before VisPy's scene hit test or a Qt parent handles it."""
    def __init__(self,native,camera):
        super().__init__(native)
        self.camera = camera
        self.button = None
        self.last = None
        native.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        native.installEventFilter(self)

    def eventFilter(self,widget,event):
        kind = event.type()
        camera = self.camera
        if kind in (QEvent.Type.Hide,QEvent.Type.UngrabMouse,QEvent.Type.WindowDeactivate):
            self.button = self.last = None
        if not camera.interactive:
            return False
        if kind == QEvent.Type.Wheel:
            delta = event.angleDelta().y()
            steps = delta/120 if delta else event.pixelDelta().y()/40
            if steps:
                p = event.position()
                camera.zoom_at((p.x(),p.y()),steps)
                event.accept()
                return True
        elif kind == QEvent.Type.MouseButtonPress:
            button = event.button()
            if button in (Qt.MouseButton.LeftButton,Qt.MouseButton.MiddleButton,Qt.MouseButton.RightButton):
                self.button = button
                self.last = event.position()
                widget.setFocus(Qt.FocusReason.MouseFocusReason)
                return button != Qt.MouseButton.LeftButton
        elif kind == QEvent.Type.MouseMove and self.button is not None:
            if not event.buttons() & self.button:
                self.button = self.last = None
                return False
            current = event.position()
            previous,self.last = self.last,current
            delta = current-previous
            if delta.x() or delta.y():
                pan = (self.button==Qt.MouseButton.RightButton
                       or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                       or (self.button==Qt.MouseButton.LeftButton and getattr(camera.viewport,"_pan_mode",False)))
                if pan:
                    camera.pan_by((previous.x(),previous.y()),(current.x(),current.y()))
                else:
                    camera.orbit_by((delta.x(),delta.y()))
            return self.button != Qt.MouseButton.LeftButton
        elif kind == QEvent.Type.MouseButtonRelease and event.button()==self.button:
            button = self.button
            self.button = self.last = None
            return button != Qt.MouseButton.LeftButton
        return False


class InspectionCamera(TurntableCamera):
    def __init__(self,*args,**kwargs):
        self.viewport = None
        self.user_navigated = False
        self.pivot = None
        self._triangles = None
        self._mesh_key = None
        self._wheel_point = None
        self._wheel_anchor = None
        self._bounds_key = None
        self._extent = 1.
        super().__init__(*args,**kwargs)

    def bind(self,viewport):
        self.viewport = viewport
        self.navigation = CanvasNavigation(viewport.canvas.native,self)
        viewport.model.add_listener(self.invalidate_geometry)

    def invalidate_geometry(self,*_,**__):
        self._triangles = self._mesh_key = self._bounds_key = None
        self._wheel_point = self._wheel_anchor = None

    def clear_pivot(self):
        self.pivot = None
        self._wheel_point = self._wheel_anchor = None

    def extent(self):
        model = self.viewport.model
        if self._bounds_key != model.revision:
            positions = [node.coords() for node in model.nodes.values()]
            self._extent = max(1.,float(np.linalg.norm(np.ptp(positions,axis=0)))) if positions else 1.
            self._bounds_key = model.revision
        return self._extent

    def mesh_triangles(self):
        vp = self.viewport
        solids = getattr(vp,"solids",{})
        if not solids:
            return None
        presentation = vp.presentation
        visible = tuple(mid for mid in solids if presentation.visible_member(vp.model.members[mid]))
        deck = vp.deck_geometry if vp.deck.visible else None
        details = tuple(visual.mesh_data for visual in (presentation.supports,presentation.connections)
                        if visual.visible and visual.mesh_data.get_faces() is not None)
        key = (id(solids),visible,id(deck),tuple(id(mesh) for mesh in details))
        if self._mesh_key != key:
            pieces = [solids[mid] for mid in visible]
            if deck is not None:
                pieces.append(deck[:2])
            pieces.extend((mesh.get_vertices(),mesh.get_faces()) for mesh in details)
            self._triangles = np.concatenate([vertices[faces] for vertices,faces in pieces]) if pieces else None
            self._mesh_key = key
        return self._triangles

    def anchor_at(self,point):
        center = np.asarray(self.center,dtype=float)
        transform = self.viewport.view.scene.transform
        _,eye = orientations(self)
        triangles = self.mesh_triangles()
        if triangles is not None:
            # Start behind the near-side geometry in orthographic mode. In
            # perspective, start on a plane between the camera and its target.
            near = self._actual_distance*.995 if self.fov else self.extent()*2
            a = screen_world(transform,point,center+eye*near)
            b = screen_world(transform,point,center)
            delta = b-a
            length = np.linalg.norm(delta)
            if np.isfinite(length) and length>1e-10:
                hit = ray_hit(a,delta/length,triangles)
                if hit is not None:
                    return hit
        from rendering.member_picking import find_member,find_node

        vp = self.viewport
        model = vp.model
        positions = {nid:node.coords() for nid,node in model.nodes.items()}
        node = find_node(vp.view,positions,point,threshold=7)
        if node is not None:
            return np.asarray(positions[node])
        presentation = getattr(vp,"presentation",None)
        members = (m for m in model.members.values() if not presentation or presentation.visible_member(m))
        mid = find_member(vp.view,members,positions,point)
        if mid is not None:
            member = model.members[mid]
            a,b = (np.asarray(positions[n]) for n in (member.node_i,member.node_j))
            projected = np.asarray(transform.map(np.array([a,b])))
            xy = projected[:,:2]/projected[:,3,None]
            line = xy[1]-xy[0]
            t = np.clip(np.dot(point-xy[0],line)/max(1e-12,line@line),0.,1.)
            # Screen-space interpolation needs perspective correction.
            weights = np.array((1-t,t))/projected[:,3]
            return (weights[0]*a+weights[1]*b)/weights.sum()
        return screen_world(transform,point,self.pivot if self.pivot is not None else center)

    def zoom_at(self,point,steps):
        if not self.viewport or not self.scale_factor or not steps:
            return
        self.user_navigated = True
        point = np.asarray(point,dtype=float)
        if self._wheel_point is not None and np.linalg.norm(point-self._wheel_point)<=1.5:
            anchor = self._wheel_anchor.copy()
        else:
            anchor = self.anchor_at(point)
        if not np.isfinite(anchor).all():
            return
        extent = self.extent()
        old_scale = self.scale_factor
        new_scale = float(np.clip(old_scale*1.16**(-np.clip(steps,-8,8)),
                                  max(.005,extent*1e-6),extent*100))
        # Scaling the eye/target transform about the picked world point
        # keeps the cursor's ray fixed in perspective and orthographic views.
        ratio = new_scale/old_scale
        center = np.asarray(self.center)
        if self.distance is not None:
            self.distance *= ratio
        self.scale_factor = new_scale
        self.center = tuple(anchor + (center-anchor)*ratio)
        self.pivot = anchor
        self._wheel_anchor = anchor.copy()
        self._wheel_point = point.copy()

    def pan_by(self,previous,current):
        self.user_navigated = True
        self._wheel_point = self._wheel_anchor = None
        transform = self.viewport.view.scene.transform
        center = np.asarray(self.center)
        offset = screen_world(transform,previous,center)-screen_world(transform,current,center)
        if np.isfinite(offset).all():
            self.center = tuple(center+offset)
            if self.pivot is not None:
                self.pivot = self.pivot+offset

    def orbit_by(self,delta):
        self.user_navigated = True
        self._wheel_point = self._wheel_anchor = None
        center = np.asarray(self.center)
        pivot = self.pivot if self.pivot is not None else center
        basis,eye = orientations(self)
        relative = np.vstack((basis,eye)) @ (center-pivot)
        self.azimuth -= float(delta[0])*.42
        self.elevation = float(np.clip(self.elevation+delta[1]*.42,-89.9,89.9))
        basis,eye = orientations(self)
        self.center = tuple(pivot+relative @ np.vstack((basis,eye)))

    def focus(self,center,scale):
        self.user_navigated = True
        self.clear_pivot()
        self.center = tuple(center)
        self.pivot = np.asarray(center,dtype=float)
        self.scale_factor = max(.025,float(scale))

    def viewbox_mouse_event(self,event):
        # Native mouse navigation has a single handler. Keep VisPy's separate
        # pinch event available on platforms whose backend emits it.
        if event.type != "gesture_zoom" or event.handled or not self.interactive or self.viewport is None:
            return
        point = getattr(event,"pos",None)
        if point is None:
            point = np.asarray(self.viewport.view.size)/2
        self.zoom_at(point,-np.log(np.clip(1-event.scale,.5,2.))/np.log(1.16))
        event.handled = True
