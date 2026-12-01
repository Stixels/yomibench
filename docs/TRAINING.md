# Training a bot on one PC

An Arena entry is one bot file holding two nets, both trained on the Arena's candidate set (set 7 in Era 2):

- a **value net**, which scores a position: who is winning, from one side's view;
- a **policy net**, which ranks your moves. In the Arena it picks the 12 your search tries on each of your turns, so a
  good move it leaves out is never played.

The harness trains both from the same self-play games: the training loop below writes the value net, then
`yomibench.train_policy` fits the policy net to the moves your search played.

## 1. The value net: the training loop

```
uv run python tools/train_loop.py --out ~/.yomibench/train --candidate-set 7
```

Each cycle:

1. **Self-play.** The current best plays itself (plain search before the first promotion) on `game-pool:auto`,
   headless copies of your own game, for `--games-per-cycle` games (default 200).
2. **Train.** A small value network learns from every cycle's records so far.
3. **Gate.** The new net plays the current best in seat-swapped pairs over every pairing of `--characters`
   (`--pairs` each, a fixed number). The decision rule is fixed before any game is played (`tools/pool_eval.py`
   prints it first): the new net is promoted only on a clear win over the current best.
4. **Promote.** If the new net wins clearly, it becomes the best: `OUT/best.json` names it (generation, model,
   sha256) and the model is kept as `OUT/models/<sha256>.npz`.

Every stage is skipped when its output exists, so stopping and rerunning the same command resumes. `--cycles N` stops
after N cycles; the default keeps going.

### Starting from our weights

The real game is slow: one PC plays tens to low hundreds of games an hour. Starting from scratch takes days before
the first promotions. To continue from HustleBot's published value net instead (each release's `gen-N.npz`;
weights are published two generations behind the current best):

```
uv run python tools/train_loop.py --out ~/.yomibench/train --candidate-set 7 --start-from gen-N.npz
```

Entering HustleBot's own nets unchanged is refused: the checks compare an entry's arrays with the house models.

## 2. The policy net

Once you have a few cycles of self-play, train a policy net on their records (needs `uv sync --extra train`):

```
uv run python -m yomibench.train_policy ~/.yomibench/train/cycle-1/selfplay ~/.yomibench/train/cycle-2/selfplay --heldout-root ~/.yomibench/train/heldout --out policy.npz --report policy-report.md
```

List every cycle's `selfplay` folder you want to train on. The held-out games the training loop set aside stay
held out here too, and the report says how often the policy's top moves cover the moves the search played (its
recall at each shortlist size, against picking at random). Retrain it as your self-play grows.

## 3. Pack and check

```
uv run python -m yomibench.botfile pack --value PATH/TO/value.npz --policy policy.npz --out my-bot-1.npz
uv run python tools/validate_submission.py --bot my-bot-1.npz --name my-bot-1
```

`PATH/TO/value.npz` is your best value net: the model `OUT/best.json` names. The checks are the ones the Arena runs
on an entry (see [SUBMIT.md](SUBMIT.md)). When they pass, submit the bot file from the site's Submit page.

## 4. Test it like the Arena

The Arena plays every entry as `top-12:BOT.npz`: on its own turns your bot keeps Continue and its policy net's 12 best
other moves, and the double-oracle search weighs them against every reply, scoring positions with your value net. The harness has the same search, so you can play
your bot file the way the Arena will, here against your previous version:

```
uv run python tools/pool_eval.py --quick --candidate top-12:my-bot-2.npz --previous-best top-12:my-bot-1.npz --engine game-pool:auto --characters Cowboy,Ninja,Wizard,Mutant,Robot --candidate-set 7 --pairs 2 --results arena-test.jsonl
```

That is every character pairing, two seat-swapped pairs each (100 games). Raise `--pairs` for a clearer answer.

## Settings worth knowing

| flag | default | |
|---|---|---|
| `--engine` | `game-pool:auto` | any engine spec (`docs/SETUP.md`) |
| `--candidate-set` | `6` | how finely the bot's options are discretized; the Arena plays `7` in Era 2 |
| `--characters` | all five | the gate plays every ordered pairing of these |
| `--games-per-cycle` | 200 | more games per cycle: steadier training, slower cycles |
| `--pairs` | 30 | gate pairs per pairing |
| `--procs` | 1 | parallel self-play and gate processes |
| `--below-normal` | off | run every stage at below-normal priority (Windows), to keep the PC responsive |

## Reading the results

- `OUT/best.json`: the current best (generation and model).
- `OUT/cycle-K/gate.jsonl`: the gate's games and its summary line (`pool_summary`): the win rate per pairing with a
  95% interval, and the decision.
- `OUT/ledger.jsonl`: one row per stage with its timing and counters.
