from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent


def fmt_iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def fmt_nginx(dt: datetime) -> str:
    return dt.strftime("%d/%b/%Y:%H:%M:%S +0000")


def fmt_nginx_err(dt: datetime) -> str:
    return dt.strftime("%Y/%m/%d %H:%M:%S")


def noise_line(rng: random.Random, dt: datetime, service: str) -> str:
    ip = f"10.24.{rng.randint(1, 14)}.{rng.randint(2, 250)}"
    req_id = f"req_{rng.randint(100000, 999999)}"
    dur = rng.randint(4, 58)
    kind = rng.random()
    if kind < 0.48:
        path = rng.choice(["/api/v1/health", "/api/v1/catalog", "/api/v1/cart", "/api/v1/checkout", "/api/v1/orders"])
        method = "POST" if path in ("/api/v1/cart", "/api/v1/checkout") else "GET"
        return f'{ip} - - [{fmt_nginx(dt)}] "{method} {path} HTTP/1.1" 200 {rng.randint(180, 2400)} "-" "Mozilla/5.0" rt={dur}ms rid={req_id}'
    if kind < 0.85:
        return f"{fmt_iso(dt)} INFO [{service}] Request completed req_id={req_id} status=200 duration={dur}ms"
    return f"{fmt_iso(dt)} WARN [{service}] Deprecation header X-Legacy-Client seen from {ip} req_id={req_id}"


def build_incident_lines(rng: random.Random, spec: dict, total_lines: int) -> list[str]:
    base = datetime(2026, 12, 2, 10, 0, 0, tzinfo=timezone.utc)
    lines: list[str] = []
    service = spec["service_hint"]

    baseline_count = int(total_lines * 0.55)
    for i in range(baseline_count):
        dt = base + timedelta(seconds=int(i * 1.2))
        lines.append(noise_line(rng, dt, service))

    t_trigger = base + timedelta(seconds=int(baseline_count * 1.2) + 5)
    for phase_idx, phase in enumerate(spec["phases"]):
        p_dt = t_trigger + timedelta(seconds=phase["offset_s"])
        for j in range(phase["repeat"]):
            cur = p_dt + timedelta(seconds=j * phase.get("step_s", 1))
            lines.extend(phase["builder"](rng, cur, service, j))
            if rng.random() < 0.35:
                lines.append(noise_line(rng, cur, service))

    tail_start = t_trigger + timedelta(seconds=spec["phases"][-1]["offset_s"] + 90)
    remaining = max(200, total_lines - len(lines))
    for k in range(remaining):
        dt = tail_start + timedelta(seconds=k)
        if k % 5 == 0 and spec.get("tail_builder"):
            lines.extend(spec["tail_builder"](rng, dt, service, k))
        else:
            lines.append(noise_line(rng, dt, service))

    return lines


def _inc_01() -> dict:
    return {
        "id": "01_db_pool_exhausted",
        "title": "01. DB Connection Pool Exhausted",
        "service_hint": "payments-api",
        "root_cause_label": "DB connection pool exhausted",
        "description": "Long-running transactions held connections open until PostgreSQL pool (max=20) saturated, triggering timeouts, retry storms, and checkout HTTP 500s.",
        "keywords": ["pool", "exhausted", "connection", "timeout", "payments-api"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 40,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] db pool utilization at {85 + (j % 15)}% active={17 + (j % 4)} idle={max(0, 3 - (j % 4))} waiting={2 + j}"
                ],
            },
            {
                "offset_s": 45,
                "repeat": 320,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] db timeout after {rng.randint(30, 48)}s acquiring connection from pool pg-primary-01",
                    f"{fmt_iso(dt)} WARN [{svc}] retry {(j % 5) + 1} of 5 payments-api charge req_{rng.randint(1000, 9999)}",
                ],
            },
            {
                "offset_s": 80,
                "repeat": 250,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] checkout 500 response order_id=ord_{rng.randint(10000, 99999)} customer_id=cust_{rng.randint(100, 999)}",
                    *(
                        [
                            "Traceback (most recent call last):",
                            '  File "/app/payments/charge.py", line 88, in charge',
                            "    conn = db_pool.get_connection(timeout=30)",
                            '  File "/app/db/pool.py", line 142, in get_connection',
                            f'    raise PoolExhaustedError("No available connections in pool (max=20, waiting={40 + (j % 30)})")',
                            f"db.pool.PoolExhaustedError: No available connections in pool (max=20, waiting={40 + (j % 30)})",
                        ]
                        if j % 10 == 0
                        else []
                    ),
                    f'10.24.2.{rng.randint(10, 90)} - - [{fmt_nginx(dt)}] "POST /api/v1/checkout HTTP/1.1" 500 312 "-" "sdk/2.1" rt={rng.randint(30000, 32000)}ms',
                ],
            },
        ],
        "tail_builder": lambda rng, dt, svc, k: [
            f"{fmt_iso(dt)} ERROR [{svc}] db timeout after {rng.randint(30, 45)}s acquiring connection from pool pg-primary-01"
        ],
    }


