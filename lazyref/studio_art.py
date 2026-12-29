"""Small application icons and responsive vector drawings in device coordinates."""

from functools import lru_cache

from PySide6.QtCore import Signal, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QColor, QIcon, QImageIOHandler, QImageReader, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


_PATHS = {
    "library": "M4 4h6v6H4z M14 4h6v6h-6z M4 14h6v6H4z M14 14h6v6h-6z",
    "history": "M4 10a8 8 0 1 1 1 7 M4 4v6h5 M12 7v5l3 2",
    "folder": "M3 19V5q0-1 1-1h5l2 3h8q2 0 2 2v10H3z M4 10h16",
    "settings": "M3 7h3m5 0h10 M3 17h10m5 0h3 M6 7a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0 M13 17a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0",
    "security": "M12 2.5l8 3v6q0 6-8 10-8-4-8-10v-6z M8.7 11.6l2.4 2.5 4.7-5",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
    "image": "M3 4h18v16H3z M3 15l4-4 4 4 4-5 6 6 M8 8h.1",
    "import": "M12 16V4 M7 9l5-5 5 5 M4 14v5q0 1 1 1h14q1 0 1-1v-5",
    "search": "M3 10.5a7.5 7.5 0 1 1 15 0a7.5 7.5 0 1 1-15 0 M16 16l5 5",
    "compare": "M10 5H3v14h7z M21 5h-7v14h7z",
    "log": "M4 6h2m4 0h10 M4 12h2m4 0h10 M4 18h2m4 0h10",
    "token": "M4 4h16v16H4z M8 15v1 M12 9v7 M16 12v4",
    "refresh": "M5 10a7.5 7.5 0 0 1 13-3l2 3 M20 4v6h-6 M19 14a7.5 7.5 0 0 1-13 3l-2-3 M4 20v-6h6",
    "more": "M12 4v16 M4 12h16",
    "left": "M15.5 5L8.5 12l7 7",
    "right": "M8.5 5l7 7-7 7",
    "down": "M5 8.5l7 7 7-7",
    "expand": "M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5",
    "close": "M6 6l12 12M6 18L18 6",
    "link": "M14 4h6v6 M20 4L10 14 M17 13v7H4V7h7",
    "time": "M3 12a9 9 0 1 1 18 0a9 9 0 1 1-18 0 M12 6v6l4 2",
    "stop": "M5 5h14v14H5z",
    "book": "M12 7Q8 4 3 5v13q5-1 9 2 4-3 9-2V5q-5-1-9 2v13",
    "check": "M4 12l5 5L20 6",
}


@lru_cache(maxsize=64)
def icon(kind, color="#b4c7c1"):
    path = _PATHS[kind]
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">'
           f'<path d="{path}" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
           'stroke-linejoin="round" fill="none"/></svg>')
    px = QPixmap(64, 64)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    return QIcon(px)


def decorate(button, kind, color="#b4c7c1", size=17):
    button.setIcon(icon(kind, color))
    button.setIconSize(QSize(size, size))
    return button


def scaled_photo(path, width, height):
    """Ask the image plugin for a bounded, EXIF-oriented decode when possible."""
    if not path:
        return QPixmap()
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.isEmpty() or size.width()*size.height() > 80_000_000:
        return QPixmap()
    target = QSize(width, height)
    if reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
        target.transpose()
    if size.width() > target.width() or size.height() > target.height():
        size.scale(target, Qt.AspectRatioMode.KeepAspectRatio)
        if not size.isEmpty():
            reader.setScaledSize(size)
    return QPixmap.fromImage(reader.read())


class CardText(QLabel):
    """Fixed line budget in the grid, full plain text in the viewer and tooltip."""

    def __init__(self, value="", name="muted", lines=1):
        super().__init__()
        self.lines = lines
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(value)
        self.setObjectName(name)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(35, self.fontMetrics().height() * self.lines + 1)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        metrics = self.fontMetrics()
        width = max(0, self.contentsRect().width() - 1)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        content = " ".join(self.text().split())
        for row in range(self.lines):
            if not content:
                break
            shown = metrics.elidedText(content, Qt.TextElideMode.ElideRight, width)
            more = shown != content and row < self.lines-1
            if more:
                # A line break may be inside a URL or another unbroken word.
                prefix = shown.removesuffix("…")
                shown = prefix.rpartition(" ")[0] or prefix
                if not shown:
                    break
            painter.drawText(0, row*metrics.height(), width, metrics.height(), flags, shown)
            if not more:
                break
            content = content[len(shown):].lstrip()
        painter.end()


