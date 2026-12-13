extends Node
# Godot 3.5 — HustleBot engine host (/root/HustleBot/EngineHost).
# Manages the bundled compiled engine as one background process on Windows and Linux / Steam Deck,
# communicating exclusively over 127.0.0.1 with JSON lines.
#
# - Extracts the platform binary once from res://HustleBot/engine/ to user://hustlebot/engine/<version>/
#   on a background thread, verifying size and SHA-256 on every launch.
# - Launches windowless with --state, --exit-with <game pid>, --id, and --cpu (passes auth token via
#   manifest token_env environment variable when declared, falling back to --token for older engines).
# - Sleeps when idle (closes connection after IDLE_DISCONNECT_MS; engine exits 60 s later) and exits
#   automatically when the game closes.
# - Zero network traffic beyond 127.0.0.1, zero telemetry, files only under user://hustlebot/.

const PACK = "res://HustleBot/engine"
const META_PATH = "res://HustleBot/_metadata"
const ROOT = "user://hustlebot"
const EXTRACT_ROOT = "user://hustlebot/engine"
const STATE_DIR = "user://hustlebot/engine-state"
const PLATFORMS = {"Windows": "win64", "X11": "linux64"}
const PROTOCOL = 1
const GAME_VERSION = "1.11.0"

const STATE_OFF = "off"
const STATE_PREPARING = "preparing"
const STATE_STARTING = "starting"
const STATE_CONNECTING = "connecting"
const STATE_HANDSHAKE = "handshake"
const STATE_READY = "ready"
const STATE_FAILED = "failed"

const FAIL_PLATFORM = "platform"
const FAIL_MISSING = "missing"
const FAIL_SETUP = "setup"
const FAIL_BLOCKED = "blocked"
const FAIL_GAME_VERSION = "game_version"
const FAIL_CRASHED = "crashed"

const START_TIMEOUT_MS = 30000
const FIRST_STATUS_MS = 12000
const STALE_MS = 15000
const RESTARTS = 1
const CONNECT_MS = 10000
const MAX_FRAME = 1 << 20
const WAKE_GAP_MS = 5000
const WIRE_MAX = 8 << 20
const IDLE_DISCONNECT_MS = 5000
const IN_MATCH_STALE_MS = 20 * 60 * 1000
const OLD_FILES_S = 24 * 3600
const KEEP_LOGS = 8
const PRUNE_AGE_S = 300

var state = STATE_OFF
var reason = ""
var fail_code = ""
var restarts_left = RESTARTS
var beat_value = -1.0
var beat_changed_msec = 0
var phase_msec = 0
var last_frame_msec = 0
var spawned_msec = 0
var wire_bytes = 0
var pid = -1
var eid = 0
var retired_pid = -1
var retired_eid = 0
var retired_unix = 0
var retired_msec = 0
var retire_ok = true
var token = ""
var port = 0
var peer = null
var inbuf = PoolByteArray()
var scan_pos = 0
var callbacks = []
var prep_thread = null
var prep_done = false
var prep_spawn = true
var cpu_mode = "light"
var spawned_cpu_mode = "light"
var started_msec = 0
var ready_msec = 0
var next_poll = 0
var last_used_msec = 0
var in_match = false
var hello = {}
var stats = {
	"launches": 0,
	"copied": false,
	"copy_ms": -1,
	"verify_ms": -1,
	"spawn_to_listen_ms": -1,
	"spawn_to_ready_ms": -1,
	"startup_s": -1.0,
	"requests": 0,
	"sleeps": 0,
}
var wire_log = false
var wire_file = null
var _man = null
var _mod_ver = null


func _ready():
	pause_mode = PAUSE_MODE_PROCESS
	set_process(true)


func is_ready():
	return state == STATE_READY


# True when the engine is usable, starting, or eligible for an automatic post-crash restart.
func can_start():
	if state != STATE_FAILED:
		return true
	return fail_code == FAIL_CRASHED and restarts_left > 0 and retire_ok


func _platform():
	return PLATFORMS.get(OS.get_name(), "")


func _mod_version():
	if _mod_ver != null:
		return _mod_ver
	_mod_ver = ""
	var f = File.new()
	if f.open(META_PATH, File.READ) != OK:
		return _mod_ver
	var meta = parse_json(f.get_as_text())
	f.close()
	if typeof(meta) == TYPE_DICTIONARY and typeof(meta.get("version")) == TYPE_STRING:
		_mod_ver = str(meta.version).strip_edges()
	return _mod_ver


