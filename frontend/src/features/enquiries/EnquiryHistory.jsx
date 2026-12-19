import { useCallback, useEffect, useState } from "react";
import WhatsAppSend from "../../app/WhatsAppSend";

export const CHANNELS = [
  ["call", "Phone call"],
  ["whatsapp", "WhatsApp"],
  ["sms", "SMS"],
  ["email", "Email"],
  ["walk_in", "Walk-in visit"],
  ["other", "Other"],
];
const OUTCOMES = [
  ["", "No outcome"],
  ["spoke", "Spoke to them"],
  ["no_answer", "No answer"],
  ["left_message", "Left a message"],
  ["callback_requested", "Asked for a callback"],
  ["sent", "Message sent"],
  ["received", "Message received"],
];
const KIND_LABEL = {
  created: "Lead recorded",
  contact: "Contact logged",
  import: "Provider message",
  updated: "Details edited",
  closed: "Lead closed",
  reopened: "Lead reopened",
  converted: "Lead converted",
};
const label = (pairs, value) => pairs.find(([key]) => key === value)?.[1] || value;
const when = (value) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));

function describe(event) {
  const parts = [KIND_LABEL[event.kind] || event.kind];
  if (event.channel) parts.push(label(CHANNELS, event.channel));
  if (event.direction) parts.push(event.direction === "inbound" ? "from lead" : "to lead");
  return parts.join(" · ");
}

function changeText(event) {
  const changes = event.details?.changes;
  if (!changes) return null;
  return Object.entries(changes)
    .map(([field, [from, to]]) => `${field.replaceAll("_", " ")}: ${from ?? "empty"} → ${to ?? "empty"}`)
    .join("; ");
}

const blank = { channel: "call", direction: "outbound", outcome: "", summary: "", follow_up_at: "" };