def _inc_02() -> dict:
    return {
        "id": "02_slow_query_deploy",
        "title": "02. Slow Query After Deploy",
        "service_hint": "billing-worker",
        "root_cause_label": "Slow query after a deploy",
        "description": "Release v2.14.0 shipped an unindexed query on the invoices table, causing Postgres lock wait timeouts and dead-letter queue buildup.",
        "keywords": ["deploy", "v2.14.0", "slow", "query", "index", "lock"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 5,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} INFO [{svc}] Deploy rollout completed version=v2.14.0 commit=a94f102 worker=pod-{j}"
                ],
            },
            {
                "offset_s": 25,
                "repeat": 280,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] Slow SQL query detected duration={rng.randint(2400, 11800)}ms table=invoices op=SELECT_UNBILLED version=v2.14.0"
                ],
            },
            {
                "offset_s": 65,
                "repeat": 260,
                "builder": lambda rng, dt, svc, j: [
                    f'{fmt_iso(dt)} ERROR [{svc}] postgres lock wait timeout exceeded on table=invoices missing index on (status, org_id) job=job_{rng.randint(1000, 9999)}',
                    f"{fmt_iso(dt)} ERROR [{svc}] batch invoice sync failed after 3 retries: statement timeout canceled query",
                ],
            },
        ],
        "tail_builder": lambda rng, dt, svc, k: [
            f"{fmt_iso(dt)} WARN [{svc}] dead-letter queue depth={40 + (k % 80)} service={svc}"
        ],
    }


def _inc_03() -> dict:
    return {
        "id": "03_db_network_interruption",
        "title": "03. Short Network Interruption to DB",
        "service_hint": "orders-api",
        "root_cause_label": "Short network interruption to the DB",
        "description": "Transient packet loss and TCP reset to db-primary.internal caused socket ECONNRESET / OperationalError bursts followed by auto-recovery.",
        "keywords": ["network", "reset", "econnreset", "db-primary", "socket", "timeout"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 180,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] TCP retransmit spike to db-primary.internal:5432 loss={rng.randint(18, 45)}% rtt={rng.randint(220, 680)}ms"
                ],
            },
            {
                "offset_s": 30,
                "repeat": 240,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] psycopg2.OperationalError: server closed the connection unexpectedly (ECONNRESET) host=db-primary.internal:5432",
                    *(
                        [
                            "Traceback (most recent call last):",
                            '  File "/app/orders/repo.py", line 51, in fetch_order',
                            "    cur.execute(sql, (order_id,))",
                            "psycopg2.OperationalError: SSL SYSCALL error: Connection reset by peer",
                        ]
                        if j % 12 == 0
                        else []
                    ),
                    f'10.24.5.{rng.randint(10, 99)} - - [{fmt_nginx(dt)}] "GET /api/v1/orders HTTP/1.1" 503 204 "-" "web/1.4" rt={rng.randint(4000, 8000)}ms',
                ],
            },
            {
                "offset_s": 90,
                "repeat": 60,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} INFO [{svc}] DB connection re-established host=db-primary.internal:5432 latency={rng.randint(4, 15)}ms"
                ],
            },
        ],
    }


