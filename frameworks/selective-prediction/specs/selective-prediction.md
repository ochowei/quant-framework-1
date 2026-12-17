# Selective Prediction Framework

Spec category: Asset

## Objective

Provide four research-method selective prediction workflows and an Always-Up prediction baseline over pinned daily prices through shared data, prediction, selection and evaluation contracts, while preserving method-specific algorithms and outputs. Keep investment strategy and strategy evaluation as separate capabilities composable with any signal-compatible prediction method, including a reusable daily Buy and Hold baseline and research-grade daily multi-asset portfolio capabilities (covering both signal-driven and deterministic regime-based asset allocation with cash flows and differentiated costs) integrated through the shared data, strategy and evaluation contracts.

Compare regime allocation against optional fixed funding allocations without rebalancing, and support fixed-target-weight periodic rebalancing across calendar periods, using the same portfolio execution and evaluation capabilities.

Support explicitly declared split-aware raw-price signals, independently sourced corporate actions (including sessions without instrument prices), and distinct market sessions, instrument availability, execution and valuation without changing the underlying Snapshot.

## Scope

Each single-instrument workflow accepts one instrument and daily price observations with a source manifest and verified input member digest, method-specific configuration or evaluation dates, and an output directory; multi-asset portfolio workflows compose verified per-instrument daily series under explicit calendar and common out-of-sample window contracts. Observation dates are session dates. Independently sourced daily split and cash-dividend events may exist without a price observation; their effective session and availability are separate from price availability. SP-001–SP-025 preserve the existing data, method, timing, evaluation and research-status obligations. SP-026–SP-037 define the shared capability boundaries, decision-only prediction contracts, separate outcomes, explicit metric denominators, strategy boundaries, compatibility, method adapters, equivalence and resumable fold execution criteria. SP-038–SP-044 define the integrated Always-Up / Buy and Hold baseline, session alignment, daily strategy valuation, metrics and execution outputs. SP-045–SP-047 define compatible strategy metric attribution, reusable common strategy composition with signal compatibility and availability boundaries, and method adapter timing and isolation behavior. SP-048–SP-052 define multi-asset market data alignment, predeclared common out-of-sample evaluation windows, independent portfolio state contracts, allocation policies, daily execution simulation, risk limits, portfolio accounting and independent portfolio performance evaluation while preserving single-instrument V1 contracts. SP-053–SP-060 define causal SMA-band market regime detection with hysteresis (I02), regime-based allocation policies and target-weight execution (I08), periodic fixed-target-weight rebalancing (I08), periodic cash-flow/dividend/split accounting (I08), differentiated transaction cost modeling (I08), cash-flow-aware portfolio evaluation (I09), reproducible regime-allocation research execution (including optional static funding-allocation baselines), and periodic rebalancing baseline comparison execution. The nine capabilities are logical responsibilities; methods may compose tightly coupled internals and are not required to provide interchangeable algorithms. Exploration assumes closing prices are available after the recorded session. Availability requires independent evidence for formal research.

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
| I08 Strategy | `MarketData` and optional decision-only predictions/selections | `StrategyResult` | Make investment decisions and record execution/valuation under explicit assumptions. |
| I09 Strategy Evaluation | `StrategyResult` and matured market outcomes | Strategy `Metrics` | Evaluate realized strategy performance separately from decisions. |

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

MarketData MUST support an optional immutable sequence of per-instrument CorporateActionEvent records with stable event ID, effective session, kind (split or cash dividend), positive finite ratio or cash amount, separately declared availability and source ID/version/SHA-256. Existing MarketObservation inputs remain supported. A canonical per-instrument effective-session/kind identity MUST prevent duplicate application: reject duplicate independent identities or conflicting values, and reconcile a matching observation-embedded action with the independent event exactly once, using the independent event's availability and provenance. No price observation may be fabricated to represent an event. Unknown or date-only availability MUST NOT establish PIT evidence; known-late events or timestamped events without an applicable cutoff MUST be rejected for the affected use rather than backdating decisions.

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

### SP-045 — Strategy metric attribution and V1 schema compatibility

`Metric` MUST support optional `strategy_id` and `portfolio_id` fields defaulting to null and include both in the `Metrics` uniqueness key `(name, method_id, variant_id, strategy_id, portfolio_id, cohort_id, window_id)`. Existing single-instrument strategy evaluators (`VardStrategyEvaluator` and `DailyStrategyEvaluator`) MUST retain `method_id=strategy_id` for V1 reader compatibility while also setting `strategy_id=strategy_id`. Existing single-instrument batch contracts (`PredictionBatch`, `Metrics`, `StrategyResultBatch`) MUST retain `schema_version=1` and preserve existing V1 CLI schemas, legacy outputs and StrategyResult exposure bounds.

### SP-046 — Common strategy composition and signal compatibility

`Prediction` MUST support optional `signal_available_at`, `model_version` and `threshold_version` fields defaulting to null; `signal_available_at` MUST be a date or timezone-aware datetime when present, MUST NOT precede `information_cutoff`, and MUST NOT be inferred from `decision_time` when unknown. The Framework MUST provide a `SignalCompatibility` contract and a reusable common composition entrypoint (`compose_strategy_run`) that executes a `Strategy` either without prediction signals or with decision-only signals from any compatible `SelectivePredictionMethod` without modifying the strategy. `SignalCompatibility` MUST declare accepted prediction types, permitted reliability units, horizon/frequency compatibility, whether known `signal_available_at` is required, explicit handling of all five `SP-029` `SelectionStatus` values (`accepted`, `rejected`, `abstained`, `not_applicable`, `not_a_candidate`), and an explicit incompatible-signal policy (`reject` raising `ContractValidationError` or declared `ignore`). Rejected, abstained, `not_applicable`, `not_a_candidate` or missing signals MUST NOT default to a sell or short position.

