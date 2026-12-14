"""The Stage: one widget that fills the window and paints the whole launcher (DESIGN section 2): the
selected game's picture, the liner notes in bone type, and a rail of the other games along the
bottom. The buttons are real QPushButtons laid over it."""
import math
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFontMetricsF, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QToolTip, QWidget

from .. import catalog, library
from . import glyphs, layout as lay, model, scene as scenes, theme
from .anim import Animator
from .art import LOGO_SVG
from .drawer import Drawer
from .layout import Content, compute_layout, rail_scroll
from .scene import Art, OS_BIG, PARALLAX, PRINT_PARALLAX
from .theme import ASH, BONE, FAULT, accent_ink, metrics, mix, rgba, role_font
from .widgets import StageButton

NOTICE = "Catalogue not reached. Showing the games on this computer."
STARTUP_MS = 1150
LIFT = 8
RUN_PERIOD = 2.4
BUTTONS = ("primary", "update", "log", "folder", "more", "add", "check", "try")
ACTION_ROW = ("primary", "update", "log", "folder", "more")
TOP_ROW = ("add", "check")


def ease(curve, t):
    return QEasingCurve(curve).valueForProgress(max(0.0, min(1.0, t)))


def span(t, a, b):
    """0 before a, 1 after b, linear between (all in ms)."""
    return max(0.0, min(1.0, (t - a) / (b - a)))


def startup_phase(t):
    """What the start-up sequence shows `t` ms in (DESIGN 5.2), as numbers between 0 and 1."""
    C = QEasingCurve
    return {
        "reveal": ease(C.Type.OutCubic, span(t, 0, 520)),
        "move": ease(C.Type.InOutCubic, span(t, 700, 1150)),
        "hero": ease(C.Type.OutCubic, span(t, 700, 1150)),
        # liner lines, top to bottom, 50 ms apart, the bottom one last
        "liner": [ease(C.Type.OutCubic, span(t, 850 + 50 * i, 950 + 50 * i)) for i in range(5)],
        "rail": ease(C.Type.OutCubic, span(t, 900, 1150)),
    }


