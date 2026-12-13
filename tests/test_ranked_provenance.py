"""Check new ranked results against the engine and harness pinned in the Arena spec."""

import hashlib
import json
from pathlib import Path


ARENA = Path(__file__).resolve().parents[1] / "arena"

# The initial Era 2 batch used a different engine build and omitted some
# fingerprints. Preserve the published rows, but require full evidence on append.
# At an era change, review and pin the completed history before changing the spec.
HISTORY_ROWS = 123
HISTORY_SHA256 = "32608bf21651ac6078decb64ae21c36f45dba0a5f82dc369a75bdefa766ea0dd"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def expected_fields(spec):
    game = spec["game"]
    engine = spec["engine"]
    return {
        "spec": digest({k: v for k, v in spec.items() if k != "notes"})[:12],
        "evaluation": spec["evaluation"],
        "engine": engine["spec"],
        "actual.code_sha256": spec["harness"]["code_sha256"],
        "actual.game.steam_build_id": game["steam_build_id"],
        "actual.game.sha256": game["sha256"],
        "actual.engine.game_version": game["engine_game_version"],
        "actual.engine.version": engine["version"],
        "actual.engine.build_sha": engine["build_sha"],
        "actual.engine.build_dirty": False,
        "actual.engine.mod_md5": spec["mod_md5"],
        "actual.engine.scene_sha256": engine["scene_sha256"],
        "actual.engine.candidate_rules": spec["candidate_rules"],
    }


def mismatches(row, expected, expected_search):
    errors = []
    for path, want in expected.items():
        value = row
        for key in path.split("."):
            value = value.get(key) if isinstance(value, dict) else None
        if type(value) is not type(want) or value != want:
            errors.append(path)
    actual = row.get("actual") if isinstance(row, dict) else None
    if isinstance(actual, dict) and "search" in actual and actual["search"] != expected_search:
        errors.append("actual.search")
    return errors


def test_new_ranked_results_match_spec():
    spec = json.loads((ARENA / "spec.json").read_text(encoding="utf-8"))
    lines = (ARENA / "results" / "ranked.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    assert digest(rows[:HISTORY_ROWS]) == HISTORY_SHA256, "Previously published results changed"
    expected = expected_fields(spec)
    for n, row in enumerate(rows[HISTORY_ROWS:], HISTORY_ROWS + 1):
        errors = mismatches(row, expected, spec["search"])
        assert not errors, f"Ranked result {n} has missing or mismatched fields: {errors}"


def test_old_spec_label_cannot_cover_a_different_engine():
    spec = json.loads((ARENA / "spec.json").read_text(encoding="utf-8"))
    expected = expected_fields(spec)
    # Start with the runner's published schema, then set the fields that changed between eras.
    lines = (ARENA / "results" / "ranked.jsonl").read_text(encoding="utf-8").splitlines()
    incomplete = json.loads(lines[3])
    assert {"actual.code_sha256", "actual.engine.mod_md5"} <= set(
        mismatches(incomplete, expected, spec["search"])
    )
    row = json.loads(lines[0])
    row.update(spec=expected["spec"], evaluation=spec["evaluation"], engine=spec["engine"]["spec"])
    row["actual"]["game"] = {k: spec["game"][k] for k in ("steam_build_id", "sha256")}
    row["actual"]["code_sha256"] = spec["harness"]["code_sha256"]
    row["actual"]["engine"].update(
        game_version=spec["game"]["engine_game_version"], version=spec["engine"]["version"],
        candidate_rules=spec["candidate_rules"], mod_md5=spec["mod_md5"],
        scene_sha256=spec["engine"]["scene_sha256"], build_sha=spec["engine"]["build_sha"],
    )
    assert not mismatches(row, expected, spec["search"])
    row["actual"]["engine"]["build_sha"] = "other"
    row["actual"]["search"] = "unlisted"
    del row["actual"]["code_sha256"]
    row["actual"]["engine"]["build_dirty"] = 0
    assert set(mismatches(row, expected, spec["search"])) == {
        "actual.engine.build_sha", "actual.code_sha256", "actual.engine.build_dirty", "actual.search",
    }
