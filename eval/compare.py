"""Builds a side-by-side comparison table across all model evaluation reports."""

import json
from pathlib import Path
from typing import Any

from eval.report import REPORTS_DIR, pct


def load_reports(reports_dir: Path = REPORTS_DIR) -> list[dict[str, Any]]:
    """Load all JSON reports, newest first, keeping the latest report per (model, mode)."""
    if not reports_dir.exists():
        return []
    raw: list[dict[str, Any]] = []
    for path in sorted(reports_dir.glob("*.json"), reverse=True):
        try:
            data = json.loads(path.read_text())
            data["_filename"] = path.name
            raw.append(data)
        except (OSError, json.JSONDecodeError):
            continue
    raw.sort(key=lambda r: r.get("timestamp", ""), reverse=True)

    seen: set[tuple[str, str]] = set()
    latest: list[dict[str, Any]] = []
    for item in raw:
        key = (str(item.get("model", "")), str(item.get("mode", "")))
        if key not in seen:
            seen.add(key)
            latest.append(item)
    return latest


def render_comparison(reports: list[dict[str, Any]]) -> str:
    if not reports:
        return "# Model Comparison\n\nNo evaluation reports found yet. Run `make eval-offline`.\n"

    lines = [
        "# Model Comparison",
        "",
        "| Model | Provider | Mode | Runs | Category | Service | Mentions | Action | Change "
        "| Avg Time | Avg Tokens | Avg Cost |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        agg = r["aggregate"]
        lines.append(
            f"| `{r['model']}` | `{r['provider']}` | `{r['mode']}` | {agg['total_runs']} "
            f"| {pct(agg['category_accuracy'])} | {pct(agg['service_accuracy'])} "
            f"| {pct(agg['must_mention_coverage'])} | {pct(agg['action_accuracy'])} "
            f"| {pct(agg['change_correlation_accuracy'])} | {agg['avg_time_seconds']:.1f}s "
            f"| {agg['avg_tokens']} | ${agg['avg_cost_usd']:.4f} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    reports = load_reports()
    markdown = render_comparison(reports)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORTS_DIR / "comparison.md"
    out.write_text(markdown)
    print(markdown)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
