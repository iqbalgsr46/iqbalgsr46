#!/usr/bin/env python3
"""Generate realtime GitHub Wrapped SVG cards using pure Python stdlib."""

import argparse
import base64
import datetime
import html
import json
import os
import re
import urllib.request
from collections import defaultdict

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
FONTS_DIR = os.path.join(SCRIPT_DIR, "fonts")
WIB = datetime.timezone(datetime.timedelta(hours=7))
NOW_WIB = datetime.datetime.now(WIB)

WIDTH = 880
DISPLAY_FONT = "'Bricolage Grotesque', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
MONO_FONT = "'JetBrains Mono', Consolas, monospace"

MONTH_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_UPPER = [m.upper() for m in MONTH_SHORT]
WEEKDAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
WEEKDAY_UPPER = [d.upper() for d in WEEKDAY_SHORT]
WEEKDAY_PLURAL = ["MONDAYS", "TUESDAYS", "WEDNESDAYS", "THURSDAYS", "FRIDAYS", "SATURDAYS", "SUNDAYS"]

LANG_COLORS = {
    "JavaScript": "#DDFB3F",
    "TypeScript": "#FF68B6",
    "PHP": "#D0C2FF",
    "CSS": "#FF6A2B",
    "Java": "#0C21F5",
    "Python": "#5EEAD4",
    "HTML": "#FF8A7A",
    "PLpgSQL": "#FFE14D",
    "Shell": "#86EFAC",
    "Dockerfile": "#60A5FA",
}
FALLBACK_PALETTE = ["#DDFB3F", "#FF68B6", "#D0C2FF", "#FF6A2B", "#0C21F5", "#5EEAD4"]


def load_font_css():
    def b64(name):
        with open(os.path.join(FONTS_DIR, name), "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")

    return f"""
  <style>
    @font-face {{
      font-family: 'Bricolage Grotesque';
      font-style: normal;
      font-weight: 800;
      font-display: block;
      src: url(data:font/woff2;base64,{b64("bricolage800.woff2")}) format("woff2");
    }}
    @font-face {{
      font-family: 'Bricolage Grotesque';
      font-style: normal;
      font-weight: 600;
      font-display: block;
      src: url(data:font/woff2;base64,{b64("bricolage600.woff2")}) format("woff2");
    }}
    @font-face {{
      font-family: 'JetBrains Mono';
      font-style: normal;
      font-weight: 500;
      font-display: block;
      src: url(data:font/woff2;base64,{b64("jetbrainsmono500.woff2")}) format("woff2");
    }}
  </style>"""


