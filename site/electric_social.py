"""Generate the Electric showcase's link images from public site metadata."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont, ImageOps

SIZE = (1200, 630)
INK, MUTED, BLUE, DARK = "#f2f5f9", "#bacce6", "#56d6ff", "#080b13"
FIGHTERS = ("ninja", "cowboy", "wizard", "robot", "mutant")
LABELS = {"model": "Model card", "replay": "Match replay", "arena": "Arena", "site": "YomiBench"}


def _font(path: Path) -> bytes:
    # FreeType's WOFF2 support varies across platforms.
    with TTFont(path, recalcTimestamp=False) as font:
        font.flavor = None
        buf = BytesIO()
        font.save(buf)
        return buf.getvalue()


def _line(draw, xy, text, face, size, width, color):
    """Keep a long matchup or bot name inside its column."""
    text = " ".join(text.split())[:180]
    font = face(size)
    length = font.getlength(text)
    if length > width:
        font = face(max(24, int(size * width / length)))
        if font.getlength(text) > width:
            while text and font.getlength(text + "...") > width:
                text = text[:-1]
            text += "..."
    draw.text(xy, text, fill=color, font=font, anchor="lm")


def _poster(canvas, path):
    try:
        with Image.open(path) as still:
            thumb = ImageOps.fit(still.convert("RGB"), (400, 225))
    except (OSError, Image.DecompressionBombError):
        return  # Some older replay releases lack a usable still.
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((694, 332, 1109, 572), fill=DARK, outline=BLUE, width=2)
    canvas.paste(thumb, (702, 340))


def render_cards(out: Path, assets: Path, cards: dict[str, dict]) -> None:
    """Write 1200 × 630 JPEGs. Slugs are filenames, never paths."""
    if not cards:
        return
    dest = out / "social"
    dest.mkdir(exist_ok=True, parents=True)
    heading, body = (_font(assets / name) for name in ("display.woff2", "type5.woff2"))

    @lru_cache(maxsize=48)
    def display(size):
        return ImageFont.truetype(BytesIO(heading), size)

    @lru_cache(maxsize=24)
    def bold(size):
        return ImageFont.truetype(BytesIO(body), size)

    with Image.open(assets / "storm.webp") as src:
        hero = ImageOps.fit(src.convert("RGB"), SIZE, centering=(0.34, 0.5))
    with Image.open(assets / "cast.webp") as src:
        cast = src.convert("RGB").resize((1575, 630), Image.Resampling.LANCZOS)
        portraits = {name: cast.crop((i * 315, 0, (i + 1) * 315, 630)) for i, name in enumerate(FIGHTERS)}
    fade = Image.new("L", (1200, 1))
    fade.putdata([min(255, max(0, 255 - (x - 350) // 5 - max(0, x - 672))) for x in range(1200)])
    fade = fade.resize(SIZE)
    hero.paste(DARK, (0, 0, *SIZE), fade)

    for slug, card in cards.items():
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", slug):
            raise ValueError("Invalid social card slug")
        kind, title = card["kind"], card["title"]
        fighters = re.findall(r"\b(?:" + "|".join(FIGHTERS) + r")\b", title.lower())
        if kind == "arena" or (kind == "replay" and len(fighters) >= 2):
            canvas = Image.new("RGB", SIZE, DARK)
            left, right = fighters[:2] if kind == "replay" else ("ninja", "robot")
            canvas.paste(portraits[left], (570, 0))
            canvas.paste(portraits[right], (885, 0))
            canvas.paste(DARK, (0, 0, *SIZE), fade)
        else:
            canvas = hero.copy()
        if kind == "replay" and card.get("poster"):
            _poster(canvas, card["poster"])

        draw = ImageDraw.Draw(canvas)
        for x in (66, 82, 98):
            draw.polygon([(x, 61), (x + 10, 61), (x + 2, 88), (x - 8, 88)], fill=BLUE)
        draw.text((128, 75), "HustleBot", font=bold(38), fill=INK, anchor="lm")
        draw.text((60, 193), LABELS[kind].upper(), font=bold(26), fill=BLUE, anchor="lm")
        _line(draw, (58, 296), title.upper(), display, 118, 620, INK)
        _line(draw, (61, 411), card.get("subtitle", ""), bold, 40, 611, MUTED)
        draw.line((61, 485, 605, 485), fill="#364969", width=2)
        _line(draw, (61, 534), card.get("detail", ""), bold, 32, 605, BLUE)
        canvas.save(dest / f"{slug}.jpg", quality=87, optimize=True)
