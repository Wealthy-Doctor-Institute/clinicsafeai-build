import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { initToken } from "./api.ts";
import { App } from "./App.tsx";
import "./styles.css";

// Opening the start-up address in a tab that already shows the screen changes only the "#" part,
// which does not reload the page: reload so the new token is read.
window.addEventListener("hashchange", () => {
  if (/token=/.test(window.location.hash)) window.location.reload();
});

const connected = initToken();
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App connected={connected} />
  </StrictMode>,
);
