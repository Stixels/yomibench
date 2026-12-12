"""Electric static output for the public Pages build. No deployed-site scrape or prior build required."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from electric_history import history, _standings
from electric_social import render_cards

ROOT = Path(__file__).parent / "electric"
# Add each store's public listing when that edition ships. Empty links keep the preview available.
LISTINGS = {"Steam Workshop": "", "mod.io": ""}
PATHS = {
    "home": "/",
    "arena": "/arena/",
    "arena/history": "/arena/history/",
    "training": "/hustlebot/",
    "records": "/hustlebot/records/",
    "method": "/hustlebot/how-it-works/",
    "build": "/enter/",
    "setup": "/enter/setup/",
    "train": "/enter/training/",
    "submit": "/submit/",
    "play": "/play/",
    "replays": "/replays/",
}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def text(node):
    return " ".join(node.stripped_strings).replace("\xa0", " ") if node else ""


def replay_data(sb, vids):
    out = []
    seen = set()
    for v in vids:
        file = sb._safe_media_file(v["file"])
        if not file or file in seen:
            raise ValueError("Each public replay needs a unique media file")
        seen.add(file)
        bots = [sb.short(b) for b in v["bots"]]
        sides = list(zip(bots, sb.sides(v)))
        if (v.get("new_side") or "").startswith("right"):
            sides.reverse()
        slot = v.get("slot") or ""
        out.append(
            dict(
                file=file,
                slug=digest(file),
                legacy=v["id"],
                poster=v["poster"],
                focus=bots[0],
                sides=sides,
                group=v.get("group"),
                arena=bool(v.get("arena")),
                spec=v.get("spec", ""),
                result=(v.get("result") or "").lower(),
                slot=sb.SLOTS.get(slot, slot.capitalize()),
                moment=sb.moment(v),
                dur=sb.clock(v.get("seconds")),
                turns=sb.turns_of(v) or "",
            )
        )
    return out


def profile(html, name, fights):
    doc = BeautifulSoup(html, "html.parser")
    tiles = [
        [text(tile.select_one("." + key)) for key in ("tname", "tval", "tsub")]
        for tile in doc.select(".tiles .tile")
        if tile.select_one(".tname")
    ]
    tables = []
    for sec in doc.select("section"):
        for table in sec.select("table"):
            caption = text(sec.select_one("h2"))
            if table.has_attr("aria-label") and sec.select_one(".seg"):
                caption = table["aria-label"]
            tables.append([caption, text(sec.select_one(".small")), str(table)])
    featured = [
        i for i, v in enumerate(fights) if v["focus"] == name and not v["arena"] and v["group"] == "featured"
    ]
    return dict(
        info=text(doc.select_one(".bothead .small")),
        colors=[node["title"] for node in doc.select(".bothead .styletag .swatch[title]")
                if re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", node["title"])],
        notes=text(doc.select_one(".bothead .lead")),
        tiles=tiles,
        tables=tables,
        featured=featured,
    )


def make_data(sb, routes, arena, spec, opened, rels, point, ci, ranked, rows, vids, book, trained, tests):
    fights = replay_data(sb, vids)
    index = {v["file"]: i for i, v in enumerate(fights)}
    published = [r["generation"] for r in rels]
    eras = {r["generation"]: sb.era_short(r["era"]) for r in rels}
    times = [
        [n, round(point[b]), *map(round, ci[b]), eras.get(n, "Before published releases")]
        for n, b in sorted((sb.gen_of(b), b) for b in point if sb.is_house(b))
    ]
    active = sb.spec_hash(spec)
    arena_vids = [v for v in vids if v.get("arena")]
    past = history(arena, spec, arena_vids, sb, point)
    board = _standings(rows, sb, point) if rows else dict(ladder=[], scores=[], bots=[], records={})
    ladder = board.pop("ladder")
    ladder.extend([sb.short(b), sb.label(b), "", "", "—", "0"] for b in ranked if sb.short(b) not in board["bots"])
    picks = sb.pick_home_arena_replays([v for v in arena_vids if v.get("spec") == active])
    board.update(
        game=spec.get("game", {}).get("version", ""),
        era=sb.era_name(spec),
        spec=active,
        candidates=spec.get("candidate_set"),
        tag=sb.era_tag(spec),
        open=opened,
        starter=max((n for n in published if n <= sb.PUBLIC_WEIGHTS_MAX_GEN), default=None),
        picks=[index[v["file"]] for v in picks],
    )
    profiles = {}
    for path, (_, _, body) in routes.items():
        if path.startswith("/bots/"):
            name = path.split("/")[2]
            profiles[name] = profile(sb.resolve(body, path, False), name, fights)
    records = [
        [
            category,
            item["title"],
            item["value"],
            sb.label(item["holder"]),
            item["detail"],
            index.get((item.get("video") or {}).get("file")),
        ]
        for category, items in book.items()
        for item in items
    ]
    summary = {
        "promotions": len(rels),
        "self-play games trained on": sb.big_count(trained),
        "promotion-test games": f"{tests:,}",
    }
    docs = {}
    for key in ("method", "setup", "train"):
        path = PATHS[key]
        doc = BeautifulSoup(sb.resolve(routes[path][2], path, False), "html.parser").select_one("article.doc")
        if doc and doc.h1:
            doc.h1.decompose()
        # Keep copyable commands in sync with the pinned evaluation after an era change.
        for code in doc.select("pre code") if doc else ():
            cmd = code.get_text()
            if board["tag"]:
                cmd = re.sub(r"--branch arena-[0-9.]+", "--branch " + board["tag"], cmd)
            if board["candidates"]:
                cmd = re.sub(r"--candidate-set \d+", "--candidate-set " + str(board["candidates"]), cmd)
            code.string = cmd
        docs[key] = str(doc or "")
    return dict(
        arena=board,
        pastArenas=past,
        fights=fights,
        profiles=profiles,
        ladder=ladder,
        history=times,
        published=published,
        summary=summary,
        records=records,
        docs=docs,
        images={p.stem: "electric/assets/" + p.name for p in (ROOT / "assets").glob("*.png")},
        repo=sb.REPO,
        listings=LISTINGS,
        paths=PATHS,
        credits=sb.FOOT_CREDITS,
    )


def page_specs(sb, routes, data, out):
    latest = max(data["published"])
    cards = {}
    pages = {}
    for key, path in PATHS.items():
        title = {
            "home": "HustleBot",
            "arena": "YomiBench Arena",
            "arena/history": "Arena history",
            "play": "Get HustleBot" if any(LISTINGS.values()) else "HustleBot mod preview",
        }.get(key) or routes[path][0]
        subtitle = "Your Only Move Is HUSTLE"
        detail = "Watch matches · Explore the training history"
        if key == "home":
            detail = f"g{latest} · {data['summary']['self-play games trained on']} self-play games"
        elif key.startswith("arena"):
            detail = f"{data['arena']['era']} · Game {data['arena']['game']}"
        elif key == "play":
            detail = "Offline singleplayer · Five fighters"
        elif key == "replays":
            detail = f"{len(data['fights'])} matches · Filter by fighter, bot and result"
        slug = key.replace("/", "-")
        pages[path] = (key, slug)
        cards[slug] = dict(
            kind="arena" if key.startswith("arena") else "site", title=title, subtitle=subtitle, detail=detail
        )
    for name, p in data["profiles"].items():
        path = f"/bots/{name}/"
        slug = "bot-" + name
        pages[path] = ("bot/" + name, slug)
        metrics = {t[0]: t[1] for t in p["tiles"]}
        stats = [
            f"{label} {metrics[k]}"
            for k, label in (
                ("House rating", "Rating"),
                ("Arena rating", "Rating"),
                ("Promotion test", "Evaluation"),
                ("Self-play games", "Self-play"),
            )
            if k in metrics
        ]
        cards[slug] = dict(
            kind="model" if name.startswith("g") and name[1:].isdigit() else "arena",
            title=routes[path][0],
            subtitle=" · ".join(stats[:2]) or "YomiBench Arena",
            detail=" · ".join(stats[2:]) or "Matchups and replays",
        )
    for i, v in enumerate(data["fights"]):
        path = f"/replays/{v['slug']}/"
        slug = "fight-" + v["slug"]
        pages[path] = (f"watch/{i}", slug)
        cards[slug] = dict(
            kind="replay",
            title=" vs ".join(s[1] for s in v["sides"]),
            subtitle=" vs ".join(s[0] for s in v["sides"]),
            detail=" · ".join(
                x
                for x in (
                    "Arena" if v["arena"] else "Evaluation match",
                    f"{v['turns']} turns" if v["turns"] else "",
                    v["dur"],
                )
                if x
            ),
            poster=out / "media" / v["poster"] if v["poster"] else None,
        )
    return pages, cards


def write_electric(
    sb,
    out,
    routes,
    notfound,
    site_url,
    redirects,
    arena,
    spec,
    opened,
    rels,
    point,
    ci,
    ranked,
    rows,
    vids,
    book,
    trained,
    tests,
):
    if not rels:
        raise ValueError("Electric needs public release manifests")
    data = make_data(sb, routes, arena, spec, opened, rels, point, ci, ranked, rows, vids, book, trained, tests)
    for match in data["fights"]:
        if not (out / "media" / match["file"]).is_file():
            raise ValueError(f"Missing release video {match['file']}")
    pages, cards = page_specs(sb, routes, data, out)
    base = site_url.rstrip("/")
    # Keep legacy redirects and long-form writeups. The Arena now has its own URL.
    redirects = {p: t for p, t in redirects.items() if p not in pages}
    redirects["/latest/"] = f"/bots/g{max(data['published'])}/"
    sb.write_pages(out, routes, notfound, base, redirects)
    static = out / "electric"
    shutil.copytree(ROOT / "assets", static / "assets")
    for file in ("main.css", "submit.css"):
        shutil.copyfile(ROOT / file, static / file)
    # Pre-render the same templates the browser uses for filters and replay queues.
    bundle = "\n".join((ROOT / name).read_text("utf8") for name in ("icons.js", "main.js"))
    payload = dict(data=data, pages={key: sb.rel_to(path, "/") for path, (key, _) in pages.items()})
    # Pages serves this document at arbitrary depths. Root its links at the project path.
    missing_root = urlsplit(base).path.rstrip("/") + "/" if base else "./"
    payload["pages"]["missing"] = missing_root
    source = "const payload=JSON.parse(require('fs').readFileSync(0,'utf8'));const D=payload.data;\n"
    with tempfile.TemporaryDirectory() as tmp:
        renderer = Path(tmp) / "render.cjs"
        renderer.write_text(source + bundle + "\nrenderPages(payload.pages);", encoding="utf8")
        rendered = json.loads(
            subprocess.run(
                ["node", renderer], input=json.dumps(payload).encode(), stdout=subprocess.PIPE, check=True
            ).stdout
        )
    runtime = {k: v for k, v in data.items() if k not in ("docs", "records", "pastArenas")}
    runtime["profiles"] = {k: {"tiles": p["tiles"]} for k, p in data["profiles"].items()}
    js = "const D=" + json.dumps(runtime, ensure_ascii=False, separators=(",", ":")) + ";\n" + bundle
    script = "electric/app-" + digest(js) + ".js"
    (out / script).write_text(js, encoding="utf8")
    render_cards(out, ROOT / "assets", cards)
    cards["missing"] = dict(title="Page not found", subtitle="HustleBot", detail="Browse matches or the Arena")
    for path, (key, slug) in {**pages, "/404.html": ("missing", "missing")}.items():
        root = missing_root if key == "missing" else sb.rel_to(path, "/")
        card = cards[slug]
        title = escape(card["title"] + " · " + (card["subtitle"] if key.startswith("watch/") else "YomiBench"))
        desc = escape(card["subtitle"] + " · " + card["detail"])
        meta = ""
        if key == "missing":
            meta = '<meta name="robots" content="noindex">'
        elif base:
            url = escape(base + path)
            image = escape(f"{base}/social/{slug}.jpg")
            meta = f'''<link rel="canonical" href="{url}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{image}">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{title} · {desc}"><meta name="twitter:image" content="{image}">'''
        header, content, footer = rendered[key]
        extra = ""
        scripts = f'<script src="{root}{script}" defer></script>'
        if key == "submit":
            extra = f'<link rel="stylesheet" href="{root}electric/submit.css">'
            body = (
                sb.resolve(routes[path][2], path, False)
                if opened
                else '<div class="heading"><div><h1>Submissions are paused</h1>'
                '<p>You can still <a class="link" href="../enter/training/">train a bot locally</a> '
                'and <a class="link" href="../arena/history/">browse past results</a>.</p></div></div>'
            )
            content = '<div class="wrap inner electric-submit">' + body + "</div>"
            scripts = ""
        html = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><meta name="description" content="{desc}">{meta}
<meta property="og:site_name" content="HustleBot"><meta property="og:type" content="website">
<meta property="og:title" content="{title}"><meta property="og:description" content="{desc}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}"><meta name="theme-color" content="#080b13">
<link rel="icon" type="image/svg+xml" sizes="any" href="{root}{sb.ICON}"><link rel="stylesheet" href="{root}electric/main.css">{extra}{scripts}
</head><body data-view="{escape(key)}" data-root="{root}"><div id="site">
<a class="skip" href="#main">Skip to content</a><header>{header}</header>
<main id="main" tabindex="-1">{content}</main><footer>{footer}</footer></div></body></html>'''
        if key == "missing":
            (out / "404.html").write_text(html, encoding="utf8")
            continue
        folder = out / path.strip("/")
        folder.mkdir(exist_ok=True, parents=True)
        (folder / "index.html").write_text(html, encoding="utf8")
    if base:
        urls = "".join(f"<url><loc>{escape(base + p)}</loc></url>" for p in sorted(pages))
        (out / "sitemap.xml").write_text(
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>', encoding="utf8"
        )
