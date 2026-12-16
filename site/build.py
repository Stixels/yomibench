"""Build the static site: the Arena (home), Replays, HustleBot's journey with its record book, and Enter a bot, every
page at its own URL.

    python site/build.py --releases DIR [--docs docs] [--arena arena] [--out _site] [--site-url URL]
    python site/build.py --releases DIR --spa FILE      # one-file preview with hash routes (#hustlebot-records)

DIR holds each release's files (gen-N.json, its videos and their poster stills), as the Pages workflow downloads
them; `arena` holds the Arena's data (settings.json, spec.json, house.json, bots.json, submit.json, results/*.jsonl;
see arena/README.md).

Routes (pretty URLs: each is a folder with an index.html; links between pages are relative, so the site works under
any base path; --site-url adds canonical links and the 404 page's base):

    /                         the Arena: the current best HustleBot (the showcase hero), this era's Arena ladder with
                              a seat to enter while submissions are open, and the champion's replays
    /replays/                 every published replay, filterable by generation, matchup, moment and result
    /bots/g13/                a bot's page; for a house generation it is also its showcase (Arena entries use their name)
    /hustlebot/               HustleBot's journey: the climb, the house ladder, the promotion margins, every generation
    /hustlebot/records/       the record book: longest game, quickest knockout, biggest comeback, closest promotion...
    /hustlebot/how-it-works/  /hustlebot/writeups/NAME/
    /enter/                   Enter a bot: the steps from a copy of the game to an entry, the era's rules, questions
    /enter/setup/  /enter/training/  /submit/ (the Hugging Face form; a short note while closed)
    /play/                    Electric mod preview, or the legacy guide when PLAY_PUBLIC is enabled

Pages that moved keep their URL as a redirect: /arena/ (the home page), /history/ and /lab/ (HustleBot's journey),
/history/records/ and /lab/records/, /lab/how-it-works/ and /lab/mod/, /lab/training/, /get-started/ (Enter a bot),
/get-started/setup/, /lab/generations/, /lab/showcase/ (the newest generation's page) and /lab/showcase/gN/.

The one-file preview (--spa) holds every route and shows the one named by the URL's hash, the path with slashes as
hyphens (/hustlebot/records/ is #hustlebot-records; / is #arena); the back and forward buttons work.

Ratings: Bradley-Terry over every head-to-head (the house generations' promotion tests and anchor results from the
releases, and the Arena's rated matches), Elo-like scale with the oldest generation at 0, 95% intervals from a
parametric bootstrap (each resample refit from the point estimate until it converges). The hero's video is the top bot's
closest win against the second-best bot (or the top bot's closest win if none is against #2). A change of settings
preset or candidate set starts a new era.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import html
import importlib.util
import json
import math
import random
import re
import shutil
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
esc = html.escape
# Controls the legacy PLAYING.md guide. Electric has its own preview and store links in electric_site.py.
PLAY_PUBLIC = False
# Public docs and where they live on the site.
DOC_ROUTES = {"SETUP.md": "/enter/setup/", "TRAINING.md": "/enter/training/", "METHODOLOGY.md": "/hustlebot/how-it-works/",
              **({"PLAYING.md": "/play/"} if PLAY_PUBLIC else {})}
REPO = "https://github.com/Stixels/yomibench"
NAV = [("/", "Arena", "arena"), ("/replays/", "Replays", "replays"), ("/hustlebot/", "HustleBot", "hustlebot")] + \
    ([("/play/", "Play", "play")] if PLAY_PUBLIC else [])
# The Lab is HustleBot's own story: the climb, how it works, the record book.
LAB_NAV = [("/hustlebot/", "The climb"), ("/hustlebot/how-it-works/", "How it works"), ("/hustlebot/records/", "Record book")]
# Building a bot for the Arena, in the order a builder needs it.
ENTER_NAV = [("/enter/", "Overview"), ("/enter/setup/", "Setup"), ("/enter/training/", "Training"),
             ("/submit/", "Submit")]
FONTS = ("https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;600;700&family=Inter:wght@400;500;600;700"
         "&family=JetBrains+Mono:wght@500&display=swap")
ICON = "hustlebot.svg"
# Credits, in the user's own words and names (README.public.md and README.md carry the same text).
CREDITS = ('<section class="credits"><h2>Credits</h2>'
           '<p><b>Ivy Sly</b>, developer of <i>Your Only Move Is HUSTLE</i>, for permission to build this project, including a Rust rewrite of the engine.</p>'
           '<p><b>jackmaiorino</b>, for <a href="https://github.com/jackmaiorino/spellbench">spellbench</a>, the Magic: The Gathering bot arena yomibench is a sibling of.</p>'
           '<p><b>TRUEcoiness, MoreBlasta, glopsy</b>, YOMI Hustle players, for direction and documentation.</p></section>')
FOOT_CREDITS = 'Thanks to Ivy Sly, developer of Your Only Move Is HUSTLE, and to TRUEcoiness, MoreBlasta and glopsy.'


# --- links: bodies carry route and media tokens, resolved per output mode ----------------------------------------
def L(path: str) -> str:
    return f"@@L:{path}@@"


def M(file: str) -> str:
    return f"@@M:{file}@@"


def hash_of(path: str) -> str:
    return path.strip("/").replace("/", "-") or "arena"


def rel_to(here: str, path: str) -> str:
    """The relative link from the page at route `here` to route `path` (or a root file)."""
    depth = len([p for p in here.strip("/").split("/") if p])
    target = path.lstrip("/")
    return ("../" * depth + target) or "./"


def resolve(text: str, here: str, spa: bool) -> str:
    def link(m):
        path, anchor = m.group(1).partition("#")[::2]
        if spa:  # a section rides along after "~" (#enter~format): the router scrolls to it once the page is shown
            return "#" + hash_of(path) + (f"~{anchor}" if anchor else "")
        return rel_to(here, path) + (f"#{anchor}" if anchor else "")
    text = re.sub(r"@@L:([^@]*)@@", link, text)
    return re.sub(r"@@M:([^@]*)@@", lambda m: ("media/" if spa else rel_to(here, "/media/")) + m.group(1), text)


# --- data ------------------------------------------------------------------------------------------------------
def house(n) -> str:
    return f"gen-{n}"


def is_house(bot: str) -> bool:
    return re.fullmatch(r"gen-\d+", bot) is not None


def gen_of(bot: str) -> int | None:
    m = re.fullmatch(r"gen-(\d+)", bot)
    return int(m.group(1)) if m else None


def label(bot: str) -> str:
    m = re.fullmatch(r"gen-(\d+)", bot)
    return f"HustleBot g{m.group(1)}" if m else bot


def short(bot: str) -> str:
    m = re.fullmatch(r"gen-(\d+)", bot)
    return f"g{m.group(1)}" if m else bot


def bot_route(bot: str) -> str:
    m = re.fullmatch(r"gen-(\d+)", bot)
    return f"/bots/g{m.group(1)}/" if m else f"/bots/{re.sub(r'[^a-z0-9._-]', '-', bot.lower())}/"


def spec_hash(spec: dict) -> str:
    """The Arena spec's identity: sha256 of its canonical JSON without `notes`."""
    body = {k: v for k, v in spec.items() if k != "notes"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]


def load_arena(arena: Path | None) -> tuple[list[dict], list[dict], dict | None]:
    """(entered bots, rated match rows of the current spec, the spec) from the Arena's data folder. Rows rated under
    an earlier spec belong to an earlier era and aren't rated."""
    if arena is None or not arena.is_dir():
        return [], [], None
    bots = json.loads((arena / "bots.json").read_text(encoding="utf-8")) if (arena / "bots.json").exists() else []
    spec = json.loads((arena / "spec.json").read_text(encoding="utf-8")) if (arena / "spec.json").exists() else None
    rows = []
    for f in sorted((arena / "results").glob("*.jsonl")) if (arena / "results").is_dir() else []:
        rows += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    if spec is not None:
        rows = [r for r in rows if r.get("spec", spec_hash(spec)) == spec_hash(spec)]
    return bots, rows, spec


class Match(NamedTuple):
    a: str
    b: str
    score: float
    games: int
    se: float | None = None


def results(rels: list[dict], rows: list[dict] = (), *, raw=False) -> list[Match]:
    """Use overall AIVAT for promotion ratings only. Head-to-head records still show points earned."""
    out = []
    for r in rels:
        n, g = r["generation"], r["gate"]["pooled"]
        if r.get("opponent_generation") is not None and g.get("score") is not None and g.get("games"):
            score, games, se = g["score"], int(g["games"]), None
            adjusted = aivat_overall(r)
            if not raw and adjusted and r["gate"].get("score_source", "aivat") == "aivat":
                mean, stderr, pairs = adjusted
                # Ignore partial or out-of-scale summaries; control variates can slightly overshoot [0, 1].
                # Keep raw game count `games` so AIVAT edges stay conservatively weighted alongside raw matches.
                if 2 * pairs == games and -0.05 <= mean <= 1.05 and stderr <= 0.5:
                    score, se = min(1.0, max(0.0, mean)), stderr
            out.append(Match(house(n), house(r["opponent_generation"]), score, games, se))
        for name, a in (r.get("anchors") or {}).items():
            m = re.fullmatch(r"gen-(\d+)", name)
            if m and a.get("score") is not None and a.get("games"):
                out.append(Match(house(n), house(int(m.group(1))), a["score"], int(a["games"])))
    for row in rows:
        if row.get("score") is not None and row.get("games"):
            out.append(Match(row["a"], row["b"], float(row["score"]), int(row["games"])))
    return out


# Reference bots from the releases' anchor results that aren't generations, with the name the site shows.
BASELINES = {"basic bot (plain search, no net)": "Plain search, no net"}


def baselines(rels: list[dict]) -> dict[str, list[tuple[int, float, int]]]:
    """{site name: [(generation, its score against the baseline, games)]}."""
    out: dict[str, list] = {}
    for r in rels:
        for name, a in (r.get("anchors") or {}).items():
            if name in BASELINES and a.get("score") is not None and a.get("games"):
                out.setdefault(BASELINES[name], []).append((r["generation"], a["score"], int(a["games"])))
    return out


# --- ratings ---------------------------------------------------------------------------------------------------
PUBLIC_WEIGHTS_MAX_GEN = 20  # public starter weights stop at gen-20; gen-21+ keep their weights private
# When each Arena spec's rating era started, and the spec it replaced: {spec hash: (date, previous spec hash)}.
# b33e39c692b8 and ea7c0f29f0cf (both Nov 20) played no rated games, so the era after f6910abccc01 starts here.
ERA_STARTS = {
    "d9feb02ae9da": ("Nov 20, 2026", "f6910abccc01"),
    "6b8476ce4a57": ("Dec 3, 2026", "d9feb02ae9da"),  # Era 2 (full search, before its first rated game)
}
PRIOR_GAMES = 2  # each player also drew this many games against a fixed reference: keeps a perfect score finite
BOOTSTRAPS = 200


def _sig(z: float) -> float:
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def _solve(h: list[list[float]], g: list[float]) -> list[float]:
    """h x = g for a symmetric positive definite h (Cholesky)."""
    n = len(g)
    c = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            v = h[i][j] - sum(c[i][k] * c[j][k] for k in range(j))
            c[i][j] = math.sqrt(v) if i == j else v / c[j][j]
    y = [0.0] * n
    for i in range(n):
        y[i] = (g[i] - sum(c[i][k] * y[k] for k in range(i))) / c[i][i]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (y[i] - sum(c[k][i] * x[k] for k in range(i + 1, n))) / c[i][i]
    return x


def _strengths(res, players, init=None, iters=100, tol=1e-10) -> dict[str, float]:
    """The Bradley-Terry maximum-likelihood strengths; draws count half (the score). Fractional wins (games * score)
    also let us use an adjusted match mean without rounding. Each player also drew
    PRIOR_GAMES games against a fixed reference of strength 1, which keeps a perfect score finite and pins the scale.
    Newton's method on the log-strengths: the likelihood is concave, so it converges in a few steps even along a long
    chain of head-to-heads (each generation against the one before), where minorization-maximization needs thousands
    of iterations. Warm-started from `init` when given."""
    idx = {p: k for k, p in enumerate(players)}
    games = [(idx[m.a], idx[m.b], m.score, m.games) for m in res]
    x = [math.log(init[p]) if init else 0.0 for p in players]
    for _ in range(iters):
        g = [PRIOR_GAMES * (0.5 - _sig(v)) for v in x]
        h = [[0.0] * len(x) for _ in x]
        for k, v in enumerate(x):
            q = _sig(v)
            h[k][k] = PRIOR_GAMES * q * (1 - q)
        for i, j, s, n in games:
            q = _sig(x[i] - x[j])
            g[i] += n * (s - q)
            g[j] -= n * (s - q)
            w = n * q * (1 - q)
            h[i][i] += w
            h[j][j] += w
            h[i][j] -= w
            h[j][i] -= w
        step = _solve(h, g)
        big = max(abs(d) for d in step)
        damp = 2.0 / big if big > 2.0 else 1.0  # far from the optimum: a bounded step
        x = [v + damp * d for v, d in zip(x, step)]
        if big < tol:
            break
    return {p: math.exp(x[k]) for p, k in idx.items()}


def bradley_terry(res, players, base, init=None, tol=1e-10):
    """Ratings on the Elo-like scale with `base` at 0, and the strengths (to warm-start a refit)."""
    th = _strengths(res, players, init, tol=tol)
    return {p: 400 * math.log10(th[p] / th[base]) for p in players}, th


def _resample(m: Match, rng: random.Random) -> Match:
    if m.se is None:
        score = sum(rng.random() < m.score for _ in range(m.games)) / m.games
    else:
        # The reported SE already describes the paired match mean. Draw once per match.
        score = min(1.0, max(0.0, rng.gauss(m.score, m.se)))
    return m._replace(score=score)


def _fit(res, base):
    players = sorted({p for m in res for p in (m.a, m.b)})
    if not players:
        return {}, {}
    base = base if base in players else players[0]
    point, th = bradley_terry(res, players, base)
    rng = random.Random(0)
    boots = {p: [] for p in players}
    for _ in range(BOOTSTRAPS):
        sample = [_resample(m, rng) for m in res]
        b, _ = bradley_terry(sample, players, base, init=th, tol=1e-7)
        for p in players:
            boots[p].append(b[p])
    lo, hi = round(0.025 * BOOTSTRAPS), round(0.975 * BOOTSTRAPS) - 1
    return point, {p: (sorted(v)[lo], sorted(v)[hi]) for p, v in boots.items()}


def ratings_rows(rows, rels):
    """Ratings from the Arena's rows alone, the oldest generation at 0."""
    return _fit(results([], rows), house(min(r["generation"] for r in rels)) if rels else "")


def ratings(rels, rows=()):
    res = results(rels, rows)
    return _fit(res, house(min(r["generation"] for r in rels)) if rels else (res[0][0] if res else ""))


# --- videos ----------------------------------------------------------------------------------------------------
def mp4_seconds(path: Path) -> float | None:
    """A video's length from its mp4 header (the mvhd box), or None."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    i = data.find(b"mvhd")
    if i < 4 or len(data) < i + 36:
        return None
    if data[i + 4] == 1:
        scale, dur = int.from_bytes(data[i + 24:i + 28], "big"), int.from_bytes(data[i + 28:i + 36], "big")
    else:
        scale, dur = int.from_bytes(data[i + 16:i + 20], "big"), int.from_bytes(data[i + 20:i + 24], "big")
    return dur / scale if scale else None


def games(rels: list[dict], media: Path) -> list[dict]:
    """Every published game video, with its two bots, its length and its poster (when the release has one)."""
    out = []
    for r in rels:
        for k, v in enumerate(r["videos"]):
            poster = Path(v["file"]).with_suffix(".jpg").name
            out.append({**v, "gen": r["generation"], "bots": (house(r["generation"]), house(v["opponent_generation"])),
                        "seconds": mp4_seconds(media / v["file"]), "id": f"g{r['generation']}-{k + 1}",
                        "poster": poster if (media / poster).exists() else None})
    return out


SAFE_MEDIA_FILE = re.compile(r"^[A-Za-z0-9._-]+\.mp4$")


def _safe_media_file(name: object) -> str | None:
    if isinstance(name, str) and Path(name).name == name and SAFE_MEDIA_FILE.fullmatch(name):
        return name
    return None


def arena_games(manifests: list[dict], media: Path) -> list[dict]:
    """Published Arena match videos from `arena-*.json` release manifests, shaped like `games()`."""
    out = []
    seen_ids: set[str] = set()
    for m in manifests:
        for k, v in enumerate(m.get("videos") or []):
            if not isinstance(v, dict):
                continue
            bot, opp = v.get("bot"), v.get("opponent")
            fname = _safe_media_file(v.get("file"))
            if not (isinstance(bot, str) and bot and isinstance(opp, str) and opp and fname):
                continue
            poster = Path(fname).with_suffix(".jpg").name
            slug = re.sub(r"[^a-z0-9._-]", "-", bot.lower())
            vid_id = f"arena-{slug}-{k + 1}"
            n = 2
            while vid_id in seen_ids:
                vid_id = f"arena-{slug}-{k + 1}-{n}"
                n += 1
            seen_ids.add(vid_id)
            out.append({
                **v,
                "file": fname,
                "gen": None,
                "arena": True,
                "group": v.get("group") or "featured",
                "bots": (bot, opp),
                "seconds": mp4_seconds(media / fname),
                "id": vid_id,
                "poster": poster if (media / poster).exists() else None,
            })
    return out


def showcase_match(board: list[str], vids: list[dict]) -> tuple[dict | None, str]:
    """The hero game: the top bot's closest win against the second-best bot (or, with no closest win against them,
    the top bot's closest win), and a line saying why it was picked."""
    if not board or not vids:
        return None, ""
    top = set(board[:2])
    closest = [v for v in vids if v.get("slot") == "closest win" and v["bots"][0] == board[0]]
    between = [v for v in closest if len(top) == 2 and set(v["bots"]) == top]
    if between:
        return between[0], "The closest win between the two top-rated bots"
    if closest:
        return closest[0], "The closest win of the top-rated bot"
    return None, ""


def turns_of(v) -> int | None:
    if v.get("turns"):
        return int(v["turns"])
    m = re.search(r"(\d+) turns", v.get("why") or "")
    return int(m.group(1)) if m else None


def clock(s):
    return "" if not s else f"{int(s) // 60}:{int(s) % 60:02d}"


# The featured games' first slot is "closest win" for newer generations; older generations' releases keep "longest win".
SLOTS = {"closest win": "Closest win", "longest win": "Longest win", "biggest win": "Biggest win",
         "comeback": "Best comeback", "worst loss": "Worst loss"}


def lead_slot(vs) -> str:
    """The featured set's first slot, as copy, from the slots these videos actually use (both on a mixed list)."""
    used = {v.get("slot") for v in vs}
    return " or ".join(k for k in ("closest win", "longest win") if k in used) or "closest win"


def sides(v) -> tuple[str, str]:
    """(the new generation's character, its opponent's), from the matchup (P1 first) and the side it played."""
    a, _, b = (v.get("matchup") or "").partition(" vs ")
    return (b, a) if (v.get("new_side") or "").startswith("right") else (a, b)


def featured_scope(vs) -> str:
    """Whether a featured set is Cowboy-mirror only (g1-g24) or drawn across every matchup (g25+)."""
    return "Cowboy mirror games" if vs and all(sides(v) == ("Cowboy", "Cowboy") for v in vs) else "Featured games"


def cast_title(cast) -> str:
    """The cast games' heading: older generations played Cowboy against each character; newer ones play each
    character (against any) themselves."""
    return "Cowboy vs the cast" if all(sides(v)[0] == "Cowboy" for v in cast) else "Playing the cast"


def cast_copy(vids) -> str:
    """What the cast games are, for the Replays lead: Cowboy against each character from g10 on, and each character
    played by the new generation from the first release that has those."""
    cast = [v for v in vids if v.get("group") == "cast"]
    own = sorted({v["gen"] for v in cast if sides(v)[0] != "Cowboy"})
    old = any(sides(v)[0] == "Cowboy" for v in cast)
    if own and old:
        return (f"from g10 on, Cowboy against the rest of the cast, and from g{own[0]} on, the new generation playing "
                f"each of the other characters (against any)")
    if own:
        return "the new generation playing each of the other characters (against any)"
    return "from g10 on, Cowboy against the rest of the cast"


def by_seat(v) -> list[tuple[str, str, str]]:
    """The game's two bots as the video shows them: [(seat class, bot, character)], P1 (left) first. Labels take each
    seat's in-game fighter colour (P1 lavender, P2 salmon), so a seat-swapped game reads the way it plays."""
    (a, b), (mine, opp) = v["bots"], sides(v)
    new_right = (v.get("new_side") or "").startswith("right")
    return [("p1", b, opp), ("p2", a, mine)] if new_right else [("p1", a, mine), ("p2", b, opp)]


def seat_line(v, *, bold: bool, small: bool) -> str:
    """'<P1 bot> <character> vs <P2 bot> <character>', each side in its seat's colour."""
    def side(cls, bot, char):
        name = f"<b>{esc(short(bot))}</b>" if bold else esc(short(bot))
        ch = f"<small>{esc(char)}</small>" if small else esc(char)
        return f'<span class="{cls}" title="{"P1, left" if cls == "p1" else "P2, right"}">{name} {ch}</span>'
    (c1, b1, ch1), (c2, b2, ch2) = by_seat(v)
    return f'{side(c1, b1, ch1)}<span class="vs">vs</span>{side(c2, b2, ch2)}'


def moment(v) -> str:
    """The game's headline from its `why` ("Cowboy mirror, best comeback: from -1230 hp" -> "From −1,230 hp")."""
    text = (v.get("why") or "").partition(": ")[2] or (v.get("why") or "")
    text = re.sub(r"(\d{4,})", lambda m: f"{int(m.group(1)):,}", text).replace("-", "−")
    return text[:1].upper() + text[1:]


# --- small pieces ----------------------------------------------------------------------------------------------
def pct(x):
    return "—" if x is None else f"{round(100 * x)}%"


def when(utc):
    try:
        return datetime.datetime.fromisoformat(str(utc).replace("Z", "+00:00"))
    except ValueError:
        return None


def day(utc) -> str:
    d = when(utc)
    return f"{d:%b} {d.day}, {d.year}" if d else ""


def mday(utc) -> str:
    d = when(utc)
    return f"{d:%b} {d.day}" if d else ""


def span_text(seconds: float) -> str:
    h = seconds / 3600
    if h < 1:
        return f"{round(seconds / 60)} min"
    if h < 36:
        return f"{h:.1f} hours".replace(".0 ", " ")
    return f"{h / 24:.1f} days".replace(".0 ", " ")


def era_label(e):
    return f"{e.get('settings', '?')} settings · set {e.get('candidate_set', '?')}"


def era_short(e):
    return f"{str(e.get('settings', '?')).title()} · set {e.get('candidate_set', '?')}"


def kcount(n) -> str:
    return "—" if not n else (f"{n / 1000:.0f}k" if n >= 10000 else f"{n:,}")


def _pos_int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def big_count(n) -> str:
    return f"{n / 1e6:.2f}M" if n >= 1e6 else kcount(n)


def signed(x) -> str:
    return f"+{x:.0f}" if x >= 0.5 else (f"−{-x:.0f}" if x <= -0.5 else "±0")


ICONS = {k: f'<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">{v}</svg>' for k, v in {
    "play": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3z" class="fill"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1'
            'M4.9 19.1L7 17M17 7l2.1-2.1"/>',
    "loop": '<path d="M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3"/><path d="M18 3v4h-4M6 21v-4h4"/>',
    "chart": '<path d="M3 20h18"/><path d="M5 16l4-5 4 3 6-8"/>',
    "doc": '<path d="M6 3h9l4 4v14H6z"/><path d="M9 12h7M9 16h7"/>',
    "trophy": '<path d="M8 4h8v5a4 4 0 0 1-8 0z"/><path d="M8 6H5a3 3 0 0 0 3 4M16 6h3a3 3 0 0 1-3 4M12 13v4M8 20h8"/>',
    "mod": '<rect x="3" y="7" width="18" height="11" rx="3"/><path d="M7 12.5h4M9 10.5v4M15 12h.01M17.5 13.5h.01"/>',
    "bolt": '<path d="M13 3L5 13h6l-1 8 8-10h-6z"/>',
}.items()}
CROWN = ('<svg class="crown" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 8l4.5 4L12 5l4.5 7L21 8l-2 11H5z"/>'
         '</svg>')
