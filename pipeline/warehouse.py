"""Load the official CSV snapshots, build Snowflake tables with dbt, and export the mart."""

import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import snowflake.connector
import yaml


ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
TRIP_COLUMNS = (
    "ride_id rideable_type started_at ended_at start_station_name start_station_id "
    "end_station_name end_station_id start_lat start_lng end_lat end_lng member_casual"
).split()
WEATHER_COLUMNS = "station_id hour_local precipitation_in precipitation_flag".split()
MODELS = ["STG_TRIPS", "STG_WEATHER_HOURLY", "FCT_HOURLY_RIDES"]


def safe_identifier(value):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", value):
        raise ValueError(f"Invalid unquoted Snowflake identifier: {value}")
    return value.upper()


def connection_config():
    # The local profile provides authentication and compute only. The project's schemas
    # are separate from prior assignments. Explicit environment settings take priority.
    settings = {}
    profile_file = Path(os.environ.get("DBT_USER_PROFILES_DIR", "~/.dbt")).expanduser() / "profiles.yml"
    if profile_file.is_file():
        profiles = yaml.safe_load(profile_file.read_text()) or {}
        profile_name = os.environ.get("DIVVY_AUTH_PROFILE", "wiki_dbt_project")
        profile = profiles.get(profile_name, {})
        settings = profile.get("outputs", {}).get(profile.get("target"), {})
    required = ["account", "user", "private_key_path", "role", "warehouse"]
    auth = {k: os.environ.get(f"SNOWFLAKE_{k.upper()}") or settings.get(k) for k in required}
    missing = [k for k, v in auth.items() if not v]
    if missing:
        raise SystemExit("Set these Snowflake environment variables: " +
                         ", ".join("SNOWFLAKE_" + k.upper() for k in missing))
    auth["private_key_path"] = str(Path(auth["private_key_path"]).expanduser())
    database = safe_identifier(os.environ.get("SNOWFLAKE_DATABASE", "FIVETRAN"))
    mart_schema = safe_identifier(os.environ.get("SNOWFLAKE_SCHEMA", "DIVVY_ANALYTICS"))
    raw_database = safe_identifier(os.environ.get("SNOWFLAKE_RAW_DATABASE", database))
    raw_schema = safe_identifier(os.environ.get("SNOWFLAKE_RAW_SCHEMA", "DIVVY_RAW"))
    env = os.environ.copy()
    env.update({"SNOWFLAKE_" + k.upper(): str(v) for k, v in auth.items()})
    env.update(SNOWFLAKE_DATABASE=database, SNOWFLAKE_SCHEMA=mart_schema,
               SNOWFLAKE_RAW_DATABASE=raw_database, SNOWFLAKE_RAW_SCHEMA=raw_schema,
               DBT_SEND_ANONYMOUS_USAGE_STATS="false")
    kwargs = dict(auth)
    kwargs["private_key_file"] = kwargs.pop("private_key_path")
    kwargs.update(database=database, login_timeout=15, network_timeout=30,
                  session_parameters={"QUERY_TAG": "MLDS430_DIVVY_RAIN"})
    return kwargs, env, f"{raw_database}.{raw_schema}", f"{database}.{mart_schema}"


def load_inputs(cur, raw_schema, sources):
    # Publish the raw tables together only after every source loads and validates.
    cur.execute(f"create schema if not exists {raw_schema}")
    cur.execute(f"use schema {raw_schema}")
    cur.execute("create temporary stage DIVVY_LOAD_STAGE")
    result = {}
    for name, columns, paths in sources:
        definition = ", ".join(f"{safe_identifier(c)} varchar" for c in columns)
        cur.execute(f"create table if not exists {name} ({definition})")
        temp = name + "_NEW"
        cur.execute(f"create temporary table {temp} ({definition})")
        total = 0
        for path in paths:
            with path.open(encoding="utf-8-sig", newline="") as handle:
                if [c.strip().lower() for c in next(csv.reader(handle))] != columns:
                    raise ValueError(f"Unexpected header in {path.name}")
            uri = ("file://" + str(path.resolve())).replace("'", "''")
            dest = "@DIVVY_LOAD_STAGE"
            uploaded = cur.execute(f"put '{uri}' {dest} auto_compress=true parallel=4").fetchone()
            if not uploaded or str(uploaded[6]).upper() not in {"UPLOADED", "SKIPPED"}:
                raise ValueError(f"Snowflake did not stage {path.name}: {uploaded}")
            filename = str(uploaded[1]).replace("'", "''")
            cur.execute(f"""copy into {temp} from {dest} files=('{filename}')
                    file_format=(type=csv skip_header=1 field_optionally_enclosed_by='"'
                    empty_field_as_null=true escape_unenclosed_field=none)
                    on_error=abort_statement""")
            copy = cur.fetchone()
            if not copy or str(copy[1]).upper() != "LOADED" or int(copy[3]) < 1:
                raise ValueError(f"Snowflake did not load {path.name}: {copy}")
            total += int(copy[3])
        if cur.execute(f"select count(*) from {temp}").fetchone()[0] != total:
            raise ValueError(f"Row count mismatch for {name}")
        result[name] = total
    cur.execute("begin")
    try:
        for name, columns, _ in sources:
            fields = ", ".join(safe_identifier(c) for c in columns)
            cur.execute(f"insert overwrite into {name} ({fields}) select {fields} from {name}_NEW")
        cur.execute("commit")
    except Exception:
        cur.execute("rollback")
        raise
    return result


