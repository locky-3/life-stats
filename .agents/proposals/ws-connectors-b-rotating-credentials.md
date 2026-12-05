# Persist rotated OAuth credentials before event retrieval

## Problem

The Strava refresh endpoint can invalidate the previous refresh token as soon
as it returns a new one. The connector contract only returns state with a
successful `PullResult`. If a later API call or database write fails and the
process exits before another successful pull, core can retain an invalid token
even though the OAuth exchange succeeded.

## Proposed change

Provide a core-owned persistence operation for private connector credentials
that is independent of cursor and event writes. Let a pull await that operation
before it fetches events. Keep private credentials out of public connector
metadata, sync output, and logs.

## Impact

Core would own credential storage and failure handling. The connector contract
would expose the operation and Strava would call it when a token rotates.
Other connectors could continue using the existing cursor contract. For this
workstream, the replacement token stays in the connector instance after a
fetch failure and is included in state on a successful pull. Reauthorizing
and updating the environment recovers a token lost on process exit.