def _inc_04() -> dict:
    return {
        "id": "04_memory_leak_oom",
        "title": "04. Memory Leak Leading to OOM Kill",
        "service_hint": "export-api",
        "root_cause_label": "Memory leak leading to OOM kill",
        "description": "Unbounded in-memory export buffer grew RSS until the kernel cgroup OOM-killer sent SIGKILL to Gunicorn workers, causing Nginx 502 Bad Gateway errors.",
        "keywords": ["memory", "oom", "killed", "sigkill", "502", "upstream"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 180,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] worker pid=4412 rss_memory={1400 + min(640, j * 4)}MB approaching container limit 2048MB"
                ],
            },
            {
                "offset_s": 40,
                "repeat": 220,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] Memory cgroup out of memory: Killed process 4412 (gunicorn) anon-rss=2089120kB",
                    f"{fmt_nginx_err(dt)} [error] 1124#1124: *{9000 + j} connect() failed (111: Connection refused) while connecting to upstream, client: 10.24.1.{rng.randint(10, 99)}, upstream: \"http://127.0.0.1:8000/api/v1/exports\"",
                    f'10.24.1.{rng.randint(10, 99)} - - [{fmt_nginx(dt)}] "GET /api/v1/exports HTTP/1.1" 502 157 "-" "curl/8.0" rt={rng.randint(1, 5)}ms',
                ],
            },
        ],
        "tail_builder": lambda rng, dt, svc, k: [
            f"{fmt_nginx_err(dt)} [error] 1124#1124: *{9500 + k} no live upstreams while connecting to upstream"
        ],
    }


def _inc_05() -> dict:
    return {
        "id": "05_expired_tls_cert",
        "title": "05. Expired TLS Certificate on Upstream",
        "service_hint": "edge-proxy",
        "root_cause_label": "Expired TLS certificate on an upstream",
        "description": "The internal TLS certificate for token-issuer.internal expired, causing x509 handshake failures and 503 Service Unavailable responses.",
        "keywords": ["tls", "certificate", "expired", "x509", "handshake", "503"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 300,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] TLS handshake failed with upstream token-issuer.internal:8443: x509: certificate has expired or is not yet valid",
                    f"{fmt_iso(dt)} ERROR [{svc}] Upstream token-issuer.internal returned 503 Service Unavailable after TLS verification error req_id=req_{rng.randint(10000, 99999)}",
                    f'10.24.8.{rng.randint(10, 99)} - - [{fmt_nginx(dt)}] "POST /v1/token HTTP/1.1" 503 190 "-" "app-client/3.2" rt={rng.randint(5, 25)}ms',
                ],
            },
            {
                "offset_s": 60,
                "repeat": 120,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] Downstream auth-client retry storm detected rate={rng.randint(120, 220)}/s"
                ],
            },
        ],
    }


def _inc_06() -> dict:
    return {
        "id": "06_redis_cache_stampede",
        "title": "06. Redis Cache Outage Causing DB Stampede",
        "service_hint": "catalog-api",
        "root_cause_label": "Redis cache outage causing a DB stampede",
        "description": "Redis primary became unreachable (ConnectionError), causing 100% cache misses that flooded PostgreSQL with duplicate catalog queries.",
        "keywords": ["redis", "cache", "connectionerror", "stampede", "postgres", "overload"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 220,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] redis.exceptions.ConnectionError: Error 113 connecting to redis-cache.internal:6379. No route to host.",
                    *(
                        [
                            "Traceback (most recent call last):",
                            '  File "/app/catalog/cache.py", line 44, in get_item',
                            "    val = redis_client.get(cache_key)",
                            "redis.exceptions.ConnectionError: Error 113 connecting to redis-cache.internal:6379",
                        ]
                        if j % 15 == 0
                        else []
                    ),
                ],
            },
            {
                "offset_s": 30,
                "repeat": 250,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] cache miss fallback to postgres query=GET_CATALOG_ALL concurrency={120 + (j % 90)}",
                    f"{fmt_iso(dt)} ERROR [{svc}] db stampede: postgres CPU 99% active_queries={200 + (j % 40)} status=503",
                ],
            },
        ],
    }


