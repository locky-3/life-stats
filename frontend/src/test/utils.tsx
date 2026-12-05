import type { ReactElement } from "react";
import { render } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { AppRoutes } from "../App";
import { createQueryClient } from "../api/hooks";

export function renderRoute(path: string) {
  const client = createQueryClient({ retry: false });
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[path]}>
          <AppRoutes />
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

export function renderWithClient(ui: ReactElement) {
  const client = createQueryClient({ retry: false });
  return { client, ...render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>) };
}
