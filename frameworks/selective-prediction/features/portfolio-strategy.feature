Feature: Multi-asset daily portfolio strategy
  Portfolio decisions, Open execution, marks and accounting remain auditable.

  @SP-052 @SP-055
  Scenario: Configured 60/40 Buy and Hold does not rebalance
    Given two instruments with available daily Close and Open streams
    When configured 60/40 Buy and Hold runs with capital 1000
    Then terminal NAV is 1020 and only the initial orders execute

  @SP-052 @SP-053
  Scenario: Threshold rules use each instrument's native reliability scale
    Given instruments with separate method-native reliability thresholds
    When accepted direction signals meet their own thresholds
    Then requested weights scale proportionally without ranking scores

  @SP-053 @SP-055
  Scenario: Short positions reserve collateral and respect gross exposure
    Given concurrent long and short requests whose gross exposure exceeds one
    When the deterministic portfolio allocation is applied
    Then requests scale to the limit and short collateral equals short notional

  @SP-053 @SP-054
  Scenario: A reverse signal exits at Open without an immediate reversal
    Given an open long position and a close-confirmed Down signal
    When the next scheduled Open is processed
    Then the long closes at Open and no short opens at that same Open

  @SP-054 @SP-055
  Scenario: A close-confirmed take-profit uses the next Open after a gap
    Given a long position with a five percent take-profit rule
    When a Close confirms the threshold and the next Open gaps higher
    Then the exit uses the observed Open price rather than the threshold price

  @SP-051 @SP-054
  Scenario: An unavailable next Open is never replaced by a later session
    Given the next scheduled Open is missing or unavailable
    When a portfolio order is processed
    Then no fill uses the same Close or a later Open

  @SP-054 @SP-055
  Scenario: Configured costs and trade details reconcile with the ledger
    Given explicit commission and slippage settings
    When a portfolio order executes at Open
    Then its fill, costs, cash, positions and NAV reconcile

  @SP-059
  Scenario: Historical prices and controlled signals use shared portfolio contracts
    Given byte-verified historical prices and controlled effective signals
    When Buy and Hold and a dynamic strategy run through the shared entrypoint
    Then independent expectations and timing limitations are recorded
