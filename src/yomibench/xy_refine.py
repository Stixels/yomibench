"""Coarse-to-fine XY aim refinement after a full decision's search (off unless the toggle-pass flag asks for it).

The base lists aim every data plot on a coarse grid (8 directions, a few lengths), and the engine's `xy` factor
(candidate set 7's `xy_fine` switch) lists each aimed candidate's finer children: a path of steps that turn
the aim by 15 / 7.5 / 3.75 degrees or change its length by 25 / 12.5 / 6.25% of the plot, one step per child, at
most three per widget. Factor refinement asks those children only for support candidates, one step per round over
its rounds, so an aim between grid points is reached only when the grid point next to it is already played, and
never more than two steps deep. This pass walks them deliberately, after the search (and the toggle pass) converge:

- **Roots:** per seat, the `k` listed candidates with `xy` children that reply best against the other seat's mix
  (support candidates included: they reply at the game value). Those are the best coarse aims.
- **Descent:** from each root, a beam search over its children: every child of the frontier is listed and valued
  against the other seat's support (its reply value), and the `beam` best children of the level are the next
  frontier, until no child has children or `steps` levels.
- **Admission:** every child the descent valued whose best-response gain (its reply value over the game value, from
  its own side) is above `margin` joins the game, which is solved again (a double oracle warm-started from the
  support plus the admitted entries). The others stay listed with probability 0: they were checked against the
  support the descent scanned.
- **Budget:** `max_previews` caps the payoffs the pass asks for (descent and re-solve), counted as distinct pairs of
  this bot's view whether cached or not, so the budget is the bot's own and never depends on what another bot on
  the same engine previewed first. Children past it aren't valued (in a fixed order: seat, root rank, frontier
  rank, the engine's child order), and a re-solve that would pass it stops, so the answer from before the pass is
  played. No wall-clock limit: the same position always gives the same answer.

Nothing names a move, a widget or a character: what gets refined is read off the engine's factor lists, and nothing
is weighted; entries are only added, and only when the search's own values say they gain. Quick (playout-capped)
turns never run it (ToggleMatrixBot.cheap drops the pass), and neither do cut (unconverged) searches or policy-pruned
bots.

Everything it reads from the turn cache is this bot's own (`(key, "oracle")`, `(key, "replies")`): in a gate the
engine is shared with the other seat's bot, and whichever searched last must not decide this bot's pass.

The flag: the toggle pass's `xy_refine` key, e.g. {"k": 5, "margin": 0.02, "support_children": false,
"xy_refine": {"k": 4, "beam": 2, "steps": 3, "margin": 0.02, "max_previews": 600}} (missing keys take DEFAULTS;
absent, null or false: off, and the toggle pass's argv, tag, config and records are what they were). The decision's
`oracle.xy_refine` holds the pass's summary.

**v2 options** (xy-refine-v2; every one default off, and a key at its default is dropped by `parse`, so the flag, tag,
config, records and play of a spec without them are exactly what they were):
- `reuse_known`: the payoffs this bot already has for the turn (its search's and its toggle pass's: the bot's own
  `(key, "known")`, which the toggle pass then extends with its own) are read, not asked again, and never count
  against `max_previews`. Without it every pair the re-solve's best-response checks touch is charged, so a re-solve
  over a few hundred candidates passes a 600 cap almost always and the admitted aims are dropped.
- `resolve_budget` (needs `max_previews`): what the re-solve may spend, as the toggle pass's key of the same name.
  "shared" (the default): `max_previews` caps the descent and the re-solve together. null (or "unlimited"): the
  re-solve isn't capped (the descent still is). An integer N >= 1: the re-solve may spend N previews past
  `max_previews`.
- `distinct_moves`: the `k` roots are `k` different moves (each move's best-replying candidate), planar aims first:
  a move whose data holds an XY point ranks ahead of one whose aimed widgets are all one-dimensional (a slider or a
  count). Without it one move's variants can take every root.
- `cut_turns`: the pass also runs on a decision whose search fell back to the whole kept table (a cut search).
With any of them on, the summary also holds `root_moves` (distinct moves among each seat's roots) and `changed`
(whether each seat's strategy differs from the one from before the pass).
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass
from typing import Any

from yomibench.bots import FACTOR_DEFAULTS, _ask, _content, _replies, preview_states, turn_candidates
from yomibench.search import double_oracle

FACTOR = "xy"  # the engine's fine-aim factor (candidate set 7's xy_fine): its values are child paths
DEFAULTS = {"k": 4, "beam": 2, "steps": 3, "margin": 0.02, "max_previews": 600}
V2 = {"reuse_known": False, "resolve_budget": "shared", "distinct_moves": False, "cut_turns": False}  # all off


@dataclass(frozen=True)
class XyRefine:
    """The pass's knobs (module doc). `max_previews` None: no cap (tests and measurements only)."""
    k: int = 4
    beam: int = 2
    steps: int = 3
    margin: float = 0.02
    max_previews: int | None = 600
    reuse_known: bool = False
    resolve_budget: int | str | None = "shared"  # "shared", None (re-solve uncapped) or N previews past max_previews
    distinct_moves: bool = False
    cut_turns: bool = False

    def config(self) -> dict[str, Any]:
        """The knobs; the v2 options only when on, so a config without them is what it was."""
        return {k: v for k, v in asdict(self).items() if k not in V2 or v != V2[k]}

    def v2(self) -> bool:
        return any(getattr(self, k) != d for k, d in V2.items())


