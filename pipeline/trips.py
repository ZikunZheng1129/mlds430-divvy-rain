"""Extract the three published Divvy trip snapshots for 2025 Q3."""

import argparse
import csv
from pathlib import Path, PurePosixPath
import re
from shutil import copyfileobj
from zipfile import ZipFile

from source_io import RAW, download, pending_file


BASE = "https://divvy-tripdata.s3.amazonaws.com"
MONTHS = ("202507", "202508", "202509")
COLUMNS = (
    "ride_id rideable_type started_at ended_at start_station_name start_station_id "
    "end_station_name end_station_id start_lat start_lng end_lat end_lng member_casual"
).split()


def read_header(line):
    return next(csv.reader([line.decode("utf-8-sig").strip()]))


def trip_files(archive, month):
    # Some monthly archives split a snapshot into multiple numbered CSVs.
    name_pattern = re.compile(rf"{month}-divvy-tripdata(?:[-_ ]\d+)?\.csv", re.I)
    parts = []
    for info in archive.infolist():
        path = PurePosixPath(info.filename)
        if "__MACOSX" not in path.parts and name_pattern.fullmatch(path.name):
            parts.append(info)
    if not parts:
        raise ValueError(f"No trip CSV for {month} in Divvy archive")
    return sorted(parts, key=lambda part: part.filename)


def check_csv(path):
    with path.open("rb") as source:
        if read_header(source.readline()) != COLUMNS or not source.readline().strip():
            raise ValueError(f"Missing records or unexpected Divvy columns in {path.name}")


def extract(month, raw):
    stem = f"{month}-divvy-tripdata"
    destination = raw / f"{stem}.csv"
    if destination.is_file():
        check_csv(destination)
        return destination
    path = raw / f"{stem}.zip"
    if not path.is_file():
        def check_zip(candidate):
            with ZipFile(candidate) as archive:
                trip_files(archive, month)
        download(f"{BASE}/{stem}.zip", path, check_zip)
    with ZipFile(path) as archive, pending_file(destination) as temporary:
        with temporary.open("w+b") as out:
            out.write((",".join(COLUMNS) + "\n").encode())
            for part in trip_files(archive, month):
                with archive.open(part) as source:
                    if read_header(source.readline()) != COLUMNS:
                        raise ValueError(f"Unexpected columns in {part.filename}")
                    # Reading to EOF verifies the archive member's CRC.
                    copyfileobj(source, out, length=1024 * 1024)
                # A source part is not required to terminate its final row with a newline.
                out.seek(-1, 2)
                if out.read(1) not in (b"\r", b"\n"):
                    out.write(b"\n")
        check_csv(temporary)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=RAW)
    args = parser.parse_args()
    for source_month in MONTHS:
        target = extract(source_month, args.raw_dir)
        print(f"Divvy {source_month}: {target.name} ({target.stat().st_size:,} bytes)")
