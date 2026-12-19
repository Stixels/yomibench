extends Node
# Godot 3.5 — HustleBot match driver.
# Plays HustleBot's seat(s) of a singleplayer match via the local compiled engine (EngineHost.gd):
#   1. Detects each open turn decision and manages the singleplayer ranked chess clock.
#   2. Sends a compact state snapshot, previous turn's inputs, and clock budget to the engine.
#   3. Holds the engine's pick hidden until the player locks in (never peeking at the player's move).
#   4. Verifies offline/anti-cheat guards and move legality before submitting through ActionButtons.
#   5. On any engine failure or desync, cleanly restores panels and hands the seat back to the player.

signal match_done(summary)
signal match_notice(text)

const PHASE_IDLE = "idle"
const PHASE_STARTING = "starting"
const PHASE_PLAYING = "playing"
const PHASE_ENDED = "ended"

const EMATCH_NONE = ""
const EMATCH_SENT = "sent"
const EMATCH_OK = "ok"

const BACKSTOP_S = 1.5
const WATCHDOG_S = 30.0
const ENGINE_MATCH_S = 15.0
const ENGINE_GRACE_S = 6.0
const ENGINE_START_WAIT_S = 20.0  # shorter than WATCHDOG_S so startup timeout never races watchdog Continue
const LOCKIN_DEBOUNCE_S = 0.25    # mirrors multiplayer's 0.25 s Spacebar lock-in delay
const ENGINE_THINK = "ranked"
const GAME_VERSION = "1.11.x"
const GAME_VERSION_MINOR = "1.11"
const CHARACTERS = ["Ninja", "Cowboy", "Wizard", "Robot", "Mutant"]
const BASE_ONLY = "plays the five base characters for now"
const SENTINEL_ACTIONS = ["Continue", "ContinueAuto", "Forfeit", "Undo"]
const VANILLA_SCRIPT_PREFIX = "res://characters/"
# Top-level vanilla res:// directories; "soupmodoptions" is intentionally omitted because 1.11 merged
# that menu-only mod into the base game while many players still have legacy SoupModOptions subscribed.
const VANILLA_ROOT_DIRS = [
	"addons", "android", "assets", "bin", "bordermanager", "characters", "clumsy", "cl_port",
	"filemanager", "framework", "fx", "lib", "mechanics", "modloader", "networking", "obj",
	"projectile", "sound", "supporter", "ui",
]
const VANILLA_ROOT_EXTS = [".gd", ".gdc", ".tscn", ".scn", ".tres", ".res", ".remap", ".import", ".cfg", ".dll", ".so", ".dylib", ".godot"]
const IMPORT_MEDIA_EXTS = [".stex", ".md5", ".mp3str", ".oggstr", ".sample", ".fontdata", ".ctex", ".s3tc"]
const MAX_ERRORS = 20

# Match state
var main = null
var game = null
var seats = [false, true]
var panels = [null, null]
var phase = PHASE_IDLE
var inputs_at = {}
var lockin_tick = [-1000, -1000]
var decision_tick = -1000
var decision_msec = 0
var decision_usec = 0
var picks = [null, null]
var pick_extra = [null, null]
var submitted_for = [-1000, -1000]
var single_clock = false
var human_untimed = false
var turn = 0
var turn_log = []
var cur = {}
var illegal_prevented = 0
var fallbacks = 0
var timeouts = [0, 0]
var errors = []
var match_t0 = 0
var result = {}
var refused = ""
var watchdogs = 0
var panel_saved = [null, null]
var human_shortcut_saved = [null, null]
var panels_restored = false
var vanilla_states = [null, null]
var modded_states = [{}, {}]
var mod_notice_count = 0

# Compiled engine state (EngineHost.gd)
var engine = null
var engine_mode = false
var engine_difficulty = "hustlebot"
var engine_use_think_time = true
var engine_show_estimate = false
var engine_cpu_mode = "light"
var engine_cap_s = 18.0
var pending_win_est = null
var shown_win_est = null
var engine_wait = false
var engine_turn = 0
var engine_match = EMATCH_NONE
var engine_match_usec = 0
var engine_sent_tick = -1000
var engine_sent_usec = 0
var engine_last_tick = -1000
var engine_last_inputs = null
var engine_stats = {"decisions": 0, "fallback_turn": -1, "fallback_why": "", "think_ms": [], "desynced": 0}


func setup():
	pause_mode = PAUSE_MODE_PROCESS
	# Run after ActionButtons._process (priority 0), which re-applies SelectButton.shortcut each frame.
	process_priority = 1
	set_process(true)


func is_active():
	return phase in [PHASE_STARTING, PHASE_PLAYING]


# --- match lifecycle ----------------------------------------------------------------------------------------------

func begin_match(main_, seats_, untimed = false):
	main = main_
	seats = seats_
	human_untimed = untimed
	_restore_panels()
	panels = [null, null]
	panel_saved = [null, null]
	human_shortcut_saved = [null, null]
	panels_restored = false
	vanilla_states = [null, null]
	modded_states = [{}, {}]
	mod_notice_count = 0
	phase = PHASE_STARTING
	refused = ""
	game = null
	inputs_at = {}
	lockin_tick = [-1000, -1000]
	decision_tick = -1000
	picks = [null, null]
	pick_extra = [null, null]
	submitted_for = [-1000, -1000]
	turn = 0
	turn_log = []
	cur = {}
	illegal_prevented = 0
	fallbacks = 0
	timeouts = [0, 0]
	errors = []
	result = {}
	watchdogs = 0
	match_t0 = OS.get_ticks_msec()
	_release_clock(false)
	engine_mode = engine != null and engine.can_start()
	engine_wait = false
	engine_turn = 0
	engine_match = EMATCH_NONE
	engine_sent_tick = -1000
	engine_last_tick = -1000
	engine_last_inputs = null
	pending_win_est = null
	shown_win_est = null
	engine_stats = {"decisions": 0, "fallback_turn": -1, "fallback_why": "", "think_ms": [], "desynced": 0}


func _attach():
	if not is_instance_valid(main) or not is_instance_valid(main.game) or not main.game.game_started:
		return
	var why = refuse_reason(get_tree(), main)
	if why == "":
		why = unsupported_reason(main.game.match_data)
	if why != "":
		refused = why
		phase = PHASE_IDLE
		return
	if not engine_mode:
		phase = PHASE_IDLE
		return
	game = main.game
	panels = [main.get_node("%P1ActionButtons"), main.get_node("%P2ActionButtons")]
	game.connect("game_ended", self, "_on_game_ended")
	game.p1.connect("action_selected", self, "_on_input", [1])
	game.p2.connect("action_selected", self, "_on_input", [2])
	for s in range(2):
		if not seats[s]:
			continue
		# Grey out the bot's panel and disconnect Select / Auto so clicks only preview moves.
		var p = panels[s]
		var auto = p.get_node("%AutoButton")
		panel_saved[s] = {"auto_pressed": auto.pressed, "auto_disabled": auto.disabled}
		p.set_process_input(false)
		auto.set_pressed_no_signal(false)
		auto.disabled = true
		var sel = p.get_node("%SelectButton")
		if sel.is_connected("pressed", p, "_on_submit_pressed"):
			sel.disconnect("pressed", p, "_on_submit_pressed")
		p.modulate = Color("b3b3b3")
	_scan_modded_states()
	_hide_modded_buttons()
	_take_clock()
	phase = PHASE_PLAYING


