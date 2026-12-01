"""Play two bot files the way the Arena rates them: the search, candidate set, set-5 switches, match settings, turn
cap and characters come from arena/spec.json, passed to tools/pool_eval.py as the Arena's runner passes them.

    uv run python tools/arena_match.py --bot my-bot-2.npz --vs my-bot-1.npz [--pairs 2] [--procs 4]

Every ordered character pairing is played, --pairs seat-swapped pairs each (5 characters, 2 pairs: 100 games). The
summary is pool_eval's: --bot's score against --vs with a 95% interval. Your own copy of the game plays the games
(--engine game-pool:auto by default); the rules it plays are the ones its record headers name (candidate_rules).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "arena" / "spec.json"


def pool_eval_args(spec: dict, bot: str, vs: str, pairs: int, engine: str, procs: int, results: Path,
                   seed: int = 1) -> list[str]:
    """pool_eval's arguments for `bot` against `vs` under `spec`, with the runner's own options (fleet arena_run's
    pool_args) except the pair count, the seed and the output."""
    search = spec["search"]
    args = ["--quick", "--candidate", f"{search}:{bot}", "--previous-best", f"{search}:{vs}",
            "--characters", ",".join(spec["characters"]), "--pairs", str(pairs),
            "--candidate-set", str(spec["candidate_set"]), "--max-turns", str(spec["max_turns"]), "--seed", str(seed),
            "--engine", engine, "--procs", str(procs), "--min-pairs", "1", "--no-ledger", "--results", str(results)]
    if spec.get("set5"):
        args += ["--set5", spec["set5"]]
    if spec.get("match_settings"):
        args += ["--match-settings", json.dumps(spec["match_settings"], separators=(",", ":"))]
    return args


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bot", required=True, help="your bot file (python -m yomibench.botfile pack)")
    ap.add_argument("--vs", required=True, help="the opponent's bot file")
    ap.add_argument("--pairs", type=int, default=2, help="seat-swapped pairs per character pairing (default 2)")
    ap.add_argument("--engine", default="game-pool:auto")
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--results", type=Path, default=Path("arena-match.jsonl"))
    ap.add_argument("--print-args", action="store_true", help="print pool_eval's arguments and stop")
    a = ap.parse_args(argv)
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    args = pool_eval_args(spec, a.bot, a.vs, a.pairs, a.engine, a.procs, a.results, a.seed)
    if a.print_args:
        print(json.dumps(args))
        return 0
    sys.path.insert(0, str(ROOT / "tools"))
    import pool_eval

    return pool_eval.main(args) or 0


if __name__ == "__main__":
    sys.exit(main())
