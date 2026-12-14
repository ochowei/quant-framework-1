Feature: Cash-flow-aware portfolio evaluation and regime research execution

  @SP-057
  Scenario: Evaluate a portfolio with periodic DCA contributions without treating deposits as investment return
    Given a portfolio with initial capital and periodic DCA contributions under flat zero-return prices
    When PortfolioEvaluator evaluates the resulting PortfolioResultBatch
    Then total_invested_capital equals initial capital plus all external cash flows
    And investment_pnl equals final_equity minus total_invested_capital
    And TWR, annualized TWR, XIRR, and cash-flow-adjusted MDD reflect zero investment return rather than deposit growth

  @SP-058
  Scenario: Run a frozen-parameter three-way regime comparison on verified historical Snapshot data
    Given verified historical SPY and SSO Snapshot inputs over a common out-of-sample window
    When the regime-allocation runner executes base Buy and Hold, leveraged Buy and Hold, and Three-State Regime Allocation
    Then all three strategies share identical initial capital, DCA schedule, and transaction costs
    And evaluation outputs report TWR, annualized TWR, XIRR, adjusted MDD, Sharpe, Calmar, and baseline comparisons
