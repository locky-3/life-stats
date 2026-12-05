import { lazy, Suspense } from "react";
import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import { BrowserRouter, Route, Routes } from "react-router";
import { Layout } from "./components/Layout";
import { LoadingPanel } from "./components/QueryState";
import { CharacterSheetPage } from "./pages/CharacterSheet";
import { StatBreakdownPage } from "./pages/StatBreakdown";
import { QuestsPage } from "./pages/Quests";
import { ConnectorsPage } from "./pages/Connectors";
import { NotFoundPage } from "./pages/NotFound";

// Heavy pages (charts, code editor) are split into their own chunks.
const HistoryPage = lazy(() => import("./pages/History"));
const RulesPage = lazy(() => import("./pages/Rules"));

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<CharacterSheetPage />} />
        <Route path="stats/:statId" element={<StatBreakdownPage />} />
        <Route
          path="history"
          element={
            <Suspense fallback={<LoadingPanel label="Loading history…" />}>
              <HistoryPage />
            </Suspense>
          }
        />
        <Route path="quests" element={<QuestsPage />} />
        <Route path="connectors" element={<ConnectorsPage />} />
        <Route
          path="rules"
          element={
            <Suspense fallback={<LoadingPanel label="Loading rules editor…" />}>
              <RulesPage />
            </Suspense>
          }
        />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export function App({ queryClient }: { queryClient: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
