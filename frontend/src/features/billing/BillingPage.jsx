import { operationId } from "../../api/operationId";
import { period, reportQuery } from "../../app/businessDates";
import { baseUrl } from "../../api/client";
import { useRef, useCallback, useEffect, useState } from "react";

const categories = [
  ["two_wheeler", "Two-wheeler"],
  ["four_wheeler", "Four-wheeler"],
];

const money = (amount) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(Number(amount || 0));

export default function BillingPage({ user, request }) {
  const isStaff = ["manager", "staff"].includes(user?.role);
  const isManager = user?.role === "manager";
  const [overview, setOverview] = useState({
    invoices: [],
    payments: [],
    balances: [],
    credit_history: [],
  });
  const [audit, setAudit] = useState(null);
  const [summary, setSummary] = useState({ revenue: 0, outstanding: 0 });
  const [range, setRange] = useState(() => period(31));
  const [status, setStatus] = useState("Loading billing records…");
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState(null);
  const [billingSettings, setBillingSettings] = useState(null);
  const query = new URLSearchParams(location.search);
  const saving = useRef(false);
  const retries = useRef(new Map());
  function retryKey(kind, form) {
    const key = kind + JSON.stringify(form);
    if (!retries.current.has(key)) retries.current.set(key, operationId());
    return retries.current.get(key);
  }
  const [invoiceForm, setInvoiceForm] = useState({
    student_id: query.get("student") || "",
    course_id: query.get("course") || "",
    enrolment_id: query.get("enrolment") || "",
    registration_id: query.get("registration") || "",
    category: query.get("category") || "",
    discount_amount: "0",
    additional_lessons: query.get("extra") || "0",
    due_at: "",
  });
  const [paymentForm, setPaymentForm] = useState({
    invoice_id: "",
    amount: "",
    method: "cash",
    reference: "",
  });
  const [refundForm, setRefundForm] = useState({
    invoice_id: "",
    amount: "",
    method: "cash",
    reference: "",
  });
  const [creditForm, setCreditForm] = useState({
    student_id: "",
    category: "two_wheeler",
    credits: "1",
    reason: "",
  });

  const load = useCallback(async () => {
    if (!request || !user) return;
    setError("");
    try {
      const data = await request("/billing/overview");
      setOverview({
        invoices: [],
        payments: [],
        balances: [],
        credit_history: [],
        ...data,
      });
      if (isStaff) {
        const query = reportQuery(range);
        const [totals, reconciliation] = await Promise.all([
          request('/billing/summary?' + query), request('/billing/reconciliation?' + query),
        ]);
        setBillingSettings(await request("/billing/settings"));
        setSummary(totals);
        setAudit(reconciliation);
      }
      setStatus("Billing records are up to date.");
    } catch (cause) {
      setStatus("Billing records could not be loaded.");
      setError(cause.message || "Please try again.");
    }
  }, [request, user, isStaff, range.start, range.end]);

  useEffect(() => {
    load();
  }, [load]);

  async function submit(action, successMessage) {
    setError("");
    if (saving.current) return;
    saving.current = true;
    setStatus("Saving…");
    try {
      await action();
      setStatus(successMessage);
      await load();
    } catch (cause) {
      setStatus("");
      setError(cause.message || "The change could not be saved.");
    } finally {
      saving.current = false;
    }
  }

  function createInvoice(event) {
    event.preventDefault();
    submit(async () => {
      await request("/billing/invoices", {
        method: "POST",
        body: {
          payment_plan: invoiceForm.payment_plan || "full",
          student_id: Number(invoiceForm.student_id),
          course_id: Number(invoiceForm.course_id),
          enrolment_id: Number(invoiceForm.enrolment_id) || null,
          registration_id: Number(invoiceForm.registration_id) || null,
          payer_id: Number(invoiceForm.payer_id) || null,
          payer_name: invoiceForm.payer_name || null,
          payer_gstin: invoiceForm.payer_gstin || null,
          source: invoiceForm.source || "unspecified",
          place_of_supply_state_code: invoiceForm.state || null,
          school_tax_treatment: invoiceForm.schoolTreatment || null,
          school_tax_rate: invoiceForm.tax || 0,
          additional_lines: invoiceForm.fee
            ? [
                {
                  kind: "government_fee",
                  description: "Government fee",
                  amount: invoiceForm.fee,
                  tax_treatment: invoiceForm.treatment || "non_gst",
                  tax_rate:
                    invoiceForm.treatment === "taxable"
                      ? invoiceForm.rate || 0
                      : 0,
                },
              ]
            : [],
          category: invoiceForm.category || null,
          credit_expires_at: invoiceForm.expiry
            ? new Date(invoiceForm.expiry).toISOString()
            : null,
          discount_amount: Number(invoiceForm.discount_amount || 0),
          additional_lessons: Number(invoiceForm.additional_lessons || 0),
          due_at: invoiceForm.due_at
            ? new Date(invoiceForm.due_at).toISOString()
            : null,
        },
      });
      setInvoiceForm({
        student_id: "",
        course_id: "",
        discount_amount: "0",
        additional_lessons: "0",
        due_at: "",
      });
    }, "Invoice created.");
  }

  function recordPayment(event) {
    event.preventDefault();
    if (!confirm(`Record payment of ${money(paymentForm.amount)} for invoice #${paymentForm.invoice_id}?`)) return;
    submit(async () => {
      await request(
        `/billing/invoices/${Number(paymentForm.invoice_id)}/payments`,
        {
          method: "POST",
          body: {
            amount: Number(paymentForm.amount),
            method: paymentForm.method,
            reference: paymentForm.reference || null,
            idempotency_key: retryKey("payment", paymentForm),
          },
        },
      );
      retries.current.delete("payment" + JSON.stringify(paymentForm));
      setPaymentForm({
        invoice_id: "",
        amount: "",
        method: "cash",
        reference: "",
      });
    }, "Payment recorded and receipt generated.");
  }

  function recordRefund(event) {
    event.preventDefault();
    if (!confirm(`Record refund of ${money(refundForm.amount)} for invoice #${refundForm.invoice_id}?`)) return;
    submit(async () => {
      await request(
        `/billing/invoices/${Number(refundForm.invoice_id)}/refunds`,
        {
          method: "POST",
          body: {
            amount: Number(refundForm.amount),
            method: refundForm.method,
            reference: refundForm.reference || null,
            idempotency_key: retryKey("refund", refundForm),
          },
        },
      );
      retries.current.delete("refund" + JSON.stringify(refundForm));
      setRefundForm({
        invoice_id: "",
        amount: "",
        method: "cash",
        reference: "",
      });
    }, "Refund recorded.");
  }

  function adjustCredits(event) {
    event.preventDefault();
    submit(async () => {
      await request("/billing/credits/adjustments", {
        method: "POST",
        body: {
          ...creditForm,
          student_id: Number(creditForm.student_id),
          credits: Number(creditForm.credits),
          idempotency_key: retryKey("credit", creditForm),
        },
      });
      retries.current.delete("credit" + JSON.stringify(creditForm));
      setCreditForm({
        student_id: "",
        category: "two_wheeler",
        credits: "1",
        reason: "",
      });
    }, "Credit adjustment recorded in the ledger.");
  }

  async function showReceipt(paymentId) {
    setError("");
    try {
      setReceipt(await request(`/billing/payments/${paymentId}/receipt`));
    } catch (cause) {
      setError(cause.message || "Receipt could not be loaded.");
    }
  }

  return (
    <section aria-labelledby="billing-title" className="space-y-8">
      <header>
        <h2 id="billing-title" className="text-xl font-semibold">
          Billing &amp; lesson credits
        </h2>
        <p className="mt-2 max-w-3xl text-slate-600">
          Review invoices, payment receipts and category-specific lesson credit
          history.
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

      {isManager && billingSettings && (
        <form className="settings-card" onSubmit={(event) => {
          event.preventDefault();
          submit(async () => {
            const saved = await request("/billing/settings", { method: "PUT", body: billingSettings });
            setBillingSettings(saved);
          }, "Billing settings saved.");
        }}>
          <div className="settings-card-head">
            <h2 className="text-lg font-semibold">Billing settings</h2>
            <p className="text-sm text-slate-600">Applies to new invoices. Existing invoices keep their original terms.</p>
          </div>
          <div className="settings-grid">
            <label htmlFor="extra-price">
              Extra lesson price
              <span className="input-prefix">
                <span aria-hidden="true">₹</span>
                <input id="extra-price" type="number" min="0.01" step="0.01" required inputMode="decimal" value={billingSettings.extra_lesson_price} onChange={(event) => setBillingSettings({ ...billingSettings, extra_lesson_price: event.target.value })} />
              </span>
            </label>
            <label>
              Credits released for instalment plans
              <select value={billingSettings.instalment_credit_release || "proportional"} disabled={!billingSettings.instalments_enabled} onChange={(event) => setBillingSettings({ ...billingSettings, instalment_credit_release: event.target.value })}>
                <option value="proportional">In proportion to the amount paid</option>
                <option value="full">All credits once half is paid</option>
              </select>
            </label>
            <label className="check-row">
              <input type="checkbox" checked={billingSettings.instalments_enabled || false} onChange={(event) => setBillingSettings({ ...billingSettings, instalments_enabled: event.target.checked })} />
              <span>
                Allow instalment plans
                <small>A manager approves each plan before it applies.</small>
              </span>
            </label>
          </div>
          <button type="submit" className="primary">Save billing settings</button>
        </form>
      )}
      {isStaff && (
        <section aria-labelledby="totals-title" className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 id="totals-title" className="text-xl font-semibold">
                Revenue overview
              </h2>
              <p className="text-sm text-slate-600">
                Revenue follows payment dates; outstanding follows invoice
                dates.
              </p>
            </div>
            <div className="flex flex-wrap items-end gap-3">
              <label className="grid gap-1 text-sm">
                From
                <input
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
                  type="date"
                  value={range.end}
                  onChange={(event) =>
                    setRange((current) => ({
                      ...current,
                      end: event.target.value,
                    }))
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <article className="rounded-xl border border-slate-200 bg-white p-5">
              <h3 className="text-sm font-medium text-slate-600">
                Revenue in period
              </h3>
              <p className="mt-2 text-2xl font-bold">
                {money(summary.revenue)}
              </p>
            </article>
            <article className="rounded-xl border border-slate-200 bg-white p-5">
              <h3 className="text-sm font-medium text-slate-600">
                Outstanding invoices issued in period
              </h3>
              <p className="mt-2 text-2xl font-bold">
                {money(summary.outstanding)}
              </p>
            </article>
          </div>
          {audit && (
            <details className="rounded-xl border bg-white p-4">
              <summary>
                Reconciliation ·{" "}
                {audit.balanced ? "Balanced" : "Review differences"}
              </summary>
              <p>
                GST {money(audit.invoices.tax)} · Adjustments{" "}
                {money(audit.invoices.adjustments)} · Overpaid{" "}
                {money(audit.invoices.overpaid)}
              </p>
              <p>
                Gross receipts {money(audit.payments.gross)} · Refunds{" "}
                {money(audit.payments.refunds)} · Net cash{" "}
                {money(audit.payments.net_cash)}
              </p>
              {audit.allocation_mismatches.map((r) => (
                <p key={r.payment_id}>
                  Receipt {r.receipt_number} · allocated{" "}
                  {money(r.allocated_amount)} of {money(r.transaction_amount)}
                </p>
              ))}
              {audit.invoice_line_mismatches.map((r) => (
                <p key={r.invoice_id}>
                  Invoice {r.invoice_number} · lines {money(r.line_amount)} of{" "}
                  {money(r.invoice_amount)}
                </p>
              ))}
            </details>
          )}
        </section>
      )}

      {isStaff && (
        <div className="grid gap-6 xl:grid-cols-2">
          <form
            onSubmit={createInvoice}
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5"
          >
            <h2 className="text-xl font-semibold">Create invoice</h2>
            {isManager && billingSettings?.instalments_enabled && <label className="grid gap-1 text-sm">Payment plan <select value={invoiceForm.payment_plan || "full"} onChange={(event) => setInvoiceForm({ ...invoiceForm, payment_plan: event.target.value })}><option value="full">Full payment</option><option value="instalment">Approve instalment: half on joining, balance before test</option></select></label>}
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="grid gap-1 text-sm">
                Student ID
                <input
                  required
                  min="1"
                  type="number"
                  value={invoiceForm.student_id}
                  onChange={(event) =>
                    setInvoiceForm({
                      ...invoiceForm,
                      student_id: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
              <label className="grid gap-1 text-sm">
                Course ID
                <input
                  required
                  min="1"
                  type="number"
                  value={invoiceForm.course_id}
                  onChange={(event) =>
                    setInvoiceForm({
                      ...invoiceForm,
                      course_id: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
              {[
                ["enrolment_id", "Purchased enrolment ID", "number"],
                ["payer_name", "Payer name"],
                ["payer_id", "Payer account ID", "number"],
                ["payer_gstin", "Payer GSTIN"],
                ["source", "Source"],
                ["state", "Place of supply (state code)"],
                ["tax", "School tax (%)", "number"],
                ["fee", "Government fee (₹)", "number"],
              ].map(([key, title, type]) => (
                <label key={key} className="grid gap-1 text-sm">
                  {title}
                  <input
                    className="rounded border border-slate-300 px-3 py-2"
                    type={type || "text"}
                    min="0"
                    step={key.endsWith("_id") ? 1 : "0.01"}
                    value={invoiceForm[key] || ""}
                    onChange={(e) =>
                      setInvoiceForm({ ...invoiceForm, [key]: e.target.value })
                    }
                  />
                </label>
              ))}
              <label>
                School fee treatment
                <select
                  value={invoiceForm.schoolTreatment || ""}
                  onChange={(e) =>
                    setInvoiceForm({
                      ...invoiceForm,
                      schoolTreatment: e.target.value,
                    })
                  }
                >
                  <option value="">Based on rate</option>
                  {["non_gst", "exempt", "zero_rated", "taxable"].map((t) => (
                    <option key={t} value={t}>
                      {t.replaceAll("_", " ")}
                    </option>
                  ))}
                </select>
              </label>
              {invoiceForm.fee && (
                <label>
                  Fee treatment
                  <select
                    value={invoiceForm.treatment || "non_gst"}
                    onChange={(e) =>
                      setInvoiceForm({
                        ...invoiceForm,
                        treatment: e.target.value,
                      })
                    }
                  >
                    {["non_gst", "exempt", "zero_rated", "taxable"].map((t) => (
                      <option key={t} value={t}>
                        {t.replaceAll("_", " ")}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {invoiceForm.fee && invoiceForm.treatment === "taxable" && (
                <label>
                  Fee tax (%)
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="0.01"
                    value={invoiceForm.rate || ""}
                    onChange={(e) =>
                      setInvoiceForm({ ...invoiceForm, rate: e.target.value })
                    }
                  />
                </label>
              )}
              <label>
                Combined course credit category
                <select
                  value={invoiceForm.category || ""}
                  onChange={(e) =>
                    setInvoiceForm({ ...invoiceForm, category: e.target.value })
                  }
                >
                  <option value="">Use course category</option>
                  <option value="two_wheeler">Two wheeler</option>
                  <option value="four_wheeler">Four wheeler</option>
                </select>
              </label>
              <label>
                Credit expiry
                <input
                  type="datetime-local"
                  value={invoiceForm.expiry || ""}
                  onChange={(e) =>
                    setInvoiceForm({ ...invoiceForm, expiry: e.target.value })
                  }
                />
              </label>
              <label className="grid gap-1 text-sm">
                Discount
                <input
                  min="0"
                  step="0.01"
                  type="number"
                  value={invoiceForm.discount_amount}
                  onChange={(event) =>
                    setInvoiceForm({
                      ...invoiceForm,
                      discount_amount: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
              <label className="grid gap-1 text-sm">
                Additional lessons
                <input
                  min="0"
                  max="100"
                  type="number"
                  value={invoiceForm.additional_lessons}
                  onChange={(event) =>
                    setInvoiceForm({
                      ...invoiceForm,
                      additional_lessons: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
              <label className="grid gap-1 text-sm sm:col-span-2">
                Due date
                <input
                  type="datetime-local"
                  value={invoiceForm.due_at}
                  onChange={(event) =>
                    setInvoiceForm({
                      ...invoiceForm,
                      due_at: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
            </div>
            <button className="rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800">
              Create invoice
            </button>
          </form>

          <form
            onSubmit={recordPayment}
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5"
          >
            <h2 className="text-xl font-semibold">
              Record instalment or payment
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="grid gap-1 text-sm">
                Invoice ID
                <input
                  required
                  min="1"
                  type="number"
                  value={paymentForm.invoice_id}
                  onChange={(event) =>
                    setPaymentForm({
                      ...paymentForm,
                      invoice_id: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
              <label className="grid gap-1 text-sm">
                Amount
                <input
                  required
                  min="0.01"
                  step="0.01"
                  type="number"
                  value={paymentForm.amount}
                  onChange={(event) =>
                    setPaymentForm({
                      ...paymentForm,
                      amount: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
              <label className="grid gap-1 text-sm">
                Method
                <select
                  value={paymentForm.method}
                  onChange={(event) =>
                    setPaymentForm({
                      ...paymentForm,
                      method: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                >
                  <option value="cash">Cash</option>
                  <option value="upi">UPI</option>
                  <option value="card">Card</option>
                </select>
              </label>
              <label className="grid gap-1 text-sm">
                Reference (optional)
                <input
                  value={paymentForm.reference}
                  onChange={(event) =>
                    setPaymentForm({
                      ...paymentForm,
                      reference: event.target.value,
                    })
                  }
                  className="rounded border border-slate-300 px-3 py-2"
                />
              </label>
            </div>
            <button className="rounded-lg bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800">
              Record payment
            </button>
          </form>

          {isManager && (
            <>
              <form
                onSubmit={recordRefund}
                className="space-y-4 rounded-xl border border-slate-200 bg-white p-5"
              >
                <h2 className="text-xl font-semibold">Record refund</h2>
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1 text-sm">
                    Invoice ID
                    <input
                      required
                      min="1"
                      type="number"
                      value={refundForm.invoice_id}
                      onChange={(event) =>
                        setRefundForm({
                          ...refundForm,
                          invoice_id: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    />
                  </label>
                  <label className="grid gap-1 text-sm">
                    Amount
                    <input
                      required
                      min="0.01"
                      step="0.01"
                      type="number"
                      value={refundForm.amount}
                      onChange={(event) =>
                        setRefundForm({
                          ...refundForm,
                          amount: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    />
                  </label>
                  <label className="grid gap-1 text-sm">
                    Method
                    <select
                      value={refundForm.method}
                      onChange={(event) =>
                        setRefundForm({
                          ...refundForm,
                          method: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    >
                      <option value="cash">Cash</option>
                      <option value="upi">UPI</option>
                      <option value="card">Card</option>
                    </select>
                  </label>
                  <label className="grid gap-1 text-sm">
                    Reference (optional)
                    <input
                      value={refundForm.reference}
                      onChange={(event) =>
                        setRefundForm({
                          ...refundForm,
                          reference: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    />
                  </label>
                </div>
                <button className="rounded-lg border border-red-300 px-4 py-2 font-semibold text-red-800 hover:bg-red-50">
                  Record refund
                </button>
              </form>
              <form
                onSubmit={adjustCredits}
                className="space-y-4 rounded-xl border border-slate-200 bg-white p-5"
              >
                <h2 className="text-xl font-semibold">
                  Authorized credit adjustment
                </h2>
                <div className="grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1 text-sm">
                    Student ID
                    <input
                      required
                      min="1"
                      type="number"
                      value={creditForm.student_id}
                      onChange={(event) =>
                        setCreditForm({
                          ...creditForm,
                          student_id: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    />
                  </label>
                  <label className="grid gap-1 text-sm">
                    Category
                    <select
                      value={creditForm.category}
                      onChange={(event) =>
                        setCreditForm({
                          ...creditForm,
                          category: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    >
                      {categories.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="grid gap-1 text-sm">
                    Credit delta (negative removes available credits)
                    <input
                      required
                      min="-100"
                      max="100"
                      step="1"
                      type="number"
                      value={creditForm.credits}
                      onChange={(event) =>
                        setCreditForm({
                          ...creditForm,
                          credits: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    />
                  </label>
                  <label className="grid gap-1 text-sm">
                    Reason
                    <input
                      required
                      minLength="3"
                      value={creditForm.reason}
                      onChange={(event) =>
                        setCreditForm({
                          ...creditForm,
                          reason: event.target.value,
                        })
                      }
                      className="rounded border border-slate-300 px-3 py-2"
                    />
                  </label>
                </div>
                <button className="rounded-lg bg-slate-800 px-4 py-2 font-semibold text-white hover:bg-slate-900">
                  Apply adjustment
                </button>
              </form>
            </>
          )}
        </div>
      )}

      <section aria-labelledby="balances-title" className="space-y-3">
        <h2 id="balances-title" className="text-xl font-semibold">
          Lesson credit balances
        </h2>
        {overview.balances.length ? (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-3">Student</th>
                  <th className="p-3">Category</th>
                  <th className="p-3">Available</th>
                  <th className="p-3">Reserved</th>
                  <th className="p-3">Used</th>
                </tr>
              </thead>
              <tbody>
                {overview.balances.map((balance) => (
                  <tr
                    key={`${balance.student_id}-${balance.category}`}
                    className="border-t border-slate-100"
                  >
                    <td className="p-3">{balance.student_id}</td>
                    <td className="p-3">
                      {categories.find(
                        ([value]) => value === balance.category,
                      )?.[1] || balance.category}
                    </td>
                    <td className="p-3">{balance.available}</td>
                    <td className="p-3">{balance.reserved}</td>
                    <td className="p-3">{balance.used}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="rounded-lg bg-slate-50 p-4 text-slate-600">
            No lesson-credit balances yet.
          </p>
        )}
      </section>

      <section aria-labelledby="invoices-title" className="space-y-3">
        <h2 id="invoices-title" className="text-xl font-semibold">
          Invoices
        </h2>
        {overview.invoices.length ? (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-3">Invoice</th>
                  {isStaff && <th className="p-3">Student</th>}
                  <th className="p-3">Course</th>
                  <th className="p-3">Total</th>
                  <th className="p-3">Paid</th>
                  <th className="p-3">Due</th>
                  <th className="p-3">Status</th>
                </tr>
              </thead>
              <tbody>
                {overview.invoices.map((invoice) => (
                  <tr key={invoice.id} className="border-t border-slate-100">
                    <td className="p-3">
                      #{invoice.id} · {invoice.invoice_number}{" "}
                      <a
                        className="underline"
                        href={
                          baseUrl +
                          "/api/v1/billing/invoices/" +
                          invoice.id +
                          "/document.pdf"
                        }
                      >
                        PDF
                      </a>
                    </td>
                    {isStaff && <td className="p-3">{invoice.student_id}</td>}
                    <td className="p-3">{invoice.course_name}
                      <ul>{invoice.lines?.map((line) => <li key={line.id}>{line.description} · {line.kind.replaceAll("_", " ")} · {line.tax_treatment.replaceAll("_", " ")} · Base {money(line.base_amount)} · GST {money(line.tax_amount)} · Total {money(line.total_amount)}</li>)}</ul>
                    </td>
                    <td className="p-3">{money(invoice.total_amount)}</td>
                    <td className="p-3">
                      {money(invoice.paid_amount)} ·{" "}
                      {money(invoice.outstanding_amount)} due
                    </td>
                    <td className="p-3">
                      {invoice.due_at
                        ? new Date(invoice.due_at).toLocaleDateString()
                        : "—"}
                    </td>
                    <td className="p-3 capitalize">
                      {invoice.status.replaceAll("_", " ")} · {invoice.payment_plan === "instalment" ? `Approved instalment (${invoice.credit_release} credits)` : "Full payment"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="rounded-lg bg-slate-50 p-4 text-slate-600">
            No invoices to show.
          </p>
        )}
      </section>

      <section aria-labelledby="payments-title" className="space-y-3">
        <h2 id="payments-title" className="text-xl font-semibold">
          Payment history &amp; receipts
        </h2>
        {overview.payments.length ? (
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-3">Receipt</th>
                  {isStaff && <th className="p-3">Student</th>}
                  <th className="p-3">Invoice</th>
                  <th className="p-3">Type</th>
                  <th className="p-3">Amount</th>
                  <th className="p-3">Method</th>
                  <th className="p-3">Date</th>
                  <th className="p-3">Receipt details</th>
                </tr>
              </thead>
              <tbody>
                {overview.payments.map((payment) => (
                  <tr key={payment.id} className="border-t border-slate-100">
                    <td className="p-3">{payment.receipt_number}</td>
                    {isStaff && <td className="p-3">{payment.student_id}</td>}
                    <td className="p-3">{payment.invoice_id}</td>
                    <td className="p-3 capitalize">{payment.kind}</td>
                    <td className="p-3">{money(payment.amount)}</td>
                    <td className="p-3 uppercase">{payment.method}</td>
                    <td className="p-3">
                      {new Date(payment.paid_at).toLocaleDateString()}
                    </td>
                    <td className="p-3">
                      <button
                        type="button"
                        onClick={() => showReceipt(payment.id)}
                        className="font-semibold text-blue-700 underline"
                      >
                        View receipt
                      </button>{" "}
                      <a
                        className="underline"
                        href={
                          baseUrl +
                          "/api/v1/billing/payments/" +
                          payment.id +
                          "/receipt.pdf"
                        }
                      >
                        PDF
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="rounded-lg bg-slate-50 p-4 text-slate-600">
            No payments recorded.
          </p>
        )}
      </section>

      {isStaff && (
        <section aria-labelledby="credit-ledger-title" className="space-y-3">
          <h2 id="credit-ledger-title" className="text-xl font-semibold">
            Credit ledger
          </h2>
          {overview.credit_history.length ? (
            <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50">
                  <tr>
                    <th className="p-3">Student</th>
                    <th className="p-3">Category</th>
                    <th className="p-3">Event</th>
                    <th className="p-3">Available Δ</th>
                    <th className="p-3">Reserved Δ</th>
                    <th className="p-3">Used Δ</th>
                    <th className="p-3">Note</th>
                  </tr>
                </thead>
                <tbody>
                  {overview.credit_history.map((entry) => (
                    <tr key={entry.id} className="border-t border-slate-100">
                      <td className="p-3">{entry.student_id}</td>
                      <td className="p-3">
                        {entry.category.replaceAll("_", " ")}
                      </td>
                      <td className="p-3">
                        {entry.event_type.replaceAll("_", " ")}
                      </td>
                      <td className="p-3">{entry.available_delta}</td>
                      <td className="p-3">{entry.reserved_delta}</td>
                      <td className="p-3">{entry.used_delta}</td>
                      <td className="p-3">{entry.note || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="rounded-lg bg-slate-50 p-4 text-slate-600">
              No credit ledger entries yet.
            </p>
          )}
        </section>
      )}

      {receipt && (
        <article
          aria-labelledby="receipt-title"
          className="rounded-xl border border-blue-200 bg-blue-50 p-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 id="receipt-title" className="text-xl font-semibold">
              Receipt {receipt.receipt_number}
            </h2>
            <button
              type="button"
              onClick={() => window.print()}
              className="rounded-lg border border-blue-300 px-3 py-2 font-semibold text-blue-800"
            >
              Print receipt
            </button>
          </div>
          <dl className="mt-4 grid gap-3 sm:grid-cols-2">
            <div>
              <dt className="text-sm text-slate-600">Invoice</dt>
              <dd className="font-medium">{receipt.invoice_number}</dd>
            </div>
            <div>
              <dt className="text-sm text-slate-600">Amount</dt>
              <dd className="font-medium">{money(receipt.amount)}</dd>
            </div>
            <div>
              <dt className="text-sm text-slate-600">Transaction</dt>
              <dd className="capitalize">
                {receipt.kind} via {receipt.method.toUpperCase()}
              </dd>
            </div>
            <div>
              <dt className="text-sm text-slate-600">Date</dt>
              <dd>{new Date(receipt.paid_at).toLocaleString()}</dd>
            </div>
          </dl>
          <h3 className="mt-4 font-semibold">Invoice line breakdown</h3>
          <p className="text-sm">These are invoice amounts, not an allocation of this payment.</p>
          <ul>{receipt.invoice_lines?.map((line) => (
            <li key={line.id}>{line.description} · {line.kind.replaceAll("_", " ")} · {line.tax_treatment.replaceAll("_", " ")} · Base {money(line.base_amount)} · GST {money(line.tax_amount)} · Total {money(line.total_amount)}</li>
          ))}</ul>
        </article>
      )}
    </section>
  );
}
