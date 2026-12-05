import { setupServer } from "msw/node";
import { createHandlers, createMockState, type MockState } from "../mocks/handlers";

/** A fixed "today" keeps fixture-derived assertions deterministic. */
export const TEST_TODAY = "2026-12-05";

let state: MockState = createMockState({ today: TEST_TODAY });
export const server = setupServer(...createHandlers(state));

export function mockState(): MockState {
  return state;
}

/** Fresh in-memory state for every test (handlers close over the state object, so mutate it in place). */
export function resetMockServer(): void {
  const fresh = createMockState({ today: TEST_TODAY });
  Object.assign(state, fresh);
  state = state as MockState;
}
