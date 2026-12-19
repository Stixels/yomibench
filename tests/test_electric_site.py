"""Run the actual Pages command against two successive public release sets."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_site_build import ROOT, rel, vid

pytest.importorskip("PIL")
pytest.importorskip("fontTools")
pytest.importorskip("markdown")
soup = pytest.importorskip("bs4").BeautifulSoup
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Electric uses Node for static rendering")
BASE = "https://example.org/project"


def build(tmp_path, latest, opened):
    arena, releases = tmp_path / "arena", tmp_path / "releases"
    arena.mkdir(exist_ok=True)
    releases.mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "arena/spec.json", arena / "spec.json")
    entry = {
        "name": "example-bot", "owner": "example-author", "entered_utc": "2026-02-01",
        "style": {"character_color": "#112233", "outline_color": "invalid"},
    }
    (arena / "bots.json").write_text(json.dumps([entry]))
    (arena / "submit.json").write_text(
        json.dumps(
            {
                "open": opened,
                "dataset": "example/bots",
                "hf_client_id": "example-app",
            }
        )
    )
    for n in range(3, latest + 1):
        match = dict(vid(n, n - 1, "featured", 25), result="loss", matchup="Wizard vs Ninja", new_side="right, P2")
        games = [match, vid(n, n - 1, "second", 41)]
        (releases / f"gen-{n}.json").write_text(json.dumps(rel(n, n - 1, 0.6, 200, videos=games)))
        for game in games:
            (releases / game["file"]).write_bytes(b"\0")
    site = tmp_path / f"site-{latest}"
    subprocess.run(
        [
            sys.executable,
            ROOT / "site/build.py",
            "--electric",
            "--releases",
            releases,
            "--arena",
            arena,
            "--docs",
            ROOT / "docs",
            "--out",
            site,
            "--site-url",
            BASE,
        ],
        check=True,
    )
    return site


def page(site, path):
    return soup((site / path / "index.html").read_text("utf8"), "html.parser")


def test_permanent_matches_and_fresh_champion(tmp_path):
    before = build(tmp_path, 4, True)
    assert page(before, "submit").select_one("#hfsubmit")["data-client-id"] == "example-app"
    assert page(before, "latest").select_one("link[rel=canonical]")["href"] == BASE + "/bots/g4/"
    missing = soup((before / "404.html").read_text("utf8"), "html.parser")
    assert missing.nav.find("a", string="Arena")["href"] == "/project/arena/"
    assert missing.select_one("main a")["href"] == "/project/replays/"
    assert missing.select_one("link[rel=stylesheet]")["href"] == "/project/electric/main.css"
    assert not missing.select_one("link[rel=canonical]")
    assert missing.select_one('link[rel=icon]')["href"] == "/project/hustlebot.svg"
    icon = before / "hustlebot.svg"
    assert icon.read_bytes() == (ROOT / "site/hustlebot.svg").read_bytes()
    for route in ("", "latest", "bots/g4", "submit"):
        link = page(before, route).select_one('link[rel=icon][type="image/svg+xml"]')
        assert (before / route / link["href"]).resolve() == icon
    entry = page(before, "bots/example-bot")
    assert "by example-author · entered" in entry.main.get_text()
    assert [c["title"] for c in entry.select(".entry-style i")] == ["#112233"]
    assert "by example-author" in page(before, "arena").select_one(".ladder").get_text()
    card = page(before, "bots/g4")
    assert len(card.select("#showcase .match")) == 2
    url = card.select_one("#showcase .match")["href"].split("?")[0]
    path = (before / "bots/g4" / url).resolve().relative_to(before)
    after = build(tmp_path, 5, False)
    for site in (before, after):
        match = page(site, path)
        assert match.select_one("video")["src"].endswith("/gen-4-featured.mp4")
        assert match.select_one(".bill details strong").text == "HustleBot g3 won as Wizard"
        assert match.select_one("link[rel=canonical]")["href"] == BASE + "/" + path.as_posix() + "/"
        image = match.select_one('meta[property="og:image"]')["content"]
        assert image.startswith(BASE + "/social/") and (site / image[len(BASE) + 1 :]).is_file()
        assert (site / "arena/history/index.html").is_file()
        assert "overall AIVAT-adjusted score" in page(site, "hustlebot").get_text()
        home = page(site, "")
        assert "Mod preview" in home.header.get_text()
        poster = home.select_one(".banner .poster")
        assert poster["href"] == "https://www.youtube.com/watch?v=WVXwtfoqPZ0"
        assert "Watch trailer" in poster.get_text() and "0:34" in poster.get_text()
        assert not home.select("iframe, video")
        assert home.select_one(".home > section h2").get_text(strip=True) == "Fight picks"
        assert not home.select(".home .roster")
        assert home.select_one(".home .match")
    for redirect in ("latest", "lab/showcase"):
        assert page(after, redirect).select_one("link[rel=canonical]")["href"] == BASE + "/bots/g5/"
    assert "Submissions are paused" in page(after, "submit").get_text()
    assert not page(after, "submit").select_one("#hfsubmit")


def test_replay_filters_and_partial_mod_release(tmp_path):
    """Exercise the built templates without contacting either store or a video host."""
    site = build(tmp_path, 4, True)
    js = next((site / "electric").glob("app-*.js")).read_text("utf8")
    check = tmp_path / "release.cjs"
    # Simulate one storefront shipping before the other.
    payload, templates = js.split("\n", 1)
    check.write_text(
        payload
        + "\nD.listings['mod.io']='https://example.org/mod';\n"
        + templates
        + """
