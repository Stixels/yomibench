"""data-grid-gap: the coarse-to-fine XY aim refinement (yomibench.xy_refine, the toggle pass's `xy_refine` key).

Off by default and dropped at its default, so the toggle pass's flag, tag, config and play are unchanged without it.
The pass itself is checked on a small fake engine whose aimed move lists a coarse grid of directions and, through
the `xy` factor, finer child paths (as set 7's xy_fine does: 15 / 7.5 / 3.75 degree steps, at most three,
none past the aim's limits)."""
import json
import math
import os
import random

import pytest

from yomibench import toggle_pass, xy_refine
from yomibench.bots import MatrixBot, turn_candidates
from yomibench.engine import Candidate, Observation

ON = {"k": 5, "margin": 0.02, "support_children": False}
XY = {"k": 4, "beam": 2, "steps": 3, "margin": 0.02, "max_previews": 600}


# --- the flag ------------------------------------------------------------------------------------------------

def test_absent_null_or_false_is_off_and_leaves_the_flag_as_it_was():
    for off in ({}, {"xy_refine": None}, {"xy_refine": False}):
        s = toggle_pass.parse_settings(off)
        assert s == ON and "xy_refine" not in s
        assert toggle_pass.settings_tag(s) == "k:5,margin:0.02,support_children:0"
        cfg = toggle_pass.make(s)
        assert cfg == toggle_pass.TogglePass(5, 0.02, False) and cfg.xy_refine is None
        bot = toggle_pass.ToggleMatrixBot.wrap(MatrixBot(search="oracle"), cfg)
        assert bot.config()["toggle_pass"] == ON


def test_on_fills_defaults_tags_and_configs_and_is_not_a_reach_option():
    s = toggle_pass.parse_settings({"xy_refine": True})
    assert s == {**ON, "xy_refine": XY}
    assert toggle_pass.settings_tag(s) == ("k:5,margin:0.02,support_children:0,"
                                           "xy_refine:k4/beam2/steps3/margin0.02/mp600")
    cfg = toggle_pass.make(s)
    assert cfg.xy_refine == xy_refine.XyRefine() and cfg.reach() == {}  # the plain pass still runs (run_pass)
    bot = toggle_pass.ToggleMatrixBot.wrap(MatrixBot(search="oracle"), cfg)
    assert bot.config()["toggle_pass"] == {**ON, "xy_refine": XY}
    assert bot._key() != toggle_pass.ToggleMatrixBot.wrap(MatrixBot(search="oracle"),
                                                          toggle_pass.TogglePass())._key()
    s2 = toggle_pass.parse_settings('{"recheck": true, "xy_refine": {"k": 2, "max_previews": null}}')
    assert s2["xy_refine"] == {**XY, "k": 2, "max_previews": None} and s2["recheck"]
    assert json.loads(json.dumps(s2)) == s2  # round-trips through the worker's argv (json.dumps of the flag)


def test_bad_values_are_refused():
    for bad in ({"k": 0}, {"k": True}, {"beam": 0}, {"steps": 1.5}, {"margin": -0.1}, {"margin": "x"},
                {"max_previews": -1}, {"max_previews": True}, {"max_seconds": 1}, 3, "on"):
        with pytest.raises(ValueError):
            toggle_pass.parse_settings({"xy_refine": bad})


def test_quick_turns_never_run_it():
    cfg = toggle_pass.make(toggle_pass.parse_settings({"xy_refine": True}))
    assert toggle_pass.ToggleMatrixBot.wrap(MatrixBot(search="oracle"), cfg).cheap().toggle_pass is None


# --- a fake engine: one aimed move on a coarse grid, its finer aims through the xy factor ---------------------

GRID = (-90.0, -45.0, 0.0, 45.0, 90.0)
LIMIT = 90.0  # the aim's limits: no step past them
DEPTH = 3


def path_digits(p: int) -> list[int]:
    out = []
    while p:
        out.append(p % 5)
        p //= 5
    return out


def angle_of(root: float, p: int) -> float | None:
    a = root
    for k, d in enumerate(path_digits(p)):
        if d not in (1, 2):
            return None
        a += (-15.0 if d == 1 else 15.0) / 2 ** k
    return a if -LIMIT <= a <= LIMIT else None


def aim_data(a: float) -> dict:
    """An aim's data: its angle, and the XY point it aims at (a planar widget, as the engine's XY plots give)."""
    return {"angle": a, "x": round(100 * math.cos(math.radians(a)), 6), "y": round(100 * math.sin(math.radians(a)), 6)}


