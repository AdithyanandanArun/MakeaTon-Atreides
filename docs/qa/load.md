# Bounded local read load

The isolated QA Compose app on loopback port 8195 handled one login followed by 149 authenticated GETs with at most eight concurrent requests. All 149 reads returned HTTP 200 and passed content checks. The read phase took 6.47 seconds, or 23.03 reads per second. Timings include response parsing and validation, exclude login and use nearest-rank percentiles.

| Read | Valid responses | Median ms | p95 ms | Maximum ms |
| --- | ---: | ---: | ---: | ---: |
| School dashboard | 38/38 | 441.7 | 575.7 | 611.3 |
| Course catalogue | 37/37 | 188.4 | 300.7 | 323.8 |
| Booking list | 37/37 | 231.0 | 326.6 | 334.0 |
| Report summary | 37/37 | 482.5 | 682.0 | 733.4 |
| Combined | 149/149 | 317.1 | 571.8 | 733.4 |

The script checked dashboard counts, catalogue versions, booking time order and vehicle assignments, collection totals grouped by course, and cash profitability after expenses and payroll. It used a single demo administrator session and a two-week window centred on the run date. Login creates a session, and all subsequent requests read data.

Run from the repository root with a freshly seeded local QA stack and the backend development dependencies. Enter the local demo password at the prompt.

```sh
.venv/bin/python backend/tests/load_readonly.py
```

This short sample measures a small local dataset under concurrent automated testing. Production network latency, growing history, sustained load, independent users, simultaneous writes and failover remain unmeasured. No throughput or latency target was supplied.
