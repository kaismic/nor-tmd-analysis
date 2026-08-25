from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
import time
from typing import Any, Iterable

import numpy as np
import pandas as pd


IDENTIFIER_COLUMNS = [
    "installationId",
    "journeyNumber",
    "tripNumber",
    "transportType",
]
REQUIRED_COLUMNS = [
    *IDENTIFIER_COLUMNS,
    "manufacturer",
    "model",
    "timestamp",
    "typeString",
    "deviceLocation",
    "value_0",
    "value_1",
    "value_2",
    "value_3",
    "value_4",
    "value_5",
    "OS",
]
VALUE_COLUMNS = [f"value_{index}" for index in range(6)]
MISSING_VALUE = "<missing>"

SENSOR_ALIASES = {
    "android.sensor.accelerometer": "accelerometer",
    "cmaccelerometerdata": "accelerometer",
    "android.sensor.gyroscope": "gyroscope",
    "cmgyrodata": "gyroscope",
    "android.sensor.magnetic_field": "magnetometer",
    "cmmagnetometerdata": "magnetometer",
    "cmaltimeterdata": "pressure",
}


@dataclass(frozen=True)
class AnalysisConfig:
    input_csv: Path
    output_dir: Path
    chunk_rows: int = 500_000
    minimum_trip_seconds: float = 60.0
    maximum_trip_seconds: float = 3_600.0
    maximum_rows: int | None = None
    progress_every_chunks: int = 1
    label_collision_policy: str = "separate"

    def validate(self) -> None:
        if not self.input_csv.is_file():
            raise FileNotFoundError(f"NOR-TMD CSV not found: {self.input_csv}")
        if self.chunk_rows < 1:
            raise ValueError("chunk_rows must be at least 1")
        if self.minimum_trip_seconds < 0:
            raise ValueError("minimum_trip_seconds must not be negative")
        if self.maximum_trip_seconds < self.minimum_trip_seconds:
            raise ValueError(
                "maximum_trip_seconds must be greater than or equal to "
                "minimum_trip_seconds"
            )
        if self.maximum_rows is not None and self.maximum_rows < 1:
            raise ValueError("maximum_rows must be at least 1 when provided")
        if self.progress_every_chunks < 1:
            raise ValueError("progress_every_chunks must be at least 1")
        if self.label_collision_policy not in {"separate", "exclude"}:
            raise ValueError(
                "label_collision_policy must be either 'separate' or 'exclude'"
            )


@dataclass
class Bounds:
    start: pd.Timestamp
    end: pd.Timestamp
    count: int = 0

    def update(self, start: pd.Timestamp, end: pd.Timestamp, count: int) -> None:
        if start < self.start:
            self.start = start
        if end > self.end:
            self.end = end
        self.count += int(count)


@dataclass
class OnlineMoments:
    count: int = 0
    mean: float = 0.0
    m2: float = 0.0
    minimum: float = math.inf
    maximum: float = -math.inf

    def update(self, values: np.ndarray) -> None:
        finite = values[np.isfinite(values)]
        if not finite.size:
            return
        batch_count = int(finite.size)
        batch_mean = float(np.mean(finite))
        batch_m2 = float(np.sum((finite - batch_mean) ** 2))
        batch_minimum = float(np.min(finite))
        batch_maximum = float(np.max(finite))
        if self.count == 0:
            self.count = batch_count
            self.mean = batch_mean
            self.m2 = batch_m2
            self.minimum = batch_minimum
            self.maximum = batch_maximum
            return
        combined_count = self.count + batch_count
        delta = batch_mean - self.mean
        self.mean += delta * batch_count / combined_count
        self.m2 += (
            batch_m2
            + delta * delta * self.count * batch_count / combined_count
        )
        self.count = combined_count
        self.minimum = min(self.minimum, batch_minimum)
        self.maximum = max(self.maximum, batch_maximum)

    def as_dict(self) -> dict[str, Any]:
        variance = self.m2 / self.count if self.count else None
        return {
            "count": self.count,
            "mean": self.mean if self.count else None,
            "standard_deviation": math.sqrt(max(variance, 0.0))
            if variance is not None
            else None,
            "minimum": self.minimum if self.count else None,
            "maximum": self.maximum if self.count else None,
        }


