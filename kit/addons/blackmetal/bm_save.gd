class_name BmSave
extends RefCounted
## Saves that are not lost.
##
## The games write their files in their own ways (a config file here, JSON from the engine there). This does not change how: it
## watches the whole save set in user:// and keeps it safe around them.
##
##  write_text / write_bytes  an atomic write for any code that wants one: temp file, read back, three rotating backups, rename.
##  heal()                    at start: every .json and .cfg file must parse; one that does not is moved aside (never deleted)
##                            and replaced by its newest good backup or snapshot.
##  snapshot()                the whole save set, verified, as one .bmsave file, rotated; mirrored to the launcher's save folder.
##  export_to / import_from   the same file by hand, to move saves to another computer or keep them. An import is checked whole
##                            first (format, game, every checksum), the current saves are snapshotted, then replaced.
##
## A .bmsave file is a zip: manifest.json {format, game, title, version, created, files{path: {sha256, size}}} and files/<path>.

const FORMAT := 1
const BACKUPS := 3
const KEEP_SNAPSHOTS := 12
const MAX_FILE := 64 * 1024 * 1024
## Never part of the save set: logs, caches, our own folder, anything temporary.
const SKIP_DIRS := ["logs", "shader_cache", "vulkan", "cache", "bm", "bm_test", "exports", "crash"]
const SKIP_SUFFIXES := [".tmp", ".lock", ".log"]

static var root := "user://"                 ## where the save set lives (tests point it elsewhere)
static var notices: Array = []               ## sentences for the player, newest last
static var last_error := ""
static var heal_enabled := true              ## a game with its own healing switches this off, or lists files in skip
static var skip: Array = []                  ## paths (relative to root) that heal() and import never touch: the game guards them itself

## ConfigFile -> atomic write with backups. The usual replacement for cfg.save(path).
static func write_config(path: String, cfg: ConfigFile, backups := BACKUPS) -> bool:
	return write_text(path, cfg.encode_to_text(), backups)

static func g(path: String) -> String: return ProjectSettings.globalize_path(path)
static func state_dir() -> String: return root.path_join("bm")
static func snapshot_dir() -> String: return state_dir().path_join("snapshots")
static func quarantine_dir() -> String: return state_dir().path_join("quarantine")
static func stamp() -> String:
	var t := Time.get_datetime_dict_from_system()
	return "%04d%02d%02d-%02d%02d%02d-%03d" % [t.year, t.month, t.day, t.hour, t.minute, t.second, Time.get_ticks_msec() % 1000]

static func note(msg: String) -> void:
	notices.append(msg)
	push_warning("[BM] " + msg)

# ------------------------------------------------------------------ atomic writes
static func write_text(path: String, text: String, backups := BACKUPS) -> bool:
	return write_bytes(path, text.to_utf8_buffer(), backups)

## Temp file, read back to the byte, backups rotated, rename over the original (atomic on one file system).
static func write_bytes(path: String, data: PackedByteArray, backups := BACKUPS) -> bool:
	DirAccess.make_dir_recursive_absolute(g(path.get_base_dir()))
	var tmp := path + ".tmp"
	var f := FileAccess.open(tmp, FileAccess.WRITE)
	if f == null:
		return _fail("could not open %s (%s)" % [g(tmp), error_string(FileAccess.get_open_error())])
	f.store_buffer(data); f.flush()
	var err := f.get_error(); f.close()
	if err != OK or FileAccess.get_file_as_bytes(tmp).size() != data.size():
		DirAccess.remove_absolute(g(tmp))
		return _fail("the write to %s did not complete" % g(path))
	if backups > 0 and FileAccess.file_exists(path):
		_rotate(path, backups)
	var rn := DirAccess.rename_absolute(g(tmp), g(path))
	if rn != OK:
		DirAccess.remove_absolute(g(tmp))
		return _fail("could not put %s in place (%s)" % [g(path), error_string(rn)])
	return true

static func _bak(path: String, i: int) -> String: return "%s.bak%d" % [path, i]