def parse(spec: Any) -> dict[str, Any] | None:
    """The `xy_refine` key checked, defaults filled in; None (off) for None or false; true takes the defaults."""
    if spec is None or spec is False:
        return None
    if spec is True:
        spec = {}
    if not isinstance(spec, dict):
        raise ValueError(f"xy_refine {spec!r} must be a JSON object, true, false or null")
    unknown = sorted(set(spec) - set(DEFAULTS) - set(V2))
    if unknown:
        raise ValueError(f"xy_refine: unknown keys {unknown} (known: {', '.join([*DEFAULTS, *V2])})")
    out = {**DEFAULTS, **{k: v for k, v in spec.items() if k in DEFAULTS}}
    for name in ("k", "beam", "steps"):
        v = out[name]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise ValueError(f"xy_refine: {name} {v!r} must be a positive integer")
    m = out["margin"]
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not math.isfinite(m) or m < 0:
        raise ValueError(f"xy_refine: margin {m!r} must be a finite number >= 0")
    out["margin"] = float(m)
    mp = out["max_previews"]
    if mp is not None and (isinstance(mp, bool) or not isinstance(mp, int) or mp < 0):
        raise ValueError(f"xy_refine: max_previews {mp!r} must be an integer >= 0 or null (no cap)")
    for name in ("reuse_known", "distinct_moves", "cut_turns"):
        v = spec.get(name, False)
        if not isinstance(v, bool):
            raise ValueError(f"xy_refine: {name} {v!r} must be true or false")
        if v:
            out[name] = True
    if "resolve_budget" in spec:
        rb = spec["resolve_budget"]
        if isinstance(rb, str) and rb.strip().lower() in ("shared", "unlimited"):
            rb = None if rb.strip().lower() == "unlimited" else "shared"
        elif rb is not None and (isinstance(rb, bool) or not isinstance(rb, int) or rb < 1):
            raise ValueError(f"xy_refine: resolve_budget {rb!r} must be \"shared\", null / \"unlimited\" (re-solve "
                             "uncapped) or an integer >= 1 (previews the re-solve may spend past max_previews)")
        if rb != "shared":
            if mp is None:
                raise ValueError("xy_refine: resolve_budget splits max_previews' cap; it needs max_previews")
            out["resolve_budget"] = rb
    return out


def tag(settings: dict[str, Any]) -> str:
    """The settings as the toggle pass's ledger tag carries them, e.g. "k4/beam2/steps3/margin0.02/mp600"."""
    mp = settings["max_previews"]
    out = (f"k{settings['k']}/beam{settings['beam']}/steps{settings['steps']}/margin{settings['margin']}/"
           f"mp{'none' if mp is None else mp}")
    for k, d in V2.items():  # v2 options only when on, so a tag without them is what it was
        if k in settings and settings[k] != d:
            v = settings[k]
            out += f"/{k}" + ("" if v is True else ":unlimited" if v is None else f":{v}")
    return out


