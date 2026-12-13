extends Node
# Godot 3.5 — HustleBot player controller (/root/HustleBot, attached by ModMain.gd).
# Adds "Singleplayer (HustleBot)" to the main menu right under Singleplayer, with a settings panel
# (clock, fighters, difficulty, bot mode, win estimate) and Start. Every match uses
# ranked rules. Practice pauses your clock. Launches via the game's singleplayer setup flow, and
# WsBot.gd drives HustleBot's seat through the local compiled engine (EngineHost.gd, 127.0.0.1 only).
#
# No script of the game is extended: the menu entry and UI layer are added at runtime.
# Strictly offline singleplayer only: refuses any online/networked session, Steam lobby, spectating,
# non-singleplayer match, or replay (checked every frame and again before every pick).
#
# Files: user://hustlebot.cfg (panel choices) and user://hustlebot/ (engine copy, status, logs).

const DIR = "res://HustleBot"
const CFG = "user://hustlebot.cfg"
const CHARS = ["Ninja", "Cowboy", "Wizard", "Robot", "Mutant"]
const RANDOM = "Random"
const MODE_KEYS = ["full", "light"]
const MODE_NAMES = ["Full", "Light"]
# Strongest first; "hustlebot" is full strength. Bot mode (Full/Light) only applies to that tier.
const DIFFICULTY_KEYS = ["hustlebot", "hard", "intermediate", "casual", "beginner"]
const DIFFICULTY_NAMES = ["HustleBot", "Hard", "Intermediate", "Casual", "Beginner"]
const RANKED = {
	"always_perfect_parry": false,
	"asymmetrical_clashing": false,
	"asymmetrical_health_meter": false,
	"brace_enabled": false,
	"burst_enabled": true,
	"burst_parry_combo_scaling": "0.85",
	"ceiling_height": 500,
	"char_distance": 125,
	"char_height": 0,
	"clashing_enabled": true,
	"di_combo_limit": 15,
	"di_enabled": true,
	"extremely_turbo_mode": false,
	"frame_by_frame": false,
	"game_length": 3000,
	"global_damage_modifier": "1",
	"global_gravity_modifier": "1",
	"global_hitstop_modifier": "1",
	"global_hitstun_modifier": "1",
	"gravity_enabled": true,
	"has_ceiling": true,
	"increment_max_time": 0,
	"increment_per_turn": 7,
	"increment_starting_time": 0,
	"infinite_resources": false,
	"max_di_scaling": "6",
	"min_di_scaling": "1",
	"one_hit_ko": false,
	"p1_starting_health": 100,
	"p1_starting_meter": "0",
	"p2_dummy": false,
	"p2_starting_health": 100,
	"p2_starting_meter": "0",
	"parry_combo_scaling": "0.85",
	"prediction_enabled": true,
	"prorated_di": true,
	"sadness_enabled": true,
	"stage_width": 600,
	"starting_meter": "1.5",
	"timer_mode": "chess",
	"turbo_mode": false,
	"turn_min_length": 15,
	"turn_time": 15,
}
const MENU_BUTTON = "HustleBotVersusButton"
const ENGINE_CAP_S = 18.0
const FALLBACK_CAP_S = 18.0  # matches native cap; 10.5 s cushion beyond FallbackHost's 13.5 s cap before 24 s WsBot timeout
const ENGINE_DEV = false  # dev test builds only; never true in releases
# Matchup screen (640x360): the game's own Character Select splash art behind a compact centred console.
const SELECTION_ART = "res://ui/CSS/SelectionArt.tscn"
const P2_LOAD_DONE = "hustlebot_load_done"
const BACKDROP_COLOR = Color(0.035, 0.04, 0.055, 1.0)
const P1_ACCENT = Color("aca2ff")      # the game's P1 colour
const P2_ACCENT = Color("3a9ae8")      # HustleBot's electric blue (BotStyle extra_color_1)
const P2_BG_TINT = Color("16305c")     # HustleBot's navy (BotStyle outline_color)
const ART_CENTER_X = [70, 570]         # SelectionArt's revealed LeftOffset / RightOffset x
const RANDOM_BOX_W = 120
const CONSOLE_W = 240
const ROW_LABEL_W = 62
const FIGHTER_BTN_W = 24
const PILL_MARGIN = 6
# Player 1's style picker, same sources as Character Select's P1 display ("styles" and the "?" random style list).
const STYLE_LIST_DIR = "user://lists/custom"
const STYLE_LIST_SCRIPT = "res://ui/CustomizationScreen/StyleListButton.gd"
const HELP_ICON = "res://ui/help_button.png"
const MENU_ITEM_H = 14
const INLINE_MODS_MAX = 3             # up to this many incompatible mods are named in the console; more open a list
const MODS_MODAL_SIZE = Vector2(460, 260)
const GAMEPLAY_HEADER = "Disable in Mods (gameplay mods):"
const OVERWRITE_HEADER = "Unsubscribe / remove (overwrite game files even when disabled):"
const MODS_MODAL_HINT = "Fix these, then restart the game."
# Mods switched off by HustleBot's 1-click "Disable N mods" (their ModLoaderMenu.mods keys), so "Restore N mods" can undo it.
const DISABLED_MODS_PATH = "user://hustlebot/disabled_mods.json"

const WSBOT_SCRIPT = preload("res://HustleBot/WsBot.gd")
const BOT_STYLE = preload("res://HustleBot/BotStyle.gd")
const ENGINE_HOST_SCRIPT = preload("res://HustleBot/EngineHost.gd")
const FALLBACK_HOST_SCRIPT = preload("res://HustleBot/fallback/FallbackHost.gd")

var bot = null               # WsBot instance created on first match
var engine_host = null       # EngineHost managing the local compiled engine process
var fallback_host = null     # Pure-GDScript fallback host (up to Intermediate) when native engine is unavailable
var engine_wire_log = false  # dev builds only: [bot] debug_wire_log=true
var failed = ""
var seen_game_id = 0
var last_refusal = ""
var refusals = 0
var scene_id = 0
var notice = null
var notice_until = 0

# Menu session state
var prefs = {
	"p1": "Ninja",
	"p2": "Ninja",
	"difficulty": "hustlebot",
	"mode": "full",
	"practice": false,
	"show_estimate": false,
	"p1_style_list": "",   # random style list picked with "?" ("" = none); the equipped style lives in playerdata
}
var session = {}
var armed = false            # true while waiting for our panel-launched singleplayer match
var starting = false         # true while stepping through Character Select
var rematch = false
var menu_hidden_by_panel = false
var ui = null
var panel = null
var start_cover = null
var opts = {}
var status_l = null
var status_r = null
var result_menu = null
var plot = null
var graph_open = false
var match_over_seen = false
var session_game = 0
var _fb_ui_active = false
var _forced_fb_diff = false
var panel_pick = {1: "Ninja", 2: "Ninja"}   # fighters shown on the matchup screen (saved to prefs on Start)
var art_layer = null
var art = null                        # SelectionArt instance, made on first open
var art_failed = false
var art_on = false
var art_cache = {}                    # fighter name -> portrait data (scene instanced once, then freed)
var p1_style = null                   # P1's style for the splash art (unset colours dropped)
var p1_style_raw = null               # the same style as saved, used for the match
var p1_style_path = ""
var p1_list = {}                      # random style list picked with "?" (empty = none)
var style_menu = null                 # styles / random-list popup and its click-outside catcher
var menu_catcher = null
var menu_box = null
var menu_scroll = null
var menu_kind = ""
var menu_entries = []
var mods_modal = null                 # "View all N mods..." list: dimmer + centred scrollable panel
var mods_list_box = null
var mods_copy_timer = null            # single restartable timer for "Copied!" feedback
var mods_issues = {}                  # cached env_unsupported_issues() for the open panel
var mods_why = ""                     # cached env_issues_summary(mods_issues)
var mods_n = 0                        # cached count of incompatible mods shown in panel / button / modal
var mods_status_str = ""              # cached panel status text when mods_why != ""
var modal_issues = {}                 # snapshot displayed in the open modal (copied verbatim by "Copy list")
var mods_disableable = []             # gameplay_ids still switched on in the game's Mods menu (1-click Disable)
var mods_pending = []                 # gameplay_ids already switched off in the Mods menu (applies after a restart)
var mods_restorable = []              # DISABLED_MODS_PATH names still switched off in the Mods menu (1-click Restore)
var mods_note = ""                    # extra line under the panel status after Disable / Restore (reset on open)
var mods_menu_waiting = false         # true while waiting for ModLoaderMenu._prebuild_list() to finish


func _ready():
	pause_mode = PAUSE_MODE_PROCESS
	_load_cfg()
	_make_ui()
	engine_host = ENGINE_HOST_SCRIPT.new()
	engine_host.name = "EngineHost"
	engine_host.wire_log = engine_wire_log
	engine_host.cpu_mode = "light"
	add_child(engine_host)
	fallback_host = FALLBACK_HOST_SCRIPT.new()
	fallback_host.name = "FallbackHost"
	add_child(fallback_host)
	set_process(true)
	set_process_input(true)


func _using_fallback():
	return not engine_host.can_start() and fallback_host != null and fallback_host.can_start()


func _active_host():
	return fallback_host if _using_fallback() else engine_host


# --- settings -----------------------------------------------------------------------------------------------------

func _load_cfg():
	var c = ConfigFile.new()
	if c.load(CFG) == OK:
		engine_wire_log = ENGINE_DEV and bool(c.get_value("bot", "debug_wire_log", false))
		for k in prefs:
			prefs[k] = c.get_value("menu", k, prefs[k])
		if not (str(prefs.mode) in MODE_KEYS):
			prefs.mode = "full"
		if not (str(prefs.difficulty) in DIFFICULTY_KEYS):
			prefs.difficulty = "hustlebot"
		prefs.practice = typeof(prefs.practice) == TYPE_BOOL and prefs.practice
		prefs.show_estimate = bool(prefs.show_estimate)
		prefs.p1_style_list = str(prefs.p1_style_list)


func _save_cfg():
	var c = ConfigFile.new()
	c.load(CFG)
	# The old move-style choice is gone (HustleBot always mixes its moves); drop it from older cfg files.
	if c.has_section_key("menu", "style"):
		c.erase_section_key("menu", "style")
	for k in prefs:
		c.set_value("menu", k, prefs[k])
	c.save(CFG)


# --- offline guard ------------------------------------------------------------------------------------------------

func online_reason(main_ = null, with_replay = true):
	return WSBOT_SCRIPT.refuse_reason(get_tree(), main_, with_replay)


# --- input (Escape closes our panel cleanly, like native sub-menus) -----------------------------------------------

func _input(event):
	if panel != null and panel.visible and not starting and event.is_action_pressed("ui_cancel"):
		if mods_modal != null and mods_modal.visible:
			_close_mods_modal()
		elif style_menu != null and style_menu.visible:
			_close_menus()
		else:
			_close_panel(get_tree().current_scene)
		get_tree().set_input_as_handled()


# --- frame loop ---------------------------------------------------------------------------------------------------

func _process(_delta):
	var main = get_tree().current_scene
	var sid = main.get_instance_id() if main != null else 0
	if sid != scene_id:
		scene_id = sid
		notice = null  # freed with the old scene
		notice_until = 0
		_reset_results()
		menu_hidden_by_panel = false
		if not starting:
			start_cover.hide()
			panel.hide()
			armed = false
			if not rematch:
				session = {}
	if art_on and not panel.visible:
		_art_close()
	if style_menu.visible and not panel.visible:
		_close_menus()
	var bot_active = bot != null and bot.is_active()
	if panel.visible or starting or armed or bot_active:
		engine_host.touch()
	if main == null or not main.has_method("_on_match_ready"):
		_bar("", "")
		return
	_menu_frame(main)
	var g = main.get("game")
	if is_instance_valid(notice) and notice_until > 0 and OS.get_ticks_msec() > notice_until:
		notice.visible = false
	if bot_active:
		_bar_frame(main, g)
		return
	_end_frame(main, g)
	_maybe_begin_match(main, g)


