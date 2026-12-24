extends Node
# The bot's own copy of the match: a YomiMatch (the mod's real match + reused preview game) kept in step with the
# game's on-screen match by playing both players' exact inputs every turn. Everything the bot does (candidates,
# expand, previews) happens on this copy, never on the match the player sees.
#
# Isolation from the on-screen match (both live in one scene tree):
#   - The copy's two games sit inside a Viewport that never renders, with its own 2D world and no audio listener:
#     nothing of it is drawn, its cameras never take over the screen, and its positional sounds have no listener.
#   - The game's globals the simulation writes (Global.current_game and active_sfx_overrides, ReplayManager's state, Global.rng's state) are
#     swapped in only while bot work runs (ctx_in / ctx_out, around every slice), so the on-screen match never sees
#     the copy's values and the copy sees exactly what it would alone (as under YomiServer).
#   - Work runs in slices (the host's `over()` / `pause()`), with frames in between.
#
# Candidate rules: set 7 as the fleet plays it (rules d1bd8211465b): set 6 with SET7_KEYS and switch_sets on, set 5's
# switches all on; legality from the game's own action panel (YomiServer's mode without LegalityCopy.gd).
#
#   var sh = Shadow.new(); add_child(sh); sh.setup(host, mod_dir)
#   yield(sh.start_co(match_data, "Ninja", "Robot", seed), "completed")    # (when it yields)
#   yield(sh.step_co([p1_input, p2_input]), "completed")                   # each {action, data, extra}

const RM_KEYS = ["frames", "playback", "resimulating", "play_full", "resim_tick", "replaying_ingame",
	"chess_timer_state"]
const GLOBAL_KEYS = ["current_game", "active_sfx_overrides"]  # Global's variables the copy's games write
const SET6_KEYS = ["pairs_ninja", "pairs_cowboy", "pairs_wizard", "pairs_mutant", "pairs_robot", "triples",
	"toggle_only_ninja", "toggle_only_cowboy", "toggle_only_wizard", "toggle_only_mutant", "toggle_only_robot",
	"clicks_ninja", "clicks_cowboy", "clicks_wizard", "clicks_mutant", "clicks_robot"]
const SET6_EXTRA_KEYS = ["juke_sections", "l1_pool", "xy_fine", "di_fine_all", "multi_xy_base", "multi_xy",
	"l1_panel_dirs", "switch_sets"]
const SET7_KEYS = ["juke_sections", "l1_pool", "xy_fine", "di_fine_all", "multi_xy_base", "multi_xy"]
const SET5_KEYS = ["draw_pairs", "gun_aim_fine", "bullet_di", "draw_base"]

var host = null      # the slicer (over(), pause()); WsBot or a test harness
var mod_dir = ""     # the folder with YomiMatch.gd, Candidates.gd, Legality.gd, ...
var vp = null
var own_vp = true
# How the copy is freed. "now" (default): deleted at once, in place in the tree, inside the copy's globals context.
# "detach" (remove_child, then queue_free) crashes the game natively in some positions (found: a Ninja grappling hook
# locked on with ten live objects; reproducible), as did freeing a detached viewport; "queue" (queue_free in place,
# as YomiServer does) is safe too but its tree-exit code then runs with the screen's globals.
var free_mode = "now"
var m = null         # the YomiMatch
var ox = null        # ObsExt, attached to m
var in_ctx = false
var split_step = true  # the real step's ticks may pause between ticks (frames pass, as in the on-screen game)
# Candidate generation with slice checks inside (CoGen.gd) instead of one generate() call per seat.
# Slicing avoids long turn-open frame stalls on large candidate lists; Mutant stays un-sliced below
# because frame boundaries inside Mutant's widget panel can alter its extra-set count.
var cogen = false
var _cogen = null
# Characters whose seats always generate in one block even with cogen on: Mutant, the only character whose candidate
# lists sliced generation changed (72 of 212 Mutant seat-lists on the 612 restored decisions, 11/29; 0 of 1,012
# for the others). Its block generation is short (Mutant's worst turn-open freeze ~0.8 s loaded, phase 3).
const COGEN_OFF = ["Mutant"]
var cogen_off = COGEN_OFF


