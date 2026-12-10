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
    "fallback/Nash.gd",
    "fallback/Nn.gd",
    "fallback/PolicyV1.gd",
    "fallback/PyCompat.gd",
    "fallback/Shadow.gd",
    "fallback/SparseDO.gd",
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
    assert "test" not in meta["version"].lower()
    assert "TEST BUILD" not in meta["description"]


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
    # Fast lock-in hardening: Spacebar debounce, Frame-1/Auto timer guard, post-lock countdown.
    assert "const ENGINE_LOCK_GRACE_S = 1.5" in wsbot
    assert "const LOCKIN_DEBOUNCE_S = 0.25" in wsbot
    assert "process_priority = 1" in wsbot
    assert "func _sync_human_lockin_shortcut():" in wsbot
    assert "human_shortcut_saved" in wsbot
    assert "_turn_timer(id).paused = locked" in wsbot
    assert "lockin_usec[p]" in wsbot
    assert "elif lockin_tick[s] == decision_tick:" in wsbot
    # Keep panel tooltips compact (<= 4 lines, <= 33 chars/line) so none clip on 640x360.
    for tip in re.findall(r'hint_tooltip\s*=\s*"((?:\\.|[^"\\])*)"', botplay):
        lines = tip.replace("\\n", "\n").splitlines()
        assert len(lines) <= 4 and all(len(ln) <= 33 for ln in lines), lines
    for tip in re.findall(r'_row\([^\n]*,\s*\n?\s*"((?:\\.|[^"\\])*)"\)', botplay):
        lines = tip.replace("\\n", "\n").splitlines()
        assert len(lines) <= 4 and all(len(ln) <= 33 for ln in lines), lines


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
    # Bottom bar and result card name the tier; the top tier keeps the plain "HustleBot" label.
    assert '_bar(_bot_label() + " vs you", right)' in botplay
    assert 'opts.card_title.text = _bot_label() + " vs you"' in botplay
    assert 'return "HustleBot" if i <= 0 else "HustleBot (%s)" % DIFFICULTY_NAMES[i]' in botplay
    longest = max(len(f"HustleBot ({n}) vs you") for n in names[1:])
    assert longest <= 40  # bottom-bar half is 300 px on the 640x360 UI
    # Wire: match_start carries the difficulty; style stays "unpredictable" for older engines.
    assert 'var engine_difficulty = "hustlebot"' in wsbot
    assert '"difficulty": engine_difficulty,' in wsbot
    assert '"style": "unpredictable",' in wsbot
    assert "engine_style" not in wsbot


def test_docs_describe_difficulty_not_bot_style():
    for p in (MOD / "README.txt", ROOT / "docs" / "PLAYING.md"):
        text = p.read_text(encoding="utf-8")
        assert "Bot style" not in text and "Strongest move" not in text, p.name
        for n in ("HustleBot", "Hard", "Intermediate", "Casual", "Beginner"):
            assert n in text, (p.name, n)


def test_builtin_fallback_host_and_wiring():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    fb_host = (MOD / "fallback" / "FallbackHost.gd").read_text(encoding="utf-8")
    sdo = (MOD / "fallback" / "SparseDO.gd").read_text(encoding="utf-8")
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

    # SparseDO v3 invariants: SeedFix (min_rank_n = seed_k), floor_mixed_strategy, no strongest style,
    # fresh-slice copy start, skip_legal_leaf, sorted canonical dedup, _alive() guards, and deadline-safe shells.
    assert "func floor_mixed_strategy(" in sdo
    assert "strongest" not in sdo
    assert "FRESH_COPY_SLICE_US" in sdo
    assert "func _alive():" in sdo
    assert "host.get(\"human_locked\") == true" in sdo
    assert "_rank_co(state, seat, my_c, pool_k, us, seed_k)" in sdo
    assert "var carry_dirty = false" in ym
    assert "var fill_ok_m = true" in sdo and "var fill_ok_o = true" in sdo and "var fill_ok_t = true" in sdo
    assert "var shell_ok = true" in sdo

    # Slow-PC deadline & slicing hardening: anchored before step_co, generous cap < WsBot timeout,
    # adaptive post-lock / startup slicing, and honest post-lock status text.
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    assert "const FALLBACK_CAP_S = 18.0" in botplay
    assert "bot.engine_cap_s = FALLBACK_CAP_S if host == fallback_host else ENGINE_CAP_S" in botplay
    assert "const POST_LOCK_SLICE_US = 8000" in fb_host
    assert "const START_SLICE_US = 12000" in fb_host
    assert "const HARD_CAP_S = 13.5" in fb_host
    assert "const CLOCK_MARGIN_S = 3.0" in fb_host
    assert '"temp": 0.012,' in fb_host
    assert "func lock_grace_s():" in fb_host
    assert fb_host.index("var req_t0_us = OS.get_ticks_usec()") < fb_host.index("_sh.step_co(inps)")
    assert 'engine.has_method("lock_grace_s")' in wsbot
    assert 'return "HustleBot: finishing..."' in wsbot

    # CoGen must check _alive() after every yield.
    cogen = (MOD / "fallback" / "CoGen.gd").read_text(encoding="utf-8")
    assert cogen.count('yield(p, "completed")') == cogen.count("if not _alive(g, host, ctx):")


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



