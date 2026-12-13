"""Exercise the real submission module in Electric with all network traffic intercepted."""

import importlib.util
import io
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
ELECTRIC = ROOT / "site" / "electric"
URL = "https://example.test/project/submit/"


@pytest.fixture
def form(monkeypatch):
    spec = importlib.util.spec_from_file_location("submit_builder", ROOT / "site" / "build.py")
    builder = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, builder)
    spec.loader.exec_module(builder)
    cfg = {"dataset": "example/bots", "hf_client_id": "example-app"}
    arena = json.loads((ROOT / "arena" / "spec.json").read_text("utf8"))
    return builder.submit_page(cfg, arena)


def test_public_form_has_the_arena_limits_and_upload_controls(form):
    assert 'data-client-id="example-app"' in form
    assert 'data-dataset="example/bots"' in form
    assert 'data-max="26214400"' in form
    assert "data-files" in form and "data-style-file" in form and "data-notes" in form
    assert form.index("public under") < form.index('data-act="submit" disabled')
    assert 'id="style-schema"' in form
    assert 'role="status"' in form


# OAuth returns to this document. No browser requests are passed through to a real service.
HUB = """
export async function oauthLoginUrl({clientId, redirectUrl}) {
  if (clientId !== "example-app" || redirectUrl !== location.origin + location.pathname)
    throw Error("Unexpected redirect");
  return redirectUrl + "?code=example";
}
export async function oauthHandleRedirectIfPresent() {
  return location.search ? { accessToken: "example", accessTokenExpiresAt: Date.now() + 600000,
    userInfo: { preferred_username: "example" } } : null;
}
export async function uploadFiles({repo, files, isPullRequest}) {
  if (!isPullRequest || repo.name !== "example/bots") throw Error("Unexpected destination");
  if (window.failOnce) { window.failOnce = false; throw Error('try again'); }
  window.paths = files.map(f => f.path);
}
"""


def test_hub_flow_inside_electric(form):
    pw = pytest.importorskip("playwright.sync_api")
    np = pytest.importorskip("numpy")
    css = "\n".join((ELECTRIC / name).read_text("utf8") for name in ("main.css", "submit.css"))
    html = (
        f'<!doctype html><meta charset="utf-8"><style>{css}</style><div id="site">'
        f'<main><div class="wrap inner electric-submit">{form}</div></main></div>'
    )
    errors = []

    def intercept(route):
        url = route.request.url
        u = urlsplit(url)
        headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Authorization"}
        if u.hostname == "example.test":
            if u.path == "/project/submit/":
                return route.fulfill(content_type="text/html", body=html)
            if "/assets/" in u.path:
                asset = ELECTRIC / "assets" / Path(u.path).name
                return route.fulfill(path=asset)
        if u.hostname == "cdn.jsdelivr.net" and "/@huggingface/hub@" in u.path:
            return route.fulfill(content_type="text/javascript", body=HUB, headers=headers)
        if u.hostname == "huggingface.co" and u.path.startswith("/api/datasets/example/bots/"):
            if route.request.method == "OPTIONS":
                return route.fulfill(status=204, headers=headers)
            if u.path.endswith("/tree/main/bots"):
                return route.fulfill(json=[{"type": "directory", "path": "bots/taken"}], headers=headers)
            if u.path.endswith("/discussions"):
                return route.fulfill(
                    json={"discussions": [{"title": "Entry: mock", "num": 1, "status": "closed"}]}, headers=headers
                )
            return route.fulfill(json={"events": []}, headers=headers)
        errors.append(url)
        route.abort()

    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except pw.Error as error:
            if "Executable doesn't exist" not in str(error):
                raise
            try:
                browser = playwright.chromium.launch(channel="chrome", headless=True)
            except pw.Error:
                pytest.skip("Install Chromium to exercise the browser form")
        page = browser.new_page(service_workers="block")
        page.set_default_timeout(5000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route("**/*", intercept)
        page.goto(URL)
        page.wait_for_selector("#hfsubmit[data-ready]")
        signin, submit = page.locator('[data-act="signin"]'), page.locator('[data-act="submit"]')
        assert page.locator(".who").is_hidden() and submit.is_disabled()
        signin.click()
        page.wait_for_selector(".who")
        assert page.url == URL and signin.is_hidden()
        page.wait_for_selector(".entries .loss")
        page.fill("[data-name]", "taken")
        page.wait_for_selector("[data-name-msg].err")
        page.fill("[data-name]", "my-bot-1")
        page.fill("[data-notes]", "A local test")

        def value_file(content):
            page.set_input_files(
                "[data-files]", {"name": "value.npz", "mimeType": "application/octet-stream", "buffer": content}
            )

        value_file(b"invalid")
        page.wait_for_selector("[data-slot=value].bad")
        assert submit.is_disabled()
        features = json.loads(page.locator("#hfsubmit").get_attribute("data-features"))
        buf = io.BytesIO()
        np.savez(buf, meta=json.dumps({"features": features[-1]}))
        value_file(buf.getvalue())
        page.wait_for_selector("[data-slot=value].ok")
        page.set_input_files(
            "[data-style-file]",
            {"name": "style.json", "mimeType": "application/json", "buffer": b'{"character_color":"#ffffff"}'},
        )
        page.wait_for_selector("[data-slot=style].ok .swatch")
        page.locator(".submitmore").evaluate("el => el.open = true")
        for w in [320, 390, 728, 768, 1080, 1440]:
            page.set_viewport_size({"width": w, "height": 825})
            assert page.evaluate("""[...document.querySelectorAll(
                '.electric-submit,.erastrip,.steps,.step,.stepbody,.drop,.field,.entries,.submitrules'
            )].every(el => el.scrollWidth <= el.clientWidth + 1)"""), w
        page.evaluate("window.failOnce = true")
        submit.click()
        page.wait_for_selector("[data-status].err")
        assert submit.is_enabled() and page.input_value("[data-name]") == "my-bot-1"
        submit.click()
        page.wait_for_selector("[data-status].okmsg")
        assert page.evaluate("window.paths") == [
            "bots/my-bot-1/value.npz",
            "bots/my-bot-1/entry.json",
            "bots/my-bot-1/style.json",
        ]
        assert submit.is_disabled()
        page.click('[data-act="signout"]')
        assert signin.is_visible() and page.locator(".entries").is_hidden()
        assert not errors
        browser.close()
