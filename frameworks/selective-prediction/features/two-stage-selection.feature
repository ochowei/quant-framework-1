Feature: Two-stage Chronos reliability selection

  @SP-019
  Scenario: An approved fine-tuned checkpoint stays distinct from its base model
    Given a pinned Chronos base and an explicitly approved fine-tuned checkpoint
    When the primary model source is resolved
    Then it records the checkpoint and base identity without exposing its approval reference

  @SP-020
  Scenario: Labels that cross a stage boundary are not mature for that stage
    Given daily observations with a seven-session forward target
    When chronological stage boundaries are applied
    Then every training and validation label matures before the next stage begins

  @SP-020 @SP-021
  Scenario: Later prices cannot change an earlier frozen prediction
    Given a fixed information cutoff and a pinned Chronos source
    When later prices are appended or perturbed
    Then the earlier feature window prediction and frozen direction thresholds are unchanged

  @SP-021
  Scenario: Direction cutoffs are calibrated separately on M1 validation
    Given distinct Up and Down probability samples and validation labels
    When M1 direction cutoffs are calibrated
    Then the cutoffs are frozen before M2 training and test evaluation

  @SP-022 @SP-024
  Scenario: Reliability labels are grouped by M1 direction
    Given frozen Up and Down M1 signals with Up Down and Same outcomes
    When the M2 reliability targets are built
    Then each directional model receives only its side and Same outcomes count as incorrect calls

  @SP-022
  Scenario Outline: Each supported reliability architecture can be selected
    Given a Two-Stage configuration
    When the reliability variant is <variant>
    Then the configured CNN Transformer architecture is used

    Examples:
      | variant            |
      | baseline            |
      | revin               |
      | revin_learned_pe    |

  @SP-023 @SP-024
  Scenario: No feasible validation operating point rejects every signal in the group
    Given validation scores that cannot meet the risk and minimum coverage limits
    When the reliability threshold is selected
    Then the group has no feasible threshold and every test signal is rejected

  @SP-023 @SP-024
  Scenario: Zero M1 directional signals produce no fabricated reliability score
    Given a test block with no M1 Up or Down signals
    When Two-Stage selection is evaluated
    Then the group accepts zero signals and reports null reliability metrics with an explicit denominator

  @SP-025
  Scenario: A registered input keeps its PIT status separate from engineering output
    Given a byte verified registered daily Snapshot with unknown point in time availability
    When a Two-Stage exploration is run
    Then the output identifies the Snapshot and retains point in time status as unverified

  @SP-025
  Scenario: The Two-Stage CLI exposes explicit Snapshot and config inputs
    Given the registered daily Snapshot command inputs
    When the selective prediction command line is inspected
    Then the Two-Stage method and runtime options are available

  @SP-020 @SP-024
  Scenario: Each prediction identifies its observation window and label maturity
    Given a sample with a 90-session observation window and seven-session target
    When its common prediction output is assembled
    Then the observation bounds, decision, target interval and label maturity are explicit
