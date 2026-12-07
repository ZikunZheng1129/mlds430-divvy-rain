-- Both groups need at least one comparable observed hour in each condition.
select rider_type
from {{ ref('fct_hourly_rides') }}
where is_weekday and is_evening_rush
group by rider_type
having coalesce(count_if(weather_condition = 'Wet'), 0) = 0
    or coalesce(count_if(weather_condition = 'Dry'), 0) = 0
