import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// Latin subsets only: keeps the CSS small and every font file local (works offline).
import "@fontsource/geist-sans/latin-400.css";
import "@fontsource/geist-sans/latin-500.css";
import "@fontsource/geist-sans/latin-600.css";
import "@fontsource/inter/latin-400.css";
import "@fontsource/geist-mono/latin-400.css";
import "@fontsource/geist-mono/latin-500.css";
import "./neon-dusk.css";
import "./app.css";
import "./donna.css";
import "./wa.css";
import "./boards.css";
import App from "./App";
import AuthGate from "./components/Auth";
import { ToastProvider } from "./components/ui";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ToastProvider>
      <AuthGate>{(me, signOut) => <App key={me?.id ?? "local"} me={me} onSignOut={signOut} />}</AuthGate>
    </ToastProvider>
  </StrictMode>,
);
