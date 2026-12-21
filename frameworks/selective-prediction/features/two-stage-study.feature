Feature: Two-Stage incremental value study and reproducible execution

  @SP-072
  Scenario: Nine comparison methods share one pinned M1 stream with strict purging
    Given a verified daily price series with 90-session lookback and 7-session horizon
    When E1 E2 or E3 walk-forward folds are constructed
    Then all nine comparison methods share the exact same M1 prediction stream and no unmatured label crosses a stage boundary

  @SP-072
  Scenario: Predictive Interval uses the approved paper 80 percent interval width
    Given 30 Monte Carlo endpoint forecasts and a positive decision close
    When the Predictive Interval reliability score is computed
    Then it equals negative (q0.9 minus q0.1) divided by decision close

  @SP-072
  Scenario: Causal thresholds and ex-post coverage diagnostics stay distinct
    Given side-specific validation calibration scores and test reliability scores
    When causal acceptance and ex-post coverage grids are evaluated
    Then infeasible causal groups abstain completely and ex-post Risk@k uses floor(c * N) with null risk on zero acceptance

  @SP-072
  Scenario: H01 to H05 use paired within-fold circular moving-block bootstrap
    Given annual test folds with fixed acceptance masks and daily returns
    When the seven primary comparisons are evaluated with Bonferroni simultaneous CIs
    Then resampling stays within each fold and low-replicate or low-count comparisons return inconclusive

  @SP-073
  Scenario: Reproducible Two-Stage study separates canonical outputs from metadata
    Given a fresh output directory and distinct execution ID
    When the Two-Stage study runner executes
    Then canonical research files and checksums are emitted with unverified PIT and contamination disclosures
