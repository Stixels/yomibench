extends Node
# Godot 3.5 — HustleBot built-in pure-GDScript fallback host (/root/HustleBot/FallbackHost).
# Drop-in peer to EngineHost.gd when the compiled engine is unavailable (macOS, Android,
# unsupported platforms, or blocked installs). Runs in-process with zero external binaries or
# network calls, using only what each frame has to spare while choosing (more after lock-in) for smooth
# gameplay up to Intermediate tier with deadline-safe degradation on slower hardware.
#
# Weights (a value net, a move net and manifest.json) live in
# res://HustleBot/fallback/weights/ and are verified by byte size and SHA-256 before loading.

const DIR = "res://HustleBot/fallback"
const WEIGHTS_DIR = "res://HustleBot/fallback/weights"
const MANIFEST_PATH = "res://HustleBot/fallback/weights/manifest.json"
const WSBOT_SCRIPT = preload("res://HustleBot/WsBot.gd")

const STATE_OFF = "off"
const STATE_PREPARING = "preparing"
const STATE_READY = "ready"
const STATE_FAILED = "failed"

const MAX_DIFFICULTY = "intermediate"
const ALLOWED_DIFFICULTIES = ["intermediate", "casual", "beginner"]
const FALLBACK_ENABLED = true
const SLICE_US = 5000            # per frame while the player is still choosing: at least this...
const MAX_SLICE_US = 12000       # ...growing towards this while frames still arrive on time (60 FPS)
const ON_TIME_US = 18200
const POST_LOCK_SLICE_US = 24000 # once the player has locked in nothing on screen needs 60 FPS: answer sooner
const START_SLICE_US = 12000     # 12 ms/frame during hidden match-start cover (avoids slow-PC start timeouts)
const HARD_CAP_S = 13.5          # stays under ranked's 15 s turn floor (1.5 s margin for in-flight preview)
const CLOCK_MARGIN_S = 3.0       # reply >= 3 s before chess clock expires (1.5 s ahead of WsBot BACKSTOP_S)

var state = STATE_OFF
var reason = ""
var fail_code = ""
var stats = {"requests": 0, "decisions": 0, "previews": 0}

# Slicer state read by Shadow / CoGen / MoveSearch
var slice_us = SLICE_US
var grown_us = SLICE_US          # what this device's frames have room for
var slice_start = 0
var slice_end = 0
var paused_us = 0
var frames = 0
var abort_requested = false
var human_locked = false

var _man = null
var _checked_avail = false
var _avail_ok = false
var _avail_reason = ""

var _features = null
var _nash = null
var _vn = null
var _net = null
var _guard = null
var _shared_vp = null
var _sh = null
var _seats = [false, true]
var _difficulty = "intermediate"
var _show_estimate = false
var _busy = false
var _starting = false
var _match_gen = 0
var _active_turn = -1
var _locked_turn = -1


func _ready():
	pause_mode = PAUSE_MODE_PROCESS
	set_process(false)


func is_ready():
	return state == STATE_READY


func can_start():
	if not FALLBACK_ENABLED or state == STATE_FAILED:
		return false
	return _check_available()


func prepare_if_new():
	_check_available()


func retry_if_blocked():
	pass


func touch():
	pass


func status_text():
	match state:
		STATE_READY:
			return "Built-in mode ready (up to Intermediate)"
		STATE_PREPARING:
			return "Loading built-in engine..."
		STATE_FAILED:
			return "Built-in mode unavailable: " + panel_reason()
		_:
			return "Built-in mode (up to Intermediate)"


func public_reason():
	return reason if reason != "" else "built-in weights are missing"


func panel_reason():
	return public_reason()


func _safe_filename(name):
	if typeof(name) != TYPE_STRING or name == "" or name.find("/") >= 0 or name.find("\\") >= 0 or name.find("..") >= 0 or name.find(":") >= 0:
		return false
	return true


