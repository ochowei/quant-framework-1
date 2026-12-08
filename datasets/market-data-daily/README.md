# Market Data Daily

The registered snapshots cover 22 instruments through 2026-12-07. The
[dataset definition](dataset.yaml) describes dates, adjustments, and columns by
source. The original 20 files are covered by the
[Yahoo Finance](snapshots/yahoo-finance-20261208.yaml) and
[Binance Spot](snapshots/binance-spot-20261208.yaml) snapshots.

For the Git-tracked CSVs below, resolve each manifest's member paths relative
to `files/<snapshot-id>/`.

| Snapshot | CSVs in the checkout |
| --- | --- |
| Yahoo Finance | [`files/yahoo-finance-20261208/`](files/yahoo-finance-20261208/) |
| Binance Spot | [`files/binance-spot-20261208/`](files/binance-spot-20261208/) |
| [KOSPI 200](snapshots/finance-data-krx-20261208.yaml) | [`files/finance-data-krx-20261208/indices/KOSPI200.KS.csv`](files/finance-data-krx-20261208/indices/KOSPI200.KS.csv) |
| [VOO](snapshots/user-supplied-voo-20261208.yaml) | [`files/user-supplied-voo-20261208/etfs/VOO.csv`](files/user-supplied-voo-20261208/etfs/VOO.csv) |

The Git-tracked copies were migrated from the uploads after public redistribution
was confirmed. All 22 files match the SHA-256 values in their snapshots.

The VOO snapshot covers 4,086 rows from 2010-09-09 through 2026-12-07. The
upstream provider and adjustment methodology are unverified.

The original Yahoo Finance attempt for `^KS200` returned no rows. The follow-up
upload supplies the KOSPI 200 as `KOSPI200.KS` from the
[FinanceData KRX cache at revision `143fef3`](https://github.com/FinanceData/fdr_krx_data_cache/tree/143fef3cc0f2898d35f348c7c78fb918a7a4bec5/data/index/year_ks200).
It contains 9,523 rows from 1990-01-03 to 2026-12-07, with 4,464 missing OHLCV
values. Close is present on every row. The supplied manifest flags 2026-07-17
as a missing XKRX session within its calendar coverage.

The original Yahoo Finance review notes include missing sessions for `^N225`
and `^HSI` and a non-session date for `^N225`. Point-in-time availability is
unverified for all sources.
