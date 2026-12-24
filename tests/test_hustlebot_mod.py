"""Static invariants for the public HustleBot Workshop mod front-end (mod/HustleBot/)."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "mod" / "HustleBot"

EXPECTED_FILES = {
    "_metadata",
    "ModMain.gd",
    "BotPlay.gd",
    "BotStyle.gd",
    "EngineHost.gd",
    "WsBot.gd",
    "README.txt",
    "LICENSE-HustleBot.txt",
    "NOTICE-engine.txt",
    "fallback/Candidates.gd",
    "fallback/CoGen.gd",
    "fallback/FallbackHost.gd",
    "fallback/Features.gd",
    "fallback/Legality.gd",
    "fallback/LoopGuard.gd",
    "fallback/MoveNet.gd",
    "fallback/MoveSearch.gd",
    "fallback/Nash.gd",
    "fallback/Nn.gd",
    "fallback/PyCompat.gd",
    "fallback/Shadow.gd",
    "fallback/TableModel.gd",
    "fallback/ValueNet.gd",
    "fallback/YomiMatch.gd",
    "fallback/candidate_rules_v5.json",
}


def test_mod_contains_only_expected_frontend_files():
    actual = {
        p.relative_to(MOD).as_posix()
        for p in MOD.rglob("*")
        if p.is_file()
        and not p.relative_to(MOD).as_posix().startswith("engine/")
        and not p.relative_to(MOD).as_posix().startswith("fallback/weights/")
    }
    assert actual == EXPECTED_FILES


def test_metadata_is_client_side_and_release_clean():
    meta = json.loads((MOD / "_metadata").read_text(encoding="utf-8"))
    assert meta["id"] == "hustlebot"
    assert meta["name"] == "HustleBot"
    assert meta["client_side"] is True
    assert meta["overwrites"] is False
    assert meta["version"] == "0.6.1"
    assert re.match(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$", meta["version"])
    assert "test" not in meta["version"].lower()
    assert "TEST BUILD" not in meta["description"]


def test_engine_host_sends_mod_version_in_hello_front():
    host = (MOD / "EngineHost.gd").read_text(encoding="utf-8")
    assert 'const META_PATH = "res://HustleBot/_metadata"' in host
    assert "func _mod_version():" in host
    assert '"front": front_id' in host


def test_engine_host_passes_token_via_env_not_cli_and_fallback_locks_p2():
    host = (MOD / "EngineHost.gd").read_text(encoding="utf-8")
    assert 'man.get("token_env", "")' in host
    assert "if not OS.set_environment(tok_env, token):" in host
    assert "OS.has_environment(tok_env)" in host
    assert 'OS.set_environment(tok_env, prev_val if had_prev else "")' in host
    assert host.index("if not OS.set_environment(tok_env, token):") < host.index("pid = OS.execute(exe, args, false)")

    fb = (MOD / "fallback" / "FallbackHost.gd").read_text(encoding="utf-8")
    assert "WSBOT_SCRIPT.refuse_reason(" in fb
    assert "bool(req_seats[0]) or not bool(req_seats[1])" in fb
    assert "func _has_all_keys(want, got):" in fb
    assert "if not _has_all_keys(actual, snap):" in fb
    assert "if _show_estimate and win_est != null:" in fb


def test_mod_main_does_not_extend_game_scripts():
    text = (MOD / "ModMain.gd").read_text(encoding="utf-8")
    assert "installScriptExtension" not in text
    assert "BotPlay.gd" in text


def test_process_and_network_apis_confined_to_engine_host_localhost():
    for gd in sorted(MOD.rglob("*.gd")):
        text = gd.read_text(encoding="utf-8")
        for forbidden in ("HTTPRequest", "HTTPClient", "PacketPeerUDP", "WebSocketClient"):
            assert forbidden not in text, f"{gd.name} must not use {forbidden}"
        if gd.name != "EngineHost.gd":
            for api in ("OS.execute", "OS.kill", "StreamPeerTCP"):
                assert api not in text, f"{gd.name} must not call {api}"
    host = (MOD / "EngineHost.gd").read_text(encoding="utf-8")
    connects = re.findall(r'connect_to_host\(\s*"([^"]+)"', host)
    assert connects == ["127.0.0.1"]


def test_offline_guards_legality_and_wire_snapshot_intact():
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    assert "static func refuse_reason(" in wsbot
    assert "static func snapshot(g):" in wsbot
    assert '"vx": str(vel.x)' in wsbot and '"vy": str(vel.y)' in wsbot
    assert '"kind": o.filename.get_file().get_basename()' in wsbot
    assert "st.is_usable()" in wsbot
    assert wsbot.count("_may_submit()") >= 3  # definition + _submit + _timed_out

    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert botplay.count("const ENGINE_DEV = false") == 1
    assert "css.get_match_data().duplicate()" in botplay
    for rule_key in (
        "gravity_enabled",
        "infinite_resources",
        "clashing_enabled",
        "one_hit_ko",
        "turbo_mode",
        "p2_dummy",
        "stage_width",
        "timer_mode",
    ):
        assert f'"{rule_key}"' in botplay, f"RANKED must reset {rule_key}"
    assert "func _stop_detail(why):" in botplay
    assert "lost sync with the game" in botplay
    assert "(including skin/UI mods)" in botplay
    assert "match settings didn't match ranked" in botplay
    assert 'bot.engine_cpu_mode = ("full" if full else "light")' in botplay
    assert "WSBOT_SCRIPT.env_unsupported_reason()" in botplay
    assert "notice.autowrap = true" in botplay
    # Engine-stop notices persist (duration_ms = 0), grow upward away from action panels,
    # and don't clip normal stop details at 48 chars.
    assert "notice_until > 0 and OS.get_ticks_msec() > notice_until" in botplay
    assert "notice.grow_vertical = Control.GROW_DIRECTION_BEGIN" in botplay
    assert 'w.begins_with("modded move: ")' in botplay
    assert "w.substr(0, 45)" not in botplay
    assert 'bot.connect("match_notice", self, "_on_match_notice")' in botplay
    assert "func _maybe_mod_conflict():" in botplay
    # In a match the notice sits above the game's 156 px BottomBar (action panels), not over it.
    assert 'var bottom = -160 if is_instance_valid(main.get("game")) else -68' in botplay
    assert "static func env_unsupported_reason():" in wsbot
    assert 'const GAME_VERSION = "1.11.x"' in wsbot
    assert 'const GAME_VERSION_MINOR = "1.11"' in wsbot
    assert "static func version_supported(ver):" in wsbot
    assert 'base.ends_with("-steam")' in wsbot
    assert "patch.is_valid_integer()" in wsbot
    assert "static func _base_game_version(ver):" in wsbot
    assert "static func _split_folders(raw):" in wsbot
    assert "static func _zip_path_replaces_vanilla(ml, zip_path):" in wsbot
    assert "static func _zip_replaces_vanilla(ml, meta):" in wsbot
    assert "if entries == null or entries.empty():" in wsbot
    assert '"hustlebot_zip_vanilla_cache"' in wsbot
    assert '"hustlebot_mod_folder_cache"' in wsbot
    assert '"_modZipFiles"' in wsbot
    assert "const VANILLA_ROOT_DIRS =" in wsbot
    assert "const VANILLA_ROOT_EXTS =" in wsbot
    assert '".remap"' in wsbot and '".import"' in wsbot
    assert "const IMPORT_MEDIA_EXTS =" in wsbot
    assert "static func _mod_folders(ml, m):" in wsbot
    assert 'want_author = str(meta.get("author", ""))' in wsbot
    assert '"normal_folders"' in wsbot
    assert 'ml._readMetadata(mod_folder + "/_metadata")' in wsbot
    for guard_field in (
        "relay_spectating",
        "relay_spectate_pending",
        "relay_room_code",
        "lan_room_active",
        "multiplayer_client",
        "pending_start",
        "match_live",
        "relay_replay_challenge_pending",
        "replay_challenge",
        "inactive_mods",
    ):
        assert f'"{guard_field}"' in wsbot, f"WsBot.gd must guard {guard_field}"
    for screen_path in (
        "UILayer/FileManagerInterace",
        "UILayer/Window",
        "UILayer/ModLoaderCredits",
        "UILayer/ModOptionsWindow",
        "UILayer/OnlineWarningScreen",
        "UILayer/WorkshopMenu",
        "UILayer/ModWarningWindow",
        "UILayer/NagWindow",
        "UILayer/MissingCharConfirmDialog",
        "UILayer/OldVersionConfirmDialog",
        "UILayer/ModIOLayer",
        "UILayer/ModIOAuthLayer",
    ):
        assert f'"{screen_path}"' in botplay, f"BotPlay._other_screen_open must check {screen_path}"
    assert "or starting or _other_screen_open(main):" in botplay
    host = (MOD / "EngineHost.gd").read_text(encoding="utf-8")
    assert 'const GAME_VERSION = "1.11.0"' in host
    assert 'r.get("game_version", "")' in host
    assert "FAIL_GAME_VERSION" in host
    assert "static func has_other_active_mods():" in wsbot
    assert "static func state_mod_name(st):" in wsbot
    assert "func _scan_modded_states():" in wsbot
    assert "func _hide_modded_buttons():" in wsbot
    assert 'const VANILLA_SCRIPT_PREFIX = "res://characters/"' in wsbot
    assert '"ContinueAuto"' in wsbot
    assert "phase == PHASE_PLAYING and qa !=" in wsbot
    # ActionButton extends Control (no .disabled property; use visible or get_disabled/set_disabled).
    assert "b.disabled" not in wsbot
    assert 'r.get("states")' in wsbot
    assert 'r.get("stop")' in wsbot
    assert 'signal match_notice(text)' in wsbot
    # Guard against Godot 4-only string methods in Godot 3.5 scripts.
    for gd in sorted(MOD.rglob("*.gd")):
        txt = gd.read_text(encoding="utf-8")
        assert ".rfind(" not in txt, f"{gd.name} uses Godot 4 .rfind(); use .find_last()"
        assert not re.search(r'"[^"]*"\.join\(', txt), f"{gd.name} uses Godot 4 String.join(); use PoolStringArray().join()"
    assert 'ui.get_node("%P1TurnTimer' not in wsbot
    assert 'ui.get_node("%P2TurnTimer' not in wsbot
    # Fast lock-in hardening: Spacebar debounce and Frame-1/Auto timer guard.
    assert "const LOCKIN_DEBOUNCE_S = 0.25" in wsbot
    assert "process_priority = 1" in wsbot
    assert "func _sync_human_lockin_shortcut():" in wsbot
    assert "human_shortcut_saved" in wsbot
    assert "_turn_timer(id).paused = locked" in wsbot
    assert "elif lockin_tick[s] == decision_tick:" in wsbot
    # Keep panel tooltips compact (<= 4 lines, <= 33 chars/line) so none clip on 640x360.
    for tip in re.findall(r'hint_tooltip\s*=\s*"((?:\\.|[^"\\])*)"', botplay):
        lines = tip.replace("\\n", "\n").splitlines()
        assert len(lines) <= 4 and all(len(ln) <= 33 for ln in lines), lines
    for tip in re.findall(r'_row\([^\n]*,\s*\n?\s*"((?:\\.|[^"\\])*)"\)', botplay):
        lines = tip.replace("\\n", "\n").splitlines()
        assert len(lines) <= 4 and all(len(ln) <= 33 for ln in lines), lines


def test_status_keeps_thinking_until_the_bot_has_a_pick():
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    status = _gd_func_body(wsbot, "func status_text():")
    assert 'return "HustleBot: locked in"' in status
    assert status.rstrip().endswith('return "HustleBot: thinking..."')
    assert "finishing" not in status
    assert "OS.get_ticks" not in status


def test_practice_is_opt_in_and_only_pauses_the_human_clock():
    panel = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    bot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    assert '"practice": false' in panel
    assert "typeof(prefs.practice) == TYPE_BOOL" in panel
    assert "prefs.practice = opts.clock.selected == 1" in panel
    assert '"practice": prefs.practice' in panel
    assert 'bot.begin_match(main, [false, true], bool(session.get("practice", false)))' in panel
    assert 'p2_tag += "-Practice"' in panel
    # The engine must receive the same ranked settings in both modes.
    assert '"timer_mode": "chess"' in panel
    assert "return human_untimed and not seats[id - 1]" in bot
    assert "label.visible = not _untimed(id)" in bot
    assert "var locked = _untimed(id) or lockin_tick[id - 1] == decision_tick" in bot
    timeout = bot.split("func _on_clock_timeout(id):", 1)[1].split("func ", 1)[0]
    assert timeout.index("_untimed(id)") < timeout.index("_timed_out(id)")


def test_authored_docs_have_no_draft_or_internal_wording():
    readme = (MOD / "README.txt").read_text(encoding="utf-8")
    assert "No record of your games is kept." in readme
    root_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "two generations behind" not in root_readme.lower()
    # Antivirus guidance names only the engine folder, never the whole user://hustlebot/ folder.
    for p in (MOD / "README.txt", MOD / "EngineHost.gd", ROOT / "docs" / "PLAYING.md"):
        text = p.read_text(encoding="utf-8").replace("\\\\", "\\")
        assert "YourOnlyMoveIsHUSTLE\\hustlebot\\engine\\" in text, p.name
        assert not re.search(r"YourOnlyMoveIsHUSTLE\\hustlebot\\(?!engine\\)", text), p.name
    for p in sorted(MOD.iterdir()):
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        assert "TEST BUILD" not in text, p.name
        assert not re.search(r"\b(?:rust|simulator)\b|port of the game", text, re.IGNORECASE), p.name
        assert not re.search(r"owner\s+\d{1,2}/\d{1,2}", text, re.IGNORECASE), p.name


def _gd_list(text: str, name: str) -> list[str]:
    m = re.search(rf"^const {name} = \[([^\]]*)\]", text, re.MULTILINE)
    assert m, name
    return re.findall(r'"([^"]*)"', m.group(1))


def test_difficulty_ladder_panel_wire_and_labels():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    keys = _gd_list(botplay, "DIFFICULTY_KEYS")
    names = _gd_list(botplay, "DIFFICULTY_NAMES")
    assert keys == ["hustlebot", "hard", "intermediate", "casual", "beginner"]
    assert names == ["HustleBot", "Hard", "Intermediate", "Casual", "Beginner"]
    # The deterministic "Strongest move" style is gone; old cfg "style" keys are dropped on save.
    assert "STYLE_KEYS" not in botplay and "Strongest move" not in botplay and "Bot style" not in botplay
    assert '"difficulty": "hustlebot",' in botplay
    assert 'c.erase_section_key("menu", "style")' in botplay
    assert '_row(box, "Difficulty:", DIFFICULTY_NAMES,' in botplay
    assert botplay.index('"Difficulty:"') < botplay.index('"Bot mode:"')
    # Bot mode (Full/Light) only drives the HustleBot tier: lower tiers never ponder or count down.
    assert 'var full = difficulty == "hustlebot" and mode != "light"' in botplay
    assert "bot.engine_use_think_time = full" in botplay
    assert "bot.engine_difficulty = difficulty" in botplay
    assert "opts.mode.disabled = not top" in botplay
    # Status bar names the tier; the top tier keeps the plain "HustleBot" label.
    assert '_bar(_bot_label() + " vs you", right)' in botplay
    assert 'return "HustleBot" if i <= 0 else "HustleBot (%s)" % DIFFICULTY_NAMES[i]' in botplay
    longest = max(len(f"HustleBot ({n}) vs you") for n in names[1:])
    assert longest <= 32  # status-bar half is 196 px on the 640x360 UI (31 chars measured 156 px)
    # Wire: match_start carries the difficulty; style stays "unpredictable" for older engines.
    assert 'var engine_difficulty = "hustlebot"' in wsbot
    assert '"difficulty": engine_difficulty,' in wsbot
    assert '"style": "unpredictable",' in wsbot
    assert "engine_style" not in wsbot


def test_status_bar_sits_in_fixed_top_strip():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    # One fixed place: the empty strip above the health bars at y=4, a 24 px centre gap, clear of the fighter names
    # (P1 name text ends near x=101, P2's starts near x=537 at 640x360). Never the bottom row, where 1.11's options
    # bar sits by default.
    assert "status_l.rect_position = Vector2(112, 4)" in botplay
    assert "status_l.rect_size = Vector2(196, 12)" in botplay
    assert "status_l.align = Label.ALIGN_RIGHT" in botplay
    assert "status_r.rect_position = Vector2(332, 4)" in botplay
    assert "status_r.rect_size = Vector2(196, 12)" in botplay
    assert "status_r.align" not in botplay
    assert "346" not in botplay and "_place_bar" not in botplay and "OptionsBar" not in botplay
    # Measured in Steam 1.11.0 at 640x360 the worst-case strings are 156 px / 146 px wide, inside 196 px.
    # Still hidden under the HustleBot panel/start cover, Pause and 1.11 modals, and with the HUD hidden.
    assert "if panel.visible or start_cover.visible:" in botplay
    assert "if ui_l != null and is_instance_valid(ui_l) and not ui_l.visible:" in botplay
    for modal in ("%PausePanel", "%ReplayWindow", "%MissingCharConfirmDialog", "%OldVersionConfirmDialog",
                  "%ModWarningWindow"):
        assert f'"{modal}"' in botplay
    for p in (MOD / "README.txt", ROOT / "docs" / "PLAYING.md"):
        assert "bottom bar" not in p.read_text(encoding="utf-8"), p.name
    assert "on the status bar." in botplay


def test_docs_describe_difficulty_not_bot_style():
    for p in (MOD / "README.txt", ROOT / "docs" / "PLAYING.md"):
        text = p.read_text(encoding="utf-8")
        assert "Bot style" not in text and "Strongest move" not in text, p.name
        for n in ("HustleBot", "Hard", "Intermediate", "Casual", "Beginner"):
            assert n in text, (p.name, n)


def test_builtin_fallback_host_and_wiring():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    fb_host = (MOD / "fallback" / "FallbackHost.gd").read_text(encoding="utf-8")
    search = (MOD / "fallback" / "MoveSearch.gd").read_text(encoding="utf-8")
    guard = (MOD / "fallback" / "LoopGuard.gd").read_text(encoding="utf-8")
    ym = (MOD / "fallback" / "YomiMatch.gd").read_text(encoding="utf-8")

    # BotPlay wires FallbackHost only when EngineHost cannot start, capping tiers to Intermediate..Beginner,
    # keeping saved native prefs.difficulty intact, and isolating _stop_detail() from native engine errors.
    assert 'preload("res://HustleBot/fallback/FallbackHost.gd")' in botplay
    assert "func _using_fallback():" in botplay
    assert "func _active_host():" in botplay
    assert "func _sync_difficulty_items(use_fb):" in botplay
    assert "set_item_disabled(i, dis)" in botplay
    assert "if not _forced_fb_diff:" in botplay
    assert "elif engine_host.state == ENGINE_HOST_SCRIPT.STATE_FAILED:" in botplay
    assert "engine_host.retry_if_blocked()" in botplay
    assert botplay.index("engine_host.retry_if_blocked()") < botplay.index("_fill_panel()", botplay.index("func _open_panel"))

    # FallbackHost verifies weights manifest fail-closed (safe filename + positive size + 64-hex SHA-256),
    # cleans up Shadow via recover()+free_copy(), calls idle_freeze(), and checks full snapshot sync.
    assert 'const MAX_DIFFICULTY = "intermediate"' in fb_host
    assert 'const ALLOWED_DIFFICULTIES = ["intermediate", "casual", "beginner"]' in fb_host
    assert "const FALLBACK_ENABLED = true" in fb_host
    assert "get_sha256(" in fb_host
    assert "func _is_hex64(" in fb_host
    assert "func _safe_filename(" in fb_host
    assert "_sh.recover()" in fb_host
    assert "_sh.free_copy()" in fb_host
    assert "_sh.cleanup(" not in fb_host
    assert "_sh.idle_freeze()" in fb_host
    assert "_sh.m.carry_dirty = true" in fb_host
    assert "_sh.cogen = true" in fb_host
    assert "_locked_turn" in fb_host

    # Every `_sh.<method>(` called in FallbackHost must exist in Shadow.gd (or Node).
    shadow_txt = (MOD / "fallback" / "Shadow.gd").read_text(encoding="utf-8")
    shadow_methods = set(re.findall(r"^(?:static )?func ([A-Za-z0-9_]+)\(", shadow_txt, re.MULTILINE))
    node_methods = {"queue_free", "free", "add_child", "remove_child", "get_tree", "get_parent", "set_process"}
    called_sh = set(re.findall(r"_sh\.([A-Za-z0-9_]+)\(", fb_host))
    missing_sh = called_sh - shadow_methods - node_methods
    assert not missing_sh, f"FallbackHost calls nonexistent Shadow methods: {missing_sh}"

    # Every unguarded `load(dir + "/X.gd")` in fallback/ must exist in EXPECTED_FILES.
    val_txt = (MOD / "fallback" / "ValueNet.gd").read_text(encoding="utf-8")
    assert 'load(dir + "/FeaturesExt.gd")' not in val_txt
    for gd in sorted((MOD / "fallback").glob("*.gd")):
        txt = gd.read_text(encoding="utf-8")
        for target in re.findall(r'load\([A-Za-z0-9_]+\s*\+\s*"/([^"]+\.gd)"\)', txt):
            if target in ("ActionSpace.gd", "Candidates4.gd", "Candidates2.gd", "ObsExt.gd", "FeaturesExt.gd"):
                continue  # optional/unused paths only loaded on explicit opt-in or file_exists check
            assert f"fallback/{target}" in EXPECTED_FILES, f"{gd.name} loads missing fallback/{target}"

    # The search can stop after any simulation, keeps its answer legal and mixed, and skips the leaf legality pass.
    assert "func floor_mixed_strategy(" in search
    assert "strongest" not in search
    assert "FRESH_COPY_SLICE_US" in search
    assert "func _alive():" in search
    assert 'host.get("human_locked")' in search
    assert "while not _should_stop(counters.previews):" in search
    assert "hard_deadline_us - reserve_us" in search
    assert "var carry_dirty = false" in ym
    # The loop guard is wired for the top tier, sees every turn, and keeps time for itself on slow devices.
    assert '_guard if _difficulty == "intermediate" else null' in fb_host
    assert fb_host.count("_guard.observe(") == 2
    assert "GUARD_US if guard != null and guard.forecast(state, seat) != null else 0" in search
    assert guard.count("search._deadline_hit()") == 2 and guard.count("search._alive()") == 1

    # Slow-PC deadline & slicing hardening: anchored before step_co, generous cap < WsBot timeout,
    # adaptive post-lock / startup slicing.
    assert "const FALLBACK_CAP_S = 18.0" in botplay
    assert "bot.engine_cap_s = FALLBACK_CAP_S if host == fallback_host else ENGINE_CAP_S" in botplay
    assert "const POST_LOCK_SLICE_US = 24000" in fb_host
    assert "grown_us = int(min(grown_us + 200, MAX_SLICE_US))" in fb_host
    assert "const START_SLICE_US = 12000" in fb_host
    assert "const HARD_CAP_S = 13.5" in fb_host
    assert "const CLOCK_MARGIN_S = 3.0" in fb_host
    assert 'cfg["temp"] = 0.012' in fb_host
    assert fb_host.index("var req_t0_us = OS.get_ticks_usec()") < fb_host.index("_sh.step_co(inps)")

    # CoGen must check _alive() after every yield.
    cogen = (MOD / "fallback" / "CoGen.gd").read_text(encoding="utf-8")
    assert cogen.count('yield(p, "completed")') == cogen.count("if not _alive(g, host, ctx):")


def test_results_belong_to_the_finished_match_and_use_only_visible_estimates():
    text = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    live = text.split("func _bar_frame(main, g):", 1)[1].split("func _reset_results():", 1)[0]
    end = text.split("func _end_frame(main, g):", 1)[1].split("func _autosave_replay", 1)[0]
    assert live.index("if show_est and bot.shown_win_est != null") < live.index("plot.points.append")
    assert "pending_win_est" not in text
    assert "if plot.points.size() >= 2:" in text
    assert "g.get_instance_id() == session_game" in end
    assert "if not original or playback or not g.game_finished" in end
    assert end.index("if not match_over_seen:") < end.index("_make_result_menu(main,")
    assert "result_menu.visible = _hud_available(main)" in end
    assert "plot.visible = result_menu.visible and graph_open" in end
    assert not re.search(r"ReplayManager\.\w+\s*=(?!=)", text)
    assert "plot.points.clear()" in text


def test_post_match_menu_keeps_multiplayer_controls_isolated():
    text = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    menu = text.split("func _make_result_menu(main, saved):", 1)[1].split("class EstimatePlot", 1)[0]
    assert 'main.get_node_or_null("%PostGameButtons")' in menu
    assert "result_menu = stock.duplicate(0)" in menu
    assert 'again.connect("pressed", self, "_on_rematch_pressed")' in menu
    assert 'leave.connect("pressed", self, "_on_main_menu_pressed")' in menu
    assert "result_menu.move_child(graph, leave.get_index())" in menu
    assert "main.ui_layer.add_child(result_menu)" in menu
    assert "label.visible = saved" in menu
    assert "Network." not in menu


def test_completed_matches_autosave_replay_once():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert "func _autosave_replay(main, g):" in botplay
    assert "_autosave_replay(main, g)" in botplay
    assert 'if not main.get("singleplayer") or online_reason(main, true) != "":' in botplay
    assert 'rm.get("playback") or rm.get("replaying_ingame") or g.get("is_in_replay")' in botplay
    assert 'rm.save_replay_mp(md, "You", p2_tag)' in botplay


def test_xyplot_updates_compatible_with_1111():
    # YOMI Hustle 1.11.1 narrowed XYPlot.update_value() to 2 args and moved ignore_snap onto _update_value_impl().
    cands = (MOD / "fallback" / "Candidates.gd").read_text(encoding="utf-8")
    assert "static func _xy_update(n, p, set_buffer_update = false, ignore_snap = true):" in cands
    assert 'n.has_method("_update_value_impl")' in cands
    # Only the legacy fallback inside _xy_update may call 3-arg .update_value(...).
    three_arg = re.findall(r"\.update_value\([^)]*,[^)]*,", cands)
    assert len(three_arg) == 1, f"unexpected 3-arg update_value calls in fallback/Candidates.gd: {three_arg}"


def test_fallback_status_and_dropdown_reason_copy():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert "func _fallback_status_note():" in botplay
    assert "func _fallback_tier_suffix():" in botplay
    assert "var fb_note = _fallback_status_note()" in botplay
    for code in ("FAIL_PLATFORM", "FAIL_MISSING", "FAIL_BLOCKED"):
        assert f"ENGINE_HOST_SCRIPT.{code}:" in botplay
    assert "HustleBot & Hard require the Windows or Linux / Steam Deck engine." in botplay
    assert "Get the Steam Workshop mod on PC to unlock HustleBot & Hard." in botplay
    assert "HustleBot & Hard unlock once allowed." in botplay
    assert 'return " (PC only)"' in botplay
    assert 'return " (Steam Workshop)"' in botplay
    assert 'return " (blocked)"' in botplay
    assert "opts.difficulty.set_item_text(i, want_text)" in botplay



def _gd_func_body(text: str, header: str) -> str:
    start = text.index(header)
    m = re.search(r"\n(?:static )?func |\n# ---", text[start + len(header):])
    return text[start: start + len(header) + (m.start() if m else len(text))]


def test_env_issues_collects_every_incompatible_mod():
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    body = _gd_func_body(wsbot, "static func env_unsupported_issues():")
    assert '{"version": "", "gameplay": [], "overwrite": [], "gameplay_unknown": false, "gameplay_ids": []}' in body
    # Only the version refusal and the final return: every mod loop runs to completion.
    assert [ln.strip() for ln in body.splitlines() if ln.strip().startswith("return")] == ["return out", "return out"]
    assert body.index("out.version =") < body.index("return out")
    for loop in ("for m in ml.inactive_mods:", "for zp in ml._modZipFiles:", "for m in ml.active_mods:",
                 "for nf in net.normal_folders:"):
        assert loop in body
    # Dedup by archive / mod identity, not display name; active mods inside an overwriting ZIP are listed once.
    assert "_append_unique" not in wsbot
    assert 'var okey = "zip:" + zp if zp != "" else "mod:" + str(meta.get("name", ""))' in body
    assert "out.overwrite.append(_mod_display_name(meta))" in body
    assert "out.overwrite.append(str(zip_names.get(s, s.get_file())))" in body
    assert "if zp != \"\" and overwrite_zips.has(zp):" in body
    assert "if fzp != \"\" and overwrite_zips.has(fzp):" in body
    assert 'var gkey = "active:" + zp + "|" + str(meta.get("name", ""))' in body
    assert 'var gkey = "folder:" + f' in body
    # Exact ModLoaderMenu.mods keys (metadata names) for the 1-click Disable, deduplicated.
    assert body.count("out.gameplay_ids.append(") == 2
    assert 'var gid = str(meta.get("name", ""))' in body and "var fid = str(md.name)" in body
    assert body.count("gameplay_id_seen.has(") == 2
    # Unreadable folders always count (order-independent), not only when nothing else was named.
    assert "elif out.gameplay.empty():\n\t\t\t\tout.gameplay_unknown = true" not in body
    assert "gameplay_folders[f] = true" in body
    assert "inactive_folders.has(f) or gameplay_folders.has(f)" in body
    assert 'ml._readMetadata(f + "/_metadata")' in body
    assert "out.gameplay_unknown = true" in body
    assert 'not bool(meta.get("client_side", false)) and not is_character_mod(m)' in body
    # The one-line reason is a summary of the issues, so existing callers keep working.
    reason = _gd_func_body(wsbot, "static func env_unsupported_reason():")
    assert "return env_issues_summary(env_unsupported_issues())" in reason
    summary = _gd_func_body(wsbot, "static func env_issues_summary(issues):")
    assert '"a mod overwrites game files even when disabled (%s)"' in summary
    assert '"another gameplay mod is on (%s)"' in summary
    assert '"%d incompatible mods: %s"' in summary
    assert '"disable " + PoolStringArray(gp).join(", ")' in summary
    assert '"unsubscribe/remove " + PoolStringArray(ow).join(", ")' in summary
    # gameplay_unknown counts toward the total instead of a trailing note.
    assert "var gp = Array(issues.gameplay).duplicate()" in summary
    assert summary.index('gp.append("another gameplay mod" if gp.empty() else "1 more gameplay mod")') < summary.index("var total = gp.size() + ow.size()")
    assert "(and another gameplay mod)" not in summary


def test_panel_lists_incompatible_mods_inline_or_in_modal():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert "const INLINE_MODS_MAX = 3" in botplay
    assert "const MODS_MODAL_SIZE = Vector2(460, 260)" in botplay
    menu = _gd_func_body(botplay, "func _menu_frame(main):")
    # Codex fix: issues are cached when the panel opens, not rescanned every frame.
    assert "env_unsupported_issues()" not in menu
    assert "var can_play = mods_why == \"\" and host.can_start()" in menu
    assert "et = mods_status_str" in menu
    assert "_refresh_env_issues()" in _gd_func_body(botplay, "func _open_panel(main):")
    refresh = _gd_func_body(botplay, "func _refresh_env_issues():")
    assert "mods_issues = WSBOT_SCRIPT.env_unsupported_issues()" in refresh
    assert "mods_why = WSBOT_SCRIPT.env_issues_summary(mods_issues)" in refresh
    # One count (gameplay incl. unknown + overwrite) drives the inline text, the button and the modal.
    assert "mods_n = 0 if str(mods_issues.get(\"version\", \"\")) != \"\" else gnames.size() + ow.size()" in refresh
    assert 'opts.view_mods.text = "View all %d mods..." % mods_n' in refresh
    assert "opts.view_mods.visible = mods_n > INLINE_MODS_MAX" in refresh
    status = _gd_func_body(botplay, "func _mods_status_text(gnames, ow, n_mods):")
    assert '"Disable in Mods: "' in status
    assert '"Unsubscribe/remove (overwrites game files even when disabled): "' in status
    assert '"HustleBot is off: %d incompatible mods (%d to disable, %d to remove)."' in status
    assert '"HustleBot is off: %d gameplay mods must be disabled."' in status
    # "View all" sits between the status line and the Quit/GO row.
    ui = _gd_func_body(botplay, "func _make_ui():")
    assert ui.index("box.add_child(opts.engine)") < ui.index("box.add_child(opts.mods_row)") < ui.index("row.add_child(opts.back)")
    assert "opts.mods_row.add_child(opts.view_mods)" in ui
    assert '"_open_mods_modal"' in ui and "_make_mods_modal()" in ui
    modal = _gd_func_body(botplay, "func _make_mods_modal():")
    assert "ScrollContainer.new()" in modal and "scroll.scroll_horizontal_enabled = false" in modal
    assert 'opts.mods_copy.text = "Copy list"' in modal and 'opts.mods_close.text = "Close"' in modal
    assert 'const GAMEPLAY_HEADER = "Disable in Mods (gameplay mods):"' in botplay
    assert 'const OVERWRITE_HEADER = "Unsubscribe / remove (overwrite game files even when disabled):"' in botplay
    copy = _gd_func_body(botplay, "func _on_copy_mods_pressed():")
    assert "OS.set_clipboard(_mods_checklist_text(issues))" in copy
    assert 'opts.mods_copy.text = "Copied!"' in copy
    # Codex fixes: Copy list copies the modal's frozen snapshot; a single restartable "Copied!" timer.
    assert "var issues = modal_issues if not modal_issues.empty() else mods_issues" in copy
    assert "mods_copy_timer.start(1.5)" in copy and "create_timer" not in copy
    assert "mods_copy_timer = Timer.new()" in modal
    opened = _gd_func_body(botplay, "func _open_mods_modal():")
    assert "modal_issues = {" in opened and "for g in _mods_groups(modal_issues):" in opened
    assert '"gameplay_ids": Array(src.get("gameplay_ids", [])).duplicate(),' in opened
    # Codex fix: GO re-checks the environment freshly.
    assert "var env_why = WSBOT_SCRIPT.env_unsupported_reason()" in _gd_func_body(botplay, "func _on_start_pressed():")
    # Escape closes the modal first; closing menus / the panel hides it.
    inp = _gd_func_body(botplay, "func _input(event):")
    assert inp.index("_close_mods_modal()") < inp.index("_close_menus()")
    assert "_close_mods_modal()" in _gd_func_body(botplay, "func _close_menus():")
    assert "_close_menus()" in _gd_func_body(botplay, "func _close_panel(main = null):")


def test_panel_one_click_disable_and_restore_mods():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert 'const DISABLED_MODS_PATH = "user://hustlebot/disabled_mods.json"' in botplay
    find = _gd_func_body(botplay, "func _find_mod_menu(main):")
    assert 'main.get_node_or_null("UILayer")' in find
    assert ('c.has_method("_set_toggle_state") and typeof(c.get("mods")) == TYPE_DICTIONARY and c.get("file_manager") != null'
            ' and c.file_manager.has_method("persist_selected_list")') in find
    # Saved list lives only under user://hustlebot/ as {"mods": [...]}, replaced via temp + backup.
    save = _gd_func_body(botplay, "func _save_disabled(ids):")
    assert 'dir.make_dir_recursive("user://hustlebot")' in save and 'JSON.print({"mods": ids})' in save
    assert 'var tmp = DISABLED_MODS_PATH + ".tmp"' in save and "f.open(tmp, File.WRITE)" in save
    assert "dir.rename(tmp, DISABLED_MODS_PATH)" in save
    assert "dir.remove(DISABLED_MODS_PATH)" in _gd_func_body(botplay, "func _clear_saved_disabled():")
    assert 'dir.remove(DISABLED_MODS_PATH + ".bak")' in _gd_func_body(botplay, "func _clear_saved_disabled():")
    load_dis = _gd_func_body(botplay, "func _load_saved_disabled():")
    assert 'typeof(d.get("mods")) == TYPE_ARRAY' in load_dis and 'DISABLED_MODS_PATH + ".bak"' in load_dis
    # Toggles go through the game's own Mods menu and its list persistence (what the switches themselves do).
    setter = _gd_func_body(botplay, "func _set_mods_active(menu, names, on):")
    assert 'bool(entry.get("active", false)) != on' in setter
    assert "menu._set_toggle_state(on, entry.mod, entry.toggle, entry.button)" in setter
    assert 'if menu.has_method("_sort_mod_buttons"):' in setter
    assert "menu.file_manager.persist_selected_list()" in setter
    dis = _gd_func_body(botplay, "func _disable_gameplay_mods(from_modal = false):")
    assert "var src = modal_issues if from_modal and not modal_issues.empty() else mods_issues" in dis
    assert "if not _mod_menu_ready(menu):" in dis
    assert "if not _save_disabled(saved):" in dis and "_load_saved_disabled()" in dis
    assert dis.index("if not _save_disabled(saved):") < dis.index("_set_mods_active(menu, to_disable, false)")
    res = _gd_func_body(botplay, "func _restore_disabled_mods():")
    assert "if not _mod_menu_ready(menu):" in res
    assert "_set_mods_active(menu, to_restore, true)" in res
    assert "_persisted_mod_state_matches(restored, true)" in res
    assert "_clear_saved_disabled()" in res and "_save_disabled(unresolved)" in res
    assert "menu._set_toggle_state(false, entry.mod, entry.toggle, entry.button)" in res
    assert '"Restored %s. Restart YOMI Hustle to re-enable them."' in res
    # Gate Disable / Restore on ModLoaderMenu finishing _prebuild_list(), refreshing once ready.
    ready = _gd_func_body(botplay, "func _mod_menu_ready(menu):")
    assert 'menu.get("_prebuilding") != true and menu.get("_prebuilt") != false' in ready
    state = _gd_func_body(botplay, "func _refresh_mod_menu_state():")
    assert "if not _mod_menu_ready(menu):" in state and "mods_menu_waiting = true" in state
    assert "has_unresolved_saved = true" in state
    assert "not has_unresolved_saved:" in state
    assert 'not bool(entry.get("active", false))' in state
    assert "_clear_saved_disabled()" in state
    assert "_refresh_mod_menu_state()" in _gd_func_body(botplay, "func _refresh_env_issues():")
    restart = _gd_func_body(botplay, "func _mods_restart_text(n_off, ow, n_total, unresolved_gp):")
    assert "if unresolved_gp > 0:" in restart
    assert '" Restart YOMI Hustle to play."' in restart
    assert '" Also unsubscribe/remove %s, then restart."' in restart
    # Hash-only Network.normal_mods fallback checks each hash against classified active mods.
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    assert "classified_hashes[str(m[0])] = true" in wsbot
    assert "if not classified_hashes.has(str(mh)):" in wsbot
    sync = _gd_func_body(botplay, "func _sync_mods_buttons():")
    assert 'opts.disable_mods.text = "Disable " + _n_mods(nd)' in sync
    assert 'opts.restore_mods.text = "Restore " + _n_mods(nr)' in sync
    # Panel: Disable / Restore share the utility row above Quit/GO; modal: Disable/Restore, Copy list, Close.
    ui = _gd_func_body(botplay, "func _make_ui():")
    assert ui.index("opts.mods_row.add_child(opts.disable_mods)") < ui.index("opts.mods_row.add_child(opts.restore_mods)") < ui.index("row.add_child(opts.back)")
    assert '"_disable_gameplay_mods", [false]' in ui and '"_restore_disabled_mods"' in ui
    modal = _gd_func_body(botplay, "func _make_mods_modal():")
    assert modal.index("row.add_child(opts.mods_fix)") < modal.index("row.add_child(opts.mods_copy)") < modal.index("row.add_child(opts.mods_close)")
    fix = _gd_func_body(botplay, "func _sync_modal_fix():")
    assert '"Disabled %s - restart YOMI Hustle to apply."' in fix
    assert 'opts.mods_fix.text = "Restore " + _n_mods(mods_restorable.size())' in fix
    assert "_disable_gameplay_mods(true)" in _gd_func_body(botplay, "func _on_mods_fix_pressed():")
