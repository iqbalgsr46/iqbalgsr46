#!/usr/bin/env python3
"""Replace Platane/snk square head (.s.s0) with a circular mini photo head."""

import base64
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HEAD_IMAGE = os.path.join(SCRIPT_DIR, "assets", "snake-head.jpg")

# Head diameter relative to 16px grid cell pitch (22px makes the face clearly recognizable)
HEAD_RADIUS = 10.6
BORDER_RADIUS = 11.1


def patch_svg(svg_path, head_b64):
    with open(svg_path, "r", encoding="utf-8") as f:
        svg = f.read()

    m = re.search(r'<rect\s+class="s\s+s0"\s+([^/>]+)/>', svg)
    if not m:
        raise RuntimeError(f"Could not find snake head <rect class='s s0'> in {svg_path}")

    attrs = m.group(1)
    xm = re.search(r'x="([\d.\-]+)"', attrs)
    ym = re.search(r'y="([\d.\-]+)"', attrs)
    wm = re.search(r'width="([\d.\-]+)"', attrs)
    hm = re.search(r'height="([\d.\-]+)"', attrs)
    if not all((xm, ym, wm, hm)):
        raise RuntimeError(f"Incomplete geometry attributes on s0 in {svg_path}: {attrs}")

    cx = float(xm.group(1)) + float(wm.group(1)) / 2.0
    cy = float(ym.group(1)) + float(hm.group(1)) / 2.0
    img_x = round(cx - HEAD_RADIUS, 2)
    img_y = round(cy - HEAD_RADIUS, 2)
    img_size = round(HEAD_RADIUS * 2.0, 2)

    # Remove old square s0 FIRST (while m indices are still valid)
    svg = svg[: m.start()] + svg[m.end() :]

    # Ensure xlink namespace exists for broad browser compatibility (Safari/Chrome)
    if "xmlns:xlink=" not in svg:
        svg = svg.replace(
            'xmlns="http://www.w3.org/2000/svg"',
            'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"',
            1,
        )

    clip_defs = (
        f'<defs><clipPath id="customSnakeHeadClip">'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{HEAD_RADIUS:.1f}"/>'
        f'</clipPath></defs>'
    )
    if "customSnakeHeadClip" not in svg:
        svg = svg.replace("</style>", f"</style>{clip_defs}", 1)

    head_group = (
        f'<g class="s s0">'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{BORDER_RADIUS:.1f}" fill="var(--cs, purple)"/>'
        f'<image href="data:image/jpeg;base64,{head_b64}" '
        f'xlink:href="data:image/jpeg;base64,{head_b64}" '
        f'x="{img_x}" y="{img_y}" width="{img_size}" height="{img_size}" '
        f'clip-path="url(#customSnakeHeadClip)" preserveAspectRatio="xMidYMid slice"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{HEAD_RADIUS:.1f}" fill="none" stroke="#d946ef" stroke-width="1.2"/>'
        f'</g>'
    )

    # Append circular head at end so it always renders ABOVE the tail
    if not svg.rstrip().endswith("</svg>"):
        raise RuntimeError(f"Unexpected SVG ending in {svg_path}")
    end_idx = svg.rfind("</svg>")
    svg = svg[:end_idx] + head_group + "</svg>"

    with open(svg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(f"Patched {svg_path}: center=({cx:.1f}, {cy:.1f}), diameter={img_size}, bytes={len(svg.encode('utf-8'))}")


def main():
    paths = sys.argv[1:]
    if not paths:
        print("Usage: patch_snake_head.py <snake.svg> [more.svg ...]", file=sys.stderr)
        sys.exit(1)
    with open(HEAD_IMAGE, "rb") as f:
        head_b64 = base64.b64encode(f.read()).decode("ascii")
    for p in paths:
        if os.path.exists(p):
            patch_svg(p, head_b64)
        else:
            print(f"WARN: {p} not found, skipping")


if __name__ == "__main__":
    main()
