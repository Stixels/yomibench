"""Tests for the human-play g25 audit fixes:
1. Chess-clock bank mode never gives less than floor mode (refinement stop & deeper-stage window).
2. Base-action 2% pick floor in "mixed" play (drops solver dust, preserves split variants & Burst, leaves "strongest").
3. Deep ladder: Stage-2 widen margin_k cap + mini-budget continuing to Stage 3, finer K ladder, predicted-time skip.
"""
from __future__ import annotations

import dataclasses
import random
import time

import pytest

from yomibench import anytime, human_play
from yomibench.anytime import (
    BANK_RESERVE_S,
    Clock,
    Deepener,
    WIDEN_CAP_S,
    WIDEN_MARGIN_K,
    WIDEN_SHARE,
    answer_within,
    bank_budget,
    bank_deep_s,
    bank_refine_s,
    widened,
)
from yomibench.bots import FactorExplore, MatrixBot
from yomibench.engine import Candidate
from yomibench.human_play import MIXED_ACTION_FLOOR, _matrix_info, floor_mixed_strategy, pick_index

FLOOR = answer_within(15.0)  # 12.75 s


def _toy_position(moves=((2, 3), (4, 1), (0, 6))):
    from yomibench.engine import connect

    e = connect("toy")
    obs = e.new_match("A", "B", 1)
    for a, b in moves:
        obs = e.step(a, b)
    return e, obs


# --- 1. Chess-clock floor guarantee -------------------------------------------------------------------------------


def _plan_decision_clock(bank: float, turn_s: float = 15.0, contested: bool = True,
                         stage1_s: float = 0.8, think_cap: float = anytime.THINK_CAP_S):
    """Replicate Session._on_decision + _decide clock setup for a ranked chess-clock turn."""
    clock = Clock(0)
    t0 = clock.t0
    floor_s = answer_within(min(bank, turn_s))
    plan, budget = bank_budget(bank, turn_s)
    if plan == "bank":
        deep = bank_deep_s(bank)
        clock.hard_at = t0 + budget
        clock.emergency_at = t0 + anytime.emergency_within(budget, budget)
        clock.lock_cap = anytime.LOCK_CAP_S
        clock.cap_at = t0 + min(budget, think_cap)
        clock.deep_after = deep
        if deep <= floor_s:
            clock.deep_min_at = t0 + floor_s
        refine_s = max(bank_refine_s(bank), floor_s)
        clock.refine_at = t0 + min(budget, refine_s)
    else:
        avail = min(bank, turn_s)
        within = answer_within(avail)
        clock.hard_at = t0 + within
        clock.emergency_at = t0 + anytime.emergency_within(avail, within)
        clock.cap_at = t0 + think_cap
    if clock.deep_after is not None and not contested:
        clock.deep_after = 0.0
    # Simulate stage 1 finishing after stage1_s
    clock.t0 = t0 - stage1_s
    if clock.hard_at is not None:
        clock.hard_at -= stage1_s
    if clock.cap_at is not None:
        clock.cap_at -= stage1_s
    if clock.refine_at is not None:
        clock.refine_at -= stage1_s
    if clock.deep_min_at is not None:
        clock.deep_min_at -= stage1_s
    clock.start_deep()
    return plan, clock


@pytest.mark.parametrize("bank", [900.0, 600.0, 320.0, 315.5, 315.0, 250.0, 160.0, 100.0, 82.5, 73.5, 72.76, 72.75, 70.0, 40.0, 15.0])
def test_every_bank_from_900_to_15_gives_at_least_floor_window(bank):
    plan, clk = _plan_decision_clock(bank, contested=True, stage1_s=0.8)
    window = min(clk.cap_at, clk.hard_at) - clk.t0
    assert window >= FLOOR - 0.05
    if plan == "bank":
        assert clk.refine_at - clk.t0 >= FLOOR - 1e-6


def test_routine_turns_only_shortcut_above_the_floor_crossover():
    # High bank (500 s, deep=22 s > 12.75 s): routine turn answers right after stage 1
    plan_hi, clk_hi = _plan_decision_clock(500.0, contested=False, stage1_s=0.6)
    assert plan_hi == "bank"
    assert clk_hi.cap_at - clk_hi.t0 == pytest.approx(0.6, abs=0.05)
    # Low bank (120 s, deep=3 s <= 12.75 s): routine turn keeps the 12.75 s floor window
    plan_lo, clk_lo = _plan_decision_clock(120.0, contested=False, stage1_s=0.6)
    assert plan_lo == "bank"
    assert clk_lo.cap_at - clk_lo.t0 == pytest.approx(FLOOR, abs=0.05)


def test_simulated_120_turn_drain_never_starves_below_floor():
    timer = anytime.GameTimer("chess", 15.0, 15.0, 0.0, 0.0, 0.0)
    for turn in range(120):
        bank = timer.available()
        contested = (turn % 3 != 0)
        plan, clk = _plan_decision_clock(bank, contested=contested, stage1_s=0.7)
        window = min(clk.cap_at, clk.hard_at) - clk.t0
        if contested or plan == "floor" or bank_deep_s(bank) <= FLOOR:
            assert window >= FLOOR - 0.05, f"turn {turn} bank {bank:.1f}s gave {window:.2f}s < {FLOOR}s"
        if plan == "bank":
            assert clk.refine_at - clk.t0 >= FLOOR - 1e-6
        # Simulate spending half the window on contested turns, 0.7 s on fast turns
        spent = min(window, 10.0 if contested else 0.7)
        timer.spend(spent)