func _maybe_begin_match(main, g):
	if not is_instance_valid(g) or g.get_instance_id() == seen_game_id:
		return
	seen_game_id = g.get_instance_id()
	if not armed or failed != "":
		return
	var md = g.get("match_data")
	if not main.get("singleplayer") or typeof(md) != TYPE_DICTIONARY or not md.has("selected_characters"):
		return
	armed = false
	var why = online_reason(main)
	if why != "":
		last_refusal = why
		refusals += 1
		return
	why = WSBOT_SCRIPT.unsupported_reason(md)
	if why != "":
		_refused(main, why)
		return
	if md.get("p2_dummy", false):
		return
	var host = _active_host()
	if not host.can_start():
		_notice(main, "HustleBot's engine is unavailable: " + engine_host.public_reason())
		return
	if bot == null and not _make_bot():
		return
	var difficulty = _difficulty()
	if host == fallback_host and not (difficulty in FALLBACK_HOST_SCRIPT.ALLOWED_DIFFICULTIES):
		difficulty = FALLBACK_HOST_SCRIPT.MAX_DIFFICULTY
		session["difficulty"] = difficulty
	var mode = str(session.get("mode", prefs.mode))
	# Lower tiers already answer fast on 1 thread: no pondering, no think-time countdown.
	var full = difficulty == "hustlebot" and mode != "light"
	var show_est = bool(session.get("show_estimate", prefs.show_estimate))
	host.ensure_started()
	bot.engine = host
	bot.engine_difficulty = difficulty
	bot.engine_use_think_time = full
	bot.engine_cpu_mode = ("full" if full else "light")
	bot.engine_show_estimate = show_est
	bot.engine_cap_s = FALLBACK_CAP_S if host == fallback_host else ENGINE_CAP_S
	_reset_results()
	session_game = g.get_instance_id()
	bot.begin_match(main, [false, true], bool(session.get("practice", false)))


func _make_bot():
	bot = WSBOT_SCRIPT.new()
	bot.name = "WsBot"
	add_child(bot)
	bot.setup()
	bot.connect("match_done", self, "_on_match_done")
	bot.connect("match_notice", self, "_on_match_notice")
	return true


func _on_match_notice(text):
	var main = get_tree().current_scene
	if main != null and main.has_method("_on_match_ready"):
		_notice(main, text, 8000)


func _stop_detail(why):
	if bot != null and bot.engine == fallback_host:
		if fallback_host.state == FALLBACK_HOST_SCRIPT.STATE_FAILED:
			return fallback_host.public_reason()
	elif engine_host.state == ENGINE_HOST_SCRIPT.STATE_FAILED:
		return engine_host.public_reason()
	var w = why
	for prefix in ["engine stopped: ", "bot error: "]:
		if w.begins_with(prefix):
			w = w.substr(prefix.length())
			break
	w = w.strip_edges()
	if w.begins_with("modded move: "):
		var rest = w.substr("modded move: ".length()).strip_edges()
		var lp = rest.find_last(" (")
		if lp > 0 and rest.ends_with(")"):
			var mv = rest.substr(0, lp)
			var md = rest.substr(lp + 2, rest.length() - lp - 3)
			return "%s comes from %s and HustleBot can't run it" % [mv, md]
		return "%s comes from another mod and HustleBot can't run it" % rest
	if w.begins_with("it lost sync at turn "):
		var t_str = w.substr("it lost sync at turn ".length()).strip_edges()
		var msg = "lost sync with the game at turn %s" % t_str
		if _maybe_mod_conflict():
			return msg + "; another active mod (including skin/UI mods) may have changed game state"
		return msg
	if w.begins_with("it lost sync"):
		if _maybe_mod_conflict():
			return "lost sync with the game; another active mod (including skin/UI mods) may have changed game state"
		return "lost sync with the game"
	if w.begins_with("it refused the match") or w.find("plays the ranked settings only") >= 0:
		return "match settings didn't match ranked"
	if w.begins_with("last turn's inputs were missing"):
		return "last turn's inputs were missing"
	if w.begins_with("it didn't answer in time"):
		return "timed out waiting for a move"
	if w.begins_with("no answer to the match start"):
		return "timed out starting the match"
	if w.begins_with("it took too long to "):
		return "took too long to start"
	if w.begins_with("a malformed reply"):
		return "unexpected reply from engine"
	if w.begins_with("error:"):
		return "engine error"
	if w == "" or w == "the engine stopped" or w == "it stopped":
		return "it stopped"
	return w if w.length() <= 160 else w.substr(0, 157) + "..."


func _maybe_mod_conflict():
	if bot != null and (not bot.modded_states[0].empty() or not bot.modded_states[1].empty()):
		return true
	return WSBOT_SCRIPT.has_other_active_mods()


func _on_match_done(summary):
	var why = str(summary.get("result", {}).get("why", ""))
	if why.begins_with("engine stopped") or why.begins_with("bot error"):
		var main = get_tree().current_scene
		if main != null and main.has_method("_on_match_ready"):
			var detail = _stop_detail(why)
			_notice(main, "HustleBot stopped (%s). Its seat is yours to play." % detail, 0)
	bot.finish_match()


func _refused(main, why):
	last_refusal = why
	refusals += 1
	_notice(main, "HustleBot " + why if why.begins_with("plays") else "HustleBot is off: " + why)


# --- main menu entry and settings panel ---------------------------------------------------------------------------

func _menu_frame(main):
	if panel.visible and opts.has("engine"):
		if mods_menu_waiting and _mod_menu_ready(_find_mod_menu(main)):
			mods_menu_waiting = false
			_refresh_env_issues()
		var et = ""
		var use_fb = _using_fallback()
		_sync_difficulty_items(use_fb)
		var host = _active_host()
		var can_play = mods_why == "" and host.can_start()
		if mods_why != "":
			et = mods_status_str
		elif use_fb:
			if fallback_host.state == FALLBACK_HOST_SCRIPT.STATE_OFF:
				fallback_host.ensure_started()
			et = fallback_host.status_text()
			var fb_note = _fallback_status_note()
			if fb_note != "":
				et += "\n" + fb_note
		else:
			match engine_host.state:
				ENGINE_HOST_SCRIPT.STATE_READY:
					et = "Engine ready"
				ENGINE_HOST_SCRIPT.STATE_FAILED:
					if engine_host.can_start():
						et = "Restarting HustleBot's engine..."
						engine_host.ensure_started()
					else:
						et = "Engine unavailable: " + engine_host.panel_reason()
				ENGINE_HOST_SCRIPT.STATE_OFF:
					et = "Engine: starts with the match"
				_:
					et = engine_host.status_text()
		if mods_note != "":
			et = mods_note if et == "" else et + "\n" + mods_note
		if opts.engine.text != et:
			opts.engine.text = et
		opts.start.disabled = not can_play
	var single = main.get_node_or_null("%SingleplayerButton")
	if single == null:
		return
	var box = single.get_parent()
	var b = box.get_node_or_null(MENU_BUTTON)
	if b == null and Global.mods_loaded:
		b = single.duplicate(0)
		if b.get("unique_name_in_owner") != null:
			b.unique_name_in_owner = false
		b.name = MENU_BUTTON
		b.text = "Singleplayer (HustleBot)"
		b.hint_tooltip = ""
		box.add_child_below_node(single, b)
		b.connect("pressed", self, "_on_menu_pressed")
		_menu_sounds(main, b)
		if online_reason(null, false) == "":
			engine_host.prepare_if_new()
	elif b != null and b.get_index() < single.get_index():
		box.move_child(b, single.get_index())
	if b != null:
		b.visible = single.visible
	if panel.visible:
		if online_reason(null, false) != "" or _other_screen_open(main):
			_close_panel(main)
		elif not menu_hidden_by_panel and not single.is_visible_in_tree():
			panel.hide()
	if rematch and single.is_visible_in_tree() and not starting:
		rematch = false
		_start(main)


func _other_screen_open(main):
	for n in ["%CharacterSelect", "UILayer/OptionsContainer", "UILayer/Lobby", "UILayer/SteamLobbyList",
			"UILayer/SteamLobby", "UILayer/DirectConnectLobby", "UILayer/Credits", "UILayer/ReplayWindow",
			"UILayer/CustomizationScreen", "UILayer/Window", "UILayer/ModLoaderCredits",
			"UILayer/ModOptionsWindow", "UILayer/OnlineWarningScreen", "UILayer/WorkshopMenu",
			"UILayer/ModWarningWindow", "UILayer/NagWindow", "UILayer/MissingCharConfirmDialog",
			"UILayer/OldVersionConfirmDialog"]:
		var node = main.get_node_or_null(n)
		if node != null and node is CanvasItem and node.is_visible_in_tree():
			return true
	# FileManagerInterace, ModIOLayer, and ModIOAuthLayer are CanvasLayers (no is_visible_in_tree); check their children.
	for layer_path in ["UILayer/FileManagerInterace", "UILayer/ModIOLayer", "UILayer/ModIOAuthLayer"]:
		var layer = main.get_node_or_null(layer_path)
		if layer != null:
			for c in layer.get_children():
				if c is CanvasItem and c.is_visible_in_tree():
					return true
	return false


func _menu_sounds(main, b):
	var sp = main.get_node_or_null("UILayer/ButtonSoundPlayer")
	if sp == null or not sp.has_method("_button_focused"):
		return
	var done = sp.get("connected_buttons")
	if typeof(done) == TYPE_DICTIONARY and done.has(b):
		return
	b.connect("focus_entered", sp, "_button_focused")
	b.connect("mouse_entered", sp, "_button_focused")
	if sp.get("click_sound") != false and sp.has_method("_button_selected"):
		b.connect("pressed", sp, "_button_selected")
	if typeof(done) == TYPE_DICTIONARY:
		done[b] = true


func _on_menu_pressed():
	var main = get_tree().current_scene
	if main == null or not main.has_method("_on_match_ready") or starting or _other_screen_open(main):
		return
	var why = online_reason(null, false)
	if why != "":
		_notice(main, "HustleBot is off: " + why)
		return
	_open_panel(main)


func _reset_menu_button(main, force_exit = false):
	if not is_instance_valid(main):
		return
	var single = main.get_node_or_null("%SingleplayerButton")
	var b = single.get_parent().get_node_or_null(MENU_BUTTON) if single != null else null
	if b == null:
		return
	if b.has_focus():
		b.release_focus()
	# Godot 3.5 leaves BaseButton's hover state set if its parent hides under the cursor.
	if force_exit or not b.is_visible_in_tree() or not b.get_global_rect().has_point(b.get_viewport().get_mouse_position()):
		b.notification(Control.NOTIFICATION_MOUSE_EXIT)
	b.update()


func _open_panel(main):
	_reset_menu_button(main, true)
	var mm = main.get_node_or_null("UILayer/MainMenu") if is_instance_valid(main) else null
	if mm != null and mm.visible:
		mm.hide()
		menu_hidden_by_panel = true
	mods_note = ""
	_refresh_env_issues()
	if mods_why == "":
		engine_host.retry_if_blocked()
		engine_host.ensure_started()
	_fill_panel()
	panel.show()
	_art_open()
	opts.start.grab_focus()


