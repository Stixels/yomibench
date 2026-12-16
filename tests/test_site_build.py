"""site/build.py: every route is built at its own pretty URL with working relative links (moved pages redirect), the
one-file preview holds every route under its hash, the ratings put the stronger side ahead with each rating inside its
interval, the hero is the longest game between the top two, HustleBot's journey, the record book and Replays are built
from the releases, and the Enter a bot path states the Arena's rules."""
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
sb = importlib.util.module_from_spec(spec)
sys.modules["site_build"] = sb
spec.loader.exec_module(sb)


def vid(n, prev, name, turns=None):
    return {"file": f"gen-{n}-{name}.mp4", "slot": "longest win", "why": "Longest win", "matchup": "Cowboy vs Cowboy",
            "result": "win", "new_side": "left, P1", "opponent_generation": prev, "group": "featured", "turns": turns}


def rel(n, prev, score, games, era=("ranked", 6), videos=None):
    return {"generation": n, "promoted_utc": f"2026-01-0{n}T00:00:00Z", "opponent_generation": prev,
            "era": {"settings": era[0], "candidate_set": era[1]}, "games_trained": 1000 * n,
            "gate": {"pooled": {"score": score, "ci95": [score - 0.05, score + 0.05], "games": games},
                     "matchups": {"Cowboy vs Cowboy": {"score": score, "ci95": [0, 1], "games": games}}},
            "anchors": {}, "videos": videos if videos is not None else [vid(n, prev, "a")]}


DOCS = {"SETUP.md": "# Setup\nSee [training](TRAINING.md).\n",
        **{f"{n}.md": f"# {n.title()}\n" for n in ("TRAINING", "METHODOLOGY", "PLAYING", "MOD", "SUBMIT", "MATCHES")}}


def site(tmp_path, rels, arena_rows=None, bots=None, docs=DOCS, spa=False):
    src = tmp_path / "releases"
    src.mkdir()
    for r in rels:
        (src / f"gen-{r['generation']}.json").write_text(json.dumps(r), encoding="utf-8")
        for v in r["videos"]:
            (src / v["file"]).write_bytes(b"\0")
    d = tmp_path / "docs"
    d.mkdir()
    for name, text in docs.items():
        (d / name).write_text(text, encoding="utf-8")
    arena = tmp_path / "arena"
    (arena / "results").mkdir(parents=True, exist_ok=True)
    (arena / "bots.json").write_text(json.dumps(bots or []), encoding="utf-8")
    if arena_rows:
        (arena / "results" / "ranked.jsonl").write_text("\n".join(json.dumps(r) for r in arena_rows), encoding="utf-8")
    out = tmp_path / "_site"
    sb.build(src, d, out, arena, "https://example.org/yomibench", tmp_path / "spa" / "index.html" if spa else None)
    return out


def read(out, route):
    return (out / route.strip("/") / "index.html").read_text(encoding="utf-8")


def test_every_route_has_its_own_url_and_links_resolve(tmp_path):
    rels = [rel(2, 1, 0.7, 200, ("standard", 4)), rel(3, 2, 0.6, 200), rel(4, 3, 0.55, 240)]
    out = site(tmp_path, rels)
    moved = {"/lab/showcase/": "/bots/g4/", "/lab/showcase/g2/": "/bots/g2/", "/lab/generations/": "/hustlebot/",
             "/arena/": "/", "/history/": "/hustlebot/", "/history/records/": "/hustlebot/records/",
             "/lab/": "/hustlebot/", "/lab/records/": "/hustlebot/records/",
             "/lab/how-it-works/": "/hustlebot/how-it-works/", "/lab/training/": "/enter/training/",
             "/lab/mod/": "/hustlebot/how-it-works/", "/get-started/": "/enter/", "/get-started/setup/": "/enter/setup/"}
    for route in ("/", "/bots/g4/", "/bots/g1/", "/hustlebot/", "/hustlebot/records/", "/hustlebot/how-it-works/",
                  "/replays/", "/enter/", "/enter/setup/", "/enter/training/", "/submit/", *moved):
        page = read(out, route)
        canonical = moved.get(route, route)
        assert f'<link rel="canonical" href="https://example.org/yomibench{canonical}">' in page, route
        for href in re.findall(r'(?:href|src)="([^"#:]+)"', page):  # every relative link points at a real file
            target = (out / route.strip("/") / href).resolve()
            assert target.exists() or (target / "index.html").exists(), (route, href)
    assert (out / "404.html").exists() and '<base href="/yomibench/">' in (out / "404.html").read_text(encoding="utf-8")
    assert 'url=../' in (out / "arena" / "index.html").read_text(encoding="utf-8")


def test_the_arena_hustlebot_and_bot_pages(tmp_path):
    rels = [rel(2, 1, 0.7, 200, ("standard", 4)), rel(3, 2, 0.6, 200), rel(4, 3, 0.55, 240)]
    out = site(tmp_path, rels)
    home = read(out, "/")
    assert "The Arena" in home and 'class="board"' in home and 'aria-current=page' in home and 'class="hero' in home
    journey = read(out, "/hustlebot/")
    ladder = journey[journey.index('id="ladder"'):]
    assert ladder.index("bots/g4/") < ladder.index("bots/g1/")  # the house ladder: strongest first
    assert "Every generation, rated" in journey and "HustleBot's journey" in journey and sb.CREDITS in journey
    assert 'class="explain tlmore"' in journey and "Earlier eras · g2–g2" in journey  # older eras fold away
    bot = read(out, "/bots/g4/")
    assert "Results by opponent" in bot and "Record by matchup" in bot and "gen-4-a.mp4" in bot
    assert "As the opponent" in read(out, "/bots/g3/") and "The climb" in bot
    assert "g4 in action" in bot and "url=../../bots/g4/" in read(out, "/lab/showcase/")
    assert "train_loop.py" in read(out, "/enter/") and "enter/training/" in read(out, "/enter/setup/")


def test_the_one_file_preview_holds_every_route_under_its_hash(tmp_path):
    out = site(tmp_path, [rel(2, 1, 0.7, 200), rel(3, 2, 0.6, 200)], spa=True)
    page = (tmp_path / "spa" / "index.html").read_text(encoding="utf-8")
    found = re.findall(r'<template data-route="([^"]+)"', page)
    assert len(found) == len(set(found))  # one template per hash: a duplicate would replace the page (#arena)
    assert page.startswith('<meta charset="utf-8">') and "<h1>The Arena</h1>" in page
    names = set(found)
    assert {"arena", "hustlebot", "hustlebot-records", "replays", "bots-g3", "lab", "lab-showcase", "lab-showcase-g2",
            "enter", "enter-training", "get-started", "submit", "not-found"} <= names
    assert 'data-route="lab-showcase-g2" data-redirect="bots-g2"' in page
    assert 'href="#bots-g2"' in page and "@@" not in page and 'href="media/gen-3-a.mp4"' in page
    assert "hashchange" in page and (tmp_path / "spa" / "style.css").exists() and out.exists()


def test_the_hero_is_the_top_bots_closest_win(tmp_path):
    close = {**vid(3, 2, "close", 224), "slot": "closest win", "why": "Cowboy vs Robot, closest win: won by 2 hp (224 turns)"}
    longer_loss = {**vid(3, 2, "longloss", 230), "slot": "cast", "group": "cast", "result": "loss"}
    rels = [rel(2, 1, 0.7, 200), rel(3, 2, 0.8, 200, videos=[close, longer_loss])]
    home = read(site(tmp_path, rels), "/")
    hero = home[home.index('class="hero"'):home.index("</section>")]
    assert "gen-3-close.mp4" in hero and "224 turns" in hero and "Win for g3" in hero and "Showcase match" in hero

    # Without a closest win, no hero video is shown (never falls back to longest or a loss).
    no_close_dir = tmp_path / "no-close"
    no_close_dir.mkdir()
    no_close = read(site(no_close_dir, [rel(2, 1, 0.7, 200), rel(3, 2, 0.8, 200, videos=[longer_loss])]), "/")
    assert 'class="hero novid"' in no_close and "gen-3-longloss.mp4" not in no_close


