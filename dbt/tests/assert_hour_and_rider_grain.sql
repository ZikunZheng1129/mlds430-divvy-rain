{% set start = modules.datetime.date.fromisoformat(var('start_date')) %}
{% set end = modules.datetime.date.fromisoformat(var('end_date_exclusive')) %}
{% set expected_hours = (end - start).days * 24 %}

with hourly as (
    select
        hour_local,
        count(*) as rows_in_hour,
        count_if(rider_type = 'member') as member_rows,
        count_if(rider_type = 'casual') as casual_rows
    from {{ ref('fct_hourly_rides') }}
    group by hour_local
)

select 'hours or rider pairs' as failed_check
from hourly
having count(*) <> {{ expected_hours }}
    or count_if(rows_in_hour <> 2 or member_rows <> 1 or casual_rows <> 1) > 0
