#!/usr/bin/env python3
"""Rebuild the generated parts of the profile README and the Pages site.

Everything here is derived from the GitHub API, so the profile page stays
current with no manual edits. It refreshes:

  assets/activity.svg   last 30 days of contributions as a line chart
  assets/stats.svg      repositories, stars, followers, contributions
  assets/streak.svg     current and longest contribution streak
  assets/stats-card.svg the profile's GitHub stats card, with the rank ring
  assets/streak-card.svg total contributions, current and longest streak, side by side
  assets/heatmap.svg    a year of contribution days as a heat strip
  assets/typing.svg     animated banner line with the live PR count
  assets/click-me.svg   the button that opens the black-hole page
  README.md             sections between the <!-- name:start/end --> markers
  docs/index.html       same sections for the Pages site
  docs/assets/*.svg     copies of the images the Pages site serves

Run from the repository root with a token that can read public data:
    GITHUB_LOGIN=adhirajdevtiwari GITHUB_TOKEN=... python scripts/build_readme.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"

LOGIN = os.environ.get("GITHUB_LOGIN") or "adhirajdevtiwari"
TOKEN = os.environ.get("GITHUB_TOKEN", "")

PROJECT_LIMIT = 6
PR_LIMIT = 8
CHART_DAYS = 30

BG = "#000000"
BORDER = "#d0d0d0"
TEXT = "#ffffff"
MUTED = "#aaaaaa"
FAINT = "#888888"
GRID = "#2a2a2a"
MONO = "monospace"


# ------------------------------------------------------------------------- http


def _request(url: str, method: str = "GET", payload: dict | None = None) -> dict:
    data = None
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{LOGIN}-profile-readme",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:  # pragma: no cover - network path
        body = exc.read().decode(errors="replace")[:400]
        raise SystemExit(f"{url} failed with {exc.code}: {body}") from None


def fetch_profile() -> dict:
    query = """
    query ($login: String!) {
      user(login: $login) {
        followers { totalCount }
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false,
                     privacy: PUBLIC, orderBy: {field: PUSHED_AT, direction: DESC}) {
          totalCount
          nodes {
            name
            description
            url
            pushedAt
            stargazerCount
            primaryLanguage { name }
            isArchived
          }
        }
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks { contributionDays { date contributionCount } }
          }
        }
      }
    }
    """
    data = _request(
        f"{API}/graphql", method="POST", payload={"query": query, "variables": {"login": LOGIN}}
    )
    if "errors" in data:
        raise SystemExit(f"GraphQL error: {data['errors']}")
    return data["data"]["user"]


def fetch_merged_pulls() -> list[dict]:
    pulls: list[dict] = []
    for page in range(1, 4):
        result = _request(
            f"{API}/search/issues?q=author%3A{LOGIN}+type%3Apr+is%3Amerged"
            f"&sort=updated&order=desc&per_page=100&page={page}"
        )
        items = result.get("items", [])
        pulls.extend(items)
        if len(items) < 100:
            break
    return pulls


def fetch_extras() -> dict:
    """This year's commits and issues, and the repositories contributed to.

    Best effort: a schema change or a rate limit leaves the cards at zero instead of failing the refresh.
    """
    now = datetime.now(timezone.utc)
    query = """
    query ($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        year: contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          totalIssueContributions
        }
        contributionsCollection {
          repositoriesContributedTo(first: 1, includeUserRepositories: true) { totalCount }
        }
      }
    }
    """
    try:
        data = _request(
            f"{API}/graphql",
            method="POST",
            payload={
                "query": query,
                "variables": {
                    "login": LOGIN,
                    "from": f"{now.year}-01-01T00:00:00Z",
                    "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            },
        )
        user = data["data"]["user"]
        return {
            "commits": int(user["year"]["totalCommitContributions"]),
            "issues": int(user["year"]["totalIssueContributions"]),
            "contributedTo": int(
                user["contributionsCollection"]["repositoriesContributedTo"]["totalCount"]
            ),
        }
    except Exception as exc:  # pragma: no cover - network path
        print(f"extra stats unavailable: {exc}", file=sys.stderr)
        return {}


# ------------------------------------------------------------------------- data


def daily_counts(profile: dict) -> list[tuple[date, int]]:
    days = []
    for week in profile["contributionsCollection"]["contributionCalendar"]["weeks"]:
        for day in week["contributionDays"]:
            days.append((date.fromisoformat(day["date"]), int(day["contributionCount"])))
    days.sort()
    return days


def streaks(days: list[tuple[date, int]]) -> tuple[int, int]:
    """Longest streak, and the streak ending today (or yesterday, before a commit)."""
    longest = run = 0
    for _, count in days:
        run = run + 1 if count else 0
        longest = max(longest, run)
    today = datetime.now(timezone.utc).date()
    tail = [count for day, count in days if day <= today]
    if tail and tail[-1] == 0:
        tail = tail[:-1]
    current = 0
    for count in reversed(tail):
        if not count:
            break
        current += 1
    return current, longest


def streak_windows(
    days: list[tuple[date, int]]
) -> tuple[tuple[int, date, date], tuple[int, date, date]]:
    """(current, first day, last day) and (longest, first day, last day) of the contribution runs."""
    today = datetime.now(timezone.utc).date()
    window = [(day, count) for day, count in days if day <= today]
    current = 0
    current_start = current_end = today
    for day, count in reversed(window):
        if not count:
            break
        if current == 0:
            current_end = day
        current_start = day
        current += 1
    longest = run = 0
    longest_start = longest_end = today
    run_start = today
    for day, count in window:
        if count:
            if run == 0:
                run_start = day
            run += 1
            if run > longest:
                longest, longest_start, longest_end = run, run_start, day
        else:
            run = 0
    return (current, current_start, current_end), (longest, longest_start, longest_end)


# ---------------------------------------------------------------------- drawing


def nice_step(maximum: int) -> int:
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000):
        if maximum <= step * 5:
            return step
    return 1000


def activity_svg(days: list[tuple[date, int]]) -> str:
    """The 30-day contribution line chart, same design as the original card."""
    window = days[-CHART_DAYS:]
    values = [count for _, count in window]
    step = nice_step(max(values) if values else 1)
    top = step * 5

    left, right, base, ceiling = 55.0, 865.0, 220.0, 50.0
    span = right - left
    width, height = 900, 260

    def x_at(index: int) -> float:
        return left if len(values) < 2 else left + span * index / (len(values) - 1)

    def y_at(value: int) -> float:
        return base - (base - ceiling) * value / top

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">',
        f'<rect width="{width}" height="{height}" fill="{BG}" stroke="{BORDER}" '
        'stroke-width="1.5"/>',
        f'<text x="450" y="28" text-anchor="middle" font-family="Courier New,monospace" '
        f'font-size="15" fill="{TEXT}">{escape(LOGIN)}\'s Contribution Graph</text>',
    ]
    for tick in range(0, top + 1, step):
        y = y_at(tick)
        parts.append(
            f'<line x1="{left}" x2="{right}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>'
            f'<text x="46" y="{y + 4:.1f}" text-anchor="end" font-size="10" fill="{MUTED}" '
            f'font-family="{MONO}">{tick}</text>'
        )
    if values:
        points = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(values))
        area = f"{left:.1f},{base} {points} {right:.1f},{base}"
        parts.append(
            f'<polygon points="{area}" fill="{TEXT}" fill-opacity="0.08"/>'
            f'<polyline points="{points}" fill="none" stroke="{TEXT}" stroke-width="2.5"/>'
        )
        for i, value in enumerate(values):
            parts.append(
                f'<circle cx="{x_at(i):.1f}" cy="{y_at(value):.1f}" r="2.8" fill="{TEXT}"/>'
            )
        for i, (day, _) in enumerate(window):
            if i % 3 == 0:
                parts.append(
                    f'<text x="{x_at(i):.1f}" y="242" text-anchor="middle" font-size="9" '
                    f'fill="{MUTED}" font-family="{MONO}">{day.day:02d}</text>'
                )
        last = window[-1][0]
        caption = f"Days (last {len(window)}, to {last:%b} {last.day})"
    else:
        caption = "No contribution days returned"
    parts.append(
        f'<text x="450" y="256" text-anchor="middle" font-size="9" fill="{FAINT}" '
        f'font-family="{MONO}">{escape(caption)}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def stat_card(title: str, rows: list[tuple[str, str]]) -> str:
    width, height = 495, 165
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">',
        f'<rect width="{width}" height="{height}" fill="{BG}" stroke="{BORDER}" '
        'stroke-width="1.5"/>',
        f'<text x="24" y="34" font-family="Courier New,monospace" font-size="15" '
        f'fill="{TEXT}">{escape(title)}</text>',
        f'<line x1="24" x2="{width - 24}" y1="46" y2="46" stroke="{GRID}"/>',
    ]
    for index, (label, value) in enumerate(rows):
        y = 76 + index * 24
        parts.append(
            f'<text x="24" y="{y}" font-family="{MONO}" font-size="12" '
            f'fill="{MUTED}">{escape(label)}</text>'
            f'<text x="{width - 24}" y="{y}" text-anchor="end" font-family="{MONO}" '
            f'font-size="12" fill="{TEXT}">{escape(value)}</text>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


ICONS = {
    "star": '<path d="M5 0.6 6.4 3.6 9.7 4 7.3 6.4 7.9 9.7 5 8.1 2.1 9.7 2.7 6.4 0.3 4 3.6 3.6Z"/>',
    "commits": '<circle cx="5" cy="5" r="3.4"/><path d="M5 0.4v1.4M5 8.2v1.4"/>',
    "prs": '<circle cx="2.4" cy="2.4" r="1.6"/><circle cx="2.4" cy="7.6" r="1.6"/>'
    '<path d="M2.4 4v2"/><circle cx="7.6" cy="7.6" r="1.6"/><path d="M7.6 6V3.2a1.6 1.6 0 0 0-1.6-1.6H4.4"/>',
    "issues": '<circle cx="5" cy="5" r="4.2"/><path d="M5 4.2v3.1"/><circle cx="5" cy="2.6" r="0.55" fill="currentColor"/>',
    "repos": '<rect x="1.2" y="1.2" width="7.6" height="7.6" rx="1"/><path d="M3.4 3.6h3.2M3.4 6.4h3.2"/>',
}

ROW_ICONS = ["star", "commits", "prs", "issues", "repos"]


def rank_letter(contributions: int) -> str:
    """The letter in the rank ring: a fixed ladder over the year's contributions."""
    for threshold, letter in ((1200, "S"), (700, "A"), (400, "B+"), (250, "B"), (120, "C+"), (60, "C"), (20, "D+")):
        if contributions >= threshold:
            return letter
    return "D"