def http_get(url, token=None, accept=None, timeout=20):
    headers = {"User-Agent": "iqbalgsr46-wrapped-generator/2.1"}
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def graphql_post(query, variables, token, timeout=20):
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    headers = {
        "User-Agent": "iqbalgsr46-wrapped-generator/2.1",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    req = urllib.request.Request("https://api.github.com/graphql", data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def level_from_count(cnt, max_cnt):
    if cnt <= 0:
        return 0
    if max_cnt <= 4:
        return min(4, cnt)
    ratio = cnt / max_cnt
    if ratio <= 0.12:
        return 1
    if ratio <= 0.32:
        return 2
    if ratio <= 0.60:
        return 3
    return 4


def fetch_calendar_graphql(username, start_iso, end_iso, token):
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
                weekday
              }
            }
          }
        }
      }
    }
    """
    data = graphql_post(
        query,
        {"login": username, "from": f"{start_iso}T00:00:00Z", "to": f"{end_iso}T23:59:59Z"},
        token,
    )
    cc = data["user"]["contributionsCollection"]
    cal = cc["contributionCalendar"]
    daily = {}
    raw_cells = []
    max_cnt = 0
    for col_idx, week in enumerate(cal["weeks"]):
        for day in week["contributionDays"]:
            cnt = day["contributionCount"]
            if cnt > max_cnt:
                max_cnt = cnt
            daily[day["date"]] = cnt
            raw_cells.append((day["date"], cnt, day["weekday"], col_idx))
    cells = [
        {"date": d, "count": cnt, "level": level_from_count(cnt, max_cnt), "row": row, "col": col}
        for d, cnt, row, col in raw_cells
    ]
    return {
        "total": cal["totalContributions"],
        "restricted": cc.get("restrictedContributionsCount", 0),
        "daily": daily,
        "cells": cells,
        "includes_private": cc.get("restrictedContributionsCount", 0) > 0,
    }


def fetch_calendar_html(username, start_date=None, end_date=None):
    url = f"https://github.com/users/{username}/contributions"
    if start_date and end_date:
        url += f"?from={start_date}&to={end_date}"
    contrib_html = http_get(url)
    header_m = re.search(r"([\d,]+)\s+contributions?\s+in\s+(?:the\s+last\s+year|\d{4})", contrib_html)
    header_total = int(header_m.group(1).replace(",", "")) if header_m else None

    id_to_meta = {}
    for m in re.finditer(r"<td\b[^>]*ContributionCalendar-day[^>]*>", contrib_html):
        tag = m.group(0)
        dm = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        im = re.search(r'id="(contribution-day-component-(\d+)-(\d+))"', tag)
        lm = re.search(r'data-level="(\d)"', tag)
        if dm and im:
            id_to_meta[im.group(1)] = {
                "date": dm.group(1),
                "row": int(im.group(2)),
                "col": int(im.group(3)),
                "level": int(lm.group(1)) if lm else 0,
            }

    counts = {}
    for m in re.finditer(r'for="(contribution-day-component-[^"]+)"[^>]*>([^<]+)</tool-tip>', contrib_html):
        cid, text = m.group(1), m.group(2).strip()
        if text.startswith("No "):
            cnt = 0
        else:
            cm = re.match(r"(\d+)\s+contribution", text)
            cnt = int(cm.group(1)) if cm else 0
        counts[cid] = cnt

    daily = {}
    cells = []
    for cid, meta in id_to_meta.items():
        cnt = counts.get(cid, 0)
        daily[meta["date"]] = cnt
        cells.append({
            "date": meta["date"],
            "count": cnt,
            "level": meta["level"],
            "row": meta["row"],
            "col": meta["col"],
        })
    cells.sort(key=lambda c: (c["col"], c["row"]))
    total = header_total if header_total is not None else sum(daily.values())
    return {
        "total": total,
        "restricted": 0,
        "daily": daily,
        "cells": cells,
        "includes_private": False,
    }


def fetch_all_repos(username, token=None):
    repos = []
    page = 1
    while True:
        batch = json.loads(
            http_get(
                f"https://api.github.com/users/{username}/repos?per_page=100&type=owner&sort=pushed&page={page}",
                token=token,
                accept="application/vnd.github+json",
            )
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def fetch_avatar_data_uri(avatar_url, timeout=15):
    if not avatar_url:
        return None
    sep = "&" if "?" in avatar_url else "?"
    url = f"{avatar_url}{sep}s=160"
    req = urllib.request.Request(url, headers={"User-Agent": "iqbalgsr46-wrapped-generator/2.2"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        ctype = (resp.headers.get("Content-Type") or "image/png").split(";")[0].strip()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{ctype};base64,{b64}"


def fetch_stats(username, token=None, private_token=None):
    year = NOW_WIB.year
    today_date = NOW_WIB.date()
    today_str = today_date.isoformat()
    rolling_start_str = (today_date - datetime.timedelta(days=364)).isoformat()

    user = json.loads(
        http_get(
            f"https://api.github.com/users/{username}",
            token=token or private_token,
            accept="application/vnd.github+json",
        )
    )
    avatar_data_uri = None
    try:
        avatar_data_uri = fetch_avatar_data_uri(user.get("avatar_url"))
    except Exception as exc:
        print(f"WARN: could not fetch avatar: {exc}")
    repos = fetch_all_repos(username, token=token or private_token)

    # Real language byte breakdown across non-fork owned repos
    lang_bytes = defaultdict(int)
    for r in repos:
        if r.get("fork"):
            continue
        try:
            langs = json.loads(
                http_get(r["languages_url"], token=token or private_token, accept="application/vnd.github+json")
            )
            for k, v in langs.items():
                lang_bytes[k] += v
        except Exception as exc:
            print(f"WARN: skipping languages for {r.get('name')}: {exc}")

    # Real calendar year + rolling last-year contributions
    year_cal = None
    rolling_cal = None
    if private_token:
        try:
            year_cal = fetch_calendar_graphql(username, f"{year}-01-01", f"{year}-12-31", private_token)
            rolling_cal = fetch_calendar_graphql(username, rolling_start_str, today_str, private_token)
            print(f"Loaded GraphQL calendars (private restricted: year={year_cal['restricted']}, rolling={rolling_cal['restricted']})")
        except Exception as exc:
            print(f"WARN: GraphQL token failed, falling back to public HTML: {exc}")

    if year_cal is None:
        year_cal = fetch_calendar_html(username, f"{year}-01-01", f"{year}-12-31")
    if rolling_cal is None:
        rolling_cal = fetch_calendar_html(username)

    # All-time contributions from account creation year through current year
    created_year = int((user.get("created_at") or f"{year}-01-01")[:4])
    created_year = min(created_year, year)
    yearly_totals = {}
    all_time_private = 0
    for yr in range(created_year, year + 1):
        if yr == year:
            yearly_totals[str(yr)] = year_cal["total"]
            all_time_private += year_cal.get("restricted", 0)
            continue
        yr_cal = None
        if private_token:
            try:
                yr_cal = fetch_calendar_graphql(username, f"{yr}-01-01", f"{yr}-12-31", private_token)
            except Exception as exc:
                print(f"WARN: GraphQL {yr} failed: {exc}")
        if yr_cal is None:
            yr_cal = fetch_calendar_html(username, f"{yr}-01-01", f"{yr}-12-31")
        yearly_totals[str(yr)] = yr_cal["total"]
        all_time_private += yr_cal.get("restricted", 0)
    all_time_total = sum(yearly_totals.values())

    daily = year_cal["daily"]
    sorted_dates = sorted(d for d in daily if d.startswith(f"{year}-"))
    total_contributions = year_cal["total"]
    elapsed_dates = [d for d in sorted_dates if d <= today_str] or sorted_dates
    active_dates = [d for d in elapsed_dates if daily[d] > 0]

    monthly = [0] * 12
    weekday_totals = [0] * 7
    for d in sorted_dates:
        dt = datetime.date.fromisoformat(d)
        monthly[dt.month - 1] += daily[d]
        weekday_totals[dt.weekday()] += daily[d]

    best_mo_idx = max(range(12), key=lambda i: monthly[i])
    best_wd_idx = max(range(7), key=lambda i: weekday_totals[i])

    # Streaks computed through today (WIB)
    longest_streak = 0
    run = 0
    for d in elapsed_dates:
        if daily[d] > 0:
            run += 1
            if run > longest_streak:
                longest_streak = run
        else:
            run = 0

    current_streak = 0
    if elapsed_dates:
        idx = len(elapsed_dates) - 1
        if daily[elapsed_dates[idx]] == 0 and idx > 0 and daily[elapsed_dates[idx - 1]] > 0:
            idx -= 1
        while idx >= 0 and daily[elapsed_dates[idx]] > 0:
            current_streak += 1
            idx -= 1

    # Peak single day
    peak_date_str = max(elapsed_dates, key=lambda d: daily[d]) if elapsed_dates else today_str
    peak_dt = datetime.date.fromisoformat(peak_date_str)
    peak_count = daily.get(peak_date_str, 0)

    # Weekend vs weekday split
    weekend_total = weekday_totals[5] + weekday_totals[6]
    weekend_pct = round(weekend_total * 100 / total_contributions) if total_contributions else 0
    active_pct = round(len(active_dates) * 100 / len(elapsed_dates), 1) if elapsed_dates else 0.0
    avg_per_active = round(total_contributions / len(active_dates), 1) if active_dates else 0.0

    # Stars & languages
    total_stars = sum(r.get("stargazers_count", 0) for r in repos)
    sorted_langs = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
    total_bytes = sum(v for _, v in sorted_langs)
    top_languages = [
        {"name": k, "bytes": v, "pct": round(v * 100 / total_bytes, 1) if total_bytes else 0.0}
        for k, v in sorted_langs
    ]

    # Featured repositories: 2 most recently pushed + 2 top starred (excluding profile repo & forks)
    candidates = [
        r for r in repos
        if not r.get("fork") and r.get("name", "").lower() != username.lower()
    ]
    by_pushed = sorted(candidates, key=lambda r: r.get("pushed_at", ""), reverse=True)
    by_stars = sorted(
        candidates,
        key=lambda r: (r.get("stargazers_count", 0), r.get("pushed_at", "")),
        reverse=True,
    )
    picked = []
    seen = set()
    for group in (by_pushed[:2], by_stars[:4], by_pushed[2:]):
        for r in group:
            if r["name"] not in seen and len(picked) < 4:
                picked.append(r)
                seen.add(r["name"])
    picked.sort(key=lambda r: r.get("pushed_at", ""), reverse=True)

    featured_repos = []
    for r in picked:
        pushed_raw = r.get("pushed_at", "")
        if pushed_raw:
            p_dt = datetime.datetime.fromisoformat(pushed_raw.replace("Z", "+00:00")).astimezone(WIB)
            pushed_fmt = f"{p_dt.day:02d} {MONTH_SHORT[p_dt.month - 1]} {p_dt.year}"
        else:
            pushed_fmt = "N/A"
        size_kb = r.get("size", 0)
        size_fmt = f"{size_kb / 1024:.1f} MB" if size_kb >= 1024 else f"{size_kb} KB"
        featured_repos.append({
            "name": r["name"],
            "url": r["html_url"],
            "description": (r.get("description") or "").strip(),
            "language": r.get("language") or "Code",
            "stars": r.get("stargazers_count", 0),
            "forks": r.get("forks_count", 0),
            "size_fmt": size_fmt,
            "pushed_fmt": pushed_fmt,
        })

    return {
        "username": username,
        "year": year,
        "avatar_data_uri": avatar_data_uri,
        "updated_wib": f"{NOW_WIB.day:02d} {MONTH_UPPER[NOW_WIB.month - 1]} {NOW_WIB.year} {NOW_WIB.hour:02d}:{NOW_WIB.minute:02d} WIB",
        "public_repos": user.get("public_repos", len(repos)),
        "followers": user.get("followers", 0),
        "following": user.get("following", 0),
        "total_stars": total_stars,
        "total_contributions": total_contributions,
        "rolling_total": rolling_cal["total"],
        "rolling_cells": rolling_cal["cells"],
        "rolling_includes_private": rolling_cal["includes_private"],
        "rolling_private": rolling_cal.get("restricted", 0),
        "all_time_total": all_time_total,
        "all_time_private": all_time_private,
        "yearly_totals": yearly_totals,
        "elapsed_days": len(elapsed_dates),
        "active_days": len(active_dates),
        "active_pct": active_pct,
        "avg_per_active": avg_per_active,
        "monthly": monthly,
        "best_month": MONTH_SHORT[best_mo_idx],
        "best_month_count": monthly[best_mo_idx],
        "weekday_totals": weekday_totals,
        "best_day": WEEKDAY_SHORT[best_wd_idx],
        "best_day_plural": WEEKDAY_PLURAL[best_wd_idx],
        "best_day_count": weekday_totals[best_wd_idx],
        "weekend_total": weekend_total,
        "weekend_pct": weekend_pct,
        "peak_count": peak_count,
        "peak_label": f"{MONTH_UPPER[peak_dt.month - 1]} {peak_dt.day:02d}, {peak_dt.year} \u00b7 {WEEKDAY_UPPER[peak_dt.weekday()]}",
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "top_languages": top_languages,
        "featured_repos": featured_repos,
    }


def story_bar(active_idx, is_dark, total=5, y=6, h=4, gap=10):
    seg_w = (WIDTH - gap * (total - 1)) / total
    active_col = "#FFFFFF" if is_dark else "#1F2328"
    track_col = "#3D444D" if is_dark else "#D0D7DE"
    glint_col = "#DDFB3F" if is_dark else "#0C21F5"
    parts = []
    for i in range(total):
        x = round(i * (seg_w + gap), 1)
        if i == active_idx:
            cid = f"storyActClip{active_idx}"
            parts.append(f'  <defs><clipPath id="{cid}"><rect x="{x}" y="{y}" width="{round(seg_w, 1)}" height="{h}" rx="2" /></clipPath></defs>')
            parts.append(f'  <rect x="{x}" y="{y}" width="{round(seg_w, 1)}" height="{h}" rx="2" fill="{active_col}" />')
            parts.append(
                f'  <g clip-path="url(#{cid})">'
                f'<rect x="{x - 52:.1f}" y="{y}" width="52" height="{h}" fill="{glint_col}" fill-opacity="0.85">'
                f'<animate attributeName="x" values="{x - 52:.1f};{x + seg_w + 8:.1f}" dur="3.6s" repeatCount="indefinite" calcMode="spline" keySplines="0.4 0 0.6 1" keyTimes="0;1" />'
                f'</rect></g>'
            )
        else:
            parts.append(f'  <rect x="{x}" y="{y}" width="{round(seg_w, 1)}" height="{h}" rx="2" fill="{track_col}" />')
    return "\n".join(parts)


def sheen_defs(grad_id, peak_opacity=0.26, color="#FFFFFF"):
    return (
        f'    <linearGradient id="{grad_id}" x1="0%" y1="0%" x2="100%" y2="0%">'
        f'<stop offset="0%" stop-color="{color}" stop-opacity="0" />'
        f'<stop offset="45%" stop-color="{color}" stop-opacity="{peak_opacity}" />'
        f'<stop offset="55%" stop-color="{color}" stop-opacity="{peak_opacity}" />'
        f'<stop offset="100%" stop-color="{color}" stop-opacity="0" />'
        f'</linearGradient>'
    )


def sheen_sweep(clip_id, grad_id, x, y, w, h, dur="6.8s", begin="0s", beam_w=110):
    skew_pad = int(h * 0.36) + 40
    start_x = -beam_w - 40
    end_x = w + skew_pad
    return (
        f'  <g clip-path="url(#{clip_id})" pointer-events="none">'
        f'<g transform="translate({x} {y})">'
        f'<rect x="{start_x}" y="-10" width="{beam_w}" height="{h + 20}" '
        f'fill="url(#{grad_id})" transform="skewX(-18)">'
        f'<animate attributeName="x" values="{start_x};{end_x};{end_x}" keyTimes="0;0.34;1" dur="{dur}" begin="{begin}" repeatCount="indefinite" calcMode="spline" keySplines="0.33 0 0.2 1;0 0 1 1" />'
        f'</rect></g></g>'
    )


def radar_dot(cx, cy, r=4, color="#00E664", dur="2.2s"):
    return (
        f'  <circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="1.5" opacity="0.8">'
        f'<animate attributeName="r" values="{r};{r + 8}" dur="{dur}" repeatCount="indefinite" />'
        f'<animate attributeName="opacity" values="0.75;0" dur="{dur}" repeatCount="indefinite" />'
        f'</circle>\n'
        f'  <circle cx="{cx}" cy="{cy}" r="{r}" fill="{color}">'
        f'<animate attributeName="opacity" values="1;0.45;1" dur="{dur}" repeatCount="indefinite" />'
        f'</circle>'
    )


def sparkle_path(cx, cy, r_outer, r_inner):
    return " ".join([
        f"M {cx:.1f},{cy - r_outer:.1f}",
        f"Q {cx + r_inner:.1f},{cy - r_inner:.1f} {cx + r_outer:.1f},{cy:.1f}",
        f"Q {cx + r_inner:.1f},{cy + r_inner:.1f} {cx:.1f},{cy + r_outer:.1f}",
        f"Q {cx - r_inner:.1f},{cy + r_inner:.1f} {cx - r_outer:.1f},{cy:.1f}",
        f"Q {cx - r_inner:.1f},{cy - r_inner:.1f} {cx:.1f},{cy - r_outer:.1f}",
        "Z",
    ])


def star_icon_path(cx, cy, r_out=6.5, r_in=2.7):
    import math
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = r_out if i % 2 == 0 else r_in
        pts.append(f"{cx + r * math.cos(ang):.1f},{cy + r * math.sin(ang):.1f}")
    return "M " + " L ".join(pts) + " Z"


def truncate(text, max_len):
    if len(text) <= max_len:
        return text
    return text[: max_len - 3].rstrip() + "..."


def build_hero(stats, font_css, is_dark):
    height = 382
    text_primary = "#FFFFFF" if is_dark else "#111827"
    eyebrow_col = "#DCFF4E" if is_dark else "#4A6B00"
    year_col = "#DDFF45" if is_dark else "#0C21F5"
    tagline_col = "#E6EDF3" if is_dark else "#24292F"
    ring_col = "#DDFF45" if is_dark else "#0C21F5"
    bg_gap = "#0D1117" if is_dark else "#FFFFFF"
    lime, pink, cobalt = "#DDFB3F", "#FF68B6", "#0C21F5"

    avatar_uri = stats.get("avatar_data_uri")
    if avatar_uri:
        # Circular avatar flush with left edge, vertically aligned with "My"
        acx, acy, ar = 48, 118, 32
        avatar_clip_def = f'\n    <clipPath id="heroAvatarClip"><circle cx="{acx}" cy="{acy}" r="{ar}" /></clipPath>'
        avatar_markup = (
            f'\n    <circle cx="{acx}" cy="{acy}" r="{ar + 4.5}" fill="none" stroke="{ring_col}" stroke-width="2.5" stroke-opacity="0.85">'
            f'<animate attributeName="stroke-opacity" values="0.9;0.45;0.9" dur="3.4s" repeatCount="indefinite" />'
            f'</circle>'
            f'\n    <circle cx="{acx}" cy="{acy}" r="{ar + 1.5}" fill="{bg_gap}" />'
            f'\n    <image href="{avatar_uri}" xlink:href="{avatar_uri}" '
            f'x="{acx - ar}" y="{acy - ar}" width="{ar * 2}" height="{ar * 2}" '
            f'clip-path="url(#heroAvatarClip)" preserveAspectRatio="xMidYMid slice" />'
        )
        my_x = 96
    else:
        avatar_clip_def = ""
        avatar_markup = ""
        my_x = 12

    return f"""<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-label="My {stats['year']} GitHub Wrapped">
  <title>My {stats['year']} GitHub Wrapped</title>{font_css}
  <defs>
    <pattern id="hatchLime" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-32)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="#0D0E0A" stroke-width="1.6" stroke-opacity="0.08" />
    </pattern>
    <clipPath id="heroClip">
      <rect x="0" y="18" width="{WIDTH}" height="{height - 18}" />
    </clipPath>{avatar_clip_def}
  </defs>
{story_bar(0, is_dark)}
  <g clip-path="url(#heroClip)">
    <path d="M 696,{height} A 178,178 0 0 1 874,{height - 178} L 874,{height} Z" fill="{pink}">
      <animateTransform attributeName="transform" type="translate" values="0 0;0 5;0 0" dur="7.2s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
    </path>
    <g>
      <animateTransform attributeName="transform" type="translate" values="0 0;0 -8;0 0" dur="5.8s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
      <circle cx="718" cy="142" r="114" fill="{lime}" />
      <circle cx="718" cy="142" r="114" fill="url(#hatchLime)" />
    </g>
    <g>
      <animateTransform attributeName="transform" type="rotate" values="-14 612 266;-6 612 266;-14 612 266" dur="6.8s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
      <rect x="554" y="208" width="116" height="116" rx="22" fill="{cobalt}" />
    </g>
    <g transform="translate(800 242)">
      <path d="{sparkle_path(0, 0, 26, 5.5)}" fill="#FFFFFF">
        <animateTransform attributeName="transform" type="scale" values="0.86;1.14;0.86" dur="3.6s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
      </path>
      <animateTransform attributeName="transform" type="rotate" values="-10;10;-10" additive="sum" dur="5.2s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
    </g>
    <text x="16" y="72" font-family="{MONO_FONT}" font-size="13.5" font-weight="500" letter-spacing="2.2" fill="{eyebrow_col}">GITHUB WRAPPED &#183; @{stats['username'].upper()}</text>{avatar_markup}
    <text x="{my_x}" y="148" font-family="{DISPLAY_FONT}" font-size="84" font-weight="800" letter-spacing="-2.2" fill="{text_primary}">My</text>
    <text x="12" y="226" font-family="{DISPLAY_FONT}" font-size="84" font-weight="800" letter-spacing="-2.2" fill="{year_col}">{stats['year']}</text>
    <text x="12" y="304" font-family="{DISPLAY_FONT}" font-size="84" font-weight="800" letter-spacing="-2.2" fill="{text_primary}">Wrapped</text>
    <text x="16" y="352" font-family="{DISPLAY_FONT}" font-size="18.5" font-weight="600" letter-spacing="-0.2" fill="{tagline_col}">Frontend &amp; Fullstack Next.js Developer. Subang, Indonesia.</text>
  </g>
