import { useEffect, useId, useState } from "react";
import { apiRequest } from "../api/client";

const ROLE_NAMES = {
  student: "Learner",
  parent: "Parent",
  instructor: "Instructor",
  manager: "Manager",
  technical_staff: "Office staff",
  administrator: "Owner",
};

/**
 * Type-to-search field that resolves a human choice to an ID, so nobody types raw IDs.
 * `search(query, signal)` returns [{ id, text, hint }]. `onChange` gets the id or null.
 * Pass `name` to submit the id through a plain <form> (a hidden input carries it).
 * Reset it by changing its React `key` after a successful save.
 */
export function SearchPicker({ label, search, onChange, optional = false, placeholder, name, help }) {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState([]);
  const [chosen, setChosen] = useState(null);
  const [failed, setFailed] = useState(false);
  const listId = useId();

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => {
      search(chosen ? "" : query.trim(), controller.signal)
        .then((rows) => {
          setFailed(false);
          setOptions(rows);
        })
        .catch((error) => {
          if (!controller.signal.aborted) setFailed(error.status !== 0);
        });
    }, 200);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, chosen]); // eslint-disable-line react-hooks/exhaustive-deps

  function update(next) {
    setQuery(next);
    const match = options.find((o) => o.text === next) || null;
    setChosen(match);
    onChange?.(match ? match.id : null);
  }

  return (
    <label className="search-picker">
      <span>
        {label}
        {optional && <small> (optional)</small>}
      </span>
      <input
        type="search"
        list={listId}
        value={chosen ? chosen.text : query}
        onChange={(event) => update(event.target.value)}
        placeholder={placeholder || "Start typing a name"}
        autoComplete="off"
        required={!optional}
        aria-invalid={query && !chosen ? "true" : undefined}
      />
      {name && <input type="hidden" name={name} value={chosen ? chosen.id : ""} />}
      <datalist id={listId}>
        {options.map((o) => (
          <option key={o.id} value={o.text}>
            {o.hint}
          </option>
        ))}
      </datalist>
      {failed ? (
        <small className="picker-hint">Search isn't available for your role.</small>
      ) : query && !chosen ? (
        <small className="picker-hint">Pick a match from the list.</small>
      ) : (
        help && <small className="picker-hint">{help}</small>
      )}
    </label>
  );
}

/** Pick a person from the account directory (office roles). `roles` limits the results. */
export default function PersonPicker({ roles, ...props }) {
  const search = (query, signal) => {
    const params = new URLSearchParams({ page_size: "100", active: "true" });
    if (query) params.set("q", query);
    if (roles?.length === 1) params.set("role", roles[0]);
    return apiRequest("/api/v1/auth/directory?" + params, { signal }).then((page) =>
      page.items
        .filter((p) => !roles || roles.includes(p.role))
        .map((p) => ({ id: p.operations_id, text: `${p.display_name} · ${p.email}`, hint: ROLE_NAMES[p.role] || p.role })),
    );
  };
  return <SearchPicker placeholder="Name or email" {...props} search={search} />;
}

/** Pick an open enquiry by the lead's name or phone (office roles). */
export function EnquiryPicker(props) {
  const search = (query, signal) => {
    const params = new URLSearchParams({ page_size: "50", status: "open" });
    if (query) params.set("q", query);
    return apiRequest("/api/v1/enquiries?" + params, { signal }).then((page) =>
      (page.items || page).map((e) => ({ id: e.id, text: `${e.name} · ${e.phone}`, hint: "Open enquiry" })),
    );
  };
  return <SearchPicker placeholder="Name or phone" {...props} search={search} />;
}
