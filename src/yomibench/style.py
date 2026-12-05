"""Arena bot styles: strict validation, sanitization, and Godot .style decoding.

A bot style is a purely cosmetic YOMI Hustle fighter style (character colors, outline, hitspark,
custom hitspark particles, and up to three aura particle layers). Styles never affect simulation or
replay verification; they are applied only when rendering Arena videos (mod/YomiBench/YomiRender.gd).

Players design styles in YOMI Hustle's built-in style editor, which saves Godot 3.x binary Variant
files (`*.style`). Those binaries are decoded in Python (or in the browser on the Submit page) into
clean, schema-validated `style.json` with personal metadata (`creator`, `creator_id`, `style_name`)
stripped and mod/DLC fields (`modifiers`, `mod_data`, `ivy_effect`) refused. Raw `.style` binaries
are never passed directly to Godot.

    python -m yomibench.style convert INPUT.style -o style.json
    python -m yomibench.style check style.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path
from typing import Any

MAX_STYLE_BYTES = 16 * 1024       # style.json on disk / Hugging Face (a full style is ~4-6 KB)
MAX_RAW_STYLE_BYTES = 64 * 1024   # raw Godot .style binary input before conversion
MAX_VARIANT_DEPTH = 8
MAX_VARIANT_ITEMS = 256
MAX_VARIANT_STRING = 256
MAX_AURAS = 3

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")

# Base-game style editor option allowlists (prevents missing-resource lookups and mod references).
HITSPARK_NAMES = frozenset({
    "", "default", "custom",
    "bash", "bash2", "bash3", "fire", "hearts", "petals", "coins", "dust", "acid", "elec",
})
CUSTOM_HITSPARK_SPRITES = frozenset({
    "", "none",
    "bash", "bash2", "bash3", "fire", "hearts", "petals", "acid", "elec",
})
PARTICLE_SHAPES = frozenset({
    "circle", "ellipse", "square", "triangle", "star", "heart", "arrow", "cross", "line",
    "diamond", "shine", "shine2", "elec",
    "hollow circle", "hollow ellipse", "hollow square", "checkerboard 1", "checkerboard 2",
    "hollow_circle", "hollow_ellipse", "hollow_square", "checkerboard_1", "checkerboard_2",
})
EMISSION_SHAPES = frozenset({"rectangle", "circle"})
ATTACH_LIMBS = frozenset({"", "Head", "LeftHand", "RightHand", "Hands", "LeftFoot", "RightFoot", "Feet", "Eyes"})
TRIGGER_ACTION_TYPES = frozenset({"Movement", "Defense", "Attack", "Special", "Super"})
PARTICLE_ENUMS: dict[str, frozenset[str]] = {
    "shape": PARTICLE_SHAPES,
    "emission_shape": EMISSION_SHAPES,
    "attach_limb": ATTACH_LIMBS,
    "trigger_action_type_value": TRIGGER_ACTION_TYPES,
}

COLOR_KEYS = ("character_color", "extra_color_1", "extra_color_2", "outline_color")
TOP_BOOL_KEYS = ("use_outline", "show_aura", "show_aura_2")
TOP_KEYS = {
    *COLOR_KEYS, *TOP_BOOL_KEYS,
    "hitspark", "custom_hitspark", "aura_settings", "aura_settings_2", "auras",
}
# Personal or editor-only metadata stripped when importing a player's .style file.
STRIP_ON_IMPORT = {"style_name", "creator", "creator_id", "allow_others_save", "character"}
MOD_KEYS = ("modifiers", "modifier_ids", "mod_data")

CUSTOM_HITSPARK_KEYS = {
    "sprite", "show_particles", "particles", "show_particles_2", "particles_2", "flip_when_facing_left",
}

PARTICLE_COLOR_KEYS = {"start_color", "end_color"}
PARTICLE_IDENT_KEYS = {"shape", "attach_limb", "emission_shape", "trigger_action_type_value"}
PARTICLE_BOOL_KEYS = {
    "attach_pair_mirror", "attach_position_only", "attach_consistent_side",
    "in_front", "local_coords", "cap_framerate", "flip_with_character",
    "custom_preprocess", "flip_shape", "random_flip",
    "disable_on_ko", "hide_when_inactive", "dynamic_triggers",
    "trigger_during_combo", "trigger_during_melee_attacks", "trigger_while_being_comboed",
    "trigger_low_health", "trigger_high_health", "trigger_super_level",
    "trigger_after_spawn_projectile", "trigger_projectiles_active",
    "trigger_after_take_damage", "trigger_after_opponent_take_damage",
    "trigger_after_perfect_parry", "trigger_after_burst",
    "triggers_inverted", "dynamic_one_shot", "preprocess_on_retrigger",
    "trigger_action_type", "trigger_during_install", "trigger_during_taunt",
    "trigger_during_parry_combo",
}
# Numeric bounds keep rendered particle load bounded so a style cannot stall video rendering.
PARTICLE_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "amount": (0, 128),
    "framerate": (0, 120),
    "trigger_during_combo_linger": (0, 1000),
    "trigger_during_melee_attacks_linger": (0, 1000),
    "trigger_while_being_comboed_linger": (0, 1000),
    "trigger_low_health_threshold": (0, 100),
    "trigger_low_health_linger": (0, 1000),
    "trigger_high_health_threshold": (0, 100),
    "trigger_high_health_linger": (0, 1000),
    "trigger_super_level_min": (0, 9),
    "trigger_super_level_linger": (0, 1000),
    "trigger_after_spawn_projectile_duration": (0, 1000),
    "trigger_projectiles_active_linger": (0, 1000),
    "trigger_after_take_damage_duration": (0, 1000),
    "trigger_after_opponent_take_damage_duration": (0, 1000),
    "trigger_after_perfect_parry_duration": (0, 1000),
    "trigger_after_burst_duration": (0, 1000),
    "trigger_action_type_linger": (0, 1000),
    "trigger_during_install_linger": (0, 1000),
    "trigger_during_taunt_linger": (0, 1000),
    "trigger_during_parry_combo_linger": (0, 1000),
}
PARTICLE_FLOAT_BOUNDS: dict[str, tuple[float, float]] = {
    "lifetime": (0.01, 10.0),
    "speed_scale": (0.0, 20.0),
    "explosiveness": (0.0, 1.0),
    "lifetime_randomness": (0.0, 1.0),
    "spread": (0.0, 360.0),
    "gravity_x": (-5000.0, 5000.0),
    "gravity_y": (-5000.0, 5000.0),
    "rect_size_x": (0.0, 500.0),
    "rect_size_y": (0.0, 500.0),
    "initial_velocity": (-5000.0, 5000.0),
    "initial_velocity_random": (0.0, 1.0),
    "linear_accel": (-5000.0, 5000.0),
    "linear_accel_random": (0.0, 1.0),
    "radial_accel": (-5000.0, 5000.0),
    "radial_accel_random": (0.0, 1.0),
    "tangential_accel": (-5000.0, 5000.0),
    "tangential_accel_random": (0.0, 1.0),
    "orbit_velocity": (-5000.0, 5000.0),
    "orbit_velocity_random": (0.0, 1.0),
    "start_scale": (0.0, 20.0),
    "end_scale": (0.0, 20.0),
    "scale_amount_random": (0.0, 1.0),
    "start_alpha": (0.0, 1.0),
    "end_alpha": (0.0, 1.0),
    "color_midpoint": (0.0, 1.0),
    "alpha_midpoint": (0.0, 1.0),
    "scale_midpoint": (0.0, 1.0),
    "transform_scale_x": (-20.0, 20.0),
    "transform_scale_y": (-20.0, 20.0),
    "transform_rotation": (-720.0, 720.0),
    "x_offset": (-500.0, 500.0),
    "y_offset": (-500.0, 500.0),
    "angle": (-720.0, 720.0),
    "angle_random": (0.0, 1.0),
    "angular_velocity": (-5000.0, 5000.0),
    "angular_velocity_random": (0.0, 1.0),
    "damping": (-5000.0, 5000.0),
    "damping_random": (0.0, 1.0),
    "emission_circle_radius": (0.0, 500.0),
    "custom_preprocess_value": (0.0, 10.0),
    "attach_eye_spacing": (-200.0, 200.0),
    "attach_eye_left_y_offset": (-200.0, 200.0),
    "attach_eye_right_y_offset": (-200.0, 200.0),
}
PARTICLE_KEYS = (
    PARTICLE_COLOR_KEYS | PARTICLE_IDENT_KEYS | PARTICLE_BOOL_KEYS
    | set(PARTICLE_INT_BOUNDS) | set(PARTICLE_FLOAT_BOUNDS) | {"direction"}
)

# HustleBot's signature native style (same values as mod/HustleBot/BotStyle.gd, in clean style.json form).
HUSTLEBOT_STYLE: dict[str, Any] = {
    "character_color": "#f2f5f9",
    "extra_color_1": "#3a9ae8",
    "extra_color_2": "#6f7a8f",
    "use_outline": True,
    "outline_color": "#16305c",
    "hitspark": "custom",
    "custom_hitspark": {
        "sprite": "bash",
        "show_particles": True,
        "particles": {
            "start_color": "#5ce6ff",
            "end_color": "#1458e8",
            "shape": "elec",
            "attach_limb": "",
            "attach_pair_mirror": True,
            "attach_position_only": True,
            "attach_consistent_side": True,
            "amount": 24,
            "lifetime": 0.9,
            "in_front": True,
            "local_coords": True,
            "speed_scale": 4.3,
            "cap_framerate": False,
            "framerate": 60,
            "explosiveness": 0.88,
            "lifetime_randomness": 0.24,
            "direction": [1.0, 0.0],
            "spread": 18.0,
            "gravity_x": 0.0,
            "gravity_y": 0.0,
            "rect_size_x": 22.0,
            "rect_size_y": 2.8,
            "initial_velocity": 74.0,
            "initial_velocity_random": 0.45,
            "linear_accel": 0.0,
            "linear_accel_random": 0.0,
            "radial_accel": 34.0,
            "radial_accel_random": 0.0,
            "tangential_accel": 0.0,
            "tangential_accel_random": 0.0,
            "orbit_velocity": 0.0,
            "orbit_velocity_random": 0.0,
            "start_scale": 2.25,
            "end_scale": 0.24,
            "scale_amount_random": 0.32,
            "start_alpha": 1.0,
            "end_alpha": 0.0,
            "color_midpoint": 0.54,
            "alpha_midpoint": 0.82,
            "scale_midpoint": 0.48,
            "transform_scale_x": 2.02,
            "transform_scale_y": 1.15,
            "transform_rotation": 0.0,
            "x_offset": 17.0,
            "y_offset": 0.0,
            "angle": 118.0,
            "angle_random": 0.34,
            "angular_velocity": 0.0,
            "angular_velocity_random": 0.0,
            "damping": 28.0,
            "damping_random": 0.0,
            "flip_with_character": True,
            "emission_shape": "rectangle",
            "emission_circle_radius": 4.0,
            "custom_preprocess": False,
            "custom_preprocess_value": 0.0,
            "flip_shape": False,
            "random_flip": True,
        },
        "show_particles_2": True,
        "particles_2": {
            "start_color": "#fff9c4",
            "end_color": "#ffbe12",
            "shape": "line",
            "attach_limb": "",
            "attach_pair_mirror": True,
            "attach_position_only": True,
            "attach_consistent_side": True,
            "amount": 16,
            "lifetime": 0.96,
            "in_front": True,
            "local_coords": True,
            "speed_scale": 5.8,
            "cap_framerate": False,
            "framerate": 60,
            "explosiveness": 0.46,
            "lifetime_randomness": 0.24,
            "direction": [1.0, 0.0],
            "spread": 15.0,
            "gravity_x": 0.0,
            "gravity_y": 0.0,
            "rect_size_x": 13.8,
            "rect_size_y": 4.5,
            "initial_velocity": 86.0,
            "initial_velocity_random": 0.36,
            "linear_accel": 0.0,
            "linear_accel_random": 0.0,
            "radial_accel": 27.0,
            "radial_accel_random": 0.0,
            "tangential_accel": 0.0,
            "tangential_accel_random": 0.0,
            "orbit_velocity": 0.0,
            "orbit_velocity_random": 0.0,
            "start_scale": 2.4,
            "end_scale": 0.65,
            "scale_amount_random": 0.42,
            "start_alpha": 1.0,
            "end_alpha": 0.0,
            "color_midpoint": 0.44,
            "alpha_midpoint": 0.84,
            "scale_midpoint": 0.48,
            "transform_scale_x": 1.35,
            "transform_scale_y": 1.15,
            "transform_rotation": 0.0,
            "x_offset": 13.8,
            "y_offset": 0.0,
            "angle": 134.0,
            "angle_random": 0.42,
            "angular_velocity": 0.0,
            "angular_velocity_random": 0.0,
            "damping": 24.0,
            "damping_random": 0.0,
            "flip_with_character": True,
            "emission_shape": "rectangle",
            "emission_circle_radius": 4.0,
            "custom_preprocess": False,
            "custom_preprocess_value": 0.0,
            "flip_shape": False,
            "random_flip": True,
        },
        "flip_when_facing_left": False,
    },
    "show_aura": True,
    "aura_settings": {
        "start_color": "#3a9ae8",
        "end_color": "#0f5fa8",
        "shape": "elec",
        "attach_limb": "",
        "attach_pair_mirror": True,
        "attach_position_only": True,
        "attach_consistent_side": True,
        "amount": 12,
        "lifetime": 0.55,
        "in_front": False,
        "local_coords": False,
        "speed_scale": 1.9,
        "cap_framerate": False,
        "framerate": 60,
        "explosiveness": 0.0,
        "lifetime_randomness": 0.5,
        "direction": [0.0, -1.0],
        "spread": 55.0,
        "gravity_x": 0.0,
        "gravity_y": 0.0,
        "rect_size_x": 11.0,
        "rect_size_y": 16.0,
        "initial_velocity": 20.0,
        "initial_velocity_random": 0.45,
        "linear_accel": 0.0,
        "linear_accel_random": 0.0,
        "radial_accel": 0.0,
        "radial_accel_random": 0.0,
        "tangential_accel": 0.0,
        "tangential_accel_random": 0.0,
        "orbit_velocity": 0.0,
        "orbit_velocity_random": 0.0,
        "start_scale": 0.95,
        "end_scale": 0.15,
        "scale_amount_random": 0.35,
        "start_alpha": 0.85,
        "end_alpha": 0.0,
        "color_midpoint": 0.5,
        "alpha_midpoint": 0.6,
        "scale_midpoint": 0.45,
        "transform_scale_x": 1.0,
        "transform_scale_y": 1.0,
        "transform_rotation": 0.0,
        "x_offset": 0.0,
        "y_offset": -14.0,
        "angle": 180.0,
        "angle_random": 1.0,
        "angular_velocity": 200.0,
        "angular_velocity_random": 0.8,
        "damping": 10.0,
        "damping_random": 0.0,
        "flip_with_character": True,
        "emission_shape": "rectangle",
        "emission_circle_radius": 10.0,
        "custom_preprocess": False,
        "custom_preprocess_value": 0.0,
        "flip_shape": False,
        "random_flip": True,
        "disable_on_ko": True,
        "hide_when_inactive": False,
        "dynamic_triggers": False,
        "trigger_during_combo": False,
        "trigger_during_combo_linger": 0,
        "trigger_during_melee_attacks": False,
        "trigger_during_melee_attacks_linger": 0,
        "trigger_while_being_comboed": False,
        "trigger_while_being_comboed_linger": 0,
        "trigger_low_health": False,
        "trigger_low_health_threshold": 30,
        "trigger_low_health_linger": 0,
        "trigger_high_health": False,
        "trigger_high_health_threshold": 70,
        "trigger_high_health_linger": 0,
        "trigger_super_level": False,
        "trigger_super_level_min": 1,
        "trigger_super_level_linger": 0,
        "trigger_after_spawn_projectile": False,
        "trigger_after_spawn_projectile_duration": 30,
        "trigger_projectiles_active": False,
        "trigger_projectiles_active_linger": 0,
        "trigger_after_take_damage": False,
        "trigger_after_take_damage_duration": 30,
        "trigger_after_opponent_take_damage": False,
        "trigger_after_opponent_take_damage_duration": 30,
        "trigger_after_perfect_parry": False,
        "trigger_after_perfect_parry_duration": 30,
        "trigger_after_burst": False,
        "trigger_after_burst_duration": 30,
        "triggers_inverted": False,
        "attach_eye_spacing": 6.0,
        "attach_eye_left_y_offset": 0.0,
        "attach_eye_right_y_offset": 0.0,
        "dynamic_one_shot": False,
        "preprocess_on_retrigger": False,
        "trigger_action_type": False,
        "trigger_action_type_value": "Attack",
        "trigger_action_type_linger": 0,
        "trigger_during_install": False,
        "trigger_during_install_linger": 0,
        "trigger_during_taunt": False,
        "trigger_during_taunt_linger": 0,
        "trigger_during_parry_combo": False,
        "trigger_during_parry_combo_linger": 0,
    },
    "show_aura_2": False,
    "aura_settings_2": None,
    "auras": [
        {"show": True, "settings": None},
        {"show": False, "settings": None},
        {"show": False, "settings": None},
    ],
}


def _color_to_hex(r: float, g: float, b: float, a: float) -> str:
    """Convert Godot float RGBA (which can slightly overshoot [0, 1]) into #rrggbb or #rrggbbaa."""
    vals = []
    for c in (r, g, b, a):
        if not math.isfinite(c):
            raise ValueError("style contains a non-finite color channel")
        vals.append(max(0, min(255, int(round(c * 255.0)))))
    if vals[3] >= 255:
        return f"#{vals[0]:02x}{vals[1]:02x}{vals[2]:02x}"
    return f"#{vals[0]:02x}{vals[1]:02x}{vals[2]:02x}{vals[3]:02x}"