PLAY_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z"/></svg>'


def tile(value, name, sub="", big=False) -> str:
    return (f'<div class="tile{" big" if big else ""}"><span class="tname">{esc(name)}</span>'
            f'<span class="tval">{value}</span>{f"<span class=tsub>{sub}</span>" if sub else ""}</div>')


def badge(bot: str, cur_era: bool = False, champ: bool = False) -> str:
    g = gen_of(bot)
    text = f"g{g}" if g is not None else (re.sub(r"[^A-Za-z0-9]", "", bot)[:2] or "?").upper()
    cls = "gb" + (" cur" if cur_era else "") + (" champ" if champ else "") + ("" if g is not None else " ent")
    return f'<span class="{cls}" aria-hidden="true">{esc(text)}</span>'


# Prompts a visitor pastes into a coding agent (Claude Code, Codex, Cursor...). They point the agent at the repo's
# own guides rather than restating them, so they stay right when a command changes.
PROMPT_START = f"""Help me build a bot for the yomibench Arena. yomibench is an open-source bot arena for the game Your Only Move Is HUSTLE: {REPO}

Work from the project's own guides; don't guess commands.

1. Check what I need: git, Python 3.11 or newer, uv, and the game installed through Steam (the repository's docs/SETUP.md says which versions and systems work). Tell me what's missing and how to install it.
2. Clone the repository, then change into the clone as a separate command (Windows PowerShell may not run two commands joined with &&). Read README.md, docs/SETUP.md, docs/TRAINING.md and docs/SUBMIT.md, and arena/spec.json for the candidate set the Arena plays.
3. Install with `uv sync --extra train --extra test` and run the tests (`uv run pytest -q`). Tell me if anything fails.
4. Before you start training, tell me how much of my PC it will use (cores and memory) and roughly how long until it promotes a first value net of my own (the loop keeps going until I stop it), and wait for my go-ahead. Training runs copies of the game in the background.
5. Once there are a few cycles of self-play and a promoted value net, run the submission checks on your value net, as docs/TRAINING.md says. Keep my network local until I submit it.

Explain each step in plain words. Never ask me for passwords or tokens; I'll sign in to Hugging Face and submit it myself."""


COPY_ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true"><g class="cp"><rect x="8" y="8" width="14" height="14" rx="2"/>'
             '<path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></g><path class="ok" d="M5 12l5 5L20 7"/></svg>')
BOT_ICON = ('<svg class="boticon" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="8" width="16" height="12" rx="3"/>'
            '<path d="M12 4v4M9 13h.01M15 13h.01M9 17h6"/></svg>')


def copy_button(target: str, label: str, text: str | None = None, small: bool = False,
                native_title: bool | None = None) -> str:
    """An icon copy button (COPY wires it). It copies `text` when given, else the text of the element `target`.
    A button inside a box that clips overflow (the Get started command boxes) can't show the CSS label, so it gets a
    native title instead; that's the default for small buttons."""
    extra = f' data-copy-text="{esc(text)}"' if text is not None else ""
    if small if native_title is None else native_title:
        extra += f' title="{esc(label)}"'
    return (f'<button type="button" class="iconbtn{" sm" if small else ""}" data-copy="{target}"{extra} '
            f'aria-label="{esc(label)}" data-tip-css="{esc(label)}">{COPY_ICON}</button>')


def one_line(cmd: str) -> str:
    """Commands with their `\\` line continuations joined, so they paste into PowerShell as well as a POSIX shell."""
    return re.sub(r"[ \t]*\\\n[ \t]*", " ", cmd)


def agent_prompt(key: str, title: str, blurb: str, prompt: str) -> str:
    """The agent prompt as one slim bar, closed by default. The copy button sits outside the <summary> (a button
    inside one is a control within a control), positioned over the bar, so it copies without opening it."""
    pid = f"prompt-{key}"
    return (f'<div class="agent"><details><summary><span class="agentt">{BOT_ICON}<b>{esc(title)}</b></span>'
            f'<span class="agentd">{esc(blurb)}</span><span class="tog"><span class="s">Show<span class="wide"> prompt'
            f'</span></span><span class="h">Hide</span></span></summary><div class="agentbody">'
            f'<pre class="cmd prompt" id="{pid}" tabindex="0"><code>'
            f'{esc(prompt)}</code></pre></div></details>{copy_button(pid, "Copy prompt")}</div>')


def meter(x) -> str:
    w = 0 if x is None else max(0, min(100, round(100 * x)))
    return f'<span class="meter" aria-hidden="true"><i style="width:{w}%"></i></span>'


def cibar(lo, hi, p, scale) -> str:
    a, b = scale
    f = lambda v: 100 * (v - a) / (b - a) if b > a else 50  # noqa: E731
    return (f'<span class="cibar" aria-hidden="true"><i style="left:{f(lo):.1f}%;width:{max(1.5, f(hi) - f(lo)):.1f}%">'
            f'</i><b style="left:{f(p):.1f}%"></b></span>')


def ci_text(bot, ci, base_bot) -> str:
    if bot == base_bot:
        return "rating anchor"
    lo, hi = ci[bot]
    return f"{lo:.0f} to {hi:.0f}"


def arena_matchups(rows: list[dict], bot: str) -> dict[str, tuple[float, int]]:
    """A bot's record by character matchup in the Arena's rows, its own character first: {"X vs Y": (score, games)}."""
    return arena_matchups_by_opp(rows, bot)[0]


def arena_matchups_by_opp(rows: list[dict], bot: str) -> tuple[dict[str, tuple[float, int]], dict[str, dict[str, tuple[float, int]]]]:
    """Return `(all_matchups, by_opponent)` for `bot` in Arena `rows`, `bot`'s character first."""
    acc_all: dict[str, list[float]] = {}
    acc_opp: dict[str, dict[str, list[float]]] = {}
    for r in rows:
        if bot not in (r["a"], r["b"]):
            continue
        opp = r["b"] if r["a"] == bot else r["a"]
        bo = acc_opp.setdefault(opp, {})
        for k, m in (r.get("matchups") or {}).items():
            x, _, y = k.partition(" vs ")
            key, s = (k, m["score"]) if r["a"] == bot else (f"{y} vs {x}", 1 - m["score"])
            g = int(m.get("games") or 0)
            if g <= 0:
                continue
            for target in (acc_all, bo):
                a = target.setdefault(key, [0.0, 0])
                a[0] += s * g
                a[1] += g
    all_map = {k: (w / n, int(n)) for k, (w, n) in sorted(acc_all.items()) if n}
    opp_maps = {
        o: {k: (w / n, int(n)) for k, (w, n) in sorted(d.items()) if n}
        for o, d in sorted(acc_opp.items(), key=lambda kv: (-sum(v[1] for v in kv[1].values()), kv[0]))
        if any(v[1] for v in d.values())
    }
    return all_map, opp_maps


def arena_heatmap(mus: dict[str, tuple[float, int]], me: str, opp_label: str, name: str) -> str:
    """5x5 color-coded heatmap + right-hand Overall column for a bot's Arena character matchups."""
    if not mus:
        return ""
    firsts = [c for c in CHARACTERS if any(k.partition(" vs ")[0] == c for k in mus)]
    seconds = [c for c in CHARACTERS if any(k.partition(" vs ")[2] == c for k in mus)]
    if not firsts or not seconds:
        return ""
    thin_below = 8
    any_thin = False
    head = "".join(f'<th scope="col">{esc(c)}</th>' for c in seconds) + '<th scope="col">Overall</th>'
    body = []
    all25 = []
    for a in firsts:
        cells = []
        row_w, row_n = 0.0, 0
        for b in seconds:
            m = mus.get(f"{a} vs {b}")
            if not m:
                cells.append('<td class="hmc none"><span class="sr">not played</span></td>')
                continue
            s, n = float(m[0]), int(m[1])
            row_w += s * n
            row_n += n
            all25.append(s)
            is_thin = n < thin_below
            any_thin = any_thin or is_thin
            k = min(40 if is_thin else 100, round(100 * abs(s - 0.5) / 0.3))
            tip = f"{me} scored {pct(s)}\n{me} as {a} vs {opp_label} as {b}\n{n} games"
            cls = f'hmc {"pos" if s >= 0.5 else "neg"}{" thin" if is_thin else ""}{" strong" if k >= 55 else ""}'
            cells.append(f'<td class="{cls}" style="--k:{k}%" tabindex="0" data-tip="{esc(tip)}">'
                         f'<b>{round(100 * s)}</b><small>{n}</small></td>')
        if row_n:
            rs = row_w / row_n
            rk = min(100, round(100 * abs(rs - 0.5) / 0.3))
            rtip = f"{me} as {a} overall {100 * rs:.1f}% vs {opp_label}\n{row_n} games"
            rcls = f'hmc {"pos" if rs >= 0.5 else "neg"}{" strong" if rk >= 55 else ""}'
            cells.append(f'<td class="{rcls}" style="--k:{rk}%" tabindex="0" data-tip="{esc(rtip)}">'
                         f'<b>{100 * rs:.1f}</b><small>{row_n}</small></td>')
        else:
            cells.append('<td class="hmc none"><span class="sr">not played</span></td>')
        body.append(f'<tr><th scope="row">{esc(a)}</th>{"".join(cells)}</tr>')
    corner = f'<span class="axes">{esc(me)} ↓ · {esc(opp_label)} →</span>'
    thin_key = f'<span class="thinkey"><i></i>under {thin_below} games</span>' if any_thin else ""
    u25_key = (f'<span class="u25key">Uniform-25: <b>{pct(sum(all25) / 25)}</b></span>'
               if len(all25) == 25 else "")
    legend = (f'<div class="hmlegend"><span>{esc(opp_label)} better</span><i class="ramp" aria-hidden="true"></i>'
              f'<span>{esc(me)} better</span>{thin_key}{u25_key}</div>')
    return (f'<div class="hm-wrap"><table class="hm" aria-label="{esc(name)}"><thead><tr><th>{corner}</th>{head}</tr>'
            f'</thead><tbody>{"".join(body)}</tbody></table>{legend}</div>')


def arena_h2h_matrix(era_board: list[str], era_res: list[tuple[str, str, float, int]]) -> str:
    """Compact N x N color-coded head-to-head matrix for rated Arena bots on the Arena home page."""
    if len(era_board) < 2 or not era_res:
        return ""
    acc: dict[tuple[str, str], list[float]] = {}
    for a, b, s, n in era_res:
        if n <= 0:
            continue
        t1 = acc.setdefault((a, b), [0.0, 0])
        t1[0] += s * n
        t1[1] += n
        t2 = acc.setdefault((b, a), [0.0, 0])
        t2[0] += (1 - s) * n
        t2[1] += n
    bots = [b for b in era_board if any(acc.get((b, o), [0, 0])[1] > 0 for o in era_board if o != b)]
    if len(bots) < 2:
        return ""
    head = "".join(f'<th scope="col">{esc(short(b))}</th>' for b in bots)
    body = []
    for a in bots:
        cells = []
        for b in bots:
            if a == b:
                cells.append('<td class="hmc none" aria-label="same bot">—</td>')
                continue
            w, n = acc.get((a, b), [0.0, 0])
            if not n:
                cells.append('<td class="hmc none"><span class="sr">not played</span></td>')
                continue
            s = w / n
            k = min(100, round(100 * abs(s - 0.5) / 0.3))
            tip = f"{short(a)} scored {pct(s)} vs {short(b)}\n{int(n):,} Arena games"
            cls = f'hmc {"pos" if s >= 0.5 else "neg"}{" strong" if k >= 55 else ""}'
            cells.append(f'<td class="{cls}" style="--k:{k}%" tabindex="0" data-tip="{esc(tip)}">'
                         f'<b>{round(100 * s)}</b><small>{int(n)}</small></td>')
        body.append(f'<tr><th scope="row">{esc(short(a))}</th>{"".join(cells)}</tr>')
    legend = ('<div class="hmlegend"><span>Column better</span><i class="ramp" aria-hidden="true"></i>'
              '<span>Row better</span></div>')
    return (f'<section class="h2h"><div class="sechead"><div><p class="eyebrow">Head-to-head</p>'
            f'<h2>Arena matchup matrix</h2></div><span class="small">Row bot\'s score against column bot across '
            f'rated Arena games</span></div><div class="hm-wrap"><table class="hm" aria-label="Arena head-to-head '
            f'matrix"><thead><tr><th><span class="axes">Row ↓ · Opp →</span></th>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table>{legend}</div></section>')


CHARACTERS = ("Cowboy", "Ninja", "Wizard", "Mutant", "Robot")
ELO = math.log(10) / 400


def cowboy_gate(rel: dict) -> bool:
    """A Cowboy-focused promotion test: the new generation played Cowboy in every game ("Cowboy vs X" cells)."""
    keys = list((rel["gate"].get("matchups") or {}))
    return bool(keys) and all(k.startswith("Cowboy vs ") for k in keys)


def cast_gate(rel: dict) -> bool:
    """The sequential promotion test (generation 16 on): both bots play every character from both seats, so the
    matchup cells cover all 25 pairings (weighted toward Cowboy, as training is)."""
    keys = list((rel["gate"].get("matchups") or {}))
    return len(keys) == len(CHARACTERS) ** 2 and any(not k.startswith("Cowboy vs ") for k in keys)


def gate_history(rels: list[dict]) -> str:
    """The kinds of promotion test the published generations had, oldest first."""
    def span(gs):
        return f"generation {gs[0]}" if len(gs) == 1 else f"generations {gs[0]} to {gs[-1]}"
    cow = [r["generation"] for r in rels if cowboy_gate(r)]
    cast = [r for r in rels if cast_gate(r)]
    early = [r["generation"] for r in rels if not cowboy_gate(r) and not cast_gate(r)
             and (not cow or r["generation"] < cow[0])]
    out = []
    if early:
        out.append(f"For {span(early)} the test played Cowboy and Ninja from both seats.")
    if cow:
        out.append(f"For {span(cow)} it was Cowboy-focused: the new generation played Cowboy in every game, mostly "
                   f"the mirror.")
    if cast:
        last = cast[-1]
        pairs = int(last["gate"]["pooled"]["games"]) // 2
        out.append(f"From generation {cast[0]['generation']} both bots play every character from both seats, "
                   f"weighted toward Cowboy as in training (generation {last['generation']}: {pairs} pairs, "
                   f"{2 * pairs} games).")
    return " ".join(out)


def character_results(rows: list[dict], rels: list[dict]) -> dict[str, list[tuple]]:
    """{character: [(bot, opponent, score, games, source)]}: each game counted for the side that played that
    character. The Arena's games give every character; promotion tests give only Cowboy, and only the Cowboy-focused
    ones (the new generation is Cowboy in every game; older tests seat-swapped characters, so they say nothing about
    one character)."""
    out: dict[str, list[tuple]] = {c: [] for c in CHARACTERS}
    for r in rows:
        for ca, cb, _seat, s, _turns in r.get("games_detail") or []:
            out.setdefault(ca, []).append((r["a"], r["b"], float(s), 1, "arena"))
            out.setdefault(cb, []).append((r["b"], r["a"], 1 - float(s), 1, "arena"))
    for rel in rels:
        if rel.get("opponent_generation") is None or not cowboy_gate(rel):
            continue
        for m in (rel["gate"]["matchups"] or {}).values():
            if m.get("score") is not None and m.get("games"):
                out["Cowboy"].append((house(rel["generation"]), house(rel["opponent_generation"]), m["score"],
                                      int(m["games"]), "gate"))
    return out


def character_ratings(res: list[tuple], point: dict[str, float]) -> dict[str, tuple]:
    """{bot: (rating, low, high, games, provisional)} for one character: the rating that best explains the bot's
    results when it plays that character, against opponents at their overall ratings, shrunk toward its overall
    rating by PRIOR_GAMES draws; an approximate 95% interval. Provisional when every game is a promotion test's."""
    by: dict[str, list[tuple]] = {}
    for bot, opp, s, n, src in res:
        if bot in point and opp in point:
            by.setdefault(bot, []).append((point[opp], s, n, src))
    out = {}
    for bot, xs in by.items():
        data = [(r, s, n) for r, s, n, _ in xs] + [(point[bot], 0.5, PRIOR_GAMES)]
        th = point[bot]
        for _ in range(100):
            ps = [(n, s, 1 / (1 + 10 ** ((r - th) / 400))) for r, s, n in data]
            g = sum(n * (s - q) for n, s, q in ps) * ELO
            h = sum(n * q * (1 - q) for n, _, q in ps) * ELO * ELO
            step = max(-200.0, min(200.0, g / h)) if h else 0.0
            th += step
            if abs(step) < 1e-6:
                break
        info = sum(n * q * (1 - q) for n, _, q in ((n, s, 1 / (1 + 10 ** ((r - th) / 400))) for r, s, n in data))
        se = 1 / (ELO * math.sqrt(info)) if info else 400.0
        out[bot] = (th, th - 1.96 * se, th + 1.96 * se, sum(x[2] for x in xs), all(x[3] == "gate" for x in xs))
    return out


def bot_link(bot):
    return f'<a href="{L(bot_route(bot))}">{esc(label(bot))}</a>'


def subnav(items, active: str, name: str) -> str:
    """A section's sub-navigation; while submissions are closed it has no Submit item (nothing links to /submit/)."""
    items = [(p, t) for p, t in items if p != "/submit/" or CTA["open"]]
    return (f'<nav class="subnav" aria-label="{esc(name)}">' + "".join(
        f'<a href="{L(p)}"{" class=on aria-current=page" if p == active else ""}>{esc(t)}</a>' for p, t in items)
        + "</nav>")


def what_changed(r, prev) -> list[str]:
    if prev is None:
        return ["The first published generation"]
    out = []
    if r["era"].get("settings") != prev["era"].get("settings"):
        out.append(f'Switched to {r["era"].get("settings")} match settings')
    if r["era"].get("candidate_set") != prev["era"].get("candidate_set"):
        out.append(f'Candidate set {r["era"].get("candidate_set")}: more moves to choose from')
    chars = lambda x: {c for k in (x["gate"]["matchups"] or {}) for c in k.split(" vs ")}  # noqa: E731
    if len(chars(r)) > len(chars(prev)):
        out.append(f"Promotion test widened to Cowboy against all {len(chars(r))} characters")
    if cast_gate(r) and not cast_gate(prev):
        out.append("Promotion test with every character on both sides")
    return out or ["Same settings, more training"]


# --- replays ---------------------------------------------------------------------------------------------------
def replay_card(v, *, show_gen: bool = True, feature: bool = False,
                linked_bots: set[str] | None = None) -> str:
    """A replay as a card: its poster with a play button (a link to the video, which the page's script swaps for an
    inline player), the moment it shows, who played which side, and filter data for the Replays page."""
    res = (v.get("result") or "").lower()
    mine, opp = sides(v)
    a = v["bots"][0]
    seat = (v.get("new_side") or "").replace("left, P1", "P1, left").replace("right, P2", "P2, right")
    turns = turns_of(v)
    facts = " · ".join(x for x in (f"{turns} turns" if turns else "", clock(v.get("seconds"))) if x)
    slot = SLOTS.get(v.get("slot") or "", (v.get("slot") or "").capitalize())
    img = (f'<img src="{esc(M(v["poster"]))}" alt="" loading="lazy" decoding="async">' if v.get("poster")
           else '<span class="noposter"></span>')
    mu = "mirror" if mine == opp else f"vs {opp}"
    title = f"{short(a)} {slot.lower()}: {moment(v)}"
    gen_attr = str(v["gen"]) if v.get("gen") is not None else f"b:{a}"
    bots_attr = "|".join(f"g:{gen_of(b)}" if gen_of(b) is not None else f"b:{b}" for b in v["bots"])
    arena_attr = ' data-arena="1"' if v.get("arena") else ""
    can_link = show_gen and (linked_bots is None or a in linked_bots)
    return (f'<article class="rcard{" feat" if feature else ""}" id="{esc(v["id"])}" data-gen="{esc(gen_attr)}" '
            f'data-bots="{esc(bots_attr)}"{arena_attr} '
            f'data-mu="{esc(mine)} {esc(mu)}" data-slot="{esc(v.get("slot") or "")}" data-result="{esc(res)}">'
            f'<a class="lite" href="{esc(M(v["file"]))}" data-poster="{esc(M(v["poster"])) if v.get("poster") else ""}" '
            f'aria-label="Play: {esc(title)}">{img}<span class="playbtn">{PLAY_ICON}</span>'
            + (f'<span class="dur">{esc(clock(v.get("seconds")))}</span>' if v.get("seconds") else "")
            + f'</a><div class="rbody"><div class="rtop"><span class="slot">{esc(slot)}</span>'
            f'<span class="res {esc(res)}">{esc(res.title())}</span></div>'
            f'<h3 class="moment">{esc(moment(v))}</h3>'
            f'<p class="fight">{seat_line(v, bold=True, small=False)}</p>'
            f'<p class="meta">{esc(short(a))} played {esc(seat)}{" · " + esc(facts) if facts else ""}'
            + (f' · <a href="{L(bot_route(a))}">{esc(label(a))}</a>' if can_link else "")
            + '</p></div></article>')


def replay_grid(vs, **kw) -> str:
    return f'<div class="rgrid">{"".join(replay_card(v, **kw) for v in vs)}</div>'


_SLOT_ORDER = {"closest win": 0, "comeback": 1, "biggest win": 2, "worst loss": 3}


def pick_home_arena_replays(vs, limit: int = 4):
    """Pick up to `limit` Arena replays for the homepage, rotating across distinct pairings
    (newest pairing first; within each pairing, newest timestamp first, breaking timestamp
    ties by closest win / comeback / biggest win / worst loss)."""
    if not vs or limit <= 0:
        return []
    by_pair: dict[tuple[str, str], list[dict]] = {}
    for v in sorted(vs, key=lambda x: (x.get("utc") or "", -_SLOT_ORDER.get(x.get("slot") or "", 4), x["id"]),
                    reverse=True):
        a, b = v["bots"][0], v["bots"][1]
        by_pair.setdefault((a, b) if a <= b else (b, a), []).append(v)
    ordered = sorted(by_pair.items(),
                     key=lambda kv: (max((x.get("utc") or "") for x in kv[1]), kv[0]),
                     reverse=True)
    queues = [list(items) for _, items in ordered]
    picked = []
    while len(picked) < limit and any(queues):
        for q in queues:
            if q and len(picked) < limit:
                picked.append(q.pop(0))
    return picked


def arena_replay_panes(bot: str, vs, *, rating_of, linked_bots=None, feature: bool = False,
                       show_gen: bool = False) -> tuple[str, str]:
    """Group a bot's Arena replays by opponent. When there are multiple opponents, return a
    compact opponent `<select>` and one toggleable pane per opponent (only the first visible)."""
    if not vs:
        return "", ""
    by_opp: dict[str, list[dict]] = {}
    for v in vs:
        o = v["bots"][1] if v["bots"][0] == bot else v["bots"][0]
        by_opp.setdefault(o, []).append(v)
    groups = sorted(by_opp.items(),
                    key=lambda kv: (rating_of(kv[0]), max((x.get("utc") or "") for x in kv[1]), kv[0]),
                    reverse=True)
    if len(groups) == 1:
        return "", replay_grid(groups[0][1], show_gen=show_gen, feature=feature, linked_bots=linked_bots)
    slug_b = re.sub(r"[^a-z0-9]+", "-", bot.lower()).strip("-") or "bot"
    opts, panes = [], []
    for idx_o, (opp, ovs) in enumerate(groups):
        pid = f"rp-{slug_b}-{idx_o}"
        opts.append(f'<option value="{pid}">vs {esc(short(opp))} ({len(ovs)})</option>')
        hid = " hidden" if idx_o > 0 else ""
        panes.append(f'<div data-rp-pane="{pid}"{hid}>'
                     f'{replay_grid(ovs, show_gen=show_gen, feature=feature, linked_bots=linked_bots)}</div>')
    picker = (f'<label class="opp-pick"><span>Opponent</span>'
              f'<select data-rp-select aria-label="Filter replays by opponent">{"".join(opts)}</select></label>')
    return picker, "".join(panes)


# --- the matchup heatmap ---------------------------------------------------------------------------------------
CHAR_TILE_GAMES = 10  # a bot page shows its rating as a character from this many games on
THIN = 20  # cells with fewer games than this are hatched: too few to read much into


