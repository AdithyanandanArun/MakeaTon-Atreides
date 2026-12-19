"""Reconcile per-vehicle costs with period reports before any vehicle-cost fixes."""

from decimal import Decimal

from app.api.router import api_router as _model_registry  # noqa: F401
from app.modules.reports.api import router as reports_router
from test_fleet import FLEET, _car, fleet_client  # noqa: F401


def record_expense(client, vehicle_id, category, amount, incurred_at, **extra):
    payload = {
        "vehicle_id": vehicle_id,
        "category": category,
        "amount": amount,
        "details": f"Audit {category}",
        "incurred_at": incurred_at,
        **extra,
    }
    response = client.post(f"{FLEET}/expenses", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_vehicle_costs_reconcile_by_vehicle_and_report_period(fleet_client):
    client, _, _ = fleet_client
    client.app.include_router(reports_router, prefix="/api/v1")

    target_vehicle = _car(client, "MH-12-COST-1")
    other_vehicle = _car(client, "MH-12-COST-2")
    start_at = "2025-03-01T00:00:00Z"
    end_at = "2025-04-01T00:00:00Z"

    record_expense(
        client, target_vehicle, "fuel", "450.00", start_at,
        litres="4.500", unit_price="100.00", odometer=100,
    )
    record_expense(
        client, target_vehicle, "maintenance", "1200.00", "2025-03-20T12:00:00Z",
        parts="800.00", labour="300.00",
    )
    # An exclusive period end must not leak into either vehicle or report totals.
    record_expense(
        client, target_vehicle, "maintenance", "250.00", end_at,
    )
    record_expense(
        client, other_vehicle, "maintenance", "200.00", "2025-03-21T12:00:00Z",
    )

    params = {"start_at": start_at, "end_at": end_at}
    vehicle_report = client.get(
        f"{FLEET}/operations", params={"vehicle_id": target_vehicle, **params}
    )
    assert vehicle_report.status_code == 200, vehicle_report.text
    vehicle_report = vehicle_report.json()
    assert Decimal(str(vehicle_report["total"])) == Decimal("1650.00")
    assert {key: Decimal(str(value)) for key, value in vehicle_report["by_category"].items()} == {
        "fuel": Decimal("450.00"),
        "maintenance": Decimal("1200.00"),
    }
    assert sum(Decimal(str(row["amount"])) for row in vehicle_report["expenses"]) == Decimal("1650.00")

    summary = client.get("/api/v1/reports/summary", params=params)
    assert summary.status_code == 200, summary.text
    summary = summary.json()
    expenses = client.get("/api/v1/reports/expenses", params=params)
    assert expenses.status_code == 200, expenses.text
    transactions = expenses.json()
    assert len(transactions) == 3
    assert sum(Decimal(row["amount"]) for row in transactions) == Decimal("1850.00")
    assert Decimal(str(summary["financials"]["expenses"])) == Decimal("1850.00")

    by_vehicle = {}
    for row in summary["vehicle_costs"]:
        by_vehicle.setdefault(row["vehicle_id"], {})[row["expense_category"]] = (
            Decimal(str(row["amount"]))
        )
    assert by_vehicle == {
        target_vehicle: {"fuel": Decimal("450.00"), "maintenance": Decimal("1200.00")},
        other_vehicle: {"maintenance": Decimal("200.00")},
    }
    assert sum(Decimal(str(row["amount"])) for row in summary["vehicle_costs"]) == sum(
        Decimal(row["amount"]) for row in transactions
    )