### SP-047 — Method adapter timing, availability and Two-Stage isolation

The public Framework package MUST expose `ConfidenceMethod`, `VardMethod`, `ShmmMethod`, `TwoStageMethod` and `AlwaysUpMethod` alongside the shared composition API. Method adapters MUST validate explicit `PredictionRequest.decision_times` when provided, preserve explicit `dataset_id` when supplied to verified market-data loaders rather than substituting `dataset_version`, and propagate known `MarketObservation.available_at` to `signal_available_at` without fabricating availability when unknown. `TwoStageMethod` MUST isolate per-instrument working outputs under its configured output directory, populate `training_cutoff` when split boundaries are known, support generating decision-only feature windows for recent sessions whose forward labels have not yet matured, and support externally fixed chronological split dates alongside the existing default fractional split without altering legacy CLI behavior.

### SP-048 — Multi-asset MarketData and common evaluation window

The Framework MUST provide a `PortfolioMarketData` contract identifying a nonempty `portfolio_id`, per-instrument verified `MarketData` series (preserving Snapshot/member provenance, price/valuation semantics, and unknown availability times without requiring equal history lengths across instruments), an explicit shared decision calendar and timezone/conversion rule, and declared currency. A `CommonEvaluationWindow` contract MUST validate a predeclared common out-of-sample `[start, end]` interval and per-instrument `training_cutoff` and optional `validation_cutoff` boundaries strictly preceding `start`, rejecting post-hoc favorable intersection slicing or naive concatenation of per-instrument fractional test splits. Multi-asset alignment MUST distinguish missing data, missing prediction, selection rejection/abstention and non-tradable sessions, enforce explicit missing-data, staleness and expiration policies, reject duplicate signals for the same instrument/session, and prohibit filling missing signals from future observations.

A market session is independent of instrument observation and signal availability. Missing observations MUST be marked unknown, not asserted to be an official suspension, and MUST prevent execution; a last known valuation MAY be carried with its date and stale status. Missing execution prices MUST NOT be replaced by prior or future prices. An explicitly supplied calendar MUST preserve sessions even when every instrument is missing; independently sourced calendar identity, version, timezone, coverage and digest MUST be recorded for research. A union of observed dates MAY be explicitly selected only for exploration, with an incomplete-calendar disclosure; it MUST NOT be represented as proof of complete sessions. Existing explicitly supplied calendar callers remain supported.

For declared raw prices, a causally applicable split without an observation MUST convert any carried pre-split valuation to the new share basis exactly once, preserving its stale status and original price observation date. No execution or signal availability may be invented; an actual post-split observation replaces the carried valuation without further conversion. The effective session MUST be represented in the applicable market calendar, or the affected simulation MUST reject the incomplete calendar rather than silently omit the action.

### SP-049 — Multi-asset portfolio state and prediction collection contracts

The Framework MUST provide independent multi-asset portfolio contracts (`PositionState`, `PortfolioTrade`, `PortfolioDecision`, `PortfolioSnapshot`, `PortfolioResultBatch` with `schema_version=1`) within I08/I09 responsibilities without modifying or relaxing single-instrument V1 `StrategyResult` (`0 <= exposure <= 1`) validation. Multi-asset contracts MUST represent `portfolio_id`, `strategy_id`, optional `method_id`/`variant_id`, shared cash, signed per-instrument target/actual weights and quantities (supporting long and short positions), `gross_exposure`, `net_exposure`, transaction costs and total equity, rejecting invalid or exceeded exposure limits, malformed identifiers and non-finite values. A reusable multi-asset prediction collection helper (`collect_portfolio_predictions`) MUST run compatible `SelectivePredictionMethod` instances across instruments while preserving provenance, model versions and per-instrument isolation without assuming cross-method or cross-instrument reliability comparability.

### SP-050 — Multi-asset Allocation Policy and Buy and Hold

The Framework MUST provide `MultiAssetBuyAndHoldStrategy` (defaulting to equal-weight initial allocation, supporting configurable initial weights summing to no more than `max_gross_exposure`, performing no periodic rebalancing, and executable without prediction signals) and a signal-driven `MultiAssetPortfolioStrategy` that separates Allocation Policy (configurable per-instrument reliability thresholds, long-only or long-short mode, position sizing and deterministic capital competition via proportional scaling or explicit instrument ordering without comparing uncalibrated cross-method reliability) from execution simulation and portfolio accounting. Valid opposite-direction signals MUST schedule position exit at the next tradable session without immediate reversal flip by default (`flip_on_reversal=False`); rejected, abstained, `not_applicable`, `not_a_candidate` or missing signals MUST NOT default to sell or short entries.

### SP-051 — Daily execution simulation, risk limits and portfolio accounting

Multi-asset execution simulation MUST confirm signals and close-confirmed take-profit triggers at session `t` close and execute at the instrument's next tradable session `t+1` using the declared execution price (`t+1` Open when OHLC/execution prices are supplied, or explicitly declared `t+1` Close proxy; never silently assuming same-close fill at `t`); gaps beyond take-profit targets MUST settle at the actual `t+1` execution price, and OHLC intraday take-profit MUST remain disabled by default. Portfolio risk and accounting MUST enforce `max_gross_exposure` (default `1.0`), configurable `max_single_weight`, 100% cash collateral reservation for short notional, configurable holding-period exit (`trading_sessions` default or `calendar_days`), configurable fee and slippage bps on traded notional, explicit `short_borrow_and_dividend_compensation: not_modeled_simulation` disclosure, prediction-vs-execution/valuation price separation, and exact cash + position + fee = total equity reconciliation with no lookahead.