# --- offline / anti-cheat and compatibility guards ----------------------------------------------------------------

static func refuse_reason(tree, main_ = null, with_replay = true):
	var net = tree.root.get_node_or_null("Network")
	if tree.network_peer != null:
		return "a network session is open"
	if net != null:
		if net.get("multiplayer_active") or net.get("steam") or net.get("direct_connect"):
			return "a multiplayer session is open"
		if net.get("lan_room_active") or net.get("pending_start") or net.get("match_live") or net.get("multiplayer_client") != null:
			return "a multiplayer session is open"
		var room_code = net.get("relay_room_code")
		if typeof(room_code) == TYPE_STRING and room_code != "":
			return "a crossplay room is open"
		if net.get("relay_spectating") or net.get("relay_spectate_pending"):
			return "spectating a match"
		if net.get("relay_replay_challenge_pending"):
			return "a replay challenge is active"
	var lobby = tree.root.get_node_or_null("SteamLobby")
	if lobby != null and ((lobby.get("LOBBY_ID") != null and lobby.LOBBY_ID != 0) or lobby.get("SPECTATING")):
		return "a Steam lobby is open"
	if main_ != null and is_instance_valid(main_):
		if not main_.get("singleplayer"):
			return "not a singleplayer match"
		var g = main_.get("game")
		if is_instance_valid(g):
			if g.get("spectating"):
				return "spectating a match"
			var md = g.get("match_data")
			if typeof(md) == TYPE_DICTIONARY:
				if md.get("spectating"):
					return "spectating a match"
				if md.get("replay_challenge"):
					return "a replay challenge is active"
				if with_replay and md.has("replay"):
					return "a replay is playing"
	if with_replay and (ReplayManager.playback or ReplayManager.get("replaying_ingame")):
		return "a replay is playing"
	return ""


static func _base_game_version(ver):
	var parts = str(ver).split("-")
	if parts.size() > 1:
		var last = parts[parts.size() - 1]
		if last.length() > 0 and last.length() <= 10 and last.is_valid_hex_number():
			parts.remove(parts.size() - 1)
	return PoolStringArray(parts).join("-")


static func version_supported(ver):
	var base = _base_game_version(ver)
	if base.ends_with("-steam"):
		base = base.substr(0, base.length() - 6)
	var prefix = GAME_VERSION_MINOR + "."
	if not base.begins_with(prefix):
		return false
	var patch = base.substr(prefix.length())
	return patch.length() > 0 and patch.is_valid_integer() and int(patch) >= 0 and str(int(patch)) == patch


static func _split_folders(raw):
	var out = []
	for part in str(raw).split(","):
		var s = part.strip_edges()
		if s != "":
			out.append(s)
	return out


static func _zip_manifest_rec(ml, zip_path):
	if ml == null or zip_path == "":
		return null
	var cache = ml.get("_manifest_cache")
	if typeof(cache) != TYPE_DICTIONARY or not cache.has(zip_path):
		return null
	var rec = cache[zip_path]
	if typeof(rec) != TYPE_DICTIONARY or typeof(rec.get("entries")) != TYPE_ARRAY:
		return null
	return rec


static func _ml_cache(ml, key):
	if ml == null:
		return null
	if ml.has_meta(key):
		var c = ml.get_meta(key)
		if typeof(c) == TYPE_DICTIONARY:
			return c
	var fresh = {}
	ml.set_meta(key, fresh)
	return fresh


static func _zip_path_replaces_vanilla(ml, zip_path):
	var zp = str(zip_path)
	var rec = _zip_manifest_rec(ml, zp)
	var entries = rec["entries"] if rec != null else null
	# Fail closed when mounted archive entries are unavailable or empty (e.g. .pck packs gdunzip cannot list).
	if entries == null or entries.empty():
		return true
	# Archives mount once at boot; cache per-archive verdicts keyed by zip_path + manifest hash so
	# per-frame panel checks don't rescan multi-thousand-entry character ZIPs every frame.
	var ckey = zp + "|" + str(rec.get("hash", "")) + "|" + str(entries.size())
	var memo = _ml_cache(ml, "hustlebot_zip_vanilla_cache")
	if memo != null and memo.has(ckey):
		return bool(memo[ckey])
	var replaces = false
	for raw in entries:
		var p = str(raw).replace("\\", "/").to_lower()
		while p.begins_with("/"):
			p = p.substr(1)
		if p.begins_with("res://"):
			p = p.substr(6)
		if p == "" or p.ends_with("/"):
			continue
		if not ("/" in p):
			for ext in VANILLA_ROOT_EXTS:
				if p.ends_with(ext):
					replaces = true
					break
			if replaces:
				break
			continue
		var seg = p.split("/")[0]
		if seg in VANILLA_ROOT_DIRS:
			replaces = true
			break
		if seg == ".import":
			var ok_media = false
			for mext in IMPORT_MEDIA_EXTS:
				if p.ends_with(mext):
					ok_media = true
					break
			if not ok_media:
				replaces = true
				break
	if memo != null:
		memo[ckey] = replaces
	return replaces


static func _zip_replaces_vanilla(ml, meta):
	return _zip_path_replaces_vanilla(ml, str(meta.get("zip_path", "")))


static func _mod_folders(ml, m):
	var folders = []
	for x in m:
		if typeof(x) == TYPE_OBJECT and x is Resource and x.resource_path.begins_with("res://") and x.resource_path.length() > 6:
			var f = "res://" + x.resource_path.substr(6).split("/")[0]
			if not (f in folders):
				folders.append(f)
	if not folders.empty():
		return folders
	var meta = m[m.size() - 1] if m.size() > 0 else null
	if typeof(meta) == TYPE_DICTIONARY and ml != null:
		var zp = str(meta.get("zip_path", ""))
		var rec = _zip_manifest_rec(ml, zp)
		var entries = rec["entries"] if rec != null else null
		if entries != null and ml.has_method("_readMetadata"):
			# Match name/author (never id: ModLoader._editMetaData rewrites in-memory id to "12345" in standalone builds).
			var want_name = str(meta.get("name", ""))
			var want_author = str(meta.get("author", ""))
			var fkey = zp + "|" + str(rec.get("hash", "")) + "|" + want_name + "|" + want_author
			var fmemo = _ml_cache(ml, "hustlebot_mod_folder_cache")
			if fmemo != null and fmemo.has(fkey):
				return fmemo[fkey]
			var seen = {}
			for raw in entries:
				var seg = str(raw).replace("\\", "/").split("/")[0]
				if seg == "" or seen.has(seg):
					continue
				seen[seg] = true
				var cand = "res://" + seg
				var md = ml._readMetadata(cand + "/_metadata")
				if typeof(md) == TYPE_DICTIONARY:
					if str(md.get("name", "")) == want_name and (want_author == "" or str(md.get("author", "")) == want_author):
						folders.append(cand)
			if not folders.empty():
				if fmemo != null:
					fmemo[fkey] = folders
				return folders
	var root = Engine.get_main_loop().root
	var net = root.get_node_or_null("Network")
	var h2f = net.get("hash_to_folder") if net != null else null
	for x in m:
		if typeof(x) == TYPE_STRING and typeof(h2f) == TYPE_DICTIONARY and h2f.has(x):
			var split = _split_folders(h2f[x])
			# Only fall back to hash_to_folder when the ZIP holds a single folder (avoids conflating multi-mod ZIP siblings).
			if split.size() == 1 and not (split[0] in folders):
				folders.append(split[0])
	return folders


