Feature: Multi-asset portfolio strategy, execution simulation and accounting
  Allocation policies remain separated from next-session execution simulation and cash-collateral accounting.

  @SP-050 @SP-051
  Scenario: Multi-asset Buy and Hold maintains 60/40 weights without periodic rebalancing
    Given two assets starting with 1000 initial capital and 60/40 initial weights with zero fees
    When asset A rises 10 percent and asset B falls 10 percent under Multi-Asset Buy and Hold
    Then terminal portfolio equity equals 1020 with no rebalancing trades

  @SP-050 @SP-051
  Scenario: Signal-driven long-short strategy enforces exposure competition, next-session fill, take-profit gap and reversal exit
    Given two verified assets with simultaneous long and short signals, a take-profit gap, and an opposite signal
    When the signal-driven multi-asset portfolio strategy executes under a 100 percent gross exposure cap
    Then entries fill at the next tradable session within exposure and short-collateral limits
    And close-confirmed take-profit settles at the next session gap price while opposite signals exit without immediate flip
