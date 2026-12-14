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
		run_tests()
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

	wipe(BmSave.root); wipe("user://bm_test_export")
	print("%d checks, %d failed" % [checks, fails])
	quit(1 if fails > 0 else 0)
