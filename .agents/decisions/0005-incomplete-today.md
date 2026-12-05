# Decision 0005: incomplete current day (2026-12-05, orchestrator)

Found in the integration trial: with `missing: zero`, every stat dropped each morning because today's inputs had no
data yet (FOCUS −20 delta). Rule added as CONTRACTS §7.1 item 12: on the current day, inputs without data are skipped, and a
stat with no data today keeps its window over the previous days. No interface change.
