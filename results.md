# LogLens Evaluation Results

- **Status**: Live LLM evaluation was not run (no API key configured or --live not passed). Compression X% and signal survival are measured from real logs; Y is null until evaluated with an API key.
- **Mean Token Reduction (X)**: 99.4%
- **Signal Survived Compression**: 8 / 8
- **Correct Top-1 Root Cause (Y / Z)**: Not run / 8
- **Top-3 Root Cause Accuracy**: Not run / 8

| Incident | Planted Cause | Predicted Top Cause | Top-1 | Top-3 | Raw Tokens | Condensed Tokens | Reduction % | Latency (ms) |
| :--- | :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: |
| 01_db_pool_exhausted | DB connection pool exhausted | Not run (no API key) | N/A | N/A | 100226 | 734 | 99.3% | 117 |
| 02_slow_query_deploy | Slow query after a deploy | Not run (no API key) | N/A | N/A | 100757 | 753 | 99.3% | 103 |
| 03_db_network_interruption | Short network interruption to the DB | Not run (no API key) | N/A | N/A | 99521 | 639 | 99.4% | 94 |
| 04_memory_leak_oom | Memory leak leading to OOM kill | Not run (no API key) | N/A | N/A | 96784 | 701 | 99.3% | 101 |
| 05_expired_tls_cert | Expired TLS certificate on an upstream | Not run (no API key) | N/A | N/A | 100836 | 603 | 99.4% | 110 |
| 06_redis_cache_stampede | Redis cache outage causing a DB stampede | Not run (no API key) | N/A | N/A | 99226 | 556 | 99.4% | 98 |
| 07_bad_config_deploy | Bad config in a deploy (missing env var) | Not run (no API key) | N/A | N/A | 90659 | 510 | 99.4% | 82 |
| 08_disk_full_volume | Disk full on a log or DB volume | Not run (no API key) | N/A | N/A | 99104 | 597 | 99.4% | 105 |