class Stage(QWidget):
    def __init__(self, controller, art=None, motion="full", source_checkout=None, startup=True, parent=None):
        super().__init__(parent)
        self.c = controller
        self.art = art or Art()
        self.motion = motion
        self.source_checkout = catalog.is_source_checkout() if source_checkout is None else source_checkout
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.m = metrics(1280, 800)
        self.anim = Animator(motion, frame=self.update, parent=self)
        self.items, self.views, self.slug = [], {}, None
        self.lay = None
        self.content_ = None
        # look
        self.ink = QColor(BONE)
        self.ink_from = self.ink_to = QColor(BONE)
        self.cur = self.prev = None
        self.blend = 1.0
        self.hero_alpha = 1.0
        self.fade_in = 1.0
        self.scroll = 0.0
        self.lift = {}
        self.hover_dark = {}
        self.hover_tile = None
        self.liner_mix, self.liner_rise = 1.0, 0.0
        self.line_alpha = [1.0] * 5
        self.line_dy = [0.0] * 5
        self.rail_alpha, self.rail_dy = 1.0, 0.0
        self.last_change = 0.0
        self.parallax = [0.0, 0.0]
        self.tile_lights = {}  # (picture, size) -> its mean luminance, for the rail's dimming
        self.parallax_target = [0.0, 0.0]
        self.pulse = 1.0
        self.fault_t = 1.0
        self.flash_text = ""
        self.dots = 0
        self.ring_visible = False
        self.ring_alpha = 1.0
        self.ring_target = None
        self.on_add_tile = False
        self.start_ms = None
        self.modal = False
        self.low_rate = False
        self.paint_times = deque(maxlen=30)
        self.frame_log = None  # a list while --bench measures: (time, paint ms, moving)
        self.paints = []  # (rect) of each paint, for the tests
        self.record_paints = False
        self.prev_busy = set()
        self.menu = None
        self.wm_cache = {}
        self.cover_cache = {}
        self.buttons = {k: StageButton(self, "", "secondary") for k in BUTTONS}
        for key, b in self.buttons.items():
            b.hide()
            b.clicked.connect(lambda _=False, k=key: self.act(k))
        self.buttons["add"].setToolTip("A game you installed yourself: give its folder")
        self.buttons["check"].setToolTip("Read the published catalogue again")
        self.buttons["try"].setToolTip("")
        self.drawer = Drawer(self)
        self.drawer.hide()
        self.drawer.submitted.connect(self.drawer_submit)
        self.drawer.cancelled.connect(self.close_drawer)
        self.drawer_t = 0.0
        self.run_timer = QTimer(self, interval=100, timeout=self.run_tick)
        self.dot_timer = QTimer(self, interval=333, timeout=self.dot_tick)
        self.flash_timer = QTimer(self, singleShot=True, interval=4000, timeout=self.clear_flash)
        self.resize_timer = QTimer(self, singleShot=True, interval=120, timeout=self.after_resize)
        self.setTabOrder(self, self.buttons["try"])
        order = ("try",) + ACTION_ROW + TOP_ROW
        for a, b in zip(order, order[1:]):
            self.setTabOrder(self.buttons[a], self.buttons[b])
        self.c.changed.connect(self.refresh)
        self.c.checked.connect(self.on_checked)
        self.art.ready.connect(self.on_art)
        self.pending_startup = startup
        self.resize(1280, 800)

    # ---------------------------------------------------------------- the library
    @property
    def dpr(self):
        return max(1.0, self.devicePixelRatioF())

    def selected(self):
        return next((i for i in self.items if i.slug == self.slug), None)

    def index(self):
        return next((n for n, i in enumerate(self.items) if i.slug == self.slug), 0)

    def refresh(self):
        c = self.c
        items = c.items()
        running = {i.slug for i in items if c.running(i.slug)}
        self.items = model.rail_order(items, running, c.played())
        self.views = {}
        self.art_of = {}  # slug -> (mode, picture path): looked up once here, not on every paint
        for item in items:
            cover = c.cover_file(item)
            self.art_of[item.slug] = (model.hero_mode(item, cover), item.hero() or cover, cover)
        for item in items:
            slug = item.slug
            log = c.log_of(slug).is_file()
            self.views[slug] = model.view_for(item, c.target, slug in running, c.busy.get(slug), c.errors.get(slug), log)
        if self.slug not in self.views:
            self.slug = self.items[0].slug if self.items else None
            self.cur = None
        busy = set(c.busy)
        for slug in self.prev_busy - busy:  # an install just finished
            if slug == self.slug and slug not in c.errors:
                self.finish_flash()
        self.prev_busy = busy
        self.sync_pulse()
        self.apply(first=self.cur is None)
        if self.pending_startup and self.items and self.isVisible():
            self.begin_startup()

    def apply(self, first=False):
        """Everything that follows from what is shown now: the ink, the picture, the layout."""
        item = self.selected()
        if item:
            self.ink_to = accent_ink(item.accent())
            if first or self.cur is None:
                self.ink = self.ink_from = self.ink_to
        self.sync_scene(first)
        self.relayout()
        self.update()

    def request_scene(self, item, m=None, dpr=None):
        m, dpr = m or self.m, dpr or self.dpr
        mode, path, _ = self.art_of.get(item.slug) or self.look_up(item)
        return self.art.scene(item.slug, item.title(), item.accent(), mode, path, item.focus(), m, dpr,
                              list(lay.top_bar(m).values()))

    def look_up(self, item):
        cover = self.c.cover_file(item)
        return model.hero_mode(item, cover), item.hero() or cover, cover

    def warm_neighbours(self):
        n = len(self.items)
        for d in (1, -1):
            if n > 1:
                item = self.items[(self.index() + d) % n]
                mode, path, _ = self.art_of[item.slug]
                self.art.warm(item.slug, item.title(), item.accent(), mode, path, item.focus(), self.m, self.dpr,
                              list(lay.top_bar(self.m).values()))

    def sync_scene(self, first=False, ms=240):
        item = self.selected()
        if item is None:
            self.cur = self.art.plate_scene("empty", "", ASH, self.m, self.dpr)
            self.prev, self.blend = None, 1.0
            return
        new = self.request_scene(item)
        if new is None or new is self.cur:  # not even the plate is built yet: the old picture stays
            return
        old, self.cur = self.cur, new
        if first or old is None or self.start_ms is not None:
            self.prev, self.blend = None, 1.0
            return
        self.prev, self.blend = old, 0.0
        self.anim.go("blend", 0.0, 1.0, ms, self.set_blend, "out", "fade", done=self.blend_done)

    def set_blend(self, v):
        self.blend = v

    def blend_done(self):
        self.prev, self.blend = None, 1.0

    def on_art(self):
        """A picture finished: fade it in over the plate (240 ms)."""
        self.sync_scene(ms=240)
        self.warm_neighbours()
        if not self.liner_pending:  # not while the liner is changing over: it swaps when its fade-out ends
            self.relayout()
        self.update()

    # ---------------------------------------------------------------- selection
    def select(self, slug, animate=True):
        if slug == self.slug or slug not in self.views:
            return
        now = self.anim.clock()
        fast = now - self.last_change < 0.2
        self.last_change = now
        self.liner_pending = not (fast or self.start_ms is not None) and self.anim.duration(90, "fade") > 0
        old, self.slug = self.slug, slug
        item = self.selected()
        self.ink_from = QColor(self.ink)
        self.ink_to = accent_ink(item.accent())
        self.anim.go("ink", 0.0, 1.0, 320, self.set_ink, "out", "fade")
        self.sync_scene(ms=320)
        # the rail follows
        n = len(self.items)
        target = rail_scroll(self.m, n + 1, self.index(), self.scroll)
        self.anim.go("scroll", self.scroll, target, 260, self.set_scroll, "out", "move")
        for s in (old, slug):
            if s is not None:
                v = self.lift.get(s, 0.0)
                self.anim.go(("lift", s), v, 1.0 if s == slug else 0.0, 140, lambda x, s=s: self.lift.__setitem__(s, x),
                             "out", "move")
        self.on_add_tile = False
        if fast or self.start_ms is not None:
            self.liner_mix, self.liner_rise = 1.0, 0.0
            self.relayout()
        else:
            self.anim.go("liner", 1.0, 0.0, 90, self.set_liner_mix, "linear", "fade", done=self.liner_swap)
        self.warm_neighbours()
        self.update()

    def set_ink(self, t):
        self.ink = mix(self.ink_from, self.ink_to, t)

    def set_scroll(self, v):
        self.scroll = v

    def set_liner_mix(self, v):
        self.liner_mix = v
        self.apply_liner()  # the real buttons follow the liner's fade

    liner_pending = False  # a change of game is fading the old liner out; the new one is not laid out yet

    def set_liner_rise(self, v):
        self.liner_rise = v
        self.apply_liner()

    def liner_swap(self):
        self.liner_pending = False
        self.relayout()
        self.liner_rise = 1.0
        self.anim.go("rise", 1.0, 0.0, 180, self.set_liner_rise, "out", "move")
        self.anim.go("liner", 0.0, 1.0, 180, self.set_liner_mix, "out", "fade")

    def step(self, d):
        if len(self.items) < 2:
            return
        n = len(self.items)
        i = max(0, min(n - 1, self.index() + d))
        self.select(self.items[i].slug)

    # ---------------------------------------------------------------- layout
    def content(self, m=None):
        """What is shown, as plain data, for a window of metrics `m` (the window's own by default)."""
        m = m or self.m
        c = self.c
        notice = ""
        try_again = False
        if c.notice:
            notice, try_again = NOTICE, True
        elif self.flash_text:
            notice = self.flash_text
        item = self.selected()
        if item is None:
            return Content(empty=True, notice=notice, try_again=try_again, checking=c.checking)
        view = self.views[item.slug]
        teaches = item.game.teaches if item.game else ""
        kicker, line = model.split_teaches(teaches) if teaches else ("", "Added from a folder on this computer.")
        n = len(self.items)
        return Content(
            kicker=kicker, title=item.title(), teaches=line, view=view,
            note=item.note() if self.source_checkout and item.game and item.game.note else "",
            buttons=lay.buttons_for(view, m.narrow), tiles=tuple((i.slug, i.title()) for i in self.items),
            selected=self.index(), library_label=f"Library · {n} game{'s' if n != 1 else ''}",
            notice=notice, try_again=try_again, checking=c.checking, scroll=self.scroll,
            mode=self.art_of[item.slug][0])

    def relayout(self):
        m = self.m
        self.content_ = content = self.content()
        self.lay = L = compute_layout(m, content)
        if not content.empty:
            self.scroll_rest = L.scroll
            if self.anim.value_done("scroll") and abs(self.scroll - L.scroll) > 0.5 and not self.sizing:
                self.scroll = L.scroll
        else:
            self.scroll = 0.0
        self.place_buttons(content, L)
        self.update()

    sizing = False
    scroll_rest = 0.0

    def place_buttons(self, content, L):
        m = self.m
        keys = {k: v for k, v in L.controls.items()}
        labels = {r.control: r for r in L.recs if r.control}
        view = content.view
        for key, b in self.buttons.items():
            if key not in keys:
                b.hide()
                continue
            rec = labels.get(key)
            if key == "primary":
                kind = {"fill": "fill", "outline": "outline", "track": "track"}[view.primary_kind]
                role, px, text = "primary", m.tx(18), view.primary
                b.fraction = view.fraction if kind == "track" else None
                b.setEnabled(view.primary_enabled or kind == "track")
                if kind == "track":
                    self.drive_track(b, view)
                else:
                    self.anim.cancel("indeterminate")
            elif key == "check":
                if content.empty:
                    kind, role, px, text = "bone", "primary", m.tx(18), "Check for updates"
                else:
                    kind, role, px = "text", "button", m.tx(16)
                    text = "Checking" + "." * (self.dots % 4) if content.checking and self.motion == "full" else \
                        "Checking..." if content.checking else "Check for updates"
                b.setEnabled(True)
            elif key == "add":
                kind, role, px, text = ("secondary", "button", m.tx(16), "Add game") if content.empty else \
                    ("text", "button", m.tx(16), "Add game")
                b.setEnabled(True)
            elif key == "try":
                kind, role, px, text = "text", "header", m.tx(14), "Try again"
                b.setEnabled(True)
            else:
                kind = "outline" if key == "update" else "secondary"
                role, px, text = "button", m.tx(16), rec.text if rec else key
                b.setEnabled(True)
                if key == "more":
                    text = "More"
            b.set_look(kind, role, px, text)
            r = QRect(L.controls[key])
            self.set_button_geometry(b, key, r)
            b.show()
        self.apply_liner()
        if self.start_ms is None and not self.modal and self.focusWidget() is None or \
                (self.focusWidget() is not None and not self.focusWidget().isVisible()):
            self.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_button_geometry(self, b, key, r):
        if key == "primary" and b.isVisible() and b.width() != r.width() and self.motion != "off" and b.width() > 0:
            old = b.geometry()
            self.anim.go("pw", float(old.width()), float(r.width()), 160,
                         lambda w, b=b, r=r: self.set_primary_width(b, r, w), "out", "move")
        else:
            b.setGeometry(r)

    pw_shift = 0.0  # how far the buttons right of the primary still are from where the layout puts them

    def set_primary_width(self, b, r, w):
        """One step of the primary's change of width: its neighbours slide with its right edge."""
        self.pw_shift = w - r.width()
        b.setGeometry(r.x(), r.y(), round(w), r.height())
        self.apply_liner()

    def drive_track(self, b, view):
        if view.fraction is not None:
            self.anim.cancel("indeterminate")
            self.anim.go("bar", b.shown, view.fraction, 200, lambda v: setattr(b, "shown", v), "linear", "fade")
        elif self.motion == "full":
            def run(now):
                b.phase = (now % 1.4) / 1.4
                return b.isVisible() and b.kind == "track" and b.fraction is None
            self.anim.loop("indeterminate", run)
        else:
            b.phase = 0.5

    def apply_liner(self):
        """The liner's fade and rise, on the real buttons too."""
        L = self.lay
        if not L:
            return
        for key, rect in L.controls.items():
            b = self.buttons[key]
            if key in ACTION_ROW:
                grp = 4
                a, dy = self.line_alpha[grp] * self.liner_mix, self.line_dy[grp] + self.liner_rise * 10 * self.m.s
                b.alpha = a
                if not (key == "primary" and self.anim.items.get("pw")):
                    shift = self.pw_shift if key != "primary" and self.anim.items.get("pw") else 0.0
                    b.move(round(rect.x() + shift), round(rect.y() + dy))
            else:  # the top bar and the notice come in with the rail
                b.alpha = self.rail_alpha

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.m = metrics(self.width(), self.height())
        self.sizing = True
        self.resize_timer.start()
        self.sync_scene_size()
        self.relayout()
        self.drawer.setFixedHeight(self.height())
        self.place_drawer()
        self.sizing = False

    def sync_scene_size(self):
        """A new window size: the plate is there at once, the picture follows in 120 ms."""
        item = self.selected()
        if item is None:
            self.cur = self.art.plate_scene("empty", "", ASH, self.m, self.dpr)
            return
        mode, path, _ = self.art_of[item.slug]
        if mode == "plate" or not path:
            self.cur = self.request_scene(item) or self.cur

    def after_resize(self):
        self.sync_scene(ms=240)
        self.relayout()
        self.update()
        if self.cur is None or self.cur.size != (self.m.w, self.m.h):
            pass

    # ---------------------------------------------------------------- start-up
    def showEvent(self, event):
        super().showEvent(event)
        if self.pending_startup and self.items:
            self.begin_startup()
        if self.focusWidget() is None:
            self.setFocus(Qt.FocusReason.OtherFocusReason)

    def begin_startup(self):
        self.pending_startup = False
        if self.motion == "off":
            return
        if self.motion == "reduced":
            self.fade_in = 0.0
            self.anim.go("open", 0.0, 1.0, 150, lambda v: setattr(self, "fade_in", v), "linear", "fade")
            return
        t0 = self.anim.clock()
        self.start_ms = 0

        def run(now):
            self.start_ms = (now - t0) * 1000
            if self.start_ms >= STARTUP_MS:
                self.start_ms = None
                self.relayout()
                self.setFocus(Qt.FocusReason.OtherFocusReason)
                return False
            self.apply_startup()
            return True
        self.anim.loop("startup", run)
        self.apply_startup()

    def set_startup_time(self, ms):
        """Show the start-up sequence `ms` in, standing still: for the screenshots and the tests."""
        self.pending_startup = False
        self.anim.cancel("startup")
        self.start_ms = None if ms is None else float(ms)
        self.apply_startup()
        self.update()

    def apply_startup(self):
        t = self.start_ms
        if t is None:
            self.line_alpha, self.line_dy = [1.0] * 5, [0.0] * 5
            self.rail_alpha, self.rail_dy = 1.0, 0.0
            self.hero_alpha = 1.0
        else:
            ph = startup_phase(t)
            self.line_alpha = list(ph["liner"])
            self.line_dy = [12 * self.m.s * (1 - a) for a in ph["liner"]]
            self.rail_alpha, self.rail_dy = ph["rail"], 24 * self.m.s * (1 - ph["rail"])
            self.hero_alpha = ph["hero"]
        self.apply_liner()
        self.update()

    def skip_startup(self):
        if self.start_ms is not None:
            self.anim.cancel("startup")
            self.start_ms = None
            self.apply_startup()
            self.relayout()
            return True
        return False

    # ---------------------------------------------------------------- painting
    def wordmark(self, w, h):
        key = (w, h, self.dpr)
        if key not in self.wm_cache:
            img = QImage(round(w * self.dpr), round(h * self.dpr), QImage.Format.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(self.dpr)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            QSvgRenderer(str(LOGO_SVG)).render(p, QRectF(0, 0, w, h))
            p.end()
            self.wm_cache = {k: v for k, v in list(self.wm_cache.items())[-3:]}
            self.wm_cache[key] = QPixmap.fromImage(img)
        return self.wm_cache[key]

    def paintEvent(self, event):
        t0 = time.perf_counter()
        if self.record_paints:
            self.paints.append(event.rect())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.fillRect(self.rect(), QColor("#000000"))
        m, L = self.m, self.lay
        if L is None:
            p.end()
            return
        empty = self.content_.empty
        self.paint_scene(p)
        self.paint_wordmark(p, empty)
        if not empty:
            self.paint_liner(p)
            self.paint_rail(p)
        else:
            self.paint_recs(p, [r for r in L.recs if r.group == "static"], 1.0, 0.0)
        self.paint_top(p)
        if self.drawer_t > 0:
            p.fillRect(self.rect(), rgba("#000000", 0.40 * self.drawer_t))
        self.paint_ring(p)
        if self.fade_in < 1:
            p.fillRect(self.rect(), rgba("#000000", 1 - self.fade_in))
        p.end()
        ms = (time.perf_counter() - t0) * 1000
        if not self.anim.idle:
            self.paint_times.append(ms)
            self.adapt()
        if self.frame_log is not None:
            self.frame_log.append((t0, ms, not self.anim.idle))

    def adapt(self):
        """Slow paints (median over 30 frames above 10 ms): 30 Hz and no parallax for the session."""
        if len(self.paint_times) == 30 and not self.low_rate:
            ordered = sorted(self.paint_times)
            if ordered[15] > 10:
                self.low_rate = True
                self.anim.set_rate(30)

    def parallax_on(self):
        phys = self.width() * self.height() * self.dpr ** 2
        return self.motion == "full" and not self.low_rate and phys <= OS_BIG

    def paint_scene(self, p):
        """Layer A (moving a little), layer B (still) and the framed print, for the picture we are
        leaving (while one is) and the one we are arriving at."""
        m = self.m
        fading = self.prev is not None
        layers = [(self.prev, 1.0 - self.blend), (self.cur, self.blend)] if fading else [(self.cur, 1.0)]
        base = self.hero_alpha if self.start_ms is not None else 1.0
        dx, dy = self.parallax
        for k, (sc, a) in enumerate(layers):  # A: the first is opaque, the next fades in over it
            if sc is None or sc.a.isNull():
                continue
            p.setOpacity(base if k == 0 else base * a)
            if sc.size == (m.w, m.h):
                p.drawPixmap(QPointF(-sc.pad[0] + dx, -sc.pad[1] + dy), sc.a)
            else:  # while the window is being resized: the old picture, stretched
                p.drawPixmap(QRectF(0, 0, m.w, m.h), sc.a, QRectF(sc.a.rect()))
        for sc, a in layers:  # B and the print: each at its own share
            if sc is None:
                continue
            p.setOpacity(base * a)
            if not sc.b.isNull():
                if sc.size == (m.w, m.h):
                    p.drawPixmap(0, 0, sc.b)
                else:
                    p.drawPixmap(QRectF(0, 0, m.w, m.h), sc.b, QRectF(sc.b.rect()))
            if sc.print is not None and not m.narrow and sc.size == (m.w, m.h):
                ox, oy = (dx * PRINT_PARALLAX[0] / PARALLAX[0], dy * PRINT_PARALLAX[1] / PARALLAX[1]) \
                    if self.parallax_on() else (0, 0)
                p.drawPixmap(QPointF(sc.print_rect.x() + ox, sc.print_rect.y() + oy), sc.print)
        p.setOpacity(1.0)

    def paint_wordmark(self, p, empty):
        m, L = self.m, self.lay
        small = L.rects["wordmark"]
        if empty:
            r = L.rects["wordmark_empty"]
            if self.start_ms is not None:
                clip = ease(QEasingCurve.Type.OutCubic, span(self.start_ms, 0, 520))
                self.draw_clipped(p, r, clip)
            else:
                p.drawPixmap(QPointF(r.x(), r.y()), self.wordmark(round(r.width()), round(r.height())))
            return
        if self.start_ms is None:
            p.drawPixmap(QPointF(small.x(), small.y()), self.wordmark(round(small.width()), round(small.height())))
            return
        t = self.start_ms
        ph = startup_phase(t)
        big_w = 420 * m.s
        big = QRectF((m.w - big_w) / 2, (m.h - big_w * 440 / 1200) / 2, big_w, big_w * 440 / 1200)
        k = ph["move"]
        r = QRectF(big.x() + (small.x() - big.x()) * k, big.y() + (small.y() - big.y()) * k,
                   big.width() + (small.width() - big.width()) * k, big.height() + (small.height() - big.height()) * k)
        if k <= 0:
            self.draw_clipped(p, r, ph["reveal"])
        else:
            pix = self.wordmark(round(big.width()), round(big.height()))
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(r, pix, QRectF(pix.rect()))

    def draw_clipped(self, p, r, reveal):
        """The wordmark cut into the black: a clip that opens from the centre line outward."""
        w = r.width() * reveal
        p.save()
        p.setClipRect(QRectF(r.center().x() - w / 2, r.y() - 1, w, r.height() + 2))
        p.drawPixmap(QPointF(r.x(), r.y()), self.wordmark(round(r.width()), round(r.height())))
        p.restore()

    def rec_color(self, rec):
        return {"bone": QColor(BONE), "ash": QColor(ASH), "ink": QColor(self.ink), "black": QColor("#000000"),
                "fault": QColor(FAULT)}[rec.color]

    def paint_recs(self, p, recs, alpha, dy, dx=0.0):
        m = self.m
        for rec in recs:
            if rec.control:
                continue  # a button paints its own label
            c = self.rec_color(rec)
            c.setAlphaF(c.alphaF() * alpha)
            p.setFont(role_font(rec.role, m, rec.px))
            p.setPen(c)
            r = rec.rect.translated(dx, dy)
            if rec.kind == "title":
                p.drawText(QPointF(r.x(), self.lay.rects["title_baseline"] + dy), rec.text)
                continue
            lines = rec.text.split("\n")
            lh = r.height() / len(lines)
            for i, line in enumerate(lines):
                p.drawText(QRectF(r.x(), r.y() + i * lh, r.width() + 4, lh),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)

    def liner_alpha(self, group):
        return self.line_alpha[group] * self.liner_mix

    def liner_dy(self, group):
        return self.line_dy[group] + self.liner_rise * 10 * self.m.s

    def paint_liner(self, p):
        L, m = self.lay, self.m
        view = self.content_.view
        groups = {"liner0": 0, "liner1": 1, "liner2": 2, "liner3": 3}
        for name, g in groups.items():
            recs = [r for r in L.recs if r.group == name]
            self.paint_recs(p, recs, self.liner_alpha(g), self.liner_dy(g))
        a0, d0 = self.liner_alpha(0), self.liner_dy(0)
        rule = L.rects["rule"]
        c = QColor(self.ink)
        c.setAlphaF(a0)
        p.fillRect(rule.translated(0, d0), c)
        # the status glyph and, for a failure, the 2 px fault rule drawn left to right
        a3, d3 = self.liner_alpha(3), self.liner_dy(3)
        g = L.rects["glyph"].translated(0, d3)
        alpha = a3
        if view.glyph == "pip_pulse":
            alpha *= self.pulse
        colour = QColor(FAULT) if view.glyph == "triangle" else QColor(self.ink) if view.glyph != "ring" else QColor(BONE)
        if view.glyph:
            glyphs.draw(p, view.glyph, g, colour, alpha)
        if view.state == "error":
            s = L.rects["status"]
            w = m.column * self.fault_t
            p.fillRect(QRectF(m.margin, s.top() - m.px(6) + d3, w, 2), rgba(FAULT, a3))

    def tile_rect(self, i):
        """Tile i where it is now: the rail's scroll, the lift of the selected one."""
        r = QRectF(self.lay.tiles[i])
        r.translate(self.lay.scroll - self.scroll, 0)
        if i < len(self.items):
            r.translate(0, -LIFT * self.m.s * self.lift.get(self.items[i].slug, 0.0))
        return r.translated(0, self.rail_dy)

    def paint_rail(self, p):
        """The tiles run off both window edges and fade out over the outer part of the side margin. The
        middle is painted straight onto the window; each edge zone that a tile reaches into is painted
        in a small image of its own, faded, and laid over (a whole-width band cost too much per frame).
        A title that is not whole is not drawn."""
        m, L = self.m, self.lay
        ra = self.rail_alpha
        dx = L.scroll - self.scroll
        lo, hi = lay.rail_band(m)
        top = max(0, round(L.rects["tile_top"] - LIFT * m.s - 8))
        rects = [self.tile_rect(i) for i in range(len(self.items) + 1)]

        def tiles(q):
            q.setOpacity(ra)
            for i, item in enumerate(self.items):
                self.paint_tile(q, i, item, ra)
            self.paint_add_tile(q, len(self.items), ra)
            q.setOpacity(1.0)

        p.save()
        p.setClipRect(QRectF(lo, 0, hi - lo, m.h))
        tiles(p)
        p.restore()
        for x0, x1, fade_in in ((0.0, lo, True), (hi, float(m.w), False)):
            if not any(r.right() > x0 and r.left() < x1 for r in rects):
                continue
            band = QImage(round((x1 - x0) * self.dpr), round((m.h - top) * self.dpr), QImage.Format.Format_ARGB32_Premultiplied)
            band.setDevicePixelRatio(self.dpr)
            band.fill(Qt.GlobalColor.transparent)
            b = QPainter(band)
            b.translate(-x0, -top)
            tiles(b)
            b.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            fade = QLinearGradient(x0, 0, x1, 0)
            fade.setColorAt(0.0, QColor(0, 0, 0, 0 if fade_in else 255))
            fade.setColorAt(1.0, QColor(0, 0, 0, 255 if fade_in else 0))
            b.fillRect(QRectF(x0, top, x1 - x0, m.h - top), fade)
            b.end()
            p.drawImage(QPointF(x0, top), band)
        for rec in L.recs:
            if rec.group == "rail" and rec.kind in ("rail", "rail_peek"):
                a = lay.rail_title_alpha(m, rec.rect.translated(dx, 0))
                if a > 0:
                    self.paint_recs(p, [rec], ra * a, self.rail_dy, dx)
        for rec in L.recs:  # the header and the notice stand still
            if rec.group == "rail" and rec.kind not in ("rail", "rail_peek") and not rec.control:
                self.paint_recs(p, [rec], ra, self.rail_dy)
        hl = L.rects.get("hairline")
        if hl:
            p.fillRect(hl.translated(0, self.rail_dy), rgba(BONE, 0.18 * ra))

    def tile_light(self, path, pix, point, tw, th):
        """The mean luminance of a tile's picture, worked out once per picture and size."""
        key = (path, tw, th, self.dpr, point if point == "whole" else tuple(point))
        if key not in self.tile_lights:
            self.tile_lights[key] = scenes.mean_luminance(pix.toImage())
        return self.tile_lights[key]

    def paint_tile(self, p, i, item, ra):
        m = self.m
        r = self.tile_rect(i)
        if r.right() < -4 or r.left() > m.w + 4:
            return
        slug = item.slug
        view = self.views[slug]
        sel = slug == self.slug
        lift = self.lift.get(slug, 1.0 if sel else 0.0)
        tw, th = m.tile
        path = self.art_of[slug][1]
        pix = self.art.thumb(path, tw, th, self.dpr, item.thumb()) if path else self.art.plate_thumb(
            slug, item.title(), item.accent(), tw, th, self.dpr)
        if pix is None:
            pix = self.art.plate_thumb(slug, item.title(), item.accent(), tw, th, self.dpr)
        p.drawPixmap(r.topLeft(), pix)
        hover = self.hover_dark.get(slug, 0.0)
        dark = model.tile_dark(view.dim, self.tile_light(path, pix, item.thumb(), tw, th)) * (1 - lift)
        dark = dark + (0.10 - dark) * hover if hover and not sel else dark
        p.fillRect(r, rgba("#000000", dark))
        running = view.state == "running"
        breathe = self.pulse if running else 1.0
        p.setBrush(Qt.BrushStyle.NoBrush)  # the last tile's glyph disc left its brush: it would fill this tile
        if sel:
            c = QColor(accent_ink(item.accent()) if slug != self.slug else self.ink)
            c.setAlphaF(breathe)
            pen = QPen(c)
            pen.setWidth(2)
            p.setPen(pen)
            p.drawRect(r.adjusted(1, 1, -1, -1))
        else:
            if running:
                c = accent_ink(item.accent())
                c.setAlphaF(breathe)
            else:
                c = rgba(BONE, 0.18 + (0.45 - 0.18) * hover)
            p.setPen(c)
            p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        if view.rail == "progress":
            f = view.fraction
            c = accent_ink(item.accent())
            w = r.width() * (f if f is not None else 0.25)
            x = r.left() if f is not None else r.left() + (r.width() * 0.75) * ((time.monotonic() % 1.4) / 1.4)
            p.fillRect(QRectF(x, r.bottom() - 3, w, 3), c)
        elif view.rail:
            d = 26 * m.s
            disc = QRectF(r.right() - d - 6, r.top() + 6, d, d)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(rgba("#000000", 0.70))
            p.drawEllipse(disc)
            kind = {"running": "pip_pulse"}.get(view.rail, view.rail)
            colour = {"down": QColor(BONE), "dash": QColor(ASH), "up": accent_ink(item.accent()),
                      "triangle": QColor(FAULT), "running": accent_ink(item.accent())}[view.rail]
            glyphs.draw(p, kind, disc.adjusted(4 * m.s, 4 * m.s, -4 * m.s, -4 * m.s), colour,
                        breathe if running else 1.0)

    def paint_add_tile(self, p, i, ra):
        r = self.tile_rect(i)
        if r.left() > self.m.w:
            return
        pen = QPen(rgba(BONE, 0.30))
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        glyphs.draw(p, "plus", QRectF(r.center().x() - 12, r.center().y() - 12, 24, 24), QColor(ASH))

    def paint_top(self, p):
        """The top bar's labels are the buttons' own; only the wordmark's area needs nothing more."""
        pass

    def focus_rect(self):
        w = QApplication.focusWidget()
        if self.modal or w is None:
            return None, False
        if w is self and self.lay and not self.content_.empty:
            i = len(self.items) if self.on_add_tile else self.index()
            return self.tile_rect(i), False
        if isinstance(w, StageButton) and w.isVisible():
            return QRectF(w.geometry()), w.kind in ("fill", "bone")
        return None, False

    def paint_ring(self, p):
        if not self.ring_visible or self.drawer_t > 0.01:
            return
        r, on_fill = self.focus_rect()
        if r is None:
            return
        ring = QColor(BONE) if on_fill else QColor(self.ink)
        ring.setAlphaF(self.ring_alpha)
        black = rgba("#000000", self.ring_alpha)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(black, 1))
        p.drawRect(r.adjusted(-1.5, -1.5, 1.5, 1.5))
        p.setPen(QPen(ring, 2))
        p.drawRect(r.adjusted(-4, -4, 4, 4))

    # ---------------------------------------------------------------- pointer
    def pointer_moved(self, pos=None):
        if self.ring_visible:
            self.ring_visible = False
            self.update()

    def mouseMoveEvent(self, event):
        self.pointer_moved()
        pos = event.position()
        if self.lay and not self.content_.empty:
            hit = self.tile_at(pos)
            slug = self.items[hit].slug if hit is not None and hit < len(self.items) else None
            if slug != self.hover_tile:
                old, self.hover_tile = self.hover_tile, slug
                for s, to in ((old, 0.0), (slug, 1.0)):
                    if s is not None:
                        self.anim.go(("hover", s), self.hover_dark.get(s, 0.0), to, 120,
                                     lambda v, s=s: self.hover_dark.__setitem__(s, v), "linear", "fade")
                self.setCursor(Qt.CursorShape.PointingHandCursor if hit is not None else Qt.CursorShape.ArrowCursor)
        if self.parallax_on() and self.start_ms is None:
            self.parallax_target = [-(pos.x() / self.width() - 0.5) * 2 * PARALLAX[0],
                                    -(pos.y() / self.height() - 0.5) * 2 * PARALLAX[1]]
            self.anim.loop("parallax", self.follow_pointer)
        super().mouseMoveEvent(event)

    def follow_pointer(self, now):
        """Eased toward the target by 12 % of what is left each frame; still when under a quarter pixel."""
        done = True
        for i in (0, 1):
            left = self.parallax_target[i] - self.parallax[i]
            if abs(left) < 0.25:
                self.parallax[i] = self.parallax_target[i]
            else:
                self.parallax[i] += left * 0.12
                done = False
        return not done

    def leaveEvent(self, event):
        if self.hover_tile:
            self.anim.go(("hover", self.hover_tile), self.hover_dark.get(self.hover_tile, 0.0), 0.0, 120,
                         lambda v, s=self.hover_tile: self.hover_dark.__setitem__(s, v), "linear", "fade")
            self.hover_tile = None
        self.parallax_target = [0.0, 0.0]
        if self.parallax_on():
            self.anim.loop("parallax", self.follow_pointer)
        super().leaveEvent(event)

    def tile_at(self, pos):
        if not self.lay or self.content_.empty:
            return None
        for i in range(len(self.lay.tiles)):
            if self.tile_rect(i).contains(pos):
                return i
        return None

    def mousePressEvent(self, event):
        if self.skip_startup():
            return
        self.pointer_moved()
        hit = self.tile_at(event.position())
        if hit is not None and event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            if hit >= len(self.items):
                self.on_add_tile = True
                self.open_drawer()
            else:
                self.select(self.items[hit].slug)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        hit = self.tile_at(event.position())
        if hit is not None and hit < len(self.items):
            self.select(self.items[hit].slug)
            self.act("primary")

    def wheelEvent(self, event):
        if self.lay and not self.content_.empty and self.tile_at_rail(event.position()):
            d = event.angleDelta().y()
            if d:
                self.step(-1 if d > 0 else 1)
            event.accept()
        else:
            super().wheelEvent(event)

    def tile_at_rail(self, pos):
        top = self.lay.rects.get("tile_top", self.height())
        return pos.y() >= top - self.m.px(40)

    def event(self, ev):
        if ev.type() == QEvent.Type.ToolTip and self.c.notice and self.lay:
            rec = next((r for r in self.lay.recs if r.kind == "notice"), None)
            if rec and rec.rect.adjusted(-8, -6, 8, 6).contains(QPointF(ev.pos())):
                QToolTip.showText(ev.globalPos(), self.c.notice, self)
                return True
        return super().event(ev)

    # ---------------------------------------------------------------- keys and focus
    def focus_moved(self, widget, reason):
        keyboard = reason in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                              Qt.FocusReason.ShortcutFocusReason, Qt.FocusReason.OtherFocusReason)
        if keyboard != self.ring_visible and widget is not None:
            self.ring_visible = keyboard
        self.ring_alpha = 0.0 if keyboard else 1.0
        if keyboard:
            self.anim.go("ring", 0.0, 1.0, 90, lambda v: setattr(self, "ring_alpha", v), "linear", "fade")
        self.update()

    def focusInEvent(self, event):
        self.focus_moved(self, event.reason())
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.update()
        super().focusOutEvent(event)

    def visible_row(self, names):
        return [self.buttons[k] for k in names if self.buttons[k].isVisible() and self.buttons[k].isEnabled()
                or (k in names and self.buttons[k].isVisible() and k == "primary")]

    def nav(self, widget, key):
        """Arrow keys between buttons: Left and Right along a row, Up and Down between the rows."""
        empty = self.content_ and self.content_.empty
        top = self.visible_row(TOP_ROW) if not empty else []
        actions = self.visible_row(ACTION_ROW) if not empty else self.visible_row(("check", "add"))
        rows = [top, actions] if not empty else [actions]
        row = next((r for r in rows if widget in r), None)
        if row is None:
            return
        i = row.index(widget)
        target = None
        if key == Qt.Key.Key_Left:
            target = row[i - 1] if i > 0 else None
        elif key == Qt.Key.Key_Right:
            target = row[i + 1] if i + 1 < len(row) else None
        elif key == Qt.Key.Key_Up:
            r = rows.index(row)
            target = rows[r - 1][0] if r > 0 and rows[r - 1] else None
        elif key == Qt.Key.Key_Down:
            r = rows.index(row)
            if r + 1 < len(rows) and rows[r + 1]:
                target = rows[r + 1][0]
            elif not empty:
                self.on_add_tile = False
                self.setFocus(Qt.FocusReason.ShortcutFocusReason)
                return
        if target:
            target.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def keyPressEvent(self, event):
        key = event.key()
        if self.skip_startup():
            event.accept()
            return
        self.ring_visible = True
        empty = self.content_ and self.content_.empty
        n = len(self.items)
        handled = True
        if key == Qt.Key.Key_Escape:
            self.setFocus(Qt.FocusReason.ShortcutFocusReason)
        elif key == Qt.Key.Key_F5:
            self.act("check")
        elif key == Qt.Key.Key_F2:
            self.open_launch_options()
        elif key == Qt.Key.Key_F3:
            self.open_assistant()
        elif key == Qt.Key.Key_Menu:
            self.open_more()
        elif key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.step(-1 if key == Qt.Key.Key_PageUp else 1)
        elif empty:
            handled = False
        elif key == Qt.Key.Key_Left:
            if self.on_add_tile:
                self.on_add_tile = False
            else:
                self.step(-1)
        elif key == Qt.Key.Key_Right:
            if self.index() == n - 1 and not self.on_add_tile:
                self.on_add_tile = True
                self.scroll_to_add()
            else:
                self.step(1)
        elif key == Qt.Key.Key_Home:
            self.on_add_tile = False
            self.select(self.items[0].slug)
        elif key == Qt.Key.Key_End:
            self.on_add_tile = False
            self.select(self.items[-1].slug)
        elif key == Qt.Key.Key_Up and self.focusWidget() is self:
            first = next(iter(self.visible_row(ACTION_ROW)), None) or next(iter(self.visible_row(TOP_ROW)), None)
            if first:
                first.setFocus(Qt.FocusReason.ShortcutFocusReason)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            if self.on_add_tile:
                self.open_drawer()
            else:
                self.act("primary")
        else:
            handled = False
        if handled:
            event.accept()
            self.update()
        else:
            super().keyPressEvent(event)

    def scroll_to_add(self):
        n = len(self.items)
        target = rail_scroll(self.m, n + 1, n, self.scroll)
        self.anim.go("scroll", self.scroll, target, 260, self.set_scroll, "out", "move")
        self.update()

    def label_change(self, button, text):
        """A new label on a button: the old one fades out as the new fades in (160 ms)."""
        if button.isVisible() and button.text() and self.motion != "off" and self.start_ms is None:
            button.old_text = button.text()
            button.mix = 0.0
            self.anim.go(("label", id(button)), 0.0, 1.0, 160, lambda v, b=button: setattr(b, "mix", v) or b.update(),
                         "out", "fade", done=lambda b=button: setattr(b, "old_text", ""))
        else:
            button.old_text, button.mix = "", 1.0
        button.setText(text)

    def hover_button(self, button, to):
        self.anim.go(("bh", id(button)), button.hover, to, 90, lambda v, b=button: setattr(b, "hover", v) or b.update(),
                     "linear", "fade")

    def finish_flash(self):
        b = self.buttons["primary"]
        self.anim.go("flash", 1.0, 0.0, 120, lambda v: setattr(b, "flash", v) or b.update(), "linear", "fade")

    # ---------------------------------------------------------------- actions
    def act(self, key):
        item = self.selected()
        slug = item.slug if item else None
        view = self.views.get(slug)
        c = self.c
        if key == "primary" and view:
            action = view.action
            if action == "install":
                c.install(slug)
            elif action == "play":
                c.start(slug)
            elif action == "stop":
                c.stop(slug)
            elif action == "locate":
                self.locate(slug)
        elif key == "update" and slug:
            c.install(slug)
        elif key == "log" and slug:
            self.open_log(slug)
        elif key == "folder" and slug:
            self.open_folder(slug)
        elif key == "more":
            self.open_more()
        elif key == "add":
            self.open_drawer()
        elif key in ("check", "try"):
            self.check_updates()

    def check_updates(self):
        if self.c.checking:
            return
        self.flash_text = ""
        self.flash_timer.stop()
        self.c.refresh()
        self.dots = 0
        if self.motion == "full":
            self.dot_timer.start()
        self.relayout()

    def dot_tick(self):
        if not self.c.checking:
            self.dot_timer.stop()
            return
        self.dots += 1
        self.buttons["check"].setText("Checking" + "." * (self.dots % 4))
        self.buttons["check"].update()

    def on_checked(self, ok, why):
        self.dot_timer.stop()
        if ok:
            self.flash_text = "Up to date"
            self.flash_timer.start()
        self.relayout()

    def clear_flash(self):
        self.flash_text = ""
        self.relayout()

    def open_log(self, slug):
        path = self.c.log_of(slug)
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_folder(self, slug):
        item = self.c.item(slug)
        if item and item.dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(item.dir()).resolve())))

    def locate(self, slug):
        folder = QFileDialog.getExistingDirectory(self, "The game's folder")
        if folder:
            self.c.relocate(slug, folder)

    def confirm(self, text):
        return QMessageBox.question(self, "Uninstall", text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def open_more(self):
        item = self.selected()
        if item is None:
            return
        entries = tuple(lay.more_items(self.views[item.slug], self.m.narrow))
        if item.game is not None or item.playable():
            entries += (("launch", "Launch options...  (F2)"),)
        entries += (("assistant", "Assistant...  (F3)"),)
        menu = QMenu(self)
        for action, label in entries:
            menu.addAction(label, lambda a=action: self.more_chosen(a))
        self.menu = menu
        anchor = self.buttons["more"] if self.buttons["more"].isVisible() else self
        pos = anchor.mapToGlobal(QPoint(0, anchor.height())) if anchor is not self else \
            self.mapToGlobal(QPoint(self.m.margin, self.height() // 2))
        menu.popup(pos)
        menu.setActiveAction(menu.actions()[0])

    def more_chosen(self, action):
        item = self.selected()
        if item is None:
            return
        slug = item.slug
        if action == "uninstall":
            if self.confirm(f"Remove {item.title()} and its files from this computer?"):
                self.c.uninstall(slug)
        elif action == "forget":
            self.c.forget(slug)
        elif action == "log":
            self.open_log(slug)
        elif action == "folder":
            self.open_folder(slug)
        elif action == "launch":
            self.open_launch_options()
        elif action == "assistant":
            self.open_assistant()

    def open_launch_options(self):
        item = self.selected()
        if item is not None:
            from .dialogs import LaunchDialog
            LaunchDialog(self.c, item.slug, self).exec()

    def open_assistant(self):
        from .dialogs import AssistantDialog
        self.assistant_dialog = AssistantDialog(self.c, self)
        self.assistant_dialog.show()

    # ---------------------------------------------------------------- the drawer
    def place_drawer(self):
        dw = round(440 * self.m.s)
        self.drawer.setFixedWidth(dw)
        self.drawer.setGeometry(round(self.width() - dw * self.drawer_t), 0, dw, self.height())

    def open_drawer(self):
        self.modal = True
        self.set_modal(True)
        self.drawer.reset()
        self.drawer.show()
        self.drawer.raise_()
        self.place_drawer()
        self.anim.go("drawer", self.drawer_t, 1.0, 220, self.set_drawer, "out", "move")
        self.drawer.folder.setFocus(Qt.FocusReason.OtherFocusReason)

    def close_drawer(self):
        self.anim.go("drawer", self.drawer_t, 0.0, 160, self.set_drawer, "in", "move", done=self.drawer_closed)

    def drawer_closed(self):
        self.drawer.hide()
        self.set_modal(False)
        self.modal = False
        (self.buttons["add"] if self.buttons["add"].isVisible() else self).setFocus(Qt.FocusReason.OtherFocusReason)

    def set_drawer(self, v):
        self.drawer_t = v
        self.place_drawer()

    def set_modal(self, on):
        """While the drawer is open nothing behind it takes focus."""
        for b in self.buttons.values():
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus if on else Qt.FocusPolicy.StrongFocus)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if on else Qt.FocusPolicy.StrongFocus)

    def drawer_submit(self):
        folder, title, command = self.drawer.values()
        record = self.c.add_manual(folder, title, command)
        self.close_drawer()
        self.select(record.slug)

    # ---------------------------------------------------------------- the running pulse
    def sync_pulse(self):
        running = any(v.state == "running" for v in self.views.values())
        if running and self.motion == "full":
            if not self.run_timer.isActive():
                self.run_timer.start()
        else:
            self.run_timer.stop()
            self.pulse = 1.0

    def run_tick(self):
        """10 Hz: the pip and the frame breathe, 60 % to 100 %; only their rectangles are repainted."""
        self.pulse = 0.8 + 0.2 * math.sin(2 * math.pi * (time.monotonic() % RUN_PERIOD) / RUN_PERIOD)
        if not self.lay or self.content_.empty:
            return
        for i, item in enumerate(self.items):
            if self.views[item.slug].state == "running":
                self.update(self.tile_rect(i).toAlignedRect().adjusted(-4, -4, 4, 4))
                if item.slug == self.slug:
                    self.update(self.lay.rects["glyph"].toAlignedRect().adjusted(-2, -2, 2, 2))
