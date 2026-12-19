// Mount the React app in the HTML document.
import { createRoot } from "react-dom/client";
import { App } from "./app/App";

const root = document.getElementById("root");
if (!root) {
  throw new Error("React mount point is missing");
}

createRoot(root).render(<App />);
