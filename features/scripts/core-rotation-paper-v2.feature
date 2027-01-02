Feature: Independently dispatched relative-drawdown V2 paper simulation
  @CSRPS-006
  Scenario: Replay a price-only relative-drawdown strategy causally
    Given a complete synthetic V2 market window containing relative drawdowns, gaps and dividends
    When the V2 paper simulator replays the window
    Then its locked relative signals, absolute ranking, next-open fills and price-only ledger match the expected outcomes

  @CSRPS-007
  Scenario: Report the independently dispatched V2 strategies
    Given a complete synthetic V2 market window containing relative drawdowns, gaps and dividends
    When the V2 paper simulator replays the window
    Then the verified V2 report contains three strategy sections, recent fills, final holdings and price-only VOO comparisons without raw bars