func _is_hex64(s):
	if typeof(s) != TYPE_STRING or s.length() != 64:
		return false
	var low = s.to_lower()
	for i in range(64):
		var c = low.ord_at(i)
		var is_dig = (c >= 48 and c <= 57)
		var is_hex = (c >= 97 and c <= 102)
		if not is_dig and not is_hex:
			return false
	return true


func _check_available():
	if _checked_avail:
		return _avail_ok
	_checked_avail = true
	if not FALLBACK_ENABLED:
		_avail_ok = false
		_avail_reason = "built-in mode is disabled for this game version"
		return false
	var f = File.new()
	if not f.file_exists(MANIFEST_PATH):
		_avail_ok = false
		_avail_reason = "built-in weights are missing"
		return false
	if f.open(MANIFEST_PATH, File.READ) != OK:
		_avail_ok = false
		_avail_reason = "could not read built-in manifest"
		return false
	var parsed = JSON.parse(f.get_as_text())
	f.close()
	if parsed.error != OK or typeof(parsed.result) != TYPE_DICTIONARY:
		_avail_ok = false
		_avail_reason = "invalid built-in manifest"
		return false
	var m = parsed.result
	for k in ["value", "moves"]:
		var e = m.get(k)
		if typeof(e) != TYPE_DICTIONARY or not _safe_filename(e.get("file")):
			_avail_ok = false
			_avail_reason = "invalid built-in manifest"
			return false
		var want_sz = e.get("size")
		if not (typeof(want_sz) in [TYPE_INT, TYPE_REAL]) or int(want_sz) <= 0 or float(want_sz) != floor(float(want_sz)):
			_avail_ok = false
			_avail_reason = "invalid built-in manifest"
			return false
		if not _is_hex64(e.get("sha256")):
			_avail_ok = false
			_avail_reason = "invalid built-in manifest"
			return false
		var p = WEIGHTS_DIR + "/" + str(e.file)
		if not f.file_exists(p):
			_avail_ok = false
			_avail_reason = "built-in weights are missing"
			return false
	_man = m
	_avail_ok = true
	return true


func _verify_file(path, entry):
	var f = File.new()
	if f.open(path, File.READ) != OK:
		return "could not open " + path.get_file()
	var sz = f.get_len()
	f.close()
	var want_sz = int(entry.get("size", 0))
	if want_sz <= 0 or sz != want_sz:
		return "built-in weight size mismatch (%s)" % path.get_file()
	var want_sha = str(entry.get("sha256", "")).to_lower()
	if not _is_hex64(want_sha):
		return "built-in weight hash missing (%s)" % path.get_file()
	var got_sha = File.new().get_sha256(path).to_lower()
	if got_sha != want_sha:
		return "built-in weight hash mismatch (%s)" % path.get_file()
	return ""


func ensure_started():
	if state == STATE_READY or state == STATE_PREPARING:
		return
	if not _check_available():
		_fail(_avail_reason)
		return
	state = STATE_PREPARING
	var vp = WEIGHTS_DIR + "/" + str(_man.value.file)
	var pp = WEIGHTS_DIR + "/" + str(_man.moves.file)
	var err = _verify_file(vp, _man.value)
	if err == "":
		err = _verify_file(pp, _man.moves)
	if err != "":
		_fail(err)
		return
	_features = load(DIR + "/Features.gd").new()
	_nash = load(DIR + "/Nash.gd").new()
	_vn = load(DIR + "/ValueNet.gd").new(vp, _features)
	_net = load(DIR + "/MoveNet.gd").new(pp, _features)
	if _vn.w == null or _net.w == null:
		_fail("failed to load built-in weights")
		return
	if _shared_vp == null or not is_instance_valid(_shared_vp):
		var ShadowScript = load(DIR + "/Shadow.gd")
		_shared_vp = ShadowScript.make_viewport(get_tree().root.size)
		add_child(_shared_vp)
	state = STATE_READY


func _fail(why):
	state = STATE_FAILED
	reason = why
	_cleanup_shadow()


func reset_after_timeout(_why = ""):
	abort_requested = true
	_match_gen += 1
	_busy = false
	_starting = false
	_cleanup_shadow()


