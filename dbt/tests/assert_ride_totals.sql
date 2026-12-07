with staged as (
    select rider_type, count(*) as rides
    from {{ ref('stg_trips') }}
    group by rider_type
),
hourly as (
    select rider_type, sum(ride_count) as rides
    from {{ ref('fct_hourly_rides') }}
    group by rider_type
)

select coalesce(staged.rider_type, hourly.rider_type) as rider_type
from staged
full outer join hourly on staged.rider_type = hourly.rider_type
where staged.rides is distinct from hourly.rides
