import { useEffect, useState } from "react";

export function Connection() {
  const [state, setState] = useState(navigator.onLine ? "" : "offline");
  const [update, setUpdate] = useState(null);
  useEffect(() => {
    const offline = () => setState("offline");
    const online = () => setState("reconnected");
    const restored = (e) => {
      if (e.persisted) location.reload();
    };
    addEventListener("offline", offline);
    addEventListener("online", online);
    addEventListener("pageshow", restored);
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
      removeEventListener("pageshow", restored);
    };
  }, []);
  if (!state && !update) return null;
  return (
    <div className="connection" role="status">
      {state === "offline" ? (
        "Offline · Changes cannot be saved."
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