# Whether seat `seat`'s candidates are generated in slices (CoGen) or in one exact block.
func cogen_for(seat):
	return cogen and m != null and not (str(m.characters[seat]) in cogen_off)
# The mod's expand speed switches on the copy's real-match generators, as YomiMatch.start sets them
# (mod/candidates-speed: legality per decision, set-7 xy children cached, one widget epoch per batched expand; the same
# answers). start_co builds the match step by step instead of calling start(), so it sets them itself. A mod without
# them (public main b8f4702) is left as it is.
var speed_flags = true
var ui_vals = {}
var sh_vals = {}
var sh_rng = 0
var ui_rng = 0
# SteamHustle.STARTED is off while the copy's globals are in: the game's Steam calls (achievement unlocks: SteamY.gd
# unlock_achievement returns at once without it) never fire from the copy's games. Restored at ctx_out.
var _steam = null
var ui_steam_started = null
# The cameras in group "Camera" (the on-screen game's) while the copy runs: BaseObj.get_camera() returns the first
# non-ghost camera there, and the copy's games are not ghosts, so without this a copy fighter's grab_camera_focus()
# (Robot's KillProcessSpin) and screen_bump() reached the player's camera (review 12/1; seen: every copy spin took
# its focus). Out of the group in ctx_in, back in ctx_out; camera calls are visual only, the simulation never reads them.
var _cams_out = []
var debug_globals = false  # log autoload variables the copy's work changed outside the swapped ones
var global_changes = {}
var _snap = {}
var stats = {"step_us": 0, "gen_us": [0, 0], "steps": 0, "ticks": 0, "start_us": 0}
# Silence: the copy's viewport has its own 2D world with no audio listener, so its positional (2D) players have no
# listener and stay silent; plain (non-positional) players would play anyway. Every plain or 3D player that enters the
# tree inside the copy's viewport, or anywhere while the copy's globals are in, is kept on a muted bus at -80 dB
# (SILENT_BUS, made once): set when it enters the tree and again at every ctx_out (game scripts set bus / volume after
# adding a player).
const SILENT_BUS = "HustleBotSilent"
var silenced = 0
var _players = []


# vp_: a hidden viewport that outlives this copy (make_viewport(); one per bot): the copy's games are freed inside it
# while its 2D world stays. Without one, the copy makes and frees its own.
func setup(host_, mod_dir_, vp_ = null):
	host = host_
	mod_dir = mod_dir_
	pause_mode = PAUSE_MODE_PROCESS
	silent_bus()
	if not get_tree().is_connected("node_added", self, "_on_node_added"):
		get_tree().connect("node_added", self, "_on_node_added")
	if vp_ != null:
		vp = vp_
		own_vp = false


# The copy's viewport has the game's own viewport size: the generators' hidden UI (legality panel, extra-set panels,
# data widgets) is laid out against it at frame ends, as under YomiServer (whose games sit in the root viewport); a
# 4 x 4 viewport changed a Robot aim widget's values (an XY plot's mapping follows its laid-out size). It never renders.
static func make_viewport(size = Vector2(640, 360)):
	var v = Viewport.new()
	v.name = "WsBotShadow"
	v.size = size
	v.render_target_update_mode = Viewport.UPDATE_DISABLED
	v.audio_listener_enable_2d = false
	v.audio_listener_enable_3d = false
	v.disable_3d = true
	v.usage = Viewport.USAGE_2D
	v.gui_disable_input = true
	return v


# The muted bus (made once per game session).
static func silent_bus():
	var i = AudioServer.get_bus_index(SILENT_BUS)
	if i < 0:
		AudioServer.add_bus()
		i = AudioServer.get_bus_count() - 1
		AudioServer.set_bus_name(i, SILENT_BUS)
	AudioServer.set_bus_mute(i, true)
	AudioServer.set_bus_volume_db(i, -80.0)
	return i


