"""The small shapes that carry state next to its word, so that state is never colour alone (DESIGN 6)."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen


def _stroke(p, colour, width):
    pen = QPen(colour)
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)


def arrow(p, rect, colour, up):
    """An arrow, up or down, in `rect`."""
    c, r = rect.center(), rect.width() / 2
    _stroke(p, colour, max(1.6, rect.width() / 9))
    d = -1 if up else 1
    p.drawLine(QPointF(c.x(), c.y() - d * r * 0.6), QPointF(c.x(), c.y() + d * r * 0.6))
    p.drawLine(QPointF(c.x() - r * 0.45, c.y() + d * r * 0.15), QPointF(c.x(), c.y() + d * r * 0.6))
    p.drawLine(QPointF(c.x() + r * 0.45, c.y() + d * r * 0.15), QPointF(c.x(), c.y() + d * r * 0.6))


def triangle(p, rect, colour):
    """The fault triangle with its bar and dot."""
    c, r = rect.center(), rect.width() / 2
    path = QPainterPath()
    path.moveTo(c.x(), c.y() - r * 0.8)
    path.lineTo(c.x() + r * 0.9, c.y() + r * 0.7)
    path.lineTo(c.x() - r * 0.9, c.y() + r * 0.7)
    path.closeSubpath()
    _stroke(p, colour, max(1.5, rect.width() / 10))
    p.drawPath(path)
    p.drawLine(QPointF(c.x(), c.y() - r * 0.2), QPointF(c.x(), c.y() + r * 0.2))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(colour)
    p.drawEllipse(QPointF(c.x(), c.y() + r * 0.45), r * 0.07 + 0.5, r * 0.07 + 0.5)


def draw(p, kind, rect, colour, alpha=1.0):
    """`kind`: ring pip pip_up pip_pulse down up dash triangle plus."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    colour = QColor(colour)
    colour.setAlphaF(colour.alphaF() * alpha)
    rect = QRectF(rect)
    c, r = rect.center(), rect.width() / 2
    if kind == "ring":
        _stroke(p, colour, max(1.5, rect.width() / 9))
        p.drawEllipse(c, r * 0.62, r * 0.62)
    elif kind in ("pip", "pip_pulse"):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawEllipse(c, r * 0.62, r * 0.62)
    elif kind == "pip_up":
        arrow(p, rect, colour, True)
    elif kind in ("down", "up"):
        arrow(p, rect, colour, kind == "up")
    elif kind == "dash":
        _stroke(p, colour, max(1.8, rect.width() / 8))
        p.drawLine(QPointF(c.x() - r * 0.5, c.y()), QPointF(c.x() + r * 0.5, c.y()))
    elif kind == "triangle":
        triangle(p, rect, colour)
    elif kind == "plus":
        _stroke(p, colour, max(1.8, rect.width() / 8))
        p.drawLine(QPointF(c.x() - r * 0.5, c.y()), QPointF(c.x() + r * 0.5, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - r * 0.5), QPointF(c.x(), c.y() + r * 0.5))
    p.restore()
