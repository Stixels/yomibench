# Submit a bot to the Arena

> **Era 2 submissions are open.** Enter a bot from the site's
> [Submit page](https://stixels.github.io/yomibench/submit/).

You send data only: one value net file (`value.npz`), plus an optional fighter style (`style.json`, converted from your
YOMI Hustle `.style` file). Nothing you send is ever run as code. Every entry plays HustleBot's own full search with its
own value net, under one fixed set of ranked settings and the same thinking budget per move, so a rating measures how
well your net judges positions.

## How to enter

1. Open the site's **Submit** page and **sign in with Hugging Face** (a free account is enough). The page asks only to
   open pull requests under your name.
2. **Drop in your value net (`value.npz`).** The page reads the metadata in your browser and says right away if
   something is off (a file that isn't a value net, an old features version).
3. **Add a bot style (optional).** Drop a `.style` file from YOMI Hustle's custom style editor
   (`%APPDATA%\YourOnlyMoveIsHUSTLE\custom\` on Windows, or `~/.local/share/YourOnlyMoveIsHUSTLE/custom/` on Linux),
   or a `style.json`. Full base-game styles are supported (colors, outline, auras and custom hitsparks) and are worn in
   rendered Arena replays, just like HustleBot's style. Your browser decodes `.style` files to clean `style.json` (8-bit
   `#RRGGBB`/`#RRGGBBAA` colors; HDR values above 1.0 are clamped) and strips creator/Steam metadata before upload.
4. **Name your bot** and add notes if you like (shown on its page, up to 500 characters).
5. **Submit.** The page opens a pull request with your value net (and optional style) on the
   [yomibench/arena-submissions](https://huggingface.co/datasets/yomibench/arena-submissions) dataset under your account.
   The checker runs the full checks within a few minutes, replies on it, and merges it when the bot passes. The page
   shows the result, and the reasons if a check fails. Fix them and submit again.

Your net and style are public once you submit: the dataset is public. Names are first come, first served. A new version
needs a new name (`my-bot-2`). Names of house generations (`gen-13`, `g13`) and built-in bots are reserved.

## Check it on your PC first

```
python tools/validate_submission.py --value value.npz --name my-bot-1 [--style my.style]
```

To convert a game `.style` file into `style.json` from the command line:

```
python -m yomibench.style convert my.style -o style.json
```

These are the same checks the checker runs:

- the file's size (25 MB at most) and contents, with nothing loaded before it's measured: numeric arrays plus one
  metadata string, loaded with `allow_pickle=False`;
- that every weight is a finite number and that the value net can score a position;
- that it isn't one of HustleBot's own nets (checked by its arrays against the house models, published or not: weights
  are published two generations behind the current best, and entering them as yours is refused);
- that its features version is one the Arena accepts (`3` or `4`);
- if a style is included, that it is a base-game style within size and particle bounds (at most 16 KB as `style.json`,
  no mod modifiers or `ivy_effect`, and no creator name or Steam ID);
- the name and notes.

## What a compatible net is

The search calls your value net on positions it builds, so it must read positions the way our encoder writes them. Nets
trained with the public harness (`tools/train_loop.py`, see [Training](TRAINING.md)) meet all of this. A net from
another trainer must match it exactly, and can't be converted after the fact.

- **The file:** a `.npz` of arrays plus a `meta` entry, a JSON string with `features` (3 or 4), `vocab` (name to id for
  each category) and `raw_defaults` (each character's starting values). It loads with `allow_pickle=False`.
- **The inputs:** features version 3 (`src/yomibench/features.py`) or version 4 (`src/yomibench/features_v4.py`, which
  adds frame-data/hitbox extensions via `features_ext.py`). Each position is encoded from one seat's view, mirrored so
  the opponent is always on the positive side: 355 base numbers (`features.NUMERIC_NAMES`) and 22 names (fighter state,
  stance and character for each side, then the kind and state of up to 8 objects). The net standardizes the numbers
  with its own `mean` and `std` arrays, and turns each name into its `vocab` id, looked up in an embedding table per
  category (`emb_state`, `emb_stance`, `emb_char`, `emb_kind`, `emb_ostate`; row 0 is "unknown").
- **The value net:** two or more ReLU hidden layers. With two, the keys are `w1 b1 w2 b2` and the output `w3 b3`;
  deeper nets add `wh3 bh3 ...` and end in `w_out b_out`. The output is one number through `tanh`. The search scores a
  position from both seats' views and takes half the difference, so train for "who wins from this seat's view", in
  [-1, 1].
- **Search (`full`):** in Era 2 (`candidate set 7` with `switch_sets` enabled, rules hash `d1bd8211465b`, `full`
  search), every entry plays the full double-oracle search with factor refinement, fine DI, toggle verification and aim
  refinement, scored by its value net. Play your value net under the Arena's exact settings at home with
  `tools/arena_match.py --bot value-2.npz --vs value-1.npz` ([Training](TRAINING.md)).
- **Characters (uniform 5-character play):** the Arena plays all five characters (`Cowboy`, `Ninja`, `Wizard`, `Mutant`,
  `Robot`) with **equal pairs per pairing** across all 25 character matchups (seat-swapped) for a uniform comparison. A
  character a net never saw still loads and plays, as an unknown fighter whose own fields read as neutral, but it will
  play that matchup blind.

`src/yomibench/valuenet.py` (`ValueNet.load`, `forward`) is the reference: if it loads and scores with your file, the
search can use it. The checks above do exactly that.

## Where rated games run

Rated games run on our private simulator, a Rust rewrite of the game's engine made with Ivy Sly's permission and
checked against the real game, so a game plays out the same on both. Every Arena video is the game replayed in the
real game. You can't run the simulator yourself: the public harness trains and tests on headless copies of your own
Steam install (see [Training](TRAINING.md)), which are slower but play the same game. Our machines play the rated
matches at low priority, against the house generations and every other entry, and the site's ratings are a
Bradley–Terry fit over every rated game.

Rules: submit nets you trained or have the right to enter. No game files, and no data from other players' replays.
Bots never play online; the Arena runs locally on our machines.

## Versions

Every rated game runs on one pinned set of versions, in `arena/spec.json`: the game (its Steam build), the engine
build, the mod, the play code, the candidate set and its rules, the net features version and the match settings. Every
result records the versions it actually ran on, and the leaderboard says which spec it rates. When the spec changes, a
new rating era starts.

A new features version or candidate set means nets trained on the old one can't enter the new era. We announce era
changes on the site at least 14 days ahead so entrants have time to retrain.
