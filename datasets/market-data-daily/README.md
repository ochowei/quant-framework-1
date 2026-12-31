# Market Data Daily

The registered snapshots cover 45 distinct instruments. The original 22 instruments
have coverage through 2026-12-07; the leveraged ETFs in the newer Yahoo Finance
snapshot have coverage through 2026-12-10; the Taiwan ETFs in the TWSE snapshot
have coverage through 2026-12-15, and the US stock snapshot ends on
2026-12-22. The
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
| [US stocks (Yahoo Finance)](snapshots/yahoo-finance-us-equities-20261224.yaml) | [`files/yahoo-finance-us-equities-20261224/stocks/`](files/yahoo-finance-us-equities-20261224/stocks/) |
| [US stocks U100 expansion — PARTIAL (Yahoo Finance)](snapshots/yahoo-finance-u100-expansion-partial-20261231.yaml) | [`files/yahoo-finance-u100-expansion-partial-20261231/stocks/`](files/yahoo-finance-u100-expansion-partial-20261231/stocks/) |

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

## Yahoo Finance US stocks

The snapshot contains 53,243 daily rows for AAPL, MSFT, GOOGL, META, AMZN,
ORCL, CRM, NOW, NVDA, AMD, AVGO, ARM, QCOM, TSM, INTC, MU, ASML, AMAT,
LRCX, and KLAC. ARM begins on its current US listing date, 2023-09-14.
The other 19 listings begin on 2016-01-04. Session dates follow the Nasdaq
or NYSE listing calendar, including for US-listed depositary shares. The
META series includes its earlier FB history.

Yahoo Finance supplied the daily data through yfinance 1.9.0
(`auto_adjust=False`, `back_adjust=False`, `actions=True`, `repair=False`,
`keepna=True`, `multi_level_index=False`). Yahoo's OHLC reflects historical
split adjustments. The CSVs retain the separate dividend-adjusted
`Adj Close` series and the reported dividend and split events.

All members end on 2026-12-22. The common cutoff excludes 2026-12-23 for
every symbol because Yahoo supplied missing closes for META, NOW, and ARM
on that session. Retained rows preserve their source values and all 26
large price moves reviewed during validation. Acquisition, return checks,
rights evidence, and per-member verification are recorded in
[PR #69](https://github.com/ochowei/quant-framework-1/pull/69).

Point-in-time availability and source revision behavior are unverified.
The acquisition timestamp records retrieval only. The symbols form a
present-day selection and carry survivorship bias, so this universe cannot
support an unbiased historical stock-selection backtest.

## Yahoo Finance U100 expansion — PARTIAL

The snapshot [`yahoo-finance-u100-expansion-partial-20261231`](snapshots/yahoo-finance-u100-expansion-partial-20261231.yaml)
contains 178,620 daily rows across **65 of the 80** approved U40/U60/U100
expansion candidate tickers (`2,748` NYSE sessions per file from `2016-01-04`
through `2026-12-07`, `20,716,734` bytes). It is explicitly marked **PARTIAL**:
the remaining 15 candidates are **excluded** pending defect fixes, free
delisted history recovery, or settlement semantics (`DOW`, `DD`, `MON`, `LVLT`,
`PX`, `FTR`, `AGN`, `UTX`, `APD`, `WBA`, `BMY`, `TWX`, `APC`, `MDT`, `DHR`).
Existing U20, VOO, and SPY snapshots remain unchanged.

Yahoo Finance supplied the daily data via `yfinance 1.9.0`
(`auto_adjust=False`, `actions=True`). Query aliases follow documented
continuations: `BRK.B` → `BRK-B`, `CTL` → `LUMN`, and `PCLN` → `BKNG`
(including the `2026-04-06` 25:1 split confirmed by OCC Info Memo #58460).
Calendar checks via `pandas-market-calendars 5.7.3` found zero missing,
duplicate, or non-session dates, zero NaNs, zero OHLC violations, zero
zero-volume sessions, and exact dividend adjustment-factor agreement
(`max_err = 0.00000`).

Public preservation and redistribution of these 65 files in this repository
is authorized by direct user attestation under `GOV-006` / `DATA-008`
(`QF-CSR-BC-CONT-8E4C7A21`, following the PR #69 precedent). Point-in-time
availability (`known_at` and revision behavior) remains `unverified`. Because
15 approved expansion candidates remain excluded, neither U40, U60, nor U100
is yet complete for unbiased expansion backtesting.