</svg>
"""


def build_stats(stats, font_css, is_dark):
    height = 460
    lime, pink, lavender, orange, cobalt = "#DDFB3F", "#FF68B6", "#D0C2FF", "#FF6A2B", "#0C21F5"
    ink = "#0D0E0A"

    monthly = stats["monthly"]
    max_m = max(monthly) if max(monthly) > 0 else 1
    peak_idx = monthly.index(max_m)
    month_letters = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"]

    # Bar chart sits cleanly on the right of the big number so even Jan/Feb peak bars never overlap the digits
    chart_x, chart_w, bar_w, base_y, max_bar_h = 232, 304, 18, 204, 134
    slot = chart_w / 12
    bars = []
    for i, val in enumerate(monthly):
        h = max(6, round(val / max_m * max_bar_h)) if val > 0 else 4
        bx = round(chart_x + i * slot + (slot - bar_w) / 2, 1)
        by = base_y - h
        fill_attr = f'fill="{ink}"' if i == peak_idx else f'fill="{ink}" fill-opacity="0.28"'
        delay = f"{i * 0.04:.2f}s"
        bars.append(
            f'    <rect x="{bx}" y="{by}" width="{bar_w}" height="{h}" rx="4" {fill_attr}>'
            f'<animate attributeName="y" values="{base_y};{by}" dur="0.7s" begin="{delay}" fill="freeze" calcMode="spline" keySplines="0.22 1 0.36 1" keyTimes="0;1" />'
            f'<animate attributeName="height" values="0;{h}" dur="0.7s" begin="{delay}" fill="freeze" calcMode="spline" keySplines="0.22 1 0.36 1" keyTimes="0;1" />'
            + (f'<animate attributeName="opacity" values="1;0.82;1" dur="2.6s" begin="1.2s" repeatCount="indefinite" />' if i == peak_idx else '')
            + f'</rect>'
            f'<text x="{round(bx + bar_w / 2, 1)}" y="226" text-anchor="middle" font-family="{MONO_FONT}" font-size="11" fill="#1C2108">{month_letters[i]}</text>'
        )

    cur_streak = stats["current_streak"]
    cur_label = "DAY" if cur_streak == 1 else "DAYS"
    longest = stats["longest_streak"]
    streak_word = "day in a row" if longest == 1 else "days in a row"
    total_c = stats["total_contributions"]
    total_c_fmt = f"{total_c:,}"
    # Keep number crisp inside x=28..216 across 1 to 5+ digits
    total_fs = 66 if len(total_c_fmt) >= 5 else (78 if len(total_c_fmt) == 4 else 94)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-label="{stats['year']} GitHub stats: {total_c_fmt} contributions, {longest}-day streak, best month {stats['best_month']}, best day {stats['best_day']}, {stats['total_stars']} stars">
  <title>{stats['year']} GitHub Wrapped Stats</title>{font_css}
  <defs>
    <pattern id="hatchCard" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-32)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="#0D0E0A" stroke-width="1.5" stroke-opacity="0.06" />
    </pattern>
    <clipPath id="stClip0"><rect x="0" y="28" width="564" height="220" rx="24" /></clipPath>
    <clipPath id="stClip1"><rect x="582" y="28" width="298" height="220" rx="24" /></clipPath>
    <clipPath id="stClip2"><rect x="0" y="266" width="281" height="190" rx="24" /></clipPath>
    <clipPath id="stClip3"><rect x="299.5" y="266" width="281" height="190" rx="24" /></clipPath>
    <clipPath id="stClip4"><rect x="599" y="266" width="281" height="190" rx="24" /></clipPath>
{sheen_defs("stSheenW", 0.28)}
{sheen_defs("stSheenD", 0.14)}
  </defs>
{story_bar(1, is_dark)}

  <rect x="0" y="28" width="564" height="220" rx="24" fill="{lime}" />
  <rect x="0" y="28" width="564" height="220" rx="24" fill="url(#hatchCard)" />
  <text x="32" y="64" font-family="{MONO_FONT}" font-size="13" font-weight="500" letter-spacing="1.6" fill="#1C2108">CONTRIBUTIONS</text>
  <text x="28" y="156" font-family="{DISPLAY_FONT}" font-size="{total_fs}" font-weight="800" letter-spacing="-2.4" fill="{ink}">{total_c_fmt}</text>
  <text x="32" y="224" font-family="{MONO_FONT}" font-size="11.5" font-weight="500" letter-spacing="1.0" fill="#1C2108">IN {stats['year']}</text>
{chr(10).join(bars)}
{sheen_sweep("stClip0", "stSheenW", 0, 28, 564, 220, "6.4s", "0.4s", 140)}

  <rect x="582" y="28" width="298" height="220" rx="24" fill="{pink}" />
  <g clip-path="url(#stClip1)"><circle cx="868" cy="236" r="64" fill="#FF9AD0" fill-opacity="0.45"><animate attributeName="r" values="58;68;58" dur="5.2s" repeatCount="indefinite" /></circle></g>
  <text x="614" y="64" font-family="{MONO_FONT}" font-size="13" font-weight="500" letter-spacing="1.6" fill="#2A121E">LONGEST STREAK</text>
  <text x="610" y="144" font-family="{DISPLAY_FONT}" font-size="90" font-weight="800" letter-spacing="-2.4" fill="{ink}">{longest}</text>
  <text x="614" y="182" font-family="{DISPLAY_FONT}" font-size="22" font-weight="600" letter-spacing="-0.2" fill="#1A0E14">{streak_word}</text>
  <text x="614" y="224" font-family="{MONO_FONT}" font-size="11.5" font-weight="500" letter-spacing="1.0" fill="#2A121E">CURRENT STREAK: {cur_streak} {cur_label}</text>
{sheen_sweep("stClip1", "stSheenW", 582, 28, 298, 220, "7.6s", "1.6s", 100)}

  <rect x="0" y="266" width="281" height="190" rx="24" fill="{lavender}" />
  <text x="30" y="302" font-family="{MONO_FONT}" font-size="13" font-weight="500" letter-spacing="1.6" fill="#1E1833">BEST MONTH</text>
  <text x="28" y="382" font-family="{DISPLAY_FONT}" font-size="70" font-weight="800" letter-spacing="-1.6" fill="{ink}">{stats['best_month']}</text>
  <text x="30" y="428" font-family="{MONO_FONT}" font-size="11.5" font-weight="500" letter-spacing="1.0" fill="#241D3C">{stats['best_month_count']} CONTRIBUTIONS</text>
{sheen_sweep("stClip2", "stSheenW", 0, 266, 281, 190, "8.2s", "2.6s", 96)}

  <rect x="299.5" y="266" width="281" height="190" rx="24" fill="{orange}" />
  <text x="329.5" y="302" font-family="{MONO_FONT}" font-size="13" font-weight="500" letter-spacing="1.6" fill="#2B1206">BEST DAY</text>
  <text x="327.5" y="382" font-family="{DISPLAY_FONT}" font-size="70" font-weight="800" letter-spacing="-1.6" fill="{ink}">{stats['best_day']}</text>
  <text x="329.5" y="428" font-family="{MONO_FONT}" font-size="11.5" font-weight="500" letter-spacing="1.0" fill="#2B1206">{stats['best_day_count']} ON {stats['best_day_plural']}</text>
{sheen_sweep("stClip3", "stSheenW", 299.5, 266, 281, 190, "8.8s", "3.4s", 96)}

  <rect x="599" y="266" width="281" height="190" rx="24" fill="{cobalt}" />
  <g transform="translate(832 316)">
    <path d="{sparkle_path(0, 0, 22, 4.8)}" fill="#DDFF45">
      <animateTransform attributeName="transform" type="scale" values="0.86;1.12;0.86" dur="3.4s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
    </path>
    <animateTransform attributeName="transform" type="rotate" values="0;90;0" additive="sum" dur="7.2s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />
  </g>
  <circle cx="804" cy="396" r="2.8" fill="#DDFF45" opacity="0.2"><animate attributeName="opacity" values="0.15;0.9;0.15" dur="2.9s" begin="0.5s" repeatCount="indefinite" /></circle>
  <circle cx="848" cy="370" r="2.0" fill="#FFFFFF" opacity="0.2"><animate attributeName="opacity" values="0.1;0.85;0.1" dur="3.5s" begin="1.4s" repeatCount="indefinite" /></circle>
  <text x="629" y="302" font-family="{MONO_FONT}" font-size="13" font-weight="500" letter-spacing="1.6" fill="#D5DCFF">STARS</text>
  <text x="627" y="384" font-family="{DISPLAY_FONT}" font-size="76" font-weight="800" letter-spacing="-1.6" fill="#FFFFFF">{stats['total_stars']}</text>
  <text x="629" y="428" font-family="{MONO_FONT}" font-size="11.5" font-weight="500" letter-spacing="1.0" fill="#D5DCFF">ACROSS {stats['public_repos']} PUBLIC REPOS</text>
{sheen_sweep("stClip4", "stSheenD", 599, 266, 281, 190, "7.0s", "1.1s", 96)}
</svg>
"""


