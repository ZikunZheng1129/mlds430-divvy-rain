"""Get Chicago Midway hourly precipitation from the Iowa Environmental Mesonet."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from source_io import RAW, download, pending_file


ZONE = ZoneInfo("America/Chicago")
START = datetime(2025, 7, 1)
END = datetime(2025, 10, 1)
STATION = "MDW"
NETWORK = "IL_ASOS"
FIELDS = ("station_id", "hour_local", "precipitation_in", "precipitation_flag")


def api_url():
    def utc_boundary(local):
        return local.replace(tzinfo=ZONE).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    params = dict(station=STATION, network=NETWORK, sts=utc_boundary(START),
                  ets=utc_boundary(END), tz=ZONE.key)
    return "https://mesonet.agron.iastate.edu/cgi-bin/request/hourlyprecip.py?" + urlencode(params)


def precipitation(value):
    value = value.strip().upper()
    if value in ("", "M", "NA", "NAN", "NULL"):
        return "", "missing"
    if value in ("T", "TRACE"):
        return "", "trace"
    amount = Decimal(value)
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"Invalid IEM precipitation: {value!r}")
    # The hourlyprecip service encodes a trace as 0.0001 inches.
    if amount == Decimal("0.0001"):
        return "", "trace"
    return str(amount), "measured"


def read_observations(source):
    observations = {}
    with source.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"station", "network", "valid", "precip_in"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError(f"Unexpected IEM fields: {reader.fieldnames}")
        for record in reader:
            if record["station"] != STATION or record["network"] != NETWORK:
                raise ValueError(f"Unexpected station in IEM response at row {reader.line_num}")
            hour = datetime.fromisoformat(record["valid"].strip())
            if hour.tzinfo is not None:
                hour = hour.astimezone(ZONE).replace(tzinfo=None)
            if hour.minute or hour.second or hour.microsecond:
                raise ValueError(f"IEM observation is off the hour: {hour}")
            if START <= hour < END:
                reading = precipitation(record["precip_in"])
                if hour in observations and observations[hour] != reading:
                    raise ValueError(f"Conflicting IEM observations at {hour}")
                observations[hour] = reading
    if {hour.month for hour in observations} != {7, 8, 9}:
        raise ValueError("The IEM response does not cover all three requested months")
    return observations


def extract(raw):
    source = raw / "iem_mdw_hourly.csv"
    if not source.is_file():
        download(api_url(), source, read_observations)
    observations = read_observations(source)
    target = raw / "weather.csv"
    with pending_file(target) as temporary, temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(FIELDS)
        hour = START
        while hour < END:
            # Missing station-hours remain distinct from a measured zero.
            amount, flag = observations.get(hour, ("", "missing"))
            writer.writerow((STATION, hour.isoformat(" "), amount, flag))
            hour += timedelta(hours=1)
    print(f"IEM Midway: {len(observations):,} reported hours; normalized data: {target.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=RAW)
    args = parser.parse_args()
    extract(args.raw_dir)
