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

## Dependencies

Daily prices, pinned environment, and method-specific models. A run must supply its own prices and manifest paths.

## Non-goals

A general portfolio simulator, cross-method score calibration, and a formal PIT determination by the executable.
