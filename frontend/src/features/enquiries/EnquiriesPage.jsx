import { useCallback, useEffect, useState } from "react";
import EnquiryHistory from "./EnquiryHistory";
import EnquiryImport from "./EnquiryImport";
import PersonPicker from "../../components/PersonPicker";
import { humanize } from "../../utils/format";

const SOURCES = [
  ["walk_in", "Walk-in"],
  ["phone", "Phone"],
  ["whatsapp", "WhatsApp"],
  ["parent", "Parent"],
  ["website", "Website"],
  ["referral", "Referral"],
  ["social_media", "Social media"],
  ["other", "Other"],
];

const sourceLabel = (value) =>
  SOURCES.find(([key]) => key === value)?.[1] || value;

function localDateTimeValue(value) {
  if (!value) return "";
  const date = new Date(value);
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}

function formatDate(value) {
  if (!value) return "Not scheduled";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

export default function EnquiriesPage({ user, request }) {
  const [page, setPage] = useState({
    items: [],
    page: 1,
    page_size: 20,
    total: 0,
  });
  const [reminders, setReminders] = useState([]);
  const [report, setReport] = useState({
    total: 0,
    converted: 0,
    conversion_rate: 0,
    by_source: [],
  });
  const [sourceFilter, setSourceFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("open");
  const [search, setSearch] = useState("");
  const [appliedSearch, setAppliedSearch] = useState("");
  const [matches, setMatches] = useState([]);
  const [historyFor, setHistoryFor] = useState(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [pickerKey, setPickerKey] = useState(0);
  const [form, setForm] = useState({
    name: "",
    phone: "",
    email: "",
    source: "walk_in",
    source_detail: "",
    follow_up_at: "",
    notes: "",
  });

  const canManage = user?.role === "manager" || user?.role === "staff";

  const loadData = useCallback(async () => {
    const params = new URLSearchParams({
      page: String(page.page),
      page_size: String(page.page_size),
    });
    if (statusFilter) params.set("status", statusFilter);
    if (sourceFilter) params.set("source", sourceFilter);
    if (appliedSearch.trim()) params.set("q", appliedSearch.trim());
    const [list, callbackData, conversionData] = await Promise.all([
      request(`/enquiries?${params.toString()}`),
      request("/enquiries/reminders?page_size=100"),
      request("/enquiries/conversions/by-source"),
    ]);
    setPage(list);
    setReminders(callbackData.items || []);
    setReport(conversionData);
  }, [page.page, page.page_size, appliedSearch, sourceFilter, statusFilter, request]);

  // Search as the desk types, but not on every keystroke.
  useEffect(() => {
    const timer = setTimeout(() => setAppliedSearch(search), 300);
    return () => clearTimeout(timer);
  }, [search]);

  // Warn about an existing enquiry for the same phone or email before a duplicate is saved.
  useEffect(() => {
    const phoneDigits = form.phone.replace(/\D/g, "");
    const email = form.email.trim();
    if (!canManage || (phoneDigits.length < 5 && !email.includes("@"))) {
      setMatches([]);
      return undefined;
    }
    const timer = setTimeout(() => {
      const params = new URLSearchParams();
      if (phoneDigits.length >= 5) params.set("phone", form.phone.trim());
      if (email.includes("@")) params.set("email", email);
      request(`/enquiries/matches?${params.toString()}`)
        .then(setMatches)
        .catch(() => setMatches([]));
    }, 400);
    return () => clearTimeout(timer);
  }, [canManage, form.phone, form.email, request]);

  useEffect(() => {
    if (!canManage) return;
    loadData().catch((loadError) =>
      setError(loadError.message || "Could not load enquiries."),
    );
  }, [canManage, loadData]);

  const submitLead = async (event) => {
    event.preventDefault();
    setError("");
    setMessage("");
    try {
      await request("/enquiries", {
        method: "POST",
        body: {
          ...form,
          email: form.email.trim() || null,
          source_detail: form.source_detail.trim() || null,
          notes: form.notes.trim() || null,
          follow_up_at: form.follow_up_at
            ? new Date(form.follow_up_at).toISOString()
            : null,
        },
      });
      setPickerKey((k) => k + 1);
      setForm({
        name: "",
        phone: "",
        email: "",
        source: "walk_in",
        source_detail: "",
        follow_up_at: "",
        notes: "",
      });
      setPage((current) => ({ ...current, page: 1 }));
      setMessage("Enquiry saved.");
      await loadData();
    } catch (submitError) {
      setError(submitError.message || "Could not save the enquiry.");
    }
  };

  const updateLead = async (id, body, confirmation) => {
    setBusyId(id);
    setError("");
    setMessage("");
    try {
      await request(`/enquiries/${id}`, { method: "PATCH", body });
      setMessage(confirmation);
      await loadData();
    } catch (updateError) {
      setError(updateError.message || "Could not update the enquiry.");
    } finally {
      setBusyId(null);
    }
  };

  const convertLead = async (id, kind) => {
    setBusyId(id);
    setError("");
    setMessage("");
    try {
      await request(`/enquiries/${id}/convert`, {
        method: "POST",
        body: { kind },
      });
      setMessage(
        `Lead converted to ${kind === "trial" ? "a trial" : "a direct enrolment"} using the student profile.`,
      );
      await loadData();
    } catch (convertError) {
      setError(convertError.message || "Could not convert this lead.");
    } finally {
      setBusyId(null);
    }
  };

  if (!canManage) {
    return (
      <section aria-labelledby="enquiries-title">
        <h2 id="enquiries-title" className="text-3xl font-bold">
          Enquiries
        </h2>
        <p className="mt-4 text-slate-600">
          Enquiry management is available to staff and managers.
        </p>
      </section>
    );
  }

  return (
    <section aria-labelledby="enquiries-title" className="space-y-8">
      <header>
        <h2 id="enquiries-title" className="sr-only">
          Enquiries
        </h2>
        <p className="mt-2 text-slate-600">
          Record walk-ins and calls, set a callback, and turn a lead into a
          trial or enrolment.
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
      {message && (
        <p
          role="status"
          className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-emerald-800"
        >
          {message}
        </p>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(18rem,1fr)]">
        <article className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <h2 className="text-xl font-semibold">Record a new lead</h2>
          <p className="mt-1 text-sm text-slate-600">
            Calls can be logged manually; no telephony connection is required.
          </p>
          {matches.length > 0 && (
            <div
              role="status"
              className="mt-4 rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900"
            >
              <p className="font-semibold">
                This phone or email already has {matches.length === 1 ? "an enquiry" : "enquiries"}:
              </p>
              <ul className="mt-1 list-disc pl-5">
                {matches.map((item) => (
                  <li key={item.id}>
                    {item.name} · {item.phone} · {item.status} ·{" "}
                    <button
                      type="button"
                      className="underline"
                      onClick={() => {
                        setStatusFilter("");
                        setSearch(item.phone);
                        setAppliedSearch(item.phone);
                        setHistoryFor(item.id);
                      }}
                    >
                      Open its history instead
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <form
            onSubmit={submitLead}
            className="mt-5 grid gap-4 sm:grid-cols-2"
          >
            <label className="grid gap-1 text-sm font-medium">
              Name
              <input
                required
                maxLength={160}
                value={form.name}
                onChange={(event) =>
                  setForm({ ...form, name: event.target.value })
                }
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium">
              Phone
              <input
                required
                type="tel"
                minLength={5}
                maxLength={32}
                value={form.phone}
                onChange={(event) =>
                  setForm({ ...form, phone: event.target.value })
                }
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium">
              <span>Email <span className="font-normal text-slate-500">(optional)</span></span>
              <input
                type="email"
                value={form.email}
                onChange={(event) =>
                  setForm({ ...form, email: event.target.value })
                }
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium">
              Source
              <select
                value={form.source}
                onChange={(event) =>
                  setForm({ ...form, source: event.target.value })
                }
                className="rounded-md border border-slate-300 bg-white px-3 py-2"
              >
                {SOURCES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            {[
              [
                "vehicle_preference",
                "Vehicle",
                ["undecided", "two_wheeler", "four_wheeler", "both"],
              ],
              [
                "licence_status",
                "Licence status",
                ["unknown", "none", "learner", "driving"],
              ],
            ].map(([k, title, options]) => (
              <label key={k} className="grid gap-1 text-sm font-medium">
                {title}
                <select
                  className="rounded-md border px-3 py-2"
                  value={form[k] || ""}
                  onChange={(e) =>
                    setForm({ ...form, [k]: e.target.value || null })
                  }
                >
                  <option value="">Not provided</option>
                  {options.map((v) => (
                    <option key={v} value={v}>
                      {humanize(v)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            {[
              ["timing_preference", "Preferred lesson times", "e.g. weekday mornings"],
              ["pickup_preference", "Pickup area", "e.g. Aundh, near the station"],
            ].map(([k, title, hint]) => (
              <label key={k} className="grid gap-1 text-sm font-medium">
                <span>
                  {title} <span className="font-normal text-slate-500">(optional)</span>
                </span>
                <input
                  className="rounded-md border border-slate-300 px-3 py-2"
                  placeholder={hint}
                  value={form[k] || ""}
                  onChange={(e) => setForm({ ...form, [k]: e.target.value || null })}
                />
              </label>
            ))}
            <PersonPicker
              key={pickerKey}
              label="Assign to"
              optional
              roles={["manager", "technical_staff", "administrator"]}
              placeholder="Staff name"
              onChange={(id) => setForm((current) => ({ ...current, assigned_to_id: id }))}
            />
            <label className="grid gap-1 text-sm font-medium">
              <span>Source details <span className="font-normal text-slate-500">(optional)</span></span>
              <input
                maxLength={160}
                placeholder="Campaign, referrer, location…"
                value={form.source_detail}
                onChange={(event) =>
                  setForm({ ...form, source_detail: event.target.value })
                }
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium">
              <span>Callback reminder <span className="font-normal text-slate-500">(optional)</span></span>
              <input
                type="datetime-local"
                value={form.follow_up_at}
                onChange={(event) =>
                  setForm({ ...form, follow_up_at: event.target.value })
                }
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm font-medium sm:col-span-2">
              <span>Notes <span className="font-normal text-slate-500">(optional)</span></span>
              <textarea
                rows="3"
                maxLength={4000}
                value={form.notes}
                onChange={(event) =>
                  setForm({ ...form, notes: event.target.value })
                }
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <div className="sm:col-span-2">
              <button
                type="submit"
                className="rounded-md bg-blue-700 px-4 py-2 font-semibold text-white hover:bg-blue-800"
              >
                Save enquiry
              </button>
            </div>
          </form>
        </article>

        <aside
          aria-labelledby="reminders-title"
          className="self-start rounded-xl border border-amber-200 bg-amber-50 p-6"
        >
          <h2 id="reminders-title" className="text-xl font-semibold">
            Callback reminders
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Due or overdue, plus callbacks due in the next 24 hours.
          </p>
          {reminders.length ? (
            <ul className="mt-4 divide-y divide-amber-200">
              {reminders.map((item) => (
                <li key={item.id} className="py-3 first:pt-0 last:pb-0">
                  <p className="font-semibold">{item.name}</p>
                  <a
                    className="text-sm text-blue-800 underline"
                    href={`tel:${item.phone}`}
                  >
                    {item.phone}
                  </a>
                  <p className="text-sm text-slate-700">
                    {formatDate(item.follow_up_at)}
                  </p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-4 text-sm text-slate-600">
              No callbacks due soon.
            </p>
          )}
        </aside>
      </div>

      <article
        aria-labelledby="conversion-report-title"
        className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 id="conversion-report-title" className="text-xl font-semibold">
              Conversions by source
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              {report.converted} of {report.total} leads converted (
              {Math.round(report.conversion_rate * 100)}%).
            </p>
          </div>
          <div className="flex gap-6 text-sm">
            <span>
              <strong>{report.total}</strong> total leads
            </span>
            <span>
              <strong>{report.converted}</strong> converted
            </span>
          </div>
        </div>
        <div className="mt-4 overflow-x-auto" role="region" aria-label="Conversions by source" tabIndex={0}>
          <table className="w-full min-w-[32rem] border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-slate-600">
                <th scope="col" className="py-2 pr-4">
                  Source
                </th>
                <th scope="col" className="py-2 pr-4">
                  Leads
                </th>
                <th scope="col" className="py-2 pr-4">
                  Converted
                </th>
                <th scope="col" className="py-2">
                  Conversion rate
                </th>
              </tr>
            </thead>
            <tbody>
              {report.by_source.length ? (
                report.by_source.map((row) => (
                  <tr key={row.source} className="border-b border-slate-100">
                    <th scope="row" className="py-2 pr-4 font-medium">
                      {sourceLabel(row.source)}
                    </th>
                    <td className="py-2 pr-4">{row.total}</td>
                    <td className="py-2 pr-4">{row.converted}</td>
                    <td className="py-2">
                      {Math.round(row.conversion_rate * 100)}%
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan="4" className="py-4 text-slate-500">
                    No enquiries recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </article>

      <EnquiryImport request={request} onImported={loadData} />

      <article className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 className="text-xl font-semibold">Lead register</h2>
            <p className="mt-1 text-sm text-slate-600">
              {page.total} matching enquiries
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <label className="grid gap-1 text-sm">
              Search
              <input
                type="search"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setPage((current) => ({ ...current, page: 1 }));
                }}
                placeholder="Name, phone, email"
                className="rounded-md border border-slate-300 px-3 py-2"
              />
            </label>
            <label className="grid gap-1 text-sm">
              Source
              <select
                value={sourceFilter}
                onChange={(event) => {
                  setSourceFilter(event.target.value);
                  setPage((current) => ({ ...current, page: 1 }));
                }}
                className="rounded-md border border-slate-300 bg-white px-3 py-2"
              >
                <option value="">All sources</option>
                {SOURCES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-1 text-sm">
              Status
              <select
                value={statusFilter}
                onChange={(event) => {
                  setStatusFilter(event.target.value);
                  setPage((current) => ({ ...current, page: 1 }));
                }}
                className="rounded-md border border-slate-300 bg-white px-3 py-2"
              >
                <option value="open">Open</option>
                <option value="closed">Closed</option>
                <option value="converted">Converted</option>
                <option value="">All statuses</option>
              </select>
            </label>
          </div>
        </div>
        <div className="mt-5 space-y-4">
          {page.items.length ? (
            page.items.map((item) => (
              <EnquiryCard
                key={item.id}
                item={item}
                busy={busyId === item.id}
                onUpdate={updateLead}
                onConvert={convertLead}
                request={request}
                historyOpen={historyFor === item.id}
                onToggleHistory={() =>
                  setHistoryFor((current) => (current === item.id ? null : item.id))
                }
                onChanged={loadData}
              />
            ))
          ) : (
            <p className="rounded-lg bg-slate-50 p-5 text-slate-600">
              No enquiries match those filters.
            </p>
          )}
        </div>
        <nav
          aria-label="Enquiry pages"
          className="mt-5 flex items-center justify-between"
        >
          <button
            type="button"
            disabled={page.page <= 1}
            onClick={() =>
              setPage((current) => ({ ...current, page: current.page - 1 }))
            }
            className="rounded-md border border-slate-300 px-3 py-2 disabled:opacity-40"
          >
            Previous
          </button>
          <span className="text-sm text-slate-600">
            Page {page.page} · {page.total} leads
          </span>
          <button
            type="button"
            disabled={page.page * page.page_size >= page.total}
            onClick={() =>
              setPage((current) => ({ ...current, page: current.page + 1 }))
            }
            className="rounded-md border border-slate-300 px-3 py-2 disabled:opacity-40"
          >
            Next
          </button>
        </nav>
      </article>
    </section>
  );
}

function EnquiryCard({ item, busy, onUpdate, onConvert, request, historyOpen, onToggleHistory, onChanged }) {
  const [followUp, setFollowUp] = useState(
    localDateTimeValue(item.follow_up_at),
  );
  const converted = item.status === "converted";
  return (
    <article className="rounded-lg border border-slate-200 p-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold">{item.name}</h3>
            <span className="rounded-full bg-slate-100 px-2 py-1 text-xs capitalize text-slate-700">
              {item.status}
            </span>
          </div>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm">
            <a href={`tel:${item.phone}`} className="text-blue-800 underline">
              {item.phone}
            </a>
            {item.email && (
              <a
                href={`mailto:${item.email}`}
                className="text-blue-800 underline"
              >
                {item.email}
              </a>
            )}
            <span>
              {sourceLabel(item.source)}
              {item.source_detail ? ` · ${item.source_detail}` : ""}
            </span>
          </div>
          {item.notes && (
            <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">
              {item.notes}
            </p>
          )}
          {converted && (
            <p className="mt-2 text-sm font-medium text-emerald-800">
              Converted to {item.converted_kind} · Student #
              {item.converted_student_id}
            </p>
          )}
        </div>
        {!converted && (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy || item.status === "closed"}
              onClick={() => onConvert(item.id, "trial")}
              className="rounded-md bg-blue-700 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              Convert to trial
            </button>
            <button
              type="button"
              disabled={busy || item.status === "closed"}
              onClick={() => onConvert(item.id, "enrolment")}
              className="rounded-md border border-blue-700 px-3 py-2 text-sm font-semibold text-blue-800 disabled:opacity-50"
            >
              Direct enrolment
            </button>
          </div>
        )}
      </div>
      <button
        type="button"
        aria-expanded={historyOpen}
        onClick={onToggleHistory}
        className="mt-3 rounded-md border border-slate-300 px-3 py-2 text-sm"
      >
        {historyOpen ? "Hide history" : "History and contact log"}
      </button>
      {historyOpen && <EnquiryHistory enquiry={item} request={request} onChanged={onChanged} />}
      {!converted && (
        <div className="mt-4 flex flex-wrap items-end gap-3 border-t border-slate-100 pt-3">
          <label className="grid gap-1 text-sm">
            Callback reminder
            <input
              type="datetime-local"
              value={followUp}
              onChange={(event) => setFollowUp(event.target.value)}
              className="rounded-md border border-slate-300 px-3 py-2"
            />
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              onUpdate(
                item.id,
                {
                  follow_up_at: followUp
                    ? new Date(followUp).toISOString()
                    : null,
                },
                "Callback reminder updated.",
              )
            }
            className="rounded-md border border-slate-300 px-3 py-2 text-sm disabled:opacity-50"
          >
            Save callback
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              onUpdate(
                item.id,
                { status: item.status === "closed" ? "open" : "closed" },
                item.status === "closed"
                  ? "Enquiry reopened."
                  : "Enquiry closed.",
              )
            }
            className="rounded-md px-3 py-2 text-sm text-slate-700 underline disabled:opacity-50"
          >
            {item.status === "closed" ? "Reopen lead" : "Close lead"}
          </button>
          {item.follow_up_at && (
            <time
              className="ml-auto text-xs text-slate-500"
              dateTime={item.follow_up_at}
            >
              Next callback: {formatDate(item.follow_up_at)}
            </time>
          )}
        </div>
      )}
    </article>
  );
}
