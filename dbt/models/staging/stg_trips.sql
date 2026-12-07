with typed as (
    select
        nullif(trim(ride_id), '') as ride_id,
        to_timestamp_ntz(started_at) as started_at_local,
        lower(trim(member_casual)) as rider_type
    from {{ source('raw', 'divvy_trips') }}
)

-- Identical repeated extracts count once. The unique ride_id test flags conflicts.
select distinct
    ride_id,
    rider_type,
    started_at_local,
    date_trunc('hour', started_at_local) as hour_local
from typed
where started_at_local >= '{{ var("start_date") }}'::timestamp_ntz
  and started_at_local < '{{ var("end_date_exclusive") }}'::timestamp_ntz
