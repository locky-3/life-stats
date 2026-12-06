# Apple Health range deletion and bounded imports

Apple Health rows can be deleted by inclusive local date, optional metric kinds and origin.
Deletion uses the existing webhook bearer token and the same browser origin guard as other
local writes. It updates the connector's event count, requests the debounced recompute after
a change, and logs only the number of deleted rows. The stored Shortcuts hashes support origin
selection for both historical and new rows.

Export imports accept `since` (exclusive) and `until` (inclusive). The filter uses the start
of step and other quantity samples and the end of sleep segments and workouts. Filtering
happens before hourly bucketing or sleep session building. The exact cutover instant belongs to
the export, consistent with the guide's strict **is after** filter in Shortcuts.

## Verification

- `uv sync` resolved and installed the locked backend environment.
- `uv run ruff check .` passed. `uv run ruff format --check .` reported 69 formatted files.
- `uv run mypy statquest` reported no issues in 39 source files.
- `uv run pytest -q` passed 582 tests. It emitted two dependency deprecation warnings from
  FastAPI telemetry and Starlette TestClient.
- `gitleaks detect --no-banner --redact` found no leaks.
- The API tests cover both Warsaw DST transitions, overnight sleep and cross-midnight workouts,
  source isolation, bearer and origin checks, recompute scheduling, repeat deletion, and import
  bounds. The dbt integration test observes 500 steps with overlapping sources and 300 steps
  after scoped deletion and re-import.

## Guide notes

1. Pause the Shortcuts automations while repairing history. Identify the cutover used by the
   Shortcuts data you plan to keep, and use an export that includes all synced samples through
   that instant. Keep the same cutover in the recipes to preserve their window identities.
2. Find the inclusive local-day range containing the affected export rows for the overlapping
   kinds. Include the wake-up day of any full imported sleep session that straddles the cutover,
   even when this is the day after the cutover. Workouts are deleted by their start day even
   though the import bound uses their end. Shortcuts sleep totals are dated by the window end.
3. On the Statquest host, use `origin=export` to remove those rows and retain the compatible
   Shortcuts history. Set `STATQUEST_WEBHOOK_TOKEN` in the shell to the server's configured
   token before calling delete. In this example the affected Apple Health rows are dated
   December 8–10, 2026, and the cutover is December 8 at 15:43 local time in Warsaw.

   ```sh
   curl --fail-with-body --request DELETE \
     --header "Authorization: Bearer ${STATQUEST_WEBHOOK_TOKEN}" \
     'http://127.0.0.1:8080/api/v1/connectors/apple_health/events?start=2026-12-08&end=2026-12-10&kinds=steps,sleep,workout&origin=export'
   ```

4. Re-import the ZIP with that same instant as `until`. The `%2B` encodes the plus sign in
   `+01:00`. The upload can restore deleted history through the cutover and can upsert earlier
   export rows from the same file.

   ```sh
   curl --fail-with-body --form 'file=@export.zip' \
     'http://127.0.0.1:8080/api/v1/connectors/apple_health/import?until=2026-12-08T15:43:00%2B01:00'
   ```

5. Resume the recipes after verifying the recomputed totals. If the original Shortcuts data
   includes samples through the selected cutover, plan to replay those affected Shortcuts
   windows from Health using the corrected cutover. Delete those Shortcuts rows with
   `origin=shortcuts` and the local days and kinds that will be replayed. Then replay the
   corrected windows and individual workouts. For older dates, adjust the recipes' input dates
   or send the rebuilt payloads directly. The standard automations cover only their recent
   windows. Retain the old rows until the replacement payloads are available.
