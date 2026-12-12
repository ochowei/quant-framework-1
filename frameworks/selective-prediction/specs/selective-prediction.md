# Selective Prediction Framework

Spec category: Asset

## Objective

Provide four research-method selective prediction workflows and an Always-Up prediction baseline over pinned daily prices through shared data, prediction, selection and evaluation contracts, while preserving method-specific algorithms and outputs. Keep investment strategy and strategy evaluation separate, including the approved daily multi-asset portfolio data, strategy, execution and evaluation contracts within the existing Strategy capability.

## Scope

The four research workflows and integrated Always-Up baseline continue to accept one instrument with daily observations, verified Snapshot identity and their existing settings and outputs. The approved portfolio capability composes multiple existing `MarketData` values and one existing `PredictionBatch` under a fixed common out-of-sample period; it does not add a fifth prediction method or Repository asset type. Observation dates remain session dates. SP-001–SP-025 preserve the existing data, method, timing, evaluation and research-status obligations. SP-026–SP-037 define shared capabilities, decision-only contracts, adapters, compatibility, equivalence and resumable folds. SP-038–SP-044 define the integrated baseline. SP-045–SP-047 define versioned prediction/metric schemas and safe signal composition. SP-048–SP-059 define portfolio input, UTC calendar alignment, strategy, execution, evaluation and integrated engineering acceptance. Exploration assumptions do not establish point-in-time availability or executable trading.

The shared capability contracts are:

| ID | Input | Output | Responsibility |
|---|---|---|---|
| I01 Data Input | Explicit data path/reference, Snapshot manifest/member, instrument and price field | `MarketData` | Verify source identity, bytes and daily observation structure. |
| I02 Feature Preparation | `MarketData`, information cutoff and method configuration | Time-bounded feature/observation values | Prepare only values available by the information cutoff. |
| I03 Predictor | Prepared features and method-specific fitted state | Typed prediction value | Preserve each method's target and encoding. |
| I04 Reliability Estimator | Method-specific fitted/calibrated state and permitted prediction inputs | Native-scale `ReliabilityEstimate` or null with reason | Preserve probability, score, variance, rank or risk meaning. |
| I05 Selector | Prediction, optional reliability estimate and method policy | `Selection` | Record the method's acceptance, rejection, abstention or non-candidate decision. |
| I06 Prediction Output | Predictions and selections | Decision-only `PredictionBatch` | Validate and expose the shared prediction contract without outcomes. |
| I07 Prediction Evaluation | `PredictionBatch` and mature `OutcomeBatch` | Prediction `Metrics` | Evaluate only linked, mature outcomes with explicit denominators. |
| I08 Strategy | `MarketData` or `PortfolioMarketData` and optional decision-only predictions/selections | `StrategyResultBatch` or `PortfolioStrategyResultBatch` | Make investment decisions and record execution/valuation under explicit assumptions. |
| I09 Strategy Evaluation | `StrategyResultBatch` or `PortfolioStrategyResultBatch` and matured outcomes | Strategy `Metrics` | Evaluate realized single-instrument or portfolio performance separately from decisions. |

`SelectivePredictionMethod.run(request)` is the high-level entry point; the request identifies validated `MarketData` or its explicit input reference, instrument and method-specific settings. It coordinates applicable method-specific fitting/training, calibration, prediction and selection and returns a `PredictionBatch`. Always-Up needs no fitting, feature transformation or calibration. Method internals may combine I02–I05 when separation would change research behavior or create an unused abstraction. Strategy has no required prediction input under the common contract; the integrated Always-Up / Buy and Hold baseline MUST use its shared PredictionBatch in the configured research flow.

## Requirements

### SP-001 — Verified input

The entrypoint MUST reject a digest mismatch and malformed, nonpositive, duplicate, or unordered session prices.

### SP-002 — Mature training labels

Training MUST exclude rows whose target close is later than the training checkpoint.

### SP-003 — Historical confidence selection

Confidence-based decisions MUST use thresholds established from a chronological, training-only calibration sample.

### SP-004 — Historical VARD ranks

VARD MUST compute each uncertainty percentile exclusively from its prior monthly estimates.

### SP-005 — Defense ablations

VARD MUST output four defense decisions using negative expected return and the applicable aleatoric and epistemic rank filters.

### SP-006 — Coverage

Evaluation MUST divide accepted count by the number of evaluated predictions and retain rejected counts.

### SP-007 — Prediction output

The confidence-based and VARD workflows MUST emit instrument, decision and target period, prediction value, and acceptance, with method-specific reliability diagnostics.

### SP-008 — Allocation independence

VARD allocation evaluation MUST consume predictions outside the prediction workflow.

### SP-009 — Exploratory ranking

Confidence risk-coverage analysis using the evaluation batch MUST be reported separately from historical-threshold decisions.

### SP-010 — Discrete sHMM training

The sHMM workflow MUST encode each rolling window of binary close-to-close directions as one categorical observation, train initial, transition and emission probabilities with Baum-Welch, and select among parameterized random restarts by training likelihood. Its executable reference defaults MUST be five hidden states, three-day/eight-symbol observations, 2,000 training returns, 50 test returns and ten restarts.

### SP-011 — Training-only state statistics

Each sHMM state label MUST maximize posterior-weighted training label frequency. Visit rate MUST be the mean training posterior, and state risk MUST be posterior-weighted prediction error divided by posterior mass. Test labels MUST NOT affect these quantities.

### SP-012 — Naive state rejection

Naive-sHMM MUST order states by descending training risk and reject the longest prefix whose summed training visit rate does not exceed the configured rejection bound. Report the designed rejection rate separately from realized test coverage and risk.

### SP-013 — Randomized linear interpolation

RLI-sHMM MUST retain Naive's rejected states and reject the next highest-risk state with probability `p = (B - sum(v_rejected)) / v_next`, where `B` is the configured rejection bound and `v` is the training visit rate. A fixed seed MUST reproduce realized decisions; expected and realized rejection rates MUST be reported separately.

### SP-014 — Original recursive refinement

RR Original MUST identify heavy states, refine them recursively using the paper's constrained TrainRefiningHMM updates and Equation (3.2), preserve the hierarchical transition structure, and infer aggregate-state posteriors. It MUST estimate each leaf's visit rate and risk from training posteriors. A result MUST NOT be identified as RR Original unless these operations are used.

### SP-015 — RR approximation identity

The retained RR approximation MUST be independently named and reported as an approximation. It MUST NOT be substituted for or labeled as RR Original.

### SP-016 — Ambiguity HMM baseline