def decode_godot_style(data: bytes) -> dict[str, Any]:
    """Decode a Godot 3.x `File.store_var()` `.style` binary into a plain Python dictionary.

    Only primitive Variant types are accepted (Nil, Bool, Int, Real, String, Vector2, Color,
    Dictionary, Array). Godot Objects and unknown types are refused.
    """
    if len(data) < 8:
        raise ValueError("file is too short to be a Godot .style file")
    if len(data) > MAX_RAW_STYLE_BYTES:
        raise ValueError(f"style file is {len(data)} bytes; the limit is {MAX_RAW_STYLE_BYTES}")
    total_len = struct.unpack_from("<I", data, 0)[0]
    if total_len + 4 != len(data):
        raise ValueError("not a valid Godot .style file (length header mismatch)")
    pos = 4

    def need(n: int) -> None:
        if pos + n > len(data):
            raise ValueError("truncated Godot .style file")

    def read_u32() -> int:
        nonlocal pos
        need(4)
        v = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        return v

    def read_i32() -> int:
        nonlocal pos
        need(4)
        v = struct.unpack_from("<i", data, pos)[0]
        pos += 4
        return v

    def read_i64() -> int:
        nonlocal pos
        need(8)
        v = struct.unpack_from("<q", data, pos)[0]
        pos += 8
        return v

    def read_f32() -> float:
        nonlocal pos
        need(4)
        v = struct.unpack_from("<f", data, pos)[0]
        pos += 4
        if not math.isfinite(v):
            raise ValueError("style contains a non-finite number")
        return v

    def read_f64() -> float:
        nonlocal pos
        need(8)
        v = struct.unpack_from("<d", data, pos)[0]
        pos += 8
        if not math.isfinite(v):
            raise ValueError("style contains a non-finite number")
        return v

    def read_var(depth: int) -> Any:
        nonlocal pos
        if depth > MAX_VARIANT_DEPTH:
            raise ValueError("style nesting is too deep")
        header = read_u32()
        base = header & 0xFFFF
        flags = header >> 16
        if base == 0:    # NIL
            return None
        if base == 1:    # BOOL
            return bool(read_u32())
        if base == 2:    # INT
            return read_i64() if (flags & 1) else read_i32()
        if base == 3:    # REAL
            return round(read_f64() if (flags & 1) else read_f32(), 6)
        if base == 4:    # STRING
            n = read_u32()
            if n > MAX_VARIANT_STRING:
                raise ValueError("style string is too long")
            padded = (n + 3) & ~3
            need(padded)
            try:
                s = data[pos:pos + n].decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError("style contains invalid UTF-8 text") from None
            pos += padded
            return s
        if base == 5:    # VECTOR2
            return [round(read_f32(), 6), round(read_f32(), 6)]
        if base == 14:   # COLOR
            return _color_to_hex(read_f32(), read_f32(), read_f32(), read_f32())
        if base == 18:   # DICTIONARY
            cnt = read_u32() & 0x7FFFFFFF
            if cnt > MAX_VARIANT_ITEMS:
                raise ValueError("style dictionary has too many entries")
            out: dict[str, Any] = {}
            for _ in range(cnt):
                k = read_var(depth + 1)
                if not isinstance(k, str):
                    raise ValueError("style dictionary keys must be strings")
                out[k] = read_var(depth + 1)
            return out
        if base == 19:   # ARRAY
            cnt = read_u32() & 0x7FFFFFFF
            if cnt > MAX_VARIANT_ITEMS:
                raise ValueError("style array has too many entries")
            return [read_var(depth + 1) for _ in range(cnt)]
        raise ValueError(f"unsupported Godot Variant type {base} in .style file")

    val = read_var(0)
    if pos != len(data):
        raise ValueError("unexpected trailing bytes in Godot .style file")
    if not isinstance(val, dict):
        raise ValueError("the .style file does not hold a style dictionary")
    return val


