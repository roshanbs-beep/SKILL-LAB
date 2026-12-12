from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.config import Settings
from backend.app.llm import analyze_with_llm
from backend.app.preprocess import preprocess_logs
from backend.app.validation import validate_analysis

SAMPLES_DIR = ROOT / "sample_logs"
RESULTS_MD = ROOT / "results.md"
REPORT_JSON = SAMPLES_DIR / "evaluation_report.json"


def _matches_keywords(text: str, keywords: list[str]) -> bool:
    lower = text.lower()
    hits = sum(1 for kw in keywords if kw.lower() in lower)
    return hits >= 2


def run_evaluation(live: bool = False, write_files: bool = True) -> dict:
    gt = json.loads((SAMPLES_DIR / "ground_truth.json").read_text(encoding="utf-8"))
    incidents = gt["incidents"]
    settings = Settings.from_env()

    has_key = bool(
        settings.anthropic_api_key
        if settings.llm_provider == "anthropic"
        else settings.gemini_api_key
    )
    live_executed = bool(live and has_key)

    rows: list[dict] = []
    reductions: list[float] = []
    top1_hits = 0
    top3_hits = 0
    signal_survived = 0

    for item in incidents:
        raw_logs = (SAMPLES_DIR / item["file"]).read_text(encoding="utf-8")
        prep = preprocess_logs(raw_logs, top_n=15)
        condensed_json = prep.condensed.model_dump_json()
        reductions.append(prep.stats.reduction_pct)
        survived = _matches_keywords(condensed_json, item["keywords"])
        if survived:
            signal_survived += 1

        row = {
            "id": item["id"],
            "title": item["title"],
            "planted_cause": item["root_cause_label"],
            "predicted_top_cause": "Not run (no API key)" if not live_executed else "",
            "correct_top1": None,
            "in_top3": None,
            "signal_survived_compression": survived,
            "raw_tokens": prep.stats.raw_tokens,
            "condensed_tokens": prep.stats.condensed_tokens,
            "reduction_pct": prep.stats.reduction_pct,
            "latency_ms": prep.stats.processing_ms,
            "validation_status": None,
            "miss_reason": None,
        }

        if live_executed:
            started = time.perf_counter()
            try:
                out = analyze_with_llm(condensed_json, settings)
                latency_ms = int((time.perf_counter() - started) * 1000)
                val = validate_analysis(out, prep.condensed)
                top1 = out.root_causes[0].hypothesis if out.root_causes else ""
                top3_text = " ".join(
                    f"{c.hypothesis} {' '.join(c.evidence)}" for c in out.root_causes[:3]
                )
                is_top1 = _matches_keywords(top1, item["keywords"])
                is_top3 = _matches_keywords(top3_text, item["keywords"])
                if is_top1:
                    top1_hits += 1
                if is_top3:
                    top3_hits += 1
                row.update(
                    {
                        "predicted_top_cause": top1,
                        "correct_top1": is_top1,
                        "in_top3": is_top3,
                        "latency_ms": latency_ms,
                        "validation_status": val.status,
                        "miss_reason": None if is_top1 else "Top-1 hypothesis missed planted keywords",
                    }
                )
            except Exception as exc:
                row["predicted_top_cause"] = f"Error: {exc}"
                row["correct_top1"] = False
                row["in_top3"] = False
                row["miss_reason"] = str(exc)

        rows.append(row)

    mean_reduction = round(sum(reductions) / len(reductions), 1) if reductions else 0.0
    z_total = len(incidents)
    report = {
        "live_evaluated": live_executed,
        "provider": settings.llm_provider if live_executed else None,
        "model": settings.model_name if live_executed else None,
        "note": (
            "Live LLM evaluation completed."
            if live_executed
            else "Live LLM evaluation was not run (no API key configured or --live not passed). Compression X% and signal survival are measured from real logs; Y is null until evaluated with an API key."
        ),
        "x_mean_reduction_pct": mean_reduction,
        "y_top1_correct": top1_hits if live_executed else None,
        "top3_correct": top3_hits if live_executed else None,
        "z_total_incidents": z_total,
        "signal_survived_count": signal_survived,
        "incidents": rows,
    }

    if write_files:
        REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
        RESULTS_MD.write_text(_render_markdown(report), encoding="utf-8")

    return report


def _render_markdown(report: dict) -> str:
    lines = [
        "# LogLens Evaluation Results",
        "",
        f"- **Status**: {report['note']}",
        f"- **Mean Token Reduction (X)**: {report['x_mean_reduction_pct']}%",
        f"- **Signal Survived Compression**: {report['signal_survived_count']} / {report['z_total_incidents']}",
        f"- **Correct Top-1 Root Cause (Y / Z)**: {report['y_top1_correct'] if report['live_evaluated'] else 'Not run'} / {report['z_total_incidents']}",
        f"- **Top-3 Root Cause Accuracy**: {report['top3_correct'] if report['live_evaluated'] else 'Not run'} / {report['z_total_incidents']}",
        "",
        "| Incident | Planted Cause | Predicted Top Cause | Top-1 | Top-3 | Raw Tokens | Condensed Tokens | Reduction % | Latency (ms) |",
        "| :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: |",
    ]
    for r in report["incidents"]:
        t1 = "N/A" if r["correct_top1"] is None else ("Yes" if r["correct_top1"] else "No")
        t3 = "N/A" if r["in_top3"] is None else ("Yes" if r["in_top3"] else "No")
        lines.append(
            f"| {r['id']} | {r['planted_cause']} | {r['predicted_top_cause']} | {t1} | {t3} | {r['raw_tokens']} | {r['condensed_tokens']} | {r['reduction_pct']}% | {r['latency_ms']} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    res = run_evaluation(live=args.live, write_files=True)
    print(json.dumps({k: v for k, v in res.items() if k != "incidents"}, indent=2))
