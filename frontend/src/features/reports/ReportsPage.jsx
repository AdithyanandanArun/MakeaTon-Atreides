import { period, reportQuery } from "../../app/businessDates";
import PayrollPanel from "./PayrollPanel";
import { useCallback, useEffect, useRef, useState } from "react";

const money = (amount) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number(amount || 0));

function download(content, filename, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function ReportsPage({ user, request }) {
  const isStaff = ["manager", "staff", "owner"].includes(user?.role);
  const isManager = ["manager", "owner"].includes(user?.role);
  const [range, setRange] = useState(() => period());
  const [report, setReport] = useState(null);
  const [expenses, setExpenses] = useState([]);
  const [expenseForm, setExpenseForm] = useState({
    category: "",
    description: "",
    amount: "",
    incurred_at: "",
  });
  const [status, setStatus] = useState("Loading reports…");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const requestId = useRef(0);
  const load = useCallback(async () => {
    if (!request || !isStaff) return;
    const current = ++requestId.current;
    setError("");
    try {
      const query = reportQuery(range);
      const [summary, rows] = await Promise.all([
        request(`/reports/summary?${query}`),
        request(`/reports/expenses?${query}`),
      ]);
      if (current !== requestId.current) return;
      setReport(summary);
      setExpenses(rows);
      setStatus("Reports are up to date.");
    } catch (cause) {
      if (current !== requestId.current) return;
      setStatus("Reports could not be loaded.");
      setError(cause.message || "Please try again.");
    }
  }, [request, isStaff, range.start, range.end]);

  useEffect(() => {
    load();
  }, [load]);

  async function recordExpense(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await request("/reports/expenses", {
        method: "POST",
        body: {
          ...expenseForm,
          amount: Number(expenseForm.amount),
          incurred_at: new Date(expenseForm.incurred_at).toISOString(),
        },
      });
      setExpenseForm({
        category: "",
        description: "",
        amount: "",
        incurred_at: "",
      });
      setStatus("Expense recorded.");
      await load();
    } catch (cause) {
      setError(cause.message || "Expense could not be recorded.");
    } finally {
      setBusy(false);
    }
  }

  async function exportCsv() {
    setError("");
    try {
      const csv = await request(`/reports/export.csv?${reportQuery(range)}`);
      download(csv, "firstgear-report.csv", "text/csv;charset=utf-8");
    } catch (cause) {
      setError(cause.message || "CSV export could not be created.");
    }
  }

  async function exportPdf() {
    setError("");
    try {
      const result = await request(
        `/reports/export.pdf-data?${reportQuery(range)}`,
      );
      const bytes = Uint8Array.from(atob(result.content_base64), (character) =>
        character.charCodeAt(0),
      );
      download(
        bytes,
        result.filename || "firstgear-report.pdf",
        "application/pdf",
      );
    } catch (cause) {
      setError(cause.message || "PDF export could not be created.");
    }
  }

  if (!isStaff)
    return (
      <section aria-labelledby="reports-title">
        <h2 id="reports-title" className="text-3xl font-bold">
          Reports
        </h2>
        <p
          role="alert"
          className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-red-800"
        >
          Reports are available to managers and staff.
        </p>
      </section>
    );

  const totals = report?.totals || {};
  const financials = report?.financials || {};
  const breakdowns = report?.breakdowns || {};
  const cards = [
    ["Enrollments", totals.enrollments],
    ["Attendance", totals.attendance],
    ["Completions", totals.completions],
    ["Cancellations", totals.cancellations],
    ["Trial conversions", totals.trial_conversions],
    [
      "Test pass rate",
      totals.test_pass_rate == null ? "—" : `${totals.test_pass_rate}%`,
    ],
    ["Net collections", money(financials.net_collections)],
    ["Gross collections", money(financials.gross_collections)],
    ["Refunds", money(financials.refunds)],
    ["School-fee collections", money(financials.school_fee_collections)],
    ["Other collections", money(financials.other_collections)],
    ["Tax collected", money(financials.tax_collected)],
    ["Government fees collected", money(financials.government_fees_collected)],
    ["Unclassified collections", money(financials.unclassified_collections)],
    ["Outstanding (invoices issued)", money(financials.outstanding)],
    ["Expenses", money(financials.expenses)],
    ["Payroll due", money(financials.payroll_due)],
    ["Payroll paid", money(financials.payroll_paid)],
    ["Reimbursements paid", money(financials.reimbursements_paid)],
    ["Net income", money(financials.net_income)],
  ];

  return (
    <section aria-labelledby="reports-title" className="space-y-8">
      <header>
        <h2 id="reports-title" className="text-xl font-semibold">
          Reports
        </h2>
        <p className="mt-2 max-w-3xl text-slate-600">
          Monthly outcomes, resource utilization and reconciled cash reporting.
          Collections, refunds, tax and government-fee allocations follow
          payment dates; invoice tax, fees and outstanding balances follow
          issue dates.
        </p>
      </header>

      {error && (
        <p
          role="alert"
          className="rounded-lg border border-red-200 bg-red-50 p-3 text-red-800"
        >
          {error}
        </p>
      )}
      <p role="status" aria-live="polite" className="text-sm text-slate-600">
        {status}
      </p>

      <section
        aria-label="Report filters and exports"
        className="flex flex-wrap items-end justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5"
      >
        <div className="flex flex-wrap items-end gap-3">
          {[[1, "Today"], ["week", "This week"], [7, "Last 7 days"], [0, "Month to date"]].map(([days,label]) =>
            <button type="button" key={label} className="rounded-lg border px-3 py-2 text-blue-800" onClick={() => setRange(period(days))}>{label}</button>)}
          <label className="grid gap-1 text-sm">
            From (IST)
            <input
              required
              type="date"
              value={range.start}
              onChange={(event) =>
                setRange((current) => ({
                  ...current,
                  start: event.target.value,
                }))
              }
              className="rounded border border-slate-300 px-3 py-2"
            />
          </label>
          <label className="grid gap-1 text-sm">
            Through
            <input
              required
              type="date"
              value={range.end}
              onChange={(event) =>
                setRange((current) => ({ ...current, end: event.target.value }))
              }
              className="rounded border border-slate-300 px-3 py-2"
            />
          </label>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={exportCsv}
            disabled={!report}
            className="rounded-lg border border-slate-300 px-4 py-2 font-semibold hover:bg-slate-50 disabled:opacity-50"
          >
            Export CSV
          </button>
          <button
            type="button"
            onClick={exportPdf}
            disabled={!report}
            className="rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
          >
            Export PDF
          </button>
        </div>
      </section>

      <section
        aria-label="Report totals"
        className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5"
      >
        {cards.map(([label, value]) => (
          <article
            key={label}
            className="rounded-xl border border-slate-200 bg-white p-5"
          >
            <h2 className="text-sm font-medium text-slate-600">{label}</h2>
            <p className="mt-2 text-2xl font-bold">{value ?? "—"}</p>
          </article>
        ))}
      </section>

      <section aria-labelledby="monthly-title" className="space-y-3">
        <div>
          <h2 id="monthly-title" className="text-xl font-semibold">
            Monthly operations
          </h2>
          <p className="text-sm text-slate-600">
            Attendance includes attended and completed lessons. Test pass rates
            use recorded pass/fail results.
          </p>
        </div>
        {!!report?.data_quality?.payroll_missing_rate_count && (
          <p role="alert">
            Missing pay rates for{" "}
            {report.data_quality.payroll_missing_rate_count} entries. Payroll
            may be understated.
          </p>
        )}
        {(report?.data_quality?.payment_allocation_missing_count > 0 ||
          report?.data_quality?.payment_allocation_mismatch_count > 0) && (
          <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900">
            Collection detail has {report.data_quality.payment_allocation_missing_count || 0} receipt(s) without allocation rows and {report.data_quality.payment_allocation_mismatch_count || 0} allocation mismatch(es).
            Missing rows fall back to the receipt's invoice reference when possible; unclassified collections are not assigned to tax or government fees.
            Allocation variance: {money(report.data_quality.payment_allocation_variance)}.
          </p>
        )}
        <div className="grid gap-4 lg:grid-cols-3">
          {[
            [
              "Collections by invoice line (cash)",
              report?.breakdowns?.collections_by_line,
              (r) => `${r.kind.replaceAll("_", " ")} · ${r.description}`,
              (r) => `${money(r.gross_collections)} · tax ${money(r.tax_collections)}`,
            ],
            [
              "Expenses by category",
              report?.breakdowns?.expense_categories,
              (r) => `${r.category} · ${r.count} item(s)`,
              (r) => money(r.amount),
            ],
            [
              "Reimbursements paid",
              report?.breakdowns?.reimbursements,
              (r) => `${r.category} · ${r.count} claim(s)`,
              (r) => money(r.amount),
            ],
            [
              "Collections",
              report?.revenue_by_course,
              (r) => r.course_name + " · " + r.source,
              (r) => money(r.collections),
            ],
            [
              "Vehicle expenses",
              report?.vehicle_costs,
              (r) => r.plate + " · " + r.expense_category,
              (r) => money(r.amount),
            ],
            [
              "Vehicle downtime",
              report?.vehicle_reliability,
              (r) => r.plate + " · " + r.breakdowns + " breakdowns",
              (r) => r.downtime_hours + " h",
            ],
          ].map(([title, rows, name, value]) => (
            <section
              key={title}
              className="rounded-xl border border-slate-200 bg-white p-4"
            >
              <h3 className="font-semibold">{title}</h3>
              {rows?.length ? (
                rows.map((r, i) => (
                  <div
                    className="flex justify-between gap-3 border-b py-3 text-sm"
                    key={i}
                  >
                    {name(r)}
                    <strong>{value(r)}</strong>
                  </div>
                ))
              ) : (
                <p>No activity in this period.</p>
              )}
            </section>
          ))}
        </div>
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50">
              <tr>
                <th className="p-3">Month</th>
                <th className="p-3">Enrollments</th>
                <th className="p-3">Attendance</th>
                <th className="p-3">Completions</th>
                <th className="p-3">Cancellations</th>
                <th className="p-3">Trial conversions</th>
                <th className="p-3">Tests</th>
                <th className="p-3">Pass rate</th>
              </tr>
            </thead>
            <tbody>
              {report?.monthly?.length ? (
                report.monthly.map((row) => (
                  <tr key={row.month} className="border-t border-slate-100">
                    <td className="p-3">{row.month}</td>
                    <td className="p-3">{row.enrollments}</td>
                    <td className="p-3">{row.attendance}</td>
                    <td className="p-3">{row.completions}</td>
                    <td className="p-3">{row.cancellations}</td>
                    <td className="p-3">{row.trial_conversions}</td>
                    <td className="p-3">{row.test_attempts}</td>
                    <td className="p-3">
                      {row.test_pass_rate == null
                        ? "—"
                        : `${row.test_pass_rate}%`}
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan="8" className="p-4 text-slate-600">
                    No monthly records in this period.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="breakdowns-title" className="space-y-3">
        <h2 id="breakdowns-title" className="text-xl font-semibold">Breakdowns</h2>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {[
            ["By service (cash)", breakdowns.by_service, (r) => `${r.service} · ${r.category}`, (r) => money(r.collections)],
            ["By payment method (cash)", breakdowns.by_method, (r) => r.method.replace("_", " "), (r) => money(r.collections)],
            ["By learner (cash)", breakdowns.by_learner, (r) => r.student_name, (r) => money(r.collections)],
            ["Tax (invoiced)", breakdowns.tax, (r) => `${r.description} · ${r.treatment.replaceAll("_", " ")} @ ${r.rate}% on ${money(r.taxable)}`, (r) => money(r.tax)],
            ["Fees (invoiced)", breakdowns.fees, (r) => `${r.kind.replaceAll("_", " ")} · ${r.description} (tax ${money(r.tax)})`, (r) => money(r.total)],
            ["Payroll", breakdowns.payroll && Object.entries(breakdowns.payroll).map(([pool, v]) => ({ pool, ...v })),
              (r) => `${r.pool} · paid ${money(r.paid)}`, (r) => `due ${money(r.due)}`],
          ].map(([title, rows, name, value]) => (
            <section key={title} className="rounded-xl border border-slate-200 bg-white p-4">
              <h3 className="font-semibold">{title}</h3>
              {rows?.length ? rows.map((r, i) => (
                <div className="flex justify-between gap-3 border-b py-3 text-sm" key={i}>
                  <span className="capitalize">{name(r)}</span><strong>{value(r)}</strong>
                </div>
              )) : <p>No activity in this period.</p>}
            </section>
          ))}
        </div>
      </section>

      {isManager && <PayrollPanel request={request} range={range} />}

      <div className="grid gap-8 xl:grid-cols-2">
        <section aria-labelledby="instructors-title" className="space-y-3">
          <div>
            <h2 id="instructors-title" className="text-xl font-semibold">
              Instructor performance
            </h2>
            <p className="text-sm text-slate-600">
              Attendance rate excludes confirmed bookings that have not reached
              an outcome.
            </p>
          </div>
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-3">Instructor</th>
                  <th className="p-3">Attended</th>
                  <th className="p-3">Completed</th>
                  <th className="p-3">Cancelled</th>
                  <th className="p-3">No-show</th>
                  <th className="p-3">Attendance rate</th>
                </tr>
              </thead>
              <tbody>
                {report?.instructor_performance?.length ? (
                  report.instructor_performance.map((row) => (
                    <tr
                      key={row.instructor_id}
                      className="border-t border-slate-100"
                    >
                      <td className="p-3">{row.instructor_name}</td>
                      <td className="p-3">{row.attended}</td>
                      <td className="p-3">{row.completed}</td>
                      <td className="p-3">{row.cancelled}</td>
                      <td className="p-3">{row.no_show}</td>
                      <td className="p-3">
                        {row.attendance_rate == null
                          ? "—"
                          : `${row.attendance_rate}%`}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="6" className="p-4 text-slate-600">
                      No instructor sessions in this period.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section aria-labelledby="utilization-title" className="space-y-3">
          <div>
            <h2 id="utilization-title" className="text-xl font-semibold">
              Resource utilization
            </h2>
            <p className="text-sm text-slate-600">
              Scheduled hours include confirmed, attended, completed and no-show
              reservations. Delivered hours include attended and completed
              lessons.
            </p>
          </div>
          <h3 className="font-semibold">Vehicles</h3>
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-3">Vehicle</th>
                  <th className="p-3">Category</th>
                  <th className="p-3">Bookings</th>
                  <th className="p-3">Scheduled hours</th>
                  <th className="p-3">Delivered hours</th>
                </tr>
              </thead>
              <tbody>
                {report?.utilization?.vehicles?.length ? (
                  report.utilization.vehicles.map((row) => (
                    <tr
                      key={row.vehicle_id}
                      className="border-t border-slate-100"
                    >
                      <td className="p-3">{row.plate}</td>
                      <td className="p-3">
                        {row.category.replaceAll("_", " ")}
                      </td>
                      <td className="p-3">{row.booking_count}</td>
                      <td className="p-3">{row.scheduled_hours}</td>
                      <td className="p-3">{row.delivered_hours}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="5" className="p-4 text-slate-600">
                      No vehicle bookings in this period.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <h3 className="font-semibold">Instructors</h3>
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-3">Instructor</th>
                  <th className="p-3">Bookings</th>
                  <th className="p-3">Scheduled hours</th>
                  <th className="p-3">Delivered hours</th>
                </tr>
              </thead>
              <tbody>
                {report?.utilization?.instructors?.length ? (
                  report.utilization.instructors.map((row) => (
                    <tr
                      key={row.instructor_id}
                      className="border-t border-slate-100"
                    >
                      <td className="p-3">{row.instructor_name}</td>
                      <td className="p-3">{row.booking_count}</td>
                      <td className="p-3">{row.scheduled_hours}</td>
                      <td className="p-3">{row.delivered_hours}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="4" className="p-4 text-slate-600">
                      No instructor bookings in this period.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <section aria-labelledby="expenses-title" className="space-y-4">
        <div>
          <h2 id="expenses-title" className="text-xl font-semibold">
            Expenses
          </h2>
          <p className="text-sm text-slate-600">
            Net income removes allocated tax and government-fee pass-throughs,
            then subtracts expenses by incurred date and payroll by payout date.
            Reimbursement claims are already included in expenses once when
            approved; paid reimbursement detail is not deducted twice.
          </p>
        </div>
        {isManager && (
          <form
            onSubmit={recordExpense}
            className="grid gap-4 rounded-xl border border-slate-200 bg-white p-5 sm:grid-cols-2 xl:grid-cols-4"
          >
            <label className="grid gap-1 text-sm">
              Category
              <input
                required
                maxLength="80"
                value={expenseForm.category}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    category: event.target.value,
                  })
                }
                className="rounded border border-slate-300 px-3 py-2"
                placeholder="Fuel, rent, repairs…"
              />
            </label>
            <label className="grid gap-1 text-sm">
              Description
              <input
                required
                minLength="3"
                maxLength="500"
                value={expenseForm.description}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    description: event.target.value,
                  })
                }
                className="rounded border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm">
              Amount (INR)
              <input
                required
                min="0.01"
                step="0.01"
                type="number"
                value={expenseForm.amount}
                onChange={(event) =>
                  setExpenseForm({ ...expenseForm, amount: event.target.value })
                }
                className="rounded border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm">
              Incurred at
              <input
                required
                type="datetime-local"
                value={expenseForm.incurred_at}
                onChange={(event) =>
                  setExpenseForm({
                    ...expenseForm,
                    incurred_at: event.target.value,
                  })
                }
                className="rounded border border-slate-300 px-3 py-2"
              />
            </label>
            <button
              disabled={busy}
              className="w-fit rounded-lg bg-slate-800 px-4 py-2 font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
            >
              Record expense
            </button>
          </form>
        )}
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-slate-50">
              <tr>
                <th className="p-3">Incurred</th>
                <th className="p-3">Category</th>
                <th className="p-3">Description</th>
                <th className="p-3">Amount</th>
              </tr>
            </thead>
            <tbody>
              {expenses.length ? (
                expenses.map((expense) => (
                  <tr key={expense.id} className="border-t border-slate-100">
                    <td className="p-3">
                      {new Date(expense.incurred_at).toLocaleDateString()}
                    </td>
                    <td className="p-3">{expense.category}</td>
                    <td className="p-3">{expense.description}</td>
                    <td className="p-3">{money(expense.amount)}</td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan="4" className="p-4 text-slate-600">
                    No expenses recorded for this period.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </section>
  );
}