The ambiguity baseline MUST train separate positive-label and negative-label HMMs, classify from their log-likelihood difference, compute normalized absolute confidence, and derive rejection thresholds from training confidence only.

### SP-017 — Causal sHMM decisions

Each deployable sHMM prediction MUST use forward filtering and record its information cutoff, feature end date, target end date and training cutoff. No test-block smoothing or test labels may affect a prediction, state decision, rejection decision or threshold. Perturbing later prices MUST leave earlier deployable outputs unchanged.

### SP-018 — sHMM evaluation output

The sHMM output MUST retain method identity, direction, abstention, actual coverage, hit rate and selective risk alongside the timing fields. If a training-only ambiguity threshold cannot be established, affected predictions MUST abstain; test results MUST NOT be used to relax it.

### SP-019 — Chronos source identity

The Two-Stage M1 MUST record the exact Chronos model source, immutable revision, forecast sampling settings and any approved fine-tuned checkpoint identity. The public Chronos T5-Tiny checkpoint MUST be identified as a pretrained public checkpoint; it MUST NOT be described as the paper's fine-tuned Chronos T5-Large. Loading an approved fine-tuned checkpoint MUST be explicit and MUST NOT silently replace the configured public checkpoint.

### SP-020 — Two-Stage information timing

Each Two-Stage sample MUST identify its observation/decision time, 90-session feature window, target start, target end and label maturity time. A seven-observation target label MUST be used for training or validation only when its target end is strictly before the next split's first decision time. Chronological split boundaries MUST be fixed before evaluating the final test block; test labels MUST NOT affect model fitting, epoch selection, directional thresholds or reliability thresholds. Appending or perturbing observations after a fixed decision time MUST NOT change that decision's features, prediction or selection threshold.

### SP-021 — M1 probability and direction threshold

The Two-Stage M1 MUST derive Up and Down probabilities from the pinned Chronos forecast endpoint at the configured movement threshold and MUST calibrate separate direction thresholds on the chronological M1 validation block. The fitted direction thresholds MUST be frozen before M2 fitting and final testing. Each prediction MUST retain the forecast probabilities and selected direction or abstention.

### SP-022 — M2 reliability variants

The Two-Stage M2 MUST train CNN–Transformer reliability models separately for Up and Down M1 signals and separately for each configured variant: CNN–Transformer, CNN–Transformer with RevIN, and CNN–Transformer with RevIN plus learnable positional encoding. Its target MUST be whether the frozen M1 directional prediction is correct, including a false directional call when the realized label is Same. M2 features MUST end at the associated decision time.

### SP-023 — M2 validation operating point

For each instrument, variant and direction, M2 MUST select its reliability threshold from the designated validation predictions only, subject to validation selective risk no greater than 20% and coverage no less than 5% of eligible M1 directional signals. If no threshold satisfies both limits, M2 MUST abstain for that group and report the infeasibility; it MUST NOT lower the required coverage or raise the risk limit after observing results.

### SP-024 — Two-Stage output and denominators

Two-Stage outputs MUST identify the instrument, decision time, target interval, method and variant, M1 probabilities and direction, M2 reliability score where applicable, acceptance/abstention and applicable diagnostic reason. M1 coverage and M2 gate coverage MUST declare their denominators; M2 coverage MUST use eligible M1 directional signals, including signals later rejected by M2. Empty or undefined reliability scores MUST remain null rather than being represented as fabricated probabilities.

### SP-025 — Two-Stage data and research status

Two-Stage execution MUST consume a registered and byte-verified Snapshot or equivalent explicitly identified input. It MUST report point-in-time availability as unverified when the Dataset does not establish it and MUST NOT describe engineering exploration as formal point-in-time validation or exact paper reproduction.

### SP-026 — Shared capability boundaries

The Framework MUST define the responsibilities and public inputs/outputs of I01 Data Input, I02 Feature Preparation, I03 Predictor, I04 Reliability Estimator, I05 Selector, I06 Prediction Output, I07 Prediction Evaluation, I08 Strategy, and I09 Strategy Evaluation. A high-level `SelectivePredictionMethod` Protocol MUST coordinate method-specific training, calibration, prediction and selection. These are logical responsibilities; the Framework MUST NOT require one concrete class per capability or interchangeable internals where method semantics are coupled. Protocols or composition boundaries MUST have an actual consumer.

### SP-027 — MarketData contract

`MarketData` MUST identify its nonempty instrument, ordered observations, source and registered Dataset/Snapshot/member identity where applicable, verified input digest, frequency, price field and units/adjustment semantics when known. Each observation MUST distinguish its session/observation date from optional actual `observed_at`, `available_at` and `tradable_at` times. Unknown values MUST remain null/unknown; a session date MUST NOT imply a timestamp or point-in-time availability. Existing byte, date and price validation MUST be reused.

### SP-028 — PredictionBatch contract

Each prediction MUST contain a unique nonempty `prediction_id` within its batch; instrument; `method_id`; `variant_id`; decision time; information cutoff; optional training cutoff; target start and planned target end when knowable; prediction type and value; optional reliability `{name, value, unit}`; selection status and reason; and method-specific diagnostics. Prediction values MUST follow the declared type/encoding: expected return values use decimal return fractions; class values MUST declare their labels and meaning in diagnostics; probability distributions, if used, MUST be finite and sum to one within the declared numeric tolerance. Numeric values MUST be finite. A planned target end MUST NOT be inferred from future observations. A decision-facing batch MUST contain no realized return, direction, label, or other future outcome. Reliability MUST retain its method-native name and unit; methods MUST NOT be normalized to a common confidence scale.

Daily session dates MAY be represented as calendar dates. Timestamp values MUST be timezone-aware. A batch MUST NOT compare or order mixed date/timestamp granularities without an explicit conversion rule. `information_cutoff` MUST NOT be later than `decision_time`; an applicable `training_cutoff` MUST NOT be later than the information cutoff. Unknown target or cutoff times MUST remain null. If `prediction_value` is null, the prediction MUST be marked abstained and provide a reason.

### SP-029 — Selection status semantics

Selection records MUST identify their `prediction_id`, status, reason and method-specific diagnostics. Status MUST distinguish `accepted`, `rejected`, `abstained`, `not_applicable`, and `not_a_candidate`. Every status MUST have a nonempty reason code. `not_a_candidate` MUST mean the method's candidate condition did not apply, not low confidence. VARD's absence of a downside-defense candidate MUST use `not_a_candidate` and MUST NOT be represented as a generic abstention or reliability rejection.

