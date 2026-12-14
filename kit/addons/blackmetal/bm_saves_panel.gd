class_name BmSavesPanel
extends PanelContainer
## A small panel for a game's menu: Export saves, Import saves, and the automatic snapshots to go back to.
##   BmSavesPanel.open(self)   # adds it, centred, to any Control or CanvasLayer parent; it closes itself
## It never changes a save without telling the player what it did, and an import is checked whole before it starts.
##
## On a desktop it is a centred box with the system's file dialog. On a phone or tablet (BM.is_mobile()) it is laid out for
## a hand: a sheet inside the safe area on a phone, a centred card on a tablet, touch targets of 48 dp, everything in a
## scroll. There the export is written into the game's own folder first (bm/exports, and on Android also the app's
## Documents folder, which a computer sees over USB), then offered to the system's "save to" picker; an import comes from
## the system's picker, or from a list of the .bmsave files found in bm/imports. Esc, gamepad B and Android's Back close it.

signal closed
signal imported(result)   ## after an import or a restore (result: {ok, message, restored}); a game may reload its state here

const TOUCH_DP := 48.0
const INK := Color("#14120f")
const ASH := Color("#a39e94")

var _status: Label
var _list: ItemList
var _dialog: FileDialog
var _mobile := false
var _dp := 1.0
var _scroll: ScrollContainer
var _body: VBoxContainer
var _row: BoxContainer
var _restore_btn: Button
var _pick: VBoxContainer
var _close: Button
var _fitting := false

static func open(parent: Node) -> BmSavesPanel:
	var p := BmSavesPanel.new()
	var layer := CanvasLayer.new(); layer.layer = 150
	layer.add_child(p)
	parent.add_child(layer)
	p.closed.connect(layer.queue_free)
	return p

# ------------------------------------------------------------------ where a phone's files go
## Where an export is written on a phone before it is offered to the system.
static func exports_dir() -> String: return BmSave.state_dir().path_join("exports")
## Where a player (or a file manager, or iTunes file sharing) may put a .bmsave for the import list.
static func imports_dir() -> String: return BmSave.state_dir().path_join("imports")

## A folder outside the app's private data that needs no permission and that a computer sees over USB:
## Android/data/<package>/files/Documents. Empty anywhere else (on iOS user:// already is the app's Documents).
static func shared_dir() -> String:
	if not OS.has_feature("android"): return ""
	var d := OS.get_system_dir(OS.SYSTEM_DIR_DOCUMENTS, false)
	if d == "": return ""
	DirAccess.make_dir_recursive_absolute(d)
	return d if DirAccess.dir_exists_absolute(d) else ""

static func export_name() -> String:
	return "%s-saves-%s.bmsave" % [BmSave.game_info().game, Time.get_date_string_from_system()]

## Write the save set to exports_dir(). Returns the file's path (user://...), or "" (see BmSave.last_error).
static func export_local(file_name := "") -> String:
	var dest := exports_dir().path_join(file_name if file_name != "" else export_name())
	return dest if BmSave.export_to(dest) else ""

## The path to show a player for a file of ours: the copy in shared_dir() when there is one, else the real path on disk.
static func _publish(local: String) -> String:
	var shared := shared_dir()
	if shared != "":
		var dest := shared.path_join(local.get_file())
		if DirAccess.copy_absolute(BmSave.g(local), dest) == OK: return dest
	return BmSave.g(local)

## Every .bmsave waiting to be imported: [{name, path}], newest first.
static func found_imports() -> Array:
	var out: Array = []
	var dirs: Array = [imports_dir()]
	if shared_dir() != "": dirs.append(shared_dir())
	for dir: String in dirs:
		var d := DirAccess.open(dir)
		if d == null: continue
		for f in d.get_files():
			if f.to_lower().ends_with(".bmsave"):
				out.append({"name": f, "path": dir.path_join(f), "time": FileAccess.get_modified_time(dir.path_join(f))})
	out.sort_custom(func(a, b): return a.time > b.time)
	return out

## The one line that says where to put a file.
static func import_hint() -> String:
	var where := shared_dir()
	if where == "":
		DirAccess.make_dir_recursive_absolute(BmSave.g(imports_dir()))
		where = BmSave.g(imports_dir())
	return "Put a .bmsave file in %s and press Import again." % where

