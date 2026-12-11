"""A 3D car for the review portal: where each source places the damage, on a car you can turn.

No library and no network: the car is a few dozen flat panels built here, one or more per canonical
zone of ``vericlaim.zones``, and a small canvas renderer (painter's algorithm, flat shading) draws
them in the browser. The page shows it with ``streamlit.components.v1.html``, which runs the script
inside its own frame. This module has no Streamlit in it, so the geometry and the marks are tested.
"""

from __future__ import annotations

import json
import math
from html import escape

from vericlaim.zones import ZONES

# the same three sources as the 2D car, brighter so they glow on the dark bay
SOURCE_COLORS = {"form": "#5b8cff", "estimate": "#f0a83a", "photo": "#b48cff"}
SOURCE_LABELS = {"form": "Claim form", "estimate": "Repair estimate", "photo": "Photo"}

# zones that name a whole side of the car rather than a panel: they light every panel on that side
GENERIC = {"front", "rear", "left_side", "right_side"}

Point = tuple[float, float, float]


def _normal(points: list[Point]) -> Point:
    """Newell's method: the normal of a flat polygon, whatever the order of its points."""
    nx = ny = nz = 0.0
    for i, (x1, y1, z1) in enumerate(points):
        x2, y2, z2 = points[(i + 1) % len(points)]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    n = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return (nx / n, ny / n, nz / n)


def _face(points: list[Point], ref: Point, zone: str | None, kind: str = "body", wheel: int = -1,
          center: list[float] | None = None) -> dict:
    """One panel, its normal turned away from ``ref`` (the centre of the part it belongs to)."""
    n = _normal(points)
    c = center or [sum(p[i] for p in points) / len(points) for i in range(3)]
    if sum(n[i] * (c[i] - ref[i]) for i in range(3)) < 0:
        n = (-n[0], -n[1], -n[2])
        points = list(reversed(points))
    return {"p": [[round(v, 3) for v in p] for p in points], "n": [round(v, 4) for v in n],
            "c": [round(v, 3) for v in c], "zone": zone, "kind": kind, "w": wheel}


