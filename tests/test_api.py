import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.llm import LLMAnalysisOutput, LLMTimeoutError, LLMResponseFormatError
from backend.app.main import create_app


def _test_settings(tmp_path, rate_limit: str = "20/minute") -> Settings:
    return Settings(
        llm_provider="gemini",
        gemini_api_key="test-secret-never-leaked",
        anthropic_api_key="",
        model_name="gemini-2.5-flash",
        allowed_origins=["http://localhost:5500"],
        max_input_bytes=5 * 1024 * 1024,
        rate_limit=rate_limit,
        llm_timeout_seconds=5.0,
        db_path=str(tmp_path / "api_test.db"),
    )


def _mock_output() -> LLMAnalysisOutput:
    return LLMAnalysisOutput.model_validate(
        {
            "timeline": [
                {"time": "2026-12-02 10:14:03", "severity": "ERROR", "event": "db timeout in payments-api"}
            ],
            "root_causes": [
                {
                    "rank": 1,
                    "hypothesis": "DB connection pool exhausted",
                    "confidence": "High",
                    "evidence": ["db timeout"],
                }
            ],
            "next_steps": ["Check pool size"],
        }
    )


def test_health_and_cors(tmp_path):
    client = TestClient(create_app(_test_settings(tmp_path)))
    res = client.get("/api/health")
    assert res.status_code == 200
    assert "test-secret-never-leaked" not in res.text

    ok_cors = client.options(
        "/api/analyze",
        headers={"Origin": "http://localhost:5500", "Access-Control-Request-Method": "POST"},
    )
    assert ok_cors.headers.get("access-control-allow-origin") == "http://localhost:5500"

    bad_cors = client.options(
        "/api/analyze",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert bad_cors.headers.get("access-control-allow-origin") is None


def test_preprocess_and_samples_without_llm(tmp_path):
    client = TestClient(create_app(_test_settings(tmp_path)))
    samples = client.get("/api/samples").json()
    assert len(samples) == 8

    res = client.post(
        "/api/preprocess",
        json={"raw_logs": "2026-12-02 10:14:03 ERROR [payments-api] db timeout after 30s"},
    )
    assert res.status_code == 200
    assert res.json()["stats"]["patterns_kept"] == 1


def test_oversized_and_wrong_file_type(tmp_path):
    client = TestClient(create_app(_test_settings(tmp_path)))
    oversized = ("2026-12-02 10:14:03 ERROR [api] failure\n") * 200000
    assert client.post("/api/analyze", json={"raw_logs": oversized}).status_code == 413

    assert (
        client.post(
            "/api/analyze/upload",
            files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        ).status_code
        == 415
    )

    big = b"2026-12-02 10:14:03 ERROR [api] err\n" * 160000
    assert (
        client.post(
            "/api/analyze/upload",
            files={"file": ("huge.log", big, "text/plain")},
        ).status_code
        == 413
    )


def test_llm_timeout_and_invalid_json_endpoints(tmp_path):
    client = TestClient(create_app(_test_settings(tmp_path)))
    with patch("backend.app.main.analyze_with_llm", side_effect=LLMTimeoutError("timed out")):
        r = client.post("/api/analyze", json={"raw_logs": "2026-12-02 10:14:03 ERROR [payments-api] db timeout"})
        assert r.status_code == 504

    with patch("backend.app.main.analyze_with_llm", side_effect=LLMResponseFormatError("invalid json")):
        r = client.post("/api/analyze", json={"raw_logs": "2026-12-02 10:14:03 ERROR [payments-api] db timeout"})
        assert r.status_code == 502


def test_full_analyze_history_export_and_rate_limit(tmp_path):
    client = TestClient(create_app(_test_settings(tmp_path, rate_limit="2/minute")))
    with patch("backend.app.main.analyze_with_llm", return_value=_mock_output()):
        r1 = client.post("/api/analyze", json={"raw_logs": "2026-12-02 10:14:03 ERROR [payments-api] db timeout"})
        assert r1.status_code == 200
        aid = r1.json()["id"]

        hist = client.get("/api/analyses").json()
        assert len(hist) == 1 and hist[0]["id"] == aid

        exp_json = client.get(f"/api/analyses/{aid}/export/json")
        assert exp_json.status_code == 200
        assert json.loads(exp_json.text)["id"] == aid

        exp_csv = client.get(f"/api/analyses/{aid}/export/csv")
        assert exp_csv.status_code == 200
        assert "DB connection pool exhausted" in exp_csv.text

        assert client.delete(f"/api/analyses/{aid}").status_code == 200

        r2 = client.post("/api/analyze", json={"raw_logs": "2026-12-02 10:14:03 ERROR [payments-api] db timeout"})
        assert r2.status_code == 200
        r3 = client.post("/api/analyze", json={"raw_logs": "2026-12-02 10:14:03 ERROR [payments-api] db timeout"})
        assert r3.status_code == 429
