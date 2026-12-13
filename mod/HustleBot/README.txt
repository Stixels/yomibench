HustleBot: an offline AI opponent for Your Only Move Is HUSTLE (version 1.11.x).

How to use: main menu -> "Singleplayer (HustleBot)" (under Singleplayer) -> pick your fighter and HustleBot's -> GO.
- Your clock defaults to Ranked (15 min), with at least 15 seconds per turn. Choose Practice (untimed) to
  take as long as you like on each move. Rematches keep your choice. Practice replays are labeled Practice.
  HustleBot keeps its usual clock. Both modes use ranked rules (stage 600, ceiling 500, 3,000 ticks,
  starting meter 1.5, sadness on).
- HustleBot enters every match in its signature look (crisp white with a deep navy outline, electric-blue accents,
  aura, and electric hitsparks; no DLC required). Your fighter's look is not changed.
- Your style: the "styles" and "?" buttons under "P1 · YOU" work like Character Select's: pick one of your saved
  styles (it becomes your equipped style) or a random style list (a style is drawn from it every match and rematch).
- Panel options (saved in user://hustlebot.cfg):
  - Difficulty: HustleBot (default; full strength, mixing its moves so it can't be read), then Hard, Intermediate,
    Casual and Beginner, each a step gentler. The lower tiers answer quickly on 1 low-priority thread. The status bar
    names the tier you played (for example "HustleBot (Casual) vs you").
  - Bot mode (HustleBot difficulty only): Full (default; keeps searching deeper while you decide, up to its
    ranked-clock budget, and stops when you lock in — deeper lookahead using up to 4 threads, with extra thinking
    threads at low priority and cores reserved for the game) or Light (stops right after its ~0.4 s base search and
    idles at ~0% CPU on 1 low-priority thread — much lower CPU/battery use). Greyed out for the lower tiers, which
    always run light.
  - Show win estimate (off by default): shows HustleBot's estimated win chance from the previous turn (est. NN%)
    on the status bar.
- It plays like an online match: you both lock in at the same time, and HustleBot's move stays hidden until you have
  locked in yours (its panel shows nothing before that). You can click moves on its greyed panel to preview them;
  that only changes the preview.
- The status bar says what it is doing: "HustleBot: thinking...", "HustleBot: locked in" (it has chosen; you won't see
  what until you lock in), or "HustleBot: finishing... N s" (you locked in; it answers within N seconds). While it has
  chosen and waits for you, its clock is stopped. The status bar sits across the top of the screen between the
  fighter names, and hides automatically when Pause is open or the HUD is hidden.
- After the match: completed matches autosave to YOMI Hustle's Replays -> Autosave list (just like online matches).
  Rematch starts another match with the same settings. Quit returns to the main menu.
  With Show win estimate enabled, Win graph appears after at least two estimates have been shown.
  Move the pointer along the graph to inspect individual turns. Use Hide graph to close it.
  Toggle HUD (F1 by default) hides or restores the menu and graph while the replay keeps playing.

Singleplayer only. It refuses to run in online matches, lobbies, crossplay/LAN rooms, direct connect, spectating and
replays, and it stops without another move if one of those starts. It plays the five base characters, on game version
1.11.x.
Character mods (custom characters such as Vixen) and client-side mods (menus, stages, Character Codex Library) can
stay installed: HustleBot still plays a base-character match. It won't play as or against a custom character
("HustleBot plays the five base characters for now"), and it turns itself off while any other gameplay mod is enabled
(or a disabled mod overwrites game files). The panel's "Disable N mods" button switches those gameplay mods off in
the game's Mods list for you (restart the game to apply; mods that overwrite game files must still be removed by
hand), and "Restore N mods" switches them back on (restart again). The list of mods it turned off is kept in
user://hustlebot/disabled_mods.json until restored. Avoid keeping both a local mods/HustleBot.zip and the Workshop copy
installed at the same time. Your move: HustleBot only learns THAT you locked in; your move itself is used only after
the turn plays out, never for its own choice.

It plays only through the game's own action panel, with the same moves a person could pick. If the engine stops
responding or hits an error, HustleBot hands its seat back to you. No script of the game is replaced or extended.

Its engine (Windows and Linux / Steam Deck): HustleBot thinks with a compiled engine bundled in the Workshop package
(engine/, see NOTICE-engine.txt). It starts in the background when you open HustleBot's panel, in about 0.2 s, with no
setup wait (the first time, it is copied to the game's user folder in a moment). Full mode uses up to 4 threads while
you decide (with extra thinking threads at low priority, always leaving cores free for the game; on Linux / Steam Deck
it stays at low priority); Light mode runs the whole engine at low priority on 1 thread and idles near 0% CPU. It
typically uses 50-100 MB of memory (briefly up to about 300 MB on its deepest thinking), talks only to the game on this
PC (127.0.0.1, never the network), goes to sleep about a minute after the last HustleBot match (it starts again by
itself when you play), and exits when the game exits. The game itself stays smooth while HustleBot thinks.
Windows Security note: if antivirus blocks hustlebot-engine.exe, open Windows Security -> Virus & threat protection ->
Protection history -> Allow on device (or add an exclusion for %APPDATA%\YourOnlyMoveIsHUSTLE\hustlebot\engine\), then
reopen HustleBot's panel.
Built-in fallback mode: on platforms without a compiled engine (intended for mod.io installs, macOS, or Android) or if
the compiled engine is blocked, HustleBot automatically switches to its built-in GDScript mode (fallback/) when bundled
weights are present, playing Intermediate, Casual, and Beginner in-process with zero external binaries.
Files: only in the game's user folder: user://hustlebot.cfg (the panel's choices) and user://hustlebot/ (a copy of the
engine, its status files and small logs; delete the folder to remove them). No record of your games is kept.
Achievements: in a match against HustleBot they follow the game's usual singleplayer rules.

Its networks were trained only on its own games against itself: no human replays or player data.

A fan mod. Not made or endorsed by Ivy Sly. Your Only Move Is HUSTLE and all of its files belong to Ivy Sly; none
of them are in this mod.

Made by Stixels for the YomiBench project (https://stixels.github.io/yomibench/). HustleBot's GDScript front-end is
MIT licensed: see LICENSE-HustleBot.txt. The compiled engine (engine/) is not: see NOTICE-engine.txt; in the packaged
mod, the third-party components inside it are listed with their licences in THIRD-PARTY-LICENSES.txt.