def test_legacy_110_bottom_bar_hides_under_game_modals():
    # 1.10.0 shows its own hotkey hint (%TopInfo) across the top strip while you choose, so this branch keeps the
    # v0.3.2 bottom row (split around the "^" button) instead of 0.4.x's 1.11 top-strip placement.
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert "status_l.rect_position = Vector2(4, 346)" in botplay
    assert "status_r.rect_position = Vector2(336, 346)" in botplay
    assert "Vector2(112, 4)" not in botplay and "Vector2(332, 4)" not in botplay
    for modal in ("%PausePanel", "%OptionsBar", "%ReplayWindow", "%MissingCharConfirmDialog",
                  "%OldVersionConfirmDialog", "%ModWarningWindow"):
        assert f'"{modal}"' in botplay
    assert "for path in BAR_MODALS:" in botplay
    assert "if panel.visible or card.visible or start_cover.visible:" in botplay


def test_legacy_110_branch_stays_on_game_version_1100():
    # legacy/1.10 backports the non-1.11-UI fixes from 0.4.x but must keep targeting YOMI Hustle 1.10.0.
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    engine_host = (MOD / "EngineHost.gd").read_text(encoding="utf-8")
    meta = json.loads((MOD / "_metadata").read_text(encoding="utf-8"))
    assert 'const GAME_VERSION = "1.10.0-steam"' in wsbot
    assert "1.11" not in wsbot and "1.11" not in engine_host
    assert meta["version"].startswith("0.3.")
    # 1.11-only matchup screen (SelectionArt splash, PR #67) is not part of this branch.
    assert "SelectionArt" not in botplay
    for p in (MOD / "README.txt", ROOT / "docs" / "PLAYING.md"):
        text = p.read_text(encoding="utf-8")
        assert "1.10.0" in text and "1.11" not in text, p.name


def _gd_func_body(text: str, header: str) -> str:
    start = text.index(header)
    m = re.search(r"\n(?:static )?func |\n# ---", text[start + len(header):])
    return text[start: start + len(header) + (m.start() if m else len(text))]


def test_legacy_110_env_issues_collects_every_incompatible_mod():
    # PR #72 backport: every active gameplay mod is reported at once (no early return). 1.10.0 has no
    # inactive_mods / per-mod switches, so there is no overwrite scan and everything is unsubscribe/remove.
    wsbot = (MOD / "WsBot.gd").read_text(encoding="utf-8")
    body = _gd_func_body(wsbot, "static func env_unsupported_issues():")
    assert '{"version": "", "gameplay": [], "overwrite": [], "gameplay_unknown": false, "gameplay_ids": []}' in body
    assert [ln.strip() for ln in body.splitlines() if ln.strip().startswith("return")] == ["return out", "return out"]
    assert body.index("out.version =") < body.index("return out")
    assert "if str(Global.VERSION) != GAME_VERSION:" in body
    assert "for m in ml.active_mods:" in body
    for gone in ("inactive_mods", "_modZipFiles", "normal_folders", "_zip_replaces_vanilla", "out.overwrite.append"):
        assert gone not in body
    # Dedup by archive / mod identity, not display name.
    assert 'var gkey = "active:" + str(meta.get("zip_path", "")) + "|" + str(meta.get("name", ""))' in body
    assert body.count("out.gameplay_ids.append(") == 1 and "gameplay_id_seen.has(gid)" in body
    assert 'not bool(meta.get("client_side", false)) and not is_character_mod(m)' in body
    # Hash-only Network.normal_mods fallback checks each hash against classified active mods.
    assert "classified_hashes[str(m[0])] = true" in body
    assert "if not classified_hashes.has(str(mh)):" in body
    reason = _gd_func_body(wsbot, "static func env_unsupported_reason():")
    assert "return env_issues_summary(env_unsupported_issues())" in reason
    summary = _gd_func_body(wsbot, "static func env_issues_summary(issues):")
    assert '"another gameplay mod is on (%s)"' in summary
    assert '"%d incompatible mods: unsubscribe/remove %s"' in summary
    assert summary.index('gp.append("another gameplay mod" if gp.empty() else "1 more gameplay mod")') < summary.index("var total = gp.size() + ow.size()")