# Character mods (registered in ModLoader.charFolders) may stay installed; modded fighters are still
# refused for the match itself (BASE_ONLY), and any non-client-side gameplay mod disables HustleBot.
static func is_character_mod(m):
	if typeof(m) != TYPE_ARRAY or m.empty():
		return false
	var root = Engine.get_main_loop().root
	var ml = root.get_node_or_null("ModLoader")
	if ml == null or typeof(ml.get("charFolders")) != TYPE_ARRAY or ml.charFolders.empty():
		return false
	for f in _mod_folders(ml, m):
		if f in ml.charFolders:
			return true
	return false


static func _mod_display_name(meta):
	return str(meta.get("friendly_name", meta.get("name", "?")))


# Every reason HustleBot is off, collected in full (no early return) so players fix them all in one restart:
#   version          non-empty when the game version is unsupported (nothing else is checked then)
#   gameplay         active gameplay mods to disable in the game's Mods menu
#   overwrite        mods (disabled or active) / mounted archives that overwrite game files; must be unsubscribed/removed
#   gameplay_unknown an active server-side mod folder reported by Network that could not be named
#   gameplay_ids     exact metadata names (ModLoaderMenu.mods keys) of the gameplay mods, for 1-click disable
static func env_unsupported_issues():
	var out = {"version": "", "gameplay": [], "overwrite": [], "gameplay_unknown": false, "gameplay_ids": []}
	if not version_supported(Global.VERSION):
		out.version = "made for game version %s (this is %s)" % [GAME_VERSION, str(Global.VERSION)]
		return out
	var root = Engine.get_main_loop().root
	var net = root.get_node_or_null("Network")
	var ml = root.get_node_or_null("ModLoader")
	# Every mounted ZIP (active, disabled, or duplicate-skipped) is loaded with replace_files=true in 1.11.
	# Deduplicate by archive/mod identity (not display name) so unrelated mods with the same friendly name stay distinct,
	# and active mods inside an already-flagged overwriting ZIP are classified once under unsubscribe/remove.
	var checked_zips = {}
	var overwrite_zips = {}
	var overwrite_keys = {}
	var gameplay_keys = {}
	var gameplay_id_seen = {}
	var classified_hashes = {}
	var inactive_folders = {}
	var gameplay_folders = {}
	var zip_names = {}  # active mods' zip_path -> display name, so an overwriting active mod is named, not its file
	var has_active = ml != null and typeof(ml.get("active_mods")) == TYPE_ARRAY
	if has_active:
		for m in ml.active_mods:
			var meta = m[m.size() - 1] if typeof(m) == TYPE_ARRAY and m.size() > 0 else null
			if typeof(meta) == TYPE_DICTIONARY and str(meta.get("zip_path", "")) != "":
				var azp = str(meta.zip_path)
				if not zip_names.has(azp):
					zip_names[azp] = _mod_display_name(meta)
	if ml != null and typeof(ml.get("inactive_mods")) == TYPE_ARRAY:
		for m in ml.inactive_mods:
			var meta = m[m.size() - 1] if typeof(m) == TYPE_ARRAY and m.size() > 0 else null
			if typeof(meta) == TYPE_DICTIONARY and str(meta.get("name", "")) != "HustleBot":
				var zp = str(meta.get("zip_path", ""))
				if zp != "":
					checked_zips[zp] = true
				if _zip_replaces_vanilla(ml, meta):
					if zp != "":
						overwrite_zips[zp] = true
					var okey = "zip:" + zp if zp != "" else "mod:" + str(meta.get("name", ""))
					if not overwrite_keys.has(okey):
						overwrite_keys[okey] = true
						out.overwrite.append(_mod_display_name(meta))
				for f in _mod_folders(ml, m):
					inactive_folders[f] = true
	if ml != null and typeof(ml.get("_modZipFiles")) == TYPE_ARRAY:
		for zp in ml._modZipFiles:
			var s = str(zp)
			if s == "" or checked_zips.has(s):
				continue
			checked_zips[s] = true
			if _zip_path_replaces_vanilla(ml, s):
				overwrite_zips[s] = true
				var okey = "zip:" + s
				if not overwrite_keys.has(okey):
					overwrite_keys[okey] = true
					out.overwrite.append(str(zip_names.get(s, s.get_file())))
	if has_active:
		for m in ml.active_mods:
			var meta = m[m.size() - 1] if typeof(m) == TYPE_ARRAY and m.size() > 0 else null
			if typeof(meta) == TYPE_DICTIONARY and str(meta.get("name", "")) != "HustleBot" and not bool(meta.get("client_side", false)) and not is_character_mod(m):
				if m.size() >= 2:
					classified_hashes[str(m[0])] = true
				for f in _mod_folders(ml, m):
					gameplay_folders[f] = true
				var zp = str(meta.get("zip_path", ""))
				# An active mod whose archive already overwrites vanilla files is listed once under unsubscribe/remove.
				if zp != "" and overwrite_zips.has(zp):
					continue
				var gkey = "active:" + zp + "|" + str(meta.get("name", ""))
				if not gameplay_keys.has(gkey):
					gameplay_keys[gkey] = true
					out.gameplay.append(_mod_display_name(meta))
				var gid = str(meta.get("name", ""))
				if gid != "" and not gameplay_id_seen.has(gid):
					gameplay_id_seen[gid] = true
					out.gameplay_ids.append(gid)
	# Per-folder server mods reported by CharacterSelect, ignoring non-overwriting disabled siblings in a shared ZIP
	# and folders already attributed above. Unreadable folders always set gameplay_unknown (order-independent).
	if net != null and typeof(net.get("normal_folders")) == TYPE_ARRAY:
		for nf in net.normal_folders:
			var f = str(nf)
			if inactive_folders.has(f) or gameplay_folders.has(f):
				continue
			var md = ml._readMetadata(f + "/_metadata") if ml != null and ml.has_method("_readMetadata") else null
			if typeof(md) == TYPE_DICTIONARY and str(md.get("name", "")) != "":
				var fzp = str(md.get("zip_path", ""))
				if fzp != "" and overwrite_zips.has(fzp):
					continue
				var gkey = "folder:" + f
				if not gameplay_keys.has(gkey):
					gameplay_keys[gkey] = true
					out.gameplay.append(_mod_display_name(md))
				var fid = str(md.name)
				if not gameplay_id_seen.has(fid):
					gameplay_id_seen[fid] = true
					out.gameplay_ids.append(fid)
			else:
				out.gameplay_unknown = true
	elif net != null and typeof(net.get("normal_mods")) == TYPE_ARRAY:
		for mh in net.normal_mods:
			if not classified_hashes.has(str(mh)):
				out.gameplay_unknown = true
				break
	return out


# Short one-line summary of env_unsupported_issues() for logs, notices and refusals ("" = HustleBot can play).
static func env_unsupported_reason():
	return env_issues_summary(env_unsupported_issues())


