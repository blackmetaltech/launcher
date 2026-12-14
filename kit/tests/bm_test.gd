extends SceneTree
## run with kit/test.sh
var fails := 0
var checks := 0

func ok(cond: bool, what: String) -> void:
	checks += 1
	if cond: print("  ok   ", what)
	else: fails += 1; print("  FAIL ", what)

func wipe(dir: String) -> void:
	var d := DirAccess.open(dir)
	if d == null: return
	for f in d.get_files(): d.remove(f)
	for s in d.get_directories(): wipe(dir.path_join(s)); d.remove(s)

func put(rel: String, text: String) -> void:
	BmSave.write_text(BmSave.root.path_join(rel), text, 3)

func get_(rel: String) -> String:
	return FileAccess.get_file_as_string(BmSave.root.path_join(rel))

var started := false

func _process(_delta: float) -> bool:
	if not started:
		started = true
		run_tests()   # a coroutine: the panel checks wait for frames
	return false

func run_tests() -> void:
	BmSave.root = "user://bm_test_root/"
	wipe(BmSave.root); BmSave.notices.clear()

	print("atomic writes")
	put("career.json", '{"level": 1}')
	put("career.json", '{"level": 2}')
	put("career.json", '{"level": 3}')
	ok(get_("career.json") == '{"level": 3}', "the newest write is the file")
	ok(FileAccess.get_file_as_string(BmSave.root + "career.json.bak1") == '{"level": 2}', "bak1 is the one before")
	ok(not FileAccess.file_exists(BmSave.root + "career.json.tmp"), "no temp file is left behind")
	ok(BmSave.read_text(BmSave.root + "career.json") == '{"level": 3}', "read_text reads it")

	print("the save set")
	put("settings.cfg", "[a]\nx=1\n")
	put("saves/slot1.json", '{"s": 1}')
	DirAccess.make_dir_recursive_absolute(BmSave.g(BmSave.root + "logs"))
	FileAccess.open(BmSave.root + "logs/game.log", FileAccess.WRITE).store_string("noise")
	var c := BmSave.collect()
	ok("career.json" in c and "settings.cfg" in c and "saves/slot1.json" in c, "saves are found")
	ok(not ("logs/game.log" in c) and not ("career.json.bak1" in c), "logs and backups are not part of it")

	print("healing")
	var f := FileAccess.open(BmSave.root + "career.json", FileAccess.WRITE); f.store_string('{"level": 3, '); f.close()   # cut off mid-write
	var rep := BmSave.heal()
	ok(rep.size() == 1 and rep[0].from == "backup 1", "a damaged file comes back from its backup")
	ok(JSON.parse_string(get_("career.json")) != null, "and parses again")
	ok(BmSave.notices.size() > 0, "the player is told")
	var snap := BmSave.snapshot("test")
	ok(snap != "" and FileAccess.file_exists(snap), "a snapshot is made")
	for i in range(1, 4): DirAccess.remove_absolute(BmSave.g(BmSave.root + "saves/slot1.json.bak%d" % i))
	f = FileAccess.open(BmSave.root + "saves/slot1.json", FileAccess.WRITE); f.close()   # emptied: a power cut
	rep = BmSave.heal()
	ok(rep.size() == 1 and rep[0].from == "snapshot", "with no backup it comes back from a snapshot")
	ok(get_("saves/slot1.json") == '{"s": 1}', "with its content")
	f = FileAccess.open(BmSave.root + "settings.cfg", FileAccess.WRITE); f.store_string("[a\nx="); f.close()
	for i in range(1, 4): DirAccess.remove_absolute(BmSave.g(BmSave.root + "settings.cfg.bak%d" % i))
	for s in BmSave.snapshots(): DirAccess.remove_absolute(BmSave.g(s.path))
	rep = BmSave.heal()
	ok(rep.size() == 1 and rep[0].action == "quarantined", "with nothing to restore from it is set aside, not deleted")
	ok(DirAccess.get_files_at(BmSave.quarantine_dir()).size() >= 2, "the damaged files are kept in quarantine")

	print("export and import")
	put("settings.cfg", "[a]\nx=2\n")
	var out := "user://bm_test_export/one.bmsave"
	ok(BmSave.export_to(out), "export works")
	var info := BmSave.inspect(out)
	ok(info.ok and info.files.has("career.json") and info.files.has("saves/slot1.json"), "the export holds the set and checks out")
	put("career.json", '{"level": 99}')
	put("extra.json", '{"extra": true}')
	var r := BmSave.import_from(out)
	ok(r.ok, "import works: " + r.message)
	ok(JSON.parse_string(get_("career.json")).level == 2, "the saves are the exported ones")
	ok(not FileAccess.file_exists(BmSave.root + "extra.json"), "files that were not in the export are gone from the set")
	var before := ""
	for s in BmSave.snapshots(): if "before-import" in s.name: before = s.path
	ok(before != "" and BmSave.inspect(before).files.has("extra.json"), "and the saves from before are kept in a snapshot")

	print("refusals")
	var bytes := FileAccess.get_file_as_bytes(out)
	var refused := 0
	var wrong := 0
	for p in range(0, bytes.size(), 1 if bytes.size() < 4000 else 7):
		var b := bytes.duplicate(); b[p] = b[p] ^ 0x01
		var t := FileAccess.open("user://bm_test_export/bad.bmsave", FileAccess.WRITE); t.store_buffer(b); t.close()
		var got := BmSave.inspect("user://bm_test_export/bad.bmsave")
		if not got.ok: refused += 1
		else:
			for k in info.files: if not got.files.has(k) or got.files[k] != info.files[k]: wrong += 1
	ok(refused > 0, "damaged copies are refused (%d of %d single-byte flips)" % [refused, bytes.size()])
	ok(wrong == 0, "and no flip is ever accepted with different content")
	FileAccess.open("user://bm_test_export/notzip.bmsave", FileAccess.WRITE).store_string("hello")
	ok(not BmSave.import_from("user://bm_test_export/notzip.bmsave").ok, "a file that is no save is refused")
	var z := ZIPPacker.new(); z.open("user://bm_test_export/evil.bmsave")
	var evil := {"format": 1, "game": BmSave.game_info().game, "files": {"../../escape.json": {"sha256": "x", "size": 1}}}
	z.start_file("manifest.json"); z.write_file(JSON.stringify(evil).to_utf8_buffer()); z.close_file(); z.close()
	ok(not BmSave.import_from("user://bm_test_export/evil.bmsave").ok, "a path that climbs out of the folder is refused")
	z = ZIPPacker.new(); z.open("user://bm_test_export/other.bmsave")
	z.start_file("manifest.json"); z.write_file(JSON.stringify({"format": 1, "game": "someothergame", "title": "OTHER", "files": {}}).to_utf8_buffer()); z.close_file(); z.close()
	ok(not BmSave.import_from("user://bm_test_export/other.bmsave").ok, "another game's file is refused")
	z = ZIPPacker.new(); z.open("user://bm_test_export/future.bmsave")
	z.start_file("manifest.json"); z.write_file(JSON.stringify({"format": 99, "game": BmSave.game_info().game, "files": {}}).to_utf8_buffer()); z.close_file(); z.close()
	ok(not BmSave.import_from("user://bm_test_export/future.bmsave").ok, "a newer format is refused")
	ok(JSON.parse_string(get_("career.json")).level == 2, "refusals leave the saves alone")

	print("skip list, temp sweep, write_config")
	var cf := ConfigFile.new(); cf.set_value("a", "b", 1)
	ok(BmSave.write_config(BmSave.root + "cfgtest.cfg", cf), "write_config writes atomically")
	FileAccess.open(BmSave.root + "junk.json.tmp", FileAccess.WRITE).store_string("half")
	BmSave.skip = ["guarded.json"]
	put("guarded.json", '{"g": 1}')
	var gf := FileAccess.open(BmSave.root + "guarded.json", FileAccess.WRITE); gf.store_string("{bad"); gf.close()
	BmSave.heal()
	ok(not FileAccess.file_exists(BmSave.root + "junk.json.tmp"), "a leftover .tmp is swept")
	ok(get_("guarded.json") == "{bad", "a skipped file is not touched by heal")
	BmSave.skip = []
	DirAccess.remove_absolute(BmSave.g(BmSave.root + "guarded.json"))

	print("snapshots rotate and do not repeat")
	var n0 := BmSave.snapshots().size()
	BmSave.snapshot("a"); var n1 := BmSave.snapshots().size()
	BmSave.snapshot("b")
	ok(BmSave.snapshots().size() == n1, "nothing changed, no new snapshot")
	for i in 20:
		put("tick.json", '{"i": %d}' % i)
		BmSave.snapshot("t")
	ok(BmSave.snapshots().size() <= BmSave.KEEP_SNAPSHOTS, "only the newest %d are kept" % BmSave.KEEP_SNAPSHOTS)

	print("launch contract")
	var bm := get_root().get_node_or_null("BM")
	ok(bm != null, "the BM autoload is there")
	if bm != null:
		ok(bm.settings.get("quality") == "low" and int(bm.settings.get("vsync", 1)) == 0 and is_equal_approx(float(bm.settings.get("render_scale", 0)), 0.75), "--bm-* arguments are read")
		ok(bm.slug() == "kittest", "the slug is the project's name")

	if bm != null:
		print("phones and tablets")
		var sm: Dictionary = bm.safe_margins()
		ok(sm.keys().size() == 4 and sm.left == 0.0 and sm.top == 0.0 and sm.right == 0.0 and sm.bottom == 0.0, "safe_margins is all zero off a phone")
		ok(bm.safe_rect() == get_root().get_visible_rect(), "safe_rect is then the whole viewport")
		ok(not bm.is_mobile() and bm.form() == "desktop" and bm.dp() == 1.0, "a desktop is a desktop")
		ok(bm.has_signal("back_requested") and bm.has_signal("focus_lost") and bm.has_signal("focus_gained"), "the signals are there")
		var seen := {"back": 0, "lost": 0, "gained": 0}
		bm.back_requested.connect(func(): seen.back += 1)
		bm.focus_lost.connect(func(): seen.lost += 1)
		bm.focus_gained.connect(func(): seen.gained += 1)
		bm.notification(Node.NOTIFICATION_WM_GO_BACK_REQUEST)
		ok(seen.back == 1, "Back reaches the game as back_requested")
		bm.notification(Node.NOTIFICATION_APPLICATION_FOCUS_OUT)
		bm.notification(Node.NOTIFICATION_APPLICATION_PAUSED)
		ok(seen.lost == 1, "focus out and pause together are one focus_lost")
		bm.notification(Node.NOTIFICATION_APPLICATION_RESUMED)
		bm.notification(Node.NOTIFICATION_APPLICATION_FOCUS_IN)
		ok(seen.gained == 1 and seen.lost == 1, "and one focus_gained on the way back")
		# going to the background snapshots the saves (BM is quiet in a test run: switch that off for a moment)
		put("pause.json", '{"p": 1}')
		var had := BmSave.snapshots().size()
		bm.quiet = false; bm._pause_snap_at = -1.0e12
		bm.notification(Node.NOTIFICATION_APPLICATION_PAUSED)
		var newest: String = BmSave.snapshots()[0].name if BmSave.snapshots().size() > 0 else ""
		ok("pause" in newest, "going to the background takes a snapshot")
		put("pause.json", '{"p": 2}')
		bm.notification(Node.NOTIFICATION_APPLICATION_RESUMED)
		bm.notification(Node.NOTIFICATION_APPLICATION_PAUSED)
		var again := 0
		for s in BmSave.snapshots(): if "pause" in s.name: again += 1
		ok(again == 1, "but not again within the same half minute")
		bm.notification(Node.NOTIFICATION_APPLICATION_RESUMED)
		bm.quiet = true
		ok(bm.msaa_for(8, true) == 2 and bm.msaa_for(4, true) == 2 and bm.msaa_for(2, true) == 2 and bm.msaa_for(0, true) == 0, "a phone gets 2x MSAA at most")
		ok(bm.msaa_for(8, false) == 8 and bm.msaa_for(3, false) == 0, "a desktop gets what was asked")
		ok(bm.scaling_for("high", true) == Viewport.SCALING_3D_MODE_BILINEAR and bm.scaling_for("high", false) == Viewport.SCALING_3D_MODE_FSR2, "no FSR2 on a phone")

		print("the saves panel")
		# loaded here, not named: a -s script is compiled before the BM autoload has its name, and the panel uses it
		var Panel: GDScript = load("res://addons/blackmetal/bm_saves_panel.gd")
		var sizes := [Vector2i(1280, 720), Vector2i(720, 1280), Vector2i(1080, 2400), Vector2i(844, 390), Vector2i(2560, 1600)]
		for mode in ["", "phone", "tablet"]:
			OS.set_environment("BM_FORCE_MOBILE", mode)
			for sz: Vector2i in sizes:
				if (mode == "tablet") != (sz == Vector2i(2560, 1600)) and mode != "": continue
				get_root().size = sz
				await process_frame
				var panel: Control = Panel.open(get_root())
				await process_frame
				await process_frame
				var view := get_root().get_visible_rect()
				var pr: Rect2 = panel.get_global_rect()
				var inside := view.grow(1.0).encloses(pr) and pr.size.x >= 64.0 and pr.size.y >= 64.0
				var targets := true
				if mode != "":
					for b in panel.find_children("*", "Button", true, false):
						if (b as Button).size.y < Panel.TOUCH_DP - 0.5: targets = false
				var folder := false
				for b in panel.find_children("*", "Button", true, false): if "folder" in (b as Button).text: folder = true
				ok(inside and targets and folder == (mode == ""), "builds at %dx%d as %s (%dx%d)" % [sz.x, sz.y, mode if mode != "" else "desktop", pr.size.x, pr.size.y])
				if mode == "phone" and sz == Vector2i(720, 1280):
					ok(bm.is_mobile() and bm.form() == "phone", "BM_FORCE_MOBILE makes a phone of it")
					var before_back: int = seen.back
					bm.notification(Node.NOTIFICATION_WM_GO_BACK_REQUEST)
					await process_frame
					await process_frame
					ok(not is_instance_valid(panel) and seen.back == before_back, "Back closes the panel and the game does not hear of it")
					panel = Panel.open(get_root())
					await process_frame
					panel._export()
					var made: String = Panel.exports_dir().path_join(Panel.export_name())
					ok(FileAccess.file_exists(made) and BmSave.inspect(made).ok, "Export on a phone writes a checked file into bm/exports")
					ok(BmSave.g(made) in panel._status.text, "and says exactly where")
					panel._import()
					ok(BmSave.g(Panel.imports_dir()) in panel._status.text, "Import with nothing to import says where to put a file")
					DirAccess.make_dir_recursive_absolute(BmSave.g(Panel.imports_dir()))
					DirAccess.copy_absolute(BmSave.g(made), BmSave.g(Panel.imports_dir().path_join("mine.bmsave")))
					put("career.json", '{"level": 77}')
					panel._import()
					await process_frame
					var offered: Array = panel._pick.get_children().filter(func(c): return c is Button and not c.is_queued_for_deletion())
					ok(offered.size() == 1 and (offered[0] as Button).text == "mine.bmsave", "a file put there is offered")
					var got_r := {}
					panel.imported.connect(func(res): got_r.merge(res))
					(offered[0] as Button).pressed.emit()
					ok(got_r.get("ok", false) and JSON.parse_string(get_("career.json")).level != 77, "and choosing it imports it")
				if is_instance_valid(panel):
					var ev := InputEventKey.new(); ev.keycode = KEY_ESCAPE; ev.pressed = true
					panel._unhandled_input(ev)
					await process_frame
					await process_frame
					if is_instance_valid(panel): ok(false, "Esc closes the panel")
		OS.set_environment("BM_FORCE_MOBILE", "")
		var local: String = Panel.export_local("named.bmsave")
		ok(local == BmSave.root.path_join("bm/exports/named.bmsave") and FileAccess.file_exists(local), "export_local writes to bm/exports under the save root")
		var leaked := false
		for rel in BmSave.collect(): if rel.begins_with("bm/"): leaked = true
		ok(not leaked, "exports and imports are never part of the save set")

	wipe(BmSave.root); wipe("user://bm_test_export")
	print("%d checks, %d failed" % [checks, fails])
	quit(1 if fails > 0 else 0)
