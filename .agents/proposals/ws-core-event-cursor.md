# Composite cursor for event pagination

`EventsPage.next_before` currently contains only `ts`. A strict `before` query skips any remaining rows
at that timestamp, such as when a batch of webhook or health events shares its sample time. Including
the boundary timestamp repeats rows and can trap callers on the same page.

Add an optional opaque cursor that stores `(ts, source, source_event_id)` and keeps the existing
`before` parameter for timestamp filtering. The backend would return the cursor for the last item
and use the same three fields for sorting and bounds. Update `api/schemas.py` and
`frontend/src/api/types.ts` together. The frontend events client would pass the new cursor between pages.
Connectors and the engine would require no changes.

Core currently uses the contracted exclusive timestamp cursor and deterministic tie ordering.
