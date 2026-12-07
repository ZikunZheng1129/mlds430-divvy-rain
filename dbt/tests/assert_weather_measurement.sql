select hour_local
from {{ ref('stg_weather_hourly') }}
where hour_local <> date_trunc('hour', hour_local)
   or (precipitation_flag = 'measured' and (precipitation_in is null or precipitation_in < 0))
   or (precipitation_flag in ('trace', 'missing') and precipitation_in is not null)
