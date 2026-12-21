#!/usr/bin/env python3
"""Draws assets/stats.svg and assets/top-langs.svg from the GitHub GraphQL API.

Replaces the public github-readme-stats cards, which break whenever the shared
instance hits its rate limit. Needs GH_TOKEN. The workflow's GITHUB_TOKEN sees
public data only; set a STATS_TOKEN secret (read-only PAT) to include private repos.
"""
import json
import os
import sys
import urllib.request
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "profile.json"
ASSETS = ROOT / "assets"

QUERY = """
query($login: String!) {
  user(login: $login) {
    pullRequests { totalCount }
    issues { totalCount }
    repositoriesContributedTo(contributionTypes: [COMMIT, PULL_REQUEST, ISSUE, REPOSITORY]) { totalCount }
    contributionsCollection {
      totalCommitContributions
      restrictedContributionsCount
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""

W, H = 440, 190
TOP_LANGS = 6


def fetch(login, token):
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-card-generator",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.load(resp)
    if "errors" in payload:
        raise RuntimeError(f"GitHub API error: {payload['errors']}")
    return payload["data"]["user"]


def frame(title, body, c):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}">
<style>
.t{{font:600 15px 'JetBrains Mono','Fira Code',Consolas,monospace;fill:{c['prompt']}}}
.l{{font:400 13px 'JetBrains Mono','Fira Code',Consolas,monospace;fill:{c['text_secondary']}}}
.v{{font:600 13px 'JetBrains Mono','Fira Code',Consolas,monospace;fill:{c['text_primary']}}}
.n{{font:600 13px 'JetBrains Mono','Fira Code',Consolas,monospace;fill:{c['accent']}}}
</style>
<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="8" fill="{c['background']}" stroke="{c['border']}"/>
<text x="22" y="34" class="t">$ {escape(title)}</text>
{body}
</svg>
"""


def stats_card(user, c):
    contrib = user["contributionsCollection"]
    stars = sum(r["stargazerCount"] for r in user["repositories"]["nodes"])
    rows = [
        ("Stars earned", stars),
        ("Commits (last year)", contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"]),
        ("Pull requests", user["pullRequests"]["totalCount"]),
        ("Issues", user["issues"]["totalCount"]),
        ("Contributed to", user["repositoriesContributedTo"]["totalCount"]),
    ]
    lines = []
    for i, (label, value) in enumerate(rows):
        y = 70 + i * 25
        lines.append(f'<text x="22" y="{y}" class="l">{escape(label)}</text>')
        lines.append(f'<text x="{W - 22}" y="{y}" class="n" text-anchor="end">{value:,}</text>')
    return frame("gh stats", "\n".join(lines), c)


def langs_card(user, c):
    totals = {}
    for repo in user["repositories"]["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or c["text_secondary"]
            size, _ = totals.get(name, (0, color))
            totals[name] = (size + edge["size"], color)
    top = sorted(totals.items(), key=lambda kv: kv[1][0], reverse=True)[:TOP_LANGS]
    total = sum(size for _, (size, _) in top) or 1

    bar_w = W - 44
    parts = ['<clipPath id="bar"><rect x="22" y="56" width="%d" height="10" rx="5"/></clipPath><g clip-path="url(#bar)">' % bar_w]
    x = 22.0
    for _, (size, color) in top:
        w = bar_w * size / total
        parts.append(f'<rect x="{x:.2f}" y="56" width="{w + 0.5:.2f}" height="10" fill="{color}"/>')
        x += w
    parts.append("</g>")

    for i, (name, (size, color)) in enumerate(top):
        col, row = i % 2, i // 2
        lx, ly = 22 + col * (W - 44) // 2, 100 + row * 28
        pct = 100 * size / total
        parts.append(f'<circle cx="{lx + 5}" cy="{ly - 4}" r="5" fill="{color}"/>')
        parts.append(f'<text x="{lx + 16}" y="{ly}" class="v">{escape(name)} <tspan class="l">{pct:.1f}%</tspan></text>')
    return frame("top languages", "\n".join(parts), c)


def main():
    token = os.environ.get("GH_TOKEN")
    if not token:
        print("GH_TOKEN not set, skipping card refresh", file=sys.stderr)
        sys.exit(0)

    cfg = json.loads(CONFIG_PATH.read_text())
    user = fetch(cfg["username"], token)
    colors = cfg["colors"]
    (ASSETS / "stats.svg").write_text(stats_card(user, colors))
    (ASSETS / "top-langs.svg").write_text(langs_card(user, colors))
    print("wrote assets/stats.svg and assets/top-langs.svg")


if __name__ == "__main__":
    main()
