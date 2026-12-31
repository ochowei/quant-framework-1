Feature: Opt-in causal Bollinger retrigger rotation and CSR-BB V0.1 study

  @SP-079
  Scenario: New close-signal policies add only eligible retriggers without changing legacy
    Given a causal drawdown and repeated lower-band crossing fixture
    When legacy and the two fixed-window close-signal policies execute
    Then only the retrigger policy accepts later qualifying BB-A events outside the fixed window
    And the selected events execute at the next open with separate decision and execution evidence

  @SP-080
  Scenario: CSR-BB study executes the eight-configuration matrix and VOO baseline twice
    Given the verified U20 benchmark and core snapshots for a short integration period
    When the fixed CSR-BB internal study runs under two distinct execution IDs
    Then all eight paired configurations and VOO_BH have reconciled event trade and daily equity outputs
    And the independent execution canonical hashes are identical
