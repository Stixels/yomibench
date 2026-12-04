"""Tests for the human-play anytime search, chess-clock floor, and mixed pick floor fixes:
1. Session._on_decision chess-clock floor guarantee (bank mode never gives less than floor mode).
2. Base-action 2% pick floor in "mixed" play (bounded total drop, preserves split variants & Burst, leaves "strongest").
3. Deep ladder: Stage-2 widen margin_k cap + mini-budget continuing to Stage 3, finer K ladder, budget-skip.
"""
from __future__ import annotations

import random
import time
from types import SimpleNamespace

import pytest

from yomibench import anytime
from yomibench.anytime import (
    Clock,
    Deepener,
    WIDEN_MARGIN_K,
    answer_within,
    bank_budget,
    bank_deep_s,
    bank_refine_s,
    widened,
)
from yomibench.bots import FactorExplore, MatrixBot
from yomibench.engine import Candidate
from yomibench.human_play import (
    MIXED_ACTION_FLOOR,
    MIXED_MAX_DROP,
    Session,
    _matrix_info,
    floor_mixed_strategy,
    pick_index,
)

FLOOR = answer_within(15.0)  # 12.75 s


def _toy_position(moves=((2, 3), (4, 1), (0, 6))):
    from yomibench.engine import connect

    e = connect("toy")
    obs = e.new_match("A", "B", 1)
    for a, b in moves:
        obs = e.step(a, b)
    return e, obs


# --- 1. Chess-clock floor guarantee (exercising real Session._on_decision) ----------------------------------------


STANDARD_SETTINGS = {
    "stage_width": 800, "game_length": 3600, "starting_meter": "0",
    "ceiling_height": 800, "has_ceiling": False, "timer_mode": "none",
    "turn_time": 30, "turn_min_length": 5, "increment_starting_time": 300,
    "increment_per_turn": 5, "increment_max_time": 600,
}
RANKED_SETTINGS = {
    **STANDARD_SETTINGS, "stage_width": 600, "game_length": 3000, "starting_meter": "1.5",
    "ceiling_height": 500, "has_ceiling": True, "timer_mode": "chess",
    "turn_time": 15, "turn_min_length": 15, "increment_starting_time": 0,
    "increment_per_turn": 7, "increment_max_time": 0,
}


def _make_chess_session(tmp_path, captured_clocks: list[Clock], actionable=(True, True)):
    """A real Session backed by a minimal stub engine so _on_decision's real clock logic runs end-to-end."""

    class _StubEngine:
        def __init__(self):
            self._obs = SimpleNamespace(
                turn=0, done=False, state={"tick": 0, "players": [{}, {}], "objects": []},
                actionable=actionable,
                candidates=(
                    (Candidate(0, "Continue", None, None), Candidate(1, "Jab", None, None)),
                    (Candidate(0, "Continue", None, None), Candidate(1, "Jab", None, None)),
                ),
                settings=dict(RANKED_SETTINGS),
            )

        def hello(self):
            return {"match_settings": dict(STANDARD_SETTINGS), "characters": ["Ninja", "Cowboy"]}

        def new_match(self, p1, p2, seed, settings=None):
            self._obs.settings = settings
            return self._obs

        def _call(self, cmd, **_kw):
            return {"detail": self._obs.state}

        def observe(self, detail=False):
            return self._obs

        def step_raw(self, inputs):
            self._obs.turn += 1
            self._obs.state = {"tick": self._obs.turn, "players": [{}, {}], "objects": []}
            return self._obs

        def close(self):
            pass

    sess = Session(
        "stub", 7, tmp_path,
        engine_factory=_StubEngine,
        bot_factory=lambda _spec: MatrixBot(search="oracle"),
        settings="ranked", log=lambda _m: None,
    )
    sess.handle({"type": "hello", "protocol": 1})
    start_resp = sess.handle({
        "type": "match_start", "p1": "Ninja", "p2": "Cowboy", "seed": 1,
        "settings": dict(RANKED_SETTINGS),
        "options": {"settings": "ranked", "turn_timer": True, "think_until_lockin": True},
    })
    assert start_resp.get("ok") is True and start_resp.get("settings_preset") == "ranked", start_resp

    def fake_anytime(_g, _obs, clock, *, deep, available):
        captured_clocks.append(clock)
        # Simulate stage 1 finishing immediately so start_deep() runs cleanly
        clock.start_deep()
        info = {
            "n_candidates": 2, "n_base": 2, "strategy": [], "value": 0.0,
            "pick": {"action": "Continue", "data": None, "extra": None},
            "pick_index": 0, "pick_style": "mixed", "path": "full",
        }
        return info, {"stage": 1, "label": "full search", "pairs": 0, "stopped": "done"}

    sess._anytime = fake_anytime  # type: ignore[method-assign]
    return sess


