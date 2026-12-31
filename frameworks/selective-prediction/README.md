# Selective Prediction Framework 0.5.0

Run the deterministic Always-Up / daily Buy and Hold baseline, daily confidence-based classification, monthly Variance-Adaptive Risk Defense (VARD), selective HMM methods from El-Yaniv and Pidan (2011), the Chronos Two-Stage reliability method, and research-grade daily multi-asset portfolio strategies (including deterministic SMA-band regime-based asset allocation) in an independent CPython 3.13.5 environment. The input adapter checks registered price bytes. Legacy method functions retain their feature generation, fitting, and selection behavior; the shared method adapters expose decision-only `PredictionBatch` values to common strategies and evaluators. Realized values use separate, maturity-checked Outcome records.

## Shared contracts and multi-asset portfolio capabilities

`SnapshotDataInput` reuses the existing byte, manifest, date, and positive-price checks to create `MarketData` while preserving explicit `dataset_id` when supplied (and optionally reading `Dividends` and `Stock Splits` when `include_actions=True`). The public package exports `AlwaysUpMethod`, `ConfidenceMethod`, `VardMethod`, `ShmmMethod`, `TwoStageMethod`, `SignalCompatibility`, `CompatibleSignalStrategy`, `compose_strategy_run`, and the regime/portfolio components below. Method-specific reliability values retain their own names and units; `Prediction` supports optional `signal_available_at`, `model_version`, and `threshold_version` fields without inferring availability from `decision_time`.

`PredictionBatch` carries predictions and linked selections without realized returns, directions, or labels. `OutcomeBatch` joins by prediction ID only after label maturity; unknown source availability remains null. The shared evaluator reports each method's existing metric denominators, nulls undefined rates, and keeps Confidence's retrospective risk-coverage analysis separate from executable decisions. `Metric` supports optional `strategy_id` and `portfolio_id` attribution while preserving V1 `method_id` compatibility on legacy single-instrument strategy evaluators and `schema_version=1`.

The independent `Strategy` contract accepts `MarketData` and optional decision signals. `VardAllocationStrategy` exposes Buy and Hold, Static 60%, MA120, and VARD A–D through single-instrument V1 `StrategyResult`; `VardStrategyEvaluator` consumes separate matured market outcomes and preserves legacy monthly semantics. The legacy CLI and `strategy.csv` schema remain supported.

For multi-asset daily research (`SP-048`–`SP-052`), `PortfolioMarketData`, `CommonEvaluationWindow`, `align_portfolio_sessions`, and `collect_portfolio_predictions` align multi-asset series and predeclared common out-of-sample cutoffs causally without modifying single-instrument V1 `StrategyResult` bounds. `MultiAssetBuyAndHoldStrategy` (equal-weight default, configurable initial weights, no periodic rebalancing) and `MultiAssetPortfolioStrategy` (separating `AllocationPolicyConfig`, `ExecutionConfig`, and cash-collateral accounting) enforce close-confirmed next-tradable-session fills, configurable gross/single-asset exposure caps, 100% cash collateral for short positions, close-confirmed take-profit with next-session gap fills (intraday OHLC take-profit disabled by default), configurable holding-period units (`trading_sessions` or `calendar_days`), opposite-signal exit without immediate flip by default, and explicit `short_borrow_and_dividend_compensation: not_modeled_simulation` disclosure. `PortfolioEvaluator` evaluates simulated fills using explicit calendar `periods_per_year` (e.g., `252` for equities, `365` for 24/7 crypto) and comparable baseline excess metrics without requiring the optional `two-stage` dependency extra.