### SP-030 — Outcome separation and maturity

`Outcome` MUST be stored independently from `PredictionBatch` and MUST reference exactly one known `prediction_id`. Outcome fields MUST distinguish actual target observation start/end, realized return, realized direction/label where applicable, label maturity time, and outcome availability time. A realized value MUST include its actual target observation end and label maturity time. Outcome availability time MUST remain null when its source availability is unknown and MUST NOT be inferred from the observation date. Outcome IDs MUST be unique; duplicates, unknown prediction references, or realized values without maturity metadata MUST fail validation. An Outcome MUST NOT be passed to a predictor, feature preparation step, selector, or Strategy decision. Immature outcomes MUST be excluded from evaluation and reported as ineligible.

### SP-031 — Prediction evaluation and Metrics

Prediction Evaluation MUST join predictions only with mature outcomes by `prediction_id`. Every metric MUST identify its name, value, method/variant/cohort and applicable sample window; rate metrics MUST expose numerator, denominator and denominator definition. Undefined metric values MUST be null. Evaluation MUST preserve the existing method-specific denominators: Confidence accuracy over all realized predictions, precision over predicted-up rows, coverage as accepted/all realized, selective risk as errors/accepted, and ex-post ranked risk-coverage as a separate analysis; VARD accuracy over realized rows, defense precision over accepted defensive calls, coverage as accepted/all realized and candidate retention as accepted/negative-expected-return defense candidates; sHMM coverage and actual rejection over evaluated rows, accuracy over non-abstaining predictions, hit-rate and selective risk over accepted predictions, and expected rejection distinct from actual rejection; Two-Stage M1 coverage over valid rows and M2 acceptance over eligible M1 directional signals, including those subsequently rejected by M2. It MUST NOT collapse Accuracy, Precision, Coverage and Selective Risk into one metric.

### SP-032 — Strategy and StrategyResult boundary

`Strategy` MUST accept `MarketData` and optional decision-only Prediction/Selection signals and MUST NOT depend directly on a concrete predictor/model. A strategy that does not use predictions MUST be callable without signals. Its decision path MUST NOT receive Outcome. `StrategyResult` MUST identify the strategy and instrument and distinguish decision time, intended and actual execution time/price where known, target and actual exposure, turnover, costs, asset/cash/total value, and realized period return. `Strategy Evaluation` MUST be a separate consumer of StrategyResult and matured market outcomes; it MUST report undefined metrics as null and MUST NOT alter prior decisions.

The VARD allocation integration MUST retain its seven existing allocations—Buy and Hold, Static 60%, MA120, A, B, C and D—and monthly semantics: initial full exposure, 60% defensive exposure, 10 bps cost per unit exposure change, zero cash return, and current CAGR, MDD and Sharpe calculations. CAGR MUST continue to annualize monthly compounding over 12 months; MDD MUST include initial wealth; Sharpe MUST annualize the mean divided by sample standard deviation of monthly net returns at zero risk-free rate. The same-close execution assumption and unresolved tradability limitation MUST remain explicit; it MUST NOT be described as resolved or live-tradable.

For the existing VARD allocation, exposure values are portfolio fractions with no leverage, returns/costs are decimal portfolio-return fractions, the transaction-cost rate is 0.001 per unit of exposure turnover, and cash return is zero. Market prices and asset values retain their declared source units/currency; unknown currency MUST remain unknown rather than inferred.

### SP-033 — Contract validation and serialization

Shared contract validation MUST reject missing or duplicate identifiers, malformed or impossible time ordering, non-finite numeric values, inconsistent prediction type/value pairs, duplicate Outcomes and invalid maturity metadata. Undefined or unknown fields MUST serialize as JSON null, never NaN or infinity. Validation failures MUST raise a documented `ContractValidationError` identifying the invalid field or relationship. A valid abstention, infeasible threshold, or VARD non-candidate MUST be represented as data with a reason, not as a malformed-contract error.

### SP-034 — Legacy compatibility

Integration MUST preserve the existing CLI method names, flags, defaults, command behavior, output filenames and legacy columns. New decision-facing adapters MUST omit realized Outcome fields even where a legacy output retains them for compatibility. Any future breaking output migration MUST be separately versioned and approved before implementation.

### SP-035 — Method identity and optional dependencies

Common adapters MUST preserve Confidence's historical calibration and ex-post risk-coverage distinction; VARD's native aleatoric/epistemic estimates, prior-only ranks and A–D defensive semantics; all five sHMM method identities, causal filtering and expected/realized rejection distinctions; and Two-Stage M1/M2, three reliability variants, direction-specific thresholds, separate denominators, pinned model source and infeasible-threshold abstention. Method diagnostics MUST preserve method-native details without implying cross-method score comparability. Optional Two-Stage dependencies MUST remain isolated so common contracts and other methods work without that extra.

### SP-036 — Predeclared compatibility equivalence

Before implementing adapters, maintainers MUST freeze one fixed representative existing input/configuration for each of Confidence, VARD, sHMM and Two-Stage, including data/member digests, settings, seed and model revision where applicable. Compare decision and target times, method/variant IDs, prediction types/values, selection masks/reasons, method-specific diagnostics, metric sample counts/denominators, and the seven VARD strategy outputs. IDs, ordering keys, dates, types, booleans, status/reason codes, counts and null placement MUST match exactly. Finite numeric values MUST satisfy `abs(candidate - reference) <= 1e-8 + 1e-6 * abs(reference)`; any selection change at a threshold boundary is a failure regardless of numeric tolerance. Compare reliability only within the same method and unit.

### SP-037 — Resumable sHMM fold batches

An sHMM run MAY be divided into contiguous batches of its original walk-forward folds. Every batch MUST use the same complete requested sample, input digest, settings, method set, implementation and runtime fingerprint. Fold indices, training windows, training cutoffs, seeds and target dates MUST match a monolithic run exactly; date-slicing that re-anchors a later batch is not equivalent. A batch MUST be checkpointed atomically with its fold range, row count and digest before progress advances. Resume MUST verify the manifest and every committed batch digest and MUST reject changed inputs, settings, code, runtime or batch size. Interrupted, uncommitted output MUST be safely rerunnable. Final predictions and evaluation files MUST be emitted only after all folds complete; assembled rows MUST have complete method/target coverage, unique keys and the same ordering and values as a monolithic run.

### SP-038 — Integrated Always-Up baseline