### SP-052 — Multi-asset portfolio performance evaluation and baseline comparison

`PortfolioEvaluator` MUST evaluate a `PortfolioResultBatch` independently of prediction models and concrete strategies from actual simulated fills, positions, fees and equity snapshots without altering prior decisions or weakening `DailyStrategyEvaluator`. Metrics MUST be attributed via `strategy_id` and `portfolio_id` (with `method_id` and `variant_id` populated only when driven by a Prediction Method, never placing `strategy_id` into `method_id`). Annualized volatility and Sharpe MUST use the portfolio's explicitly declared `periods_per_year` (e.g., `252` for equities, `365` for 24/7 crypto; never hardcoded to one constant) with `ddof=1`; CAGR MUST use `actual_elapsed_calendar_days / 365.25`; fees and costs MUST be counted once; insufficient samples, zero-trade or zero-denominator ratios MUST evaluate to null. Evaluation MUST expose equity curve, `initial_capital`, `final_equity`, `total_return`, `cagr`, `mdd`, `annualized_volatility`, `sharpe`, `calmar`, `trade_count`, `turnover`, `total_transaction_cost`, `mean_gross_exposure`, `max_gross_exposure`, `mean_net_exposure`, `min_net_exposure` and `max_net_exposure`, and support comparable baseline comparison (`excess_return`, `excess_cagr`) rejecting mismatched windows, currencies or initial capital.

### SP-053 — Causal market regime detection with SMA buffer hysteresis

Within I02 Feature Preparation, the Framework MUST provide a reusable `MarketRegimeDetector` supporting configurable positive integer Simple Moving Average (SMA) periods, multiple independent SMA rules, and a configurable nonnegative percentage buffer band `buffer_pct`. For each SMA rule, the detector MUST transition to `above` only when `price > sma * (1 + buffer_pct)`, transition to `below` only when `price < sma * (1 - buffer_pct)`, and retain the previous valid per-SMA state whenever `sma * (1 - buffer_pct) <= price <= sma * (1 + buffer_pct)`. Warmup observations before an SMA has `period` valid samples or before its first decisive band crossing MUST remain `warmup` rather than using future data to initialize state; missing signal-instrument observations MUST preserve prior valid state and record missing signal availability without fabricating prices. The signal source instrument MAY differ from the traded portfolio instruments. Deterministic regime detection MUST NOT be forced into `SelectivePredictionMethod` or `PredictionBatch`.

For explicitly declared unadjusted signal prices, an opt-in split-aware mode MUST transform each prior SMA buffer by dividing by the effective split ratio before adding that session's raw price, retaining the previous hysteresis state. It MUST use only actions effective and available at the decision cutoff; unknown action availability MAY be assumed at the recorded session only for explicitly disclosed exploration, never as verified point-in-time evidence. Split-adjusted and total-return proxy signal prices MUST NOT be adjusted again. Unknown semantics MUST NOT be treated as verified. Legacy unadjusted calculation MAY remain available for compatibility, explicitly disclosed as unverified. Signal adjustment MUST NOT change raw execution or accounting prices, nor incorporate cash dividends. Signal actions MUST be available independently of portfolio split-accounting configuration. Record signal semantics, mode, action source and availability assumptions in research provenance and parameter identity.

Split-aware raw-price detection MUST consume the canonical action independently of price availability, including during warmup or a missing-price session. Convert the existing SMA buffer and carried SMA/bands by the ratio, retain hysteresis, and emit no new signal until a valid observation is available. Adjusted series MUST NOT be converted again. Future events MUST NOT change earlier outputs.

### SP-054 — Regime-based allocation policy and target-weight execution

Within I08 Strategy, the Framework MUST provide a regime-based allocation policy (`RegimeAllocationConfig`) and target-weight execution capability (`RegimeAllocationStrategy` / extended `MultiAssetPortfolioStrategy`) mapping discrete market regime states to configurable target weights (supporting 100% single-asset allocation, 100% cash, multi-asset weights, and warmup fallback) without requiring a `PredictionMethod` or `PredictionBatch`, while preserving prediction-based `MultiAssetPortfolioStrategy` compatibility. Unchanged regime state MUST NOT trigger unnecessary rotation trades. Target-weight delta execution MUST support full asset switching and partial buys/sells for cash inflows or weight differences, execute necessary sells before buys within the same rebalancing event, include transaction costs in available-cash sizing, prohibit unauthorized leverage, negative cash, or over-allocation, preserve next-tradable-session (`t+1`) execution (never silently filling at same-day `t` close), defer non-tradable fills explicitly, and distinguish Decision, Target Weight, Actual Weight, Trade, and Portfolio State.

Pending targets MUST preserve their original decision date on retry and remain pending when execution is unavailable or only partially funded; unavailable sales MUST NOT create cash for purchases. A new valid decision MAY replace or cancel pending targets, with that replacement traceable. Missing signal observations MUST retain the valid state without presenting it as a new signal. Cash-flow investment decisions MAY use the active target and MUST remain traceable. On a split resumption the effective action is applied before actual execution; accounting and valuation MUST remain on the same share basis.