For regime-based asset allocation (`SP-053`–`SP-058`), `MarketRegimeDetector` (I02) computes causal configurable-period SMAs with per-rule percentage hysteresis buffer bands (`price > sma * (1 + buffer)` -> `above`, `price < sma * (1 - buffer)` -> `below`, retaining prior valid state inside or on band boundaries), warmup protection, and missing-data handling without forcing deterministic regime rules into `PredictionBatch`. `RegimeAllocationConfig` and `RegimeAllocationStrategy` (I08) map regime states (`all_above`, `partial_above`, `all_below`, `warmup`) to target weights, executing sells before buys at the next tradable session (`t+1` Open when `execution_prices` are supplied), preserving `PositionState.target_weight` distinct from `actual_weight`, and avoiding unnecessary rotation trades when the regime is unchanged. `CashFlowScheduleConfig`, `InstrumentCostConfig`, and `ExecutionConfig` support periodic DCA contributions with explicit non-trading-day rules, cash dividends/reinvestment (prohibited on `total_return_proxy` series), configurable stock-split adjustments (`apply_splits=False` by default for Yahoo pre-split-adjusted `auto_adjust=False` feeds), differentiated buy/sell fees, minimum fees, sell transaction taxes, and slippage. `PortfolioEvaluator` (I09) exposes `starting_equity`, `external_cash_flow`, `total_invested_capital`, `investment_pnl`, `twr` (start-of-session daily-close timing `V_t / (V_{t-1} + CF_t) - 1`), `annualized_twr`, `xirr`, and cash-flow-adjusted `mdd`, `sharpe`, and `calmar`, sets `total_return=twr` and `cagr=annualized_twr` when external cash flows are present, validates matching `periods_per_year` and external cash-flow schedules in `compare_baseline`, and supports period-scoped evaluation (`period_start`, `period_end`) over a single continuous `PortfolioResultBatch` (rebasing TWR/MDD from carried-over `starting_equity`, including first-session returns/costs, and scoping trades/costs/turnover by `execution_date`). `selective-prediction regime-allocation` runs a 3-way comparison (`base_buy_and_hold`, `leveraged_buy_and_hold`, `three_state_regime`) with strict separation between **Fixed Parameters** (`fixed_parameter_backtest` without a research/OOS split), **Parameter Consistency** (matching `parameter_hash` and `research_start`/`research_end`), **Temporal Consistency** (timezone-aware `frozen_at` bounded by the latest known availability of all research price inputs, including execution prices, and strictly preceding the OOS start boundary; missing or date-only availability leaves this status `unverified`, without inventing a midnight cutoff), and **Verified Prior Freeze** (which requires independent verifiable timestamp evidence; because no independent timestamp verification service exists in this repository, self-declared `ParameterFreezeRecord` inputs execute with `freeze_status: "unverified"` and `parameters_frozen_before_oos: false` rather than asserting verified prior freeze). When non-overlapping `--research-start`/`--research-end` and `--start`/`--end` windows are provided, a single continuous simulation (`state_continuity: "continuous_carryover"`) reports independent **Research Period**, **Out-of-Sample Period**, and **Full Simulation Period** metrics and 3-way comparisons in `comparison.json` (explicitly disclosing and excluding any gap sessions between `research_end` and `start` from Research and OOS metrics).

For explicitly unadjusted signal prices, `--signal-split-mode raw_split_aware --adjustment-semantics unadjusted_close` uses the verified input's `Stock Splits` column to rescale only prior SMA samples on the recorded event session. This assumes action availability on that session for exploration; the assumption is unverified, not point-in-time evidence. Signal adjustment is independent of `--apply-splits`, which controls portfolio share accounting. The default `legacy` mode preserves earlier signal calculations and does not verify adjustment semantics. Split-adjusted and total-return proxy prices must not be split-adjusted again; cash dividends are separate from SMA adjustment. The run records mode, input identity and semantics.

Split-aware detection rejects a split-bearing observation explicitly available on a later date; enabled split or dividend accounting does the same for its action-bearing observations. These paths also reject timestamped action observations: their interfaces do not yet specify the intraday decision cutoff needed to compare timestamps safely. A session-date or missing availability is an exploration assumption and does not establish when the separate corporate action was known. The public daily API also accepts an optional immutable `MarketData.corporate_actions` tuple of `CorporateActionEvent` records (stable ID, effective session, kind, value, source ID/version/SHA-256 and independent availability). A matching embedded action is reconciled once; duplicates or conflicting values are rejected. With raw split-aware signal mode enabled, a raw split on a missing-price session converts the carried SMA basis; with raw-price split accounting enabled, it converts the carried valuation/share basis. Neither creates an observation, new signal or fill. Cash dividends use pre-trade held quantities and the existing effective-session cash-credit approximation. The supported independent-event accounting paths are regime allocation and multi-asset Buy and Hold (the generic prediction-driven multi-asset strategy rejects independent events in its evaluation window); the regime runner accepts an independently sourced JSON event file through `--corporate-actions` and `--corporate-actions-sha256`, including its exact bytes in parameter identity and its events in run provenance and freeze availability checks.

In split-aware detection, a non-split signal observation explicitly available after its session is treated as missing, without later backfilling that historical SMA sample; timestamped signal observations are rejected until an intraday cutoff is defined. Portfolio alignment does not fill or mark with an observation known to be available only on a later exchange-local date. Availability on the same date still does not establish availability at the execution or close cutoff; that remains an explicit exploration assumption.

