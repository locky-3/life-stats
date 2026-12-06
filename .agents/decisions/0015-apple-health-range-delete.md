# 0015 — Repair overlapping Apple Health exports and Shortcuts pushes

Apple Health exports store hourly totals, sleep sessions and individual workouts. Shortcuts
can report the same samples under different identities. Replace an overlapping export by
deleting the affected rows and re-importing the export up to the Shortcuts cutover.

Range deletion uses the configured local calendar dates and the same metric anchors as daily
aggregation. Sleep uses its end when present, and other kinds use their start. DuckDB converts
each event's anchor to its local date, which covers both short and long daylight saving days.
The transaction updates the connector's event count, and deleting any rows requests the usual
debounced recompute.

Deletion uses the existing webhook bearer check and the UI write origin guard. The documented
push-only proxy leaves deletion on the local UI API. Deletion works for historical rows even
when Apple Health ingestion is disabled. To distinguish origins, reconstruct the Shortcuts hash
from each row's kind and UTC interval, including its value for single samples. The two
Shortcuts hash formats are distinct from the export identity formats, so supported historical
rows can be classified without a migration or identity changes.

The upload filter applies `since < anchor <= until` to individual samples before aggregation.
Sleep segments and workouts use sample end. Steps and other quantities use sample start.
Shortcuts recipes use strict **is after** at the cutover, so the export owns samples anchored
at the exact same instant. An in-progress sample goes entirely to the side selected by its
anchor. This partition assumes the export has synced all samples through the cutover and the
Shortcuts recipes cover later samples. Shortcuts still controls its other window boundaries
and replay limits.

Bucketing or merging the surviving samples can replace an hourly total or produce a different
sleep session ID. An import performs upserts. Remove old export rows in the affected range
before rebuilding them with different bounds.

## Amendment

Export imports accept the same optional `kinds=a,b` filter as range deletion. Use the same
list for both operations and set `until` to the Shortcuts cutover. The importer skips excluded
kinds before bucketing or merging, so full cutover-hour totals for export-only kinds such as
`distance` and `active_energy` survive the repair.

See [the Apple Health contract](../../CONTRACTS.md#apple-health-export-and-shortcuts).