### SP-055 — Portfolio cash flows, dividends, and stock splits

Within I08 Strategy, multi-asset portfolio strategies MUST support fixed `initial_capital` alongside configurable periodic external cash contributions (`CashFlowScheduleConfig` with positive/nonnegative amount, date schedule rule, and explicit non-trading-day handling such as `next_trading_day`). New external inflows MUST be allocated according to the active Allocation Policy and recorded separately (`external_cash_flow`, `cumulative_invested_capital`) so inflows are never counted as investment return. Strategies MUST support optional cash dividends, dividend reinvestment, and configurable stock-split adjustments, and MUST reject dividend crediting when `adjustment_semantics == "total_return_proxy"` to prevent double-counting.

The daily long-only regime and multi-asset Buy and Hold accounting paths MUST consume the same canonical action independently of price observations. For enabled raw-price split accounting, adjust carried quantities and entry-price basis exactly once before execution; carried valuation MUST be expressed in the same share basis. A cash dividend is credited once to positions held immediately before the effective session's trades, on the effective session under the existing daily cash-credit approximation; split changes precede dividends, whose amounts are per post-split unit if both occur on the same session. Cash/reinvestment follows the existing policy and actual tradability. Unsupported adjusted-price/action combinations and unsafe action availability MUST be rejected; no intraday entitlement, settlement, or receivables engine is implied.

### SP-056 — Differentiated transaction cost model

Within I08 Strategy, `ExecutionConfig` and optional per-instrument cost overrides (`InstrumentCostConfig`) MUST support proportional buy and sell fee rates (`buy_fee_bps`, `sell_fee_bps`, defaulting to `fee_bps`), nonnegative minimum per-trade fee (`min_fee`), nonnegative sell transaction tax rate (`sell_tax_bps`), and existing `slippage_bps`, without hardcoding market-specific tax rates in the generic execution engine.

### SP-057 — Cash-flow-aware and period-scoped portfolio evaluation

Within I09 Strategy Evaluation, `PortfolioEvaluator` MUST support portfolios with external cash flows by exposing `starting_equity`, `external_cash_flow`, `total_invested_capital`, `investment_pnl` (`final_equity - total_invested_capital`), Time-Weighted Return (`twr`, using start-of-session cash-flow timing `V_t / (V_{t-1} + CF_t) - 1`), `annualized_twr`, Money-Weighted Return (`xirr`), cash-flow-adjusted `mdd` (computed from the TWR wealth index), `annualized_volatility`, `sharpe`, `calmar`, `trade_count`, `turnover`, and `total_transaction_cost`, reporting undefined metrics as `null` while preserving exact fixed-initial-capital semantics when no external cash flows occur. When external cash flows are present, `total_return` MUST equal `twr` and `cagr` MUST equal `annualized_twr` so external principal inflows are never reported as investment return. `PortfolioEvaluator` MUST also support independent period-window evaluation (`period_start`, `period_end`) over a single continuous `PortfolioResultBatch` without creating a parallel evaluation engine or reinitializing the portfolio: for any sub-period preceded by earlier simulation snapshots, period `starting_equity` MUST equal the immediately preceding snapshot's actual `total_equity` rather than full-study `initial_capital`, carried-over equity MUST NOT be counted as new `external_cash_flow`, the first trading session of the period MUST include its return, cash flow, and execution costs relative to the preceding snapshot, the TWR wealth index and `mdd` MUST rebase at period entry, `xirr` and annualization MUST use the period's starting equity anchor, period external cash flows, and ending equity, and `trade_count`, `total_transaction_cost`, and `turnover` MUST count only executions occurring within `[period_start, period_end]` while preserving distinct `decision_date` and `execution_date`. `PortfolioEvaluator.compare_baseline` MUST reject mismatched `currency`, simulation `initial_capital`, `periods_per_year`, evaluated period window, or external cash-flow schedules (dates or amounts).

### SP-058 — Regime-based research execution, freeze verification semantics, and independent OOS evaluation

The Framework MUST expose configurable regime-based asset allocation research execution through the existing `selective-prediction` CLI (`regime-allocation`) and reusable runner, supporting configurable signal and traded instruments, SMA periods, buffer percentage, regime-to-weight mappings, periodic cash flows, differentiated transaction costs, non-overlapping research and out-of-sample evaluation windows (`research_end < start`), `ParameterFreezeRecord` validation, explicit state continuity (`continuous_carryover` vs `warmup_only_fresh_capital`), and comparable 3-way evaluation against two Buy and Hold baselines (`base_buy_and_hold`, `leveraged_buy_and_hold`, `three_state_regime`) under identical initial capital, cash-flow, and cost semantics.

The runner MUST NOT unconditionally derive the calendar from the traded-instrument intersection. It MUST accept a verified explicit versioned calendar or an explicitly selected, disclosed exploratory union. All compared strategies MUST use the same calendar, total contribution schedule and evaluation basis; provenance MUST include calendar source, version, timezone, coverage, digest and limitations.

