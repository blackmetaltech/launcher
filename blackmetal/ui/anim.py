"""One clock for every animation of the window (DESIGN 5.1, 5.4): a single 16 ms timer that runs only
while something moves, so an idle window repaints nothing."""
import time

from PySide6.QtCore import QEasingCurve, QObject, Qt, QTimer

CURVES = {"out": QEasingCurve.Type.OutCubic, "inout": QEasingCurve.Type.InOutCubic,
          "linear": QEasingCurve.Type.Linear, "in": QEasingCurve.Type.InCubic}
REDUCED_FADE_MS = 150


class Animator(QObject):
    """Tweens a number from a to b and calls a setter with each value. `kind` says what the motion
    is: a `fade` (colour, opacity) or a `move` (a rise, a slide, a scroll). In reduced motion a fade
    lasts 150 ms at most and a move is a jump; with motion off everything is a jump."""

    def __init__(self, motion="full", frame=None, parent=None):
        super().__init__(parent)
        self.motion = motion
        self.frame = frame or (lambda: None)  # called after each step: the window repaints
        self.items = {}
        self.loops = {}  # key -> function(now) -> bool, run each tick until it returns False
        self.clock = time.monotonic
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)
        self.longest = 0  # the longest duration (ms) asked for since the last reset: what the tests look at
        self.steps = 0

    @property
    def idle(self):
        return not self.items and not self.loops

    def set_rate(self, hz):
        self.timer.setInterval(round(1000 / hz))

    def duration(self, ms, kind):
        if self.motion == "off":
            return 0
        if self.motion == "reduced":
            return 0 if kind == "move" else min(ms, REDUCED_FADE_MS)
        return ms

    def go(self, key, a, b, ms, setter, curve="out", kind="fade", delay=0, done=None):
        ms = self.duration(ms, kind)
        if ms <= 0:
            self.items.pop(key, None)
            setter(b)
            if done:
                done()
            self.frame()
            self._maybe_stop()
            return
        delay = delay if self.motion == "full" else 0
        self.longest = max(self.longest, ms)
        self.items[key] = (a, b, self.clock() + delay / 1000, ms / 1000, QEasingCurve(CURVES[curve]), setter, done)
        setter(a)
        if not self.timer.isActive():
            self.timer.start()

    def loop(self, key, fn):
        self.loops[key] = fn
        if not self.timer.isActive():
            self.timer.start()

    def cancel(self, key):
        self.items.pop(key, None)
        self.loops.pop(key, None)
        self._maybe_stop()

    def value_done(self, key):
        return key not in self.items

    def tick(self, now=None):
        now = self.clock() if now is None else now
        self.steps += 1
        finished = []
        for key, (a, b, t0, dur, curve, setter, done) in list(self.items.items()):
            t = (now - t0) / dur
            if t < 0:
                continue
            setter(a + (b - a) * curve.valueForProgress(min(1.0, t)))
            if t >= 1:
                finished.append((key, done))
        for key, done in finished:
            self.items.pop(key, None)
            if done:
                done()
        for key, fn in list(self.loops.items()):
            if not fn(now):
                self.loops.pop(key, None)
        self.frame()
        self._maybe_stop()

    def _maybe_stop(self):
        if self.idle:
            self.timer.stop()