def test_arena_entries_join_the_leaderboard_with_their_own_page(tmp_path):
    rels = [rel(2, 1, 0.6, 200), rel(3, 2, 0.6, 200)]
    rows = [{"a": "gen-3", "b": "someone-v1", "score": 0.2, "games": 100, "utc": "2026-02-01T00:00:00Z"}]
    bots = [{"name": "someone-v1", "owner": "Someone", "digest": "d" * 64, "settings": {}, "entered_utc": "2026-02-01",
             "style": {"character_color": "#ff3366", "outline_color": "#111111"}}]
    out = site(tmp_path, rels, rows, bots)
    home = read(out, "/")
    ladder = home[home.index('class="ladder arenaladder"'):]
    assert ladder.index("bots/someone-v1/") < ladder.index("bots/g3/") and "Someone" in ladder
    page = read(out, "/bots/someone-v1/")
    assert "Arena entry" in page and "by Someone" in page and "bots/g3/" in page and "Arena rating" in page
    assert 'class="tag styletag"' in page and "background:#ff3366" in page
    # the entrant tops the Arena, but the showcase hero stays HustleBot's best and the house ladder stays house-only
    hero = home[home.index('class="hero'):home.index("</section>")]
    assert "someone-v1" not in hero and "bots/g3/" in hero
    assert "someone-v1" not in read(out, "/hustlebot/")
    assert "House rating" in read(out, "/bots/g3/") and "Arena rating" in read(out, "/bots/g3/")


def test_every_generation_keeps_its_page_however_many_arena_games(tmp_path):
    """Review of #36: once every Arena bot had 100 rated games the old build rated from Arena games alone, dropped the
    older generations' pages and failed on links to them. House ratings now always come from the promotion tests."""
    rels = [rel(n, n - 1, 0.6, 200) for n in range(2, 6)]
    (tmp_path / "arena").mkdir()
    (tmp_path / "arena" / "house.json").write_text(json.dumps({"gen-4": "a" * 64, "gen-5": "b" * 64}), encoding="utf-8")
    rows = [{"a": "gen-4", "b": "gen-5", "score": 0.75, "games": 100, "utc": "2026-02-01T00:00:00Z"}]
    out = site(tmp_path, rels, rows)
    for n in range(2, 6):
        assert (out / "bots" / f"g{n}" / "index.html").exists(), n
    ladder = read(out, "/")[read(out, "/").index('class="ladder arenaladder"'):]
    assert ladder.index("bots/g4/") < ladder.index("bots/g5/")  # the Arena ladder ranks by its own games


def test_mp4_length_is_read_from_the_header(tmp_path):
    box = b"\0\0\0\x6cmvhd" + b"\0" * 4 + b"\0" * 8 + (1000).to_bytes(4, "big") + (95_000).to_bytes(4, "big")
    f = tmp_path / "x.mp4"
    f.write_bytes(b"\0\0\0\x08ftyp" + box + b"\0" * 80)
    assert sb.mp4_seconds(f) == 95.0 and sb.clock(95.0) == "1:35"


def test_ratings_by_character_use_arena_games_and_only_cowboy_gates(tmp_path):
    cow = {"Cowboy vs Cowboy": {"score": 0.6, "games": 120}, "Cowboy vs Ninja": {"score": 0.55, "games": 32}}
    r3 = rel(3, 2, 0.6, 152)
    r3["gate"]["matchups"] = cow
    r2 = rel(2, 1, 0.6, 200)
    r2["gate"]["matchups"] = {"Ninja vs Cowboy": {"score": 0.6, "games": 100}, "Cowboy vs Ninja": {"score": 0.6, "games": 100}}
    rels = [r2, r3]
    detail = [["Ninja", "Robot", "p1", 1.0, 50], ["Robot", "Ninja", "p2", 0.0, 60]]
    rows = [{"a": "gen-3", "b": "gen-2", "score": 0.5, "games": 2, "games_detail": detail, "spec": "x",
             "matchups": {"Ninja vs Robot": {"score": 1.0, "games": 1}, "Robot vs Ninja": {"score": 0.0, "games": 1}}}]
    res = sb.character_results(rows, rels)
    assert [x[4] for x in res["Cowboy"]] == ["gate", "gate"]  # Cowboy-focused gates count for Cowboy only
    assert res["Ninja"] == [("gen-3", "gen-2", 1.0, 1, "arena"), ("gen-2", "gen-3", 1.0, 1, "arena")]
    assert sb.character_results([], [r2])["Cowboy"] == []  # a seat-swapped gate says nothing about one character
    point = {"gen-2": 0.0, "gen-3": 100.0}
    rt = sb.character_ratings(res["Cowboy"], point)
    assert rt["gen-3"][4] is True and rt["gen-3"][1] < rt["gen-3"][0] < rt["gen-3"][2]  # provisional, with interval
    out = site(tmp_path, rels)
    bot = read(out, "/bots/g3/")
    assert "Rating by character" in bot and "as Cowboy" in bot and "provisional" in bot
    assert "Rating by character" not in read(out, "/")  # the Arena's format isn't settled: not on the home page


def test_public_weights_stop_at_gen_20(tmp_path):
    rels = [rel(20, 19, 0.7, 200), rel(21, 20, 0.6, 200), rel(22, 21, 0.55, 240)]
    out = site(tmp_path, rels)
    assert "house bot, weights not public" in read(out, "/bots/g22/") and "house bot, weights not public" in read(out, "/bots/g21/")
    assert "release and weights" in read(out, "/bots/g20/") and "weights not public" not in read(out, "/bots/g20/")
    assert read(out, "/hustlebot/").count("house bot, weights not public") == 2


def test_a_new_spec_says_its_rating_era_started():
    spec = json.loads((ROOT / "arena" / "spec.json").read_text(encoding="utf-8"))
    assert sb.spec_hash(spec) in sb.ERA_STARTS  # repinning arena/spec.json means saying when its era started


def test_the_arena_is_not_open_yet(tmp_path):
    """While submissions are closed, the home page says so and offers no seat to enter, the header asks to build a
    bot rather than enter one, and the house ladder (promotion-test ratings) says they aren't Arena ratings."""
    out = site(tmp_path, [rel(2, 1, 0.7, 200), rel(3, 2, 0.6, 200)])
    home = read(out, "/")
    assert "Submissions closed" in home and "Your bot here" not in home and ">Build a bot</a>" in home
    assert "These are not Arena ratings" in read(out, "/hustlebot/")
    assert "Submissions are closed; entries open with the next era" in read(out, "/enter/")


def test_submissions_are_paused(tmp_path):
    """While submissions are closed, /submit/ is only the paused note: no page links to it (the Enter a bot sub-nav and
    the footer drop their Submit links), and nothing points at the submission issue form."""
    out = site(tmp_path, [rel(2, 1, 0.7, 200), rel(3, 2, 0.6, 200)])
    note = read(out, "/submit/")
    assert "Submissions are paused until then." in note and "Full bot" in note and "Model alone" in note
    for page in out.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert "issues/new" not in text and "submit-bot" not in text, page
        assert not re.search(r'<a [^>]*href="[^"]*submit/"', text), page  # its own canonical link isn't a link to it


