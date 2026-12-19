import { useEffect, useState } from "react";
import { parseRecords } from "./importRecords";

const STATUS_TEXT = {
  created: "New enquiry",
  duplicate_reference: "Already imported",
  duplicate_contact: "Added to existing enquiry",
  rejected: "Rejected",
};

export default function EnquiryImport({ request, onImported }) {
  const [providers, setProviders] = useState([]);
  const [provider, setProvider] = useState("");
  const [text, setText] = useState("");
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    request("/enquiries/imports/providers")
      .then((list) => {
        setProviders(list);
        setProvider((current) => current || list[0]?.key || "");
      })
      .catch((loadError) => setError(loadError.message || "Could not load import providers."));
  }, [request]);

  const readFile = async (event) => {
    const file = event.target.files?.[0];
    if (file) setText(await file.text());
  };

  const submit = async (event) => {
    event.preventDefault();
    if (busy) return;
    setError("");
    setResult(null);
    let records;
    try {
      records = parseRecords(text);
    } catch (parseError) {
      setError(parseError.message);
      return;
    }
    setBusy(true);
    try {
      const outcome = await request("/enquiries/imports", { method: "POST", body: { provider, records } });
      setResult(outcome);
      onImported?.();
    } catch (importError) {
      setError(importError.message || "The import failed. Nothing was lost; you can safely run it again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <summary className="cursor-pointer text-xl font-semibold">Import leads from a provider</summary>
      <p className="mt-2 text-sm text-slate-600">
        Paste or upload records exported from your website form, WhatsApp Business, lead ads or a spreadsheet. Records
        already imported, or for someone who already has an open enquiry, are not duplicated.
      </p>
      <form onSubmit={submit} className="mt-4 grid gap-3">
        <label className="grid gap-1 text-sm font-medium">
          Provider
          <select
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-3 py-2"
          >
            {providers.map((item) => (
              <option key={item.key} value={item.key}>{item.label}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-sm font-medium">
          JSON file <span className="font-normal text-slate-500">(optional)</span>
          <input type="file" accept="application/json,.json" onChange={readFile} />
        </label>
        <label className="grid gap-1 text-sm font-medium">
          Records (JSON)
          <textarea
            required
            rows="6"
            value={text}
            onChange={(e) => setText(e.target.value)}
            spellCheck={false}
            placeholder='[{"external_id": "r1", "name": "Asha", "phone": "98450 11223"}]'
            className="rounded-md border border-slate-300 px-3 py-2 font-mono text-sm"
          />
        </label>
        {error && (
          <p role="alert" className="rounded border border-red-200 bg-red-50 p-2 text-sm text-red-800">{error}</p>
        )}
        <div>
          <button
            type="submit"
            disabled={busy || !provider || !text.trim()}
            className="rounded-md bg-blue-700 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            {busy ? "Importing…" : "Import records"}
          </button>
        </div>
      </form>
      {result && (
        <div className="mt-4" role="status">
          <p className="font-medium">
            {result.created} created · {result.duplicates} duplicate · {result.rejected} rejected
          </p>
          <div className="mt-2 overflow-x-auto" role="region" aria-label="Import results" tabIndex={0}>
            <table className="w-full min-w-[28rem] border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 text-slate-600">
                  <th scope="col" className="py-2 pr-4">Row</th>
                  <th scope="col" className="py-2 pr-4">Result</th>
                  <th scope="col" className="py-2">Details</th>
                </tr>
              </thead>
              <tbody>
                {result.rows.map((row) => (
                  <tr key={row.index} className="border-b border-slate-100">
                    <td className="py-2 pr-4">{row.index + 1}</td>
                    <td className="py-2 pr-4">{STATUS_TEXT[row.status] || row.status}</td>
                    <td className="py-2">
                      {[row.enquiry_id && `Enquiry #${row.enquiry_id}`, row.message, ...row.warnings]
                        .filter(Boolean)
                        .join(" · ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </details>
  );
}