def grid_opponent(rel: dict) -> int:
    """The generation a release's character grid was played against: the directed grid's own
    `opponent_generation` when it names one (a uniform match against a pinned anchor, e.g. g23's grid vs g21),
    else the promotion test's opponent."""
    dm = rel["gate"].get("directed_matchups") or {}
    og = dm.get("opponent_generation") if dm.get("matchups") else None
    return int(og) if isinstance(og, int) and not isinstance(og, bool) else rel["opponent_generation"]


def uniform25_score(rel: dict) -> tuple[float, int, int] | None:
    """Unweighted mean score across all 25 directed character pairings (new generation's character x opponent's
    character) from `rel["gate"]["directed_matchups"]`, plus total games and the grid's opponent generation.
    Returns None unless all 25 pairings have a score and at least one game."""
    dm = (rel.get("gate") or {}).get("directed_matchups") or {}
    mus = dm.get("matchups") or {}
    scores = []
    games_sum = 0
    for a in CHARACTERS:
        for b in CHARACTERS:
            m = mus.get(f"{a} vs {b}")
            if not m or m.get("score") is None or int(m.get("games") or 0) <= 0:
                return None
            scores.append(float(m["score"]))
            games_sum += int(m["games"])
    opp = grid_opponent(rel)
    if opp is None:
        return None
    total = int(dm.get("games") or games_sum)
    return sum(scores) / len(scores), total, opp


def has_aivat_grid(rel: dict) -> bool:
    """True when `rel["gate"]["aivat"]` carries valid per-cell directed AIVAT matchups."""
    a = (rel.get("gate") or {}).get("aivat")
    if not isinstance(a, dict):
        return False
    mus = a.get("matchups")
    if not isinstance(mus, dict) or not mus:
        return False
    return any(isinstance(m, dict) and isinstance(m.get("mean"), (int, float))
               and not isinstance(m.get("mean"), bool) and math.isfinite(m["mean"])
               and isinstance(m.get("games"), int) and not isinstance(m.get("games"), bool) and m["games"] > 0
               for m in mus.values())


def heatmap_caption(rel: dict, full_opp: bool = False) -> str:
    """Plain-English caption for `heatmap(rel)`, matching whether per-cell AIVAT, a uniform 5x5 directed match,
    or the raw promotion gate is shown."""
    me = short(house(rel["generation"]))
    if has_aivat_grid(rel):
        opp_g = rel.get("opponent_generation")
        opp_h = house(opp_g) if opp_g is not None else None
        opp = (label(opp_h) if full_opp else short(opp_h)) if opp_h else "the previous generation"
        opp_s = short(opp_h) if opp_h else "opponent"
        au = aivat_uniform_mean(rel)
        a = rel["gate"]["aivat"]
        parts = []
        if au is not None:
            u_score, u_se, pairs, is_uni = au
            if is_uni:
                parts.append(f"uniform across all 5 characters: {100 * u_score:.1f}%, "
                             f"overall {100 * float(a['mean']):.1f}% ± {100 * u_se:.1f}%")
            else:
                parts.append(f"overall: {100 * u_score:.1f}% ± {100 * u_se:.1f}%")
            mir = a.get("mirror")
            if isinstance(mir, dict):
                mp, mm, mse = mir.get("pairs"), mir.get("mean"), mir.get("se")
                if (not isinstance(mp, bool) and isinstance(mp, int) and mp > 0
                        and not isinstance(mm, bool) and isinstance(mm, (int, float)) and math.isfinite(mm)
                        and not isinstance(mse, bool) and isinstance(mse, (int, float)) and math.isfinite(mse) and mse >= 0):
                    parts.append(f"mirrors {100 * mm:.1f}% ± {100 * mse:.1f}% ({mp} pairs)")
            pair_txt = f"{pairs}-pair "
        else:
            pair_txt = ""
        summary = f" ({', '.join(parts)})" if parts else ""
        return (f"Variance-reduced AIVAT score from its {pair_txt}promotion test against {opp}{summary}: "
                f"{me}'s character down the side, {opp_s}'s across the top. "
                f"Hover a cell for its ± SE and game count.")
    dm = (rel["gate"].get("directed_matchups") or {})
    opp_h = house(grid_opponent(rel))
    opp = label(opp_h) if full_opp else short(opp_h)
    u25 = uniform25_score(rel)
    u25_note = f"; uniform-25: {pct(u25[0])}" if u25 is not None else ""
    if dm.get("matchups"):
        if dm.get("source") == "uniform":
            n = dm.get("games") or sum(int(m.get("games") or 0) for m in dm["matchups"].values())
            return (f"A uniform {n:,}-game match against {opp} (equal games in all 25 pairings{u25_note}): "
                    f"{me}'s character down the side, {short(opp_h)}'s across the top. Hover a cell for its score and "
                    f"game count.")
        return (f"Its promotion test against {opp}"
                + (f" (uniform-25: {pct(u25[0])} across all 25 pairings)" if u25 is not None else "")
                + f": {me}'s character down the side, {short(opp_h)}'s across the top. "
                f"Hover a cell for its score and game count.")
    if cowboy_gate(rel):
        return (f"It played Cowboy in every game, against {opp}." if full_opp else
                f"Its promotion test against {opp}, with {me} as Cowboy every game.")
    return (f"Against {opp}: P1's character down the side, P2's across the top; it played each pairing from both seats."
            if full_opp else
            f"Its promotion test against {opp}: every character pairing, P1's character down the side, P2's across "
            f"the top, each played from both seats. Hover a cell for its games and interval.")


def aivat_overall(rel: dict) -> tuple[float, float, int] | None:
    """Overall match mean and its paired standard error, before any character reweighting."""
    a = (rel.get("gate") or {}).get("aivat")
    if not isinstance(a, dict):
        return None
    pairs = a.get("pairs")
    mean, se = a.get("mean"), a.get("se")
    if (isinstance(pairs, bool) or not isinstance(pairs, int) or pairs <= 0
            or isinstance(mean, bool) or not isinstance(mean, (int, float)) or not math.isfinite(mean)
            or isinstance(se, bool) or not isinstance(se, (int, float)) or not math.isfinite(se) or se < 0):
        return None
    return float(mean), float(se), pairs


def aivat_uniform_mean(rel: dict) -> tuple[float, float, int, bool] | None:
    """Return `(score, se, pairs, is_uniform)` from `rel["gate"]["aivat"]`: equal-weight mean across all 5 characters
    when all 5 are present (`is_uniform=True`), else the overall AIVAT mean (`is_uniform=False`), or None if absent."""
    overall = aivat_overall(rel)
    if overall is None:
        return None
    mean, se, pairs = overall
    a = rel["gate"]["aivat"]
    raw_chars = a.get("characters")
    if isinstance(raw_chars, dict):
        c_means = []
        for c in CHARACTERS:
            cv = raw_chars.get(c)
            if not isinstance(cv, dict):
                break
            cp, cm = cv.get("pairs"), cv.get("mean")
            if isinstance(cp, bool) or not isinstance(cp, int) or cp <= 0 or isinstance(cm, bool) or not isinstance(cm, (int, float)) or not math.isfinite(cm):
                break
            c_means.append(float(cm))
        if len(c_means) == len(CHARACTERS):
            return sum(c_means) / len(CHARACTERS), se, pairs, True
    return mean, se, pairs, False


def promotion_tile(rel: dict) -> str:
    """Single headline Promotion test tile: AIVAT uniform across all 5 characters when present, else pooled raw."""
    opp = rel.get("opponent_generation")
    g = (rel.get("gate") or {}).get("pooled") or {}
    au = aivat_uniform_mean(rel)
    if au is not None:
        score, _se, pairs, is_uni = au
        kind = "AIVAT uniform" if is_uni else "AIVAT"
        games_n = g.get("games") or (2 * pairs)
        return tile(f"{100 * score:.1f}%", "Promotion test", f"{kind} · vs g{opp} · {games_n} games")
    return tile(pct(g.get("score")), "Promotion test", f'vs g{opp} · {g.get("games")} games')


def aivat_section(rel: dict) -> str:
    """Single clean per-character AIVAT promotion-test section for /bots/gN/ (replaces the noisy raw gate grid)."""
    au = aivat_uniform_mean(rel)
    if au is None:
        return ""
    u_score, u_se, pairs, is_uni = au
    a = rel["gate"]["aivat"]
    opp = rel.get("opponent_generation")
    vs = f" against g{opp}" if opp is not None else ""
    mir = a.get("mirror")
    mir_note = ""
    if isinstance(mir, dict):
        mp, mm, mse = mir.get("pairs"), mir.get("mean"), mir.get("se")
        if (not isinstance(mp, bool) and isinstance(mp, int) and mp > 0
                and not isinstance(mm, bool) and isinstance(mm, (int, float)) and math.isfinite(mm)
                and not isinstance(mse, bool) and isinstance(mse, (int, float)) and math.isfinite(mse) and mse >= 0):
            mir_note = f", mirrors {100 * mm:.1f}% ± {100 * mse:.1f}% ({mp} pairs)"
    cards = []
    raw_chars = a.get("characters")
    if isinstance(raw_chars, dict):
        for c in CHARACTERS:
            cv = raw_chars.get(c)
            if not isinstance(cv, dict):
                continue
            cp, cm, cse = cv.get("pairs"), cv.get("mean"), cv.get("se")
            if (not isinstance(cp, bool) and isinstance(cp, int) and cp > 0
                    and not isinstance(cm, bool) and isinstance(cm, (int, float)) and math.isfinite(cm)
                    and not isinstance(cse, bool) and isinstance(cse, (int, float)) and math.isfinite(cse) and cse >= 0):
                cards.append(tile(f"{100 * cm:.1f}%", f"as {c}", f"±{100 * cse:.1f}% · {cp} pairs"))
    if not cards:
        return ""
    summary = (f"uniform across all 5 characters: {100 * u_score:.1f}%, overall {100 * float(a['mean']):.1f}% ± {100 * u_se:.1f}%"
               if is_uni else f"overall: {100 * u_score:.1f}% ± {100 * u_se:.1f}%")
    return (f'<section><div class="sechead"><h2>Promotion score by character (AIVAT)</h2></div>'
            f'<p class="small">Variance-reduced score from its {pairs}-pair promotion test{vs} ({summary}{mir_note}). '
            f'AIVAT removes opening and matchup luck so small samples reflect true strength.</p>'
            f'<div class="tiles">{"".join(cards)}</div></section>')


def heatmap(rel: dict, name: str) -> str:
    """A generation's score by character pairing, as a color-coded table.
    Prefers per-cell AIVAT (`rel["gate"]["aivat"]["matchups"]`, with a right-hand `Overall` character column) when
    present; next prefers the 5x5 directed grid (`rel["gate"]["directed_matchups"]`); falls back to legacy unordered
    `rel["gate"]["matchups"]` for older generations."""
    if has_aivat_grid(rel):
        a_obj = rel["gate"]["aivat"]
        mus = {k: m for k, m in a_obj["matchups"].items()
               if isinstance(m, dict) and isinstance(m.get("mean"), (int, float))
               and not isinstance(m.get("mean"), bool) and math.isfinite(m["mean"])
               and isinstance(m.get("games"), int) and not isinstance(m.get("games"), bool) and m["games"] > 0}
        chars_map = a_obj.get("characters") if isinstance(a_obj.get("characters"), dict) else {}
        firsts = [c for c in CHARACTERS if any(k.partition(" vs ")[0] == c for k in mus)]
        seconds = [c for c in CHARACTERS if any(k.partition(" vs ")[2] == c for k in mus)]
        me = short(house(rel["generation"]))
        opp_g = rel.get("opponent_generation")
        opp = short(house(opp_g)) if opp_g is not None else "prev"
        thin_below = 8
        any_thin = False
        has_overall = any(isinstance(chars_map.get(c), dict) and isinstance(chars_map[c].get("mean"), (int, float))
                          for c in firsts)
        head = ("".join(f'<th scope="col">{esc(c)}</th>' for c in seconds)
                + ('<th scope="col">Overall</th>' if has_overall else ""))
        body = []
        for a in firsts:
            cells = []
            for b in seconds:
                m = mus.get(f"{a} vs {b}")
                if not m:
                    cells.append('<td class="hmc none"><span class="sr">not played</span></td>')
                    continue
                s, n = float(m["mean"]), int(m["games"])
                se = m.get("se")
                se_ok = isinstance(se, (int, float)) and not isinstance(se, bool) and math.isfinite(se) and se >= 0
                is_thin = n < thin_below
                any_thin = any_thin or is_thin
                k = min(40 if is_thin else 100, round(100 * abs(s - 0.5) / 0.3))
                se_txt = f" ± {100 * float(se):.1f}%" if se_ok else ""
                tip = f"{me} AIVAT {100 * s:.1f}%{se_txt}\n{me} as {a} vs {opp} as {b}\n{n} games"
                cls = f'hmc {"pos" if s >= 0.5 else "neg"}{" thin" if is_thin else ""}{" strong" if k >= 55 else ""}'
                cells.append(f'<td class="{cls}" style="--k:{k}%" tabindex="0" data-tip="{esc(tip)}">'
                             f'<b>{round(100 * s)}</b><small>{n}</small></td>')
            if has_overall:
                ov = chars_map.get(a)
                if (isinstance(ov, dict) and isinstance(ov.get("mean"), (int, float))
                        and not isinstance(ov.get("mean"), bool) and math.isfinite(ov["mean"])):
                    om = float(ov["mean"])
                    ose = ov.get("se")
                    op = ov.get("pairs")
                    ok_k = min(100, round(100 * abs(om - 0.5) / 0.3))
                    ose_txt = (f" ± {100 * float(ose):.1f}%"
                               if isinstance(ose, (int, float)) and not isinstance(ose, bool) and math.isfinite(ose) and ose >= 0
                               else "")
                    op_txt = f"{op} pairs" if isinstance(op, int) and not isinstance(op, bool) and op > 0 else ""
                    tip = f"{me} as {a} overall AIVAT {100 * om:.1f}%{ose_txt}" + (f"\n{op_txt}" if op_txt else "")
                    cls = f'hmc {"pos" if om >= 0.5 else "neg"}{" strong" if ok_k >= 55 else ""}'
                    sub = f"{op}p" if isinstance(op, int) and not isinstance(op, bool) and op > 0 else ""
                    cells.append(f'<td class="{cls}" style="--k:{ok_k}%" tabindex="0" data-tip="{esc(tip)}">'
                                 f'<b>{100 * om:.1f}</b><small>{sub}</small></td>')
                else:
                    cells.append('<td class="hmc none"><span class="sr">no overall</span></td>')
            body.append(f'<tr><th scope="row">{esc(a)}</th>{"".join(cells)}</tr>')
        corner = f'<span class="axes">{esc(me)} ↓ · {esc(opp)} →</span>'
        thin_key = f'<span class="thinkey"><i></i>under {thin_below} games</span>' if any_thin else ""
        au = aivat_uniform_mean(rel)
        u_key = (f'<span class="u25key">{"AIVAT uniform" if au[3] else "AIVAT overall"}: '
                 f'<b>{100 * au[0]:.1f}%</b></span>') if au is not None else ""
        legend = (f'<div class="hmlegend"><span>{esc(opp)} better</span><i class="ramp" aria-hidden="true"></i>'
                  f'<span>{esc(me)} better</span>{thin_key}{u_key}</div>')
        return (f'<div class="hm-wrap"><table class="hm" aria-label="{esc(name)}"><thead><tr><th>{corner}</th>{head}</tr>'
                f'</thead><tbody>{"".join(body)}</tbody></table>{legend}</div>')

    dm = rel["gate"].get("directed_matchups") or {}
    directed = bool(dm.get("matchups"))
    raw = dm.get("matchups") if directed else (rel["gate"].get("matchups") or {})
    mus = {k: m for k, m in raw.items() if m.get("score") is not None}
    if not mus:
        return ""
    cow = (not directed) and cowboy_gate(rel)
    firsts = [c for c in CHARACTERS if any(k.partition(" vs ")[0] == c for k in mus)]
    seconds = [c for c in CHARACTERS if any(k.partition(" vs ")[2] == c for k in mus)]
    me, opp = short(house(rel["generation"])), short(house(grid_opponent(rel)))
    thin_below = 8 if (directed and dm.get("source") == "uniform") else THIN
    any_thin = False
    head = "".join(f'<th scope="col">{"vs " if cow else ""}{esc(c)}</th>' for c in seconds)
    body = []
    for a in firsts:
        cells = []
        for b in seconds:
            m = mus.get(f"{a} vs {b}")
            if not m:
                cells.append('<td class="hmc none"><span class="sr">not played</span></td>')
                continue
            s, n = float(m["score"]), int(m.get("games") or 0)
            is_thin = n < thin_below
            any_thin = any_thin or is_thin
            k = min(40 if is_thin else 100, round(100 * abs(s - 0.5) / 0.3))  # few games: a paler cell
            lo, hi = (m.get("ci95") or [None, None])[:2]
            where = f"{me} as {a} vs {opp} as {b}" if (directed or cow) else f"P1 {a} vs P2 {b}, both bots on both sides"
            tip = (f"{me} scored {pct(s)}\n{where}\n{n} games"
                   + (f" · 95% {pct(lo)} to {pct(hi)}" if lo is not None else ""))
            cls = f'hmc {"pos" if s >= 0.5 else "neg"}{" thin" if is_thin else ""}{" strong" if k >= 55 else ""}'
            cells.append(f'<td class="{cls}" style="--k:{k}%" tabindex="0" data-tip="{esc(tip)}">'
                         f'<b>{round(100 * s)}</b><small>{n}</small></td>')
        body.append(f'<tr><th scope="row">{"as " if cow else ""}{esc(a)}</th>{"".join(cells)}</tr>')
    corner = (f'<span class="axes">{esc(me)} ↓ · {esc(opp)} →</span>' if directed else
              ("" if cow else '<span class="axes">P1 ↓ · P2 →</span>'))
    thin_key = f'<span class="thinkey"><i></i>under {thin_below} games</span>' if any_thin else ""
    u25 = uniform25_score(rel)
    u25_key = f'<span class="u25key">Uniform-25: <b>{pct(u25[0])}</b></span>' if u25 is not None else ""
    legend = (f'<div class="hmlegend"><span>{esc(opp)} better</span><i class="ramp" aria-hidden="true"></i>'
              f'<span>{esc(me)} better</span>{thin_key}{u25_key}</div>')
    return (f'<div class="hm-wrap"><table class="hm" aria-label="{esc(name)}"><thead><tr><th>{corner}</th>{head}</tr>'
            f'</thead><tbody>{"".join(body)}</tbody></table>{legend}</div>')


# --- charts ----------------------------------------------------------------------------------------------------
def _ticks(lo, hi, step):
    return [v for v in range(int(math.floor(lo / step) * step), int(math.ceil(hi / step) * step) + 1, step)]


def rating_chart(gens, point, ci, era_of, champ, w, h, compact) -> str:
    """Rating by generation: the line, its 95% band, the eras as shaded columns. Each point links to its page."""
    if not gens:
        return ""
    p = {g: point[house(g)] for g in gens}
    c = {g: ci[house(g)] for g in gens}
    pl, pr, pt, pb = (40, 14, 30, 30) if compact else (52, 64, 34, 36)
    lo = min(min(c[g][0] for g in gens), min(p.values())) - 40
    hi = max(max(c[g][1] for g in gens), max(p.values())) + 40
    step = 200 if hi - lo > 600 else 100
    ticks = _ticks(lo, hi, step)
    lo, hi = ticks[0], ticks[-1]
    xs = {g: pl + k * (w - pl - pr) / max(1, len(gens) - 1) for k, g in enumerate(gens)}
    y = lambda v: pt + (hi - v) / (hi - lo) * (h - pt - pb)  # noqa: E731
    out = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="HustleBot rating by generation, with 95% '
           f'intervals and eras">']
    eras, start = [], 0
    for k in range(1, len(gens) + 1):
        if k == len(gens) or era_of(gens[k]) != era_of(gens[start]):
            eras.append((gens[start], gens[k - 1], era_of(gens[start])))
            start = k
    half = (w - pl - pr) / max(1, len(gens) - 1) / 2
    for k, (a, b, e) in enumerate(eras):
        x0, x1 = max(pl - 6, xs[a] - half), min(w - pr + 6, xs[b] + half)
        room = x1 - x0 - 8
        name = "early" if e is None else (f'set {e.get("candidate_set")}' if compact else era_short(e))
        if e is not None and len(name) * 6.8 >= room:  # a short era: just its set
            name = f'set {e.get("candidate_set")}'
        fits = len(name) * (6.4 if compact else 6.8) < room
        out.append(f'<rect x="{x0:.1f}" y="{pt - 22}" width="{x1 - x0:.1f}" height="{h - pt - pb + 22}" '
                   f'class="band{k % 2}{" now" if k == len(eras) - 1 else ""}"/>'
                   + (f'<text x="{x0 + 7:.1f}" y="{pt - 8}" class="eralbl">{esc(name)}</text>' if fits else ""))
    for v in ticks:
        out.append(f'<line x1="{pl}" x2="{w - pr}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="{"zero" if v == 0 else "grid"}"/>'
                   f'<text x="{pl - 8}" y="{y(v) + 4:.1f}" class="yl">{v}</text>')
    band = " ".join(f"{xs[g]:.1f},{y(c[g][1]):.1f}" for g in gens) + " " + \
        " ".join(f"{xs[g]:.1f},{y(c[g][0]):.1f}" for g in reversed(gens))
    out.append(f'<polygon points="{band}" class="ciband"/>')
    out.append(f'<polyline points="{" ".join(f"{xs[g]:.1f},{y(p[g]):.1f}" for g in gens)}" class="line"/>')
    every = 1 if not compact or len(gens) <= 10 else 2
    for k, g in enumerate(gens):
        is_champ = house(g) == champ
        tip = f"HustleBot g{g}: {p[g]:.0f}\n95% {c[g][0]:.0f} to {c[g][1]:.0f}" + \
            (f"\n{era_short(era_of(g))}" if era_of(g) else "\nbefore the published releases")
        out.append(f'<circle cx="{xs[g]:.1f}" cy="{y(p[g]):.1f}" r="{6 if is_champ else 4}" '
                   f'class="dot{" champ" if is_champ else ""}"/>')
        if k % every == 0 or k == len(gens) - 1:
            out.append(f'<text x="{xs[g]:.1f}" y="{h - pb + 20}" class="xl{" on" if is_champ else ""}">{g}</text>')
        out.append(f'<a href="{L(f"/bots/g{g}/")}" aria-label="HustleBot g{g}, rating {p[g]:.0f}">'
                   f'<rect x="{xs[g] - half:.1f}" y="{pt}" width="{2 * half:.1f}" height="{h - pt - pb}" class="hit" '
                   f'data-tip="{esc(tip)}"/></a>')
    last = gens[-1]
    if not compact:
        out.append(f'<text x="{xs[last] + 12:.1f}" y="{y(p[last]) + 4:.1f}" class="endlbl">g{last} · {p[last]:.0f}</text>')
    out.append("</svg>")
    return "".join(out)


def margin_chart(rels, w, h, compact) -> str:
    """Each promotion test's score against the generation before, as a bar up from 50% with its 95% interval."""
    rs = [r for r in rels if r["gate"]["pooled"].get("score") is not None]
    if not rs:
        return ""
    pl, pr, pt, pb = (40, 14, 14, 30) if compact else (52, 64, 16, 36)
    top = max(max((r["gate"]["pooled"].get("ci95") or [0, r["gate"]["pooled"]["score"]])[1] for r in rs),
              max(r["gate"]["pooled"]["score"] for r in rs))
    hi = math.ceil(top * 10 + 0.2) / 10
    lo = 0.45
    y = lambda v: pt + (hi - v) / (hi - lo) * (h - pt - pb)  # noqa: E731
    step = (w - pl - pr) / max(1, len(rs) - 1)
    bw = min(26, step * 0.56)
    out = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Promotion test score by generation, '
           f'against the generation before">']
    v = 0.5
    while v <= hi + 1e-9:
        out.append(f'<line x1="{pl}" x2="{w - pr}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="{"zero" if abs(v - .5) < 1e-9 else "grid"}"/>'
                   f'<text x="{pl - 8}" y="{y(v) + 4:.1f}" class="yl">{round(v * 100)}%</text>')
        v += 0.1
    every = 1 if not compact or len(rs) <= 10 else 2
    for k, r in enumerate(rs):
        g = r["gate"]["pooled"]
        x = pl + k * step
        s = g["score"]
        y0, y1 = y(0.5), y(max(s, 0.5))
        rad = min(4, (y0 - y1) / 2)
        out.append(f'<path d="M{x - bw / 2:.1f},{y0:.1f} V{y1 + rad:.1f} Q{x - bw / 2:.1f},{y1:.1f} {x - bw / 2 + rad:.1f},'
                   f'{y1:.1f} H{x + bw / 2 - rad:.1f} Q{x + bw / 2:.1f},{y1:.1f} {x + bw / 2:.1f},{y1 + rad:.1f} V{y0:.1f} Z" '
                   f'class="bar{" last" if k == len(rs) - 1 else ""}"/>')
        ci = g.get("ci95")
        if ci:
            out.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{y(ci[0]):.1f}" y2="{y(ci[1]):.1f}" class="whisk"/>')
        if k % every == 0 or k == len(rs) - 1:
            out.append(f'<text x="{x:.1f}" y="{h - pb + 20}" class="xl">{r["generation"]}</text>')
        tip = (f"g{r['generation']} vs g{r.get('opponent_generation')}: {pct(s)}"
               + (f"\n95% {pct(ci[0])} to {pct(ci[1])}" if ci else "") + f"\n{g.get('games')} games · {mday(r.get('promoted_utc'))}")
        gpath = f"/bots/g{r['generation']}/"
        out.append(f'<a href="{L(gpath)}" aria-label="g{r["generation"]}: {pct(s)}">'
                   f'<rect x="{x - step / 2:.1f}" y="{pt}" width="{step:.1f}" height="{h - pt - pb}" class="hit" '
                   f'data-tip="{esc(tip)}"/></a>')
    out.append("</svg>")
    return "".join(out)


