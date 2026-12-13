"""Tests for Arena bot styles: Godot .style decoding, schema validation, hydration, and browser JS parity."""
from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from yomibench import style

ROOT = Path(__file__).resolve().parents[1]


def _encode_godot_var(val) -> bytes:
    """Minimal Godot 3.x Variant encoder for test fixtures."""
    if val is None:
        return struct.pack("<I", 0)
    if type(val) is bool:
        return struct.pack("<II", 1, 1 if val else 0)
    if type(val) is int:
        if -2**31 <= val < 2**31:
            return struct.pack("<Ii", 2, val)
        return struct.pack("<Iq", 2 | (1 << 16), val)
    if type(val) is float:
        return struct.pack("<If", 3, val)
    if isinstance(val, tuple) and val[0] == "vec2":
        return struct.pack("<Iff", 5, val[1], val[2])
    if isinstance(val, tuple) and val[0] == "color":
        return struct.pack("<Iffff", 14, val[1], val[2], val[3], val[4])
    if isinstance(val, str):
        b = val.encode("utf-8")
        pad = (-len(b)) & 3
        return struct.pack("<II", 4, len(b)) + b + (b"\x00" * pad)
    if isinstance(val, dict):
        parts = [struct.pack("<II", 18, len(val))]
        for k, v in val.items():
            parts.append(_encode_godot_var(k))
            parts.append(_encode_godot_var(v))
        return b"".join(parts)
    if isinstance(val, list):
        return struct.pack("<II", 19, len(val)) + b"".join(_encode_godot_var(x) for x in val)
    raise TypeError(f"unsupported test value {val!r}")


def _encode_style_file(d: dict) -> bytes:
    body = _encode_godot_var(d)
    return struct.pack("<I", len(body)) + body


def _hex_to_color_tuple(h: str):
    r = int(h[1:3], 16) / 255.0
    g = int(h[3:5], 16) / 255.0
    b = int(h[5:7], 16) / 255.0
    a = int(h[7:9], 16) / 255.0 if len(h) == 9 else 1.0
    return ("color", r, g, b, a)


def _to_godot_tree(v, key=None):
    if isinstance(v, dict):
        return {k: _to_godot_tree(x, k) for k, x in v.items()}
    if isinstance(v, list):
        if key == "direction" and len(v) == 2:
            return ("vec2", float(v[0]), float(v[1]))
        return [_to_godot_tree(x) for x in v]
    if isinstance(v, str) and style.HEX_COLOR.fullmatch(v):
        return _hex_to_color_tuple(v)
    return v


def test_godot_binary_roundtrip_for_full_style_and_color_clamping():
    raw_dict = {
        **_to_godot_tree(style.HUSTLEBOT_STYLE),
        "style_name": "My Cool Style",
        "creator": "PlayerHandle",
        "creator_id": "76561198000000000",
        "ivy_effect": False,
        "modifiers": [],
        "modifier_ids": [],
        "mod_data": {},
        "allow_others_save": True,
        # Simulate Godot ColorPicker slight negative channel overshoot + alpha channel
        "extra_color_1": ("color", 0.902, 0.462, -0.103, 1.0),
        "extra_color_2": ("color", 0.5, 0.25, 0.75, 0.5),
    }
    blob = _encode_style_file(raw_dict)
    decoded = style.decode_godot_style(blob)
    assert decoded["extra_color_1"] == "#e67600"
    assert decoded["extra_color_2"] == "#8040bf80"
    assert decoded["creator"] == "PlayerHandle"

    clean, bad = style.prepare_style(decoded)
    assert bad == [] and clean is not None
    assert "creator" not in clean and "creator_id" not in clean and "style_name" not in clean
    assert clean["custom_hitspark"]["particles"]["direction"] == [1.0, 0.0]
    assert clean["aura_settings"]["direction"] == [0.0, -1.0]
    assert clean["aura_settings"]["amount"] == 12
    summary = style.style_summary(clean)
    assert summary["has_aura"] is True and summary["has_custom_hitspark"] is True


def test_botstyle_gd_matches_hustlebot_style():
    gd = (ROOT / "mod" / "HustleBot" / "BotStyle.gd").read_text(encoding="utf-8")
    m = re.search(r"const BOT_STYLE = (\{.*?\n\})", gd, re.S)
    assert m, "BOT_STYLE dict not found in BotStyle.gd"
    parsed = json.loads(m.group(1))
    clean, bad = style.prepare_style(parsed)
    assert bad == [] and clean == style.HUSTLEBOT_STYLE


def test_godot_decoder_refuses_objects_truncation_and_oversized_files():
    # TYPE_OBJECT (17) is refused
    obj_body = struct.pack("<III", 18, 1, 4) + struct.pack("<I", 1) + b"a\0\0\0" + struct.pack("<I", 17)
    with pytest.raises(ValueError, match="unsupported Godot Variant type"):
        style.decode_godot_style(struct.pack("<I", len(obj_body)) + obj_body)

    # Length mismatch / trailing bytes
    good = _encode_style_file({"character_color": ("color", 1.0, 0.0, 0.0, 1.0)})
    with pytest.raises(ValueError, match="length header mismatch"):
        style.decode_godot_style(good + b"\x00")
    with pytest.raises(ValueError, match="too short"):
        style.decode_godot_style(b"short")
    with pytest.raises(ValueError, match="limit"):
        style.decode_godot_style(b"\x00" * (style.MAX_RAW_STYLE_BYTES + 1))


