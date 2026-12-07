with typed as (
    select
        nullif(trim(station_id), '') as station_id,
        to_timestamp_ntz(hour_local) as hour_local,
        cast(precipitation_in as number(10,4)) as precipitation_in,
        lower(trim(precipitation_flag)) as precipitation_flag
    from {{ source('raw', 'hourly_weather') }}
)

select distinct
    station_id,
    hour_local,
    precipitation_in,
    precipitation_flag,
    case
        when precipitation_flag = 'trace' then 'Wet'
        when precipitation_flag = 'measured' and precipitation_in > 0 then 'Wet'
        when precipitation_flag = 'measured' and precipitation_in = 0 then 'Dry'
        else 'Unknown'
    end as weather_condition
from typed
where hour_local >= '{{ var("start_date") }}'::timestamp_ntz
  and hour_local < '{{ var("end_date_exclusive") }}'::timestamp_ntz