The Framework MUST expose the deterministic baseline through the existing SelectivePredictionMethod/PredictionBatch contracts and existing executable entrypoint, with method_id `always_up`, variant_id `baseline`, prediction_type `binary_direction`, prediction_value 1, class labels 0 = non_up and 1 = up, and one trading-session prediction horizon. Every valid decision MUST emit a ReliabilityEstimate named `fixed_confidence_score`, value 1.0, unit `fixed_acceptance_score`, and SelectionStatus.ACCEPTED with reason `always_accept`. This score MUST NOT be represented as a calibrated probability, empirical accuracy or cross-method comparable reliability. No model fitting, feature transformation or random seed is required. The baseline MUST use the shared prediction evaluation and strategy interfaces, not a separate end-to-end Buy and Hold pipeline. The four existing research methods and optional dependencies MUST remain unchanged.

### SP-039 — Daily sessions and independent outcomes

For the integrated baseline the requested inclusive start/end dates MUST be aligned inward to applicable scheduled exchange sessions using a versioned, independently specified trading calendar (not inferred from the future observed price rows); for other markets use their declared applicable session convention. The run MUST verify unique ascending positive finite prices and complete expected sessions within the aligned interval, reject missing/unexpected sessions, out-of-coverage boundaries or fewer than two sessions, and record requested/actual dates, calendar identity/version, price field, units, adjustment semantics and verified Dataset/Snapshot/member identity. A target MUST refer to the next scheduled trading session, or remain unknown when no prospective schedule is available; execution of the baseline requires a verified applicable calendar. Predictions MUST be produced for the scheduled decision sessions in the interval, with no training cutoff and without reading future price values. The initial unconditional decision MUST be fixed before the modeled first close. Actual target end, return and direction MUST enter separate Outcome records only after observation, not decision records; realized return is P_next/P_current−1, direction is +1, 0, −1 by its sign, and binary label is 1 only for a strictly positive return. No outcome outside the fixed evaluation interval may enter metrics. A last-session forecast without an in-window mature label MUST remain ineligible; unknown availability stays null. Session-date maturity at target close is an explicit exploration convention, not PIT evidence. Perturbing future values MUST NOT affect earlier decisions.

### SP-040 — Daily Buy and Hold decisions

The reusable strategy `buy_and_hold_daily` MUST implement the existing Strategy contract and accept the integrated baseline's decision-only predictions/selections, mapping each accepted Up to full target exposure (1.0). Under the integrated baseline, missing, duplicate, mismatched or contradictory required signals MUST fail explicitly rather than silently bypass prediction. Preserve the public no-prediction Strategy capability: the Buy and Hold strategy can also be invoked independently with no signals, with the same unconditional exposure rule, but the integrated research entrypoint MUST use the baseline predictions. Start in cash, enter full exposure once at the first session close under the precommitted execution assumption, keep it unchanged thereafter, and mark to market at the final close without a sale. No leverage, external flows, discretionary rebalancing or repeated purchases on repeated Up signals. Decision records MUST NOT contain later realized values; adjusted close is an estimation anchor, not actual execution price. VARD's existing monthly `buy_and_hold` ID, assumptions and output MUST remain unchanged.

### SP-041 — Daily return and valuation contract

For the Buy and Hold baseline use one declared total-return proxy price series (SPY uses Adj Close), no separately credited dividends, fractional exposure, zero cash yield, no personal tax or slippage simulation. Initial capital C MUST be finite and positive; initial fee fraction c = fee_bps/10000 MUST be finite with 0 <= c < 1, default zero. Fees are fractions of pre-fee initial capital, not a quoted actual trade-notional commission. Model one initial fee C*c and no later or exit fees; daily equity V_t=C*(1-c)*P_t/P_0, cash zero after entry, turnover 1 on entry and 0 thereafter. The first daily return MUST be null (initial fee is separately recorded), subsequent returns V_t/V_(t-1)-1; the initial pre-fee capital MUST enter the drawdown peak but MUST NOT create a fictitious session or a volatility sample. Equity MUST reconcile to the same compounded daily return path with initial cost applied once. Reject invalid costs, incompatible price semantics, inconsistent or incomplete interval outcome joins and non-finite results rather than silently compress missing days. Use separate mature StrategyOutcome values, and retain unknown actual execution price/time rather than fabricating trades. The daily evaluator MAY reuse validated calculation components for other compatible daily strategies without changing the StrategyEvaluator Protocol.

### SP-042 — Daily strategy metrics

DailyStrategyEvaluator MUST provide a reusable daily equity/return/drawdown calculation and implement StrategyEvaluator.evaluate returning Metrics. Report initial capital, final equity, total return = V_T/C−1, CAGR = (V_T/C)^(1/Y)−1 with Y = actual elapsed calendar days/365.25, MDD = min(V_t/max(C,V_0,...,V_t)−1), annualized sample standard deviation of post-entry daily returns times sqrt(252), Sharpe = mean daily excess return / sample standard deviation times sqrt(252), Calmar = CAGR/abs(MDD), session count, trade count and total fee in declared currency. Risk-free annual effective rate defaults to zero; if configurable, it MUST be finite and greater than −1 and converted to (1+r_f)^(1/252)−1. Use ddof=1. Undefined ratios, insufficient samples or zero denominators MUST produce null; volatility for a constant series with sufficient samples is zero. Do not annualize an initial fee as a daily sample. No fabricated daily outcome or terminal sale. Existing VARD monthly metrics MUST remain unchanged.

### SP-043 — Baseline prediction metrics

SharedPredictionEvaluator MUST evaluate Always-Up using its binary non-up/up definition (strictly positive realized return is Up; flat is Non-Up). For N evaluable mature predictions and U actual Up outcomes, accuracy = U/N, coverage = accepted mature/N = 1 when N > 0, and selective risk = incorrect accepted/accepted = (N−U)/N. Emit numerators, denominators and ineligible count; with no mature evaluable labels the three rates MUST be null. No score-based ranking claim or calibration claim is valid for the constant score. Other method-specific labels and denominator definitions MUST be preserved. Evaluation inputs MUST exclude labels not mature by the specified evaluation cutoff, including outcomes after the requested end; unknown PIT availability MUST be disclosed.

### SP-044 — Baseline execution and evidence