static func _rotate(path: String, backups: int) -> void:
	if FileAccess.file_exists(_bak(path, backups)): DirAccess.remove_absolute(g(_bak(path, backups)))
	for i in range(backups - 1, 0, -1):
		if FileAccess.file_exists(_bak(path, i)): DirAccess.rename_absolute(g(_bak(path, i)), g(_bak(path, i + 1)))
	DirAccess.copy_absolute(g(path), g(_bak(path, 1)))

static func _fail(why: String) -> bool:
	last_error = why
	note("Could not save: " + why + ". Check that the disk is not full or read-only.")
	return false

## The text of a file, or of its newest readable backup. "" when neither exists.
static func read_text(path: String) -> String:
	for p in [path, _bak(path, 1), _bak(path, 2), _bak(path, 3)]:
		if FileAccess.file_exists(p):
			var t := FileAccess.get_file_as_string(p)
			if t != "" and (not _is_structured(path) or is_valid_text(path, t)): return t
	return ""

# ------------------------------------------------------------------ the save set
static func collect() -> Array:
	var out: Array = []
	_walk(root, "", out)
	out.sort()
	return out

static func _walk(base: String, rel: String, out: Array) -> void:
	var d := DirAccess.open(base.path_join(rel) if rel != "" else base)
	if d == null: return
	d.list_dir_begin()
	var name := d.get_next()
	while name != "":
		var r := name if rel == "" else rel.path_join(name)
		if d.current_is_dir():
			if not (name in SKIP_DIRS) and not name.begins_with("."): _walk(base, r, out)
		elif _is_save_file(name):
			out.append(r)
		name = d.get_next()
	d.list_dir_end()

static func _is_save_file(name: String) -> bool:
	if name.begins_with("."): return false
	for s in SKIP_SUFFIXES:
		if name.ends_with(s): return false
	if ".bak" in name or ".corrupt-" in name or ".tmp" in name: return false
	return true

static func _is_structured(path: String) -> bool:
	return path.ends_with(".json") or path.ends_with(".cfg")

static func is_valid_text(path: String, text: String) -> bool:
	if path.ends_with(".json"):
		return text.strip_edges() != "" and JSON.new().parse(text) == OK
	if path.ends_with(".cfg"):
		return text.strip_edges() != "" and ConfigFile.new().parse(text) == OK
	return true

static func is_valid_file(path: String) -> bool:
	if not FileAccess.file_exists(path): return false
	if _is_structured(path): return is_valid_text(path, FileAccess.get_file_as_string(path))
	return true

# ------------------------------------------------------------------ healing
## Check every structured file; repair what is damaged. Returns [{file, action, from}] for what it did.
static func heal() -> Array:
	var done: Array = []
	if not heal_enabled: return done
	_sweep_temp(root, 0)
	for rel in collect():
		var path := root.path_join(rel)
		if rel in skip or not _is_structured(rel) or is_valid_file(path): continue
		var moved := quarantine(path)
		var from := ""
		for i in range(1, BACKUPS + 1):
			if is_valid_file(_bak(path, i)):
				if DirAccess.copy_absolute(g(_bak(path, i)), g(path)) == OK: from = "backup %d" % i
				break
		if from == "":
			var data := latest_good_copy(rel)
			if data.size() > 0 and write_bytes(path, data, 0): from = "snapshot"
		if from != "":
			note("%s was damaged; it has been restored from its %s. The damaged file is kept at %s." % [rel, from, g(moved)])
			done.append({"file": rel, "action": "restored", "from": from})
		else:
			note("%s is damaged and no good copy exists. It was moved to %s." % [rel, g(moved)])
			done.append({"file": rel, "action": "quarantined", "from": ""})
	return done

## A .tmp left by a write that a crash cut short is garbage (the real file is still whole): remove it.
static func _sweep_temp(dir: String, depth: int) -> void:
	var d := DirAccess.open(dir)
	if d == null or depth > 6: return
	for f in d.get_files():
		if f.ends_with(".tmp"): d.remove(f)
	for sub in d.get_directories():
		if not (sub in SKIP_DIRS) and not sub.begins_with("."): _sweep_temp(dir.path_join(sub), depth + 1)

