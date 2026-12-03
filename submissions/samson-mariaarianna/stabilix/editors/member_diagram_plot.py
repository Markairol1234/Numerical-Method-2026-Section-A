"""Qt plot for recovered member section forces."""
from math import ceil, isfinite

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget

import bridge_ui_theme as theme
from editors.result_display import RESULT_FONT_PT, fixed_result_number as result_number


from rendering.result_palette import color,action


class MemberDiagramPlot(QWidget):
    """Paint solver-derived station values under the loaded member."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(306)
        self.setFont(QFont("Segoe UI", RESULT_FONT_PT))
        self.setAccessibleName("Member section-force diagram")
        self.diagram = None

    def sizeHint(self):
        return QSize(415, 324)

    def clear(self):
        self.diagram = None
        self.setToolTip("")
        self.update()

    def set_diagram(self, member_id, length, segments, units, component_label, loads, *,
                    local_axes=None, load_axis=None):
        if not isfinite(length) or length <= 0:
            self.clear()
            return
        sections = []
        for stations, values in segments:
            if len(stations) != len(values):
                raise ValueError("Each diagram station must have a corresponding section force.")
            if len(stations):
                sections.append(tuple((float(x), float(y)) for x, y in zip(stations, values, strict=True)))
        if not sections or not all(isfinite(x) and isfinite(y) for section in sections for x, y in section):
            self.clear()
            return
        axes = "Local +x runs from I to J; section forces use the member local axes."
        if local_axes is not None:
            axes += "\n" + "   ".join(f"+{axis}=(" + ", ".join(result_number(float(v)) for v in vector) + ")"
                                     for axis, vector in zip("xyz", local_axes, strict=True))
        loads = tuple(loads)
        self.setToolTip("\n".join((axes, *(str(load[0]) for load in loads))))
        self.diagram = (member_id, length, sections, units, component_label, loads, axes, load_axis)
        self.update()

    @staticmethod
    def pen(color, width=1.0):
        pen = QPen(QColor(color))
        pen.setWidthF(width)
        return pen

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.fillRect(self.rect(), QColor(theme.WHITE))
            painter.setPen(self.pen(theme.LINE))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            painter.setFont(self.font())
            if self.diagram is None:
                painter.setPen(self.pen(theme.MUTED))
                painter.drawText(self.rect().adjusted(12, 10, -12, -10),
                                 Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                                 "Calculate a load set and pick a member to see its force diagram.")
                return

            member_id, length, sections, units, component, loads, axes, load_axis = self.diagram
            left, right = 85, self.width() - 18
            if right <= left:
                return
            member_y, top, bottom = 101., 140., self.height() - 65.
            painter.setPen(self.pen(theme.INK))
            title = QFont(self.font())
            title.setBold(True)
            painter.setFont(title)
            self.draw_caption(painter, f"Member {member_id}  |  {component} [{units}] · signed ordinates", 12, 7, self.width() - 24)
            painter.setFont(self.font())
            self.draw_applied(painter, left, right, member_y, length, loads, load_axis)
            self.draw_chart(painter, left, right, top, bottom, length, sections)
            painter.setPen(self.pen(theme.MUTED))
            self.draw_caption(painter, "Local station from I (m)", left, bottom + 20, right - left)
            self.draw_caption(painter, axes.splitlines()[0], 12, bottom + 37, self.width() - 24)

    @staticmethod
    def draw_caption(painter, text, x, top, width):
        metrics = painter.fontMetrics()
        caption = metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, int(width)))
        painter.drawText(QPointF(x, top + metrics.ascent()), caption)

    def draw_applied(self, painter, left, right, y, length, loads, load_axis):
        painter.setPen(self.pen(theme.MUTED))
        caption = "Applied member loading" if loads else "No distributed or point loading on this member"
        if loads and load_axis is not None:
            caption += f" | arrows along local {'XYZ'[load_axis]}"
        self.draw_caption(painter, caption, 12, 26, self.width() - 24)
        if loads:
            summary = "  |  ".join(str(load[0]) for load in loads)
            self.draw_caption(painter, summary, 12, 41, self.width() - 24)

        for _, start, end, sign in loads:
            if not sign:
                continue
            a, b = sorted((float(start), float(end)))
            x0 = left + (right - left) * (a / length)
            x1 = left + (right - left) * (b / length)
            span = abs(x1 - x0)
            count = min(10, max(2, ceil(span / 32))) if span > 1 else 1
            painter.setPen(self.pen(color("distributed" if span > 1 else "point"), 1.2))
            for i in range(count):
                x = x0 + (x1 - x0) * i / max(count - 1, 1)
                if load_axis == 0:
                    direction = 1 if sign > 0 else -1
                    self.draw_arrow(painter, QPointF(x - direction * 11, y - 15),
                                    QPointF(x + direction * 11, y - 15), QPointF(direction, 0))
                else:
                    direction = 1 if sign < 0 else -1
                    start_y, end_y = (y - 32, y - 5) if direction > 0 else (y - 5, y - 32)
                    self.draw_arrow(painter, QPointF(x, start_y), QPointF(x, end_y), QPointF(0, direction))

        painter.setPen(self.pen(theme.INK, 2.3))
        painter.drawLine(QPointF(left, y), QPointF(right, y))
        painter.setBrush(QColor(theme.WHITE))
        for x, end in ((left, "I"), (right, "J")):
            painter.drawEllipse(QPointF(x, y), 3, 3)
            painter.drawText(QRectF(x - 10, y + 5, 20, 16), Qt.AlignmentFlag.AlignCenter, end)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    @staticmethod
    def draw_arrow(painter, start, end, direction):
        painter.drawLine(start, end)
        base = end - direction * 5
        wing = QPointF(direction.y(), -direction.x()) * 3
        painter.drawLine(end, base - wing)
        painter.drawLine(end, base + wing)

    def draw_chart(self, painter, left, right, top, bottom, length, sections):
        peak = max(abs(value) for section in sections for _, value in section)
        zero = (top + bottom) / 2
        half_height = (bottom - top) / 2

        def to_point(station, value):
            return QPointF(left + (right - left) * station / length,
                           zero - (value / peak * half_height if peak else 0))

        for value in (-peak, -peak / 2, 0, peak / 2, peak) if peak else (0,):
            y = to_point(0, value).y()
            painter.setPen(self.pen(theme.MUTED if value == 0 else theme.LINE))
            painter.drawLine(QPointF(left, y), QPointF(right, y))
            painter.setPen(self.pen(theme.MUTED))
            painter.drawText(QRectF(5, y - 8, left - 11, 16),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                             result_number(value, signed=bool(value)))

        for fraction in (0, .25, .5, .75, 1.):
            x = left + fraction * (right - left)
            painter.setPen(self.pen(theme.LINE))
            painter.drawLine(QPointF(x, top), QPointF(x, bottom + 3))
            painter.setPen(self.pen(theme.MUTED))
            align = Qt.AlignmentFlag.AlignHCenter
            if fraction == 0:
                align = Qt.AlignmentFlag.AlignLeft
            if fraction == 1:
                align = Qt.AlignmentFlag.AlignRight
            painter.drawText(QRectF(max(left, x - 43), bottom + 4, min(right, x + 43)-max(left, x - 43), 16),
                             align | Qt.AlignmentFlag.AlignVCenter, result_number(length * fraction))

        previous = None
        for section in sections:
            points = [(to_point(x, value), value) for x, value in section]
            # A concentrated load can produce a jump at one station.
            if previous is not None:
                first = points[0][0]
                if abs(previous.x() - first.x()) < 1e-6 and previous.y() != first.y():
                    pen = self.pen(theme.MUTED, 1.2)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.drawLine(previous, first)
            for (a, av), (b, bv) in zip(points, points[1:]):
                if (av < 0 < bv) or (bv < 0 < av):
                    x = a.x() + (b.x() - a.x()) * abs(av) / (abs(av) + abs(bv))
                    crossing = QPointF(x, zero)
                    self.band(painter, a, crossing, zero, av)
                    self.band(painter, crossing, b, zero, bv)
                else:
                    self.band(painter, a, b, zero, av if av else bv)
            if len(points) == 1:
                point, value = points[0]
                painter.setPen(self.pen(self.force_ink(value), 3))
                painter.drawPoint(point)
            previous = points[-1][0]

    def force_ink(self,value):
        label = self.diagram[4].lower()
        key = ("shear" if "shear" in label or label.startswith(("vy","vz")) else
               "torsion" if "torsion" in label or label=="t" else
               "moment" if "moment" in label or label.startswith(("my","mz")) else "axial")
        tone = QColor(color(key))
        return tone.darker(145) if value<0 else tone

    def band(self, painter, a, b, zero, value):
        color = self.force_ink(value)
        fill = QColor(color)
        fill.setAlpha(38)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawPolygon(QPolygonF((a, b, QPointF(b.x(), zero), QPointF(a.x(), zero))))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self.pen(color, 1.8))
        painter.drawLine(a, b)