def _inc_07() -> dict:
    return {
        "id": "07_bad_config_deploy",
        "title": "07. Bad Config in Deploy (Missing Env Var)",
        "service_hint": "webhook-service",
        "root_cause_label": "Bad config in a deploy (missing env var)",
        "description": "Deployment v4.8.2 omitted the required STRIPE_WEBHOOK_SECRET environment variable, raising KeyError on every event and crashing worker startup.",
        "keywords": ["config", "env", "keyerror", "stripe_webhook_secret", "deploy", "v4.8.2"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 6,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} INFO [{svc}] Starting deployment version=v4.8.2 image=webhook-service:4.8.2"
                ],
            },
            {
                "offset_s": 10,
                "repeat": 260,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] Configuration error: missing required environment variable STRIPE_WEBHOOK_SECRET",
                    *(
                        [
                            "Traceback (most recent call last):",
                            '  File "/app/webhook/handler.py", line 19, in verify_signature',
                            '    secret = os.environ["STRIPE_WEBHOOK_SECRET"]',
                            "KeyError: 'STRIPE_WEBHOOK_SECRET'",
                        ]
                        if j % 8 == 0
                        else []
                    ),
                    f'10.24.9.{rng.randint(10, 99)} - - [{fmt_nginx(dt)}] "POST /webhooks/stripe HTTP/1.1" 500 128 "-" "Stripe/1.0" rt={rng.randint(2, 9)}ms',
                ],
            },
        ],
    }


def _inc_08() -> dict:
    return {
        "id": "08_disk_full_volume",
        "title": "08. Disk Full on Log or DB Volume",
        "service_hint": "ledger-db",
        "root_cause_label": "Disk full on a log or DB volume",
        "description": "Volume /var/lib/postgresql/data reached 100% capacity, causing ENOSPC No space left on device errors on WAL writes and transaction rollbacks.",
        "keywords": ["disk", "enospc", "no space left on device", "volume", "wal", "write"],
        "phases": [
            {
                "offset_s": 0,
                "repeat": 90,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} WARN [{svc}] disk utilization on /var/lib/postgresql/data at {96 + (j % 4)}% free={max(0, 120 - j)}MB"
                ],
            },
            {
                "offset_s": 35,
                "repeat": 280,
                "builder": lambda rng, dt, svc, j: [
                    f"{fmt_iso(dt)} ERROR [{svc}] OSError: [Errno 28] No space left on device (ENOSPC) writing WAL segment /var/lib/postgresql/data/pg_wal/00000001{rng.randint(10, 99)}",
                    f"{fmt_iso(dt)} ERROR [{svc}] transaction rolled back: could not write to file pg_wal: No space left on device",
                    f'10.24.4.{rng.randint(10, 99)} - - [{fmt_nginx(dt)}] "POST /api/v1/ledger/commit HTTP/1.1" 500 245 "-" "ledger-sdk/1.2" rt={rng.randint(12, 45)}ms',
                ],
            },
        ],
    }


def main() -> None:
    rng = random.Random(42)
    specs = [
        (_inc_01(), 3600),
        (_inc_02(), 3400),
        (_inc_03(), 3500),
        (_inc_04(), 3300),
        (_inc_05(), 3400),
        (_inc_06(), 3500),
        (_inc_07(), 3200),
        (_inc_08(), 3400),
    ]

    ground_truth = []
    for spec, target_lines in specs:
        lines = build_incident_lines(rng, spec, target_lines)
        filename = f"{spec['id']}.log"
        (OUT_DIR / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
        ground_truth.append(
            {
                "id": spec["id"],
                "title": spec["title"],
                "file": filename,
                "generated": True,
                "line_count": len(lines),
                "service_hint": spec["service_hint"],
                "root_cause_label": spec["root_cause_label"],
                "description": spec["description"],
                "keywords": spec["keywords"],
            }
        )
        print(f"Generated {filename}: {len(lines)} lines")

    (OUT_DIR / "ground_truth.json").write_text(
        json.dumps({"generated_sample_data": True, "seed": 42, "incidents": ground_truth}, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