static func env_issues_summary(issues):
	if str(issues.version) != "":
		return str(issues.version)
	var gp = Array(issues.gameplay).duplicate()
	var ow = issues.overwrite
	if issues.gameplay_unknown:
		gp.append("another gameplay mod" if gp.empty() else "1 more gameplay mod")
	var total = gp.size() + ow.size()
	if total == 0:
		return ""
	if total == 1:
		if ow.size() == 1:
			return "a mod overwrites game files even when disabled (%s)" % ow[0]
		if issues.gameplay_unknown:
			return "another gameplay mod is on"
		return "another gameplay mod is on (%s)" % gp[0]
	var parts = []
	if not gp.empty():
		parts.append("disable " + PoolStringArray(gp).join(", "))
	if not ow.empty():
		parts.append("unsubscribe/remove " + PoolStringArray(ow).join(", "))
	return "%d incompatible mods: %s" % [total, PoolStringArray(parts).join("; ")]


static func unsupported_reason(md):
	var env_why = env_unsupported_reason()
	if env_why != "":
		return env_why
	var sc = md.get("selected_characters", {}) if typeof(md) == TYPE_DICTIONARY else {}
	for id in [1, 2]:
		var c = sc.get(id, sc.get(str(id), {}))
		var n = str(c.get("name", "")) if typeof(c) == TYPE_DICTIONARY else ""
		if not n in CHARACTERS:
			return BASE_ONLY
	return ""


# Returns the mod's friendly name if a CharacterState belongs to a non-vanilla mod script/scene,
# or "" if it is a vanilla base-character state under res://characters/.
static func state_mod_name(st):
	if st == null or not is_instance_valid(st):
		return ""
	var paths = []
	var sc = st.get_script()
	if sc != null and typeof(sc.get("resource_path")) == TYPE_STRING and sc.resource_path != "":
		paths.append(sc.resource_path)
	if typeof(st.get("filename")) == TYPE_STRING and st.filename != "":
		paths.append(st.filename)
	var mod_folder = ""
	for p in paths:
		if p.begins_with("res://") and not p.begins_with(VANILLA_SCRIPT_PREFIX):
			var seg = p.substr(6).split("/")[0]
			if seg != "":
				mod_folder = "res://" + seg
				break
	if mod_folder == "":
		return ""
	var root = Engine.get_main_loop().root
	var ml = root.get_node_or_null("ModLoader")
	if ml != null and ml.has_method("_readMetadata"):
		var direct = ml._readMetadata(mod_folder + "/_metadata")
		if typeof(direct) == TYPE_DICTIONARY:
			return str(direct.get("friendly_name", direct.get("name", mod_folder.substr(6))))
	if ml != null and typeof(ml.get("active_mods")) == TYPE_ARRAY:
		for m in ml.active_mods:
			if typeof(m) != TYPE_ARRAY or m.empty():
				continue
			var meta = m[m.size() - 1]
			if mod_folder in _mod_folders(ml, m) and typeof(meta) == TYPE_DICTIONARY:
				return str(meta.get("friendly_name", meta.get("name", mod_folder.substr(6))))
	return mod_folder.substr(6)


# True when any third-party mod besides HustleBot is active (including client-side mods).
static func has_other_active_mods():
	var root = Engine.get_main_loop().root
	var ml = root.get_node_or_null("ModLoader")
	if ml != null and typeof(ml.get("active_mods")) == TYPE_ARRAY:
		for m in ml.active_mods:
			var meta = m[m.size() - 1] if typeof(m) == TYPE_ARRAY and m.size() > 0 else null
			if typeof(meta) == TYPE_DICTIONARY and str(meta.get("name", "")) != "HustleBot":
				return true
	return false


func _scan_modded_states():
	if not is_instance_valid(game):
		return
	for s in range(2):
		var f = _fighter(s)
		if f == null or not is_instance_valid(f) or f.get("state_machine") == null:
			continue
		var smap = f.state_machine.get("states_map")
		if typeof(smap) != TYPE_DICTIONARY:
			continue
		for k in smap:
			var name = str(k)
			if name == "" or name in SENTINEL_ACTIONS:
				continue
			var mn = state_mod_name(smap[k])
			if mn != "":
				modded_states[s][name] = mn
			elif vanilla_states[s] != null and not vanilla_states[s].has(name):
				if not modded_states[s].has(name):
					modded_states[s][name] = "another mod"
	_maybe_emit_mod_notice()


func _maybe_emit_mod_notice():
	var total = 0
	var mods = []
	for s in range(2):
		if seats[s] or modded_states[s].empty():
			continue
		var p = panels[s]
		if p == null or not is_instance_valid(p):
			continue
		var btns = p.get("buttons")
		if typeof(btns) != TYPE_ARRAY:
			continue
		var cont = p.get("continue_button")
		for b in btns:
			if not is_instance_valid(b) or b == cont:
				continue
			var aname = str(b.get("action_name"))
			if aname != "" and modded_states[s].has(aname):
				total += 1
				var mn = str(modded_states[s][aname])
				if mn != "" and not (mn in mods):
					mods.append(mn)
	if total > mod_notice_count:
		mod_notice_count = total
		var src = PoolStringArray(mods).join(", ") if not mods.empty() else "another mod"
		var noun = "move" if total == 1 else "moves"
		var verb = "is" if total == 1 else "are"
		emit_signal("match_notice", "%d %s from %s %s hidden for this match." % [total, noun, src, verb])


# Hides modded ActionButton controls on human panels; ActionButtons._process reverts any hidden
# selection to Continue and update_buttons() restores visibility when panels are handed back.
func _hide_modded_buttons():
	for s in range(2):
		if seats[s] or modded_states[s].empty():
			continue
		var p = panels[s]
		if p == null or not is_instance_valid(p):
			continue
		var btns = p.get("buttons")
		if typeof(btns) != TYPE_ARRAY:
			continue
		var cont = p.get("continue_button")
		for b in btns:
			if not is_instance_valid(b) or b == cont:
				continue
			var aname = str(b.get("action_name"))
			if aname == "" or aname in SENTINEL_ACTIONS:
				continue
			if modded_states[s].has(aname) and b.visible:
				b.visible = false


# State snapshot sent on the wire in `decision` and `end` messages (sync check compares every key and type).
static func snapshot(g):
	var ps = []
	for p in [g.p1, g.p2]:
		var pos = p.get_pos()
		var vel = p.get_vel()
		var st = p.current_state()
		ps.append({
			"hp": p.hp, "x": pos.x, "y": pos.y, "vx": str(vel.x), "vy": str(vel.y),
			"facing": p.get_facing_int(), "state": st.state_name, "state_tick": st.current_tick,
			"hitlag": p.hitlag_ticks, "busy_interrupt": p.busy_interrupt, "grounded": p.is_grounded(),
			"meter": p.supers_available, "meter_partial": p.super_meter, "burst": p.bursts_available,
			"burst_partial": p.burst_meter, "combo": p.combo_count, "feints": p.feints, "air_options": p.air_option_bar,
		})
	var objs = []
	for o in g.objects:
		if is_instance_valid(o) and not o.disabled:
			var opos = o.get_pos()
			var ost = o.current_state()
			objs.append({
				"kind": o.filename.get_file().get_basename(), "owner": o.id, "x": opos.x, "y": opos.y,
				"state": ost.state_name if ost else "",
			})
	return {"tick": g.current_tick, "players": ps, "objects": objs}


# --- frame loop and watchdog --------------------------------------------------------------------------------------

func _process(_delta):
	_watchdog()
	match phase:
		PHASE_STARTING:
			_attach()
		PHASE_PLAYING:
			_play_frame()