def _is_finite_number(v: object) -> bool:
    if type(v) is int:
        return True
    return isinstance(v, float) and math.isfinite(v)


def _in_int_bounds(v: object, lo: int, hi: int) -> int | None:
    """Return int(v) if v is an exact integer in [lo, hi], without converting huge ints to float."""
    if type(v) is int:
        return v if lo <= v <= hi else None
    if isinstance(v, float) and math.isfinite(v) and v.is_integer() and lo <= v <= hi:
        return int(v)
    return None


def _in_float_bounds(v: object, lo: float, hi: float) -> float | None:
    """Return rounded float(v) if v is a finite number in [lo, hi], safe for huge Python ints."""
    if type(v) is int:
        if not (lo <= v <= hi):
            return None
        return round(float(v), 6)
    if isinstance(v, float) and math.isfinite(v) and lo <= v <= hi:
        return round(v, 6)
    return None


def _check_color(v: object, path: str, bad: list[str]) -> str | None:
    if v is None:
        return None
    if not isinstance(v, str) or not HEX_COLOR.fullmatch(v):
        bad.append(f"{path}: expected a #RRGGBB or #RRGGBBAA hex color (or null)")
        return None
    return v.lower()


def _check_enum(v: object, allowed: frozenset[str], path: str, bad: list[str], *, allow_none: bool = False) -> str | None:
    if v is None and allow_none:
        return None
    if not isinstance(v, str) or v not in allowed:
        bad.append(f"{path}: unknown base-game option")
        return None
    return v