func _close_panel(main = null):
	_close_menus()
	var fo = panel.get_focus_owner()
	if fo != null and (fo == panel or panel.is_a_parent_of(fo)):
		fo.release_focus()
	panel.hide()
	if main == null:
		main = get_tree().current_scene
	if menu_hidden_by_panel and is_instance_valid(main):
		var mm = main.get_node_or_null("UILayer/MainMenu")
		if mm != null and not _other_screen_open(main):
			mm.show()
			_reset_menu_button(main, false)
	menu_hidden_by_panel = false


func _on_back_pressed():
	_close_panel(get_tree().current_scene)


func _make_ui():
	ui = CanvasLayer.new()
	ui.layer = 110
	add_child(ui)
	var theme = load("res://theme.tres")
	# Full-screen cover shown while Start transitions through Character Select (avoids visual flash).
	start_cover = ColorRect.new()
	start_cover.color = Color(0.04, 0.05, 0.07, 1.0)
	start_cover.rect_position = Vector2(0, 0)
	start_cover.rect_size = Vector2(640, 360)
	start_cover.mouse_filter = Control.MOUSE_FILTER_STOP
	var sc_label = Label.new()
	if theme:
		sc_label.theme = theme
	sc_label.text = "Starting match..."
	sc_label.rect_position = Vector2(0, 0)
	sc_label.rect_size = Vector2(640, 360)
	sc_label.align = Label.ALIGN_CENTER
	sc_label.valign = Label.VALIGN_CENTER
	start_cover.add_child(sc_label)
	start_cover.hide()
	ui.add_child(start_cover)
	# Settings panel: a full-screen "You vs HustleBot" matchup screen. Dark backdrop, the game's own Character
	# Select splash art (SelectionArt, added on first open) with each side's real style, corner pills, nameplates,
	# and a compact centred console (tooltips kept compact so none clip on 640x360).
	panel = Control.new()
	if theme:
		panel.theme = theme
	panel.rect_position = Vector2(0, 0)
	panel.rect_size = Vector2(640, 360)
	panel.mouse_filter = Control.MOUSE_FILTER_STOP
	ui.add_child(panel)
	var backdrop = ColorRect.new()
	backdrop.color = BACKDROP_COLOR
	backdrop.rect_size = Vector2(640, 360)
	backdrop.mouse_filter = Control.MOUSE_FILTER_IGNORE
	panel.add_child(backdrop)
	art_layer = Control.new()  # SelectionArt goes here (below every label/button)
	art_layer.rect_size = Vector2(640, 360)
	art_layer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	panel.add_child(art_layer)
	for side in [1, 2]:
		var acc = P1_ACCENT if side == 1 else P2_ACCENT
		var rnd = VBoxContainer.new()
		rnd.mouse_filter = Control.MOUSE_FILTER_IGNORE
		rnd.alignment = BoxContainer.ALIGN_CENTER
		rnd.rect_size = Vector2(RANDOM_BOX_W, 120)
		rnd.rect_position = Vector2(ART_CENTER_X[side - 1] - RANDOM_BOX_W / 2, 120)
		var q = Label.new()
		q.text = "?"
		q.align = Label.ALIGN_CENTER
		q.add_font_override("font", _pixel_font(54))
		q.add_color_override("font_color", acc.lightened(0.35))
		rnd.add_child(q)
		var rl = Label.new()
		rl.text = "RANDOM"
		rl.align = Label.ALIGN_CENTER
		rl.add_color_override("font_color", acc.lightened(0.35))
		rnd.add_child(rl)
		rnd.hide()
		panel.add_child(rnd)
		opts["random_%d" % side] = rnd
		opts["pill_%d" % side] = _pill(panel, "P%d · %s" % [side, "YOU" if side == 1 else "HUSTLEBOT"], acc, side, 6)
		if side == 2:
			opts["sub_2"] = _pill(panel, "", acc, side, 24, true)
		opts["plate_%d" % side] = _pill(panel, "", acc, side, -1, false, _pixel_font(18))
	_make_style_row()
	var center = CenterContainer.new()
	center.rect_size = Vector2(640, 360)
	center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	panel.add_child(center)
	var console = PanelContainer.new()
	console.rect_min_size = Vector2(CONSOLE_W, 0)
	center.add_child(console)
	var box = VBoxContainer.new()
	box.add_constant_override("separation", 3)
	console.add_child(box)
	var title = Label.new()
	title.text = "You vs HustleBot"
	title.align = Label.ALIGN_CENTER
	box.add_child(title)
	opts["clock"] = _row(box, "Your clock:", ["Ranked (15 min)", "Practice (untimed)"],
		"Ranked: 15 min, 15 s turn floor.\nPractice: take as long as needed.\nBot clock and rules stay ranked.")
	box.add_child(HSeparator.new())
	opts["fighters_1"] = _fighter_row(box, "You", 1, "Your fighter")
	opts["fighters_2"] = _fighter_row(box, "HustleBot", 2, "HustleBot's fighter")
	box.add_child(HSeparator.new())
	opts["difficulty"] = _row(box, "Difficulty:", DIFFICULTY_NAMES,
		"HustleBot: full strength.\nHard down to Beginner: each\nstep is gentler and faster.")
	opts.difficulty.connect("item_selected", self, "_on_difficulty_selected")
	opts["mode"] = _row(box, "Bot mode:", MODE_NAMES,
		"Full: thinks while you decide\n(up to 4 threads).\nLight: 1 thread, low CPU.\nLower tiers always run light.")
	opts.mode.connect("item_selected", self, "_on_mode_selected")
	opts["show_estimate"] = CheckBox.new()
	opts.show_estimate.text = "Show win estimate"
	opts.show_estimate.hint_tooltip = "Shows HustleBot's win chance\n(est. NN%) on the status bar."
	box.add_child(opts.show_estimate)
	opts["engine"] = Label.new()
	opts.engine.align = Label.ALIGN_CENTER
	opts.engine.modulate = Color(1, 1, 1, 0.7)
	opts.engine.autowrap = true
	opts.engine.rect_min_size = Vector2(CONSOLE_W - 12, 0)
	box.add_child(opts.engine)
	# Mods utility row above Quit/GO: "View all N mods..." (only when there are too many incompatible mods to name
	# inline, keeping the console inside 640x360), 1-click "Disable N mods", and its "Restore N mods" undo.
	# Restore drops to a second row only when all three would show at once (keeps the row inside the console).
	opts["mods_row"] = HBoxContainer.new()
	opts.mods_row.alignment = BoxContainer.ALIGN_CENTER
	opts.mods_row.add_constant_override("separation", 6)
	opts.mods_row.hide()
	box.add_child(opts.mods_row)
	opts["mods_row2"] = HBoxContainer.new()
	opts.mods_row2.alignment = BoxContainer.ALIGN_CENTER
	opts.mods_row2.hide()
	box.add_child(opts.mods_row2)
	opts["view_mods"] = Button.new()
	opts.view_mods.text = "View all mods..."
	opts.view_mods.rect_min_size = Vector2(110, 0)
	opts.view_mods.size_flags_horizontal = Control.SIZE_SHRINK_CENTER
	opts.view_mods.connect("pressed", self, "_open_mods_modal")
	opts.view_mods.hide()
	opts.mods_row.add_child(opts.view_mods)
	opts["disable_mods"] = Button.new()
	opts.disable_mods.text = "Disable mods"
	opts.disable_mods.rect_min_size = Vector2(86, 0)
	opts.disable_mods.hint_tooltip = "Switches these gameplay mods off\nin the game's Mods menu. Takes\neffect after a restart; Restore\nundoes it."
	opts.disable_mods.connect("pressed", self, "_disable_gameplay_mods", [false])
	opts.disable_mods.hide()
	opts.mods_row.add_child(opts.disable_mods)
	opts["restore_mods"] = Button.new()
	opts.restore_mods.text = "Restore mods"
	opts.restore_mods.rect_min_size = Vector2(86, 0)
	opts.restore_mods.hint_tooltip = "Switches the mods HustleBot\nturned off back on in the\nMods menu (after a restart)."
	opts.restore_mods.connect("pressed", self, "_restore_disabled_mods")
	opts.restore_mods.hide()
	opts.mods_row.add_child(opts.restore_mods)
	var row = HBoxContainer.new()
	row.alignment = BoxContainer.ALIGN_CENTER
	row.add_constant_override("separation", 10)
	box.add_child(row)
	# Named and styled like Character Select's own buttons: "Quit" and the blue "GO" (ChallengeButton).
	opts["back"] = Button.new()
	opts.back.text = "Quit"
	opts.back.rect_min_size = Vector2(76, 0)
	opts.back.connect("pressed", self, "_on_back_pressed")
	row.add_child(opts.back)
	opts["start"] = Button.new()
	opts.start.text = "GO"
	if "theme_type_variation" in opts.start:
		opts.start.theme_type_variation = "ChallengeButton"
	opts.start.rect_min_size = Vector2(76, 0)
	opts.start.connect("pressed", self, "_on_start_pressed")
	row.add_child(opts.start)
	_make_style_menu()
	_make_mods_modal()
	panel.hide()
	# Status bar: the empty top strip above the health bars (640x360 UI), split 24 px either side of the centre and
	# clear of both fighter names. It stays there whether the game's bottom options bar is open or collapsed.
	status_l = Label.new()
	status_l.rect_position = Vector2(112, 4)
	status_l.rect_size = Vector2(196, 12)
	status_l.align = Label.ALIGN_RIGHT
	status_r = Label.new()
	status_r.rect_position = Vector2(332, 4)
	status_r.rect_size = Vector2(196, 12)
	for l in [status_l, status_r]:
		l.clip_text = true
		l.mouse_filter = Control.MOUSE_FILTER_IGNORE
		if theme:
			l.theme = theme
		ui.add_child(l)
	plot = EstimatePlot.new()
	plot.theme = theme
	plot.rect_position = Vector2(132, 77)
	plot.rect_size = Vector2(376, 79)
	ui.add_child(plot)
	_reset_results()


# Borrow the game's menu layout, never its multiplayer signals or scripts.
func _make_result_menu(main, saved):
	var stock = main.get_node_or_null("%PostGameButtons")
	if stock == null or not stock.has_node("RematchButton") or not stock.has_node("QuitButton"):
		return
	result_menu = stock.duplicate(0)
	result_menu.name = "HustleBotResults"
	var again = result_menu.get_node("RematchButton")
	var leave = result_menu.get_node("QuitButton")
	var label = result_menu.get_node_or_null("Label")
	if label != null:
		label.visible = saved
	again.show()
	again.disabled = false
	leave.show()
	leave.disabled = false
	if plot.points.size() >= 2:
		var graph = again.duplicate(0)
		graph.name = "WinGraph"
		graph.text = "Win graph"
		result_menu.add_child(graph)
		result_menu.move_child(graph, leave.get_index())
		graph.connect("pressed", self, "_toggle_graph", [graph])
	again.connect("pressed", self, "_on_rematch_pressed")
	leave.connect("pressed", self, "_on_main_menu_pressed")
	# The HUD survives the replay's Game rebuild and follows Toggle HUD.
	main.ui_layer.add_child(result_menu)
	for button in result_menu.get_children():
		if button is Button:
			_menu_sounds(main, button)