@dataclass
class AnalysisState:
    rows_read: int = 0
    valid_timestamp_rows: int = 0
    invalid_timestamp_rows: int = 0
    missing_identifier_rows: int = 0
    chunks_read: int = 0
    trips: dict[tuple[str, str, str, str], Bounds] = field(default_factory=dict)
    sampling_series: dict[
        tuple[str, str, str, str, str, str], Bounds
    ] = field(default_factory=dict)
    labels_by_trip_id: dict[tuple[str, str, str], set[str]] = field(
        default_factory=lambda: defaultdict(set)
    )
    category_counts: dict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    mode_participants: dict[str, set[str]] = field(
        default_factory=lambda: defaultdict(set)
    )
    mode_devices: dict[str, set[tuple[str, str, str]]] = field(
        default_factory=lambda: defaultdict(set)
    )
    participants: set[str] = field(default_factory=set)
    devices: set[tuple[str, str, str]] = field(default_factory=set)
    journeys: set[tuple[str, str]] = field(default_factory=set)
    sensor_aliases: dict[str, set[str]] = field(
        default_factory=lambda: defaultdict(set)
    )
    numeric_moments: dict[tuple[str, str, str], OnlineMoments] = field(
        default_factory=lambda: defaultdict(OnlineMoments)
    )


def analyze_dataset(config: AnalysisConfig) -> dict[str, Any]:
    """Analyze a NOR-TMD CSV in bounded memory and write report artifacts."""
    config.validate()
    from .reporting import write_reports

    source = _source_metadata(config.input_csv)
    state = AnalysisState()
    started = time.monotonic()
    reader = pd.read_csv(
        config.input_csv,
        usecols=REQUIRED_COLUMNS,
        dtype={column: "string" for column in REQUIRED_COLUMNS if column not in VALUE_COLUMNS},
        chunksize=config.chunk_rows,
        low_memory=False,
    )
    for chunk in reader:
        if config.maximum_rows is not None:
            remaining = config.maximum_rows - state.rows_read
            if remaining <= 0:
                break
            if len(chunk) > remaining:
                chunk = chunk.iloc[:remaining].copy()
        _process_chunk(chunk, state)
        state.chunks_read += 1
        state.rows_read += len(chunk)
        if state.chunks_read % config.progress_every_chunks == 0:
            elapsed = time.monotonic() - started
            print(
                f"NOR-TMD analysis progress: chunks={state.chunks_read:,}, "
                f"rows={state.rows_read:,}, trips={len(state.trips):,}, "
                f"elapsed_seconds={elapsed:.1f}",
                flush=True,
            )
        if config.maximum_rows is not None and state.rows_read >= config.maximum_rows:
            break

    report = _finalize(config, source, state, time.monotonic() - started)
    write_reports(report, config.output_dir)
    return report


