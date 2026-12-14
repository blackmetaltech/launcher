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
## 4. Phones and tablets: safe_margins() for notches and rounded corners, back_requested for Android's Back, focus_lost /
##    focus_gained when the app goes to the background (the saves are snapshotted then: a phone may kill it there),
##    is_mobile() / form() / dp() to lay a screen out for a hand.
##
## Test runs (any CB_*/SP_*/BM_NOSAVE environment variable, or --headless) neither write nor show anything.

signal saves_healed(report)
signal back_requested   ## Android's Back (button or gesture) when no BM panel took it. BM never quits by itself: the game decides.
signal focus_lost       ## the app left the foreground (another app, the home screen, a call): pause, save
signal focus_gained     ## and came back

const GROUP_BACK := "bm_back_modal"   ## a node in this group with a bm_back() method takes Back before the game hears of it

var profile: Dictionary = {}       ## {settings{quality, render_scale, msaa, shadows, vsync, fps_cap, gpu_name, ...}, machine{...}, save_dir}
var settings: Dictionary = {}
var from_launcher := false
var quiet := false                 ## a test or tool run
var _timer: Timer
var _away := false
var _pause_snap_at := -1.0e12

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
	match what:
		NOTIFICATION_WM_CLOSE_REQUEST:
			if not quiet: BmSave.snapshot("quit", mirror_dir())
		NOTIFICATION_WM_GO_BACK_REQUEST:
			_back()
		NOTIFICATION_APPLICATION_FOCUS_OUT, NOTIFICATION_APPLICATION_PAUSED:
			_set_away(true, what == NOTIFICATION_APPLICATION_PAUSED)
		NOTIFICATION_APPLICATION_FOCUS_IN, NOTIFICATION_APPLICATION_RESUMED:
			_set_away(false, false)

## Back goes to the topmost BM panel that is open (it closes); with none open the game hears back_requested.
func _back() -> void:
	if is_inside_tree():
		var modals := get_tree().get_nodes_in_group(GROUP_BACK)
		for i in range(modals.size() - 1, -1, -1):
			var n: Node = modals[i]
			if is_instance_valid(n) and not n.is_queued_for_deletion() and n.has_method("bm_back"):
				n.call("bm_back")
				return
	back_requested.emit()

## Focus out and pause come as a pair on a phone: one focus_lost for both. The game saves in its focus_lost handler, then the
## snapshot is taken (not more often than every pause_snapshot_every() seconds, and never when nothing changed).
func _set_away(away: bool, paused: bool) -> void:
	if away:
		if not _away:
			_away = true
			focus_lost.emit()
		elif not paused:
			return
		if quiet or BmSave.root == "": return
		var now := Time.get_ticks_msec() / 1000.0
		if now - _pause_snap_at < pause_snapshot_every(): return
		_pause_snap_at = now
		BmSave.snapshot("pause", mirror_dir())
	elif _away:
		_away = false
		focus_gained.emit()

func pause_snapshot_every() -> float:
	return 30.0 if is_mobile() else 120.0   # a desktop loses focus at every alt-tab and is not killed for it

# ------------------------------------------------------------------ phones and tablets
## True on Android and iOS (and with BM_FORCE_MOBILE=1|phone|tablet, to try the phone layouts on a desktop).
static func is_mobile() -> bool:
	return is_device() or OS.get_environment("BM_FORCE_MOBILE") not in ["", "0"]

## A real phone or tablet, not a forced one.
static func is_device() -> bool:
	return OS.has_feature("android") or OS.has_feature("ios")

## The shorter side of the screen in dp (1/160 inch, Android's unit; an iOS point is about the same).
static func short_side_dp() -> float:
	if not is_device():
		var win := DisplayServer.window_get_size()
		var px := float(mini(win.x, win.y)) if DisplayServer.get_name() != "headless" else 1080.0
		if not is_mobile(): return px
		# A desktop's dpi says nothing about the phone being imitated: take a usual phone, or a tablet when asked or large.
		var forced := OS.get_environment("BM_FORCE_MOBILE")
		return 800.0 if forced == "tablet" or (forced != "phone" and px >= 1200.0) else 390.0
	var size := DisplayServer.screen_get_size()
	var dpi := DisplayServer.screen_get_dpi()
	if dpi <= 0: dpi = 320
	return clampf(float(mini(size.x, size.y)) * 160.0 / float(dpi), 280.0, 1400.0)

## "phone", "tablet" or "desktop". A tablet is a mobile screen 600 dp or more on its shorter side.
static func form() -> String:
	if not is_mobile(): return "desktop"
	return "tablet" if short_side_dp() >= 600.0 else "phone"

## How window pixels map to the viewport: {scale, offset} with window = viewport * scale + offset. A game that stretches its
## canvas has a scale other than 1, and bars at the sides when it keeps its aspect.
func _window_map() -> Dictionary:
	var root := get_tree().root
	var view := root.get_visible_rect().size
	var win := Vector2(DisplayServer.window_get_size())
	var scale := root.get_final_transform().get_scale()
	if scale.x <= 0.0 or scale.y <= 0.0 or view.x < 1.0 or view.y < 1.0: return {"scale": Vector2.ONE, "offset": Vector2.ZERO, "win": win, "view": view}
	var offset := ((win - view * scale) * 0.5).max(Vector2.ZERO)
	return {"scale": scale, "offset": offset, "win": win, "view": view}