@pytest.mark.parametrize("bank", [900.0, 570.0, 316.0, 315.0, 160.0, 100.0, 73.5, 72.76, 72.75, 70.0, 15.0])
def test_session_on_decision_never_gives_less_than_floor(tmp_path, bank):
    clocks: list[Clock] = []
    sess = _make_chess_session(tmp_path, clocks, actionable=(True, True))
    sess.handle({"type": "decision", "turn": 0, "bot_clock_s": bank, "snapshot": {"tick": 0, "players": [{}, {}]}})
    assert len(clocks) == 1
    clk = clocks[0]
    bot_clock = sess.game.pending["bot"]["clock"]
    window = min(clk.cap_at, clk.hard_at) - clk.t0
    assert window >= FLOOR - 0.05
    mode, _ = bank_budget(bank, 15.0)
    if mode == "bank":
        assert clk.refine_at - clk.t0 >= FLOOR - 1e-6
        if bank_deep_s(bank) <= FLOOR:
            assert clk.deep_min_at is not None
            assert clk.deep_min_at - clk.t0 == pytest.approx(FLOOR, abs=1e-6)
            assert bot_clock["deep_min_s"] == pytest.approx(FLOOR, abs=1e-3)
        else:
            assert clk.deep_min_at is None
            assert bot_clock["deep_min_s"] is None
    else:
        assert clk.refine_at is None and clk.deep_min_at is None
        assert bot_clock["deep_min_s"] is None


def test_session_routine_turns_shortcut_above_315_and_keep_floor_at_or_below_315(tmp_path):
    clocks_hi: list[Clock] = []
    sess_hi = _make_chess_session(tmp_path / "hi", clocks_hi, actionable=(False, True))
    sess_hi.handle({"type": "decision", "turn": 0, "bot_clock_s": 500.0, "snapshot": {"tick": 0, "players": [{}, {}]}})
    clk_hi = clocks_hi[0]
    assert clk_hi.deep_kind == "routine" and clk_hi.deep_after == 0.0 and clk_hi.deep_min_at is None
    assert clk_hi.cap_at - clk_hi.deep_from == pytest.approx(0.0, abs=0.05)

    clocks_lo: list[Clock] = []
    sess_lo = _make_chess_session(tmp_path / "lo", clocks_lo, actionable=(False, True))
    sess_lo.handle({"type": "decision", "turn": 0, "bot_clock_s": 120.0, "snapshot": {"tick": 0, "players": [{}, {}]}})
    clk_lo = clocks_lo[0]
    assert clk_lo.deep_kind == "routine" and clk_lo.deep_after == 0.0
    assert clk_lo.deep_min_at is not None
    assert clk_lo.cap_at - clk_lo.t0 == pytest.approx(FLOOR, abs=0.05)
    assert sess_lo.game.pending["bot"]["clock"]["deep_min_s"] == pytest.approx(FLOOR, abs=1e-3)


def test_simulated_120_turn_session_drain_never_starves_below_floor(tmp_path):
    clocks: list[Clock] = []
    sess = _make_chess_session(tmp_path, clocks, actionable=(True, True))
    timer = anytime.GameTimer("chess", 15.0, 15.0, 0.0, 0.0, 0.0)
    dummy_inputs = [{"action": "Continue", "data": None, "extra": None}] * 2
    for turn in range(120):
        bank = timer.available()
        msg = {"type": "decision", "turn": turn, "bot_clock_s": bank, "snapshot": {"tick": turn, "players": [{}, {}]}}
        if turn > 0:
            msg["inputs"] = dummy_inputs
        resp = sess.handle(msg)
        assert resp.get("type") == "pick", resp
        clk = clocks[-1]
        window = min(clk.cap_at, clk.hard_at) - clk.t0
        assert window >= FLOOR - 0.05, f"turn {turn} bank {bank:.1f}s gave {window:.2f}s < {FLOOR}s"
        if bank_budget(bank, 15.0)[0] == "bank":
            assert clk.refine_at - clk.t0 >= FLOOR - 1e-6
        timer.spend(min(window, 10.0 if turn % 3 != 0 else 0.7))


# --- 2. Base-action 2% pick floor in "mixed" mode -----------------------------------------------------------------


def test_mixed_pick_floor_drops_solver_dust_and_preserves_variant_ratios():
    actions = ["Dash", "Dash", "ImpaleTeleport", "ImpaleTeleport", "SuperJump", "SuperJump"]
    strat = [0.003, 0.001, 0.55, 0.05, 0.25, 0.146]
    floored = floor_mixed_strategy(strat, actions)
    assert MIXED_ACTION_FLOOR == 0.02 and MIXED_MAX_DROP == 0.10
    assert floored[0] == 0.0 and floored[1] == 0.0
    assert sum(floored) == pytest.approx(1.0)
    assert floored[2] / floored[3] == pytest.approx(strat[2] / strat[3])
    rng = random.Random(42)
    picks = {pick_index(strat, "mixed", rng, actions) for _ in range(1000)}
    assert 0 not in picks and 1 not in picks


