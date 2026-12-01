"""`top-K:BOT.npz`, the Arena's search (arena/spec.json "search"): on its own turns a bot file's policy net keeps
Continue and its K best other moves, against every reply, and the double-oracle search scored by its value net solves
that game. It is the Arena runner's `matrix-do:VALUE@prune=K:0:0:own:POLICY`, from one file."""
import random

import pytest

from yomibench import botfile
from yomibench.bots import MatrixBot, make_bot
from yomibench.engine import connect
from yomibench.selfplay import run_selfplay


@pytest.fixture(scope="module")
def toy_bot(tmp_path_factory):
    pytest.importorskip("torch")
    from yomibench import train, train_policy

    root = tmp_path_factory.mktemp("topk")
    run_selfplay([lambda: connect("toy")], lambda: MatrixBot(iterations=50), [("Toy", "Toy")], range(6), root / "g")
    value, policy = root / "toy-value.npz", root / "toy-policy.npz"
    train.main([str(root / "g"), "--out", str(value), "--epochs", "1", "--hidden", "8", "--workers", "1",
                "--val-fraction", "0.25", "--no-ledger"])
    train_policy.main([str(root / "g"), "--out", str(policy), "--heldout-root", str(root / "ho"), "--epochs", "1",
                       "--workers", "1", "--device", "cpu", "--dev-fraction", "0.2"])
    return botfile.pack(value, policy, root / "toy-bot.npz"), value, policy


def test_the_arena_spec_names_a_search_make_bot_builds(toy_bot):
    import json
    from pathlib import Path

    spec = json.loads((Path(__file__).resolve().parents[1] / "arena" / "spec.json").read_text(encoding="utf-8"))
    bot = make_bot(f"{spec['search']}:{toy_bot[0]}")  # exactly how the Arena's runner builds an entry
    assert isinstance(bot, MatrixBot) and bot.mode == "oracle"


def test_top_k_is_the_runner_s_own_scope_prune_from_one_file(toy_bot):
    bundle, value, policy = toy_bot
    bot = make_bot(f"top-12:{bundle}")
    same = make_bot(f"matrix-do:{value}@prune=12:0:0:own:{policy}")  # how the Arena's runner spells it
    assert bot.mode == same.mode == "oracle"
    assert bot.policy.config() == same.policy.config() == {"net": "toy-policy", "k": 12, "random_k": 0, "audit": 0.0,
                                                           "scope": "own"}
    assert bot.name == "top-12:toy-value+toy-policy"
    assert make_bot(f"top-4:{bundle}").policy.k == 4
    assert make_bot(f"top-12:{toy_bot[0]}@7").candidate_set == 7


def test_top_k_refuses_what_isn_t_its_fixed_search(toy_bot):
    bundle, value, _ = toy_bot
    for bad in ("top-12", f"top-0:{bundle}", f"top-12:{value}", f"top-12:{bundle}@cheap=0.5:8",
                f"top-12:{bundle}@prune=4:0:0:{toy_bot[2]}"):
        with pytest.raises(ValueError):
            make_bot(bad)


def test_top_k_answers_the_same_way_every_time_and_as_the_runner_s_spec(toy_bot):
    bundle, value, policy = toy_bot
    answers = []
    for spec in (f"top-3:{bundle}", f"top-3:{bundle}", f"matrix-do:{value}@prune=3:0:0:own:{policy}"):
        bot = make_bot(spec)
        engine = connect("toy")
        obs = engine.new_match("Toy", "Toy", 4)
        rng, mine = random.Random(0), []
        for _ in range(6):
            if obs.done:
                break
            picks = [bot.choose(obs, seat, engine, rng) for seat in (0, 1)]
            mine.append(picks)
            obs = engine.step(*picks)
        answers.append(mine)
    assert answers[0] == answers[1] == answers[2] and answers[0]
