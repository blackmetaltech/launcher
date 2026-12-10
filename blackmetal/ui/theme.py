"""Colour, type and size rules of the launcher (DESIGN: sections 2.3, 3, 4, 5.4), with no widgets in
them, so that the rules can be tested on their own.

Black, bone, one spot colour: the selected game's accent, lifted until it can carry text."""
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QFontDatabase

NIGHT, BONE, ASH, RAISED, FAULT = "#000000", "#ece6da", "#a39e94", "#14120f", "#ff6b5e"
DISPLAY_FONT, BODY_FONT = "Cormorant Garamond", "Alegreya Sans"
FAMILIES = (DISPLAY_FONT, BODY_FONT)
MIN_TEXT_PX = 14
INK_CONTRAST = 6.0
TEXT_ON_PICTURE_MAX_L = 0.137  # 4.5 : 1 against bone


def rgba(hexa, alpha=1.0):
    c = QColor(hexa)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def luminance(colour):
    """Relative luminance, 0 (black) to 1 (white), of a colour (WCAG)."""
    c = QColor(colour)
    out = []
    for v in (c.redF(), c.greenF(), c.blueF()):
        out.append(v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast_on_black(colour):
    return (luminance(colour) + 0.05) / 0.05


_INK = {}


def accent_ink(accent):
    """The catalogue accent (a copy of the cached answer: colours are mutable)"""
    if accent not in _INK:
        _INK[accent] = _lift(accent)
    return QColor(_INK[accent])


def _lift(accent):
    """The catalogue accent with its HSL lightness raised in steps of 0.5 % until it is at least
    6.0 : 1 on black. It is the colour of every accent-coloured text, fill and ring."""
    c = QColor(accent)
    while contrast_on_black(c) < INK_CONTRAST:
        h, s, l, _ = c.getHslF()
        if l >= 1.0:
            break
        c = QColor.fromHslF(h, s, min(1.0, l + 0.005))
    return c


def mix(a, b, t):
    """Colour `a` to colour `b`, t from 0 to 1, in RGB."""
    a, b = QColor(a), QColor(b)
    f = lambda x, y: round(x + (y - x) * t)
    return QColor(f(a.red(), b.red()), f(a.green(), b.green()), f(a.blue(), b.blue()),
                  f(a.alpha(), b.alpha()))


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


@dataclass(frozen=True)
class Metrics:
    """Every size of the layout for a window of w x h: the 1280 x 800 values scaled by `s`
    (spacing and pictures) and `ts` (type, which never goes below the 1280 sizes)."""
    w: int
    h: int
    s: float
    ts: float
    narrow: bool
    margin: int
    wordmark: tuple
    column: int
    title_max: int
    primary: tuple
    secondary_h: int
    tile: tuple
    gap: int
    print_w: int

    def px(self, v):
        """A spacing from the 1280 design, scaled."""
        return round(v * self.s)

    def tx(self, v):
        """A text size from the 1280 design: never smaller."""
        return round(v * self.ts)


MIN_WINDOW = (720, 560)


def metrics(w, h):
    s = clamp(min(w / 1280, h / 800), 0.8, 1.5)
    ts = clamp(s, 1.0, 1.5)
    narrow = w < 960
    px = lambda v: round(v * s)
    if narrow:
        tile = (168, 94)
    else:  # 200 x 112 at 1280, 240 x 135 at 1920 (all seven in view), growing after that
        tw = 200 + (s - 1) / 0.35 * 40 if s <= 1.35 else 240 * s / 1.35
        tile = (round(tw), round(tw * 9 / 16))
    return Metrics(
        w=w, h=h, s=s, ts=ts, narrow=narrow,
        margin=24 if narrow else px(48),
        wordmark=(120, 44) if narrow else (int(142 * s), int(52 * s)),
        column=w - 48 if narrow else px(512),
        title_max=int(84 * ts) // 4 * 4, primary=(160, 48) if narrow else (px(200), px(52)),
        secondary_h=44 if narrow else math.ceil(44 * s), tile=tile,
        gap=12 if narrow else round(16 + (s - 1) / 0.35 * 4),
        print_w=round(w * 0.475))


def family(preferred):
    """The family to ask Qt for: the one named, or the default when it is not loaded."""
    return preferred if preferred in QFontDatabase.families() else ""


def font(preferred, px, weight=400, track=0.0, tabular=False):
    """A font by pixel size (never points), weight and tracking in em."""
    f = QFont(family(preferred))
    f.setPixelSize(max(1, round(px)))
    f.setWeight(QFont.Weight(weight))
    # Grey antialiasing only: where the system asks for LCD fringes (a Linux with fontconfig's rgba set)
    # the type over a picture gets coloured edges, and the stage's palette check sees them as off-palette.
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias)
    if track:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, px * track)
    if tabular:
        f.setFeature(QFont.Tag("tnum"), 1)
    return f


