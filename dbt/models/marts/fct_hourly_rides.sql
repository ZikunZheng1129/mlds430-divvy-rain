{% set start = modules.datetime.date.fromisoformat(var('start_date')) %}
{% set end = modules.datetime.date.fromisoformat(var('end_date_exclusive')) %}
{% set hours = (end - start).days * 24 %}

with calendar as (
    select
        dateadd(hour, row_number() over (order by seq4()) - 1,
                '{{ start }}'::timestamp_ntz) as hour_local
    from table(generator(rowcount => {{ hours }}))
),
rider_types as (
    select column1::varchar as rider_type
    from values ('member'), ('casual')
),
ride_counts as (
    select hour_local, rider_type, count(*) as ride_count
    from {{ ref('stg_trips') }}
    group by hour_local, rider_type
)

select
    calendar.hour_local,
    rider_types.rider_type,
    coalesce(ride_counts.ride_count, 0) as ride_count,
    weather.precipitation_in,
    coalesce(weather.precipitation_flag, 'missing') as precipitation_flag,
    coalesce(weather.weather_condition, 'Unknown') as weather_condition,
    dayofweekiso(calendar.hour_local) <= 5 as is_weekday,
    hour(calendar.hour_local) in (17, 18) as is_evening_rush
from calendar
cross join rider_types
left join ride_counts
    on calendar.hour_local = ride_counts.hour_local
   and rider_types.rider_type = ride_counts.rider_type
left join {{ ref('stg_weather_hourly') }} as weather
    on calendar.hour_local = weather.hour_local
