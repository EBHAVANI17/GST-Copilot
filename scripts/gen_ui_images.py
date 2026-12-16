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
from xml.sax.saxutils import escape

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
FONT = "Inter, 'Segoe UI', Roboto, Arial, sans-serif"


def text(
    x: float,
    y: float,
    s: str,
    size: float = 12,
    weight: int = 500,
    fill: str = "#2B2A26",
    anchor: str = "start",
    spacing: float = 0,
) -> str:
    ls = f' letter-spacing="{spacing}"' if spacing else ""
    return (
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}"{ls}>{escape(s)}</text>'
    )


def tax_invoice(x: float, y: float, rot: float, scale: float = 1.0) -> str:
    """A GST tax invoice with GSTIN, HSN lines and the CGST / SGST split."""
    w, h = 300, 380
    b = f'<rect width="{w}" height="{h}" rx="6" fill="#fffdf8"/><rect width="{w}" height="{h}" rx="6" fill="none" stroke="#e7dccb"/>'
    b += '<rect width="300" height="54" rx="6" fill="#3F7A36"/><rect y="40" width="300" height="14" fill="#3F7A36"/>'
    b += text(20, 33, "TAX INVOICE", 18, 800, "#fff", spacing=2)
    b += text(280, 33, "No. 2026/1184", 11, 600, "#D9EBD3", "end")
    b += text(20, 78, "Acme Traders", 13, 700)
    b += text(20, 95, "GSTIN 29ABCDE1234F1Z5", 10.5, 600, "#6B665C")
    b += text(280, 78, "16 Dec 2026", 11, 500, "#6B665C", "end")
    b += text(280, 95, "Place of supply: 29-KA", 10, 500, "#6B665C", "end")
    b += '<rect x="20" y="108" width="260" height="22" rx="4" fill="#F5ECDF"/>'
    for cx, label, anc in [(28, "Item", "start"), (150, "HSN", "start"), (272, "Amount", "end")]:
        b += text(cx, 123, label, 10, 700, "#6B665C", anc)
    rows = [
        ("Cotton fabric", "5208", "30,000.00"),
        ("Stitching service", "9988", "12,000.00"),
        ("Packing", "4819", "8,000.00"),
    ]
    yy = 150
    for item, hsn, amt in rows:
        b += (
            text(28, yy, item, 11, 500)
            + text(150, yy, hsn, 11, 500, "#6B665C")
            + text(272, yy, amt, 11, 600, anchor="end")
        )
        b += f'<path d="M20,{yy + 9} H280" stroke="#EFE5D6"/>'
        yy += 26
    b += text(122, 240, "Taxable value", 11, 500, "#6B665C") + text(
        272, 240, "50,000.00", 11, 600, anchor="end"
    )
    b += text(122, 262, "CGST @ 9%", 11, 700, "#3F7A36") + text(
        272, 262, "4,500.00", 11, 700, "#3F7A36", "end"
    )
    b += text(122, 284, "SGST @ 9%", 11, 700, "#3F7A36") + text(
        272, 284, "4,500.00", 11, 700, "#3F7A36", "end"
    )
    b += '<path d="M122,296 H280" stroke="#2B2A26" stroke-width="1.5"/>'
    b += text(122, 318, "Total", 13, 800) + text(272, 318, "₹ 59,000.00", 13, 800, anchor="end")
    # QR-ish e-invoice block
    b += '<rect x="20" y="228" width="92" height="92" rx="4" fill="#fff" stroke="#e7dccb"/>'
    for i in range(8):
        for j in range(8):
            if (
                (i * 7 + j * 3 + i * j) % 5 < 2
                or (i < 2 and j < 2)
                or (i > 5 and j < 2)
                or (i < 2 and j > 5)
            ):
                b += f'<rect x="{26 + j * 10}" y="{234 + i * 10}" width="9" height="9" fill="#2B2A26"/>'
    b += text(66, 336, "IRN e-invoice", 9, 600, "#6B665C", "middle")
    b += text(20, 362, "Amount in words: Fifty nine thousand rupees only", 9.5, 500, "#8A8478")
    return f'<g transform="translate({x},{y}) rotate({rot}) scale({scale})" filter="url(#shadow)">{b}</g>'


def coins(x: float, y: float, n: int, s: float = 1.0) -> str:
    """A stack of rupee coins."""
    b = ""
    for i in range(n):
        cy = y - i * 9 * s
        b += f'<ellipse cx="{x}" cy="{cy + 4 * s}" rx="{30 * s}" ry="{11 * s}" fill="#b8892f"/>'
        b += f'<ellipse cx="{x}" cy="{cy}" rx="{30 * s}" ry="{11 * s}" fill="#e0b64e"/>'
    top = y - (n - 1) * 9 * s
    b += f'<ellipse cx="{x}" cy="{top}" rx="{22 * s}" ry="{7.5 * s}" fill="none" stroke="#b8892f" stroke-width="1.5"/>'
    b += text(x, top + 5 * s, "₹", 13 * s, 800, "#8a6420", "middle")
    return f'<g filter="url(#shadow)">{b}</g>'