def _ring(cx: float, cy: float, radius: float, width: float, progress: float) -> str:
    """A ring: a dark track with a white arc from the top, clockwise, for `progress` of the circle."""
    import math

    circumference = 2 * math.pi * radius
    filled = max(0.0, min(1.0, progress)) * circumference
    return (
        f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{GRID}" stroke-width="{width}"/>'
        f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{TEXT}" stroke-width="{width}" '
        f'stroke-linecap="round" stroke-dasharray="{filled:.1f} {circumference - filled:.1f}" '
        f'transform="rotate(-90 {cx} {cy})"/>'
    )


def stats_card_svg(rows: list[tuple[str, str]], rank: str, contributions: int) -> str:
    """The stats card: five labelled rows on the left, the rank ring on the right."""
    width, height = 350, 140
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">',
        f'<rect x="0.75" y="0.75" width="{width - 1.5}" height="{height - 1.5}" rx="8" '
        f'fill="{BG}" stroke="{BORDER}" stroke-width="1.5"/>',
        f'<text x="16" y="26" font-family="{MONO}" font-size="11.5" font-weight="600" '
        f'fill="{TEXT}">{escape(LOGIN)}\'s GitHub Stats</text>',
    ]
    for index, (label, value) in enumerate(rows):
        y = 48 + index * 17
        icon = ICONS[ROW_ICONS[index % len(ROW_ICONS)]]
        parts.append(
            f'<g transform="translate(16 {y - 8})" fill="none" stroke="{MUTED}" '
            f'stroke-width="1.1" stroke-linejoin="round" stroke-linecap="round" '
            f'color="{MUTED}">{icon}</g>'
        )
        parts.append(
            f'<text x="32" y="{y}" font-family="{MONO}" font-size="8.5" fill="{MUTED}">'
            f'{escape(label)}:</text>'
            f'<text x="200" y="{y}" text-anchor="end" font-family="{MONO}" font-size="8.5" '
            f'fill="{TEXT}">{escape(value)}</text>'
        )
    parts.append(_ring(300, 70, 37, 8, 0.1 + min(0.5, contributions / 1500)))
    parts.append(
        f'<text x="300" y="76" text-anchor="middle" font-family="{MONO}" font-size="17" '
        f'font-weight="700" fill="{TEXT}">{escape(rank)}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def streak_card_svg(
    total: str,
    total_range: str,
    current: str,
    current_range: str,
    longest: str,
    longest_range: str,
) -> str:
    """Total contributions, current streak (with its ring) and longest streak, in three boxes."""
    width, height = 350, 140
    centres = (58.3, 175.0, 291.7)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">',
        f'<rect x="0.75" y="0.75" width="{width - 1.5}" height="{height - 1.5}" rx="8" '
        f'fill="{BG}" stroke="{BORDER}" stroke-width="1.5"/>',
    ]
    for x in (width / 3, width * 2 / 3):
        parts.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="12" y2="{height - 12}" stroke="{GRID}"/>')
    parts.append(
        f'<text x="{centres[0]}" y="58" text-anchor="middle" font-family="{MONO}" '
        f'font-size="20" font-weight="700" fill="{TEXT}">{escape(total)}</text>'
        f'<text x="{centres[0]}" y="80" text-anchor="middle" font-family="{MONO}" '
        f'font-size="9" fill="{TEXT}">Total Contributions</text>'
        f'<text x="{centres[0]}" y="96" text-anchor="middle" font-family="{MONO}" '
        f'font-size="8" fill="{FAINT}">{escape(total_range)}</text>'
    )
    parts.append(_ring(centres[1], 48, 21, 5, 0.7))
    parts.append(
        f'<path transform="translate({centres[1]} 24)" d="M0,-6.5 C3.8,-2.8 4.4,1.4 0,4.4 '
        f'C-4.4,1.4 -3.8,-2.8 0,-6.5Z" fill="{TEXT}" stroke="{BG}" stroke-width="1.3"/>'
    )
    parts.append(
        f'<text x="{centres[1]}" y="52.5" text-anchor="middle" font-family="{MONO}" '
        f'font-size="12" font-weight="700" fill="{TEXT}">{escape(current)}</text>'
        f'<text x="{centres[1]}" y="84" text-anchor="middle" font-family="{MONO}" '
        f'font-size="9" fill="{TEXT}">Current Streak</text>'
        f'<text x="{centres[1]}" y="100" text-anchor="middle" font-family="{MONO}" '
        f'font-size="8" fill="{FAINT}">{escape(current_range)}</text>'
    )
    parts.append(
        f'<text x="{centres[2]}" y="58" text-anchor="middle" font-family="{MONO}" '
        f'font-size="20" font-weight="700" fill="{TEXT}">{escape(longest)}</text>'
        f'<text x="{centres[2]}" y="80" text-anchor="middle" font-family="{MONO}" '
        f'font-size="9" fill="{TEXT}">Longest Streak</text>'
        f'<text x="{centres[2]}" y="96" text-anchor="middle" font-family="{MONO}" '
        f'font-size="8" fill="{FAINT}">{escape(longest_range)}</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def heatmap_svg(days: list[tuple[date, int]]) -> str:
    """A year of contribution days as a grey heat strip, one column per week."""
    cell, gap = 9, 3
    pitch = cell + gap
    columns = (len(days) + 6) // 7 if days else 1
    width = 712
    height = 8 + 7 * pitch + 22
    left = (width - (columns * pitch - gap)) / 2
    levels = ((0, "#151515"), (2, "#3a3a3a"), (4, "#5f5f5f"), (7, "#8f8f8f"), (10**9, "#d0d0d0"))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">',
    ]
    if days:
        first = days[0][0]
        for index, (day, count) in enumerate(days):
            column = (index + first.weekday()) // 7
            row = (index + first.weekday()) % 7
            colour = next(shade for ceiling, shade in levels if count <= ceiling)
            parts.append(
                f'<rect x="{left + column * pitch:.1f}" y="{8 + row * pitch:.1f}" width="{cell}" '
                f'height="{cell}" rx="2" fill="{colour}"/>'
            )
    legend_y = 8 + 7 * pitch + 6
    parts.append(
        f'<text x="{left:.1f}" y="{legend_y + 7}" font-family="{MONO}" font-size="8" '
        f'fill="{FAINT}">Less</text>'
    )
    for index, (_, shade) in enumerate(levels):
        parts.append(
            f'<rect x="{left + 26 + index * pitch:.1f}" y="{legend_y}" width="{cell}" '
            f'height="{cell}" rx="2" fill="{shade}"/>'
        )
    parts.append(
        f'<text x="{left + 26 + len(levels) * pitch + 4:.1f}" y="{legend_y + 7}" '
        f'font-family="{MONO}" font-size="8" fill="{FAINT}">More</text>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def typing_svg(lines: list[str]) -> str:
    """One line at a time: it types in, holds, fades, then the next one starts."""
    width, height = 620, 44
    char_width = 9.6
    slot = 4.0
    cycle = slot * max(1, len(lines))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}">',
        f'<rect width="{width}" height="{height}" fill="{BG}"/>',
    ]
    for index, line in enumerate(lines):
        clip_id = f"clip{index}"
        text_width = min(width - 60.0, max(1.0, len(line) * char_width))
        left = (width - text_width) / 2
        begin = index * slot
        parts.append(
            f'<clipPath id="{clip_id}"><rect x="{left:.1f}" y="0" '
            f'width="{text_width if index == 0 else 0:.1f}" height="{height}">'
            f'<animate attributeName="width" values="0;{text_width:.1f};{text_width:.1f};0" '
            f'keyTimes="0;0.1;0.32;0.33" begin="{begin:.1f}s" dur="{cycle:.1f}s" '
            f'repeatCount="indefinite"/></rect></clipPath>'
        )
        parts.append(
            f'<g clip-path="url(#{clip_id})" opacity="{1 if index == 0 else 0}">'
            f'<animate attributeName="opacity" values="0;1;1;0;0" '
            f'keyTimes="0;0.01;0.3;0.33;1" begin="{begin:.1f}s" dur="{cycle:.1f}s" '
            f'repeatCount="indefinite"/>'
            f'<text x="{left:.1f}" y="28" font-family="Fira Code,Consolas,{MONO}" '
            f'font-size="16" fill="{BORDER}">{escape(line)}</text>'
            f'<rect x="{left + text_width + 5:.1f}" y="11" width="9" height="21" fill="{TEXT}">'
            f'<animate attributeName="opacity" values="0.95;0.95;0;0" keyTimes="0;0.5;0.51;1" '
            f'dur="1s" repeatCount="indefinite"/></rect></g>'
        )
    parts.append("</svg>")
    return "\n".join(parts)


