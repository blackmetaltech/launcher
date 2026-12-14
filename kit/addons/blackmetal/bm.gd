extends Node
## BM: the autoload every BLACKMETAL game carries (project.godot: BM="*res://addons/blackmetal/bm.gd").
##
## 1. The launch contract. The launcher starts a game with `--bm-quality=... --bm-scale=... --bm-msaa=... --bm-shadows=...
##    --bm-vsync=0|1 --bm-fps=N` after `--` (the engine's own --gpu-index, --resolution, --fullscreen and --rendering-method come
##    before it), and BLACKMETAL_PROFILE names a JSON file with the same and more. This applies them at start, before the game's
##    own settings load, so a player's choice inside the game still wins.
## 2. Saves that are not lost: heal at start, snapshot while playing and on quit (see BmSave).
## 3. The launch screen: the studio's banner while the game loads (see BmSplash).
##
## Test runs (any CB_*/SP_*/BM_NOSAVE environment variable, or --headless) neither write nor show anything.

signal saves_healed(report)

var profile: Dictionary = {}       ## {settings{quality, render_scale, msaa, shadows, vsync, fps_cap, gpu_name, ...}, machine{...}, save_dir}
var settings: Dictionary = {}
var from_launcher := false
var quiet := false                 ## a test or tool run
var _timer: Timer

func _enter_tree() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	quiet = _is_quiet()
	_read_profile()
	if not quiet:
		apply_profile()
		var rep := BmSave.heal() if BmSave.root != "" else []
		if rep.size() > 0: saves_healed.emit(rep)

func _ready() -> void:
	if quiet: return
	_timer = Timer.new(); _timer.wait_time = 300.0; _timer.one_shot = false
	_timer.timeout.connect(func(): BmSave.snapshot("auto", mirror_dir()))
	add_child(_timer); _timer.start()
	BmSave.snapshot("start", mirror_dir())
	if not _arg("bm-nosplash") and not OS.has_environment("BM_NOSPLASH") and DisplayServer.get_name() != "headless":
		get_tree().root.add_child.call_deferred(BmSplash.new())

func _notification(what: int) -> void:
	if what == NOTIFICATION_WM_CLOSE_REQUEST and not quiet:
		BmSave.snapshot("quit", mirror_dir())

## A game adds the names of its own test hooks here (before BM runs, e.g. from a tiny autoload placed above it).
static var quiet_extra: Array = []

func _is_quiet() -> bool:
	if OS.has_environment("BM_NOSAVE") or DisplayServer.get_name() == "headless": return not OS.has_environment("BM_FORCE")
	for k in ["CB_SMOKE", "CB_NOSAVE", "CB_NOAUTOSAVE", "CB_FLOW", "CB_QA", "CB_AUTOSTART", "CB_LEVEL", "SP_NOAUTOSAVE", "SP_SMOKE"] + quiet_extra:
		if OS.has_environment(k): return true
	return false

func mirror_dir() -> String:
	return str(profile.get("save_dir", OS.get_environment("BLACKMETAL_SAVE_DIR")))

static func _arg(name: String) -> bool:
	for a in OS.get_cmdline_user_args():
		if a.trim_prefix("--") == name or a.begins_with("--" + name + "="): return true
	return false

static func arg_value(name: String, default := "") -> String:
	for a in OS.get_cmdline_user_args():
		if a.begins_with("--" + name + "="): return a.substr(name.length() + 3)
	return default

func _read_profile() -> void:
	var path := OS.get_environment("BLACKMETAL_PROFILE")
	if path != "" and FileAccess.file_exists(path):
		var j := JSON.new()
		if j.parse(FileAccess.get_file_as_string(path)) == OK and typeof(j.data) == TYPE_DICTIONARY:
			profile = j.data
			from_launcher = true
	settings = profile.get("settings", {}).duplicate()
	# the command line is what the launcher says right now: it wins over the file
	for pair in [["bm-quality", "quality"], ["bm-scale", "render_scale"], ["bm-msaa", "msaa"], ["bm-shadows", "shadows"], ["bm-vsync", "vsync"], ["bm-fps", "fps_cap"]]:
		var v := arg_value(pair[0])
		if v != "":
			settings[pair[1]] = v if pair[1] in ["quality", "shadows"] else (float(v) if pair[1] == "render_scale" else int(v))
			from_launcher = true

## The slug of the game, as saves and the launcher know it.
func slug() -> String:
	return str(ProjectSettings.get_setting("cobanana/slug", str(ProjectSettings.get_setting("application/config/name", "game")).to_lower()))

func apply_profile() -> void:
	if settings.is_empty() or DisplayServer.get_name() == "headless": return
	var vp := get_tree().root
	if settings.has("vsync"):
		DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_ENABLED if int(settings.vsync) != 0 else DisplayServer.VSYNC_DISABLED)
	if settings.has("fps_cap") and not int(settings.get("vsync", 1)) == 1:
		Engine.max_fps = int(settings.fps_cap)
	if settings.has("msaa"):
		var m := {0: Viewport.MSAA_DISABLED, 2: Viewport.MSAA_2X, 4: Viewport.MSAA_4X, 8: Viewport.MSAA_8X}.get(int(settings.msaa), Viewport.MSAA_DISABLED)
		vp.msaa_3d = m
		if int(settings.msaa) <= 4: vp.msaa_2d = m
	if settings.has("render_scale") and float(settings.render_scale) > 0.0 and float(settings.render_scale) < 1.0:
		vp.scaling_3d_mode = Viewport.SCALING_3D_MODE_FSR2 if str(settings.get("quality", "")) != "low" else Viewport.SCALING_3D_MODE_BILINEAR
		vp.scaling_3d_scale = float(settings.render_scale)
	match str(settings.get("shadows", "")):
		"off": RenderingServer.directional_shadow_atlas_set_size(1024, true)
		"low": RenderingServer.directional_shadow_atlas_set_size(2048, true)
		"high": RenderingServer.directional_shadow_atlas_set_size(4096, true)
		"ultra": RenderingServer.directional_shadow_atlas_set_size(8192, true)
