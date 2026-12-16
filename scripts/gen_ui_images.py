# ruff: noqa: E501, S311  (SVG drawing data reads best on one line; seeded random only places trees)
"""Generate the illustrated scenes used by the landing page and sign-in screen.

The pictures are drawn in code (layered gradients, haze and soft shadows) so they are
original, small, and free of licence questions. Run from the repository root:

    python scripts/gen_ui_images.py

Each file in src/gst_copilot/ui/img/ can also be replaced by a photo of your own
(same file name, any aspect ratio close to the original); the pages crop with
object-fit: cover.
"""

from __future__ import annotations

import math
import random
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "gst_copilot" / "ui" / "img"


# --------------------------------------------------------------------------- helpers
def smooth_path(points: list[tuple[float, float]], close_to: float | None = None) -> str:
    """Catmull-Rom spline through points, as cubic Beziers. If close_to is given the
    path is closed down to that y (for filled hills and water)."""
    d = f"M{points[0][0]:.1f},{points[0][1]:.1f}"
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1, p2 = points[i], points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    if close_to is not None:
        d += f" L{points[-1][0]:.1f},{close_to:.1f} L{points[0][0]:.1f},{close_to:.1f} Z"
    return d


def ridge(
    rng: random.Random, x0: float, x1: float, base: float, amp: float, n: int, bottom: float
) -> str:
    pts = []
    for i in range(n + 1):
        x = x0 + (x1 - x0) * i / n
        y = base - amp * (0.5 + 0.5 * math.sin(i * 1.7 + rng.random() * 2)) * rng.uniform(0.6, 1.0)
        pts.append((x, y))
    return smooth_path(pts, close_to=bottom)


def lin(
    id_: str, stops: list[tuple[float, str]], x2: float = 0, y2: float = 1, extra: str = ""
) -> str:
    s = "".join(f'<stop offset="{o}" stop-color="{c}"/>' for o, c in stops)
    return (
        f'<linearGradient id="{id_}" x1="0" y1="0" x2="{x2}" y2="{y2}"{extra}>{s}</linearGradient>'
    )


def rad(
    id_: str,
    stops: list[tuple[float, str, float]],
    cx: float = 0.5,
    cy: float = 0.5,
    r: float = 0.5,
) -> str:
    s = "".join(f'<stop offset="{o}" stop-color="{c}" stop-opacity="{a}"/>' for o, c, a in stops)
    return f'<radialGradient id="{id_}" cx="{cx}" cy="{cy}" r="{r}">{s}</radialGradient>'


COMMON_DEFS = (
    '<filter id="blur2"><feGaussianBlur stdDeviation="2"/></filter>'
    '<filter id="blur6"><feGaussianBlur stdDeviation="6"/></filter>'
    '<filter id="blur14"><feGaussianBlur stdDeviation="14"/></filter>'
    '<filter id="shadow" x="-20%" y="-20%" width="140%" height="160%">'
    '<feGaussianBlur in="SourceAlpha" stdDeviation="8"/><feOffset dy="8"/>'
    '<feComponentTransfer><feFuncA type="linear" slope="0.28"/></feComponentTransfer>'
    '<feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
    '<filter id="grain" x="0" y="0" width="100%" height="100%">'
    '<feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7" result="n"/>'
    '<feColorMatrix type="saturate" values="0"/>'
    '<feComponentTransfer><feFuncA type="linear" slope="0.06"/></feComponentTransfer>'
    '<feComposite in2="SourceGraphic" operator="in"/></filter>'
)


def svg(w: int, h: int, defs: str, body: str, label: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'preserveAspectRatio="xMidYMid slice" role="img" aria-label="{label}">'
        f"<defs>{COMMON_DEFS}{defs}</defs>{body}"
        f'<rect width="{w}" height="{h}" fill="#fff" filter="url(#grain)"/></svg>\n'
    )