func _cleanup_shadow():
	if _sh != null and is_instance_valid(_sh):
		_sh.recover()
		_sh.free_copy()
		_sh.queue_free()
	_sh = null


# --- slicer interface for Shadow / CoGen / MoveSearch ---------------------------------------------------------------

func _cur_slice_us():
	if _starting:
		return START_SLICE_US
	return POST_LOCK_SLICE_US if human_locked else grown_us


func _begin_slice():
	slice_us = _cur_slice_us()
	slice_start = OS.get_ticks_usec()
	slice_end = slice_start + slice_us


func slice_elapsed_us():
	return OS.get_ticks_usec() - slice_start


func over():
	return OS.get_ticks_usec() >= slice_end


# Grow the slice while frames arrive on time, shrink it when one is late, unless a single step that can't be split
# (a fighter copy on a slow device) was what made it late.
func _fit_slice(worked, frame):
	if human_locked or _starting:
		return
	if frame <= ON_TIME_US:
		grown_us = int(min(grown_us + 200, MAX_SLICE_US))
	elif worked < slice_us + 3000:
		grown_us = int(max(grown_us - 1200, SLICE_US))


func pause(ctx):
	var t = OS.get_ticks_usec()
	var began = slice_start
	if ctx != null and is_instance_valid(ctx):
		ctx.pause_out()
	yield(get_tree(), "idle_frame")
	if ctx == null or not is_instance_valid(ctx) or ctx != _sh:    # that match was cleaned up meanwhile
		return
	frames += 1
	ctx.pause_in()
	var now = OS.get_ticks_usec()
	paused_us += now - t
	_fit_slice(t - began, now - began)
	_begin_slice()


# --- EngineHost-compatible request / notify protocol --------------------------------------------------------------

func notify(msg):
	if typeof(msg) != TYPE_DICTIONARY:
		return
	if str(msg.get("type", "")) == "locked_in":
		var t = int(msg.get("turn", -1))
		if t > _locked_turn:
			_locked_turn = t
		if t == _active_turn:
			human_locked = true


func request(msg, target, method):
	if state != STATE_READY or typeof(msg) != TYPE_DICTIONARY:
		return false
	stats.requests += 1
	var mtype = str(msg.get("type", ""))
	if mtype == "end" or mtype == "abort":
		abort_requested = true
		_match_gen += 1
		_busy = false
		_starting = false
		_cleanup_shadow()
		_reply_deferred(target, method, {"type": "ok"})
		return true
	if _busy:
		_reply_deferred(target, method, {"type": "error", "message": "built-in engine is busy"})
		return true
	if mtype == "match_start":
		_busy = true
		_match_gen += 1
		call_deferred("_run_match_start", msg, target, method, _match_gen)
		return true
	if mtype == "decision":
		_busy = true
		call_deferred("_run_decision", msg, target, method, _match_gen)
		return true
	_reply_deferred(target, method, {"type": "error", "message": "unknown request: " + mtype})
	return true


func _reply(target, method, payload):
	if target != null and is_instance_valid(target) and target.has_method(method):
		target.call(method, payload)


func _reply_deferred(target, method, payload):
	call_deferred("_reply", target, method, payload)