const assert = require('node:assert/strict')
filters = {fighter:'Ninja',result:'loss'}
assert.equal(filtered().length,2)
filters = {fighter:'Wizard',result:'win'}
assert.equal(filtered().length,2)
filters = {fighter:'Ninja',result:'win'}
assert.equal(filtered().length,0)
filters = {fighter:'Cowboy',result:'loss'}
assert.equal(filtered().length,0)
filters.bot = 'g2'
assert.equal(filtered().length,1)
renderPages({play:'../'})
""",
        encoding="utf8",
    )
    rendered = json.loads(subprocess.check_output(["node", check]))
    header, body, _ = rendered["play"]
    assert "Get mod" in header and "Neither store listing" not in body
    doc = soup(body, "html.parser")
    assert doc.select_one("#config a")["href"] == "https://example.org/mod"
    assert len(doc.select("[data-tier][disabled]")) == 2


def test_trailer_layout_and_click_to_play(tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    site = build(tmp_path, 4, True)
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except pw.Error as exc:
            if "Executable doesn't exist" not in str(exc):
                raise
            try:
                browser = playwright.chromium.launch(channel="chrome")
            except pw.Error:
                pytest.skip("Install Chromium to check the hero layout")
        page = browser.new_page()
        page.goto((site / "index.html").as_uri())
        page.evaluate("document.fonts.ready")
        for width in (320, 390, 650, 651, 760, 761, 890, 1024, 1101, 1440, 1920, 2560, 3440):
            page.set_viewport_size({"width": width, "height": 900})
            # overflow: clip hides the old overhang from the document's scroll width.
            assert page.locator(".banner").evaluate("""banner => {
                const poster = banner.querySelector('.poster')
                const box = poster.getBoundingClientRect()
                return getComputedStyle(poster).backgroundImage.includes('storm.webp') &&
                    box.width > 0 && Math.abs(box.height - box.width * 9 / 16) < 1 &&
                    banner.scrollWidth <= banner.clientWidth &&
                    document.documentElement.scrollWidth <= window.innerWidth
            }"""), width
        # Local previews use the watch URL. Exercise the hosted player without contacting YouTube.
        page.route("https://www.youtube.com/**", lambda route: route.fulfill(body="watch"))
        page.locator(".poster").click()
        page.wait_for_url("https://www.youtube.com/watch?v=WVXwtfoqPZ0")
        def serve_site(route):
            path = route.request.url.removeprefix(BASE + "/") or "index.html"
            route.fulfill(path=site / path)

        page.route(BASE + "/**", serve_site)
        page.route("https://www.youtube-nocookie.com/**", lambda route: route.fulfill(body="player"))
        page.goto(BASE + "/")
        assert page.locator("iframe").count() == 0
        page.locator(".poster").press("Enter")
        player = page.locator(".trailer iframe")
        assert player.get_attribute("src").startswith("https://www.youtube-nocookie.com/embed/WVXwtfoqPZ0?")
        assert page.locator(".trailer .link").get_attribute("href") == "https://www.youtube.com/watch?v=WVXwtfoqPZ0"
        browser.close()