def dual(fn, *args, wide=(960, 340), small=(420, 300)) -> str:
    """A chart drawn twice: wide, and compact for phones (CSS shows one)."""
    a, b = fn(*args, *wide, False), fn(*args, *small, True)
    return f'<div class="chartwrap viz"><div class="chart-wide">{a}</div><div class="chart-small">{b}</div></div>' if a else ""


# --- the record book -------------------------------------------------------------------------------------------
def record_book(rels, vids, point) -> dict[str, list[dict]]:
    """{group: [{title, value, holder, detail, video}]}: superlatives across the published generations and replays."""
    fights, promos, training = [], [], []
    timed = [v for v in vids if turns_of(v)]
    if timed:
        v = max(timed, key=lambda v: (turns_of(v), -v["gen"]))
        fights.append({"title": "Longest game", "value": f"{turns_of(v)} turns", "holder": v["bots"][0], "video": v,
                       "detail": f"{SLOTS.get(v.get('slot'), '')} against {short(v['bots'][1])}"})
        quick = [v for v in timed if v.get("result") == "win" and v.get("turns")]
        if quick:
            v = min(quick, key=lambda v: (v["turns"], v["gen"]))
            mine, opp = sides(v)
            fights.append({"title": "Quickest knockout", "value": f"{v['turns']} turns", "holder": v["bots"][0],
                           "video": v, "detail": f"as {mine} vs {opp}, {moment(v).lower()}"})
    backs = [(int(m.group(1)), v) for v in vids for m in [re.search(r"from -(\d+) hp", v.get("why") or "")] if m]
    if backs:
        d, v = max(backs, key=lambda x: (x[0], -x[1]["gen"]))
        fights.append({"title": "Biggest comeback", "value": f"−{d:,} hp", "holder": v["bots"][0], "video": v,
                       "detail": f"down {d:,} of 1,500 hp and won, against {short(v['bots'][1])}"})
    flawless = [v for v in vids if v.get("result") == "win" and re.search(r"\+1500 hp", v.get("why") or "")]
    if flawless:
        v = flawless[-1]
        fights.append({"title": "Flawless wins on camera", "value": str(len(flawless)), "holder": v["bots"][0],
                       "video": v, "detail": f"won without losing a single hp; the latest is {short(v['bots'][0])}'s"})
    gated = [r for r in rels if r["gate"]["pooled"].get("score") is not None]
    if gated:
        r = max(gated, key=lambda r: r["gate"]["pooled"]["score"])
        promos.append({"title": "Most decisive promotion", "value": pct(r["gate"]["pooled"]["score"]),
                       "holder": house(r["generation"]),
                       "detail": f"against g{r['opponent_generation']} over {r['gate']['pooled']['games']} games"})
        r = min(gated, key=lambda r: r["gate"]["pooled"]["score"])
        promos.append({"title": "Closest promotion", "value": f'{100 * r["gate"]["pooled"]["score"]:.1f}%',
                       "holder": house(r["generation"]),
                       "detail": f"against g{r['opponent_generation']} over {r['gate']['pooled']['games']} games"})
        r = max(gated, key=lambda r: (r["gate"]["pooled"].get("games") or 0, r["generation"]))
        promos.append({"title": "Biggest promotion test", "value": f'{r["gate"]["pooled"]["games"]:,} games',
                       "holder": house(r["generation"]), "detail": f"against g{r['opponent_generation']}"})
    jumps = [(point[house(r["generation"])] - point[house(r["opponent_generation"])], r) for r in rels
             if r.get("opponent_generation") is not None and house(r["generation"]) in point
             and house(r["opponent_generation"]) in point]
    if jumps:
        d, r = max(jumps, key=lambda x: x[0])
        promos.append({"title": "Biggest rating jump", "value": signed(d), "holder": house(r["generation"]),
                       "detail": f"over g{r['opponent_generation']}"})
    if rels:
        r = max(rels, key=lambda r: r.get("games_trained") or 0)
        training.append({"title": "Most self-play behind one generation", "value": kcount(r.get("games_trained")),
                         "holder": house(r["generation"]), "detail": "games in its training window"})
    stamps = [(when(r.get("promoted_utc")), r) for r in rels if when(r.get("promoted_utc"))]
    gaps = [((b[0] - a[0]).total_seconds(), a[1], b[1]) for a, b in zip(stamps, stamps[1:])]
    if gaps:
        s, a, b = min(gaps, key=lambda x: x[0])
        training.append({"title": "Fastest promotion", "value": span_text(s), "holder": house(b["generation"]),
                         "detail": f"after g{a['generation']} was promoted"})
        s, a, b = max(gaps, key=lambda x: x[0])
        training.append({"title": "Longest reign", "value": span_text(s), "holder": house(a["generation"]),
                         "detail": f"the best until g{b['generation']} replaced it"})
    return {"On camera": fights, "Promotions": promos, "Training": training}