func _run_match_start(msg, target, method, gen):
	if gen != _match_gen:    # ended before it began; whatever runs now belongs to a newer match
		return
	_cleanup_shadow()
	abort_requested = false
	human_locked = false
	_active_turn = -1
	_locked_turn = -1
	var p1 = str(msg.get("p1", ""))
	var p2 = str(msg.get("p2", ""))
	var seed_v = int(msg.get("seed", 0))
	var settings = msg.get("settings", {})
	var req_seats = msg.get("seats", [false, true])
	if typeof(req_seats) != TYPE_ARRAY or req_seats.size() != 2 or bool(req_seats[0]) or not bool(req_seats[1]):
		_busy = false
		_reply(target, method, {"type": "error", "message": "unsupported seats"})
		return
	var refuse_why = WSBOT_SCRIPT.refuse_reason(get_tree(), get_tree().current_scene)
	if refuse_why != "":
		_busy = false
		_reply(target, method, {"type": "error", "message": "refused: " + refuse_why})
		return
	_seats = [false, true]
	var diff = str(msg.get("difficulty", MAX_DIFFICULTY))
	_difficulty = diff if diff in ALLOWED_DIFFICULTIES else MAX_DIFFICULTY
	_show_estimate = bool(msg.get("show_estimate", false))

	var ShadowScript = load(DIR + "/Shadow.gd")
	_sh = ShadowScript.new()
	add_child(_sh)
	_sh.setup(self, DIR, _shared_vp)
	_sh.cogen = true
	_starting = true
	_begin_slice()
	var ok = _sh.start_co(settings.duplicate(true), p1, p2, seed_v)
	if ok is GDScriptFunctionState:
		ok = yield(ok, "completed")
	if gen != _match_gen:
		return
	_starting = false
	_busy = false
	if abort_requested:
		return
	if not bool(ok) or _sh == null or not is_instance_valid(_sh.m):
		_cleanup_shadow()
		_reply(target, method, {"type": "error", "message": "failed to start built-in match"})
		return
	_sh.m.carry_dirty = true
	_sh.idle_freeze()
	_guard = load(DIR + "/LoopGuard.gd").new()
	_guard.observe(_sh.m._state(_sh.m.real), _sh.m._actionable(_sh.m.real), null, 1)
	_reply(target, method, {"type": "match_started", "ok": true})


func _tier_cfg(deadline_us):
	# Beginner and Casual stop at a fixed, small number of simulations and skip toggles and DI; Intermediate keeps
	# going while the player thinks.
	var cfg = {"hard_deadline_us": deadline_us}
	if _difficulty != "intermediate":
		cfg["max_previews"] = 30
		cfg["passes"] = []
		cfg["max_rows"] = 24    # these two were matched to their level with this table
		cfg["max_cols"] = 48
	if _difficulty == "beginner":
		cfg["max_previews"] = 36
		cfg["temp"] = 0.012
	return cfg


func _has_all_keys(want, got):
	if typeof(want) == TYPE_DICTIONARY:
		if typeof(got) != TYPE_DICTIONARY or got.size() != want.size():
			return false
		for k in want:
			if not got.has(k) or not _has_all_keys(want[k], got[k]):
				return false
		return true
	if typeof(want) == TYPE_ARRAY:
		if typeof(got) != TYPE_ARRAY or got.size() != want.size():
			return false
		for i in range(want.size()):
			if not _has_all_keys(want[i], got[i]):
				return false
		return true
	return true


func _check_sync(snap):
	if typeof(snap) != TYPE_DICTIONARY or _sh == null or not is_instance_valid(_sh.m) or not is_instance_valid(_sh.m.real):
		return false
	var actual = _sh.snapshot(_sh.m.real)
	if not _has_all_keys(actual, snap):
		return false
	return _sh._diff(snap, actual, "") == ""


func _pick_payload(pick_dict):
	if typeof(pick_dict) != TYPE_DICTIONARY:
		return {"action": "Continue", "data": null, "extra": null, "fallback": true}
	return {
		"action": str(pick_dict.get("action", "Continue")),
		"data": pick_dict.get("data"),
		"extra": pick_dict.get("extra"),
		"fallback": false,
	}