def test_promotion_rating_uses_overall_aivat_and_paired_uncertainty():
    r = rel(3, 2, 0.5, 320)
    a = r["gate"]["aivat"] = {"pairs": 160, "mean": 0.53189, "se": 0.01438,
                             "characters": {c: {"pairs": 32, "mean": 0.49} for c in sb.CHARACTERS}}
    # The tile is uniform across fighters. The fit uses the overall mean, even for a raw tie.
    match, = sb.results([r])
    assert match == sb.Match("gen-3", "gen-2", 0.53189, 320, 0.01438)
    assert sb.results([r], raw=True) == [sb.Match("gen-3", "gen-2", 0.5, 320)]
    point, ci = sb.ratings([r])
    expected, raw_ci = sb.ratings([rel(3, 2, 0.53189, 320)])
    assert point == expected and point["gen-3"] > point["gen-2"]
    lo, hi = ci["gen-2"]
    raw_lo, raw_hi = raw_ci["gen-2"]
    assert lo < point["gen-2"] < hi
    assert 30 < hi - lo < 50 and hi - lo < raw_hi - raw_lo
    assert sb.ratings([r]) == (point, ci)
    a["se"] = 0
    _, zero_ci = sb.ratings([r])
    assert abs(zero_ci["gen-2"][1] - zero_ci["gen-2"][0]) < 1e-8


def test_aivat_fallback_and_unadjusted_matches():
    r = rel(3, 2, 0.47, 320)
    raw = sb.results([r])
    summary = {"pairs": 160, "mean": 0.55, "se": 0.01}
    for invalid in ({"se": -1}, {"se": 0.51}, {"se": 1.438}, {"mean": float("nan")},
                    {"mean": 53.189}, {"mean": 1.2}, {"mean": -0.2}, {"pairs": 80}, {"se": None}):
        r["gate"]["aivat"] = {**summary, **invalid}
        assert sb.results([r]) == raw
    r["gate"]["aivat"] = {**summary, "mean": 1.02}
    assert sb.results([r]) == [sb.Match("gen-3", "gen-2", 1.0, 320, 0.01)]
    r["gate"].update(aivat=summary, score_source="raw")
    assert sb.results([r]) == raw
    r["gate"]["score_source"] = "aivat"
    r["anchors"]["gen-1"] = {"score": 0.6, "games": 100, "aivat": summary}
    row = {"a": "gen-3", "b": "other", "score": 0.4, "games": 10, "aivat": summary}
    assert sb.results([r], [row]) == [sb.Match("gen-3", "gen-2", 0.55, 320, 0.01),
                                     sb.Match("gen-3", "gen-1", 0.6, 100),
                                     sb.Match("gen-3", "other", 0.4, 10)]


def test_every_rating_sits_inside_its_interval():
    """A long chain of promotion tests converges slowly: the point fit and every bootstrap refit run to convergence,
    so no rating lands outside its own 95% interval (the old fixed-iteration fit put the newest generations above it)."""
    rels = [rel(n, n - 1, 0.6, 400) for n in range(2, 18)]
    point, ci = sb.ratings(rels)
    assert all(ci[b][0] <= point[b] <= ci[b][1] for b in point)
    assert point["gen-17"] > point["gen-10"] > point["gen-2"] == 0


def test_history_records_and_replays(tmp_path):
    v = [vid(3, 2, "long", 300), vid(3, 2, "quick", 40)]
    v[1].update(slot="biggest win", why="Cowboy mirror, biggest win: +1500 hp")
    v.append({**vid(3, 2, "back", 150), "slot": "comeback", "why": "Cowboy mirror, best comeback: from -1230 hp"})
    v.append({**vid(3, 2, "cast", 80), "group": "cast", "matchup": "Wizard vs Cowboy", "new_side": "right, P2"})
    rels = [rel(2, 1, 0.7, 200), rel(3, 2, 0.55, 800, videos=v)]
    out = site(tmp_path, rels)
    records = read(out, "/hustlebot/records/")
    for text in ("Longest game", "300 turns", "Quickest knockout", "40 turns", "Biggest comeback", "−1,230 hp",
                 "Closest promotion", "55.0%", "Most decisive promotion", "70%", "Biggest promotion test", "800 games"):
        assert text in records, text
    replays = read(out, "/replays/")
    assert replays.count('class="rcard') == 5 and 'data-mu="Cowboy vs Wizard"' in replays  # its own character first
    assert 'data-slot="comeback"' in replays and 'name="gen"' in replays and "From −1,230 hp" in replays
    journey = read(out, "/hustlebot/")
    assert journey.count('class="tl-item') == 2 and 'class="chart"' in journey and "bots/g3/" in journey
    bot = read(out, "/bots/g3/")
    assert 'class="hm"' in bot and "Cowboy vs the cast" in bot and "played P2, right" in bot


def test_closest_win_slot_renders_beside_older_longest_win_releases(tmp_path):
    """Newer generations lead their featured games with the closest win; older releases keep "longest win". Both
    render with their own label, the Replays filter offers both, and each page's copy names the slot it shows."""
    new = {**vid(3, 2, "close", 210), "slot": "closest win", "why": "Cowboy mirror, closest win: won by 12 hp (210 turns)"}
    rels = [rel(2, 1, 0.7, 200), rel(3, 2, 0.55, 800, videos=[new])]
    out = site(tmp_path, rels)
    bot = read(out, "/bots/g3/")
    assert '<span class="slot">Closest win</span>' in bot and "Won by 12 hp (210 turns)" in bot
    assert "its closest win, biggest win" in bot and "longest win" not in bot.lower()
    old = read(out, "/bots/g2/")
    assert '<span class="slot">Longest win</span>' in old and "its longest win, biggest win" in old
    replays = read(out, "/replays/")
    assert 'data-slot="closest win"' in replays and 'data-slot="longest win"' in replays
    assert 'value="closest win"' in replays and 'value="longest win"' in replays
    assert "closest win or longest win, biggest win" in replays
    assert "Longest game" in read(out, "/hustlebot/records/")  # the record book's own record is unchanged


def test_playing_the_cast_renders_beside_older_cowboy_vs_the_cast_releases(tmp_path):
    """Newer releases' cast games show the new generation playing each character against any; older ones (g10-g23)
    show it playing Cowboy against each character. Each bot page names its own kind; Replays describes both."""
    old = {**vid(3, 2, "oldcast", 80), "group": "cast", "matchup": "Wizard vs Cowboy", "new_side": "right, P2",
           "slot": "biggest win", "why": "Cowboy vs Wizard, biggest win: +500 hp"}
    new = {**vid(4, 3, "newcast", 90), "group": "cast", "matchup": "Robot vs Ninja", "new_side": "right, P2",
           "slot": "worst loss", "why": "Ninja vs Robot, worst loss: lost by 300 hp", "result": "loss"}
    rels = [rel(2, 1, 0.7, 200), rel(3, 2, 0.6, 400, videos=[vid(3, 2, "a"), old]),
            rel(4, 3, 0.55, 800, videos=[vid(4, 3, "a"), new])]
    out = site(tmp_path, rels)
    g3, g4 = read(out, "/bots/g3/"), read(out, "/bots/g4/")
    assert "<summary>Cowboy vs the cast · 1 games</summary>" in g3 and "Playing the cast" not in g3
    assert "<summary>Playing the cast · 1 games</summary>" in g4 and "Lost by 300 hp" in g4
    assert 'data-mu="Ninja vs Robot"' in g4  # the new generation's own character first
    replays = read(out, "/replays/")
    assert "from g10 on, Cowboy against the rest of the cast, and from g4 on, the new generation playing" in replays


