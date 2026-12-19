import { useEffect, useState } from "react";

export function Connection() {
  const [state, setState] = useState(navigator.onLine ? "" : "offline");
  const [update, setUpdate] = useState(null);
  useEffect(() => {
    const offline = () => setState("offline");
    const online = () => setState("reconnected");
    addEventListener("offline", offline);
    addEventListener("online", online);
    if ("serviceWorker" in navigator && import.meta.env.PROD) {
      navigator.serviceWorker
        .register("/sw.js")
        .then((reg) => {
          const check = () => {
            if (reg.waiting && navigator.serviceWorker.controller)
              setUpdate(reg.waiting);
          };
          check();
          reg.addEventListener("updatefound", () =>
            reg.installing?.addEventListener("statechange", check),
          );
        })
        .catch(() => setState("unavailable"));
    }
    return () => {
      removeEventListener("offline", offline);
      removeEventListener("online", online);
    };
  }, []);
  if (!state && !update) return null;
  return (
    <div className="connection" role="status">
      {state === "offline" ? (
        "Offline · Changes cannot be sent. Assessment drafts stay in this tab."
      ) : state === "unavailable" ? (
        "Offline support unavailable."
      ) : (
        <>
          {state
            ? "Connection restored. Refresh to check the latest records."
            : "An update is ready. Finish any edits before refreshing."}
          <button
            onClick={() => {
              if (!update) return location.reload();
              navigator.serviceWorker.addEventListener(
                "controllerchange",
                () => location.reload(),
                { once: true },
              );
              update.postMessage("activate");
            }}
          >
            Refresh
          </button>
        </>
      )}
    </div>
  );
}