def build_languages(stats, font_css, is_dark):
    height = 186
    text_primary = "#FFFFFF" if is_dark else "#111827"
    label_col = "#B5BDC6" if is_dark else "#57606A"
    gap_col = "#0D1117" if is_dark else "#FFFFFF"

    langs = stats["top_languages"]
    top5 = langs[:5]
    other_pct = round(max(0.0, 100.0 - sum(l["pct"] for l in top5)), 1)
    items = [
        {"name": l["name"], "pct": l["pct"], "color": FALLBACK_PALETTE[i]}
        for i, l in enumerate(top5)
    ]
    if other_pct > 0:
        items.append({"name": "Other", "pct": other_pct, "color": FALLBACK_PALETTE[5]})

    total_pct = sum(it["pct"] for it in items) or 1.0
    bar_x, bar_y, bar_w, bar_h = 0, 92, WIDTH, 28
    segs = []
    cur_x = bar_x
    for i, it in enumerate(items):
        seg_w = round(it["pct"] / total_pct * bar_w, 2)
        if i == len(items) - 1:
            seg_w = round(bar_x + bar_w - cur_x, 2)
        draw_w = max(4, round(seg_w - (2.5 if i < len(items) - 1 else 0), 2))
        segs.append(
            f'      <rect x="{round(cur_x, 2)}" y="{bar_y}" width="{draw_w}" height="{bar_h}" fill="{it["color"]}" />'
        )
        cur_x += seg_w

    legend = []
    step_x = WIDTH / max(1, len(items))
    for i, it in enumerate(items):
        lx = round(i * step_x + 8, 1)
        legend.append(
            f'  <circle cx="{lx}" cy="150" r="5.5" fill="{it["color"]}">'
            f'<animate attributeName="r" values="5.0;6.8;5.0" dur="3.0s" begin="{i * 0.32:.2f}s" repeatCount="indefinite" />'
            f'</circle>'
            f'<text x="{lx + 13}" y="155" font-family="{DISPLAY_FONT}" font-size="14" font-weight="600" fill="{text_primary}">{html.escape(it["name"])}</text>'
            f'<text x="{lx + 13}" y="171" font-family="{MONO_FONT}" font-size="11" fill="{label_col}">{it["pct"]:.1f}%</text>'
        )

    top_name = html.escape(items[0]["name"]) if items else "Code"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-label="Top languages: {', '.join(it['name'] + ' ' + str(it['pct']) + '%' for it in items)}">
  <title>Top Languages {stats['year']}</title>{font_css}
  <defs>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="14" ry="14" />
    </clipPath>
    <clipPath id="langReveal">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}">
        <animate attributeName="width" values="0;{bar_w}" dur="0.9s" fill="freeze" calcMode="spline" keySplines="0.22 1 0.36 1" keyTimes="0;1" />
      </rect>
    </clipPath>
{sheen_defs("langSheen", 0.38)}
  </defs>
{story_bar(2, is_dark)}
  <text x="2" y="68" font-family="{MONO_FONT}" font-size="13.5" font-weight="500" letter-spacing="2" fill="{label_col}">TOP LANGUAGES</text>
  <text x="{WIDTH - 2}" y="72" text-anchor="end" font-family="{DISPLAY_FONT}" font-size="44" font-weight="800" letter-spacing="-1.0" fill="{text_primary}">{top_name}</text>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="14" fill="{gap_col}" opacity="0.25" />
  <g clip-path="url(#langBarClip)">
    <g clip-path="url(#langReveal)">
{chr(10).join(segs)}
    </g>
    <rect x="-120" y="{bar_y}" width="110" height="{bar_h}" fill="url(#langSheen)">
      <animate attributeName="x" values="-120;{WIDTH + 40};{WIDTH + 40}" keyTimes="0;0.42;1" dur="4.6s" begin="1.0s" repeatCount="indefinite" calcMode="spline" keySplines="0.33 0 0.2 1;0 0 1 1" />
    </rect>
  </g>
{chr(10).join(legend)}
</svg>
"""


def build_activity(stats, font_css, is_dark):
    height = 460
    mint, yellow, coral, lime = "#5EEAD4", "#FFE14D", "#FF8A7A", "#DDFB3F"
    slate_bg = "#161B22" if is_dark else "#111827"
    slate_border = "#30363D" if is_dark else "#1F2937"
    ink = "#0D0E0A"

    wt = stats["weekday_totals"]
    max_w = max(wt) if max(wt) > 0 else 1
    peak_w = wt.index(max_w)

    # Weekly Rhythm bar chart inside Mint card (x=0..564, y=28..248)
    cx, cw, bw, base_y, max_h = 34, 496, 46, 200, 108
    slot = cw / 7
    wbars = []
    for i, val in enumerate(wt):
        h = max(8, round(val / max_w * max_h)) if val > 0 else 4
        bx = round(cx + i * slot + (slot - bw) / 2, 1)
        by = base_y - h
        fill_attr = f'fill="{ink}"' if i == peak_w else f'fill="{ink}" fill-opacity="0.28"'
        val_weight = "font-weight=\"800\"" if i == peak_w else "font-weight=\"400\""
        val_col = ink if i == peak_w else "#113832"
        delay = f"{i * 0.06:.2f}s"
        wbars.append(
            f'    <rect x="{bx}" y="{by}" width="{bw}" height="{h}" rx="8" {fill_attr}>'
            f'<animate attributeName="y" values="{base_y};{by}" dur="0.7s" begin="{delay}" fill="freeze" calcMode="spline" keySplines="0.22 1 0.36 1" keyTimes="0;1" />'
            f'<animate attributeName="height" values="0;{h}" dur="0.7s" begin="{delay}" fill="freeze" calcMode="spline" keySplines="0.22 1 0.36 1" keyTimes="0;1" />'
            + (f'<animate attributeName="opacity" values="1;0.82;1" dur="2.6s" begin="1.2s" repeatCount="indefinite" />' if i == peak_w else '')
            + f'</rect>'
            f'<text x="{round(bx + bw / 2, 1)}" y="{by - 8}" text-anchor="middle" font-family="{MONO_FONT}" font-size="11.5" {val_weight} fill="{val_col}">{val}</text>'
            f'<text x="{round(bx + bw / 2, 1)}" y="224" text-anchor="middle" font-family="{MONO_FONT}" font-size="11.5" fill="#0E302B">{WEEKDAY_UPPER[i]}</text>'
        )

    is_weekend = stats["weekend_pct"] >= 35
    vibe_title = "Weekend" if is_weekend else "Weekday"
    vibe_sub = (
        f"{stats['weekend_pct']}% ON SAT-SUN ({stats['weekend_total']})"
        if is_weekend
        else f"{100 - stats['weekend_pct']}% ON MON-FRI ({stats['total_contributions'] - stats['weekend_total']})"
    )
    day_word = "contribution in a day" if stats["peak_count"] == 1 else "contributions in a day"
    follower_word = "follower" if stats["followers"] == 1 else "followers"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-label="Weekly rhythm, peak day {stats['peak_count']}, {stats['active_days']} active days, {vibe_title} coder vibe, {stats['followers']} followers">
  <title>{stats['year']} Activity Rhythm</title>{font_css}
  <defs>
    <pattern id="hatchLime2" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-32)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="#0D0E0A" stroke-width="1.5" stroke-opacity="0.06" />
    </pattern>
    <clipPath id="acClip0"><rect x="0" y="28" width="564" height="220" rx="24" /></clipPath>
    <clipPath id="acClip1"><rect x="582" y="28" width="298" height="220" rx="24" /></clipPath>
    <clipPath id="acClip2"><rect x="0" y="266" width="281" height="190" rx="24" /></clipPath>
    <clipPath id="acClip3"><rect x="299.5" y="266" width="281" height="190" rx="24" /></clipPath>
{sheen_defs("acSheenW", 0.28)}
  </defs>
{story_bar(3, is_dark)}

  <!-- Row 1 Left: WEEKLY RHYTHM (Mint Teal) -->
  <rect x="0" y="28" width="564" height="220" rx="24" fill="{mint}" />
  <text x="32" y="64" font-family="{MONO_FONT}" font-size="13.5" letter-spacing="1.6" fill="#0E302B">WEEKLY RHYTHM &#183; {stats['year']}</text>
{chr(10).join(wbars)}
{sheen_sweep("acClip0", "acSheenW", 0, 28, 564, 220, "6.8s", "0.6s", 140)}

  <!-- Row 1 Right: PEAK DAY EVER (Electric Yellow) -->
  <rect x="582" y="28" width="298" height="220" rx="24" fill="{yellow}" />
  <circle cx="836" cy="64" r="14" fill="none" stroke="#0D0E0A" stroke-opacity="0.22" stroke-width="2"><animate attributeName="r" values="8;20;8" dur="3.8s" repeatCount="indefinite" /><animate attributeName="opacity" values="0.7;0.1;0.7" dur="3.8s" repeatCount="indefinite" /></circle>
  <text x="614" y="64" font-family="{MONO_FONT}" font-size="13.5" letter-spacing="1.6" fill="#2E2600">PEAK DAY</text>
  <text x="610" y="144" font-family="{DISPLAY_FONT}" font-size="90" font-weight="800" letter-spacing="-3" fill="{ink}">{stats['peak_count']}</text>
  <text x="614" y="182" font-family="{DISPLAY_FONT}" font-size="18.5" font-weight="600" letter-spacing="-0.2" fill="#211C00">{day_word}</text>
  <text x="614" y="224" font-family="{MONO_FONT}" font-size="11.5" letter-spacing="0.9" fill="#2E2600">{stats['peak_label']}</text>
{sheen_sweep("acClip1", "acSheenW", 582, 28, 298, 220, "7.4s", "2.0s", 100)}

  <!-- Row 2 Card 1: ACTIVE DAYS (Coral) -->
  <rect x="0" y="266" width="281" height="190" rx="24" fill="{coral}" />
  <text x="30" y="302" font-family="{MONO_FONT}" font-size="13.5" letter-spacing="1.6" fill="#2E120E">ACTIVE DAYS</text>
  <text x="28" y="382" font-family="{DISPLAY_FONT}" font-size="72" font-weight="800" letter-spacing="-2.4" fill="{ink}">{stats['active_days']}</text>
  <text x="30" y="428" font-family="{MONO_FONT}" font-size="11.2" letter-spacing="0.7" fill="#2E120E">{stats['active_pct']}% OF {stats['elapsed_days']}D &#183; AVG {stats['avg_per_active']}/D</text>
{sheen_sweep("acClip2", "acSheenW", 0, 266, 281, 190, "8.4s", "3.0s", 96)}

  <!-- Row 2 Card 2: CODER VIBE (Acid Lime) -->
  <rect x="299.5" y="266" width="281" height="190" rx="24" fill="{lime}" />
  <rect x="299.5" y="266" width="281" height="190" rx="24" fill="url(#hatchLime2)" />
  <text x="329.5" y="302" font-family="{MONO_FONT}" font-size="13.5" letter-spacing="1.6" fill="#1C2108">CODER VIBE</text>
  <text x="327.5" y="380" font-family="{DISPLAY_FONT}" font-size="50" font-weight="800" letter-spacing="-1.6" fill="{ink}">{vibe_title}</text>
  <text x="329.5" y="428" font-family="{MONO_FONT}" font-size="11.2" letter-spacing="0.7" fill="#1C2108">{vibe_sub}</text>
{sheen_sweep("acClip3", "acSheenW", 299.5, 266, 281, 190, "7.8s", "1.4s", 96)}

  <!-- Row 2 Card 3: COMMUNITY (Dark Slate with live radar ping) -->
  <rect x="599" y="266" width="281" height="190" rx="24" fill="{slate_bg}" stroke="{slate_border}" stroke-width="1.5" />
{radar_dot(842, 297, 4.5, "#00E664", "2.2s")}
  <text x="629" y="302" font-family="{MONO_FONT}" font-size="13.5" letter-spacing="1.6" fill="#8B949E">COMMUNITY</text>
  <text x="627" y="380" font-family="{DISPLAY_FONT}" font-size="72" font-weight="800" letter-spacing="-2.4" fill="#FFFFFF">{stats['followers']}</text>
  <text x="{627 + len(str(stats['followers'])) * 46 + 14}" y="380" font-family="{DISPLAY_FONT}" font-size="20" font-weight="600" fill="#8B949E">{follower_word}</text>
  <text x="629" y="428" font-family="{MONO_FONT}" font-size="11.2" letter-spacing="0.7" fill="#5EEAD4">{stats['following']} FOLLOWING &#183; {stats['public_repos']} REPOS</text>
</svg>
"""


