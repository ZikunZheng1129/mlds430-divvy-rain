"""Rebuild the hourly results independently from the public CSVs and compare warehouse output."""

import argparse
import csv
import json
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
START = datetime(2025, 7, 1)
END = datetime(2025, 10, 1)
RIDER_TYPES = ('casual', 'member')
FIELDS = ('hour_local', 'rider_type', 'ride_count', 'precipitation_in',
          'precipitation_flag', 'weather_condition', 'is_weekday', 'is_evening_rush')


def read_trip_counts(raw_dir, db):
    db.executescript("""
        create table rides (
            ride_id text primary key, rider_type text not null, started text not null
        ) without rowid;
        create trigger conflicting_id before update on rides begin
            select raise(abort, 'Repeated ride ID has conflicting rider type or start time');
        end;
    """)
    upsert = """
        insert into rides (ride_id, rider_type, started) values (?, ?, ?)
        on conflict (ride_id) do update set started = excluded.started
        where rides.started <> excluded.started or rides.rider_type <> excluded.rider_type
    """
    sources = {}
    for month in (7, 8, 9):
        path = raw_dir / f'2025{month:02d}-divvy-tripdata.csv'
        raw_count = outside_window = 0
        changes_before = db.total_changes
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.reader(handle)
            header = next(reader)
            id_pos, type_pos, start_pos = [
                header.index(field) for field in ('ride_id', 'member_casual', 'started_at')
            ]
            batch = []
            for record in reader:
                raw_count += 1
                ride_id = record[id_pos].strip()
                rider_type = record[type_pos].strip().lower()
                started = datetime.fromisoformat(record[start_pos].strip())
                if started.tzinfo is not None:
                    raise ValueError(f'Expected Chicago local wall time in {path.name}, row {reader.line_num}')
                if not START <= started < END:
                    outside_window += 1
                    continue
                if not ride_id or rider_type not in RIDER_TYPES:
                    raise ValueError(f'Invalid rider group or ID in {path.name}, row {reader.line_num}')
                batch.append((ride_id, rider_type, started.isoformat(' ')))
                if len(batch) >= 20000:
                    db.executemany(upsert, batch)
                    batch.clear()
            db.executemany(upsert, batch)
        db.commit()
        added = db.total_changes - changes_before
        sources[path.name] = dict(raw_rows=raw_count, unique_rides_added=added,
                                  outside_window=outside_window,
                                  exact_duplicate_rides=raw_count - outside_window - added)
    hourly = {}
    for hour, rider, trips in db.execute(
            'select substr(started, 1, 13), rider_type, count(*) from rides group by 1, 2'):
        hourly[datetime.fromisoformat(hour + ':00:00'), rider] = trips
    return hourly, sources


