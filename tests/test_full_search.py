"""`full:VALUE.npz`, the Arena's fixed full search (arena/spec.json "search": "full"): double-oracle search with
factor refinement, top-2 fine DI, the L1 toggle verification pass and coarse-to-fine XY aim refinement, from a
single value net."""
import json
import random
from pathlib import Path

import pytest

from yomibench import toggle_pass
from yomibench.bots import FULL_DI_FINE_MOVES, FULL_TOGGLE_PASS, MatrixBot, make_bot
from yomibench.engine import connect
from yomibench.selfplay import run_selfplay


@pytest.fixture(scope="module")
def toy_value(tmp_path_factory):
    pytest.importorskip("torch")
    from yomibench import train

    root = tmp_path_factory.mktemp("fullsearch")
    run_selfplay([lambda: connect("toy")], lambda: MatrixBot(iterations=50), [("Toy", "Toy")], range(6), root / "g")
    value = root / "toy-value.npz"
    train.main([str(root / "g"), "--out", str(value), "--epochs", "1", "--hidden", "8", "--workers", "1",
                "--val-fraction", "0.25", "--no-ledger"])
    return value


def test_the_arena_spec_names_full_and_make_bot_builds_it(toy_value):
    spec = json.loads((Path(__file__).resolve().parents[1] / "arena" / "spec.json").read_text(encoding="utf-8"))
    bot = make_bot(f"{spec['search']}:{toy_value}")
    assert isinstance(bot, toggle_pass.ToggleMatrixBot) and bot.mode == "oracle"
    assert bot.di_fine_moves == FULL_DI_FINE_MOVES
    assert bot.toggle_pass == toggle_pass.make(toggle_pass.parse_settings(FULL_TOGGLE_PASS))
    assert bot.policy is None
    assert bot.name == "full:toy-value"
    assert make_bot(f"full:{toy_value}@7").candidate_set == 7


def test_full_refuses_search_options_and_missing_model(toy_value):
    for bad in ("full", f"full:{toy_value}@cheap=0.5:8", f"full:{toy_value}@di_fine_moves=4",
                f"full:{toy_value}@value_forward=batched"):
        with pytest.raises(ValueError):
            make_bot(bad)


def test_full_plays_deterministically_on_toy(toy_value):
    answers = []
    for _ in range(2):
        bot = make_bot(f"full:{toy_value}")
        engine = connect("toy")
        obs = engine.new_match("Toy", "Toy", 4)
        rng, picks_list = random.Random(0), []
        for _ in range(6):
            if obs.done:
                break
            picks = [bot.choose(obs, seat, engine, rng) for seat in (0, 1)]
            picks_list.append(picks)
            obs = engine.step(*picks)
        answers.append(picks_list)
    assert answers[0] == answers[1] and answers[0]
