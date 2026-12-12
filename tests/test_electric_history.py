"""Historical standings survive a clean Pages build and a game upgrade."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "site" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_module("build")
history = load_module("electric_history").history


def rated(spec, a="gen-4", b="example", *, utc="2026-12-01", build="1.10.0"):
    return {
        "a": a,
        "b": b,
        "spec": spec,
        "score": 0.75,
        "games": 2,
        "utc": utc,
        "evaluation": "2.1.0",
        "actual": {"game": {"version": build}, "search": "full"},
        "matchups": {"Ninja vs Robot": {"score": 0.75, "games": 2}},
        "games_detail": [["Ninja", "Robot", "p2", 1, 90], ["Ninja", "Robot", "p1", 0.5, 70]],
    }


def write_rows(arena, *rows, filename="ranked.jsonl"):
    directory = arena / "results"
    directory.mkdir(exist_ok=True)
    (directory / filename).write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def test_archive_does_not_require_previous_site_or_participant_files(tmp_path):
    active = {"game": {"version": "1.11.1"}}
    key = "6b8476ce4a57"
    previous = rated(key)
    previous["private_field"] = "omit-this"
    # One seat swap and a draw. Include more rows in another file in the same era.
    write_rows(tmp_path, previous, rated(builder.spec_hash(active), build="1.11.1"))
    write_rows(tmp_path, rated(key, "example", "gen-4"), filename="additional.jsonl")
    vids = [
        {"arena": True, "file": "past.mp4", "spec": key},
        {"arena": True, "file": "../private.mp4", "spec": key},
        {"arena": True, "file": "new.mp4", "spec": builder.spec_hash(active)},
        {"arena": True, "file": "unknown.mp4"},
        {"file": "house.mp4", "spec": key},
    ]
    result = history(tmp_path, active, vids, builder, {"gen-4": 320})
    assert result == history(tmp_path, active, vids, builder, {"gen-4": 320})
    assert "omit-this" not in json.dumps(result)
    (old,) = result
    assert (old["era"], old["game"], old["candidates"]) == ("Era 2", "1.10.0", 7)
    assert old["tag"] == old["rulesRef"] == "arena-2.1.0"
    assert old["replays"] == ["past.mp4"]
    assert old["scores"] == [[None, [50, 4]], [[50, 4], None]]
    assert sorted(old["bots"]) == ["example", "g4"]
    assert old["ladder"][old["bots"].index("g4")] == ["g4", "HustleBot g4", "320", "320 to 320", "50%", "4"]
    assert old["records"]["g4"] == {
        "games": 4,
        "points": 2,
        "wins": 1,
        "draws": 2,
        "losses": 1,
        "matchups": {"Ninja vs Robot": [75, 2], "Robot vs Ninja": [25, 2]},
    }


def test_pre_tag_rows_use_original_rules_and_missing_outcomes_are_unknown(tmp_path):
    row = rated("d9feb02ae9da", utc="2026-11-20")
    row["actual"] = {"engine": {"game_version": "1.10.0-steam"}}
    del row["evaluation"], row["games_detail"]
    write_rows(tmp_path, row, rated("6b8476ce4a57"))
    newer, older = history(tmp_path, {"evaluation": "3.0.0"}, [], builder)
    assert newer["game"] == older["game"] == "1.10.0"
    assert (older["era"], older["tag"], older["candidates"]) == ("Era 1", "", 6)
    assert older["rulesRef"].startswith("c95b0c7")
    assert older["records"]["example"]["draws"] is None
    assert older["records"]["example"]["points"] == 0.5
    assert newer["records"]["example"]["losses"] == 1


def test_no_mixing_conflicting_versions_or_unversioned_games(tmp_path):
    assert history(None, {}, [], builder) == []
    current = {"evaluation": "3.0.0"}
    write_rows(tmp_path, rated(None), rated(builder.spec_hash(current)))
    assert history(tmp_path, current, [], builder) == []
    write_rows(tmp_path, rated("abcdef012345"), rated("abcdef012345", build="1.11.1"))
    with pytest.raises(ValueError, match="Conflicting"):
        history(tmp_path, current, [], builder)


def test_all_published_prior_games_are_counted_once():
    arena = ROOT / "arena"
    current = json.loads((arena / "spec.json").read_text(encoding="utf-8"))
    archives = history(arena, current, [], builder)
    all_rows = [
        json.loads(line)
        for path in (arena / "results").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    prior_games = sum(r["games"] for r in all_rows if r.get("spec") and r["spec"] != builder.spec_hash(current))
    assert sum(s["games"] for item in archives for s in item["records"].values()) == 2 * prior_games
