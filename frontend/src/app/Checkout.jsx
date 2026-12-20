import { operationId } from "../api/operationId";
import { useEffect, useState } from "react";

// Host supplies the authenticated request function used elsewhere in the app.
export default function Checkout({ user, request }) {
  const [invoice, setInvoice] = useState("");
  const [amount, setAmount] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [gatewayOpen, setGatewayOpen] = useState(false);

  const [mode, setMode] = useState("");
  const [invoices, setInvoices] = useState([]);
  const [revision, refresh] = useState(0);
  useEffect(() => {
    let active = true;
    Promise.all([request("/billing/checkout/mode"), request("/billing/invoices")])
      .then(([config, rows]) => {
        if (!active) return;
        setMode(config.mode);
        setInvoices(rows.filter(row => Number(row.outstanding_amount) > 0 && !row.status.includes("refund")));
      })
      .catch(() => { if (active) setMode("error"); });
    return () => { active = false; };
  }, [request, revision]);
  function settled() {
    setInvoice("");
    setAmount("");
    refresh(n => n + 1);
  }

  async function pay(event) {
    event.preventDefault();
    if (busy || gatewayOpen) return;
    setBusy(true);
    setMessage("");
    try {
      // A reload can retry the same order without storing the invoice or amount.
      const input = new TextEncoder().encode(JSON.stringify([user.id, Number(invoice), Number(amount).toFixed(2)]));
      if (!globalThis.crypto?.subtle) {
        setMessage("Online checkout requires HTTPS. Please pay at the school desk.");
        return;
      }
      const digest = await crypto.subtle.digest("SHA-256", input);
      const attemptKey = "checkout:" + Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
      const key = sessionStorage.getItem(attemptKey) || operationId();
      sessionStorage.setItem(attemptKey, key);
      const order = await request("/billing/checkout/orders", {
        method: "POST", body: { invoice_id: Number(invoice), amount, idempotency_key: key },
      });
      if (order.status === "paid") { sessionStorage.removeItem(attemptKey); settled(); setMessage("Payment confirmed."); return; }
      if (!order.provider_order_id) { setMessage("Order creation is being checked. Retry this same invoice and amount later, or contact staff."); return; }
      if (order.provider === "sandbox") {
        const result = await request(`/billing/checkout/orders/${order.id}/confirm`, {
          method: "POST", body: { payment_id: `sandbox_${order.id}`, signature: "development-only" },
        });
        if (result.status === "paid") { sessionStorage.removeItem(attemptKey); settled(); }
        setMessage(result.status === "paid" ? "Development payment confirmed." : "Payment is pending.");
        return;
      }
      if (!window.Razorpay) {
        await new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = "https://checkout.razorpay.com/v1/checkout.js";
          script.onload = resolve;
          script.onerror = () => {
            script.remove();
            reject(new Error("Razorpay checkout could not load. Retry the same invoice and amount."));
          };
          document.head.appendChild(script);
        });
      }
      const checkout = new window.Razorpay({
        key: order.key_id, order_id: order.provider_order_id,
        amount: Math.round(Number(order.amount) * 100), currency: "INR",
        name: "FirstGear", description: `Invoice ${invoice}`,
        method: { upi: true, card: true, netbanking: false, wallet: false, emi: false, paylater: false },
        handler: async response => {
          try {
            const result = await request(`/billing/checkout/orders/${order.id}/confirm`, {
              method: "POST", body: { payment_id: response.razorpay_payment_id, signature: response.razorpay_signature },
            });
            if (result.status === "paid") { sessionStorage.removeItem(attemptKey); settled(); }
            setMessage(result.status === "paid" ? "Payment confirmed." : "Payment is pending confirmation.");
          } catch { setMessage("Payment confirmation is pending. Contact staff before paying again."); }
          finally { setGatewayOpen(false); }
        },
        modal: { ondismiss: () => {
          setGatewayOpen(false);
          setMessage("Checkout closed. To resume, choose the same invoice and amount.");
        } },
        prefill: { name: user?.fullName || "", email: user?.email || "" },
      });
      checkout.on("payment.failed", () => setMessage("Payment was unsuccessful. You can retry in Razorpay checkout."));
      checkout.open();
      setGatewayOpen(true);
    } catch (error) {
      setMessage(error?.message || "Checkout is unavailable. Contact staff before retrying.");
    } finally { setBusy(false); }
  }

  if (!mode) return <p role="status">Loading balances…</p>;
  if (mode === "error") return <p role="alert">Could not load balances. <button onClick={() => refresh(n => n + 1)}>Try again</button></p>;
  const selected = invoices.find(row => String(row.id) === invoice);
  return <section className="mx-auto max-w-xl space-y-4 rounded-xl border p-4">
    <h2 className="text-lg font-semibold">Outstanding invoices</h2>
    {mode === "manual" && <p>Pay at the school desk by cash, card or UPI. Quote the invoice number and ask for a receipt. Staff will record your payment.</p>}
    {mode === "sandbox" && <p>Development checkout records a simulated payment. No money will move.</p>}
    {mode === "razorpay" && <p>Razorpay test checkout. Use test payment details.</p>}
    {!invoices.length ? <p className="empty-state">No outstanding invoices.</p> :
      <form className="grid gap-4" onSubmit={pay}>
        <label>Invoice
          <select className="block w-full rounded-lg border p-3" required value={invoice} onChange={e => {
            setInvoice(e.target.value);
            setAmount(invoices.find(row => String(row.id) === e.target.value)?.outstanding_amount || "");
          }}>
            <option value="">Choose an invoice</option>
            {invoices.map(row => <option key={row.id} value={row.id}>{row.invoice_number} · ₹{row.outstanding_amount}</option>)}
          </select>
        </label>
        {selected && <p>{selected.course_name} · Balance ₹{selected.outstanding_amount}</p>}
        {mode !== "manual" && <>
          <label>Payment or instalment (₹)<input className="block w-full rounded-lg border p-3" required type="number" min="0.01" max={selected?.outstanding_amount} step="0.01" value={amount} onChange={e => setAmount(e.target.value)} /></label>
          <button className="rounded-lg bg-blue-700 p-3 text-white" type="submit" disabled={busy || gatewayOpen || !selected}>{gatewayOpen ? "Checkout open" : busy ? "Preparing…" : mode === "sandbox" ? "Simulate payment" : "Continue to payment"}</button>
        </>}
      </form>}
    {message && <p role="status">{message}</p>}
  </section>;
}
