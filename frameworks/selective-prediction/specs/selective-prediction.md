# Selective Prediction Framework

Spec category: Asset

## Objective

Run confidence-based daily classification and VARD monthly defense-signal selection from pinned daily prices.

## Scope

The executable accepts one instrument, a daily CSV, source manifest, input member digest, evaluation dates, and an output directory. Observation dates are session dates. Exploration assumes closing prices are available after the recorded session. Availability requires independent evidence for formal research.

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

Both methods MUST emit instrument, decision and target period, prediction value, and acceptance, with method-specific reliability diagnostics.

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

## Acceptance Criteria

- SP-001: Method: pytest — Verify bytes and reject invalid price rows.
- SP-002: Method: gherkin — Exclude labels after the checkpoint.
- SP-003: Method: pytest — Extend test data and compare earlier confidence thresholds and decisions.
- SP-004: Method: pytest — Verify warmup and a prior-only empirical rank.
- SP-005: Method: pytest — Check all four ablations on positive and negative predictions.
- SP-006: Method: pytest — Verify acceptance counts and coverage when outcomes include rejected observations.
- SP-007: Method: pytest — Exercise both walk-forward workflows and inspect the contract.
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

## Dependencies

Daily prices, pinned environment, and method-specific models. A run must supply its own prices and manifest paths.

## Non-goals

A general portfolio simulator, cross-method score calibration, and a formal PIT determination by the executable.
