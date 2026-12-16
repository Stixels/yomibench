# How the bot works

*Your Only Move Is HUSTLE* is a turn-based fighting game with **simultaneous** turns: both players pick a move
(with its parameters: aim, timing, direction) without seeing the other's, then the turn plays out. That makes every
turn a small game of guessing, where the best play is usually a mix of moves rather than one fixed choice.

## 1. Candidates

The game's moves have continuous parameters, so the bot first turns the menu into a finite list per player: each
legal move with a set of parameter values (a few aims, directions and timings), plus the extra-panel options
(DI, feints, reverses and each character's own toggles). Legality always comes from the game's own action panel.
The list is the *candidate set* (the Arena plays set 7 in Era 2). More options mean a stronger but slower bot.

## 2. Preview and solve

For a turn with m candidates for one player and n for the other, the bot previews the pairs: the engine plays the
turn out for each pair and reports the position after it. Each previewed position is scored, which gives an m×n
payoff table. The bot solves it with regret matching for a mixed strategy, the equilibrium of that turn,
then samples its move from that mix. On big turns it refines the table around the best answers instead of
previewing every pair (double oracle).

In the Arena, every bot runs the same full search (`full` in Era 2): double-oracle search with factor refinement,
top-2 fine DI, the L1 toggle verification pass and coarse-to-fine XY aim refinement, all with fixed per-move preview
budgets and scored by each bot's own value net.

## 3. Judging positions: the value net

Scoring a previewed position needs a sense of who's winning. That's a small neural network that reads a position
(both fighters' health, meter, positions, states, the clock) and predicts the result. The first generation has
none: it scores positions by health alone.

## 4. Self-play

The current best plays itself. Every decision is recorded: the position, the candidates, the solved strategies.
Some turns use a cheap, capped search (playout cap randomization), so more games fit in the same time, and a
little exploration keeps rare moves in the data.

## 5. Training

The value net trains on those records to predict the final result from each position. A held-out slice of games, fixed
once, measures it honestly. Averaging the weights of the last few checkpoints gives a steadier net.

## 6. Evaluating a challenger

A candidate checkpoint plays the champion from both sides of the same starting positions.
The evaluation rules are set before play begins. A clear win earns a promotion. The test format
has changed over time, so check the opponent, game count and scoring method on each model card.

On cards marked AIVAT, the score adjusts for some of the luck in the sampled games. A uniform
score gives each of the five fighters equal weight. It can differ from the raw share of games won.

## 7. Reading the ratings

Training history estimates progress from evaluation matches, with the first published champion at zero.
House ratings use the overall AIVAT-adjusted score when available and the raw score otherwise.
The overall score reflects the match's mix of fighters, so it can differ from the uniform score on a card.
The bootstrap draws each adjusted score from a normal distribution with the reported standard error.
Since only winning challengers become champions, the climb can overstate improvement.
Check the era before comparing checkpoints.

The Arena ladder uses rated games from one evaluation version and anchors its scale to a house bot.
Both views use Bradley–Terry ratings and show 95% intervals. A rating estimates relative strength.
The score column shows the share of points earned.
