# Review of ws-connectors-b by orchestrator (round 1) — head 1e2a429

Read alongside `ws-connectors-b-by-claude.md` (round 1, REQUEST_CHANGES). I agree with all three required fixes:
the sleep-session split violates CONTRACTS §3.1 (sleep counts toward the day it ends) and directly skews the
default `sleep_deprived` debuff; one bad record aborting a multi-GB import is unacceptable UX; the Shortcuts
double-count makes STR wrong for every Apple Watch owner following our own docs.

In addition I make one of Claude's suggestions required: a Spotify play of a local file (no track id) must not
fail the whole pull — skip or synthesise a stable id from the play timestamp, with a test.

Recommended (not required): range-check Shortcuts values (reject negative / absurd values with a clear indexed
error); offload or chunk the bare-XML parse so the event loop never stalls > ~200 ms on very large exports.

VERDICT: REQUEST_CHANGES
1. Apple Health sleep: merge segments of one night across short awake gaps (e.g. gaps ≤ 2 h, documented), so the whole session is anchored to the day it ends; un-xfail Claude's test.
2. Apple Health import: skip (and count/report) individual malformed records — unknown units, bad numbers, end < start — instead of aborting the whole import; support `Cal`/`cal`/`yd` conversions; un-xfail Claude's test.
3. Shortcuts: prevent iPhone+Watch double counting (documented aggregated shortcut and/or optional `source` field folded into the dedupe id), with docs and a test.
4. Spotify: a local-file play without a track id must not fail the pull; test it.

---

# Round 2 (orchestrator) — head ad834dd

Read `_sleep_events` (2 h session gap, asleep-only minutes, overlap counted once, identity from session bounds)
and the Claude round-2 edge-case tests (consecutive nights, afternoon nap, iPhone+Watch overlap, DST night).
All four required fixes are in. Accepted limitations (documented, non-blocking): an evening nap within 2 h of
bedtime merges into the night; a partial earlier import of a night followed by a fuller one yields a second
session id (full-history exports are unaffected); bare-XML imports of ~1 GB may stall the loop briefly.

VERDICT: APPROVE