func _on_node_added(n):
	if not (n is AudioStreamPlayer or n is AudioStreamPlayer3D):
		return
	if in_ctx or (vp != null and is_instance_valid(vp) and vp.is_a_parent_of(n)):
		n.bus = SILENT_BUS
		n.volume_db = -80.0
		_players.append(n)
		silenced += 1


func _silence_players():
	var keep = []
	for n in _players:
		if is_instance_valid(n):
			n.bus = SILENT_BUS
			n.volume_db = -80.0
			keep.append(n)
	_players = keep


static func set6_d1bd():
	var d = {}
	for k in SET6_KEYS:
		d[k] = k.begins_with("pairs_") or k.begins_with("clicks_")
	for k in SET6_EXTRA_KEYS:
		d[k] = false
	for k in SET7_KEYS:
		d[k] = true
	d["switch_sets"] = true
	return d


static func set5_all():
	var d = {}
	for k in SET5_KEYS:
		d[k] = true
	return d


# --- the globals swap ------------------------------------------------------------------------------------

func ctx_in():
	if in_ctx:
		return
	_idle_thaw()
	in_ctx = true
	for k in GLOBAL_KEYS:
		ui_vals["G." + k] = Global.get(k)
		Global.set(k, sh_vals["G." + k])
	for k in RM_KEYS:
		ui_vals[k] = ReplayManager.get(k)
		ReplayManager.set(k, sh_vals[k])
	if Global.rng != null:
		ui_rng = Global.rng.state
		Global.rng.state = sh_rng
	if _steam == null and is_inside_tree():
		_steam = get_tree().root.get_node_or_null("SteamHustle")
	if is_instance_valid(_steam) and _steam.get("STARTED") != null:
		ui_steam_started = _steam.STARTED
		_steam.STARTED = false
	_cams_out = []
	if is_inside_tree():
		for c in get_tree().get_nodes_in_group("Camera"):
			if is_instance_valid(c):
				c.remove_from_group("Camera")
				_cams_out.append(c)
	if debug_globals:
		_snap = _globals_now()


func ctx_out():
	if not in_ctx:
		return
	if debug_globals:
		var now = _globals_now()
		for k in now:
			if _snap.get(k) != now[k]:
				global_changes[k] = global_changes.get(k, 0) + 1
	in_ctx = false
	for k in GLOBAL_KEYS:
		sh_vals["G." + k] = Global.get(k)
		Global.set(k, ui_vals["G." + k])
	for k in RM_KEYS:
		sh_vals[k] = ReplayManager.get(k)
		ReplayManager.set(k, ui_vals[k])
	if Global.rng != null:
		sh_rng = Global.rng.state
		Global.rng.state = ui_rng
	if is_instance_valid(_steam) and ui_steam_started != null:
		_steam.STARTED = ui_steam_started
	for c in _cams_out:
		if is_instance_valid(c) and not c.is_in_group("Camera"):
			c.add_to_group("Camera")
	_cams_out = []
	if not _players.empty():
		_silence_players()


# A job's pause (a slice ends mid-job): the copy's globals out, and the per-frame processing of the copy's candidate
# generators and legality panels (their hidden UI: the extra-set panel, data widgets, the action-button panel) frozen
# until the job resumes, so a job spread over frames sees what it would in one block (as YomiServer runs generate()
# and the phase 2a builds). Found: with them processing between slices, a Mutant move's extra-set slots came out 9
# instead of 11. Between jobs they process as usual.
var _frozen = []


func pause_out():
	ctx_out()
	_frozen = []
	if m == null or not is_instance_valid(m):
		return
	for c in m.get_children():
		if c == m.real or c == m.ghost:
			if copy_freeze >= 2 and is_instance_valid(c):
				_freeze_all(c, _games_frozen)
			continue
		_freeze(c)