def test_validate_style_enforces_schema_privacy_and_dos_bounds(tmp_path):
    assert style.validate_style({})[1] == ["style.json has no active style settings"]
    assert style.validate_style({"auras": []})[1] == ["style.json has no active style settings"]
    assert style.validate_style({"use_outline": False})[1] == ["style.json has no active style settings"]
    assert style.validate_style("nope")[1] == ["style.json must be a JSON object"]
    assert any("custom_hitspark is missing" in e for e in style.validate_style({"hitspark": "custom"})[1])

    # Rejects custom mod data, ivy_effect, and personal creator fields
    assert any("mod data" in e for e in style.validate_style({"character_color": "#ff0000", "modifiers": ["x"]})[1])
    assert any("mod data" in e for e in style.validate_style({"character_color": "#ff0000", "mod_data": {"a": 1}})[1])
    assert any("ivy_effect" in e for e in style.validate_style({"character_color": "#ff0000", "ivy_effect": True})[1])
    assert any("creator" in e for e in style.validate_style({"character_color": "#ff0000", "creator": "alice"})[1])
    assert any("unknown keys" in e for e in style.validate_style({"character_color": "#ff0000", "script": "bad"})[1])

    # Rejects unknown or path-injection enum options
    assert any("unknown base-game option" in e for e in style.validate_style({"hitspark": "res://evil.tscn"})[1])
    assert any("unknown base-game option" in e for e in style.validate_style({"hitspark": "zzz"})[1])
    assert any("unknown base-game option" in e for e in style.validate_style(
        {"hitspark": "custom", "custom_hitspark": {"sprite": "zzz"}})[1])
    assert any("unknown base-game option" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"shape": "../bad"}})[1])
    assert any("unknown base-game option" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"emission_shape": "cube"}})[1])
    assert any("unknown base-game option" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"attach_limb": "Torso"}})[1])
    assert any("unknown base-game option" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"trigger_action_type_value": "Hack"}})[1])

    # Rejects DoS particle values, huge integers (no OverflowError), and deeply nested JSON (no RecursionError)
    huge = 10 ** 500
    assert any("amount" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"amount": huge}})[1])
    assert any("lifetime" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"lifetime": huge}})[1])
    assert any("direction" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"direction": [huge, 0]}})[1])
    assert any("amount" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"amount": 99999}})[1])
    assert any("lifetime" in e for e in style.validate_style(
        {"show_aura": True, "aura_settings": {"lifetime": 999.0}})[1])
    assert any("auras" in e for e in style.validate_style(
        {"character_color": "#ffffff", "auras": [{"show": False}] * 4})[1])
    assert any("true or false" in e for e in style.validate_style({"use_outline": 1})[1])

    deep = tmp_path / "deep.json"
    deep.write_text('{"a":' + ("[" * 5000) + ("]" * 5000) + "}", encoding="utf-8")
    _, bad_deep = style.load_style_file(deep, allow_binary=False)
    assert bad_deep and isinstance(bad_deep[0], str)
    # Also exercise the RecursionError guard explicitly regardless of Python's C-stack limit.
    import json as _json
    orig_loads = _json.loads
    try:
        style.json.loads = lambda *_a, **_k: (_ for _ in ()).throw(RecursionError("deep"))
        assert style.load_style_file(deep, allow_binary=False) == (None, ["style.json isn't valid UTF-8 JSON"])
    finally:
        style.json.loads = orig_loads


def test_hydrate_for_render_merges_partial_particles_syncs_auras_and_sets_safe_defaults():
    hydrated = style.hydrate_for_render(style.HUSTLEBOT_STYLE)
    assert hydrated["auras"][0]["show"] is True
    assert hydrated["auras"][0]["settings"]["start_color"] == "#3a9ae8"
    assert hydrated["ivy_effect"] is False
    assert hydrated["modifiers"] == [] and hydrated["mod_data"] == {} and hydrated["creator"] == ""

    partial = style.hydrate_for_render({
        "character_color": "#ff3366",
        "show_aura": True,
        "aura_settings": {"amount": 4},
        "hitspark": "custom",
        "custom_hitspark": {"sprite": "bash", "show_particles": True, "particles": {"amount": 8}},
    })
    assert partial["aura_settings"]["amount"] == 4
    assert partial["aura_settings"]["shape"] == "elec"  # filled from complete defaults
    assert partial["auras"][0]["settings"]["amount"] == 4
    assert partial["custom_hitspark"]["particles"]["amount"] == 8
    assert partial["custom_hitspark"]["particles"]["lifetime"] > 0


