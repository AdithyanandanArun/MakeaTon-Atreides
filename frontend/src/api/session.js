// Share session changes only, never account details or tokens.
const channel =
  typeof BroadcastChannel === "function"
    ? new BroadcastChannel("firstgear-session")
    : null;
export function announceSessionChange() {
  if (channel) channel.postMessage("changed");
  else {
    try {
      localStorage.setItem("firstgear-session-change", String(Date.now()));
    } catch {
      /* Storage may be disabled by the browser. */
    }
  }
}
export function observeSessionChange(onChange) {
  const storage = (event) => {
    if (event.key === "firstgear-session-change") onChange();
  };
  channel?.addEventListener("message", onChange);
  window.addEventListener("storage", storage);
  return () => {
    channel?.removeEventListener("message", onChange);
    window.removeEventListener("storage", storage);
  };
}