func _watchdog():
	if phase != PHASE_PLAYING or not is_instance_valid(game) or decision_tick < 0 or game.current_tick != decision_tick:
		return
	if (OS.get_ticks_usec() - decision_usec) / 1e6 < WATCHDOG_S:
		return
	for s in range(2):
		if seats[s] and submitted_for[s] != decision_tick and picks[s] == null:
			picks[s] = {"action": "Continue", "data": null, "extra": null, "fallback": "watchdog"}
			fallbacks += 1
			watchdogs += 1
			_add_error("turn %d: watchdog, no pick after %d s" % [turn, int(WATCHDOG_S)])


func _may_submit():
	if phase != PHASE_PLAYING or not is_instance_valid(game) or not is_instance_valid(main) or main.game != game or game.game_finished:
		return false
	var why = refuse_reason(get_tree(), main)
	if why != "":
		refused = why
		_end("refused: " + why)
		return false
	return true


func _play_frame():
	if not is_instance_valid(game) or not is_instance_valid(main) or main.game != game:
		_end("the match was closed")
		return
	var why = refuse_reason(get_tree(), main)
	if why != "":
		refused = why
		_end("refused: " + why)
		return
	if game.forfeit and game.forfeit_player != null:
		_end("forfeit by P%d" % int(game.forfeit_player.id))
		return
	if game.game_finished:
		return
	for s in range(2):
		var u = panels[s].get_node_or_null("%UndoButton")
		if u != null and u.visible:
			u.hide()
	_hide_modded_buttons()
	if game.game_paused and game.is_waiting_on_player() and game.p1_turn and game.p2_turn and game.current_tick != decision_tick:
		_decision()
	_sync_human_lockin_shortcut()
	# Backfill any turn inputs missed by signals from ReplayManager once the turn starts executing.
	if decision_tick >= 0 and not game.game_paused and inputs_at.has(decision_tick):
		var ia = inputs_at[decision_tick]
		if ia[0] == null or ia[1] == null:
			for i in range(2):
				if ia[i] == null:
					var rec = ReplayManager.frames[i + 1].get(decision_tick + 1)
					if rec != null:
						ia[i] = {"action": rec.action, "data": _dup(rec.data), "extra": _dup(rec.extra)}
			_maybe_queue(decision_tick)
	var pp = main.ui_layer.get_node_or_null("%PausePanel") if main.ui_layer != null else null
	var menu_open = pp != null and pp.visible
	for s in range(2):
		if seats[s] and picks[s] != null and not menu_open and panels[s].active and _fighter(s).state_interruptable:
			if _holding(s):
				_hold_clock(s)
				continue
			_submit(s)
	for s in range(2):
		if seats[s] and decision_tick == game.current_tick and submitted_for[s] != decision_tick and picks[s] == null:
			var left = _clock_left(s + 1)
			if left >= 0 and left <= BACKSTOP_S and panels[s].active:
				picks[s] = {"action": "Continue", "data": null, "extra": null, "fallback": "clock while waiting"}
				fallbacks += 1
	_engine_frame()


# --- turn holding and status text ---------------------------------------------------------------------------------

func _holding(s):
	var p = _person_seat()
	if p < 0 or p == s or _person_locked():
		return false
	return is_instance_valid(panels[p]) and panels[p].active and _fighter(p).state_interruptable


func _hold_clock(s):
	if single_clock:
		var t = _turn_timer(s + 1)
		if t != null and not t.paused:
			t.paused = true
	if not cur.has("held_ms"):
		cur["held_ms"] = OS.get_ticks_msec() - decision_msec


func status_text():
	if phase != PHASE_PLAYING or not is_instance_valid(game) or game.game_finished or not game.game_paused or decision_tick != game.current_tick:
		return ""
	if engine != null and not engine.is_ready():
		return engine.status_text()
	var owe = false
	var held = false
	for s in range(2):
		if seats[s] and submitted_for[s] != decision_tick:
			owe = true
			if picks[s] != null:
				held = true
	if not owe:
		return "HustleBot: locked in" if _person_seat() >= 0 and not _person_locked() else ""
	if held:
		return "HustleBot: locked in"
	return "HustleBot: thinking..."


func _person_seat():
	if seats[0] == seats[1]:
		return -1
	return 1 if seats[0] else 0


func _person_locked():
	var p = _person_seat()
	return p >= 0 and lockin_tick[p] == decision_tick


func _fighter(s):
	return game.p1 if s == 0 else game.p2


func _add_error(msg):
	if errors.size() < MAX_ERRORS:
		errors.append(msg)


func _log_for(tick):
	for i in range(turn_log.size() - 1, -1, -1):
		if turn_log[i].tick == tick:
			return turn_log[i]
	return null


# Mirrors multiplayer's 0.25 s Spacebar lock-in delay on the human panel so rapid turns cannot be
# accidentally Space-locked before the player sees the new turn; clicking Lock In stays immediate.
# Depends on process_priority = 1 so _play_frame() clears SelectButton.shortcut after ActionButtons._process.
func _sync_human_lockin_shortcut():
	if phase != PHASE_PLAYING or not is_instance_valid(game) or game.game_finished:
		return
	var p = _person_seat()
	if p < 0:
		return
	var panel = panels[p]
	if panel == null or not is_instance_valid(panel):
		human_shortcut_saved[p] = null
		return
	if not game.game_paused or not game.is_waiting_on_player():
		human_shortcut_saved[p] = null
		return
	var sel = panel.get_node_or_null("%SelectButton")
	if sel == null or not panel.active or sel.disabled or lockin_tick[p] == game.current_tick:
		human_shortcut_saved[p] = null
		return
	var in_window = (game.current_tick != decision_tick) or ((OS.get_ticks_usec() - decision_usec) / 1e6 < LOCKIN_DEBOUNCE_S)
	if in_window:
		if sel.shortcut != null:
			human_shortcut_saved[p] = sel.shortcut
			sel.shortcut = null
		if sel.has_focus():
			sel.release_focus()
	elif human_shortcut_saved[p] != null:
		if sel.shortcut == null:
			sel.shortcut = human_shortcut_saved[p]
		human_shortcut_saved[p] = null


# --- turn handling and action submission --------------------------------------------------------------------------

# Show only the last executed turn. Moving the marker directly leaves the editable
# input (including the human's manual previews) and the pending bot pick untouched.
func _show_last_di(panel, fighter):
	var wheel = panel.get_node_or_null("%DI")
	if wheel == null or not wheel.has_method("set_last_di"):
		return
	var nub = wheel.get_node_or_null("PlotPanelNub")
	if nub == null or not nub.has_method("update_pos") or not wheel.has_method("midpoint"):
		return
	var di = fighter.current_di if game.show_last_di_state and fighter.di_enabled else null
	wheel.set_last_di(di)
	nub.update_pos(wheel.last_di_pos if wheel.last_di_pos != null else wheel.midpoint())
	if wheel.x_label != null and wheel.y_label != null:
		var scale = 100.0 if wheel.normalize_display else 1.0
		wheel.x_label.text = str(float(di.x) / scale) if di != null else "0"
		wheel.y_label.text = str(float(di.y) / scale) if di != null else "0"