export default function EnquiryHistory({ enquiry, request, onChanged }) {
  const [events, setEvents] = useState({ items: [], total: 0, page: 1, page_size: 10 });
  const [form, setForm] = useState(blank);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [saving, setSaving] = useState(false);
  const [pageNumber, setPageNumber] = useState(1);
  const canSchedule = enquiry.status === "open";

  const load = useCallback(async () => {
    const data = await request(`/enquiries/${enquiry.id}/history?page=${pageNumber}&page_size=10`);
    setEvents(data);
  }, [enquiry.id, pageNumber, request]);

  useEffect(() => {
    load().catch((loadError) => setError(loadError.message || "Could not load the history."));
  }, [load]);

  const submit = async (event) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    setSaved("");
    try {
      await request(`/enquiries/${enquiry.id}/contacts`, {
        method: "POST",
        body: {
          channel: form.channel,
          direction: form.direction,
          outcome: form.outcome || null,
          summary: form.summary,
          follow_up_at: form.follow_up_at ? new Date(form.follow_up_at).toISOString() : null,
        },
      });
      setForm(blank);
      setSaved("Contact logged.");
      setPageNumber(1);
      await load();
      onChanged?.();
    } catch (submitError) {
      setError(submitError.message || "Could not log the contact.");
    } finally {
      setSaving(false);
    }
  };

  const titleId = `history-${enquiry.id}`;
  return (
    <section aria-labelledby={titleId} className="mt-4 rounded-lg bg-slate-50 p-4">
      <h4 id={titleId} className="font-semibold">
        History and contact log for {enquiry.name}
      </h4>
      {error && (
        <p role="alert" className="mt-2 rounded border border-red-200 bg-red-50 p-2 text-sm text-red-800">
          {error}
        </p>
      )}
      {saved && (
        <p role="status" className="mt-2 rounded border border-emerald-200 bg-emerald-50 p-2 text-sm text-emerald-800">
          {saved}
        </p>
      )}
      {enquiry.source === "whatsapp" && enquiry.phone && (
        <WhatsAppSend
          enquiryId={enquiry.id}
          name={enquiry.name}
          onSent={() => {
            setPageNumber(1);
            load().catch(() => {});
            onChanged?.();
          }}
        />
      )}
      <form onSubmit={submit} className="mt-3 grid gap-3 sm:grid-cols-3" aria-label={`Log a contact with ${enquiry.name}`}>
        <label className="grid gap-1 text-sm font-medium">
          Channel
          <select
            value={form.channel}
            onChange={(e) => setForm({ ...form, channel: e.target.value })}
            className="rounded-md border border-slate-300 bg-white px-3 py-2"
          >
            {CHANNELS.map(([value, text]) => (
              <option key={value} value={value}>{text}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Direction
          <select
            value={form.direction}
            onChange={(e) => setForm({ ...form, direction: e.target.value })}
            className="rounded-md border border-slate-300 bg-white px-3 py-2"
          >
            <option value="outbound">We contacted them</option>
            <option value="inbound">They contacted us</option>
          </select>
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Outcome
          <select
            value={form.outcome}
            onChange={(e) => setForm({ ...form, outcome: e.target.value })}
            className="rounded-md border border-slate-300 bg-white px-3 py-2"
          >
            {OUTCOMES.map(([value, text]) => (
              <option key={value} value={value}>{text}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm font-medium sm:col-span-3">
          What was discussed
          <textarea
            required
            rows="2"
            maxLength={2000}
            value={form.summary}
            onChange={(e) => setForm({ ...form, summary: e.target.value })}
            className="rounded-md border border-slate-300 px-3 py-2"
          />
        </label>
        {canSchedule && (
          <label className="grid gap-1 text-sm font-medium">
            Next callback <span className="font-normal text-slate-500">(optional)</span>
            <input
              type="datetime-local"
              value={form.follow_up_at}
              onChange={(e) => setForm({ ...form, follow_up_at: e.target.value })}
              className="rounded-md border border-slate-300 px-3 py-2"
            />
          </label>
        )}
        <div className="flex items-end">
          <button
            type="submit"
            disabled={saving || !form.summary.trim()}
            className="rounded-md bg-blue-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            {saving ? "Saving…" : "Log contact"}
          </button>
        </div>
      </form>

      <ol className="mt-4 divide-y divide-slate-200" aria-label="Enquiry history">
        {events.items.map((event) => (
          <li key={event.id} className="py-3 text-sm">
            <div className="flex flex-wrap justify-between gap-2">
              <span className="font-medium">{describe(event)}</span>
              <time dateTime={event.occurred_at} className="text-slate-500">{when(event.occurred_at)}</time>
            </div>
            {event.outcome && <p className="text-slate-600">{label(OUTCOMES, event.outcome)}</p>}
            {event.summary && <p className="mt-1 whitespace-pre-wrap text-slate-700">{event.summary}</p>}
            {changeText(event) && <p className="mt-1 text-slate-600">{changeText(event)}</p>}
            {event.details?.linked_to_existing && (
              <p className="mt-1 text-slate-600">Received again from {event.provider}; added to this lead.</p>
            )}
            <p className="mt-1 text-xs text-slate-500">
              {[event.actor_name && `by ${event.actor_name}`, event.provider && `via ${event.provider.replaceAll("_", " ")}`]
                .filter(Boolean)
                .join(" · ") || "System"}
            </p>
          </li>
        ))}
        {!events.items.length && <li className="py-3 text-sm text-slate-500">No history yet.</li>}
      </ol>
      {events.total > events.page_size && (
        <nav aria-label="History pages" className="mt-2 flex items-center justify-between text-sm">
          <button
            type="button"
            disabled={pageNumber <= 1}
            onClick={() => setPageNumber((n) => n - 1)}
            className="rounded-md border border-slate-300 px-3 py-1 disabled:opacity-40"
          >
            Newer
          </button>
          <span className="text-slate-600">{events.total} entries</span>
          <button
            type="button"
            disabled={pageNumber * events.page_size >= events.total}
            onClick={() => setPageNumber((n) => n + 1)}
            className="rounded-md border border-slate-300 px-3 py-1 disabled:opacity-40"
          >
            Older
          </button>
        </nav>
      )}
    </section>
  );
}