# --- the build -------------------------------------------------------------------------------------------------
def _json_or(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path is not None and path.exists() else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def search_k(search: str) -> int | None:
    """The shortlist size of a `top-K` search (the spec's name for it; `smart-K` was its name before Era 2 played)."""
    m = re.fullmatch(r"(?:top|smart)-(\d+)", search or "")
    return int(m.group(1)) if m else None


def search_parts(search: str) -> tuple[str, str]:
    """(short name, what it does) for the Arena spec's `search`, in a builder's words."""
    k = search_k(search)
    if k:
        return (f"Top-{k}", f"Your policy net picks your {k} best moves. The search weighs them against every reply, "
                f"scoring positions with your value net.")
    if search == "full":
        return ("Full search", "Every move on the menu, weighed against every reply by double-oracle search with "
                "toggle and aim refinement, scored by your value net.")
    if search == "matrix-do":
        return ("Double oracle", "Every move on the menu, weighed against every reply by double-oracle search, "
                "scored by your value net.")
    return (search or "?", "Every bot plays the same search with its own value net.")


def era_tag(aspec: dict) -> str:
    """The git tag of the spec's evaluation version (arena/README.md), "" for a spec without one."""
    v = (aspec or {}).get("evaluation")
    return f"arena-{v}" if isinstance(v, str) and re.fullmatch(r"\d+\.\d+\.\d+", v) else ""


def era_name(aspec: dict) -> str:
    """"Era 2" for the current spec: eras are counted by the spec changes that played rated games (ERA_STARTS)."""
    h = spec_hash(aspec) if aspec else ""
    return f"Era {list(ERA_STARTS).index(h) + 1}" if h in ERA_STARTS else "This era"


def era_facts(aspec: dict) -> list[tuple[str, str, str]]:
    """(label, value, one line) for the four rules an entry is rated under, from arena/spec.json."""
    sname, sdesc = search_parts(aspec.get("search", ""))
    chars = aspec.get("characters") or CHARACTERS
    k = search_k(aspec.get("search", ""))
    return [
        ("Search", sname, sdesc),
        ("Moves", f"Candidate set {aspec.get('candidate_set', '?')}",
         "Train both nets on this set." if k else "Train your value net on this set."),
        ("Matchups", f"All {len(chars) ** 2} pairings", "Every character pairing, from both seats."),
        ("Budget", "Same for every bot", "Fixed per move, not by time: a faster PC doesn't help."),
    ]


def era_format(aspec: dict, house_names: list[str]) -> str:
    """The Enter page's rules card: four rules at a glance, the fine print folded away."""
    if not aspec:
        return ""
    facts = "".join(f'<div class="fact"><span class="tname">{esc(k)}</span><b>{esc(v)}</b><p>{esc(d)}</p></div>'
                    for k, v, d in era_facts(aspec))
    k = search_k(aspec.get("search", ""))
    feats = [f for f in aspec.get("features", []) if isinstance(f, int)]
    opp = ", ".join(f"g{gen_of(h)}" if gen_of(h) is not None else h for h in house_names)
    start = ERA_STARTS.get(spec_hash(aspec))
    why = (f'<p class="keynote"><b>Train the policy net as carefully as the value net.</b> A move it leaves out of the '
           f'top {k} is never played.</p>') if k else \
          '<p class="keynote"><b>Every bot runs the same full search.</b> Your rating measures how well your value ' \
          'net judges positions.</p>'
    bot_line = (f'one <code>.npz</code> with both nets, 25 MB at most, arrays only: a value net on '
                f'features v{" or v".join(map(str, feats)) or "?"} and a policy net on v3.'
                if k else
                f'one <code>value.npz</code>, 25 MB at most, arrays only: a value net on '
                f'features v{" or v".join(map(str, feats)) or "?"}.')
    fine = (f'<details class="explain"><summary>The fine print</summary><div><ul>'
            + (f'<li><b>Opponents:</b> {esc(opp)} (the house bot) and every other entry.</li>' if opp else "")
            + f'<li><b>{"Bot file" if k else "Value net"}:</b> {bot_line} Nothing you send is run as '
            f'code.</li><li><b>Ratings:</b> a Bradley&ndash;Terry fit over every rated game of the era, with 95% '
            f'intervals.</li><li><b>Pinned:</b> '
            + (f'evaluation {esc(aspec["evaluation"])}, the code at git tag <a href="{REPO}/tree/{era_tag(aspec)}">'
               f'{era_tag(aspec)}</a>: ' if era_tag(aspec) else "")
            + f'the game build ({esc(str((aspec.get("game") or {}).get("version", "?")))}), the simulator build '
            f'({esc(str((aspec.get("engine") or {}).get("build_sha", "?"))[:7])}), the play code and the rules are fixed '
            f'in <a href="{REPO}/blob/main/arena/spec.json">arena/spec.json</a>{" since " + esc(start[0]) if start else ""}'
            f' (spec {spec_hash(aspec)}). New rules start a new era, announced at least 14 days ahead; ratings from '
            f'different versions are never compared.</li>'
            f'</ul></div></details>')
    return (f'<section class="format" id="format"><div class="sechead"><div><p class="eyebrow">{esc(era_name(aspec))} '
            f'rules</p><h2>How entries are rated</h2></div></div><div class="facts">{facts}</div>{why}{fine}</section>')


def era_strip(aspec: dict) -> str:
    """The Submit page's one-line reminder of the rules, linking to the full card."""
    if not aspec:
        return ""
    chips = "".join(f'<span class="chip"><i>{esc(k)}</i> {esc(v)}</span>' for k, v, _ in era_facts(aspec))
    return (f'<div class="erastrip"><span class="tname">Rated under {esc(era_name(aspec))}</span><div class="chips">{chips}'
            f'</div><a class="more" href="{L("/enter/#format")}">The rules →</a></div>')


SUBMIT_RULES = """
<h2>What you send</h2>
<p>One value net file, <code>value.npz</code>: arrays only, in yomibench's own format, trained on candidate set {cset}
with net features {feats}. It scores positions (who is winning, from one side's view), and the Arena runs the same
full search for every bot. The harness's training loop writes it directly (see the
<a href="@@L:/enter/training/@@">Training guide</a>). A net from another trainer must match that format exactly. Nothing
you send is ever run as code.</p>
<p>You can also include an optional <b>bot style</b> (<code>.style</code> from YOMI Hustle's custom style editor, or
<code>style.json</code>) so your bot wears its own colors, outline, hitspark and auras in rendered Arena replays — just
like HustleBot. Base-game styles only (no mod modifiers); personal creator/Steam metadata is stripped in your browser
before upload.</p>
<h2>Check it first</h2>
<p>The page checks the files as you add them. The full checks run after you submit, and you can run the same ones
yourself:</p>
<div class="codebox"><pre><code>python tools/validate_submission.py --value value.npz --name my-bot-1 [--style my.style]</code></pre></div>
<h2>Good to know</h2>
<ul>
<li>An entry is a pull request (your value net, plus optional notes and <code>style.json</code>) on the public <a href="https://huggingface.co/datasets/{ds}">{ds}</a> dataset, opened under
your Hugging Face account, so your net and style are public once you submit. The checker replies on it, and merges it when the
bot passes.</li>
<li>A name is taken once a bot enters with it. A new version needs a new name (<code>my-bot-2</code>).</li>
<li>Submit nets you trained or have the right to enter. No game files, and no data from other players' replays. Bots
never play online: the Arena runs on our machines.</li>
</ul>
"""


def _style_schema_json() -> str:
    """Export the exact style schema from src/yomibench/style.py so browser and server validation stay in sync."""
    p = HERE.parent / "src" / "yomibench" / "style.py"
    spec = importlib.util.spec_from_file_location("_yb_style_schema", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    schema = {
        "maxStyle": mod.MAX_STYLE_BYTES,
        "maxRaw": mod.MAX_RAW_STYLE_BYTES,
        "maxDepth": mod.MAX_VARIANT_DEPTH,
        "maxItems": mod.MAX_VARIANT_ITEMS,
        "maxStr": mod.MAX_VARIANT_STRING,
        "maxAuras": mod.MAX_AURAS,
        "colorKeys": list(mod.COLOR_KEYS),
        "topBoolKeys": list(mod.TOP_BOOL_KEYS),
        "topKeys": sorted(mod.TOP_KEYS),
        "stripOnImport": sorted(mod.STRIP_ON_IMPORT),
        "modKeys": list(mod.MOD_KEYS),
        "customHitsparkKeys": sorted(mod.CUSTOM_HITSPARK_KEYS),
        "hitsparkNames": sorted(mod.HITSPARK_NAMES),
        "customHitsparkSprites": sorted(mod.CUSTOM_HITSPARK_SPRITES),
        "pColor": sorted(mod.PARTICLE_COLOR_KEYS),
        "pEnums": {k: sorted(v) for k, v in mod.PARTICLE_ENUMS.items()},
        "pBool": sorted(mod.PARTICLE_BOOL_KEYS),
        "pInt": {k: list(v) for k, v in mod.PARTICLE_INT_BOUNDS.items()},
        "pFloat": {k: list(v) for k, v in mod.PARTICLE_FLOAT_BOUNDS.items()},
    }
    return json.dumps(schema, separators=(",", ":")).replace("<", "\\u003c")


def submit_page(cfg: dict, aspec: dict, house_names: list[str] = ()) -> str:
    """The Submit page: sign in with Hugging Face, add your value net, optional style, name the bot. Everything
    happens in the browser (SUBMIT_JS); the entry is a pull request under the player's account, checked by
    tools/hf_submissions.py."""
    ds = str(cfg.get("dataset", ""))
    feats = [f for f in aspec.get("features", []) if isinstance(f, int)]
    attrs = {"client-id": cfg.get("hf_client_id", ""), "dataset": ds,
             "scopes": cfg.get("scopes", "openid profile write-discussions"), "features": json.dumps(feats),
             "max": str(25 * 1024 * 1024)}
    data = " ".join(f'data-{k}="{esc(str(v))}"' for k, v in attrs.items())
    rules = SUBMIT_RULES.replace("{ds}", esc(ds)).replace("{cset}", esc(str(aspec.get("candidate_set", "?")))) \
        .replace("{feats}", esc(" or ".join(map(str, feats)) or "?"))
    step = lambda n, title, body: (f'<li class="step"><div class="stephead"><span class="num">{n}</span><h2>{title}</h2>'
                                   f'</div><div class="stepbody">{body}</div></li>')
    return (
        subnav(ENTER_NAV, "/submit/", "Enter a bot")
        + '<header class="pagehead"><p class="eyebrow">Enter a bot · last step</p><h1>Submit your bot</h1><p class="lead">'
        'Sign in with Hugging Face, drop in your value net (and an optional fighter style) and give it a name. The '
        'checks take a few minutes, and a bot that passes joins the rated games.</p></header>'
        + era_strip(aspec)
        + f'<p class="small">No value net yet? <a href="{L("/enter/")}">Build one first →</a></p>'
        f'<section id="hfsubmit" class="submitform" {data}><ol class="steps">'
        + step(1, "Sign in",
               '<button type="button" class="btn primary" data-act="signin">Sign in with Hugging Face</button>'
               '<p class="who" hidden><img alt="" width="28" height="28" data-avatar><span>Signed in as '
               '<b data-who></b></span><button type="button" class="linkbtn" data-act="signout">Sign out</button></p>'
               '<p class="hint" data-signin-hint>A free account is enough. The page asks only to open pull requests '
               'under your name: that\'s how an entry is filed.</p>')
        + step(2, "Add your value net",
               '<label class="drop" data-drop><input type="file" accept=".npz" data-files>'
               '<b>Drop your value net here</b><span>one value.npz file; click to choose</span></label>'
               '<ul class="slots"><li data-slot="value"><b>Value net</b><span>scores a position</span>'
               '<em data-state>not added</em></li></ul>')
        + step(3, 'Bot style <i class="dim">optional</i>',
               '<label class="drop" data-style-drop><input type="file" accept=".style,.json" data-style-file>'
               '<b>Drop a YOMI Hustle .style or style.json here</b>'
               '<span>colors, outline, auras &amp; custom hitsparks · click to choose</span></label>'
               '<p class="hint">Saved by the game in <code>%APPDATA%\\YourOnlyMoveIsHUSTLE\\custom\\</code> (Windows) '
               'or <code>~/.local/share/YourOnlyMoveIsHUSTLE/custom/</code> (Linux). Base-game styles only; creator '
               'name and Steam ID are stripped in your browser before upload.</p>'
               '<ul class="slots"><li data-slot="style"><div class="slothead"><b>Bot style</b>'
               '<span class="swatches" data-swatches></span>'
               '<button type="button" class="linkbtn" data-act="clear-style" hidden>Remove</button></div>'
               '<span>worn in rendered Arena replays</span>'
               '<em data-state>optional · default fighter look</em></li></ul>')
        + step(4, "Name it",
               '<label class="field"><span>Bot name</span><input type="text" data-name maxlength="40" autocomplete="off"'
               ' spellcheck="false" autocapitalize="off" placeholder="my-bot-1"></label>'
               '<p class="hint" data-name-msg>1&ndash;40 of a&ndash;z 0&ndash;9 . _ -, starting and ending with a letter '
               'or digit.</p><label class="field"><span>Notes <i class="dim">optional, shown on your bot\'s page</i>'
               '</span><textarea data-notes maxlength="500" rows="3" placeholder="trained 2 days on one PC"></textarea>'
               '</label>')
        + step(5, "Submit",
               '<p class="hint">Submitting makes your network, bot name, notes and optional style public under '
               'your Hugging Face account.</p>'
               '<button type="button" class="btn primary" data-act="submit" disabled>Submit</button>'
               '<p class="status" data-status role="status" aria-live="polite">Sign in to submit.</p>')
        + '</ol><section class="entries" data-entries-box hidden><h2>Your entries</h2><ul data-entries></ul></section>'
        '<noscript><p class="callout">This page needs JavaScript to sign in and upload.</p></noscript></section>'
        f'<details class="explain submitmore"><summary>What you send, and what happens next</summary>'
        f'<article class="doc submitrules">{rules}</article></details>'
        f'<script type="application/json" id="style-schema">{_style_schema_json()}</script>' + SUBMIT_JS)


# The Submit page's script. It runs only on that page and talks only to huggingface.co, with the player's own
# sign-in (PKCE, no secret): it reads the value net's metadata in the browser (a .npz is a zip of .npy arrays),
# then uploads value.npz as a pull request on the dataset, and lists the player's entries with the checker's replies.
SUBMIT_JS = r"""<script type="module">
import { oauthLoginUrl, oauthHandleRedirectIfPresent, uploadFiles } from "https://cdn.jsdelivr.net/npm/@huggingface/hub@2.17.10/+esm";
const root = document.getElementById("hfsubmit");
if (root && !root.dataset.ready) {
  root.dataset.ready = "1";
  const HUB = "https://huggingface.co", cfg = root.dataset, ds = cfg.dataset, MAX = +cfg.max;
  const FEATURES = JSON.parse(cfg.features || "[]"), KEY = "yomi-hf-signin";
  const NAME = /^[a-z0-9](?:[a-z0-9._-]{0,38}[a-z0-9])?$/;
  const RESERVED = /^(?:g|gen)[-_.]?\d+$|^(?:house|yomibench|random|matrix|matrix-do|policy)(?:[-_.].*)?$|^(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?$/;
  const HEX = /^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$/;
  const ST = JSON.parse(document.getElementById("style-schema").textContent);
  const $ = (s) => root.querySelector(s);
  let net = null, style = null;
  let auth = null, taken = new Set(), poll = null, busy = false;
  const here = () => location.origin + location.pathname;
  const mb = (n) => n < 1048576 ? Math.round(n / 1024) + " KB" : (n / 1048576).toFixed(1) + " MB";
  const store = { get() { try { return JSON.parse(sessionStorage.getItem(KEY)); } catch (_) { return null; } },
                  set(v) { try { v ? sessionStorage.setItem(KEY, JSON.stringify(v)) : sessionStorage.removeItem(KEY); } catch (_) {} } };
  const hub = async (path, opts = {}) => {
    const r = await fetch(HUB + path, { ...opts, headers: { ...(opts.headers || {}), ...(auth ? { Authorization: "Bearer " + auth.token } : {}) } });
    if (!r.ok) throw Object.assign(new Error("Hugging Face said " + r.status), { status: r.status });
    return r.json();
  };

  // --- .npz files in the browser: a .npz is a zip of .npy arrays; `meta` is a 0-d unicode array holding JSON ---
  async function readZip(file) {
    if (file.size > MAX) throw new Error("is " + mb(file.size) + "; the limit is " + mb(MAX));
    const buf = new Uint8Array(await file.arrayBuffer()), dv = new DataView(buf.buffer);
    const bad = () => new Error("isn't a .npz file");
    let eocd = -1;
    for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
    if (eocd < 0) throw bad();
    let count = dv.getUint16(eocd + 10, true), cd = dv.getUint32(eocd + 16, true);
    if ((cd === 0xffffffff || count === 0xffff) && eocd >= 20 && dv.getUint32(eocd - 20, true) === 0x07064b50) {
      const z = Number(dv.getBigUint64(eocd - 12, true));
      if (dv.getUint32(z, true) !== 0x06064b50) throw bad();
      count = Number(dv.getBigUint64(z + 32, true)); cd = Number(dv.getBigUint64(z + 48, true));
    }
    if (count > 513) throw new Error("holds more than 513 arrays");
    const entries = {};
    for (let n = 0, p = cd; n < count; n++) {
      if (p + 46 > buf.length || dv.getUint32(p, true) !== 0x02014b50) throw bad();
      let csize = dv.getUint32(p + 20, true), usize = dv.getUint32(p + 24, true), off = dv.getUint32(p + 42, true);
      const nlen = dv.getUint16(p + 28, true), elen = dv.getUint16(p + 30, true), clen = dv.getUint16(p + 32, true);
      const name = new TextDecoder().decode(buf.subarray(p + 46, p + 46 + nlen));
      for (let e = p + 46 + nlen; e + 4 <= p + 46 + nlen + elen; e += 4 + dv.getUint16(e + 2, true)) {
        if (dv.getUint16(e, true) !== 1) continue;
        let q = e + 4;
        if (usize === 0xffffffff) { usize = Number(dv.getBigUint64(q, true)); q += 8; }
        if (csize === 0xffffffff) { csize = Number(dv.getBigUint64(q, true)); q += 8; }
        if (off === 0xffffffff) off = Number(dv.getBigUint64(q, true));
      }
      if (!name.endsWith(".npy") || name.includes("/")) throw bad();
      entries[name] = { method: dv.getUint16(p + 10, true), csize, usize, off };
      p += 46 + nlen + elen + clen;
    }
    return { buf, dv, entries };
  }
  async function bytesOf(z, name) {
    const m = z.entries[name], dv = z.dv;
    if (dv.getUint32(m.off, true) !== 0x04034b50) throw new Error("isn't a .npz file");
    const start = m.off + 30 + dv.getUint16(m.off + 26, true) + dv.getUint16(m.off + 28, true);
    const raw = z.buf.subarray(start, start + m.csize);
    if (m.method === 0) return raw;
    if (m.method === 8) return new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer());
    throw new Error("uses a compression this page can't read");
  }
  async function metaOf(z, name) {
    if (!z.entries[name]) return null;
    if (z.entries[name].usize > 1 << 24) throw new Error("has metadata over 16 MB");
    const b = await bytesOf(z, name);
    if (b[0] !== 0x93 || String.fromCharCode(...b.subarray(1, 6)) !== "NUMPY") throw new Error("isn't a .npz file");
    const bv = new DataView(b.buffer, b.byteOffset, b.byteLength);
    const hs = b[6] === 1 ? 10 : 12, hl = b[6] === 1 ? bv.getUint16(8, true) : bv.getUint32(8, true);
    const u = String.fromCharCode(...b.subarray(hs, hs + hl)).match(/'descr':\s*'<U(\d+)'/);
    if (!u) throw new Error("has metadata that isn't text");
    let s = "";
    for (let i = 0, o = hs + hl; i < +u[1] && o + 4 <= b.length; i++, o += 4) { const c = bv.getUint32(o, true); if (!c) break; s += String.fromCodePoint(c); }
    let meta;
    try { meta = JSON.parse(s); } catch (_) { throw new Error("has metadata that isn't JSON"); }
    if (!meta || typeof meta !== "object") throw new Error("has metadata that isn't JSON");
    return meta;
  }
  const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
  const crc32 = (b) => { let c = 0xffffffff; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 0xff] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  function zipStored(files) {
    const enc = new TextEncoder(), parts = [], central = [];
    let off = 0;
    for (const [name, data] of files) {
      const n = enc.encode(name), crc = crc32(data), h = new DataView(new ArrayBuffer(30));
      h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(12, 33, true); h.setUint32(14, crc, true);
      h.setUint32(18, data.length, true); h.setUint32(22, data.length, true); h.setUint16(26, n.length, true);
      parts.push(new Uint8Array(h.buffer), n, data);
      const c = new DataView(new ArrayBuffer(46));
      c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(14, 33, true);
      c.setUint32(16, crc, true); c.setUint32(20, data.length, true); c.setUint32(24, data.length, true);
      c.setUint16(28, n.length, true); c.setUint32(42, off, true);
      central.push(new Uint8Array(c.buffer), n);
      off += 30 + n.length + data.length;
    }
    const size = central.reduce((s, x) => s + x.length, 0), e = new DataView(new ArrayBuffer(22));
    e.setUint32(0, 0x06054b50, true); e.setUint16(8, files.length, true); e.setUint16(10, files.length, true);
    e.setUint32(12, size, true); e.setUint32(16, off, true);
    return new Blob([...parts, ...central, new Uint8Array(e.buffer)], { type: "application/octet-stream" });
  }
  async function extractValue(z) {
    const files = [];
    for (const name of Object.keys(z.entries)) if (name.startsWith("value.")) files.push([name.slice(6), await bytesOf(z, name)]);
    return zipStored(files);
  }
  // Read a value.npz (or extract value.* from a yomibench-bot archive).
  async function classify(file) {
    const z = await readZip(file), top = await metaOf(z, "meta.npy");
    if (top && top.format === "yomibench-bot") {
      const v = await metaOf(z, "value.meta.npy");
      if (!v) throw new Error("is a bot file without a value net");
      return { meta: v, blob: await extractValue(z), extracted: true };
    }
    if (!top) throw new Error("has no metadata: save it with the yomibench harness");
    if ("policy_features" in top) throw new Error("is a policy net; the Arena needs a value net (value.npz)");
    return { meta: top, blob: file, extracted: false };
  }
  const featureProblem = (meta) => FEATURES.length && !FEATURES.includes(meta.features)
    ? "features version " + meta.features + "; the Arena plays " + FEATURES.join(" or ") : "";

  async function addFiles(list) {
    const f = list[list.length - 1];
    if (!f) return;
    try {
      const r = await classify(f), fp = featureProblem(r.meta);
      net = { blob: r.blob, ok: !fp,
              msg: f.name + (fp ? ": " + fp : (r.extracted ? " · value net extracted · " : " · ") + mb(r.blob.size)) };
    } catch (e) {
      net = { ok: false, msg: f.name + " " + e.message };
    }
    render();
  }

  // --- YOMI Hustle .style (Godot 3.x Variant binary) & style.json in the browser ---
  const _set = (a) => new Set(a || []);
  const ST_TOP = _set(ST.topKeys), ST_STRIP = _set(ST.stripOnImport), ST_MOD = _set(ST.modKeys);
  const ST_COL = _set(ST.colorKeys), ST_BOOL = _set(ST.topBoolKeys), ST_CH = _set(ST.customHitsparkKeys);
  const ST_HS = _set(ST.hitsparkNames), ST_CH_SPR = _set(ST.customHitsparkSprites);
  const ST_PC = _set(ST.pColor), ST_PB = _set(ST.pBool);
  const ST_PE = Object.fromEntries(Object.entries(ST.pEnums || {}).map(([k, v]) => [k, _set(v)]));
  const r6 = (x) => Math.round(x * 1e6) / 1e6;
  const clampByte = (c) => { if (!Number.isFinite(c)) throw new Error("has a non-finite color"); return Math.max(0, Math.min(255, Math.round(c * 255))); };
  const hex2 = (n) => n.toString(16).padStart(2, "0");
  function decodeGodotStyle(buf) {
    if (buf.length < 8) throw new Error("is too short to be a .style file");
    if (buf.length > ST.maxRaw) throw new Error("is larger than " + mb(ST.maxRaw));
    const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
    if (dv.getUint32(0, true) + 4 !== buf.length) throw new Error("isn't a valid Godot .style file");
    let pos = 4;
    const dec = new TextDecoder("utf-8", { fatal: true });
    const need = (n) => { if (pos + n > buf.length) throw new Error("is a truncated .style file"); };
    const u32 = () => { need(4); const v = dv.getUint32(pos, true); pos += 4; return v; };
    const i32 = () => { need(4); const v = dv.getInt32(pos, true); pos += 4; return v; };
    const i64 = () => { need(8); const v = dv.getBigInt64(pos, true); pos += 8; return Number(v); };
    const f32 = () => { need(4); const v = dv.getFloat32(pos, true); pos += 4; if (!Number.isFinite(v)) throw new Error("has a non-finite number"); return v; };
    const f64 = () => { need(8); const v = dv.getFloat64(pos, true); pos += 8; if (!Number.isFinite(v)) throw new Error("has a non-finite number"); return v; };
    function readVar(depth) {
      if (depth > ST.maxDepth) throw new Error("is nested too deeply");
      const h = u32(), base = h & 0xffff, flags = h >>> 16;
      if (base === 0) return null;
      if (base === 1) return u32() !== 0;
      if (base === 2) return (flags & 1) ? i64() : i32();
      if (base === 3) return r6((flags & 1) ? f64() : f32());
      if (base === 4) {
        const n = u32();
        if (n > ST.maxStr) throw new Error("has an oversized string");
        const pad = (n + 3) & ~3; need(pad);
        let s; try { s = dec.decode(buf.subarray(pos, pos + n)); } catch (_) { throw new Error("has invalid UTF-8 text"); }
        pos += pad; return s;
      }
      if (base === 5) return [r6(f32()), r6(f32())];
      if (base === 14) {
        const rr = clampByte(f32()), gg = clampByte(f32()), bb = clampByte(f32()), aa = clampByte(f32());
        return "#" + hex2(rr) + hex2(gg) + hex2(bb) + (aa >= 255 ? "" : hex2(aa));
      }
      if (base === 18) {
        const cnt = u32() & 0x7fffffff;
        if (cnt > ST.maxItems) throw new Error("has too many entries");
        const obj = Object.create(null);
        for (let i = 0; i < cnt; i++) {
          const k = readVar(depth + 1);
          if (typeof k !== "string") throw new Error("has a non-string key");
          obj[k] = readVar(depth + 1);
        }
        return obj;
      }
      if (base === 19) {
        const cnt = u32() & 0x7fffffff;
        if (cnt > ST.maxItems) throw new Error("has too many list items");
        const arr = [];
        for (let i = 0; i < cnt; i++) arr.push(readVar(depth + 1));
        return arr;
      }
      throw new Error("uses an unsupported Godot type (" + base + ")");
    }
    const out = readVar(0);
    if (pos !== buf.length) throw new Error("has unexpected trailing data");
    if (!out || typeof out !== "object" || Array.isArray(out)) throw new Error("doesn't hold a style dictionary");
    return out;
  }
  const isPlain = (v) => !!v && typeof v === "object" && !Array.isArray(v);
  const isNum = (v) => typeof v === "number" && Number.isFinite(v);
  function checkColor(v, p) { if (v === null) return null; if (typeof v !== "string" || !HEX.test(v)) throw new Error(p + " must be a #RRGGBB color"); return v.toLowerCase(); }
  function checkEnum(v, allowed, p, allowNull) { if (v === null && allowNull) return null; if (typeof v !== "string" || !allowed.has(v)) throw new Error(p + " is not a base-game option"); return v; }
  function checkBool(v, p) { if (typeof v !== "boolean") throw new Error(p + " must be true or false"); return v; }
  function checkParticle(raw, path) {
    if (raw === null) return null;
    if (!isPlain(raw)) throw new Error(path + " must be an object");
    const out = {};
    for (const k of Object.keys(raw).sort()) {
      const v = raw[k], kp = path + "." + k;
      if (ST_PC.has(k)) out[k] = checkColor(v, kp);
      else if (Object.prototype.hasOwnProperty.call(ST_PE, k)) out[k] = checkEnum(v, ST_PE[k], kp, false);
      else if (ST_PB.has(k)) out[k] = checkBool(v, kp);
      else if (k === "direction") {
        if (!Array.isArray(v) || v.length !== 2 || !v.every((x) => isNum(x) && x >= -10 && x <= 10)) throw new Error(kp + " must be [x, y] in [-10, 10]");
        out[k] = [r6(v[0]), r6(v[1])];
      } else if (Object.prototype.hasOwnProperty.call(ST.pInt, k)) {
        const [lo, hi] = ST.pInt[k];
        if (!isNum(v) || Math.trunc(v) !== v || v < lo || v > hi) throw new Error(kp + " must be a whole number in [" + lo + ", " + hi + "]");
        out[k] = Math.trunc(v);
      } else if (Object.prototype.hasOwnProperty.call(ST.pFloat, k)) {
        const [lo, hi] = ST.pFloat[k];
        if (!isNum(v) || v < lo || v > hi) throw new Error(kp + " must be in [" + lo + ", " + hi + "]");
        out[k] = r6(v);
      } else throw new Error("unknown particle key " + k);
    }
    return out;
  }
  function checkStyle(raw, fromBinary) {
    if (!isPlain(raw)) throw new Error("must be a style object");
    const src = Object.create(null);
    for (const k of Object.keys(raw)) {
      if (fromBinary && ST_STRIP.has(k)) continue;
      src[k] = raw[k];
    }
    for (const mk of ST.modKeys) {
      const mv = src[mk];
      if (mv && ((Array.isArray(mv) && mv.length) || (isPlain(mv) && Object.keys(mv).length) || (!Array.isArray(mv) && !isPlain(mv))))
        throw new Error("uses custom mod modifiers; only base-game styles are supported");
    }
    if (src.ivy_effect) throw new Error("ivy_effect is not allowed");
    if (src.creator || src.creator_id) throw new Error("remove creator / creator_id before submitting");
    const out = {};
    for (const k of Object.keys(src).sort()) {
      if (ST_MOD.has(k) || k === "ivy_effect") continue;
      if (!ST_TOP.has(k)) throw new Error("has unknown key " + k);
      const v = src[k];
      if (ST_COL.has(k)) out[k] = checkColor(v, k);
      else if (ST_BOOL.has(k)) out[k] = checkBool(v, k);
      else if (k === "hitspark") out[k] = checkEnum(v, ST_HS, k, true);
      else if (k === "custom_hitspark") {
        if (v === null) out[k] = null;
        else {
          if (!isPlain(v)) throw new Error("custom_hitspark must be an object");
          const ch = {};
          for (const ck of Object.keys(v).sort()) {
            if (!ST_CH.has(ck)) throw new Error("custom_hitspark has unknown key " + ck);
            if (ck === "sprite") ch[ck] = checkEnum(v[ck], ST_CH_SPR, "custom_hitspark.sprite", true);
            else if (ck === "particles" || ck === "particles_2") ch[ck] = checkParticle(v[ck], "custom_hitspark." + ck);
            else ch[ck] = checkBool(v[ck], "custom_hitspark." + ck);
          }
          out[k] = ch;
        }
      } else if (k === "aura_settings" || k === "aura_settings_2") out[k] = checkParticle(v, k);
      else if (k === "auras") {
        if (v === null) out[k] = null;
        else {
          if (!Array.isArray(v) || v.length > ST.maxAuras) throw new Error("auras can have at most " + ST.maxAuras + " slots");
          out[k] = v.map((it, idx) => {
            if (!isPlain(it) || Object.keys(it).some((ak) => ak !== "show" && ak !== "settings")) throw new Error("auras[" + idx + "] must hold only show and settings");
            const sl = {};
            if ("show" in it) sl.show = checkBool(it.show, "auras[" + idx + "].show");
            if ("settings" in it) sl.settings = checkParticle(it.settings, "auras[" + idx + "].settings");
            return sl;
          });
        }
      }
    }
    if (out.hitspark === "custom" && !isPlain(out.custom_hitspark)) throw new Error("hitspark is 'custom' but custom_hitspark is missing");
    const hasAura = Boolean((out.show_aura && out.aura_settings) || (out.show_aura_2 && out.aura_settings_2)
      || (Array.isArray(out.auras) && out.auras.some((a) => a && a.show && a.settings)));
    const colors = ST.colorKeys.map((k) => out[k]).filter(Boolean);
    if (!colors.length && !out.use_outline && !out.hitspark && !hasAura) throw new Error("has no active style settings");
    const jsonText = JSON.stringify(out) + "\n";
    const blob = new Blob([jsonText], { type: "application/json" });
    if (blob.size > ST.maxStyle) throw new Error("is larger than " + mb(ST.maxStyle));
    const hasCustomHs = Boolean(out.hitspark === "custom" && out.custom_hitspark);
    const tags = ["colors"];
    if (out.use_outline) tags.push("outline");
    if (hasAura) tags.push("aura");
    if (hasCustomHs) tags.push("custom hitspark");
    return { clean: out, blob, colors, tags };
  }
  async function addStyleFile(list) {
    const f = list[list.length - 1];
    if (!f) return;
    try {
      if (f.size > ST.maxRaw) throw new Error("is " + mb(f.size) + "; the limit is " + mb(ST.maxRaw));
      const rawBuf = new Uint8Array(await f.arrayBuffer());
      const buf = (rawBuf.length >= 3 && rawBuf[0] === 0xef && rawBuf[1] === 0xbb && rawBuf[2] === 0xbf) ? rawBuf.subarray(3) : rawBuf;
      let first = 0; while (first < buf.length && (buf[first] === 32 || buf[first] === 9 || buf[first] === 10 || buf[first] === 13)) first++;
      const isJson = buf[first] === 0x7b;
      let raw;
      if (isJson) {
        if (f.size > ST.maxStyle) throw new Error("is " + mb(f.size) + "; the limit is " + mb(ST.maxStyle));
        try { raw = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(buf)); } catch (_) { throw new Error("isn't valid UTF-8 JSON"); }
      } else {
        raw = decodeGodotStyle(rawBuf);
      }
      const r = checkStyle(raw, !isJson);
      style = { blob: r.blob, ok: true, colors: r.colors,
                msg: f.name + " · " + r.tags.join(" + ") + " · " + mb(r.blob.size) };
    } catch (e) {
      style = { ok: false, colors: [], msg: f.name + ": " + e.message };
    }
    render();
  }

  function nameProblem(n) {
    if (!n) return "";
    if (!NAME.test(n)) return "Use 1–40 of a–z 0–9 . _ -, starting and ending with a letter or digit.";
    if (RESERVED.test(n)) return "That name is reserved for house generations and built-in bots.";
    if (taken.has(n)) return "A bot already entered with that name. Try " + n + "-2.";
    return "";
  }

  function render() {
    const signed = !!auth;
    $("[data-act=signin]").hidden = signed; $(".who").hidden = !signed; $("[data-signin-hint]").hidden = signed;
    if (signed) { $("[data-who]").textContent = auth.user; const a = $("[data-avatar]"); if (auth.avatar) a.src = auth.avatar; else a.hidden = true; }
    const li = root.querySelector("[data-slot=value]");
    li.classList.toggle("ok", !!(net && net.ok)); li.classList.toggle("bad", !!(net && !net.ok));
    li.querySelector("[data-state]").textContent = net ? (net.ok ? "✓ " : "✗ ") + net.msg : "not added";
    const sli = root.querySelector("[data-slot=style]");
    if (sli) {
      sli.classList.toggle("ok", !!(style && style.ok)); sli.classList.toggle("bad", !!(style && !style.ok));
      sli.querySelector("[data-state]").textContent = style ? (style.ok ? "✓ " : "✗ ") + style.msg : "optional · default fighter look";
      $("[data-act=clear-style]").hidden = !style;
      const sw = $("[data-swatches]");
      sw.replaceChildren(...(style && style.ok ? style.colors.map((c) => {
        const s = document.createElement("span"); s.className = "swatch"; s.style.background = c; s.title = c; return s;
      }) : []));
    }
    const n = $("[data-name]").value.trim(), np = nameProblem(n), nm = $("[data-name-msg]");
    nm.classList.toggle("err", !!np);
    nm.textContent = np || "1–40 of a–z 0–9 . _ -, starting and ending with a letter or digit.";
    const missing = !signed ? "Sign in to submit." : !(net && net.ok)
      ? "Add your value net." : (style && !style.ok) ? "Fix or remove your bot style." : !n || np ? "Pick a name." : "";
    $("[data-act=submit]").disabled = !!missing || busy;
    if (!busy) setStatus(missing || ("Ready: this opens a pull request with your value net" + (style && style.ok ? " and style" : "") + " under your account."));
  }
  const setStatus = (t, cls = "") => { const s = $("[data-status]"); s.textContent = t; s.className = "status " + cls; };

  async function loadTaken() {
    try { taken = new Set((await hub(`/api/datasets/${ds}/tree/main/bots`)).filter((e) => e.type === "directory").map((e) => e.path.split("/")[1])); }
    catch (_) { taken = new Set(); }
    render();
  }

  async function loadEntries() {
    if (!auth) return;
    let list;
    try { list = (await hub(`/api/datasets/${ds}/discussions?author=${encodeURIComponent(auth.user)}&type=pull_request`)).discussions || []; }
    catch (e) { if (e.status === 401) signOut("Your sign-in ran out. Sign in again."); return; }
    const box = $("[data-entries-box]"), ul = $("[data-entries]");
    box.hidden = !list.length; ul.replaceChildren();
    for (const d of list.slice(0, 20)) {
      const li = document.createElement("li"), head = document.createElement("div"), tag = document.createElement("span");
      const a = document.createElement("a");
      a.href = `${HUB}/datasets/${ds}/discussions/${d.num}`; a.textContent = d.title.replace(/^Entry: /, ""); a.target = "_blank"; a.rel = "noopener";
      const st = { open: ["Checking…", "wait"], merged: ["Entered", "win"], closed: ["Checks failed", "loss"], draft: ["Draft", "wait"] }[d.status] || [d.status, ""];
      tag.className = "tag " + st[1]; tag.textContent = st[0];
      head.append(a, tag); li.append(head);
      if (d.status === "closed" || d.status === "merged") {
        try {
          const full = await hub(`/api/datasets/${ds}/discussions/${d.num}`);
          const c = (full.events || []).filter((e) => e.type === "comment" && e.author && e.author.name !== auth.user).pop();
          if (c && d.status === "closed") {
            const pre = document.createElement("pre");
            pre.textContent = c.data.latest.raw.replace(/<sub>.*?<\/sub>/s, "").replace(/\*\*/g, "").replace(/```(text)?/g, "").trim();
            li.append(pre);
          }
        } catch (_) {}
      }
      ul.append(li);
    }
    clearTimeout(poll);
    if (list.some((d) => d.status === "open")) poll = setTimeout(() => { loadEntries(); loadTaken(); }, 15000);
  }

  function signOut(msg) { auth = null; store.set(null); clearTimeout(poll); $("[data-entries-box]").hidden = true; render(); if (msg) setStatus(msg, "err"); }

  async function submit() {
    const name = $("[data-name]").value.trim(), notes = $("[data-notes]").value.trim();
    busy = true; render(); setStatus("Uploading your value net" + (style && style.ok ? " and style" : "") + "…");
    const files = [{ path: `bots/${name}/value.npz`, content: net.blob }];
    if (notes) files.push({ path: `bots/${name}/entry.json`, content: new Blob([JSON.stringify({ notes })], { type: "application/json" }) });
    if (style && style.ok) files.push({ path: `bots/${name}/style.json`, content: style.blob });
    try {
      await uploadFiles({ repo: { type: "dataset", name: ds }, accessToken: auth.token, isPullRequest: true,
                          commitTitle: "Entry: " + name, commitDescription: "Submitted from the yomibench site.", files });
      busy = false; net = null; style = null; $("[data-name]").value = ""; $("[data-notes]").value = ""; render();
      setStatus("Submitted. The checks usually take a few minutes; this page shows the result.", "okmsg");
      loadEntries();
    } catch (e) {
      busy = false; render();
      const s = e.statusCode || e.status;
      if (s === 401) signOut("Your sign-in ran out. Sign in again, then submit.");
      else setStatus("The upload didn't go through (" + (e.message || e) + "). Try again in a minute.", "err");
    }
  }

  root.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    if (b.dataset.act === "signin") {
      b.disabled = true;
      try { location.href = await oauthLoginUrl({ clientId: cfg.clientId, scopes: cfg.scopes, redirectUrl: here() }); }
      catch (err) { b.disabled = false; setStatus("Couldn't reach Hugging Face to sign in. Try again.", "err"); }
    } else if (b.dataset.act === "signout") signOut();
    else if (b.dataset.act === "clear-style") { style = null; render(); }
    else if (b.dataset.act === "submit" && !b.disabled) submit();
  });
  const drop = $("[data-drop]");
  $("[data-files]").addEventListener("change", (e) => { addFiles([...e.target.files]); e.target.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); addFiles([...e.dataTransfer.files]); });
  const sdrop = $("[data-style-drop]");
  if (sdrop) {
    $("[data-style-file]").addEventListener("change", (e) => { addStyleFile([...e.target.files]); e.target.value = ""; });
    sdrop.addEventListener("dragover", (e) => { e.preventDefault(); sdrop.classList.add("over"); });
    sdrop.addEventListener("dragleave", () => sdrop.classList.remove("over"));
    sdrop.addEventListener("drop", (e) => { e.preventDefault(); sdrop.classList.remove("over"); addStyleFile([...e.dataTransfer.files]); });
  }
  root.addEventListener("input", (e) => { if (e.target.matches("[data-name]")) render(); });

  (async () => {
    try {
      const r = await oauthHandleRedirectIfPresent();
      if (r) {
        store.set({ token: r.accessToken, expires: +new Date(r.accessTokenExpiresAt), user: r.userInfo.preferred_username, avatar: r.userInfo.picture });
        history.replaceState(null, "", here());
      }
    } catch (e) { setStatus("Sign-in didn't finish (" + (e.message || e) + "). Try again.", "err"); history.replaceState(null, "", here()); }
    const s = store.get();
    auth = s && s.expires > Date.now() + 60000 ? s : null;
    if (!auth) store.set(null);
    render(); loadTaken(); loadEntries();
  })();
}
</script>"""


def build(releases: Path, docs: Path, out: Path | None, arena: Path | None = None, site_url: str = "",
          spa: Path | None = None, spa_title: str = "yomibench", spa_head: str = "",
          submit_open: bool | None = None, *, electric: bool = False) -> dict[str, tuple[str, str, str]]:
    """Writes the site to `out` (pretty URLs) and/or the one-file preview to `spa`; returns the routes."""
    rels = sorted((json.loads(p.read_text(encoding="utf-8")) for p in releases.glob("gen-*.json")),
                  key=lambda r: r["generation"])
    arena_manifests = []
    for p in sorted(releases.glob("arena-*.json")):
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"warning: skipping malformed Arena replay manifest {p.name}: {exc}", file=sys.stderr)
            continue
        if isinstance(obj, dict) and isinstance(obj.get("videos"), list):
            arena_manifests.append(obj)
        else:
            print(f"warning: skipping Arena replay manifest {p.name} (missing 'videos' list)", file=sys.stderr)
    entered, rows, aspec = load_arena(arena)
    if out is not None and out.exists():
        shutil.rmtree(out)
    dirs = [d / "media" for d in (out, spa.parent if spa else None) if d is not None]
    for media in dirs:
        media.mkdir(parents=True, exist_ok=True)
        for src_vids in [r["videos"] for r in rels] + [m["videos"] for m in arena_manifests]:
            for v in src_vids:
                if not isinstance(v, dict):
                    continue
                fname = _safe_media_file(v.get("file"))
                if not fname:
                    continue
                for name in (fname, Path(fname).with_suffix(".jpg").name):
                    if (releases / name).exists() and not (media / name).exists():
                        shutil.copyfile(releases / name, media / name)
    media = dirs[0]
    # HustleBot's own ratings (the house ladder, its pages, the hero) come from its promotion tests alone, on one scale
    # with the first published generation at 0. The Arena ladder fits this era's rated games on their own (below), anchored to that scale, so
    # an Arena result never moves a house rating and every generation keeps its page however many Arena games exist.
    point, ci = ratings(rels)
    res = [m[:4] for m in results(rels, raw=True)]
    vids = games(rels, media)
    arena_vids = arena_games(arena_manifests, media)
    all_vids = vids + arena_vids
    by_gen = {house(r["generation"]): r for r in rels}
    owners = {b["name"]: b.get("owner", "") for b in entered}
    board = sorted(point, key=lambda b: -point[b])
    played = {b: sum(n for i, j, _, n in res if b in (i, j)) for b in board}
    scored = {b: sum((s if i == b else 1 - s) * n for i, j, s, n in res if b in (i, j)) for b in board}
    scale = (min(ci[b][0] for b in board), max(ci[b][1] for b in board)) if board else (0, 1)
    cur = rels[-1] if rels else None
    cur_era = json.dumps(cur["era"], sort_keys=True) if cur else None
    base_bot = house(rels[0]["generation"]) if rels else None
    champ = board[0] if board else None
    # Public starter weights stop at gen-20; gen-21 and newer keep their weights private.
    weights_lag = {house(r["generation"]) for r in rels if r["generation"] > PUBLIC_WEIGHTS_MAX_GEN}
    has_play = PLAY_PUBLIC and (docs / "PLAYING.md").exists()
    routes: dict[str, tuple[str, str, str]] = {}  # path -> (title, section, body)
    redirects: dict[str, str] = {"/arena/": "/"}  # path -> the route it moved to

    def in_cur_era(b):
        return not is_house(b) or (b in by_gen and json.dumps(by_gen[b]["era"], sort_keys=True) == cur_era)

    def delta(b):
        r = by_gen.get(b)
        if not r or r.get("opponent_generation") is None:
            return None
        o = house(r["opponent_generation"])
        return point[b] - point[o] if b in point and o in point else None

    chars = character_results(rows, rels)
    char_rt = {c: character_ratings(chars.get(c, []), point) for c in CHARACTERS}

    # Arena (home) ------------------------------------------------------------------------------------------------
    best, why = showcase_match(board, vids)
    hero = ""
    if champ:
        cr = by_gen.get(champ)
        if cr:
            facts = [tile(f"{point[champ]:.0f}", "Rating", "from promotion tests"),
                     promotion_tile(cr)]
            champ_games = _pos_int(cr.get("cumulative_games"))
            lead = (f'Learned from {big_count(champ_games) if champ_games else kcount(cr.get("games_trained"))} '
                    f'games against itself. Best since {esc(day(cr.get("promoted_utc")))}.')
        else:
            facts = [tile(f"{point[champ]:.0f}", "Rating", ci_text(champ, ci, base_bot)),
                     tile(str(played[champ]), "Games"),
                     tile(pct(scored[champ] / played[champ] if played[champ] else None), "Score", "share of points")]
            lead = f'An Arena entry by {esc(owners.get(champ) or "—")}.'
        btns = [f'<a class="btn primary" href="{L(bot_route(champ) + "#in-action")}">{PLAY_ICON}Watch '
                f'{esc(short(champ))} play</a>'] if any(v["bots"][0] == champ and v.get("group") == "featured"
                                                        for v in vids) else []  # its page's #in-action section
        if has_play and is_house(champ):
            btns.append(f'<a class="btn ghost" href="{L("/play/")}">Play against HustleBot</a>')
        vid = ""
        if best:
            a = best["bots"][0]
            chips = [x for x in (best.get("matchup"), f"{turns_of(best)} turns" if turns_of(best) else "",
                                 clock(best.get("seconds")), f'{(best.get("result") or "").title()} for {short(a)}') if x]
            poster = f' poster="{M(best["poster"])}"' if best.get("poster") else ""
            vid = (f'<figure class="herovid"><div class="screen"><video data-autoplay muted loop playsinline controls '
                   f'preload="metadata"{poster} src="{M(best["file"])}"></video></div><figcaption>'
                   f'<p class="eyebrow">Showcase match</p><p class="vsline">{seat_line(best, bold=False, small=True)}'
                   f'</p><div class="chips">{"".join(f"<span class=chip>{esc(x)}</span>" for x in chips)}</div>'
                   f'</figcaption></figure>')
        hero = (f'<section class="hero{"" if vid else " novid"}"><div class="herotext"><p class="kicker">{CROWN}'
                f'Current best HustleBot · the house bot</p><h2 class="champname"><a href="{L(bot_route(champ))}">'
                + (f'HustleBot <span>g{gen_of(champ)}</span>' if is_house(champ) else esc(champ))
                + f'</a></h2><p class="lead">{lead}</p><div class="tiles hero-tiles">{"".join(facts)}</div>'
                f'<div class="btns">{"".join(btns)}</div></div>{vid}</section>')

    # the house ladder (on the HustleBot page): one table; "This era" hides the earlier eras' rows (CSS), "All time" shows them
    lab_board = [b for b in board if is_house(b)]
    # promotion history: one block per settings era, newest era first, ranked within each
    key = lambda b: json.dumps(by_gen[b]["era"], sort_keys=True) if b in by_gen else "before"  # noqa: E731
    order = [json.dumps(r["era"], sort_keys=True) for r in reversed(rels)] + ["before"]
    eras = sorted({key(b) for b in lab_board}, key=lambda e: order.index(e) if e in order else len(order))
    groups = [(e, [b for b in lab_board if key(b) == e]) for e in eras]
    trs = []
    for era_key, members in groups:
        now = era_key in (None, "entries", cur_era)
        if era_key is not None:
            name = ("Before the published releases" if era_key == "before" else "Arena entries" if era_key == "entries"
                    else ("Current era: " if era_key == cur_era else "Earlier era: ") + era_label(json.loads(era_key)))
            trs.append(f'<tr class="erarow{"" if now else " old"}"><td colspan="6">{esc(name)}</td></tr>')
        for k, b in enumerate(members, 1):
            tag = ('<span class="era">house bot, weights not public</span>' if b in weights_lag else
                   '<span class="era">house bot</span>') if is_house(b) else \
                f'<span class="era">by {esc(owners.get(b) or "—")}</span>'
            d = delta(b)
            cls = " ".join(x for x in ("top1" if k == 1 else "", "old" if not now else "", "champ" if b == champ else "") if x)
            cls_attr = f' class="{cls}"' if cls else ""
            trs.append(f'<tr{cls_attr}><td class="rank">{k}</td>'
                       f'<th scope="row"><a class="botname" href="{L(bot_route(b))}">'
                       f'{badge(b, in_cur_era(b), b == champ)}<span class="bn"><span class="full">{esc(label(b))}</span>'
                       f'<span class="shortn">{esc(short(b))}</span>{tag}</span></a></th>'
                       f'<td class="num rating"><b>{point[b]:.0f}</b><span class="ci">{ci_text(b, ci, base_bot)}</span>'
                       f'</td><td class="cicol">{cibar(ci[b][0], ci[b][1], point[b], scale)}</td>'
                       f'<td class="num hide-s delta">{"" if d is None else signed(d)}</td>'
                       f'<td class="num hide-s">{played[b]:,}</td></tr>')
    multi_era = len(groups) > 1
    ladder_tabs = ('<div class="seg" role="group" aria-label="Which bots"><input type="radio" name="lad" id="lad-now" '
                   'checked><label for="lad-now">This era</label><input type="radio" name="lad" id="lad-all">'
                   '<label for="lad-all">All time</label></div>') if multi_era else ""
    base_line = ""
    bl = baselines(rels)
    if bl:
        base_line = '<p class="baselines"><span class="tname">Baselines</span>' + "".join(
            f'<span><b>{esc(name)}</b>: scored {pct(1 - sum(s * n for _, s, n in xs) / sum(n for _, _, n in xs))} '
            f'in {sum(n for _, _, n in xs)} games against '
            + ", ".join(f"g{g}" for g, _, _ in xs) + "</span>" for name, xs in bl.items()) + "</p>"
    board_eyebrow, board_title = "The house ladder", "Every generation, rated"
    board_lead = ("Rated from HustleBot's own promotion tests, which weight the characters the way training does "
                  "(mostly Cowboy). These are not Arena ratings: Arena rated matches play all 5 characters "
                  "uniformly, seat-swapped.")
    note = ("Ratings use the overall AIVAT-adjusted score (adjusting for luck in the sampled games) when available "
            "(g26 onward) and the raw score otherwise. "
            "The bootstrap uses the reported standard error for AIVAT matches. "
            f"{gate_history(rels)} Compare ratings within an era.")
    house_ladder = (f'<section class="ladder" id="ladder"><div class="sechead"><div><p class="eyebrow">{board_eyebrow}</p>'
              f'<h2>{board_title}</h2></div>{ladder_tabs}</div><p class="small note">{esc(board_lead)}</p>'
              f'<div class="tablewrap"><table class="board"><thead><tr><th class="rank">#</th>'
              f'<th>Bot</th><th class="num">Rating</th><th class="cicol"><span class="sr">95% interval</span></th>'
              f'<th class="num hide-s" title="Rating gained over the generation it beat">Gain</th>'
              f'<th class="num hide-s">Games</th></tr></thead><tbody>{"".join(trs)}</tbody></table></div>'
              f'{base_line}<details class="explain"><summary>How the ratings work</summary><div><p>Bradley–Terry '
              f'ratings on an Elo-like scale, with g{rels[0]["generation"] if rels else "?"} (the first published '
              f'generation) at 0 and a 95% interval from a bootstrap. Gain is the rating a generation added over the one '
              f'it beat. {esc(note)}</p><p>Rated games run on our private simulator of the game, checked against the '
              f'real game; every video on this site is the game replayed in the real game.</p></div>'
              f'</details></section>')

    champ_vids = [v for v in vids if v["bots"][0] == champ and v.get("group") == "featured"]
    latest = (f'<section><div class="sechead"><div><p class="eyebrow">Replays</p><h2>{esc(short(champ))} in action</h2>'
              f'</div><a class="more" href="{L("/replays/")}">All {len(all_vids)} replays →</a></div>'
              f'{replay_grid(champ_vids, show_gen=False)}</section>') if champ_vids else ""
    arena_feat = pick_home_arena_replays([v for v in arena_vids if v.get("group") == "featured"] or arena_vids, limit=4)
    arena_replays_sec = (
        f'<section><div class="sechead"><div><p class="eyebrow">Arena replays</p><h2>Arena matches in action</h2>'
        f'</div><a class="more" href="{L("/replays/")}">All {len(all_vids)} replays →</a></div>'
        f'{replay_grid(arena_feat, show_gen=False)}</section>'
    ) if arena_feat else ""
    cum_vals = [c for r in rels if (c := _pos_int(r.get("cumulative_games"))) is not None]
    all_cum = bool(rels) and len(cum_vals) == len(rels)
    total_trained = max(cum_vals) if cum_vals else sum(r.get("games_trained") or 0 for r in rels)
    total_test = sum(int(r["gate"]["pooled"].get("games") or 0) for r in rels)
    sub_cfg = _json_or(arena / "submit.json" if arena is not None else None)
    sub_open_now = bool(submit_open if submit_open is not None else sub_cfg.get("open"))
    house_names = list(json.loads((arena / "house.json").read_text(encoding="utf-8"))) \
        if arena is not None and (arena / "house.json").exists() else []
    era = era_name(aspec) if aspec else "This era"
    CTA["label"], CTA["open"] = ("Enter a bot" if sub_open_now else "Build a bot"), sub_open_now
    era_start = ERA_STARTS.get(spec_hash(aspec)) if aspec else None

    # this era's Arena ladder: its own rated games only, on the house ladder's scale (its oldest house generation keeps
    # its house rating), so the numbers read alongside the HustleBot page's
    era_players = list(dict.fromkeys(house_names + [e["name"] for e in entered]))
    era_matches = results([], rows)
    era_res = [m[:4] for m in era_matches]
    apt, aci = {}, {}
    if era_res:
        era_rated = {b for i, j, _, _ in era_res for b in (i, j)}
        anchor = min((h for h in house_names if gen_of(h) is not None and h in era_rated), key=gen_of, default="")
        if not anchor:
            anchor = min((h for h in era_rated if gen_of(h) is not None), key=gen_of, default="")
        apt, aci = _fit(era_matches, anchor)
        off = point.get(anchor, 0.0) if anchor in apt else 0.0
        apt = {b: v + off for b, v in apt.items()}
        aci = {b: (lo + off, hi + off) for b, (lo, hi) in aci.items()}
        era_players += [b for b in apt if b not in era_players]
    era_games = {b: sum(n for i, j, _, n in era_res if b in (i, j)) for b in era_players}
    era_won = {b: sum((s if i == b else 1 - s) * n for i, j, s, n in era_res if b in (i, j)) for b in era_players}
    ranked = sorted((b for b in era_players if b in apt), key=lambda b: -apt[b]) + [b for b in era_players if b not in apt]
    ascale = (min(lo for lo, _ in aci.values()), max(hi for _, hi in aci.values())) if aci else (0, 1)
    lad = []
    for k, b in enumerate(ranked, 1):
        rated = b in apt
        who = (("house bot · weights not public" if b in weights_lag else "house bot · weights public") if is_house(b)
               else f'by {owners.get(b) or "—"}')
        inner = (f'{badge(b, True, False)}<span class="bn"><span class="full">{esc(label(b))}</span>'
                 f'<span class="shortn">{esc(short(b))}</span><span class="era">{esc(who)}</span></span>')
        name = f'<a class="botname" href="{L(bot_route(b))}">{inner}</a>'  # every bot on it has a page
        lad.append(f'<tr{" class=top1" if k == 1 and rated else ""}><td class="rank">{k if rated else "–"}</td>'
                   f'<th scope="row">{name}</th>'
                   + (f'<td class="num rating"><b>{apt[b]:.0f}</b><span class="ci">{aci[b][0]:.0f} to {aci[b][1]:.0f}'
                      f'</span></td><td class="cicol">{cibar(aci[b][0], aci[b][1], apt[b], ascale)}</td>' if rated else
                      '<td class="num rating"><span class="dim">no games yet</span></td><td class="cicol"></td>')
                   + f'<td class="num hide-s">{pct(era_won[b] / era_games[b]) if era_games.get(b) else "—"}</td>'
                   f'<td class="num hide-s">{era_games.get(b, 0):,}</td></tr>')
    n_games = sum(n for _, _, _, n in era_res)
    n_entries = len(entered)
    state = (f'v{aspec["evaluation"]} · ' if era_tag(aspec) else "") + \
        (f'Open since {era_start[0]}' if era_start and sub_open_now else "Open" if sub_open_now
         else "Submissions closed") + (f' · {n_entries} entr{"y" if n_entries == 1 else "ies"} · '
                                           f'{n_games:,} rated game{"" if n_games == 1 else "s"}')
    seat = (f'<a class="openseat" href="{L("/enter/")}"><span class="gb ghost" aria-hidden="true">+</span><span><b>Your bot '
            f'here</b><span class="small">{"Be the first entry." if not n_entries else "Train a value net on your PC and enter."}'
            f'</span></span><span class="go">Enter a bot →</span></a>'
            if sub_open_now else "")
    arena_ladder = (
        f'<section class="ladder arenaladder" id="ladder"><div class="sechead"><div><p class="eyebrow">Leaderboard · '
        f'{esc(era)}</p><h2>The Arena ladder</h2></div>'
        + (f'<a class="more" href="{L("/enter/#format")}">How entries are rated →</a>' if aspec else "")
        + f'</div><div class="ladmeta"><span class="pill{"" if sub_open_now else " closed"}">{esc(state)}</span>'
        f'</div><div class="tablewrap"><table class="board"><thead><tr><th class="rank">#</th><th>Bot</th>'
        f'<th class="num">Rating</th><th class="cicol"><span class="sr">95% interval</span></th>'
        f'<th class="num hide-s">Score</th><th class="num hide-s">Games</th></tr></thead><tbody>{"".join(lad)}</tbody>'
        f'</table></div>{seat}</section>')

    intro = ("Bots play <i>Your Only Move Is HUSTLE</i> head to head, all under the same rules. "
             + (f"{esc(era)} is open: train one on your PC and enter it." if sub_open_now else
                "Submissions are closed right now."))
    head_btns = (f'<a class="btn primary" href="{L("/enter/")}">Enter a bot</a>' if sub_open_now else
                 f'<a class="btn primary" href="{L("/enter/")}">Build a bot</a>') + \
        f'<a class="btn ghost" href="{L("/replays/")}">{PLAY_ICON}Watch replays</a>'
    cta_cards = (
        '<section class="cards two cta">'
        + (f'<a class="card" href="{L("/play/")}">{ICONS["mod"]}<b>Play HustleBot</b><span>Take on the house bot in '
           f'the real game with the HustleBot Workshop mod.</span></a>' if has_play else
           f'<a class="card" href="{L("/hustlebot/records/")}">{ICONS["trophy"]}<b>The record book</b><span>The longest '
           f'games, the quickest knockouts, the narrowest promotions.</span></a>')
        + f'<a class="card" href="{L("/hustlebot/")}">{ICONS["chart"]}<b>HustleBot\'s journey</b><span>Every generation, '
        f'its rating and the test that promoted it.</span></a></section>')
    arena_h2h = arena_h2h_matrix(ranked, era_res)
    body = (f'<header class="pagehead arenahead"><div class="headrow"><div class="headtext"><p class="eyebrow">Your Only '
            f'Move Is HUSTLE · bot arena</p><h1>The Arena</h1><p class="lead">{intro}</p></div>'
            f'<div class="btns">{head_btns}</div></div></header>'
            f'{hero}{arena_ladder}{arena_h2h}{arena_replays_sec}{latest}{cta_cards}')
    routes["/"] = ("Arena", "arena", body)

    # a page per bot: for a house generation, its showcase too ---------------------------------------------------
    gens_sorted = [r["generation"] for r in rels]
    bot_pages = set(board) | set(era_players)
    for b in board + [b for b in era_players if b not in point]:
        opp: dict[tuple[str, bool], list[float]] = {}
        for i, j, s, n in (res if b in point else era_res):
            if b in (i, j):
                o, sc = (j, s) if i == b else (i, 1 - s)
                t = opp.setdefault((o, b not in point), [0.0, 0])
                t[0] += sc * n
                t[1] += n
        if b in point:
            for i, j, s, n in era_res:
                if b in (i, j):
                    o, sc = (j, s) if i == b else (i, 1 - s)
                    t = opp.setdefault((o, True), [0.0, 0])
                    t[0] += sc * n
                    t[1] += n
        opp_rows = "".join(
            f'<tr><th scope="row">{bot_link(o)}'
            + (' <span class="era">Arena</span>' if (is_ar and b in point) else "")
            + f'</th><td class="num">{pct(w / n)}</td>'
            f'<td class="metercol">{meter(w / n)}</td><td class="num">{int(n)}</td></tr>'
            for (o, is_ar), (w, n) in sorted(opp.items(), key=lambda kv: (kv[0][1], -point.get(kv[0][0], apt.get(kv[0][0], 0))))
        )
        r = by_gen.get(b)
        own = [v for v in all_vids if v["bots"][0] == b and not v.get("arena")]
        feat = [v for v in own if v.get("group") == "featured"]
        cast = [v for v in own if v.get("group") == "cast"]
        rest = [v for v in own if v.get("group") not in ("featured", "cast")]
        arena_vids_for_b = [v for v in all_vids if v.get("arena") and b in v["bots"]]
        seen = [v for v in all_vids if not v.get("arena") and v["bots"][1] == b]
        entry = next((e for e in entered if e["name"] == b), None)
        facts = []
        if r:
            facts = [f'Promoted {day(r.get("promoted_utc"))}', era_label(r["era"]),
                     f'model {(r.get("model_sha256") or "")[:12]}']
        elif entry:
            facts = [f'by {entry.get("owner", "")}', f'entered {day(entry.get("entered_utc"))}']
        elif is_house(b):
            facts = ["An early generation without a release of its own, rated from its results against later ones"]
        arena_mu, arena_mu_by_opp = arena_matchups_by_opp(rows, b)
        mine = [(c, char_rt[c][b]) for c in CHARACTERS if b in char_rt[c] and char_rt[c][b][3] >= CHAR_TILE_GAMES]
        by_char = ("".join(tile(f"{th:.0f}", f"as {c}", f"{lo:.0f} to {hi:.0f} · {n} games"
                                + (" · provisional" if prov else "")) for c, (th, lo, hi, n, prov) in mine))
        notes = f'<p class="lead">{esc(entry["notes"])}</p>' if entry and entry.get("notes") else ""
        links = ((f' · <a href="{REPO}/releases/tag/gen-{r["generation"]}">release</a> · house bot, weights not public'
                  if b in weights_lag else
                  f' · <a href="{REPO}/releases/tag/gen-{r["generation"]}">release and weights</a>') if r else "")
        tiles = (tile(f"{point[b]:.0f}", "House rating", ci_text(b, ci, base_bot), True)
                 + tile(f"#{board.index(b) + 1}", "House rank", f"of {len(board)}")) if b in point else ""
        tiles += (tile(f"{apt[b]:.0f}", "Arena rating", f"{aci[b][0]:.0f} to {aci[b][1]:.0f} · {era}", b not in point)
                  if b in apt else tile("—", "Arena rating", "no rated games yet", True) if b not in point else "")
        if r:
            cg = _pos_int(r.get("cumulative_games"))
            if cg is not None:
                sub = f"{kcount(r.get('games_trained'))} in its training window" if r.get("games_trained") else "cumulative"
                tiles += promotion_tile(r) + tile(big_count(cg), "Self-play games", sub)
            else:
                tiles += promotion_tile(r) + tile(kcount(r.get("games_trained")), "Self-play games", "in its training window")
        elif b in point:
            tiles += tile(f"{played[b]:,}", "Games") + \
                tile(pct(scored[b] / played[b] if played[b] else None), "Score", "share of points")
        else:
            tiles += tile(f"{era_games.get(b, 0):,}", "Arena games", era) + \
                tile(pct(era_won[b] / era_games[b] if era_games.get(b) else None), "Score", "share of points")
        g_n = gen_of(b)
        step = ""
        if r and g_n in gens_sorted:
            k = gens_sorted.index(g_n)
            prev_g = gens_sorted[k - 1] if k else None
            next_g = gens_sorted[k + 1] if k + 1 < len(gens_sorted) else None
            step = ('<nav class="genstep" aria-label="Generations">'
                    + (f'<a href="{L(f"/bots/g{prev_g}/")}" rel="prev">← g{prev_g}</a>' if prev_g else "<span></span>")
                    + (f'<a href="{L(f"/bots/g{next_g}/")}" rel="next">g{next_g} →</a>' if next_g else "<span></span>")
                    + "</nav>")
        tags = []
        if b == champ:
            tags.append(f'<span class="tag champ">{CROWN}Current best</span>')
        if r:
            tags.append(f'<span class="tag">{esc(era_short(r["era"]))}</span>')
        if entry and isinstance(entry.get("style"), dict):
            st = entry["style"]
            sw = "".join(f'<span class="swatch" style="background:{esc(st[k])}" title="{esc(st[k])}"></span>'
                         for k in ("character_color", "extra_color_1", "extra_color_2", "outline_color")
                         if isinstance(st.get(k), str) and re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", st[k]))
            if sw:
                tags.append(f'<span class="tag styletag"><span class="swatches">{sw}</span>Custom style</span>')
        aivat_grid = bool(r and has_aivat_grid(r))
        aivat_html = aivat_section(r) if (r and not aivat_grid) else ""
        hm_opp = r.get("opponent_generation") if aivat_grid else (grid_opponent(r) if r else None)
        hm = heatmap(r, f"{short(b)} against g{hm_opp} by character pairing") \
            if r and hm_opp is not None and not aivat_html else ""
        crumb = (f'<a href="{L("/hustlebot/")}">← The climb</a>' if is_house(b) else f'<a href="{L("/")}">← Arena</a>')
        arena_mu_sec = ""
        if arena_mu:
            slug_b = re.sub(r"[^a-z0-9]+", "-", b.lower()).strip("-") or "bot"
            panes = [("all", "All opponents", arena_mu, "Opponents")]
            if len(arena_mu_by_opp) > 1:
                for o_name, o_mus in arena_mu_by_opp.items():
                    panes.append((re.sub(r"[^a-z0-9]+", "-", o_name.lower()).strip("-") or "opp",
                                  short(o_name), o_mus, short(o_name)))
            switcher = ""
            if len(panes) > 1:
                radios = []
                for idx_p, (pkey, plabel, _pmus, _popp) in enumerate(panes):
                    rid = f"am-{slug_b}-{pkey}"
                    chk = " checked" if idx_p == 0 else ""
                    radios.append(f'<input type="radio" name="am-{slug_b}" id="{rid}" data-am-target="{rid}"{chk}>'
                                  f'<label for="{rid}">{esc(plabel)}</label>')
                switcher = f'<div class="seg" role="radiogroup" aria-label="Arena opponent">{"".join(radios)}</div>'
            pane_html = []
            for idx_p, (pkey, plabel, pmus, popp) in enumerate(panes):
                rid = f"am-{slug_b}-{pkey}"
                hid = " hidden" if idx_p > 0 else ""
                hm_a = arena_heatmap(pmus, short(b), popp, f"{short(b)} vs {plabel} in the Arena")
                pane_html.append(f'<div data-am-pane="{rid}"{hid}>{hm_a}</div>')
            arena_mu_sec = (f'<section class="am-sec"><div class="sechead"><h2>Record by matchup in the Arena</h2>'
                            f'{switcher}</div><p class="small">{esc(short(b))}\'s character down the side, opponent\'s '
                            f'across the top; each pairing is played from both seats. Hover a cell for its score and '
                            f'game count.</p>{"".join(pane_html)}</section>')
        opp_rating = lambda o: apt.get(o, point.get(o, -1e9))  # noqa: E731
        ar_picker, ar_panes = arena_replay_panes(b, arena_vids_for_b, rating_of=opp_rating,
                                                 linked_bots=bot_pages, feature=(r is None), show_gen=(r is not None))
        in_action_sec = (
            f'<section id="in-action"><div class="sechead"><h2>{esc(short(b))} in action</h2><span class="small">'
            f'{featured_scope(feat)} from the test that promoted it: its {lead_slot(feat)}, biggest win, best '
            f'comeback and worst loss</span></div>{replay_grid(feat, show_gen=False, feature=True)}</section>'
            if (r and feat) else
            f'<section id="in-action" class="rp-sec"><div class="sechead"><div><h2>{esc(short(b))} in action</h2>'
            f'<span class="small">Featured Arena matches, replayed in the real game</span></div>'
            f'{ar_picker}</div>{ar_panes}</section>'
            if (not r and arena_vids_for_b) else ""
        )
        house_arena_sec = (
            f'<section class="rp-sec"><div class="sechead"><div><h2>Arena matches</h2>'
            f'<span class="small">Featured Arena replays involving {esc(short(b))}</span></div>'
            f'{ar_picker}</div>{ar_panes}</section>'
            if (r and arena_vids_for_b) else ""
        )
        body = (f'<nav class="crumbs">{crumb}{step}</nav>'
                f'<header class="pagehead bothead">{badge(b, in_cur_era(b), b == champ)}<div><p class="eyebrow">'
                f'{"The house bot" if is_house(b) else "Arena entry"}</p><h1>{esc(label(b))}</h1>'
                f'<div class="tagrow">{"".join(tags)}</div><p class="small">{esc(" · ".join(facts))}{links}</p>{notes}'
                f'</div></header><div class="tiles">{tiles}</div>'
                + in_action_sec
                + (f'<details class="panel"><summary>{cast_title(cast)} · {len(cast)} games</summary>'
                   f'{replay_grid(cast, show_gen=False)}</details>' if cast else "")
                + (replay_grid(rest, show_gen=False) if rest else "")
                + house_arena_sec
                + aivat_html
                + (f'<section><div class="sechead"><h2>'
                   + ("Record by character matchup (AIVAT)" if aivat_grid
                      else "Record by character matchup" if (r["gate"].get("directed_matchups") or {}).get("source") == "uniform"
                      else "Record by matchup in its promotion test")
                   + f'</h2></div><p class="small">{esc(heatmap_caption(r, full_opp=True))}</p>{hm}</section>' if hm else "")
                + (f'<section><h2>Rating by character</h2><div class="tiles">{by_char}</div></section>' if by_char else "")
                + f'<section><h2>Results by opponent</h2><div class="tablewrap"><table><thead><tr><th>Opponent</th>'
                f'<th class="num">Score</th><th class="metercol"><span class="sr">Score bar</span></th>'
                f'<th class="num">Games</th></tr></thead><tbody>{opp_rows}</tbody></table></div></section>'
                + arena_mu_sec
                + (f'<details class="panel"><summary>As the opponent · {len(seen)} games</summary>'
                   f'{replay_grid(seen, linked_bots=bot_pages)}</details>' if seen else ""))
        routes[bot_route(b)] = (label(b), "hustlebot" if is_house(b) else "arena", body)

    # HustleBot: HustleBot's journey ------------------------------------------------------------------------------------------
    house_gens = sorted(gen_of(b) for b in point if is_house(b))
    era_of = lambda g: by_gen[house(g)]["era"] if house(g) in by_gen else None  # noqa: E731
    stats = ""
    if rels and house(rels[-1]["generation"]) in point and house(rels[0]["generation"]) in point:
        first, last = rels[0], rels[-1]
        gain = point[house(last["generation"])] - point[house(first["generation"])]
        d0, d1 = when(first.get("promoted_utc")), when(last.get("promoted_utc"))
        days = (d1 - d0).total_seconds() / 86400 if d0 and d1 else None
        stats = ('<div class="strip">' + "".join(f'<div><b>{v}</b><span>{esc(t)}</span></div>' for v, t in (
            (signed(gain), f"rating, g{first['generation']} to g{last['generation']}"),
            (f"{days:.0f} days" if days is not None else "—", f"{mday(first.get('promoted_utc'))} to {mday(last.get('promoted_utc'))}"),
            (str(len(rels)), "promotions"), (big_count(total_trained), "self-play games trained on"),
            (f"{total_test:,}", "promotion-test games"))) + "</div>")
    tl = []
    prev = None
    for r in rels:
        tl.append((r, what_changed(r, prev)))
        prev = r
    tl_html, tl_old, last_era = [], [], None
    for r, changed in reversed(tl):
        e = json.dumps(r["era"], sort_keys=True)
        dest = tl_html if e == cur_era else tl_old  # earlier eras fold away
        if e != last_era:
            members = [x["generation"] for x, _ in tl if json.dumps(x["era"], sort_keys=True) == e]
            dest.append(f'<li class="tl-era"><span>{"Current era" if e == cur_era else "Era"}</span>'
                           f'<b>{esc(era_label(r["era"]))}</b><span class="dim">g{members[0]}'
                           f'{"–g" + str(members[-1]) if len(members) > 1 else ""}</span></li>')
            last_era = e
        hb = house(r["generation"])
        g = r["gate"]["pooled"]
        pv = next((v["poster"] for v in vids if v["gen"] == r["generation"] and v.get("poster")
                   and v.get("group") == "featured"), None)
        d = delta(hb)
        cg = _pos_int(r.get("cumulative_games")) if all_cum else None
        games_txt = big_count(cg) if cg is not None else (kcount(r.get("games_trained")) if r.get("games_trained") else "")
        dest.append(
            f'<li class="tl-item{" champ" if hb == champ else ""}"><a class="tl-card" href="{L(bot_route(hb))}">'
            + (f'<img src="{M(pv)}" alt="" loading="lazy">' if pv else '<span class="noposter"></span>')
            + f'<div class="tl-body"><div class="tl-top">{badge(hb, e == cur_era, hb == champ)}<b>HustleBot '
            f'g{r["generation"]}</b>{f"<span class=tag>{CROWN}Current best</span>" if hb == champ else ""}'
            f'<span class="when">{esc(day(r.get("promoted_utc")))}</span></div>'
            f'<p class="tl-res">{"Beat" if (g.get("score") or 0) > 0.5 else "Promoted against"} g{r.get("opponent_generation")} '
            f'<b>{pct(g.get("score"))}</b> over '
            f'{g.get("games")} games{" · " + signed(d) + " rating" if d is not None else ""}'
            f'{" · " + games_txt + " self-play games" if games_txt else ""}</p>'
            f'<p class="changed">{esc("; ".join(changed))}</p></div></a></li>')
    old_gens = [r["generation"] for r in rels if json.dumps(r["era"], sort_keys=True) != cur_era]
    tl_more = (f'<details class="explain tlmore"><summary>Earlier eras · g{old_gens[0]}–g{old_gens[-1]}</summary>'
               f'<ol class="tl">{"".join(tl_old)}</ol></details>') if tl_old and old_gens else ""
    table_rows = []
    for r in reversed(rels):
        n, g = r["generation"], r["gate"]["pooled"]
        hb = house(n)
        d = delta(hb)
        cg = _pos_int(r.get("cumulative_games")) if all_cum else None
        games_cell = (f'{big_count(cg)}<span class="ci">{kcount(r.get("games_trained"))} window</span>'
                      if cg is not None and r.get("games_trained") else
                      (big_count(cg) if cg is not None else kcount(r.get("games_trained"))))
        table_rows.append(f'<tr><th scope="row">{bot_link(hb)}</th><td class="hide-s">{esc(day(r.get("promoted_utc")))}</td>'
                          f'<td class="hide-s">{esc(era_label(r["era"]))}</td>'
                          + (f'<td class="num rating"><b>{point[hb]:.0f}</b><span class="ci">{ci_text(hb, ci, base_bot)}'
                             f'</span></td>' if hb in point else '<td class="num">—</td>')
                          + f'<td class="num">{"" if d is None else signed(d)}</td>'
                          f'<td class="num">{pct(g.get("score"))}<span class="ci">vs g{r.get("opponent_generation")} · '
                          f'{g.get("games")}</span></td><td class="num hide-s">{games_cell}</td></tr>')
    body = (subnav(LAB_NAV, "/hustlebot/", "HustleBot")
            + f'<header class="pagehead"><p class="eyebrow">HustleBot</p><h1>HustleBot\'s journey</h1><p class="lead">'
            f'yomibench\'s own bot. Each generation learned from games against itself, and had to beat the one before '
            f'it to be promoted.</p></header>{stats}'
            f'<section><div class="sechead"><div><h2>Rating by generation</h2></div><span class="small">by generation · 95% band · '
            f'g{rels[0]["generation"] if rels else "?"} = 0 · eras shaded</span></div>'
            f'{dual(rating_chart, house_gens, point, ci, era_of, champ)}'
            f'<p class="small note">A chain of promotion tests tends to overstate gains: a promoted net is the one that '
            f'won its test. Match settings and the move set changed between eras, so ratings compare cleanly only '
            f'within one.</p></section>'
            f'{house_ladder}'
            f'<details class="explain"><summary>How each promotion was won</summary><div><p class="small">Score '
            f'against the generation before, with a 95% interval.</p>'
            f'{dual(margin_chart, rels, wide=(960, 240), small=(420, 220))}'
            f'<details class="panel"><summary>As a table</summary><div class="tablewrap flat"><table><thead><tr>'
            f'<th>Generation</th><th class="hide-s">Promoted</th><th class="hide-s">Era</th><th class="num">Rating</th>'
            f'<th class="num">Gain</th><th class="num">Promotion test</th><th class="num hide-s">Self-play games</th>'
            f'</tr></thead><tbody>{"".join(table_rows)}</tbody></table></div></details></div></details>'
            f'<section><div class="sechead"><div><p class="eyebrow">Timeline</p><h2>Every generation</h2></div>'
            f'<a class="more" href="{L("/hustlebot/records/")}">The record book →</a></div>'
            f'<ol class="tl">{"".join(tl_html)}</ol>{tl_more}</section>'
            f'<section class="cards three"><a class="card" href="{L("/hustlebot/how-it-works/")}">{ICONS["gear"]}<b>How it '
            f'works</b><span>Candidates, the solve, the value net, self-play and promotion.</span>'
            f'</a><a class="card" href="{L("/hustlebot/records/")}">{ICONS["trophy"]}<b>The record book</b><span>The longest '
            f'games, the quickest knockouts, the narrowest promotions.</span></a><a class="card" '
            f'href="{L("/replays/")}">{ICONS["play"]}<b>Replays</b><span>Every published game, replayed in the real '
            f'game.</span></a></section>{CREDITS}')
    routes["/hustlebot/"] = ("HustleBot's journey", "hustlebot", body)
    redirects["/history/"] = "/hustlebot/"
    if not PLAY_PUBLIC:
        redirects["/play/"] = "/"
    redirects["/lab/generations/"] = "/hustlebot/"

    # HustleBot: the record book ------------------------------------------------------------------------------------
    book = record_book(rels, vids, point)
    groups_html = []
    for gname, recs in book.items():
        if not recs:
            continue
        cards = []
        for rec in recs:
            v = rec.get("video")
            media_html = ""
            if v:
                img = (f'<img src="{M(v["poster"])}" alt="" loading="lazy">' if v.get("poster")
                       else '<span class="noposter"></span>')
                media_html = (f'<a class="lite" href="{M(v["file"])}" data-poster="{M(v["poster"]) if v.get("poster") else ""}" '
                              f'aria-label="Play: {esc(rec["title"])}">{img}<span class="playbtn">{PLAY_ICON}</span></a>')
            cards.append(f'<article class="rec{" withvid" if v else ""}">{media_html}<div class="recbody">'
                         f'<span class="tname">{esc(rec["title"])}</span><span class="recval">{esc(rec["value"])}</span>'
                         f'<span class="recwho"><a href="{L(bot_route(rec["holder"]))}">{esc(label(rec["holder"]))}</a>'
                         f'</span><span class="small">{esc(rec["detail"])}</span></div></article>')
        groups_html.append(f'<section><div class="sechead"><h2>{esc(gname)}</h2>'
                           + ('<span class="small">among the published replays: each generation\'s featured games and, '
                              'from g10, Cowboy against each other character</span>' if gname == "On camera" else "")
                           + f'</div><div class="recs{" big" if gname == "On camera" else ""}">{"".join(cards)}</div>'
                           f'</section>')
    era_rows = []
    prev_era_cum = 0
    for e in dict.fromkeys(json.dumps(r["era"], sort_keys=True) for r in rels):
        members = [r for r in rels if json.dumps(r["era"], sort_keys=True) == e]
        top = max(members, key=lambda r: point.get(house(r["generation"]), -1e9))
        if all_cum:
            era_end = max(r["cumulative_games"] for r in members)
            era_games = max(0, era_end - prev_era_cum)
            prev_era_cum = max(prev_era_cum, era_end)
        else:
            era_games = sum(r.get("games_trained") or 0 for r in members)
        era_rows.append(f'<tr><th scope="row">{esc(era_label(json.loads(e)))}</th><td>g{members[0]["generation"]}'
                        f'{"–g" + str(members[-1]["generation"]) if len(members) > 1 else ""}</td>'
                        f'<td>{bot_link(house(top["generation"]))}</td>'
                        f'<td class="num">{point.get(house(top["generation"]), 0):.0f}</td>'
                        f'<td class="num hide-s">{big_count(era_games)}</td></tr>')
    body = (subnav(LAB_NAV, "/hustlebot/records/", "HustleBot")
            + f'<header class="pagehead"><p class="eyebrow">HustleBot</p><h1>The record book</h1><p class="lead">'
            f'The longest games, the quickest knockouts, the narrowest promotions: the extremes of HustleBot\'s '
            f'history so far. Every record updates itself when a new generation is promoted.</p></header>'
            + "".join(groups_html)
            + f'<section><h2>Era by era</h2><div class="tablewrap"><table><thead><tr><th>Era</th><th>Generations</th>'
            f'<th>Best</th><th class="num">Rating</th><th class="num hide-s">Self-play games</th></tr></thead><tbody>'
            f'{"".join(reversed(era_rows))}</tbody></table></div></section>')
    routes["/hustlebot/records/"] = ("Record book", "hustlebot", body)
    redirects["/history/records/"] = "/hustlebot/records/"

    # Replays ----------------------------------------------------------------------------------------------------
    ordered = (sorted(arena_vids, key=lambda v: (v.get("utc") or "", v["id"]), reverse=True)
               + sorted(vids, key=lambda v: (-v["gen"], v.get("group") != "featured")))
    mus = sorted({f"{sides(v)[0]} {'mirror' if sides(v)[0] == sides(v)[1] else 'vs ' + sides(v)[1]}" for v in all_vids},
                 key=lambda m: (m.split()[0] != "Cowboy", "mirror" not in m, m))
    opt = lambda val, text: f'<option value="{esc(val)}">{esc(text)}</option>'  # noqa: E731
    if arena_vids:
        arena_bots = list(dict.fromkeys(b for v in arena_vids for b in v["bots"] if not is_house(b)))
        arena_opts = "".join(opt(f"b:{b}", b) for b in arena_bots)
        house_opts = "".join(opt(str(r["generation"]), f"g{r['generation']}") for r in reversed(rels))
        gen_opts = (opt("", "All") + opt("arena", "Arena matches")
                    + (f'<optgroup label="Arena bots">{arena_opts}</optgroup>' if arena_opts else "")
                    + (f'<optgroup label="HustleBot">{house_opts}</optgroup>' if house_opts else ""))
        gen_label = "Bot"
        replays_lead = (f'{len(all_vids)} games from Arena matches and promotion tests, each replayed in the real game '
                        f'(with custom bot styles in Arena replays)'
                        + (f': for every generation its {lead_slot(vids)}, biggest win, best comeback and worst loss, '
                           f'and {cast_copy(vids)}.' if vids else '.'))
    else:
        gen_opts = opt("", "All") + "".join(opt(str(r["generation"]), f"g{r['generation']}") for r in reversed(rels))
        gen_label = "Generation"
        feat_vids = [v for v in vids if v.get("group") == "featured"]
        mirror_clause = " in the Cowboy mirror" if featured_scope(feat_vids) == "Cowboy mirror games" else ""
        replays_lead = (f'{len(vids)} games from the promotion tests, each replayed in the real game: for every generation its '
                        f'{lead_slot(vids)}, biggest win, best comeback and worst loss{mirror_clause}, and {cast_copy(vids)}. '
                        f'Each card says which side the new generation played.')
    filters = (f'<form class="filters" data-filter="rgrid" aria-label="Filter replays">'
               f'<label><span>{gen_label}</span><select name="gen">{gen_opts}</select></label>'
               f'<label><span>Matchup</span><select name="mu">{opt("", "All")}'
               + "".join(opt(m, m) for m in mus) + '</select></label>'
               f'<fieldset class="chipset"><legend>Moment</legend>'
               + "".join(f'<label><input type="radio" name="slot" value="{k}"{" checked" if not k else ""}><span>{t}</span>'
                         f'</label>' for k, t in [("", "All")] + list(SLOTS.items())) + '</fieldset>'
               f'<fieldset class="chipset"><legend>Result</legend>'
               + "".join(f'<label><input type="radio" name="result" value="{k}"{" checked" if not k else ""}><span>{t}'
                         f'</span></label>' for k, t in (("", "All"), ("win", "Wins"), ("loss", "Losses"))) + '</fieldset>'
               f'<output class="count" aria-live="polite">{len(all_vids)} replays</output></form>')
    body = (f'<header class="pagehead"><p class="eyebrow">Replays</p><h1>Every published game</h1><p class="lead">'
            f'{replays_lead}</p></header>'
            f'{filters}{replay_grid(ordered, linked_bots=bot_pages)}<p class="small empty nores" hidden>No replays match those filters.</p>')
    routes["/replays/"] = ("Replays", "replays", body)
    if cur:
        redirects["/lab/showcase/"] = f"/bots/g{cur['generation']}/"
    for r in rels:
        redirects[f"/lab/showcase/g{r['generation']}/"] = f"/bots/g{r['generation']}/"

    writeups = sorted((docs / "lab").glob("*.md")) if (docs / "lab").is_dir() else []

    # Enter a bot: the steps first, then the rules and the questions ------------------------------------------------
    cset = aspec.get("candidate_set", "?") if aspec else "?"
    sname = (aspec.get("search") or "") if aspec else ""
    pub = next((r["generation"] for r in reversed(rels) if house(r["generation"]) not in weights_lag), None)
    steps = [
        ("Set up", "Your Steam copy of the game, Python 3.11+ and uv.", "/enter/setup/", "Setup guide",
         f"git clone{' --branch ' + era_tag(aspec) if era_tag(aspec) else ''} {REPO}\ncd yomibench\n"
         "uv sync --extra train"),
        ("Train a value net", "Self-play, train, test, repeat. Your best net is kept."
         + (f" Tip: start from g{pub}'s public weights." if pub else ""), "/enter/training/", "Training guide",
         f"uv run python tools/train_loop.py \\\n  --out ~/.yomibench/train --candidate-set {cset}"),
        ("Check it", "Run the same checks the Arena runs on your value net.", "", "",
         "uv run python tools/validate_submission.py \\\n  --value PATH/TO/value.npz --name my-bot-1"),
    ]
    funnel = "".join(
        f'<li><div class="ftext"><div class="fhead"><span class="fnum">{i}</span><h3>{esc(t)}</h3></div><p>{esc(d)}</p>'
        + (f'<a class="more" href="{L(h)}">{esc(lk)} →</a>' if h else "")
        + f'</div><pre class="cmd" id="step-{i}">'
        f'{copy_button(f"step-{i}", "Copy commands", one_line(c), small=True)}<code>{esc(c)}</code></pre></li>'
        for i, (t, d, h, lk, c) in enumerate(steps, 1))
    funnel += (f'<li class="last"><div class="ftext"><div class="fhead"><span class="fnum">{len(steps) + 1}</span>'
               f'<h3>Submit</h3></div><p>Sign in with Hugging Face and drop in your value net.</p></div><div class="fgo">'
               + (f'<a class="btn primary" href="{L("/submit/")}">Submit a bot →</a>' if sub_open_now else
                  '<span class="pill closed">Submissions are closed; entries open with the next era</span>')
               + '</div></li>')
    faq = [
        ("How soon does my bot get a rating?", "The checker answers within a few minutes. Rated games then run on our "
         "machines against the house bot and every other entry, and your bot shows on the ladder from its first "
         "results."),
        ("Can I test under the Arena's rules on my PC?", "Yes. tools/arena_match.py plays two value nets under "
         "everything the Arena pins: the search"
         + (f" ({sname}:VALUE.npz)" if sname else "") + ", the moves, the match settings and the characters. "
         "See the Training guide, \"Test it like the Arena\"."),
        ("Can I start from HustleBot?", "Yes, from its published starter value net (up through "
         + (f"g{pub}" if pub else f"g{PUBLIC_WEIGHTS_MAX_GEN}")
         + "; newer generations keep their weights private). Fine-tune it with the "
         "training loop's --start-from. HustleBot's own nets, unchanged, are refused as entries."),
        ("Is what I submit public?", "Yes. An entry is a pull request on a public Hugging Face dataset, under your "
         "account. Only the arrays are stored; nothing is run as code."),
        ("Can I update my bot?", "Enter the new version under a new name (my-bot-2). Names are first come, first "
         "served."),
        ("What's not allowed?", "Nets you don't have the right to enter, game files, and data from other players' "
         "replays. Bots never play online."),
    ]
    faq_html = "".join(f'<details class="panel faq"><summary>{esc(q)}</summary><p>{esc(a)}</p></details>' for q, a in faq)
    state = (f'{esc(era)} is open · {n_entries} entr{"y" if n_entries == 1 else "ies"} so far' if sub_open_now
             else "Submissions are closed")
    body = (subnav(ENTER_NAV, "/enter/", "Enter a bot")
            + f'<header class="pagehead"><div class="headrow"><div class="headtext"><p class="eyebrow">Enter a bot</p>'
            f'<h1>Build a bot for the Arena</h1><p class="lead">Train a small value net on your PC, check it, submit '
            f'it. It plays HustleBot and every other entry.</p><span class="pill{"" if sub_open_now else " closed"}">'
            f'{state}</span></div></div></header>'
            + f'<section><div class="sechead"><div><p class="eyebrow">Step by step</p><h2>From your PC to the ladder'
            f'</h2></div></div><ol class="funnel">{funnel}</ol>'
            + agent_prompt("start", "Prefer a coding agent?", "Paste this prompt and it walks you through every step",
                           PROMPT_START) + '</section>'
            + era_format(aspec or {}, house_names)
            + f'<section><div class="sechead"><div><p class="eyebrow">Questions</p><h2>Good to know</h2></div></div>'
            f'<div class="faqs">{faq_html}</div></section>')
    routes["/enter/"] = ("Enter a bot", "enter", body)
    for old, new in (("/get-started/", "/enter/"), ("/get-started/setup/", "/enter/setup/"),
                     ("/lab/training/", "/enter/training/"), ("/lab/mod/", "/hustlebot/how-it-works/"), ("/lab/", "/hustlebot/"),
                     ("/lab/records/", "/hustlebot/records/"), ("/lab/how-it-works/", "/hustlebot/how-it-works/")):
        redirects[old] = new

    # docs and write-ups -----------------------------------------------------------------------------------------
    try:
        import markdown
        md = lambda t: markdown.markdown(t, extensions=["tables", "fenced_code"])  # noqa: E731
    except ImportError:
        md = lambda t: "<pre>" + esc(t) + "</pre>"  # noqa: E731

    def fix(t):
        def link(m):
            if m.group(1) in DOC_ROUTES:
                return f"]({L(DOC_ROUTES[m.group(1)] + (m.group(2) or ''))})"
            return f"]({REPO}/blob/main/docs/{m.group(1)}{m.group(2) or ''})"  # a doc that isn't a site page
        return re.sub(r"\]\((?:\.\./)?(?:docs/)?([A-Z]+\.md)(#[\w-]+)?\)", link, t)

    def with_copy(page: str, key: str) -> str:
        """Every code block gets a copy icon, in a wrapper outside the block's own scroll box, so the icon stays put
        when a long line scrolls and its label isn't clipped. It copies the block's text, with `\\` continuations
        joined (one_line)."""
        n = 0

        def box(m):
            nonlocal n
            n += 1
            pid = f"code-{key}-{n}"
            text = html.unescape(re.sub(r"<[^>]+>", "", m.group(2))).rstrip("\n")
            return (f'<div class="codebox"><pre id="{pid}">{m.group(1)}{m.group(2)}</code></pre>'
                    f'{copy_button(pid, "Copy", one_line(text), small=True, native_title=False)}</div>')
        return re.sub(r"<pre>(<code[^>]*>)(.*?)</code></pre>", box, page, flags=re.S)

    def doc_html(text, copy_key=""):  # tables scroll inside their own box
        page = md(fix(text)).replace("<table>", '<div class="tablewrap"><table>').replace("</table>", "</table></div>")
        return with_copy(page, copy_key) if copy_key else page

    sections = {"/enter/setup/": "enter", "/enter/training/": "enter", "/hustlebot/how-it-works/": "hustlebot", "/play/": "play"}
    for name, path in DOC_ROUTES.items():
        src = docs / name
        if not src.exists():
            continue
        text = src.read_text(encoding="utf-8")
        title = (re.search(r"^#\s+(.+)$", text, re.M) or [None, name[:-3].title()])[1]
        top = ""
        sub = (subnav(LAB_NAV, path, "HustleBot") if sections[path] == "hustlebot" else
               subnav(ENTER_NAV, path, "Enter a bot") if sections[path] == "enter" else "")
        copy_key = {"/play/": "play"}.get(path, "")  # the pages people copy commands from
        routes[path] = (title, sections[path], f'{sub}{top}<article class="doc">{doc_html(text, copy_key)}</article>')
    # /submit/ is the Hugging Face entry form once arena/submit.json says the Arena is open (or --submit-open previews
    # it); until then it's only the paused note, so old links land somewhere, and nothing on the site links here.
    if sub_open_now:
        routes["/submit/"] = ("Submit a bot", "enter", submit_page(sub_cfg, aspec or {}, house_names))
    else:
        routes["/submit/"] = ("Submissions paused", "enter",
                              '<header class="pagehead"><p class="eyebrow">Submit</p><h1>Submissions are paused</h1>'
                              '</header><div class="callout"><div><b>The Arena is being redesigned.</b><span>Two '
                              'divisions are coming: Model alone (submit a model file, rated with no search) and Full '
                              'bot (your own bot and search, run in a sealed container with the same time per move for '
                              'everyone). Submissions are paused until then.</span></div></div>')
    for w in writeups:
        routes[f"/hustlebot/writeups/{w.stem.lower()}/"] = (
            w.stem.replace("-", " ").title(), "hustlebot",
            subnav(LAB_NAV, "", "HustleBot") + f'<article class="doc">{doc_html(w.read_text(encoding="utf-8"))}</article>')
    notfound = ('<header class="pagehead"><p class="eyebrow">404</p><h1>Page not found</h1><p class="lead">That page '
                f'isn\'t here. Try the <a href="{L("/")}">Arena</a>, <a href="{L("/hustlebot/")}">HustleBot</a> or '
                f'<a href="{L("/replays/")}">Replays</a>.</p></header>')
    redirects = {p: t for p, t in redirects.items() if p not in routes}

    targets = set(re.findall(r"@@L:([^@#]*)", "".join(b for _, _, b in routes.values()) + notfound + nav_html("")
                             + footer_html()))
    targets |= set(redirects.values())
    missing = sorted(targets - set(routes))
    if missing:  # a link to a page that isn't built: usually a doc missing from --docs
        raise SystemExit(f"links to routes that weren't built: {missing}")
    if out is not None:
        if electric:
            from electric_site import write_electric
            write_electric(sys.modules[__name__], out, routes, notfound, site_url, redirects,
                           arena, aspec or {}, sub_open_now, rels, point, ci, ranked, rows,
                           all_vids, book, total_trained, total_test)
        else:
            write_pages(out, routes, notfound, site_url, redirects)
    if spa is not None:
        write_spa(spa, routes, notfound, spa_title, spa_head, redirects)
    print(f"{len(rels)} generations, {len(entered)} entries, {len(board)} rated bots, {len(routes)} routes, "
          f"{len(redirects)} redirects, {len(all_vids)} videos -> {out or spa}")
    return routes


# --- output ----------------------------------------------------------------------------------------------------
def nav_html(section: str) -> str:
    return "".join(f'<a href="{L(p)}" data-section="{s}"{" class=on aria-current=page" if s == section else ""}>'
                   f'{esc(t)}</a>' for p, t, s in NAV)


GITHUB = ('<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M8 0a8 8 0 0 0-2.5 15.6c.4 0 '
          '.5-.2.5-.4v-1.5c-2.2.5-2.7-1-2.7-1-.4-.9-.9-1.2-.9-1.2-.7-.5.1-.5.1-.5.8.1 1.2.8 1.2.8.7 1.3 1.9.9 2.3.7.1-.5'
          '.3-.9.5-1.1-1.8-.2-3.6-.9-3.6-4 0-.9.3-1.6.8-2.1-.1-.2-.4-1 .1-2.1 0 0 .7-.2 2.2.8a7.5 7.5 0 0 1 4 0c1.5-1 '
          '2.2-.8 2.2-.8.4 1.1.2 1.9.1 2.1.5.6.8 1.3.8 2.1 0 3.1-1.9 3.7-3.6 3.9.3.3.6.8.6 1.5v2.2c0 .2.1.5.6.4A8 8 0 0 0 '
          '8 0z"/></svg>')
THEME_ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" '
              'fill="currentColor" stroke="none"/></svg>')
HEADER = ('<a class="skip" href="#main">Skip to content</a><header class="top"><div class="bar"><a class="brand" '
          'href="{home}"><span class="mark" aria-hidden="true"></span><span class="brandtext">yomibench</span></a>'
          '<nav class="mainnav" aria-label="Site">{nav}</nav><div class="actions">'
          '<a class="btn primary sm cta{start_on}" href="{start}" data-section="enter">{cta}</a>'
          f'<button type="button" class="themebtn" aria-label="Switch light or dark theme" title="Light or dark">'
          f'{THEME_ICON}</button><a class="gh" href="{REPO}" aria-label="yomibench on GitHub">{GITHUB}</a></div></div>'
          '</header>')
SUBMIT_LINK = f'<a href="{L("/submit/")}">Submit</a>'
FOOTER = ('<footer class="foot"><div class="footin"><div class="footgrid"><div class="footabout"><a class="brand" '
          f'href="{L("/")}"><span class="mark" aria-hidden="true"></span><span>yomibench</span></a>'
          '<p><b>yomibench</b> is open source (MIT), '
          f'<a href="{REPO}">on GitHub</a>: a fan project, made with the developer\'s permission, not an official product. The videos show bot matches played in <i>Your Only Move Is HUSTLE</i>, Ivy '
          'Sly\'s game; no game files are distributed here, and the harness runs on your own copy from Steam.</p></div>'
          f'<nav aria-label="Explore"><b>Explore</b><a href="{L("/")}">Arena</a><a href="{L("/replays/")}">Replays</a>'
          f'<a href="{L("/hustlebot/")}">HustleBot\'s journey</a><a href="{L("/hustlebot/records/")}">Record book</a>'
          + (f'<a href="{L("/play/")}">Play HustleBot</a>' if PLAY_PUBLIC else "") + '</nav>'
          f'<nav aria-label="Build"><b>Build</b><a href="{L("/enter/")}">Enter a bot</a>{SUBMIT_LINK}'
          f'<a href="{L("/enter/training/")}">Training guide</a><a href="{REPO}/releases">Releases</a>'
          f'<a href="{REPO}">Source</a></nav></div>'
          f'<p class="dim">{FOOT_CREDITS}</p></div></footer>')
# Applies a theme the viewer picked before (the toggle stores it) before the first paint.
THEME_EARLY = ('<script>try{var t=localStorage.getItem("yomi-theme");if(t==="light"||t==="dark")'
               'document.documentElement.dataset.theme=t}catch(e){}</script>')
# The page's behaviour, all delegated so it also works on the one-file preview's routes:
# - the hero's video starts only when the viewer hasn't asked for reduced motion; otherwise it waits on its poster;
# - a replay card's poster link becomes an inline player on click (without the script, it opens the video);
# - chart and heatmap tooltips: one tooltip for every [data-tip] mark, on hover and on keyboard focus;
# - the Replays filters; the theme toggle.
SCRIPT = r"""<script>
(function () {
  function play() {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    document.querySelectorAll("video[data-autoplay]").forEach(function (v) { v.muted = true; v.play().catch(function () {}); });
  }
  window.yomiInit = function () { play(); filter(); };
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a.lite");
    if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
      e.preventDefault();
      var v = document.createElement("video");
      v.controls = true; v.autoplay = true; v.playsInline = true; v.preload = "auto"; v.src = a.getAttribute("href");
      if (a.dataset.poster) v.poster = a.dataset.poster;
      v.className = "liveplayer";
      a.replaceWith(v); v.focus();
      document.querySelectorAll("video.liveplayer").forEach(function (o) { if (o !== v) o.pause(); });
      return;
    }
    if (e.target.closest(".themebtn")) {
      var root = document.documentElement, dark = root.dataset.theme ? root.dataset.theme === "dark"
        : matchMedia("(prefers-color-scheme: dark)").matches;
      root.dataset.theme = dark ? "light" : "dark";
      try { localStorage.setItem("yomi-theme", root.dataset.theme); } catch (_) {}
    }
  });
  var tip = document.createElement("div");
  tip.className = "tip"; tip.setAttribute("role", "tooltip"); tip.hidden = true;
  document.addEventListener("DOMContentLoaded", function () { document.body.appendChild(tip); });
  function show(el, x, y) {
    var lines = (el.getAttribute("data-tip") || "").split("\n");
    tip.replaceChildren();
    lines.forEach(function (t, i) { var d = document.createElement(i ? "span" : "b"); d.textContent = t; tip.appendChild(d); });
    tip.hidden = false;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    var left = Math.min(Math.max(8, x - w / 2), innerWidth - w - 8), top = y - h - 14;
    if (top < 8) top = y + 18;
    tip.style.left = left + "px"; tip.style.top = top + "px";
  }
  document.addEventListener("pointermove", function (e) {
    var el = e.target.closest && e.target.closest("[data-tip]");
    if (el) show(el, e.clientX, e.clientY); else tip.hidden = true;
  });
  document.addEventListener("focusin", function (e) {
    var el = e.target.closest && e.target.closest("[data-tip]");
    if (!el) { tip.hidden = true; return; }
    var r = el.getBoundingClientRect(); show(el, r.left + r.width / 2, r.top);
  });
  document.addEventListener("focusout", function () { tip.hidden = true; });
  document.addEventListener("scroll", function () { tip.hidden = true; }, { passive: true });
  function filter() {
    var f = document.querySelector("form.filters");
    if (!f) return;
    var q = new FormData(f), n = 0;
    document.querySelectorAll(".rgrid .rcard").forEach(function (c) {
      var g = q.get("gen");
      var bots = (c.dataset.bots || "").split("|");
      var okGen = !g || (g === "arena" ? c.dataset.arena === "1"
        : g.indexOf("b:") === 0 ? (c.dataset.arena === "1" && bots.indexOf(g) !== -1)
        : (c.dataset.gen === g || (c.dataset.arena === "1" && bots.indexOf("g:" + g) !== -1)));
      var ok = okGen && (!q.get("mu") || c.dataset.mu === q.get("mu"))
        && (!q.get("slot") || c.dataset.slot === q.get("slot")) && (!q.get("result") || c.dataset.result === q.get("result"));
      c.hidden = !ok; if (ok) n++;
    });
    var o = f.querySelector(".count"); if (o) o.textContent = n + (n === 1 ? " replay" : " replays");
    var none = document.querySelector(".nores"); if (none) none.hidden = n > 0;
  }
  document.addEventListener("change", function (e) {
    if (e.target.closest("form.filters")) filter();
    var am = e.target.closest("input[data-am-target]");
    if (am) {
      var sec = am.closest(".am-sec");
      if (sec) sec.querySelectorAll("[data-am-pane]").forEach(function (p) {
        p.hidden = p.getAttribute("data-am-pane") !== am.getAttribute("data-am-target");
      });
    }
    var rp = e.target.closest("select[data-rp-select]");
    if (rp) {
      var rsec = rp.closest(".rp-sec");
      if (rsec) rsec.querySelectorAll("[data-rp-pane]").forEach(function (p) {
        var hide = p.getAttribute("data-rp-pane") !== rp.value;
        if (hide) p.querySelectorAll("video").forEach(function (v) { v.pause(); });
        p.hidden = hide;
      });
    }
  });
  document.addEventListener("submit", function (e) { if (e.target.closest("form.filters")) e.preventDefault(); });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", window.yomiInit);
  else window.yomiInit();
})();
</script>"""
# Copy buttons: button[data-copy] names the element whose text it copies, unless data-copy-text gives the exact text
# (a command box's one-line form). Delegated, so it also works on the one-file preview's routes; where the clipboard
# API isn't available (a page opened from a file), it copies through a hidden text box.
COPY = ('<script>document.addEventListener("click",function(e){var b=e.target.closest("button[data-copy]");if(!b)return;'
        'var t=document.getElementById(b.dataset.copy);if(!t)return;var x=b.dataset.copyText||t.textContent;'
        'function done(ok){var o=b.dataset.label||b.getAttribute("aria-label"),m=ok?"Copied":"Copy failed";'
        'b.dataset.label=o;b.classList.remove("done","fail");b.classList.add(ok?"done":"fail");b.dataset.tipCss=m;'
        'b.setAttribute("aria-label",m);clearTimeout(b._t);b._t=setTimeout(function(){b.classList.remove("done","fail");'
        'b.dataset.tipCss=o;b.setAttribute("aria-label",o)},1600)}function pick(){var a=document.createElement("textarea");'
        'a.value=x;a.setAttribute("readonly","");a.style.position="fixed";a.style.opacity="0";document.body.appendChild(a);'
        'a.select();var ok=false;try{ok=document.execCommand("copy")}catch(_){}a.remove();done(ok)}'
        'if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(x).then(function(){done(true)},'
        'pick)}else{pick()}})</script>')


CTA = {"label": "Enter a bot", "open": True}  # set per build: the header button's label, and whether entries are open  # the header button's words: "Build a bot" while submissions are closed (build sets it)


def footer_html() -> str:
    """The footer; while submissions are closed it has no Submit link."""
    return FOOTER if CTA["open"] else FOOTER.replace(SUBMIT_LINK, "")


def header_html(section: str) -> str:
    return HEADER.format(home=L("/"), nav=nav_html(section), start=L("/enter/"), cta=esc(CTA["label"]),
                         start_on=" on" if section == "enter" else "")


def write_pages(out: Path, routes, notfound: str, site_url: str, redirects: dict[str, str] | None = None) -> None:
    shutil.copyfile(HERE / "style.css", out / "style.css")
    shutil.copyfile(HERE / ICON, out / ICON)
    base = site_url.rstrip("/")

    def doc(path, title, section, body, canonical=True, base_href="", moved_to=None):
        css = rel_to(path, "/style.css")
        canon = moved_to if moved_to is not None else path
        head = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
                f'content="width=device-width,initial-scale=1,viewport-fit=cover">{base_href}'
                + (f'<meta http-equiv="refresh" content="0; url={L(moved_to)}">' if moved_to is not None else "")
                + f'<title>{esc(title)} · yomibench</title><meta name="description" content="A bot arena for Your Only '
                f'Move Is HUSTLE: bots that learn by playing themselves, rated head to head.">'
                f'<meta name="color-scheme" content="light dark">'
                + (f'<link rel="canonical" href="{esc(base + canon)}">' if base and canonical else "")
                + f'<link rel="icon" type="image/svg+xml" sizes="any" href="{rel_to(path, ICON)}"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
                f'<link rel="stylesheet" href="{FONTS}"><link rel="stylesheet" href="{css}">{THEME_EARLY}</head><body>')
        return (head + header_html(section) + f'<main id="main" class="wrap">{body}</main>' + footer_html() + SCRIPT + COPY
                + "</body></html>")

    for path, (title, section, body) in routes.items():
        d = out / path.strip("/")
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(resolve(doc(path, title, section, body), path, False), encoding="utf-8")
    for path, target in (redirects or {}).items():
        d = out / path.strip("/")
        d.mkdir(parents=True, exist_ok=True)
        title = routes[target][0]
        body = (f'<header class="pagehead"><p class="eyebrow">Moved</p><h1>{esc(title)}</h1><p class="lead">This page '
                f'moved to <a href="{L(target)}">{esc(title)}</a>.</p></header>')
        (d / "index.html").write_text(resolve(doc(path, title, routes[target][1], body, moved_to=target), path, False),
                                      encoding="utf-8")
    # 404: served at any depth, so its links are rooted at the site's base
    base_path = ("/" + base.split("://", 1)[-1].split("/", 1)[1].strip("/") + "/").replace("//", "/") \
        if base.count("/") > 2 else "/"
    base_href = f'<base href="{esc(base_path)}">' if base else ""  # without --site-url, links stay relative
    page = doc("/", "Page not found", "", notfound, canonical=False, base_href=base_href)
    (out / "404.html").write_text(resolve(page, "/", False), encoding="utf-8")