def build_and_export(conn, env, mart, counts):
    dbt = str(Path(sys.executable).parent / "dbt")
    if not Path(dbt).is_file():
        dbt = shutil.which("dbt")
    if not dbt:
        raise SystemExit("Install requirements.txt in the Python environment first.")
    subprocess.run([dbt, "build", "--project-dir", "dbt", "--profiles-dir", "dbt"],
                   cwd=ROOT, env=env, check=True)
    with conn.cursor() as cur:
        database, schema = mart.split(".")
        cur.execute(f"""select table_name, table_type from {database}.information_schema.tables
                        where table_schema=%s and table_name in ('STG_TRIPS','STG_WEATHER_HOURLY','FCT_HOURLY_RIDES')""",
                    (schema,))
        model_types = dict(cur.fetchall())
        if any(model_types.get(m) != "BASE TABLE" for m in MODELS):
            raise ValueError(f"Expected three materialized tables: {model_types}")
        cur.execute(f"""select hour_local, rider_type, ride_count, precipitation_in, precipitation_flag,
                              weather_condition, is_weekday, is_evening_rush
                       from {mart}.FCT_HOURLY_RIDES order by hour_local,rider_type""")
        query_id = cur.sfqid
        rows = cur.fetchall()
        if len(rows) != 4416:
            raise ValueError(f"Expected 4416 hourly rider rows, found {len(rows)}")
        PROCESSED.mkdir(parents=True, exist_ok=True)
        export = PROCESSED / "hourly_rides.csv"
        writing = export.with_suffix(".csv.tmp")
        with writing.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow([d[0] for d in cur.description])
            writer.writerows(rows)
        writing.replace(export)
    results = json.loads((ROOT / "dbt/target/run_results.json").read_text())
    receipt = {"completed_utc": datetime.now(timezone.utc).isoformat(),
               "raw_rows": counts, "model_types": model_types, "mart_rows": len(rows),
               "export_query_id": query_id, "sha256": hashlib.sha256(export.read_bytes()).hexdigest(),
               "dbt_results": {r["unique_id"]: r["status"] for r in results["results"]}}
    (PROCESSED / "warehouse_run.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"Exported {len(rows):,} rows from Snowflake to {export}")


def main():
    auth, env, raw_schema, mart = connection_config()
    sources = [("DIVVY_TRIPS", TRIP_COLUMNS, [RAW / f"2025{m:02d}-divvy-tripdata.csv" for m in (7, 8, 9)]),
               ("HOURLY_WEATHER", WEATHER_COLUMNS, [RAW / "weather.csv"])]
    original = RAW / "iem_mdw_hourly.csv"
    with original.open(encoding="utf-8-sig", newline="") as f:
        provider_columns = [c.strip().lower() for c in next(csv.reader(f))]
    if not {"station", "network", "valid", "precip_in"}.issubset(provider_columns):
        raise ValueError("The original IEM file does not contain the documented fields.")
    sources.append(("IEM_PRECIP_OBSERVATIONS", provider_columns, [original]))
    with snowflake.connector.connect(**auth) as conn:
        with conn.cursor() as cur:
            cur.execute(f"create schema if not exists {mart}")
            counts = load_inputs(cur, raw_schema, sources)
        build_and_export(conn, env, mart, counts)


if __name__ == "__main__":
    main()
