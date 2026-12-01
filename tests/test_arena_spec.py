"""arena/spec.json carries its evaluation version (MAJOR.MINOR.PATCH, tagged arena-VERSION on the commit that pins it);
the harness and package versions follow it (arena/README.md)."""
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_spec_names_its_evaluation_version_and_the_harness_follows_it():
    spec = json.loads((ROOT / "arena" / "spec.json").read_text(encoding="utf-8"))
    version = spec["evaluation"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version)
    assert spec["harness"]["version"] == version
    assert tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"] == version
    assert f"arena-{version}" in spec["notes"]


def test_a_local_arena_match_passes_pool_eval_the_runner_s_options():
    import importlib.util

    spec_ = importlib.util.spec_from_file_location("arena_match", ROOT / "tools" / "arena_match.py")
    am = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(am)
    spec = json.loads((ROOT / "arena" / "spec.json").read_text(encoding="utf-8"))
    args = am.pool_eval_args(spec, "a.npz", "b.npz", 2, "game-pool:auto", 1, Path("out.jsonl"))
    opt = {k: args[i + 1] for i, k in enumerate(args) if k.startswith("--") and i + 1 < len(args)
           and not args[i + 1].startswith("--")}
    assert opt["--candidate"] == f"{spec['search']}:a.npz" and opt["--previous-best"] == f"{spec['search']}:b.npz"
    assert opt["--candidate-set"] == str(spec["candidate_set"]) and opt["--set5"] == spec["set5"]
    assert json.loads(opt["--match-settings"]) == spec["match_settings"]
    assert opt["--max-turns"] == str(spec["max_turns"]) and opt["--characters"].split(",") == spec["characters"]
