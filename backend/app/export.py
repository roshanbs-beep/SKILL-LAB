from __future__ import annotations

import csv
import io
import json

from .models import AnalyzeResponse


def export_analysis_json(analysis: AnalyzeResponse) -> str:
    payload = {
        "id": analysis.id,
        "created_at": analysis.created_at,
        "provider": analysis.provider,
        "model_used": analysis.model_used,
        "timeline": [t.model_dump() for t in analysis.timeline],
        "root_causes": [rc.model_dump() for rc in analysis.root_causes],
        "next_steps": analysis.next_steps,
        "validation": analysis.validation.model_dump(),
        "stats": analysis.stats.model_dump(),
    }
    return json.dumps(payload, indent=2)


def export_analysis_csv(analysis: AnalyzeResponse) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["section", "time_or_rank", "severity_or_confidence", "description", "evidence"])

    for entry in analysis.timeline:
        writer.writerow(["timeline", entry.time, entry.severity, entry.event, ""])

    for cause in analysis.root_causes:
        writer.writerow(
            [
                "root_cause",
                str(cause.rank),
                cause.confidence,
                cause.hypothesis,
                " | ".join(cause.evidence),
            ]
        )

    for idx, step in enumerate(analysis.next_steps, start=1):
        writer.writerow(["next_step", str(idx), "", step, ""])

    return buf.getvalue()
