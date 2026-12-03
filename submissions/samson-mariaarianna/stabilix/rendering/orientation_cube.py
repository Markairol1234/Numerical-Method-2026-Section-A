"""Fixed orientation shortcuts drawn over the existing VisPy canvas."""
from math import cos, radians, sin
from types import SimpleNamespace

import numpy as np
import qtawesome as qta
from PyQt6.QtCore import QPointF, QSize
from PyQt6.QtGui import QColor, QPainter, QPolygonF
from PyQt6.QtWidgets import QToolButton, QWidget

VIEWS = {
    "ISO":((-35,27,0),"Isometric"),
    "XY":((0,90,0),"From global +Z"),
    "XZ":((180,0,0),"From global +Y"),
    "YZ":((90,0,0),"From global +X"),
    "-XY":((0,-90,0),"From global −Z"),
    "-XZ":((0,0,0),"From global −Y"),
    "-YZ":((-90,0,0),"From global −X"),
}
FACE = ((0,1,"YZ"),(0,-1,"-YZ"),(1,1,"XZ"),(1,-1,"-XZ"),(2,1,"XY"),(2,-1,"-XY"))
COLORS = ("#b64d55","#258271","#3e6ea1")


def orientations(camera):
    az,el,roll = map(radians,(camera.azimuth,camera.elevation,camera.roll))
    right = np.array((cos(az),sin(az),0))
    up = np.array((-sin(az)*sin(el),cos(az)*sin(el),cos(el)))
    eye = np.array((sin(az)*cos(el),-cos(az)*cos(el),sin(el)))
    return np.array((cos(roll)*right+sin(roll)*up,sin(roll)*right-cos(roll)*up)),eye


CUBE_PROJECTION, CUBE_EYE = orientations(SimpleNamespace(azimuth=135, elevation=35.264, roll=0))


class OrientationCube(QWidget):
    def __init__(self, viewport, callback, reset):
        super().__init__(viewport.canvas.native)
        self.callback = callback
        self.polygons = []
        self.setFixedSize(84,84)
        self.reset_button = QToolButton(self.parentWidget())
        self.reset_button.setIcon(qta.icon("fa6s.rotate-left"))
        self.reset_button.setIconSize(QSize(15, 15))
        self.reset_button.setAccessibleName("Reset Camera")
        self.reset_button.setToolTip("Reset Camera · Restore the starting view")
        self.reset_button.clicked.connect(reset)
        self.reset_button.setFixedSize(28, 28)
        self.reset_button.setStyleSheet("""
            QToolButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                            stop:0 #ffffff, stop:1 #dce6ef);
                border: 1px solid #a9bac9;
                border-bottom: 3px solid #8ea0b2;
                border-radius: 14px;
            }
            QToolButton:hover, QToolButton:focus { border-color: #497aa1; }
            QToolButton:pressed {
                background: #cbdbe9;
                border-bottom-width: 1px;
                padding-top: 2px;
            }
        """)
        self.reset_button.move(7 + (self.width() - self.reset_button.width()) // 2, 7)
        self.reset_button.show()
        self.reset_button.raise_()
        self.move(7,self.reset_button.geometry().bottom()+5)
        self.setToolTip("Click a face for its global orthographic view. Double-click the background for ISO.")
        self.show()
        self.raise_()

    def paintEvent(self,event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        proj,eye = CUBE_PROJECTION,CUBE_EYE
        self.polygons = []
        for axis,sign,key in sorted(FACE,key=lambda face:eye[face[0]]*face[1]):
            if eye[axis]*sign<=1e-5:
                continue
            corners = np.zeros((4,3))
            corners[:,axis]=sign
            corners[:,[i for i in range(3) if i!=axis]]=[(-1,-1),(1,-1),(1,1),(-1,1)]
            xy = 42+21*corners@proj.T
            polygon = QPolygonF([QPointF(*v) for v in xy])
            self.polygons.append((polygon,key))
            p.setPen(QColor("#edf1f5"))
            p.setBrush(QColor(COLORS[axis]).lighter(111 if sign<0 else 100))
            p.drawPolygon(polygon)
            center = xy.mean(axis=0)
            p.setPen(QColor("white"))
            p.drawText(QPointF(center[0]-8,center[1]+4),("+" if sign>0 else "−")+"XYZ"[axis])

    def mousePressEvent(self,event):
        from PyQt6.QtCore import Qt
        if event.button()==Qt.MouseButton.LeftButton:
            for polygon,key in reversed(self.polygons):
                if polygon.containsPoint(event.position(),Qt.FillRule.OddEvenFill):
                    self.callback(key)
                    break
        event.accept()

    def mouseDoubleClickEvent(self,event):
        from PyQt6.QtCore import Qt
        if not any(poly.containsPoint(event.position(),Qt.FillRule.OddEvenFill) for poly,_ in self.polygons):
            self.callback("ISO")
        event.accept()
