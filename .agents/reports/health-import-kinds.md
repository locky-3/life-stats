# Apple Health overlap recovery

Use the same comma-separated `kinds` list for the range delete and the bounded export import.
For the standard Shortcuts recipes, use `steps,sleep,workout`. Distance, active energy, and
other excluded kinds keep their existing rows, including full totals for the cutover hour.

1. Pause the Shortcuts automations. Use the cutover configured in the Shortcuts history you
   plan to keep. Choose an Apple Health export that covers the history being repaired and
   contains all synced samples through the cutover.
2. Find the inclusive local dates of the overlapping export rows using the Statquest server's
   time zone. Include the wake-up day of any full export sleep session that straddles the cutover.
   Workouts are deleted by their start day, though the import uses their end time.
3. On the Statquest host, delete the affected export rows with `origin=export` to preserve the
   Shortcuts history. Set `STATQUEST_WEBHOOK_TOKEN` in your shell to the server's configured
   token. This example repairs December 8–10, 2026 in Warsaw with a cutover at 08:15 on December 8.

   ```sh
   curl --fail-with-body --request DELETE \
     --header "Authorization: Bearer ${STATQUEST_WEBHOOK_TOKEN}" \
     'http://127.0.0.1:8080/api/v1/connectors/apple_health/events?start=2026-12-08&end=2026-12-10&kinds=steps,sleep,workout&origin=export'
   ```

4. Upload the export with the same kinds and `until` set to the cutover. Encode the plus sign in
   the UTC offset as `%2B`. The import includes samples anchored exactly at the cutover. It uses
   step sample starts and sleep segment and workout ends. The upload can also upsert earlier
   export rows of the selected kinds from the same file.

   ```sh
   curl --fail-with-body --form 'file=@export.zip' \
     'http://127.0.0.1:8080/api/v1/connectors/apple_health/import?kinds=steps,sleep,workout&until=2026-12-08T08:15:00%2B01:00'
   ```

5. If any retained Shortcuts windows used a different cutover, prepare corrected payloads for
   the affected days and kinds before deleting their old Shortcuts rows. Use the same DELETE
   endpoint with `origin=shortcuts`, scope it to the days and kinds you can replay, and push the
   replacement windows and workouts. Historical replay can require adjusted recipe input
   dates because the scheduled recipes cover only recent windows. For sleep totals, scope the
   delete by the window's end day.
6. Wait for the dashboard recompute and verify the repaired totals. Resume the automations
   with the same cutover used for the repair.

## Verification

The API tests cover kind filtering with and without time bounds and reject invalid kinds
before reading the upload. The recovery test runs import, Shortcuts pushes, scoped deletion,
re-import, and dashboard recompute for steps, sleep, and workouts. It compares the full stored
distance and active energy rows before and after repair.

- `uv sync` installed the locked backend environment.
- `uv run ruff check .` passed. `uv run ruff format --check .` found 69 formatted files.
- `uv run mypy statquest` found no issues in 39 source files.
- `uv run pytest -q` passed 588 tests with two dependency deprecation warnings.
- `gitleaks detect --no-banner --redact` found no leaks.
