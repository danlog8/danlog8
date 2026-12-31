#!/usr/bin/env python3
"""Generate custom .D-themed GitHub stats & top languages SVGs automatically."""

import argparse
import datetime
import html
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "danlog8")
GRAPHQL_URL = "https://api.github.com/graphql"

VIEWER_QUERY = """
query($from: DateTime!, $to: DateTime!) {
  viewer {
    login
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
            date
          }
        }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      totalCount
      nodes {
        name
        isPrivate
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""

USER_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    login
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            contributionCount
            date
          }
        }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        name
        isPrivate
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
  }
}
"""


def graphql_request(token: str, query: str, variables: dict) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "danlog8-profile-stats",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_profile_data(token: str, username: str) -> dict:
    now = datetime.datetime.now(datetime.timezone.utc)
    start = now - datetime.timedelta(days=365)
    variables = {
        "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    # Try viewer first (captures private repos/contributions when using a PAT)
    try:
        res = graphql_request(token, VIEWER_QUERY, variables)
        if not res.get("errors") and res.get("data", {}).get("viewer"):
            viewer = res["data"]["viewer"]
            if viewer.get("login", "").lower() == username.lower():
                return viewer
    except urllib.error.HTTPError:
        pass

    # Fallback to public user query (works with default GITHUB_TOKEN in Actions)
    variables["login"] = username
    res = graphql_request(token, USER_QUERY, variables)
    if res.get("errors"):
        raise RuntimeError(f"GraphQL errors: {res['errors']}")
    return res["data"]["user"]


def compute_streaks(weeks: list) -> tuple[int, int]:
    days = [
        (d["date"], int(d["contributionCount"]))
        for w in weeks
        for d in w.get("contributionDays", [])
    ]
    days.sort(key=lambda x: x[0])

    longest = 0
    running = 0
    for _, count in days:
        if count > 0:
            running += 1
            if running > longest:
                longest = running
        else:
            running = 0

    # Current streak: count backwards from today (allowing today to be 0 if yesterday > 0)
    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx][1] == 0:
        idx -= 1
    while idx >= 0 and days[idx][1] > 0:
        current += 1
        idx -= 1

    return current, longest


def compute_top_languages(repos: list) -> list[tuple[str, float]]:
    totals: dict[str, int] = {}
    for repo in repos:
        edges = repo.get("languages", {}).get("edges", [])
        for edge in edges:
            name = edge["node"]["name"]
            size = int(edge["size"])
            # Prevent embedded base64 cell outputs in .ipynb from distorting language shares
            if name == "Jupyter Notebook":
                name = "Python (Jupyter)"
                size = min(size, 120_000)
            elif name == "Python":
                name = "Python (Jupyter)"
            elif name == "PLpgSQL":
                name = "PostgreSQL"
            totals[name] = totals.get(name, 0) + size

    grand_total = sum(totals.values())
    if grand_total <= 0:
        return [("TypeScript", 35.0), ("HTML", 25.0), ("CSS", 20.0), ("Python", 20.0)]

    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:6]
    top_sum = sum(v for _, v in ranked)
    return [(name, round((val / top_sum) * 100.0, 1)) for name, val in ranked]


def render_stats_svg(data: dict, updated_str: str) -> str:
    cc = data["contributionsCollection"]
    cal = cc["contributionCalendar"]
    total_contribs = int(cal["totalContributions"])
    commits = int(cc["totalCommitContributions"]) + int(cc.get("restrictedContributionsCount", 0))
    prs = int(cc["totalPullRequestContributions"])
    issues = int(cc["totalIssueContributions"])
    repos = int(data["repositories"]["totalCount"])
    stars = sum(int(r.get("stargazerCount", 0)) for r in data["repositories"]["nodes"])
    curr_streak, max_streak = compute_streaks(cal["weeks"])

    return f"""<svg width="440" height="225" viewBox="0 0 440 225" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="accentTop" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#E27D60" />
      <stop offset="100%" stop-color="#E27D60" stop-opacity="0" />
    </linearGradient>
    <style>
      .eyebrow {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: 2px; fill: #E27D60; }}
      .label {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; font-size: 12px; fill: #999997; }}
      .val {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 15px; font-weight: 700; fill: #EDEDE8; }}
      .big {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; font-size: 32px; font-weight: 700; fill: #EDEDE8; }}
      .meta {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10px; fill: #64676C; }}
    </style>
  </defs>

  <rect x="0.5" y="0.5" width="439" height="224" rx="12" fill="#0C0E10" stroke="#1E2228" />
  <rect x="24" y="0.5" width="110" height="2" rx="1" fill="url(#accentTop)" />

  <circle cx="28" cy="28" r="4" fill="#E27D60" />
  <text x="40" y="32" class="eyebrow">GITHUB ACTIVITY</text>

  <!-- Hero metric: 12-month contributions -->
  <text x="24" y="76" class="big">{total_contribs}</text>
  <text x="24" y="95" class="label">Contributions (last 12m)</text>

  <!-- Streak box on right -->
  <rect x="242" y="46" width="174" height="58" rx="8" fill="#13161A" stroke="#1E2228" />
  <text x="256" y="68" class="label">Current / Best Streak</text>
  <text x="256" y="91" class="val"><tspan fill="#E27D60">{curr_streak}d</tspan><tspan fill="#5E6166">  ·  </tspan>{max_streak}d</text>

  <!-- Divider -->
  <line x1="24" y1="118" x2="416" y2="118" stroke="#1E2228" stroke-width="1" />

  <!-- 4-column compact metrics -->
  <text x="24" y="142" class="label">Commits</text>
  <text x="24" y="164" class="val">{commits}</text>

  <text x="128" y="142" class="label">Pull Requests</text>
  <text x="128" y="164" class="val">{prs}</text>

  <text x="242" y="142" class="label">Repositories</text>
  <text x="242" y="164" class="val">{repos}</text>

  <text x="348" y="142" class="label">Issues / ★</text>
  <text x="348" y="164" class="val">{issues} / {stars}</text>

  <!-- Footer -->
  <line x1="24" y1="184" x2="416" y2="184" stroke="#181B20" stroke-width="1" />
  <text x="24" y="205" class="meta">@{html.escape(data.get('login', USERNAME))}</text>
  <text x="416" y="205" text-anchor="end" class="meta">Auto-updated · {updated_str}</text>
</svg>
"""