var frozen_last = 0
var copy_freeze = 1       # see idle_freeze: 0 off, 1 (default) idle, 2 idle + the copy's games between slices
var _idle_frozen = []
var _games_frozen = []
var idle_frozen_last = 0


func _freeze_all(n, out_):
	var f = [n.is_processing(), n.is_physics_processing(), n.is_processing_internal(), n.is_physics_processing_internal()]
	if f[0] or f[1] or f[2] or f[3]:
		out_.append([n, f])
		if f[0]:
			n.set_process(false)
		if f[1]:
			n.set_physics_process(false)
		if f[2]:
			n.set_process_internal(false)
		if f[3]:
			n.set_physics_process_internal(false)
	for c in n.get_children():
		_freeze_all(c, out_)


func _thaw_all(lst):
	for e in lst:
		var n = e[0]
		if is_instance_valid(n):
			if e[1][0]:
				n.set_process(true)
			if e[1][1]:
				n.set_physics_process(true)
			if e[1][2]:
				n.set_process_internal(true)
			if e[1][3]:
				n.set_physics_process_internal(true)


# After a job: the whole copy stops processing until the next ctx_in (copy_freeze >= 1).
func idle_freeze():
	if copy_freeze < 1 or in_ctx or vp == null or not is_instance_valid(vp) or not _idle_frozen.empty():
		return
	_freeze_all(vp, _idle_frozen)
	idle_frozen_last = _idle_frozen.size()


func _idle_thaw():
	if not _idle_frozen.empty():
		_thaw_all(_idle_frozen)
		_idle_frozen = []




func pause_in():
	frozen_last = _frozen.size()
	_thaw_all(_games_frozen)
	_games_frozen = []
	for e in _frozen:
		var n = e[0]
		if is_instance_valid(n):
			if e[1]:
				n.set_process(true)
			if e[2]:
				n.set_physics_process(true)
	_frozen = []
	ctx_in()


func _freeze(n):
	var p = n.is_processing()
	var q = n.is_physics_processing()
	if p or q:
		_frozen.append([n, p, q])
		if p:
			n.set_process(false)
		if q:
			n.set_physics_process(false)
	for c in n.get_children():
		_freeze(c)


# After a bot job died (WsBot's watchdog): whatever it left frozen processes again and the screen's globals (Global,
# ReplayManager, the rng, SteamHustle.STARTED) are back, wherever the job stopped.
func recover():
	_idle_thaw()
	_thaw_all(_games_frozen)
	_games_frozen = []
	for e in _frozen:
		var n = e[0]
		if is_instance_valid(n):
			if e[1]:
				n.set_process(true)
			if e[2]:
				n.set_physics_process(true)
	_frozen = []
	ctx_out()


# A cheap fingerprint of every autoload's script variables (debug): object ids, container sizes, plain values.
func _globals_now():
	var out = {}
	for n in get_tree().root.get_children():
		if n == get_tree().current_scene or n.get_script() == null:
			continue
		if n.name in ["WsBot", "WsTest", "YomiTest"]:
			continue
		for p in n.get_property_list():
			if not (p.usage & PROPERTY_USAGE_SCRIPT_VARIABLE):
				continue
			if n == Global and p.name in GLOBAL_KEYS:
				continue
			if n == ReplayManager and p.name in RM_KEYS:
				continue
			var v = n.get(p.name)
			var t = typeof(v)
			var fp
			if t == TYPE_OBJECT:
				fp = v.get_instance_id() if is_instance_valid(v) else 0
			elif t == TYPE_DICTIONARY or t == TYPE_ARRAY:
				fp = "%d:%d" % [t, v.size()]
			elif t == TYPE_STRING or t == TYPE_INT or t == TYPE_REAL or t == TYPE_BOOL or t == TYPE_NIL:
				fp = v
			else:
				fp = str(v)
			out[n.name + "." + p.name] = fp
	return out