def calculator(x: float, y: float, rot: float, s: float = 1.0) -> str:
    b = '<rect width="120" height="160" rx="12" fill="url(#calc)"/>'
    b += '<rect x="12" y="12" width="96" height="34" rx="4" fill="#c9e7c0"/>'
    b += text(102, 37, "18%", 18, 800, "#2f5f2a", "end")
    for r_ in range(4):
        for c_ in range(4):
            col = "#6BAF5D" if (c_ == 3 and r_ == 3) else ("#B57A4E" if c_ == 3 else "#e9edf0")
            b += f'<rect x="{12 + c_ * 25}" y="{56 + r_ * 25}" width="20" height="19" rx="4" fill="{col}"/>'
    return (
        f'<g transform="translate({x},{y}) rotate({rot}) scale({s})" filter="url(#shadow)">{b}</g>'
    )


def stamp(x: float, y: float, word: str, rot: float, color: str = "#3F7A36", r: float = 46) -> str:
    return (
        f'<g transform="translate({x},{y}) rotate({rot})" opacity=".85">'
        f'<circle r="{r}" fill="none" stroke="{color}" stroke-width="4"/>'
        f'<circle r="{r - 8}" fill="none" stroke="{color}" stroke-width="1.5"/>'
        + text(0, -r * 0.28, "GST", r * 0.26, 800, color, "middle", 2)
        + text(0, r * 0.2, word, r * 0.34, 900, color, "middle", 1)
        + text(0, r * 0.52, "16.12.2026", r * 0.17, 700, color, "middle")
        + "</g>"
    )


def laptop_3b(x: float, y: float, s: float = 1.0) -> str:
    """A laptop showing a GSTR-3B filing screen."""
    b = '<path d="M10,0 h360 a12,12 0 0 1 12,12 v220 h-384 v-220 a12,12 0 0 1 12,-12 z" fill="#3a3f45"/>'
    b += '<rect x="10" y="12" width="362" height="210" rx="4" fill="#F9FAFB"/>'
    b += '<rect x="10" y="12" width="362" height="34" rx="4" fill="#2C5A26"/><rect x="10" y="38" width="362" height="8" fill="#2C5A26"/>'
    b += text(24, 34, "GSTR-3B", 14, 800, "#fff") + text(
        92, 34, "Nov 2026 · 29ABCDE1234F1Z5", 10.5, 500, "#C4DABD"
    )
    b += '<rect x="290" y="20" width="72" height="20" rx="10" fill="#6BAF5D"/>' + text(
        326, 34, "Filed", 11, 800, "#fff", "middle"
    )
    rows = [
        ("3.1 (a) Outward taxable supplies", "₹ 8,42,000"),
        ("3.1 (b) Zero rated", "₹ 1,20,000"),
        ("4 (A) ITC available", "₹ 96,480"),
        ("6.1 Tax payable (IGST)", "₹ 12,300"),
        ("6.1 Tax payable (CGST + SGST)", "₹ 42,860"),
    ]
    yy = 70
    for label, amt in rows:
        b += text(24, yy, label, 10.5, 500, "#4E4A42") + text(
            358, yy, amt, 10.5, 700, "#2B2A26", "end"
        )
        b += f'<path d="M24,{yy + 9} H358" stroke="#EFE5D6"/>'
        yy += 27
    b += '<rect x="24" y="200" width="120" height="14" rx="7" fill="#E6F1E1"/><rect x="24" y="200" width="96" height="14" rx="7" fill="#6BAF5D"/>'
    b += text(152, 211, "ITC matched with GSTR-2B: 80%", 9.5, 600, "#3F7A36")
    b += '<path d="M-30,232 h442 l-22,22 h-398 z" fill="url(#lap)"/>'
    return f'<g transform="translate({x},{y}) scale({s})" filter="url(#shadow)">{b}</g>'