The existing selective-prediction entrypoint MUST expose an integrated Always-Up / Buy and Hold execution, not a separate executable or special bypass; accept configurable instrument, verified input paths, dates, initial capital, currency, fee and declared price/calendar conventions. Preserve all legacy CLI choices, defaults, flags and schemas. Output decision-only predictions.csv, separately linked outcomes.csv, equity.csv (session, proxy price, asset/cash/total value, daily return, drawdown, exposure, turnover, fee amount), evaluation.json with separately identified prediction and strategy metrics, and run.json with actual configuration, data/calendar/price provenance, assumptions, environment and research status. Use a fresh output directory and retain unknowns as null. No Two-Stage optional dependency or model download is required. The SPY case MUST be fixed separately from reusable code and verified through an independent direct price-ratio and label calculation plus independent rerun; exact discrete fields and null placement, finite numeric tolerance abs(diff) <= 1e-8 + 1e-6*abs(reference). Exploration is not formal research or proof of executable trades; applicable DATA/EXP/RESULT requirements remain in force.

### SP-045 — Versioned prediction signal provenance

`PredictionBatch` MUST support `schema_version` 1 and 2. Version 1 MUST retain its existing field set, values and serialization; v1 predictions MUST have null `signal_available_at`, `model_revision` and `threshold_revision`, and readers MUST NOT rewrite historical v1 data. Version 2 adds those three per-prediction fields. Unknown or not-applicable values MUST remain null and MUST NOT be inferred from `decision_time`, a session date, `information_cutoff` or `training_cutoff`.

When present, `signal_available_at` MUST be a timezone-aware UTC timestamp representing when the signal was actually ready for a decision. A v2 prediction's `decision_time` and `information_cutoff`, and its optional `training_cutoff`, MUST be timezone-aware timestamps so the existing cutoff ordering and availability comparison use comparable precision; `training_cutoff` MUST remain no later than `information_cutoff`, which MUST remain no later than `decision_time`. `target_start` and `target_end` retain the SP-028 date/timestamp semantics. `model_revision` and `threshold_revision` MUST identify the exact applicable model and threshold versions; use null when unknown or not applicable. Their referenced run or method diagnostics MUST retain the applicable source/configuration identity and the existing method-specific training and validation cutoffs. These fields do not establish point-in-time data availability by themselves. Methods MUST preserve their existing cutoff, purge and no-future-data obligations in SP-002, SP-003 and SP-020–SP-023.

### SP-046 — Signal compatibility and decision-time availability

`Strategy.run` MUST remain callable without prediction signals. Existing v1 strategy behavior and output MUST remain compatible. For v2 signals, before a signal can affect a decision, the consuming Strategy MUST require a non-null `signal_available_at` no later than that prediction's timezone-aware `decision_time`, compared as instants. A date-only decision time, unknown availability, future availability, or a signal whose availability cannot be compared MUST be rejected explicitly with `ContractValidationError`; it MUST NOT be treated as an available signal.

Each Strategy MUST define and validate its applicable signal compatibility, including instrument, method/variant where constrained, prediction encoding, target interval/horizon, selection status and reason, and method-native reliability semantics when used. It MUST reject incompatible signals instead of silently ignoring or coercing them. Strategies MUST preserve Selection status and reason, MUST NOT compare or rank reliability values across methods, and MUST NOT translate a rejected, abstained, not-applicable, not-a-candidate or missing signal into a sell decision. A required missing signal MUST fail explicitly; an optional no-signal path MUST retain its declared strategy behavior. Outcome MUST remain outside the Strategy decision input. The same concrete Strategy implementation MUST consume compatible v2 batches from two distinct methods, without method-specific changes between calls, when their decision meaning and horizon match.

### SP-047 — Versioned metric attribution

`Metrics` MUST support schema versions 1 and 2. Version 1 MUST retain its existing field set, values, uniqueness semantics and serialization; historical v1 metric data MUST NOT be migrated or reinterpreted. Version 2 adds `strategy_id` and `portfolio_id` to `Metric` and an optional top-level `currency` field to `Metrics`. A v2 portfolio metric MUST declare its currency; the declared currency MUST be serialized with the Metrics batch. `method_id` MUST identify a prediction method only and MUST NOT be used in a v2 metric to stand in for a strategy. A v2 strategy metric MUST include `strategy_id`; a v2 portfolio metric MUST include both `strategy_id` and `portfolio_id`. When `method_id` is also present, it MUST retain predictor identity and the metric MUST explicitly be attributable to both identities. A v2 metric with neither predictor nor strategy identity MUST fail validation. V2 metric uniqueness MUST include `strategy_id` and `portfolio_id` alongside the existing metric, method, variant, cohort and window fields.

### SP-048 — Portfolio market data and common out-of-sample period

`PortfolioMarketData` MUST identify a nonempty `portfolio_id` and contain at least two `PortfolioMarketMember` values with distinct instrument IDs. Each member MUST retain its existing `MarketData`, inclusive out-of-sample start/end instants, optional training and validation cutoffs, calendar ID/version and expected UTC session-close instants. Unknown cutoffs MUST remain null and MUST NOT be inferred from session dates or prediction timestamps. Present cutoffs MUST precede the member's out-of-sample start and preserve training-before-validation ordering.

The portfolio MUST declare the exact inclusive intersection of member out-of-sample intervals: common start equals the latest member start and common end equals the earliest member end. Both boundaries MUST be timezone-aware instants normalized to UTC; an empty intersection MUST fail. Each member's expected session-close instants within the common period MUST be unique, ordered and identified by its calendar ID/version. Within the common period, every expected close MUST match exactly one existing `MarketObservation.observed_at`, and every member observation in the common period MUST match a listed expected close. The contract MUST NOT infer exchange closures from missing price rows, alter an instrument's observations, or imply point-in-time validity from calendar identity alone.

Portfolio members MUST declare the same known `MarketData.price_unit` for portfolio arithmetic. The portfolio result currency MUST match that unit. Currency conversion and FX observations are outside this contract; unknown or mixed units MUST fail portfolio strategy evaluation rather than be inferred or combined.

### SP-049 — Portfolio prices aligned as of decision time

Portfolio price alignment MUST accept an aware decision timestamp normalized to UTC and use only a member observation whose aware `observed_at` and aware `available_at` are both no later than that decision instant. Unknown or date-only availability MUST remain unusable for timestamp alignment; alignment MUST NOT infer availability from `session_date`, `observed_at`, a cutoff or a calendar. For a known closure or a session whose current price is not yet available, alignment MAY return the latest earlier price that was actually available by the decision time and MUST retain its original timestamps so its age is explicit. A missing expected session MUST fail portfolio construction; no future price may fill it. If no prior price is provably available, alignment MUST fail instead of fabricating a value.