func _entry():
	if _man != null:
		return _man if not _man.empty() else null
	_man = {}
	var plat = _platform()
	var f = File.new()
	if plat == "" or f.open(PACK + "/manifest.json", File.READ) != OK:
		return null
	var man = parse_json(f.get_as_text())
	f.close()
	if typeof(man) != TYPE_DICTIONARY or typeof(man.get("version")) != TYPE_STRING or typeof(man.get("files")) != TYPE_ARRAY:
		return null
	if not _safe_version(man.version):
		return null
	var tok_env = str(man.get("token_env", ""))
	if tok_env != "" and not _safe_name(tok_env):
		return null
	for e in man.files:
		if typeof(e) != TYPE_DICTIONARY or str(e.get("platform", "")) != plat:
			continue
		var p = str(e.get("path", ""))
		if not _safe_rel(p) or str(e.get("sha256", "")).length() != 64 or typeof(e.get("size")) != TYPE_REAL:
			return null
		_man = {"version": man.version, "path": p, "sha256": str(e.sha256), "size": int(e.size), "token_env": tok_env}
		return _man
	return null


func available():
	return _entry() != null


func is_set_up():
	var e = _entry()
	return e != null and File.new().file_exists(EXTRACT_ROOT.plus_file(e.version).plus_file(e.path.get_file()))


# Called once the main menu loads: extracts a new install/version in the background without starting it.
func prepare_if_new():
	if state == STATE_OFF and available() and not is_set_up():
		_start_prep(false)


func touch():
	last_used_msec = OS.get_ticks_msec()


# Clears a prior antivirus-blocked state when the player explicitly reopens HustleBot's panel
# after allowing hustlebot-engine.exe in security software.
func retry_if_blocked():
	if state == STATE_FAILED and fail_code == FAIL_BLOCKED and _old_engine_gone():
		state = STATE_OFF
		reason = ""
		fail_code = ""


# Starts the engine if idle (or restarts once after a crash once the retired process has exited).
func ensure_started():
	last_used_msec = OS.get_ticks_msec()
	if state == STATE_FAILED and fail_code == FAIL_CRASHED and restarts_left > 0 and _old_engine_gone():
		restarts_left -= 1
		state = STATE_OFF
		reason = ""
		fail_code = ""
		stats["restarts"] = stats.get("restarts", 0) + 1
	if state == STATE_PREPARING:
		prep_spawn = true
		return
	if state != STATE_OFF:
		return
	if _platform() == "":
		_fail("the engine is not available on this system", FAIL_PLATFORM)
		return
	if not File.new().file_exists(PACK + "/manifest.json") or _entry() == null:
		_fail("no engine for this system in this build", FAIL_MISSING)
		return
	_start_prep(true)


func _start_prep(spawn):
	prep_spawn = spawn
	prep_done = false
	state = STATE_PREPARING
	started_msec = OS.get_ticks_msec()
	prep_thread = Thread.new()
	if prep_thread.start(self, "_prepare", _entry()) != OK:
		prep_thread = null
		_fail("couldn't start the setup thread", FAIL_SETUP)


func reset_after_timeout(why):
	_fail(why, FAIL_CRASHED)


func _fail(why, code = FAIL_CRASHED):
	if state == STATE_FAILED:
		return
	# Set terminal state and close socket before retiring and notifying waiting callbacks.
	state = STATE_FAILED
	reason = why
	fail_code = code
	in_match = false
	push_warning("HustleBot engine: " + why)
	var cbs = _close_peer()
	_retire()
	_answer_waiting(cbs)


func _sleep():
	var cbs = _close_peer()
	in_match = false
	pid = -1
	stats.sleeps += 1
	state = STATE_OFF
	_answer_waiting(cbs)