static func _native_picker() -> bool:
	return BM.is_device() and DisplayServer.has_feature(DisplayServer.FEATURE_NATIVE_DIALOG_FILE)

# ------------------------------------------------------------------ building
func _px(dp_units: float) -> int: return int(round(dp_units * _dp))

func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	_mobile = BM.is_mobile()
	_dp = BM.dp() if _mobile else 1.0
	add_to_group(BM.GROUP_BACK)
	var pad := _px(16) if _mobile else 24
	var sb := StyleBoxFlat.new(); sb.bg_color = INK; sb.border_color = ASH; sb.set_border_width_all(maxi(1, _px(1))); sb.set_content_margin_all(pad)
	add_theme_stylebox_override("panel", sb)
	if _mobile:
		var th := Theme.new(); th.default_font_size = _px(16)
		theme = th
	var sep := _px(12)
	var outer := VBoxContainer.new(); outer.add_theme_constant_override("separation", sep); add_child(outer)
	# The heading; on a phone Close sits beside it, always in reach, never scrolled away.
	var head := HBoxContainer.new(); outer.add_child(head)
	var h := Label.new(); h.text = "SAVES"; h.add_theme_font_size_override("font_size", _px(22)); h.size_flags_horizontal = Control.SIZE_EXPAND_FILL; head.add_child(h)
	_scroll = ScrollContainer.new(); _scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	outer.add_child(_scroll)
	_body = VBoxContainer.new(); _body.add_theme_constant_override("separation", sep); _body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	if _mobile:   # the scroll bar gets its own lane, clear of the buttons
		var lane := MarginContainer.new(); lane.add_theme_constant_override("margin_right", _px(14)); lane.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		lane.mouse_filter = Control.MOUSE_FILTER_PASS
		_scroll.add_child(lane); lane.add_child(_body)
	else:
		_scroll.add_child(_body)
	var info := _text("Your saves are kept safe automatically. Export them to move to another %s or keep a copy; import to bring a copy back (the current saves are kept first)." % ("device" if _mobile else "computer"))
	info.add_theme_color_override("font_color", ASH)
	_row = BoxContainer.new(); _row.add_theme_constant_override("separation", _px(8)); _body.add_child(_row)
	_button(_row, "Export saves..." if not _mobile else "Export saves", _export)
	_button(_row, "Import saves..." if not _mobile else "Import saves", _import)
	if not _mobile:   # a phone has no folder window to open
		_button(_row, "Open save folder", func(): OS.shell_open(BmSave.g(BmSave.root)))
	_pick = VBoxContainer.new(); _pick.add_theme_constant_override("separation", _px(8)); _pick.visible = false; _body.add_child(_pick)
	_status = _text(""); _status.visible = false
	_text("Automatic snapshots (newest first). %s" % ("Choose one, then go back to it." if _mobile else "Double-click one to go back to it."))
	_list = ItemList.new(); _list.item_activated.connect(_restore); _body.add_child(_list)
	if _mobile:
		_list.auto_height = true
		_list.mouse_filter = Control.MOUSE_FILTER_PASS
		_list.add_theme_constant_override("v_separation", _px(TOUCH_DP - 22))   # a row is a touch target
		_list.item_selected.connect(func(_i: int): _restore_btn.disabled = false)
		_restore_btn = _button(_body, "Go back to this snapshot", func():
			var sel := _list.get_selected_items()
			if sel.size() > 0: _restore(sel[0]))
		_restore_btn.disabled = true
	else:
		_list.custom_minimum_size = Vector2(0, 150)
	_close = _button(head if _mobile else _body, "Close", func(): closed.emit())
	if _mobile: _close.size_flags_horizontal = Control.SIZE_SHRINK_END; _close.custom_minimum_size.x = _px(96)
	_refresh()
	if not _mobile:
		_dialog = FileDialog.new(); _dialog.access = FileDialog.ACCESS_FILESYSTEM; _dialog.use_native_dialog = true
		_dialog.add_filter("*.bmsave", "BLACKMETAL saves"); add_child(_dialog)
	for n in BmSave.notices: _say(n)
	_close.grab_focus()
	get_viewport().size_changed.connect(_fit)
	_body.minimum_size_changed.connect(_fit_soon)
	_fit()
	_fit_soon()

func _text(t: String) -> Label:
	var l := Label.new(); l.text = t; l.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	l.mouse_filter = Control.MOUSE_FILTER_PASS
	_body.add_child(l)
	return l