class Photo(QLabel):
    """One bounded pixmap. Resizing does not reread or repeatedly rescale the file."""

    activated = Signal()

    def __init__(self, path=None, parent=None, *, target=(650, 540)):
        super().__init__(parent)
        self.target = target
        self._active = False
        self.points = None
        self.setObjectName("photoSurface")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.load(path)

    @property
    def available(self):
        return not self._image.isNull()

    def thumbnail(self, side):
        if not self.available:
            return QPixmap()
        return self._image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)

    def enable_viewer(self):
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._active = True

    def mouseReleaseEvent(self, event):
        if self._active and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if self._active and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activated.emit()
            event.accept()
        else:
            super().keyPressEvent(event)

    def overlay(self, points):
        self.points = points
        self.update()

    def _draw_pose(self, painter, dst):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shadow = QColor(5, 23, 16, 180)
        pts = [QPointF(dst.x()+v[0]*dst.width(), dst.y()+v[1]*dst.height()) if v else None
               for v in self.points]
        color = QColor("#d1ff80")
        for a,b in ((3,4),(3,5),(5,7),(4,6),(6,8),(3,9),(4,10),(9,10),
                    (9,11),(11,13),(10,12),(12,14)):
            if pts[a] is not None and pts[b] is not None:
                painter.setPen(QPen(shadow, 5.2))
                painter.drawLine(pts[a],pts[b])
                painter.setPen(QPen(color, 2.4))
                painter.drawLine(pts[a],pts[b])
        if pts[0] and pts[3] and pts[4]:
            neck = (pts[3] + pts[4])/2
            painter.setPen(QPen(shadow, 4))
            painter.drawLine(pts[0], neck)
            painter.setPen(QPen(color, 2))
            painter.drawLine(pts[0], neck)
        painter.setPen(QPen(shadow,1.8))
        painter.setBrush(color)
        for i in (0,*range(3,15)):
            if pts[i] is not None:
                painter.drawEllipse(pts[i],4.6,4.6)

    def load(self, path):
        self.points = None
        self._image = scaled_photo(path, *self.target)
        self.update()
        return not self._image.isNull()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self._image.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        area = self.rect().adjusted(2, 2, -2, -2)
        size = self._image.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
        dst = QRectF(0, 0, size.width(), size.height())
        dst.moveCenter(QRectF(area).center())
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(area), 7, 7)
        painter.setClipPath(clip)
        painter.drawPixmap(dst, self._image, QRectF(self._image.rect()))
        if self.points:
            self._draw_pose(painter, dst)
        painter.end()


class EmptyArt(QWidget):
    """Three small gesture studies. Each line connects two joint positions."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(92)
        self.setMaximumHeight(225)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("LazyRef")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width()/2, self.height()/2)
        scale = max(.01, min(self.width()/420, self.height()/220))
        p.scale(scale, scale)
        p.setPen(Qt.PenStyle.NoPen)
        for x in range(-184,185,12):
            for y in range(-84,85,12):
                if (x/193)**2+(y/99)**2 < 1:
                    p.setBrush(QColor("#324844"))
                    p.drawEllipse(QPointF(x,y), .86,.86)
        # Pelvis, neck, head, then elbow/wrist and knee/ankle for each side.
        studies = [
            (-92, 7,-12,.89,"#273c44","#1b2b35","#9dd6e2",
             ((-7, 9),(6,-23),(11,-35),(-5,-43),(-21,-53),(25,-30),(33,-46),
              (-33,19),(-39,46),(12,26),(35,37))),
            (92, 7,12,.89,"#503f36","#302928","#ffc6a0",
             ((-3, 5),(-15,-25),(-20,-38),(-34,-15),(-37,5),(5,-28),(26,-35),
              (19,21),(40,25),(-17,27),(-22,49))),
            (0,-3,0,1.05,"#354f43","#1c332d","#c0edac",
             ((-3, 7),(9,-28),(14,-40),(-12,-19),(-34,-29),(26,-42),(21,-61),
              (-20,30),(-37,51),(19,12),(32,34))),
        ]
        for x,y,angle,s,top,bottom,ink,body in studies:
            p.save()
            p.translate(x,y)
            p.rotate(angle)
            p.scale(s,s)
            frame = QRectF(-62,-80,124,160)
            p.setBrush(QColor(5,14,12,105))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(frame.translated(0,6),14,14)
            gradient = QLinearGradient(0,-80,0,80)
            gradient.setColorAt(0,QColor(top))
            gradient.setColorAt(1,QColor(bottom))
            p.setBrush(gradient)
            tint = QColor(ink)
            tint.setAlpha(96)
            p.setPen(QPen(tint,1.2))
            p.drawRoundedRect(frame,14,14)
            grid = QColor(ink)
            grid.setAlpha(23)
            p.setPen(QPen(grid,.75))
            for u in (-28,0,28):
                p.drawLine(u,-62,u,55)
            for v in (-48,-20,8,36):
                p.drawLine(-48,v,48,v)
            p.setPen(QPen(tint,1.3))
            for sign in (-1,1):
                p.drawLine(sign*49,-65,sign*40,-65)
                p.drawLine(sign*49,-65,sign*49,-56)
                p.drawLine(sign*49,65,sign*40,65)
                p.drawLine(sign*49,65,sign*49,56)
            joints = [QPointF(*a) for a in body]
            def stroke(i,j,w,opacity=1.):
                c = QColor(ink)
                c.setAlphaF(opacity)
                p.setPen(QPen(c,w,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
                p.drawLine(joints[i],joints[j])
            stroke(0,7,9,.6)
            stroke(7,8,6,.6)
            stroke(1,3,7,.6)
            stroke(3,4,5,.6)
            stroke(0,1,13)
            stroke(1,2,5)
            stroke(1,5,7)
            stroke(5,6,5)
            stroke(0,9,10)
            stroke(9,10,6)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ink))
            p.drawEllipse(joints[2],8,9)
            p.drawEllipse(joints[0],8,7)
            p.setBrush(QColor(bottom))
            p.setPen(QPen(QColor(ink),1.4))
            for i in (0,1,5,9):
                p.drawEllipse(joints[i],3,3)
            p.restore()
        p.setPen(Qt.PenStyle.NoPen)
        for x,y,d,c in ((-158,-60,7,"#ffb886"),(156,-67,9,"#c0edac"),(172,-48,3,"#a4d5e0")):
            p.setBrush(QColor(c))
            p.drawPolygon(QPolygonF([QPointF(x+a*d,y+b*d) for a,b in (
                (0,-1),(.25,-.25),(1,0),(.25,.25),(0,1),(-.25,.25),(-1,0),(-.25,-.25))]))
        p.end()
