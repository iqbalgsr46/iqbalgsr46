#!/usr/bin/env python3
"""Patch Platane/snk SVG to have 6 segments (bigger circular photo head + 5 tapering tail squares)."""

import base64
import os
import re
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
HEAD_IMAGE = os.path.join(SCRIPT_DIR, "assets", "snake-head.jpg")

# Bigger circular head (28.4px diameter + thin purple ring = 30px total)
HEAD_RADIUS = 14.2
BORDER_RADIUS = 15.0

# 5 smoothly tapering purple tail segments (total snake length = 1 head + 5 tail = 6)
TAIL_SPECS = [
    ("s1", 12.6, 4.2),
    ("s2", 11.4, 3.8),
    ("s3", 10.2, 3.4),
    ("s4", 9.0, 3.0),
    ("s5", 7.8, 2.6),
]


def parse_keyframes(body):
    """Parse CSS keyframe rules like '0.31%{transform:translate(0px,0px)}' into [(pct_str, pct_float, decl)]."""
    stops = []
    for m in re.finditer(r"([0-9.,%\s]+)\{([^}]+)\}", body):
        raw_sels = m.group(1).strip()
        decl = m.group(2).strip()
        for sel in raw_sels.split(","):
            sel = sel.strip()
            if sel.endswith("%"):
                stops.append((float(sel[:-1]), decl))
    stops.sort(key=lambda t: t[0])
    return stops


def build_shifted_keyframes(s0_body, k, step_pct, wrap_pct=99.69):
    """Replicate Platane/snk exact keyframe shift for tail segment k (k >= 1)."""
    s0_stops = parse_keyframes(s0_body)
    # Extract the snake's starting direction offset from s0's first move (default +16px right)
    # Platane/snk starts head at (0,-16) with tail aligned horizontally to the right (16*k, -16)
    init_x, init_y = 0.0, -16.0
    for pct, decl in s0_stops:
        if abs(pct) < 1e-6:
            tm = re.search(r"translate\(([-\d.]+)px,\s*([-\d.]+)px\)", decl)
            if tm:
                init_x = float(tm.group(1))
                init_y = float(tm.group(2))
            break

    start_x = init_x + 16.0 * k
    start_y = init_y
    out = [(0.0, f"transform:translate({int(start_x) if start_x.is_integer() else start_x}px,{int(start_y) if start_y.is_integer() else start_y}px)")]
    out.append((wrap_pct, f"transform:translate({int(start_x) if start_x.is_integer() else start_x}px,{int(start_y) if start_y.is_integer() else start_y}px)"))

    # Follow every s0 move shifted forward by k steps
    for pct, decl in s0_stops:
        if pct >= wrap_pct - 1e-4:
            continue
        new_pct = round(pct + k * step_pct, 2)
        if new_pct < wrap_pct - 0.05:
            out.append((new_pct, decl))

    out.sort(key=lambda t: t[0])
    # Deduplicate identical consecutive pct values (keep later)
    dedup = []
    for p, d in out:
        if dedup and abs(dedup[-1][0] - p) < 0.005:
            dedup[-1] = (p, d)
        else:
            dedup.append((p, d))

    # Compactly combine identical 0% and wrap_pct start rule
    parts = []
    start_decl = dedup[0][1]
    parts.append(f"0%,{wrap_pct:.2f}%{{{start_decl}}}")
    for p, d in dedup[1:]:
        if abs(p - wrap_pct) < 0.01:
            continue
        parts.append(f"{p:.2f}%{{{d}}}")
    return "".join(parts)


def infer_step_pct(svg):
    """Infer exact single-step keyframe percentage from animation duration (100ms per cell step)."""
    dm = re.search(r"\.s\{[^}]*animation:[^}]*?(\d+)ms", svg)
    if dm:
        return 10000.0 / float(dm.group(1))
    m0 = re.search(r"@keyframes s0\{((?:[^{}]|\{[^{}]*\})*)\}", svg)
    m1 = re.search(r"@keyframes s1\{((?:[^{}]|\{[^{}]*\})*)\}", svg)
    if m0 and m1:
        s0 = [p for p, _ in parse_keyframes(m0.group(1)) if 0 < p < 99]
        s1 = [p for p, _ in parse_keyframes(m1.group(1)) if 0 < p < 99]
        if s0 and s1:
            diff = round(s1[1] - s0[0], 4) if len(s1) > 1 else round(s1[0], 4)
            if 0.05 < diff < 5.0:
                return diff
    return 0.30581


