Feature: Multi-asset portfolio performance evaluation and end-to-end integration
  Portfolio evaluation uses simulated fills, explicit calendar annualization, and proper strategy/portfolio attribution.

  @SP-052
  Scenario: Portfolio evaluator computes metrics with explicit calendar annualization and baseline excess return
    Given a multi-asset strategy result and a comparable Multi-Asset Buy and Hold baseline on the same period
    When PortfolioEvaluator evaluates the strategy and compares it against the baseline
    Then strategy_id and portfolio_id attribute all metrics accurately and excess return matches independent calculation

  @SP-046 @SP-048 @SP-050 @SP-051 @SP-052
  Scenario: End-to-end multi-asset workflow runs on verified historical Snapshot data without optional Two-Stage dependencies
    Given verified historical SPY and QQQ Snapshot inputs over a fixed common out-of-sample window
    When Multi-Asset Buy and Hold and a compatible signal-driven portfolio strategy run through the common contracts
    Then both produce reproducible, independently verified equity curves and attributed portfolio metrics
