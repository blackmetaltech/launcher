"""Where everything goes in a window of a given size (DESIGN 2.1 to 2.7, 6): a pure function of the
metrics and of what is shown, so the tests can run it for every game, state and size without a
window. The painter and the buttons use the very rectangles and strings recorded here."""
from dataclasses import dataclass, field

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QFontMetricsF

from . import model, theme
from .scene import print_geometry
from .theme import Metrics, role_font

TOP_LABELS = (("add", "Add game"), ("check", "Check for updates"))
CHECKING = "Checking"


@dataclass
class Rec:
    """One string the window paints, or the label of one control: what, where, in which type."""
    kind: str  # kicker title teaches status note top button header notice rail rail_peek heading body
    text: str
    rect: QRectF
    role: str  # a key of theme.ROLES
    px: int
    color: str = "bone"  # bone ash ink black fault
    group: str = "static"  # what animates it: liner0..liner4, rail, top, static
    control: str = ""  # the control this is the label of, if any


@dataclass
class Content:
    """What the window shows, as plain data."""
    empty: bool = False
    kicker: str = ""
    title: str = ""
    teaches: str = ""
    view: object = None  # model.View
    note: str = ""  # only in a source checkout
    buttons: tuple = ()  # (key, label, kind) from the primary to More
    tiles: tuple = ()  # (slug, title)
    selected: int = 0
    library_label: str = ""
    notice: str = ""  # "Catalogue not reached..." or "Up to date" ("" for none)
    try_again: bool = False
    checking: bool = False
    scroll: float = 0.0  # where the rail rests at the start
    mode: str = "plate"  # bleed print plate: print mode shows the cover on the right


@dataclass
class Layout:
    m: Metrics
    recs: list = field(default_factory=list)
    controls: dict = field(default_factory=dict)  # key -> QRect
    rects: dict = field(default_factory=dict)
    tiles: list = field(default_factory=list)  # QRectF per tile (and the add tile last), at rest
    scroll: float = 0.0
    title_px: int = 0
    status_lines: tuple = ()
    teaches_lines: tuple = ()

    def texts(self):
        return [r for r in self.recs if r.kind != "rail_peek"]


def rail_band(m):
    """Where rail titles may stand: the rail bleeds to both window edges and fades over the outer 60 % of
    the side margin, so a title must lie inside what is left."""
    return 0.6 * m.margin, m.w - 0.6 * m.margin


def rail_title_alpha(m, rect):
    """1 for a rail title wholly inside the band, 0 for one that is not (never a clipped word), and a short
    ramp between so that a title sliding past the edge fades instead of popping."""
    lo, hi = rail_band(m)
    return max(0.0, min(1.0, min(rect.left() - lo, hi - rect.right()) / 8))


def rail_scroll(m, n_items, selected, current=0.0):
    """The rail's offset that shows the selected tile whole with a tile of context either side (the
    one past the edge is cut off, which says there is more). The last of `n_items` is the Add game tile:
    when all the games before it fit in the window the rail stays where it is."""
    pitch = m.tile[0] + m.gap
    total = 2 * m.margin + n_items * pitch - m.gap
    if m.margin + (n_items - 1) * pitch - m.gap <= m.w - m.margin // 2:
        return 0.0
    if total <= m.w:
        return 0.0
    first, last = max(0, selected - 1), min(n_items - 1, selected + 1)
    left, right = m.margin + first * pitch, m.margin + last * pitch + m.tile[0]
    s = current
    if left - s < m.margin:
        s = left - m.margin
    if right - s > m.w - m.margin:
        s = right - (m.w - m.margin)
    return max(0.0, min(s, total - m.w))


def _fm(m, role, px=None):
    return QFontMetricsF(role_font(role, m, px))


def _rec(layout, kind, text, rect, role, px, color="bone", group="static", control=""):
    rec = Rec(kind, text, QRectF(rect), role, px, color, group, control)
    layout.recs.append(rec)
    return rec


def title_size(m, title, width):
    """The largest size, in steps of 4 from the design's 84 (scaled) down to 44, at which the title fits."""
    size = m.title_max
    while size > 44 and QFontMetricsF(role_font("title", m, size)).horizontalAdvance(title) > width:
        size -= 4
    return size