# Stops the process we started by exact PID (bounded main-thread wait of up to 1 s for exit confirmation).
func _retire():
	if pid <= 0:
		return
	var old = pid
	pid = -1
	retired_pid = old
	retired_eid = eid
	retired_unix = OS.get_unix_time()
	retired_msec = OS.get_ticks_msec()
	retire_ok = true
	if OS.is_process_running(old):
		var err = OS.kill(old)
		stats["killed"] = stats.get("killed", 0) + 1
		var t0 = OS.get_ticks_msec()
		while OS.is_process_running(old) and OS.get_ticks_msec() - t0 < 1000:
			OS.delay_msec(20)
		retire_ok = err == OK and not OS.is_process_running(old)
		if not retire_ok:
			stats["retire_unconfirmed"] = stats.get("retire_unconfirmed", 0) + 1


# Confirms the retired engine has exited and stopped writing heartbeats before spawning a replacement.
func _old_engine_gone():
	if retired_pid <= 0:
		return true
	if not retire_ok or OS.is_process_running(retired_pid):
		return false
	if OS.get_ticks_msec() - retired_msec < 4000:
		return false
	var s = _status_of(retired_eid)
	if s.has("time") and typeof(s.time) in [TYPE_INT, TYPE_REAL] and float(s.time) > retired_unix + 1 \
			and not (str(s.get("phase", "")) in ["stopped", "error"]):
		return false
	return true


# --- background setup thread: extract and verify checksum ---------------------------------------------------------

func _file_matches(path, expected_size, expected_sha256):
	var f = File.new()
	if not f.file_exists(path) or f.open(path, File.READ) != OK:
		return false
	var length = f.get_len()
	f.close()
	if length != expected_size:
		return false
	return f.get_sha256(path) == expected_sha256


func _prepare(e):
	var res = {"ok": false, "path": "", "error": "", "code": FAIL_SETUP, "verify_ms": -1.0, "copied": false, "copy_ms": -1.0}
	if typeof(e) != TYPE_DICTIONARY:
		res.error = "the engine manifest is damaged"
		prep_done = true
		return res
	var f = File.new()
	var d = Directory.new()
	var dest_dir = EXTRACT_ROOT.plus_file(e.version)
	var dest = dest_dir.plus_file(e.path.get_file())
	d.make_dir_recursive(dest_dir)
	var t0 = OS.get_ticks_usec()
	var ok = _file_matches(dest, e.size, e.sha256)
	res.verify_ms = (OS.get_ticks_usec() - t0) / 1000.0
	if not ok:
		var t1 = OS.get_ticks_usec()
		var tmp = dest + ".tmp-%d" % OS.get_ticks_usec()
		if not _copy(PACK.plus_file(e.path), tmp) or not _file_matches(tmp, e.size, e.sha256):
			d.remove(tmp)
			res.code = FAIL_BLOCKED
			res.error = "copying the engine failed its check (disk full, or blocked by security software?)"
			prep_done = true
			return res
		_make_executable(tmp)
		if f.file_exists(dest):
			d.remove(dest)
		if d.rename(tmp, dest) != OK:
			d.remove(tmp)
			if not _file_matches(dest, e.size, e.sha256):
				res.code = FAIL_BLOCKED
				res.error = "the engine couldn't be put in place (in use, or blocked by security software?)"
				prep_done = true
				return res
		res.copied = true
		res.copy_ms = (OS.get_ticks_usec() - t1) / 1000.0
	elif prep_spawn:
		_make_executable(dest)
	_remove_other_versions(e.version)
	_remove_old_state_files()
	res.ok = true
	res.path = ProjectSettings.globalize_path(dest)
	prep_done = true
	return res


func _make_executable(path):
	if OS.get_name() != "X11":
		return
	OS.execute("chmod", ["+x", ProjectSettings.globalize_path(path)], true)


func _safe_rel(path):
	if path == "" or path.begins_with("/") or path.find("\\") >= 0 or path.find(":") >= 0:
		return false
	for part in path.split("/"):
		if part == "" or part == "." or part == ".." or not _safe_name(part):
			return false
	return true


func _safe_version(v):
	return typeof(v) == TYPE_STRING and v.length() <= 64 and _safe_name(v) and not v.begins_with(".") and v.find("..") < 0


func _safe_name(n):
	if n == "" or n.length() > 120:
		return false
	for i in range(n.length()):
		var c = n.ord_at(i)
		if not ((c >= 48 and c <= 57) or (c >= 65 and c <= 90) or (c >= 97 and c <= 122) or c in [45, 46, 95]):
			return false
	return true


