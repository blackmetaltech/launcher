"""`launcher.py --bench`: drives the start-up, twenty selection changes and a pointer sweep on Qt's
offscreen platform and says how long the paints took (DESIGN 9.2 check 7)."""
import os
import statistics
import sys
import tempfile

SIZES = ((1280, 800), (1920, 1080), (3840, 2160))
DROPPED_GAP_MS = 25


def measure(stage, app, steps=20):
    """The numbers for one window: paint time median and 95th percentile (ms), frames drawn while
    something moved, and dropped frames (more than 25 ms between two frames of one animation)."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    stage.frame_log = log = []
    stage.pending_startup = True
    stage.begin_startup()
    QTest.qWait(1300)
    items = [i.slug for i in stage.items]
    for k in range(steps):
        stage.select(items[(k * 3 + 1) % len(items)])
        QTest.qWait(120)
    QTest.qWait(400)
    w, h = stage.width(), stage.height()
    for k in range(60):
        QTest.mouseMove(stage, QPoint(int(w * (k % 30) / 30), int(h * ((k * 7) % 30) / 30)))
        QTest.qWait(16)
    QTest.qWait(300)
    stage.frame_log = None
    moving = [(t, ms) for t, ms, m in log if m]
    times = sorted(ms for _, ms in moving) or [0.0]
    # a gap above 25 ms inside one burst of motion; a longer silence is the bench waiting
    dropped = sum(1 for (a, _), (b, _) in zip(moving, moving[1:]) if DROPPED_GAP_MS < (b - a) * 1000 < 100)
    return {"frames": len(moving), "median_ms": statistics.median(times),
            "p95_ms": times[min(len(times) - 1, int(len(times) * 0.95))], "dropped": dropped,
            "low_rate": stage.low_rate}


def main(args):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    from ..app import Controller
    from . import art
    from .scene import Art
    from .window import QSS, Window
    art.load_fonts()
    app.setStyleSheet(QSS)
    ok = True
    for size in SIZES:
        controller = Controller(tempfile.mkdtemp(prefix="blackmetal-bench-"))
        controller.prepare()
        window = Window(controller, "full", Art())
        window.resize(*size)
        window.show()
        controller.changed.emit()
        window.stage.art.drain()
        app.processEvents()
        r = measure(window.stage, app)
        limit = 8.0 if size[0] < 3000 else 33.0
        passed = r["p95_ms"] <= limit and (r["dropped"] == 0 or size[0] >= 3000)
        ok = ok and passed
        print(f"{size[0]}x{size[1]}: {r['frames']} frames, paint median {r['median_ms']:.1f} ms, "
              f"p95 {r['p95_ms']:.1f} ms (limit {limit:g}), dropped {r['dropped']}"
              f"{', adaptive 30 Hz on' if r['low_rate'] else ''}: {'pass' if passed else 'FAIL'}")
        window.close()
    return 0 if ok else 1