def test_replay_labels_follow_the_seats_not_the_generations(tmp_path):
    """User, 11/25: each side's label is in its seat's in-game colour, P1 (left) first, so a seat-swapped game reads
    the way it plays. g3 played P2 (Cowboy) against g2's Wizard on P1: g2 Wizard is the P1 label, g3 Cowboy the P2."""
    swapped = {**vid(3, 2, "cast", 80), "slot": "closest win", "group": "cast", "matchup": "Wizard vs Cowboy", "new_side": "right, P2"}
    assert sb.by_seat({**swapped, "bots": ("gen-3", "gen-2")}) == [("p1", "gen-2", "Wizard"), ("p2", "gen-3", "Cowboy")]
    assert sb.by_seat({**vid(3, 2, "a"), "bots": ("gen-3", "gen-2")}) == [("p1", "gen-3", "Cowboy"), ("p2", "gen-2", "Cowboy")]
    out = site(tmp_path, [rel(2, 1, 0.7, 200), rel(3, 2, 0.55, 800, videos=[swapped])])
    card = re.search(r'<p class="fight">(.*?)</p>', read(out, "/replays/")).group(1)
    assert re.fullmatch(r'<span class="p1"[^>]*><b>g2</b> Wizard</span><span class="vs">vs</span>'
                        r'<span class="p2"[^>]*><b>g3</b> Cowboy</span>', card), card
    hero = re.search(r'<p class="vsline">(.*?)</p>', read(out, "/")).group(1)
    assert hero.index('class="p1"') < hero.index('class="p2"') and "g2 <small>Wizard</small>" in hero
    css = (ROOT / "site" / "style.css").read_text(encoding="utf-8")
    assert ".vsline .p1, .fight .p1 { color: var(--p1); }" in css and css.count("--p1:") == 3 and css.count("--p2:") == 3


def test_the_submit_page_is_the_hugging_face_form_once_open(tmp_path):
    """With --submit-open (or arena/submit.json open), /submit/ is the sign-in-and-upload form for the dataset; it
    names the spec's candidate set and features, and loads only the pinned huggingface.js."""
    src = tmp_path / "releases"
    src.mkdir()
    r = rel(2, 1, 0.7, 200)
    (src / "gen-2.json").write_text(json.dumps(r), encoding="utf-8")
    d = tmp_path / "docs"
    d.mkdir()
    for name, text in DOCS.items():
        (d / name).write_text(text, encoding="utf-8")
    arena = tmp_path / "arena"
    (arena / "results").mkdir(parents=True)
    (arena / "bots.json").write_text("[]", encoding="utf-8")
    (arena / "spec.json").write_text(json.dumps({"candidate_set": 7, "features": [3, 4], "search": "full"}),
                                     encoding="utf-8")
    (arena / "submit.json").write_text(json.dumps({"open": False, "hf_client_id": "cid-1",
                                                   "dataset": "org/subs"}), encoding="utf-8")
    out = tmp_path / "_site"
    sb.build(src, d, out, arena, "https://example.org/yomibench")
    assert "Submissions are paused" in read(out, "/submit/")
    sb.build(src, d, out, arena, "https://example.org/yomibench", submit_open=True)
    page = read(out, "/submit/")
    assert 'data-client-id="cid-1"' in page and 'data-dataset="org/subs"' in page and "candidate set 7" in page
    assert "@huggingface/hub@2.17.10/+esm" in page and "Sign in with Hugging Face" in page
    assert 'data-slot="value"' in page and 'data-slot="policy"' not in page
    assert 'data-slot="style"' in page and 'id="style-schema"' in page and "decodeGodotStyle" in page
    assert "bots/${name}/value.npz" in page and "bots/${name}/style.json" in page and "Full search" in page
    assert "@@" not in page and 'href="../enter/training/"' in page
    enter = read(out, "/enter/")
    assert "Full search" in enter and "Every bot runs the same full search." in enter and "Train a policy net" not in enter


def test_directed_25_cell_heatmap_and_uniform_caption(tmp_path):
    """When gate.directed_matchups is present, heatmap() renders all 25 directed (me -> opp) cells with zero empty
    boxes, axis label 'gN ↓ · gM →', and a caption matching whether a uniform match or promotion gate is shown."""
    r = rel(22, 21, 0.57, 320)
    dm = {f"{a} vs {b}": {"score": 0.625, "games": 8} for a in sb.CHARACTERS for b in sb.CHARACTERS}
    r["gate"]["directed_matchups"] = {"source": "uniform", "games": 200, "matchups": dm}
    hm = sb.heatmap(r, "g22 vs g21")
    assert "g22 ↓ · g21 →" in hm
    assert "hmc none" not in hm
    assert hm.count('class="hmc ') == 25
    assert "g22 as Cowboy vs g21 as Ninja" in hm
    assert "under 8 games" not in hm  # all 25 cells have 8 games: no hatched cells
    cap = sb.heatmap_caption(r, full_opp=True)
    assert "uniform 200-game match" in cap and "g22's character down the side" in cap

    # Promotion-gate directed fallback caption
    r["gate"]["directed_matchups"]["source"] = "gate"
    assert "promotion test" in sb.heatmap_caption(r, full_opp=False)

    # Legacy release without directed_matchups still renders P1/P2 fallback cleanly
    del r["gate"]["directed_matchups"]
    r["gate"]["matchups"] = {"Cowboy vs Ninja": {"score": 0.6, "games": 20}, "Ninja vs Cowboy": {"score": 0.55, "games": 20}}
    legacy = sb.heatmap(r, "g22 vs g21")
    assert "P1 ↓ · P2 →" in legacy and "hmc none" in legacy


def test_the_play_page_stays_hidden_until_a_current_mod_ships(tmp_path):
    """While PLAY_PUBLIC is off, no page links to /play/ (nav, hero, cards, footer) and /play/ redirects to the Arena."""
    assert sb.PLAY_PUBLIC is False
    out = site(tmp_path, [rel(2, 1, 0.7, 200), rel(3, 2, 0.6, 200)], docs={**DOCS, "PLAYING.md": "# Play\n"})
    assert "url=../" in read(out, "/play/")
    for page in out.rglob("*.html"):
        if page.parent.name != "play":
            assert not re.search(r'href="[^"]*play/"', page.read_text(encoding="utf-8")), page


def test_directed_grid_names_its_own_opponent_when_pinned(tmp_path):
    """A uniform grid played against a pinned anchor (g23's against g21, not its promotion opponent g22) is labelled
    with the grid's own opponent; the promotion test still names g22."""
    r = rel(23, 22, 0.59, 320)
    dm = {f"{a} vs {b}": {"score": 0.6, "games": 16} for a in sb.CHARACTERS for b in sb.CHARACTERS}
    r["gate"]["directed_matchups"] = {"source": "uniform", "games": 400, "opponent_generation": 21, "matchups": dm}
    assert sb.grid_opponent(r) == 21
    hm = sb.heatmap(r, "g23 vs g21")
    assert "g23 ↓ · g21 →" in hm and "g23 as Cowboy vs g21 as Ninja" in hm and "g22" not in hm
    cap = sb.heatmap_caption(r, full_opp=False)
    assert "uniform 400-game match against g21" in cap and "g21's across the top" in cap and "g22" not in cap
    assert "uniform-25: 60%" in cap
    # Without the field (g22's release), the grid's opponent is the promotion opponent
    del r["gate"]["directed_matchups"]["opponent_generation"]
    assert sb.grid_opponent(r) == 22 and "g23 ↓ · g22 →" in sb.heatmap(r, "x")


def test_uniform25_win_rate_on_grid_only(tmp_path):
    """Generations with a full 25-cell directed_matchups grid show their unweighted Uniform-25 win rate on the
    matchup grid (caption + legend), without duplicating a second win-rate tile in the page header; partial grids omit it."""
    # 24 cells at 0.50 (10 games each) + 1 cell at 1.00 (100 games): pooled=0.647, Uniform-25=(24*0.5+1.0)/25=0.52
    dm = {f"{a} vs {b}": {"score": 0.5, "games": 10} for a in sb.CHARACTERS for b in sb.CHARACTERS}
    dm["Cowboy vs Cowboy"] = {"score": 1.0, "games": 100}
    r26 = rel(26, 25, 0.647, 340)
    r26["gate"]["directed_matchups"] = {"source": "gate", "games": 340, "matchups": dm}
    # Partial 24-cell grid on g25 should not show a Uniform-25 readout
    dm_partial = {k: v for k, v in dm.items() if k != "Robot vs Wizard"}
    r25 = rel(25, 24, 0.57, 320)
    r25["gate"]["directed_matchups"] = {"source": "gate", "games": 330, "matchups": dm_partial}
    out = site(tmp_path, [r25, r26])
    p26 = read(out, "/bots/g26/")
    assert "Uniform-25 win rate" not in p26
    assert "Uniform-25: <b>52%</b>" in p26
    assert "uniform-25: 52% across all 25 pairings" in p26
    p25 = read(out, "/bots/g25/")
    assert "Uniform-25:" not in p25 and "uniform-25:" not in p25


