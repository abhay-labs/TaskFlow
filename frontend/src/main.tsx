import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "@/app/App";
import "@/index.css";

try {
  const stored = window.localStorage.getItem("taskflow_theme");
  const prefersDark =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  const resolved =
    stored === "dark" || (stored === "system" && prefersDark) ? "dark" : "light";
  document.documentElement.classList.toggle("dark", resolved === "dark");
} catch {
  // Ignore storage restrictions
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