# One draw surface instead of hundreds of child nodes. Only values already
# revealed by the delayed status display reach this plot.
class EstimatePlot:
	extends Control
	var points = []
	var cursor = -1

	func _gui_input(event):
		if event is InputEventMouseMotion or event is InputEventMouseButton:
			var x = clamp((event.position.x - 8.0) / 359.0, 0.0, 1.0)
			cursor = int(round(x * (points.size() - 1)))
			update()

	func _point(i):
		return Vector2(8 + round(i * 359.0 / (points.size() - 1)), 62 - round(points[i].y * 40))

	func _draw():
		if points.size() < 2:
			return
		var f = get_font("font", "Label")
		var sky = Color("#52b7ff")
		var current = clamp(cursor, 0, points.size() - 1)
		var value = "Turn %d    %d%%" % [points[current].x, round(points[current].y * 100)]
		draw_rect(Rect2(0, 0, 376, 79), Color.black)
		draw_string(f, Vector2(8, 15), "HustleBot win estimate")
		draw_string(f, Vector2(368 - f.get_string_size(value).x, 15), value, sky)
		draw_rect(Rect2(8, 22, 360, 41), Color("#090b10"))
		for x in range(8, 368, 5):
			draw_rect(Rect2(x, 42, 2, 1), Color("#444850"))
		for i in range(1, points.size()):
			draw_line(_point(i - 1), _point(i), sky)
		var mark = _point(current)
		draw_line(Vector2(mark.x, 22), Vector2(mark.x, 62), sky)
		draw_rect(Rect2(mark - Vector2(1, 1), Vector2(3, 3)), Color.white)
		var ticks = 3 if points.size() >= 4 else 1
		for i in range(ticks + 1):
			var idx = int(round(i * (points.size() - 1.0) / ticks))
			var label = str(int(points[idx].x))
			var width = f.get_string_size(label).x
			var x = clamp(_point(idx).x - floor(width / 2), 8, 368 - width)
			draw_string(f, Vector2(x, 74), label, Color("#aaaab0"))


func _row(box, text, items, tip):
	var row = HBoxContainer.new()
	box.add_child(row)
	var l = Label.new()
	l.text = text
	l.rect_min_size = Vector2(ROW_LABEL_W, 0)
	row.add_child(l)
	var o = OptionButton.new()
	o.hint_tooltip = tip
	o.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for i in items:
		o.add_item(i)
	row.add_child(o)
	return o


# One-click fighter picker: Nin Cow Wiz Rob Mut ? (toggle buttons in a group, so exactly one stays pressed).
func _fighter_row(box, text, side, tip):
	var row = HBoxContainer.new()
	row.add_constant_override("separation", 2)
	box.add_child(row)
	var l = Label.new()
	l.text = text
	l.rect_min_size = Vector2(ROW_LABEL_W, 0)
	row.add_child(l)
	var group = ButtonGroup.new()
	var btns = {}
	var acc = P1_ACCENT if side == 1 else P2_ACCENT
	var on = StyleBoxFlat.new()  # the picked fighter: filled in that side's colour
	on.bg_color = acc.darkened(0.45)
	on.border_color = acc
	on.set_border_width_all(1)
	for n in CHARS + [RANDOM]:
		var b = Button.new()
		b.toggle_mode = true
		b.add_stylebox_override("pressed", on)
		b.add_color_override("font_color_pressed", Color(1, 1, 1))
		b.group = group
		b.text = "?" if n == RANDOM else n.substr(0, 3)
		b.hint_tooltip = "%s: %s" % [tip, n]
		b.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		b.rect_min_size = Vector2(FIGHTER_BTN_W, 0)
		b.connect("pressed", self, "_on_fighter_pressed", [side, n])
		row.add_child(b)
		btns[n] = b
	return btns


func _pixel_font(size):
	var base = load("res://ui/default_font.tres")
	var f = DynamicFont.new()
	if base is DynamicFont and base.font_data != null:
		f.font_data = base.font_data
	f.size = size
	f.outline_size = max(1, int(size / 9))
	f.outline_color = Color(0, 0, 0, 1)
	return f


# A small framed label pinned to one side of the screen (corner pills, y >= 0; bottom nameplates, y < 0). Anchored
# to its own edge so it re-fits its text on its own and never runs off screen.
func _pill(parent, text, accent, side, y, dim = false, font = null):
	var p = PanelContainer.new()
	var sb = StyleBoxFlat.new()
	sb.bg_color = Color(0.03, 0.035, 0.05, 0.88)
	sb.border_color = accent.darkened(0.35) if dim else accent
	sb.set_border_width_all(1)
	if side == 1:
		sb.border_width_left = 3
	else:
		sb.border_width_right = 3
	sb.content_margin_left = 6
	sb.content_margin_right = 6
	sb.content_margin_top = 1
	sb.content_margin_bottom = 2
	p.add_stylebox_override("panel", sb)
	p.mouse_filter = Control.MOUSE_FILTER_IGNORE
	var l = Label.new()
	if font != null:
		l.add_font_override("font", font)
	l.add_color_override("font_color", Color(0.8, 0.84, 0.9) if dim else Color(1, 1, 1))
	p.add_child(l)
	parent.add_child(p)
	p.set_meta("label", l)
	if parent is Container:  # laid out by its row
		_pill_text(p, text)
		return p
	var edge = 0.0 if side == 1 else 1.0
	p.anchor_left = edge
	p.anchor_right = edge
	p.grow_horizontal = Control.GROW_DIRECTION_END if side == 1 else Control.GROW_DIRECTION_BEGIN
	var x = PILL_MARGIN if side == 1 else -PILL_MARGIN
	p.margin_left = x
	p.margin_right = x
	if y < 0:
		p.anchor_top = 1.0
		p.anchor_bottom = 1.0
		p.grow_vertical = Control.GROW_DIRECTION_BEGIN
		p.margin_top = -PILL_MARGIN
		p.margin_bottom = -PILL_MARGIN
	else:
		p.margin_top = y
		p.margin_bottom = y
	p.set_meta("label", l)
	_pill_text(p, text)
	return p


func _pill_text(p, text):
	var l = p.get_meta("label")
	if l.text == text and p.visible == (text != ""):
		return
	l.text = text
	p.visible = text != ""
	if p.get_parent() is Container:
		return
	# Collapse to zero width on the anchored edge; the minimum size grows it back over the new text.
	if p.grow_horizontal == Control.GROW_DIRECTION_BEGIN:
		p.margin_left = p.margin_right
	else:
		p.margin_right = p.margin_left


# --- matchup splash art (the game's own Character Select SelectionArt) ----------------------------------------------

func _ensure_art():
	if art != null or art_failed:
		return art != null
	var ps = load(SELECTION_ART) if ResourceLoader.exists(SELECTION_ART) else null
	var inst = ps.instance() if ps is PackedScene else null
	if inst == null or not inst.has_method("set_portrait") or not inst.has_method("apply_style"):
		if inst != null:
			inst.free()
		art_failed = true
		return false
	art = inst
	art.mouse_filter = Control.MOUSE_FILTER_IGNORE
	art_layer.add_child(art)
	# HustleBot's side: same load-done flash as the game's, settling on HustleBot's electric blue instead of red.
	var rp = art.get_node_or_null("%RightLoadingAnimPlayer")
	if rp != null and rp.has_animation("load_done"):
		var a = rp.get_animation("load_done").duplicate(true)
		for i in range(a.get_track_count()):
			var path = str(a.track_get_path(i))
			var last = a.track_get_key_count(i) - 1
			if last < 0:
				continue
			if path.ends_with("ColorRectEdge:color"):
				a.track_set_key_value(i, last, P2_ACCENT)
			elif path.ends_with("BackgroundRight:modulate"):
				a.track_set_key_value(i, last, P2_BG_TINT)
		rp.add_animation(P2_LOAD_DONE, a)
	return true


# Vanilla portrait data for one fighter, read the way Character Select reads it; cached so switching is instant.
func _portrait_data(cname):
	if art_cache.has(cname):
		return art_cache[cname]
	var d = {"border_portrait": null, "border_background": null, "use_custom_default_extra": false,
		"custom_default_extra_1": Color.white, "custom_default_extra_2": Color.white,
		"use_extra_color_1": false, "extra_color_1": Color.magenta,
		"use_extra_color_2": false, "extra_color_2": Color.magenta}
	var paths = Global.get("name_paths")
	var path = str(paths.get(cname, "")) if typeof(paths) == TYPE_DICTIONARY else ""
	var ps = load(path) if path != "" and ResourceLoader.exists(path) else null
	var scene = ps.instance() if ps is PackedScene else null
	if scene != null:
		if "border_portrait" in scene:
			d.border_portrait = scene.border_portrait
			d.border_background = scene.border_background
			d.use_custom_default_extra = bool(scene.use_custom_unstyled_potrait_colors)
			d.custom_default_extra_1 = scene.unstyled_portrait_extra_1
			d.custom_default_extra_2 = scene.unstyled_portrait_extra_2
		if scene.get("use_extra_color_1"):
			d.use_extra_color_1 = true
			d.extra_color_1 = scene.extra_color_1
		if scene.get("use_extra_color_2"):
			d.use_extra_color_2 = true
			d.extra_color_2 = scene.extra_color_2
		scene.free()
	art_cache[cname] = d
	return d


# --- Player 1 style ("styles" and the "?" random style list, as on Character Select's P1 display) -------------------

func _custom():
	var c = get_node_or_null("/root/Custom")
	return c if c != null and c.has_method("load_all_styles") and c.has_method("can_use_style") else null


func _file_manager():
	var fm = get_node_or_null("/root/FileManager")
	return fm if fm != null and fm.has_method("load_all_lists") else null


# Saved styles player 1 may use, in the game's own order: [{style, path}].
func _usable_styles():
	var out = []
	var c = _custom()
	var all = c.load_all_styles() if c != null else null
	if typeof(all) != TYPE_ARRAY or all.size() < 2:
		return out
	for i in range(min(all[0].size(), all[1].size())):
		var st = all[0][i]
		if st is Dictionary and c.can_use_style(1, st):
			out.append({"style": st, "path": str(all[1][i])})
	return out


func _style_lists():
	var out = []
	var fm = _file_manager()
	if fm == null:
		return out
	for l in fm.load_all_lists(STYLE_LIST_DIR):
		if l is Dictionary and str(l.get("list_name", "")) != "_current_state":
			out.append(l)
	return out


func _style_name(st, path = ""):
	return str(st.get("style_name", path.get_file().get_basename())) if st is Dictionary else ""


# SelectionArt.apply_style reads keys with defaults, so drop unset (null) colours.
func _clean_style(st):
	if not (st is Dictionary):
		return null
	var clean = {}
	for k in st:
		if st[k] != null:
			clean[k] = st[k]
	return clean


# P1's look as Character Select would load it: the equipped style (playerdata last_style), else a random style list
# picked here with "?". A style equipped later on Character Select wins over our remembered list.
func _load_p1_style():
	p1_style_raw = null
	p1_style_path = ""
	p1_list = {}
	var pd = Global.get_player_data() if Global.has_method("get_player_data") else null
	var want = str(pd.get("last_style", "")) if typeof(pd) == TYPE_DICTIONARY else ""
	if want != "":
		for e in _usable_styles():
			if e.path == want:
				p1_style_raw = e.style
				p1_style_path = e.path
				break
	if p1_style_raw != null:
		prefs.p1_style_list = ""
	elif str(prefs.p1_style_list) != "":
		for l in _style_lists():
			if str(l.get("list_name", "")) == str(prefs.p1_style_list):
				p1_list = l
				break
		if p1_list.empty():
			prefs.p1_style_list = ""
	p1_style = _clean_style(p1_style_raw)


# The style P1 plays the match in (picked fresh from the list on every match and rematch); null keeps the game's.
func _p1_match_style():
	if not p1_list.empty():
		var sl = load(STYLE_LIST_SCRIPT) if ResourceLoader.exists(STYLE_LIST_SCRIPT) else null
		if sl is Script:
			for m in sl.get_script_method_list():
				if m.get("name") == "pick_from_list":
					return sl.pick_from_list(p1_list, 1, randi())
		return null
	return p1_style_raw