def test_aivat_promotion_section_and_release_passthrough(tmp_path):
    """site_release.release() passes sanitized gate.aivat from a card, and build.py renders the Overall + 5-character
    AIVAT section on /bots/gN/ (and omits it when absent)."""
    spec = importlib.util.spec_from_file_location("site_release", ROOT / "tools" / "site_release.py")
    sr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sr)
    card = {"checkpoint": "r3-g27", "opponent": "generation 26 (r3-g26)", "promoted": "2026-12-07T13:50:00Z",
            "model": "x.npz", "settings": "ranked", "candidate_set": 7, "games_trained": {"total": 1000},
            "vs_opponent": {"pooled": {"score": 0.51, "games": 320}},
            "aivat": {
                "pairs": 160, "mean": 0.55627, "se": 0.01363,
                "mirror": {"pairs": 29, "mean": 0.53489, "se": 0.02571},
                "characters": {
                    "Cowboy": {"pairs": 93, "mean": 0.54777, "se": 0.01651},
                    "Ninja": {"pairs": 45, "mean": 0.58434, "se": 0.02783},
                    "Wizard": {"pairs": 45, "mean": 0.54598, "se": 0.03227},
                    "Mutant": {"pairs": 45, "mean": 0.53677, "se": 0.02053},
                    "Robot": {"pairs": 45, "mean": 0.57143, "se": 0.02616},
                    "UnknownChar": {"pairs": 10, "mean": 0.9, "se": 0.1},
                },
            }}
    rel_, _ = sr.release(card)
    assert rel_["gate"]["aivat"]["pairs"] == 160
    assert "UnknownChar" not in rel_["gate"]["aivat"]["characters"]
    assert len(rel_["gate"]["aivat"]["characters"]) == 5

    r26 = rel(26, 25, 0.55, 320)
    r27 = rel(27, 26, 0.51, 320)
    r27["gate"]["aivat"] = rel_["gate"]["aivat"]
    r27["gate"]["directed_matchups"] = {
        "source": "gate", "games": 320,
        "matchups": {f"{a} vs {b}": {"score": 0.5, "games": 10} for a in sb.CHARACTERS for b in sb.CHARACTERS},
    }
    out = site(tmp_path, [r26, r27])
    assert "overall AIVAT-adjusted score" in read(out, "/hustlebot/")
    home = read(out, "/")
    assert "55.7%" in home and "AIVAT uniform · vs g26 · 320 games" in home
    p27 = read(out, "/bots/g27/")
    assert "55.7%" in p27 and "AIVAT uniform · vs g26 · 320 games" in p27
    assert "Promotion score by character (AIVAT)" in p27
    assert "uniform across all 5 characters: 55.7%, overall 55.6% ± 1.4%" in p27
    assert "mirrors 53.5% ± 2.6% (29 pairs)" in p27
    assert "Record by matchup in its promotion test" not in p27  # single clean view: no duplicate raw gate grid
    for c, s in (("Cowboy", "54.8%"), ("Ninja", "58.4%"), ("Wizard", "54.6%"), ("Mutant", "53.7%"), ("Robot", "57.1%")):
        assert f"as {c}" in p27 and s in p27
    p26 = read(out, "/bots/g26/")
    assert "Promotion score by character (AIVAT)" not in p26

    # When per-cell AIVAT matchups are present, render ONE color-coded 5x5 AIVAT heatmap + Overall column (no separate bar section)
    card["aivat"]["matchups"] = {
        f"{a}-{b}": {"mean": 0.58 if a == "Ninja" else 0.52, "se": 0.04, "games": 10}
        for a in sb.CHARACTERS for b in sb.CHARACTERS
    }
    rel_grid, _ = sr.release(card)
    assert len(rel_grid["gate"]["aivat"]["matchups"]) == 25
    r27_grid = rel(27, 26, 0.51, 320)
    r27_grid["gate"]["aivat"] = rel_grid["gate"]["aivat"]
    gdir = tmp_path / "with-grid"
    gdir.mkdir()
    p27g = read(site(gdir, [r26, r27_grid]), "/bots/g27/")
    assert "Record by character matchup (AIVAT)" in p27g
    assert '<th scope="col">Overall</th>' in p27g
    assert "<b>58.4</b>" in p27g and "AIVAT uniform: <b>55.7%</b>" in p27g
    assert "Promotion score by character (AIVAT)" not in p27g  # zero duplicate tables


