Feature: Regime-based allocation policy, target-weight execution, cash flows, and transaction costs

  @SP-054
  Scenario: A suspended holding defers a rotation without inventing sale proceeds
    Given a regime rotation with a temporarily unavailable held instrument
    When the rotation is simulated through resumption
    Then the unavailable instrument is not sold until a valid execution price returns
    And the deferred trade retains its original decision date

  @SP-054
  Scenario: Three-state regime rotation executes sells before buys at next session without unnecessary trades
    Given a two-asset portfolio with a signal instrument, a base ETF, and a 2x leveraged ETF
    When RegimeAllocationStrategy runs across all_above, partial_above, and all_below regimes
    Then target weights switch between 100% leveraged ETF, 100% base ETF, and 100% cash
    And rotation trades execute sells before buys at the next tradable session
    And unchanged regime sessions produce zero unnecessary rotation trades
    And cash never becomes negative and gross exposure never exceeds the configured limit

  @SP-055 @SP-056
  Scenario: Monthly DCA contributions, dividends, splits, and differentiated costs reconcile exactly
    Given a deterministic portfolio with monthly DCA contributions, cash dividends, a stock split, and differentiated buy/sell costs
    When RegimeAllocationStrategy runs with next_trading_day deferral on a holiday
    Then DCA contributions defer to the next tradable session and allocate under the active regime
    And dividends and stock splits update cash and position quantities without double-counting
    And buy fees, sell fees, minimum fees, sell tax, and slippage are deducted from cash