def infer_wrap_pct(svg):
    m0 = re.search(r"@keyframes s0\{((?:[^{}]|\{[^{}]*\})*)\}", svg)
    if m0:
        wm = re.search(r"0%,([0-9.]+)%\{", m0.group(1))
        if wm:
            return float(wm.group(1))
    return 99.69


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

    # Extract s0 keyframes and compute exact extra tail segments (s4, s5)
    m_s0_kf = re.search(r"@keyframes s0\{((?:[^{}]|\{[^{}]*\})*)\}", svg)
    if not m_s0_kf:
        raise RuntimeError(f"Could not find @keyframes s0 in {svg_path}")
    s0_body = m_s0_kf.group(1)
    step_pct = infer_step_pct(svg)
    wrap_pct = infer_wrap_pct(svg)

    # Infer initial horizontal position for s4, s5
    init_x, init_y = 0, -16
    s0_stops = parse_keyframes(s0_body)
    for pct, decl in s0_stops:
        if abs(pct) < 1e-6:
            tm = re.search(r"translate\(([-\d.]+)px,\s*([-\d.]+)px\)", decl)
            if tm:
                init_x = int(float(tm.group(1)))
                init_y = int(float(tm.group(2)))
            break

    extra_css = []
    for k in (4, 5):
        cls = f"s{k}"
        if f"@keyframes {cls}{{" not in svg:
            kf_body = build_shifted_keyframes(s0_body, k, step_pct, wrap_pct)
            extra_css.append(f"@keyframes {cls}{{{kf_body}}}")
            extra_css.append(f".s.{cls}{{transform:translate({init_x + 16 * k}px,{init_y}px);animation-name:{cls}}}")

    # Remove all old snake <rect class="s s..."> elements cleanly BEFORE inserting defs/CSS
    svg = re.sub(r'<rect\s+class="s\s+s\d+"\s+[^>]+/>', "", svg)

    # Inject extra keyframes & rules right before </style>
    if extra_css:
        svg = svg.replace("</style>", "".join(extra_css) + "</style>", 1)

    # Ensure xlink namespace exists for broad browser compatibility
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

    # Build 5 tapering tail squares (back-to-front: s5 -> s1), then big circular head s0 ON TOP
    tail_elems = []
    for cls, size, rad in reversed(TAIL_SPECS):
        rx = round(cx - size / 2.0, 2)
        ry = round(cy - size / 2.0, 2)
        tail_elems.append(
            f'<rect class="s {cls}" x="{rx}" y="{ry}" width="{size}" height="{size}" rx="{rad}" ry="{rad}"/>'
        )

    head_group = (
        f'<g class="s s0">'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{BORDER_RADIUS:.1f}" fill="var(--cs, purple)"/>'
        f'<image href="data:image/jpeg;base64,{head_b64}" '
        f'xlink:href="data:image/jpeg;base64,{head_b64}" '
        f'x="{img_x}" y="{img_y}" width="{img_size}" height="{img_size}" '
        f'clip-path="url(#customSnakeHeadClip)" preserveAspectRatio="xMidYMid slice"/>'
        f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{HEAD_RADIUS:.1f}" fill="none" stroke="#d946ef" stroke-width="1.3"/>'
        f'</g>'
    )

    if not svg.rstrip().endswith("</svg>"):
        raise RuntimeError(f"Unexpected SVG ending in {svg_path}")
    end_idx = svg.rfind("</svg>")
    svg = svg[:end_idx] + "".join(tail_elems) + head_group + "</svg>"

    with open(svg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(
        f"Patched {svg_path}: 6 segments (head d={img_size} + 5 tail), "
        f"step_pct={step_pct:.4f}, bytes={len(svg.encode('utf-8'))}"
    )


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
