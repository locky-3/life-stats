-- Daily aggregates per metric kind. Grain: (day, kind).
-- Units are fixed per kind for catalogue kinds; for custom.* kinds the most recent unit wins.

select
    day,
    kind,
    arg_max(unit, ts) as unit,
    sum(value) as sum,
    avg(value) as avg,
    min(value) as min,
    max(value) as max,
    count(*) as count
from {{ ref('stg_events') }}
group by day, kind