# --- start ---------------------------------------------------------------------------------------------

# YomiMatch.start, step for step, with slice checks between the heavy parts. settings: the on-screen match's
# match_data (its selected_characters and seed are set again here, as start does).
func start_co(settings, p1, p2, seed_):
	var t0 = OS.get_ticks_usec()
	# The copy's globals start from the on-screen game's (deep copies), then start() resets what it resets.
	for k in RM_KEYS:
		var v = ReplayManager.get(k)
		sh_vals[k] = v.duplicate(true) if typeof(v) == TYPE_DICTIONARY or typeof(v) == TYPE_ARRAY else v
	sh_vals["playback"] = false
	sh_vals["resimulating"] = false
	sh_vals["replaying_ingame"] = false
	sh_vals["play_full"] = false
	sh_vals["G.current_game"] = null
	var sfx = Global.get("active_sfx_overrides")
	sh_vals["G.active_sfx_overrides"] = sfx.duplicate(true) if typeof(sfx) == TYPE_DICTIONARY or typeof(sfx) == TYPE_ARRAY else sfx
	sh_rng = Global.rng.state if Global.rng != null else 0
	ctx_in()
	if vp == null:
		vp = make_viewport(get_tree().root.size)
		own_vp = true
		add_child(vp)
	m = load(mod_dir + "/YomiMatch.gd").new()
	m.legality_mode = "game"
	vp.add_child(m)
	m.candidate_sets = ["6", "6"]
	m.set5 = set5_all()
	var s6 = set6_d1bd()
	m.set6 = s6
	m.set7 = s6.duplicate()
	m.characters = [p1, p2]
	m.copy_mode = "dirty"
	m.div = {"compared": 0, "diverged": 0, "fields": {}, "recent": []}
	m.divergence_log = ""
	m.match_data = settings.duplicate(true)
	m.match_data["selected_characters"] = {1: {"name": p1}, 2: {"name": p2}}
	m.match_data["seed"] = seed_
	ReplayManager.playback = false
	ReplayManager.resimulating = false
	ReplayManager.init()
	m.real = m._new_game()
	if host.over():
		yield(host.pause(self), "completed")
		if not is_instance_valid(m):
			return false
	m.raw_start = [m._raw_full(m.real.p1), m._raw_full(m.real.p2)]
	m.gens = m._make_gens(m.real, 0)
	if speed_flags:
		for c in m.gens:
			if c.get("legal_per_decision") != null:
				c.legal_per_decision = true
				c.xy_kids_cache = true
				c.batch_epochs = true
	for i in range(2):
		var sm = [m.real.p1, m.real.p2][i].state_machine
		sm.connect("state_exited", m, "_on_real_state_exited", [i])
		sm.connect("state_changed", m, "_on_real_state_changed", [i])
	if host.over():
		yield(host.pause(self), "completed")
		if not is_instance_valid(m):
			return false
	m._make_ghost(0)
	if host.over():
		yield(host.pause(self), "completed")
		if not is_instance_valid(m):
			return false
	m._advance(m.real)
	var r = _begin_turn_co()
	if r is GDScriptFunctionState:
		yield(r, "completed")
	if not is_instance_valid(m):
		return false
	var ox_path = get_script().resource_path.get_base_dir() + "/ObsExt.gd"
	if File.new().file_exists(ox_path):
		ox = load(ox_path).new()
		ox.attach(m)
	stats.start_us = OS.get_ticks_usec() - t0
	ctx_out()
	return true