def make(settings: dict[str, Any] | None) -> XyRefine | None:
    return None if settings is None else XyRefine(**settings)


def _values_of(c) -> dict[str, Any]:
    return {f: (c.values or {}).get(f, FACTOR_DEFAULTS.get(f)) for f in (c.factors or {})}


def _key_of(seat: int, c) -> tuple:
    """A listed candidate's expand key (as expand_near_support makes them: its base and its factor values)."""
    return (seat, c.id if c.base is None else c.base, tuple(sorted(_values_of(c).items())))


def planar(data: Any) -> bool:
    """Whether a candidate's data holds an XY point (a dict with numeric x and y): a 2D aim. A slider or a count is
    one number (e.g. {"x": n} alone)."""
    if isinstance(data, dict):
        if all(isinstance(data.get(a), (int, float)) and not isinstance(data.get(a), bool) for a in ("x", "y")):
            return True
        return any(planar(v) for v in data.values())
    if isinstance(data, (list, tuple)):
        return any(planar(v) for v in data)
    return False


def children(c) -> list[Any]:
    """`c`'s finer aims: the engine's listed child paths (empty for a candidate without the factor)."""
    kids = (c.factors or {}).get(FACTOR)
    return list(kids) if isinstance(kids, (list, tuple)) else []


def child_keys(seat: int, c) -> list[tuple]:
    values = _values_of(c)
    base = c.id if c.base is None else c.base
    return [(seat, base, tuple(sorted({**values, FACTOR: v}.items()))) for v in children(c) if v != values.get(FACTOR)]


class _OverBudget(Exception):
    pass