def hero() -> str:
    w, h = 900, 680
    defs = (
        lin("wall", [(0, "#cfe9fb"), (0.6, "#e8f3fb"), (1, "#f6ecd9")])
        + rad("light", [(0, "#fff6dc", 0.9), (1, "#fff6dc", 0)], 0.75, 0.15, 0.6)
        + lin("deskTop", [(0, "#c48b5c"), (1, "#9c6a42")])
        + lin("deskFront", [(0, "#8a5a36"), (1, "#6e4528")])
        + lin("lap", [(0, "#d7dbe0"), (1, "#a9b0b8")])
        + lin("calc", [(0, "#4b5560"), (1, "#2f363d")])
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#wall)"/><rect width="{w}" height="{h}" fill="url(#light)"/>'
    # wall: window with a soft landscape, and a wall calendar marking GST due dates
    b += '<rect x="520" y="40" width="330" height="220" rx="10" fill="#fffaf2" filter="url(#shadow)"/>'
    b += '<rect x="534" y="54" width="302" height="192" rx="6" fill="#9fd3f7"/>'
    b += cloud(600, 100, 0.5) + cloud(760, 86, 0.4, 0.8)
    b += f'<path d="{smooth_path([(534, 200), (600, 170), (680, 190), (760, 160), (836, 180)], 246)}" fill="#8fbf78"/>'
    b += f'<path d="{smooth_path([(534, 226), (640, 206), (740, 222), (836, 204)], 246)}" fill="#5f9a4c"/>'
    b += '<rect x="682" y="54" width="8" height="192" fill="#fffaf2"/>'
    b += '<g filter="url(#shadow)"><rect x="60" y="50" width="200" height="190" rx="10" fill="#fffdf8"/>'
    b += '<path d="M60,60 a10,10 0 0 1 10,-10 h180 a10,10 0 0 1 10,10 v30 h-200 z" fill="#B57A4E"/>'
    b += text(160, 78, "DECEMBER 2026", 13, 800, "#fff", "middle", 1.5)
    for i in range(5):
        for j in range(7):
            d = i * 7 + j + 1
            if d > 31:
                continue
            cx, cy = 76 + j * 26, 108 + i * 26
            fill, col = "none", "#6B665C"
            if d in (11, 20):
                fill, col = "#3F7A36", "#fff"
            b += f'<rect x="{cx - 2}" y="{cy - 13}" width="22" height="19" rx="5" fill="{fill}"/>'
            b += text(cx + 9, cy + 1, str(d), 10, 700, col, "middle")
    b += text(160, 236, "11 GSTR-1 · 20 GSTR-3B", 10, 700, "#3F7A36", "middle")
    b += "</g>"
    b += person(
        770,
        250,
        1.15,
        "#a8714a",
        "#1f1a17",
        "#2C5A26",
        "short",
        glasses=True,
        torso=240,
        holding="INVOICE",
    )
    # desk
    b += '<rect x="0" y="470" width="900" height="40" fill="url(#deskTop)"/>'
    b += '<rect x="0" y="510" width="900" height="170" fill="url(#deskFront)"/>'
    b += '<rect x="0" y="506" width="900" height="6" fill="#000" opacity=".12"/>'
    b += person(492, 202, 1.25, "#c98a5e", "#2b1d14", "#5a8fb0", "bun", bindi=True, torso=70)
    b += laptop_3b(300, 236, 1.0)
    b += tax_invoice(12, 306, -7, 0.88)
    b += coins(640, 500, 6, 1.0) + coins(705, 510, 4, 0.9)
    b += calculator(730, 440, 10, 0.8)
    b += stamp(330, 600, "PAID", -14, "#9A5F2E", 42)
    return svg(
        w,
        h,
        defs,
        b,
        "A GST desk: a GSTR-3B return marked filed on a laptop, a tax invoice with CGST and SGST, rupee coins and a calendar with GST due dates",
    )


def desk() -> str:
    """Portrait card: a CA's desk with the firm's GST dashboard on a laptop."""
    w, h = 520, 620
    defs = (
        lin("wallD", [(0, "#f6ead8"), (1, "#ead7bd")])
        + lin("deskTop", [(0, "#c48b5c"), (1, "#9c6a42")])
        + lin("deskFront", [(0, "#8a5a36"), (1, "#6e4528")])
        + lin("lap", [(0, "#d7dbe0"), (1, "#a9b0b8")])
        + rad("light", [(0, "#fff6dc", 0.9), (1, "#fff6dc", 0)], 0.5, 0.2, 0.6)
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#wallD)"/><rect width="{w}" height="{h}" fill="url(#light)"/>'
    # wall board with client due-date cards
    b += '<rect x="50" y="40" width="420" height="250" rx="12" fill="#B57A4E" filter="url(#shadow)"/>'
    b += '<rect x="62" y="52" width="396" height="226" rx="8" fill="#d9b48c"/>'
    cards = [
        (80, 70, "GSTR-1", "Bharat Foods", "11 Dec", "#3F7A36"),
        (220, 64, "GSTR-3B", "Delhi Textiles", "20 Dec", "#9A5F2E"),
        (340, 74, "ASMT-10", "Acme Traders", "Reply 18 Dec", "#B42318"),
        (100, 172, "GSTR-9", "Kiran Steels", "31 Dec", "#3F7A36"),
        (250, 168, "ITC recon", "Mehta & Sons", "Done", "#3F7A36"),
    ]
    for cx, cy, form, client, due, col in cards:
        rot = ((cx * 7) % 9) - 4
        b += f'<g transform="translate({cx},{cy}) rotate({rot})" filter="url(#shadow)">'
        b += '<rect width="118" height="84" rx="6" fill="#fffdf8"/>'
        b += f'<circle cx="59" cy="4" r="5" fill="{col}"/>'
        b += (
            text(12, 30, form, 15, 800, col)
            + text(12, 50, client, 10.5, 600, "#4E4A42")
            + text(12, 70, due, 10, 700, "#6B665C")
        )
        b += "</g>"
    b += person(
        420,
        330,
        0.9,
        "#b07a52",
        "#1f1a17",
        "#B57A4E",
        "long",
        bindi=True,
        torso=200,
        holding="GSTR-1",
    )
    # desk
    b += '<rect x="0" y="470" width="520" height="34" fill="url(#deskTop)"/><rect x="0" y="504" width="520" height="116" fill="url(#deskFront)"/>'
    b += person(235, 300, 1.0, "#d39b72", "#3a2a1e", "#3F7A36", "short", glasses=True, torso=40)
    # laptop with firm dashboard
    b += '<g filter="url(#shadow)">'
    b += '<path d="M110,320 h250 a10,10 0 0 1 10,10 v140 h-270 v-140 a10,10 0 0 1 10,-10 z" fill="#3a3f45"/>'
    b += '<rect x="112" y="332" width="246" height="132" rx="3" fill="#F9FAFB"/>'
    b += text(124, 352, "GST Copilot · Dashboard", 10, 800, "#3F7A36")
    for i, (lab, val, col) in enumerate(
        [
            ("Open tasks", "18", "#3F7A36"),
            ("Due in 7 days", "6", "#B45309"),
            ("Notices", "3", "#B42318"),
        ]
    ):
        bx = 124 + i * 76
        b += f'<rect x="{bx}" y="362" width="68" height="44" rx="6" fill="#F5ECDF"/>'
        b += text(bx + 8, 377, lab, 7.5, 600, "#6B665C") + text(bx + 8, 399, val, 16, 800, col)
    for i, v in enumerate([28, 40, 34, 52, 46, 60, 56]):
        b += f'<rect x="{128 + i * 30}" y="{456 - v * 0.75:.0f}" width="18" height="{v * 0.75:.0f}" rx="3" fill="{"#6BAF5D" if i % 2 else "#a7d8ff"}"/>'
    b += '<path d="M80,470 h310 l-14,14 h-282 z" fill="url(#lap)"/>'
    b += "</g>"
    b += coins(430, 474, 5, 0.8)
    b += '<g filter="url(#shadow)"><rect x="24" y="430" width="44" height="50" rx="8" fill="#f9fafb"/><path d="M68,442 q18,2 16,16 q-2,12 -16,12" stroke="#f9fafb" stroke-width="7" fill="none"/><rect x="24" y="444" width="44" height="10" fill="#6BAF5D"/></g>'
    return svg(
        w,
        h,
        defs,
        b,
        "A tax practitioner's desk: a board of client GST due dates and a laptop with the firm's dashboard",
    )


def ledger() -> str:
    w, h = 420, 340
    defs = lin("tbl", [(0, "#d9a777"), (1, "#b57a4e")], x2=1, y2=1) + lin(
        "calc", [(0, "#4b5560"), (1, "#2f363d")]
    )
    b = f'<rect width="{w}" height="{h}" fill="url(#tbl)"/>'
    for i in range(9):
        b += f'<path d="M0,{i * 40 + 12} C140,{i * 40 + 4} 280,{i * 40 + 22} 420,{i * 40 + 10}" stroke="#8f5c35" stroke-width="2" opacity=".18" fill="none"/>'
    b += tax_invoice(20, 30, -6, 0.72)
    b += calculator(270, 140, -8)
    b += coins(220, 316, 4, 0.8)
    b += stamp(330, 76, "FILED", 12, "#3F7A36", 40)
    return svg(
        w,
        h,
        defs,
        b,
        "A GST tax invoice with CGST and SGST, a calculator at 18 percent, rupee coins and a FILED stamp",
    )


def feature_backdrop(top: str, bottom: str) -> str:
    return lin("bg", [(0, top), (1, bottom)]) + rad(
        "glow", [(0, "#ffffff", 0.7), (1, "#ffffff", 0)], 0.3, 0.2, 0.7
    )


def feat_calendar() -> str:
    w, h = 480, 360
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="282" width="480" height="78" fill="#b57a4e"/><rect x="0" y="278" width="480" height="8" fill="#9a6640"/>'
    b += '<g filter="url(#shadow)"><rect x="70" y="34" width="290" height="252" rx="14" fill="#fffdf8"/>'
    b += '<path d="M70,48 a14,14 0 0 1 14,-14 h262 a14,14 0 0 1 14,14 v36 h-290 z" fill="#3F7A36"/>'
    b += '<rect x="112" y="22" width="10" height="30" rx="5" fill="#5b3b24"/><rect x="308" y="22" width="10" height="30" rx="5" fill="#5b3b24"/>'
    b += text(215, 69, "DECEMBER 2026", 15, 800, "#fff", "middle", 2)
    for j, d in enumerate("MTWTFSS"):
        b += text(98 + j * 39, 104, d, 10, 700, "#8A8478", "middle")
    marks = {
        11: ("#3F7A36", "GSTR-1"),
        13: ("#6BAF5D", "IFF"),
        18: ("#B42318", "Reply"),
        20: ("#9A5F2E", "GSTR-3B"),
        31: ("#3F7A36", "GSTR-9"),
    }
    for i in range(5):
        for j in range(7):
            d = i * 7 + j + 1
            if d > 31:
                continue
            cx, cy = 98 + j * 39, 126 + i * 32
            if d in marks:
                col, _ = marks[d]
                b += f'<rect x="{cx - 17}" y="{cy - 16}" width="34" height="28" rx="7" fill="{col}"/>'
                b += text(cx, cy + 3, str(d), 12, 800, "#fff", "middle")
            else:
                b += text(cx, cy + 3, str(d), 12, 600, "#4E4A42", "middle")
    b += "</g>"
    # sticky labels
    for k, (lab, col, yy) in enumerate(
        [
            ("11  GSTR-1", "#3F7A36", 70),
            ("20  GSTR-3B", "#9A5F2E", 120),
            ("18  Notice reply", "#B42318", 170),
        ]
    ):
        b += f'<g transform="translate(350,{yy}) rotate({4 - k * 3})" filter="url(#shadow)"><rect width="112" height="34" rx="6" fill="#fffdf8"/><rect width="6" height="34" rx="3" fill="{col}"/>'
        b += text(16, 22, lab, 11.5, 800, col) + "</g>"
    b += '<g filter="url(#shadow)"><circle cx="400" cy="250" r="40" fill="#fffdf8"/><circle cx="400" cy="250" r="32" fill="none" stroke="#e7dccb" stroke-width="3"/><path d="M400,228 v22 l15,9" stroke="#3f7a36" stroke-width="5" stroke-linecap="round" fill="none"/></g>'
    return svg(
        w,
        h,
        feature_backdrop("#cfe9fb", "#f5e6d3"),
        b,
        "A December calendar with GSTR-1, GSTR-3B, GSTR-9 and notice reply dates marked",
    )


def feat_notice() -> str:
    w, h = 480, 360
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="286" width="480" height="74" fill="#8a5a36"/>'
    p = '<rect width="230" height="290" rx="5" fill="#fffdf8"/><rect width="230" height="290" rx="5" fill="none" stroke="#e7dccb"/>'
    p += text(115, 26, "GOVERNMENT OF INDIA", 9, 800, "#6B665C", "middle", 1.5)
    p += text(115, 42, "Goods and Services Tax Department", 8.5, 500, "#8A8478", "middle")
    p += '<path d="M16,52 H214" stroke="#B57A4E" stroke-width="2"/>'
    p += text(115, 74, "FORM GST ASMT-10", 15, 900, "#2B2A26", "middle", 0.5)
    p += text(115, 90, "Notice for intimating discrepancies", 9, 600, "#6B665C", "middle")
    p += text(16, 114, "Ref: ZD291126012345A", 9.5, 600, "#4E4A42") + text(
        16, 129, "GSTIN: 29ABCDE1234F1Z5", 9.5, 600, "#4E4A42"
    )
    p += text(16, 144, "Period: FY 2024-25", 9.5, 600, "#4E4A42")
    for i in range(6):
        p += f'<rect x="16" y="{158 + i * 13}" width="{198 - (i * 23) % 60}" height="5" rx="2.5" fill="#d9cdb9"/>'
    p += '<rect x="16" y="240" width="198" height="34" rx="5" fill="#FDECEA"/>'
    p += text(26, 254, "Tax short paid  ₹ 4,52,300", 10, 800, "#B42318") + text(
        26, 268, "Reply within 30 days", 9, 600, "#B42318"
    )
    b += f'<g transform="translate(130,22) rotate(3)" filter="url(#shadow)">{p}</g>'
    b += '<g filter="url(#shadow)" transform="translate(300,272) rotate(7)"><rect width="190" height="118" rx="8" fill="#f2e2c9"/>'
    b += '<path d="M0,8 L95,70 L190,8" stroke="#d8c2a0" stroke-width="3" fill="none"/>'
    b += (
        '<circle cx="95" cy="72" r="17" fill="#a33b2b"/>'
        + text(95, 77, "GST", 9, 900, "#f2d3c8", "middle")
        + "</g>"
    )
    b += '<g filter="url(#shadow)" transform="translate(322,214) rotate(-4)"><rect width="134" height="52" rx="26" fill="#3F7A36"/>'
    b += (
        text(67, 24, "Reply draft", 12, 800, "#fff", "middle")
        + text(67, 40, "ASMT-11 ready", 10, 600, "#D9EBD3", "middle")
        + "</g>"
    )
    return svg(
        w,
        h,
        feature_backdrop("#f5e6d3", "#e9d2b4"),
        b,
        "A GST ASMT-10 notice with the reply due and a reply draft ready",
    )


def feat_itc() -> str:
    w, h = 480, 360
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="292" width="480" height="68" fill="#b57a4e"/>'
    b += '<g filter="url(#shadow)">'
    b += '<rect x="234" y="70" width="12" height="214" rx="4" fill="#8a5a36"/><rect x="186" y="276" width="108" height="16" rx="6" fill="#6e4528"/>'
    b += '<rect x="96" y="76" width="288" height="10" rx="5" fill="#9a6640"/><circle cx="240" cy="72" r="12" fill="#c9a24d"/>'
    for cx in (124, 356):
        b += f'<path d="M{cx},84 L{cx - 52},196 M{cx},84 L{cx + 52},196" stroke="#7a6a55" stroke-width="2"/>'
        b += f'<path d="M{cx - 66},196 h132 a66,22 0 0 1 -132,0 z" fill="#c9a24d"/>'
    b += "</g>"
    for px, rot, title, sub, col in [
        (64, -5, "Purchase register", "Your books", "#3F7A36"),
        (296, 5, "GSTR-2B", "From the portal", "#9A5F2E"),
    ]:
        g = (
            '<rect width="120" height="86" rx="5" fill="#fffdf8"/>'
            + f'<rect width="120" height="22" rx="5" fill="{col}"/><rect y="16" width="120" height="6" fill="{col}"/>'
        )
        g += text(60, 15, title, 9.5, 800, "#fff", "middle") + text(
            10, 38, sub, 8.5, 600, "#6B665C"
        )
        g += text(10, 56, "ITC  ₹ 96,480", 11, 800, "#2B2A26") + text(
            10, 74, "112 invoices", 9, 600, "#6B665C"
        )
        b += f'<g transform="translate({px},{108}) rotate({rot})" filter="url(#shadow)">{g}</g>'
    b += '<g filter="url(#shadow)"><circle cx="240" cy="218" r="26" fill="#6BAF5D"/><path d="M227,218 l9,9 l17,-18" stroke="#fff" stroke-width="4.5" fill="none" stroke-linecap="round"/></g>'
    b += (
        '<g filter="url(#shadow)"><rect x="170" y="300" width="140" height="34" rx="17" fill="#fffdf8"/>'
        + text(240, 322, "3 mismatches found", 11, 800, "#B42318", "middle")
        + "</g>"
    )
    return svg(
        w,
        h,
        feature_backdrop("#d9efd2", "#f5e6d3"),
        b,
        "A balance weighing the purchase register against GSTR-2B for input tax credit",
    )


def feat_law() -> str:
    w, h = 480, 360
    defs = feature_backdrop("#cfe9fb", "#e8efe0")
    b = f'<rect width="{w}" height="{h}" fill="url(#bg)"/><rect width="{w}" height="{h}" fill="url(#glow)"/>'
    b += '<rect x="0" y="294" width="480" height="66" fill="#9a6640"/>'
    books = [
        (54, 250, 214, 44, "#B57A4E", "IGST ACT, 2017"),
        (66, 208, 196, 42, "#2f5f2a", "CGST RULES, 2017"),
        (48, 164, 224, 44, "#c9a24d", "CGST ACT, 2017"),
    ]
    for x, y, bw, bh, col, title in books:
        b += f'<g filter="url(#shadow)"><rect x="{x}" y="{y}" width="{bw}" height="{bh}" rx="4" fill="{col}"/>'
        b += f'<rect x="{x + 8}" y="{y + 5}" width="{bw - 16}" height="{bh - 10}" rx="2" fill="none" stroke="#fff" stroke-opacity=".4"/>'
        b += text(x + bw / 2, y + bh / 2 + 5, title, 13, 800, "#fff", "middle", 1.5) + "</g>"
    b += '<g filter="url(#shadow)">'
    b += '<path d="M282,150 C318,132 364,132 420,146 V292 C364,278 318,278 282,296 Z" fill="#fffdf8"/>'
    b += '<path d="M282,150 V296" stroke="#e1d4bf" stroke-width="2"/>'
    b += text(296, 172, "Section 16", 13, 900, "#3F7A36") + text(
        296, 188, "Eligibility and conditions", 8.5, 600, "#6B665C"
    )
    b += text(296, 200, "for taking input tax credit", 8.5, 600, "#6B665C")
    for i in range(6):
        y = 214 + i * 12
        b += f'<path d="M296,{y} C330,{y - 6} 370,{y - 6} 408,{y}" stroke="#d9cdb9" stroke-width="4" fill="none" stroke-linecap="round"/>'
    b += '<path d="M296,226 C320,222 340,220 360,221" stroke="#6BAF5D" stroke-width="7" opacity=".55" fill="none" stroke-linecap="round"/>'
    b += "</g>"
    b += '<g filter="url(#shadow)" transform="translate(424,70) rotate(30)"><circle r="38" fill="#e8f6ff" fill-opacity=".6" stroke="#5b3b24" stroke-width="9"/><rect x="-6" y="40" width="12" height="60" rx="6" fill="#5b3b24"/><path d="M-20,-14 a24,24 0 0 1 20,-12" stroke="#fff" stroke-width="5" fill="none" stroke-linecap="round"/></g>'
    b += (
        '<g filter="url(#shadow)"><rect x="70" y="96" width="150" height="40" rx="20" fill="#3F7A36"/>'
        + text(145, 121, "s.16(2)(aa) cited", 11.5, 800, "#fff", "middle")
        + "</g>"
    )
    return svg(
        w,
        h,
        defs,
        b,
        "The CGST Act, CGST Rules and IGST Act with section 16 open under a magnifying glass",
    )


# --------------------------------------------------------------------------- people
def shade(hex_color: str, f: float) -> str:
    c = [int(hex_color[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{max(0, min(255, int(v * f))):02x}" for v in c)


def person(
    x: float,
    y: float,
    s: float,
    skin: str,
    hair: str,
    top: str,
    style: str = "short",
    glasses: bool = False,
    bindi: bool = False,
    torso: float = 70,
    holding: str = "",
) -> str:
    """A friendly half-figure. (x, y) is the base of the neck; torso is how far the body
    runs below the shoulders (a desk or laptop usually hides the rest)."""
    b = ""
    hy = y - 50 * s  # head centre
    if style in ("long", "bun"):
        b += (
            f'<path d="M{x - 30 * s},{hy} Q{x - 34 * s},{hy - 40 * s} {x},{hy - 40 * s} Q{x + 34 * s},{hy - 40 * s} {x + 30 * s},{hy} L{x + 34 * s},{y + 6 * s} Q{x},{y + 14 * s} {x - 34 * s},{y + 6 * s} Z" fill="{shade(hair, 0.85)}"/>'
            if style == "long"
            else ""
        )
    # body
    b += (
        f'<path d="M{x - 72 * s},{y + torso * s} L{x - 70 * s},{y + 22 * s} Q{x - 68 * s},{y + 2 * s} {x - 34 * s},{y - 4 * s} '
        f'L{x + 34 * s},{y - 4 * s} Q{x + 68 * s},{y + 2 * s} {x + 70 * s},{y + 22 * s} L{x + 72 * s},{y + torso * s} Z" fill="{top}"/>'
    )
    b += f'<path d="M{x - 34 * s},{y - 4 * s} Q{x - 20 * s},{y + 4 * s} {x - 14 * s},{y + 30 * s} L{x - 6 * s},{y + torso * s}" stroke="{shade(top, 0.82)}" stroke-width="{2 * s}" fill="none"/>'
    b += f'<path d="M{x + 34 * s},{y - 4 * s} Q{x + 20 * s},{y + 4 * s} {x + 14 * s},{y + 30 * s} L{x + 6 * s},{y + torso * s}" stroke="{shade(top, 0.82)}" stroke-width="{2 * s}" fill="none"/>'
    # neck and collar
    b += f'<rect x="{x - 10 * s}" y="{y - 26 * s}" width="{20 * s}" height="{26 * s}" fill="{shade(skin, 0.88)}"/>'
    b += f'<path d="M{x - 15 * s},{y - 5 * s} L{x},{y + 18 * s} L{x + 15 * s},{y - 5 * s} Z" fill="{shade(skin, 0.95)}"/>'
    # head
    b += f'<circle cx="{x - 25 * s}" cy="{hy + 2 * s}" r="{5 * s}" fill="{shade(skin, 0.92)}"/><circle cx="{x + 25 * s}" cy="{hy + 2 * s}" r="{5 * s}" fill="{shade(skin, 0.92)}"/>'
    b += f'<ellipse cx="{x}" cy="{hy}" rx="{25 * s}" ry="{30 * s}" fill="{skin}"/>'
    # hair on top
    b += (
        f'<path d="M{x - 27 * s},{hy + 2 * s} Q{x - 30 * s},{hy - 36 * s} {x},{hy - 35 * s} Q{x + 30 * s},{hy - 36 * s} {x + 27 * s},{hy + 2 * s} '
        f'Q{x + 22 * s},{hy - 16 * s} {x + 4 * s},{hy - 20 * s} Q{x - 16 * s},{hy - 14 * s} {x - 27 * s},{hy + 2 * s} Z" fill="{hair}"/>'
    )
    if style == "bun":
        b += f'<circle cx="{x}" cy="{hy - 38 * s}" r="{13 * s}" fill="{hair}"/>'
    # face
    for ex in (-9, 9):
        b += f'<circle cx="{x + ex * s}" cy="{hy + 2 * s}" r="{2.6 * s}" fill="#2B2A26"/>'
        b += f'<path d="M{x + (ex - 5) * s},{hy - 6 * s} q{5 * s},{-3 * s} {10 * s},0" stroke="{hair}" stroke-width="{2 * s}" fill="none" stroke-linecap="round"/>'
    b += f'<path d="M{x},{hy + 5 * s} l{-2 * s},{7 * s} h{3 * s}" stroke="{shade(skin, 0.75)}" stroke-width="{1.5 * s}" fill="none" stroke-linecap="round"/>'
    b += f'<path d="M{x - 8 * s},{hy + 16 * s} Q{x},{hy + 23 * s} {x + 8 * s},{hy + 16 * s}" stroke="#8a3b2b" stroke-width="{2 * s}" fill="none" stroke-linecap="round"/>'
    b += f'<circle cx="{x - 15 * s}" cy="{hy + 12 * s}" r="{4 * s}" fill="#e8846b" opacity=".25"/><circle cx="{x + 15 * s}" cy="{hy + 12 * s}" r="{4 * s}" fill="#e8846b" opacity=".25"/>'
    if bindi:
        b += f'<circle cx="{x}" cy="{hy - 9 * s}" r="{2 * s}" fill="#b42318"/>'
    if glasses:
        b += (
            f'<g stroke="#2B2A26" stroke-width="{1.8 * s}" fill="#ffffff" fill-opacity=".15">'
            f'<circle cx="{x - 10 * s}" cy="{hy + 2 * s}" r="{7.5 * s}"/><circle cx="{x + 10 * s}" cy="{hy + 2 * s}" r="{7.5 * s}"/>'
            f'<path d="M{x - 2.5 * s},{hy + 1 * s} h{5 * s}" fill="none"/></g>'
        )
    if holding:
        # forearm raised in front of the chest, holding a document
        b += f'<g transform="translate({x - 18 * s},{y + 14 * s}) rotate(-6)">'
        b += f'<rect width="{64 * s}" height="{82 * s}" rx="{4 * s}" fill="#fffdf8" stroke="#e7dccb"/>'
        b += f'<rect width="{64 * s}" height="{16 * s}" rx="{4 * s}" fill="#3F7A36"/>'
        b += text(32 * s, 11.5 * s, holding, 8.5 * s, 800, "#fff", "middle")
        for i in range(4):
            b += f'<rect x="{8 * s}" y="{(26 + i * 11) * s}" width="{(46 - (i * 9) % 20) * s}" height="{4 * s}" rx="{2 * s}" fill="#d9cdb9"/>'
        b += "</g>"
        b += f'<ellipse cx="{x - 18 * s}" cy="{y + 54 * s}" rx="{9 * s}" ry="{8 * s}" fill="{skin}"/>'
        b += f'<path d="M{x - 66 * s},{y + 30 * s} Q{x - 58 * s},{y + 66 * s} {x - 24 * s},{y + 58 * s}" stroke="{top}" stroke-width="{18 * s}" fill="none" stroke-linecap="round"/>'
    return f'<g filter="url(#shadow)">{b}</g>'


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