When a `PredictionBatch` is used with portfolio data, every prediction instrument MUST belong to the portfolio and its decision instant MUST lie within the declared common period. Prediction IDs remain batch-unique, and input/output association MUST use both instrument and prediction ID. Existing selection status, method-native reliability and v2 availability checks remain in force; no cross-method or cross-instrument reliability ranking is permitted.

### SP-050 — Versioned portfolio strategy result

`PortfolioStrategyResultBatch` MUST have schema version 1, a nonempty `portfolio_id`, a nonempty `strategy_id`, the portfolio members' common declared price unit as its currency and one or more uniquely identified portfolio results. Each result MUST identify an aware UTC decision time, positive NAV, free cash, restricted short collateral, gross exposure and net exposure. Its positions MUST identify the instrument and position, optional executed trade, signed finite target weight and signed finite actual weight, all measured as fractions of NAV. Position instruments and IDs MUST be unique within a result.

Gross exposure MUST equal the sum of absolute actual weights; net exposure MUST equal their signed sum. Target and actual gross exposures MUST NOT exceed the batch's declared limit, which MUST be positive and at most 100%. Free cash and restricted collateral MUST be nonnegative. Restricted short collateral MUST equal 100% of short notional and MUST NOT be treated as available for long exposure. NAV MUST equal free cash plus restricted collateral plus signed position market values derived from actual weights and NAV, within `abs(candidate - reference) <= 1e-8 + 1e-6 * abs(reference)`. The existing single-instrument `StrategyResultBatch` v1 fields, 0–1 exposure constraint and serialization MUST remain unchanged.

### SP-051 — Separate close valuation and Open execution inputs

`PortfolioMarketMember` MAY contain an `execution_market_data` value in addition to its existing `market_data`. Strategy `market_data` MUST use the daily `Close` field for signal/valuation; `execution_market_data` MUST use the same instrument, daily frequency, known price unit and declared calendar/session-date keys, with `price_field="Open"`. This separation MUST NOT reinterpret or replace the existing `MarketData` value.

A simulated fill MUST use only the `Open` observation for the first expected session after its decision session. Its `observed_at`, `available_at` and `tradable_at` MUST be aware UTC instants, and availability and tradability MUST be no later than the observed Open instant. An absent Open row, unknown timestamp, late-available price or late-tradable price MUST produce no fill at that scheduled Open. A strategy MUST NOT substitute the same-session Close or a later session's Open for that order. Calendar identity and supplied timestamps are caller-declared evidence; validation MUST NOT claim external calendar authentication or verified point-in-time data.

### SP-052 — Multi-asset Buy and Hold and threshold allocation

The existing I08 Strategy capability MUST accept `PortfolioMarketData` with optional decision-only `PredictionBatch` and return `PortfolioStrategyResultBatch`. Multi-asset Buy and Hold MUST default to equal initial long weights, allow explicit initial weights, enter at the next scheduled Open after the common-period start, and perform no periodic rebalancing. Missing or unavailable Open prices MUST leave the relevant capital uninvested.

A configurable signal rule MUST bind one instrument to an exact `method_id`, `variant_id`, native reliability name/unit and per-instrument threshold, with explicit signed target weights for Up and Down directions. It MUST NOT rank or compare reliability across methods or instruments. Dynamic decisions MUST use schema-v2 signals whose `signal_available_at` is known and no later than `decision_time`; incompatible, unavailable or future signals MUST fail closed, and rejected, abstained or below-threshold signals MUST NOT become sell actions or otherwise alter an existing position.

### SP-053 — Deterministic position and exposure limits

Portfolio strategy settings MUST support a positive gross exposure limit no greater than 100% and a per-instrument exposure limit. Requested positions above a per-instrument cap MUST be clipped to that cap; when combined requested positions exceed the gross limit or available capital, the eligible requests MUST be scaled proportionally and deterministically without ranking reliability. Long exposure MUST be funded by free cash; restricted short collateral and short proceeds MUST NOT fund long positions. The strategy MUST maintain nonnegative free cash, fully reserve short collateral equal to short notional, and reject or scale orders that would exceed the limits. Exposure-limit comparisons MUST allow at most an absolute tolerance of `1e-8` for floating-point rounding; a larger excess MUST fail validation. Reversal signals MUST close an existing position at the next scheduled Open; they MUST NOT open the opposite position at that same Open.

### SP-054 — Daily execution, holding and explicit costs

Signals, take-profit conditions and holding limits MUST be confirmed using the Close stream and executed only at the next scheduled Open under SP-051. A configured maximum holding period MUST count the instrument's completed sessions while held. Take-profit MUST use the close-confirmed threshold and the actual next Open fill; a gap MUST use the observed Open price, not the threshold price. OHLC intraday triggers are outside the default capability.

Commission, slippage, short-borrow cost, short-distribution cost and cash return MUST be explicit settings with zero-cost/zero-cash-return defaults. Commission and slippage MUST be charged only on executed notional; borrow and configured distribution costs MUST be charged only while short. The scalar daily price contract supplies no dividend events, so the default distribution cost is zero and MUST NOT be described as dividend-accurate. Valuation MUST use the Close stream, execution MUST use the Open stream, and no `Adj Close` value may be represented as a fill price or combined with separately counted dividends.

### SP-055 — Portfolio trade and accounting records

Each daily portfolio result MUST retain every executed trade for that valuation date, signed position quantity, mark price, original mark observation/availability times, target and actual weights, turnover, transaction and financing costs, free cash, restricted short collateral, Gross/Net Exposure and NAV. The batch MUST retain JSON-compatible initial-capital, cost/cash settings and input Snapshot/calendar provenance so the run can be reviewed and compared. The batch MUST use a strictly increasing UTC valuation timeline and must reconcile NAV and short collateral under SP-050. No result may claim a fill when its execution record or required Open timing evidence is absent.

### SP-056 — Independent portfolio equity and return metrics

I09 MUST evaluate `PortfolioStrategyResultBatch` independently from prediction methods and strategy implementations. The equity series MUST use the validated daily NAV values; returns MUST be consecutive NAV ratios; total return MUST be final NAV divided by initial NAV minus one; CAGR MUST use actual elapsed UTC calendar days divided by 365.25; and MDD MUST use the running peak including initial NAV. Undefined results MUST be null. Evaluation MUST report trade count, turnover, transaction costs, financing costs, Gross/Net Exposure and declared currency.

### SP-057 — Portfolio risk metrics and annualization