def _process_chunk(frame: pd.DataFrame, state: AnalysisState) -> None:
    frame = frame.copy()
    for column in REQUIRED_COLUMNS:
        if column not in frame:
            raise ValueError(f"NOR-TMD CSV is missing required column: {column}")

    raw_sensor = _clean_category(frame["typeString"], lowercase=True)
    frame["_sensor"] = _canonical_sensors(raw_sensor)
    frame["_mode"] = _clean_category(frame["transportType"]).str.upper()
    frame["_platform"] = _clean_category(frame["OS"]).str.upper()
    frame["_manufacturer"] = _clean_category(frame["manufacturer"])
    frame["_model"] = _clean_category(frame["model"])
    frame["_location"] = _clean_category(frame["deviceLocation"]).str.upper()
    frame["_participant"] = _clean_category(frame["installationId"])
    frame["_journey"] = _clean_category(frame["journeyNumber"])
    frame["_trip"] = _clean_category(frame["tripNumber"])
    frame["_timestamp"] = pd.to_datetime(
        frame["timestamp"], format="mixed", errors="coerce", utc=True
    )

    state.valid_timestamp_rows += int(frame["_timestamp"].notna().sum())
    state.invalid_timestamp_rows += int(frame["_timestamp"].isna().sum())
    missing_identifier = frame[
        ["_participant", "_journey", "_trip", "_mode"]
    ].eq(MISSING_VALUE).any(axis=1)
    state.missing_identifier_rows += int(missing_identifier.sum())

    _update_counter(state.category_counts["transport_mode"], frame["_mode"])
    _update_counter(state.category_counts["sensor"], frame["_sensor"])
    _update_counter(state.category_counts["platform"], frame["_platform"])
    _update_counter(state.category_counts["manufacturer"], frame["_manufacturer"])
    _update_counter(state.category_counts["model"], frame["_model"])
    _update_counter(state.category_counts["device_location"], frame["_location"])

    alias_frame = pd.DataFrame(
        {"canonical": frame["_sensor"], "raw": raw_sensor}
    ).drop_duplicates()
    for canonical, raw in alias_frame.itertuples(index=False, name=None):
        state.sensor_aliases[str(canonical)].add(str(raw))

    valid = frame.loc[~missing_identifier & frame["_timestamp"].notna()].copy()
    if valid.empty:
        return

    device_values = list(
        valid[["_manufacturer", "_model", "_platform"]]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    )
    state.devices.update(
        (str(manufacturer), str(model), str(platform))
        for manufacturer, model, platform in device_values
    )
    state.participants.update(valid["_participant"].astype(str).unique())
    state.journeys.update(
        (str(participant), str(journey))
        for participant, journey in valid[["_participant", "_journey"]]
        .drop_duplicates()
        .itertuples(index=False, name=None)
    )

    for mode, mode_rows in valid.groupby("_mode", sort=False, observed=True):
        mode_name = str(mode)
        state.mode_participants[mode_name].update(
            mode_rows["_participant"].astype(str).unique()
        )
        state.mode_devices[mode_name].update(
            (str(manufacturer), str(model), str(platform))
            for manufacturer, model, platform in mode_rows[
                ["_manufacturer", "_model", "_platform"]
            ]
            .drop_duplicates()
            .itertuples(index=False, name=None)
        )

    trip_keys = ["_participant", "_journey", "_trip", "_mode"]
    trip_groups = valid.groupby(trip_keys, sort=False, observed=True)[
        "_timestamp"
    ].agg(["min", "max", "count"])
    for key, row in trip_groups.iterrows():
        string_key = tuple(str(value) for value in key)
        _update_bounds(state.trips, string_key, row["min"], row["max"], row["count"])
        state.labels_by_trip_id[string_key[:3]].add(string_key[3])

    series_keys = [*trip_keys, "_sensor", "_platform"]
    series_groups = valid.groupby(series_keys, sort=False, observed=True)[
        "_timestamp"
    ].agg(["min", "max", "count"])
    for key, row in series_groups.iterrows():
        string_key = tuple(str(value) for value in key)
        _update_bounds(
            state.sampling_series,
            string_key,
            row["min"],
            row["max"],
            row["count"],
        )

    grouped_indices = valid.groupby(
        ["_mode", "_sensor"], sort=False, observed=True
    ).indices
    for (mode, sensor), positions in grouped_indices.items():
        rows = valid.iloc[positions]
        for value_column in VALUE_COLUMNS:
            values = pd.to_numeric(rows[value_column], errors="coerce").to_numpy(
                dtype=np.float64, na_value=np.nan
            )
            state.numeric_moments[(str(mode), str(sensor), value_column)].update(
                values
            )