func _copy(src, dst):
	var a = File.new()
	var b = File.new()
	if a.open(src, File.READ) != OK:
		return false
	if b.open(dst, File.WRITE) != OK:
		a.close()
		return false
	var left = a.get_len()
	while left > 0:
		var n = min(left, 4 << 20)
		b.store_buffer(a.get_buffer(n))
		left -= n
	a.close()
	b.close()
	return true


func _remove_other_versions(keep):
	var in_use = {}
	var sd = Directory.new()
	var f = File.new()
	if sd.open(STATE_DIR) == OK:
		sd.list_dir_begin(true, true)
		var sn = sd.get_next()
		while sn != "":
			if sn.begins_with("engine-status-") and sn.ends_with(".json"):
				var sp = STATE_DIR.plus_file(sn)
				if OS.get_unix_time() - f.get_modified_time(sp) < 60 and f.open(sp, File.READ) == OK:
					var s = parse_json(f.get_as_text())
					f.close()
					if typeof(s) == TYPE_DICTIONARY and typeof(s.get("home")) == TYPE_STRING:
						in_use[str(s.home).replace("\\", "/").get_file()] = true
			sn = sd.get_next()
		sd.list_dir_end()
	var d = Directory.new()
	if d.open(EXTRACT_ROOT) != OK:
		return
	d.list_dir_begin(true, true)
	var name = d.get_next()
	while name != "":
		var path = EXTRACT_ROOT.plus_file(name)
		var is_dir = d.current_is_dir()
		var m = max(f.get_modified_time(path), f.get_modified_time(path.plus_file(".complete")))
		var age = OS.get_unix_time() - m if m > 0 else -1
		var old_staging = name.begins_with(".staging-") and age > 3600
		var old_version = (name.begins_with("proto-") or name.begins_with("r")) and _safe_version(name) and age > PRUNE_AGE_S
		if is_dir and name != keep and not in_use.has(name) and (old_version or old_staging):
			_remove_tree(path)
		name = d.get_next()
	d.list_dir_end()


func _remove_old_state_files():
	var d = Directory.new()
	if d.open(STATE_DIR) != OK:
		return
	var f = File.new()
	var now = OS.get_unix_time()
	var logs = []
	d.list_dir_begin(true, true)
	var n = d.get_next()
	while n != "":
		var p = STATE_DIR.plus_file(n)
		var age = now - f.get_modified_time(p)
		if d.current_is_dir():
			if n == "scenes" or n.begins_with("export-tmp"):
				_remove_tree(p)
		elif n.begins_with("engine-") and (n.ends_with(".json") or n.ends_with(".log") or n.ends_with(".tmp")):
			if age > OLD_FILES_S:
				d.remove(p)
			elif n.ends_with(".log"):
				logs.append([f.get_modified_time(p), p])
		n = d.get_next()
	d.list_dir_end()
	logs.sort()
	for i in range(max(0, logs.size() - KEEP_LOGS)):
		d.remove(logs[i][1])


func _remove_tree(path):
	var d = Directory.new()
	if d.open(path) != OK:
		return
	d.list_dir_begin(true, false)
	var name = d.get_next()
	while name != "":
		var p = path.plus_file(name)
		if d.current_is_dir():
			_remove_tree(p)
		else:
			d.remove(p)
		name = d.get_next()
	d.list_dir_end()
	Directory.new().remove(path)


# --- process launch, status polling, and TCP connection -----------------------------------------------------------

func _claim_owner(nonce):
	var p = STATE_DIR.plus_file("engine-owner-%d.json" % OS.get_process_id())
	var tmp = p + ".front.tmp"
	var f = File.new()
	if f.open(tmp, File.WRITE) != OK:
		return
	f.store_string(JSON.print({"pid": 0, "id": eid, "owner": "front-" + nonce}))
	f.close()
	var d = Directory.new()
	if d.rename(tmp, p) != OK:
		d.remove(p)
		d.rename(tmp, p)


