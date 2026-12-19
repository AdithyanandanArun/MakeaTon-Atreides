import { useEffect, useId, useState } from "react";
import { api } from "./Desk";

// One status request per page load; office roles only (others get 403 and see nothing).
let statusRequest = null;
function loadStatus() {
  statusRequest ??= api("/integrations/whatsapp/status").catch(() => null);
  return statusRequest;
}

export function useWhatsAppStatus() {
  const [status, setStatus] = useState(null);
  useEffect(() => {
    let live = true;
    loadStatus().then((value) => live && setStatus(value));
    return () => {
      live = false;
    };
  }, []);
  return status;
}

// The API client hides server text, so explain the documented failure statuses here.
const FAILURES = {
  409: "WhatsApp didn't accept this message. The learner may not have opted in, the number may be invalid, the 24-hour reply window may have closed, or the access token may have expired.",
  503: "WhatsApp sending isn't configured for this school.",
  404: "This learner or enquiry no longer exists.",
};

/** Send a WhatsApp message to a consenting learner or reply to an enquiry via the Cloud API. */
export default function WhatsAppSend({ studentId, enquiryId, name, onSent }) {
  const status = useWhatsAppStatus();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(null);
  const id = useId();
  if (!status?.sending_enabled) return null;

  async function submit(event) {
    event.preventDefault();
    if (busy || text.trim().length < 2) return;
    setBusy(true);
    setNotice(null);
    try {
      const target = studentId ? { student_id: studentId } : { enquiry_id: enquiryId };
      const result = await api("/integrations/whatsapp/messages", {
        method: "POST",
        body: { ...target, text: text.trim() },
      });
      const ok = result.status !== "skipped";
      setNotice({
        error: !ok,
        message: ok
          ? result.status === "sent"
            ? "WhatsApp message sent."
            : "WhatsApp message queued for delivery."
          : result.detail || "Message was not sent.",
      });
      if (ok) {
        setText("");
        onSent?.(result);
      }
    } catch (error) {
      setNotice({ error: true, message: FAILURES[error.status] || error.message || "WhatsApp message failed." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="desk-form whatsapp-send" onSubmit={submit} aria-label={`Send WhatsApp to ${name}`}>
      <label htmlFor={id}>WhatsApp {name}</label>
      <textarea
        id={id}
        rows={2}
        maxLength={1000}
        required
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setNotice(null);
        }}
        placeholder={enquiryId ? "Reply to their WhatsApp enquiry…" : "Message this learner on WhatsApp…"}
      />
      {status.template && studentId && (
        <small>Sent with the approved “{status.template}” template.</small>
      )}
      <button className="primary" disabled={busy || text.trim().length < 2}>
        {busy ? "Sending…" : "Send WhatsApp"}
      </button>
      {notice && <p role={notice.error ? "alert" : "status"}>{notice.message}</p>}
    </form>
  );
}
