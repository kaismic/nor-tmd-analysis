# NOR-TMD Dataset Analysis

This project performs a bounded-memory, one-pass analysis of the raw NOR-TMD
CSV. It extracts duration, transport-mode, participant, device, sensor,
sampling-frequency, numeric-value, and data-quality metadata without loading
the approximately 73.6 GB dataset into memory.

## Statistics

The analyzer reports:

- total events, participants, devices, journeys, recordings, modes, and sensors;
- total cleaned observed duration and duration distributions by transport mode;
- recording duration count, sum, mean, population standard deviation, minimum,
  quartiles, 95th percentile, median, and maximum;
- event counts for each mode, sensor, platform, manufacturer, model, and device
  location;
- per-mode participant and device coverage;
- observed average sampling-frequency distributions for each mode, sensor, and
  platform;
- count, mean, population standard deviation, minimum, and maximum for every
  `value_0` through `value_5` sensor column by mode and canonical sensor;
- invalid timestamps, missing identifiers, duration-filtered recordings,
  unusable sampling series, and trip IDs associated with multiple labels.

Android and iOS names for accelerometer, gyroscope, magnetometer, and pressure
are mapped to common sensor names. Unrecognized sensor names are retained in
normalized lowercase form, and every raw alias is included in the sensor table.

## Definitions and caveats

A recording is identified by:

```text
installationId + journeyNumber + tripNumber + transportType
```

`transportType` is deliberately included because the released NOR-TMD CSV
contains participant/journey/trip identifiers associated with more than one
label. The default `separate` policy analyzes these label-specific portions
separately. Use `--label-collision-policy exclude` to omit all collided IDs from
clean statistics.

Observed duration is the last valid sensor-event timestamp minus the first
valid timestamp. This is the duration recoverable from the CSV, and can be
slightly shorter than an unavailable application start/stop timer. By default,
the analyzer reproduces the paper's duration limits and retains recordings from
60 through 3,600 seconds inclusive.

Observed average frequency is calculated for each recording/sensor/platform
series as:

```text
(event_count - 1) / (last_event_timestamp - first_event_timestamp)
```

The reported mean, minimum, and maximum frequencies describe the distribution
of these series-level averages. They are not instantaneous rates and should not
be interpreted as proof of continuous sampling when a recording contains gaps.

Malformed timestamps are parsed with Pandas' mixed-format parser and invalid
values are counted rather than terminating the full analysis.

## Install and run

Python 3.11 or newer is required.

```sh
python -m pip install -e ".[test]"
python -m nor_tmd_analysis analyze \
  --input D:/tmd-data/nor-tmd-data/nor_tmd.csv \
  --output D:/tmd-data/nor-tmd-analysis
```

Use a partial run to verify paths and performance before scanning the complete
dataset:

```sh
python -m nor_tmd_analysis analyze \
  --input D:/tmd-data/nor-tmd-data/nor_tmd.csv \
  --output D:/tmd-data/nor-tmd-analysis-smoke \
  --maximum-rows 1000000
```

Useful options:

```text
--chunk-rows 500000
--minimum-trip-seconds 60
--maximum-trip-seconds 3600
--label-collision-policy separate|exclude
--progress-every-chunks 1
```

## Docker

Copy `.env.example` to `.env`, set `NOR_TMD_DATA_DIR`, then run:

```sh
docker compose build
docker compose run --rm analyze
```

The default layout expects:

```text
<NOR_TMD_DATA_DIR>/nor-tmd-data/nor_tmd.csv
<NOR_TMD_DATA_DIR>/nor-tmd-analysis/
```

## Outputs

| File | Contents |
| --- | --- |
| `summary.json` | Complete versioned machine-readable report |
| `summary.md` | Human-readable headline and per-mode summary |
| `trip-statistics.csv` | Every label-specific recording and inclusion decision |
| `mode-statistics.csv` | Duration, coverage, and event statistics by mode |
| `sensor-statistics.csv` | Sensor event counts and raw aliases |
| `sampling-frequency-statistics.csv` | Series-level observed frequency distributions |
| `numeric-value-statistics.csv` | Sensor-axis descriptive statistics by mode |
| `category-statistics.csv` | Counts for categorical dataset dimensions |

Reports are deterministic for the same source bytes, options, and dependency
versions except for generation time, elapsed time, and the absolute source path.

## Tests

Tests use a small generated CSV and never read the full NOR-TMD dataset:

```sh
python -m pytest
```

