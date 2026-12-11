Feature: Multi-asset market data alignment and portfolio contracts
  Multi-asset strategies consume aligned MarketData and PredictionBatch inputs and emit signed-weight PortfolioResultBatch decisions.

  @SP-048
  Scenario: Align multi-asset MarketData and signals across distinct calendars
    Given verified MarketData for two assets with different trading histories and a PredictionBatch
    When the assets and signals are aligned over a declared session schedule
    Then missing prices remain explicit without forward-filling future observations and unknown availability stays null

  @SP-050
  Scenario: Emit signed-weight PortfolioResultBatch decisions within gross exposure bounds
    Given aligned multi-asset MarketData and a valid PortfolioResult with long and short weights
    When the PortfolioResultBatch is validated
    Then signed weights, gross exposure, and net exposure are accepted while gross exposure over limit is rejected
