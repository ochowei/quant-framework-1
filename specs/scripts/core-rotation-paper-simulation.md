# Core rotation rolling paper simulation

Spec category: Asset (Script)

## Objective

Provide a repeatable manual, historical paper simulation of the three fixed U85 position-size alternatives using fresh daily Yahoo Finance data.

## Scope

The `scripts/core_rotation_paper_simulation.py` entry point and its registered REW caller. No live trading, orders, broker integration, scheduled run, historical Snapshot changes, or formal Result registration.

## Requirements

### CSRPS-001 — Rolling inputs and causal simulation

The Script MUST capture one timezone-aware execution instant; request the six calendar months ending on the New York execution date, using only completed regular NYSE sessions with a one-hour publication safety buffer. It MUST reuse the authoritative U85 member mapping and request VOO, SPY and all 85 members, explicitly mapping BRK.B to BRK-B, CTL to LUMN and PCLN to BKNG and preserving canonical identifiers. Use yfinance daily OHLC and Adj Close with auto_adjust=False, actions=True, no fabricated data or forward fill. Require every VOO/SPY session and every member's complete valid trading-session coverage (fail closed on missing, duplicate or invalid bars). Record provider/version, actual window, member mappings, per-input normalized bar count and SHA-256, and calendar provenance. Raw prices MUST NOT be stored in or committed to the repository or uploaded as artifacts. Replay a fresh USD 100,000 VOO initial allocation continuously from the first session, without external cash flows. Running ATH is left-truncated to this window, RS warmup uses only available bars, and all three strategies MUST delegate to CoreStockRotationStrategy (SP-075, SP-079) with DD15, dd_once_window10, TP5, SL8, 20 sessions, three slots, weights S2=20%, S3=15%, S4=25%, 5bps fee and 5bps slippage per side, zero tax/minimum, default causal RS and dividend treatment. No state or strategy tuning based on later bars.

### CSRPS-002 — Recent execution reporting and safe dispatch

The Script MUST report every simulated fill whose execution session is in the last three calendar months (including VOO funding and return fills and stocks bought before the reporting cutoff but sold inside it); identify strategy, canonical instrument, provider symbol, decision/execution date, side, quantity, simulated price, notional, fee/slippage/tax and reason. Include completed stock round trips exiting in the window and end-of-run open positions separately; no forced liquidation. Include six-month metrics using PortfolioEvaluator and explicit zero-trade counts; make empty CSV files header-only. Output a verified run manifest, recent trades, recent closed trades, open positions and metrics under the unique REW output directory plus checksums; summary derives from verified output. Manual workflow MUST delegate to the shared REW, default to dry_run, require separate data-use/publication attestations for exploration, reject formal_research and incompatible parameters, and clearly identify the output as a left-truncated historical paper simulation, not OOS, a trading signal service or a live order. No actual market request on dry run; no raw price artifacts.

## Acceptance Criteria

- CSRPS-001: Method: gherkin — Verify a six-month fixture with all mapped symbols, causal replay using the fixed three configurations and incomplete-bar rejection.
- CSRPS-001: Method: pytest — Verify calendar-month boundaries, source aliases, output cutoff, input completeness and the three exact configs.
- CSRPS-002: Method: gherkin — Verify manual exploration requires rights, dry run is market-data free, and outputs contain all recent fills with open positions distinguished.
- CSRPS-002: Method: pytest — Verify registered workflow delegation, fixed inputs, output hashes and headers, recent fills and zero-trade summaries, no formal mode.

## Dependencies

SP-075, SP-076 (U85 mapping), SP-079, ASSET-016–023 and REW-001–007. Yahoo Finance data rights remain operator attestations; yfinance software license does not grant data rights.

## Non-goals

No real orders; no inference that six-month left-truncated results equal original long-history strategy performance; no purchase or license attestation on behalf of operator.
