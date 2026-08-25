from __future__ import annotations

import argparse
from pathlib import Path

from .analyzer import AnalysisConfig, analyze_dataset


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nor-tmd-analysis",
        description=(
            "Stream the NOR-TMD CSV and produce metadata, duration, sensor, "
            "sampling-frequency, numeric-value, and data-quality reports."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    analyze = subparsers.add_parser("analyze", help="Analyze a NOR-TMD CSV")
    analyze.add_argument("--input", type=Path, required=True, help="NOR-TMD CSV")
    analyze.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Directory for JSON, Markdown, and CSV reports",
    )
    analyze.add_argument("--chunk-rows", type=int, default=500_000)
    analyze.add_argument("--minimum-trip-seconds", type=float, default=60.0)
    analyze.add_argument("--maximum-trip-seconds", type=float, default=3_600.0)
    analyze.add_argument(
        "--maximum-rows",
        type=int,
        default=None,
        help="Analyze only the first N rows for a partial smoke run",
    )
    analyze.add_argument("--progress-every-chunks", type=int, default=1)
    analyze.add_argument(
        "--label-collision-policy",
        choices=("separate", "exclude"),
        default="separate",
        help=(
            "Treat each transport label as a separate recording or exclude all "
            "recordings whose participant/journey/trip ID has multiple labels"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "analyze":
        report = analyze_dataset(
            AnalysisConfig(
                input_csv=args.input,
                output_dir=args.output,
                chunk_rows=args.chunk_rows,
                minimum_trip_seconds=args.minimum_trip_seconds,
                maximum_trip_seconds=args.maximum_trip_seconds,
                maximum_rows=args.maximum_rows,
                progress_every_chunks=args.progress_every_chunks,
                label_collision_policy=args.label_collision_policy,
            )
        )
        dataset = report["dataset"]
        print(
            "NOR-TMD analysis complete: "
            f"rows={dataset['event_rows']:,}, "
            f"recordings={dataset['included_recordings']:,}, "
            f"duration={dataset['total_clean_duration_hh_mm_ss']}, "
            f"output={args.output.resolve()}",
            flush=True,
        )
        return 0
    raise AssertionError(f"Unhandled command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())