For `regime-allocation`, supply `--calendar` and `--calendar-sha256` for a separately sourced JSON calendar with `id`, `version`, `source`, `timezone`, `coverage_start`, `coverage_end`, and ordered `sessions`; supply the matching `--timezone`. Alternatively, explicitly select `--calendar-mode observed_union` for exploration: the union cannot establish complete market sessions, especially if all instruments are missing. Both calendar modes reject an independent action whose effective session falls within the originally requested simulation interval but is absent from the calendar, including its leading or trailing boundary. An action does not by itself establish a market session. All compared strategies share the calendar and total cash-flow schedule. Missing observations cannot be traded; carried valuations are marked with their date and stale status in equity CSV. `PortfolioMarketData` callers may provide sourced `confirmed_suspensions`; unknown gaps remain `missing_data`. Pending targets retain their decision dates unless a new valid decision replaces or cancels them.

With `regime-allocation --include-static-allocations`, the runner additionally compares 75/25, 50/50 and 25/75 base/leveraged fixed funding allocations. Each sleeve runs the existing Buy and Hold engine independently with its share of initial capital and every contribution, including costs and corporate actions. No rebalancing or cash transfers occur; actual weights drift, and any reinvested dividends stay in their sleeve. The runner aggregates daily cash, positions, equity and trades before evaluation using the same PortfolioEvaluator. The legacy three-way runner remains the default. The optional configuration participates in the parameter hash; each selected portfolio has per-period metrics, baseline comparisons, equity and trade CSVs, and allocation provenance. The repository's three-state research Script enables the additional baselines by default.

For fixed-target-weight periodic rebalancing (`SP-059`–`SP-060`), `PeriodicRebalanceConfig` and `PeriodicRebalanceStrategy` (I08) support nonnegative fixed target weights and five rebalance frequencies (`none`, `monthly`, `quarterly`, `semiannual`, and `annual`) without prediction or SMA regime signals. Frequency `none` reuses the independent-sleeve Buy and Hold semantics (`run_independent_static_allocation`) without cash transfers across sleeves. Periodic schedules deploy initial capital on each instrument's first tradable session, allocate non-rebalance external inflows and reinvested dividends via buy-only orders without selling overweight holdings, isolate retained cash dividends (`dividend_mode="cash"`) from allocatable equity (`total_equity - retained_dividend_cash`) so rebalancing never implicitly reinvests cash dividends, and execute sell-before-buy rebalances in a single pass when cash inflows and rebalances coincide. Calendar scheduling supports `period_end_close` on explicit calendars and causal `causal_period_boundary` on exploratory `observed_union` calendars without lookahead. `selective-prediction periodic-rebalance` (`run_periodic_rebalance_study`) evaluates the matrix via `PortfolioEvaluator` against both same-allocation `none` and 100/0 base Buy and Hold baselines.

For causal volatility targeting (`SP-061`–`SP-062`), `CausalVolatilityEstimator`, `VolatilityTargetingConfig`, and `VolatilityTargetingStrategy` size target nominal exposure `clip(target_volatility / sigma_t, 0, k)` from base-asset daily return sample volatility (`ddof=1`, `sqrt(252)`), with split-aware raw-close support (`raw_split_aware`), warmup/zero-volatility/missing-price fallback retaining the prior valid target (or `1x`), return-buffer reset on expected-session missing/invalid prices requiring `L + 1` consecutive valid prices and `sigma_t > 1e-12` to recover (normal market closures and zero-volatility sessions do not reset the buffer; `observed_union` cannot detect simultaneous missing sessions across all instruments), retained cash dividend isolation (`dividend_mode="cash"`), active-target buy-only DCA on non-rebalance days, replacement of unexecuted pending targets on newer rebalance decisions, and explicit 4-state diagnostics (`Candidate Target`, `Pending Target`, `Active Target`, `Actual Exposure` `(V_base + k * V_leveraged) / TotalEquity`). `selective-prediction volatility-targeting` (`run_volatility_targeting_study`) evaluates dynamic parameter matrices via `PortfolioEvaluator` against 100/0 base Buy and Hold.