func _run_decision(msg, target, method, gen):
	if gen != _match_gen:
		return
	if _sh == null or not is_instance_valid(_sh.m):
		_busy = false
		return
	var refuse_why = WSBOT_SCRIPT.refuse_reason(get_tree(), get_tree().current_scene)
	if refuse_why != "":
		_busy = false
		_cleanup_shadow()
		_reply(target, method, {"type": "error", "message": "refused: " + refuse_why})
		return
	var req_t0_us = OS.get_ticks_usec()
	var turn_i = int(msg.get("turn", 0))
	_active_turn = turn_i
	human_locked = (_locked_turn >= turn_i)
	abort_requested = false

	# Step shadow forward with previous turn's inputs when turn > 0
	if turn_i > 0 and msg.has("inputs"):
		var inps = msg.inputs
		if typeof(inps) != TYPE_ARRAY or inps.size() != 2:
			_busy = false
			_reply(target, method, {"type": "error", "message": "missing inputs for turn %d" % turn_i})
			return
		_begin_slice()
		var sr = _sh.step_co(inps)
		if sr is GDScriptFunctionState:
			yield(sr, "completed")
		if gen != _match_gen:
			return
		if abort_requested or _sh == null or not is_instance_valid(_sh.m):
			_busy = false
			return

	var desynced = not _check_sync(msg.get("snapshot"))
	if desynced:
		var asked_d = []
		for s in range(2):
			if _seats[s]:
				asked_d.append(s)
		_busy = false
		if asked_d.size() == 2:
			var dp = {"action": "Continue", "data": null, "extra": null, "fallback": true}
			_reply(target, method, {
				"type": "picks", "turn": turn_i,
				"picks": [dp, dp.duplicate()],
				"desynced": true, "fallback": true,
				"stop": {"code": "desync", "turn": turn_i},
			})
		else:
			var seat_first = asked_d[0] if not asked_d.empty() else 1
			_reply(target, method, {
				"type": "pick", "turn": turn_i, "seat": seat_first,
				"action": "Continue", "data": null, "extra": null,
				"desynced": true, "fallback": true,
				"stop": {"code": "desync", "turn": turn_i},
			})
		return

	if turn_i > 0 and msg.has("inputs"):
		_guard.observe(_sh.m._state(_sh.m.real), _sh.m._actionable(_sh.m.real), msg.inputs, 1)

	var cap_s = HARD_CAP_S
	if msg.has("bot_clock_s") and typeof(msg.bot_clock_s) in [TYPE_INT, TYPE_REAL]:
		cap_s = min(cap_s, max(1.5, float(msg.bot_clock_s) - CLOCK_MARGIN_S))
	var total_deadline_us = req_t0_us + int(cap_s * 1e6)

	var SearchScript = load(DIR + "/MoveSearch.gd")
	var asked = []
	for s in range(2):
		if _seats[s]:
			asked.append(s)

	var seat_picks = [null, null]
	var win_est = null
	var n_asked = asked.size()
	for si in range(n_asked):
		var s = asked[si]
		var now_us = OS.get_ticks_usec()
		var rem_us = max(0, total_deadline_us - now_us)
		var seat_deadline_us = now_us + int(rem_us / max(1, n_asked - si))
		var cfg = _tier_cfg(seat_deadline_us)
		_begin_slice()
		var dec = SearchScript.new(self, _sh, _vn, _net, _nash, cfg, _guard if _difficulty == "intermediate" else null)
		var r = dec.think_co(s)
		if r is GDScriptFunctionState:
			r = yield(r, "completed")
		if gen != _match_gen:
			return
		if abort_requested:
			_busy = false
			return
		stats.previews += int(r.get("previews", 0))
		seat_picks[s] = _pick_payload(r.get("pick"))
		if win_est == null and r.has("value"):
			win_est = clamp(0.5 * (float(r.value) + 1.0), 0.0, 1.0)

	stats.decisions += 1
	_busy = false
	if _sh != null and is_instance_valid(_sh):
		_sh.idle_freeze()
	if asked.size() == 2:
		var out2 = {
			"type": "picks", "turn": turn_i,
			"picks": [seat_picks[0], seat_picks[1]],
			"desynced": false, "fallback": false,
		}
		if _show_estimate and win_est != null:
			out2["win_est"] = win_est
		_reply(target, method, out2)
	else:
		var s0 = asked[0]
		var pk = seat_picks[s0]
		var out1 = {
			"type": "pick", "turn": turn_i, "seat": s0,
			"action": pk.action, "data": pk.data, "extra": pk.extra,
			"desynced": false, "fallback": pk.fallback,
		}
		if _show_estimate and win_est != null:
			out1["win_est"] = win_est
		_reply(target, method, out1)