def _finalize(
    config: AnalysisConfig,
    source: dict[str, Any],
    state: AnalysisState,
    elapsed_seconds: float,
) -> dict[str, Any]:
    collision_ids = {
        key: sorted(labels)
        for key, labels in state.labels_by_trip_id.items()
        if len(labels) > 1
    }
    trip_rows: list[dict[str, Any]] = []
    for key, bounds in sorted(state.trips.items()):
        participant, journey, trip, mode = key
        duration = (bounds.end - bounds.start).total_seconds()
        label_collision = key[:3] in collision_ids
        within_duration = (
            config.minimum_trip_seconds
            <= duration
            <= config.maximum_trip_seconds
        )
        included = within_duration and not (
            config.label_collision_policy == "exclude" and label_collision
        )
        trip_rows.append(
            {
                "participant_id": participant,
                "journey_number": journey,
                "trip_number": trip,
                "transport_mode": mode,
                "first_event_timestamp": bounds.start.isoformat(),
                "last_event_timestamp": bounds.end.isoformat(),
                "duration_seconds": duration,
                "duration_hh_mm_ss": format_duration(duration),
                "event_count": bounds.count,
                "event_rate_hz": bounds.count / duration if duration > 0 else None,
                "within_duration_limits": within_duration,
                "label_collision": label_collision,
                "included_in_clean_statistics": included,
            }
        )

    included_trips = [
        row for row in trip_rows if row["included_in_clean_statistics"]
    ]
    mode_rows = []
    for mode in sorted({str(row["transport_mode"]) for row in trip_rows}):
        rows = [row for row in included_trips if row["transport_mode"] == mode]
        duration_summary = describe_values(
            [float(row["duration_seconds"]) for row in rows]
        )
        mode_rows.append(
            {
                "transport_mode": mode,
                "recording_count": len(rows),
                "participant_count": len(state.mode_participants[mode]),
                "device_count": len(state.mode_devices[mode]),
                "event_count": int(state.category_counts["transport_mode"][mode]),
                **_prefixed(duration_summary, "duration_seconds"),
                "total_duration_hh_mm_ss": format_duration(
                    duration_summary["sum"] or 0.0
                ),
            }
        )

    sensor_rows = []
    for sensor, event_count in sorted(state.category_counts["sensor"].items()):
        modes = {
            mode
            for mode, candidate_sensor, _ in state.numeric_moments
            if candidate_sensor == sensor
        }
        sensor_rows.append(
            {
                "sensor": sensor,
                "event_count": int(event_count),
                "transport_mode_count": len(modes),
                "aliases": sorted(state.sensor_aliases[sensor]),
            }
        )

    trip_lookup = {
        (
            row["participant_id"],
            row["journey_number"],
            row["trip_number"],
            row["transport_mode"],
        ): row
        for row in trip_rows
    }
    frequency_groups: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    frequency_event_counts: Counter[tuple[str, str, str]] = Counter()
    frequency_series_counts: Counter[tuple[str, str, str]] = Counter()
    unusable_frequency_series = 0
    for key, bounds in state.sampling_series.items():
        participant, journey, trip, mode, sensor, platform = key
        trip_row = trip_lookup[(participant, journey, trip, mode)]
        if not trip_row["included_in_clean_statistics"]:
            continue
        span = (bounds.end - bounds.start).total_seconds()
        if bounds.count < 2 or span <= 0:
            unusable_frequency_series += 1
            continue
        frequency = (bounds.count - 1) / span
        group_key = (mode, sensor, platform)
        frequency_groups[group_key].append(frequency)
        frequency_event_counts[group_key] += bounds.count
        frequency_series_counts[group_key] += 1

    frequency_rows = []
    for (mode, sensor, platform), values in sorted(frequency_groups.items()):
        summary = describe_values(values)
        frequency_rows.append(
            {
                "transport_mode": mode,
                "sensor": sensor,
                "platform": platform,
                "recording_sensor_series_count": frequency_series_counts[
                    (mode, sensor, platform)
                ],
                "event_count": frequency_event_counts[(mode, sensor, platform)],
                **_prefixed(summary, "observed_average_hz"),
            }
        )

    numeric_rows = []
    for (mode, sensor, value_column), moments in sorted(
        state.numeric_moments.items()
    ):
        numeric_rows.append(
            {
                "transport_mode": mode,
                "sensor": sensor,
                "value_column": value_column,
                **moments.as_dict(),
            }
        )

    category_rows = [
        {"dimension": dimension, "value": value, "event_count": int(count)}
        for dimension, counts in sorted(state.category_counts.items())
        for value, count in sorted(counts.items())
    ]
    total_clean_seconds = sum(
        float(row["duration_seconds"]) for row in included_trips
    )
    clean_excluding_collisions_seconds = sum(
        float(row["duration_seconds"])
        for row in trip_rows
        if row["within_duration_limits"] and not row["label_collision"]
    )

    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "analysis": {
            "partial": config.maximum_rows is not None,
            "maximum_rows": config.maximum_rows,
            "chunk_rows": config.chunk_rows,
            "chunks_read": state.chunks_read,
            "elapsed_seconds": elapsed_seconds,
            "minimum_trip_seconds": config.minimum_trip_seconds,
            "maximum_trip_seconds": config.maximum_trip_seconds,
            "label_collision_policy": config.label_collision_policy,
        },
        "dataset": {
            "event_rows": state.rows_read,
            "participants": len(state.participants),
            "devices": len(state.devices),
            "journeys": len(state.journeys),
            "label_specific_recordings": len(trip_rows),
            "included_recordings": len(included_trips),
            "sensors": len(state.category_counts["sensor"]),
            "transport_modes": len(state.category_counts["transport_mode"]),
            "total_observed_duration_seconds": sum(
                float(row["duration_seconds"]) for row in trip_rows
            ),
            "total_observed_duration_hh_mm_ss": format_duration(
                sum(float(row["duration_seconds"]) for row in trip_rows)
            ),
            "total_clean_duration_seconds": total_clean_seconds,
            "total_clean_duration_hours": total_clean_seconds / 3_600,
            "total_clean_duration_hh_mm_ss": format_duration(total_clean_seconds),
            "clean_duration_excluding_label_collisions_seconds": (
                clean_excluding_collisions_seconds
            ),
            "clean_duration_excluding_label_collisions_hh_mm_ss": format_duration(
                clean_excluding_collisions_seconds
            ),
        },
        "data_quality": {
            "valid_timestamp_rows": state.valid_timestamp_rows,
            "invalid_timestamp_rows": state.invalid_timestamp_rows,
            "missing_identifier_rows": state.missing_identifier_rows,
            "recordings_below_minimum_duration": sum(
                not row["within_duration_limits"]
                and float(row["duration_seconds"]) < config.minimum_trip_seconds
                for row in trip_rows
            ),
            "recordings_above_maximum_duration": sum(
                not row["within_duration_limits"]
                and float(row["duration_seconds"]) > config.maximum_trip_seconds
                for row in trip_rows
            ),
            "label_collision_trip_ids": len(collision_ids),
            "label_collisions": [
                {
                    "participant_id": key[0],
                    "journey_number": key[1],
                    "trip_number": key[2],
                    "transport_modes": labels,
                }
                for key, labels in sorted(collision_ids.items())
            ],
            "sampling_series_without_frequency": unusable_frequency_series,
        },
        "definitions": {
            "recording": (
                "A unique installationId, journeyNumber, tripNumber, and "
                "transportType tuple. transportType is included to prevent "
                "known source label collisions from being merged."
            ),
            "duration": (
                "The last valid event timestamp minus the first valid event "
                "timestamp for a recording."
            ),
            "observed_average_hz": (
                "For one recording/sensor/platform series, (event_count - 1) "
                "divided by the span from its first to last event. Reported "
                "minima and maxima are distributions of these series-level "
                "averages, not instantaneous rates."
            ),
            "standard_deviation": "Population standard deviation (ddof=0).",
        },
        "tables": {
            "trip_statistics": trip_rows,
            "mode_statistics": mode_rows,
            "sensor_statistics": sensor_rows,
            "sampling_frequency_statistics": frequency_rows,
            "numeric_value_statistics": numeric_rows,
            "category_statistics": category_rows,
        },
    }