For causal gradual SMA allocation (`SP-063`–`SP-064`), `CausalSmaTrendEstimator`, `GradualSMAConfig`, and `GradualSMAStrategy` compute trend score `s_t = SMA_fast / SMA_slow - 1` from base-asset close prices across `daily`, `weekly`, and `monthly` schedules, supporting continuous `gradual` scaling (`clip(1 + s_t/b, 0, 1)` for `s_t <= 0`, `clip(1 + (k - 1)*s_t/b, 1, k)` for `s_t > 0`) and matched `discrete` ablation (`s_t < -b -> 0`, `s_t > b -> k`, else `1`), with split-aware raw-close support (`raw_split_aware`), warmup/missing-price fallback retaining the prior valid target (or `1x`), price-buffer reset on expected-session missing/invalid prices requiring `slow_window` consecutive valid prices to recover, retained cash dividend isolation (`dividend_mode="cash"`), active-target buy-only DCA on non-rebalance days, replacement of unexecuted pending targets on newer rebalance decisions, and explicit 4-state diagnostics. `selective-prediction gradual-sma` (`run_gradual_sma_study`) evaluates gradual and discrete parameter matrices via `PortfolioEvaluator` against 100/0 base Buy and Hold.

## Supported methods

All four research workflows and the Always-Up baseline consume daily price observations from a registered Snapshot. Prediction horizons and implementation fidelity differ:

