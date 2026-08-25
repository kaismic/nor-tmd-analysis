from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from nor_tmd_analysis.analyzer import AnalysisConfig, analyze_dataset


HEADER = [
    "installationId",
    "journeyNumber",
    "tripNumber",
    "manufacturer",
    "model",
    "timestamp",
    "transportType",
    "typeInteger",
    "typeString",
    "deviceLocation",
    "value_0",
    "value_1",
    "value_2",
    "value_3",
    "value_4",
    "value_5",
    "activity_recognition",
    "OS",
]


def row(
    participant: str,
    journey: int,
    trip: int,
    timestamp: str,
    mode: str,
    sensor: str,
    value: float,
    platform: str = "ANDROID",
) -> list[object]:
    return [
        participant,
        journey,
        trip,
        "Example",
        "Phone",
        timestamp,
        mode,
        1,
        sensor,
        "HAND",
        value,
        value + 1,
        value + 2,
        "",
        "",
        "",
        "",
        platform,
    ]


def write_fixture(path: Path) -> None:
    rows = [
        row("p1", 1, 1, "2021-01-01 10:00:00.000000", "BUS", "android.sensor.accelerometer", 1),
        row("p1", 1, 1, "2021-01-01 10:00:30.000000", "BUS", "android.sensor.accelerometer", 2),
        row("p1", 1, 1, "2021-01-01 10:01:00.000000", "BUS", "android.sensor.accelerometer", 3),
        row("p2", 2, 1, "2021-01-01 11:0:00.0000", "TRAIN", "cmgyrodata", 10, "IOS"),
        row("p2", 2, 1, "2021-01-01 11:02:00.000000", "TRAIN", "cmgyrodata", 14, "IOS"),
        row("p2", 2, 1, "not-a-time", "TRAIN", "cmgyrodata", 99, "IOS"),
        row("p3", 3, 1, "2021-01-01 12:00:00.000000", "CAR", "android.sensor.gyroscope", 4),
        row("p3", 3, 1, "2021-01-01 12:00:20.000000", "CAR", "android.sensor.gyroscope", 5),
        row("p4", 4, 1, "2021-01-01 13:00:00.000000", "METRO", "android.sensor.accelerometer", 6),
        row("p4", 4, 1, "2021-01-01 13:02:00.000000", "METRO", "android.sensor.accelerometer", 7),
        row("p4", 4, 1, "2021-01-01 13:05:00.000000", "TRAIN", "android.sensor.accelerometer", 8),
        row("p4", 4, 1, "2021-01-01 13:07:00.000000", "TRAIN", "android.sensor.accelerometer", 9),
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(HEADER)
        writer.writerows(rows)


def test_analysis_writes_complete_reports(tmp_path: Path) -> None:
    input_path = tmp_path / "nor_tmd.csv"
    output_path = tmp_path / "reports"
    write_fixture(input_path)

    report = analyze_dataset(
        AnalysisConfig(
            input_csv=input_path,
            output_dir=output_path,
            chunk_rows=3,
            progress_every_chunks=100,
        )
    )

    assert report["dataset"]["event_rows"] == 12
    assert report["dataset"]["participants"] == 4
    assert report["dataset"]["label_specific_recordings"] == 5
    assert report["dataset"]["included_recordings"] == 4
    assert report["dataset"]["total_clean_duration_seconds"] == pytest.approx(420)
    assert report["dataset"]["total_clean_duration_hh_mm_ss"] == "00:07:00.000"
    assert report["data_quality"]["invalid_timestamp_rows"] == 1
    assert report["data_quality"]["recordings_below_minimum_duration"] == 1
    assert report["data_quality"]["label_collision_trip_ids"] == 1

    bus = next(
        row
        for row in report["tables"]["mode_statistics"]
        if row["transport_mode"] == "BUS"
    )
    assert bus["recording_count"] == 1
    assert bus["duration_seconds_mean"] == pytest.approx(60)

    bus_frequency = next(
        row
        for row in report["tables"]["sampling_frequency_statistics"]
        if row["transport_mode"] == "BUS"
    )
    assert bus_frequency["observed_average_hz_mean"] == pytest.approx(2 / 60)

    numeric = next(
        row
        for row in report["tables"]["numeric_value_statistics"]
        if row["transport_mode"] == "BUS"
        and row["sensor"] == "accelerometer"
        and row["value_column"] == "value_0"
    )
    assert numeric["count"] == 3
    assert numeric["mean"] == pytest.approx(2)
    assert numeric["minimum"] == pytest.approx(1)
    assert numeric["maximum"] == pytest.approx(3)

    expected = {
        "summary.json",
        "summary.md",
        "trip-statistics.csv",
        "mode-statistics.csv",
        "sensor-statistics.csv",
        "sampling-frequency-statistics.csv",
        "numeric-value-statistics.csv",
        "category-statistics.csv",
    }
    assert {path.name for path in output_path.iterdir()} == expected
    loaded = json.loads((output_path / "summary.json").read_text(encoding="utf-8"))
    assert loaded["schema_version"] == 1


def test_collision_exclusion_policy(tmp_path: Path) -> None:
    input_path = tmp_path / "nor_tmd.csv"
    write_fixture(input_path)

    report = analyze_dataset(
        AnalysisConfig(
            input_csv=input_path,
            output_dir=tmp_path / "reports",
            label_collision_policy="exclude",
            progress_every_chunks=100,
        )
    )

    assert report["dataset"]["included_recordings"] == 2
    assert report["dataset"]["total_clean_duration_seconds"] == pytest.approx(180)