def click_me_svg() -> str:
    """The greyscale button that opens the black-hole page."""
    width, height = 260, 56
    return "\n".join(
        [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}">',
            f'<rect x="1.5" y="1.5" width="{width - 3}" height="{height - 3}" rx="27" '
            f'fill="{BG}" stroke="{BORDER}" stroke-width="1.5"/>',
            f'<circle cx="46" cy="28" r="11" fill="none" stroke="{BORDER}" stroke-width="1.4"/>',
            f'<circle cx="46" cy="28" r="6" fill="{BG}" stroke="{MUTED}" stroke-width="1"/>',
            f'<ellipse cx="46" cy="28" rx="19" ry="5" fill="none" stroke="{MUTED}" '
            'stroke-width="1" opacity="0.85"/>',
            f'<text x="82" y="35" font-family="Courier New,monospace" font-size="17" '
            f'letter-spacing="3" fill="{TEXT}">CLICK ME</text>',
            "</svg>",
        ]
    )


# ------------------------------------------------------------------ text blocks


def pr_rows(pulls: list[dict], limit: int = PR_LIMIT) -> str:
    rows = [
        "| Project | What I changed | PR |",
        "|---|---|---|",
    ]
    for pull in pulls[:limit]:
        owner, name = pull["repository_url"].rsplit("/", 2)[-2:]
        title = pull["title"].replace("|", "\\|").strip()
        rows.append(
            f"| [{name}](https://github.com/{owner}/{name}) | {title} | "
            f"[#{pull['number']}]({pull['html_url']}) |"
        )
    return "\n".join(rows)