Annualized volatility MUST use the sample standard deviation (`ddof=1`) of daily NAV returns multiplied by `sqrt(periods_per_year)`. Sharpe MUST use the mean daily excess return divided by that same sample standard deviation and annualization factor; an annual effective risk-free rate MUST be converted to its matching daily effective rate. Zero denominators or insufficient samples MUST yield null; a constant series with sufficient returns MUST have zero volatility. Equity daily series default to 252 periods/year and 24/7 daily series to 365; mixed calendars MUST supply an explicit portfolio annualization factor rather than infer one.

### SP-058 — Comparable portfolio benchmark evaluation

Baseline and strategy comparison MUST require the same portfolio ID, currency, exact daily valuation timeline, initial NAV and declared cost/cash assumptions recorded with each result batch. Evaluation MUST report baseline and active total returns and their difference; it MUST reject mismatched periods, capital or cost/cash settings instead of trimming the data after observing results. Existing single-instrument evaluator formulas and Metrics v1 serialization MUST remain unchanged. Portfolio Metrics MUST use schema v2 with independent `strategy_id` and `portfolio_id` attribution.

### SP-059 — Fixed integrated multi-asset acceptance

The integrated acceptance MUST reuse a byte-verified historical dataset, an available prediction entrypoint and controlled effective signals. It MUST exercise both multi-asset Buy and Hold and at least one dynamic strategy through the shared contracts, and independently verify at least one fixed return/NAV result, actual next-Open execution, a no-fill case, and a risk/position behavior. The acceptance MUST record source, model/method, strategy, version, price/session assumptions and independent expectations. It MUST not claim point-in-time validity or investment performance from controlled/synthetic execution timestamps.

## Acceptance Criteria

- SP-001: Method: pytest — Verify bytes and reject invalid price rows.
- SP-002: Method: gherkin — Exclude labels after the checkpoint.
- SP-003: Method: pytest — Extend test data and compare earlier confidence thresholds and decisions.
- SP-004: Method: pytest — Verify warmup and a prior-only empirical rank.
- SP-005: Method: pytest — Check all four ablations on positive and negative predictions.
- SP-006: Method: pytest — Verify acceptance counts and coverage when outcomes include rejected observations.
- SP-007: Method: pytest — Exercise the confidence-based and VARD walk-forward workflows and inspect the contract.
- SP-008: Method: pytest — Evaluate the same predictions against the VARD allocation and buy-and-hold baseline.
- SP-009: Method: pytest — Compute ranked risk without replacing the original acceptance mask.
- SP-010: Method: pytest — Check categorical-symbol encoding, normalized HMM parameters, Baum-Welch fitting and seeded restart selection.
- SP-010: Method: manual-review — Compare the executable reference defaults with the paper's five-state, three-day, 2,000/50, ten-restart setup.
- SP-011: Method: pytest — Independently verify posterior-weighted labels, visit rates and risks against hand-calculated values.
- SP-012: Method: pytest — Check descending-risk prefix selection, exact boundary behavior and the training rejection mass.
- SP-013: Method: pytest — Verify the RLI probability formula, fixed-seed decisions and distinct expected/realized rejection rates.
- SP-013: Method: gherkin — Emit reproducible randomized decisions while preserving the configured expected rejection bound.
- SP-014: Method: pytest — Check Equation (3.2), constrained transition probabilities, aggregate posteriors and leaf statistics.
- SP-014: Method: manual-review — Compare the implementation with Section 3.3.2, Algorithm 1 and Equation (3.2); verify the original-method label is warranted.
- SP-015: Method: pytest — Verify the approximation has a distinct method identifier and cannot be reported as RR Original.
- SP-016: Method: pytest — Check two class-conditional HMMs, normalized log-likelihood margin and training-only threshold behavior.
- SP-016: Method: gherkin — Apply the ambiguity baseline's training-derived threshold to later sequences without refitting it on test labels.
- SP-017: Method: pytest — Perturb prices after a prediction cutoff and compare all earlier deployable decisions and state posteriors.
- SP-017: Method: gherkin — Expose the four required timing fields for each daily out-of-sample prediction.
- SP-018: Method: pytest — Reconcile emitted predictions, abstentions, expected rejection, actual coverage, hit rate and selective risk.
- SP-018: Method: gherkin — Abstain when a training-only ambiguity threshold is unavailable and retain that reason in output.
- SP-019: Method: manual-review — Verify model ID, immutable revision, sampling settings, checkpoint identity and explicit distinction between public Tiny and fine-tuned Large.
- SP-019: Method: pytest — Reject an unpinned source or a silent switch between the public checkpoint and an approved fine-tuned checkpoint.
- SP-020: Method: gherkin — Exclude a seven-observation label whose target end reaches the next split's first decision time.
- SP-020: Method: pytest — Verify observation, decision, target and maturity times; purge labels across each split; perturb future rows and compare frozen earlier outputs.
- SP-021: Method: pytest — Derive distinct Up and Down thresholds from the M1 validation block and prove later outcomes cannot change them.
- SP-021: Method: gherkin — Emit the validation-calibrated direction or abstention with forecast probabilities.
- SP-022: Method: pytest — Verify all three model variants, direction-separated fitting and correctness labels that count Same outcomes as incorrect directional calls.
- SP-023: Method: pytest — Select only feasible risk/coverage operating points, abstain when none is feasible and retain the configured limits.
- SP-023: Method: gherkin — Reject a signal when the validation group has no threshold satisfying both limits.
- SP-024: Method: pytest — Reconcile common prediction fields and M1-signal coverage denominators across accepted, rejected and empty groups.
- SP-025: Method: data-validation — Verify actual Snapshot bytes and member hash; review the declared PIT status separately from engineering execution.
- SP-025: Method: manual-review — Compare the recorded source and method boundaries with the Chronos T5 paper and the 2026 Two-Stage paper; report unavailable weights/data and non-reproduced steps.
- SP-026: Method: manual-review — Review the nine capability responsibilities and SelectivePredictionMethod coordination boundary; confirm no empty or forced one-class-per-capability abstractions.
- SP-027: Method: pytest — Validate MarketData identifiers, Snapshot/member identity, ordered observations, nullable availability/tradability times, and reuse of existing data verification.
- SP-028: Method: pytest — Validate required prediction fields, unique IDs, type/value shape, method-native reliability, future-data exclusion and abstention reasons.
- SP-028: Method: gherkin — Perturb observations after an information cutoff and verify prior decisions and selection outputs are unchanged.
- SP-029: Method: pytest — Exercise all selection statuses and require a reason, including a VARD positive-return/no-defense candidate without converting it to abstention.
- SP-030: Method: pytest — Reject duplicate/unknown outcome IDs and realized values without maturity metadata; prevent immature outcomes from reaching evaluation or Strategy decisions.
- SP-030: Method: gherkin — Keep a label unavailable to a decision until its maturity and outcome-availability times.
- SP-031: Method: pytest — Check mature-outcome joins, per-method numerators/denominators, all-rejected and empty cohorts, and null undefined metrics.
- SP-032: Method: pytest — Run a strategy without prediction signals, prove later outcomes cannot change earlier decisions, and preserve all seven VARD allocation formulas and assumptions.
- SP-033: Method: pytest — Reject invalid IDs, timestamps, time ordering, infinities, type/value mismatches and maturity contradictions; serialize undefined values as JSON null.
- SP-034: Method: manual-review — Compare CLI help, invocations, output filenames, legacy schemas and method behaviors before and after integration.
- SP-035: Method: manual-review — Compare each adapter with SP-001–025 and its method variant/denominator semantics; verify Two-Stage optional dependencies remain isolated.
- SP-036: Method: reproduction — Run each fixed representative case from the pinned inputs and compare the adapter against its frozen existing workflow under the declared field and numeric tolerances.
- SP-037: Method: pytest — Interrupt and resume a deterministic sHMM fold batch; reject checkpoint drift or corruption and compare assembled rows with a monolithic run.
- SP-037: Method: gherkin — Resume contiguous folds from the same complete sample without changing original training windows or seeds.

