Feature: Cash-flow-aware portfolio evaluation and regime research execution

  @SP-057
  Scenario: Evaluate a portfolio with periodic DCA contributions without treating deposits as investment return
    Given a portfolio with initial capital and periodic DCA contributions under flat zero-return prices
    When PortfolioEvaluator evaluates the resulting PortfolioResultBatch
    Then total_invested_capital equals initial capital plus all external cash flows
    And investment_pnl equals final_equity minus total_invested_capital
    And TWR, annualized TWR, XIRR, and cash-flow-adjusted MDD reflect zero investment return rather than deposit growth

  @SP-058
  Scenario: Run a fixed-parameter three-way regime comparison on verified historical Snapshot data
    Given verified historical SPY and SSO Snapshot inputs over a common evaluation window
    When the regime-allocation runner executes base Buy and Hold, leveraged Buy and Hold, and Three-State Regime Allocation
    Then all three strategies share identical initial capital, DCA schedule, and transaction costs
    And evaluation outputs report TWR, annualized TWR, XIRR, adjusted MDD, Sharpe, Calmar, and baseline comparisons
    And prior freeze status is reported as unverified when no independent freeze evidence exists

  @SP-057 @SP-058
  Scenario: Evaluate independent Research and Out-of-Sample periods under continuous carryover with unverified prior freeze
    Given verified historical SPY and SSO Snapshot inputs with non-overlapping Research and Out-of-Sample windows and a consistent declared freeze record
    When the regime-allocation runner executes a continuous carryover study across Research and Out-of-Sample windows
    Then parameter consistency is verified while temporal consistency and prior freeze remain unverified for date-only Snapshot inputs
    And independent Research Period, Out-of-Sample Period, and Full Simulation Period metrics and baseline comparisons are reported for all three strategies


  @SP-058
  Scenario: Compare three-state timing against independent static funding allocations
    Given fixed synthetic base and leveraged Snapshot inputs with unequal returns, contributions and costs
    When the regime runner includes static funding allocations across research and evaluation periods
    Then each static allocation matches independent funded sleeves without rebalancing
    And all static portfolios have common external funding, continuous period metrics and comparison evidence