# The type roles of DESIGN section 4: (family, weight, px at 1280, tracking in em).
ROLES = {
    "title": (DISPLAY_FONT, 600, 84, 0.06),
    "plate": (DISPLAY_FONT, 600, 0, 0.02),
    "heading": (DISPLAY_FONT, 500, 36, 0.02),
    "kicker": (BODY_FONT, 700, 15, 0.12),
    "teaches": (BODY_FONT, 400, 19, 0.0),
    "status": (BODY_FONT, 500, 15, 0.0),
    "primary": (BODY_FONT, 700, 18, 0.04),
    "button": (BODY_FONT, 500, 16, 0.0),
    "rail": (BODY_FONT, 500, 15, 0.08),
    "rail_selected": (BODY_FONT, 700, 15, 0.08),
    "header": (BODY_FONT, 500, 14, 0.02),
}


_FONTS = {}


def role_font(role, m, px=None):
    fam, weight, base, track = ROLES[role]
    size = px if px is not None else m.tx(base)
    key = (role, size)
    if key not in _FONTS:
        _FONTS[key] = font(fam, size, weight, track, tabular=fam == BODY_FONT)
    return QFont(_FONTS[key])


# -- motion (DESIGN 5.4) ------------------------------------------------------------
MOTIONS = ("full", "reduced", "off")


def os_prefers_reduced_motion():
    """What the operating system says, or None when it cannot be asked. Qt 6.11's QStyleHints
    reports a colour scheme and nothing about animation, so the platform is asked directly. The
    Windows and macOS branches are written from their documentation and have not been run."""
    try:
        if sys.platform.startswith("win"):
            import ctypes
            on = ctypes.c_int(1)
            ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)  # CLIENTAREAANIMATION
            return (not on.value) if ok else None
        if sys.platform == "darwin":
            out = subprocess.run(["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
                                 capture_output=True, text=True, timeout=1)
            return out.stdout.strip() == "1" if out.returncode == 0 else None
        if shutil.which("gsettings"):
            out = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"],
                                 capture_output=True, text=True, timeout=1)
            if out.returncode == 0 and out.stdout.strip() in ("true", "false"):
                return out.stdout.strip() == "false"
    except (OSError, subprocess.SubprocessError, AttributeError):
        pass
    return None


def resolve_motion(cli=None, env=None, setting=None, os_reduced=None):
    """`full`, `reduced` or `off`. In order: the --motion flag, BLACKMETAL_MOTION,
    BLACKMETAL_REDUCED_MOTION=1, the setting in the settings file, the operating system, `full`."""
    env = os.environ if env is None else env
    for value in (cli, env.get("BLACKMETAL_MOTION"), "reduced" if env.get("BLACKMETAL_REDUCED_MOTION") == "1" else None,
                  setting):
        if value in MOTIONS:
            return value
    return "reduced" if os_reduced else "full"
