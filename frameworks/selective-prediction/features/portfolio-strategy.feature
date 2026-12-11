Feature: Multi-asset portfolio strategy and execution accounting
  Multi-asset strategies allocate shared capital across instruments and simulate daily close-confirmed execution.

  @SP-051
  Scenario: Multi-asset Buy and Hold maintains initial positions without rebalancing
    Given verified multi-asset MarketData for two assets with 60 percent and 40 percent initial weights and 1000 capital
    When MultiAssetBuyAndHoldStrategy runs over a 10 percent gain and 10 percent loss with zero fees
    Then terminal portfolio equity equals 1020 with zero rebalancing trades

  @SP-051 @SP-052
  Scenario: Signal portfolio enforces capital competition, take-profit, holding cap, and reversal exit
    Given aligned multi-asset signals competing for limited gross exposure with take-profit, holding cap, and reversal exit
    When SignalPortfolioStrategy executes over synthetic prices
    Then positions respect exposure caps, exit at the next tradable session without immediate reversal, and reconcile cash and equity