func _p1_style_text():
	if p1_style_raw != null:
		return _style_name(p1_style_raw, p1_style_path)
	if not p1_list.empty():
		return "random: " + str(p1_list.get("list_name", "list"))
	return ""


func _make_style_row():
	var row = HBoxContainer.new()
	row.rect_position = Vector2(PILL_MARGIN, 24)
	row.add_constant_override("separation", 1)
	row.mouse_filter = Control.MOUSE_FILTER_IGNORE
	panel.add_child(row)
	opts["style_row"] = row
	opts["style_btn"] = Button.new()
	opts.style_btn.text = "styles"
	opts.style_btn.rect_min_size = Vector2(44, 16)
	opts.style_btn.hint_tooltip = "Your saved styles."
	opts.style_btn.connect("pressed", self, "_toggle_menu", ["styles"])
	row.add_child(opts.style_btn)
	opts["list_btn"] = Button.new()
	opts.list_btn.rect_min_size = Vector2(18, 16)
	opts.list_btn.hint_tooltip = "Random style from a list."
	var icon = load(HELP_ICON) if ResourceLoader.exists(HELP_ICON) else null
	if icon is Texture:
		opts.list_btn.icon = icon
		opts.list_btn.icon_align = Button.ALIGN_CENTER
	else:
		opts.list_btn.text = "?"
	opts.list_btn.connect("pressed", self, "_toggle_menu", ["lists"])
	row.add_child(opts.list_btn)
	var gap = Control.new()
	gap.rect_min_size = Vector2(3, 0)
	gap.mouse_filter = Control.MOUSE_FILTER_IGNORE
	row.add_child(gap)
	opts["sub_1"] = _pill(row, "", P1_ACCENT, 1, 0, true)


func _make_style_menu():
	menu_catcher = Control.new()  # clicking anywhere outside the open list closes it
	menu_catcher.rect_size = Vector2(640, 360)
	menu_catcher.mouse_filter = Control.MOUSE_FILTER_STOP
	menu_catcher.connect("gui_input", self, "_on_catcher_input")
	menu_catcher.hide()
	panel.add_child(menu_catcher)
	style_menu = PanelContainer.new()
	style_menu.hide()
	panel.add_child(style_menu)
	menu_scroll = ScrollContainer.new()
	menu_scroll.scroll_horizontal_enabled = false
	style_menu.add_child(menu_scroll)
	menu_box = VBoxContainer.new()
	menu_box.add_constant_override("separation", 2)
	menu_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	menu_scroll.add_child(menu_box)


func _on_catcher_input(event):
	if event is InputEventMouseButton and event.pressed:
		_close_menus()
		menu_catcher.accept_event()


func _close_menus():
	if style_menu != null:
		style_menu.hide()
		menu_catcher.hide()
	menu_kind = ""
	_close_mods_modal()


# --- incompatible mods (inline status + "View all N mods..." list) ------------------------------------------------

func _mods_gameplay_names(issues):
	var gp = Array(issues.get("gameplay", [])).duplicate()
	if issues.get("gameplay_unknown", false):
		gp.append("another gameplay mod" if gp.empty() else "1 more gameplay mod")
	return gp


func _refresh_env_issues():
	mods_issues = WSBOT_SCRIPT.env_unsupported_issues()
	mods_why = WSBOT_SCRIPT.env_issues_summary(mods_issues)
	var gnames = _mods_gameplay_names(mods_issues)
	var ow = Array(mods_issues.get("overwrite", []))
	mods_n = 0 if str(mods_issues.get("version", "")) != "" else gnames.size() + ow.size()
	if str(mods_issues.get("version", "")) != "":
		mods_status_str = "HustleBot is off: " + str(mods_issues.version)
	elif mods_n > 0:
		mods_status_str = _mods_status_text(gnames, ow, mods_n)
	elif mods_why != "":
		mods_status_str = "HustleBot is off: " + mods_why
	else:
		mods_status_str = ""
	_refresh_mod_menu_state()
	var n_unresolved_gp = max(0, gnames.size() - mods_pending.size())
	if mods_n > 0 and str(mods_issues.get("version", "")) == "" and mods_disableable.empty() and not mods_pending.empty():
		mods_status_str = _mods_restart_text(mods_pending.size(), ow, mods_n, n_unresolved_gp)
	if opts.has("view_mods"):
		if mods_n > INLINE_MODS_MAX:
			opts.view_mods.text = "View all %d mods..." % mods_n
		opts.view_mods.visible = mods_n > INLINE_MODS_MAX
	_sync_mods_buttons()


func _n_mods(n, noun = "mod"):
	return "%d %s%s" % [n, noun, "" if n == 1 else "s"]


# Status after 1-click Disable: only give restart-only guidance once every gameplay blocker is accounted for.
func _mods_restart_text(n_off, ow, n_total, unresolved_gp):
	var s = "Disabled %s." % _n_mods(n_off, "gameplay mod")
	if unresolved_gp > 0:
		s += " %s still must be disabled in Mods." % _n_mods(unresolved_gp, "other gameplay mod")
		if not ow.empty():
			s += " Also unsubscribe/remove %s." % _n_mods(ow.size(), "file-overwriting mod")
		return s
	if ow.empty():
		s += " Restart YOMI Hustle to play."
	elif n_total <= INLINE_MODS_MAX:
		s += " Also unsubscribe/remove (overwrites game files even when disabled): %s, then restart." % PoolStringArray(ow).join(", ")
	else:
		s += " Also unsubscribe/remove %s, then restart." % _n_mods(ow.size(), "file-overwriting mod")
	return s


func _sync_mods_buttons():
	if not opts.has("mods_row"):
		return
	var nd = mods_disableable.size()
	var nr = mods_restorable.size()
	opts.disable_mods.visible = nd > 0
	if nd > 0:
		opts.disable_mods.text = "Disable " + _n_mods(nd)
	opts.restore_mods.visible = nr > 0
	if nr > 0:
		opts.restore_mods.text = "Restore " + _n_mods(nr)
	var want = opts.mods_row2 if (opts.view_mods.visible and nd > 0 and nr > 0) else opts.mods_row
	if opts.restore_mods.get_parent() != want:
		opts.restore_mods.get_parent().remove_child(opts.restore_mods)
		want.add_child(opts.restore_mods)
	opts.mods_row.visible = opts.view_mods.visible or nd > 0 or (nr > 0 and want == opts.mods_row)
	opts.mods_row2.visible = nr > 0 and want == opts.mods_row2
	_sync_modal_fix()


# --- 1-click Disable / Restore through the game's own Mods menu (ModLoaderMenu) ------------------------------------
# Toggles go through ModLoaderMenu._set_toggle_state + file_manager.persist_selected_list(), exactly what clicking each
# mod's switch in Mods does, so the game's user://lists/mods/_current_state.ymhlist decides what loads on restart.

func _find_mod_menu(main):
	if main == null or not is_instance_valid(main):
		return null
	var layer = main.get_node_or_null("UILayer")
	if layer == null:
		return null
	for c in layer.get_children():
		if c.has_method("_set_toggle_state") and typeof(c.get("mods")) == TYPE_DICTIONARY and c.get("file_manager") != null and c.file_manager.has_method("persist_selected_list"):
			return c
	return null


func _mod_menu_ready(menu):
	return menu != null and menu.get("_prebuilding") != true and menu.get("_prebuilt") != false


func _menu_entry(menu, mod_name):
	var entry = menu.mods.get(mod_name)
	if typeof(entry) == TYPE_DICTIONARY and entry.has("mod") and entry.has("toggle") and entry.has("button"):
		return entry
	return null


func _load_saved_disabled():
	var out = []
	var f = File.new()
	var path = DISABLED_MODS_PATH
	if not f.file_exists(path) and f.file_exists(DISABLED_MODS_PATH + ".bak"):
		path = DISABLED_MODS_PATH + ".bak"
	if not f.file_exists(path) or f.open(path, File.READ) != OK:
		return out
	var d = parse_json(f.get_as_text())
	f.close()
	if typeof(d) == TYPE_DICTIONARY and typeof(d.get("mods")) == TYPE_ARRAY:
		for x in d.mods:
			var n = str(x)
			if n != "" and not (n in out):
				out.append(n)
	return out


func _save_disabled(ids):
	var dir = Directory.new()
	if not dir.dir_exists("user://hustlebot"):
		if dir.make_dir_recursive("user://hustlebot") != OK:
			return false
	var tmp = DISABLED_MODS_PATH + ".tmp"
	var f = File.new()
	if f.open(tmp, File.WRITE) != OK:
		return false
	f.store_string(JSON.print({"mods": ids}))
	var ok = f.get_error() == OK
	f.close()
	if not ok:
		dir.remove(tmp)
		return false
	# Replace via temp + backup so a write or rename error never truncates existing undo entries on Windows/POSIX.
	var bak = DISABLED_MODS_PATH + ".bak"
	if dir.rename(tmp, DISABLED_MODS_PATH) == OK:
		if dir.file_exists(bak):
			dir.remove(bak)
		return true
	var backed = false
	if dir.file_exists(DISABLED_MODS_PATH):
		if dir.file_exists(bak):
			dir.remove(bak)
		backed = dir.rename(DISABLED_MODS_PATH, bak) == OK
	if dir.rename(tmp, DISABLED_MODS_PATH) == OK:
		if dir.file_exists(bak):
			dir.remove(bak)
		return true
	if backed:
		dir.rename(bak, DISABLED_MODS_PATH)
	dir.remove(tmp)
	return false


func _clear_saved_disabled():
	var dir = Directory.new()
	if dir.file_exists(DISABLED_MODS_PATH):
		dir.remove(DISABLED_MODS_PATH)
	if dir.file_exists(DISABLED_MODS_PATH + ".bak"):
		dir.remove(DISABLED_MODS_PATH + ".bak")


func _persisted_mod_state_matches(names, want_active):
	var f = File.new()
	var path = "user://lists/mods/_current_state.ymhlist"
	if not f.file_exists(path) or f.open(path, File.READ) != OK:
		return false
	var d = parse_json(f.get_as_text())
	f.close()
	if typeof(d) != TYPE_DICTIONARY or typeof(d.get("data")) != TYPE_DICTIONARY:
		return false
	var active = d.data.get("active")
	var inactive = d.data.get("inactive")
	if typeof(active) != TYPE_ARRAY or typeof(inactive) != TYPE_ARRAY:
		return false
	for n in names:
		if want_active:
			if not (n in active) or (n in inactive):
				return false
		else:
			if not (n in inactive) or (n in active):
				return false
	return true


func _refresh_mod_menu_state():
	mods_disableable = []
	mods_pending = []
	mods_restorable = []
	var menu = _find_mod_menu(get_tree().current_scene) if is_inside_tree() else null
	if menu == null:
		mods_menu_waiting = false
		return
	# Gate Disable / Restore until ModLoaderMenu._prebuild_list() finishes so persist_selected_list() never saves a
	# partially built menu dictionary and Restore never drops undo entries for mods not yet added to menu.mods.
	if not _mod_menu_ready(menu):
		mods_menu_waiting = true
		return
	mods_menu_waiting = false
	for id in Array(mods_issues.get("gameplay_ids", [])):
		var entry = _menu_entry(menu, str(id))
		if entry != null:
			if bool(entry.get("active", false)):
				mods_disableable.append(str(id))
			else:
				mods_pending.append(str(id))
	var saved = _load_saved_disabled()
	var has_unresolved_saved = false
	for id in saved:
		var entry = _menu_entry(menu, id)
		if entry == null:
			has_unresolved_saved = true
		elif not bool(entry.get("active", false)):
			mods_restorable.append(id)
	# Forget saved undo entries only once every saved entry is present in Mods and already re-enabled.
	if not saved.empty() and mods_restorable.empty() and not has_unresolved_saved:
		_clear_saved_disabled()


