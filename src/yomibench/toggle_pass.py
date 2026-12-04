"""Action space v7 L1: the toggle verification pass (off unless a bot is built with it).

After a full decision's search converges (the double oracle plus factor refinement), each seat's
**toggle pool** is scanned once against the other seat's final support, the entries whose
best-response gain is above `margin` are admitted, and the game is solved again with them. Base lists
and the ordinary refinement are unchanged; quick (playout-capped) decisions never run it
(`ToggleMatrixBot.cheap()` is a plain MatrixBot), so cheap turns stay cheap.

The pool is data-driven: the engine's `toggle_pool` (needs `set6={"l1_pool": True}`) names, per move,
its first listed variant and the `extra_set` values that change a toggle, plus whether feint and
reverse apply. No move, control or style is named here, and nothing is weighted: entries are only
added to the menu, and only when the search itself finds they gain.

Per seat, the pool holds:
- for the `k` moves outside the support with the best reply value against the other seat's mix (all
  of them with `k=None`), their first variant with every combination of a toggle extra set (or none),
  feint and reverse, other than the variant itself;
- with `support_children`, for every support candidate, the same combinations on that candidate.

Self-play (selfplay --toggle-pass JSON, round-3 manifest flag `toggle_pass`, e.g.
{"k": 5, "margin": 0.02, "support_children": false}; absent or null: off, exactly as before): the bot
is a `ToggleMatrixBot`, the engine is built with `set6` plus "l1_pool": true (so the header's
candidate_rules name it), and the pass's candidates, strategies, candidate values and picks are
recorded like any other search's, with its summary in the decision's `oracle.toggle_pass`.

**Reach options** (toggle-reach-fix; every one default off, and with all of them off the pass is the one above,
line for line: `run_pass`). Each is a key of the same flag; a key at its default is dropped by `parse_settings`, so
the command line, ledger tag, bot config and records of a flag without them are exactly what they were:
- `rank_toggled` (a): rank the roots by an optimistic bound of their best variant instead of their own value.
  Each root's variants are previewed against the other seat's `probe` most likely support moves; a variant's
  bound is its value there plus the rest of the support's mass at the best value (1). A root's score is the
  larger of its own reply value and its variants' best bound, and the `k` best scores are scanned.
- `support_roots` (b): moves in the support compete for the `k` roots too (`support_children` scans every
  support candidate's combinations on top of the `k`).
- `recheck` (c): after the re-solve, scanned entries that weren't admitted are checked again against the new
  support (payoffs already evaluated are reused), admitted on a gain over `margin`, and the game solved again,
  until no entry gains or `RECHECK_ROUNDS` rounds; `refine_admitted` also scans the one-factor neighbours (every
  factor the engine lists for it) of each admitted entry that joined the support, so a toggle combines with
  the factors the pool doesn't cross.
- `cut_turns` (d): the pass also runs on a decision whose search fell back to the whole kept table (an
  unconverged double oracle: a cut search), and a stop signal during the pass (anytime.Stopped) keeps the
  answer from before the pass instead of losing the decision.
- `max_previews`: a hard cap on the payoffs the pass asks for itself (probes, scans, rechecks, re-solves):
  every distinct pair of its view it evaluates counts, cached or not, so the budget is the bot's own and not
  what another bot on the same engine happened to preview first (a gate's seat order). Probes and scans that
  would pass it aren't asked (those roots keep their own value, those entries aren't
  scanned); a re-solve that would pass it stops, and the last certified answer (before the pass, or the last
  re-solve) is played.
- `resolve_budget` (full-search-leak-1129; needs `max_previews`): what the re-solves (the first and recheck's) may
  spend. Absent or "shared" (the default): `max_previews` caps the scan and the re-solves together, as before.
  null (or "unlimited"): the re-solves aren't capped, so an admitted entry is never dropped for lack of room; the
  probes and scans stay capped by `max_previews`. An integer N >= 1: the re-solves may spend N previews past
  `max_previews` (the scans still stop at `max_previews`).
- `best_root` (f): build each move's combinations on its best-valued listed variant (the one with the best reply
  value against the other seat's mix) instead of the pool's first listed one; with `support_roots` it covers
  moves already in the support.
- `hitstun_di` (h): for a seat in hitstun (its player state's `hitstun` > 0), DI is an axis of that seat's
  scanned roots and the DI values of its support candidates and of its `HITSTUN_DI_TOP` best-replying other
  listed candidates are scanned too (a DI choice made together with a move; refinement gives DI only to the 3
  likeliest support moves). The cap bounds the expansions: a seat in hitstun can still list thousands of
  candidates (a self-play turn listed ~5,600, i.e. ~90k DI children uncapped).
The root count (e) is the existing `k`: an integer (e.g. 20) or null for every pool root. Quick turns (g) are
quick_policy's "+l4qB" menus (playout.add_l4), not this pass.
The decision's `oracle.toggle_pass` then also holds `roots` (roots scanned per seat), `probe_pairs`,
`recheck_admitted`, `refine_scanned` and `budget_hit`; `admitted` and `previews` are as before.

**`xy_refine`** (data-grid-gap; default off, not a reach option): after the pass (plain or reach), the coarse-to-fine
XY aim refinement of yomibench.xy_refine runs on the same full turns, e.g. "xy_refine": {"k": 4, "beam": 2,
"steps": 3, "margin": 0.02, "max_previews": 600} (true: those defaults). Absent, null or false: off and dropped by
`parse_settings`, so the plain pass and every reach option behave, tag and record exactly as without it. With its
`reuse_known` on, the pass leaves the payoffs it evaluated in the bot's `(key, "known")` for xy_refine to read.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from itertools import product
from typing import Any

from yomibench.bots import (FACTOR_DEFAULTS, MatrixBot, _ask, _content, _factor_values, _replies, _resolve,
                            preview_states, preview_values, turn_candidates)
from yomibench.search import double_oracle

# The flag's defaults: production's variant (k=5, roots only).
DEFAULTS = {"k": 5, "margin": 0.02, "support_children": False}
# The reach options' defaults (all off; see the module doc). A key at its default never appears in parsed settings.
REACH = {"rank_toggled": False, "support_roots": False, "recheck": False, "refine_admitted": False,
         "cut_turns": False, "max_previews": None, "probe": 2, "best_root": False, "hitstun_di": False,
         "partial_fallback": False, "resolve_budget": "shared"}
HITSTUN_DI_TOP = 20  # (h): non-support candidates, best reply value first, whose DI values are scanned
RECHECK_ROUNDS = 4  # recheck rounds after the first re-solve, at most
VALUE_MAX = 1.0  # the best p1 value a preview can score (the value net's tanh, the evaluator's clip)
TOGGLES = ("extra_set", "feint", "reverse")  # the factors the pool's combinations already cross
NO_TOGGLES = {"feint": False, "reverse": False, "extra_sets": []}  # a pool entry with no toggles (DI axis only)


@dataclass(frozen=True)
class TogglePass:
    """The L1 pass's knobs. `k`: non-support moves scanned per seat (None: every one). `margin`:
    the best-response gain (p1 value units) an entry needs to be admitted (the self-play factor
    margin's default). `support_children`: also scan the support candidates' combined children
    (False scans the k roots only). The rest: the reach options (module doc), all off by default."""
    k: int | None = 5
    margin: float = 0.02
    support_children: bool = False
    rank_toggled: bool = False
    support_roots: bool = False
    recheck: bool = False
    refine_admitted: bool = False
    cut_turns: bool = False
    max_previews: int | None = None
    probe: int = 2
    best_root: bool = False
    hitstun_di: bool = False
    partial_fallback: bool = False
    resolve_budget: int | str | None = "shared"  # "shared" (max_previews caps re-solves too), None (uncapped) or N extra
    xy_refine: Any = None  # xy_refine.XyRefine (data-grid-gap) or None (off): not a reach option, see the module doc

    def reach(self) -> dict[str, Any]:
        """The reach options that are on ({} for the plain pass)."""
        out = {}
        for k, d in REACH.items():
            v = getattr(self, k)
            if v != d:
                out[k] = v
        if set(out) == {"probe"}:
            return {}  # probe alone changes nothing
        return out


def parse_settings(spec: Any) -> dict[str, Any] | None:
    """The `toggle_pass` flag (a JSON object or its text) checked, defaults filled in:
    {"k", "margin", "support_children"} plus any reach option given at a value other than its default;
    None (off) for None, "", "null" or "none". ValueError otherwise."""
    if spec is None or (isinstance(spec, str) and spec.strip().lower() in ("", "null", "none")):
        return None
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except json.JSONDecodeError as e:
            raise ValueError(f"toggle_pass {spec!r} isn't JSON ({e})") from e
        if spec is None:
            return None
    if not isinstance(spec, dict):
        raise ValueError(f"toggle_pass {spec!r} isn't a JSON object")
    unknown = sorted(set(spec) - set(DEFAULTS) - set(REACH) - {"xy_refine"})
    if unknown:
        raise ValueError(f"toggle_pass: unknown keys {unknown} (known: {', '.join([*DEFAULTS, *REACH, 'xy_refine'])})")
    out = {**DEFAULTS, **{k: v for k, v in spec.items() if k in DEFAULTS}}
    for name in ("rank_toggled", "support_roots", "recheck", "refine_admitted", "cut_turns", "best_root",
                 "hitstun_di", "partial_fallback"):
        v = spec.get(name, False)
        if not isinstance(v, bool):
            raise ValueError(f"toggle_pass: {name} {v!r} must be true or false")
        if v:
            out[name] = True
    mp = spec.get("max_previews")
    if mp is not None and (isinstance(mp, bool) or not isinstance(mp, int) or mp < 0):
        raise ValueError(f"toggle_pass: max_previews {mp!r} must be an integer >= 0 or null (no cap)")
    if mp is not None:
        out["max_previews"] = mp
    if "resolve_budget" in spec:
        rb = spec["resolve_budget"]
        if isinstance(rb, str) and rb.strip().lower() in ("shared", "unlimited"):
            rb = None if rb.strip().lower() == "unlimited" else "shared"
        elif rb is not None and (isinstance(rb, bool) or not isinstance(rb, int) or rb < 1):
            raise ValueError(f"toggle_pass: resolve_budget {rb!r} must be \"shared\", null / \"unlimited\" (re-solves "
                             "uncapped) or an integer >= 1 (previews the re-solves may spend past max_previews)")
        if rb != "shared":
            if mp is None:
                raise ValueError("toggle_pass: resolve_budget splits max_previews' cap; it needs max_previews")
            out["resolve_budget"] = rb
    probe = spec.get("probe", REACH["probe"])
    if isinstance(probe, bool) or not isinstance(probe, int) or probe < 1:
        raise ValueError(f"toggle_pass: probe {probe!r} must be a positive integer")
    if probe != REACH["probe"]:
        if not out.get("rank_toggled"):
            raise ValueError("toggle_pass: probe is rank_toggled's setting; it needs rank_toggled")
        out["probe"] = probe
    if out.get("refine_admitted") and not out.get("recheck"):
        raise ValueError("toggle_pass: refine_admitted scans in recheck's rounds; it needs recheck")
    k = out["k"]
    if k is not None and (isinstance(k, bool) or not isinstance(k, int) or k < 1):
        raise ValueError(f"toggle_pass: k {k!r} must be a positive integer or null (every move)")
    m = out["margin"]
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not math.isfinite(m) or m < 0:
        raise ValueError(f"toggle_pass: margin {m!r} must be a finite number >= 0")
    out["margin"] = float(m)
    if not isinstance(out["support_children"], bool):
        raise ValueError(f"toggle_pass: support_children {out['support_children']!r} must be true or false")
    from yomibench import xy_refine

    try:
        xy = xy_refine.parse(spec.get("xy_refine"))
    except ValueError as e:
        raise ValueError(f"toggle_pass: {e}") from e
    if xy is not None:  # only when on: a flag without it parses (and tags, and records) exactly as before
        out["xy_refine"] = xy
    return out


def settings_tag(settings: dict[str, Any]) -> str:
    """The ledger tag value of parsed settings, e.g. "k:5,margin:0.02,support_children:0"."""
    tag = (f"k:{'all' if settings['k'] is None else settings['k']},margin:{settings['margin']},"
           f"support_children:{int(settings['support_children'])}")
    for k in REACH:  # reach options only when on, so the plain pass's tag is what it was
        if k in settings:
            v = settings[k]
            tag += f",{k}:" + (str(int(v)) if isinstance(v, bool) else "unlimited" if v is None else str(v))
    if settings.get("xy_refine") is not None:
        from yomibench import xy_refine

        tag += ",xy_refine:" + xy_refine.tag(settings["xy_refine"])
    return tag


def make(settings: dict[str, Any] | None) -> TogglePass | None:
    if settings is None:
        return None
    reach = {k: settings[k] for k in REACH if k in settings}
    if settings.get("xy_refine") is not None:
        from yomibench import xy_refine

        reach["xy_refine"] = xy_refine.make(settings["xy_refine"])
    return TogglePass(settings["k"], settings["margin"], settings["support_children"], **reach)


def parse_set6(spec: Any) -> dict[str, bool] | None:
    """The `set6` flag: set 6's switches as {name: bool} (or its JSON text), passed to the
    engine as is (the engine refuses a name it doesn't know); None (the build's default) for None, "",
    "null" or "none". ValueError for anything that isn't such a mapping."""
    if spec is None or (isinstance(spec, str) and spec.strip().lower() in ("", "null", "none")):
        return None
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except json.JSONDecodeError as e:
            raise ValueError(f"set6 {spec!r} isn't JSON ({e})") from e
        if spec is None:
            return None
    if not isinstance(spec, dict) or not all(isinstance(k, str) and isinstance(v, bool) for k, v in spec.items()):
        raise ValueError(f"set6 {spec!r} isn't a JSON object of switch names to true/false")
    return dict(sorted(spec.items()))


def engine_set6(set6: dict[str, bool] | None, settings: dict[str, Any] | None) -> dict[str, bool] | None:
    """The set-6 switches the engine is built with: `set6`, plus "l1_pool": true when the pass is on
    (its pool needs it). Both off: None, so the engine is built exactly as before."""
    if settings is None:
        return set6
    return dict(sorted({**(set6 or {}), "l1_pool": True}.items()))


def _combos(feint: bool, reverse: bool, sets: list[int]) -> list[tuple[int, bool, bool]]:
    return list(product([0] + list(sets), [False, True] if feint else [False], [False, True] if reverse else [False]))


def pool_specs(obs, engine, view, strategies, replies, pools, k: int | None,
               support_children: bool = True) -> tuple[list, list[int], list[int]]:
    """The pass's expand specs [(key, spec)] for both seats (keys as `expand_near_support`'s), and
    each seat's full pool size (k = all) and how many of its specs are support children, counted before
    anything is asked."""
    cands = turn_candidates(obs, engine, view)
    out, sizes, sup = [], [0, 0], [0, 0]
    for seat in (0, 1):
        by_action = {p["action"]: p for p in pools[seat]}
        strat, u = strategies[seat], replies[seat]
        in_support = {cands[seat][i].action for i, p in enumerate(strat) if p > 0}
        best: dict[str, float] = {}
        for i, c in enumerate(cands[seat]):
            if c.action in by_action and c.action not in in_support:
                best[c.action] = max(best.get(c.action, float("-inf")), u[i])
        ranked = sorted(best, key=lambda a: (-best[a], a))
        roots: list[tuple[int, dict]] = []  # (candidate position in the view, pool entry)
        first = {c.id: i for i, c in enumerate(cands[seat])}
        for a in ranked:
            p = by_action[a]
            if p["candidate"] in first:
                roots.append((first[p["candidate"]], p))
        n_scan = len(roots) if k is None else min(k, len(roots))
        support = [(i, by_action[cands[seat][i].action]) for i, p in enumerate(strat)
                   if p > 0 and cands[seat][i].action in by_action]
        for n, (i, p) in enumerate(roots + support):
            c = cands[seat][i]
            combos = _combos(p["feint"], p["reverse"], p["extra_sets"])
            values = {f: (c.values or {}).get(f, FACTOR_DEFAULTS.get(f)) for f in (c.factors or {})}
            own = (values.get("extra_set", 0), values.get("feint", False), values.get("reverse", False))
            base = c.id if c.base is None else c.base
            entries = []
            for e, f, r in combos:
                if (e, f, r) == own:
                    continue
                nv = {**values, "extra_set": e}
                if p["feint"]:
                    nv["feint"] = f
                if p["reverse"]:
                    nv["reverse"] = r
                if e == 0 and "extra_set" not in (c.factors or {}):
                    nv.pop("extra_set")
                entries.append((seat, base, tuple(sorted(nv.items()))))
            sizes[seat] += len(entries)
            if n >= len(roots):
                sup[seat] += len(entries)
            if n < n_scan or (support_children and n >= len(roots)):  # scanned roots, then the support's children
                out.extend((key, {"seat": seat, "candidate": base, "extra_override": dict(key[2])}) for key in entries)
    return out, sizes, sup


def run_pass(bot: MatrixBot, obs, engine, result, cfg: TogglePass, seat: int | None = None):
    """The L1 pass on a converged oracle search's `result` (row, col, p1 value over the bot's view).
    Returns (result, info). Leaves the bot's cached result and replies updated in the turn cache."""
    t0 = time.perf_counter()
    info: dict[str, Any] = {"k": cfg.k}
    pool_fn = getattr(engine, "toggle_pool", None)
    oracle = engine.turn_cache.get("oracle") or {}
    if pool_fn is None or not oracle.get("converged") or oracle.get("fallback") or bot.policy is not None:
        info["skipped"] = "unsupported engine" if pool_fn is None else "not a converged unpruned oracle search"
        return result, info
    key = bot._key(seat)
    view = key
    cands = turn_candidates(obs, engine, view)
    row, col, value = result
    replies = engine.turn_cache.get((key, "replies")) or engine.turn_cache.get("replies")
    previewed0 = len(engine.turn_cache.get("previewed", {}))
    from yomibench.engine import EngineError
    try:
        pools = [pool_fn(0), pool_fn(1)]
    except EngineError as e:
        if "unknown_cmd" in str(e) or "toggle_pool" in str(e):
            info["skipped"] = "unsupported engine"
            return result, info
        raise
    specs, sizes, sup = pool_specs(obs, engine, view, (row, col), replies, pools, cfg.k,
                                   cfg.support_children)
    info["pool"] = sizes
    info["support_specs"] = sup
    info["specs"] = len(specs)
    asked: set = engine.turn_cache.setdefault("expanded", {}).setdefault(view, set())
    results: dict = engine.turn_cache.setdefault("expansions", {})
    keys = list(dict.fromkeys(k for k, _ in specs if k not in asked))
    asked.update(keys)
    fresh = set(keys)
    todo = list({k: s for k, s in specs if k in fresh and k not in results}.items())
    have: list[dict[str, list[int]]] = [{}, {}]
    for s in (0, 1):
        for x in cands[s]:
            have[s].setdefault(_content(x), []).append(x.id)
    if todo:
        _ask(obs, engine, todo)
    new: list[list[int]] = [[], []]
    for k in keys:
        s = k[0]
        c = _resolve(obs, engine, k, have[s])
        if c is None:
            continue
        cands[s].append(c)
        have[s].setdefault(_content(c), []).append(c.id)
        new[s].append(len(cands[s]) - 1)
    info["scanned"] = [len(new[0]), len(new[1])]
    info["ids"] = [[cands[s][i].id for i in new[s]] for s in (0, 1)]
    # Scan: each new entry against the other seat's final support.
    r_supp = [i for i, p in enumerate(row) if p > 0]
    c_supp = [j for j, p in enumerate(col) if p > 0]
    pairs = [(i, j) for i in new[0] for j in c_supp] + [(i, j) for j in new[1] for i in r_supp]
    vals = dict(zip(pairs, _values(bot, obs, engine, pairs, view))) if pairs else {}
    info["scan_pairs"] = len(pairs)
    gains: list[list[tuple[float, int]]] = [[], []]
    for i in new[0]:
        gains[0].append((sum(col[j] * vals[i, j] for j in c_supp) - value, i))
    for j in new[1]:
        gains[1].append((value - sum(row[i] * vals[i, j] for i in r_supp), j))
    admit = [[i for g, i in gains[s] if g > cfg.margin] for s in (0, 1)]
    info["admitted"] = [len(admit[0]), len(admit[1])]
    info["max_gain"] = [round(max((g for g, _ in gains[s]), default=0.0), 6) for s in (0, 1)]
    out = (row + [0.0] * len(new[0]), col + [0.0] * len(new[1]), value)
    resolved = False
    if admit[0] or admit[1]:
        # Re-solve on the searched candidates plus the admitted ones (entries not admitted stay listed
        # with probability 0: they were checked against the support the pass scanned).
        kept = [[i for i in range(len(row))] + admit[0], [j for j in range(len(col))] + admit[1]]

        def sub(ps):
            q = [(kept[0][a], kept[1][b]) for a, b in ps]
            out = _values(bot, obs, engine, q, view)
            vals.update(zip(q, out))  # every payoff the pass has (xy_refine's reuse_known reads them)
            return out

        pos = [{x: n for n, x in enumerate(kept[s])} for s in (0, 1)]
        start = ([pos[0][i] for i in r_supp + admit[0]], [pos[1][j] for j in c_supp + admit[1]])
        r = double_oracle(len(kept[0]), len(kept[1]), sub, bot.iterations, bot.tolerance, start=start)
        info["rounds"] = r.rounds
        info["converged"] = r.converged
        if r.converged:
            full = [[0.0] * len(cands[0]), [0.0] * len(cands[1])]
            for s, st in ((0, r.row), (1, r.col)):
                for x, p in zip(kept[s], st):
                    full[s][x] = p
            out = (full[0], full[1], r.value)
            u = _replies(r)
            rep = ([float("-inf")] * len(cands[0]), [float("-inf")] * len(cands[1]))
            for s in (0, 1):
                for x, v in zip(kept[s], u[s]):
                    rep[s][x] = v
            engine.turn_cache["replies"] = rep
            resolved = True
        info["value_gain"] = round(out[2] - value, 6)
    rep = engine.turn_cache.get("replies")
    if not resolved and rep is not None:  # the new entries: their value against the support scanned
        r0 = list(rep[0]) + [sum(col[j] * vals[i, j] for j in c_supp) for i in new[0]]
        r1 = list(rep[1]) + [-sum(row[i] * vals[i, j] for i in r_supp) for j in new[1]]
        engine.turn_cache["replies"] = (r0, r1)
    engine.turn_cache[(key, "replies")] = engine.turn_cache.get("replies")
    engine.turn_cache[key] = out
    _keep_known(cfg, engine, key, vals)
    info["previews"] = len(engine.turn_cache.get("previewed", {})) - previewed0
    info["seconds"] = round(time.perf_counter() - t0, 4)
    oracle["toggle_pass"] = info
    return out, info


def _variant_keys(seat: int, c, p: dict, axes: tuple[str, ...] = ()) -> list[tuple]:
    """Expand keys for candidate `c`'s pool entry `p`: every toggle combination other than its own (as
    pool_specs makes them), then each of `axes`' other values one at a time (the toggles as `c` has them)."""
    values = {f: (c.values or {}).get(f, FACTOR_DEFAULTS.get(f)) for f in (c.factors or {})}
    own = (values.get("extra_set", 0), values.get("feint", False), values.get("reverse", False))
    base = c.id if c.base is None else c.base
    out = []
    for e, f, r in _combos(p["feint"], p["reverse"], p["extra_sets"]) if p is not NO_TOGGLES else ():
        if (e, f, r) == own:
            continue
        nv = {**values, "extra_set": e}
        if p["feint"]:
            nv["feint"] = f
        if p["reverse"]:
            nv["reverse"] = r
        if e == 0 and "extra_set" not in (c.factors or {}):
            nv.pop("extra_set")
        out.append((seat, base, tuple(sorted(nv.items()))))
    for f in axes:
        if f not in (c.factors or {}):
            continue
        for v in _factor_values(f, c.factors[f]):
            if v != values.get(f):
                out.append((seat, base, tuple(sorted({**values, f: v}.items()))))
    return list(dict.fromkeys(out))


def _neighbour_keys(seat: int, c) -> list[tuple]:
    """Expand keys for every one-factor neighbour of `c` (each factor the engine lists for it, as factor
    refinement asks them around a support candidate)."""
    values = {f: (c.values or {}).get(f, FACTOR_DEFAULTS.get(f)) for f in (c.factors or {})}
    base = c.id if c.base is None else c.base
    out = []
    for f, allowed in (c.factors or {}).items():
        for v in _factor_values(f, allowed):
            if v != values.get(f):
                out.append((seat, base, tuple(sorted({**values, f: v}.items()))))
    return list(dict.fromkeys(out))


def run_reach(bot: MatrixBot, obs, engine, result, cfg: TogglePass, seat: int | None = None):
    """The pass with the reach options on (module doc); `run_pass`'s contract otherwise. Returns (result, info)."""
    t0 = time.perf_counter()
    info: dict[str, Any] = {"k": cfg.k, "reach": cfg.reach()}
    pool_fn = getattr(engine, "toggle_pool", None)
    key = bot._key(seat)
    # Everything the pass reads from the turn cache is this bot's own (its key): the engine is shared with the other
    # seat's bot in a gate, and whichever searched last would otherwise decide this bot's pass (the seat preflight).
    oracle = engine.turn_cache.get((key, "oracle")) or {}
    certified = oracle.get("converged") and not oracle.get("fallback")
    cut = bool(oracle.get("fallback"))  # an unconverged search answered from the whole (kept) table
    if pool_fn is None or bot.policy is not None or not (certified or (cfg.cut_turns and cut)):
        info["skipped"] = ("unsupported engine" if pool_fn is None else
                           "not a converged unpruned oracle search")
        return result, info
    if cut:
        info["cut"] = True
    view = key
    cands = turn_candidates(obs, engine, view)
    row, col, value = result
    replies = engine.turn_cache.get((key, "replies"))
    # (i, j) in the view -> p1 value, every payoff this pass evaluated. The preview budget counts these (the pass's
    # own asks), never the shared preview cache: a pair the other bot previewed first costs this bot the same.
    # With `partial_fallback`, pairs already evaluated by THIS bot's own base search (`(key, "known")`) are reused
    # directly without double-charging `max_previews`.
    base_known: dict[tuple[int, int], float] = (engine.turn_cache.get((key, "known")) or {}) if cfg.partial_fallback else {}
    pay: dict[tuple[int, int], float] = {}
    scan_limit: int | None = (int(cfg.max_previews * 0.75)
                              if cfg.partial_fallback and cfg.max_previews is not None else cfg.max_previews)

    def used() -> int:
        return len(pay)

    def has_pay(p: tuple[int, int]) -> bool:
        return p in pay or p in base_known

    def get_pay(p: tuple[int, int]) -> float:
        return pay[p] if p in pay else base_known[p]

    def cost(pairs) -> int:  # payoffs these pairs would ask for
        return sum(1 for p in dict.fromkeys(pairs) if p not in pay and p not in base_known)

    def fits(pairs, limit: int | None = None) -> bool:
        cap = cfg.max_previews if limit is None else limit
        if cap is None:
            return True
        ok = used() + cost(pairs) <= cap
        if not ok:
            info["budget_hit"] = True
        return ok

    def resolve_fits(pairs) -> bool:  # a re-solve's cap: max_previews unless resolve_budget splits it off
        if cfg.resolve_budget == "shared" or cfg.max_previews is None:
            return fits(pairs)
        return cfg.resolve_budget is None or fits(pairs, cfg.max_previews + cfg.resolve_budget)

    def values(pairs, strict: bool = False) -> list[float]:
        todo = [p for p in dict.fromkeys(pairs) if p not in pay and p not in base_known]
        if todo:
            if strict and not resolve_fits(todo):
                raise _OverBudget
            pay.update(zip(todo, _values(bot, obs, engine, todo, view)))
        return [get_pay(p) for p in pairs]

    asked: set = engine.turn_cache.setdefault("expanded", {}).setdefault(view, set())
    results: dict = engine.turn_cache.setdefault("expansions", {})
    have: list[dict[Any, list[int]]] = [{}, {}]
    have_n = [0, 0]

    def expand(keys) -> dict[tuple, int]:
        """Ask for `keys` not asked in this view before; {key: its position in the view} for those built."""
        keys = list(dict.fromkeys(k for k in keys if k not in asked))
        asked.update(keys)
        todo = [(k, _spec_of(k)) for k in keys if k not in results]
        for s in (0, 1):
            cur_n = len(cands[s])
            if have_n[s] < cur_n:
                for x in cands[s][have_n[s]:cur_n]:
                    have[s].setdefault(_content(x), []).append(x.id)
                have_n[s] = cur_n
        if todo:
            _ask(obs, engine, todo)
        got = {}
        for k in keys:
            s = k[0]
            c = _resolve(obs, engine, k, have[s])
            if c is None:
                continue
            cands[s].append(c)
            have[s].setdefault(_content(c), []).append(c.id)
            have_n[s] = len(cands[s])
            got[k] = len(cands[s]) - 1
        return got

    from yomibench.engine import EngineError
    try:
        pools = [pool_fn(0), pool_fn(1)]
    except EngineError as e:
        if "unknown_cmd" in str(e) or "toggle_pool" in str(e):
            info["skipped"] = "unsupported engine"
            oracle["toggle_pass"] = info
            return result, info
        raise
    strat = (row, col)
    supp = ([i for i, p in enumerate(row) if p > 0], [j for j, p in enumerate(col) if p > 0])

    def pair(s: int, i: int, o: int) -> tuple[int, int]:  # seat s's entry i against the other seat's o
        return (i, o) if s == 0 else (o, i)

    # Roots: per seat, (score, position, pool entry), best first.
    roots: list[list[tuple[float, int, dict]]] = [[], []]
    by_action = [{p["action"]: p for p in pools[s]} for s in (0, 1)]
    for s in (0, 1):
        in_support = {cands[s][i].action for i in supp[s]}
        best: dict[str, float] = {}
        arg: dict[str, int] = {}  # each move's best-valued variant (its first, on ties)
        for i, c in enumerate(list(cands[s])[:len(strat[s])]):
            if c.action in by_action[s] and (cfg.support_roots or c.action not in in_support):
                if c.action not in arg or replies[s][i] > best[c.action]:
                    arg[c.action] = i
                best[c.action] = max(best.get(c.action, float("-inf")), replies[s][i])
        first = {c.id: i for i, c in enumerate(cands[s])}
        for a in sorted(best, key=lambda a: (-best[a], a)):
            p = by_action[s][a]
            if cfg.best_root and cands[s][arg[a]].factors:  # (f) combos on the best-valued variant
                roots[s].append((best[a], arg[a], p))
            elif p["candidate"] in first:
                roots[s].append((best[a], first[p["candidate"]], p))
    # (h) a seat in hitstun: DI is one more axis there, on the roots and on every support candidate
    players = (obs.state or {}).get("players") or [{}, {}]
    stun = [bool(cfg.hitstun_di and isinstance(players[s].get("hitstun"), (int, float)) and players[s]["hitstun"] > 0)
            for s in (0, 1)]
    axes = [("di",) if stun[s] else () for s in (0, 1)]
    if cfg.hitstun_di:
        info["hitstun"] = stun
    info["pool"] = [len(pools[0]), len(pools[1])]
    variants: dict[tuple[int, int], list[int]] = {}  # (seat, root position) -> its variants' positions

    if cfg.rank_toggled:
        # (a) every root's variants, probed against the other seat's most likely support moves.
        probe = [sorted(supp[1 - s], key=lambda o: (-strat[1 - s][o], o))[:cfg.probe] for s in (0, 1)]
        mass = [sum(strat[1 - s][o] for o in probe[s]) for s in (0, 1)]
        keys_of = {}
        spent = 0
        for s in (0, 1):
            for _, i, p in roots[s]:
                ks = [k for k in _variant_keys(s, cands[s][i], p, axes[s]) if k not in asked]
                if scan_limit is not None and used() + spent + len(ks) * len(probe[s]) > scan_limit:
                    info["budget_hit"] = True
                    continue  # this root keeps its own value
                spent += len(ks) * len(probe[s])
                keys_of[(s, i)] = ks
        got = expand([k for ks in keys_of.values() for k in ks])
        for (s, i), ks in keys_of.items():
            variants[(s, i)] = [got[k] for k in ks if k in got]
        pairs = [pair(s, v, o) for (s, _), vs in variants.items() for v in vs for o in probe[s]]
        values(pairs)
        info["probe_pairs"] = len(pairs)
        rescored: list[list[tuple[float, int, dict]]] = [[], []]
        for s in (0, 1):
            sign = 1.0 if s == 0 else -1.0
            for score, i, p in roots[s]:
                bounds = [sum(strat[1 - s][o] * sign * get_pay(pair(s, v, o)) for o in probe[s])
                          + (1.0 - mass[s]) * VALUE_MAX for v in variants.get((s, i), [])]
                rescored[s].append((max([score, *bounds]), i, p))
            rescored[s].sort(key=lambda t: (-t[0], cands[s][t[1]].action))
        roots = rescored

    # The scanned entries, per seat, in order: the k best roots' variants, then the support's children.
    scan: list[list[int]] = [[], []]
    n_roots = [0, 0]
    for s in (0, 1):
        top = roots[s] if cfg.k is None else roots[s][:cfg.k]
        n_roots[s] = len(top)
        if cfg.best_root:
            info.setdefault("root_ids", [[], []])[s] = [cands[s][i].id for _, i, _p in top]
        need = {}
        for _, i, p in top:
            if (s, i) not in variants:
                need[(s, i)] = _variant_keys(s, cands[s][i], p, axes[s])
        if cfg.support_children:
            for i in supp[s]:
                p = by_action[s].get(cands[s][i].action)
                if p is not None:
                    need[(s, i, "support")] = _variant_keys(s, cands[s][i], p, axes[s])
        di_set: list[int] = []
        if stun[s]:  # (h) DI values of the support and the best-replying others (no toggles needed)
            insup = set(supp[s])
            rest = sorted((i for i in range(len(strat[s])) if i not in insup), key=lambda i: (-replies[s][i], i))
            di_set = list(supp[s]) + rest[:HITSTUN_DI_TOP]
            for i in di_set:
                need[(s, i, "di")] = _variant_keys(s, cands[s][i], NO_TOGGLES, ("di",))
        got = expand([k for ks in need.values() for k in ks])
        for (s2, i, *_), ks in need.items():
            variants.setdefault((s2, i), []).extend(got[k] for k in ks if k in got)
        for _, i, _p in top:
            scan[s] += variants.get((s, i), [])
        if cfg.support_children or stun[s]:
            for i in dict.fromkeys((list(supp[s]) if cfg.support_children else []) + di_set if stun[s] else supp[s]):
                scan[s] += variants.get((s, i), []) if not any(t[1] == i for t in top) else []
        scan[s] = list(dict.fromkeys(scan[s]))
    info["roots"] = n_roots

    def gains_against(entries, st, v, sup) -> list[list[tuple[float, int]]]:
        values([pair(s, e, o) for s in (0, 1) for e in entries[s] for o in sup[1 - s]])  # one batch
        out: list[list[tuple[float, int]]] = [[], []]
        for s in (0, 1):
            for e in entries[s]:
                u = sum(st[1 - s][o] * get_pay(pair(s, e, o)) for o in sup[1 - s])
                out[s].append((u - v if s == 0 else v - u, e))
        return out

    def affordable(entries, sup, limit: int | None = None) -> list[list[int]]:
        """`entries` cut to what the budget pays for, in order (an entry needs every pair against `sup`).
        Incremental: the previews the entries taken so far need are kept as a set (the full lists' pairs), so
        each entry costs only its own pairs (the same entries as checking `fits` on every prefix)."""
        cap = cfg.max_previews if limit is None else limit
        if cap is None:
            return [list(entries[0]), list(entries[1])]
        out: list[list[int]] = [[], []]
        room = cap - used()
        need: set = set()
        for s in (0, 1):
            for e in entries[s]:
                new = set()
                for o in sup[1 - s]:
                    p = pair(s, e, o)
                    if not has_pay(p) and p not in need:
                        new.add(p)
                if len(need) + len(new) <= room:
                    need |= new
                    out[s].append(e)
                else:
                    info["budget_hit"] = True
        return out

    scan = affordable(scan, supp, limit=scan_limit)
    info["scanned"] = [len(scan[0]), len(scan[1])]
    gains = gains_against(scan, strat, value, supp)
    info["scan_pairs"] = sum(len(scan[s]) * len(supp[1 - s]) for s in (0, 1))
    if cfg.partial_fallback:
        admit = [[e for _, e in sorted(((g, e) for g, e in gains[s] if g > cfg.margin), key=lambda t: (-t[0], t[1]))]
                 for s in (0, 1)]
    else:
        admit = [[e for g, e in gains[s] if g > cfg.margin] for s in (0, 1)]
    info["admitted"] = [len(admit[0]), len(admit[1])]
    info["max_gain"] = [round(max((g for g, _ in gains[s]), default=0.0), 6) for s in (0, 1)]
    kept = [list(range(len(row))), list(range(len(col)))]
    final = None  # (row, col, value, r) over the whole view, the last converged re-solve

    def resolve(start_extra):
        pos = [{x: n for n, x in enumerate(kept[s])} for s in (0, 1)]

        def sub(ps):  # the budget is hard: a re-solve that would pass it stops (the last answer stands)
            return values([(kept[0][a], kept[1][b]) for a, b in ps], strict=True)
        cur = final or (row, col, value, None)
        start = tuple([pos[s][x] for x in [i for i, p in enumerate(cur[s]) if p > 0] + start_extra[s]]
                      for s in (0, 1))
        try:
            r = double_oracle(len(kept[0]), len(kept[1]), sub, bot.iterations, bot.tolerance, start=start)
        except _OverBudget:
            info["resolve_stopped"] = info.get("resolve_stopped", 0) + 1
            return None
        info["rounds"] = info.get("rounds", 0) + r.rounds
        info["converged"] = r.converged
        if not r.converged:
            return None
        full = [[0.0] * len(cands[0]), [0.0] * len(cands[1])]
        for s, st in ((0, r.row), (1, r.col)):
            for x, p in zip(kept[s], st):
                full[s][x] = p
        return full[0], full[1], r.value, r

    def resolve_batch(extra):
        """Add `extra` to `kept` and re-solve; with `partial_fallback`, on `_OverBudget` retry progressively
        smaller top-gain prefixes down to 1 per seat instead of reverting the whole pass."""
        base_kept = [list(kept[0]), list(kept[1])]
        for s in (0, 1):
            kept[s] = base_kept[s] + extra[s]
        res = resolve(extra)
        if res is not None:
            return res, extra
        if cfg.partial_fallback:
            cap = max(len(extra[0]), len(extra[1])) // 2
            while cap >= 1:
                sub_extra = [extra[0][:cap], extra[1][:cap]]
                for s in (0, 1):
                    kept[s] = base_kept[s] + sub_extra[s]
                res = resolve(sub_extra)
                if res is not None:
                    info["partial_fallback"] = [len(sub_extra[0]), len(sub_extra[1])]
                    return res, sub_extra
                cap //= 2
            for s in (0, 1):
                kept[s] = base_kept[s]
        return None, [[], []]

    if admit[0] or admit[1]:
        final, _ = resolve_batch(admit)
        info["recheck_admitted"] = [0, 0]
        rounds = 0
        refined: set = set()
        while final is not None and (cfg.recheck or cfg.refine_admitted) and rounds < RECHECK_ROUNDS:
            rounds += 1
            fsup = ([i for i, p in enumerate(final[0]) if p > 0], [j for j, p in enumerate(final[1]) if p > 0])
            inkept = [set(kept[0]), set(kept[1])]
            todo = [[e for e in scan[s] if e not in inkept[s]] for s in (0, 1)]
            if cfg.refine_admitted:  # the admitted entries in the support: their one-factor neighbours too
                fresh = [[e for e in kept[s][len(strat[s]):] if e in fsup[s] and (s, e) not in refined]
                         for s in (0, 1)]
                for s in (0, 1):
                    refined.update((s, e) for e in fresh[s])
                got = expand([k for s in (0, 1) for e in fresh[s] for k in _neighbour_keys(s, cands[s][e])])
                for k, x in got.items():
                    todo[k[0]].append(x)
                    scan[k[0]].append(x)
                info["refine_scanned"] = [info.get("refine_scanned", [0, 0])[s] + sum(k[0] == s for k in got)
                                          for s in (0, 1)]
            todo = affordable(todo, fsup)
            g = gains_against(todo, final[:2], final[2], fsup)
            if cfg.partial_fallback:
                more = [[e for _, e in sorted(((gg, e) for gg, e in g[s] if gg > cfg.margin),
                                              key=lambda t: (-t[0], t[1]))] for s in (0, 1)]
            else:
                more = [[e for gg, e in g[s] if gg > cfg.margin] for s in (0, 1)]
            if not (more[0] or more[1]):
                break
            nxt, used_more = resolve_batch(more)
            if nxt is None:
                if not cfg.partial_fallback:
                    for s in (0, 1):  # back to the last certified subgame
                        kept[s] = kept[s][:len(kept[s]) - len(more[s])]
                info["converged"] = True  # `final` (the answer played) is the last converged solve
                break
            for s in (0, 1):
                info["recheck_admitted"][s] += len(used_more[s])
            final = nxt
        info["recheck_rounds"] = rounds
    out = (row + [0.0] * (len(cands[0]) - len(row)), col + [0.0] * (len(cands[1]) - len(col)), value)
    if final is not None:  # padded: refine_admitted may have listed more after the last re-solve
        out = tuple(list(final[s]) + [0.0] * (len(cands[s]) - len(final[s])) for s in (0, 1)) + (final[2],)
        info["value_gain"] = round(out[2] - value, 6)
    elif admit[0] or admit[1]:
        info["value_gain"] = 0.0
    # Replies over the whole view: exact where every pair against the other seat's played support is known.
    sup = ([i for i, p in enumerate(out[0]) if p > 0], [j for j, p in enumerate(out[1]) if p > 0])
    base_rep = replies if final is None else _replies_of(final[3], kept, cands)
    rep: tuple[list[float], list[float]] = ([], [])
    for s in (0, 1):
        sign = 1.0 if s == 0 else -1.0
        r_s = list(base_rep[s]) if base_rep is not None else []
        r_s += [float("-inf")] * (len(cands[s]) - len(r_s))
        for e in range(len(cands[s])):
            if r_s[e] == float("-inf") and all(has_pay(pair(s, e, o)) for o in sup[1 - s]):
                r_s[e] = sign * sum(out[1 - s][o] * get_pay(pair(s, e, o)) for o in sup[1 - s])
        rep[s].extend(r_s)
    engine.turn_cache["replies"] = rep
    engine.turn_cache[(key, "replies")] = rep
    engine.turn_cache[key] = out
    _keep_known(cfg, engine, key, pay)
    info["ids"] = [[cands[s][i].id for i in scan[s]] for s in (0, 1)]
    info["previews"] = used()
    info["seconds"] = round(time.perf_counter() - t0, 4)
    oracle["toggle_pass"] = info
    return out, info


class _OverBudget(Exception):
    """A re-solve needed previews past its cap (max_previews, or max_previews + resolve_budget)."""


def _keep_known(cfg: TogglePass, engine, key, pay: dict) -> None:
    """With xy_refine's `reuse_known`: this bot's known payoffs (its search's `(key, "known")`) plus the pass's own,
    for xy_refine to read instead of asking (and charging) them again. Off: the turn cache is left as it was."""
    if cfg.xy_refine is None or not getattr(cfg.xy_refine, "reuse_known", False) or not pay:
        return
    engine.turn_cache[(key, "known")] = {**(engine.turn_cache.get((key, "known")) or {}), **pay}


def _replies_of(r, kept, cands) -> tuple[list[float], list[float]]:
    u = _replies(r)
    rep = ([float("-inf")] * len(cands[0]), [float("-inf")] * len(cands[1]))
    for s in (0, 1):
        for x, v in zip(kept[s], u[s]):
            rep[s][x] = v
    return rep


def _spec_of(key: tuple) -> dict[str, Any]:
    seat, base, values = key
    return {"seat": seat, "candidate": base, "extra_override": dict(values)}


def _values(bot, obs, engine, pairs, view) -> list[float]:
    return preview_values(obs, engine, pairs, bot.value, 0, view)


class ToggleMatrixBot(MatrixBot):
    """MatrixBot with the L1 pass after each full oracle decision (`toggle_pass`; None: exactly
    MatrixBot). Its search key carries the pass, so its cached results never mix with a plain bot's.
    A playout-capped (cheap) decision runs no pass: `cheap()` returns a bot without it."""

    def __init__(self, *args, toggle_pass: TogglePass | None = TogglePass(), **kw):
        super().__init__(*args, **kw)
        self.toggle_pass = toggle_pass
        if toggle_pass is not None:
            self.name += "-l1"

    @classmethod
    def wrap(cls, bot: MatrixBot, toggle_pass: TogglePass) -> "ToggleMatrixBot":
        """`bot` (a MatrixBot as make_bot built it: its value, search settings and exploration) with the pass."""
        out = cls.__new__(cls)
        out.__dict__.update(bot.__dict__)
        out.toggle_pass = toggle_pass
        out.name = bot.name + "-l1"
        return out

    def _key(self, seat: int | None = None) -> tuple:
        key = super()._key(seat)
        return key if self.toggle_pass is None else key + (("toggle_pass", self.toggle_pass),)

    def search_turn(self, obs, engine, seat: int | None = None):
        if self.toggle_pass is None or self.mode != "oracle" or not self.refine_rounds:
            return super().search_turn(obs, engine, seat)
        key = self._key(seat)
        cached = engine.turn_cache.get(key)
        if cached is not None:
            return cached
        result = super().search_turn(obs, engine, seat)
        if not self.toggle_pass.reach():
            out, _ = run_pass(self, obs, engine, result, self.toggle_pass, seat)
        elif not self.toggle_pass.cut_turns:
            out, _ = run_reach(self, obs, engine, result, self.toggle_pass, seat)
        else:
            from yomibench.anytime import Stopped

            try:
                out, _ = run_reach(self, obs, engine, result, self.toggle_pass, seat)
            except Stopped as e:  # (d) the clock stopped the pass: play the answer from before it
                out = _keep_before_pass(self, obs, engine, result, seat, e.why)
        if self.toggle_pass.xy_refine is not None:
            out = _run_xy_refine(self, obs, engine, out, seat)
        return out

    def cheap(self) -> MatrixBot:
        # Quick turns run no pass (quick-toggles-di retrains the quick policy instead); to try the pass there,
        # keep `toggle_pass` here and give the cheap bot refine_rounds >= 1 (search_turn's condition).
        bot = super().cheap()
        bot.toggle_pass = None
        return bot

    def config(self) -> dict[str, Any]:
        c = super().config()
        if self.toggle_pass is not None:
            c["toggle_pass"] = {"k": self.toggle_pass.k, "margin": self.toggle_pass.margin,
                                "support_children": self.toggle_pass.support_children,
                                **self.toggle_pass.reach(),  # reach options only when on
                                **({"xy_refine": self.toggle_pass.xy_refine.config()}
                                   if self.toggle_pass.xy_refine is not None else {})}
        return c


def _keep_before_pass(bot, obs, engine, result, seat, why: str):
    """(d): the pass was stopped part-way. The answer is the search's from before it, its strategies padded with
    zeros over whatever the pass had added to the bot's lists (and their replies with -inf: never evaluated)."""
    key = bot._key(seat)
    cands = turn_candidates(obs, engine, key)
    row, col, value = result
    out = (row + [0.0] * (len(cands[0]) - len(row)), col + [0.0] * (len(cands[1]) - len(col)), value)
    rep = engine.turn_cache.get((key, "replies"))
    if rep is not None:
        rep = tuple(list(r) + [float("-inf")] * (len(cands[s]) - len(r)) for s, r in enumerate(rep))
        engine.turn_cache["replies"] = rep
    engine.turn_cache[(key, "replies")] = rep
    engine.turn_cache[key] = out
    oracle = engine.turn_cache.get((key, "oracle"))
    if oracle is not None:
        oracle["toggle_pass"] = {**(oracle.get("toggle_pass") or {}), "stopped": why}
    return out


def _run_xy_refine(bot, obs, engine, result, seat):
    """data-grid-gap: the XY aim refinement (yomibench.xy_refine) after the pass. A stop signal during it
    (anytime.Stopped, human play's clock) keeps the answer from before it, as `cut_turns` does for the pass."""
    from yomibench import xy_refine
    from yomibench.anytime import Stopped

    try:
        out, _ = xy_refine.run(bot, obs, engine, result, bot.toggle_pass.xy_refine, seat)
    except Stopped as e:
        out = _keep_before_pass(bot, obs, engine, result, seat, e.why)
        oracle = engine.turn_cache.get((bot._key(seat), "oracle"))
        if oracle is not None:
            oracle["xy_refine"] = {"stopped": e.why}
    return out
