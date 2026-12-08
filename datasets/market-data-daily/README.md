# Market Data Daily

The uploaded snapshot contains 20 daily OHLCV CSVs through 2026-12-07. The
[dataset definition](dataset.yaml) describes the source-specific date, adjustment,
and column conventions. The snapshot manifests cover
[Yahoo Finance](snapshots/yahoo-finance-20261208.yaml) and
[Binance Spot](snapshots/binance-spot-20261208.yaml) separately.

In the import workspace, resolve member paths from `raw/20261208/`. The same
directory contains the original `manifest.csv` with ticker aliases, currencies,
coverage, checksums, and per-instrument validation notes. The raw directory is
Git-ignored. A fresh checkout requires the authorized source files before use.

The supplied manifest reports zero rows for `^KS200`, so the snapshot has no
CSV for that index. Its Yahoo Finance review notes include missing exchange
sessions for `^N225` and `^HSI` and a non-session date for `^N225`. Dates outside
the source calendar's supported range were not assessed. Point-in-time
availability is unverified for both sources.