def kids(root: float, p: int) -> list[int]:
    depth = len(path_digits(p))
    if depth >= DEPTH:
        return []
    return [p + d * 5 ** depth for d in (1, 2) if angle_of(root, p + d * 5 ** depth) is not None]


class FakeEngine:
    """Seat 0 picks Continue or an aim (its p1 value: how close the aim is to the target the opponent's move
    leaves open); seat 1 picks one of two moves. Every built aim is legal: inside the limits, at most DEPTH steps."""

    def __init__(self, targets=(56.25, 56.25), dash: bool = False):
        self.targets = targets
        self.turn_cache: dict = {}
        self.match_seed = 7
        self.ids = 0
        self.by_id: dict[int, Candidate] = {}
        self.root_angle: dict[int, float] = {}
        self.root_dist: dict[int, float] = {}
        self.preview_calls = 0
        p1 = [self._new("Continue", None, None, None)]
        for a in GRID:
            c = self._new("Aim", aim_data(a), {"xy": kids(a, 0)}, {"xy": 0})
            self.root_angle[c.id] = a
            p1.append(c)
        if dash:  # a one-dimensional slider (its data a lone x), with finer steps through the same xy factor
            for d in DASH_GRID:
                c = self._new("Dash", {"Distance": {"x": d}}, {"xy": dash_kids(d, 0)}, {"xy": 0})
                self.root_dist[c.id] = d
                p1.append(c)
        p2 = [self._new("Left", None, None, None), self._new("Right", None, None, None)]
        self.obs = Observation(1, False, None, {"tick": 10}, (tuple(p1), tuple(p2)))

    def _new(self, action, data, factors, values, base=None) -> Candidate:
        c = Candidate(self.ids, action, data, {}, factors, values, base)
        self.by_id[c.id] = c
        self.ids += 1
        return c

    def expand(self, specs):
        out = []
        for s in specs:
            base = s["candidate"]
            p = s["extra_override"].get("xy", 0)
            if s["seat"] == 0 and base in self.root_dist:
                d = dist_of(self.root_dist[base], p)
                if d is None:
                    out.append(f"xy {p} has no step")
                elif any(c.action == "Dash" and c.data == {"Distance": {"x": d}} for c in self.by_id.values()):
                    out.append("same candidate")
                else:
                    out.append(self._new("Dash", {"Distance": {"x": d}}, {"xy": dash_kids(self.root_dist[base], p)},
                                         {"xy": p}, base))
                continue
            if s["seat"] != 0 or base not in self.root_angle:
                out.append("no factors")
                continue
            a = angle_of(self.root_angle[base], p)
            if a is None or len(path_digits(p)) > DEPTH:
                out.append(f"xy {p} has no step")
                continue
            same = [c for c in self.by_id.values() if c.action == "Aim" and c.data == aim_data(a)]
            if same:
                out.append(f"same candidate as {same[0].id}")
                continue
            out.append(self._new("Aim", aim_data(a), {"xy": kids(self.root_angle[base], p)}, {"xy": p}, base))
        return out

    def preview(self, ids, candidates=False):
        self.preview_calls += len(ids)

        class R:
            def __init__(self, state):
                self.state = state

        return [R({"a": (self.by_id[i].data or {}).get("angle"),
                   "d": ((self.by_id[i].data or {}).get("Distance") or {}).get("x"), "o": self.by_id[j].action})
                 for i, j in ids]

    def observe(self):
        return self.obs


def value(state, seat):
    """p1's value: 0.3 for Continue; an aim scores by its distance to the target the opponent's move leaves; a dash
    a little under its best (GAME["dash"]) by its distance to 50."""
    if state.get("d") is not None:
        return GAME["dash"] - abs(state["d"] - 50.0) / 2000.0
    if state["a"] is None:
        return 0.3
    return 1.0 - abs(state["a"] - GAME["target"]) / GAME["scale"]


GAME = {"target": 56.25, "scale": 100.0, "dash": 0.97}
DASH_GRID = (0.0, 40.0, 80.0, 120.0, 160.0)


def dist_of(root: float, p: int) -> float | None:
    d = root
    for k, digit in enumerate(path_digits(p)):
        if digit not in (1, 2) or k >= DEPTH:
            return None
        d += (-20.0 if digit == 1 else 20.0) / 2 ** k
    return d if 0.0 <= d <= 160.0 else None


