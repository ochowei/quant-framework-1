Feature: Independent strategy and strategy evaluation contracts
  Strategy decisions use current market data and optional decision signals.

  @SP-032 @SP-033
  Scenario: A strategy without prediction signals emits valid decisions
    Given a verified daily market series without prediction signals
    When the seven existing VARD allocations run
    Then Buy and Hold, Static 60%, MA120 and A through D are represented

  @SP-032 @SP-033
  Scenario: A future market outcome is joined only during strategy evaluation
    Given strategy decisions and separately matured monthly returns
    When strategy evaluation computes portfolio metrics
    Then it applies monthly exposure and transaction cost semantics

  @SP-045 @SP-046
  Scenario: One strategy accepts compatible version 2 signals from different methods
    Given daily market data and compatible version 2 Up signals from two methods
    When the same Buy and Hold strategy runs with each method batch
    Then both batches produce the same full-exposure strategy decisions

  @SP-045 @SP-046
  Scenario: A strategy rejects a version 2 signal that is not yet available
    Given a version 2 signal that becomes available after its decision time
    When Buy and Hold runs with that signal
    Then it rejects the unavailable signal explicitly
