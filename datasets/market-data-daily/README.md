# Market Data Daily

The registered snapshots cover 28 instruments. The original 22 instruments
have coverage through 2026-12-07; the leveraged ETFs in the newer Yahoo Finance
snapshot have coverage through 2026-12-10; the Taiwan ETFs in the TWSE snapshot
have coverage through 2026-12-15. The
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
| [Leveraged ETFs](snapshots/yahoo-finance-leveraged-etfs-20261211.yaml) | [`files/yahoo-finance-leveraged-etfs-20261211/etfs/`](files/yahoo-finance-leveraged-etfs-20261211/etfs/) |
| [Taiwan ETFs (TWSE)](snapshots/twse-taiwan-etfs-20261215.yaml) | [`files/twse-taiwan-etfs-20261215/etfs/`](files/twse-taiwan-etfs-20261215/etfs/) |

The earlier Git-tracked copies were migrated from the uploads after public
redistribution was confirmed. Their 22 files match the SHA-256 values in their
snapshots. Each of the four leveraged ETF files matches its member SHA-256 in
the leveraged ETFs Yahoo Finance snapshot, and each of the two Taiwan ETF files
matches its member SHA-256 in the TWSE snapshot.

The Taiwan ETF snapshot contains 7,102 rows from TWSE (`STOCK_DAY` and `TWT49U`):
`0050.TW` covers 4,149 sessions from 2010-01-04 (TWSE `STOCK_DAY` earliest
history; 2003-06-30 to 2009-12-31 is outside `STOCK_DAY` coverage) through
2026-12-15 with 27 cash dividends and a 4:1 split on 2025-06-18 (after the
2025-06-11–2025-06-17 split halt); `00631L.TW` covers 2,953 sessions from its
listing date 2014-10-31 through 2026-12-15 with 0 dividends and a 22:1 split on
2026-03-31 (after the 2026-03-25–2026-03-30 split halt). Prices are unadjusted
official TWD trading prices (Yahoo Finance was avoided due to upstream
`Open=0`, partial un-split cliffs, and `00632R` contamination in `00631L.TW`
across late 2014 to mid-2015). Calendar checks found zero unexplained missing
TWSE sessions. Point-in-time availability is unverified.

The VOO snapshot covers 4,086 rows from 2010-09-09 through 2026-12-07. The
upstream provider and adjustment methodology are unverified.

The leveraged ETF snapshot contains 18,929 rows: QLD and SSO from 2006-06-21,
UPRO from 2009-06-25, and TQQQ from 2010-02-11, all through 2026-12-10. Yahoo
Finance via yfinance supplied daily data with `auto_adjust=False`; its historical
split-adjustment convention still applies to OHLC. Point-in-time availability
and revision behavior are unverified. The session comparison found no missing
or non-session dates for these four files.

The original Yahoo Finance attempt for `^KS200` returned no rows. The follow-up
upload supplies the KOSPI 200 as `KOSPI200.KS` from the
[FinanceData KRX cache at revision `143fef3`](https://github.com/FinanceData/fdr_krx_data_cache/tree/143fef3cc0f2898d35f348c7c78fb918a7a4bec5/data/index/year_ks200).
It contains 9,523 rows from 1990-01-03 to 2026-12-07, with 4,464 missing OHLCV
values. Close is present on every row. The supplied manifest flags 2026-07-17
as a missing XKRX session within its calendar coverage.

The original Yahoo Finance review notes include missing sessions for `^N225`
and `^HSI` and a non-session date for `^N225`. Point-in-time availability is
unverified for all sources.
