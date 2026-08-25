# NOR-TMD Dataset Analysis Plan

## Implemented baseline

- Stream the raw CSV in configurable chunks with bounded memory.
- Recover label-specific recording durations from event timestamps.
- Apply configurable duration and label-collision policies.
- Produce JSON, Markdown, and CSV reports for modes, sensors, sampling rates,
  numeric values, categorical coverage, individual recordings, and data quality.
- Normalize common Android and iOS sensor aliases.
- Support partial smoke runs, local Python execution, and Docker execution.
- Test malformed timestamps, chunk-boundary aggregation, duration filtering,
  collision policies, numeric moments, and observed sampling rates.

## Possible extensions

- Persist resumable checkpoints for interrupted full-dataset scans.
- Add optional Parquet report outputs for interactive analysis engines.
- Add charts generated from the compact report tables.
- Compare separate NOR-TMD releases by source fingerprint and report schema.

