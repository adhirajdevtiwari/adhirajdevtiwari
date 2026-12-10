#!/usr/bin/env python3
"""Rebuild the generated parts of the profile README and the Pages site.

Everything here is derived from the GitHub API, so the profile page stays
current with no manual edits. It refreshes:

  assets/activity.svg   last 30 days of contributions as a line chart
  assets/stats.svg      repositories, stars, followers, contributions
  assets/streak.svg     current and longest contribution streak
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
    current, longest = streaks(days)
    merged = len(pulls)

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
        "assets/typing.svg": typing_svg(
            [
                "Full-stack apps in JavaScript & Python",
                f"{merged} open-source PRs merged",
                "500+ DSA problems solved",
            ]
        ),
        "assets/click-me.svg": click_me_svg(),
    }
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
