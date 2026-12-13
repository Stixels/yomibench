# Play against HustleBot

Play an offline singleplayer match against **HustleBot** inside your own copy of *Your Only Move Is HUSTLE*
(version 1.11.0) — on **Windows** and **Linux / Steam Deck** with the bundled offline compiled engine (all 5 tiers),
or in built-in pure-GDScript mode (up to *Intermediate*, zero external binaries, intended for mod.io, macOS, and
Android/mobile as well as desktop).

> **Coming to Steam Workshop and mod.io.** The MIT-licensed GDScript front-end lives in
> [mod/HustleBot/](../mod/HustleBot/). The Steam Workshop package will bundle the offline compiled engine (all 5 tiers)
> plus automatic built-in fallback; the planned mod.io package will ship the lightweight built-in mode (`~1.6 MB`,
> zero native binaries) for cross-platform and mobile installs.

## How to play

1. **Install the HustleBot mod** once published on Steam Workshop (recommended on Windows / Linux / Steam Deck for full
   strength) or mod.io (built-in mode), or place a packaged `HustleBot.zip` in the game's `mods/` folder with mods
   enabled.
2. **Start the game** and click **Singleplayer (HustleBot)** in the main menu (right under Singleplayer).
3. **Pick the fighters and options:**
   - **Your fighter** and **HustleBot's fighter** (any of the five base characters: Ninja, Cowboy, Wizard, Mutant, or Robot).
   - **Difficulty:** *HustleBot* (default; full strength, mixing its moves so it cannot be read), then *Hard*,
     *Intermediate*, *Casual*, and *Beginner*, each a step gentler. The lower tiers answer quickly on 1 low-priority
     thread. The status bar and the post-match card name the tier you played, for example "HustleBot (Casual) vs you".
   - **Bot mode** (HustleBot difficulty only): *Full* (default; keeps searching deeper while you decide using up to 4
     threads — extra thinking threads run at low priority and cores are reserved for the game — and answers nearly
     immediately when you lock in) or *Light* (stops after its quick base search on 1 low-priority thread and idles near
     0% CPU while you choose). It is greyed out for the lower tiers, which always run light.
   - **Show win estimate** (optional): shows HustleBot's estimated win chance from the previous turn on the status
     bar.
   - **Your style** (optional): the **styles** and **?** buttons under *P1 · YOU* work like Character Select's — pick
     one of your saved styles (it becomes your equipped style) or a random style list (a style is drawn from it every
     match and rematch). HustleBot always plays in its signature style.
   - **Your clock** defaults to **Ranked (15 min)**. Choose **Practice (untimed)** to take as long as you like
     on each move. HustleBot keeps its usual clock. Rematches keep your choice, and Practice replays are
     labeled **Practice**.
4. **Click GO.** Matches use the ranked rules (stage width 600, ceiling 500, 3,000 ticks, 1.5 starting meter, sadness
   on). Ranked clocks give each side a 15-minute bank and at least 15 seconds per turn.

## How it works

- **Simultaneous hidden turns:** Just like an online match, both sides choose at the same time and HustleBot's move
  stays hidden until you lock in yours. HustleBot never sees your queued move — it only learns *that* you locked in, and
  receives both players' inputs after the turn plays out.
- **Self-contained offline engine (with built-in fallback):** On Windows and Linux / Steam Deck, the Workshop package bundles a local compiled
  engine that starts in under a second, runs outside the game loop (reserving cores for the game, with extra thinking
  threads at low priority in Full mode and the whole engine at low priority on 1 thread in Light mode) so the game stays
  at full frame rate, sleeps automatically about a minute after your last HustleBot match, and exits when the game
  closes. If the compiled engine is unavailable or blocked (for example on macOS, Android, or restricted PCs), HustleBot
  automatically switches to its built-in GDScript mode (up to **Intermediate**, plus **Casual** and **Beginner**) with
  zero external binaries.
- **Strictly singleplayer & local-only:** HustleBot refuses to run in online matches, Steam lobbies, crossplay/LAN
  rooms, direct connect, spectating, or replays, and stops immediately if one starts. Regular Singleplayer matches are
  never touched.
  Communication stays on `127.0.0.1` only — zero internet traffic, zero telemetry, and no game records saved.
- **Characters & other mods:** Plays the five base characters on game version 1.11.0. Client-side mods (menus,
  stages, Character Codex Library) and custom character mods can stay installed; HustleBot turns itself off while
  another gameplay mod is active (or a disabled mod overwrites game files), and its panel lists every incompatible mod
  at once (**View all N mods...** with **Copy list** when there are more than three). **Disable N mods** switches the
  listed gameplay mods off in the game's own Mods list (as if you clicked each switch; your selected mod list is
  saved) — restart YOMI Hustle to apply it. Mods that overwrite game files still have to be unsubscribed/removed by
  hand. **Restore N mods** (shown until you use it or re-enable those mods yourself) switches them back on; restart
  again to load them. Avoid keeping both a local `mods/HustleBot.zip` and the Steam Workshop copy installed at the
  same time.
- **Open front-end:** The mod's GDScript front-end lives in [mod/HustleBot/](../mod/HustleBot/) under the MIT license.
  The compiled engine binary is distributed inside the Workshop package under [mod/HustleBot/NOTICE-engine.txt](../mod/HustleBot/NOTICE-engine.txt)
  with Ivy Sly's permission.

## Troubleshooting

| What you see | What to do |
|---|---|
| No **Singleplayer (HustleBot)** in the main menu | Make sure mods are enabled in the game's mod settings and restart the game. |
| Engine blocked by security software | Open **Windows Security → Virus & threat protection → Protection history → Allow on device** (or exclude `%APPDATA%\YourOnlyMoveIsHUSTLE\hustlebot\engine\`), then reopen HustleBot's panel. |
| Refused: another gameplay mod / custom character | HustleBot only plays the five base characters without gameplay-altering mods active. |
| Refused: online session / Steam lobby | Leave the lobby or online session; HustleBot is strictly offline singleplayer only. |

To remove the mod, unsubscribe in Steam Workshop / mod.io (or delete `HustleBot.zip` from `mods/`) and optionally delete
`hustlebot.cfg` and the `hustlebot/` folder inside the game's user data directory (`%APPDATA%\YourOnlyMoveIsHUSTLE` on
Windows).