func _set_mods_active(menu, names, on):
	var changed = []
	for mod_name in names:
		var entry = _menu_entry(menu, mod_name)
		if entry != null and bool(entry.get("active", false)) != on:
			menu._set_toggle_state(on, entry.mod, entry.toggle, entry.button)
			changed.append(mod_name)
	if not changed.empty():
		if menu.has_method("_sort_mod_buttons"):
			menu._sort_mod_buttons()
		menu.file_manager.persist_selected_list()
	return changed


func _disable_gameplay_mods(from_modal = false):
	var src = modal_issues if from_modal and not modal_issues.empty() else mods_issues
	var menu = _find_mod_menu(get_tree().current_scene)
	if not _mod_menu_ready(menu):
		mods_note = "Wait for Mods to finish loading, or disable them in the game's Mods menu."
		return
	var to_disable = []
	for id in Array(src.get("gameplay_ids", [])):
		var s = str(id)
		var entry = _menu_entry(menu, s)
		if entry != null and bool(entry.get("active", false)) and not (s in to_disable):
			to_disable.append(s)
	if not to_disable.empty():
		var saved = _load_saved_disabled()
		for n in to_disable:
			if not (n in saved):
				saved.append(n)
		# Stage and verify the undo file before changing the game's Mods list so a write error never strands disabled mods.
		if not _save_disabled(saved):
			mods_note = "Could not save undo list; disable them in the game's Mods menu instead."
			return
		_set_mods_active(menu, to_disable, false)
	mods_note = ""
	_refresh_env_issues()
	if opts.restore_mods.is_visible_in_tree() and not (mods_modal != null and mods_modal.visible):
		opts.restore_mods.grab_focus()


func _restore_disabled_mods():
	var menu = _find_mod_menu(get_tree().current_scene)
	if not _mod_menu_ready(menu):
		return
	var to_restore = []
	var unresolved = []
	for id in _load_saved_disabled():
		var entry = _menu_entry(menu, id)
		if entry == null:
			unresolved.append(id)
		elif not bool(entry.get("active", false)):
			to_restore.append(id)
	var restored = _set_mods_active(menu, to_restore, true)
	var save_ok = true
	if not restored.empty():
		save_ok = _persisted_mod_state_matches(restored, true)
	if save_ok:
		if unresolved.empty():
			_clear_saved_disabled()
		else:
			_save_disabled(unresolved)
	else:
		# Persistence did not verify on disk: roll back in-memory toggles so UI and undo stay consistent with disk.
		for mod_name in restored:
			var entry = _menu_entry(menu, mod_name)
			if entry != null:
				menu._set_toggle_state(false, entry.mod, entry.toggle, entry.button)
		if menu.has_method("_sort_mod_buttons"):
			menu._sort_mod_buttons()
	mods_note = ""
	_refresh_env_issues()
	if not save_ok:
		mods_note = "Could not verify saved mod list; check Mods before restarting."
	elif mods_why == "" and not restored.empty():
		mods_note = "Restored %s. Restart YOMI Hustle to re-enable them." % _n_mods(restored.size())
	if mods_modal != null and mods_modal.visible:
		return
	if opts.disable_mods.is_visible_in_tree():
		opts.disable_mods.grab_focus()
	elif opts.start.is_visible_in_tree():
		opts.start.grab_focus()


# The open modal's own Disable / Restore button and its subtitle (the list itself stays the frozen snapshot).
func _sync_modal_fix():
	if not opts.has("mods_fix"):
		return
	var nd = 0
	var menu = _find_mod_menu(get_tree().current_scene) if is_inside_tree() and not modal_issues.empty() else null
	var ready = _mod_menu_ready(menu)
	if ready:
		for id in Array(modal_issues.get("gameplay_ids", [])):
			var entry = _menu_entry(menu, str(id))
			if entry != null and bool(entry.get("active", false)):
				nd += 1
	var hint = MODS_MODAL_HINT
	if nd > 0:
		opts.mods_fix.text = "Disable " + _n_mods(nd)
		opts.mods_fix.set_meta("action", "disable")
		opts.mods_fix.show()
	elif ready and not mods_restorable.empty():
		opts.mods_fix.text = "Restore " + _n_mods(mods_restorable.size())
		opts.mods_fix.set_meta("action", "restore")
		opts.mods_fix.show()
		if not mods_pending.empty():
			var n_ow = Array(modal_issues.get("overwrite", [])).size()
			var n_unres = max(0, _mods_gameplay_names(modal_issues).size() - mods_pending.size())
			if n_unres > 0:
				hint = "Disabled %s; %s still must be disabled in Mods." % [_n_mods(mods_pending.size(), "gameplay mod"), _n_mods(n_unres, "other gameplay mod")]
				if n_ow > 0:
					hint += " Also remove %s." % _n_mods(n_ow, "overwrite mod")
			elif n_ow == 0:
				hint = "Disabled %s - restart YOMI Hustle to apply." % _n_mods(mods_pending.size(), "gameplay mod")
			else:
				hint = "Disabled %s. Remove the %s, then restart." % [_n_mods(mods_pending.size(), "gameplay mod"), _n_mods(n_ow, "overwrite mod")]
	else:
		opts.mods_fix.hide()
	opts.mods_hint.text = hint


func _on_mods_fix_pressed():
	var was_focus = opts.mods_fix.has_focus()
	if str(opts.mods_fix.get_meta("action")) == "disable":
		_disable_gameplay_mods(true)
	else:
		_restore_disabled_mods()
	if was_focus:
		if opts.mods_fix.visible:
			opts.mods_fix.grab_focus()
		else:
			opts.mods_close.grab_focus()


func _mods_status_text(gnames, ow, n_mods):
	if n_mods > INLINE_MODS_MAX:
		if ow.empty():
			return "HustleBot is off: %d gameplay mods must be disabled." % n_mods
		if gnames.empty():
			return "HustleBot is off: %d mods overwrite game files and must be removed." % n_mods
		return "HustleBot is off: %d incompatible mods (%d to disable, %d to remove)." % [n_mods, gnames.size(), ow.size()]
	var lines = ["HustleBot is off:"]
	if not gnames.empty():
		lines.append("Disable in Mods: " + PoolStringArray(gnames).join(", "))
	if not ow.empty():
		lines.append("Unsubscribe/remove (overwrites game files even when disabled): " + PoolStringArray(ow).join(", "))
	return PoolStringArray(lines).join("\n")


func _make_mods_modal():
	mods_modal = Control.new()
	mods_modal.rect_size = Vector2(640, 360)
	mods_modal.mouse_filter = Control.MOUSE_FILTER_STOP
	mods_modal.hide()
	panel.add_child(mods_modal)
	var dim = ColorRect.new()
	dim.color = Color(0, 0, 0, 0.6)
	dim.rect_size = Vector2(640, 360)
	dim.mouse_filter = Control.MOUSE_FILTER_IGNORE
	mods_modal.add_child(dim)
	var win = PanelContainer.new()
	win.rect_position = (Vector2(640, 360) - MODS_MODAL_SIZE) / 2
	win.rect_size = MODS_MODAL_SIZE
	win.rect_min_size = MODS_MODAL_SIZE
	mods_modal.add_child(win)
	var v = VBoxContainer.new()
	v.add_constant_override("separation", 4)
	win.add_child(v)
	opts["mods_title"] = Label.new()
	opts.mods_title.align = Label.ALIGN_CENTER
	v.add_child(opts.mods_title)
	opts["mods_hint"] = Label.new()
	opts.mods_hint.text = MODS_MODAL_HINT
	opts.mods_hint.align = Label.ALIGN_CENTER
	opts.mods_hint.modulate = Color(1, 1, 1, 0.7)
	v.add_child(opts.mods_hint)
	v.add_child(HSeparator.new())
	var scroll = ScrollContainer.new()
	scroll.scroll_horizontal_enabled = false
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	v.add_child(scroll)
	mods_list_box = VBoxContainer.new()
	mods_list_box.add_constant_override("separation", 1)
	mods_list_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	scroll.add_child(mods_list_box)
	var row = HBoxContainer.new()
	row.alignment = BoxContainer.ALIGN_CENTER
	row.add_constant_override("separation", 10)
	v.add_child(row)
	opts["mods_fix"] = Button.new()
	opts.mods_fix.text = "Disable mods"
	opts.mods_fix.rect_min_size = Vector2(86, 0)
	opts.mods_fix.set_meta("action", "disable")
	opts.mods_fix.connect("pressed", self, "_on_mods_fix_pressed")
	opts.mods_fix.hide()
	row.add_child(opts.mods_fix)
	opts["mods_copy"] = Button.new()
	opts.mods_copy.text = "Copy list"
	opts.mods_copy.rect_min_size = Vector2(86, 0)
	opts.mods_copy.connect("pressed", self, "_on_copy_mods_pressed")
	row.add_child(opts.mods_copy)
	opts["mods_close"] = Button.new()
	opts.mods_close.text = "Close"
	opts.mods_close.rect_min_size = Vector2(86, 0)
	opts.mods_close.connect("pressed", self, "_close_mods_modal")
	row.add_child(opts.mods_close)
	mods_copy_timer = Timer.new()
	mods_copy_timer.one_shot = true
	mods_copy_timer.wait_time = 1.5
	mods_copy_timer.connect("timeout", self, "_reset_copy_label")
	mods_modal.add_child(mods_copy_timer)


func _mods_groups(issues):
	var groups = []
	var gp = _mods_gameplay_names(issues)
	if not gp.empty():
		groups.append([GAMEPLAY_HEADER, gp])
	if not Array(issues.get("overwrite", [])).empty():
		groups.append([OVERWRITE_HEADER, Array(issues.get("overwrite", [])).duplicate()])
	return groups


func _mods_checklist_text(issues):
	var lines = ["HustleBot: incompatible mods"]
	for g in _mods_groups(issues):
		lines.append("")
		lines.append(g[0])
		for n in g[1]:
			lines.append("- " + str(n))
	return PoolStringArray(lines).join("\n")


func _open_mods_modal():
	_close_menus()
	var src = mods_issues if not mods_issues.empty() else WSBOT_SCRIPT.env_unsupported_issues()
	modal_issues = {
		"version": str(src.get("version", "")),
		"gameplay": Array(src.get("gameplay", [])).duplicate(),
		"overwrite": Array(src.get("overwrite", [])).duplicate(),
		"gameplay_unknown": bool(src.get("gameplay_unknown", false)),
		"gameplay_ids": Array(src.get("gameplay_ids", [])).duplicate(),
	}
	for c in mods_list_box.get_children():
		c.free()
	var n = 0
	for g in _mods_groups(modal_issues):
		if mods_list_box.get_child_count() > 0:
			var gap = Control.new()
			gap.rect_min_size = Vector2(0, 4)
			mods_list_box.add_child(gap)
		var h = Label.new()
		h.text = g[0]
		h.autowrap = true
		h.add_color_override("font_color", P2_ACCENT.lightened(0.35))
		mods_list_box.add_child(h)
		for mod_name in g[1]:
			var l = Label.new()
			l.text = "  " + str(mod_name)
			l.autowrap = true
			mods_list_box.add_child(l)
			n += 1
	opts.mods_title.text = "Incompatible mods (%d)" % n
	if mods_copy_timer != null:
		mods_copy_timer.stop()
	opts.mods_copy.text = "Copy list"
	_sync_modal_fix()
	mods_modal.show()
	opts.mods_close.grab_focus()