def _check_bool(v: object, path: str, bad: list[str]) -> bool:
    if type(v) is not bool:
        bad.append(f"{path}: expected true or false")
        return False
    return v


def _check_particle(raw: object, path: str, bad: list[str]) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        bad.append(f"{path}: expected a particle settings object (or null)")
        return None
    extra = sorted(set(raw) - PARTICLE_KEYS)
    if extra:
        bad.append(f"{path}: unknown particle keys {', '.join(repr(k[:30]) for k in extra[:5])}")
        return None
    clean: dict[str, Any] = {}
    for k, v in raw.items():
        kp = f"{path}.{k}"
        if k in PARTICLE_COLOR_KEYS:
            clean[k] = _check_color(v, kp, bad)
        elif k in PARTICLE_ENUMS:
            clean[k] = _check_enum(v, PARTICLE_ENUMS[k], kp, bad)
        elif k in PARTICLE_BOOL_KEYS:
            clean[k] = _check_bool(v, kp, bad)
        elif k == "direction":
            if not isinstance(v, list) or len(v) != 2:
                bad.append(f"{kp}: expected a [x, y] direction with values in [-10, 10]")
            else:
                x = _in_float_bounds(v[0], -10.0, 10.0)
                y = _in_float_bounds(v[1], -10.0, 10.0)
                if x is None or y is None:
                    bad.append(f"{kp}: expected a [x, y] direction with values in [-10, 10]")
                else:
                    clean[k] = [x, y]
        elif k in PARTICLE_INT_BOUNDS:
            lo, hi = PARTICLE_INT_BOUNDS[k]
            iv = _in_int_bounds(v, lo, hi)
            if iv is None:
                bad.append(f"{kp}: expected a whole number in [{lo}, {hi}]")
            else:
                clean[k] = iv
        elif k in PARTICLE_FLOAT_BOUNDS:
            lo, hi = PARTICLE_FLOAT_BOUNDS[k]
            fv = _in_float_bounds(v, lo, hi)
            if fv is None:
                bad.append(f"{kp}: expected a finite number in [{lo:g}, {hi:g}]")
            else:
                clean[k] = fv
    return clean


