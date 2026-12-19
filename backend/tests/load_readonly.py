"""Explicit local smoke load. Use only with the seeded QA Compose application."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from getpass import getpass
from math import ceil
from time import perf_counter
from urllib.parse import urlencode

import httpx


def valid(endpoint, data):
    if endpoint == "dashboard":
        return (data["stats"]["students"] >= 2
                and data["stats"]["today_bookings"] == len(data["bookings"])
                and len(data["vehicle_hours"]) >= 18)
    if endpoint == "courses":
        return len(data) >= 4 and all(row["current_version"]["version"] >= 1 for row in data)
    if endpoint == "scheduling/bookings":
        return len(data) >= 3 and all(
            datetime.fromisoformat(row["start_at"]) < datetime.fromisoformat(row["end_at"])
            and row["vehicle_id"] for row in data
        )
    amounts = {key: Decimal(str(value)) for key, value in data["financials"].items()}
    return (amounts["revenue"] >= 7500
            and amounts["revenue"] == sum(Decimal(str(row["collections"])) for row in data["revenue_by_course"])
            and amounts["profitability"] == amounts["revenue"] - amounts["expenses"] - amounts["payroll_paid"])


def main():
    now = datetime.now(UTC)
    query = urlencode({"start_at": (now - timedelta(days=7)).isoformat(),
                       "end_at": (now + timedelta(days=7)).isoformat()})
    targets = {"dashboard": "", "courses": "", "scheduling/bookings": "?" + query,
               "reports/summary": "?" + query}
    with httpx.Client(base_url="http://127.0.0.1:8195/api/v1/", trust_env=False, timeout=15,
                      limits=httpx.Limits(max_connections=8)) as client:
        login = client.post("auth/login", json={"email": "admin@example.com", "password": getpass()})
        login.raise_for_status()
        if login.json()["email"] != "admin@example.com":
            raise SystemExit("Unexpected QA account")

        def read(name):
            start = perf_counter()
            try:
                response = client.get(name + targets[name])
                if response.status_code != 200:
                    result = f"HTTP {response.status_code}"
                else:
                    result = "ok" if valid(name, response.json()) else "invalid response"
            except Exception as exc:
                # Never log response bodies, request headers or session data.
                result = type(exc).__name__
            return name, result, (perf_counter() - start) * 1000

        start = perf_counter()
        with ThreadPoolExecutor(max_workers=8) as workers:
            samples = list(workers.map(read, (list(targets) * 38)[:149]))
        elapsed = perf_counter() - start
    print(f"149 GETs in {elapsed:.2f}s ({149 / elapsed:.2f} reads/s)")
    for endpoint in [*targets, "all"]:
        rows = [(outcome, ms) for name, outcome, ms in samples if endpoint in ("all", name)]
        times = sorted(ms for _, ms in rows)
        print(endpoint, dict(Counter(result for result, _ in rows)),
              *(f"p{p}={times[ceil(p * len(rows) / 100) - 1]:.1f}ms" for p in (50, 95, 100)))
    if any(result != "ok" for _, result, _ in samples):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