def render_languages_svg(langs: list[tuple[str, float]], updated_str: str) -> str:
    rows_svg = []
    start_y = 58
    row_gap = 24
    bar_width = 165

    for idx, (name, pct) in enumerate(langs):
        y = start_y + idx * row_gap
        fill_w = max(4, int(round((pct / 100.0) * bar_width)))
        bar_color = "#E27D60" if idx == 0 else ("#C8765E" if idx == 1 else "#EDEDE8")
        bar_opacity = "1" if idx < 2 else str(round(0.75 - idx * 0.1, 2))
        rows_svg.append(
            f'  <text x="24" y="{y}" class="idx">{idx + 1:02d}</text>\n'
            f'  <text x="46" y="{y}" class="lang">{html.escape(name)}</text>\n'
            f'  <rect x="200" y="{y - 8}" width="{bar_width}" height="6" rx="3" fill="#181C21" />\n'
            f'  <rect x="200" y="{y - 8}" width="{fill_w}" height="6" rx="3" fill="{bar_color}" fill-opacity="{bar_opacity}" />\n'
            f'  <text x="416" y="{y}" text-anchor="end" class="pct">{pct:.1f}%</text>'
        )

    rows_block = "\n".join(rows_svg)

    return f"""<svg width="440" height="225" viewBox="0 0 440 225" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="accentTop" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#E27D60" />
      <stop offset="100%" stop-color="#E27D60" stop-opacity="0" />
    </linearGradient>
    <style>
      .eyebrow {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10.5px; font-weight: 600; letter-spacing: 2px; fill: #E27D60; }}
      .idx {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10.5px; fill: #5E6166; }}
      .lang {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif; font-size: 12.5px; font-weight: 500; fill: #EDEDE8; }}
      .pct {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11.5px; fill: #999997; }}
      .meta {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10px; fill: #64676C; }}
    </style>
  </defs>

  <rect x="0.5" y="0.5" width="439" height="224" rx="12" fill="#0C0E10" stroke="#1E2228" />
  <rect x="24" y="0.5" width="110" height="2" rx="1" fill="url(#accentTop)" />

  <circle cx="28" cy="28" r="4" fill="#E27D60" />
  <text x="40" y="32" class="eyebrow">TOP LANGUAGES</text>

{rows_block}

  <line x1="24" y1="194" x2="416" y2="194" stroke="#181B20" stroke-width="1" />
  <text x="24" y="212" class="meta">Live from GitHub API</text>
  <text x="416" y="212" text-anchor="end" class="meta">{updated_str}</text>
</svg>
"""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", help="Optional local GraphQL JSON file for offline rendering")
    parser.add_argument("--out-dir", default="assets", help="Output directory for generated SVGs")
    args = parser.parse_args()

    if args.input:
        raw_bytes = Path(args.input).read_bytes()
        text = raw_bytes.decode("utf-16") if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")) else raw_bytes.decode("utf-8")
        payload = json.loads(text)
        data = payload["data"].get("viewer") or payload["data"].get("user")
    else:
        token = os.environ.get("METRICS_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            print("Error: METRICS_TOKEN or GITHUB_TOKEN must be set.", file=sys.stderr)
            return 1
        data = fetch_profile_data(token, USERNAME)

    updated_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d UTC")
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    stats_svg = render_stats_svg(data, updated_str)
    langs = compute_top_languages(data["repositories"]["nodes"])
    langs_svg = render_languages_svg(langs, updated_str)

    (out_dir / "stats.svg").write_text(stats_svg, encoding="utf-8")
    (out_dir / "languages.svg").write_text(langs_svg, encoding="utf-8")
    print(f"Generated {out_dir / 'stats.svg'} and {out_dir / 'languages.svg'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