func _close_mods_modal():
	if mods_copy_timer != null:
		mods_copy_timer.stop()
	if opts.has("mods_copy") and is_instance_valid(opts.mods_copy):
		opts.mods_copy.text = "Copy list"
	if mods_modal == null or not mods_modal.visible:
		return
	mods_modal.hide()
	if opts.has("view_mods") and opts.view_mods.is_visible_in_tree():
		opts.view_mods.grab_focus()


func _on_copy_mods_pressed():
	var issues = modal_issues if not modal_issues.empty() else mods_issues
	OS.set_clipboard(_mods_checklist_text(issues))
	opts.mods_copy.text = "Copied!"
	if mods_copy_timer != null:
		mods_copy_timer.start(1.5)


func _reset_copy_label():
	if opts.has("mods_copy") and is_instance_valid(opts.mods_copy):
		opts.mods_copy.text = "Copy list"


func _toggle_menu(kind):
	var was = menu_kind
	_close_menus()
	if was == kind:
		return
	_load_p1_style()
	menu_kind = kind
	menu_entries = []
	for c in menu_box.get_children():
		c.free()
	if kind == "styles":
		_menu_add("style: off", {"style": null, "path": ""}, p1_style_raw == null and p1_list.empty())
		for e in _usable_styles():
			_menu_add(_style_name(e.style, e.path), e, e.path == p1_style_path)
	else:
		_menu_add("random style: off", {}, p1_list.empty())
		for l in _style_lists():
			_menu_add(str(l.get("list_name", "default")), l, str(l.get("list_name", "")) == str(prefs.p1_style_list))
	# Same placement rules as Character Select's style menus: under the button, on screen, scrolling if long.
	var btn = opts.style_btn if kind == "styles" else opts.list_btn
	var font = btn.get_font("font")
	var w = 0.0
	for c in menu_box.get_children():
		w = max(w, font.get_string_size(c.text).x)
	w = clamp(w + 28.0, 160.0, 624.0)
	var top = btn.rect_global_position.y + btn.rect_size.y + 2
	var h = menu_entries.size() * (MENU_ITEM_H + 2) - 2
	menu_scroll.rect_min_size = Vector2(w, min(h, 360 - top - 10))
	style_menu.rect_size = Vector2.ZERO
	style_menu.rect_position = Vector2(clamp(btn.rect_global_position.x, 8.0, 632.0 - w), top)
	menu_catcher.show()
	style_menu.show()


func _menu_add(text, entry, current):
	var b = Button.new()
	b.text = text
	b.clip_text = true
	b.align = Button.ALIGN_LEFT
	b.toggle_mode = true
	b.pressed = current
	var on = StyleBoxFlat.new()
	on.bg_color = P1_ACCENT.darkened(0.45)
	on.border_color = P1_ACCENT
	on.set_border_width_all(1)
	b.add_stylebox_override("pressed", on)
	b.rect_min_size = Vector2(0, MENU_ITEM_H)
	b.connect("pressed", self, "_on_menu_item", [menu_entries.size()])
	menu_box.add_child(b)
	menu_entries.append(entry)


func _on_menu_item(idx):
	var kind = menu_kind
	_close_menus()
	if idx < 0 or idx >= menu_entries.size():
		return
	var e = menu_entries[idx]
	if kind == "styles":
		_set_p1_style(e.style, e.path)
	elif kind == "lists":
		_set_p1_list(e)


# Like Character Select: picking a style equips it (playerdata last_style) and clears any random list.
func _set_p1_style(st, path):
	p1_style_raw = st
	p1_style_path = path if st != null else ""
	p1_style = _clean_style(st)
	p1_list = {}
	prefs.p1_style_list = ""
	_save_p1_choice(p1_style_path)


# Like Character Select: a random list (or "random style: off") unequips the style; one is drawn at match start.
func _set_p1_list(l):
	p1_list = l
	prefs.p1_style_list = str(l.get("list_name", "")) if not l.empty() else ""
	p1_style_raw = null
	p1_style_path = ""
	p1_style = null
	_save_p1_choice("")


func _save_p1_choice(last_style):
	if Global.has_method("save_player_data"):
		Global.save_player_data({"last_style": last_style})
	var c = ConfigFile.new()
	c.load(CFG)
	c.set_value("menu", "p1_style_list", prefs.p1_style_list)
	c.save(CFG)
	_pill_text(opts.sub_1, _p1_style_text())
	if art != null:
		art.apply_style(1, p1_style)


func _art_open():
	_load_p1_style()
	opts.style_row.visible = _custom() != null
	opts.list_btn.visible = _file_manager() != null
	var has_art = _ensure_art()
	if has_art:
		art.reset()
		art.apply_visibility_setting()  # honours the game's "Show selection art" option, like Character Select
		art.animate_reveal(1)
		art.animate_reveal(2)
		art_on = true
	for side in [1, 2]:
		_art_side(side)


func _art_close():
	art_on = false
	if art != null:
		art.animate_unreveal(1)
		art.animate_unreveal(2)


func _art_side(side):
	var cname = str(panel_pick[side])
	var rnd = cname == RANDOM or not cname in CHARS
	opts["random_%d" % side].visible = rnd and (art == null or art.visible)
	_pill_text(opts["plate_%d" % side], "RANDOM" if rnd else cname.to_upper())
	if side == 1:
		_pill_text(opts.sub_1, _p1_style_text())
	if art == null:
		return
	var data = {} if rnd else _portrait_data(cname)
	art.set_portrait(side, data.get("border_portrait"))
	art.set_background(side, data.get("border_background"))
	art.set_style_params(side, data if not rnd else null)
	art.apply_style(side, p1_style if side == 1 else BOT_STYLE.build())
	if side == 1:
		art.animate_load_done(1)
	elif Global.show_selection_art:
		var rp = art.get_node_or_null("%RightLoadingAnimPlayer")
		if rp != null and rp.has_animation(P2_LOAD_DONE):
			rp.play(P2_LOAD_DONE)


func _on_fighter_pressed(side, cname):
	if str(panel_pick[side]) == cname:
		return
	panel_pick[side] = cname
	_art_side(side)


# Corner badge under HustleBot's pill: the tier (and Full/Light at the top tier) that Start will play.
func _refresh_badges():
	if not opts.has("difficulty"):
		return
	var i = max(0, opts.difficulty.selected)
	var t = DIFFICULTY_NAMES[i].to_upper()
	if DIFFICULTY_KEYS[i] == "hustlebot":
		t += " · " + MODE_NAMES[max(0, opts.mode.selected)].to_upper()
	if _fb_ui_active:
		t = "BUILT-IN · " + t
	_pill_text(opts.sub_2, t)


func _on_mode_selected(_idx):
	_refresh_badges()


# Bot mode only changes the HustleBot tier, so grey it out (choice kept) for the lower tiers.
func _on_difficulty_selected(idx):
	_forced_fb_diff = false
	var top = DIFFICULTY_KEYS[max(0, idx)] == "hustlebot"
	opts.mode.disabled = not top
	opts.mode.get_parent().get_child(0).modulate = Color(1, 1, 1, 1.0 if top else 0.5)
	_refresh_badges()


func _fallback_status_note():
	match engine_host.fail_code:
		ENGINE_HOST_SCRIPT.FAIL_PLATFORM:
			return "HustleBot & Hard require the Windows or Linux / Steam Deck engine."
		ENGINE_HOST_SCRIPT.FAIL_MISSING:
			return "Get the Steam Workshop mod on PC to unlock HustleBot & Hard."
		ENGINE_HOST_SCRIPT.FAIL_BLOCKED:
			return engine_host.panel_reason() + " HustleBot & Hard unlock once allowed."
		_:
			return "Full engine unavailable (" + engine_host.public_reason() + ")."


func _fallback_tier_suffix():
	match engine_host.fail_code:
		ENGINE_HOST_SCRIPT.FAIL_PLATFORM:
			return " (PC only)"
		ENGINE_HOST_SCRIPT.FAIL_MISSING:
			return " (Steam Workshop)"
		ENGINE_HOST_SCRIPT.FAIL_BLOCKED:
			return " (blocked)"
		_:
			return " (needs engine)"


func _sync_difficulty_items(use_fb):
	if not opts.has("difficulty"):
		return
	var need_update = false
	var dis_suffix = _fallback_tier_suffix() if use_fb else ""
	for i in range(DIFFICULTY_KEYS.size()):
		var dis = use_fb and not (DIFFICULTY_KEYS[i] in FALLBACK_HOST_SCRIPT.ALLOWED_DIFFICULTIES)
		if opts.difficulty.is_item_disabled(i) != dis:
			opts.difficulty.set_item_disabled(i, dis)
			need_update = true
		var want_text = DIFFICULTY_NAMES[i] + (dis_suffix if dis else "")
		if opts.difficulty.get_item_text(i) != want_text:
			opts.difficulty.set_item_text(i, want_text)
			need_update = true
	if use_fb and opts.difficulty.is_item_disabled(max(0, opts.difficulty.selected)):
		var fb_idx = max(0, DIFFICULTY_KEYS.find(FALLBACK_HOST_SCRIPT.MAX_DIFFICULTY))
		opts.difficulty.select(fb_idx)
		_forced_fb_diff = true
		need_update = true
	elif not use_fb and _fb_ui_active and _forced_fb_diff:
		# Native engine recovered: restore the player's saved native difficulty.
		opts.difficulty.select(max(0, DIFFICULTY_KEYS.find(str(prefs.difficulty))))
		_forced_fb_diff = false
		need_update = true
	_fb_ui_active = use_fb
	if need_update:
		var top = DIFFICULTY_KEYS[max(0, opts.difficulty.selected)] == "hustlebot"
		opts.mode.disabled = not top
		opts.mode.get_parent().get_child(0).modulate = Color(1, 1, 1, 1.0 if top else 0.5)
	_refresh_badges()


func _fill_panel():
	_forced_fb_diff = false
	for side in [1, 2]:
		var n = str(prefs["p%d" % side])
		panel_pick[side] = n if n in CHARS or n == RANDOM else CHARS[0]
		opts["fighters_%d" % side][panel_pick[side]].pressed = true
	opts.difficulty.select(max(0, DIFFICULTY_KEYS.find(str(prefs.difficulty))))
	opts.clock.select(1 if prefs.practice else 0)
	opts.mode.select(max(0, MODE_KEYS.find(str(prefs.mode))))
	_sync_difficulty_items(_using_fallback())
	var top = DIFFICULTY_KEYS[max(0, opts.difficulty.selected)] == "hustlebot"
	opts.mode.disabled = not top
	opts.mode.get_parent().get_child(0).modulate = Color(1, 1, 1, 1.0 if top else 0.5)
	opts.show_estimate.pressed = bool(prefs.show_estimate)
	_refresh_badges()


func _on_start_pressed():
	prefs.p1 = str(panel_pick[1])
	prefs.p2 = str(panel_pick[2])
	if not _forced_fb_diff:
		prefs.difficulty = DIFFICULTY_KEYS[max(0, opts.difficulty.selected)]
	prefs.mode = MODE_KEYS[max(0, opts.mode.selected)]
	prefs.practice = opts.clock.selected == 1
	prefs.show_estimate = opts.show_estimate.pressed
	_save_cfg()
	var main = get_tree().current_scene
	var env_why = WSBOT_SCRIPT.env_unsupported_reason()
	if env_why != "":
		# The panel's engine line already shows why (and Start is disabled); a notice would sit behind the panel.
		last_refusal = env_why
		refusals += 1
		return
	if not _active_host().can_start():
		return
	var why = online_reason(null, false)
	if why != "" or main == null or not main.has_method("_on_match_ready"):
		_close_panel(main)
		if why != "" and is_instance_valid(main) and main.has_method("_on_match_ready"):
			_notice(main, "HustleBot is off: " + why)
		return
	_close_menus()
	panel.hide()
	menu_hidden_by_panel = false
	_start(main)


