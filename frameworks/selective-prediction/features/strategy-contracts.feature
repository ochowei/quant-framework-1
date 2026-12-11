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