def test_mixed_pick_floor_preserves_split_variant_actions():
    actions = ["Gust"] * 10 + ["ParryHigh", "Dash"]
    strat = [0.015] * 10 + [0.845, 0.005]
    floored = floor_mixed_strategy(strat, actions)
    assert all(p > 0 for p in floored[:10])
    assert sum(floored[:10]) == pytest.approx(0.15 / 0.995)
    assert floored[-1] == 0.0


def test_mixed_pick_floor_exempts_burst_and_caps_total_dropped_mass():
    actions = ["Continue", "Burst", "DefensiveBurst", "Taunt"]
    strat = [0.975, 0.008, 0.007, 0.010]
    floored = floor_mixed_strategy(strat, actions)
    assert floored[1] > 0 and floored[2] > 0
    assert floored[3] == 0.0

    # Flat distribution where every move is < 2%: drop cap (10%) prevents collapsing the whole mix into 1 move
    flat_actions = [f"Move{k}" for k in range(100)]
    flat_strat = [0.0099] * 99 + [0.0199]
    flat_floored = floor_mixed_strategy(flat_strat, flat_actions)
    dropped_mass = sum(p for p, fp in zip(flat_strat, flat_floored) if fp == 0.0)
    assert dropped_mass <= MIXED_MAX_DROP + 1e-9
    assert sum(1 for fp in flat_floored if fp > 0) >= 89
    assert flat_floored[99] > 0 and sum(flat_floored) == pytest.approx(1.0)


def test_mixed_pick_floor_edge_cases_boundary_tiebreak_identity_and_passthrough():
    # Exact 2% boundary via float sum (0.011 + 0.009 == 0.019999999999999997) must NOT be dropped
    strat_eq = [0.011, 0.009, 0.98]
    acts_eq = ["Roll", "Roll", "ParryHigh"]
    out_eq = floor_mixed_strategy(strat_eq, acts_eq)
    assert out_eq is strat_eq  # same object returned when nothing dropped -> RNG stream unchanged

    # Unnormalized strategy: threshold is relative to total weight
    out_unnorm = floor_mixed_strategy([0.04, 1.96], ["Roll", "ParryHigh"])
    assert out_unnorm == [0.04, 1.96]

    # actions=None passthrough returns exact same object
    raw = [0.005, 0.995]
    assert floor_mixed_strategy(raw, None) is raw

    # Tie-break for top group keeps lowest first index when all groups are below floor and max_drop=1.0
    tied = floor_mixed_strategy([0.01, 0.01], ["First", "Second"], floor=0.6, max_drop=1.0)
    assert tied == [1.0, 0.0]


def test_strongest_mode_is_unchanged_and_matrix_info_logs_raw_floored_and_dropped():
    actions = ["Dash", "ImpaleTeleport", "SuperJump"]
    strat = [0.004, 0.60, 0.396]
    assert pick_index(strat, "strongest", random.Random(0), actions) == 1
    cands = [Candidate(i, a, None, None) for i, a in enumerate(actions)]
    info = _matrix_info(strat, 0.14, cands, len(cands), "mixed", random.Random(0), None)
    assert info["pick_index"] in (1, 2)
    assert info["pick_p_raw"] == pytest.approx(strat[info["pick_index"]], abs=1e-6)
    expected_floored = floor_mixed_strategy(strat, actions)
    assert info["pick_p"] == pytest.approx(expected_floored[info["pick_index"]], abs=1e-6)
    assert info["pick_p"] > info["pick_p_raw"]
    assert info["pick_dropped_mass"] == pytest.approx(0.004, abs=1e-6)


# --- 3. Deep ladder: widen cap + continue to stage 3, margin_k cap, finer K, budget-skip -------------------------


def test_widened_caps_margin_k_and_preserves_default_factor_explore():
    assert FactorExplore().margin_k is None
    w = widened(MatrixBot(search="oracle"))
    assert w.explore is not None and w.explore.margin_k == WIDEN_MARGIN_K == 16


