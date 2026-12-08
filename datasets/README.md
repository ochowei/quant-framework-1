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
price_adjustment: "Unadjusted OHLC; corporate actions not applied."
availability:
  timestamp: "Exchange session date"
  known_at: "After session close; publication lag unverified"
schema:
  fields:
    date: date
    ticker: string
    open: float
    high: float
    low: float
    close: float
    volume: integer
sources:
  - id: yf
    provider: yfinance
frameworks:
  - id: portfolio-backtest
    relation: used-by
references: []
```

Record required `price_adjustment`, `availability.timestamp`, `availability.known_at` and `schema` using [the Dataset contract](../specs/repository/dataset.md). The example is illustrative, not a verified claim about yfinance. Explicitly distinguish unknown from not_applicable. Different sources must not be silently substituted. A snapshot manifest identifies the dataset version, source, acquisition timestamp, coverage, SHA-256, and integrity and point-in-time validation status. For multiple files record member paths and hashes. Derived data records upstream snapshots, code commit, parameters and transformation.

Formal research uses fixed snapshots. Preserve snapshots referenced by formal results. Maintain one official copy per snapshot, with verified caches/backups as needed; migration requires hash verification. No specific provider or storage-location metadata is required. Ensure actual data remains retrievable without exposing private identifiers. Keep large or restricted data outside Git. See the registered Dataset definitions for actual data and provenance.
