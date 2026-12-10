"""The pictures behind the window, built once per game and window size (DESIGN 2.4, 2.6, 7).

Layer A is the picture (or the generated plate), Layer B is a fixed sheet of scrims, glow and grain over
it. Both are cached as pixmaps; the window only blits them. All the heavy work (decoding, scaling,
grading, the scrims) is plain QImage work that a worker thread can do; the plate's title is text, so
it is drawn on the GUI thread."""
import hashlib
import random
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass

from PySide6.QtCore import QLineF, QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap, QPen,
                           QRadialGradient)

from . import theme
from .theme import BONE, FAMILIES, clamp, luminance, rgba

PARALLAX = (12, 8)  # px, the picture (the print moves half as far)
PRINT_PARALLAX = (6, 4)
MAX_SOURCE = 2400  # decoded pictures are kept no wider than this
GRAIN = 256


def canvas(w, h, dpr=1.0, fill=None):
    img = QImage(round(w * dpr), round(h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(QColor(fill) if fill is not None else Qt.GlobalColor.transparent)
    return img


def painter(img):
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    return p


def load_source(path):
    """A picture decoded and, when it is huge, scaled down; None for a file Qt cannot read."""
    img = QImage(str(path))
    if img.isNull():
        return None
    if img.width() > MAX_SOURCE:
        img = img.scaledToWidth(MAX_SOURCE, Qt.TransformationMode.SmoothTransformation)
    return img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def seed_of(slug):
    """The same number for the same slug on every machine (Python's hash() is not)."""
    return int(hashlib.sha256(slug.encode()).hexdigest()[:12], 16)


_noise = {}


def grain_tile():
    """One 256 x 256 tile of grey noise, always the same."""
    if "tile" not in _noise:
        data = random.Random(7).randbytes(GRAIN * GRAIN)
        _noise["tile"] = QImage(data, GRAIN, GRAIN, GRAIN, QImage.Format.Format_Grayscale8).copy()
    return _noise["tile"]


# -- luminance of what sits under the text --------------------------------------------
def p95_luminance(img, rect=None):
    """The 95th-percentile relative luminance of `img` (or of `rect` of it, in image pixels),
    sampled on a coarse grid: what the brightest part of the background under a text box is."""
    if rect is not None:
        img = img.copy(rect)
    if img.isNull():
        return 0.0
    # about one sample per 4 x 4 pixels, no more than 96 x 64: a small bright spot still counts
    small = img.scaled(max(8, min(96, img.width() // 4)), max(6, min(64, img.height() // 4)),
                       Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    values = sorted(luminance(small.pixelColor(x, y)) for y in range(small.height()) for x in range(small.width()))
    return values[min(len(values) - 1, int(len(values) * 0.95))]


def top_strength(l95):
    """The top scrim starts at 0.78 and goes up to 0.96 under a bright spot (a lit lighthouse)."""
    return clamp(1 - 0.06 / max(l95, 1e-3), 0.78, 0.96)


def scrim_strength(l95):
    """How dark the left scrim starts: dark art gets 0.60, paper-white art 0.92."""
    return clamp(1 - 0.06 / max(l95, 1e-3), 0.60, 0.92)


# -- layer A ---------------------------------------------------------------------------
OS_BIG = 2_600_000  # physical pixels above which parallax is off, so there is nothing to overhang for


def pad_of(m, dpr=1.0):
    """How much layer A overhangs the window on each side so it can move (4 % in all). None where
    parallax is off for size (a 4K window): then the picture is drawn at its own size, one to one."""
    if m.w * m.h * dpr * dpr > OS_BIG:
        return (0, 0)
    return (round(m.w * 0.02), round(m.h * 0.02))


def hero_black(l95):
    """How much black is graded into a hero before the scrim: 12 %, and 40 % under a bright picture
    (paper), so it reads as ink on dusk and not as grey fog."""
    return 0.40 if l95 > 0.6 else 0.12


def hero_layer(src, focus, accent, m, dpr=1.0, black=0.12):
    """The picture at 104 % of the window (at 100 % where parallax is off), `focus` landing at 66 %
    across and 40 % down the window, then graded: black at 12 % (`black`), the accent soft-lit at 14 %."""
    px, py = pad_of(m, dpr)
    ow, oh = m.w + 2 * px, m.h + 2 * py
    k = max(ow / src.width(), oh / src.height())
    sw, sh = max(ow, round(src.width() * k)), max(oh, round(src.height() * k))
    scaled = src.scaled(round(sw * dpr), round(sh * dpr), Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
    # where the focus point lands, kept inside what the picture covers
    ox = clamp(px + 0.66 * m.w - focus[0] * sw, ow - sw, 0)
    oy = clamp(py + 0.40 * m.h - focus[1] * sh, oh - sh, 0)
    out = canvas(ow, oh, dpr, "#000000")
    p = painter(out)
    p.drawImage(QPointF(ox, oy), _with_dpr(scaled, dpr))
    p.fillRect(0, 0, ow, oh, rgba("#000000", black))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SoftLight)
    p.fillRect(0, 0, ow, oh, rgba(accent, 0.14))
    p.end()
    return out


def _with_dpr(img, dpr):
    img = QImage(img)
    img.setDevicePixelRatio(dpr)
    return img


def liner_region(m):
    """Where the liner's text sits, for judging the picture under it."""
    return QRect(0, round(m.h * 0.30), min(m.w, m.margin + m.column + m.px(24)), round(m.h * 0.40))


def plate_layer(slug, title, accent, m, dpr=1.0, ghost=True):
    """The generated plate: black, two accent glows, a woodcut hatch and, with `ghost`, the title running
    off the right edge. The ghost is only for a game with no picture at all: behind a framed print or
    under a loading picture it would show as a stray fragment of a letter. The same slug gives the same
    plate, every time. Text: GUI thread only."""
    w, h, s = m.w, m.h, m.s
    out = canvas(w, h, dpr, "#000000")
    p = painter(out)
    g = QRadialGradient(QPointF(w * 0.70, h * 0.36), w * 0.55)
    g.setColorAt(0, rgba(accent, 0.34))
    g.setColorAt(1, rgba(accent, 0.0))
    p.fillRect(0, 0, w, h, g)
    g = QRadialGradient(QPointF(w * 0.08, h), w * 0.40)
    g.setColorAt(0, rgba(accent, 0.14))
    g.setColorAt(1, rgba(accent, 0.0))
    p.fillRect(0, 0, w, h, g)
    _hatch(p, slug, m)
    if ghost:
        font = theme.font(theme.DISPLAY_FONT, 0.42 * h, 600, 0.02)
        p.setFont(font)
        p.setPen(rgba(accent, 0.16))
        p.drawText(QPointF(w * 0.44, h * 0.58), title.upper())
    p.end()
    return out


def _hatch(p, slug, m):
    rnd = random.Random(seed_of(slug))
    angle = 20 + seed_of(slug) % 50
    w, h = m.w, m.h
    clip = QPainterPath()
    clip.addEllipse(QPointF(w * 0.70, h * 0.36), w * 0.5, h * 0.62)
    box = QPainterPath()
    box.addRect(QRectF(w * 0.4, 0, w * 0.6, h))
    p.save()
    p.setClipPath(clip.intersected(box))
    p.translate(w * 0.70, h * 0.36)
    p.rotate(angle)
    pen = QPen(rgba(BONE, 0.07))
    pen.setWidthF(1.0)
    pen.setCosmetic(True)
    p.setPen(pen)
    reach = int((w ** 2 + h ** 2) ** 0.5)
    step = max(2, 9 * m.s)
    lines = []
    y = -reach
    while y < reach:
        x = -reach + rnd.randint(0, 120)
        while x < reach:
            on = rnd.randint(40, 220)
            lines.append(QLineF(x, y, x + on, y))
            x += on + rnd.randint(8, 30)
        y += step
    p.drawLines(lines)  # one call: the worker does not hold the GUI thread up between lines
    p.restore()


def thumb_plate(slug, title, accent, w, h, dpr=1.0):
    """A rail thumbnail for a game with no picture: the plate at tile size, the title's first letter."""
    out = canvas(w, h, dpr, "#000000")
    p = painter(out)
    g = QRadialGradient(QPointF(w * 0.70, h * 0.36), w * 0.55)
    g.setColorAt(0, rgba(accent, 0.34))
    g.setColorAt(1, rgba(accent, 0.0))
    p.fillRect(0, 0, w, h, g)
    g = QRadialGradient(QPointF(w * 0.08, h), w * 0.40)
    g.setColorAt(0, rgba(accent, 0.14))
    g.setColorAt(1, rgba(accent, 0.0))
    p.fillRect(0, 0, w, h, g)
    p.setFont(theme.font(theme.DISPLAY_FONT, 0.9 * h, 600))
    p.setPen(rgba(accent, 0.55))
    p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, (title[:1] or "?").upper())
    p.end()
    return lift_dark(out)  # like a picture's tile: never a black box in the rail


# -- layer B ---------------------------------------------------------------------------
def scrim_layer(m, accent, a0, dpr=1.0, top_a=0.78):
    """The fixed sheet over the picture: left scrim, bottom scrim, top scrim, vignette, accent spill,
    grain. Premultiplied ARGB, window size."""
    w, h, s = m.w, m.h, m.s
    out = canvas(w, h, dpr)
    p = painter(out)
    left = QLinearGradient(0, 0, w, 0)
    if m.narrow:  # the text is over the whole width: the scrim never lets go below 0.70
        left.setColorAt(0, rgba("#000000", max(a0, 0.70)))
        left.setColorAt(1, rgba("#000000", 0.70))
    else:
        left.setColorAt(0, rgba("#000000", a0))
        left.setColorAt(0.40, rgba("#000000", 0.85 * a0))
        left.setColorAt(0.62, rgba("#000000", 0.0))
    p.fillRect(0, 0, w, h, left)
    bottom = QLinearGradient(0, 0, 0, h)
    bottom.setColorAt(0.5, rgba("#000000", 0.0))
    bottom.setColorAt(0.74, rgba("#000000", 0.80))
    bottom.setColorAt(1.0, rgba("#000000", 0.97))
    p.fillRect(0, 0, w, h, bottom)
    top = QLinearGradient(0, 0, 0, 120 * s)
    # Over paper-white art the top scrim holds its strength for part of the way and then eases out (no
    # edge), so the top bar's text, which sits below the edge, is still on black.
    hold = 0.35 * clamp((top_a - 0.78) / 0.10, 0.0, 1.0)
    for i in range(9):  # smoothstep from `hold` down to clear: no visible edge
        t = i / 8
        k = clamp((t - hold) / (1 - hold), 0.0, 1.0) if hold < 1 else 0.0
        top.setColorAt(t, rgba("#000000", top_a * (1 - k * k * (3 - 2 * k))))
    p.fillRect(0, 0, w, round(120 * s), top)
    vig = QRadialGradient(QPointF(w * 0.62, h * 0.40), 0.75 * max(w, h))
    vig.setColorAt(0.55, rgba("#000000", 0.0))
    vig.setColorAt(1.0, rgba("#000000", 0.55))
    p.fillRect(0, 0, w, h, vig)
    spill = QRadialGradient(QPointF(0, h), 0.5 * w)
    spill.setColorAt(0, rgba(accent, 0.16))
    spill.setColorAt(1, rgba(accent, 0.0))
    p.fillRect(0, 0, w, h, spill)
    p.setOpacity(0.05)  # grain: a static grey tile. (Overlay needs something opaque under it; the sheet is clear.)
    p.drawTiledPixmap(QRect(0, 0, w, h), QPixmap.fromImage(grain_tile()))
    p.end()
    return out


def compose(a, b, m, offset=(0, 0)):
    """A, then B, as the window shows them at rest: for judging contrast and for screenshots."""
    out = canvas(m.w, m.h, 1.0, "#000000")
    p = painter(out)
    pad = pad_of(m) if a.width() > m.w else (0, 0)
    p.drawImage(QPointF(-pad[0] + offset[0], -pad[1] + offset[1]), a)
    p.drawImage(0, 0, b)
    p.end()
    return out


# -- the print (cover shown whole) ---------------------------------------------------
def print_geometry(m, aspect):
    """(outer, inner) rectangles of the framed print in window coordinates: the frame and mat
    around the picture, and the picture. It fills a 16:9 box at the right, whole inside it."""
    bw = m.print_w
    bh = round(bw * 9 / 16)
    x, y = m.w - m.margin - bw, round(m.h * 0.1875)
    mat = m.px(12)
    iw, ih = bw - 2 * (mat + 1), bh - 2 * (mat + 1)
    if iw / ih > aspect:
        iw = round(ih * aspect)
    else:
        ih = round(iw / aspect)
    outer_w, outer_h = iw + 2 * (mat + 1), ih + 2 * (mat + 1)
    outer = QRect(x + bw - outer_w, y + (bh - outer_h) // 2, outer_w, outer_h)
    return outer, outer.adjusted(mat + 1, mat + 1, -mat - 1, -mat - 1)


SHADOW = 28


def print_layer(src, m, dpr=1.0):
    """The cover whole, a 12 px black mat, a 1 px bone-20 % frame, a soft shadow (baked once: drawn
    small and blown up smoothly). Returns (image, rect it covers in window coordinates)."""
    outer, inner = print_geometry(m, src.width() / src.height())
    full = outer.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW)
    shadow = canvas(full.width() / 16, full.height() / 16)
    sp = painter(shadow)
    sp.fillRect(QRectF((SHADOW - 6) / 16, (SHADOW + 6) / 16, outer.width() / 16, outer.height() / 16), rgba("#000000", 0.85))
    sp.end()
    out = canvas(full.width(), full.height(), dpr)
    p = painter(out)
    p.drawImage(QRectF(0, 0, full.width(), full.height()),
                shadow.scaled(round(full.width() * dpr), round(full.height() * dpr), Qt.AspectRatioMode.IgnoreAspectRatio,
                              Qt.TransformationMode.SmoothTransformation))
    o = outer.translated(-full.x(), -full.y())
    p.fillRect(o, QColor("#000000"))
    p.drawImage(inner.translated(-full.x(), -full.y()),
                src.scaled(round(inner.width() * dpr), round(inner.height() * dpr),
                           Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
    pen = QPen(rgba(BONE, 0.20))
    pen.setWidthF(1)
    p.setPen(pen)
    p.drawRect(QRectF(o).adjusted(0.5, 0.5, -0.5, -0.5))
    p.end()
    return out, full


# -- the scene and the service that builds it -----------------------------------------
@dataclass
class Scene:
    key: tuple
    mode: str  # bleed print plate
    a: QPixmap
    b: QPixmap
    pad: tuple  # how far A overhangs the window (0, 0 for a plate)
    print: object = None  # QPixmap of the framed cover
    print_rect: object = None  # QRect it covers, in window coordinates
    l95: float = 0.0
    size: tuple = (0, 0)  # the window size it was built for


class Art(QObject):
    """Builds scenes and thumbnails off the GUI thread and hands them back as pixmaps. `sync` builds
    them at once on the calling thread (tests and screenshots)."""
    ready = Signal()
    _done = Signal(object, object)

    def __init__(self, sync=False, parent=None):
        super().__init__(parent)
        self.sync = sync
        self.sources = {}  # path -> QImage or None
        self.scenes = {}
        self.thumbs = {}
        self.plates = {}
        self.pending = {}  # key -> Future (None when built at once)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="art")
        self._done.connect(self._store)

    def source(self, path):
        if path not in self.sources:
            self.sources[path] = load_source(path)
        return self.sources[path]

    def thumb(self, path, w, h, dpr=1.0, point=(0.5, 0.5)):
        """The rail picture of a game at tile size, 16:9 cropped around `point` (or "whole"); None while it loads."""
        point = point if point == "whole" else tuple(point)
        key = ("thumb", path, w, h, dpr, point)
        if key not in self.thumbs and key not in self.pending:
            self._run(key, lambda: _crop(self.source(path), w, h, dpr, point))
        return self.thumbs.get(key)

    def plate_thumb(self, slug, title, accent, w, h, dpr=1.0):
        key = (slug, title, accent, w, h, dpr)
        if key not in self.plates:
            self.plates[key] = QPixmap.fromImage(thumb_plate(slug, title, accent, w, h, dpr))
        return self.plates[key]

    def plate_scene(self, slug, title, accent, m, dpr=1.0, build=True, ghost=False):
        """The generated plate with its scrims: what shows while a picture loads, behind a framed print,
        and for a game with none (`ghost`: with its title lightly on it). Built in the background like the
        rest; None until it is there."""
        key = ("plate", slug, title, accent, m.w, m.h, dpr, ghost)
        if key not in self.scenes and key not in self.pending and build:
            self._run(key, lambda: self._build_plate(slug, title, accent, m, dpr, ghost))
        return self.scenes.get(key)

    def scene(self, slug, title, accent, mode, path, focus, m, dpr=1.0, top=()):
        """The scene for this game at this window size, or None when not even its plate is there yet.
        A picture still being built shows as the plate (`ready` is emitted when it is there)."""
        bare = mode == "plate" or not path
        plate = self.plate_scene(slug, title, accent, m, dpr, ghost=bare)
        if bare:
            return plate
        key = (mode, slug, path, tuple(focus), accent, m.w, m.h, dpr)
        if key not in self.scenes and key not in self.pending:
            self._run(key, lambda: self._build(mode, path, focus, accent, m, dpr, top))
        scene = self.scenes.get(key)
        if scene is None:
            return plate
        if mode == "print":  # the print stands on the plate
            if plate is None:
                return None
            scene.a, scene.b, scene.l95 = plate.a, plate.b, plate.l95
        return scene

    def warm(self, slug, title, accent, mode, path, focus, m, dpr=1.0, top=()):
        """Start building what is likely to be wanted next, without waiting for it."""
        self.plate_scene(slug, title, accent, m, dpr, ghost=mode == "plate" or not path)
        key = (mode, slug, path, tuple(focus), accent, m.w, m.h, dpr)
        if mode != "plate" and path and key not in self.scenes and key not in self.pending:
            self._run(key, lambda: self._build(mode, path, focus, accent, m, dpr, top))

    def _build_plate(self, slug, title, accent, m, dpr, ghost):
        img = plate_layer(slug, title, accent, m, dpr, ghost)
        l95 = p95_luminance(img, liner_region(m))
        return {"mode": "plate", "a": img, "b": scrim_layer(m, accent, scrim_strength(l95), dpr), "l95": l95}

    def _build(self, mode, path, focus, accent, m, dpr, top=()):
        src = self.source(path)
        if src is None:
            return None
        if mode == "bleed":
            a = hero_layer(src, focus, accent, m, dpr)
            px, py = pad_of(m, dpr)
            l95 = p95_luminance(a, liner_region(m).translated(px, py))
            if hero_black(l95) != 0.12:  # a bright picture: grade it darker, then judge it again
                a = hero_layer(src, focus, accent, m, dpr, hero_black(l95))
                l95 = p95_luminance(a, liner_region(m).translated(px, py))
            bright = max([p95_luminance(a, r.translated(px, py)) for r in top] or [0.0])
            return {"mode": "bleed", "a": a, "b": scrim_layer(m, accent, scrim_strength(l95), dpr, top_strength(bright)), "l95": l95,
                    "pad": (px, py)}
        image, rect = print_layer(src, m, dpr)
        return {"mode": "print", "print": image, "rect": rect}

    def _run(self, key, fn):
        def work():
            try:
                result = fn()
            except Exception as e:  # a picture that cannot be built leaves the plate in place
                print(f"art: {key[0]}: {e}")
                result = None
            if self.sync:
                self._store(key, result)
            else:
                self._done.emit(key, result)
        if self.sync:
            self.pending[key] = None
            work()
        else:
            self.pending[key] = self.pool.submit(work)

    def _store(self, key, result):
        self.pending.pop(key, None)
        if result is not None and key[0] == "thumb":
            self.thumbs[key] = QPixmap.fromImage(result)
        elif result is not None and result["mode"] == "plate":
            self.scenes[key] = Scene(key, "plate", QPixmap.fromImage(result["a"]), QPixmap.fromImage(result["b"]),
                                     (0, 0), l95=result["l95"], size=(key[4], key[5]))
        elif result is not None and result["mode"] == "bleed":
            self.scenes[key] = Scene(key, "bleed", QPixmap.fromImage(result["a"]), QPixmap.fromImage(result["b"]),
                                     result["pad"], l95=result["l95"], size=(key[5], key[6]))
        elif result is not None:
            blank = QPixmap()
            self.scenes[key] = Scene(key, "print", blank, blank, (0, 0), QPixmap.fromImage(result["print"]),
                                     result["rect"], size=(key[5], key[6]))
        self._trim()
        self.ready.emit()

    def _trim(self):
        """Three hero sets and five plates at most: the one shown, its neighbours, one more."""
        for kinds, keep in ((("bleed", "print"), 3), (("plate",), 5)):
            old = [k for k in self.scenes if k[0] in kinds]
            for k in old[:-keep]:
                del self.scenes[k]

    def drain(self):
        """Wait for everything in flight and deliver it (nothing to do when `sync`)."""
        from PySide6.QtCore import QCoreApplication
        while self.pending:
            wait([f for f in self.pending.values() if f is not None])
            QCoreApplication.processEvents()


THUMB_FLOOR = 0.06  # the least mean relative luminance a rail picture may have, before the dimming


def mean_luminance(img):
    """The mean relative luminance of `img`, from a 24 x 14 sample."""
    small = img.scaled(24, 14, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    values = [luminance(small.pixelColor(x, y)) for y in range(small.height()) for x in range(small.width())]
    return sum(values) / len(values)


def lift_dark(img, floor=THUMB_FLOOR, passes=3):
    """A very dark picture brought up to a mean luminance of `floor` (it is screened over itself, which
    lifts shadows and leaves highlights), so that no rail tile is a black box. A picture that is bright
    enough comes back as it is; pure black cannot be lifted and is left."""
    for _ in range(passes):
        if mean_luminance(img) >= floor:
            break
        base = img.copy()
        p = QPainter(img)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
        p.drawImage(0, 0, base)
        p.end()
    return img


def _crop(src, w, h, dpr, point=(0.5, 0.5)):
    """A tile's picture at w x h: the source cropped to the tile's shape around `point` (0..1 across and
    down; the crop is kept inside the picture), or, for point == "whole", the whole picture fitted inside
    on black."""
    if src is None:
        return None
    tw, th = round(w * dpr), round(h * dpr)
    if point == "whole":
        k = min(tw / src.width(), th / src.height())
        small = src.scaled(max(1, round(src.width() * k)), max(1, round(src.height() * k)),
                           Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        small = lift_dark(small.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))  # judged without the bars
        out = canvas(tw, th, 1.0, "#000000")
        p = QPainter(out)
        p.drawImage((tw - small.width()) // 2, (th - small.height()) // 2, small)
        p.end()
        out.setDevicePixelRatio(dpr)
        return out
    k = max(tw / src.width(), th / src.height())
    scaled = src.scaled(max(1, round(src.width() * k)), max(1, round(src.height() * k)),
                        Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    x = round(clamp(point[0] * scaled.width() - tw / 2, 0, scaled.width() - tw))
    y = round(clamp(point[1] * scaled.height() - th / 2, 0, scaled.height() - th))
    out = lift_dark(scaled.copy(x, y, tw, th))
    out.setDevicePixelRatio(dpr)
    return out