func _decision():
	decision_tick = game.current_tick
	decision_msec = OS.get_ticks_msec()
	decision_usec = OS.get_ticks_usec()
	shown_win_est = pending_win_est
	pending_win_est = null
	if single_clock:
		_clock_turn_start()
	picks = [null, null]
	for s in range(2):
		if seats[s]:
			_show_last_di(panels[s], _fighter(s))
		pick_extra[s] = panels[s].get_extra() if seats[s] else null
	cur = {"turn": turn, "tick": decision_tick, "hp": [game.p1.hp, game.p2.hp]}
	for s in range(2):
		if seats[s]:
			cur["clock_open_s_%d" % (s + 1)] = _clock_left(s + 1)
		elif lockin_tick[s] == decision_tick:
			cur["lockin_ms_%d" % (s + 1)] = 0
			var ia = inputs_at.get(decision_tick)
			if ia != null and ia[s] != null:
				cur["played_%d" % (s + 1)] = ia[s].action
	turn_log.append(cur)
	turn += 1


func _submit(s):
	var pk = picks[s]
	picks[s] = null
	if not _may_submit():
		return
	var f = _fighter(s)
	var a = str(pk.get("action", "Continue"))
	var d = pk.get("data")
	var e = pk.get("extra")
	if a != "Continue":
		var st = f.state_machine.get_state(a)
		if st == null or not st.is_usable():
			illegal_prevented += 1
			cur["illegal_prevented"] = a
			a = "Continue"
			d = null
			e = null
	if e == null:
		e = pick_extra[s]
	var left = _clock_left(s + 1)
	submitted_for[s] = decision_tick
	var e_log = _log_for(decision_tick)
	if e_log != null:
		e_log["submit_ms_%d" % (s + 1)] = OS.get_ticks_msec() - decision_msec
		e_log["clock_at_submit_s_%d" % (s + 1)] = left
		e_log["submitted_%d" % (s + 1)] = a
		if pk.has("fallback"):
			e_log["fallback_%d" % (s + 1)] = pk.fallback
	panels[s].on_action_submitted(a, d, e)


func _on_input(_action, _data, _extra, id):
	if not is_instance_valid(game):
		return
	var t = game.current_tick
	lockin_tick[id - 1] = t
	if engine_mode and engine_wait and not seats[id - 1] and engine_sent_tick == t and engine != null:
		engine.notify({"type": "locked_in", "turn": engine_turn - 1})
	var f = _fighter(id - 1)
	var qa = str(f.queued_action)
	if phase == PHASE_PLAYING and qa != "" and not (qa in SENTINEL_ACTIONS):
		var s_idx = id - 1
		var is_modded = modded_states[s_idx].has(qa) or (vanilla_states[s_idx] != null and not vanilla_states[s_idx].has(qa))
		if not is_modded and f.get("state_machine") != null:
			var qst = f.state_machine.get_state(qa)
			var qmn = state_mod_name(qst)
			if qmn != "":
				modded_states[s_idx][qa] = qmn
				is_modded = true
		if is_modded:
			var mod_label = str(modded_states[s_idx].get(qa, "another mod"))
			_engine_lost("modded move: %s (%s)" % [qa, mod_label])
			return
	if not inputs_at.has(t):
		inputs_at[t] = [null, null]
	inputs_at[t][id - 1] = {"action": f.queued_action, "data": _dup(f.queued_data), "extra": _dup(f.queued_extra)}
	var el = _log_for(t)
	if el != null:
		if not seats[id - 1]:
			el["lockin_ms_%d" % id] = OS.get_ticks_msec() - decision_msec
		el["played_%d" % id] = f.queued_action
	_maybe_queue(t)


func _maybe_queue(t):
	var ia = inputs_at.get(t)
	if ia == null or ia[0] == null or ia[1] == null:
		return
	inputs_at.erase(t)
	engine_last_tick = t
	engine_last_inputs = ia


func _on_game_ended(_winner = null):
	_end("finished")


func _end(why):
	_restore_panels()
	if phase != PHASE_PLAYING:
		return
	phase = PHASE_ENDED
	var w = null
	var forfeit_seat = null
	if is_instance_valid(game):
		if game.p1.hp > game.p2.hp:
			w = 0
		elif game.p2.hp > game.p1.hp:
			w = 1
		if game.forfeit and game.forfeit_player != null:
			forfeit_seat = int(game.forfeit_player.id) - 1
			w = 2 - int(game.forfeit_player.id)
	if engine_mode and engine != null and engine.is_ready() and engine_match != EMATCH_NONE:
		if (why == "finished" or why.begins_with("forfeit")) and engine_match == EMATCH_OK and not engine_wait and is_instance_valid(game):
			var emsg = {"type": "end", "turn": engine_turn, "winner": w, "snapshot": snapshot(game)}
			if forfeit_seat != null:
				emsg["forfeit"] = forfeit_seat
			elif engine_last_inputs != null and engine_last_tick == engine_sent_tick:
				emsg["inputs"] = engine_last_inputs
			engine.request(emsg, self, "_on_engine_ignored")
		else:
			engine.request({"type": "abort", "reason": str(why)}, self, "_on_engine_ignored")
	engine_wait = false
	var hand_back = why.begins_with("engine stopped") or why.begins_with("refused:")
	_release_clock(hand_back)
	result = {
		"why": why,
		"winner": w,
		"turns": turn,
		"hp": [game.p1.hp, game.p2.hp] if is_instance_valid(game) else null,
		"tick": game.current_tick if is_instance_valid(game) else null,
		"wall_s": (OS.get_ticks_msec() - match_t0) / 1000.0,
	}
	emit_signal("match_done", match_summary())


func match_summary():
	return {
		"result": result,
		"turns": turn,
		"illegal_prevented": illegal_prevented,
		"fallbacks": fallbacks,
		"timeouts": timeouts,
		"errors": errors,
		"watchdogs": watchdogs,
		"panels_restored": panels_restored,
		"engine": {
			"mode_at_end": engine_mode,
			"stats": engine_stats,
			"host": engine.stats if engine != null else null,
		},
	}


func _restore_panels():
	for s in range(2):
		var p = panels[s]
		if human_shortcut_saved[s] != null:
			if p != null and is_instance_valid(p) and p.get("active"):
				var hsel = p.get_node_or_null("%SelectButton")
				if hsel != null and not hsel.disabled and hsel.shortcut == null:
					hsel.shortcut = human_shortcut_saved[s]
			human_shortcut_saved[s] = null
		if not seats[s] and not modded_states[s].empty() and p != null and is_instance_valid(p) and is_instance_valid(p.get("fighter")) and p.get("active") and p.has_method("update_buttons"):
			p.update_buttons(false)
		if panel_saved[s] == null or p == null or not is_instance_valid(p):
			continue
		p.set_process_input(true)
		var sel = p.get_node_or_null("%SelectButton")
		if sel != null and not sel.is_connected("pressed", p, "_on_submit_pressed"):
			sel.connect("pressed", p, "_on_submit_pressed")
		p.modulate = Color(1, 1, 1, 1)
		var auto = p.get_node_or_null("%AutoButton")
		if auto != null:
			auto.disabled = panel_saved[s].auto_disabled
			auto.set_pressed_no_signal(panel_saved[s].auto_pressed)
		panel_saved[s] = null
	panels_restored = true


func finish_match():
	_restore_panels()
	modded_states = [{}, {}]
	vanilla_states = [null, null]
	mod_notice_count = 0
	phase = PHASE_IDLE


func _dup(v):
	if typeof(v) == TYPE_DICTIONARY or typeof(v) == TYPE_ARRAY:
		return v.duplicate(true)
	return v


# --- compiled engine wire protocol --------------------------------------------------------------------------------

