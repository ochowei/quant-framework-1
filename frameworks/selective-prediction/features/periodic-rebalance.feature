Feature: Periodic fixed-target-weight rebalancing and matrix baseline comparison

  @SP-059
  Scenario Outline: Periodic rebalancing executes sell-before-buy across calendar periods without non-rebalance selling
    Given a two-asset portfolio with drifting prices across calendar boundaries
    When PeriodicRebalanceStrategy runs with rebalance frequency <frequency>
    Then initial capital allocates at fixed target weights on the first tradable session
    And non-rebalance sessions execute zero cross-asset rebalance trades
    And each <frequency> boundary triggers a sell-before-buy rebalance at the next tradable session

    Examples:
      | frequency  |
      | monthly    |
      | quarterly  |
      | semiannual |
      | annual     |

  @SP-059
  Scenario: Monthly DCA inflows allocate proportionally on non-rebalance days while retained cash dividends stay out of rebalancing
    Given a two-asset portfolio with monthly DCA contributions and cash dividends under dividend_mode cash
    When PeriodicRebalanceStrategy runs with quarterly rebalancing
    Then non-rebalance monthly DCA inflows buy proportionally without selling overweight holdings
    And cash dividends remain in retained dividend cash without reinvestment during rebalancing
    And same-day DCA inflows and periodic rebalances execute in a single pass without duplicate deployment

  @SP-059
  Scenario: Suspended asset defers rebalancing while preserving original decision date and corporate action accounting
    Given a two-asset portfolio where one asset is temporarily suspended across a rebalance boundary and undergoes a split
    When PeriodicRebalanceStrategy runs through resumption
    Then unavailable trades defer without inventing cash or exceeding gross exposure
    And deferred trades retain their original decision date upon resumption

  @SP-060
  Scenario: Periodic rebalancing comparison runner evaluates none and periodic schedules with continuous Research and Out-of-Sample periods
    Given verified synthetic base and leveraged Snapshot inputs across Research and Out-of-Sample windows
    When the periodic rebalancing runner executes none and periodic schedules
    Then the none baseline matches independent-sleeve Buy and Hold execution with identical external funding
    And Research, Out-of-Sample, and Full Simulation Period metrics and baseline comparisons are reported against both same-allocation none and 100/0 base baselines
