Feature: Confidence Pilot shared prediction stream, diagnostic controls, and statistical evaluation

  @SP-065
  Scenario: Shared multi-quantile confidence prediction stream across C00 through C05 without future leakage
    Given a synthetic daily price series spanning warmup and multiple 126-session evaluation blocks
    When confidence_multi_quantile runs with quantiles C00 through C05 and a fixed seed
    Then all six cases share identical model predictions, confidence scores, and winning estimators
    And per-block calibration scores and frozen thresholds match the historical calibration sample
    And perturbing prices after the first block end leaves first-block predictions and thresholds unchanged

  @SP-065
  Scenario: Matched random diagnostic controls and paired circular moving-block bootstrap evaluation
    Given realized predictions across retraining blocks with both up and non-up predictions
    When Random-Coverage, Random-Direction, and paired circular moving-block bootstrap run with fixed seeds
    Then Random-Coverage matches accepted counts within each retraining block
    And Random-Direction matches both accepted counts and predicted direction counts within each retraining block
    And H01 through H03 report analytical expectations, 95% CIs, Bonferroni 98.333% CIs, invalid resample ratios, and screening verdicts

  @SP-066
  Scenario: End-to-end Confidence Pilot runner separates decisions from outcomes and records provenance
    Given a byte-verified Snapshot CSV spanning warmup, Research, and Historical OOS windows
    When run_confidence_pilot_study executes continuously across the full period
    Then decision-only predictions.csv and separate outcomes.csv are emitted without leaking future labels
    And case_metrics.csv, block_diagnostics.csv, return_distributions.csv, random_controls.json, hypotheses.json, run.json, and checksums.json are verified
    And run.json discloses PIT unverified status and non-prospective Historical OOS semantics
