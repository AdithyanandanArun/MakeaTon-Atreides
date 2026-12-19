import { operationId } from "../api/operationId";
import { useEffect, useRef, useState } from "react";
import { apiRequest } from "../api/client";

export const api = (path, options) => apiRequest("/api/v1" + path, options);
export const title = (key) =>
  key.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
export const when = (value) =>
  new Date(value).toLocaleString("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  });
export const today = () =>
  new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Kolkata" }).format(
    new Date(),
  );
export const money = (value) =>
  Number(value).toLocaleString("en-IN", { style: "currency", currency: "INR" });
export function useData(path) {
  const [result, set] = useState({});
  const [rev, refresh] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api(path, { signal: controller.signal })
      .then((data) => set({ path, data }))
      .catch((e) => {
        if (!controller.signal.aborted) set({ path, error: e.message });
      });
    return () => controller.abort();
  }, [path, rev]);
  const reload = () => refresh((n) => n + 1);
  const { error, data } = result.path === path ? result : {};
  return [
    data,
    reload,
    error ? (
      <p role="alert">
        {error} <button onClick={reload}>Retry</button>
      </p>
    ) : data == null && path ? (
      <p role="status">Loading…</p>
    ) : null,
  ];
}

export function Heading({ label, children }) {
  return (
    <header className="desk-head">
      <div>
        <p className="eyebrow">FirstGear / Workspace</p>
        <h1>{label}</h1>
      </div>
      {children}
    </header>
  );
}

export function Panel({ label, children, open = false }) {
  return (
    <details className="desk-panel" open={open}>
      <summary>{label}</summary>
      <div>{children}</div>
    </details>
  );
}

export function Field({
  name,
  label,
  type = "text",
  choices,
  value,
  optional = false,
  ...props
}) {
  const common = { name, required: !optional, defaultValue: value, ...props };
  return (
    <label>
      {label || title(name)}
      {optional && " (optional)"}
      {choices ? (
        <select {...common}>
          {choices.map((o) =>
            Array.isArray(o) ? (
              <option key={o[0]} value={o[0]}>
                {o[1]}
              </option>
            ) : (
              <option key={o} value={o}>
                {title(o)}
              </option>
            ),
          )}
        </select>
      ) : (
        <input type={type} {...common} />
      )}
    </label>
  );
}

// Reuse a mutation key on retries of the same payload until the server acknowledges it.
export function Action({
  path,
  method = "POST",
  label,
  children,
  prepare = (x) => x,
  onDone,
  unique = false,
  confirmText,
  reset = false,
}) {
  const [pending, busy] = useState(false);
  const [notice, set] = useState(null);
  const last = useRef({});
  async function submit(e) {
    e.preventDefault();
    if (pending || (confirmText && !confirm(confirmText))) return;
    const form = e.currentTarget;
    busy(true);
    set(null);
    try {
      const values = {};
      for (const [key, v] of new FormData(form)) {
        if (v === "") continue;
        const type = form.elements.namedItem(key)?.type;
        values[key] =
          type === "datetime-local"
            ? new Date(v).toISOString()
            : type === "number"
              ? Number(v)
              : v;
      }
      const target = typeof path === "function" ? path(values) : path;
      const body = prepare(values, form);
      if (unique) {
        const signature = JSON.stringify([target, body]);
        if (last.current.signature !== signature)
          last.current = { signature, key: operationId() };
        body.idempotency_key = last.current.key;
      }
      const result = await api(target, {
        method,
        body: method === "DELETE" ? undefined : body,
      });
      last.current = {};
      set({ message: "Saved" });
      if (reset) form.reset();
      onDone?.(result);
    } catch (e) {
      set({
        error: true,
        message:
          e.details?.map?.((v) => v.field + " " + v.message).join(", ") ||
          e.message,
      });
    } finally {
      busy(false);
    }
  }
  return (
    <form className="desk-form" onSubmit={submit} onChange={() => set(null)}>
      {children}
      <button className="primary" disabled={pending}>
        {pending ? "Saving…" : label}
      </button>
      {notice && (
        <p role={notice.error ? "alert" : "status"}>{notice.message}</p>
      )}
    </form>
  );
}
