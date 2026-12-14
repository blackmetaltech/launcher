class_name BmSplash
extends CanvasLayer
## The launch screen: the studio's banner on black while the game loads underneath, then a fade into the game.
## Any key or click skips it after half a second. With reduced motion (BM_REDUCE_MOTION=1, or --bm-reduce-motion) it is a
## still image for a second. Under the launcher it also reads the game's title from the project.

const LOGO := "res://addons/blackmetal/logo.svg"
const NIGHT := Color("#000000")
const BONE := Color("#ece6da")
const ASH := Color("#a39e94")
const FADE_IN := 0.7
const HOLD := 1.5
const FADE_OUT := 0.6
const SKIP_AFTER := 0.5

var _bg: ColorRect
var _box: VBoxContainer
var _logo: TextureRect
var _rule: ColorRect
var _age := 0.0
var _total := FADE_IN + HOLD + FADE_OUT
var _still := false
var _gone := false

func _init() -> void:
	layer = 200
	process_mode = Node.PROCESS_MODE_ALWAYS
	name = "BmSplash"

func _ready() -> void:
	_still = OS.has_environment("BM_REDUCE_MOTION") or BM._arg("bm-reduce-motion")
	if _still: _total = 1.0
	_bg = ColorRect.new(); _bg.color = NIGHT
	_bg.set_anchors_preset(Control.PRESET_FULL_RECT); _bg.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(_bg)
	var center := CenterContainer.new(); center.set_anchors_preset(Control.PRESET_FULL_RECT)
	_bg.add_child(center)
	_box = VBoxContainer.new(); _box.add_theme_constant_override("separation", 22)
	_box.alignment = BoxContainer.ALIGNMENT_CENTER
	center.add_child(_box)
	_logo = TextureRect.new()
	_logo.texture = load(LOGO) if ResourceLoader.exists(LOGO) else null
	_logo.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	_logo.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	_box.add_child(_logo)
	_rule = ColorRect.new(); _rule.color = ASH; _rule.custom_minimum_size = Vector2(0, 1)
	_box.add_child(_rule)
	var title := Label.new()
	title.text = " ".join(str(ProjectSettings.get_setting("application/config/name", "")).to_upper().split(""))
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_color_override("font_color", BONE)
	title.add_theme_font_size_override("font_size", 28)
	_box.add_child(title)
	var by := Label.new()
	by.text = "A BLACKMETAL STUDIOS GAME"
	by.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	by.add_theme_color_override("font_color", ASH)
	by.add_theme_font_size_override("font_size", 13)
	_box.add_child(by)
	get_tree().root.size_changed.connect(_layout)
	_layout()
	_set_alpha(1.0 if _still else 0.0)

func _layout() -> void:
	var size := get_tree().root.size
	var w := clampf(float(size.x) * 0.46, 280.0, 900.0)
	_logo.custom_minimum_size = Vector2(w, w * 440.0 / 1200.0)
	_rule.custom_minimum_size = Vector2(w * (1.0 if _still else clampf(_age / FADE_IN, 0.0, 1.0)), 1)

func _set_alpha(a: float) -> void:
	_box.modulate.a = a

func _process(delta: float) -> void:
	if _gone: return
	_age += delta
	if not _still:
		_layout()
		var a := 1.0
		if _age < FADE_IN: a = ease(_age / FADE_IN, 0.5)
		elif _age > _total - FADE_OUT: a = clampf((_total - _age) / FADE_OUT, 0.0, 1.0)
		_set_alpha(a)
		_bg.color.a = 1.0 if _age < _total - FADE_OUT else clampf((_total - _age) / FADE_OUT, 0.0, 1.0)
	if _age >= _total: _finish()

func _input(event: InputEvent) -> void:
	if _gone or _age < SKIP_AFTER: return
	if (event is InputEventKey and event.pressed) or (event is InputEventMouseButton and event.pressed) or (event is InputEventJoypadButton and event.pressed):
		get_viewport().set_input_as_handled()
		_total = minf(_total, _age + 0.25)

func _finish() -> void:
	_gone = true
	queue_free()