def cloud(x: float, y: float, s: float, opacity: float = 0.9) -> str:
    blobs = [(0, 0, 38), (34, -14, 30), (66, -4, 34), (96, 6, 24), (-30, 8, 24), (40, 14, 34)]
    parts = "".join(
        f'<ellipse cx="{x + bx * s:.1f}" cy="{y + by * s:.1f}" rx="{r * s * 1.25:.1f}" '
        f'ry="{r * s:.1f}"/>'
        for bx, by, r in blobs
    )
    return f'<g fill="#fff" opacity="{opacity}" filter="url(#blur6)">{parts}</g>'


def tree(x: float, y: float, s: float, dark: str, mid: str, light: str) -> str:
    """A rounded broadleaf tree: trunk, three shaded canopy lobes, ground shadow."""
    return (
        f'<ellipse cx="{x + 6 * s:.1f}" cy="{y + 2 * s:.1f}" rx="{22 * s:.1f}" ry="{5 * s:.1f}" '
        f'fill="#1f3a1a" opacity=".25" filter="url(#blur2)"/>'
        f'<path d="M{x - 3 * s:.1f},{y:.1f} L{x - 2 * s:.1f},{y - 26 * s:.1f} '
        f'L{x + 2 * s:.1f},{y - 26 * s:.1f} L{x + 3 * s:.1f},{y:.1f} Z" fill="#5b3b24"/>'
        f'<circle cx="{x - 10 * s:.1f}" cy="{y - 34 * s:.1f}" r="{15 * s:.1f}" fill="{dark}"/>'
        f'<circle cx="{x + 10 * s:.1f}" cy="{y - 36 * s:.1f}" r="{16 * s:.1f}" fill="{dark}"/>'
        f'<circle cx="{x:.1f}" cy="{y - 48 * s:.1f}" r="{18 * s:.1f}" fill="{mid}"/>'
        f'<circle cx="{x - 6 * s:.1f}" cy="{y - 54 * s:.1f}" r="{9 * s:.1f}" fill="{light}" opacity=".8"/>'
        f'<circle cx="{x + 8 * s:.1f}" cy="{y - 42 * s:.1f}" r="{7 * s:.1f}" fill="{light}" opacity=".45"/>'
    )


def pine(x: float, y: float, s: float, dark: str, light: str) -> str:
    return (
        f'<rect x="{x - 2 * s:.1f}" y="{y - 10 * s:.1f}" width="{4 * s:.1f}" height="{10 * s:.1f}" fill="#4a3020"/>'
        f'<path d="M{x:.1f},{y - 70 * s:.1f} L{x + 18 * s:.1f},{y - 8 * s:.1f} L{x - 18 * s:.1f},{y - 8 * s:.1f} Z" fill="{dark}"/>'
        f'<path d="M{x:.1f},{y - 70 * s:.1f} L{x - 18 * s:.1f},{y - 8 * s:.1f} L{x - 4 * s:.1f},{y - 8 * s:.1f} Z" fill="{light}" opacity=".5"/>'
    )


def paper(
    x: float,
    y: float,
    w: float,
    h: float,
    rot: float,
    lines: int,
    accent: str = "#6BAF5D",
    title: bool = True,
) -> str:
    body = f'<rect x="0" y="0" width="{w}" height="{h}" rx="4" fill="#fffdf8"/>'
    body += f'<rect x="0" y="0" width="{w}" height="{h}" rx="4" fill="none" stroke="#e7dccb"/>'
    yy = 22.0
    if title:
        body += f'<rect x="16" y="16" width="{w * 0.45:.1f}" height="9" rx="3" fill="{accent}"/>'
        yy = 40
    for i in range(lines):
        lw = (w - 32) * (0.55 + 0.45 * ((i * 37) % 10) / 10)
        body += f'<rect x="16" y="{yy:.1f}" width="{lw:.1f}" height="5" rx="2.5" fill="#d9cdb9"/>'
        yy += 13
    return f'<g transform="translate({x},{y}) rotate({rot})" filter="url(#shadow)">{body}</g>'


