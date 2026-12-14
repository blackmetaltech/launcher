class_name BmSplash
extends CanvasLayer
## The launch screen: the studio's title card on black while the game loads underneath, then a dissolve into the game.
## The banner comes up first, a hairline draws out from its centre, then the game's name and the studio's line; the card
## goes to black before the black lets the game through. Any key, click or touch skips it after half a second. With
## reduced motion (BM_REDUCE_MOTION=1, or --bm-reduce-motion) it is a still image for a second. The game's name is read
## from the project. It is laid out from the viewport, so it holds on a phone held upright and on an ultra-wide screen.

const DIR := "res://addons/blackmetal/"
const LOGO := DIR + "logo.svg"
const DISPLAY_FONT := DIR + "CormorantGaramond-SemiBold.ttf"  # the site's display face (a Latin subset, OFL)
const BODY_FONT := DIR + "AlegreyaSans-Bold.ttf"              # the site's text face (a Latin subset, OFL)
const NIGHT := Color("#000000")
const BONE := Color("#ece6da")
const ASH := Color("#a39e94")
const LOGO_ASPECT := 440.0 / 1200.0
const MIN_TEXT := 14.0        # no text smaller than this, as in the launcher
const TITLE_TRACK := 0.2      # letter-spacing, in em
const BY_TRACK := 0.26
const BY_TEXT := "A BLACKMETAL STUDIOS GAME"
# The card, in seconds from the first frame: (start, length) of each part coming in.
const LOGO_IN := Vector2(0.0, 0.7)
const RULE_IN := Vector2(0.3, 0.6)
const TITLE_IN := Vector2(0.5, 0.6)
const BY_IN := Vector2(0.75, 0.5)
const HOLD_UNTIL := 2.3       # the whole card stands until here
const CARD_OUT := 0.4         # the card goes to black
const REVEAL := 0.6           # the black lets the game through
const SKIP_AFTER := 0.5
const SKIP_FADE := 0.25
const STILL_FOR := 1.0

var _bg: ColorRect
var _logo: TextureRect
var _rule: ColorRect
var _title: Label
var _by: Label
var _title_font: Font
var _by_font: Font
var _age := 0.0
var _total := HOLD_UNTIL + CARD_OUT + REVEAL
var _skip_at := -1.0
var _still := false
var _gone := false
var _rule_w := 0.0
var _rise := 0.0
var _title_y := 0.0

func _init() -> void:
	layer = 200
	process_mode = Node.PROCESS_MODE_ALWAYS
	name = "BmSplash"

func _ready() -> void:
	_still = OS.has_environment("BM_REDUCE_MOTION") or BM._arg("bm-reduce-motion")
	if _still: _total = STILL_FOR
	_bg = ColorRect.new(); _bg.color = NIGHT
	_bg.set_anchors_preset(Control.PRESET_FULL_RECT); _bg.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(_bg)
	_logo = TextureRect.new()
	_logo.texture = load(LOGO) if ResourceLoader.exists(LOGO) else null
	_logo.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_logo.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	_logo.texture_filter = CanvasItem.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
	_rule = ColorRect.new(); _rule.color = Color(BONE, 0.45)
	_title_font = _font(DISPLAY_FONT)
	_by_font = _font(BODY_FONT)
	_title = _label(str(ProjectSettings.get_setting("application/config/name", "")).strip_edges().to_upper(), BONE)
	_by = _label(BY_TEXT, ASH)
	for c: Control in [_logo, _rule, _title, _by]:
		c.mouse_filter = Control.MOUSE_FILTER_IGNORE
		_bg.add_child(c)
	get_viewport().size_changed.connect(_layout)
	_layout()
	_paint()

## The face at `path` with room for letter-spacing, or the project's own font when the file is not in the build.
func _font(path: String) -> Font:
	var v := FontVariation.new()
	if ResourceLoader.exists(path):
		var f: Variant = load(path)
		if f is Font: v.base_font = f
	return v

func _label(text: String, colour: Color) -> Label:
	var l := Label.new()
	l.text = text
	l.add_theme_color_override("font_color", colour)
	l.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	l.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	return l

## A label's face, size and letter-spacing; returns its size.
func _set_type(l: Label, font: Font, px: float, track: float) -> Vector2:
	var size := int(round(px))
	(font as FontVariation).set_spacing(TextServer.SPACING_GLYPH, int(round(size * track)))
	l.add_theme_font_override("font", font)
	l.add_theme_font_size_override("font_size", size)
	l.reset_size()
	return l.get_minimum_size()