Parameter freeze validation MUST strictly separate three semantics: (1) **Parameter Consistency** (execution parameters match `parameter_hash` and the requested research window matches `research_start`/`research_end`), (2) **Temporal Consistency** (`frozen_at` is a valid ISO-8601 datetime with an explicit timezone that is not earlier than the research data availability cutoff boundary and is strictly earlier than the out-of-sample start boundary), and (3) **Prior Freeze Verification** (independent verifiable evidence proving parameters were fixed prior to out-of-sample evaluation). Temporal Consistency MUST use the latest known timezone-aware `MarketObservation.available_at` across the research inputs (including execution prices and historical warmup inputs used by the study), not the midnight of the research end date. Missing, date-only, or timezone-naive availability timestamps MUST leave Temporal Consistency `unverified`; known availability timestamps MUST still reject any earlier `frozen_at`. A date-only boundary MAY reject impossible declared dates but MUST NOT establish research data availability. Parameter Consistency and Temporal Consistency MUST NOT be treated as establishing Prior Freeze Verification; non-empty `freeze_source` strings and self-declared historical `frozen_at` timestamps MUST NOT be treated as verified independent evidence. Invalid or timezone-naive `frozen_at`, parameter hash mismatches, research window mismatches, or `frozen_at` violating the research-cutoff or OOS-start boundaries MUST be rejected. Whenever credible independent prior-freeze evidence cannot be verified, runs MUST remain executable while reporting `parameters_frozen_before_oos: false`, `freeze_status: "unverified"`, and explicit `freeze_verification` breakdown rather than asserting verified prior freeze.

When non-overlapping `research_start`/`research_end` and out-of-sample `[start, end]` windows are provided, the runner MUST execute a single continuous simulation preserving cash, positions, regime hysteresis, active and pending target weights, pending trades, and periodic cash-flow schedules across boundaries, and MUST report independent **Research Period**, **Out-of-Sample Period**, and **Full Simulation Period** metrics and 3-way baseline comparisons via `PortfolioEvaluator` with explicit period date ranges, starting equity, and period external cash flows. Any trading sessions falling strictly in a date gap between `research_end` and `start` MAY advance continuous simulation state but MUST NOT be silently counted into Research Period or Out-of-Sample Period metrics and MUST be explicitly disclosed. Single-period fixed-parameter backtests (without `research_start`/`research_end`) MUST remain backward compatible and MUST NOT conflate the single simulation window with an out-of-sample split.

The runner MUST preserve the legacy three-way output by default and support an opt-in `--include-static-allocations` flag for three additional static funding allocation Buy and Hold baselines (base/leveraged 75/25, 50/50 and 25/75; the existing 100/0 and 0/100 endpoints are reused). Initial capital and each external contribution MUST be split by the stated fractions into independent sleeves, with no transfer or rebalancing between sleeves. Each sleeve MUST use the existing Buy and Hold execution, costs, calendar and corporate-action accounting; dividend reinvestment, if selected, stays within that sleeve. Weights may drift. Combine actual sleeve cash, positions, executed trades and daily equity before applying the same PortfolioEvaluator, rather than averaging metrics or assuming proportional costs. All selected baselines MUST retain continuous state and identical total external funding, output per-period metrics, comparisons against three-state, equity/trade files and explicit allocation provenance. The enabled comparison configuration MUST participate in parameter identity without changing legacy hashes.

Independent action input identity (source, version, content digest, applicable event records and action settings) MUST be included in research provenance and parameter identity when used, and action availability MUST participate in research freeze temporal consistency for effective research and warmup events. Preserve existing hashes for unchanged legacy inputs. Missing precise availability MUST leave verification unverified; no retrospective event declaration establishes prior freeze. Independent events require an explicit applicable calendar for non-exploratory research.

### SP-059 — Periodic fixed-target-weight rebalancing strategy

Within I08 Strategy, the Framework MUST provide `PeriodicRebalanceConfig` and `PeriodicRebalanceStrategy` supporting fixed nonnegative target weights (within `max_gross_exposure`) and five rebalance frequencies (`none`, `monthly`, `quarterly`, `semiannual`, and `annual`) without depending on a `PredictionMethod`, `PredictionBatch`, or SMA market regime detector, while preserving existing Buy and Hold and `RegimeAllocationStrategy` behavior unchanged.

When `rebalance_frequency` is `none`, `PeriodicRebalanceStrategy` MUST reuse the existing independent-sleeve Buy and Hold semantics (`MultiAssetBuyAndHoldStrategy` / independent static sleeves) without rebalancing or cash transfers across sleeves, retaining any unallocated cash fraction.

For periodic rebalancing (`monthly`, `quarterly`, `semiannual`, and `annual`), initial capital MUST deploy at target weights on each instrument's first tradable session. During non-rebalance sessions, external cash inflows (when `invest_on_contribution` is enabled) and reinvested dividends (when `dividend_mode == "reinvest"`) MUST be allocated via buy-only orders proportional to target weights without selling existing overweight holdings.

Calendar rebalance scheduling MUST use calendar months, quarters, half-years, and years without lookahead bias: when an explicit calendar is supplied (`period_end_close`), Decisions MUST form at the close of the period's last scheduled session and execute at the next tradable session's execution price; when no independent calendar is confirmed (`observed_union` / `causal_period_boundary`), Decisions MUST form causally at the close of the first session crossing a predefined calendar period boundary and execute at the next tradable session's execution price, with the exploratory calendar assumption explicitly disclosed. Requesting `period_end_close` on an `observed_union` calendar MUST be rejected with `ContractValidationError`.

Rebalance execution MUST reuse target-weight sell-before-buy execution with full transaction cost accounting, defer non-tradable fills while retaining the original `decision_date`, prohibit unauthorized leverage or negative cash, and coordinate same-day cash inflows and rebalances in a single pass without duplicate capital deployment or unnecessary round-trip trades.

