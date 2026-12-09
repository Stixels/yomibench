extends Node
# Godot 3.5 — HustleBot player controller (/root/HustleBot, attached by ModMain.gd).
# Adds "Singleplayer (HustleBot)" to the main menu right under Singleplayer, with a settings panel
# (your fighter, HustleBot's fighter, Difficulty, Bot mode, win estimate) and Start. Every match uses
# the ranked rules and ranked chess clock. Launches via the game's own singleplayer setup flow, and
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
	"show_estimate": false,
}
var session = {}
var armed = false            # true while waiting for our panel-launched singleplayer match
var starting = false         # true while stepping through Character Select
var rematch = false
var reopen_panel = false
var menu_hidden_by_panel = false
var card_hid_by_pause = false
var ui = null
var panel = null
var start_cover = null
var opts = {}
var status_l = null
var status_r = null
var card = null
var card_at = 0
var match_over_seen = false
var session_game = 0
var _fb_ui_active = false
var _forced_fb_diff = false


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
		prefs.show_estimate = bool(prefs.show_estimate)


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
		card.hide()
		card_hid_by_pause = false
		menu_hidden_by_panel = false
		if not starting:
			start_cover.hide()
			panel.hide()
			armed = false
			if not rematch:
				session = {}
		match_over_seen = false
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
	match_over_seen = false
	session_game = g.get_instance_id()
	bot.begin_match(main, [false, true])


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
		var env_why = WSBOT_SCRIPT.env_unsupported_reason()
		var et = ""
		var use_fb = _using_fallback()
		_sync_difficulty_items(use_fb)
		var host = _active_host()
		var can_play = env_why == "" and host.can_start()
		if env_why != "":
			et = "HustleBot is off: " + env_why
		elif use_fb:
			if fallback_host.state == FALLBACK_HOST_SCRIPT.STATE_OFF:
				fallback_host.ensure_started()
			et = fallback_host.status_text()
			if engine_host.fail_code == ENGINE_HOST_SCRIPT.FAIL_BLOCKED:
				et += "\n" + engine_host.panel_reason()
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
	elif reopen_panel and single.is_visible_in_tree() and not starting:
		reopen_panel = false
		_open_panel(main)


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
	if WSBOT_SCRIPT.env_unsupported_reason() == "":
		engine_host.retry_if_blocked()
		engine_host.ensure_started()
	_fill_panel()
	panel.show()
	opts.start.grab_focus()


func _close_panel(main = null):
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
	# Settings panel (centered on 640x360; tooltips kept compact so none clip).
	panel = PanelContainer.new()
	if theme:
		panel.theme = theme
	panel.rect_position = Vector2(185, 68)
	panel.rect_min_size = Vector2(270, 0)
	ui.add_child(panel)
	var box = VBoxContainer.new()
	panel.add_child(box)
	var title = Label.new()
	title.text = "You vs HustleBot"
	title.align = Label.ALIGN_CENTER
	box.add_child(title)
	opts["p1"] = _row(box, "You:", CHARS + [RANDOM], "Your fighter (or Random).")
	opts["p2"] = _row(box, "HustleBot:", CHARS + [RANDOM], "HustleBot's fighter (or Random).")
	opts["difficulty"] = _row(box, "Difficulty:", DIFFICULTY_NAMES,
		"HustleBot: full strength.\nHard down to Beginner: each\nstep is gentler and faster.")
	opts.difficulty.connect("item_selected", self, "_on_difficulty_selected")
	opts["mode"] = _row(box, "Bot mode:", MODE_NAMES,
		"Full: thinks while you decide\n(up to 4 threads).\nLight: 1 thread, low CPU.\nLower tiers always run light.")
	opts["show_estimate"] = CheckBox.new()
	opts.show_estimate.text = "Show bot's win estimate"
	opts.show_estimate.hint_tooltip = "Shows HustleBot's win chance\n(est. NN%) on the status bar."
	box.add_child(opts.show_estimate)
	var rules = Label.new()
	rules.text = "Ranked rules and clock, sadness on"
	rules.hint_tooltip = "Stage 600, ceiling 500, 3,000\nticks, 1.5 meter, sadness on.\n15-min chess clock, 15 s floor."
	rules.mouse_filter = Control.MOUSE_FILTER_PASS
	rules.align = Label.ALIGN_CENTER
	rules.modulate = Color(1, 1, 1, 0.7)
	box.add_child(rules)
	opts["engine"] = Label.new()
	opts.engine.align = Label.ALIGN_CENTER
	opts.engine.modulate = Color(1, 1, 1, 0.7)
	opts.engine.autowrap = true
	opts.engine.rect_min_size = Vector2(250, 0)
	box.add_child(opts.engine)
	var row = HBoxContainer.new()
	row.alignment = BoxContainer.ALIGN_CENTER
	row.add_constant_override("separation", 10)
	box.add_child(row)
	opts["start"] = Button.new()
	opts.start.text = "Start"
	opts.start.rect_min_size = Vector2(76, 0)
	opts.start.connect("pressed", self, "_on_start_pressed")
	row.add_child(opts.start)
	opts["back"] = Button.new()
	opts.back.text = "Back"
	opts.back.rect_min_size = Vector2(76, 0)
	opts.back.connect("pressed", self, "_on_back_pressed")
	row.add_child(opts.back)
	panel.hide()
	# Status bar: bottom row by default; _place_bar() moves it to the top-center strip when 1.11's OptionsBar is open.
	status_l = Label.new()
	status_r = Label.new()
	_place_bar(false, -1.0)
	for l in [status_l, status_r]:
		l.clip_text = true
		l.mouse_filter = Control.MOUSE_FILTER_IGNORE
		if theme:
			l.theme = theme
		ui.add_child(l)
	# Post-match result card.
	card = PanelContainer.new()
	if theme:
		card.theme = theme
	card.rect_position = Vector2(140, 214)
	card.rect_min_size = Vector2(360, 0)
	ui.add_child(card)
	var cbox = VBoxContainer.new()
	card.add_child(cbox)
	opts["card_title"] = Label.new()
	opts.card_title.align = Label.ALIGN_CENTER
	cbox.add_child(opts.card_title)
	var crow = HBoxContainer.new()
	crow.alignment = BoxContainer.ALIGN_CENTER
	crow.add_constant_override("separation", 8)
	cbox.add_child(crow)
	opts["rematch"] = Button.new()
	opts.rematch.text = "Rematch"
	opts.rematch.connect("pressed", self, "_on_rematch_pressed")
	crow.add_child(opts.rematch)
	opts["change_settings"] = Button.new()
	opts.change_settings.text = "Change settings"
	opts.change_settings.hint_tooltip = "Return to HustleBot's settings\npanel."
	opts.change_settings.connect("pressed", self, "_on_change_settings_pressed")
	crow.add_child(opts.change_settings)
	var menu_btn = Button.new()
	menu_btn.text = "Main menu"
	menu_btn.connect("pressed", self, "_on_main_menu_pressed")
	crow.add_child(menu_btn)
	var hide_btn = Button.new()
	hide_btn.text = "Hide"
	hide_btn.hint_tooltip = "Hide this to watch the replay.\nEscape still opens Pause."
	hide_btn.connect("pressed", card, "hide")
	crow.add_child(hide_btn)
	card.hide()


