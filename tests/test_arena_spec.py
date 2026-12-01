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