- SP-038: Method: pytest — Verify fixed prediction, native score, acceptance and common method/strategy composition without training.
- SP-039: Method: pytest — Check calendar boundaries, missing sessions, independent label alignment, strict flat/non-up definition, and last-session ineligibility.
- SP-039: Method: gherkin — Perturb future prices and verify earlier predictions and decisions are unchanged.
- SP-040: Method: pytest — Verify common prediction-to-exposure flow, no-signal compatibility, rejection of inconsistent signals, one entry and no terminal sale.
- SP-041: Method: pytest — Hand-check equity, initial fee, daily return alignment, drawdown and invalid data/fees.
- SP-042: Method: pytest — Independently calculate daily metrics including insufficient samples, constant returns, zero drawdown and nonzero fee.
- SP-043: Method: pytest — Reconcile mature prediction counts, accuracy, coverage, selective risk and nulls, preserving existing method semantics.
- SP-044: Method: gherkin — Execute the integrated baseline via the common entrypoint and compare prediction and strategy outputs with known prices.
- SP-044: Method: manual-review — Check CLI compatibility, distinct metric identities, declared assumptions, provenance, output and independent dependency isolation.
- SP-044: Method: reproduction — Compare the pinned SPY exploration with independent price/label formulas and an independent rerun under the predeclared tolerance.
- SP-045: Method: pytest — Validate v1/v2 PredictionBatch fields, UTC availability timestamps, optional revision identifiers, cutoff precision/order and exact v1 serialization compatibility.
- SP-046: Method: gherkin — Compose one Strategy with two distinct, compatible v2 method batches; reject unknown/future availability and incompatible signals while retaining the no-signal path.
- SP-046: Method: pytest — Check compatibility by instrument, method/variant constraints, prediction encoding, horizon, selection status and native reliability use; verify unavailable signals never become sell actions.
- SP-047: Method: pytest — Validate schema v2 identity and portfolio currency requirements, uniqueness, separate strategy/portfolio attribution from method identity, and retain exact v1 Metrics serialization.
- SP-048: Method: pytest — Validate distinct instruments, exact inclusive OOS intersection, UTC normalization, cutoff ordering, calendar identities, complete expected sessions and one known shared price unit while preserving existing MarketData values.
- SP-048: Method: gherkin — Compose different market calendars over their fixed common OOS intersection without extending or selecting favorable subperiods.
- SP-049: Method: pytest — Reject missing expected sessions, unknown/future price availability and invalid prediction instruments; use only the latest price available by decision time across known closures and preserve source times.
- SP-049: Method: gherkin — Perturb later observations and verify an earlier portfolio price alignment is unchanged.
- SP-050: Method: pytest — Validate v1 portfolio result identity, signed weights, exposure arithmetic, cash/NAV consistency, short collateral, uniqueness and no-leverage limits while retaining exact single-instrument v1 compatibility.
- SP-051: Method: pytest — Validate the optional Open stream's instrument, field, frequency, currency and session identity; reject unknown, late or untradable Open fills.
- SP-051: Method: gherkin — Reject an unavailable next Open without substituting Close or a later session's Open.
- SP-052: Method: gherkin — Verify equal/configured initial Buy and Hold weights with no rebalancing and method-native per-instrument threshold signals.
- SP-052: Method: pytest — Reject future/unknown signal availability and incompatible rules; ensure rejected, abstained and below-threshold signals never close a position.
- SP-053: Method: pytest — Independently check per-instrument caps, deterministic proportional scaling, cash limits, short collateral, `1e-8` roundoff handling and no immediate reversal.
- SP-054: Method: gherkin — Execute close-confirmed exits at the next available Open, including gaps, holding limits and zero-default costs.
- SP-055: Method: pytest — Reconcile signed quantity, mark timestamps, trades, turnover, fees, collateral and NAV for fixed portfolio ledgers.
- SP-056: Method: pytest — Independently calculate portfolio NAV returns, total return, CAGR, MDD, costs, turnover and exposure metrics.
- SP-057: Method: pytest — Verify 252/365 or explicit mixed-calendar annualization, sample standard deviation, risk-free conversion and undefined metrics.
- SP-058: Method: pytest — Compare only matching portfolio timelines, currency, initial NAV and assumptions; preserve historical single-instrument metrics.
- SP-059: Method: gherkin — Run fixed historical multi-asset data and controlled effective signals through shared Strategy and Evaluation contracts; compare to independent expected values and disclose unverified timing.

## Dependencies

Daily prices, pinned environment, applicable versioned trading calendar for the daily baseline, and method-specific models only where applicable. A run must supply its own prices and manifest paths. The Two-Stage method uses Chronos T5 probabilistic forecasts and optional PyTorch CNN–Transformer reliability models; its optional runtime dependencies must not trigger model downloads or GPU requirements for the other methods. See the Two-Stage research paper: https://doi.org/10.1016/j.neucom.2026.134703.

## Non-goals

A general-purpose portfolio simulator beyond the approved daily research scope, portfolio FX conversion, a separate Buy and Hold pipeline, cross-method score calibration, forced internal algorithm interchangeability, changes to the four research algorithms or legacy VARD monthly semantics, and a formal PIT determination by the executable.