func _row(box, text, items, tip):
	var row = HBoxContainer.new()
	box.add_child(row)
	var l = Label.new()
	l.text = text
	l.rect_min_size = Vector2(96, 0)
	row.add_child(l)
	var o = OptionButton.new()
	o.hint_tooltip = tip
	o.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for i in items:
		o.add_item(i)
	row.add_child(o)
	return o


# Bot mode only changes the HustleBot tier, so grey it out (choice kept) for the lower tiers.
func _on_difficulty_selected(idx):
	_forced_fb_diff = false
	var top = DIFFICULTY_KEYS[max(0, idx)] == "hustlebot"
	opts.mode.disabled = not top
	opts.mode.get_parent().get_child(0).modulate = Color(1, 1, 1, 1.0 if top else 0.5)


func _sync_difficulty_items(use_fb):
	if not opts.has("difficulty"):
		return
	var need_update = false
	for i in range(DIFFICULTY_KEYS.size()):
		var dis = use_fb and not (DIFFICULTY_KEYS[i] in FALLBACK_HOST_SCRIPT.ALLOWED_DIFFICULTIES)
		if opts.difficulty.is_item_disabled(i) != dis:
			opts.difficulty.set_item_disabled(i, dis)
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


func _fill_panel():
	_forced_fb_diff = false
	opts.p1.select(max(0, (CHARS + [RANDOM]).find(str(prefs.p1))))
	opts.p2.select(max(0, (CHARS + [RANDOM]).find(str(prefs.p2))))
	opts.difficulty.select(max(0, DIFFICULTY_KEYS.find(str(prefs.difficulty))))
	opts.mode.select(max(0, MODE_KEYS.find(str(prefs.mode))))
	_sync_difficulty_items(_using_fallback())
	var top = DIFFICULTY_KEYS[max(0, opts.difficulty.selected)] == "hustlebot"
	opts.mode.disabled = not top
	opts.mode.get_parent().get_child(0).modulate = Color(1, 1, 1, 1.0 if top else 0.5)
	opts.show_estimate.pressed = bool(prefs.show_estimate)