def pr_table_html(pulls: list[dict], limit: int = PR_LIMIT) -> str:
    rows = []
    for pull in pulls[:limit]:
        owner, name = pull["repository_url"].rsplit("/", 2)[-2:]
        rows.append(
            "<tr>"
            f'<td><a href="https://github.com/{owner}/{name}">{escape(name)}</a></td>'
            f"<td>{escape(pull['title'].strip())}</td>"
            f'<td><a href="{pull["html_url"]}">#{pull["number"]}</a></td>'
            "</tr>"
        )
    head = (
        '<table class="prs"><thead><tr><th>Project</th><th>What I changed</th>'
        "<th>PR</th></tr></thead><tbody>"
    )
    return head + "".join(rows) + "</tbody></table>"


def project_rows(repos: list[dict], limit: int = PROJECT_LIMIT) -> str:
    lines = []
    for repo in repos:
        if repo["name"].lower() == LOGIN.lower() or repo.get("isArchived"):
            continue
        language = (repo.get("primaryLanguage") or {}).get("name")
        suffix = f" ({language})" if language else ""
        description = (repo.get("description") or "").strip()
        line = f"- **[{repo['name']}]({repo['url']})**{suffix}"
        if description:
            line += f" - {description}"
        lines.append(line)
        if len(lines) == limit:
            break
    return "\n".join(lines)


