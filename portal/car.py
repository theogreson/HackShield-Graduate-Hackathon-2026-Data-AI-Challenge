"""A top view of a car, drawn in code as SVG, with the zone each source names marked on it.

The drawing follows the habit of the European accident statement: the car seen from above, front at
the top, so the car's left side is on the left. No external image or asset is used.
"""

from __future__ import annotations

from html import escape

from vericlaim.zones import ZONES

# one colour per source, also used in the legend and the comparison table
SOURCE_COLORS = {"form": "#2f5fd0", "estimate": "#b7791f", "photo": "#7c4dba"}
SOURCE_TINTS = {"form": "#dfe7fa", "estimate": "#f6e9d3", "photo": "#ebe2f6"}  # same hues, light
SOURCE_LABELS = {"form": "Claim form", "estimate": "Repair estimate", "photo": "Photo"}

INK, LINE, PANEL, GLASS = "#14213d", "#9aa6bd", "#f4f6fa", "#dfe6f2"

# canonical zone -> rectangles (x, y, w, h) on a 220 x 420 drawing, front at the top
_L, _R = 38, 150  # x of the left-side parts and of the right body edge
ZONE_SHAPES: dict[str, list[tuple[int, int, int, int]]] = {
    "front_bumper": [(52, 16, 116, 18)],
    "hood": [(62, 38, 96, 74)],
    "windshield": [(64, 114, 92, 30)],
    "front_left_light": [(46, 22, 20, 16)],
    "front_right_light": [(154, 22, 20, 16)],
    "front_left_fender": [(_L, 40, 22, 82)],
    "front_right_fender": [(_R + 10, 40, 22, 82)],
    "front_left_door": [(_L - 2, 126, 24, 82)],
    "rear_left_door": [(_L - 2, 212, 24, 78)],
    "front_right_door": [(_R + 10, 126, 24, 82)],
    "rear_right_door": [(_R + 10, 212, 24, 78)],
    "left_mirror": [(18, 130, 16, 14)],
    "right_mirror": [(186, 130, 16, 14)],
    "roof": [(66, 150, 88, 124)],
    "rear_window": [(64, 278, 92, 26)],
    "trunk": [(62, 308, 96, 58)],
    "rear_left_fender": [(_L, 294, 22, 74)],
    "rear_right_fender": [(_R + 10, 294, 22, 74)],
    "rear_left_light": [(46, 370, 20, 16)],
    "rear_right_light": [(154, 370, 20, 16)],
    "rear_bumper": [(52, 386, 116, 18)],
    # generic areas, when the text names only a side or an end
    "front": [(40, 14, 140, 100)],
    "rear": [(40, 304, 140, 102)],
    "left_side": [(30, 40, 30, 330)],
    "right_side": [(160, 40, 30, 330)],
}
assert set(ZONE_SHAPES) == set(ZONES), "every canonical zone needs a shape"

_BODY = ("M70 12 Q110 4 150 12 Q182 20 184 60 L186 360 Q184 404 150 410 Q110 416 70 410 "
         "Q36 404 34 360 L36 60 Q38 20 70 12 Z")


def _panels() -> str:
    """Faint outlines of every part, so a marked zone reads as a place on the car."""
    rects = []
    for zone, shapes in ZONE_SHAPES.items():
        if zone in ("front", "rear", "left_side", "right_side"):
            continue
        fill = GLASS if zone in ("windshield", "rear_window") else "none"
        for x, y, w, h in shapes:
            rects.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="5" fill="{fill}" '
                         f'stroke="{LINE}" stroke-width="0.8" stroke-opacity="0.55"/>')
    wheels = "".join(f'<rect x="{x}" y="{y}" width="12" height="44" rx="4" fill="{INK}" fill-opacity="0.85"/>'
                     for x, y in ((22, 70), (186, 70), (22, 300), (186, 300)))
    return wheels + f'<path d="{_BODY}" fill="{PANEL}" stroke="{INK}" stroke-width="1.6"/>' + "".join(rects)


def _marks(readings: dict[str, list[str]], focus: str | None = None) -> str:
    """Each source's zones, outlined in its colour; a later source is drawn slightly inset so
    two sources on the same zone stay visible. With ``focus``, that source stands out and the
    others fade back."""
    out = []
    for i, (source, zones) in enumerate(readings.items()):
        color, inset = SOURCE_COLORS[source], 2 + 4 * i
        faded = focus is not None and source != focus
        style = ' opacity="0.3"' if faded else ""
        width = "3.6" if source == focus else "2.4"
        for zone in zones:
            for x, y, w, h in ZONE_SHAPES.get(zone, []):
                iw, ih = max(w - 2 * inset, 6), max(h - 2 * inset, 6)
                ix, iy = x + (w - iw) / 2, y + (h - ih) / 2
                rect = (f'<rect x="{ix:g}" y="{iy:g}" width="{iw:g}" height="{ih:g}" rx="4" fill="{SOURCE_TINTS[source]}" '
                        f'stroke="{color}" stroke-width="{width}"{style}>'
                        f'<title>{escape(SOURCE_LABELS[source])}: {escape(zone)}</title></rect>')
                if source == focus:  # a ring that answers the reader's pick, once
                    rect += (f'<rect class="vc-pick" x="{ix - 4:g}" y="{iy - 4:g}" width="{iw + 8:g}" height="{ih + 8:g}" '
                             f'rx="7" fill="none" stroke="{color}" stroke-width="2"/>')
                out.append(rect)
    return "".join(out)


def car_svg(readings: dict[str, list[str]], width: int = 230, focus: str | None = None) -> str:
    """The car with each source's zones marked. ``readings`` maps form / estimate / photo to zones;
    ``focus`` names the source picked in the evidence trail."""
    named = ", ".join(f"{SOURCE_LABELS[s]} marks {', '.join(z) or 'nothing'}" for s, z in readings.items())
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -18 220 438" width="{width}" height="{width * 438 // 220}" '
            f'role="img" aria-label="Top view of the car, front at the top. {escape(named)}">{_STYLE}'
            f'<text x="110" y="-6" text-anchor="middle" font-size="8" fill="{LINE}" '
            f'font-family="system-ui, sans-serif">front</text>'
            f'{_panels()}{_marks(readings, focus)}</svg>')


# the ring around a picked source: its own style, so it also plays when the SVG is shown as an image
_STYLE = ("<style>.vc-pick{animation:pick 900ms ease-out both;transform-origin:center;transform-box:fill-box}"
          "@keyframes pick{from{opacity:1;transform:scale(1)}to{opacity:0;transform:scale(1.35)}}"
          "@media (prefers-reduced-motion:reduce){.vc-pick{animation:none;opacity:0}}</style>")


def car_img(readings: dict[str, list[str]], width: int = 230, focus: str | None = None) -> str:
    """The car as an <img> with the SVG inline as a data URI. Streamlit's HTML sanitizer removes
    inline <svg>, but keeps an image, so this is how the drawing reaches the page."""
    import base64

    svg = car_svg(readings, width, focus)
    named = ", ".join(f"{SOURCE_LABELS[s]} marks {', '.join(z) or 'nothing'}" for s, z in readings.items())
    data = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return (f'<img src="data:image/svg+xml;base64,{data}" width="{width}" '
            f'alt="Top view of the car, front at the top. {escape(named)}">')