def build_projects(stats, font_css, is_dark):
    height = 426
    text_primary = "#FFFFFF" if is_dark else "#111827"
    label_col = "#B5BDC6" if is_dark else "#57606A"
    meta_col = "#9DA7B3" if is_dark else "#57606A"
    ink = "#0D0E0A"

    repos = stats["featured_repos"][:4]
    # Asymmetric Spotify Wrapped bento layouts: (x, y, w, h, bg, fg, sub_fg, pill_bg, pill_fg, deco_markup, star_bg, star_fg, hatch)
    slots = [
        (
            0, 88, 536, 148, "#DDFB3F", ink, "#1F2606",
            "#0D0E0A", "#DDFB3F",
            '<circle cx="510" cy="222" r="70" fill="#0D0E0A" fill-opacity="0.08"><animate attributeName="r" values="66;75;66" dur="5.6s" repeatCount="indefinite" /></circle>'
            + f'<g transform="translate(484 152)"><path d="{sparkle_path(0, 0, 16, 3.6)}" fill="#0D0E0A" fill-opacity="0.18"><animateTransform attributeName="transform" type="rotate" values="0;90;0" dur="8s" repeatCount="indefinite" /></path></g>',
            "#0D0E0A", "#DDFB3F", True,
        ),
        (
            554, 88, 326, 148, "#FF68B6", ink, "#2A121E",
            "#0D0E0A", "#FF68B6",
            '<circle cx="868" cy="236" r="72" fill="#FF9AD0" fill-opacity="0.55"><animate attributeName="r" values="66;78;66" dur="6.2s" repeatCount="indefinite" /></circle>',
            "#0D0E0A", "#FF9AD0", False,
        ),
        (
            0, 254, 478, 132, "#0C21F5", "#FFFFFF", "#D8E0FF",
            "#FFFFFF", "#FFFFFF",
            '<rect x="418" y="328" width="76" height="76" rx="18" fill="#FFFFFF" fill-opacity="0.09"><animateTransform attributeName="transform" type="rotate" values="12 456 366;24 456 366;12 456 366" dur="6.6s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" /></rect>'
            + f'<g transform="translate(442 292)"><path d="{sparkle_path(0, 0, 18, 4.0)}" fill="#DDFF45">'
            + '<animateTransform attributeName="transform" type="scale" values="0.86;1.14;0.86" dur="3.4s" repeatCount="indefinite" calcMode="spline" keySplines="0.45 0 0.55 1;0.45 0 0.55 1" keyTimes="0;0.5;1" />'
            + '</path><animateTransform attributeName="transform" type="rotate" values="0;90;0" additive="sum" dur="7.4s" repeatCount="indefinite" /></g>',
            "#DDFB3F", ink, False,
        ),
        (
            496, 254, 384, 132, "#D0C2FF", ink, "#241D3C",
            "#1E1833", "#D0C2FF",
            '<circle cx="866" cy="380" r="64" fill="#AE94FF" fill-opacity="0.5"><animate attributeName="r" values="58;70;58" dur="5.8s" repeatCount="indefinite" /></circle>',
            "#FF6A2B", ink, False,
        ),
    ]

    defs_parts = [
        '    <pattern id="hatchProj" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-32)">',
        '      <line x1="0" y1="0" x2="0" y2="6" stroke="#0D0E0A" stroke-width="1.5" stroke-opacity="0.06" />',
        '    </pattern>',
        sheen_defs("projSheenW", 0.28),
        sheen_defs("projSheenD", 0.14),
    ]
    cards = []

    for i, r in enumerate(repos):
        px, py, cw, ch, bg, fg, sub_fg, pill_bg, pill_fg, deco, star_bg, star_fg, use_hatch = slots[i]
        clip_id = f"projCardClip{i}"
        defs_parts.append(f'    <clipPath id="{clip_id}"><rect x="{px}" y="{py}" width="{cw}" height="{ch}" rx="26" /></clipPath>')

        if i == 0:
            tag = "01 \u00b7 LATEST PUSH"
        elif i == 1:
            tag = "02 \u00b7 RECENT"
        elif r["stars"] > 0:
            tag = f"0{i + 1} \u00b7 STARRED GEM"
        else:
            tag = f"0{i + 1} \u00b7 FEATURED"

        tag_w = int(len(tag) * 7.6 + 24)
        pill_op = ' fill-opacity="0.20"' if (i == 2) else ""

        # Dynamic readable title size per card width
        name = r["name"]
        nlen = len(name)
        if i == 0:
            t_fs = 29 if nlen <= 18 else (25 if nlen <= 24 else 21)
            display_name = truncate(name, 30)
            title_y = py + 84
            sub_y = py + 120
        elif i == 1:
            t_fs = 26 if nlen <= 14 else (21 if nlen <= 19 else 17)
            display_name = truncate(name, 22)
            title_y = py + 84
            sub_y = py + 120
        elif i == 2:
            t_fs = 25 if nlen <= 20 else (22 if nlen <= 24 else 18)
            display_name = truncate(name, 28)
            title_y = py + 78
            sub_y = py + 109
        else:
            t_fs = 29 if nlen <= 12 else (23 if nlen <= 19 else 18)
            display_name = truncate(name, 24)
            title_y = py + 78
            sub_y = py + 109

        sub_line = f"{r['language']} \u00b7 {r['size_fmt']} \u00b7 {r['pushed_fmt']}" if cw >= 360 else f"{r['language']} \u00b7 {r['size_fmt']}"
        if i == 1:
            sub_line = f"{r['language']} \u00b7 {r['pushed_fmt']}"

        hatch_rect = f'  <rect x="{px}" y="{py}" width="{cw}" height="{ch}" rx="26" fill="url(#hatchProj)" />\n' if use_hatch else ""

        # Star pill badge
        star_w = 52
        if i in (0, 1):
            sx, sy = px + cw - star_w - 22, py + 22
            s_bg_op = ' fill-opacity="0.14"' if r["stars"] == 0 else ""
            s_fg = fg if r["stars"] == 0 else star_fg
            s_star = fg if r["stars"] == 0 else star_fg
        else:
            sx, sy = px + cw - star_w - 22, py + ch - 42
            s_bg_op = ""
            s_fg = star_fg
            s_star = star_fg

        cards.append(
            f'  <rect x="{px}" y="{py}" width="{cw}" height="{ch}" rx="26" fill="{bg}" />\n'
            f'{hatch_rect}'
            f'  <g clip-path="url(#{clip_id})">{deco}</g>\n'
            f'  <rect x="{px + 26}" y="{py + 22}" width="{tag_w}" height="24" rx="12" fill="{pill_bg}"{pill_op} />\n'
            f'  <text x="{px + 26 + tag_w / 2:.1f}" y="{py + 38}" text-anchor="middle" font-family="{MONO_FONT}" font-size="10.2" font-weight="500" letter-spacing="0.8" fill="{pill_fg}">{tag}</text>\n'
            f'  <rect x="{sx}" y="{sy}" width="{star_w}" height="24" rx="12" fill="{star_bg}"{s_bg_op} />\n'
            f'  <path d="{star_icon_path(sx + 18, sy + 12, 5.8, 2.5)}" fill="{s_star}" />\n'
            f'  <text x="{sx + 34}" y="{sy + 16}" text-anchor="middle" font-family="{MONO_FONT}" font-size="11.5" font-weight="500" fill="{s_fg}">{r["stars"]}</text>\n'
            f'  <text x="{px + 26}" y="{title_y}" font-family="{DISPLAY_FONT}" font-size="{t_fs}" font-weight="800" letter-spacing="-0.8" fill="{fg}">{html.escape(display_name)}</text>\n'
            f'  <text x="{px + 26}" y="{sub_y}" font-family="{MONO_FONT}" font-size="11.2" font-weight="500" fill="{sub_fg}">{html.escape(sub_line)}</text>\n'
            + sheen_sweep(clip_id, "projSheenD" if i == 2 else "projSheenW", px, py, cw, ch, f"{6.6 + i * 0.9:.1f}s", f"{i * 1.1:.1f}s", 110)
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-label="Featured public repositories for {stats['username']}">
  <title>Featured Repositories {stats['year']}</title>{font_css}
  <defs>
{chr(10).join(defs_parts)}
  </defs>
{story_bar(4, is_dark)}
  <text x="2" y="64" font-family="{MONO_FONT}" font-size="13.5" font-weight="500" letter-spacing="2" fill="{label_col}">FEATURED REPOSITORIES</text>
  <text x="{WIDTH - 2}" y="68" text-anchor="end" font-family="{DISPLAY_FONT}" font-size="38" font-weight="800" letter-spacing="-0.8" fill="{text_primary}">{stats['public_repos']}<tspan dx="7" fill="{label_col}" font-weight="600" font-size="22">Public</tspan></text>
{chr(10).join(cards)}
{radar_dot(8, 410, 4, "#00E664", "2.1s")}
  <text x="20" y="414" font-family="{MONO_FONT}" font-size="10.8" font-weight="500" letter-spacing="0.9" fill="{meta_col}">LIVE SYNC &#183; UPDATED {stats['updated_wib']} &#183; AUTO-REFRESH EVERY 30M</text>
  <text x="{WIDTH - 2}" y="414" text-anchor="end" font-family="{MONO_FONT}" font-size="10.8" font-weight="500" letter-spacing="0.9" fill="{meta_col}">@{stats['username'].upper()}</text>
</svg>
"""


def build_graph(stats, font_css, is_dark):
    height = 300
    card_bg = "#161B22" if is_dark else "#F6F8FA"
    card_border = "#30363D" if is_dark else "#D0D7DE"
    pill_bg = "#0D1117" if is_dark else "#FFFFFF"
    text_primary = "#FFFFFF" if is_dark else "#111827"
    label_col = "#9DA7B3" if is_dark else "#57606A"
    sub_col = "#8B949E" if is_dark else "#57606A"
    lime = "#DDFB3F"
    ink = "#0D0E0A"

    # Wrapped acid-lime & emerald heatmap ramp
    ramp = (
        ["#21262D", "#0E4429", "#007A33", "#39D353", "#DDFB3F"]
        if is_dark
        else ["#EBEDF0", "#C6F68D", "#65E86A", "#16A34A", "#0E4429"]
    )

    cells = stats["rolling_cells"]
    max_col = max((c["col"] for c in cells), default=52)
    num_cols = max_col + 1
    grid_x = 62
    grid_y = 122
    cell_size = 11.5
    cell_gap = 3.5
    pitch = cell_size + cell_gap
    # Center horizontally inside card (right edge ~853)
    if num_cols > 0:
        grid_w = num_cols * pitch - cell_gap
        grid_x = round((WIDTH - 24 - 34 - grid_w) / 2 + 34, 1)

    rects = []
    month_labels = []
    last_month = None
    last_label_col = -99
    for c in cells:
        col, row, lvl = c["col"], c["row"], max(0, min(4, c["level"]))
        x = round(grid_x + col * pitch, 1)
        y = round(grid_y + row * pitch, 1)
        if lvl >= 3:
            rects.append(
                f'    <rect x="{x}" y="{y}" width="{cell_size}" height="{cell_size}" rx="2.6" fill="{ramp[lvl]}">'
                f'<animate attributeName="opacity" values="1;0.58;1" dur="3.4s" begin="{(col % 18) * 0.14:.2f}s" repeatCount="indefinite" />'
                f'</rect>'
            )
        else:
            rects.append(
                f'    <rect x="{x}" y="{y}" width="{cell_size}" height="{cell_size}" rx="2.6" fill="{ramp[lvl]}" />'
            )
        if row == 0:
            mo = int(c["date"].split("-")[1])
            if mo != last_month and col - last_label_col >= 3:
                month_labels.append(
                    f'  <text x="{x}" y="{grid_y - 10}" font-family="{MONO_FONT}" font-size="10.5" fill="{sub_col}">{MONTH_SHORT[mo - 1]}</text>'
                )
                last_label_col = col
            last_month = mo

    # Weekday labels (Mon=1, Wed=3, Fri=5)
    day_labels = []
    for r_idx, d_name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        dy = round(grid_y + r_idx * pitch + cell_size - 1.5, 1)
        day_labels.append(
            f'  <text x="{grid_x - 8}" y="{dy}" text-anchor="end" font-family="{MONO_FONT}" font-size="10" fill="{sub_col}">{d_name}</text>'
        )

    # Legend LESS ■■■■■ MORE aligned with grid right edge
    grid_right = round(grid_x + num_cols * pitch - cell_gap, 1)
    leg_start_x = grid_right - 5 * 14 + 3 - 42
    legend_parts = [
        f'  <text x="{leg_start_x - 8}" y="90" text-anchor="end" font-family="{MONO_FONT}" font-size="10" letter-spacing="0.8" fill="{sub_col}">LESS</text>'
    ]
    for lvl in range(5):
        lx = round(leg_start_x + lvl * 14, 1)
        legend_parts.append(f'  <rect x="{lx}" y="80" width="11" height="11" rx="2.4" fill="{ramp[lvl]}" />')
    legend_parts.append(
        f'  <text x="{grid_right}" y="90" text-anchor="end" font-family="{MONO_FONT}" font-size="10" letter-spacing="0.8" fill="{sub_col}">MORE</text>'
    )

    total_fmt = f"{stats['rolling_total']:,}"
    total_x = 28
    label_offset_x = total_x + sum(14 if ch == "," else 30 for ch in total_fmt) + 14
    pill_text = f"LIVE \u00b7 {stats['updated_wib']}"
    pill_w = 248
    pill_x = round(grid_right - pill_w, 1)
    scope_label = "PUBLIC + PRIVATE" if stats["rolling_includes_private"] else "LAST 365 DAYS"

    # Bottom All-Time Total & per-year breakdown strip
    all_time_fmt = f"{stats['all_time_total']:,}"
    badge_w = max(76, len(all_time_fmt) * 11 + 30)
    priv_note = ""
    if stats.get("all_time_private", 0) > 0:
        priv_x = 166 + badge_w
        priv_note = f'  <text x="{priv_x}" y="274" font-family="{MONO_FONT}" font-size="10.5" letter-spacing="0.6" fill="#5EEAD4">INCL. {stats["all_time_private"]:,} PRIVATE</text>'

    yearly_items = sorted(stats["yearly_totals"].items())
    # Show up to last 6 years so the row stays crisp and uncrowded
    yearly_items = yearly_items[-6:]
    year_spans = []
    for idx, (yr, cnt) in enumerate(yearly_items):
        sep = "  \u00b7  " if idx > 0 else ""
        is_cur = (int(yr) == stats["year"])
        col = lime if (is_cur and is_dark) else (text_primary if is_cur else sub_col)
        weight = "700" if is_cur else "400"
        year_spans.append(f'{sep}<tspan fill="{col}" font-weight="{weight}">{yr}: {cnt:,}</tspan>')
    yearly_line = "".join(year_spans)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" role="img" aria-label="{total_fmt} contributions in the last year, {all_time_fmt} all-time total">
  <title>{total_fmt} Contributions in the Last Year ({all_time_fmt} All-Time)</title>{font_css}
  <defs>
    <clipPath id="grPillClip"><rect x="150" y="256" width="{badge_w}" height="26" rx="13" /></clipPath>
{sheen_defs("grSheen", 0.45)}
  </defs>
  <rect x="0.6" y="0.6" width="{WIDTH - 1.2}" height="{height - 1.2}" rx="24" fill="{card_bg}" stroke="{card_border}" stroke-width="1.2" />

  <text x="28" y="34" font-family="{MONO_FONT}" font-size="11.5" letter-spacing="1.6" fill="{label_col}">CONTRIBUTION GRAPH &#183; {scope_label}</text>
  <text x="{total_x}" y="82" font-family="{DISPLAY_FONT}" font-size="48" font-weight="800" letter-spacing="-1.6" fill="{text_primary}">{total_fmt}</text>
  <text x="{label_offset_x}" y="79" font-family="{DISPLAY_FONT}" font-size="16.5" font-weight="600" fill="{label_col}">contributions in the last year</text>

  <rect x="{pill_x}" y="22" width="{pill_w}" height="28" rx="14" fill="{pill_bg}" stroke="{card_border}" stroke-width="1" />
{radar_dot(pill_x + 16, 36, 4, "#00E664", "2.1s")}
  <text x="{pill_x + 28}" y="40" font-family="{MONO_FONT}" font-size="10.2" letter-spacing="0.6" fill="{label_col}">{pill_text}</text>

{chr(10).join(legend_parts)}
{chr(10).join(month_labels)}
{chr(10).join(day_labels)}
  <g>
{chr(10).join(rects)}
  </g>

  <line x1="28" y1="240" x2="{WIDTH - 28}" y2="240" stroke="{card_border}" stroke-width="1" />
  <text x="28" y="274" font-family="{MONO_FONT}" font-size="11" letter-spacing="1.2" fill="{label_col}">ALL-TIME TOTAL</text>
  <rect x="150" y="256" width="{badge_w}" height="26" rx="13" fill="{lime}" />
  <text x="{150 + badge_w / 2:.1f}" y="274" text-anchor="middle" font-family="{DISPLAY_FONT}" font-size="15" font-weight="800" fill="{ink}">{all_time_fmt}</text>
{sheen_sweep("grPillClip", "grSheen", 150, 256, badge_w, 26, "4.8s", "0.8s", 46)}
{priv_note}
  <text x="{WIDTH - 28}" y="274" text-anchor="end" font-family="{MONO_FONT}" font-size="11.2" fill="{sub_col}">{yearly_line}</text>
</svg>
"""


def write_svg(out_dir, name, content):
    p = os.path.join(out_dir, name)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    print(f"Wrote {name}: {len(content.encode('utf-8'))} bytes")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", default="iqbalgsr46")
    parser.add_argument("--out-dir", default=os.path.join(os.path.dirname(SCRIPT_DIR), "assets", "wrapped"))
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    private_token = os.environ.get("WRAPPED_GH_TOKEN") or None
    os.makedirs(args.out_dir, exist_ok=True)

    stats = fetch_stats(args.username, token=token, private_token=private_token)
    font_css = load_font_css()

    print(
        f"Stats for @{stats['username']} ({stats['year']}): "
        f"contribs={stats['total_contributions']}, rolling={stats['rolling_total']}, "
        f"all_time={stats['all_time_total']} ({stats['yearly_totals']}), "
        f"private={stats['rolling_includes_private']}, active={stats['active_days']}/{stats['elapsed_days']}, "
        f"longest={stats['longest_streak']}, current={stats['current_streak']}, "
        f"peak={stats['peak_count']} ({stats['peak_label']}), "
        f"best_month={stats['best_month']}({stats['best_month_count']}), "
        f"best_day={stats['best_day']}({stats['best_day_count']}), "
        f"stars={stats['total_stars']}, repos={stats['public_repos']}, "
        f"weekend_pct={stats['weekend_pct']}%, updated={stats['updated_wib']}"
    )

    with open(os.path.join(args.out_dir, "stats.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({k: v for k, v in stats.items() if k != "avatar_data_uri"}, f, indent=2)

    for dark in (True, False):
        suffix = "dark" if dark else "light"
        write_svg(args.out_dir, f"hero-{suffix}.svg", build_hero(stats, font_css, dark))
        write_svg(args.out_dir, f"stats-{suffix}.svg", build_stats(stats, font_css, dark))
        write_svg(args.out_dir, f"languages-{suffix}.svg", build_languages(stats, font_css, dark))
        write_svg(args.out_dir, f"activity-{suffix}.svg", build_activity(stats, font_css, dark))
        write_svg(args.out_dir, f"projects-{suffix}.svg", build_projects(stats, font_css, dark))
        write_svg(args.out_dir, f"graph-{suffix}.svg", build_graph(stats, font_css, dark))


if __name__ == "__main__":
    main()