func _engine_frame():
	if not engine_mode:
		return
	if engine == null or engine.state == "failed":
		if engine != null and engine.can_start() and engine_match == EMATCH_NONE:
			engine.ensure_started()
			var open_wait_s = (OS.get_ticks_usec() - decision_usec) / 1e6
			if decision_tick == game.current_tick and open_wait_s > ENGINE_START_WAIT_S:
				_engine_lost("it took too long to restart")
			return
		_engine_lost(engine.reason if engine != null and engine.reason != "" else "the engine stopped")
		return
	if engine.state == "off":
		if engine_match == EMATCH_NONE:
			engine.ensure_started()
			return
		_engine_lost("the engine stopped")
		return
	var owe = false
	for s in range(2):
		if seats[s] and submitted_for[s] != decision_tick and picks[s] == null:
			owe = true
	var open_s = (OS.get_ticks_usec() - decision_usec) / 1e6
	if not engine.is_ready():
		if owe and decision_tick == game.current_tick and open_s > ENGINE_START_WAIT_S:
			_engine_lost("it took too long to start", true)
		return
	if engine_match == EMATCH_NONE:
		var md = game.match_data
		var settings = {}
		for k in md:
			if typeof(md[k]) in [TYPE_INT, TYPE_REAL, TYPE_STRING, TYPE_BOOL]:
				settings[k] = md[k]
		engine_match = EMATCH_SENT
		engine_match_usec = OS.get_ticks_usec()
		engine.request({
			"type": "match_start",
			"p1": str(md.selected_characters[1].name),
			"p2": str(md.selected_characters[2].name),
			"seed": int(md.seed),
			"settings": settings,
			"seats": seats.duplicate(),
			"think": ENGINE_THINK,
			"difficulty": engine_difficulty,
			"style": "unpredictable",  # older engines read this; HustleBot always mixes its moves
			"use_think_time": engine_use_think_time,
			"cpu_mode": engine_cpu_mode,
			"show_estimate": engine_show_estimate,
		}, self, "_on_engine_match")
		return
	if engine_match != EMATCH_OK:
		if (OS.get_ticks_usec() - engine_match_usec) / 1e6 > ENGINE_MATCH_S:
			_engine_lost("no answer to the match start", true)
		return
	if engine_wait:
		if (OS.get_ticks_usec() - engine_sent_usec) / 1e6 > engine_cap_s + ENGINE_GRACE_S:
			_engine_lost("it didn't answer in time", true)
		return
	if not owe or decision_tick != game.current_tick or engine_sent_tick == decision_tick:
		return
	var msg = {"type": "decision", "turn": engine_turn, "snapshot": snapshot(game)}
	if engine_turn > 0:
		if engine_last_tick != engine_sent_tick or engine_last_inputs == null:
			if open_s > 2.0:
				_engine_lost("last turn's inputs were missing")
			return
		msg["inputs"] = engine_last_inputs
	var clock = -1.0
	for s in range(2):
		if seats[s]:
			var left = _clock_left(s + 1)
			if left >= 0:
				clock = left if clock < 0 else min(clock, left)
	if clock >= 0:
		msg["bot_clock_s"] = clock
	if not engine.request(msg, self, "_on_engine_pick"):
		_engine_lost(engine.reason if engine.reason != "" else "it stopped")
		return
	engine_wait = true
	engine_sent_tick = decision_tick
	engine_sent_usec = OS.get_ticks_usec()
	engine_turn += 1
	engine_stats.decisions += 1
	cur["engine"] = {"sent_ms": open_s * 1000.0}
	var p = _person_seat()
	if p >= 0 and lockin_tick[p] == decision_tick:
		engine.notify({"type": "locked_in", "turn": engine_turn - 1})


func _on_engine_match(r):
	if not engine_mode or phase != PHASE_PLAYING or engine_match != EMATCH_SENT:
		return
	if r.get("type") == "error":
		_engine_lost("error: %s" % str(r.get("message", "")))
		return
	if r.get("type") == "match_started" and typeof(r.get("ok")) == TYPE_BOOL and not r.ok:
		_engine_lost("it refused the match: %s" % str(r.get("message", r.get("refused", ""))))
		return
	if r.get("type") != "match_started" or typeof(r.get("ok")) != TYPE_BOOL:
		_engine_lost("a malformed reply to the match start")
		return
	engine_match = EMATCH_OK
	var st_lists = r.get("states")
	if typeof(st_lists) == TYPE_ARRAY and st_lists.size() == 2:
		for s in range(2):
			if typeof(st_lists[s]) == TYPE_ARRAY:
				var allow = {}
				for nm in st_lists[s]:
					allow[str(nm)] = true
				vanilla_states[s] = allow
		_scan_modded_states()
		_hide_modded_buttons()


func _parse_pick_reply(r):
	if r.get("type") == "error":
		return {"error": "error: %s" % str(r.get("message", ""))}
	var turn_r = _integral(r.get("turn"))
	if typeof(turn_r) != TYPE_INT or turn_r < 0 or turn_r >= engine_turn:
		return {"error": "a malformed reply (turn)"}
	for k in ["desynced", "fallback"]:
		if r.has(k) and typeof(r[k]) != TYPE_BOOL:
			return {"error": "a malformed reply (%s)" % k}
	var got = [null, null]
	var asked = []
	for s in range(2):
		if seats[s]:
			asked.append(s)
	if r.get("type") == "picks" and typeof(r.get("picks")) == TYPE_ARRAY and r.picks.size() == 2 and asked.size() == 2:
		got = [r.picks[0], r.picks[1]]
	elif r.get("type") == "pick" and asked.size() == 1 and _integral(r.get("seat")) == asked[0]:
		got[asked[0]] = r
	else:
		return {"error": "unexpected reply %s" % str(r.get("type"))}
	for s in asked:
		if got[s] == null:
			return {"error": "a reply without a pick for seat %d" % (s + 1)}
	if turn_r != engine_turn - 1 or engine_sent_tick != decision_tick:
		return {"stale": true}
	var json_types = [TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_REAL, TYPE_STRING, TYPE_DICTIONARY, TYPE_ARRAY]
	for g in got:
		if g != null and (typeof(g) != TYPE_DICTIONARY or typeof(g.get("action")) != TYPE_STRING or str(g.get("action")) == ""
				or not (typeof(g.get("data")) in json_types) or not (typeof(g.get("extra")) in json_types)
				or (g.has("fallback") and not (typeof(g.fallback) in [TYPE_BOOL, TYPE_NIL]))):
			return {"error": "a malformed pick"}
	return {"picks": got}


