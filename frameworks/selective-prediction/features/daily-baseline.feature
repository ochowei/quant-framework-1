Feature: Integrated Always-Up and daily Buy and Hold baseline
  The baseline uses the same prediction, selection, outcome and strategy contracts.

  @SP-038 @SP-040 @SP-041 @SP-042 @SP-043 @SP-044
  Scenario: Evaluate an unconditional baseline using the shared entrypoint
    Given verified synthetic prices with rising, falling and flat sessions
    When the integrated daily baseline runs through the framework CLI
    Then all predictions are accepted and mature prediction metrics match the labels
    And the investment equity includes one initial purchase and fee without a terminal sale

  @SP-039
  Scenario: Future prices do not change earlier baseline decisions
    Given verified synthetic prices with rising, falling and flat sessions
    When the integrated baseline is rerun with only a later price changed
    Then earlier prediction and selection records are identical
