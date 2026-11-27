"""Analog dial meter (QPainter) for one axis: position needle, target marker, limit band."""
import math
from PyQt6.QtCore import Qt, QPointF, QRectF
from PyQt6.QtGui import QPainter, QPen, QColor, QFont, QPolygonF, QBrush
from PyQt6.QtWidgets import QWidget, QSizePolicy

START_ANGLE = 210.0   # degrees, counter-clockwise from 3 o'clock (lower left)
SWEEP = 240.0         # clockwise sweep to lower right


def _nice_steps(span):
    for major in (1, 2, 5, 10, 15, 30, 45, 90, 180):
        if span / major <= 9:
            return major, major / (3 if major in (15, 30, 45, 90, 180) else 5)
    return span / 6, span / 30


class AnalogGauge(QWidget):
    def __init__(self, title, minimum, maximum, color="#63dcc5", unit="°"):
        super().__init__()
        self.title, self.unit = title, unit
        self.minimum, self.maximum = float(minimum), float(maximum)
        self.color = QColor(color)
        self.position = 0.0
        self.target = None
        self.low_limit, self.high_limit = self.minimum, self.maximum
        self.state = "DISCONNECTED"
        self.alarm = False
        self.setMinimumSize(240, 240)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_values(self, position, target=None, low_limit=None, high_limit=None, state="", alarm=False):
        self.position, self.target, self.state, self.alarm = position, target, state, alarm
        if low_limit is not None:
            self.low_limit = low_limit
        if high_limit is not None:
            self.high_limit = high_limit
        self.update()

    def _fraction(self, value):
        span = self.maximum - self.minimum
        return min(1.0, max(0.0, (value - self.minimum) / span)) if span else 0.0

    def _angle(self, value):
        return START_ANGLE - self._fraction(value) * SWEEP

    @staticmethod
    def _point(center, radius, angle_deg):
        a = math.radians(angle_deg)
        return QPointF(center.x() + radius * math.cos(a), center.y() - radius * math.sin(a))

    def paintEvent(self, event):
        side = min(self.width(), self.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2 + side * .04)
        radius = side * .44

        # Dial face
        p.setPen(QPen(QColor("#2d4154"), 2))
        p.setBrush(QBrush(QColor("#121e2b")))
        p.drawEllipse(center, radius, radius)
        arc_r = radius * .86
        arc = QRectF(center.x() - arc_r, center.y() - arc_r, 2 * arc_r, 2 * arc_r)
        width = max(4.0, side * .035)

        def band(a, b, color):
            if b <= a:
                return
            p.setPen(QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            p.drawArc(arc, round(self._angle(a) * 16), round(-(self._fraction(b) - self._fraction(a)) * SWEEP * 16))

        band(self.minimum, self.maximum, "#5a2a33")              # outside register limits
        band(max(self.minimum, self.low_limit), min(self.maximum, self.high_limit), "#1f5b50")  # allowed range

        # Ticks and labels
        major, minor = _nice_steps(self.maximum - self.minimum)
        font = QFont("Segoe UI", max(7, round(side / 32)))
        p.setFont(font)
        first = math.ceil(self.minimum / minor - 1e-9)
        last = math.floor(self.maximum / minor + 1e-9)
        for i in range(first, last + 1):
            value = i * minor
            is_major = abs(value / major - round(value / major)) < 1e-6
            ang = self._angle(value)
            inner = arc_r - width / 2 - (side * .06 if is_major else side * .03)
            p.setPen(QPen(QColor("#b9cbdc" if is_major else "#5d7489"), 2 if is_major else 1))
            p.drawLine(self._point(center, inner, ang), self._point(center, arc_r - width / 2, ang))
            if is_major:
                label_pt = self._point(center, inner - side * .07, ang)
                text = f"{value:g}"
                p.setPen(QColor("#b9cbdc"))
                p.drawText(QRectF(label_pt.x() - 30, label_pt.y() - 10, 60, 20), Qt.AlignmentFlag.AlignCenter, text)

        # Target marker (triangle on the rim)
        if self.target is not None:
            ang = self._angle(self.target)
            tip = self._point(center, arc_r - width, ang)
            left = self._point(center, arc_r + width * .9, ang + 3.5)
            right = self._point(center, arc_r + width * .9, ang - 3.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffc857"))
            p.drawPolygon(QPolygonF([tip, left, right]))

        # Needle
        needle_color = QColor("#ff7d88") if self.alarm else self.color
        ang = self._angle(self.position)
        tip = self._point(center, arc_r - width * 1.2, ang)
        tail = self._point(center, radius * .12, ang + 180)
        p.setPen(QPen(needle_color, max(2.5, side * .015), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(tail, tip)
        p.setPen(QPen(QColor("#0c141c"), 2))
        p.setBrush(needle_color)
        p.drawEllipse(center, side * .03, side * .03)

        # Digital readout
        p.setPen(QColor("#f3f8fc"))
        p.setFont(QFont("Segoe UI", max(9, round(side / 14)), QFont.Weight.DemiBold))
        p.drawText(QRectF(center.x() - radius, center.y() + radius * .22, 2 * radius, radius * .3),
                   Qt.AlignmentFlag.AlignCenter, f"{self.position:+.2f}{self.unit}")
        p.setFont(QFont("Segoe UI", max(8, round(side / 24)), QFont.Weight.DemiBold))
        p.setPen(needle_color)
        p.drawText(QRectF(center.x() - radius, center.y() + radius * .72, 2 * radius, radius * .22),
                   Qt.AlignmentFlag.AlignCenter, self.title)
        p.setFont(QFont("Segoe UI", max(7, round(side / 32))))
        p.setPen(QColor("#ff7d88") if self.alarm else QColor("#92a6bb"))
        p.drawText(QRectF(center.x() - radius, center.y() + radius * .52, 2 * radius, radius * .2),
                   Qt.AlignmentFlag.AlignCenter, self.state)
        p.end()
