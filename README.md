# Chicago Divvy ridership in wet and dry weather

This MLDS 430 data warehousing project compares member and casual trip starts during Chicago's weekday evening rush (5–7 p.m.) from July through September 2025.

| Rider group | Trips per dry hour | Trips per wet hour | Change |
|---|---:|---:|---:|
| Casual | 931.0 | 388.7 | −58.3% |
| Member | 1,657.4 | 1,000.5 | −39.6% |

The comparison covers 126 dry hours and 6 wet hours. The wet hours fell on four dates. Rain was measured at Midway Airport, so these figures describe the observed quarter and may differ across neighborhoods.

## Run the dashboard

Use Python 3.11 or later. The included hourly export lets you explore both charts without a Snowflake account.

```sh
python -m pip install -r requirements.txt
python -m streamlit run app/dashboard.py
```

The bar chart compares evening ridership. Switch **Dry** to **Wet** to see how the hourly profile changes for each rider group.

## Rebuild the data

1. Python downloads the monthly trip files and hourly precipitation observations. [Divvy trip data](https://divvybikes.com/system-data) · [Iowa Environmental Mesonet API](https://mesonet.agron.iastate.edu/request/hourlyprecip.phtml)
2. The loader writes the raw data to Snowflake. dbt builds the tables `stg_trips`, `stg_weather_hourly`, and `fct_hourly_rides`. The final table has one row per local hour and rider group, including hours with zero trips.
3. The Streamlit app reads the exported table. A positive rainfall measurement or trace counts as wet. A measured zero counts as dry. Missing observations are excluded from wet/dry comparisons.

Set `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PRIVATE_KEY_PATH`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, and `SNOWFLAKE_DATABASE`. The role needs permission to create the project schemas. Run the following commands from the project folder.

```sh
python pipeline/trips.py
python pipeline/weather.py
python pipeline/warehouse.py
python pipeline/verify_snapshot.py
```

The Snowflake run passed all 21 dbt tests. An independent calculation from 2,268,266 eligible trips matched all 4,416 exported rows across all eight fields. [Validation results](data/processed/local_validation.json)