SPA_SCRIPT = """<script>
(function () {
  var view = document.getElementById("main"), routes = {};
  document.querySelectorAll("template[data-route]").forEach(function (t) { routes[t.dataset.route] = t; });
  function show() {
    var parts = decodeURIComponent(location.hash.slice(1)).split("~"), name = parts[0] || "arena", sec = parts[1];
    if (!routes[name] && !sec && document.getElementById(name)) {  // an in-page link (the skip link's #main)
      document.getElementById(name).focus({preventScroll: true}); document.getElementById(name).scrollIntoView(); return;
    }
    var t = routes[name] || routes["not-found"];
    if (t.dataset.redirect && t.dataset.redirect !== name) { location.replace("#" + t.dataset.redirect); return; }
    view.replaceChildren(t.content.cloneNode(true));
    if (window.yomiInit) { yomiInit(); }
    document.title = t.dataset.title + " · yomibench";
    document.querySelectorAll(".mainnav a, .actions .cta").forEach(function (a) {
      var on = a.dataset.section === t.dataset.section;
      a.classList.toggle("on", on);
      if (on) { a.setAttribute("aria-current", "page"); } else { a.removeAttribute("aria-current"); }
    });
    var target = sec && document.getElementById(sec);
    if (target) { target.scrollIntoView(); } else { window.scrollTo(0, 0); }
  }
  window.addEventListener("hashchange", show);
  show();
})();
</script>"""