## Everything is placed from the viewport's own size (which is not the window's, in a game that stretches its canvas).
func _layout() -> void:
	var full := get_viewport().get_visible_rect().size
	if full.x < 1.0 or full.y < 1.0: return
	# The black covers the whole screen; the card keeps clear of the notch and the rounded corners.
	var safe: Dictionary = BM.safe_margins()
	var origin := Vector2(float(safe.left), float(safe.top))
	var view: Vector2 = (full - origin - Vector2(float(safe.right), float(safe.bottom))).max(Vector2.ONE)
	var upright := view.y > view.x
	# The banner: most of a phone's width, never so tall that the card crowds a short or very wide screen.
	# A phone on its side is short: there the card may fill more of the height, or the banner is a stamp.
	var mobile: bool = BM.is_mobile()
	var d: float = BM.dp() if mobile else 0.0
	var short_phone := mobile and not upright and view.y < 500.0 * d
	var w: float = minf(view.x * (0.8 if upright else 0.62), view.y * (1.1 if short_phone else 0.82))
	var u := w / 590.0  # 1 at 1280 x 720: every gap below is in this unit
	# Type: follows the banner, and is larger on a phone, which is held close but counts many pixels to the inch.
	var t := u * (1.5 if mobile else 1.0)
	if upright: t = maxf(t, view.x / 540.0)
	# On a phone the least sizes are in dp, so a dense screen or a stretched canvas does not make the line a hair.
	var least := maxf(MIN_TEXT, 12.0 * d)
	var title_px := maxf(least * 1.6, 40.0 * t)
	var title_size := _set_type(_title, _title_font, title_px, TITLE_TRACK)
	var room := view.x * 0.9
	if title_size.x > room:  # a long name: smaller, down to the least size, never off the screen
		title_px = maxf(least * 1.3, title_px * room / title_size.x)
		title_size = _set_type(_title, _title_font, title_px, TITLE_TRACK)
	var by_px := maxf(least, 13.0 * t)
	var by_size := _set_type(_by, _by_font, by_px, BY_TRACK)
	if by_size.x > room:
		by_size = _set_type(_by, _by_font, by_px, BY_TRACK * 0.4)
	var logo_h := w * LOGO_ASPECT
	var gap_rule := 30.0 * u
	var gap_title := 26.0 * maxf(u, t * 0.8)
	var gap_by := 12.0 * t
	var thick := maxf(1.0, round(u))
	var total := logo_h + gap_rule + thick + gap_title + title_size.y + gap_by + by_size.y
	# A little above the middle: a card set at the exact centre looks as if it has slipped.
	var y: float = origin.y + roundf((view.y - total) * 0.46)
	var cx: float = origin.x + view.x * 0.5
	_logo.size = Vector2(w, logo_h)
	_logo.position = Vector2(round(cx - w * 0.5), y)
	_logo.pivot_offset = _logo.size * 0.5
	y += logo_h + gap_rule
	_rule_w = w
	_rule.size = Vector2(w, thick)
	_rule.position = Vector2(round(cx - w * 0.5), round(y))
	_rule.pivot_offset = _rule.size * 0.5
	y += thick + gap_title
	_title.position = Vector2(round(cx - title_size.x * 0.5), round(y))
	_title_y = _title.position.y
	y += title_size.y + gap_by
	_by.position = Vector2(round(cx - by_size.x * 0.5), round(y))
	_rise = 10.0 * u
	_paint()

static func _in(age: float, part: Vector2) -> float:
	var k := clampf((age - part.x) / part.y, 0.0, 1.0)
	return 1.0 - pow(1.0 - k, 3.0)  # quick, then settling

## Draw the card as it stands at `_age`.
func _paint() -> void:
	if _logo == null or _by == null: return
	var card := 1.0  # the card as a whole: 1 while it stands, 0 once it has gone to black
	var black := 1.0
	var a := _age
	if _still:
		a = HOLD_UNTIL
	elif _skip_at >= 0.0:
		card = clampf(1.0 - (_age - _skip_at) / SKIP_FADE, 0.0, 1.0)
		black = card
	else:
		card = clampf(1.0 - (_age - HOLD_UNTIL) / CARD_OUT, 0.0, 1.0)
		black = clampf((_total - _age) / REVEAL, 0.0, 1.0)
	var logo := _in(a, LOGO_IN)
	_logo.modulate.a = logo * card
	_logo.scale = Vector2.ONE * (0.985 + 0.015 * logo)
	_rule.scale.x = _in(a, RULE_IN)
	_rule.modulate.a = card
	var title := _in(a, TITLE_IN)
	_title.modulate.a = title * card
	_title.position.y = _title_y + round(_rise * (1.0 - title))
	_by.modulate.a = _in(a, BY_IN) * card
	_bg.color.a = black * black * (3.0 - 2.0 * black)

func _process(delta: float) -> void:
	if _gone: return
	_age += delta
	if not _still: _paint()
	if _age >= _total: _finish()

func _input(event: InputEvent) -> void:
	if _gone or _still or _skip_at >= 0.0 or _age < SKIP_AFTER: return
	if not (event is InputEventKey or event is InputEventMouseButton or event is InputEventJoypadButton or event is InputEventScreenTouch): return
	if not event.is_pressed() or event.is_echo(): return
	get_viewport().set_input_as_handled()
	if _age < _total - SKIP_FADE:
		_skip_at = _age
		_total = _age + SKIP_FADE

func _finish() -> void:
	_gone = true
	queue_free()