# --- 2. Base-action 2% pick floor in "mixed" mode -----------------------------------------------------------------


def test_mixed_pick_floor_drops_t6_shaped_solver_dust():
    actions = ["Dash", "Dash", "ImpaleTeleport", "ImpaleTeleport", "SuperJump", "SuperJump", "SuperJump"]
    strat = [0.00265, 0.00102, 0.51887, 0.08342, 0.17102, 0.14894, 0.07408]
    floored = floor_mixed_strategy(strat, actions)
    assert MIXED_ACTION_FLOOR == 0.02
    assert floored[0] == 0.0 and floored[1] == 0.0
    assert sum(floored) == pytest.approx(1.0)
    # Relative proportions among kept variants are preserved
    assert floored[2] / floored[3] == pytest.approx(strat[2] / strat[3])
    rng = random.Random(42)
    picks = {pick_index(strat, "mixed", rng, actions) for _ in range(1000)}
    assert 0 not in picks and 1 not in picks


def test_mixed_pick_floor_preserves_split_variant_actions():
    # 10 variants of Gust each at 1.5% (15% total) + 84.5% ParryHigh + 0.5% Dash dust
    actions = ["Gust"] * 10 + ["ParryHigh", "Dash"]
    strat = [0.015] * 10 + [0.845, 0.005]
    floored = floor_mixed_strategy(strat, actions)
    assert all(p > 0 for p in floored[:10])
    assert sum(floored[:10]) == pytest.approx(0.15 / 0.995)
    assert floored[-1] == 0.0  # Dash dust dropped


def test_mixed_pick_floor_exempts_burst_and_keeps_top_group():
    actions = ["Continue", "Burst", "DefensiveBurst", "Taunt"]
    strat = [0.975, 0.008, 0.007, 0.010]
    floored = floor_mixed_strategy(strat, actions)
    assert floored[1] > 0 and floored[2] > 0  # both defensive burst names exempt
    assert floored[3] == 0.0  # Taunt under 2% dropped
    # Every group under 2%: top group still survives
    tiny_actions = [f"Move{k}" for k in range(100)]
    tiny_strat = [0.0099] * 99 + [0.0199]
    tiny_floored = floor_mixed_strategy(tiny_strat, tiny_actions)
    assert tiny_floored[99] == pytest.approx(1.0) and sum(tiny_floored[:99]) == 0.0


def test_strongest_mode_is_unchanged_and_matrix_info_logs_raw_and_floored():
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


# --- 3. Deep ladder: widen cap + continue to stage 3, margin_k cap, finer K, budget skip -------------------------


def test_widened_caps_margin_k_and_preserves_default_factor_explore():
    assert FactorExplore().margin_k is None
    w = widened(MatrixBot(search="oracle"))
    assert w.explore is not None and w.explore.margin_k == WIDEN_MARGIN_K == 16


def test_factor_explore_margin_k_caps_near_margin_candidates():
    from tests.test_factors import FactorToy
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
    """Fast stage 1 & stage 3; slow stage 2 (`explore is not None`) so widen hits widen-cap."""

    def __init__(self, widen_sleep: float = 0.03):
        super().__init__(search="oracle")
        self._widen_sleep = widen_sleep

    def search_turn(self, obs, engine, seat=None):
        if self.explore is not None:
            orig = self.value

            def slow_val(state, s):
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


def test_lock_in_during_widen_still_stops_immediately(monkeypatch):
    monkeypatch.setattr(anytime, "WIDEN_CAP_S", 5.0)
    e, obs = _toy_position()
    clock = Clock(0)
    clock.cap_at = clock.t0 + 10.0
    import threading
    threading.Timer(0.06, clock.signal, args=("locked_in",)).start()
    out = anytime.think(_SlowWidenBot(widen_sleep=0.03), obs, 1, e, clock, deep=True)
    assert out.stopped == "lock-in"
    assert not any(t.get("stage", 0) >= 3 for t in out.trace)


def test_finer_k_ladder_and_budget_skip():
    ks = [k for _, k, _ in Deepener.TWO_DECISION]
    pks = [k for _, k, _ in Deepener.TWO_DECISION_POLICY]
    assert ks == [4, 8, 12, 16] and pks == [24, 32]
    e, obs = _toy_position()
    clock = Clock(0)
    clock.cap_at = clock.t0 + 0.5
    d = Deepener(MatrixBot(search="oracle"), obs, 1, e, clock)
    # Seed a large measured per-pair cost so the next rung is predicted not to fit
    d._d2_s, d._d2_n = 2.0, 1
    with pytest.raises(anytime.Stopped) as exc:
        d._predict_skip(3, d._d2_s / d._d2_n)
    assert exc.value.why == "budget-skip"
