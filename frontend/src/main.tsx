import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { createQueryClient } from "./api/hooks";
import "./styles/index.css";

async function start() {
  if (import.meta.env.VITE_MOCK_API === "1") {
    const { enableMockApi } = await import("./mocks/browser");
    enableMockApi();
  }
  const root = document.getElementById("root");
  if (!root) throw new Error("#root element missing");
  createRoot(root).render(
    <StrictMode>
      <App queryClient={createQueryClient()} />
    </StrictMode>,
  );
}

void start();