def _box(x0, x1, y0, y1, z0, z1, zone, kind="body", skip=("bottom",)) -> list[dict]:
    ref = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
    sides = {
        "front": [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
        "back": [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)],
        "top": [(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)],
        "bottom": [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
        "plus_x": [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
        "minus_x": [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)],
    }
    return [_face(pts, ref, zone, kind) for name, pts in sides.items() if name not in skip]


def _wheel(index: int, x: float, z: float, radius: float = 0.34, half: float = 0.11, steps: int = 14) -> list[dict]:
    ref = (x, radius, z)
    ring = [(radius * math.cos(2 * math.pi * k / steps), radius * math.sin(2 * math.pi * k / steps)) for k in range(steps)]
    outer = x + half if x > 0 else x - half
    inner = x - half if x > 0 else x + half
    faces = [_face([(outer, radius + v, z + u) for u, v in ring], ref, None, "tyre", index),
             _face([(outer + (0.004 if x > 0 else -0.004), radius + 0.58 * v, z + 0.58 * u) for u, v in ring],
                   ref, None, "rim", index)]
    for k in range(steps):
        (u1, v1), (u2, v2) = ring[k], ring[(k + 1) % steps]
        faces.append(_face([(inner, radius + v1, z + u1), (outer, radius + v1, z + u1),
                            (outer, radius + v2, z + u2), (inner, radius + v2, z + u2)], ref, None, "tyre", index))
    return faces


WHEEL_Z = 1.55  # front and rear axles
ARCH = 0.40     # wheel arch radius, a little more than the tyre's


def _fender(sx: float, corners: list[Point], axle: float) -> dict:
    """A fender side with its wheel arch cut out, from the corners of the plain panel."""
    lift = math.asin((0.34 - 0.24) / ARCH)  # the arch meets the sill at y = 0.24
    steps = 12
    if axle > 0:   # front: the arch runs from the door side (z small) over the top to the nose
        angles = [math.pi + lift - (math.pi + 2 * lift) * k / steps for k in range(steps + 1)]
    else:          # rear: from the door side (z closer to 0) over the top to the tail
        angles = [-lift + (math.pi + 2 * lift) * k / steps for k in range(steps + 1)]
    arch = [(sx, 0.34 + ARCH * math.sin(a), axle + ARCH * math.cos(a)) for a in angles]
    centre = [sum(p[i] for p in corners) / 4 for i in range(3)]
    centre[1] += 0.12  # the visible metal is above the arch
    ref = (0.0, centre[1], centre[2])
    return _face(corners + arch, ref, None, center=centre)


def car_faces() -> list[dict]:
    """The car, front towards +z, its left side towards +x, the ground at y = 0 (metres)."""
    f: list[dict] = []
    # bumpers
    f += _box(-0.93, 0.93, 0.24, 0.62, 2.0, 2.25, "front_bumper", skip=("bottom", "back"))
    f += _box(-0.93, 0.93, 0.24, 0.62, -2.25, -2.0, "rear_bumper", skip=("bottom", "front"))

    # front section: the hood slopes down to the nose, the fenders are its sides, lights on its face
    ref = (0.0, 0.58, 1.57)
    f.append(_face([(-0.9, 0.86, 2.0), (0.9, 0.86, 2.0), (0.9, 0.95, 1.15), (-0.9, 0.95, 1.15)], ref, "hood"))
    for sx, zone in ((0.9, "front_left_fender"), (-0.9, "front_right_fender")):
        panel = _fender(sx, [(sx, 0.24, 2.0), (sx, 0.86, 2.0), (sx, 0.95, 1.15), (sx, 0.24, 1.15)], WHEEL_Z)
        f.append({**panel, "zone": zone})
    f.append(_face([(0.5, 0.62, 2.0), (0.9, 0.62, 2.0), (0.9, 0.86, 2.0), (0.5, 0.86, 2.0)], ref, "front_left_light", "light"))
    f.append(_face([(-0.5, 0.62, 2.0), (0.5, 0.62, 2.0), (0.5, 0.86, 2.0), (-0.5, 0.86, 2.0)], ref, "front_bumper", "grille"))
    f.append(_face([(-0.9, 0.62, 2.0), (-0.5, 0.62, 2.0), (-0.5, 0.86, 2.0), (-0.9, 0.86, 2.0)], ref, "front_right_light", "light"))

    # doors: the lower panels of the middle section
    ref = (0.0, 0.6, 0.0)
    for sx, front_zone, rear_zone in ((0.9, "front_left_door", "rear_left_door"),
                                      (-0.9, "front_right_door", "rear_right_door")):
        f.append(_face([(sx, 0.24, 0.0), (sx, 0.95, 0.0), (sx, 0.95, 1.15), (sx, 0.24, 1.15)], ref, front_zone))
        f.append(_face([(sx, 0.24, -1.15), (sx, 0.95, -1.15), (sx, 0.95, 0.0), (sx, 0.24, 0.0)], ref, rear_zone))
    f.append(_face([(-0.9, 0.95, -1.15), (0.9, 0.95, -1.15), (0.9, 0.95, 1.15), (-0.9, 0.95, 1.15)], (0, 0.5, 0), None))

    # rear section: trunk lid on top, rear fenders on the sides, lights on its face
    ref = (0.0, 0.58, -1.57)
    f.append(_face([(-0.9, 0.95, -1.15), (0.9, 0.95, -1.15), (0.9, 0.9, -2.0), (-0.9, 0.9, -2.0)], ref, "trunk"))
    for sx, zone in ((0.9, "rear_left_fender"), (-0.9, "rear_right_fender")):
        panel = _fender(sx, [(sx, 0.24, -2.0), (sx, 0.9, -2.0), (sx, 0.95, -1.15), (sx, 0.24, -1.15)], -WHEEL_Z)
        f.append({**panel, "zone": zone})
    f.append(_face([(0.5, 0.62, -2.0), (0.9, 0.62, -2.0), (0.9, 0.9, -2.0), (0.5, 0.9, -2.0)], ref, "rear_left_light", "taillight"))
    f.append(_face([(-0.5, 0.62, -2.0), (0.5, 0.62, -2.0), (0.5, 0.9, -2.0), (-0.5, 0.9, -2.0)], ref, "trunk"))
    f.append(_face([(-0.9, 0.62, -2.0), (-0.5, 0.62, -2.0), (-0.5, 0.9, -2.0), (-0.9, 0.9, -2.0)], ref, "rear_right_light", "taillight"))

    # cabin: windshield, roof, rear window, and the door windows on its sides
    ref = (0.0, 0.9, -0.2)
    f.append(_face([(-0.86, 0.95, 1.15), (0.86, 0.95, 1.15), (0.72, 1.46, 0.3), (-0.72, 1.46, 0.3)], ref, "windshield", "glass"))
    f.append(_face([(-0.72, 1.46, 0.3), (0.72, 1.46, 0.3), (0.72, 1.46, -0.75), (-0.72, 1.46, -0.75)], ref, "roof"))
    f.append(_face([(-0.86, 0.95, -1.15), (0.86, 0.95, -1.15), (0.72, 1.46, -0.75), (-0.72, 1.46, -0.75)], ref, "rear_window", "glass"))
    for sx, tx, front_zone, rear_zone in ((0.86, 0.72, "front_left_door", "rear_left_door"),
                                          (-0.86, -0.72, "front_right_door", "rear_right_door")):
        f.append(_face([(sx, 0.95, 1.15), (tx, 1.46, 0.3), (tx, 1.46, 0.0), (sx, 0.95, 0.0)], ref, front_zone, "glass"))
        f.append(_face([(sx, 0.95, 0.0), (tx, 1.46, 0.0), (tx, 1.46, -0.75), (sx, 0.95, -1.15)], ref, rear_zone, "glass"))

    # mirrors
    # mirrors: the housing reaches into the window, so it reads as attached to the door
    f += _box(0.8, 1.04, 0.97, 1.05, 0.97, 1.06, "left_mirror")
    f += _box(-1.04, -0.8, 0.97, 1.05, 0.97, 1.06, "right_mirror")

    # wheels
    for i, (x, z) in enumerate(((0.86, WHEEL_Z), (-0.86, WHEEL_Z), (0.86, -WHEEL_Z), (-0.86, -WHEEL_Z))):
        f += _wheel(i, x, z)
    return f


FACES = car_faces()
for _i, _f in enumerate(FACES):
    _f["i"] = _i
DENT_DEPTH = {"minor": 0.35, "moderate": 0.65, "major": 1.0}  # how far the photo's damage pushes the panel in
PANEL_ZONES = {face["zone"] for face in FACES if face["zone"]}


def expand(zone: str) -> set[str]:
    """The panels a zone lights: itself, or every panel on that side for a whole-side zone."""
    if zone in PANEL_ZONES:
        return {zone}
    if zone in GENERIC:
        need = ZONES[zone]
        return {z for z in PANEL_ZONES if need <= ZONES.get(z, frozenset())}
    return set()


def _area(face: dict) -> float:
    p = face["p"]
    total = [0.0, 0.0, 0.0]
    for i in range(1, len(p) - 1):
        u = [p[i][k] - p[0][k] for k in range(3)]
        v = [p[i + 1][k] - p[0][k] for k in range(3)]
        cross = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        total = [total[k] + cross[k] for k in range(3)]
    return math.sqrt(sum(t * t for t in total)) / 2


def _facing_yaw(zones: set[str]) -> float:
    """The turn that shows the named panels, a little off-axis so the car still reads as a car."""
    picked = [f for f in FACES if f["zone"] in zones and f["kind"] != "tyre"]
    if not picked:
        return -0.6  # front-left three-quarter
    dx = sum(f["n"][0] for f in picked)
    dz = sum(f["n"][2] for f in picked)
    if abs(dx) < 1e-6 and abs(dz) < 1e-6:
        return -0.6
    yaw = math.atan2(-dx, dz)
    return yaw + (0.45 if yaw < -0.1 else -0.45)


def scene_data(readings: dict[str, list[str]], labels: dict[str, str] | None = None,
               focus: str | None = None) -> dict:
    """What the renderer needs: the panels, which source lights which panel, the labels and the first view."""
    if focus is not None and focus not in SOURCE_COLORS:
        raise ValueError(f"unknown source {focus!r}")
    labels = labels or {}
    marks = {s: sorted(set().union(*(expand(z) for z in zones)) if zones else set())
             for s, zones in readings.items() if s in SOURCE_COLORS}
    named: dict[str, list[str]] = {}
    for source, zones in readings.items():
        for z in zones:
            if expand(z):
                named.setdefault(z, []).append(source)
    tags = []
    for zone, sources in named.items():
        # the label sits on the zone's largest panel: averaging a lid and a face would point nowhere
        panel = max((f for f in FACES if f["zone"] in expand(zone) and f["kind"] != "tyre"), key=_area)
        tags.append({"zone": zone, "text": labels.get(zone, zone.replace("_", " ")), "sources": sources,
                     "at": panel["c"], "n": panel["n"]})
    every = set().union(*marks.values()) if marks else set()
    return {"faces": FACES, "marks": marks, "tags": tags, "focus": focus,
            "colors": SOURCE_COLORS, "yaw": round(_facing_yaw(every), 3)}


def dent_data(photo_zones: list[str], severity: str | None) -> dict | None:
    """The panels the photo shows damaged, and how deep: the largest body panel of each zone it names."""
    if not photo_zones or severity not in DENT_DEPTH:
        return None
    faces = []
    for zone in photo_zones:
        body = [f for f in FACES if f["zone"] in expand(zone) and f["kind"] == "body"]
        if body:
            faces.append(max(body, key=_area)["i"])
    return {"faces": sorted(set(faces)), "depth": DENT_DEPTH[severity], "severity": severity} if faces else None


CARD_COLORS = {**SOURCE_COLORS, "policy": "#c9d4ea"}
CARD_PLACES = {"form": "tl", "estimate": "tr", "photo": "br", "policy": "bl"}


def _cards_html(cards: list) -> str:
    """The evidence cards around the car; every text is escaped here, the script only moves them."""
    out = []
    for c in cards:
        flag = '<span class="flag">contradiction</span>' if c.flagged else ""
        quote = f"<q>{escape(c.quote)}</q>" if c.quote else ""
        ident = f" · {escape(c.evidence_id)}" if c.evidence_id else ""
        out.append(f'<article class="card {CARD_PLACES[c.source]}" data-src="{c.source}" style="--c:{CARD_COLORS[c.source]}" '
                   f'tabindex="0"><h5><i></i>{escape(c.title)}{flag}</h5><p>{escape(c.says)}</p>{quote}'
                   f"<small>{escape(c.where)}{ident}</small></article>")
    return "".join(out)


def car_scene_html(readings: dict[str, list[str]], labels: dict[str, str] | None = None,
                   focus: str | None = None, height: int = 360, legend: bool = True, cards: list | None = None,
                   photo_severity: str | None = None) -> str:
    """A self-contained page (no external file or call) with the car, ready for components.html.

    ``cards`` (review.CarCard) are placed around the car, each joined by a line to the zone it names.
    """
    data = scene_data(readings, labels, focus)
    data["legend"] = legend
    data["dent"] = dent_data(readings.get("photo") or [], photo_severity)
    data["cards"] = [{"source": c.source, "zone": next((z for z in c.zones if expand(z)), None)} for c in cards or []]
    described = "; ".join(f"{SOURCE_LABELS[s]}: {', '.join(labels.get(z, z) if labels else z for z in zones) or 'nothing'}"
                          for s, zones in readings.items() if s in SOURCE_LABELS)
    keys = ""
    if legend:
        items = []
        for s in SOURCE_COLORS:
            if s not in readings:
                continue
            zones = readings[s]
            text = ", ".join((labels or {}).get(z, z.replace("_", " ")) for z in zones) or "names no zone"
            dim = "" if focus in (None, s) else " dim"
            items.append(f'<li class="k{dim}"><i style="background:{SOURCE_COLORS[s]}"></i>'
                         f"<b>{SOURCE_LABELS[s]}</b> {escape(text)}</li>")
        keys = f'<ul class="keys">{"".join(items)}<li class="hint">Drag to turn the car</li></ul>'
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    return (_PAGE.replace("__HEIGHT__", str(height))
            .replace("__LABEL__", escape(f"3D view of the car. {described}", quote=True))
            .replace("__KEYS__", keys)
            .replace("__CARDS__", _cards_html(cards or []))
            .replace("__DATA__", payload))


_PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{margin:0;background:transparent;font-family:system-ui,"Segoe UI",Roboto,sans-serif;color:#e6ecf8;overflow:hidden}
canvas{display:block;width:100%;height:__HEIGHT__px;cursor:grab;touch-action:none;outline:none}
canvas:active{cursor:grabbing}
canvas:focus-visible{box-shadow:inset 0 0 0 3px #f6cf3f;border-radius:10px}
.keys{list-style:none;display:flex;flex-wrap:wrap;gap:.35rem 1.1rem;margin:.35rem .6rem 0;padding:0;font-size:12.5px;color:#93a3c6}
.keys b{color:#e6ecf8;font-weight:600;margin-right:.25rem}
.keys i{display:inline-block;width:.7rem;height:.7rem;border-radius:2px;margin-right:.4rem;vertical-align:-.05rem;box-shadow:0 0 8px currentColor}
.keys .dim{opacity:.4}
.keys .hint{margin-left:auto;opacity:.75}
.stage{position:relative}
.card{position:absolute;width:228px;box-sizing:border-box;background:rgba(8,16,34,.9);border:1px solid rgba(150,175,225,.25);
  border-left:3px solid var(--c);border-radius:10px;padding:8px 11px 9px;font-size:12px;color:#93a3c6;
  transition:opacity .2s,box-shadow .2s;cursor:default;outline:none}
.card h5{margin:0 0 3px;font:600 11.5px system-ui,"Segoe UI",sans-serif;color:var(--c);display:flex;gap:6px;align-items:center}
.card h5 i{width:7px;height:7px;border-radius:50%;background:var(--c);box-shadow:0 0 8px var(--c)}
.card .flag{margin-left:auto;color:#ff8a8d;border:1px solid rgba(255,90,95,.5);border-radius:999px;padding:0 6px;font-size:10.5px;font-weight:600}
.card p{margin:0 0 5px;color:#f4f7fd;font:600 13px/1.3 system-ui,"Segoe UI",sans-serif}
.card q{display:block;font:11.5px/1.4 Consolas,"Cascadia Mono",ui-monospace,monospace;color:#cfd8ec;background:rgba(91,140,255,.09);
  border-radius:5px;padding:4px 6px;quotes:none;word-break:break-word}
.card small{display:block;margin-top:5px;font-size:10.5px;color:#7f90b5;word-break:break-word}
.card.off{opacity:.32} .card.on,.card:focus-visible,.card:hover{box-shadow:0 0 0 1px var(--c),0 0 20px -4px var(--c)}
.tl{left:8px;top:28px} .tr{right:8px;top:28px} .bl{left:8px;bottom:8px} .br{right:8px;bottom:8px}
@media (max-width:760px){.card{position:static;width:auto;margin:6px 4px}}
</style></head><body>
<div class="stage"><canvas id="c" tabindex="0" role="img" aria-label="__LABEL__"></canvas>__CARDS__</div>
__KEYS__
<script>
(function(){
const D = __DATA__;
const cv = document.getElementById('c'), cx = cv.getContext('2d');
const off = document.createElement('canvas'), ox = off.getContext('2d');
let drawn = [];
const still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let hover = null, pinned = null;
let yaw0 = D.yaw, yaw = D.yaw, pitch = 0.32, drag = null, touched = false, t0 = performance.now();

function rgb(h){ return [parseInt(h.slice(1,3),16), parseInt(h.slice(3,5),16), parseInt(h.slice(5,7),16)]; }
function mix(a,b,k){ return [a[0]+(b[0]-a[0])*k, a[1]+(b[1]-a[1])*k, a[2]+(b[2]-a[2])*k]; }
function css(c,a){ return 'rgba('+(c[0]|0)+','+(c[1]|0)+','+(c[2]|0)+','+(a===undefined?1:a)+')'; }
const BASE = {body:[176,189,214], glass:[58,86,136], grille:[26,32,46], light:[226,234,248], taillight:[190,40,52],
              tyre:[18,22,30], rim:[120,132,156]};
const byZone = {};   // zone -> sources that light it
for (const s in D.marks) for (const z of D.marks[s]) (byZone[z] = byZone[z] || []).push(s);
const order = ['form','estimate','photo'];

// the photo's damage, pushed into the panel: a shaded hollow with creases, deeper for worse damage
function dent(ctx, it){
  const s = D.dent.depth, pts = it.pts;
  let area = 0;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) area += (pts[j][0] + pts[i][0])*(pts[j][1] - pts[i][1]);
  const R = Math.sqrt(Math.abs(area)/2)*0.48*(0.55 + 0.45*s);
  const cxp = pts.reduce((a,p) => a + p[0], 0)/pts.length, cyp = pts.reduce((a,p) => a + p[1], 0)/pts.length;
  ctx.save();
  ctx.beginPath(); pts.forEach((p,i) => i ? ctx.lineTo(p[0],p[1]) : ctx.moveTo(p[0],p[1])); ctx.closePath(); ctx.clip();
  const g = ctx.createRadialGradient(cxp - R*0.22, cyp - R*0.25, R*0.05, cxp, cyp, R);
  g.addColorStop(0, 'rgba(0,0,0,'+(0.50*s).toFixed(3)+')');
  g.addColorStop(0.55, 'rgba(0,0,0,'+(0.22*s).toFixed(3)+')');
  g.addColorStop(0.82, 'rgba(255,255,255,'+(0.28*s).toFixed(3)+')');
  g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(cxp, cyp, R, R*0.8, -0.2, 0, Math.PI*2); ctx.fill();
  ctx.strokeStyle = 'rgba(10,16,30,'+(0.55*s).toFixed(3)+')'; ctx.lineWidth = 1.1;
  const n = 4 + Math.round(3*s);
  for (let k = 0; k < n; k++){                       // creases, fixed per panel so they do not flicker
    const a = k/n*Math.PI*2 + (it.face.i % 7)*0.37, r1 = R*(0.18 + 0.1*((k*13) % 3)), r2 = R*(0.75 + 0.2*((k*7) % 2));
    const mid = a + 0.18*(k % 2 ? 1 : -1);
    ctx.beginPath(); ctx.moveTo(cxp + r1*Math.cos(a), cyp + r1*0.8*Math.sin(a));
    ctx.lineTo(cxp + (r1+r2)/2*Math.cos(mid), cyp + (r1+r2)/2*0.8*Math.sin(mid));
    ctx.lineTo(cxp + r2*Math.cos(a), cyp + r2*0.8*Math.sin(a)); ctx.stroke();
  }
  ctx.restore();
}
function hint(w, h){
  if (!D.legend){
    cx.font = '12px system-ui, "Segoe UI", Roboto, sans-serif'; cx.fillStyle = 'rgba(147,163,198,0.8)';
    cx.textAlign = 'right'; cx.fillText(D.cards.length ? 'Drag to turn the car, click a glowing panel' : 'Drag to turn the car', w - 10, 16);
    cx.textAlign = 'left';
  }
}
function fit(){
  const r = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  cv.width = Math.round(w*r); cv.height = Math.round(h*r); cx.setTransform(r,0,0,r,0,0);
  return [w,h];
}
function view(p, cy, sy, cp, sp){
  const x = p[0], y = p[1]-0.72, z = p[2];
  const x1 = x*cy + z*sy, z1 = -x*sy + z*cy;               // turn around the vertical axis
  return [x1, y*cp - z1*sp, y*sp + z1*cp];                 // then tilt towards the camera
}
const DIST = 8.2;
function proj(v, w, h, f){ const k = f/(DIST - v[2]); return [w/2 + v[0]*k, h*0.52 - v[1]*k]; }

function draw(now){
  const [w,h] = fit(), t = (now - t0)/1000;
  if (!still && !touched) yaw = yaw0 + 0.32*Math.sin(t*0.45);
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  let f = Math.min(w*1.2, h*2.2);
  // keep the whole turntable inside the frame: shrink the lens if its near edge would fall off
  let low = 0, high = 0, wide = 0;
  for (let k=0;k<32;k++){ const a = k/32*Math.PI*2, s = proj(view([2.55*Math.cos(a),0,2.55*Math.sin(a)],cy,sy,cp,sp),w,h,f);
    low = Math.max(low, s[1] - h*0.52); wide = Math.max(wide, Math.abs(s[0] - w/2)); }
  f *= Math.min(1, (h*0.48 - 6)/low, (w/2 - 6)/wide);
  cx.clearRect(0,0,w,h);

  // the bay: a soft pool of light
  const g = cx.createRadialGradient(w/2, h*0.62, 10, w/2, h*0.62, Math.max(w,h)*0.62);
  g.addColorStop(0,'rgba(64,96,170,0.30)'); g.addColorStop(1,'rgba(10,20,40,0)');
  cx.fillStyle = g; cx.fillRect(0,0,w,h);

  const L = [-0.35, 0.78, 0.52], pulse = still ? 0.8 : 0.68 + 0.22*Math.sin(t*3.2);
  // a wheel is drawn over its own side of the body only when that side really faces us; seen from
  // the front or the back, plain depth order is right (the bumper hides the wheels behind it)
  const leftFacing = view([1,0.72,0],cy,sy,cp,sp)[2];
  const wheelNear = [0,1,2,3].map(i => (i % 2 === 0 ? leftFacing : -leftFacing) > 0.35);
  function panels(mirror){
    const m = mirror ? -1 : 1, list = [];
    for (const face of D.faces){
      const c = view([face.c[0], m*face.c[1], face.c[2]],cy,sy,cp,sp);
      const n = view([face.n[0], m*face.n[1]+0.72, face.n[2]],cy,sy,cp,sp);
      const toCam = [-c[0], -c[1], DIST - c[2]];
      if (n[0]*toCam[0] + n[1]*toCam[1] + n[2]*toCam[2] <= 0) continue;
      let depth = c[2];
      if (face.w >= 0 && wheelNear[face.w]) depth += 1.2;
      if (face.kind === 'rim') depth += 0.01;
      list.push({face, n, c, depth, pts: face.p.map(p => proj(view([p[0], m*p[1], p[2]],cy,sy,cp,sp),w,h,f))});
    }
    return list.sort((a,b) => a.depth - b.depth);
  }
  const F = hover || D.focus;
  function paint(ctx, list, mirror){
    for (const it of list){
      const face = it.face, n = it.n;
      const lit = Math.max(0, n[0]*L[0] + n[1]*L[1] + n[2]*L[2]);
      let col = BASE[face.kind] || BASE.body;
      let k = face.kind === 'light' ? 1 : 0.30 + 0.70*lit + 0.10*Math.max(0, n[2]);
      col = [col[0]*k, col[1]*k, col[2]*k];
      const lights = (face.zone && byZone[face.zone]) ? order.filter(s => byZone[face.zone].includes(s)) : [];
      if (lights.length){
        const top = (F && lights.includes(F)) ? F : lights[0];
        col = mix(col, rgb(D.colors[top]), (F && top !== F) ? 0.25 : pulse);
      }
      ctx.beginPath();
      it.pts.forEach((s,i) => i ? ctx.lineTo(s[0],s[1]) : ctx.moveTo(s[0],s[1]));
      ctx.closePath();
      ctx.fillStyle = css(col); ctx.fill();
      if (mirror) continue;
      if (lights.length){
        lights.slice().reverse().forEach((s,i) => {
          const on = !F || s === F;
          ctx.save(); if (on){ ctx.shadowColor = D.colors[s]; ctx.shadowBlur = 14; }
          ctx.strokeStyle = css(rgb(D.colors[s]), on ? 1 : 0.35);
          ctx.lineWidth = (s === F ? 3.4 : 2) + 2*(lights.length - 1 - i);
          ctx.stroke(); ctx.restore();
        });
      } else {
        ctx.strokeStyle = face.kind === 'glass' ? 'rgba(150,180,235,0.25)' : 'rgba(8,16,34,0.55)';
        ctx.lineWidth = 1; ctx.stroke();
      }
      if (D.dent && D.dent.faces.includes(face.i)) dent(ctx, it);
    }
  }

  // the car's reflection in the polished floor, fading with distance from the tyres
  const r = window.devicePixelRatio || 1;
  if (off.width !== cv.width || off.height !== cv.height){ off.width = cv.width; off.height = cv.height; }
  ox.setTransform(r,0,0,r,0,0); ox.globalCompositeOperation = 'source-over'; ox.clearRect(0,0,w,h);
  paint(ox, panels(true), true);
  const ground = proj(view([0,0,0],cy,sy,cp,sp),w,h,f)[1], reach = f*1.1/DIST;
  const fade = ox.createLinearGradient(0, ground - reach*0.1, 0, ground + reach*1.5);
  fade.addColorStop(0,'rgba(0,0,0,0)'); fade.addColorStop(1,'rgba(0,0,0,1)');
  ox.globalCompositeOperation = 'destination-out'; ox.fillStyle = fade; ox.fillRect(0,0,w,h);
  cx.save(); cx.globalAlpha = 0.32; cx.drawImage(off,0,0,w,h); cx.restore();

  // the floor grid and the turntable, over the reflection like joints in a polished floor
  cx.lineWidth = 1;
  for (let i=-7;i<=7;i++){
    for (const along of [0,1]){
      const u = i*0.5;
      const p1 = along ? [u,0,-3.6] : [-3.6,0,u], p2 = along ? [u,0,3.6] : [3.6,0,u];
      const s1 = proj(view(p1,cy,sy,cp,sp),w,h,f), s2 = proj(view(p2,cy,sy,cp,sp),w,h,f);
      cx.strokeStyle = 'rgba(120,150,215,'+(0.13 - Math.abs(i)*0.012).toFixed(3)+')';
      cx.beginPath(); cx.moveTo(s1[0],s1[1]); cx.lineTo(s2[0],s2[1]); cx.stroke();
    }
  }
  cx.beginPath();
  for (let k=0;k<=64;k++){
    const a = k/64*Math.PI*2, s = proj(view([2.55*Math.cos(a),0,2.55*Math.sin(a)],cy,sy,cp,sp),w,h,f);
    k ? cx.lineTo(s[0],s[1]) : cx.moveTo(s[0],s[1]);
  }
  cx.strokeStyle = 'rgba(246,207,63,0.45)'; cx.lineWidth = 1.5; cx.stroke();
  // contact shadow under the car
  cx.save(); cx.filter = 'blur(10px)'; cx.beginPath();
  [[1.0,0,2.3],[-1.0,0,2.3],[-1.0,0,-2.3],[1.0,0,-2.3]].forEach((p,k)=>{ const s = proj(view(p,cy,sy,cp,sp),w,h,f); k?cx.lineTo(s[0],s[1]):cx.moveTo(s[0],s[1]); });
  cx.closePath(); cx.fillStyle = 'rgba(0,0,0,0.55)'; cx.fill(); cx.restore();

  // the car itself, far to near
  drawn = panels(false);
  paint(cx, drawn, false);
  hint(w, h);

  // with cards around the car, each card is joined to the zone it names; the labels are not needed
  const tagAt = {};
  D.tags.forEach(tag => {
    const c = view(tag.at,cy,sy,cp,sp), n = view([tag.n[0],tag.n[1]+0.72,tag.n[2]],cy,sy,cp,sp);
    const toCam = [-c[0], -c[1], DIST - c[2]], len = Math.hypot(...toCam);
    const facing = (n[0]*toCam[0] + n[1]*toCam[1] + n[2]*toCam[2]) / len;
    tagAt[tag.zone] = {s: proj(c,w,h,f), shown: facing >= 0.08 && !(c[2] < -0.35 && facing < 0.6)};
  });
  if (D.cards.length){
    const box = cv.getBoundingClientRect();
    D.cards.forEach(card => {
      const el = document.querySelector('.card[data-src="'+card.source+'"]'), at = card.zone && tagAt[card.zone];
      if (!el || !at || !at.shown || getComputedStyle(el).position !== 'absolute') return;
      const r = el.getBoundingClientRect(), left = r.left - box.left < w/2;
      const ax = left ? r.right - box.left : r.left - box.left, ay = r.top - box.top + 16;
      const on = !F || F === card.source, col = card.source === 'policy' ? [201,212,234] : rgb(D.colors[card.source]);
      cx.strokeStyle = css(col, on ? 0.75 : 0.2); cx.lineWidth = 1.2;
      cx.beginPath(); cx.moveTo(ax, ay); cx.lineTo((ax + at.s[0])/2, ay); cx.lineTo(at.s[0], at.s[1]); cx.stroke();
      cx.fillStyle = css(col, on ? 1 : 0.3); cx.beginPath(); cx.arc(at.s[0], at.s[1], 3.5, 0, Math.PI*2); cx.fill();
    });
  }
  if (!still || drag) requestAnimationFrame(draw);
  if (D.cards.length) return;

  // labels on the zones the sources name, when that side faces us
  cx.font = '600 12px system-ui, "Segoe UI", Roboto, sans-serif'; cx.textBaseline = 'middle';
  D.tags.forEach((tag, i) => {
    const c = view(tag.at,cy,sy,cp,sp), n = view([tag.n[0],tag.n[1]+0.72,tag.n[2]],cy,sy,cp,sp);
    const toCam = [-c[0], -c[1], DIST - c[2]], len = Math.hypot(...toCam);
    const facing = (n[0]*toCam[0] + n[1]*toCam[1] + n[2]*toCam[2]) / len;
    if (facing < 0.08) return;
    // a panel on the far half of the car is usually hidden by the cabin: no label unless it faces us squarely
    if (c[2] < -0.35 && facing < 0.6) return;
    const a = Math.min(1, (facing - 0.08)*4);
    const s = proj(c,w,h,f), up = 46 + 26*(i % 2), side = s[0] < w/2 ? -1 : 1;
    const lx = s[0] + side*28, ly = s[1] - up;
    cx.globalAlpha = a;
    cx.strokeStyle = 'rgba(230,236,248,0.7)'; cx.lineWidth = 1;
    cx.beginPath(); cx.moveTo(s[0],s[1]); cx.lineTo(lx,ly); cx.stroke();
    cx.fillStyle = '#e6ecf8'; cx.beginPath(); cx.arc(s[0],s[1],3,0,Math.PI*2); cx.fill();
    const tw = cx.measureText(tag.text).width, dots = tag.sources.length*10, pw = tw + dots + 18;
    const px = Math.max(4, Math.min(w - pw - 4, side < 0 ? lx - pw : lx)), py = Math.max(4, ly - 11);
    cx.fillStyle = 'rgba(8,16,34,0.86)'; cx.strokeStyle = 'rgba(150,175,225,0.5)';
    cx.beginPath(); cx.roundRect ? cx.roundRect(px,py,pw,22,11) : cx.rect(px,py,pw,22); cx.fill(); cx.stroke();
    tag.sources.forEach((src,j) => { cx.fillStyle = D.colors[src]; cx.beginPath(); cx.arc(px+11+j*10, ly, 3.6, 0, Math.PI*2); cx.fill(); });
    cx.fillStyle = '#e6ecf8'; cx.fillText(tag.text, px + 8 + dots + 4, ly + 0.5);
    cx.globalAlpha = 1;
  });
}

cv.addEventListener('pointerdown', e => { drag = [e.clientX, e.clientY, yaw, pitch]; touched = true; cv.setPointerCapture(e.pointerId); if (still) requestAnimationFrame(draw); });
cv.addEventListener('pointermove', e => { if (!drag) return; yaw = drag[2] + (e.clientX - drag[0])*0.01;
  pitch = Math.max(0.06, Math.min(0.8, drag[3] + (e.clientY - drag[1])*0.005)); });
function inside(pt, poly){
  let k = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++){
    const a = poly[i], b = poly[j];
    if ((a[1] > pt[1]) !== (b[1] > pt[1]) && pt[0] < (b[0]-a[0])*(pt[1]-a[1])/(b[1]-a[1]) + a[0]) k = !k;
  }
  return k;
}
function pin(zone){
  pinned = zone;
  const lit = zone ? (byZone[zone] || []) : [];
  document.querySelectorAll('.card').forEach(el => {
    el.classList.toggle('on', !!zone && lit.includes(el.dataset.src));
    el.classList.toggle('off', !!zone && !lit.includes(el.dataset.src));
  });
}
cv.addEventListener('pointerup', e => {
  const moved = drag ? Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) : 99;
  drag = null;
  if (moved < 4 && D.cards.length){
    const box = cv.getBoundingClientRect(), pt = [e.clientX - box.left, e.clientY - box.top];
    const hit = drawn.slice().reverse().find(it => inside(pt, it.pts));
    pin(hit && hit.face.zone && byZone[hit.face.zone] ? hit.face.zone : null);
  }
  if (still) requestAnimationFrame(draw);
});
document.querySelectorAll('.card').forEach(el => {
  el.addEventListener('mouseenter', () => { hover = el.dataset.src === 'policy' ? null : el.dataset.src; if (still) requestAnimationFrame(draw); });
  el.addEventListener('mouseleave', () => { hover = null; if (still) requestAnimationFrame(draw); });
  el.addEventListener('focus', () => { hover = el.dataset.src === 'policy' ? null : el.dataset.src; if (still) requestAnimationFrame(draw); });
  el.addEventListener('blur', () => { hover = null; if (still) requestAnimationFrame(draw); });
});
cv.addEventListener('dblclick', () => { touched = false; yaw = yaw0; pitch = 0.32; t0 = performance.now(); if (still) requestAnimationFrame(draw); });
cv.addEventListener('keydown', e => {
  const step = {ArrowLeft:[-0.15,0], ArrowRight:[0.15,0], ArrowUp:[0,-0.06], ArrowDown:[0,0.06]}[e.key];
  if (!step) return; e.preventDefault(); touched = true; yaw += step[0];
  pitch = Math.max(0.06, Math.min(0.8, pitch + step[1])); if (still) requestAnimationFrame(draw);
});
window.addEventListener('resize', () => requestAnimationFrame(draw));
requestAnimationFrame(draw);
})();
</script></body></html>"""