def _check_custom_hitspark(raw: object, bad: list[str]) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        bad.append("custom_hitspark: expected an object (or null)")
        return None
    extra = sorted(set(raw) - CUSTOM_HITSPARK_KEYS)
    if extra:
        bad.append(f"custom_hitspark: unknown keys {', '.join(repr(k[:30]) for k in extra[:5])}")
        return None
    clean: dict[str, Any] = {}
    if "sprite" in raw:
        clean["sprite"] = _check_enum(raw["sprite"], CUSTOM_HITSPARK_SPRITES, "custom_hitspark.sprite", bad, allow_none=True)
    for bk in ("show_particles", "show_particles_2", "flip_when_facing_left"):
        if bk in raw:
            clean[bk] = _check_bool(raw[bk], f"custom_hitspark.{bk}", bad)
    for pk in ("particles", "particles_2"):
        if pk in raw:
            clean[pk] = _check_particle(raw[pk], f"custom_hitspark.{pk}", bad)
    return clean


def _check_auras(raw: object, bad: list[str]) -> list[dict[str, Any]] | None:
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > MAX_AURAS:
        bad.append(f"auras: expected a list of at most {MAX_AURAS} aura slots")
        return None
    out: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict) or set(item) - {"show", "settings"}:
            bad.append(f"auras[{i}]: expected an object with only 'show' and 'settings'")
            continue
        slot: dict[str, Any] = {}
        if "show" in item:
            slot["show"] = _check_bool(item["show"], f"auras[{i}].show", bad)
        if "settings" in item:
            slot["settings"] = _check_particle(item["settings"], f"auras[{i}].settings", bad)
        out.append(slot)
    return out


