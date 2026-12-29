"""Draw the app's icon in every size and format it is needed in (D-67).

The icon is the square brackets every code stands in, around the bar that covers the name, white on pine. The
drawing is app/launcher/assets/icon.svg; up to 48 pixels its strokes are put on whole pixels here, so that they
stay crisp. Writes app/launcher/assets (icon.png, icon.ico, icon.icns) and app/ui/public (favicon.png,
apple-touch-icon.png). Run from the repository root after a change to the drawing:

    python scripts/make_icons.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "app" / "launcher" / "assets"
PUBLIC = ROOT / "app" / "ui" / "public"
PINE, WHITE = (12, 52, 48, 255), (255, 255, 255, 255)
FINE = 8                                   # drawn this many times larger, then made smaller: smooth corners
MARGIN = 40 / 1024                         # round the tile on a Mac, as before

# The sign in whole pixels: the outside of the brackets (left, top, right, bottom), their stroke, how far their
# arms reach, and the bar.
WHOLE = {
    16: ((3, 3, 13, 13), 2, 3, (6, 7, 10, 9)),
    24: ((4, 4, 20, 20), 2, 5, (8, 10, 16, 14)),
    32: ((6, 6, 26, 26), 3, 6, (11, 13, 21, 19)),
    48: ((8, 9, 40, 39), 4, 9, (17, 20, 31, 28)),
}
DRAWN = ((11.25, 12.25, 52.75, 51.75), 5.5, 11.75, (22.5, 26.5, 41.5, 37.5))       # icon.svg, 64 by 64


def icon(size: int, margin: float = 0.0) -> Image.Image:
    """The icon at `size` pixels, with `margin` (a share of the size) left free round its tile."""
    inset = round(size * margin) if size <= 64 else size * margin
    tile = size - 2 * inset
    if size in WHOLE:
        (left, top, right, bottom), stroke, arm, bar = WHOLE[size]
        scale, shift = 1.0, 0.0
    else:
        (left, top, right, bottom), stroke, arm, bar = DRAWN
        scale, shift = tile / 64, inset
    big = Image.new("RGBA", (size * FINE, size * FINE), (*PINE[:3], 0))
    pen = ImageDraw.Draw(big)
    pen.rounded_rectangle([inset * FINE, inset * FINE, (size - inset) * FINE - 1, (size - inset) * FINE - 1], radius=tile * 14 / 64 * FINE, fill=PINE)

    def box(x0: float, y0: float, x1: float, y1: float) -> None:
        a, b, c, d = (round((v * scale + shift) * FINE) for v in (x0, y0, x1, y1))
        pen.rectangle([a, b, c - 1, d - 1], fill=WHITE)

    for upright, reach in (((left, left + stroke), (left, left + arm)), ((right - stroke, right), (right - arm, right))):
        box(upright[0], top, upright[1], bottom)
        box(reach[0], top, reach[1], top + stroke)
        box(reach[0], bottom - stroke, reach[1], bottom)
    box(*bar)
    return big.resize((size, size), Image.Resampling.BOX)


def main() -> None:
    windows = [icon(n) for n in (256, 128, 64, 48, 32, 24, 16)]
    windows[0].save(ASSETS / "icon.ico", sizes=[i.size for i in windows], append_images=windows[1:])
    mac = [icon(n, MARGIN) for n in (1024, 512, 256, 128, 64, 32)]
    mac[0].save(ASSETS / "icon.icns", append_images=mac[1:])
    mac[0].save(ASSETS / "icon.png", optimize=True)
    icon(64).save(PUBLIC / "favicon.png", optimize=True)
    icon(180, MARGIN).save(PUBLIC / "apple-touch-icon.png", optimize=True)


if __name__ == "__main__":
    main()