| Method / CLI | Research reference | Input frequency | Prediction horizon | Implementation and fidelity |
| --- | --- | --- | --- | --- |
| Always-Up (`always-up`) | Deterministic prediction and investment baseline, not a paper reproduction | Daily | Next session | Fixed Up, score 1.0 and all accepted; integrated daily Buy and Hold. |
| Confidence-Based Selection (`confidence`) | [Confidence-Based Selection](https://doi.org/10.1007/978-3-030-37838-7_9) | Daily | Next session | Walk-forward selection among logistic regression, RBF SVC, random forest and extra trees with historical confidence calibration; reconstruction with incomplete original settings and universe. |
| Variance-Adaptive Risk Defense (`vard`) | [Selective Index Timing via Probabilistic Gradient Boosting](https://doi.org/10.2139/ssrn.6836098) | Daily | Approximately one calendar month; monthly decisions | CatBoost uncertainty estimates and historical variance ranks; approximation using reconstructed features, settings and a different KOSPI 200 source. |
| Selective HMM (`shmm`) | [Selective Prediction of Financial Trends with Hidden Markov Models (2011)](https://proceedings.neurips.cc/paper/2011/file/dd458505749b2941217ddd59394240e8-Paper.pdf) | Daily | Next session | Naive, RLI, RR Original, RR Approximation and ambiguity baseline; causal forward filtering differs from the paper's test-time inference. |
| Chronos Two-Stage (`two-stage`) | [A two-stage learning architecture for reliable financial time series forecasting (2026)](https://doi.org/10.1016/j.neucom.2026.134703) | Daily | Seven observations ahead | Public pretrained Chronos T5-Tiny and three CNN–Transformer reliability variants; differs from the original fine-tuned T5-Large and training data. |

The four research methods are not four exact paper reproductions; Always-Up is a non-trained comparison baseline. The existing data availability and methodological limitations below apply; implementation alone does not establish formal point-in-time validity or investment performance.

## Run

From this directory, use `uv sync --locked` and `uv run --locked selective-prediction --help`. Tests run with `uv run --locked pytest`. Repository CI also invokes the independent Framework verification runner.

```sh
data=../../datasets/market-data-daily
uv run --locked selective-prediction confidence \
  --prices "$data/files/yahoo-finance-20261208/stocks/AAPL.csv" \
  --manifest "$data/snapshots/yahoo-finance-20261208.yaml" --member stocks/AAPL.csv \
  --instrument AAPL --price-column 'Adj Close' --start 2013-04-03 --end 2019-12-30 \
  --output ../../outputs/local/selective-prediction/confidence-example

uv run --locked selective-prediction vard \
  --prices "$data/files/finance-data-krx-20261208/indices/KOSPI200.KS.csv" \
  --manifest "$data/snapshots/finance-data-krx-20261208.yaml" \
  --instrument KOSPI200.KS --start 2015-01-01 --end 2026-04-30 \
  --output ../../outputs/local/selective-prediction/vard-example
```

The CSV requires ascending unique ISO session dates and a finite, positive price column. Confidence, VARD and sHMM write `predictions.csv`, `evaluation.json`, `run.json`, and VARD also writes `strategy.csv`. Two-Stage outputs are described below. Use a fresh output directory per execution. A decision date represents the exchange-local session close under the exploration timing assumption. `target_start` is the price anchor. The realized target end and actual return are blank until available. For VARD, start/end select **calendar months**, with the preceding month-end close as the signal price.

## Always-Up / Buy and Hold baseline

The existing CLI composes the shared prediction, selection, outcome, Strategy and
evaluation contracts. The fixed confidence score of 1.0 is an unconditional
acceptance score, not a calibrated probability. Flat total-return proxy moves
are Non-Up; the last immature prediction is excluded from mature denominators.
The strategy buys once at the first close under a precommitted exploration
assumption, holds full exposure, and marks to market without selling. Adj Close
is a total-return proxy, not an actual fill price. No separate dividends, tax,
slippage, leverage or cash yield are modeled.

Provide a separately sourced versioned calendar JSON containing `id`, `version`,
`coverage_start`, `coverage_end`, and ordered ISO date `sessions` (include the
next scheduled session when known), and its SHA-256. Do not infer the calendar
from future price observations. Supply declared currency, dataset and price
semantics. Example from the framework directory:

```sh
data=../../datasets/market-data-daily
uv run --locked selective-prediction always-up \\
  --prices "$data/files/yahoo-finance-20261208/etfs/SPY.csv" \\
  --manifest "$data/snapshots/yahoo-finance-20261208.yaml" --member etfs/SPY.csv \\
  --dataset-id market-data-daily --instrument SPY --price-column 'Adj Close' \\
  --price-unit USD --adjustment-semantics total_return_proxy --currency USD \\
  --calendar /path/to/versioned-calendar.json --calendar-sha256 "$calendar_sha" \\
  --start 2012-01-03 --end 2025-12-31 --initial-capital 100000 --fee-bps 0 \\
  --output ../../outputs/local/selective-prediction/always-up-spy
```

Outputs: decision-only `predictions.csv`, separate `outcomes.csv`, daily
`equity.csv`, `evaluation.json` (prediction and strategy metrics), and
`run.json` (configuration and provenance). See SP-038–044 for the authoritative
contracts. The fee is a fraction of initial capital; the first daily return is
null. This is a daily total-return approximation, not a verified execution or
formal PIT result. Legacy VARD monthly Buy and Hold is unchanged.

## Chronos Two-Stage

The optional `two-stage` extra pins the CPU-only Chronos and PyTorch runtime. Other methods do not install or load these packages. From this directory, install the extra and run against one byte-verified Snapshot member:

```sh
data=../../datasets/market-data-daily
uv sync --locked --extra two-stage
uv run --locked --extra two-stage selective-prediction two-stage \
  --prices "$data/files/yahoo-finance-20261208/etfs/QQQ.csv" \
  --manifest "$data/snapshots/yahoo-finance-20261208.yaml" \
  --member etfs/QQQ.csv --instrument QQQ --price-column 'Adj Close' \
  --output ../../outputs/local/selective-prediction/two-stage-qqq
```

The default configuration fixes the public Chronos T5-Tiny revision, 30 forecast samples, seed 17, 90-session lookback, seven-observation target, ±0.2% direction labels, and the chronological stage proportions. It is a public pretrained checkpoint, not the paper's fine-tuned T5-Large. An approved fine-tuned checkpoint can be supplied in a separate config with its immutable revision or local SHA-256 and approval reference. The run writes `predictions.csv`, per-variant diagnostics in `report.json`, metadata in `run.json`, and trained direction-specific M2 weights under `models/`. It splits M2 model-selection and threshold calibration into separate chronological blocks. If a direction has no validation threshold meeting risk ≤20% and coverage ≥5% of its M1 signals, that group abstains.

Each prediction identifies the 90-session observation window, decision session, target interval, and label-maturity session. Outputs retain the registered member digest and PIT status; the current Yahoo Snapshot is marked `unverified`. A run is engineering exploration and does not establish formal PIT validation, exact paper reproduction, or strategy performance.

## Confidence-based reconstruction

Each instrument uses next-session adjusted-close direction, with ties treated as non-up. Features use past returns, volatility, and price relative to moving averages. Logistic regression, RBF SVC, random forest and extra trees refit at each 126-session boundary. The latest 126 mature observations of a maximum 756-observation window are reserved for calibration. Each session chooses the estimator with the largest class probability. Acceptance requires the winning score to meet the calibration quantile. Scores reflect the individual estimators and need not share a calibrated probability scale.

The separate retrospective risk-coverage curve sorts realized outcomes by score across the evaluation sample. Its ranked subsets describe hindsight coverage and cannot be executed as signals. The settings and listed universe reconstruct the approach using accessible data. The original stock list and complete study settings are unknown. The registered individual stocks represent a current selection, with survivorship and retrospective price-adjustment limitations.

### Confidence Pilot (`SP-065`–`SP-066`)

`confidence_multi_quantile` and `confidence_pilot.py` extend the Confidence-Based Selection workflow into an exploratory evaluation pilot without altering the underlying classifiers, features, rolling windows, or legacy `confidence()` behavior:

- **Shared prediction stream (`C00`–`C05`):** Fits the four classifiers once per 126-session block (max 756 mature labels, min 252, last 126 calibration, default seed 42) and applies six frozen quantile thresholds (`C00` non-selective, `C01` `0.50`, `C02` `0.70`, `C03` `0.80`, `C04` `0.90` primary operating point, `C05` `0.95`) to the exact same model predictions and confidence scores.
- **Historical calibration and frozen thresholds:** Per-block calibration scores are exported in `calibration_scores.csv`, and thresholds computed from that historical calibration sample remain frozen for the entire block.
- **Diagnostic controls:** Evaluates `Always-Up`, `Non-selective` (`C00`), `Random-Coverage` (matching mature accepted count per retraining block), and `Random-Direction` (additionally matching predicted direction distribution per retraining block) using exact analytical expected error rates plus 1,000 without-replacement draws (seed `20261219`). Random controls are post-hoc research diagnostics, not tradable strategies.
- **Statistical hypothesis evaluation:** Evaluates `H01` (model full-sample accuracy minus Always-Up accuracy), `H02` (Random-Coverage expected error rate minus `C04` selective risk), and `H03` (Random-Direction expected error rate minus `C04` selective risk) via paired circular moving-block bootstrap over complete daily records (`5,000` resamples, seed `20261220`, primary block length `20` trading days, sensitivity lengths `10` and `60`), reporting 95% and Bonferroni simultaneous two-sided 98.333% percentile CIs, a 2 percentage-point materiality threshold, minimum sample rules, invalid-resample tracking, and explicit null/inconclusive handling.
- **Separated decision and outcome records:** Writes decision-only `predictions.csv` separately from matured `outcomes.csv` (excluding the final immature session from evaluation), alongside `case_decisions.csv`, `calibration_scores.csv`, `case_metrics.csv`, `block_diagnostics.csv`, `return_distributions.csv`, `risk_coverage.json`, `random_controls.json`, `hypotheses.json`, `run.json` (with PIT `unverified` and non-prospective Historical OOS disclosures), and `checksums.json`, integrating `SharedPredictionEvaluator` for canonical contract checks.
- **Entry points:**
  - Framework CLI: `uv run --locked selective-prediction confidence-pilot --prices ... --manifest ... --member ... --instrument SPY --price-column Close --output ...`
  - Standalone research Script: `uv run --locked python -m scripts.confidence_pilot_study --output outputs/local/confidence_pilot_study/<execution-id>` (supports `--dry-run` isolation)
  - Manual GitHub Actions workflow: `Research 04 — Selective Prediction Confidence Pilot` (`.github/workflows/confidence-pilot-study.yml`, delegating to `.github/workflows/reusable-research-study.yml` with `dry_run` default and rights attestation gates)

These outputs are exploratory research diagnostics, not executable portfolio strategies or asset-allocation backtests. This capability documentation does not imply that Confidence-Based Selection has established predictive value or outperforms baselines.

## VARD approximation

Daily features follow the 11-price-feature reconstruction. Training uses the first session on or after the one-calendar-month target, with expanding history limited to labels mature at the checkpoint strictly before the signal close. Realized evaluation uses calendar month-end to month-end returns. The registered month ends are inferred from the session data for exploration. The final observed month needs a later month in the input before its outcome is used.

CatBoost 1.2.10 uses Gaussian uncertainty regression, posterior sampling and 100 virtual ensembles by default. The 500 iterations, depth 6, learning rate 0.03 and seed 42 are reconstruction assumptions. Uncertainty outputs are the native data and knowledge variances. Ranks are the fractions of the preceding 36 estimates at or below the current variance. A accepts any negative expected return, B also requires aleatoric rank ≤0.60, C requires epistemic rank ≤0.60, and D requires both. Incomplete warmup disallows filtered evaluation.

The allocation study assumes initial full exposure, 60% on defense, zero cash yield, no leverage or distributions, priced at the signal close, and 10 bps per unit of exposure turnover. This convention is a simulation with unresolved same-close execution feasibility. Buy and Hold, Static 60%, and MA120 use the same observations. CAGR compounds net monthly returns, MDD includes initial wealth, and Sharpe annualizes mean divided by sample standard deviation at zero risk-free rate. Transaction cost is the sum of monthly fractions charged. This index price study has no trade integration.

## Metrics and research status

For Confidence and VARD, coverage is accepted divided by all realized predictions. Rejected is realized minus accepted. Accuracy is directional accuracy over all realized predictions. Confidence precision is the fraction of predicted-up days that rise. VARD precision is the fraction of accepted defense calls followed by a decline. Selective risk is the fraction of accepted decisions with incorrect direction. Undefined rates have blank or null values. VARD also reports accepted divided by all negative-return candidates. sHMM reports per-method coverage over evaluated rows, accuracy over non-abstaining predictions and hit rate over accepted predictions. Two-Stage reports M1 directional signals divided by valid prediction rows and M2 accepted signals divided by eligible M1 directional signals; undefined rates remain null.

The source manifest and byte hash fix data versions. The Yahoo and KRX Snapshots have unverified point-in-time status. Historical session availability, exchange-calendar coverage, revisions and applicable data rights require review before formal research. Manual Actions runs default to `dry_run`; `exploration` is the common exploratory mode, with the former calendar-specific mode names retained for compatibility. A Study may use `formal_research` only when its frozen formal contract is registered; SP-074 is the Two-Stage-specific contract and must not be treated as a repository-wide parameter set. Its execution manifest records formal classification and pending Result registration after the applicable rights attestations and matrix validation pass. The Actions Artifact is temporary evidence; formal registration remains separate and follows the minimal-sufficient, selective-preservation contract. The KRX source differs from the original Quantiwise series. No fitness or investment-return threshold is used for engineering acceptance.

## Selective HMM methods

Run the five coupled state/selection methods from a registered daily-price Snapshot with `selective-prediction shmm`. The requested `--start` and `--end` dates delimit the return sample. The first training window is followed by non-overlapping test windows; each later training window advances by one test window. The CLI defaults preserve the paper's reference setup: 5 hidden states, 3-day binary-direction contexts encoded as 8 categorical symbols, 2,000 training returns, 50 test returns, and 10 Baum-Welch random restarts. Settings are explicit CLI options; they are not optimized automatically.

```sh
data=../../datasets/market-data-daily
uv run --locked selective-prediction shmm \
  --prices "$data/files/yahoo-finance-20261208/indices/GSPC.csv" \
  --manifest "$data/snapshots/yahoo-finance-20261208.yaml" \
  --member indices/GSPC.csv --instrument '^GSPC' --price-column Close \
  --start 1999-01-27 --end 2010-12-31 \
  --rejection-bound 0.9 --seed 2011 \
  --output ../../outputs/local/selective-prediction/shmm-gspc-example
```

The default method set is `naive`, `rli`, `rr-original`, `rr-approximation`, and `ambiguity`. `Naive-sHMM` and `RLI-sHMM` use training-only posterior-weighted state labels, visit rates and risks. RLI records the training design's expected rejection rate, each test decision's conditional rejection probability and the realized randomized decisions separately. `RR Original` uses recursive heavy-state replacement, constrained Baum-Welch updates and Equation (3.2); an explicit refinement limit fails closed with abstentions if a heavy leaf remains. `RR Approximation` preserves the earlier nested-posterior approach under a separate method ID and label. The ambiguity baseline fits positive and negative sequence HMMs and uses a confidence threshold selected from training sequences only.

For state statistics, training posteriors use the completed training sequence, whose labels are mature at `training_cutoff`. Out-of-sample states use forward filtering one observation at a time. Section 3.3.2 of the 2011 paper describes posterior-state inference with forward-backward; this implementation uses forward filtering on test observations and therefore does not claim to reproduce the paper's test-time inference or full evaluation exactly. Every prediction row records `information_cutoff`, `feature_end_date`, `target_end_date`, and `training_cutoff`; its target direction is the next close-to-close direction, and its features end before that target. Evaluation reports hit rate on accepted predictions, coverage, selective risk, expected rejection and realized rejection.

The registered `^GSPC` Snapshot has passed byte-integrity validation; its point-in-time status is `unverified`, and the Dataset availability `known_at` value is `unknown`. This case is engineering exploration only and does not establish formal PIT validity or research performance.

Long sHMM runs can be checkpointed by original walk-forward folds. `--batch-folds 1` saves each completed fold; `--max-batches 1` runs one batch and exits with a resumable checkpoint. Resume with the same input, dates, method settings, and batch size by adding `--resume`. The checkpoint verifies the Snapshot digest, settings, implementation, runtime, and batch files before continuing. Later batches retain the original full-sample training windows and seeds; do not split the request by changing `--start` or `--end`.

```sh
uv run --locked selective-prediction shmm \
  --prices "$data/files/yahoo-finance-20261208/indices/GSPC.csv" \
  --manifest "$data/snapshots/yahoo-finance-20261208.yaml" \
  --member indices/GSPC.csv --instrument '^GSPC' --price-column Close \
  --start 1999-01-27 --end 2010-12-31 \
  --rejection-bound 0.9 --seed 2011 --batch-folds 1 --max-batches 1 \
  --output ../../outputs/local/selective-prediction/shmm-gspc-batched

# Continue the same run in later batches.
uv run --locked selective-prediction shmm \
  --prices "$data/files/yahoo-finance-20261208/indices/GSPC.csv" \
  --manifest "$data/snapshots/yahoo-finance-20261208.yaml" \
  --member indices/GSPC.csv --instrument '^GSPC' --price-column Close \
  --start 1999-01-27 --end 2010-12-31 \
  --rejection-bound 0.9 --seed 2011 --batch-folds 1 --resume \
  --output ../../outputs/local/selective-prediction/shmm-gspc-batched
```

Independent action input is a JSON object with an `events` array. Each record has `instrument`, `event_id`, `effective_session` (ISO date), `kind` (`split` or `cash_dividend`), `value` (positive split ratio or cash per post-split unit), `source_id`, `source_version`, `source_sha256`, and optional `available_at` (ISO date or aware timestamp). Supply the file's exact SHA-256, the declared raw-price semantics and the applicable market calendar. Existing price CSV action columns remain supported and are reconciled against matching events. The file digest proves input identity, not the stated source's independent authenticity or PIT availability. The daily engine rejects timestamped actions without a precise cutoff and known-late actions; unknown/date-only availability remains an explicitly unverified exploration assumption.

## Research 04 B2 — sHMM Study (`shmm-study`, `SP-067`/`SP-068`)

`selective-prediction shmm-study` (`run_shmm_study` / `scripts.shmm_study`) fits each walk-forward fold's Root HMM (5 states, context length 3, 10 restarts), RR Original (visit bound 0.1), RR Approximation (independent engineering comparison), and Ambiguity HMMs (8 states, sequence length 5) once per fold, sharing the Root HMM fit across `naive`, `rli`, `H04` (State Risk), and `H05` (observable next-direction predictive log loss vs first-order Markov and Bernoulli baselines). The research layer uses `coverage_bound` in `0.1..1.0` (mapped to `rejection_budget = 1 - coverage_bound`) with an explicit `accept_all_valid` baseline at `1.0`, while keeping legacy `shmm --rejection-bound` unchanged. Paired circular moving-block bootstrap (`5,000` resamples, seed `20261220`, primary `L=20`, sensitivity `L=10/50/60`, Bonferroni two-sided `99%` CI across `H01`–`H05`) evaluates all five confirmatory hypotheses with explicit verdicts (`supported`, `no_positive_evidence`, `inconclusive`, `blocked`). Paper-style non-causal test inference (`B2-1A`) is marked `blocked` because Pidan & El-Yaniv (2011) does not unambiguously specify test-window forward filtering versus smoothing.


## CSR-BB V0.1 (SP-079/SP-080)

The opt-in close-signal policies retain the existing ATH drawdown, relative-strength
ranking, next-open fills and portfolio accounting. Both consume a per-stock
10-session signal window before portfolio selection, regardless of execution.
The retrigger policy additionally accepts a new lower-Bollinger-band crossing
after the episode's first DD signal while the stock remains in its drawdown zone.
The bands use 20 consecutive valid closes, population standard deviation and
two standard deviations; gaps and zero bandwidth invalidate the crossing.

From the repository root, with applicable data-use rights confirmed:

```sh
uv run --locked --project frameworks/selective-prediction python scripts/core_stock_rotation_study.py \
  --study-mode csr-bb-v01 --data-rights-confirmed --execution-id csr-bb-example
```

The locked U20 matrix pairs DD15/DD20 with and without BB retriggers and with
no fixed stop (diagnostic only) or an 8% stop, plus VOO buy and hold. Outputs
include separate raw signal dispositions, execution outcomes, actual fill and
daily equity ledgers, metrics, annual and stock breakdowns, provenance and
canonical checksums. Distinct execution IDs are required and non-empty output
directories are rejected. Both legacy study modes and their outputs are
unchanged. PIT availability, survivorship bias and daily-bar execution
uncertainty remain limitations; results are exploratory, not formal OOS or
live-trading evidence.