def validate_style(raw: object) -> tuple[dict[str, Any] | None, list[str]]:
    """Strictly validate a style JSON object (server-side check for bots/NAME/style.json).

    Returns `(normalized_style, [])` when valid, or `(None, problems)` when invalid.
    """
    if not isinstance(raw, dict):
        return None, ["style.json must be a JSON object"]
    bad: list[str] = []
    for mk in MOD_KEYS:
        if mk in raw and raw[mk]:
            bad.append("style uses custom mod data or modifiers; only base-game styles are allowed")
            break
    if raw.get("ivy_effect"):
        bad.append("style: ivy_effect is not allowed")
    for pk in ("creator", "creator_id"):
        if pk in raw and raw[pk]:
            bad.append(f"style: remove {pk} before submitting (no player names or IDs)")
    allowed = TOP_KEYS | set(MOD_KEYS) | {"ivy_effect"}
    extra = sorted(set(raw) - allowed)
    if extra:
        bad.append(f"style: unknown keys {', '.join(repr(k[:30]) for k in extra[:5])}")
    if bad:
        return None, bad

    clean: dict[str, Any] = {}
    for ck in COLOR_KEYS:
        if ck in raw:
            clean[ck] = _check_color(raw[ck], ck, bad)
    for bk in TOP_BOOL_KEYS:
        if bk in raw:
            clean[bk] = _check_bool(raw[bk], bk, bad)
    if "hitspark" in raw:
        clean["hitspark"] = _check_enum(raw["hitspark"], HITSPARK_NAMES, "hitspark", bad, allow_none=True)
    if "custom_hitspark" in raw:
        clean["custom_hitspark"] = _check_custom_hitspark(raw["custom_hitspark"], bad)
    if "aura_settings" in raw:
        clean["aura_settings"] = _check_particle(raw["aura_settings"], "aura_settings", bad)
    if "aura_settings_2" in raw:
        clean["aura_settings_2"] = _check_particle(raw["aura_settings_2"], "aura_settings_2", bad)
    if "auras" in raw:
        clean["auras"] = _check_auras(raw["auras"], bad)

    if bad:
        return None, bad
    if clean.get("hitspark") == "custom" and not isinstance(clean.get("custom_hitspark"), dict):
        return None, ["hitspark is 'custom' but custom_hitspark is missing"]
    has_visual = (
        any(bool(clean.get(ck)) for ck in COLOR_KEYS)
        or bool(clean.get("use_outline"))
        or bool(clean.get("hitspark"))
        or bool(clean.get("show_aura") and clean.get("aura_settings"))
        or bool(clean.get("show_aura_2") and clean.get("aura_settings_2"))
        or any(isinstance(a, dict) and a.get("show") and a.get("settings") for a in (clean.get("auras") or []))
    )
    if not has_visual:
        return None, ["style.json has no active style settings"]
    if len(encode_style_json(clean)) > MAX_STYLE_BYTES:
        return None, [f"style.json is larger than {MAX_STYLE_BYTES} bytes"]
    return clean, []


