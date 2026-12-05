-- One row per raw event plus `day`: the local calendar date (var `tz`) of `ts`,
-- or of `end_ts` for end-anchored kinds (CONTRACTS.md §3.1), e.g. sleep -> wake-up day.
{%- set end_kinds = var('end_anchored_kinds', []) %}

select
    source,
    source_event_id,
    kind,
    ts,
    end_ts,
    value,
    unit,
    attributes,
    cast(
        timezone(
            {{ statquest_quote(var('tz')) }},
            case
                {%- if end_kinds %}
                when kind in ({% for k in end_kinds %}{{ statquest_quote(k) }}{{ ", " if not loop.last }}{% endfor %})
                    and end_ts is not null then end_ts
                {%- endif %}
                else ts
            end
        ) as date
    ) as day
from {{ source('statquest', 'raw_events') }}
