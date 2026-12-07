-- Average counts per hour give each observed hour the same weight.
-- Unknown precipitation cannot establish a wet or dry hour.
with rush as (
    select
        rider_type,
        sum(iff(weather_condition = 'Dry', 1, 0)) as dry_hours,
        sum(iff(weather_condition = 'Wet', 1, 0)) as wet_hours,
        sum(iff(weather_condition = 'Unknown', 1, 0)) as unknown_hours,
        avg(iff(weather_condition = 'Dry', ride_count, null)) as dry_mean,
        avg(iff(weather_condition = 'Wet', ride_count, null)) as wet_mean
    from {{ ref('fct_hourly_rides') }}
    where is_weekday and is_evening_rush
    group by rider_type
)
select *,
       100.0 * (wet_mean - dry_mean) / nullif(dry_mean, 0) as percent_change
from rush
order by rider_type