def run(bot, obs, engine, result, cfg: XyRefine, seat: int | None = None):
    """The pass on `result` (row, col, p1 value over the bot's view, from a converged unpruned oracle search and
    the toggle pass). Returns (result, info); leaves the bot's result and replies updated in the turn cache."""
    t0 = time.perf_counter()
    info: dict[str, Any] = {"cfg": cfg.config()}
    key = bot._key(seat)
    oracle = engine.turn_cache.get((key, "oracle")) or {}
    cut = bool(oracle.get("fallback"))  # an unconverged search answered from the whole (kept) table
    certified = oracle.get("converged") and not cut
    if bot.policy is not None or not (certified or (cfg.cut_turns and cut)):
        info["skipped"] = "not a converged unpruned oracle search"
        oracle["xy_refine"] = info
        return result, info
    if cut:
        info["cut"] = True
    view = key
    cands = turn_candidates(obs, engine, view)
    row, col, value = result
    row = list(row) + [0.0] * (len(cands[0]) - len(row))
    col = list(col) + [0.0] * (len(cands[1]) - len(col))
    strat = (row, col)
    replies = engine.turn_cache.get((key, "replies"))
    if replies is None:
        info["skipped"] = "no replies"
        oracle["xy_refine"] = info
        return result, info
    supp = ([i for i, p in enumerate(row) if p > 0], [j for j, p in enumerate(col) if p > 0])
    pay: dict[tuple[int, int], float] = {}  # (i, j) -> p1 value: every payoff this pass asked for (its budget)
    # reuse_known: this bot's own payoffs from before the pass (same view positions), read free and never charged.
    # Off: empty, so every lookup is charged as before.
    known: dict[tuple[int, int], float] = (engine.turn_cache.get((key, "known")) or {}) if cfg.reuse_known else {}
    resolve_cap = (cfg.max_previews if cfg.resolve_budget == "shared" or cfg.max_previews is None else
                   None if cfg.resolve_budget is None else cfg.max_previews + cfg.resolve_budget)

    def has(p) -> bool:
        return p in pay or p in known

    def get(p) -> float:
        return pay[p] if p in pay else known[p]

    def evaluate(pairs, strict: bool = False) -> None:
        todo = [p for p in dict.fromkeys(pairs) if not has(p)]
        if not todo:
            return
        if strict and resolve_cap is not None and len(pay) + len(todo) > resolve_cap:
            raise _OverBudget
        states = preview_states(obs, engine, todo, view)
        batch = getattr(bot.value, "batch", None)
        vals = list(map(float, batch(states, 0))) if batch else [bot.value(st, 0) for st in states]
        pay.update(zip(todo, vals))

    def pair(s: int, i: int, o: int) -> tuple[int, int]:
        return (i, o) if s == 0 else (o, i)

    def reply(s: int, e: int, st, sup) -> float:
        u = sum(st[1 - s][o] * get(pair(s, e, o)) for o in sup[1 - s])
        return u if s == 0 else -u

    # Where every listed candidate sits in the view, by its expand key (children refinement already listed count).
    pos: list[dict[tuple, int]] = [{}, {}]
    for s in (0, 1):
        for i, c in enumerate(cands[s]):
            pos[s].setdefault(_key_of(s, c), i)
    asked: set = engine.turn_cache.setdefault("expanded", {}).setdefault(view, set())
    results: dict = engine.turn_cache.setdefault("expansions", {})

    def expand(keys) -> None:
        """List `keys` not in the view yet (asking the engine for those never built); `pos` gets the ones built."""
        from yomibench.bots import _resolve

        keys = [k for k in dict.fromkeys(keys) if k not in pos[k[0]] and k not in asked]
        asked.update(keys)
        todo = [(k, {"seat": k[0], "candidate": k[1], "extra_override": dict(k[2])}) for k in keys if k not in results]
        have: list[dict[str, list[int]]] = [{}, {}]
        for s in {k[0] for k in keys}:
            for x in cands[s]:
                have[s].setdefault(_content(x), []).append(x.id)
        if todo:
            _ask(obs, engine, todo)
        for k in keys:
            s = k[0]
            c = _resolve(obs, engine, k, have[s], cands[s])
            if c is None:
                continue
            cands[s].append(c)
            have[s].setdefault(_content(c), []).append(c.id)
            pos[s][k] = len(cands[s]) - 1

    # Roots: the k best-replying candidates with finer aims, per seat.
    n0 = (len(row), len(col))
    roots: list[list[int]] = [[], []]
    for s in (0, 1):
        ranked = sorted((i for i in range(n0[s]) if children(cands[s][i]) and replies[s][i] != float("-inf")),
                        key=lambda i: (-replies[s][i], i))
        if cfg.distinct_moves:  # one root per move (its best-replying candidate), planar aims first
            best: dict[str, int] = {}
            for i in ranked:
                best.setdefault(cands[s][i].action, i)
            ranked = sorted(best.values(), key=lambda i: (not planar(cands[s][i].data), -replies[s][i], i))
        roots[s] = ranked[:cfg.k]
    info["roots"] = [len(roots[0]), len(roots[1])]
    if cfg.v2():
        info["root_moves"] = [len({cands[s][i].action for i in roots[s]}) for s in (0, 1)]
    valued: list[dict[int, float]] = [{}, {}]  # seat -> {position: reply value vs the support} of descent children
    room = math.inf if cfg.max_previews is None else cfg.max_previews
    levels = 0
    frontier: list[list[tuple[int, int]]] = [[(r, i) for r, i in enumerate(roots[s])] for s in (0, 1)]  # (root rank, pos)
    seen: list[set[int]] = [set(roots[0]), set(roots[1])]
    for level in range(cfg.steps):
        want: list[list[tuple[int, tuple]]] = [[], []]
        for s in (0, 1):
            for r, i in frontier[s]:
                want[s] += [(r, k) for k in child_keys(s, cands[s][i])]
        if not (want[0] or want[1]):
            break
        expand([k for s in (0, 1) for _, k in want[s]])
        nxt: list[list[tuple[float, int, int]]] = [[], []]
        need: set = set()
        take: list[list[tuple[int, int]]] = [[], []]
        for s in (0, 1):
            for r, k in want[s]:
                e = pos[s].get(k)
                if e is None or e in seen[s]:
                    continue
                new = {p for p in (pair(s, e, o) for o in supp[1 - s]) if not has(p)} - need
                if len(pay) + len(need) + len(new) > room:
                    info["budget_hit"] = True
                    continue
                need |= new
                seen[s].add(e)
                take[s].append((r, e))
        evaluate(sorted(need))
        for s in (0, 1):
            for r, e in take[s]:
                valued[s][e] = v = reply(s, e, strat, supp)
                nxt[s].append((v, r, e))
        levels += 1
        for s in (0, 1):
            per_root: dict[int, list[tuple[float, int]]] = {}
            for v, r, e in nxt[s]:
                per_root.setdefault(r, []).append((v, e))
            frontier[s] = [(r, e) for r in sorted(per_root)
                           for v, e in sorted(per_root[r], key=lambda t: (-t[0], t[1]))[:cfg.beam]]
    info["levels"] = levels
    info["valued"] = [len(valued[0]), len(valued[1])]
    vs = (value, -value)
    gains = [[(valued[s][e] - vs[s], e) for e in valued[s]] for s in (0, 1)]
    info["max_gain"] = [round(max((g for g, _ in gains[s]), default=0.0), 6) for s in (0, 1)]
    # Only entries new to the game: one listed before the pass is in the solved subgame already (its gain is the
    # solver's tolerance at most), and listing it twice would split its probability.
    admit = [sorted(e for g, e in gains[s] if g > cfg.margin and e >= n0[s]) for s in (0, 1)]
    info["admitted"] = [len(admit[0]), len(admit[1])]
    out = (row, col, value)
    final = None
    if admit[0] or admit[1]:
        kept = [list(range(n0[0])) + admit[0], list(range(n0[1])) + admit[1]]
        at = [{x: n for n, x in enumerate(kept[s])} for s in (0, 1)]

        def sub(ps):
            q = [(kept[0][a], kept[1][b]) for a, b in ps]
            evaluate(q, strict=True)
            return [get(p) for p in q]

        start = tuple([at[s][x] for x in supp[s] + admit[s]] for s in (0, 1))
        try:
            r = double_oracle(len(kept[0]), len(kept[1]), sub, bot.iterations, bot.tolerance, start=start)
        except _OverBudget:
            info["resolve_stopped"] = True
            r = None
        if r is not None:
            info["rounds"] = r.rounds
            info["converged"] = r.converged
            if r.converged:
                full = [[0.0] * len(cands[0]), [0.0] * len(cands[1])]
                for s, st in ((0, r.row), (1, r.col)):
                    for x, p in zip(kept[s], st):
                        full[s][x] = p
                out = (full[0], full[1], r.value)
                u = _replies(r)
                final = ([float("-inf")] * len(cands[0]), [float("-inf")] * len(cands[1]))
                for s in (0, 1):
                    for x, v in zip(kept[s], u[s]):
                        final[s][x] = v
        info["value_gain"] = round(out[2] - value, 6)
    # Strategies over the whole view: the descent listed entries after the re-solve's (or the search's) lists.
    out = tuple(list(out[s]) + [0.0] * (len(cands[s]) - len(out[s])) for s in (0, 1)) + (out[2],)
    # Replies over the whole view: the re-solve's, or the search's plus the descent's values against the support.
    if final is None:
        rep = tuple(list(replies[s]) + [float("-inf")] * (len(cands[s]) - len(replies[s])) for s in (0, 1))
        for s in (0, 1):
            for e, v in valued[s].items():
                if rep[s][e] == float("-inf"):
                    rep[s][e] = v
    else:
        rep = final
        sup = ([i for i, p in enumerate(out[0]) if p > 0], [j for j, p in enumerate(out[1]) if p > 0])
        for s in (0, 1):
            for e in range(len(cands[s])):
                if rep[s][e] == float("-inf") and all(has(pair(s, e, o)) for o in sup[1 - s]):
                    rep[s][e] = reply(s, e, out[:2], sup)
    engine.turn_cache["replies"] = rep
    engine.turn_cache[(key, "replies")] = rep
    engine.turn_cache[key] = out
    info["ids"] = [[cands[s][e].id for e in sorted(valued[s])] for s in (0, 1)]
    info["previews"] = len(pay)
    if cfg.v2():
        info["changed"] = [any(abs(a - b) > 1e-12 for a, b in zip(out[s], list(strat[s]) + [0.0] * len(out[s])))
                           for s in (0, 1)]
    info["seconds"] = round(time.perf_counter() - t0, 4)
    oracle["xy_refine"] = info
    return out, info
