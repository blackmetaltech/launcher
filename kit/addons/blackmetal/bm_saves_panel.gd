class_name BmSavesPanel
extends PanelContainer
## A small panel for a game's menu: Export saves, Import saves, and the automatic snapshots to go back to.
##   BmSavesPanel.open(self)   # adds it, centred, to any Control or CanvasLayer parent; it closes itself
## It never changes a save without telling the player what it did, and an import is checked whole before it starts.

signal closed
signal imported(result)   ## after an import or a restore (result: {ok, message, restored}); a game may reload its state here

var _status: Label
var _list: ItemList
var _dialog: FileDialog

static func open(parent: Node) -> BmSavesPanel:
	var p := BmSavesPanel.new()
	var layer := CanvasLayer.new(); layer.layer = 150
	layer.add_child(p)
	parent.add_child(layer)
	p.closed.connect(layer.queue_free)
	return p

func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	set_anchors_preset(Control.PRESET_CENTER)
	var sb := StyleBoxFlat.new(); sb.bg_color = Color("#14120f"); sb.border_color = Color("#a39e94"); sb.set_border_width_all(1); sb.set_content_margin_all(24)
	add_theme_stylebox_override("panel", sb)
	custom_minimum_size = Vector2(560, 0)
	var v := VBoxContainer.new(); v.add_theme_constant_override("separation", 12); add_child(v)
	var h := Label.new(); h.text = "SAVES"; h.add_theme_font_size_override("font_size", 22); v.add_child(h)
	var info := Label.new(); info.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	info.text = "Your saves are kept safe automatically. Export them to move to another computer or keep a copy; import to bring a copy back (the current saves are kept first)."
	info.add_theme_color_override("font_color", Color("#a39e94")); v.add_child(info)
	var row := HBoxContainer.new(); row.add_theme_constant_override("separation", 8); v.add_child(row)
	var ex := Button.new(); ex.text = "Export saves..."; ex.pressed.connect(_export); row.add_child(ex)
	var im := Button.new(); im.text = "Import saves..."; im.pressed.connect(_import); row.add_child(im)
	var fo := Button.new(); fo.text = "Open save folder"; fo.pressed.connect(func(): OS.shell_open(BmSave.g(BmSave.root))); row.add_child(fo)
	var lh := Label.new(); lh.text = "Automatic snapshots (newest first). Double-click one to go back to it."; v.add_child(lh)
	_list = ItemList.new(); _list.custom_minimum_size = Vector2(0, 150); _list.item_activated.connect(_restore); v.add_child(_list)
	_status = Label.new(); _status.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART; v.add_child(_status)
	var close := Button.new(); close.text = "Close"; close.pressed.connect(func(): closed.emit()); v.add_child(close)
	_refresh()
	_dialog = FileDialog.new(); _dialog.access = FileDialog.ACCESS_FILESYSTEM; _dialog.use_native_dialog = true
	_dialog.add_filter("*.bmsave", "BLACKMETAL saves"); add_child(_dialog)
	for n in BmSave.notices: _say(n)
	close.grab_focus()

func _unhandled_key_input(e: InputEvent) -> void:
	if e is InputEventKey and e.pressed and e.keycode == KEY_ESCAPE:
		get_viewport().set_input_as_handled(); closed.emit()

func _say(t: String) -> void: _status.text = t

func _refresh() -> void:
	_list.clear()
	for s in BmSave.snapshots():
		var n: String = s.name.trim_suffix(".bmsave")
		_list.add_item("%s-%s-%s  %s:%s:%s  (%s)" % [n.substr(0, 4), n.substr(4, 2), n.substr(6, 2), n.substr(9, 2), n.substr(11, 2), n.substr(13, 2), n.get_slice("-", 3) if n.count("-") >= 3 else "auto"])
		_list.set_item_metadata(_list.item_count - 1, s.path)

func _export() -> void:
	_dialog.file_mode = FileDialog.FILE_MODE_SAVE_FILE
	_dialog.current_file = "%s-saves-%s.bmsave" % [BmSave.game_info().game, Time.get_date_string_from_system()]
	for c in _dialog.file_selected.get_connections(): _dialog.file_selected.disconnect(c.callable)
	_dialog.file_selected.connect(func(p: String):
		var dest := p if p.ends_with(".bmsave") else p + ".bmsave"
		_say("Saved your saves to %s." % dest if BmSave.export_to(dest) else "That did not work: %s" % BmSave.last_error))
	_dialog.popup_centered_ratio(0.6)

func _import() -> void:
	_dialog.file_mode = FileDialog.FILE_MODE_OPEN_FILE
	for c in _dialog.file_selected.get_connections(): _dialog.file_selected.disconnect(c.callable)
	_dialog.file_selected.connect(func(p: String): _after_import(BmSave.import_from(p)))
	_dialog.popup_centered_ratio(0.6)

func _restore(i: int) -> void:
	_after_import(BmSave.import_from(str(_list.get_item_metadata(i))))

func _after_import(r: Dictionary) -> void:
	imported.emit(r)
	_refresh()
	_say(r.message + ("  Restart the game to load them." if r.ok else ""))