def prepare_style(raw: object) -> tuple[dict[str, Any] | None, list[str]]:
    """Prepare a style imported from a game `.style` file for Arena submission.

    Strips personal/editor-only metadata (`style_name`, `creator`, `creator_id`,
    `allow_others_save`, `character`) and empty mod placeholders, then runs `validate_style`.
    """
    if not isinstance(raw, dict):
        return None, ["style must be a dictionary"]
    trimmed = {k: v for k, v in raw.items() if k not in STRIP_ON_IMPORT}
    return validate_style(trimmed)


def encode_style_json(style: dict[str, Any]) -> bytes:
    """Canonical compact UTF-8 JSON bytes for a validated style."""
    return (json.dumps(style, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def style_sha256(style: dict[str, Any]) -> str:
    return hashlib.sha256(encode_style_json(style)).hexdigest()


def style_summary(style: dict[str, Any]) -> dict[str, Any]:
    """Compact summary stored in bundle.json / shown on a bot's site page."""
    auras = style.get("auras") or []
    has_aura = bool(
        (style.get("show_aura") and style.get("aura_settings"))
        or (style.get("show_aura_2") and style.get("aura_settings_2"))
        or any(isinstance(a, dict) and a.get("show") and a.get("settings") for a in auras)
    )
    ch = style.get("custom_hitspark")
    has_custom_hitspark = bool(style.get("hitspark") == "custom" and isinstance(ch, dict))
    out: dict[str, Any] = {
        "has_aura": has_aura,
        "has_custom_hitspark": has_custom_hitspark,
    }
    for ck in COLOR_KEYS:
        if style.get(ck):
            out[ck] = style[ck]
    if style.get("use_outline"):
        out["use_outline"] = True
    if style.get("hitspark"):
        out["hitspark"] = style["hitspark"]
    return out


def _merge_particle(p: dict[str, Any] | None, *, aura: bool) -> dict[str, Any] | None:
    """Fill omitted keys in a particle dict from complete defaults so Godot never reads missing keys."""
    if p is None:
        return None
    base_src = HUSTLEBOT_STYLE["aura_settings"] if aura else HUSTLEBOT_STYLE["custom_hitspark"]["particles"]
    base = json.loads(json.dumps(base_src))
    base.update(p)
    return base


def hydrate_for_render(style: dict[str, Any]) -> dict[str, Any]:
    """Build the JSON payload passed to YomiRender.gd (complete particle defaults + synced aura slots)."""
    clean, bad = validate_style(style)
    if bad or clean is None:
        raise ValueError("; ".join(bad) or "invalid style")
    out = json.loads(json.dumps(clean))
    if isinstance(out.get("custom_hitspark"), dict):
        ch = out["custom_hitspark"]
        ch.setdefault("sprite", "bash")
        ch.setdefault("show_particles", False)
        ch.setdefault("show_particles_2", False)
        ch.setdefault("flip_when_facing_left", False)
        ch["particles"] = _merge_particle(ch.get("particles"), aura=False)
        ch["particles_2"] = _merge_particle(ch.get("particles_2"), aura=False)
    if "aura_settings" in out:
        out["aura_settings"] = _merge_particle(out.get("aura_settings"), aura=True)
    if "aura_settings_2" in out:
        out["aura_settings_2"] = _merge_particle(out.get("aura_settings_2"), aura=True)
    # Sync legacy aura_settings / aura_settings_2 with the 3-slot `auras` array so every
    # base-game aura path renders consistently (matches mod/HustleBot/BotStyle.gd).
    auras = out.get("auras")
    if isinstance(auras, list):
        for slot in auras:
            if isinstance(slot, dict) and slot.get("settings") is not None:
                slot["settings"] = _merge_particle(slot["settings"], aura=True)
        while len(auras) < MAX_AURAS:
            auras.append({"show": False, "settings": None})
        if out.get("show_aura") and out.get("aura_settings") and not auras[0].get("settings"):
            auras[0]["show"] = True
            auras[0]["settings"] = json.loads(json.dumps(out["aura_settings"]))
        elif auras[0].get("show") and auras[0].get("settings") and not out.get("aura_settings"):
            out["show_aura"] = True
            out["aura_settings"] = json.loads(json.dumps(auras[0]["settings"]))
        if out.get("show_aura_2") and out.get("aura_settings_2") and not auras[1].get("settings"):
            auras[1]["show"] = True
            auras[1]["settings"] = json.loads(json.dumps(out["aura_settings_2"]))
        elif auras[1].get("show") and auras[1].get("settings") and not out.get("aura_settings_2"):
            out["show_aura_2"] = True
            out["aura_settings_2"] = json.loads(json.dumps(auras[1]["settings"]))
        out["auras"] = auras
    elif out.get("show_aura") and out.get("aura_settings"):
        out["auras"] = [
            {"show": True, "settings": json.loads(json.dumps(out["aura_settings"]))},
            {"show": bool(out.get("show_aura_2") and out.get("aura_settings_2")),
             "settings": json.loads(json.dumps(out["aura_settings_2"])) if out.get("aura_settings_2") else None},
            {"show": False, "settings": None},
        ]
    out.update({
        "style_name": "",
        "ivy_effect": False,
        "creator": "",
        "creator_id": "",
        "modifiers": [],
        "modifier_ids": [],
        "mod_data": {},
        "allow_others_save": False,
    })
    return out


def load_style_file(path: Path, *, allow_binary: bool = True) -> tuple[dict[str, Any] | None, list[str]]:
    """Read and validate a `style.json` (or, when `allow_binary=True`, a Godot `.style` file)."""
    if not path.is_file():
        return None, ["no style file"]
    limit = MAX_RAW_STYLE_BYTES if allow_binary else MAX_STYLE_BYTES
    size = path.stat().st_size
    if size > limit:
        return None, [f"style file is {size} bytes; the limit is {limit}"]
    raw_bytes = path.read_bytes()
    json_bytes = raw_bytes[3:] if raw_bytes.startswith(b"\xef\xbb\xbf") else raw_bytes
    is_json = json_bytes.lstrip().startswith(b"{")
    if not is_json:
        if not allow_binary:
            return None, ["style.json isn't JSON"]
        try:
            decoded = decode_godot_style(raw_bytes)
        except ValueError as e:
            return None, [f"style: {e}"]
        return prepare_style(decoded)
    if size > MAX_STYLE_BYTES:
        return None, [f"style.json is {size} bytes; the limit is {MAX_STYLE_BYTES}"]
    try:
        parsed = json.loads(json_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None, ["style.json isn't valid UTF-8 JSON"]
    return validate_style(parsed)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Convert and validate YOMI Hustle bot styles for the Arena.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    cv = sub.add_parser("convert", help="convert a Godot .style file to clean style.json")
    cv.add_argument("input", type=Path)
    cv.add_argument("-o", "--out", type=Path, help="output path (default: print to stdout)")
    ck = sub.add_parser("check", help="validate a style.json (or .style) file")
    ck.add_argument("input", type=Path)
    ck.add_argument("--json-only", action="store_true", help="require JSON (refuse binary .style)")
    args = ap.parse_args(argv)
    clean, bad = load_style_file(args.input, allow_binary=not getattr(args, "json_only", False))
    if bad or clean is None:
        print("not valid:\n" + "\n".join(f"- {b}" for b in bad), file=sys.stderr)
        return 1
    if args.cmd == "convert":
        text = json.dumps(clean, indent=2, sort_keys=True) + "\n"
        if args.out:
            args.out.write_text(text, encoding="utf-8")
            print(f"wrote {args.out} ({len(encode_style_json(clean))} bytes, sha256 {style_sha256(clean)[:12]})")
        else:
            sys.stdout.write(text)
    else:
        print(f"valid ({len(encode_style_json(clean))} bytes, sha256 {style_sha256(clean)[:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
