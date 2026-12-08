# Market Data Daily

The uploaded files cover 21 instruments through 2026-12-07. The
[dataset definition](dataset.yaml) describes dates, adjustments, and columns by
source. The original 20 files are covered by the
[Yahoo Finance](snapshots/yahoo-finance-20261208.yaml) and
[Binance Spot](snapshots/binance-spot-20261208.yaml) snapshots.

In the import workspace, resolve the original snapshot member paths from
`raw/20261208/`. The [KOSPI 200 snapshot](snapshots/finance-data-krx-20261208.yaml)
is stored as `raw/finance-data-krx-20261208/indices/KOSPI200.KS.csv`. Each folder
keeps its upload's `manifest.csv` with coverage, checksums, and validation notes.
The raw directory is Git-ignored. A fresh checkout requires the authorized
source files before use.

The original Yahoo Finance attempt for `^KS200` returned no rows. The follow-up
upload supplies the KOSPI 200 as `KOSPI200.KS` from the
[FinanceData KRX cache at revision `143fef3`](https://github.com/FinanceData/fdr_krx_data_cache/tree/143fef3cc0f2898d35f348c7c78fb918a7a4bec5/data/index/year_ks200).
It contains 9,523 rows from 1990-01-03 to 2026-12-07, with 4,464 missing OHLCV
values. Close is present on every row. The supplied manifest flags 2026-07-17
as a missing XKRX session within its calendar coverage.

The original Yahoo Finance review notes include missing sessions for `^N225`
and `^HSI` and a non-session date for `^N225`. Point-in-time availability is
unverified for all sources.
