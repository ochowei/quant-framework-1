Feature: Multi-asset data alignment and portfolio state contracts
  Multi-asset inputs align calendars and cutoffs causally while portfolio state contracts preserve V1 single-instrument limits.

  @SP-048
  Scenario: Multi-asset alignment distinguishes missing sessions and ignores future perturbations
    Given two verified instruments with unequal history lengths and one missing session
    When the multi-asset series are aligned over a predeclared common evaluation window
    Then the missing session is marked non-tradable rather than backfilled from future observations
    And perturbing prices after a decision date leaves earlier aligned states unchanged

  @SP-049
  Scenario: Multi-asset portfolio state expresses signed long-short exposure while V1 StrategyResult stays bounded
    Given a multi-asset portfolio snapshot with long and short positions within gross exposure limits
    When the portfolio snapshot and a single-instrument V1 StrategyResult are validated
    Then the portfolio snapshot accepts signed weights and computes gross and net exposure
    And single-instrument V1 StrategyResult still rejects negative exposure