def dash_kids(root: float, p: int) -> list[int]:
    depth = len(path_digits(p))
    if depth >= DEPTH:
        return []
    return [p + d * 5 ** depth for d in (1, 2) if dist_of(root, p + d * 5 ** depth) is not None]


def _bot(spec):
    return toggle_pass.ToggleMatrixBot.wrap(MatrixBot(value=value, search="oracle"),
                                            toggle_pass.make(toggle_pass.parse_settings(spec)))


def _search(bot, engine):
    engine.turn_cache = {}
    out = bot.search_turn(engine.obs, engine)
    return out, turn_candidates(engine.obs, engine, bot._key()), engine.turn_cache.get((bot._key(), "oracle")) or {}


def _played_angles(result, lists):
    return sorted(lists[0][i].data["angle"] for i, p in enumerate(result[0]) if p > 0 and "angle" in (lists[0][i].data or {}))


def test_off_changes_nothing_on_the_fake_engine():
    e1, e2 = FakeEngine(), FakeEngine()
    plain, lists, info = _search(_bot({}), e1)
    none, lists2, info2 = _search(_bot({"xy_refine": None}), e2)
    assert plain == none and [c.record() for c in lists[0]] == [c.record() for c in lists2[0]]
    assert "xy_refine" not in info and "xy_refine" not in info2


def test_refinement_reaches_an_off_grid_aim_inside_the_limits():
    engine = FakeEngine()
    off, off_lists, _ = _search(_bot({}), engine)
    # Factor refinement alone gets two steps around the support: never the three-step aim.
    assert all(abs(a - 56.25) >= 3.75 for a in _played_angles(off, off_lists))
    engine = FakeEngine()
    on, lists, info = _search(_bot({"xy_refine": {"max_previews": None}}), engine)
    xi = info["xy_refine"]
    assert xi["levels"] >= 1 and xi["valued"][0] > 0 and xi["admitted"][0] >= 1
    assert _played_angles(on, lists) == [56.25]  # the exact off-grid aim, played
    assert on[2] > off[2] + 0.02  # the game value rose by the gain
    for c in lists[0]:  # every aim listed is one the engine built: legal, inside the limits, off-grid or on it
        if c.data:
            assert -LIMIT <= c.data["angle"] <= LIMIT
            assert c.values["xy"] == 0 or len(path_digits(c.values["xy"])) <= DEPTH
    assert any(c.data and c.data["angle"] not in GRID for c in lists[0])
    assert sum(on[0]) == pytest.approx(1.0) and sum(on[1]) == pytest.approx(1.0)
    assert len(on[0]) == len(lists[0]) and len(on[1]) == len(lists[1])
    rep = engine.turn_cache[(_bot({"xy_refine": {"max_previews": None}})._key(), "replies")]
    assert len(rep[0]) == len(lists[0])


def test_off_support_roots_are_refined_too(monkeypatch):
    """The best coarse aims compete as roots even off the support: every grid aim loses to Continue (so factor
    refinement never steps them), and the pass still finds the aim between grid points that beats it."""
    monkeypatch.setitem(GAME, "target", -63.75)
    monkeypatch.setitem(GAME, "scale", 10.0)
    off, off_lists, _ = _search(_bot({}), FakeEngine())
    assert _played_angles(off, off_lists) == [] and off[2] == pytest.approx(0.3)  # Continue only
    on, lists, info = _search(_bot({"xy_refine": {"max_previews": None}}), FakeEngine())
    assert _played_angles(on, lists) == [-63.75] and on[2] == pytest.approx(1.0)