func _spawn(exe):
	var crypto = Crypto.new()
	var rnd = crypto.generate_random_bytes(28)
	token = rnd.subarray(0, 15).hex_encode()
	eid = 1 + (((rnd[16] << 24) | (rnd[17] << 16) | (rnd[18] << 8) | rnd[19]) & 0x3fffffff)
	var sd = ProjectSettings.globalize_path(STATE_DIR)
	Directory.new().make_dir_recursive(STATE_DIR)
	_claim_owner(rnd.subarray(20, 27).hex_encode())
	spawned_cpu_mode = cpu_mode
	var tok_env = str(_man.get("token_env", "")) if typeof(_man) == TYPE_DICTIONARY else ""
	var args = ["--state", sd, "--exit-with", str(OS.get_process_id()), "--id", str(eid), "--cpu", spawned_cpu_mode]
	if tok_env == "":
		args.append("--token")
		args.append(token)
	stats.launches += 1
	started_msec = OS.get_ticks_msec()
	if tok_env != "":
		var had_prev = OS.has_environment(tok_env)
		var prev_val = OS.get_environment(tok_env) if had_prev else ""
		if not OS.set_environment(tok_env, token):
			_fail("couldn't pass engine credentials", FAIL_SETUP)
			return
		pid = OS.execute(exe, args, false)
		if not OS.set_environment(tok_env, prev_val if had_prev else ""):
			push_warning("HustleBot engine: couldn't restore %s environment variable" % tok_env)
	else:
		pid = OS.execute(exe, args, false)
	spawned_msec = OS.get_ticks_msec()
	if pid <= 0:
		_fail("the system didn't start the engine (blocked by security software?)", FAIL_BLOCKED)
		return
	beat_value = -1.0
	beat_changed_msec = OS.get_ticks_msec()
	state = STATE_STARTING


func _status():
	return _status_of(eid)


func _status_of(id):
	if id <= 0:
		return {}
	var f = File.new()
	var p = STATE_DIR.plus_file("engine-status-%d.json" % id)
	if not f.file_exists(p) or f.open(p, File.READ) != OK:
		return {}
	var s = parse_json(f.get_as_text())
	f.close()
	return s if typeof(s) == TYPE_DICTIONARY else {}


func status_text():
	match state:
		STATE_PREPARING:
			return "Setting up HustleBot's engine..."
		STATE_STARTING, STATE_CONNECTING, STATE_HANDSHAKE:
			return "Starting HustleBot's engine..."
		STATE_FAILED:
			return "HustleBot's engine is off: " + public_reason()
	return ""


func public_reason():
	match fail_code:
		FAIL_PLATFORM:
			return "requires Windows or Linux / Steam Deck (not %s)" % OS.get_name()
		FAIL_MISSING:
			return "not in this build"
		FAIL_BLOCKED:
			if OS.get_name() == "Windows":
				return "blocked by antivirus? Open HustleBot's panel for steps"
			return "couldn't start (blocked by security software?)"
		FAIL_GAME_VERSION:
			return "it doesn't match this game version yet"
		FAIL_SETUP:
			return "its setup failed"
	return "it stopped"


# Longer wrapped text for the HustleBot setup panel (`opts.engine`, which has autowrap).
func panel_reason():
	if fail_code == FAIL_BLOCKED and OS.get_name() == "Windows":
		return "hustlebot-engine.exe was probably blocked by antivirus. Open Windows Security -> Virus & threat protection -> Protection history -> Allow on device (or exclude %APPDATA%\\YourOnlyMoveIsHUSTLE\\hustlebot\\engine\\), then reopen this panel."
	return public_reason()


