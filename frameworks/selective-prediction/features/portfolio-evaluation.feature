Feature: Multi-asset portfolio performance evaluation
  Portfolio evaluation computes calendar-aware performance metrics and baseline excess returns without altering prior decisions.

  @SP-054
  Scenario: Evaluate portfolio equity and baseline excess return with explicit attribution
    Given a PortfolioResultBatch and a baseline PortfolioResultBatch over the same evaluation window
    When PortfolioStrategyEvaluator evaluates both portfolios and computes excess return
    Then metrics carry strategy_id and portfolio_id attribution with method_id null and match independent calculations
