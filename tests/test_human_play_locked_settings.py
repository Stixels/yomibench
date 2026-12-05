"""Locked settings (human_play.Session lock_settings, --lock-settings): ranked-only builds lock match settings."""
from types import SimpleNamespace

import pytest

from yomibench.human_play import SETTINGS_PRESETS, Session

# The sim's standard settings (the game's lobby defaults), clock keys included.
STANDARD = {"stage_width": 800, "game_length": 3600, "starting_meter": "0", "ceiling_height": 800,
            "has_ceiling": False, "timer_mode": "none", "turn_time": 30, "turn_min_length": 5,
            "increment_starting_time": 300, "increment_per_turn": 5, "increment_max_time": 600}
RANKED_MATCH = {**STANDARD, "stage_width": 600.0, "game_length": 3000.0, "starting_meter": "1.5",
                "ceiling_height": 500.0, "has_ceiling": True, "timer_mode": "chess", "turn_time": 15.0,
                "turn_min_length": 15.0}  # as the mod sends it (JSON numbers arrive as floats)


class StubEngine:
    """The sim's settings protocol only: hello's standard settings; new_match takes every override."""

    def hello(self):
        return {"match_settings": dict(STANDARD), "characters": ["Ninja", "Cowboy"]}

    def new_match(self, p1, p2, seed, settings=None):
        return SimpleNamespace(state={}, settings=settings)

    def close(self):
        pass


def _session(tmp_path, **kw):
    return Session("stub", 7, tmp_path, engine_factory=StubEngine, bot_factory=lambda spec: SimpleNamespace(name=spec),
                   settings="ranked", log=lambda m: None, **kw)


def _start(s, settings, options=None):
    return s.handle({"type": "match_start", "p1": "Ninja", "p2": "Cowboy", "seed": 1, "settings": settings,
                     "options": options or {}})


def test_unlocked_offers_both_presets_and_the_timer_switch(tmp_path):
    s = _session(tmp_path)
    hello = s.handle({"type": "hello", "protocol": 1})
    assert set(hello["settings_presets"]) == set(SETTINGS_PRESETS) and hello["settings_locked"] is False
    assert "turn_timer" not in hello["options"]  # the panel's default: the preset's own timer
    assert _start(s, STANDARD, {"settings": "standard", "turn_timer": False})["ok"] is True


def test_locked_offers_ranked_only_with_its_clock(tmp_path):
    s = _session(tmp_path, lock_settings=True)
    hello = s.handle({"type": "hello", "protocol": 1})
    assert hello["settings_locked"] is True
    assert hello["settings_presets"] == {"ranked": SETTINGS_PRESETS["ranked"]}
    assert hello["options"]["settings"] == "ranked" and hello["options"]["turn_timer"] is True
    r = _start(s, RANKED_MATCH, {"settings": "ranked", "turn_timer": True})
    assert r["ok"] is True and r["settings_preset"] == "ranked"
    assert s.game.timer is not None and s.game.options["turn_timer"] is True


@pytest.mark.parametrize("settings, options", [
    (STANDARD, {}),                                              # an older panel's standard settings
    ({**RANKED_MATCH, "timer_mode": "none"}, {}),                # ranked with the turn timer off
    ({**RANKED_MATCH, "turn_time": 3.0}, {}),                    # a shorter bank
    (RANKED_MATCH, {"turn_timer": False}),                       # the timer option off
    (RANKED_MATCH, {"settings": "standard"}),                    # the standard preset by name
])
def test_locked_refuses_any_other_settings_or_clock(tmp_path, settings, options):
    s = _session(tmp_path, lock_settings=True)
    r = _start(s, settings, options)
    assert r["type"] == "error" and ("ranked settings only" in r["message"] or "must be one of ranked" in r["message"])
    assert s.game is None  # refused before any game starts or is written


def test_lock_settings_flag_reaches_the_session():
    import argparse

    from yomibench.human_launch import session_kwargs
    from yomibench.human_play import add_play_args

    ap = argparse.ArgumentParser()
    add_play_args(ap)
    bot = SimpleNamespace(label="b", model=None)
    assert session_kwargs(ap.parse_args([]), bot)["lock_settings"] is False
    assert session_kwargs(ap.parse_args(["--lock-settings"]), bot)["lock_settings"] is True
