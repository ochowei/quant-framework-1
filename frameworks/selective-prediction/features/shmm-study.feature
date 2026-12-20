Feature: sHMM shared-fit multi-coverage evaluation, State Risk (H04), observable next-direction predictive log loss (H05), and five-hypothesis bootstrap

  @SP-067
  Scenario: Shared-fit sHMM stream across coverage bounds 0.1 through 1.0 with accept-all-valid baseline and no future leakage
    Given a synthetic daily price series spanning training and multiple walk-forward folds
    When shmm_shared_fit_stream runs with coverage bounds 0.1 through 1.0 and a fixed seed
    Then naive and rli share identical root HMM predictions, state risks, and visit rates per fold
    And coverage bound 1.0 includes an explicit accept_all_valid policy distinct from rejection_bound 0.0
    And perturbing prices after the first fold end leaves first-fold predictions, H04 risks, and H05 probabilities unchanged

  @SP-067
  Scenario: H04 State Risk, H05 observable next-direction log loss, and five-hypothesis Bonferroni bootstrap evaluation
    Given a shared-fit sHMM prediction stream and fold state diagnostics across walk-forward folds
    When H04 State Risk, H05 observable next-direction log loss, matched random controls, and five-hypothesis bootstrap execute
    Then H04 reports posterior-weighted and hard-assignment Brier loss improvement, BSS, AUROC, and calibration without test calibration
    And H05 reports causal overlap-compatible next-direction log loss against first-order Markov and Bernoulli baselines
    And H01 through H05 report 95% CIs, Bonferroni 99% CIs, sensitivity block lengths 10, 20, 50, and 60, and explicit verdicts

  @SP-068
  Scenario: End-to-end sHMM study runner separates decisions from outcomes and records paper-vs-implementation provenance
    Given a byte-verified Snapshot CSV spanning warmup, Research, and Historical OOS windows
    When run_shmm_study executes continuously across the fixed fold alignment
    Then decision-only predictions.csv and separate outcomes.csv are emitted without leaking future labels
    And risk_coverage_metrics.csv, common_coverage_comparison.csv, fold_diagnostics.csv, h04_state_risk.json, h05_market_state.json, state_stability.json, hypotheses.json, run.json, and checksums.json are verified
    And run.json discloses implementation-specific parameters, B2-1A blocked status, PIT unverified status, and non-prospective Historical OOS semantics

  @SP-068
  Scenario: Safe JSON checkpoint integrity rejects mismatched or corrupted checkpoints and matches fresh multi-worker runs
    Given a byte-verified Snapshot CSV and a small deterministic sHMM configuration
    When run_shmm_study executes with workers=1, workers=2, and safe JSON checkpoint resume
    Then single-worker, multi-worker, and resumed runs produce identical canonical_hashes.json digests
    And run.json separates execution_metadata including trained_folds and checkpoint_cache_hits
    And corrupted or parameter-mismatched JSON checkpoints are explicitly rejected

