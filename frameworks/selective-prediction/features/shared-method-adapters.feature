Feature: Shared method output adapters
  Existing methods keep their native semantics while exposing decision-only contracts.

  @SP-028 @SP-034 @SP-035
  Scenario: Confidence decisions omit realized values
    Given legacy confidence rows with an accepted and a rejected prediction
    When the rows are adapted to a PredictionBatch
    Then calibration details remain available and actual outcomes are absent

  @SP-029 @SP-035
  Scenario: VARD non-candidates remain distinct from rejection
    Given legacy VARD rows with and without a downside defense candidate
    When each VARD ablation is adapted to a PredictionBatch
    Then non-candidates and reliability rejections have distinct statuses