Under `dividend_mode == "cash"`, cash dividends MUST remain retained in cash (`retained_dividend_cash`) and MUST NOT be reinvested by periodic rebalancing; rebalance target allocations MUST be computed over allocatable equity (`total_equity - retained_dividend_cash`), explicitly distinguishing retained dividend cash, pending inflow cash, and tradable cash in snapshot diagnostics while retaining retained cash in `total_equity`. `PeriodicRebalanceConfig` and `PeriodicRebalanceStrategy` MUST reject empty, negative, non-finite, or exposure-exceeding weights, unknown instruments, invalid frequencies or timing modes, and non-empty `PredictionBatch` inputs with `ContractValidationError`.

### SP-060 — Periodic rebalancing baseline comparison execution

The Framework MUST expose configurable periodic-rebalancing baseline matrix execution through the existing `selective-prediction` CLI (`periodic-rebalance`) and reusable runner (`run_periodic_rebalance_study`), evaluating `none` (reusing PR #57 independent-sleeve Buy and Hold semantics across single- and multi-asset allocations) and periodic rebalancing (`monthly`, `quarterly`, `semiannual`, and `annual` across multi-asset allocations) under identical `initial_capital`, `CashFlowScheduleConfig`, `ExecutionConfig`, calendar, and continuous Research/OOS/Full evaluation windows.

Each portfolio MUST be evaluated via `PortfolioEvaluator`, exposing per-period metrics and `compare_baseline` comparisons against both its same-allocation `none` baseline and the 100% base-asset Buy and Hold baseline, and MUST record allocation weights, rebalance frequency, rebalance timing, and calendar assumptions in reproducible parameter identity (`parameter_hash`) and provenance (`run.json`, `comparison.json`).

### SP-061 — Causal volatility targeting strategy and volatility estimator

Within I08 Strategy (with causal signal estimation in I02), the Framework MUST provide `CausalVolatilityEstimator`, `VolatilityTargetingConfig`, and `VolatilityTargetingStrategy` supporting dynamic target nominal exposure sizing (`E_t = clip(target_volatility / sigma_t, 0, k)` where `k` is the leveraged instrument's nominal multiple) across `weekly` (ISO week) and `monthly` (calendar month) decision schedules without depending on a `PredictionMethod` or `PredictionBatch`, while preserving all existing `BuyAndHoldStrategy`, `RegimeAllocationStrategy`, and `PeriodicRebalanceStrategy` behavior unchanged.

`CausalVolatilityEstimator` MUST compute single-day price returns `r_t = P_t / P_{t-1} - 1` from the designated signal instrument's close prices, applying effective split-ratio conversion (`P_{t-1}' = P_{t-1} / s_t`) when `signal_split_mode == "raw_split_aware"` without incorporating cash dividends or altering execution/accounting prices, and MUST NOT double-adjust `split_adjusted` or `total_return_proxy` series. Annualized volatility `sigma_t` MUST use the sample standard deviation (`ddof=1`) of the most recent `L` consecutive valid single-day returns multiplied by `sqrt(annualization_factor)` (default `252.0`). Normal market closures MUST NOT be treated as missing observations and MUST NOT reset the return buffer; when an expected trading session has a missing, non-finite, or non-positive price (or non-finite return), the estimator MUST break the consecutive price chain and reset the return buffer so that normal exposure sizing resumes only after `L` consecutive valid single-day returns (`L + 1` consecutive valid prices) and finite `sigma_t > 1e-12` are re-established (never bridging across a missing session or recovering on the first post-gap valid price). Zero volatility (`sigma_t <= 1e-12`) with valid consecutive prices MUST NOT reset the return buffer, MUST NOT divide by zero or raise leverage to `k`, and MUST retain the previous valid target exposure (defaulting to `1.0` when no prior valid target exists). Exploratory `observed_union` runs MUST explicitly disclose that simultaneous missing sessions across all instruments cannot be detected as missing trading days. Future price or corporate-action perturbations MUST NOT alter earlier volatility estimates or decisions.

Target nominal exposure `E_t` MUST map over allocatable equity (`total_equity - retained_dividend_cash`) to `(base_weight = E_t, leveraged_weight = 0.0, cash_weight = 1.0 - E_t)` when `0 <= E_t <= 1`, and `(leveraged_weight = (E_t - 1) / (k - 1), base_weight = (k - E_t) / (k - 1), cash_weight = 0.0)` when `1 < E_t <= k`, explicitly distinguishing allocatable-equity target exposure from total-equity actual nominal exposure (`(V_base(t) + k * V_leveraged(t)) / TotalEquity(t)`, where `TotalEquity(t)` includes `retained_dividend_cash` and all other cash) and from portfolio gross exposure (`actual_base_weight + actual_leveraged_weight`). Calendar decision timing MUST follow `period_end_close` on explicit calendars and `causal_period_boundary` on `observed_union` (rejecting `period_end_close` on `observed_union` with `ContractValidationError`), forming decisions at close and executing at the next tradable session's execution price via sell-before-buy target-weight rebalancing.

Implementations MUST explicitly distinguish four target/exposure states without altering existing `BuyAndHoldStrategy`, `RegimeAllocationStrategy`, or `PeriodicRebalanceStrategy` contracts: (1) **Candidate Target** (daily volatility estimate's candidate weights and exposure), (2) **Pending Target** (formed formal rebalance decision awaiting execution, preserving original `decision_date` across deferrals and replaced if a newer rebalance decision forms before execution, recording `replaced_pending_decision_date`), (3) **Active Target** (currently effective target weights updated upon initial allocation or completed rebalance execution, and used by non-rebalance DCA inflows and reinvested dividends), and (4) **Actual Exposure** (realized `(V_base + k * V_leveraged) / TotalEquity`). Non-rebalance days MUST NOT misrepresent Candidate Target as a formal rebalance decision or as `Active Target`. Under `dividend_mode == "cash"`, cash dividends MUST remain isolated in `retained_dividend_cash` and excluded from allocatable equity. Snapshots and decisions MUST record `candidate_target_nominal_exposure`, `pending_target_nominal_exposure`, `active_target_nominal_exposure`, `actual_nominal_exposure`, `is_rebalance_decision_day`, `estimated_volatility`, `retained_dividend_cash_ratio`, `clipped`, `fallback_reason`, and `replaced_pending_decision_date`.

### SP-062 — Volatility targeting study runner and CLI execution

The Framework MUST expose configurable volatility-targeting matrix execution through the existing `selective-prediction` CLI (`volatility-targeting`) and reusable runner (`run_volatility_targeting_study`), evaluating dynamic `VolatilityTargetingStrategy` combinations (across `target_volatility`, `lookback_window`, and `rebalance_frequency`) alongside comparable `BuyAndHoldStrategy` / `PeriodicRebalanceStrategy` baselines under identical `initial_capital`, `CashFlowScheduleConfig`, `ExecutionConfig`, calendar, and continuous Research/OOS/Full evaluation windows.

Each portfolio MUST be evaluated via `PortfolioEvaluator`, exposing per-period metrics, volatility-targeting diagnostics (explicitly distinguishing `mean_candidate_target_nominal_exposure`, `mean_active_target_nominal_exposure`, `mean_actual_nominal_exposure` computed identically from daily actual holdings over `TotalEquity`, `exposure_deviation_vs_active`, `exposure_deviation_vs_candidate`, clipping ratio, fallback ratio, realized-vs-target volatility difference, and retained dividend cash ratio), and `compare_baseline` comparisons against the 100% base-asset Buy and Hold baseline, and MUST record all strategy, estimator, anomaly/fallback, calendar, and cost parameters in `parameter_hash` and `run.json` provenance. Equal-exposure and equal-risk post-hoc pairings MUST use unified daily actual nominal exposure across all compared strategies (never fixed target weights or hardcoded `1.0`) and MUST explicitly disclose when no control falls within tolerance.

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
- SP-027: Method: pytest — Validate MarketData identifiers, Snapshot/member identity, ordered observations, nullable availability/tradability times, and reuse of existing data verification; verify independent event identity, validation and canonical duplicate/conflict reconciliation.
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
- SP-045: Method: pytest — Verify optional strategy_id and portfolio_id fields on Metric, expanded Metrics uniqueness keys, preserved V1 method_id attribution and schema_version=1.
- SP-046: Method: gherkin — Compose different compatible prediction methods with one strategy, reject incompatible signals, preserve no-signal strategy execution and verify decision causality.
- SP-046: Method: pytest — Validate signal_available_at ordering and unknown handling, all five SelectionStatus semantics including not_applicable and not_a_candidate, and non-defaulting of rejected/missing signals to sell.
- SP-047: Method: pytest — Verify public method adapters for all four methods plus Always-Up, decision_times validation, dataset_id preservation, Two-Stage output isolation, training_cutoff and decision-only recent windows.
- SP-048: Method: gherkin — Align multi-asset series with different calendars and missing sessions, and verify future perturbations cannot change earlier aligned states.
- SP-048: Method: pytest — Validate CommonEvaluationWindow cutoffs, duplicate/stale/expired signal handling, non-tradable distinction and preserved unknown availability; verify explicit sessions with asynchronous and simultaneous missing observations, stale valuation and missing execution prices without fabricated trades; verify split-adjusted carried valuation without fabricated prices or trades.
- SP-049: Method: gherkin — Represent signed long-short portfolio states and exposure bounds while preserving single-instrument V1 StrategyResult validation.
- SP-049: Method: pytest — Reject exceeded gross exposure, invalid portfolio identifiers, non-finite values and verify multi-asset prediction collection provenance and isolation.
- SP-050: Method: gherkin — Verify Multi-Asset Buy and Hold 60/40 no-rebalance equity and signal-driven allocation with deterministic competition and reversal exit without immediate flip.
- SP-050: Method: pytest — Check equal-weight and custom-weight Buy and Hold, zero-trade, per-instrument thresholds, proportional vs priority capital competition and non-accepted signal neutrality.
- SP-051: Method: gherkin — Execute next-tradable-session fills, close-confirmed take-profit gaps, holding-period exits and short collateral accounting without lookahead.
- SP-051: Method: pytest — Hand-check cash/collateral/equity reconciliation, fees and slippage, trading_sessions vs calendar_days holding limits, non-tradable deferral, price separation and causality.
- SP-052: Method: gherkin — Evaluate multi-asset portfolio equity and baseline excess return with explicit calendar annualization and end-to-end verified Snapshot integration.
- SP-052: Method: pytest — Independently verify equity (252) vs crypto (365) annualization, zero-trade/undefined nulls, strategy_id/portfolio_id attribution, fee accounting and baseline mismatch rejection.
- SP-053: Method: gherkin — Detect three-state market regimes using two configurable SMAs, a 2% hysteresis buffer band, warmup handling, and an external signal instrument without lookahead.
- SP-053: Method: pytest — Verify exact band boundary equality, independent per-SMA hysteresis, missing signal sessions and future-perturbation causality; verify split-aware raw-price SMA, no double adjustment, warmup and future split perturbation invariance; verify action-only split conversion, carried state and future-event invariance.
- SP-054: Method: gherkin — Allocate and rotate between two assets and 100% cash across three regimes with sell-before-buy next-session execution and no unnecessary rotation trades when regime is unchanged.
- SP-054: Method: pytest — Verify partial buy/sell target-weight execution, cost-aware cash sizing, non-tradable deferral, zero unauthorized leverage, prediction-based strategy compatibility, and pending-target decision identity and replacement across missing observations and contributions.
- SP-055: Method: gherkin — Execute monthly DCA contributions with non-trading-day deferral, cash dividends, dividend reinvestment, and stock splits under target-weight allocation.
- SP-055: Method: pytest — Verify external cash flow isolation from investment return, cumulative invested capital tracking, and rejection of dividends on total_return_proxy series; verify independent split/dividend events during missing observations, reverse/multiple splits, cash flows and resumption.
- SP-056: Method: pytest — Verify differentiated buy/sell fees, minimum fee, per-instrument cost overrides, sell transaction tax, and slippage deduction in cash and trade records.
- SP-057: Method: gherkin — Evaluate a portfolio with periodic DCA contributions and verify TWR, annualized TWR, XIRR, cash-flow-adjusted MDD, and zero-return principal invariance.
- SP-057: Method: pytest — Independently verify TWR, XIRR, adjusted MDD, Sharpe, Calmar, undefined nulls, unchanged fixed-initial-capital metrics when cash flows are zero, and period-scoped evaluation (rebased TWR/MDD, carried-over starting equity distinct from new inflows, first-session inclusion, period-scoped trades/costs/turnover, and gap exclusion).
- SP-058: Method: gherkin — Run a three-way regime comparison (base Buy and Hold, leveraged Buy and Hold, and Three-State Regime Allocation) on verified historical Snapshot data via the CLI/runner, verifying unverified prior-freeze reporting and independent Research/OOS/Full period evaluation under continuous carryover; also verify the optional independent-sleeve static funding allocations against actual separate executions with costs and DCA, continuous periods and aggregate equity-based metrics. All corresponding Gherkin scenarios must pass.
- SP-058: Method: pytest — Validate CLI argument parsing, parameter vs temporal consistency vs unverified prior freeze semantics (rejecting mismatched hashes/windows, invalid/naive timestamps, and out-of-bounds freeze times while never promoting self-declared records to verified prior freeze), independent Research/OOS/Full period metrics and baseline comparisons under continuous state carryover, gap exclusion, and future-OOS perturbation invariance; verify independent event provenance, hash identity and freeze availability validation.
- SP-059: Method: gherkin — Execute PeriodicRebalanceStrategy across monthly, quarterly, semiannual, and annual schedules with DCA inflows, retained cash dividends, stock splits, non-tradable deferrals, and transaction costs without unauthorized leverage or negative cash.
- SP-059: Method: pytest — Verify initial allocation and drift, buy-only DCA on non-rebalance days, retained dividend cash isolation from allocatable equity, same-day DCA and rebalance coordination, calendar boundary and cross-year transitions, causal observed-union boundary vs explicit period-end timing, invalid weight/frequency/timing rejection, and equivalence of frequency 'none' with PR #57 independent sleeves.
- SP-060: Method: gherkin — Run the periodic rebalancing comparison runner across none and periodic schedules on multi-asset Snapshot inputs with continuous Research/OOS/Full periods and verify same-allocation and 100/0 base comparisons.
- SP-060: Method: pytest — Validate CLI argument parsing, parameter hash inclusion of allocation and rebalance frequency, identical external funding across all matrix entries, consistency of none baselines with PR #57, and accurate PortfolioEvaluator metrics and comparison outputs.
- SP-061: Method: gherkin — Execute VolatilityTargetingStrategy across weekly and monthly schedules with causal volatility estimation, zero-vol/warmup/missing fallback, split-aware raw close, retained cash dividends, non-rebalance DCA using active targets, deferred fills, and pending target replacement without unauthorized leverage or negative cash.
- SP-061: Method: pytest — Hand-check sample volatility (ddof=1, sqrt(252)), 0/1/k exposure-to-weight mapping, zero-vol/warmup/missing/non-finite fallback and recovery, future-perturbation causality invariance, active-vs-pending DCA targeting, allocatable vs total equity exposure denominators, gross vs nominal exposure distinction, and invalid parameter rejection.
- SP-062: Method: gherkin — Run the volatility targeting comparison runner across parameter combinations on multi-asset Snapshot inputs with continuous Research/OOS/Full periods and verify baseline comparisons and diagnostics.
- SP-062: Method: pytest — Validate CLI argument parsing, parameter hash determinism and sensitivity, PortfolioResultBatch compatibility, identical external funding, and accurate PortfolioEvaluator metrics and diagnostic outputs.

## Dependencies

Daily prices, pinned environment, applicable versioned trading calendar for the daily baseline, and method-specific models only where applicable. A run must supply its own prices and manifest paths. The Two-Stage method uses Chronos T5 probabilistic forecasts and optional PyTorch CNN–Transformer reliability models; its optional runtime dependencies must not trigger model downloads or GPU requirements for the other methods. See the Two-Stage research paper: https://doi.org/10.1016/j.neucom.2026.134703.

## Non-goals

A live trading platform or general multi-asset execution engine, separate Buy and Hold pipeline, cross-method score calibration, forced internal algorithm interchangeability, changes to the four research algorithms or legacy VARD monthly semantics, a formal PIT determination by the executable, or a general intraday corporate-action, receivables and settlement engine.