# Launches the match through the game's own singleplayer Character Select flow, applying ranked rules
# and HustleBot's P2 style before emitting match_ready.
func _start(main):
	if starting or online_reason(null, false) != "":
		return
	var env_why = WSBOT_SCRIPT.env_unsupported_reason()
	if env_why != "":
		if is_instance_valid(main) and main.has_method("_on_match_ready"):
			_refused(main, env_why)
		return
	if not _active_host().can_start():
		if is_instance_valid(main) and main.has_method("_on_match_ready"):
			_notice(main, "HustleBot's engine is unavailable: " + engine_host.public_reason())
		return
	var rng = RandomNumberGenerator.new()
	rng.randomize()
	var pick = []
	for k in ["p1", "p2"]:
		var n = str(prefs[k])
		pick.append(CHARS[rng.randi() % CHARS.size()] if n == RANDOM or not n in CHARS else n)
	_load_p1_style()
	session = {
		"p1": pick[0],
		"p2": pick[1],
		"difficulty": str(prefs.difficulty),
		"mode": str(prefs.mode),
		"practice": prefs.practice,
		"show_estimate": bool(prefs.show_estimate),
	}
	starting = true
	start_cover.show()
	var ok = _start_co(main)
	if ok is GDScriptFunctionState:
		ok = yield(ok, "completed")
	start_cover.hide()
	starting = false
	if not bool(ok) and is_instance_valid(main) and get_tree().current_scene == main:
		var css = main.get_node_or_null("%CharacterSelect")
		if css != null:
			css.hide()
		var mm = main.get_node_or_null("UILayer/MainMenu")
		if mm != null and not _other_screen_open(main):
			mm.show()
			_reset_menu_button(main, false)


func _start_co(main):
	var before_game = main.get("game")
	main.ui_layer._on_singleplayer_pressed()
	var css = main.get_node_or_null("%CharacterSelect")
	var t0 = OS.get_ticks_msec()
	while is_instance_valid(css) and OS.get_ticks_msec() - t0 < 20000:
		if css.is_visible_in_tree() and bool(css.get("loaded_mods")) and _char_button(css, session.p1) != null:
			break
		yield(get_tree(), "idle_frame")
	if not is_instance_valid(css) or _char_button(css, session.p1) == null:
		_notice(main, "HustleBot: the character select didn't open")
		return false
	for k in [0, 1]:
		var want = [session.p1, session.p2][k]
		var b = _char_button(css, want)
		if b == null:
			return false
		css._on_button_pressed(b)
		for _i in range(3):
			yield(get_tree(), "idle_frame")
		# Support Character Codex Library's intermediate "Options... / Play!" prompt if installed.
		var pr = css.get("__tri_char_codex__options_prompt")
		if pr != null and is_instance_valid(pr) and pr.has_signal("play_pressed"):
			pr.emit_signal("play_pressed")
		var t1 = OS.get_ticks_msec()
		while is_instance_valid(css) and OS.get_ticks_msec() - t1 < 10000:
			var sc = css.get("selected_characters")
			if typeof(sc) == TYPE_DICTIONARY and sc.get(k + 1) != null and not bool(css.get("currentlyLoading")):
				break
			yield(get_tree(), "idle_frame")
	if not is_instance_valid(css):
		return false
	var sc = css.get("selected_characters")
	if typeof(sc) != TYPE_DICTIONARY or sc.get(1) == null or sc.get(2) == null:
		_notice(main, "HustleBot: the fighters couldn't be picked")
		return false
	var data = css.get_match_data().duplicate()
	# Reset every gameplay and clock rule on this match copy so prior Singleplayer rule tweaks
	# never leak into HustleBot matches (leaving the player's saved UI options untouched).
	for k in RANKED:
		var v = RANKED[k]
		match typeof(data.get(k)):
			TYPE_INT:
				v = int(v)
			TYPE_REAL:
				v = float(v)
			TYPE_STRING:
				v = str(v)
			TYPE_BOOL:
				v = bool(v)
		data[k] = v
	data["singleplayer"] = true
	var styles = data.get("selected_styles")
	styles = styles.duplicate() if typeof(styles) == TYPE_DICTIONARY else {}
	if not styles.has(1):
		styles[1] = null
	# P1: the style picked on our panel (or a fresh draw from the random list); HustleBot: its signature style.
	var p1 = _p1_match_style()
	if p1 != null:
		styles[1] = p1
	styles[2] = BOT_STYLE.build()
	data["selected_styles"] = styles
	if online_reason(null, false) != "" or get_tree().current_scene != main or not is_instance_valid(css) or not css.is_visible_in_tree():
		return false
	armed = true
	css.hide()
	css.emit_signal("match_ready", data)
	var t2 = OS.get_ticks_msec()
	while is_instance_valid(main) and get_tree().current_scene == main and OS.get_ticks_msec() - t2 < 5000:
		var g = main.get("game")
		if is_instance_valid(g) and g != before_game and g.game_started:
			break
		yield(get_tree(), "idle_frame")
	return true


func _char_button(css, name):
	var cont = css.get_node_or_null("%CharacterButtonContainer")
	if cont == null:
		return null
	for b in cont.get_children():
		if b is BaseButton and b.visible and (str(b.name) == name or (b.get("text") != null and str(b.text) == name)):
			return b
	return null


# --- in-match status bar and post-match menu ---------------------------------------------------------------

# 1.11 modals that cover the match; the status bar hides under them like it does under Pause.
const BAR_MODALS = ["%PausePanel", "%ReplayWindow", "%MissingCharConfirmDialog", "%OldVersionConfirmDialog",
		"%ModWarningWindow"]


func _bar_room(main):
	if panel.visible or start_cover.visible:
		return false
	return _hud_available(main)


func _hud_available(main):
	var ui_l = main.get("ui_layer")
	if ui_l != null and is_instance_valid(ui_l) and not ui_l.visible:
		return false
	for path in BAR_MODALS:
		var m = main.get_node_or_null(path)
		if m != null and m.is_visible_in_tree():
			return false
	return true


func _bar_frame(main, g):
	if not _bar_room(main):
		_bar("", "")
		return
	var right = bot.status_text()
	var show_est = bool(session.get("show_estimate", prefs.show_estimate))
	if show_est and bot.shown_win_est != null and is_instance_valid(g) and not g.game_finished:
		var pct = int(round(clamp(float(bot.shown_win_est) * 100.0, 0.0, 100.0)))
		var est_s = "est. %d%%" % pct
		right = (right + " | " + est_s) if right != "" else est_s
		# WsBot reveals the previous decision's estimate at the next turn.
		var turn = bot.turn - 1
		if turn > 0 and (plot.points.empty() or plot.points.back().x < turn):
			plot.points.append(Vector2(turn, pct / 100.0))
	_bar(_bot_label() + " vs you", right)


func _reset_results():
	session_game = 0
	match_over_seen = false
	graph_open = false
	if is_instance_valid(result_menu):
		result_menu.hide()
		result_menu.queue_free()
	result_menu = null
	plot.hide()
	plot.points.clear()
	plot.cursor = -1


func _toggle_graph(button):
	graph_open = not graph_open
	button.text = "Hide graph" if graph_open else "Win graph"


func _end_frame(main, g):
	_bar("", "")
	if session_game == 0 or not is_instance_valid(g):
		return
	var playback = ReplayManager.playback and ReplayManager.replaying_ingame
	var original = g.get_instance_id() == session_game
	if online_reason(main, false) != "" or (not original and not playback):
		_reset_results()
		return
	if not match_over_seen:
		if not original or playback or not g.game_finished or bot == null:
			return
		var reason = str(bot.result.get("why", ""))
		if reason != "finished" and not reason.begins_with("forfeit"):
			return
		match_over_seen = true
		var saved = _autosave_replay(main, g)
		plot.cursor = plot.points.size() - 1
		plot.update()
		_make_result_menu(main, saved == true)
	if is_instance_valid(result_menu):
		result_menu.visible = _hud_available(main) and not panel.visible and not start_cover.visible
		plot.visible = result_menu.visible and graph_open


# Vanilla Singleplayer skips replay autosave (game.gd only autosaves multiplayer/spectated matches).
# Save each completed HustleBot match once into user://replay/autosave/ just like online matches.
func _autosave_replay(main, g):
	if not main.get("singleplayer") or online_reason(main, true) != "":
		return
	var rm = get_node_or_null("/root/ReplayManager")
	if rm == null or not rm.has_method("save_replay_mp"):
		return
	if rm.get("playback") or rm.get("replaying_ingame") or g.get("is_in_replay"):
		return
	var md = main.get("match_data")
	if typeof(md) != TYPE_DICTIONARY or not md.has("selected_characters"):
		return
	var i = DIFFICULTY_KEYS.find(_difficulty())
	var p2_tag = "HustleBot" if i <= 0 else "HustleBot-" + DIFFICULTY_NAMES[i]
	if session.get("practice", false):
		p2_tag += "-Practice"
	# save_replay_mp returns void. Only confirm a file that actually exists.
	var path = ""
	if rm.has_method("generate_mp_replay_name"):
		path = "user://replay/autosave/" + rm.generate_mp_replay_name("You", p2_tag) + ".replay"
	rm.save_replay_mp(md, "You", p2_tag)
	return path != "" and File.new().file_exists(path)


func _difficulty():
	var d = str(session.get("difficulty", prefs.difficulty))
	return d if d in DIFFICULTY_KEYS else "hustlebot"


# "HustleBot" at full strength, "HustleBot (Casual)" etc. below it, so screenshots show the tier played.
func _bot_label():
	var i = DIFFICULTY_KEYS.find(_difficulty())
	return "HustleBot" if i <= 0 else "HustleBot (%s)" % DIFFICULTY_NAMES[i]


func _bar(l, r):
	if status_l.text != l:
		status_l.text = l
	if status_r.text != r:
		status_r.text = r


func _on_rematch_pressed():
	_reset_results()
	rematch = true
	Global.reload()


func _on_main_menu_pressed():
	_reset_results()
	session = {}
	Global.reload()


# --- notices ------------------------------------------------------------------------------------------------------

func _notice(main, text, duration_ms = 8000):
	if not is_instance_valid(notice) or notice.get_parent() == null:
		notice = _make_label(main, "HustleBotNotice")
	if notice == null:
		return
	notice.anchor_left = 0.5
	notice.anchor_right = 0.5
	notice.anchor_top = 1.0
	notice.anchor_bottom = 1.0
	# In a match the game's BottomBar (both action panels) fills the bottom 156 px, so sit just above it there.
	var bottom = -160 if is_instance_valid(main.get("game")) else -68
	notice.margin_top = bottom - 56
	notice.margin_bottom = bottom
	notice.margin_left = -240
	notice.margin_right = 240
	notice.autowrap = true
	notice.grow_vertical = Control.GROW_DIRECTION_BEGIN
	notice.align = Label.ALIGN_CENTER
	notice.valign = Label.VALIGN_BOTTOM
	notice.text = text
	notice.visible = true
	notice_until = OS.get_ticks_msec() + duration_ms if duration_ms > 0 else 0


func _make_label(main, name):
	var layer = main.get_node_or_null("UILayer")
	if layer == null:
		return null
	var l = Label.new()
	l.name = name
	var hud = main.get_node_or_null("HudLayer/HudLayer")
	if hud != null and hud.theme != null:
		l.theme = hud.theme
	l.mouse_filter = Control.MOUSE_FILTER_IGNORE
	l.modulate = Color(1, 1, 1, 0.85)
	layer.add_child(l)
	return l
