import { useState } from "react";

// Host supplies the authenticated request function used elsewhere in the app.
export default function Checkout({ user, request }) {
  const [invoice, setInvoice] = useState("");
  const [amount, setAmount] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function pay(event) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      // A reload can retry the same order without storing the invoice or amount.
      const input = new TextEncoder().encode(JSON.stringify([user.id, Number(invoice), Number(amount).toFixed(2)]));
      const digest = await crypto.subtle.digest("SHA-256", input);
      const attemptKey = "checkout:" + Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
      const key = sessionStorage.getItem(attemptKey) || crypto.randomUUID();
      sessionStorage.setItem(attemptKey, key);
      const order = await request("/billing/checkout/orders", {
        method: "POST", body: { invoice_id: Number(invoice), amount, idempotency_key: key },
      });
      if (order.status === "paid") { sessionStorage.removeItem(attemptKey); setMessage("Payment confirmed."); return; }
      if (!order.provider_order_id) { setMessage("Order creation is being checked. Retry this same invoice and amount later, or contact staff."); return; }
      if (order.provider === "sandbox") {
        const result = await request(`/billing/checkout/orders/${order.id}/confirm`, {
          method: "POST", body: { payment_id: `sandbox_${order.id}`, signature: "development-only" },
        });
        if (result.status === "paid") sessionStorage.removeItem(attemptKey);
        setMessage(result.status === "paid" ? "Development payment confirmed." : "Payment is pending.");
        return;
      }
      if (!window.Razorpay) {
        await new Promise((resolve, reject) => {
          const script = document.createElement("script");
          script.src = "https://checkout.razorpay.com/v1/checkout.js";
          script.onload = resolve;
          script.onerror = reject;
          document.head.appendChild(script);
        });
      }
      const checkout = new window.Razorpay({
        key: order.key_id, order_id: order.provider_order_id,
        name: "FirstGear", description: `Invoice ${invoice}`,
        method: { upi: true, card: true, netbanking: false, wallet: false, emi: false, paylater: false },
        handler: async response => {
          try {
            const result = await request(`/billing/checkout/orders/${order.id}/confirm`, {
              method: "POST", body: { payment_id: response.razorpay_payment_id, signature: response.razorpay_signature },
            });
            if (result.status === "paid") sessionStorage.removeItem(attemptKey);
            setMessage(result.status === "paid" ? "Payment confirmed." : "Payment is pending confirmation.");
          } catch { setMessage("Payment confirmation is pending. Contact staff before paying again."); }
        },
        modal: { ondismiss: () => setMessage("Checkout closed. The order remains pending.") },
        prefill: { name: user?.fullName || "", email: user?.email || "" },
      });
      checkout.open();
    } catch (error) {
      setMessage(error?.message || "Checkout is unavailable. Contact staff before retrying.");
    } finally { setBusy(false); }
  }

  return <section>
    <h2>Pay an invoice</h2>
    <p>Pay the full balance or enter a partial amount. UPI, including Google Pay, and cards are available through hosted checkout.</p>
    <form onSubmit={pay}>
      <label>Invoice ID <input required type="number" min="1" value={invoice} onChange={e => setInvoice(e.target.value)} /></label>
      <label>Amount (₹) <input required type="number" min="0.01" step="0.01" value={amount} onChange={e => setAmount(e.target.value)} /></label>
      <button type="submit" disabled={busy}>{busy ? "Preparing…" : "Continue to payment"}</button>
    </form>
    {message && <p role="status">{message}</p>}
  </section>;
}