## Viewport pixels in one dp: multiply a size in dp by this (a touch target is 48 dp). 1 on a desktop.
func dp() -> float:
	if not is_mobile() or not is_inside_tree() or DisplayServer.get_name() == "headless": return 1.0
	var m := _window_map()
	var short_px := minf(m.win.x, m.win.y)
	if short_px < 1.0: return 1.0
	return maxf(0.25, short_px / short_side_dp() / maxf(0.001, minf(m.scale.x, m.scale.y)))

## What the notch, the rounded corners and the system bars cover, in viewport pixels: {left, top, right, bottom}.
## Keep buttons and text inside; let backgrounds run under. All zero on a desktop and in a headless run.
## (BM_SAFE_AREA=left,top,right,bottom in window pixels imitates a notch for a test render.)
func safe_margins() -> Dictionary:
	var none := {"left": 0.0, "top": 0.0, "right": 0.0, "bottom": 0.0}
	if not is_inside_tree() or DisplayServer.get_name() == "headless": return none
	var m := _window_map()
	var win: Vector2 = m.win
	if win.x < 1.0 or win.y < 1.0: return none
	var safe := Rect2(Vector2.ZERO, win)
	var fake := OS.get_environment("BM_SAFE_AREA").split_floats(",", false)
	if fake.size() == 4:
		safe = Rect2(fake[0], fake[1], win.x - fake[0] - fake[2], win.y - fake[1] - fake[3])
	elif is_device():
		var r := DisplayServer.get_display_safe_area()
		if r.size.x <= 0 or r.size.y <= 0: return none
		safe = Rect2(Vector2(r.position - DisplayServer.window_get_position()), Vector2(r.size)).intersection(Rect2(Vector2.ZERO, win))
	else:
		return none
	if safe.size.x < win.x * 0.5 or safe.size.y < win.y * 0.5: return none   # not an answer to lay a screen out by
	var a: Vector2 = (safe.position - m.offset) / m.scale
	var b: Vector2 = (safe.end - m.offset) / m.scale
	return {"left": maxf(0.0, a.x), "top": maxf(0.0, a.y), "right": maxf(0.0, m.view.x - b.x), "bottom": maxf(0.0, m.view.y - b.y)}

## The viewport's visible rectangle with safe_margins() taken off.
func safe_rect() -> Rect2:
	var view := get_tree().root.get_visible_rect()
	var s := safe_margins()
	return Rect2(view.position + Vector2(s.left, s.top), (view.size - Vector2(s.left + s.right, s.top + s.bottom)).max(Vector2.ONE))

## The launcher's MSAA choice as this device takes it: a phone's GPU gets 2x at most.
static func msaa_for(asked: int, mobile: bool) -> int:
	var n := asked if asked in [0, 2, 4, 8] else 0
	return mini(n, 2) if mobile else n

## FSR2 is a desktop upscaler: phones scale bilinearly.
static func scaling_for(quality: String, mobile: bool) -> int:
	return Viewport.SCALING_3D_MODE_BILINEAR if mobile or quality == "low" else Viewport.SCALING_3D_MODE_FSR2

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

## On a phone or tablet there is one GPU and no launcher: a gpu choice in the profile (and --gpu-index) means nothing and is
## dropped, MSAA stops at 2x and scaling is bilinear.
func apply_profile() -> void:
	if is_mobile():
		for k in ["gpu_index", "gpu_name", "gpu"]: settings.erase(k)
	if settings.is_empty() or DisplayServer.get_name() == "headless": return
	var vp := get_tree().root
	if settings.has("vsync"):
		DisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_ENABLED if int(settings.vsync) != 0 else DisplayServer.VSYNC_DISABLED)
	if settings.has("fps_cap") and not int(settings.get("vsync", 1)) == 1:
		Engine.max_fps = int(settings.fps_cap)
	if settings.has("msaa"):
		var n := msaa_for(int(settings.msaa), is_mobile())
		var m: int = {0: Viewport.MSAA_DISABLED, 2: Viewport.MSAA_2X, 4: Viewport.MSAA_4X, 8: Viewport.MSAA_8X}[n]
		vp.msaa_3d = m
		if n <= 4: vp.msaa_2d = m
	if settings.has("render_scale") and float(settings.render_scale) > 0.0 and float(settings.render_scale) < 1.0:
		vp.scaling_3d_mode = scaling_for(str(settings.get("quality", "")), is_mobile())
		vp.scaling_3d_scale = float(settings.render_scale)
	match str(settings.get("shadows", "")):
		"off": RenderingServer.directional_shadow_atlas_set_size(1024, true)
		"low": RenderingServer.directional_shadow_atlas_set_size(2048, true)
		"high": RenderingServer.directional_shadow_atlas_set_size(4096, true)
		"ultra": RenderingServer.directional_shadow_atlas_set_size(8192, true)
