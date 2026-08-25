from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


TABLE_FILENAMES = {
    "trip_statistics": "trip-statistics.csv",
    "mode_statistics": "mode-statistics.csv",
    "sensor_statistics": "sensor-statistics.csv",
    "sampling_frequency_statistics": "sampling-frequency-statistics.csv",
    "numeric_value_statistics": "numeric-value-statistics.csv",
    "category_statistics": "category-statistics.csv",
}


def write_reports(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "summary.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    for table_name, filename in TABLE_FILENAMES.items():
        _write_csv(output_dir / filename, report["tables"][table_name])
    (output_dir / "summary.md").write_text(
        _markdown_summary(report), encoding="utf-8"
    )


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames: list[str] = []
    for row in rows:
        for field in row:
            if field not in fieldnames:
                fieldnames.append(field)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: json.dumps(value, sort_keys=True)
                    if isinstance(value, (list, dict))
                    else value
                    for key, value in row.items()
                }
            )


def _markdown_summary(report: dict[str, Any]) -> str:
    dataset = report["dataset"]
    quality = report["data_quality"]
    analysis = report["analysis"]
    lines = [
        "# NOR-TMD metadata analysis",
        "",
        f"Generated: `{report['generated_at']}`",
        f"Source: `{report['source']['path']}`",
        f"Partial analysis: `{str(analysis['partial']).lower()}`",
        "",
        "## Dataset summary",
        "",
        "| Statistic | Value |",
        "| --- | ---: |",
        f"| Event rows | {dataset['event_rows']:,} |",
        f"| Participants | {dataset['participants']:,} |",
        f"| Devices | {dataset['devices']:,} |",
        f"| Journeys | {dataset['journeys']:,} |",
        f"| Included recordings | {dataset['included_recordings']:,} |",
        f"| Transport modes | {dataset['transport_modes']:,} |",
        f"| Sensors | {dataset['sensors']:,} |",
        (
            "| Clean observed duration | "
            f"{dataset['total_clean_duration_hh_mm_ss']} "
            f"({dataset['total_clean_duration_hours']:,.3f} h) |"
        ),
        "",
        "## Duration by transport mode",
        "",
        "| Mode | Recordings | Participants | Events | Total | Mean seconds | Min seconds | Max seconds |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["tables"]["mode_statistics"]:
        lines.append(
            f"| {row['transport_mode']} | {row['recording_count']:,} | "
            f"{row['participant_count']:,} | {row['event_count']:,} | "
            f"{row['total_duration_hh_mm_ss']} | "
            f"{_number(row['duration_seconds_mean'])} | "
            f"{_number(row['duration_seconds_minimum'])} | "
            f"{_number(row['duration_seconds_maximum'])} |"
        )
    lines.extend(
        [
            "",
            "## Data quality",
            "",
            "| Check | Count |",
            "| --- | ---: |",
            f"| Invalid timestamp rows | {quality['invalid_timestamp_rows']:,} |",
            f"| Missing identifier rows | {quality['missing_identifier_rows']:,} |",
            (
                "| Recordings below minimum duration | "
                f"{quality['recordings_below_minimum_duration']:,} |"
            ),
            (
                "| Recordings above maximum duration | "
                f"{quality['recordings_above_maximum_duration']:,} |"
            ),
            f"| Trip IDs with label collisions | {quality['label_collision_trip_ids']:,} |",
            "",
            "## Sampling-frequency definition",
            "",
            report["definitions"]["observed_average_hz"],
            "",
            "See the CSV tables and `summary.json` for complete statistics.",
            "",
        ]
    )
    return "\n".join(lines)


def _number(value: float | None) -> str:
    return "" if value is None else f"{value:,.3f}"

