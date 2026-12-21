#!/usr/bin/env python3
"""Draws assets/ai-usage.svg from every machines/<name>.json on the usage-data branch.

Usage: generate_ai_usage.py <folder holding machines/>

Costs are API-equivalent: tokens priced at public list prices from LiteLLM's rate
table, not what was paid. A model with no known price adds tokens but $0.
"""
import json
import sys
import urllib.request
from datetime import date, timedelta
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from svg_style import FONT, font_face_css

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "profile.json"
OUT = ROOT / "assets" / "ai-usage.svg"
RATES_URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"

W, H = 880, 400
WEEKS = 26
TOP_MODELS = 5
TOOL_LABELS = {"claude": "Claude", "codex": "Codex", "grok": "Grok"}


def load_days(folder):
    # Machines are added together: same day, same tool/model rows are summed.
    days = {}
    for path in sorted((Path(folder) / "machines").glob("*.json")):
        doc = json.loads(path.read_text())
        for day, models in doc["days"].items():
            for key, values in models.items():
                tool, model = key.split("/", 1)
                if tool == "claude-proxy":
                    tool = "claude"
                if "grok" in model.lower():
                    tool = "grok"
                key = f"{tool}/{model}"
                row = days.setdefault(day, {}).setdefault(key, [0] * len(values))
                for i, v in enumerate(values):
                    row[i] += v
    return days


def load_rates():
    req = urllib.request.Request(RATES_URL, headers={"User-Agent": "profile-ai-usage-card"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def cost(rates, model, values):
    entry = next((rates[k] for k in (model, f"anthropic/{model}", f"openai/{model}") if k in rates), None)
    if not entry:
        return 0.0
    inp = entry.get("input_cost_per_token") or 0
    write = entry.get("cache_creation_input_token_cost") or inp
    prices = [
        inp,
        entry.get("output_cost_per_token") or 0,
        entry.get("cache_read_input_token_cost") or inp,
        write,
        entry.get("cache_creation_input_token_cost_above_1hr") or write,
    ]
    return sum(n * p for n, p in zip(values, prices))


def fmt_tokens(n):
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= size:
            return f"{n / size:.1f}{unit}"
    return str(int(n))


def fmt_cost(c):
    return f"${c:,.0f}" if c >= 100 else f"${c:,.2f}"


def text(x, y, content, size, fill, anchor="start", weight=400):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}">{escape(content)}</text>')


def summarise(days, rates):
    tools, models, weeks = {}, {}, {}
    total_tokens = total_cost = 0
    for day, rows in days.items():
        monday = date.fromisoformat(day) - timedelta(days=date.fromisoformat(day).weekday())
        for key, values in rows.items():
            tool, model = key.split("/", 1)
            n, c = sum(values), cost(rates, model, values)
            total_tokens += n
            total_cost += c
            tools[tool] = tools.get(tool, 0) + n
            models[model] = models.get(model, 0) + n
            weeks[monday] = weeks.get(monday, 0) + n
    return total_tokens, total_cost, tools, models, weeks


def render(days, rates, c, today):
    total_tokens, total_cost, tools, models, weeks = summarise(days, rates)
    first = date.fromisoformat(min(days))
    active = sum(1 for rows in days.values() if sum(map(sum, rows.values())) > 0)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="AI usage since {first:%d %b %Y}: {fmt_tokens(total_tokens)} tokens, '
        f'{fmt_cost(total_cost)} API-equivalent, {active} active days">',
        f'<style>{font_face_css()}</style>',
        f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" fill="{c["background"]}" stroke="{c["border"]}"/>',
        text(24, 38, f"AI Usage - Since {first:%d %b %Y}", 15, c["prompt"], weight=600),
    ]

    stats = [(fmt_tokens(total_tokens), "Tokens"), (fmt_cost(total_cost), "API-equivalent"), (str(active), "Active days")]
    for i, (value, label) in enumerate(stats):
        x = 24 + i * 170
        parts.append(text(x, 86, value, 28, c["accent"], weight=700))
        parts.append(text(x, 106, label, 12, c["text_secondary"]))

    # Weekly bars, oldest left; the unfinished current week is faded.
    this_monday = today - timedelta(days=today.weekday())
    span = [this_monday - timedelta(weeks=WEEKS - 1 - i) for i in range(WEEKS)]
    x0, base, cw, ch = 24, H - 40, 500, H - 200
    peak = max([weeks.get(w, 0) for w in span] + [1])
    slot = cw / WEEKS
    parts.append(text(x0, 146, "Tokens per week", 12, c["text_secondary"]))
    parts.append(f'<line x1="{x0}" y1="{base + 0.5}" x2="{x0 + cw}" y2="{base + 0.5}" stroke="{c["border"]}"/>')
    for i, monday in enumerate(span):
        n = weeks.get(monday, 0)
        if not n:
            continue
        h = max(2, ch * n / peak)
        opacity = ' opacity="0.45"' if monday == this_monday else ""
        parts.append(f'<rect x="{x0 + i * slot + 2:.1f}" y="{base - h:.1f}" width="{slot - 4:.1f}" height="{h:.1f}" '
                     f'fill="{c["accent"]}"{opacity}><title>week of {monday:%d %b}: {fmt_tokens(n)}</title></rect>')
    parts.append(text(x0, base + 20, f"{span[0]:%d %b}", 11, c["text_secondary"]))
    parts.append(text(x0 + cw, base + 20, "This week", 11, c["text_secondary"], "end"))

    # Right column: tool split, then top models.
    rx, rr = 570, W - 24
    parts.append(text(rx, 146, "Tools", 12, c["text_secondary"]))
    y = 170
    for tool, n in sorted(tools.items(), key=lambda kv: -kv[1])[:3]:
        share = n / total_tokens if total_tokens else 0
        parts.append(text(rx, y, TOOL_LABELS.get(tool, tool), 13, c["text_primary"], weight=600))
        parts.append(text(rr, y, f"{share * 100:.0f}%", 13, c["accent"], "end", 600))
        parts.append(f'<rect x="{rx}" y="{y + 6}" width="{rr - rx}" height="4" fill="{c["window_chrome"]}"/>')
        parts.append(f'<rect x="{rx}" y="{y + 6}" width="{(rr - rx) * share:.1f}" height="4" fill="{c["prompt"]}"/>')
        y += 30
    y += 6
    parts.append(text(rx, y, "Top models", 12, c["text_secondary"]))
    for model, n in sorted(models.items(), key=lambda kv: -kv[1])[:TOP_MODELS]:
        y += 22
        parts.append(text(rx, y, model[:26], 13, c["text_primary"]))
        parts.append(text(rr, y, fmt_tokens(n), 13, c["accent"], "end", 600))

    parts.append(text(W - 24, 38, f"Updated {today:%d %b %Y}", 11, c["text_secondary"], "end"))
    parts.append("</svg>\n")
    return "\n".join(parts)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    days = load_days(sys.argv[1])
    if not days:
        print("no usage data yet, keeping the old card")
        return
    cfg = json.loads(CONFIG_PATH.read_text())
    OUT.write_text(render(days, load_rates(), cfg["colors"], date.today()), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