func _process(_delta):
	if state == STATE_PREPARING and prep_done:
		prep_done = false
		var res = prep_thread.wait_to_finish()
		prep_thread = null
		if typeof(res) == TYPE_DICTIONARY:
			if float(res.get("verify_ms", -1.0)) >= 0.0:
				stats.verify_ms = res.verify_ms
			if bool(res.get("copied", false)):
				stats.copied = true
				stats.copy_ms = res.copy_ms
		if typeof(res) != TYPE_DICTIONARY or not bool(res.get("ok", false)):
			var err = str(res.get("error", "setup failed")) if typeof(res) == TYPE_DICTIONARY else "setup failed"
			var code = str(res.get("code", FAIL_SETUP)) if typeof(res) == TYPE_DICTIONARY else FAIL_SETUP
			_fail(err, code)
		elif prep_spawn:
			_spawn(str(res.path))
		else:
			state = STATE_OFF
		return
	var now = OS.get_ticks_msec()
	if last_frame_msec > 0 and now - last_frame_msec > WAKE_GAP_MS:
		beat_changed_msec = now
		phase_msec = now
		last_used_msec = now
	last_frame_msec = now
	if state == STATE_STARTING and now >= next_poll:
		next_poll = now + 50
		var s = _status()
		var ph = str(s.get("phase", ""))
		if ph != "error" and not OS.is_process_running(pid):
			_fail("the engine exited before it came up", FAIL_BLOCKED if s.empty() else FAIL_CRASHED)
			return
		if s.empty() and now - spawned_msec > FIRST_STATUS_MS:
			_fail("the engine never came up (no status in %d s)" % int(FIRST_STATUS_MS / 1000), FAIL_BLOCKED)
			return
		if s.has("time") and float(s.time) != beat_value:
			beat_value = float(s.time)
			beat_changed_msec = now
		elif not s.empty() and now - beat_changed_msec > STALE_MS:
			_fail("the engine stopped while starting (no heartbeat for %d s)" % int((now - beat_changed_msec) / 1000))
			return
		# Note: the status file's "pid" field carries the engine's --id (eid), not the OS PID.
		if ph in ["error", "stopped"] and int(s.get("pid", 0)) == eid:
			var code = str(s.get("code", ""))
			_fail(str(s.get("detail", "the engine stopped")),
				FAIL_GAME_VERSION if code == FAIL_GAME_VERSION else (FAIL_SETUP if ph == "error" else FAIL_CRASHED))
		elif ph == "listening" and int(s.get("port", 0)) > 0 and int(s.get("pid", 0)) == eid:
			stats.spawn_to_listen_ms = now - started_msec
			if typeof(s.get("startup_s")) == TYPE_REAL:
				stats.startup_s = s.startup_s
			port = int(s.port)
			peer = StreamPeerTCP.new()
			if peer.connect_to_host("127.0.0.1", port) != OK:
				_fail("couldn't connect to the engine")
				return
			peer.set_no_delay(true)
			phase_msec = now
			state = STATE_CONNECTING
		elif now - started_msec > START_TIMEOUT_MS:
			_fail("the engine didn't start in time", FAIL_SETUP)
	if state == STATE_CONNECTING:
		var st = peer.get_status()
		if st == StreamPeerTCP.STATUS_CONNECTED:
			var mv = _mod_version()
			var front_id = ("HustleBot/" + mv) if mv != "" else "HustleBot"
			if not _send_raw({"type": "hello", "protocol": PROTOCOL, "token": token, "front": front_id, "cpu_mode": cpu_mode}):
				return
			callbacks.append([self, "_on_hello"])
			phase_msec = now
			state = STATE_HANDSHAKE
		elif st == StreamPeerTCP.STATUS_ERROR or now - phase_msec > CONNECT_MS:
			_fail("couldn't connect to the engine")
	if state == STATE_HANDSHAKE and now - phase_msec > CONNECT_MS:
		_fail("the engine didn't answer the hello")
		return
	if state in [STATE_HANDSHAKE, STATE_READY]:
		_read()
		if state == STATE_READY and now >= next_poll:
			next_poll = now + 1000
			var s2 = _status()
			if s2.has("time") and float(s2.time) != beat_value:
				beat_value = float(s2.time)
				beat_changed_msec = now
			var ph2 = str(s2.get("phase", ""))
			if ph2 == "stopped" and int(s2.get("pid", 0)) == eid and str(s2.get("detail", "")) == "idle" and callbacks.empty() and not in_match:
				_sleep()
			elif ph2 in ["error", "stopped"] and int(s2.get("pid", 0)) == eid:
				_fail(str(s2.get("detail", "the engine stopped")))
			elif not OS.is_process_running(pid):
				_fail("the engine exited")
			elif now - beat_changed_msec > STALE_MS:
				_fail("the engine stopped responding (no heartbeat for %d s)" % int((now - beat_changed_msec) / 1000))
			elif in_match and now - last_used_msec > IN_MATCH_STALE_MS:
				in_match = false
		if state == STATE_READY and callbacks.empty() and not in_match and now - last_used_msec > IDLE_DISCONNECT_MS:
			_sleep()