def top_bar(m):
    """The rectangles of Add game and Check for updates (the second is as wide as its longer label)."""
    fm = _fm(m, "button")
    cy = m.px(18) + m.wordmark[1] / 2
    x = m.w - m.margin
    out = {}
    for key, label in reversed(TOP_LABELS):
        wid = max(fm.horizontalAdvance(label), fm.horizontalAdvance(CHECKING + "...") if key == "check" else 0) + 10
        out[key] = QRect(round(x - wid), round(cy - m.secondary_h / 2), round(wid), m.secondary_h)
        x -= wid + m.px(32)
    return out


def compute_layout(m, c):
    L = Layout(m)
    W, H, s = m.w, m.h, m.s
    px = m.px
    # -- the top bar: two text buttons, right aligned ---------------------------------
    for key, rect in top_bar(m).items():
        L.controls[key] = rect
        if not c.empty:
            _rec(L, "top", dict(TOP_LABELS)[key], QRectF(rect).adjusted(10, 0, 0, 0), "button", m.tx(16), group="top",
                 control=key)
    L.rects["wordmark"] = QRectF(m.margin, px(18), *m.wordmark)
    if c.empty:
        _empty(L, c, m)
        return L

    # -- the rail, from the bottom edge up ---------------------------------------------
    tw, th = m.tile
    tile_top = H - px(64) - th
    n = len(c.tiles)
    L.scroll = rail_scroll(m, n + 1, c.selected, c.scroll)
    pitch = tw + m.gap
    for i in range(n + 1):  # the last one is the dashed "Add game" tile
        L.tiles.append(QRectF(m.margin + i * pitch - L.scroll, tile_top, tw, th))
    L.rects["tile_top"] = tile_top
    fr = _fm(m, "rail")
    title_h = m.tx(22)
    for i, (slug, title) in enumerate(c.tiles + (("", "Add game"),)):
        r = L.tiles[i]
        rect = QRectF(r.x(), tile_top + th + px(8), tw, title_h)
        kind = "rail" if rail_title_alpha(m, rect) >= 1.0 else "rail_peek"
        text = fr.elidedText(title, Qt.TextElideMode.ElideRight, tw)
        _rec(L, kind, text, rect, "rail_selected" if i == c.selected else "rail", m.tx(15),
             "bone" if i == c.selected else "ash", "rail")
    header_y = tile_top - px(36)
    hm = _fm(m, "header")
    hh = m.tx(20)
    label_w = hm.horizontalAdvance(c.library_label)
    _rec(L, "header", c.library_label, QRectF(m.margin, header_y, label_w, hh), "header", m.tx(14), "ash", "rail")
    right = W - m.margin
    cy_header = header_y + hh / 2
    left_limit = m.margin + label_w + px(16)
    if c.try_again:
        tw_ = hm.horizontalAdvance("Try again") + 10
        rect = QRect(round(right - tw_), round(cy_header - 22), round(tw_), 44)
        L.controls["try"] = rect
        _rec(L, "button", "Try again", QRectF(rect).adjusted(10, 0, 0, 0), "header", m.tx(14), "bone", "rail", "try")
        right = rect.left() - px(12)
    if c.notice:
        width = right - left_limit - px(8)
        lines = model.wrap(c.notice, hm, width, 2) if hm.horizontalAdvance(c.notice) > width else [c.notice]
        # one line at the right; if it does not fit beside the label, two lines, right aligned
        lw = max(hm.horizontalAdvance(t) for t in lines)
        h = hh * len(lines)
        _rec(L, "notice", "\n".join(lines), QRectF(right - lw, header_y + hh - h, lw, h), "header", m.tx(14), "ash",
             "rail")
        right = right - lw - px(16)
    if right - left_limit >= px(24):
        L.rects["hairline"] = QRectF(left_limit, cy_header, right - left_limit, 1)

    # -- the liner, anchored to the rail and growing upward ---------------------------------
    view = c.view
    buttons_bottom = header_y - px(38)
    prim_w, prim_h = m.primary
    fp = _fm(m, "primary")
    fb = _fm(m, "button")
    pad = px(22)
    x = m.margin
    btn_top = buttons_bottom - prim_h
    for key, label, kind in c.buttons:
        if key == "primary":
            wid = px(260) if kind == "track" and not m.narrow else (220 if kind == "track" else prim_w)
            wid = max(wid, fp.horizontalAdvance(label) + 2 * px(28))
            rect = QRect(round(x), btn_top, round(wid), prim_h)
            role, fpx, color = "primary", m.tx(18), "black"
        else:
            wid = fb.horizontalAdvance(label) + 2 * pad
            rect = QRect(round(x), round(btn_top + (prim_h - m.secondary_h) / 2), round(wid), m.secondary_h)
            role, fpx, color = "button", m.tx(16), "bone"
        L.controls[key] = rect
        _rec(L, "button", label, QRectF(rect).adjusted(px(8), 0, -px(8), 0), role, fpx, color, "liner4", key)
        x += wid + px(10)
    y = btn_top - px(20)
    line_h = m.tx(22)
    if c.note:
        fn = _fm(m, "status")
        text = fn.elidedText(c.note, Qt.TextElideMode.ElideRight, m.column)
        r = QRectF(m.margin, y - line_h, m.column, line_h)
        _rec(L, "note", text, r, "status", m.tx(15), "ash", "liner3")
        y = r.top() - px(4)
    fs = _fm(m, "status")
    glyph = m.tx(14) + px(10)
    avail = m.column - glyph
    if view.state == "missing":
        lead = view.status
        path = model.elide_path(view.path, fs, avail - fs.horizontalAdvance(lead))
        status_lines = (lead + path,)
    elif view.state == "error":
        status_lines = tuple(model.wrap(view.status, fs, avail, 2))
    else:
        status_lines = tuple(model.wrap(view.status, fs, avail, 1))
    L.status_lines = status_lines = tuple(l for l in status_lines if l)
    sh = line_h * len(status_lines)
    srect = QRectF(m.margin + glyph, y - sh, avail, sh)
    if status_lines:  # a failure is a bone sentence: the red is the glyph and the rule, nothing else
        _rec(L, "status", "\n".join(status_lines), srect, "status", m.tx(15), "bone", "liner3")
    L.rects["glyph"] = QRectF(m.margin, srect.top() + (line_h - m.tx(14)) / 2, m.tx(14), m.tx(14))
    L.rects["status"] = srect
    y = srect.top() - px(18)
    ft = _fm(m, "teaches")
    lh = m.tx(26)
    n_lines = 1 if H < 640 else 2
    L.teaches_lines = tuple(model.wrap(c.teaches, ft, m.column, n_lines))
    th_ = lh * len(L.teaches_lines)
    trect = QRectF(m.margin, y - th_, m.column, th_)
    _rec(L, "teaches", "\n".join(L.teaches_lines), trect, "teaches", m.tx(19), "bone", "liner2")
    y = trect.top()
    size = title_size(m, c.title, m.column)
    L.title_px = size
    ftitle = QFontMetricsF(role_font("title", m, size))
    baseline = y - 0.32 * size
    cap = ftitle.capHeight()
    title_rect = QRectF(m.margin, baseline - cap, min(m.column, ftitle.horizontalAdvance(c.title)), cap + 0.25 * size)
    L.rects["title_baseline"] = baseline
    _rec(L, "title", c.title, title_rect, "title", size, "bone", "liner1")
    cap_top = baseline - cap
    if c.kicker and H >= 600:
        fk = _fm(m, "kicker")
        kb = cap_top - px(26)
        krect = QRectF(m.margin, kb - fk.ascent(), fk.horizontalAdvance(c.kicker), fk.height())
        _rec(L, "kicker", c.kicker, krect, "kicker", m.tx(15), "ink", "liner0")
        L.rects["rule"] = QRectF(m.margin, krect.top() - px(12) - 2, 40, 2)
    else:
        L.rects["rule"] = QRectF(m.margin, cap_top - px(20) - 2, 40, 2)
    # -- the print: the cover whole, on the plate, right of the liner -----------------------
    if c.mode == "print" and not m.narrow:
        L.rects["print_box"] = QRectF(m.w - m.margin - m.print_w, round(H * 0.1875), m.print_w, round(m.print_w * 9 / 16))
    return L