def test_load_style_file_handles_utf8_bom_and_respects_allow_binary(tmp_path):
    bom = tmp_path / "bom.json"
    bom.write_bytes(b'\xef\xbb\xbf{"character_color": "#112233"}')
    clean_bom, bad_bom = style.load_style_file(bom, allow_binary=False)
    assert bad_bom == [] and clean_bom == {"character_color": "#112233"}

    bin_path = tmp_path / "bot.style"
    bin_path.write_bytes(_encode_style_file({
        "style_name": "Private",
        "creator": "SecretUser",
        "character_color": ("color", 0.2, 0.4, 0.8, 1.0),
        "use_outline": True,
        "outline_color": ("color", 0.0, 0.0, 0.0, 1.0),
    }))
    clean, bad = style.load_style_file(bin_path, allow_binary=True)
    assert bad == [] and clean == {
        "character_color": "#3366cc",
        "use_outline": True,
        "outline_color": "#000000",
    }
    _, bad_json = style.load_style_file(bin_path, allow_binary=False)
    assert bad_json == ["style.json isn't JSON"]


def test_resolve_style_raises_value_error_consistently(tmp_path):
    from yomibench.render import resolve_style

    assert resolve_style(None) is None
    assert resolve_style("hustlebot")["character_color"] == "#f2f5f9"
    with pytest.raises(ValueError):
        resolve_style({"hitspark": "zzz"})
    bad_file = tmp_path / "bad.json"
    bad_file.write_text('{"hitspark": "zzz"}', encoding="utf-8")
    with pytest.raises(ValueError):
        resolve_style(bad_file)


def test_browser_js_decoder_and_validator_match_python(tmp_path):
    """Run the Submit page's exact JS Godot decoder & validator in Node when available."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    import importlib.util

    spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
    sb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sb)
    schema_json = sb._style_schema_json()

    # Extract the style functions from SUBMIT_JS directly so this tests the shipped code.
    js = sb.SUBMIT_JS
    start = js.index("const HEX = ")
    end = js.index("async function addStyleFile(")
    snippet = js[start:end]

    good_bin = _encode_style_file({
        **_to_godot_tree(style.HUSTLEBOT_STYLE),
        "extra_color_1": ("color", 1.5, 0.5, -0.2, 1.0),
        "creator": "PrivateHandle",
        "creator_id": "12345",
        "style_name": "Temp",
        "ivy_effect": False,
        "modifiers": [],
    })
    mod_bin = _encode_style_file({"character_color": ("color", 1.0, 0.0, 0.0, 1.0), "modifiers": ["mod1"]})
    proto_bin = _encode_style_file({"__proto__": "polluted", "character_color": ("color", 1.0, 0.0, 0.0, 1.0)})
    bin_file = tmp_path / "good.style"
    mod_file = tmp_path / "mod.style"
    proto_file = tmp_path / "proto.style"
    bin_file.write_bytes(good_bin)
    mod_file.write_bytes(mod_bin)
    proto_file.write_bytes(proto_bin)

    harness = f"""
const fs = require("fs");
const ST = {schema_json};
const mb = (n) => n + " B";
const document = {{ getElementById: () => ({{ textContent: JSON.stringify(ST) }}) }};
const root = {{ querySelector: () => null }};
const HEX = /^#[0-9a-fA-F]{{6}}(?:[0-9a-fA-F]{{2}})?$/;
{snippet[snippet.index("// --- YOMI Hustle"):]}
const goodBuf = new Uint8Array(fs.readFileSync({json.dumps(str(bin_file))}));
const decoded = decodeGodotStyle(goodBuf);
const res = checkStyle(decoded, true);
function errOf(fn) {{ try {{ fn(); return ""; }} catch (e) {{ return e.message; }} }}
const modErr = errOf(() => checkStyle(decodeGodotStyle(new Uint8Array(fs.readFileSync({json.dumps(str(mod_file))}))), true));
const protoErr = errOf(() => checkStyle(decodeGodotStyle(new Uint8Array(fs.readFileSync({json.dumps(str(proto_file))}))), true));
const enumErr = errOf(() => checkStyle({{ hitspark: "zzz" }}, false));
const floatIntErr = errOf(() => checkStyle({{ show_aura: true, aura_settings: {{ amount: 4.5 }} }}, false));
const customMissingErr = errOf(() => checkStyle({{ hitspark: "custom" }}, false));
const noopErr = errOf(() => checkStyle({{ auras: [] }}, false));
console.log(JSON.stringify({{ clean: res.clean, tags: res.tags, colors: res.colors, modErr, protoErr, enumErr, floatIntErr, customMissingErr, noopErr }}));
"""
    p = subprocess.run([node, "-e", harness], capture_output=True, text=True, check=True)
    got = json.loads(p.stdout)
    py_clean, py_bad = style.prepare_style(style.decode_godot_style(good_bin))
    assert py_bad == [] and got["clean"] == py_clean
    assert py_clean["extra_color_1"] == "#ff8000"
    assert "aura" in got["tags"] and "custom hitspark" in got["tags"]
    assert "mod modifiers" in got["modErr"]
    assert "unknown key" in got["protoErr"]
    assert "base-game option" in got["enumErr"]
    assert "whole number" in got["floatIntErr"]
    assert "custom_hitspark is missing" in got["customMissingErr"]
    assert "no active style settings" in got["noopErr"]