def test_arena_h2h_matrix_heatmap_switcher_and_house_arena_opponents(tmp_path):
    """Arena home shows the N x N H2H matrix; bot pages (including house bots like g26) show Arena opponents,
    Arena showcase replays on both participants' pages, and a 5x5 colored Arena heatmap + Overall column with
    an opponent switcher when multiple Arena opponents exist."""
    rels = [rel(25, 24, 0.57, 320), rel(26, 25, 0.59, 320)]
    arena = tmp_path / "arena"
    (arena / "results").mkdir(parents=True)
    spec = {"format": 1, "evaluation": "2.1.0", "candidate_set": 7, "search": "full",
            "characters": list(sb.CHARACTERS), "match_settings": {"stage_width": 600}}
    (arena / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    sh = sb.spec_hash(spec)
    (arena / "bots.json").write_text(json.dumps([
        {"name": "alpha-bot", "owner": "alice", "entered_utc": "2026-12-07T00:00:00Z"},
        {"name": "beta-bot", "owner": "bob", "entered_utc": "2026-12-07T00:00:00Z"},
    ]), encoding="utf-8")
    mus_25 = {f"{a} vs {b}": {"score": 0.6 if a == "Ninja" else 0.5, "games": 8}
              for a in sb.CHARACTERS for b in sb.CHARACTERS}
    rows = [
        {"a": "gen-26", "b": "alpha-bot", "score": 0.70, "games": 200, "spec": sh, "matchups": mus_25},
        {"a": "gen-26", "b": "beta-bot", "score": 0.80, "games": 200, "spec": sh, "matchups": mus_25},
        {"a": "alpha-bot", "b": "beta-bot", "score": 0.65, "games": 200, "spec": sh, "matchups": mus_25},
    ]
    (arena / "results" / "ranked.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    src = tmp_path / "releases"
    src.mkdir()
    for r in rels:
        (src / f"gen-{r['generation']}.json").write_text(json.dumps(r), encoding="utf-8")
        for v in r["videos"]:
            (src / v["file"]).write_bytes(b"mp4")
    am = {"format": 1, "videos": [
        {"file": "arena-alpha-bot-vs-gen-26-closest-win.mp4", "bot": "alpha-bot", "opponent": "gen-26",
         "slot": "closest win", "why": "Cowboy mirror, closest win: won by 10 hp (100 turns)",
         "matchup": "Cowboy vs Cowboy", "result": "win", "turns": 100, "new_side": "left, P1",
         "group": "featured", "spec": sh, "utc": "2026-12-07T14:00:00Z"},
        {"file": "arena-alpha-bot-vs-beta-bot-closest-win.mp4", "bot": "alpha-bot", "opponent": "beta-bot",
         "slot": "closest win", "why": "Ninja mirror, closest win: won by 25 hp (120 turns)",
         "matchup": "Ninja vs Ninja", "result": "win", "turns": 120, "new_side": "left, P1",
         "group": "featured", "spec": sh, "utc": "2026-12-07T14:05:00Z"},
    ]}
    (src / "arena-replays.json").write_text(json.dumps(am), encoding="utf-8")
    for v in am["videos"]:
        (src / v["file"]).write_bytes(b"mp4")
    docs = tmp_path / "docs"
    docs.mkdir()
    for k, t in DOCS.items():
        (docs / k).write_text(t, encoding="utf-8")
    out = tmp_path / "_site"
    sb.build(src, docs, out, arena=arena)

    home = read(out, "/")
    assert "Arena matchup matrix" in home and 'aria-label="Arena head-to-head matrix"' in home
    assert "alpha-bot scored 65% vs beta-bot" in home

    p26 = read(out, "/bots/g26/")
    assert "alpha-bot" in p26 and "beta-bot" in p26 and '<span class="era">Arena</span>' in p26
    assert "<h2>Arena matches</h2>" in p26 and "arena-alpha-bot-vs-gen-26-closest-win.mp4" in p26
    assert '<div class="mus">' not in p26
    assert 'aria-label="Arena opponent"' in p26 and "All opponents" in p26
    assert '<th scope="col">Overall</th>' in p26

    pbeta = read(out, "/bots/beta-bot/")
    assert "<h2>beta-bot in action</h2>" in pbeta and "arena-alpha-bot-vs-beta-bot-closest-win.mp4" in pbeta
    assert "<select data-rp-select" not in pbeta  # single opponent needs no dropdown
    assert 'aria-label="Arena opponent"' in pbeta and '<div class="mus">' not in pbeta

    palpha = read(out, "/bots/alpha-bot/")
    assert "<h2>alpha-bot in action</h2>" in palpha
    assert "<h2>Arena matches</h2>" not in palpha  # unified into one section
    assert "<select data-rp-select" in palpha and "vs g26 (1)" in palpha and "vs beta-bot (1)" in palpha
    assert 'data-rp-pane="rp-alpha-bot-0">' in palpha and 'data-rp-pane="rp-alpha-bot-1" hidden>' in palpha


def test_arena_replay_dropdown_and_homepage_cap(tmp_path):
    """Homepage Arena section caps at 4 cards (round-robin across pairings) and bot pages
    show one opponent at a time via a dropdown when a bot has replays against multiple opponents."""
    arena = tmp_path / "arena"
    (arena / "results").mkdir(parents=True)
    spec = {"format": 1, "evaluation": "2.1.0", "candidate_set": 7, "search": "full",
            "characters": list(sb.CHARACTERS), "match_settings": {"stage_width": 600}}
    (arena / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    sh = sb.spec_hash(spec)
    (arena / "house.json").write_text(json.dumps(["gen-26"]), encoding="utf-8")
    (arena / "bots.json").write_text(json.dumps([
        {"name": name, "owner": "tester", "entered_utc": "2026-12-07T00:00:00Z"}
        for name in ("alpha-bot", "beta-bot", "gamma-bot")
    ]), encoding="utf-8")
    rel26 = rel(26, 25, 0.58, 320)
    rows = [
        {"a": "gen-26", "b": "alpha-bot", "score": 0.70, "games": 200, "spec": sh},
        {"a": "gen-26", "b": "beta-bot", "score": 0.80, "games": 200, "spec": sh},
        {"a": "gen-26", "b": "gamma-bot", "score": 0.60, "games": 200, "spec": sh},
        {"a": "alpha-bot", "b": "beta-bot", "score": 0.65, "games": 200, "spec": sh},
    ]
    (arena / "results" / "ranked.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    src = tmp_path / "releases"
    src.mkdir()
    (src / "gen-26.json").write_text(json.dumps(rel26), encoding="utf-8")
    for v in rel26["videos"]:
        (src / v["file"]).write_bytes(b"mp4")
    # 3 pairings against gen-26 + 1 bot-vs-bot pairing, 2 replays each = 8 total Arena replays
    am_vids = []
    for idx, (a, b, ts) in enumerate([
        ("alpha-bot", "gen-26", "2026-12-07T10:00:00Z"),
        ("beta-bot", "gen-26", "2026-12-07T11:00:00Z"),
        ("gamma-bot", "gen-26", "2026-12-07T12:00:00Z"),
        ("alpha-bot", "beta-bot", "2026-12-07T13:00:00Z"),
    ]):
        for slot in ("closest win", "biggest win"):
            fname = f"arena-{a}-vs-{b}-{slot.replace(' ', '-')}.mp4"
            am_vids.append({
                "file": fname, "bot": a, "opponent": b, "slot": slot,
                "why": f"Cowboy mirror, {slot}", "matchup": "Cowboy vs Cowboy",
                "result": "win", "turns": 100 + idx, "new_side": "left, P1",
                "group": "featured", "spec": sh, "utc": ts,
            })
            (src / fname).write_bytes(b"mp4")
    (src / "arena-replays.json").write_text(json.dumps({"format": 1, "videos": am_vids}), encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    for k, t in DOCS.items():
        (docs / k).write_text(t, encoding="utf-8")
    out = tmp_path / "_site"
    sb.build(src, docs, out, arena=arena)

    home = read(out, "/")
    ar_sec = home.split("<h2>Arena matches in action</h2>", 1)[1].split("</section>", 1)[0]
    assert ar_sec.count('class="rcard') == 4
    # All 4 distinct pairings should appear once on the homepage (closest win from each)
    for fname in (
        "arena-alpha-bot-vs-beta-bot-closest-win.mp4",
        "arena-gamma-bot-vs-gen-26-closest-win.mp4",
        "arena-beta-bot-vs-gen-26-closest-win.mp4",
        "arena-alpha-bot-vs-gen-26-closest-win.mp4",
    ):
        assert fname in ar_sec

    # House bot g26 has 3 Arena opponents -> dropdown with 3 options, only first pane visible
    p26 = read(out, "/bots/g26/")
    assert "<h2>Arena matches</h2>" in p26
    assert 'data-rp-select' in p26
    assert "vs gamma-bot (2)" in p26 and "vs alpha-bot (2)" in p26 and "vs beta-bot (2)" in p26
    assert 'data-rp-pane="rp-gen-26-0">' in p26
    assert 'data-rp-pane="rp-gen-26-1" hidden>' in p26
    assert 'data-rp-pane="rp-gen-26-2" hidden>' in p26
    # House bot Arena cards preserve clickable links to the credited Arena bot
    p26_ar = p26.split("<h2>Arena matches</h2>", 1)[1].split("</section>", 1)[0]
    assert 'href="../../bots/alpha-bot/"' in p26_ar and 'href="../../bots/beta-bot/"' in p26_ar


def test_site_release_passes_the_grid_opponent_through():
    spec = importlib.util.spec_from_file_location("site_release", Path(__file__).resolve().parents[1] / "tools" / "site_release.py")
    sr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sr)
    card = {"checkpoint": "r3-g23", "opponent": "generation 22 (r3-g22)", "model": "x/abc.npz",
            "vs_opponent": {"pooled": {"score": 0.59, "games": 320}},
            "directed_matchups": {"source": "uniform", "games": 400, "opponent_generation": 21,
                                  "matchups": {"Cowboy-Ninja": {"score": 0.6, "games": 16}}}}
    rel_, _ = sr.release(card)
    assert rel_["opponent_generation"] == 22
    assert rel_["gate"]["directed_matchups"]["opponent_generation"] == 21
    assert rel_["gate"]["directed_matchups"]["matchups"] == {"Cowboy vs Ninja": {"score": 0.6, "ci95": None, "games": 16}}
    card["directed_matchups"].pop("opponent_generation")
    assert "opponent_generation" not in sr.release(card)[0]["gate"]["directed_matchups"]


def test_arena_replays_render_on_bot_pages_home_and_replays_with_anchor_fix(tmp_path):
    """Arena replay manifests (arena-*.json in releases) render on the entrant's page, the opponent's 'As the
    opponent' section, the homepage, and /replays/ (with Arena + bot filters) without moving the hero showcase
    or HustleBot's record book. Era 2 ratings anchor to the oldest house bot that actually played in this era."""
    rels = [rel(2, 1, 0.6, 200), rel(3, 2, 0.6, 200), rel(4, 3, 0.6, 200)]
    src = tmp_path / "releases"
    src.mkdir()
    for r in rels:
        (src / f"gen-{r['generation']}.json").write_text(json.dumps(r), encoding="utf-8")
        for v in r["videos"]:
            (src / v["file"]).write_bytes(b"\0")
    arena_manifest = {
        "format": 1,
        "videos": [
            {
                "file": "arena-sh4d0w_v1-vs-gen-4-closest.mp4",
                "bot": "sh4d0w_v1",
                "opponent": "gen-4",
                "slot": "closest win",
                "why": "Cowboy vs Ninja, closest win: won by 10 hp (150 turns)",
                "matchup": "Cowboy vs Ninja",
                "result": "win",
                "turns": 150,
                "new_side": "left, P1",
                "group": "featured",
                "utc": "2026-12-07T14:00:00Z",
            },
            {
                "file": "arena-sh4d0w_v1-vs-gen-4-loss.mp4",
                "bot": "sh4d0w_v1",
                "opponent": "gen-4",
                "slot": "worst loss",
                "why": "Robot vs Wizard, worst loss: lost by 800 hp (90 turns)",
                "matchup": "Robot vs Wizard",
                "result": "loss",
                "turns": 90,
                "new_side": "right, P2",
                "group": "featured",
                "utc": "2026-12-07T14:00:00Z",
            },
        ],
    }
    (src / "arena-replays.json").write_text(json.dumps(arena_manifest), encoding="utf-8")
    for v in arena_manifest["videos"]:
        (src / v["file"]).write_bytes(b"\0")
        (src / Path(v["file"]).with_suffix(".jpg").name).write_bytes(b"\xff\xd8")
    d = tmp_path / "docs"
    d.mkdir()
    for name, text in DOCS.items():
        (d / name).write_text(text, encoding="utf-8")
    arena = tmp_path / "arena"
    (arena / "results").mkdir(parents=True)
    # gen-2 is in house.json with no Era 2 games; only gen-4 played Era 2 -> Era 2 ladder must anchor on gen-4!
    (arena / "house.json").write_text(json.dumps({"gen-2": "a" * 64, "gen-4": "b" * 64}), encoding="utf-8")
    (arena / "bots.json").write_text(json.dumps([
        {"name": "sh4d0w_v1", "owner": "tester", "digest": "c" * 64, "settings": {}, "entered_utc": "2026-12-07",
         "style": {"character_color": "#fff6cf", "outline_color": "#e0162b"}},
    ]), encoding="utf-8")
    (arena / "results" / "ranked.jsonl").write_text(
        json.dumps({"a": "gen-4", "b": "sh4d0w_v1", "score": 0.7, "games": 100, "utc": "2026-12-07T14:00:00Z"}) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "_site"
    sb.build(src, d, out, arena, "https://example.org/yomibench")

    # Entrant's bot page shows its featured Arena replays
    bot_page = read(out, "/bots/sh4d0w_v1/")
    assert "sh4d0w_v1 in action" in bot_page and "arena-sh4d0w_v1-vs-gen-4-closest.mp4" in bot_page
    assert "Featured Arena matches, replayed in the real game" in bot_page
    assert "arena-sh4d0w_v1-vs-gen-4-loss.mp4" in bot_page

    # House bot's page shows Arena matches in its own visible 'Arena matches' section
    g4_page = read(out, "/bots/g4/")
    assert "Arena matches" in g4_page and "arena-sh4d0w_v1-vs-gen-4-closest.mp4" in g4_page

    # Homepage shows Arena matches section but keeps hero showcase on HustleBot
    home = read(out, "/")
    assert "Arena matches in action" in home and "arena-sh4d0w_v1-vs-gen-4-closest.mp4" in home
    h0 = home.index('class="hero')
    hero = home[h0:home.index("</section>", h0)]
    assert "sh4d0w_v1" not in hero

    # /replays/ includes Arena matches and exposes Arena + prefixed bot filter options (no numeric collision)
    replays = read(out, "/replays/")
    assert 'data-arena="1"' in replays and 'value="arena"' in replays and 'value="b:sh4d0w_v1"' in replays
    assert 'data-bots="b:sh4d0w_v1|g:4"' in replays
    assert "arena-sh4d0w_v1-vs-gen-4-closest.mp4" in replays
    assert (out / "media" / "arena-sh4d0w_v1-vs-gen-4-closest.mp4").exists()
    assert (out / "media" / "arena-sh4d0w_v1-vs-gen-4-closest.jpg").exists()

    # Record book stays HustleBot-only
    records = read(out, "/hustlebot/records/")
    assert "sh4d0w_v1" not in records

    # Arena ladder anchored gen-4 at its house rating (> 100), not 0
    point, _ = sb.ratings(rels)
    expected_g4 = f"{point['gen-4']:.0f}"
    ladder = home[home.index('class="ladder arenaladder"'):home.index("</section>", home.index('class="ladder arenaladder"'))]
    assert f"<b>{expected_g4}</b>" in ladder and point["gen-4"] > 100


def test_arena_replays_edge_cases_and_safety(tmp_path):
    """Malformed manifests, traversal filenames, unknown bots without pages, duplicate manifest IDs,
    and Arena-only builds (no house releases) are handled safely with zero broken links."""
    src = tmp_path / "releases"
    src.mkdir()
    (tmp_path / "secret.mp4").write_bytes(b"secret")
    (src / "arena-bad.json").write_text("{not json", encoding="utf-8")
    (src / "arena-one.json").write_text(json.dumps({
        "format": 1,
        "videos": [
            {"file": "arena-ghost-a.mp4", "bot": "ghost-bot", "opponent": "gen-4", "slot": "closest win",
             "why": "Cowboy mirror: won by 5 hp", "matchup": "Cowboy vs Cowboy", "result": "win", "new_side": "left, P1",
             "utc": "2026-12-07T14:00:00Z"},
            {"file": "../secret.mp4", "bot": "ghost-bot", "opponent": "gen-4", "slot": "closest win",
             "why": "Cowboy mirror: traversal", "matchup": "Cowboy vs Cowboy", "result": "win", "new_side": "left, P1"},
            {"file": 'bad"name.mp4', "bot": "ghost-bot", "opponent": "gen-4", "slot": "closest win",
             "why": "Cowboy mirror: quote", "matchup": "Cowboy vs Cowboy", "result": "win", "new_side": "left, P1"},
        ],
    }), encoding="utf-8")
    (src / "arena-two.json").write_text(json.dumps({
        "format": 1,
        "videos": [
            {"file": "arena-ghost-b.mp4", "bot": "ghost-bot", "opponent": "gen-4", "slot": "biggest win",
             "why": "Cowboy mirror: +900 hp", "matchup": "Cowboy vs Cowboy", "result": "win", "new_side": "right, P2",
             "utc": "2026-12-07T15:00:00Z"},
        ],
    }), encoding="utf-8")
    (src / "arena-ghost-a.mp4").write_bytes(b"\0")
    (src / "arena-ghost-b.mp4").write_bytes(b"\0")

    d = tmp_path / "docs"
    d.mkdir()
    for name, text in DOCS.items():
        (d / name).write_text(text, encoding="utf-8")
    arena = tmp_path / "arena"
    (arena / "results").mkdir(parents=True)
    (arena / "bots.json").write_text("[]", encoding="utf-8")
    out = tmp_path / "_site"
    # Empty house releases + unknown bot in Arena manifest must still build cleanly with zero broken links
    sb.build(src, d, out, arena, "https://example.org/yomibench")

    replays = read(out, "/replays/")
    assert "secret.mp4" not in replays and not (out / "secret.mp4").exists()
    assert 'bad"name.mp4' not in replays
    assert 'id="arena-ghost-bot-1"' in replays and 'id="arena-ghost-bot-1-2"' in replays
    # ghost-bot has no /bots/ghost-bot/ page, so the card omits the link rather than 404ing
    assert "/bots/ghost-bot/" not in replays
    # Newer utc (arena-ghost-b.mp4) appears first on both /replays/ and /
    assert replays.index("arena-ghost-b.mp4") < replays.index("arena-ghost-a.mp4")
    home = read(out, "/")
    assert home.index("arena-ghost-b.mp4") < home.index("arena-ghost-a.mp4")


def test_cumulative_games_passthrough_and_site_rendering(tmp_path):
    """site_release passes positive int/dict cumulative_games and drops invalid values; build.py uses cumulative_games
    for the hero, /hustlebot/ total strip, /bots/gN/ tile, timeline/table, and era-by-era deltas instead of summing
    overlapping sliding training windows."""
    spec = importlib.util.spec_from_file_location("site_release", ROOT / "tools" / "site_release.py")
    sr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sr)
    base_card = {"checkpoint": "r3-g29", "opponent": "generation 28 (r3-g28)", "promoted": "2026-12-09T15:48:16Z",
                 "model": "x.npz", "settings": "ranked", "candidate_set": 7, "games_trained": {"total": 120000},
                 "vs_opponent": {"pooled": {"score": 0.57, "games": 320}}}
    rel_dict, _ = sr.release({**base_card, "cumulative_games": {"total": 1800000, "fleet": 1700000, "spot": 60000}})
    assert rel_dict["cumulative_games"] == 1800000
    rel_int, _ = sr.release({**base_card, "cumulative_games": 500000})
    assert rel_int["cumulative_games"] == 500000
    for bad in (None, 0, -5, True, "120000", {"total": 0}):
        rel_bad, _ = sr.release({**base_card, "cumulative_games": bad})
        assert "cumulative_games" not in rel_bad

    # Three generations across two eras, each with a 120k sliding window:
    # sum(games_trained) would be 360k, but cumulative_games is 260k (era 1) -> 1.80M (era 2, delta 1.54M).
    r1 = rel(1, 0, 0.70, 200, era=("standard", 4))
    r1["games_trained"] = 120000
    r1["cumulative_games"] = 260000
    r2 = rel(2, 1, 0.60, 320, era=("ranked", 7))
    r2["games_trained"] = 120000
    r2["cumulative_games"] = 1200000
    r3 = rel(3, 2, 0.57, 320, era=("ranked", 7))
    r3["games_trained"] = 120000
    r3["cumulative_games"] = 1800000

    out = site(tmp_path, [r1, r2, r3])
    home = read(out, "/")
    assert "Learned from 1.80M games against itself." in home

    hb = read(out, "/hustlebot/")
    assert "<b>1.80M</b><span>self-play games trained on</span>" in hb
    assert "1.80M self-play games" in hb
    assert '1.80M<span class="ci">120k window</span>' in hb

    b3 = read(out, "/bots/g3/")
    assert "1.80M" in b3 and "120k in its training window" in b3

    rec = read(out, "/hustlebot/records/")
    # Era 1: 260k unique; Era 2: 1,800,000 - 260,000 = 1,540,000 -> 1.54M unique (not 240k window sum)
    assert '<td class="num hide-s">1.54M</td>' in rec
    assert '<td class="num hide-s">260k</td>' in rec

    # Mixed releases (only newest has cumulative_games): hero, strip and g3 tile show 1.80M, while timeline/table
    # and Era-by-era stay on window counts so one era isn't credited with the entire lifetime total.
    m1 = rel(1, 0, 0.70, 200, era=("standard", 4))
    m1["games_trained"] = 120000
    m2 = rel(2, 1, 0.60, 320, era=("ranked", 7))
    m2["games_trained"] = 120000
    m3 = rel(3, 2, 0.57, 320, era=("ranked", 7))
    m3["games_trained"] = 120000
    m3["cumulative_games"] = 1800000

    mixed_dir = tmp_path / "mixed"
    mixed_dir.mkdir()
    mout = site(mixed_dir, [m1, m2, m3])
    assert "Learned from 1.80M games against itself." in read(mout, "/")
    mhb = read(mout, "/hustlebot/")
    assert "<b>1.80M</b><span>self-play games trained on</span>" in mhb
    assert "1.80M self-play games" not in mhb
    assert "120k window" not in mhb
    assert "1.80M" in read(mout, "/bots/g3/")
    mrec = read(mout, "/hustlebot/records/")
    assert '<td class="num hide-s">240k</td>' in mrec
    assert '<td class="num hide-s">1.80M</td>' not in mrec


def test_profile_featured_caption_distinguishes_mirror_only_and_mixed(tmp_path):
    """Profile 'in action' caption says 'Cowboy mirror games' only when every featured clip is a Cowboy mirror
    (g1-g24), and 'Featured games' when featured clips span mixed matchups (g25+); /replays/ non-Arena lead
    drops 'in the Cowboy mirror' once mixed featured clips are present."""
    # Mirror-only generation (g1): keeps "Cowboy mirror games"
    r1 = rel(1, 0, 0.70, 200)
    r1["videos"] = [
        {**vid(1, 0, "close", 120), "slot": "closest win", "matchup": "Cowboy vs Cowboy"},
        {**vid(1, 0, "big", 90), "slot": "biggest win", "matchup": "Cowboy vs Cowboy"},
        {**vid(1, 0, "back", 150), "slot": "comeback", "matchup": "Cowboy vs Cowboy"},
        {**vid(1, 0, "loss", 110), "slot": "worst loss", "matchup": "Cowboy vs Cowboy", "result": "loss"},
    ]
    mirror_only_dir = tmp_path / "mirror-only"
    mirror_only_dir.mkdir()
    mout = site(mirror_only_dir, [r1])
    b1_only = read(mout, "/bots/g1/")
    assert "Cowboy mirror games from the test that promoted it: its closest win" in b1_only
    assert "Featured games from the test that promoted it" not in b1_only
    assert "in the Cowboy mirror" in read(mout, "/replays/")

    # Mixed-matchup generation (g2) alongside mirror-only g1:
    r2 = rel(2, 1, 0.563, 320)
    r2["videos"] = [
        {**vid(2, 1, "close", 115), "slot": "closest win", "matchup": "Mutant vs Cowboy", "new_side": "right, P2"},
        {**vid(2, 1, "big", 88), "slot": "biggest win", "matchup": "Cowboy vs Wizard", "new_side": "left, P1"},
        {**vid(2, 1, "back", 140), "slot": "comeback", "matchup": "Ninja vs Cowboy", "new_side": "right, P2"},
        {**vid(2, 1, "loss", 102), "slot": "worst loss", "matchup": "Mutant vs Cowboy", "new_side": "left, P1", "result": "loss"},
    ]
    mixed_dir = tmp_path / "mixed"
    mixed_dir.mkdir()
    out = site(mixed_dir, [r1, r2])

    b1 = read(out, "/bots/g1/")
    assert "Cowboy mirror games from the test that promoted it: its closest win" in b1
    b2 = read(out, "/bots/g2/")
    assert "Featured games from the test that promoted it: its closest win" in b2
    assert "Cowboy mirror games from the test that promoted it" not in b2
    # Clips and scores preserved verbatim
    for fname in ("gen-2-close.mp4", "gen-2-big.mp4", "gen-2-back.mp4", "gen-2-loss.mp4"):
        assert fname in b2
    assert "56%" in b2
    # /replays/ non-Arena lead omits stale "in the Cowboy mirror" when mixed featured clips exist
    assert "in the Cowboy mirror" not in read(out, "/replays/")