func _on_start_pressed():
	var names = CHARS + [RANDOM]
	prefs.p1 = names[max(0, opts.p1.selected)]
	prefs.p2 = names[max(0, opts.p2.selected)]
	if not _forced_fb_diff:
		prefs.difficulty = DIFFICULTY_KEYS[max(0, opts.difficulty.selected)]
	prefs.mode = MODE_KEYS[max(0, opts.mode.selected)]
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
	session = {
		"p1": pick[0],
		"p2": pick[1],
		"difficulty": str(prefs.difficulty),
		"mode": str(prefs.mode),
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
	if typeof(styles) != TYPE_DICTIONARY:
		styles = {1: null}
	else:
		styles = styles.duplicate()
		if not styles.has(1):
			styles[1] = null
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


# --- in-match status bar and post-match result card ---------------------------------------------------------------

# 640x360 UI. Bottom row: split around the 1.10 bottom-center "^" button. Top row (1.11, OptionsBar open along the
# bottom): the empty strip above the health bars, split 24 px either side of the centre, clear of both fighter names.
const BAR_BOTTOM_L = Rect2(4, 346, 300, 12)
const BAR_BOTTOM_R = Rect2(336, 346, 300, 12)
const BAR_TOP_L = Rect2(112, 4, 196, 12)
const BAR_TOP_R = Rect2(332, 4, 196, 12)
# 1.11 modals that cover the match; the status bar hides under them like it does under Pause.
const BAR_MODALS = ["%PausePanel", "%ReplayWindow", "%MissingCharConfirmDialog", "%OldVersionConfirmDialog",
		"%ModWarningWindow"]
var bar_key = ""


func _bar_room(main):
	if panel.visible or card.visible or start_cover.visible:
		return false
	var ui_l = main.get("ui_layer")
	if ui_l != null and is_instance_valid(ui_l) and not ui_l.visible:
		return false
	for path in BAR_MODALS:
		var m = main.get_node_or_null(path)
		if m != null and m.is_visible_in_tree():
			return false
	return true


# True while 1.11's OptionsBar shows its buttons along the bottom row. Collapsed, only BottomCollapseButton is left.
func _options_bar_open(main):
	var ob = main.get_node_or_null("%OptionsBar")
	if ob == null or not ob.is_visible_in_tree():
		return false
	for c in ob.get_children():
		if c is Control and c.visible and str(c.name) != "BottomCollapseButton":
			return true
	return false


# Left edge of a visible collapsed-bar button on the bottom row, so the right label ends before it; -1 if none.
func _bottom_obstacle_x(main):
	var cb = main.get_node_or_null("%BottomCollapseButton")
	if cb == null or not cb.is_visible_in_tree():
		return -1.0
	var r = cb.get_global_rect()
	if r.end.y < BAR_BOTTOM_R.position.y or r.position.x > BAR_BOTTOM_R.end.x or r.end.x < BAR_BOTTOM_R.position.x:
		return -1.0
	return r.position.x


func _place_bar(top, avoid_x):
	var key = "%s:%d" % [str(top), int(avoid_x)]
	if key == bar_key:
		return
	bar_key = key
	var rl = BAR_TOP_L if top else BAR_BOTTOM_L
	var rr = BAR_TOP_R if top else BAR_BOTTOM_R
	if not top and avoid_x >= 0.0:
		rr.size.x = clamp(avoid_x - 4.0 - rr.position.x, 0.0, rr.size.x)
	status_l.rect_position = rl.position
	status_l.rect_size = rl.size
	status_r.rect_position = rr.position
	status_r.rect_size = rr.size
	# Top row: both halves hug the centre gap; bottom row: each half hugs its screen edge.
	status_l.align = Label.ALIGN_RIGHT if top else Label.ALIGN_LEFT
	status_r.align = Label.ALIGN_LEFT if top else Label.ALIGN_RIGHT


func _bar_frame(main, g):
	if not _bar_room(main):
		_bar("", "")
		return
	var top = _options_bar_open(main)
	_place_bar(top, -1.0 if top else _bottom_obstacle_x(main))
	var right = bot.status_text()
	var show_est = bool(session.get("show_estimate", prefs.show_estimate))
	if show_est and bot.shown_win_est != null and is_instance_valid(g) and not g.game_finished:
		var pct = int(round(clamp(float(bot.shown_win_est) * 100.0, 0.0, 100.0)))
		var est_s = "est. %d%%" % pct
		right = (right + " | " + est_s) if right != "" else est_s
	_bar(_bot_label() + " vs you", right)


func _end_frame(main, g):
	_bar("", "")
	var pp = main.get_node_or_null("%PausePanel")
	var pause_open = pp != null and pp.is_visible_in_tree()
	if pause_open and card.visible:
		card.hide()
		card_hid_by_pause = true
	elif not pause_open and card_hid_by_pause:
		card_hid_by_pause = false
		card.show()
	if session.empty() or not is_instance_valid(g) or not g.game_finished or g.get_instance_id() != session_game:
		return
	if not match_over_seen:
		match_over_seen = true
		card_at = OS.get_ticks_msec() + 1500
	if card_at > 0 and OS.get_ticks_msec() >= card_at:
		card_at = 0
		if not pause_open:
			opts.card_title.text = _bot_label() + " vs you"
			card.show()
			opts.rematch.grab_focus()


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
	card.hide()
	card_hid_by_pause = false
	rematch = true
	Global.reload()


func _on_change_settings_pressed():
	card.hide()
	card_hid_by_pause = false
	session = {}
	reopen_panel = true
	Global.reload()


func _on_main_menu_pressed():
	card.hide()
	card_hid_by_pause = false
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
