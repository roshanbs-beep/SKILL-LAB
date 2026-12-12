from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from .models import AnalysisHistoryDetail, AnalysisHistorySummary, AnalyzeResponse


class AnalysisStorage:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analyses (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    service TEXT NOT NULL,
                    window TEXT NOT NULL,
                    raw_tokens INTEGER NOT NULL,
                    condensed_tokens INTEGER NOT NULL,
                    reduction_pct REAL NOT NULL,
                    status TEXT NOT NULL,
                    top_hypothesis TEXT NOT NULL,
                    processing_ms INTEGER NOT NULL,
                    provider TEXT NOT NULL,
                    model_used TEXT NOT NULL,
                    result_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_analysis(self, response: AnalyzeResponse) -> None:
        top_hyp = (
            response.root_causes[0].hypothesis
            if response.root_causes
            else "No hypothesis"
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO analyses (
                    id, created_at, service, window, raw_tokens, condensed_tokens,
                    reduction_pct, status, top_hypothesis, processing_ms,
                    provider, model_used, result_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    response.id,
                    response.created_at,
                    response.condensed.service,
                    response.condensed.window,
                    response.stats.raw_tokens,
                    response.stats.condensed_tokens,
                    response.stats.reduction_pct,
                    response.validation.status,
                    top_hyp,
                    response.stats.processing_ms,
                    response.provider,
                    response.model_used,
                    response.model_dump_json(),
                ),
            )
            conn.commit()

    def list_analyses(
        self,
        search: Optional[str] = None,
        status_filter: Optional[str] = None,
        sort: str = "newest",
    ) -> list[AnalysisHistorySummary]:
        clauses: list[str] = []
        params: list[object] = []

        if status_filter and status_filter in ("GROUNDED", "REVIEW_REQUIRED"):
            clauses.append("status = ?")
            params.append(status_filter)

        if search and search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(service LIKE ? OR top_hypothesis LIKE ? OR id LIKE ?)")
            params.extend([like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_map = {
            "newest": "created_at DESC",
            "oldest": "created_at ASC",
            "reduction_desc": "reduction_pct DESC",
            "tokens_desc": "raw_tokens DESC",
        }
        order_sql = order_map.get(sort, "created_at DESC")

        query = f"""
            SELECT id, created_at, service, window, raw_tokens, condensed_tokens,
                   reduction_pct, status, top_hypothesis, processing_ms, provider, model_used
            FROM analyses
            {where_sql}
            ORDER BY {order_sql}
            LIMIT 200
        """
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        return [
            AnalysisHistorySummary(
                id=row["id"],
                created_at=row["created_at"],
                service=row["service"],
                window=row["window"],
                raw_tokens=row["raw_tokens"],
                condensed_tokens=row["condensed_tokens"],
                reduction_pct=row["reduction_pct"],
                status=row["status"],
                top_hypothesis=row["top_hypothesis"],
                processing_ms=row["processing_ms"],
                provider=row["provider"],
                model_used=row["model_used"],
            )
            for row in rows
        ]

    def get_analysis(self, analysis_id: str) -> Optional[AnalysisHistoryDetail]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM analyses WHERE id = ?",
                (analysis_id,),
            ).fetchone()
        if not row:
            return None
        parsed = AnalyzeResponse.model_validate_json(row["result_json"])
        return AnalysisHistoryDetail(
            id=row["id"],
            created_at=row["created_at"],
            service=row["service"],
            window=row["window"],
            raw_tokens=row["raw_tokens"],
            condensed_tokens=row["condensed_tokens"],
            reduction_pct=row["reduction_pct"],
            status=row["status"],
            top_hypothesis=row["top_hypothesis"],
            processing_ms=row["processing_ms"],
            provider=row["provider"],
            model_used=row["model_used"],
            result=parsed,
        )

    def delete_analysis(self, analysis_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
            conn.commit()
            return cur.rowcount > 0
