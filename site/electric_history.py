"""Build historical Arena standings from the public rated rows, even on a fresh checkout."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

# Old microshards did not record the candidate set. Keys are the hashes of the
# published specs. The first predates the arena-* tags, so link its exact commit.
_RULES = {
    "d9feb02ae9da": (6, "matrix-do", "c95b0c7954703b9ca1bb82e025cbbbaecc28a625"),
    "6b8476ce4a57": (7, "full", "arena-2.1.0"),
}


def _metadata(key, rows, builder):
    candidates, search, ref = _RULES.get(key, (None, "", ""))
    versions, tags = set(), set()
    for row in rows:
        actual = row.get("actual", {})
        game = actual.get("game", {}).get("version") or actual.get("engine", {}).get("game_version", "")
        if game:
            versions.add(game.removesuffix("-steam"))
        if tag := builder.era_tag(row):
            tags.add(tag)
        candidates = candidates or row.get("candidate_set") or actual.get("candidate_set")
        search = search or actual.get("search")
    if len(versions) > 1 or len(tags) > 1:
        raise ValueError(f"Conflicting rated game versions for Arena spec {key}")
    tag = next(iter(tags), "")
    known = list(builder.ERA_STARTS)
    era = f"Era {known.index(key) + 1}" if key in known else "Archived evaluation"
    return dict(
        spec=key,
        game=next(iter(versions), "unknown"),
        era=era,
        tag=tag,
        rulesRef=ref or tag,
        candidates=candidates,
        search=search,
    )


def _standings(rows, builder, house_points):
    results = builder.results([], rows)
    players = sorted({p for a, b, _, _ in results for p in (a, b)})
    anchor = min((p for p in players if builder.gen_of(p) is not None), key=builder.gen_of, default=players[0])
    ratings, bounds = builder._fit(results, anchor)
    offset = house_points.get(anchor, 0)
    players.sort(key=lambda p: -ratings[p])
    games, points = Counter(), Counter()
    outcomes = defaultdict(Counter)
    for a, b, share, n in results:
        games[a, b] += n
        games[b, a] += n
        points[a, b] += n * share
        points[b, a] += n * (1 - share)

    for row in rows:
        for game in row.get("games_detail") or ():
            if isinstance(game, list) and len(game) >= 4 and game[3] in (0, 0.5, 1):
                # The score belongs to bot a, including games where it sits on the right.
                outcomes[row["a"]][game[3]] += 1
                outcomes[row["b"]][1 - game[3]] += 1

    ladder, scores, records = [], [], {}
    for bot in players:
        name = builder.short(bot)
        n = sum(games[bot, op] for op in players)
        won = sum(points[bot, op] for op in players)
        lo, hi = bounds[bot]
        ladder.append(
            [
                name,
                builder.label(bot),
                f"{ratings[bot] + offset:.0f}",
                f"{lo + offset:.0f} to {hi + offset:.0f}",
                builder.pct(won / n),
                f"{n:,}",
            ]
        )
        scores.append(
            [
                [round(100 * points[bot, op] / games[bot, op]), games[bot, op]] if games[bot, op] else None
                for op in players
            ]
        )
        # A points total cannot distinguish two draws from one win and one loss.
        counts = outcomes[bot]
        complete = counts.total() == n
        matchups = {
            pair: [round(100 * rate), count] for pair, (rate, count) in builder.arena_matchups(rows, bot).items()
        }
        records[name] = dict(
            games=n,
            points=round(won, 6),
            wins=counts[1] if complete else None,
            draws=counts[0.5] if complete else None,
            losses=counts[0] if complete else None,
            matchups=matchups,
        )
    return dict(ladder=ladder, bots=[builder.short(p) for p in players], scores=scores, records=records)


def history(
    arena: Path | None, current_spec: dict | None, vids: list[dict], builder, house_points=None
) -> list[dict]:
    """One independent ladder per prior spec. Never use current participant lists to filter old results."""
    if not arena or not current_spec:
        return []
    active = builder.spec_hash(current_spec)
    groups = defaultdict(list)
    for path in sorted((arena / "results").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            key = row.get("spec")
            if key and key != active and row.get("score") is not None and row.get("games"):
                groups[key].append(row)

    archives = []
    for key, rows in sorted(groups.items(), key=lambda item: max(r.get("utc", "") for r in item[1]), reverse=True):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", key):
            raise ValueError("Invalid public Arena spec identifier")
        # An old release may have re-used the same bot pairing. Only explicit spec matches are safe.
        files = sorted(
            {
                name
                for v in vids
                if v.get("arena") and v.get("spec") == key and (name := builder._safe_media_file(v.get("file")))
            }
        )
        archives.append(
            {**_metadata(key, rows, builder), **_standings(rows, builder, house_points or {}), "replays": files}
        )
    return archives