def write_spa(spa: Path, routes, notfound: str, title: str = "yomibench", head: str = "",
              redirects: dict[str, str] | None = None) -> None:
    """One file for a preview that can't serve folders: every route in a template, shown by the URL's hash. `title`
    and `head` (extra head markup) are the preview host's."""
    spa.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / "style.css", spa.parent / "style.css")
    tpl = "".join(f'<template data-route="{hash_of(p)}" data-title="{esc(t)}" data-section="{s}">{b}</template>'
                  for p, (t, s, b) in routes.items())
    # a redirect whose hash names a page already (/arena/ and / are both #arena) would replace that page: skip it
    tpl += "".join(f'<template data-route="{hash_of(p)}" data-redirect="{hash_of(t)}" data-title="" data-section="">'
                   f'</template>' for p, t in (redirects or {}).items()
                   if hash_of(p) not in {hash_of(r) for r in routes} and hash_of(p) != hash_of(t))
    tpl += f'<template data-route="not-found" data-title="Page not found" data-section="">{notfound}</template>'
    page = (f'<meta charset="utf-8"><title>{esc(title)}</title>\n{head}\n<meta name="color-scheme" content="light dark">'
            f'<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin><link rel="stylesheet" href="{FONTS}">'
            f'<link rel="stylesheet" href="style.css">{THEME_EARLY}\n'
            + header_html("arena") + '<main id="main" class="wrap"></main>' + footer_html()
            + tpl + SCRIPT + COPY + SPA_SCRIPT)
    spa.write_text(resolve(page, "/", True), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--releases", type=Path, required=True)
    ap.add_argument("--docs", type=Path, default=HERE.parent / "docs")
    ap.add_argument("--arena", type=Path, default=HERE.parent / "arena")
    ap.add_argument("--out", type=Path, help="the site folder (pretty URLs); default _site unless --spa is given")
    ap.add_argument("--site-url", default="", help="the site's public URL, for canonical links and the 404 page")
    ap.add_argument("--spa", type=Path, help="also write the one-file preview with hash routes")
    ap.add_argument("--spa-title", default="yomibench", help="the preview's title")
    ap.add_argument("--spa-head", default="", help="extra head markup the preview host needs")
    ap.add_argument("--submit-open", action="store_true", help="build /submit/ as the entry form (a preview)")
    ap.add_argument("--electric", action="store_true", help="pre-render Electric with shareable match pages")
    a = ap.parse_args(argv)
    out = a.out if a.out or a.spa else HERE.parent / "_site"
    build(a.releases, a.docs, out, a.arena, a.site_url, a.spa, a.spa_title, a.spa_head, a.submit_open or None, electric=a.electric)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