def test_the_preview_cap_is_hard_and_deterministic():
    full = _search(_bot({"xy_refine": {"max_previews": None}}), FakeEngine())[2]["xy_refine"]["previews"]
    assert full > 4
    for cap in (0, 1, 3, full // 2, full - 1):
        runs = [_search(_bot({"xy_refine": {"max_previews": cap}}), FakeEngine()) for _ in range(2)]
        (r1, l1, i1), (r2, l2, i2) = runs
        assert r1 == r2 and [c.record() for c in l1[0]] == [c.record() for c in l2[0]]
        assert i1["xy_refine"] == {**i2["xy_refine"], "seconds": i1["xy_refine"]["seconds"]}
        assert i1["xy_refine"]["previews"] <= cap
        assert len(r1[0]) == len(l1[0]) and len(r1[1]) == len(l1[1])  # strategies cover every listed entry
        assert i1["xy_refine"].get("budget_hit") or i1["xy_refine"].get("resolve_stopped")
        assert sum(r1[0]) == pytest.approx(1.0)
    capped = _search(_bot({"xy_refine": {"max_previews": 0}}), FakeEngine())
    plain = _search(_bot({}), FakeEngine())
    assert capped[0][2] == plain[0][2]  # no budget: the answer from before the pass


def test_cache_isolation_the_pass_reads_only_its_own_bots_entries():
    """In a gate both seats' bots share one engine: whichever searched last must not change this bot's pass, its
    budget (counted over its own asks, not the shared preview cache) or its answer."""
    spec = {"xy_refine": {"max_previews": 40}}
    alone = _search(_bot(spec), FakeEngine())
    engine = FakeEngine()
    engine.turn_cache = {}
    other = _bot({"xy_refine": {"max_previews": None, "k": 1, "beam": 4}})  # a different bot, same engine
    other.search_turn(engine.obs, engine)
    plain = _bot({})
    plain.search_turn(engine.obs, engine)  # the shared "oracle" and "replies" are now the plain bot's
    me = _bot(spec)
    out = me.search_turn(engine.obs, engine)
    info = engine.turn_cache[(me._key(), "oracle")]["xy_refine"]
    assert out == alone[0]
    assert info["previews"] == alone[2]["xy_refine"]["previews"]
    assert [c.record() for c in turn_candidates(engine.obs, engine, me._key())[0]] == \
           [c.record() for c in alone[1][0]]
    # and the plain bot's own view never got the pass's aims: only refinement's (two rounds: two steps at most)
    assert all(len(path_digits((c.values or {}).get("xy", 0))) <= 2
               for c in turn_candidates(engine.obs, engine, plain._key())[0])


def test_a_stop_signal_keeps_the_answer_from_before_the_pass(monkeypatch):
    from yomibench.anytime import Stopped

    plain = _search(_bot({}), FakeEngine())[0]

    def stop(*a, **k):
        raise Stopped("deadline")

    monkeypatch.setattr(xy_refine, "run", stop)
    engine = FakeEngine()
    bot = _bot({"xy_refine": True})
    out, lists, info = _search(bot, engine)
    assert out[2] == plain[2] and info["xy_refine"] == {"stopped": "deadline"}
    assert sum(out[0]) == pytest.approx(1.0)


# --- v2 options (xy-refine-v2): reuse_known, resolve_budget, distinct_moves, cut_turns; all default off --------

V2_OFF = {"reuse_known": False, "resolve_budget": "shared", "distinct_moves": False, "cut_turns": False}
V2_ON = {"reuse_known": True, "resolve_budget": None, "distinct_moves": True}


def test_v2_keys_at_their_defaults_are_dropped_and_change_nothing():
    s = toggle_pass.parse_settings({"xy_refine": {**XY, **V2_OFF}})
    assert s == {**ON, "xy_refine": XY}
    assert toggle_pass.settings_tag(s) == "k:5,margin:0.02,support_children:0,xy_refine:k4/beam2/steps3/margin0.02/mp600"
    cfg = toggle_pass.make(s)
    assert cfg.xy_refine == xy_refine.XyRefine() and not cfg.xy_refine.v2()
    assert toggle_pass.ToggleMatrixBot.wrap(MatrixBot(search="oracle"), cfg).config()["toggle_pass"] == \
        {**ON, "xy_refine": XY}
    # and the pass plays, lists and summarizes exactly as without the keys (fake engine, with and without a slider)
    for dash in (False, True):
        for cap in (None, 0, 12, 40, 600):
            a = _search(_bot({"xy_refine": {"max_previews": cap}}), FakeEngine(dash=dash))
            b = _search(_bot({"xy_refine": {"max_previews": cap, **V2_OFF}}), FakeEngine(dash=dash))
            assert a[0] == b[0] and [c.record() for c in a[1][0]] == [c.record() for c in b[1][0]]
            assert a[2]["xy_refine"] == {**b[2]["xy_refine"], "seconds": a[2]["xy_refine"]["seconds"]}
            assert "root_moves" not in a[2]["xy_refine"] and "changed" not in a[2]["xy_refine"]


def test_v2_flag_parses_tags_and_configs():
    s = toggle_pass.parse_settings({"xy_refine": {**V2_ON, "cut_turns": True, "margin": 0.008}})
    xy = s["xy_refine"]
    assert xy == {**XY, "margin": 0.008, **V2_ON, "cut_turns": True}
    assert toggle_pass.settings_tag(s).endswith(
        "xy_refine:k4/beam2/steps3/margin0.008/mp600/reuse_known/resolve_budget:unlimited/distinct_moves/cut_turns")
    assert json.loads(json.dumps(s)) == s
    cfg = toggle_pass.make(s)
    assert cfg.xy_refine.v2() and cfg.xy_refine.resolve_budget is None
    assert toggle_pass.ToggleMatrixBot.wrap(MatrixBot(search="oracle"), cfg).config()["toggle_pass"]["xy_refine"] == xy
    assert xy_refine.parse({"resolve_budget": "unlimited"})["resolve_budget"] is None
    assert xy_refine.parse({"resolve_budget": 4500})["resolve_budget"] == 4500
    assert "resolve_budget" not in xy_refine.parse({"resolve_budget": "shared"})
    assert xy_refine.tag(xy_refine.parse({"resolve_budget": 4500})).endswith("/resolve_budget:4500")
    for bad in ({"resolve_budget": 0}, {"resolve_budget": True}, {"resolve_budget": "x"}, {"resolve_budget": 1.5},
                {"resolve_budget": None, "max_previews": None}, {"reuse_known": 1}, {"distinct_moves": "yes"},
                {"cut_turns": None}):
        with pytest.raises(ValueError):
            toggle_pass.parse_settings({"xy_refine": bad})


def _resolve_stopped_cap(spec=None) -> int:
    """The smallest cap at which the pass admits an entry and the shared re-solve stops (the bug v2 fixes)."""
    for cap in range(1, 400):
        info = _search(_bot({"xy_refine": {"max_previews": cap, **(spec or {})}}), FakeEngine())[2]["xy_refine"]
        if info.get("resolve_stopped") and sum(info["admitted"]):
            return cap
    raise AssertionError("no cap stops the re-solve")


def test_reuse_known_reads_the_searchs_payoffs_free_and_finishes_the_re_solve():
    # Uncapped, reusing the search's payoffs plays exactly the same answer and asks fewer previews of its own.
    plain = _search(_bot({"xy_refine": {"max_previews": None}}), FakeEngine())
    reuse = _search(_bot({"xy_refine": {"max_previews": None, "reuse_known": True}}), FakeEngine())
    assert reuse[0] == plain[0] and _played_angles(reuse[0], reuse[1]) == [56.25]
    assert reuse[2]["xy_refine"]["previews"] < plain[2]["xy_refine"]["previews"]
    # At a cap where the shared re-solve stops (the answer from before the pass is played), reuse_known finishes it.
    cap = _resolve_stopped_cap()
    off = _search(_bot({"xy_refine": {"max_previews": cap}}), FakeEngine())
    on = _search(_bot({"xy_refine": {"max_previews": cap, "reuse_known": True}}), FakeEngine())
    assert off[2]["xy_refine"].get("resolve_stopped") and not on[2]["xy_refine"].get("resolve_stopped")
    assert on[2]["xy_refine"]["previews"] <= cap and on[0][2] > off[0][2]
    assert on[2]["xy_refine"]["changed"][0] and sum(on[0][0]) == pytest.approx(1.0)
    for cap in (0, 1, 3, 10, 25):  # the cap stays hard: only new asks count, and never more than it
        info = _search(_bot({"xy_refine": {"max_previews": cap, "reuse_known": True}}), FakeEngine())[2]["xy_refine"]
        assert info["previews"] <= cap


def test_reuse_known_toggle_pass_leaves_its_payoffs_for_the_refinement(monkeypatch):
    """The plain toggle pass's scanned payoffs join the bot's (key, "known") only with reuse_known; off, the search's
    known payoffs are left exactly as they were."""
    def specs(obs, engine, view, strategies, replies, pools, k, support_children=True):
        cands = turn_candidates(obs, engine, view)
        keys = [key for c in cands[0] if c.action == "Aim" and c.base is None for key in xy_refine.child_keys(0, c)]
        return [(key, {"seat": 0, "candidate": key[1], "extra_override": dict(key[2])}) for key in keys], [0, 0], [0, 0]

    monkeypatch.setattr(toggle_pass, "pool_specs", specs)
    known = {}
    for reuse in (False, True):
        engine = FakeEngine()
        engine.toggle_pool = lambda seat: []
        bot = _bot({"xy_refine": {"max_previews": None, "reuse_known": reuse}})
        _search(bot, engine)
        tp = engine.turn_cache[(bot._key(), "oracle")]["toggle_pass"]
        assert sum(tp["scanned"]) > 0 and "skipped" not in tp
        known[reuse] = engine.turn_cache[(bot._key(), "known")]
    assert set(known[False]) < set(known[True])
    assert all(known[True][p] == v for p, v in known[False].items())


def test_resolve_budget_gives_the_re_solve_its_own_room():
    cap = _resolve_stopped_cap()
    shared = _search(_bot({"xy_refine": {"max_previews": cap}}), FakeEngine())
    assert shared[2]["xy_refine"].get("resolve_stopped")
    free = _search(_bot({"xy_refine": {"max_previews": cap, "resolve_budget": None}}), FakeEngine())
    fi = free[2]["xy_refine"]
    assert not fi.get("resolve_stopped") and fi["converged"] and free[0][2] > shared[0][2]
    used = fi["previews"]
    assert used > cap  # the re-solve spent past max_previews (the descent didn't: it is the shared run's)
    for n in (1, used - cap - 1):  # too little extra room: the re-solve still stops, under its own cap
        if n < 1:
            continue
        info = _search(_bot({"xy_refine": {"max_previews": cap, "resolve_budget": n}}), FakeEngine())[2]["xy_refine"]
        assert info.get("resolve_stopped") and info["previews"] <= cap + n
    enough = _search(_bot({"xy_refine": {"max_previews": cap, "resolve_budget": used - cap}}), FakeEngine())
    assert enough[0] == free[0] and not enough[2]["xy_refine"].get("resolve_stopped")


def test_distinct_moves_keeps_a_slider_from_taking_every_root():
    """A one-dimensional slider whose variants all reply better than the best coarse aim takes every root by
    candidate rank; with distinct_moves each move gets one root, the planar aim first, and its off-grid aim plays."""
    off = _search(_bot({"xy_refine": {"max_previews": None}}), FakeEngine(dash=True))
    lists = off[1]
    by_id = {c.id: c for c in lists[0]}
    assert off[2]["xy_refine"]["roots"][0] == 4
    assert {by_id[i].action for i in off[2]["xy_refine"]["ids"][0]} == {"Dash"}  # only the slider is refined
    assert not _played_angles(off[0], lists)
    on = _search(_bot({"xy_refine": {"max_previews": None, "distinct_moves": True}}), FakeEngine(dash=True))
    xi = on[2]["xy_refine"]
    by_id = {c.id: c for c in on[1][0]}
    assert xi["root_moves"][0] == 2 and xi["roots"][0] == 2  # one root per move: Aim and Dash
    assert {by_id[i].action for i in xi["ids"][0]} == {"Aim", "Dash"}
    assert _played_angles(on[0], on[1]) == [56.25] and on[0][2] > off[0][2]
    # k=1: the planar aim wins the only root although every slider variant replies better
    one = _search(_bot({"xy_refine": {"max_previews": None, "distinct_moves": True, "k": 1}}), FakeEngine(dash=True))
    by_id = {c.id: c for c in one[1][0]}
    assert {by_id[i].action for i in one[2]["xy_refine"]["ids"][0]} == {"Aim"}
    assert xy_refine.planar({"x": 1, "y": 2}) and xy_refine.planar({"A": {"x": 0.5, "y": -1}})
    assert not xy_refine.planar({"Distance": {"x": 3}}) and not xy_refine.planar({"x": True, "y": 1})
    assert not xy_refine.planar(None) and not xy_refine.planar({"angle": 45.0})


def test_cut_turns_runs_the_pass_on_a_cut_search_only_when_asked(monkeypatch):
    real = xy_refine.run

    def cut(bot, obs, engine, result, cfg, seat=None):  # the search fell back to the whole table (a cut search)
        oracle = engine.turn_cache[(bot._key(seat), "oracle")]
        oracle["converged"], oracle["fallback"] = False, True
        return real(bot, obs, engine, result, cfg, seat)

    monkeypatch.setattr(xy_refine, "run", cut)
    plain = _search(_bot({}), FakeEngine())
    off = _search(_bot({"xy_refine": {"max_previews": None}}), FakeEngine())
    assert off[2]["xy_refine"] == {"cfg": xy_refine.XyRefine(max_previews=None).config(),
                                   "skipped": "not a converged unpruned oracle search"}
    assert off[0][2] == plain[0][2]
    on = _search(_bot({"xy_refine": {"max_previews": None, "cut_turns": True}}), FakeEngine())
    xi = on[2]["xy_refine"]
    assert xi["cut"] and "skipped" not in xi and _played_angles(on[0], on[1]) == [56.25]