# YomiMatch._begin_turn, a slice check between the two seats' candidate generation.
func _begin_turn_co():
	m.real_version += 1
	m.handles.clear()
	m.ghost_holds = 0
	if m.real.should_game_end():
		m.cands = [[], []]
		return
	m._open_turn(m.real)
	var cs = [[], []]
	for seat in range(2):
		var t = OS.get_ticks_usec()
		var p0 = host.paused_us
		if cogen_for(seat):
			if _cogen == null:
				_cogen = load(get_script().resource_path.get_base_dir() + "/CoGen.gd").new()
			var st = _cogen.generate_co(m.gens[seat], host, self)
			if st is GDScriptFunctionState:
				st = yield(st, "completed")
			if not is_instance_valid(m):    # the match was cleaned up during a pause; callers check too
				return
			cs[seat] = st
		else:
			cs[seat] = m.gens[seat].generate()
		var dt = OS.get_ticks_usec() - t - (host.paused_us - p0)
		if not cogen_for(seat):  # one block: the longest is this seat's worst turn-open freeze
			stats["gen_block_max_us"] = max(stats.get("gen_block_max_us", 0), OS.get_ticks_usec() - t)
		stats.gen_us[seat] += dt
		m.stats.gen_us += dt
		if seat == 0 and host.over():
			m.cands = [cs[0], []]
			yield(host.pause(self), "completed")
			if not is_instance_valid(m):
				return
	m.cands = cs
	m.stats.gens += 1


# --- step ----------------------------------------------------------------------------------------------

# YomiMatch._play with both seats' exact inputs ({action, data, extra}, as each fighter got them), the turn's
# ticks with slice checks between ticks (split_step), then the next turn's opening.
func step_co(inputs):
	ctx_in()
	var t = OS.get_ticks_usec()
	m.capture_real = [[], []]
	m.trace = null
	var input_tick = m.real.current_tick + 1
	m._submit(m.real, inputs[0], inputs[1])
	var n = 0
	var g = m.real
	while not g.is_waiting_on_player() and not g.should_game_end() and n < m.TICK_CAP:
		g.tick()
		n += 1
		if split_step and host.over():
			yield(host.pause(self), "completed")
			if not is_instance_valid(m) or not is_instance_valid(m.real):
				return false
	for id in [1, 2]:
		var rec = ReplayManager.frames[id].get(input_tick)
		if rec != null:
			m.replay_frames[id][input_tick] = rec.duplicate(true)
	m.last_trace = null
	m.stats.steps += 1
	m.turn += 1
	var r = _begin_turn_co()
	if r is GDScriptFunctionState:
		yield(r, "completed")
	if not is_instance_valid(m):
		return false
	m.entered_real = m.capture_real
	m.capture_real = null
	m.monitor.clear()
	stats.steps += 1
	stats.ticks += n
	stats.step_us += OS.get_ticks_usec() - t
	ctx_out()
	return n


# Resync: the on-screen game's state copied into the copy's real match with the mod's own preview copy routine
# (YomiMatch._copy_real_to, full mode, source = the screen's game), then this turn's candidates generated again. Used
# when the sync check finds a difference: the copy then decides on the screen's position. The copy routine is the one
# every preview uses (its known drift: Mutant juke_pips / bc_charge, Wizard telekinesis objects, phase 2a).
func resync_co(ui_game):
	ctx_in()
	var t = OS.get_ticks_usec()
	var own_real = m.real
	var mode = m.copy_mode
	m.real = ui_game
	m.copy_mode = "full"
	m._copy_real_to(own_real)
	m.real = own_real
	# the screen's fighters may hold a person's locked-in move for this turn: never kept in the copy (each preview
	# submits its own candidates and nothing reads these before that; the bot knows only THAT a person
	# locked in, never what)
	for f in [own_real.p1, own_real.p2]:
		f.queued_action = null
		f.queued_data = null
		f.queued_extra = null
	m.copy_mode = mode
	m.real_version += 1
	m.ghost_version = -1
	m.handles.clear()
	m.ghost_holds = 0
	m.monitor.clear()
	var cs = [[], []]
	for seat in range(2):
		if cogen_for(seat):
			if _cogen == null:
				_cogen = load(get_script().resource_path.get_base_dir() + "/CoGen.gd").new()
			var st = _cogen.generate_co(m.gens[seat], host, self)
			if st is GDScriptFunctionState:
				st = yield(st, "completed")
			if not is_instance_valid(m):    # the match was cleaned up during a pause; callers check too
				return
			cs[seat] = st
		else:
			cs[seat] = m.gens[seat].generate()
	m.cands = cs
	stats["resync_us"] = stats.get("resync_us", 0) + OS.get_ticks_usec() - t
	ctx_out()
	return true