static func quarantine(path: String) -> String:
	if not FileAccess.file_exists(path): return ""
	var to := quarantine_dir().path_join(path.trim_prefix(root).replace("/", "_") + ".corrupt-" + stamp())
	DirAccess.make_dir_recursive_absolute(g(to.get_base_dir()))
	if DirAccess.rename_absolute(g(path), g(to)) != OK:
		to = path + ".corrupt-" + stamp()
		DirAccess.rename_absolute(g(path), g(to))
	return to

## The newest snapshot's copy of `rel` that is itself valid (empty if none).
static func latest_good_copy(rel: String) -> PackedByteArray:
	for snap in snapshots():
		var z := ZIPReader.new()
		if z.open(snap.path) != OK: continue
		var name := "files/" + rel
		if name in z.get_files():
			var data := z.read_file(name)
			if not _is_structured(rel) or is_valid_text(rel, data.get_string_from_utf8()):
				z.close(); return data
		z.close()
	return PackedByteArray()

# ------------------------------------------------------------------ snapshots, export, import
static func game_info() -> Dictionary:
	return {"game": str(ProjectSettings.get_setting("application/config/name", "game")).to_lower(),
		"title": str(ProjectSettings.get_setting("application/config/name", "game")),
		"version": str(ProjectSettings.get_setting("application/config/version", ""))}

## Build a .bmsave at `dest` (absolute or user://), then read it back and check every checksum. True when it is good.
static func export_to(dest: String) -> bool:
	var files: Dictionary = {}
	var payload: Dictionary = {}
	for rel in collect():
		var data := FileAccess.get_file_as_bytes(root.path_join(rel))
		if FileAccess.get_open_error() != OK: return _fail("could not read " + rel)
		if data.size() > MAX_FILE: continue
		payload[rel] = data
		files[rel] = {"sha256": _sha(data), "size": data.size()}
	var m := game_info()
	m.merge({"format": FORMAT, "created": Time.get_datetime_string_from_system(true), "files": files}, true)
	DirAccess.make_dir_recursive_absolute(g(dest.get_base_dir()) if dest.begins_with("user://") else dest.get_base_dir())
	var part := dest + ".part"
	var z := ZIPPacker.new()
	if z.open(part) != OK: return _fail("could not write " + dest)
	z.start_file("manifest.json"); z.write_file(JSON.stringify(m, "\t").to_utf8_buffer()); z.close_file()
	for rel in payload:
		z.start_file("files/" + rel); z.write_file(payload[rel]); z.close_file()
	z.close()
	var check := inspect(part)
	if not check.ok:
		DirAccess.remove_absolute(g(part) if part.begins_with("user://") else part)
		return _fail("the saved file did not check out afterwards (%s)" % check.message)
	if FileAccess.file_exists(dest): DirAccess.remove_absolute(g(dest) if dest.begins_with("user://") else dest)
	return DirAccess.rename_absolute(g(part) if part.begins_with("user://") else part, g(dest) if dest.begins_with("user://") else dest) == OK or _fail("could not put %s in place" % dest)

static func _sha(data: PackedByteArray) -> String:
	var h := HashingContext.new()
	h.start(HashingContext.HASH_SHA256); h.update(data)
	return h.finish().hex_encode()

## Read a .bmsave without touching anything: {ok, message, manifest, files{rel: bytes}}.
static func inspect(path: String) -> Dictionary:
	var bad := func(msg: String) -> Dictionary: return {"ok": false, "message": msg, "manifest": {}, "files": {}}
	var z := ZIPReader.new()
	if z.open(path) != OK: return bad.call("this is not a BLACKMETAL save file")
	if not ("manifest.json" in z.get_files()): z.close(); return bad.call("this file has no manifest")
	var j := JSON.new()
	if j.parse(z.read_file("manifest.json").get_string_from_utf8()) != OK or typeof(j.data) != TYPE_DICTIONARY:
		z.close(); return bad.call("the manifest is damaged")
	var m: Dictionary = j.data
	if int(m.get("format", 0)) < 1 or int(m.get("format", 0)) > FORMAT:
		z.close(); return bad.call("this save file is from a newer version of the games; update first")
	var files: Dictionary = {}
	for rel in m.get("files", {}):
		var s := str(rel)
		if s.begins_with("/") or ".." in s.split("/") or ":" in s:
			z.close(); return bad.call("an unsafe file name: " + s)
		if not ("files/" + s in z.get_files()):
			z.close(); return bad.call("%s is missing from the file" % s)
		var data := z.read_file("files/" + s)
		if _sha(data) != str(m.files[rel].get("sha256", "")):
			z.close(); return bad.call("%s is damaged (its checksum does not match)" % s)
		files[s] = data
	z.close()
	return {"ok": true, "message": "ok", "manifest": m, "files": files}

