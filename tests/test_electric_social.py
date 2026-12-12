"""Share images should remain usable even for historic matches without poster art."""

import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("fontTools")
Image = pytest.importorskip("PIL.Image")

SITE = Path(__file__).resolve().parents[1] / "site"
ASSETS = SITE / "electric" / "assets"
spec = importlib.util.spec_from_file_location("electric_social", SITE / "electric_social.py")
social = importlib.util.module_from_spec(spec)
spec.loader.exec_module(social)


def test_public_cards(tmp_path):
    broken, still = tmp_path / "broken.jpg", tmp_path / "still.jpg"
    broken.write_bytes(b"no image")
    Image.new("RGB", (640, 360), "#ffcc00").save(still)
    match = {
        "kind": "replay",
        "title": "Cowboy vs Wizard",
        "subtitle": "a" * 40 + " vs " + "b" * 40,
        "detail": "245 turns · 0:54",
    }
    cards = {
        "fight-1": {**match, "poster": still},
        "fight-2": {**match, "poster": broken},
        "fight-3": match,
        "model": {"kind": "model", "title": "HustleBot g1", "detail": "House rating 123"},
        "arena": {"kind": "arena", "title": "The Arena"},
        "site": {"kind": "site", "title": "HustleBot"},
    }
    social.render_cards(tmp_path, ASSETS, cards)
    images = {f.stem: f for f in (tmp_path / "social").glob("*.jpg")}
    assert images.keys() == cards.keys()
    for file in images.values():
        with Image.open(file) as card:
            assert card.format == "JPEG" and card.size == (1200, 630)
            assert card.mode == "RGB"
            card.verify()
    assert images["fight-2"].read_bytes() == images["fight-3"].read_bytes()
    with Image.open(images["fight-1"]) as card:
        red, green, blue = card.getpixel((900, 440))
        assert red > 240 and green > 190 and blue < 15


def test_slug_cannot_escape_output(tmp_path):
    with pytest.raises(ValueError, match="slug"):
        social.render_cards(tmp_path, ASSETS, {"../outside": {"kind": "site", "title": "Home"}})
    assert not (tmp_path / "outside.jpg").exists()