def test_legacy_110_panel_lists_incompatible_mods_inline_or_in_modal():
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    assert "const INLINE_MODS_MAX = 3" in botplay
    assert "const MODS_MODAL_SIZE = Vector2(460, 260)" in botplay
    menu = _gd_func_body(botplay, "func _menu_frame(main):")
    assert "env_unsupported_issues()" not in menu and "env_unsupported_reason()" not in menu
    assert 'var can_play = mods_why == "" and host.can_start()' in menu
    assert "et = mods_status_str" in menu
    assert "_refresh_env_issues()" in _gd_func_body(botplay, "func _open_panel(main):")
    refresh = _gd_func_body(botplay, "func _refresh_env_issues():")
    assert "mods_issues = WSBOT_SCRIPT.env_unsupported_issues()" in refresh
    assert "mods_why = WSBOT_SCRIPT.env_issues_summary(mods_issues)" in refresh
    assert 'opts.view_mods.text = "View all %d mods..." % mods_n' in refresh
    assert "opts.view_mods.visible = mods_n > INLINE_MODS_MAX" in refresh
    status = _gd_func_body(botplay, "func _mods_status_text(names, n_mods):")
    assert '"HustleBot is off:\\nUnsubscribe/remove: "' in status
    assert '"HustleBot is off: %d gameplay mods must be unsubscribed/removed."' in status
    ui = _gd_func_body(botplay, "func _make_ui():")
    assert ui.index("box.add_child(opts.engine)") < ui.index("box.add_child(opts.view_mods)") < ui.index("row.add_child(opts.back)")
    assert '"_open_mods_modal"' in ui and "_make_mods_modal(theme)" in ui
    # The modal is a full-screen layer on the CanvasLayer (the 270 px PanelContainer would squeeze it).
    modal = _gd_func_body(botplay, "func _make_mods_modal(theme):")
    assert "ui.add_child(mods_modal)" in modal and "panel.add_child(mods_modal)" not in modal
    assert "ScrollContainer.new()" in modal and "scroll.scroll_horizontal_enabled = false" in modal
    assert 'opts.mods_copy.text = "Copy list"' in modal and 'opts.mods_close.text = "Close"' in modal
    assert "mods_copy_timer = Timer.new()" in modal
    copy = _gd_func_body(botplay, "func _on_copy_mods_pressed():")
    assert "OS.set_clipboard(_mods_checklist_text(issues))" in copy
    assert "var issues = modal_issues if not modal_issues.empty() else mods_issues" in copy
    assert "mods_copy_timer.start(1.5)" in copy and "create_timer" not in copy
    opened = _gd_func_body(botplay, "func _open_mods_modal():")
    assert "modal_issues = {" in opened and '"gameplay_ids": Array(src.get("gameplay_ids", [])).duplicate(),' in opened
    # GO re-checks the environment freshly.
    assert "var env_why = WSBOT_SCRIPT.env_unsupported_reason()" in _gd_func_body(botplay, "func _on_start_pressed():")
    # Escape closes the modal first; every path that hides the panel hides the modal too.
    inp = _gd_func_body(botplay, "func _input(event):")
    assert inp.index("_close_mods_modal()") < inp.index("_close_panel(")
    assert "_close_mods_modal(false)" in _gd_func_body(botplay, "func _close_panel(main = null):")
    assert botplay.count("_close_mods_modal(false)\n") == 3


def test_legacy_110_has_no_one_click_mod_toggles():
    # 1.10.0's ModLoaderMenu has no _set_toggle_state / file_manager / _current_state.ymhlist (every installed mod
    # loads), so the 0.4.x 1-click Disable / Restore is intentionally not backported.
    botplay = (MOD / "BotPlay.gd").read_text(encoding="utf-8")
    for gone in ("_set_toggle_state", "persist_selected_list", "ymhlist", "disabled_mods.json", "_disable_gameplay_mods",
                 "_restore_disabled_mods", "opts.disable_mods", "opts.restore_mods", "mods_fix"):
        assert gone not in botplay, gone