def project_html(repos: list[dict], limit: int = PROJECT_LIMIT) -> str:
    items = []
    for repo in repos:
        if repo["name"].lower() == LOGIN.lower() or repo.get("isArchived"):
            continue
        language = (repo.get("primaryLanguage") or {}).get("name")
        description = (repo.get("description") or "").strip()
        meta = f'<span class="meta">{escape(language)}</span>' if language else ""
        note = f'<span class="note">{escape(description)}</span>' if description else ""
        items.append(
            f'<li><a href="{repo["url"]}">{escape(repo["name"])}</a>{meta}{note}</li>'
        )
        if len(items) == limit:
            break
    return '<ul class="projects">' + "".join(items) + "</ul>"


def replace_block(text: str, name: str, body: str) -> str:
    start = f"<!-- {name}:start -->"
    end = f"<!-- {name}:end -->"
    if start not in text or end not in text:
        raise SystemExit(f"missing the {name} markers")
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    return f"{head}{start}\n{body}\n{end}{tail}"


def write_if_changed(path: Path, content: str) -> bool:
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


# --------------------------------------------------------------------------- main


def main() -> int:
    profile = fetch_profile()
    pulls = fetch_merged_pulls()
    days = daily_counts(profile)

    repos = profile["repositories"]["nodes"]
    stars = sum(int(repo["stargazerCount"]) for repo in repos)
    followers = int(profile["followers"]["totalCount"])
    contributions = int(
        profile["contributionsCollection"]["contributionCalendar"]["totalContributions"]
    )
    (current, current_start, current_end), (longest, longest_start, longest_end) = streak_windows(days)
    extras = fetch_extras()
    merged = len(pulls)
    first_day = days[0][0] if days else datetime.now(timezone.utc).date()

    images = {
        "assets/activity.svg": activity_svg(days),
        "assets/stats.svg": stat_card(
            "GitHub stats",
            [
                ("Repositories", str(profile["repositories"]["totalCount"])),
                ("Stars", str(stars)),
                ("Followers", str(followers)),
                ("Contributions (12 mo)", str(contributions)),
            ],
        ),
        "assets/streak.svg": stat_card(
            "Contribution streak",
            [
                ("Current streak", f"{current} days"),
                ("Longest streak", f"{longest} days"),
                ("Merged pull requests", str(merged)),
            ],
        ),
        "assets/stats-card.svg": stats_card_svg(
            [
                ("Total Stars Earned", str(stars)),
                (f"Total Commits ({datetime.now(timezone.utc).year})", str(extras.get("commits", 0))),
                ("Total PRs", str(merged)),
                ("Total Issues", str(extras.get("issues", 0))),
                ("Contributed to (last year)", str(extras.get("contributedTo", 0))),
            ],
            rank_letter(contributions),
            contributions,
        ),
        "assets/streak-card.svg": streak_card_svg(
            str(contributions),
            f"{first_day:%b} {first_day.day}, {first_day.year} - Present",
            str(current),
            f"{current_start:%b} {current_start.day} - {current_end:%b} {current_end.day}",
            str(longest),
            f"{longest_start:%b} {longest_start.day} - {longest_end:%b} {longest_end.day}",
        ),
        "assets/heatmap.svg": heatmap_svg(days),
        "assets/typing.svg": typing_svg(
            [
                "Full-stack apps in JavaScript & Python",
                f"{merged} open-source PRs merged",
                "500+ DSA problems solved",
            ]
        ),
        "assets/click-me.svg": click_me_svg(),
    }
    if not extras:
        # keep the card the page already has rather than publishing zeros
        images.pop("assets/stats-card.svg", None)

    changed = []
    for relative, content in images.items():
        if write_if_changed(ROOT / relative, content):
            changed.append(relative)

    readme_path = ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    readme = replace_block(
        readme, "typing", '<img src="assets/typing.svg" width="620" alt="intro" />'
    )
    readme = replace_block(readme, "pr-count", f"{merged} open-source PRs merged")
    readme = replace_block(readme, "pr-table", pr_rows(pulls))
    readme = replace_block(
        readme,
        "stats",
        '<img height="165" src="assets/stats.svg" alt="GitHub stats" />\n'
        '<img height="165" src="assets/streak.svg" alt="contribution streak" />',
    )
    readme = replace_block(readme, "projects", project_rows(repos))
    if write_if_changed(readme_path, readme):
        changed.append("README.md")

    site_path = ROOT / "docs/index.html"
    if site_path.exists():
        site = site_path.read_text(encoding="utf-8")
        site = replace_block(
            site, "pr-count", f"{merged} open-source PRs merged"
        )
        site = replace_block(site, "pr-table", pr_table_html(pulls))
        site = replace_block(site, "projects", project_html(repos))
        if write_if_changed(site_path, site):
            changed.append("docs/index.html")

    for source in sorted((ROOT / "assets").glob("*.svg")):
        target = ROOT / "docs/assets" / source.name
        if not target.exists() or target.read_text(encoding="utf-8") != source.read_text(
            encoding="utf-8"
        ):
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            changed.append(f"docs/assets/{source.name}")

    print("updated: " + (", ".join(changed) if changed else "nothing changed"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
