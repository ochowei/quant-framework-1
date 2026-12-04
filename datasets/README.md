# Datasets

A dataset is a logical data definition, not a physical storage location. Each dataset has a stable ID; keep the definition version separate from its snapshots.

```text
<dataset-id>/
  dataset.yaml
  schema.yaml                 # optional
  snapshots/<snapshot-id>.yaml
  files/                      # licensed, small Git-tracked data only
  scripts/                    # optional acquisition / validation code
```

Illustrative definition (not an actual dataset):

```yaml
id: us-etf-daily
version: "1.0.0"
description: US ETF daily OHLCV
frequency: 1d
timezone: America/New_York
format: parquet
sources:
  - id: yf
    provider: yfinance
frameworks:
  - id: portfolio-backtest
    relation: used-by
references: []
```

Document price adjustment, time availability, schema and source semantics. Different sources must not be silently substituted. A snapshot manifest identifies the dataset version, source, acquisition timestamp, coverage, official storage provider and locator, SHA-256, and integrity and point-in-time validation status. For multiple files record member paths and hashes. Derived data records upstream snapshots, code commit, parameters and transformation.

Formal research uses fixed snapshots. Preserve snapshots referenced by formal results. Allow verified caches/backups, but only one official storage location per snapshot; migration requires hash verification. Keep large or restricted data outside Git. No data is included by initialization.