func _on_hello(r):
	if state != STATE_HANDSHAKE:
		return
	if r.get("type") != "hello" or typeof(r.get("protocol")) != TYPE_REAL or int(r.protocol) != PROTOCOL:
		_fail("the engine refused the connection: %s" % str(r.get("message", r)))
		return
	var egv = str(r.get("game_version", ""))
	if egv != GAME_VERSION:
		var got = egv if egv != "" else "unknown"
		_fail("the engine is built for game version %s (this mod requires %s)" % [got, GAME_VERSION], FAIL_GAME_VERSION)
		return
	hello = r
	ready_msec = OS.get_ticks_msec()
	stats.spawn_to_ready_ms = ready_msec - started_msec
	last_used_msec = ready_msec
	state = STATE_READY


func _read():
	if peer == null:
		return
	if peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		_fail("the engine closed the connection")
		return
	var n = peer.get_available_bytes()
	if n > 0:
		var got = peer.get_partial_data(n)
		if got[0] == OK:
			inbuf.append_array(got[1])
	if inbuf.size() > MAX_FRAME:
		_fail("the engine sent an oversized reply")
		return
	while true:
		var nl = -1
		for i in range(scan_pos, inbuf.size()):
			if inbuf[i] == 10:
				nl = i
				break
		if nl < 0:
			scan_pos = inbuf.size()
			return
		var line = inbuf.subarray(0, nl - 1).get_string_from_utf8() if nl > 0 else ""
		inbuf = inbuf.subarray(nl + 1, inbuf.size() - 1) if nl + 1 < inbuf.size() else PoolByteArray()
		scan_pos = 0
		var msg = parse_json(line)
		_wire("in", msg)
		if callbacks.empty():
			continue
		var cb = callbacks.pop_front()
		if is_instance_valid(cb[0]):
			cb[0].call(cb[1], msg if typeof(msg) == TYPE_DICTIONARY else {"type": "error", "message": "bad reply"})


func _send_raw(msg):
	_wire("out", msg)
	var b = (JSON.print(msg) + "\n").to_utf8()
	if peer == null or peer.put_data(b) != OK:
		_fail("couldn't send to the engine")
		return false
	return true


func request(msg, target, method):
	if state != STATE_READY:
		return false
	last_used_msec = OS.get_ticks_msec()
	stats.requests += 1
	var t = str(msg.get("type", "")) if typeof(msg) == TYPE_DICTIONARY else ""
	if t == "match_start":
		in_match = true
	elif t in ["abort", "end"]:
		in_match = false
	if not _send_raw(msg):
		return false
	callbacks.append([target, method])
	return true


func notify(msg):
	if state != STATE_READY:
		return false
	return _send_raw(msg)


func _close_peer():
	if peer != null:
		peer.disconnect_from_host()
	peer = null
	inbuf = PoolByteArray()
	scan_pos = 0
	var cbs = callbacks
	callbacks = []
	return cbs


func _answer_waiting(cbs):
	for cb in cbs:
		if is_instance_valid(cb[0]) and cb[0] != self:
			cb[0].call(cb[1], {"type": "error", "message": "the engine connection closed"})


func _wire(direction, msg):
	if not wire_log:
		return
	if wire_file == null:
		wire_file = File.new()
		if wire_file.open(ROOT.plus_file("wire.jsonl"), File.WRITE) != OK:
			wire_file = null
			return
	if wire_bytes > WIRE_MAX:
		return
	var m = msg
	if typeof(msg) == TYPE_DICTIONARY and msg.has("token"):
		m = msg.duplicate()
		m["token"] = "***"
	var line = JSON.print({"dir": direction, "ms": OS.get_ticks_msec(), "msg": m})
	wire_bytes += line.length() + 1
	wire_file.store_line(line)
	wire_file.flush()


func _exit_tree():
	var sent_bye = false
	if state == STATE_READY:
		sent_bye = notify({"type": "bye"})
	_close_peer()
	# Bounded wait (<= 250 ms) so the engine can flush and exit cleanly on bye before _retire().
	if sent_bye and pid > 0:
		var t0 = OS.get_ticks_msec()
		while OS.is_process_running(pid) and OS.get_ticks_msec() - t0 < 250:
			OS.delay_msec(10)
	if state in [STATE_STARTING, STATE_CONNECTING, STATE_HANDSHAKE, STATE_READY]:
		_retire()
	state = STATE_OFF
	if prep_thread != null:
		prep_thread.wait_to_finish()