def test_factor_explore_margin_k_caps_near_margin_candidates():
    from test_factors import FactorToy
    from yomibench.engine import Engine, InProcess

    class _AllFactorToy(FactorToy):
        def _cands(self, state, seat):
            out = []
            for c in super()._cands(state, seat):
                if not c.get("factors") and c.get("action") != "Wait":
                    c = {**c, "factors": {"feint": True}, "values": {"feint": False}}
                out.append(c)
            return out

    engine = Engine(InProcess(_AllFactorToy()))
    obs = engine.new_match("Toy", "Toy", 0)
    bot_uncapped = MatrixBot(search="oracle", refine_rounds=1, explore=FactorExplore(margin=10.0, random_k=0, all_prob=0.0))
    bot_uncapped.search_turn(obs, engine)
    m_uncapped = engine.turn_cache["oracle"]["explore"]["margin"]

    engine2 = Engine(InProcess(_AllFactorToy()))
    obs2 = engine2.new_match("Toy", "Toy", 0)
    bot_capped = MatrixBot(search="oracle", refine_rounds=1, explore=FactorExplore(margin=10.0, random_k=0, all_prob=0.0, margin_k=1))
    bot_capped.search_turn(obs2, engine2)
    m_capped = engine2.turn_cache["oracle"]["explore"]["margin"]

    assert max(m_uncapped) >= 2
    assert all(c <= 1 for c in m_capped)


class _SlowWidenBot(MatrixBot):
    """Fast stage 1 & stage 3; slow stage 2 (`explore is not None`), with optional deterministic callback."""

    def __init__(self, widen_sleep: float = 0.03, on_widen_eval=None):
        super().__init__(search="oracle")
        self._widen_sleep = widen_sleep
        self._on_widen_eval = on_widen_eval

    def search_turn(self, obs, engine, seat=None):
        if self.explore is not None:
            orig = self.value

            def slow_val(state, s):
                if self._on_widen_eval is not None:
                    self._on_widen_eval()
                if self._widen_sleep > 0:
                    time.sleep(self._widen_sleep)
                return orig(state, s)

            self.value = slow_val
            try:
                return super().search_turn(obs, engine, seat)
            finally:
                self.value = orig
        return super().search_turn(obs, engine, seat)


def test_widen_expiry_continues_to_stage_3_two_decision(monkeypatch):
    monkeypatch.setattr(anytime, "WIDEN_CAP_S", 0.05)
    monkeypatch.setattr(anytime, "WIDEN_SHARE", 0.25)
    e, obs = _toy_position()
    clock = Clock(0)
    clock.cap_at = clock.t0 + 4.0
    out = anytime.think(_SlowWidenBot(widen_sleep=0.03), obs, 1, e, clock, deep=True)
    widen_rows = [t for t in out.trace if t.get("stage") == 2]
    assert len(widen_rows) == 1 and widen_rows[0].get("stopped") == "widen-cap"
    kept_stages = [t.get("name") for t in out.trace if t.get("kept")]
    assert "production" in kept_stages and "two-decision" in kept_stages
    assert out.best.name == "two-decision"


def test_lock_in_during_widen_stops_immediately_without_stage_3(monkeypatch):
    monkeypatch.setattr(anytime, "WIDEN_CAP_S", 5.0)
    e, obs = _toy_position()
    clock = Clock(0)
    clock.cap_at = clock.t0 + 10.0
    fired = {"n": 0}

    def fire_inside_widen():
        fired["n"] += 1
        if fired["n"] == 2:
            clock.signal("locked_in")

    out = anytime.think(_SlowWidenBot(widen_sleep=0.0, on_widen_eval=fire_inside_widen), obs, 1, e, clock, deep=True)
    assert fired["n"] >= 2
    assert out.stopped == "lock-in"
    assert any(t.get("stage") == 2 and t.get("stopped") == "lock-in" for t in out.trace)
    assert not any(t.get("stage", 0) >= 3 for t in out.trace)


def test_clock_soft_remaining_and_budget_skip_in_run():
    c_unbound = Clock(0)
    assert c_unbound.soft_remaining() is None
    c_bound = Clock(0, hard_at=time.monotonic() + 2.0)
    c_bound.cap_at = time.monotonic() + 0.5
    rem = c_bound.soft_remaining()
    assert rem is not None and 0.3 < rem <= 0.55

    ks = [k for _, k, _ in Deepener.TWO_DECISION]
    pks = [k for _, k, _ in Deepener.TWO_DECISION_POLICY]
    assert ks == [4, 8, 12, 16] and pks == [24, 32]

    # End-to-end run() check: budget-skip stops cleanly with stopped="budget-skip" and trace skipped="budget"
    e, obs = _toy_position()
    clock = Clock(0)
    clock.cap_at = clock.t0 + 1.0
    d = Deepener(MatrixBot(search="oracle"), obs, 1, e, clock)
    # Seed a large measured per-pair cost so the K=4 two-decision rung is predicted not to fit
    d._d2_s, d._d2_n = 5.0, 1
    out = anytime.run([(1, lambda _b: d.production(), False),
                       (3, lambda best: d.two_decision(best, 3, 4, 2), True),
                       (4, lambda best: d.two_decision(best, 4, 16, 3), True)], clock)
    assert out.stopped == "budget-skip"
    assert out.best is out.production
    assert any(t.get("stage") == 3 and t.get("skipped") == "budget" for t in out.trace)
    assert not any(t.get("stage") == 4 for t in out.trace)
