#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Draws the TuxSync logo and every icon size from one vector description.

    python3 tools/make_logo.py            # rewrites cleardrive/*.png, cleardrive/tuxsync.svg, packaging/icons/*
    python3 tools/make_logo.py --preview DIR   # also writes a contact sheet and the 120x120 consent-screen logo

The artwork is original (navy, teal and one orange accent). It deliberately avoids Google's
blue / red / yellow / green and does not copy any other project's mascot.
"""
import math, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEAL, ICE, NAVY_TOP, NAVY_BOT, ORANGE = "#3ddbc4", "#e3f6ff", "#1f4a6b", "#0e2133", "#ff9f1c"
CLOUD = "M31 85a20 20 0 0 1-2-39 34 34 0 0 1 64-3 21 21 0 0 1 3 42"
CX, CY, R = 64, 68, 37


def _arrow(theta0, theta1, sw, colour):
    """A circular arc with an arrow head at its end, angles in degrees, clockwise on screen."""
    def pt(t, r=R):
        a = math.radians(t)
        return CX + r * math.cos(a), CY + r * math.sin(a)
    x0, y0 = pt(theta0); x1, y1 = pt(theta1)
    a = math.radians(theta1)
    tx, ty = -math.sin(a), math.cos(a)           # direction of travel
    nx, ny = math.cos(a), math.sin(a)            # outward normal
    head, half = 12.0, 8.5
    bx, by = x1, y1
    tip = (bx + tx * head, by + ty * head)
    p1 = (bx + nx * half, by + ny * half); p2 = (bx - nx * half, by - ny * half)
    large = 1 if (theta1 - theta0) % 360 > 180 else 0
    arc = f'<path d="M{x0:.2f} {y0:.2f}A{R} {R} 0 {large} 1 {x1:.2f} {y1:.2f}" fill="none" stroke="{colour}" stroke-width="{sw}" stroke-linecap="round"/>'
    head_poly = f'<path d="M{p1[0]:.2f} {p1[1]:.2f}L{tip[0]:.2f} {tip[1]:.2f}L{p2[0]:.2f} {p2[1]:.2f}Z" fill="{colour}" stroke="{colour}" stroke-width="2.5" stroke-linejoin="round"/>'
    return arc + head_poly


def ring(sw, colour):
    return _arrow(205, 318, sw, colour) + _arrow(25, 138, sw, colour)


PENGUIN_BODY = ('<ellipse cx="64" cy="75" rx="17.5" ry="24"/><circle cx="64" cy="52" r="12.5"/>'
                '<ellipse cx="45.5" cy="75" rx="4.6" ry="13.5" transform="rotate(13 45.5 75)"/>'
                '<ellipse cx="82.5" cy="75" rx="4.6" ry="13.5" transform="rotate(-13 82.5 75)"/>')
BELLY = '<ellipse cx="64" cy="78" rx="10.8" ry="17.5"/>'
EYES = '<circle cx="59.3" cy="50.5" r="2.7"/><circle cx="68.7" cy="50.5" r="2.7"/>'


def app_icon_svg():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{NAVY_TOP}"/><stop offset="1" stop-color="{NAVY_BOT}"/></linearGradient></defs>
<rect x="4" y="4" width="120" height="120" rx="28" fill="url(#bg)"/>
<path d="{CLOUD}" fill="none" stroke="{ICE}" stroke-width="6" stroke-linecap="round"/>
{ring(12, "#143049")}{ring(7, TEAL)}
<g fill="#06101a" stroke="#4f7b9c" stroke-width="1.4">{PENGUIN_BODY}</g>
<g fill="#06101a">{PENGUIN_BODY}</g>
<g fill="#f7fdff">{BELLY}</g>
<g fill="#f7fdff">{EYES}</g><g fill="#06101a"><circle cx="59.6" cy="50.8" r="1.2"/><circle cx="68.4" cy="50.8" r="1.2"/></g>
<path d="M60 56.2h8l-4 6z" fill="{ORANGE}"/>
<ellipse cx="56.5" cy="99.5" rx="7.2" ry="3.3" fill="{ORANGE}"/><ellipse cx="71.5" cy="99.5" rx="7.2" ry="3.3" fill="{ORANGE}"/>
</svg>'''


def tray_svg(state, ink):
    """One-colour tray icon. Parts that should show the desktop through are cut with a mask."""
    cut = ""      # extra shapes removed from the artwork (badge halo, penguin face)
    parts = ""
    badge = ""
    if state == "syncing":
        parts += ring(9, ink)
    else:
        parts += f'<path d="{CLOUD}" fill="none" stroke="{ink}" stroke-width="8" stroke-linecap="round"/>'
    peng = (f'<g fill="{ink}">{PENGUIN_BODY}</g>')
    holes = f'<g fill="#000">{BELLY}{EYES}</g>'
    glyph = ""
    if state != "syncing":
        bx, by = 98, 98
        cut = f'<circle cx="{bx}" cy="{by}" r="27" fill="#000"/>'
        badge = f'<circle cx="{bx}" cy="{by}" r="21" fill="{ink}"/>'
        if state == "idle":
            glyph = f'<path d="M87 99l8 8 17-18" fill="none" stroke="#000" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>'
        elif state == "paused":
            glyph = '<rect x="89" y="88" width="7.5" height="21" rx="2" fill="#000"/><rect x="100.5" y="88" width="7.5" height="21" rx="2" fill="#000"/>'
        else:
            glyph = '<rect x="94.5" y="85" width="7" height="16" rx="3" fill="#000"/><circle cx="98" cy="108" r="4.2" fill="#000"/>'
    halo = f'<g fill="#000" stroke="#000" stroke-width="8" stroke-linejoin="round">{PENGUIN_BODY}</g>'
    art = f'''<mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="128" height="128">
<rect width="128" height="128" fill="#fff"/>{cut}{halo}</mask>
<mask id="p" maskUnits="userSpaceOnUse" x="0" y="0" width="128" height="128">
<rect width="128" height="128" fill="#fff"/>{cut}{holes}</mask>
<mask id="b" maskUnits="userSpaceOnUse" x="0" y="0" width="128" height="128"><rect width="128" height="128" fill="#fff"/>{glyph}</mask>
<g mask="url(#m)">{parts}</g>
<g mask="url(#p)">{peng}</g>
<g mask="url(#b)">{badge}</g>'''
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="4 8 120 120">{art}</svg>'


def render(svg, size, path, pw):
    page = pw.new_page(viewport={"width": size, "height": size}, device_scale_factor=1)
    page.set_content(f'<html><body style="margin:0;background:transparent"><div style="width:{size}px;height:{size}px">'
                     f'{svg.replace("<svg ", f"<svg width=\'{size}\' height=\'{size}\' ", 1)}</div></body></html>')
    page.screenshot(path=str(path), omit_background=True, clip={"x": 0, "y": 0, "width": size, "height": size})
    page.close()


def main():
    from playwright.sync_api import sync_playwright
    preview = None
    if "--preview" in sys.argv:
        preview = Path(sys.argv[sys.argv.index("--preview") + 1]); preview.mkdir(parents=True, exist_ok=True)
    svg = app_icon_svg()
    (ROOT / "cleardrive" / "tuxsync.svg").write_text(svg + "\n")
    with sync_playwright() as p:
        b = p.chromium.launch()
        render(svg, 768, ROOT / "cleardrive" / "tuxsync.png", b)
        for n in (16, 22, 24, 32, 48, 64, 128, 256, 512):
            d = ROOT / "packaging" / "icons" / f"{n}x{n}"; d.mkdir(parents=True, exist_ok=True)
            render(svg, n, d / "tuxsync.png", b)
        for state in ("idle", "syncing", "paused", "error"):
            for theme, ink in (("light", "#1b2229"), ("dark", "#f2f6f9")):
                s = tray_svg(state, ink)
                for n in (16, 22, 24, 32, 48, 64):
                    render(s, n, ROOT / "cleardrive" / f"tray-{state}-{theme}-{n}.png", b)
        if preview:
            render(svg, 120, preview / "TuxSync-consent-screen-logo-120x120.png", b)
        b.close()


if __name__ == "__main__":
    main()
