Feature: Independent multi-asset portfolio evaluation
  Strategy results are valued and compared separately from prediction methods.

  @SP-056 @SP-057
  Scenario: NAV metrics match independent daily calculations
    Given a fixed portfolio NAV curve and annualization factor
    When portfolio performance is evaluated
    Then total return, CAGR, drawdown, volatility and Sharpe match independent values
    And the declared currency is serialized with the portfolio metrics

  @SP-058
  Scenario: Benchmark comparison requires the same period and capital
    Given strategy and Buy and Hold results on the same portfolio timeline
    When their total returns are compared
    Then excess return is reported and mismatched timelines are rejected
