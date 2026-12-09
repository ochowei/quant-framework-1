# Selective Prediction Framework

Spec category: Asset

## Objective

Run four selective prediction workflows from pinned daily prices: confidence-based next-session classification, VARD monthly defense-signal selection, selective HMM next-session prediction, and Chronos Two-Stage seven-observation forecasting and reliability selection.

## Scope

Each workflow accepts one instrument and daily price observations with a source manifest and verified input member digest, method-specific configuration or evaluation dates, and an output directory. Observation dates are session dates. SP-003–SP-005 and SP-007–SP-009 describe the original confidence/VARD workflows where applicable; SP-010–SP-018 define selective HMM behavior and SP-019–SP-025 define Chronos Two-Stage behavior. Shared requirements retain their stated scope. Exploration assumes closing prices are available after the recorded session. Availability requires independent evidence for formal research.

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

## Dependencies

Daily prices, pinned environment, and method-specific models. A run must supply its own prices and manifest paths. The Two-Stage method uses Chronos T5 probabilistic forecasts and optional PyTorch CNN–Transformer reliability models; its optional runtime dependencies must not trigger model downloads or GPU requirements for the other methods. See the Two-Stage research paper: https://doi.org/10.1016/j.neucom.2026.134703.

## Non-goals

A general portfolio simulator, cross-method score calibration, and a formal PIT determination by the executable.