func _button(to: Node, text: String, action: Callable) -> Button:
	var b := Button.new(); b.text = text; b.pressed.connect(action)
	if _mobile:
		b.custom_minimum_size = Vector2(_px(TOUCH_DP), _px(TOUCH_DP))
		b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		b.mouse_filter = Control.MOUSE_FILTER_PASS   # a drag that starts on a button still scrolls
		b.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		b.clip_text = true
		for state in ["normal", "hover", "pressed", "disabled", "focus"]:   # a button a thumb can see the edges of
			var box := StyleBoxFlat.new()
			box.bg_color = Color("#3a352d") if state == "pressed" else Color("#24211c")
			box.border_color = Color("#ece6da") if state == "focus" else Color(ASH, 0.25 if state == "disabled" else 0.7)
			box.set_border_width_all(maxi(1, _px(1))); box.set_content_margin_all(_px(8))
			if state == "focus": box.draw_center = false
			b.add_theme_stylebox_override(state, box)
	to.add_child(b)
	return b

# ------------------------------------------------------------------ placing
func _fit_soon() -> void:
	if not _fitting:
		_fitting = true
		_fit.call_deferred()

## Size and place from the viewport, inside the safe area: a sheet on a phone, a card on a tablet, a box on a desktop.
func _fit() -> void:
	_fitting = false
	if not is_inside_tree() or get_parent() is Container: return
	var area: Rect2 = BM.safe_rect()
	var gap := float(_px(12)) if _mobile else 16.0
	var room := (area.size - Vector2(gap, gap) * 2.0).max(Vector2(64, 64))
	var upright := area.size.y > area.size.x
	var want_w := 560.0
	if _mobile:
		want_w = room.x if BM.form() == "phone" and upright else float(_px(640))
		_row.vertical = minf(want_w, room.x) < _px(520)   # three words do not fit a touch button side by side on a narrow phone
	var w := minf(want_w, room.x)
	set_anchors_preset(Control.PRESET_TOP_LEFT)
	custom_minimum_size = Vector2.ZERO
	size = Vector2(w, 0)
	# The height the content asks for at this width, up to the room there is; past that it scrolls.
	var chrome := get_combined_minimum_size().y - _scroll.get_combined_minimum_size().y
	var need := chrome + (_scroll.get_child(0) as Control).get_combined_minimum_size().y + 2.0
	var hgt := minf(need, room.y)
	if _mobile and BM.form() == "phone" and upright: hgt = maxf(hgt, minf(room.y, room.x * 1.2))
	size = Vector2(w, hgt)
	position = (area.position + (area.size - size) * 0.5).round()

# ------------------------------------------------------------------ closing
## Android's Back (through BM), Esc and a gamepad's B all close the panel.
func bm_back() -> void:
	closed.emit()

func _unhandled_input(e: InputEvent) -> void:
	var esc: bool = e is InputEventKey and e.pressed and not e.echo and e.keycode == KEY_ESCAPE
	var b: bool = e is InputEventJoypadButton and e.pressed and e.button_index == JOY_BUTTON_B
	if esc or b or e.is_action_pressed("ui_cancel"):
		get_viewport().set_input_as_handled(); closed.emit()

func _say(t: String) -> void:
	_status.text = t
	_status.visible = t != ""
	_fit_soon()

func _refresh() -> void:
	_list.clear()
	if _restore_btn != null: _restore_btn.disabled = true
	for s in BmSave.snapshots():
		var n: String = s.name.trim_suffix(".bmsave")
		_list.add_item("%s-%s-%s  %s:%s:%s  (%s)" % [n.substr(0, 4), n.substr(4, 2), n.substr(6, 2), n.substr(9, 2), n.substr(11, 2), n.substr(13, 2), n.get_slice("-", 3) if n.count("-") >= 3 else "auto"])
		_list.set_item_metadata(_list.item_count - 1, s.path)

# ------------------------------------------------------------------ export
func _export() -> void:
	if _mobile: return _export_mobile()
	_dialog.file_mode = FileDialog.FILE_MODE_SAVE_FILE
	_dialog.current_file = export_name()
	for c in _dialog.file_selected.get_connections(): _dialog.file_selected.disconnect(c.callable)
	_dialog.file_selected.connect(func(p: String):
		var dest := p if p.ends_with(".bmsave") else p + ".bmsave"
		_say("Saved your saves to %s." % dest if BmSave.export_to(dest) else "That did not work: %s" % BmSave.last_error))
	_dialog.popup_centered_ratio(0.6)