func _on_engine_pick(r):
	engine_wait = false
	if not engine_mode or phase != PHASE_PLAYING or not is_instance_valid(game):
		return
	var think_ms = (OS.get_ticks_usec() - engine_sent_usec) / 1000.0
	var parsed = _parse_pick_reply(r)
	if parsed.has("error"):
		_engine_lost(parsed.error)
		return
	if parsed.get("stale", false):
		return
	var got = parsed.picks
	engine_stats.think_ms.append(think_ms)
	if r.has("win_est") and typeof(r.win_est) in [TYPE_INT, TYPE_REAL]:
		pending_win_est = clamp(float(r.win_est), 0.0, 1.0)
	elif r.has("estimate") and typeof(r.estimate) in [TYPE_INT, TYPE_REAL]:
		pending_win_est = clamp(float(r.estimate) / 100.0, 0.0, 1.0)
	var e = _log_for(engine_sent_tick)
	if e != null:
		e["engine"] = {"think_ms": think_ms, "desynced": r.get("desynced", false), "fallback": r.get("fallback", false)}
		e["think_wall_ms"] = think_ms
	for s in range(2):
		if seats[s] and got[s] != null and submitted_for[s] != decision_tick and picks[s] == null:
			picks[s] = {
				"action": str(got[s].get("action", "Continue")),
				"data": _from_json(got[s].get("data")),
				"extra": _from_json(got[s].get("extra")),
			}
			if got[s].get("fallback", false):
				picks[s]["fallback"] = "engine"
				fallbacks += 1
	if r.get("desynced", false):
		engine_stats.desynced += 1
		var st = r.get("stop")
		if typeof(st) == TYPE_DICTIONARY and str(st.get("code", "")) == "unknown_action":
			var act = str(st.get("action", "?"))
			var s_idx = int(st.get("seat", 0))
			var mod_label = str(modded_states[s_idx].get(act, "another mod")) if s_idx in [0, 1] else "another mod"
			_engine_lost("modded move: %s (%s)" % [act, mod_label])
		elif typeof(st) == TYPE_DICTIONARY and str(st.get("code", "")) == "desync" and st.has("turn"):
			_engine_lost("it lost sync at turn %d" % int(st.turn))
		else:
			_engine_lost("it lost sync with the game")


func _on_engine_ignored(_r):
	pass


# On any engine error, timeout, or desync: restore panels, stop the bot's clock, and hand the seat back.
func _engine_lost(why, retire_engine = false):
	if not engine_mode or not is_inside_tree() or get_tree() == null:
		return
	engine_stats.fallback_turn = turn
	engine_stats.fallback_why = why
	_add_error("turn %d: engine stopped: %s" % [turn, why])
	# Keep engine_mode true until _end() runs so _end() sends an abort if the engine is still connected.
	_end("engine stopped: " + why)
	engine_mode = false
	if retire_engine and engine != null and engine.state != "failed":
		engine.reset_after_timeout(why)


func _integral(v):
	if typeof(v) == TYPE_INT:
		return v
	if typeof(v) == TYPE_REAL and v == floor(v) and abs(v) < 1e15:
		return int(v)
	return null


func _from_json(v):
	match typeof(v):
		TYPE_REAL:
			return int(v) if v == floor(v) else v
		TYPE_STRING:
			return null if v == "[Object:null]" else v
		TYPE_DICTIONARY:
			var d = {}
			for k in v:
				d[k] = _from_json(v[k])
			return d
		TYPE_ARRAY:
			var a = []
			for x in v:
				a.append(_from_json(x))
			return a
	return v


# --- singleplayer ranked turn timer -------------------------------------------------------------------------------

func _turn_timer(id):
	return main.ui_layer.p1_turn_timer if id == 1 else main.ui_layer.p2_turn_timer


func _clock_left(id):
	if not is_instance_valid(main) or main.ui_layer == null or str(main.ui_layer.timer_mode) == "none":
		return -1.0
	var t = _turn_timer(id)
	if t.is_stopped() or t.paused:
		return -1.0
	return t.time_left


# Practice keeps the ranked settings and bot budget. Only the local player's timer stays paused.
func _untimed(id):
	return human_untimed and not seats[id - 1]


func _take_clock():
	var ui = main.ui_layer
	single_clock = str(ui.timer_mode) != "none"
	if not single_clock:
		return
	for id in [1, 2]:
		var t = _turn_timer(id)
		if t.is_connected("timeout", ui, "_on_turn_timer_timeout"):
			t.disconnect("timeout", ui, "_on_turn_timer_timeout")
		if not t.is_connected("timeout", self, "_on_clock_timeout"):
			t.connect("timeout", self, "_on_clock_timeout", [id])
		if _untimed(id):
			t.paused = true
		var label = ui.get_node_or_null(["%P1TurnTimerLabel", "%P2TurnTimerLabel"][id - 1])
		if label != null:
			label.visible = not _untimed(id)


func _release_clock(stop_timers = false):
	single_clock = false
	if not is_instance_valid(main) or main.ui_layer == null:
		return
	var ui = main.ui_layer
	for id in [1, 2]:
		var t = _turn_timer(id)
		if t.is_connected("timeout", self, "_on_clock_timeout"):
			t.disconnect("timeout", self, "_on_clock_timeout")
		if not t.is_connected("timeout", ui, "_on_turn_timer_timeout"):
			t.connect("timeout", ui, "_on_turn_timer_timeout", [id])
		if stop_timers:
			t.stop()
			t.paused = false
	if stop_timers:
		for node_path in ["%P1TurnTimerLabel", "%P2TurnTimerLabel", "%P1TurnTimerBar", "%P2TurnTimerBar"]:
			var n = ui.get_node_or_null(node_path)
			if n != null:
				n.hide()


func _clock_turn_start():
	var ui = main.ui_layer
	var mode = str(ui.timer_mode)
	if not ui.game_started:
		if mode == "chess":
			ui.MIN_TURN_TIME = game.match_data.get("turn_min_length", ui.MIN_TURN_TIME)
		elif mode == "increment":
			ui.MIN_TURN_TIME = game.match_data.get("increment_per_turn", 0)
		ui.p1_turn_timer.start()
		ui.p2_turn_timer.start()
		ui.game_started = true
	elif mode == "default":
		ui.p1_turn_timer.start(ui.turn_time)
		ui.p2_turn_timer.start(ui.turn_time)
	elif mode == "increment":
		ui._apply_increment(1)
		ui._apply_increment(2)
		ui.p1_time_run_out = false
		ui.p2_time_run_out = false
	else:
		for t in [ui.p1_turn_timer, ui.p2_turn_timer]:
			if t.time_left < ui.MIN_TURN_TIME:
				t.start(ui.MIN_TURN_TIME)
	var bars = ["%P1TurnTimerBar", "%P2TurnTimerBar"]
	for id in [1, 2]:
		var locked = _untimed(id) or lockin_tick[id - 1] == decision_tick
		_turn_timer(id).paused = locked
		var bar = ui.get_node_or_null(bars[id - 1])
		if bar != null:
			if locked:
				bar.hide()
			else:
				bar.show()


func _on_clock_timeout(id):
	if not single_clock or not is_instance_valid(game) or not is_instance_valid(main) or _untimed(id):
		return
	var ui = main.ui_layer
	var t = _turn_timer(id)
	if str(ui.timer_mode) == "increment":
		var inc = float(game.match_data.get("increment_per_turn", 0))
		if id == 1:
			ui.p1_debt += inc
			ui.p1_just_ran_out = true
		else:
			ui.p2_debt += inc
			ui.p2_just_ran_out = true
		t.start(inc)
		_timed_out(id)
		return
	_timed_out(id)
	if not single_clock:
		return
	t.wait_time = ui.MIN_TURN_TIME
	t.start()
	t.paused = true


func _timed_out(id):
	var s = id - 1
	if not _may_submit():
		return
	if not seats[s]:
		panels[s].timeout()
	elif panels[s].active and not game.game_finished:
		timeouts[s] += 1
		_add_error("turn %d: P%d's clock ran out before the bot answered" % [turn, id])
		picks[s] = null
		submitted_for[s] = decision_tick
		panels[s].on_action_submitted("Continue", null, pick_extra[s])
