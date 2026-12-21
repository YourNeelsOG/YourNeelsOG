#!/usr/bin/env python3
"""Collects this computer's daily AI token usage and uploads it to the profile repo.

Run once a day on every computer you use AI on, each with its own --machine name.
It reads Claude, Grok and Codex logs, keeps only day, tool, model and token counts,
and stores them as machines/<name>.json on the usage-data branch. The daily profile
workflow adds all machines together and draws assets/ai-usage.svg.

Stdlib only. Works on Linux, macOS and Windows.

Token: AI_USAGE_TOKEN env var (a fine-grained PAT with Contents: read and write on
the profile repo only), else `gh auth token`.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

REPO = "YourNeelsOG/YourNeelsOG"
BRANCH = "usage-data"
HOME = Path.home()
CLAUDE_DIRS = [HOME / ".claude", HOME / ".claude-proxy"]
CODEX_DIRS = [HOME / ".codex" / "sessions", HOME / ".codex" / "archived_sessions"]
GROK_DIR = HOME / ".grok" / "sessions"
CURSOR_CACHE_DIR = HOME / ".t3" / "userdata"

# Token fields stored per row, in this order.
FIELDS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h")
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SKIP_MODELS = {"<synthetic>", "synthetic"}


def safe(name):
    # Only plain model names leave the machine; anything else becomes "other".
    return name if isinstance(name, str) and SAFE_NAME.match(name) else "other"


def local_day(iso_ts):
    ts = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    return ts.astimezone().date().isoformat()


def recent_files(roots, since):
    for root in roots:
        if not root.is_dir():
            continue
        for path in root.rglob("*.jsonl"):
            try:
                if path.stat().st_mtime >= since:
                    yield path
            except OSError:
                continue


def add(rows, day, tool, model, values):
    key = f"{tool}/{safe(model)}"
    row = rows.setdefault(day, {}).setdefault(key, [0] * len(FIELDS))
    for i, v in enumerate(values):
        row[i] += max(0, int(v or 0))


def tool_for(model, default):
    return "grok" if isinstance(model, str) and "grok" in model.lower() else default


def normalize(days):
    # Fold older split rows into the public tool names.
    out = {}
    for day, models in (days or {}).items():
        for key, values in models.items():
            tool, model = key.split("/", 1)
            if tool == "claude-proxy":
                tool = "claude"
            add(out, day, tool_for(model, tool), model, values)
    return out


def claude_rows(rows, since):
    # A reply is written several times while it streams: keep the largest copy per message id.
    # Extra local Claude installs count as Claude, except Grok model rows.
    for folder in CLAUDE_DIRS:
        replies = {}
        for path in recent_files([folder / "projects"], since):
            try:
                lines = path.open(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            with lines:
                for line in lines:
                    if '"usage"' not in line:
                        continue
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    msg = entry.get("message")
                    if entry.get("type") != "assistant" or not isinstance(msg, dict):
                        continue
                    usage, model = msg.get("usage"), msg.get("model")
                    key = msg.get("id") or entry.get("requestId")
                    if not isinstance(usage, dict) or not key or model in SKIP_MODELS or not entry.get("timestamp"):
                        continue
                    split = usage.get("cache_creation") or {}
                    write_1h = split.get("ephemeral_1h_input_tokens") or 0
                    write_all = usage.get("cache_creation_input_tokens") or 0
                    values = [
                        usage.get("input_tokens") or 0,
                        usage.get("output_tokens") or 0,
                        usage.get("cache_read_input_tokens") or 0,
                        max(0, write_all - write_1h),
                        write_1h,
                    ]
                    held = replies.get(key)
                    if held:
                        held[2] = [max(a, b) for a, b in zip(held[2], values)]
                    else:
                        replies[key] = [local_day(entry["timestamp"]), model, values]
        for day, model, values in replies.values():
            add(rows, day, tool_for(model, "claude"), model, values)


def claude_stats_rows():
    """Daily totals from Claude Code's stats-cache.json, which outlive deleted transcripts.

    Each day gives one total per model; it is split into token types in the same
    proportions as that model's lifetime breakdown, so it can be priced.
    Extra local Claude installs use the same file under their own folder when it exists.
    """
    rows = {}
    for folder in CLAUDE_DIRS:
        try:
            stats = json.loads((folder / "stats-cache.json").read_text())
        except (OSError, ValueError):
            continue
        mix = {}
        for model, u in (stats.get("modelUsage") or {}).items():
            parts = [u.get("inputTokens", 0), u.get("outputTokens", 0), u.get("cacheReadInputTokens", 0),
                     u.get("cacheCreationInputTokens", 0), 0]
            total = sum(parts)
            if total > 0:
                mix[model] = [p / total for p in parts]
        for entry in stats.get("dailyModelTokens") or []:
            for model, tokens in (entry.get("tokensByModel") or {}).items():
                if model in SKIP_MODELS or not isinstance(tokens, int) or tokens <= 0:
                    continue
                shares = mix.get(model, [0, 0, 0, 1, 0])
                add(rows, entry["date"], tool_for(model, "claude"), model, [round(tokens * s) for s in shares])
    return rows


def codex_rows(rows, since):
    for path in recent_files(CODEX_DIRS, since):
        model, prev = "unknown", None
        try:
            lines = path.open(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        with lines:
            for line in lines:
                if '"turn_context"' not in line and '"token_count"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                payload = entry.get("payload") or {}
                if entry.get("type") == "turn_context":
                    model = payload.get("model") or model
                    continue
                info = payload.get("info") if payload.get("type") == "token_count" else None
                total = (info or {}).get("total_token_usage")
                if not total or not entry.get("timestamp"):
                    continue
                # Codex repeats the running total; count only what it grew by.
                if prev is None or total.get("total_tokens", 0) < prev.get("total_tokens", 0):
                    delta = info.get("last_token_usage") or total
                else:
                    delta = {k: total.get(k, 0) - prev.get(k, 0) for k in total}
                prev = total
                if delta.get("total_tokens", 0) <= 0:
                    continue
                cached = delta.get("cached_input_tokens", 0)
                add(rows, local_day(entry["timestamp"]), "codex", model, [
                    delta.get("input_tokens", 0) - cached,
                    delta.get("output_tokens", 0),
                    cached,
                    delta.get("cache_write_input_tokens", 0),
                    0,
                ])


def grok_values(usage):
    cached = usage.get("cachedReadTokens") or 0
    return [
        max(0, (usage.get("inputTokens") or 0) - cached),
        usage.get("outputTokens") or 0,
        cached,
        usage.get("cacheCreationTokens") or 0,
        0,
    ]


def grok_rows(rows, since):
    if not GROK_DIR.is_dir():
        return
    for path in GROK_DIR.rglob("usage.json"):
        try:
            if path.stat().st_mtime < since:
                continue
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        turns = doc.get("turns") or []
        if not turns:
            session = doc.get("session") or {}
            ended = doc.get("updatedAt")
            if ended:
                add(rows, local_day(ended), "grok", session.get("primaryModelId") or "unknown", grok_values(session))
            continue
        for turn in turns:
            ended = turn.get("endedAt") or doc.get("updatedAt")
            if not ended:
                continue
            day = local_day(ended)
            models = turn.get("modelUsage") or {}
            if models:
                for model, usage in models.items():
                    add(rows, day, "grok", model, grok_values(usage))
            else:
                add(rows, day, "grok", turn.get("primaryModelId") or "unknown", grok_values(turn))


def cursor_rows(rows, since):
    # Local account cache: [ms, model, ..., input, cache_read, cache_write, output, cost, id]
    files = sorted(CURSOR_CACHE_DIR.glob("usage-cursor-account-cache-v*.json")) if CURSOR_CACHE_DIR.is_dir() else []
    if not files:
        return
    try:
        doc = json.loads(files[-1].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    strings = doc.get("strings") or []
    for account in (doc.get("accounts") or {}).values():
        for rec in account.get("records") or []:
            if not isinstance(rec, list) or len(rec) < 7:
                continue
            ts, model_i = rec[0], rec[1]
            if not isinstance(ts, (int, float)):
                continue
            if since and ts / 1000 < since:
                continue
            model = strings[model_i] if isinstance(model_i, int) and 0 <= model_i < len(strings) else "other"
            if "grok" not in str(model).lower():
                continue
            day = datetime.fromtimestamp(ts / 1000).astimezone().date().isoformat()
            add(rows, day, "grok", model, [rec[3], rec[6], rec[4], rec[5], 0])


def merge(*sources):
    # Logs get deleted over time, so a day never shrinks: keep the larger reading of each row.
    out = {}
    for src in sources:
        for day, models in src.items():
            for key, values in models.items():
                held = out.setdefault(day, {}).get(key)
                if held is None or sum(values) > sum(held):
                    out[day][key] = list(values)
    return {d: dict(sorted(m.items())) for d, m in sorted(out.items())}


def token():
    value = os.environ.get("AI_USAGE_TOKEN") or os.environ.get("GH_TOKEN")
    if value:
        return value
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sys.exit("No token: set AI_USAGE_TOKEN or sign in with `gh auth login`.")


def api(method, path, auth, body=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/{path}",
        data=json.dumps(body).encode() if body else None,
        method=method,
        headers={"Authorization": f"Bearer {auth}", "Accept": "application/vnd.github+json",
                 "User-Agent": "ai-usage-collector"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def read_remote(path, auth):
    try:
        doc = api("GET", f"contents/{path}?ref={BRANCH}", auth)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None, None
        raise
    return json.loads(base64.b64decode(doc["content"])), doc["sha"]


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--machine", required=True, help="short name for this computer, e.g. home or office")
    parser.add_argument("--days", type=int, default=3, help="re-read logs changed in the last N days (default 3)")
    parser.add_argument("--full", action="store_true", help="re-read every log, not only recent ones")
    parser.add_argument("--out", help="write the JSON here instead of uploading (trial run)")
    args = parser.parse_args()
    if not SAFE_NAME.match(args.machine):
        sys.exit("--machine must be a plain name such as home or office")

    path = f"machines/{args.machine}.json"
    auth = None if args.out else token()
    stored, sha = read_remote(path, auth) if auth else (None, None)
    since = 0 if (args.full or stored is None) else time.time() - args.days * 86400

    live = {}
    claude_rows(live, since)
    grok_rows(live, since)
    cursor_rows(live, since)
    codex_rows(live, since)
    days = merge(normalize((stored or {}).get("days", {})), claude_stats_rows(), live)
    doc = {"version": 1, "machine": args.machine, "fields": list(FIELDS), "days": days}
    text = json.dumps(doc, indent=1, sort_keys=True) + "\n"

    if args.out:
        Path(args.out).write_text(text)
        print(f"wrote {args.out}: {len(days)} days")
        return
    if stored is not None and stored.get("days") == days:
        print("no change, nothing uploaded")
        return
    api("PUT", f"contents/{path}", auth, {
        "message": f"usage: {args.machine} {datetime.now().date().isoformat()}",
        "content": base64.b64encode(text.encode()).decode(),
        "branch": BRANCH,
        **({"sha": sha} if sha else {}),
    })
    print(f"uploaded {path}: {len(days)} days")


if __name__ == "__main__":
    main()