## The file is made and checked in our own folder first, so the export has happened whatever the system's picker then does.
func _export_mobile() -> void:
	_clear_pick()
	var local := export_local()
	if local == "":
		_say("That did not work: %s" % BmSave.last_error)
		return
	var shown := _publish(local)
	_say("Saved your saves to %s." % shown)
	if not _native_picker(): return
	var cb := func(ok: bool, paths: PackedStringArray, _filter: int): _exported.call_deferred(ok, paths, local, shown)
	if DisplayServer.file_dialog_show("Export saves", "", local.get_file(), false, DisplayServer.FILE_DIALOG_MODE_SAVE_FILE, PackedStringArray(), cb) != OK:
		_say("Saved your saves to %s. (The system's file picker did not open.)" % shown)

## The player chose a place in the system's picker (on Android a content:// address): copy the checked file there.
func _exported(ok: bool, paths: PackedStringArray, local: String, shown: String) -> void:
	if not ok or paths.is_empty():
		_say("Saved your saves to %s." % shown)
		return
	var data := FileAccess.get_file_as_bytes(local)
	var f := FileAccess.open(paths[0], FileAccess.WRITE)
	var good := f != null and data.size() > 0
	if good:
		good = f.store_buffer(data) and f.get_error() == OK
		f.close()
	if good: _say("Saved your saves where you chose. A copy is also at %s." % shown)
	else: _say("Could not write to the place you chose. Your saves are at %s." % shown)

# ------------------------------------------------------------------ import
func _import() -> void:
	if _mobile: return _import_mobile()
	_dialog.file_mode = FileDialog.FILE_MODE_OPEN_FILE
	for c in _dialog.file_selected.get_connections(): _dialog.file_selected.disconnect(c.callable)
	_dialog.file_selected.connect(func(p: String): _after_import(BmSave.import_from(p)))
	_dialog.popup_centered_ratio(0.6)

func _import_mobile() -> void:
	if _native_picker():
		var cb := func(ok: bool, paths: PackedStringArray, _filter: int): _picked.call_deferred(ok, paths)
		# No filter: Android knows no type for .bmsave and would grey every file out. The file is checked whole anyway.
		if DisplayServer.file_dialog_show("Import saves", "", "", false, DisplayServer.FILE_DIALOG_MODE_OPEN_FILE, PackedStringArray(), cb) == OK:
			return
	_show_found()

## A file from the system's picker is copied into our own folder first: a content:// address can be read once, not zipped from.
func _picked(ok: bool, paths: PackedStringArray) -> void:
	if not ok or paths.is_empty():
		_show_found()
		return
	var data := FileAccess.get_file_as_bytes(paths[0])
	if data.is_empty():
		_show_found("That file could not be read. ")
		return
	var copy := imports_dir().path_join("picked.bmsave")
	DirAccess.make_dir_recursive_absolute(BmSave.g(imports_dir()))
	var f := FileAccess.open(copy, FileAccess.WRITE)
	if f == null:
		_show_found("That file could not be copied. ")
		return
	f.store_buffer(data); f.close()
	var r := BmSave.import_from(copy)
	DirAccess.remove_absolute(BmSave.g(copy))
	_after_import(r)

func _clear_pick() -> void:
	for c in _pick.get_children(): c.queue_free()
	_pick.visible = false

## The list of .bmsave files found in our folders, each a button; with the line that says where to put one.
func _show_found(before := "") -> void:
	_clear_pick()
	var found := found_imports()
	_say(before + (import_hint() if found.is_empty() else "Choose a file to import. " + import_hint()))
	for item in found:
		var path: String = item.path
		_button(_pick, item.name, func():
			_clear_pick()
			_after_import(BmSave.import_from(path)))
	_pick.visible = not found.is_empty()
	_fit_soon()

func _restore(i: int) -> void:
	_after_import(BmSave.import_from(str(_list.get_item_metadata(i))))

func _after_import(r: Dictionary) -> void:
	imported.emit(r)
	_refresh()
	_say(r.message + ("  Restart the game to load them." if r.ok else ""))
	_fit_soon()