def _empty(L, c, m):
    """No games: the wordmark large and centred, a heading, one line, two buttons."""
    W, H, s = m.w, m.h, m.s
    px = m.px
    ww = round(420 * s)
    wh = round(ww * 440 / 1200)
    wm = QRectF((W - ww) / 2, 0.38 * H - wh / 2, ww, wh)
    L.rects["wordmark_empty"] = wm
    fh = _fm(m, "heading")
    y = wm.bottom() + px(28)
    head = QRectF((W - fh.horizontalAdvance("No games yet.")) / 2, y, fh.horizontalAdvance("No games yet."), fh.height())
    _rec(L, "heading", "No games yet.", head, "heading", m.tx(36))
    fb = _fm(m, "teaches")
    body = "Check for updates to see what can be installed, or add a game from a folder."
    width = min(W - 2 * m.margin, px(640))
    lines = model.wrap(body, fb, width, 3)
    lh = m.tx(26)
    y = head.bottom() + px(14)
    bw = max(fb.horizontalAdvance(t) for t in lines)
    _rec(L, "body", "\n".join(lines), QRectF((W - bw) / 2, y, bw, lh * len(lines)), "teaches", m.tx(19))
    y += lh * len(lines) + px(28)
    fp = _fm(m, "primary")
    fbt = _fm(m, "button")
    w1 = max(m.primary[0], fp.horizontalAdvance("Check for updates") + 2 * px(28))
    w2 = fbt.horizontalAdvance("Add game") + 2 * px(22)
    gap = px(12)
    x = (W - (w1 + gap + w2)) / 2
    r1 = QRect(round(x), round(y), round(w1), m.primary[1])
    r2 = QRect(round(x + w1 + gap), round(y + (m.primary[1] - m.secondary_h) / 2), round(w2), m.secondary_h)
    L.controls["check"], L.controls["add"] = r1, r2
    _rec(L, "button", "Check for updates", QRectF(r1).adjusted(px(8), 0, -px(8), 0), "primary", m.tx(18), "black", "static",
         "check")
    _rec(L, "button", "Add game", QRectF(r2).adjusted(px(8), 0, -px(8), 0), "button", m.tx(16), "bone", "static", "add")
    if c.notice:
        fh2 = _fm(m, "header")
        lines = model.wrap(c.notice, fh2, W - 2 * m.margin, 2)
        lw = max(fh2.horizontalAdvance(t) for t in lines)
        top = r1.bottom() + px(24)
        _rec(L, "notice", "\n".join(lines), QRectF((W - lw) / 2, top, lw, m.tx(20) * len(lines)), "header", m.tx(14), "ash")
        if c.try_again:
            tw_ = fh2.horizontalAdvance("Try again") + 16
            L.controls["try"] = QRect(round((W - tw_) / 2), round(top + m.tx(20) * len(lines) + px(6)), round(tw_), 44)
            _rec(L, "button", "Try again", QRectF(L.controls["try"]).adjusted(8, 0, -8, 0), "header", m.tx(14), "bone",
                 "static", "try")


LABELS = {"update": "Update", "log": "Log", "folder": "Open folder"}
NARROW_TO_MORE = ("log", "folder")


def buttons_for(view, narrow):
    """The buttons of the action row, primary first: (key, label, kind). Narrow windows move Log and
    Open folder into More."""
    out = [("primary", view.primary, view.primary_kind)] if view.primary else []
    for key in view.buttons:
        if narrow and key in NARROW_TO_MORE:
            continue
        out.append((key, LABELS[key], "outline" if key == "update" else "secondary"))
    if more_items(view, narrow):
        out.append(("more", "More", "secondary"))
    return tuple(out)


def more_items(view, narrow):
    """What More offers: (action, label). Log and Open folder when the row has no room for them."""
    items = [(key, LABELS[key]) for key in view.buttons if narrow and key in NARROW_TO_MORE]
    return tuple(items) + tuple(view.more)