# The on-screen sync check's view of a game (YomiHuman._snapshot's fields).
static func snapshot(g):
	var ps = []
	for p in [g.p1, g.p2]:
		var pos = p.get_pos()
		var vel = p.get_vel()
		var st = p.current_state()
		ps.append({"hp": p.hp, "x": pos.x, "y": pos.y, "vx": str(vel.x), "vy": str(vel.y),
			"facing": p.get_facing_int(), "state": st.state_name, "state_tick": st.current_tick,
			"hitlag": p.hitlag_ticks, "busy_interrupt": p.busy_interrupt, "grounded": p.is_grounded(),
			"meter": p.supers_available, "meter_partial": p.super_meter, "burst": p.bursts_available,
			"burst_partial": p.burst_meter, "combo": p.combo_count, "feints": p.feints, "air_options": p.air_option_bar})
	var objs = []
	for o in g.objects:
		if is_instance_valid(o) and not o.disabled:
			var opos = o.get_pos()
			var ost = o.current_state()
			objs.append({"kind": o.filename.get_file().get_basename(), "owner": o.id, "x": opos.x, "y": opos.y,
				"state": ost.state_name if ost else ""})
	return {"tick": g.current_tick, "players": ps, "objects": objs}


# "" when the copy's real match equals the on-screen game g (snapshot fields), else the first difference.
func sync_diff(g):
	var a = snapshot(g)
	var b = snapshot(m.real)
	last_snaps = [a, b]
	return _diff(a, b, "")


var last_snaps = []


func _diff(a, b, path):
	if typeof(a) == TYPE_DICTIONARY and typeof(b) == TYPE_DICTIONARY:
		for k in a:
			if not b.has(k):
				return "%s.%s missing" % [path, k]
			var d = _diff(a[k], b[k], "%s.%s" % [path, k])
			if d != "":
				return d
		return ""
	if typeof(a) == TYPE_ARRAY and typeof(b) == TYPE_ARRAY:
		if a.size() != b.size():
			return "%s: %d vs %d entries" % [path, a.size(), b.size()]
		for i in range(a.size()):
			var d = _diff(a[i], b[i], "%s[%d]" % [path, i])
			if d != "":
				return d
		return ""
	if typeof(a) != typeof(b) or a != b:
		return "%s: %s vs %s" % [path, str(a), str(b)]
	return ""


func free_copy():
	if own_vp and vp != null and is_instance_valid(vp) and free_mode == "now":
		if m != null and is_instance_valid(m):
			ctx_in()
			m.free()
			ctx_out()
		remove_child(vp)
		vp.queue_free()
		vp = null
		m = null
		ox = null
		return
	if not own_vp:
		if m != null and is_instance_valid(m):
			if free_mode == "queue":
				m.queue_free()
			elif free_mode == "now":
				ctx_in()  # deleted now, in place (in the tree), with the copy's own globals in place
				m.free()
				ctx_out()
			else:
				ctx_in()  # the copy's games leave the tree with their own globals in place; deleted at the frame's end
				vp.remove_child(m)
				ctx_out()
				m.queue_free()
		m = null
		ox = null
		return
	if vp != null and is_instance_valid(vp):
		# The copy's games leave the tree with their own globals in place; the detached nodes are deleted at the end
		# of the frame (queue_free: no deferred call or signal of theirs can land on a freed object mid-frame).
		ctx_in()
		remove_child(vp)
		ctx_out()
		vp.queue_free()
	vp = null
	m = null
	ox = null