def read_weather(path):
    observations = {}
    stations = set()
    with path.open(encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            hour = datetime.fromisoformat(row['hour_local'])
            if not START <= hour < END:
                continue
            if hour.minute or hour.second or hour.microsecond:
                raise ValueError(f'Weather record does not start on an hour: {hour}')
            station = row['station_id'].strip()
            stations.add(station)
            flag = row['precipitation_flag'].strip().lower()
            raw = row['precipitation_in'].strip()
            amount = Decimal(raw) if raw else None
            if flag == 'measured' and amount is not None and amount >= 0:
                condition = 'Wet' if amount > 0 else 'Dry'
            elif flag in ('trace', 'missing') and amount is None:
                condition = 'Wet' if flag == 'trace' else 'Unknown'
            else:
                raise ValueError(f'Invalid amount/flag pair for {station} at {hour}: {raw}, {flag}')
            value = (amount, flag, condition)
            if hour in observations and observations[hour] != value:
                raise ValueError(f'Conflicting weather for hour {hour}')
            observations[hour] = value
    if len(stations) != 1 or '' in stations:
        raise ValueError(f'Expected a single observed station, found {stations}')
    return observations, stations.pop()


def build_hours(counts, observations):
    result = []
    hour = START
    while hour < END:
        amount, flag, condition = observations.get(hour, (None, 'missing', 'Unknown'))
        for rider in RIDER_TYPES:
            result.append({
                'hour_local': hour.isoformat(' '),
                'rider_type': rider,
                'ride_count': counts.get((hour, rider), 0),
                'precipitation_in': amount,
                'precipitation_flag': flag,
                'weather_condition': condition,
                'is_weekday': hour.weekday() < 5,
                'is_evening_rush': hour.hour in (17, 18),
            })
        hour += timedelta(hours=1)
    return result


def summarize(rows):
    summary = {}
    for rider in RIDER_TYPES:
        evening = [row for row in rows
                   if row['rider_type'] == rider and row['is_weekday'] and row['is_evening_rush']]
        hours = Counter(row['weather_condition'] for row in evening)
        if not hours['Wet'] or not hours['Dry']:
            raise ValueError(f'Missing wet or dry rush hours for {rider}')
        ride_sums = Counter()
        for row in evening:
            ride_sums[row['weather_condition']] += row['ride_count']
        if not ride_sums['Dry']:
            raise ValueError(f'Dry baseline has zero rides for {rider}')
        group = dict(wet_hours=hours['Wet'], dry_hours=hours['Dry'], unknown_hours=hours['Unknown'],
                     wet_rides=ride_sums['Wet'], dry_rides=ride_sums['Dry'],
                     wet_mean=ride_sums['Wet'] / hours['Wet'], dry_mean=ride_sums['Dry'] / hours['Dry'])
        group['percent_change'] = float(percent_change(group))
        summary[rider] = group
    return summary


def percent_change(group):
    wet = Fraction(group['wet_rides'], group['wet_hours'])
    dry = Fraction(group['dry_rides'], group['dry_hours'])
    return 100 * (wet - dry) / dry


def describe_change(value):
    if value == 0:
        return 'no change'
    direction = 'decrease' if value < 0 else 'increase'
    return f'a {abs(float(value)):.2f}% {direction}'


def results_markdown(report):
    groups = report['rush_by_rider']
    change = {rider: percent_change(group) for rider, group in groups.items()}
    first, second = sorted(change, key=lambda rider: abs(change[rider]), reverse=True)
    if abs(change[first]) == abs(change[second]):
        finding = (f'The changes were equal in magnitude. {first.capitalize()} riders showed '
                   f'{describe_change(change[first])} and {second} riders showed {describe_change(change[second])}.')
    else:
        finding = (f'{first.capitalize()} riders showed the larger percentage change in average trips per hour '
                   f'({describe_change(change[first])}). {second.capitalize()} riders showed '
                   f'{describe_change(change[second])}.')
    lines = [
        '# How Divvy ridership changed on wet weekday evenings', '',
        f'**{finding}**', '',
        'Chicago, July through September 2025. Each observation is a weekday hour beginning at '
        '5 or 6 p.m. local time. Both groups use the same weather observations.', '',
        '| Rider group | Dry hours | Wet hours | Unknown hours | Trips per dry hour | Trips per wet hour | Change from dry |',
        '|---|---:|---:|---:|---:|---:|---:|',
    ]
    for rider in (first, second):
        g = groups[rider]
        lines.append(f"| {rider.capitalize()} | {g['dry_hours']} | {g['wet_hours']} | {g['unknown_hours']} "
                     f"| {g['dry_mean']:,.2f} | {g['wet_mean']:,.2f} | {g['percent_change']:+.2f}% |")
    lines.extend([
        '', 'Each mean includes eligible hours with zero trips. A trace or a positive measurement counts as wet. '
        'A measured zero counts as dry. '
        'Hours with unknown weather are excluded from both means. Rows are ordered by the absolute percentage '
        'change calculated before rounding.', '',
        'The three monthly [Divvy trip files](https://divvybikes.com/system-data) contributed '
        f"{report['unique_rides']:,} unique trip starts across the quarter. Hourly precipitation came from "
        f"station {report['station_id']} in the [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/request/hourlyprecip.phtml). "
        'One airport station may miss rain in other neighborhoods. Temperature, holidays and other differences '
        'between wet and dry evenings can also affect ridership.', '',
    ])
    evidence = 'Python and SQLite independently reconstructed the hourly counts from the monthly trip CSVs and the normalized weather file.'
    if 'warehouse_comparison' in report:
        evidence += f" All {report['mart_rows']:,} hour and rider-group rows matched the Snowflake export across all eight fields."
    lines.extend([evidence, '', '[Validation details](local_validation.json) · [Explore the hourly rows](hourly_rides_local.csv)', ''])
    return '\n'.join(lines)


def parse_bool(value):
    value = value.strip().lower()
    if value in ('true', 't', '1'):
        return True
    if value in ('false', 'f', '0'):
        return False
    raise ValueError(f'Unrecognized boolean in warehouse export: {value}')


def read_warehouse(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        reader = csv.DictReader(handle)
        reader.fieldnames = [field.lower() for field in reader.fieldnames]
        result = []
        for row in reader:
            result.append({
                'hour_local': datetime.fromisoformat(row['hour_local']).isoformat(' '),
                'rider_type': row['rider_type'], 'ride_count': int(row['ride_count']),
                'precipitation_in': Decimal(row['precipitation_in']) if row['precipitation_in'] else None,
                'precipitation_flag': row['precipitation_flag'],
                'weather_condition': row['weather_condition'],
                'is_weekday': parse_bool(row['is_weekday']),
                'is_evening_rush': parse_bool(row['is_evening_rush'])
            })
    return sorted(result, key=lambda row: (row['hour_local'], row['rider_type']))


def verify(raw_dir, output_dir, warehouse_csv=None):
    with tempfile.TemporaryDirectory() as directory:
        with closing(sqlite3.connect(Path(directory) / 'rides.sqlite')) as db:
            # This disposable index allows exact trip-level deduplication without keeping all rides in RAM.
            db.execute('pragma journal_mode = memory')
            db.execute('pragma synchronous = off')
            counts, sources = read_trip_counts(raw_dir, db)
    observations, station_id = read_weather(raw_dir / 'weather.csv')
    rows = build_hours(counts, observations)
    staged_rides = sum(source['unique_rides_added'] for source in sources.values())
    if len(rows) != 4416 or sum(row['ride_count'] for row in rows) != staged_rides:
        raise ValueError('Hourly grain or total ride count failed independent reconciliation')
    report = dict(
        validation_method='Independent Python/SQLite reconstruction from source CSVs',
        sources=sources, unique_rides=staged_rides, station_id=station_id,
        normalized_weather_hours=len(observations),
        hours_with_precipitation_readings=sum(flag != 'missing' for _, flag, _ in observations.values()),
        mart_rows=len(rows),
        weather_hours=dict(Counter(row['weather_condition'] for row in rows if row['rider_type'] == 'member')),
        rush_by_rider=summarize(rows),
    )
    if warehouse_csv is None and (output_dir / 'hourly_rides.csv').is_file():
        warehouse_csv = output_dir / 'hourly_rides.csv'
    if warehouse_csv is not None:
        warehouse_rows = read_warehouse(warehouse_csv)
        if len(warehouse_rows) != len(rows):
            raise ValueError(f'Warehouse has {len(warehouse_rows)} rows, expected {len(rows)}')
        for local, warehouse in zip(rows, warehouse_rows):
            if local != warehouse:
                raise ValueError(f'Warehouse comparison failed. Expected {local}, found {warehouse}')
        report['warehouse_comparison'] = f'Matched all {len(rows)} rows in {warehouse_csv.name}'

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / 'hourly_rides_local.csv'
    with csv_path.with_suffix('.csv.tmp').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    csv_path.with_suffix('.csv.tmp').replace(csv_path)
    payload = json.dumps(report, indent=2) + '\n'
    json_path = output_dir / 'local_validation.json'
    json_path.with_suffix('.json.tmp').write_text(payload, encoding='utf-8')
    json_path.with_suffix('.json.tmp').replace(json_path)
    results = output_dir / 'results.md'
    results.with_suffix('.md.tmp').write_text(results_markdown(report), encoding='utf-8')
    results.with_suffix('.md.tmp').replace(results)
    print(payload)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw-dir', type=Path, default=ROOT / 'data/raw')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'data/processed')
    parser.add_argument('--warehouse-csv', type=Path, help='Compare all eight fields, in any row order')
    args = parser.parse_args()
    verify(args.raw_dir, args.output_dir, args.warehouse_csv)
