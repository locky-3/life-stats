# Allow batched results from file imports

## Problem

The Apple Health brief asks for batches for large file imports.
`Connector.handle_push` currently returns one `list[Event]`, and core
validates that list before performing a single write. The workstream streams
the XML and aggregates dense samples hourly, but the result list still grows
with the number of normalized measurements.

## Proposed change

Add a file-import entry point that can yield bounded batches. Define in the
contract how a late parse failure affects batches already handed to core.
Core could stage batches and publish them together after validation if the
import must remain atomic.

## Impact

Core would own transaction and progress semantics. The Apple Health connector
could yield individual measurements in bounded batches and emit the hourly
and sleep aggregates after parsing. Existing JSON pushes could retain the
list interface. The API could continue to return a total accepted count.
