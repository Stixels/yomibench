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
}


def test_mod_contains_only_expected_frontend_files():
    actual = {
        p.relative_to(MOD).as_posix()
        for p in MOD.rglob("*")
        if p.is_file() and not p.relative_to(MOD).as_posix().startswith("engine/")
    }
    assert actual == EXPECTED_FILES


def test_metadata_is_client_side_and_release_clean():
    meta = json.loads((MOD / "_metadata").read_text(encoding="utf-8"))
    assert meta["id"] == "hustlebot"
    assert meta["name"] == "HustleBot"
    assert meta["client_side"] is True
    assert meta["overwrites"] is False
    assert meta["version"] == "0.4.0"
    assert "test" not in meta["version"].lower()
    assert "TEST BUILD" not in meta["description"]


def test_mod_main_does_not_extend_game_scripts():
    text = (MOD / "ModMain.gd").read_text(encoding="utf-8")
    assert "installScriptExtension" not in text
    assert "BotPlay.gd" in text


def test_process_and_network_apis_confined_to_engine_host_localhost():
    for gd in sorted(MOD.glob("*.gd")):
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
    assert "match settings didn't match ranked" in botplay
    assert 'bot.engine_cpu_mode = ("full" if mode != "light" else "light")' in botplay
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
    assert 'const GAME_VERSION = "1.11.0"' in wsbot
    assert "static func version_supported(ver):" in wsbot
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
    for gd in sorted(MOD.glob("*.gd")):
        txt = gd.read_text(encoding="utf-8")
        assert ".rfind(" not in txt, f"{gd.name} uses Godot 4 .rfind(); use .find_last()"
        assert not re.search(r'"[^"]*"\.join\(', txt), f"{gd.name} uses Godot 4 String.join(); use PoolStringArray().join()"
    assert 'ui.get_node("%P1TurnTimer' not in wsbot
    assert 'ui.get_node("%P2TurnTimer' not in wsbot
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