def describe_values(values: Iterable[float]) -> dict[str, float | int | None]:
    array = np.asarray(list(values), dtype=np.float64)
    array = array[np.isfinite(array)]
    if not array.size:
        return {
            "count": 0,
            "sum": 0.0,
            "mean": None,
            "standard_deviation": None,
            "minimum": None,
            "p25": None,
            "median": None,
            "p75": None,
            "p95": None,
            "maximum": None,
        }
    return {
        "count": int(array.size),
        "sum": float(np.sum(array)),
        "mean": float(np.mean(array)),
        "standard_deviation": float(np.std(array)),
        "minimum": float(np.min(array)),
        "p25": float(np.percentile(array, 25)),
        "median": float(np.median(array)),
        "p75": float(np.percentile(array, 75)),
        "p95": float(np.percentile(array, 95)),
        "maximum": float(np.max(array)),
    }


def format_duration(seconds: float) -> str:
    sign = "-" if seconds < 0 else ""
    milliseconds = int(round(abs(seconds) * 1_000))
    total_seconds, milliseconds = divmod(milliseconds, 1_000)
    hours, remainder = divmod(total_seconds, 3_600)
    minutes, whole_seconds = divmod(remainder, 60)
    return (
        f"{sign}{hours:02d}:{minutes:02d}:{whole_seconds:02d}."
        f"{milliseconds:03d}"
    )


def _source_metadata(path: Path) -> dict[str, Any]:
    stat = path.stat()
    with path.open("rb") as stream:
        header = stream.readline()
    return {
        "path": str(path.resolve()),
        "size_bytes": stat.st_size,
        "modified_at": datetime.fromtimestamp(
            stat.st_mtime, tz=timezone.utc
        ).isoformat(),
        "header_sha256": hashlib.sha256(header).hexdigest(),
    }


def _canonical_sensors(raw: pd.Series) -> pd.Series:
    sensors = raw.map(SENSOR_ALIASES).fillna(raw)
    pressure = raw.str.contains("pressure|altimeter", case=False, regex=True)
    sensors.loc[pressure] = "pressure"
    return sensors.astype("string")


def _clean_category(series: pd.Series, lowercase: bool = False) -> pd.Series:
    result = series.astype("string").str.strip()
    if lowercase:
        result = result.str.lower()
    return result.mask(result.isna() | result.eq(""), MISSING_VALUE)


def _update_counter(counter: Counter[str], values: pd.Series) -> None:
    counter.update(
        {str(value): int(count) for value, count in values.value_counts().items()}
    )


def _update_bounds(
    target: dict[tuple[str, ...], Bounds],
    key: tuple[str, ...],
    start: pd.Timestamp,
    end: pd.Timestamp,
    count: int,
) -> None:
    existing = target.get(key)
    if existing is None:
        target[key] = Bounds(start=start, end=end, count=int(count))
    else:
        existing.update(start, end, int(count))


def _prefixed(
    values: dict[str, float | int | None], prefix: str
) -> dict[str, float | int | None]:
    return {f"{prefix}_{key}": value for key, value in values.items()}