# --------------------------------------------------------------------------- scenes
def hero() -> str:
    w, h = 900, 680
    rng = random.Random(11)
    defs = (
        lin("sky", [(0, "#7cc3f5"), (0.55, "#bfe3fb"), (1, "#f6ecd9")])
        + rad("sun", [(0, "#fff7d6", 1), (0.35, "#ffe9a8", 0.7), (1, "#ffe9a8", 0)], 0.5, 0.5, 0.5)
        + lin("far", [(0, "#9fbfd6"), (1, "#c9dcea")])
        + lin("mid", [(0, "#86b86f"), (1, "#5f9a4c")])
        + lin("near", [(0, "#6BAF5D"), (1, "#3f7a36")])
        + lin("front", [(0, "#4f8f42"), (1, "#2f5f2a")])
        + lin("water", [(0, "#a7d8ff"), (1, "#5fa6d9")])
        + lin("glass", [(0, "#cfe9fb"), (1, "#7fb4dc")])
        + lin("wall", [(0, "#fbf3e6"), (1, "#e8d6bd")], x2=1, y2=0)
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#sky)"/>'
    b += '<circle cx="640" cy="170" r="190" fill="url(#sun)"/>'
    b += cloud(130, 120, 1.0) + cloud(520, 90, 0.8, 0.85) + cloud(760, 210, 0.7, 0.75)
    b += f'<path d="{ridge(rng, -20, 920, 360, 120, 9, h)}" fill="url(#far)"/>'
    b += f'<rect y="300" width="{w}" height="120" fill="#ffffff" opacity=".25" filter="url(#blur14)"/>'
    b += f'<path d="{ridge(rng, -20, 920, 430, 70, 7, h)}" fill="url(#mid)"/>'
    for i in range(14):
        x = 40 + i * 62 + rng.uniform(-14, 14)
        b += pine(x, 420 + rng.uniform(0, 14), 0.45 + rng.random() * 0.15, "#4d7f40", "#8cc07a")
    # river
    b += f'<path d="{ridge(rng, -20, 920, 480, 40, 6, h)}" fill="url(#near)"/>'
    # river: narrow at the horizon, widening towards the viewer
    b += (
        '<path d="M452,452 C470,470 440,500 400,530 C340,575 300,630 280,690 L560,690 '
        'C540,630 560,580 520,540 C490,505 490,475 470,452 Z" fill="url(#water)"/>'
    )
    b += '<path d="M452,452 C470,470 440,500 400,530 C340,575 300,630 280,690" stroke="#3f7a36" stroke-width="5" fill="none" opacity=".35"/>'
    # river highlights
    for i in range(6):
        y = 490 + i * 32
        x = 452 - i * 22
        b += (
            f'<path d="M{x},{y} q18,-4 36,0" stroke="#fff" stroke-width="2" '
            f'opacity=".6" fill="none" stroke-linecap="round"/>'
        )
    # office building on the right bank
    bx, by = 600, 300
    b += '<g filter="url(#shadow)">'
    b += f'<rect x="{bx}" y="{by}" width="190" height="180" rx="6" fill="url(#wall)"/>'
    b += f'<rect x="{bx - 8}" y="{by - 14}" width="206" height="18" rx="5" fill="#B57A4E"/>'
    for r_ in range(4):
        for c_ in range(4):
            b += (
                f'<rect x="{bx + 16 + c_ * 42}" y="{by + 20 + r_ * 36}" width="32" height="24" '
                f'rx="3" fill="url(#glass)"/>'
            )
            b += (
                f'<path d="M{bx + 18 + c_ * 42},{by + 42 + r_ * 36} l12,-20" stroke="#fff" '
                f'stroke-width="3" opacity=".5"/>'
            )
    b += f'<rect x="{bx + 78}" y="{by + 150}" width="34" height="30" rx="3" fill="#6d4a2f"/>'
    b += f'<rect x="{bx + 62}" y="{by + 128}" width="66" height="14" rx="3" fill="#3f7a36"/>'
    b += f'<rect x="{bx + 70}" y="{by + 133}" width="50" height="4" rx="2" fill="#f5e6d3"/>'
    b += "</g>"
    b += f'<path d="M{bx + 95},{by + 180} C{bx + 90},540 {bx + 40},580 {bx + 10},700" stroke="#e8d6bd" stroke-width="16" fill="none" opacity=".9"/>'
    # front bank with trees
    b += f'<path d="{smooth_path([(-20, 596), (90, 572), (200, 590), (270, 640), (300, 690)], h)}" fill="url(#front)"/>'
    b += f'<path d="{smooth_path([(540, 690), (580, 630), (680, 600), (800, 586), (920, 598)], h)}" fill="url(#front)"/>'
    b += tree(70, 600, 1.5, "#2f6b2a", "#4f9340", "#8ccf6f")
    b += tree(190, 620, 1.1, "#2f6b2a", "#5aa048", "#94d27a")
    b += tree(840, 610, 1.6, "#2f6b2a", "#4f9340", "#8ccf6f")
    b += tree(560, 470, 0.8, "#356f2e", "#5aa048", "#94d27a")
    b += tree(820, 470, 0.7, "#356f2e", "#5aa048", "#94d27a")
    # birds
    for bxx, byy in [(300, 160), (330, 150), (350, 172)]:
        b += f'<path d="M{bxx},{byy} q6,-6 12,0 q6,-6 12,0" stroke="#3d4b55" stroke-width="2" fill="none"/>'
    return svg(w, h, defs, b, "A sunny valley with a river and a small office building among trees")


def desk() -> str:
    w, h = 520, 620
    defs = (
        lin("wallD", [(0, "#f6ead8"), (1, "#ead7bd")])
        + lin("win", [(0, "#8fcdf6"), (1, "#d9efff")])
        + lin("deskTop", [(0, "#c48b5c"), (1, "#9c6a42")])
        + lin("deskFront", [(0, "#8a5a36"), (1, "#6e4528")])
        + lin("screen", [(0, "#f9fafb"), (1, "#eef3ee")])
        + lin("lap", [(0, "#d7dbe0"), (1, "#a9b0b8")])
        + rad("light", [(0, "#fff6dc", 0.9), (1, "#fff6dc", 0)], 0.5, 0.3, 0.6)
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#wallD)"/>'
    # window with view
    b += '<rect x="70" y="50" width="380" height="270" rx="10" fill="#fffaf2" filter="url(#shadow)"/>'
    b += '<rect x="84" y="64" width="352" height="242" rx="6" fill="url(#win)"/>'
    b += cloud(170, 120, 0.6) + cloud(340, 100, 0.5, 0.8)
    b += f'<path d="{smooth_path([(84, 250), (160, 215), (250, 240), (340, 200), (436, 230)], 306)}" fill="#8fbf78"/>'
    b += f'<path d="{smooth_path([(84, 280), (190, 255), (300, 275), (436, 252)], 306)}" fill="#5f9a4c"/>'
    b += '<rect x="256" y="64" width="8" height="242" fill="#fffaf2"/><rect x="84" y="182" width="352" height="8" fill="#fffaf2"/>'
    b += f'<rect width="{w}" height="{h}" fill="url(#light)"/>'
    # plant
    b += '<path d="M410,420 l8,52 h44 l8,-52 z" fill="#B57A4E"/><rect x="404" y="412" width="72" height="12" rx="4" fill="#9a6640"/>'
    for ang, ln in [(-60, 70), (-30, 90), (0, 96), (25, 84), (55, 66), (-80, 50), (80, 50)]:
        a = math.radians(ang - 90)
        x2, y2 = 440 + ln * math.cos(a), 414 + ln * math.sin(a)
        b += (
            f'<path d="M440,414 Q{440 + ln * 0.3 * math.cos(a) + 10:.0f},{414 + ln * 0.6 * math.sin(a):.0f} {x2:.0f},{y2:.0f}" '
            f'stroke="#3f7a36" stroke-width="3" fill="none"/>'
        )
        b += f'<ellipse cx="{x2:.0f}" cy="{y2:.0f}" rx="16" ry="7" transform="rotate({ang - 60} {x2:.0f} {y2:.0f})" fill="#6BAF5D"/>'
    # desk
    b += '<rect x="0" y="470" width="520" height="34" fill="url(#deskTop)"/>'
    b += '<rect x="0" y="504" width="520" height="116" fill="url(#deskFront)"/>'
    b += '<rect x="0" y="500" width="520" height="6" fill="#000" opacity=".12"/>'
    # laptop
    b += '<g filter="url(#shadow)">'
    b += '<path d="M120,330 h230 a10,10 0 0 1 10,10 v130 h-250 v-130 a10,10 0 0 1 10,-10 z" fill="#3a3f45"/>'
    b += '<rect x="122" y="342" width="226" height="122" rx="3" fill="url(#screen)"/>'
    # chart on screen
    b += '<rect x="134" y="352" width="70" height="8" rx="3" fill="#3f7a36"/>'
    for i, v in enumerate([40, 58, 46, 72, 64, 88]):
        b += f'<rect x="{140 + i * 22}" y="{452 - v}" width="14" height="{v}" rx="3" fill="{"#6BAF5D" if i % 2 else "#a7d8ff"}"/>'
    b += '<path d="M276,368 h60 M276,382 h48 M276,396 h56" stroke="#c9bda8" stroke-width="5" stroke-linecap="round"/>'
    b += '<circle cx="306" cy="428" r="20" fill="none" stroke="#e8d6bd" stroke-width="8"/><path d="M306,408 a20,20 0 0 1 19,14" stroke="#B57A4E" stroke-width="8" fill="none"/>'
    b += '<path d="M90,470 h290 l-14,14 h-262 z" fill="url(#lap)"/>'
    b += "</g>"
    # mug and papers
    b += paper(20, 452, 120, 70, -6, 2, "#B57A4E", True)
    b += '<g filter="url(#shadow)"><rect x="380" y="430" width="44" height="50" rx="8" fill="#f9fafb"/><path d="M424,442 q18,2 16,16 q-2,12 -16,12" stroke="#f9fafb" stroke-width="7" fill="none"/><rect x="380" y="444" width="44" height="10" fill="#6BAF5D"/></g>'
    b += '<path d="M396,420 q-6,-12 2,-22 M408,422 q-6,-12 2,-22" stroke="#fff" stroke-width="3" opacity=".7" fill="none" filter="url(#blur2)"/>'
    return svg(
        w, h, defs, b, "An office desk with a laptop showing charts, a plant and a coffee mug"
    )


def ledger() -> str:
    w, h = 420, 340
    defs = lin("tbl", [(0, "#d9a777"), (1, "#b57a4e")], x2=1, y2=1) + lin(
        "calc", [(0, "#4b5560"), (1, "#2f363d")]
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#tbl)"/>'
    for i in range(9):
        b += f'<path d="M0,{i * 40 + 12} C140,{i * 40 + 4} 280,{i * 40 + 22} 420,{i * 40 + 10}" stroke="#8f5c35" stroke-width="2" opacity=".18" fill="none"/>'
    b += paper(40, 40, 200, 250, -4, 12, "#3f7a36")
    b += paper(170, 70, 190, 220, 5, 10, "#B57A4E")
    # calculator
    b += '<g transform="translate(250,150) rotate(-8)" filter="url(#shadow)">'
    b += '<rect width="120" height="160" rx="12" fill="url(#calc)"/>'
    b += '<rect x="12" y="12" width="96" height="32" rx="4" fill="#c9e7c0"/>'
    b += '<path d="M60,34 h40" stroke="#2f5f2a" stroke-width="6" stroke-linecap="round"/>'
    for r_ in range(4):
        for c_ in range(4):
            col = "#6BAF5D" if (c_ == 3 and r_ == 3) else ("#B57A4E" if c_ == 3 else "#e9edf0")
            b += f'<rect x="{12 + c_ * 25}" y="{54 + r_ * 25}" width="20" height="19" rx="4" fill="{col}"/>'
    b += "</g>"
    # pen
    b += '<g transform="translate(60,300) rotate(-24)" filter="url(#shadow)"><rect width="170" height="10" rx="5" fill="#2f5f2a"/><path d="M170,0 l18,5 l-18,5 z" fill="#d1c4ae"/><rect x="20" y="-2" width="6" height="14" rx="2" fill="#c9a24d"/></g>'
    # stamp circle
    b += '<circle cx="118" cy="226" r="30" fill="none" stroke="#3f7a36" stroke-width="4" opacity=".55" transform="rotate(-14 118 226)"/>'
    b += '<path d="M104,226 l10,10 l18,-20" stroke="#3f7a36" stroke-width="5" fill="none" opacity=".6" stroke-linecap="round"/>'
    return svg(w, h, defs, b, "Invoices and a ledger on a wooden table with a calculator and pen")


def feature_backdrop(top: str, bottom: str) -> str:
    return lin("bg", [(0, top), (1, bottom)]) + rad(
        "glow", [(0, "#ffffff", 0.7), (1, "#ffffff", 0)], 0.3, 0.2, 0.7
    )


def feat_calendar() -> str:
    w, h = 480, 360
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="270" width="480" height="90" fill="#b57a4e"/><rect x="0" y="266" width="480" height="8" fill="#9a6640"/>'
    b += '<g filter="url(#shadow)"><rect x="110" y="50" width="250" height="230" rx="14" fill="#fffdf8"/>'
    b += (
        '<path d="M110,64 a14,14 0 0 1 14,-14 h222 a14,14 0 0 1 14,14 v42 h-250 z" fill="#3f7a36"/>'
    )
    b += '<rect x="150" y="36" width="10" height="34" rx="5" fill="#5b3b24"/><rect x="310" y="36" width="10" height="34" rx="5" fill="#5b3b24"/>'
    b += '<rect x="176" y="70" width="120" height="14" rx="5" fill="#f5e6d3"/>'
    for r_ in range(4):
        for c_ in range(6):
            x, y = 128 + c_ * 37, 122 + r_ * 38
            fill = "#f2ebe0"
            if (r_, c_) in [(1, 2)]:
                fill = "#6BAF5D"
            elif (r_, c_) in [(2, 4)]:
                fill = "#e8b38a"
            b += f'<rect x="{x}" y="{y}" width="30" height="30" rx="6" fill="{fill}"/>'
    b += '<path d="M204,174 l6,6 l12,-12" stroke="#fff" stroke-width="3.5" fill="none" stroke-linecap="round"/>'
    b += "</g>"
    b += '<g filter="url(#shadow)"><circle cx="372" cy="246" r="44" fill="#fffdf8"/><circle cx="372" cy="246" r="36" fill="none" stroke="#e7dccb" stroke-width="3"/><path d="M372,222 v24 l16,10" stroke="#3f7a36" stroke-width="5" stroke-linecap="round" fill="none"/></g>'
    return svg(
        w,
        h,
        feature_backdrop("#cfe9fb", "#f5e6d3"),
        b,
        "A wall calendar with due dates marked and a clock",
    )


def feat_notice() -> str:
    w, h = 480, 360
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="280" width="480" height="80" fill="#8a5a36"/>'
    b += paper(150, 40, 200, 250, 4, 11, "#B57A4E")
    b += '<g filter="url(#shadow)" transform="translate(60,170) rotate(-8)">'
    b += '<rect width="210" height="130" rx="8" fill="#f2e2c9"/>'
    b += '<path d="M0,8 L105,78 L210,8" stroke="#d8c2a0" stroke-width="3" fill="none"/>'
    b += '<path d="M0,130 L80,62 M210,130 L130,62" stroke="#e0ccad" stroke-width="2" fill="none"/>'
    b += '<circle cx="105" cy="80" r="18" fill="#a33b2b"/><circle cx="105" cy="80" r="11" fill="none" stroke="#7d2a1e" stroke-width="2"/>'
    b += "</g>"
    b += '<g filter="url(#shadow)"><rect x="300" y="200" width="120" height="44" rx="22" fill="#3f7a36"/><rect x="318" y="217" width="84" height="10" rx="5" fill="#f5e6d3"/></g>'
    return svg(
        w,
        h,
        feature_backdrop("#f5e6d3", "#e9d2b4"),
        b,
        "A department notice letter with a sealed envelope and a reply tag",
    )


def feat_itc() -> str:
    w, h = 480, 360
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="286" width="480" height="74" fill="#b57a4e"/>'
    # balance scale
    b += '<g filter="url(#shadow)">'
    b += '<rect x="234" y="90" width="12" height="190" rx="4" fill="#8a5a36"/><rect x="190" y="270" width="100" height="16" rx="6" fill="#6e4528"/>'
    b += '<rect x="110" y="96" width="260" height="10" rx="5" fill="#9a6640"/><circle cx="240" cy="92" r="12" fill="#c9a24d"/>'
    for cx in (130, 350):
        b += f'<path d="M{cx},104 L{cx - 46},190 M{cx},104 L{cx + 46},190" stroke="#7a6a55" stroke-width="2"/>'
        b += f'<path d="M{cx - 58},190 h116 a58,22 0 0 1 -116,0 z" fill="#c9a24d"/>'
    b += "</g>"
    b += paper(80, 140, 96, 60, -6, 2, "#3f7a36", True)
    b += paper(300, 140, 96, 60, 6, 2, "#B57A4E", True)
    b += '<g filter="url(#shadow)"><circle cx="240" cy="226" r="24" fill="#6BAF5D"/><path d="M228,226 l8,8 l16,-16" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round"/></g>'
    return svg(
        w,
        h,
        feature_backdrop("#d9efd2", "#f5e6d3"),
        b,
        "A balance scale weighing two invoices that match",
    )


def feat_law() -> str:
    w, h = 480, 360
    defs = feature_backdrop("#cfe9fb", "#e8efe0") + lin("cover", [(0, "#3f7a36"), (1, "#2c5a26")])
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="292" width="480" height="68" fill="#9a6640"/>'
    # stacked books
    books = [
        (70, 252, 200, 40, "#B57A4E"),
        (82, 214, 180, 38, "#2f5f2a"),
        (64, 178, 212, 36, "#c9a24d"),
    ]
    for x, y, bw, bh, col in books:
        b += f'<g filter="url(#shadow)"><rect x="{x}" y="{y}" width="{bw}" height="{bh}" rx="4" fill="{col}"/>'
        b += f'<rect x="{x + 8}" y="{y + 4}" width="{bw - 16}" height="{bh - 8}" rx="2" fill="none" stroke="#fff" stroke-opacity=".35"/></g>'
    # open book
    b += '<g filter="url(#shadow)">'
    b += '<path d="M250,170 C290,150 340,150 400,166 V290 C340,276 290,276 250,294 Z" fill="#fffdf8"/>'
    b += '<path d="M250,170 C230,152 190,150 160,158 V170" fill="none"/>'
    b += '<path d="M250,170 V294" stroke="#e1d4bf" stroke-width="2"/>'
    for i in range(7):
        y = 186 + i * 13
        b += f'<path d="M264,{y + 2} C300,{y - 8} 340,{y - 8} 386,{y + 2}" stroke="#d9cdb9" stroke-width="4" fill="none" stroke-linecap="round"/>'
    b += '<path d="M264,186 C280,180 296,178 310,178" stroke="#6BAF5D" stroke-width="5" fill="none" stroke-linecap="round"/>'
    b += "</g>"
    # magnifier
    b += '<g filter="url(#shadow)" transform="translate(330,92) rotate(30)"><circle r="38" fill="#e8f6ff" fill-opacity=".6" stroke="#5b3b24" stroke-width="9"/><rect x="-6" y="40" width="12" height="60" rx="6" fill="#5b3b24"/><path d="M-20,-14 a24,24 0 0 1 20,-12" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round"/></g>'
    return svg(w, h, defs, b, "Law books with an open volume and a magnifying glass")


def quote_band() -> str:
    w, h = 1600, 460
    rng = random.Random(5)
    defs = (
        lin("sky", [(0, "#f6c98f"), (0.45, "#f8dcb4"), (1, "#cfe9fb")])
        + rad("sun", [(0, "#fff3c9", 1), (0.4, "#ffd98a", 0.6), (1, "#ffd98a", 0)], 0.5, 0.5, 0.5)
        + lin("far", [(0, "#c7a98f"), (1, "#d9c3ad")])
        + lin("mid", [(0, "#9cbf7d"), (1, "#7aa760")])
        + lin("near", [(0, "#6BAF5D"), (1, "#3f7a36")])
        + lin("field", [(0, "#d7c27a"), (1, "#b79f55")])
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#sky)"/>'
    b += '<circle cx="1180" cy="210" r="200" fill="url(#sun)"/>'
    b += cloud(260, 90, 1.1, 0.7) + cloud(900, 70, 0.9, 0.6)
    b += f'<path d="{ridge(rng, -20, 1620, 250, 110, 12, h)}" fill="url(#far)"/>'
    b += f'<rect y="220" width="{w}" height="90" fill="#fff" opacity=".3" filter="url(#blur14)"/>'
    b += f'<path d="{ridge(rng, -20, 1620, 320, 60, 10, h)}" fill="url(#mid)"/>'
    b += f'<path d="{smooth_path([(-20, 360), (400, 340), (800, 372), (1200, 346), (1620, 366)], h)}" fill="url(#field)"/>'
    for i in range(14):
        y = 370 + i * 7
        b += f'<path d="M-20,{y} C400,{y - 14} 1200,{y + 10} 1620,{y - 4}" stroke="#9c8445" stroke-width="1.5" opacity=".35" fill="none"/>'
    b += f'<path d="{smooth_path([(-20, 410), (300, 392), (700, 420), (1100, 398), (1620, 418)], h)}" fill="url(#near)"/>'
    for x in range(30, 1600, 140):
        b += tree(
            x + rng.uniform(-30, 30),
            330 + rng.uniform(0, 20),
            0.55 + rng.random() * 0.2,
            "#4d7f40",
            "#6aa356",
            "#a2d088",
        )
    return svg(w, h, defs, b, "Fields and hills at golden hour")


SCENES = {
    "hero.svg": hero,
    "about-desk.svg": desk,
    "about-ledger.svg": ledger,
    "feat-calendar.svg": feat_calendar,
    "feat-notice.svg": feat_notice,
    "feat-itc.svg": feat_itc,
    "feat-law.svg": feat_law,
    "quote-band.svg": quote_band,
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in SCENES.items():
        (OUT / name).write_text(fn(), encoding="utf-8")
        print(f"wrote {name} ({(OUT / name).stat().st_size} bytes)")


if __name__ == "__main__":
    main()
