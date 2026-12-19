/** Accept a JSON array, one JSON object, or `{"records": [...]}` as exported by a provider. */
export function parseRecords(text) {
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("The pasted text is not valid JSON.");
  }
  const records = Array.isArray(data) ? data : Array.isArray(data?.records) ? data.records : data ? [data] : [];
  if (!records.length || records.some((item) => item === null || typeof item !== "object" || Array.isArray(item))) {
    throw new Error("Provide a list of lead records (JSON objects).");
  }
  if (records.length > 200) throw new Error("Import at most 200 records at a time.");
  return records;
}