static func snapshots() -> Array:
	var out: Array = []
	var d := DirAccess.open(snapshot_dir())
	if d == null: return out
	d.list_dir_begin()
	var n := d.get_next()
	while n != "":
		if n.ends_with(".bmsave"): out.append({"path": snapshot_dir().path_join(n), "name": n})
		n = d.get_next()
	d.list_dir_end()
	out.sort_custom(func(a, b): return a.name > b.name)   # newest first: the name starts with the time
	return out

static var _last_set := ""

## A verified copy of everything, kept (the newest KEEP_SNAPSHOTS), mirrored into `mirror` when given. No-op when
## nothing changed since the last one. Returns the path, or "" when there was nothing to do or it failed.
static func snapshot(reason := "auto", mirror := "") -> String:
	var fingerprint := ""
	for rel in collect(): fingerprint += rel + ":" + FileAccess.get_sha256(g(root.path_join(rel))) + ";"
	if fingerprint == "": return ""
	if fingerprint.sha256_text() == _last_set and reason != "before-import": return ""
	var dest := snapshot_dir().path_join("%s-%s.bmsave" % [stamp(), reason])
	if not export_to(dest): return ""
	_last_set = fingerprint.sha256_text()
	var all := snapshots()
	for i in range(KEEP_SNAPSHOTS, all.size()): DirAccess.remove_absolute(g(all[i].path))
	if mirror != "":
		DirAccess.make_dir_recursive_absolute(mirror.path_join("snapshots"))
		DirAccess.copy_absolute(g(dest), mirror.path_join("snapshots").path_join(dest.get_file()))
		_trim_mirror(mirror.path_join("snapshots"))
	return dest

static func _trim_mirror(dir: String) -> void:
	var d := DirAccess.open(dir)
	if d == null: return
	var names: Array = []
	for n in d.get_files(): if n.ends_with(".bmsave"): names.append(n)
	names.sort(); names.reverse()
	for i in range(KEEP_SNAPSHOTS, names.size()): DirAccess.remove_absolute(dir.path_join(names[i]))

## Replace the save set with the contents of a .bmsave. All-or-nothing in the sense that matters: the file is checked
## completely and the current saves are snapshotted before anything changes; if a write fails midway, the snapshot is put back.
## Returns {ok, message, restored}. `any_game` accepts a file from another game (never wanted by the games' own buttons).
static func import_from(path: String, any_game := false) -> Dictionary:
	var info := inspect(path)
	if not info.ok: return {"ok": false, "message": "Could not use that file: " + info.message, "restored": 0}
	var mine := game_info()
	if not any_game and str(info.manifest.get("game", "")) != mine.game:
		return {"ok": false, "message": "That save file is from %s, not %s." % [info.manifest.get("title", "another game"), mine.title], "restored": 0}
	var before := snapshot("before-import")
	var current := collect()
	var wrote: Array = []
	for rel in info.files:
		if rel in skip: continue
		if not write_bytes(root.path_join(rel), info.files[rel], 1):
			if before != "": _restore_all(before)
			return {"ok": false, "message": "Importing stopped (%s). Your saves were put back as they were." % last_error, "restored": 0}
		wrote.append(rel)
	for rel in current:
		if not (rel in info.files) and not (rel in skip):
			DirAccess.remove_absolute(g(root.path_join(rel)))
	_last_set = ""
	return {"ok": true, "message": "Imported %d files from %s." % [wrote.size(), info.manifest.get("created", "that file")], "restored": wrote.size()}

static func _restore_all(snap: String) -> void:
	var info := inspect(snap)
	if not info.ok: return
	for rel in info.files: write_bytes(root.path_join(rel), info.files[rel], 0)
