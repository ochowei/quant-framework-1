Feature: Causal volatility targeting strategy and study execution

  @SP-061
  Scenario Outline: Volatility targeting scales nominal exposure across weekly and monthly schedules without lookahead
    Given a two-asset portfolio with base and leveraged ETFs across calendar boundaries
    When VolatilityTargetingStrategy runs with rebalance frequency <frequency>
    Then daily volatility uses sample standard deviation ddof=1 annualized by sqrt(252)
    And target nominal exposure clips to [0, k] and maps over allocatable equity
    And decisions form at close and execute at the next tradable session without future leakage

    Examples:
      | frequency |
      | weekly    |
      | monthly   |

  @SP-061
  Scenario: Zero volatility, warmup, and missing observations fall back without raising leverage to k
    Given a base signal series containing warmup sessions, zero-volatility segments, and missing expected-session prices
    When VolatilityTargetingStrategy runs across those anomalies and subsequent recovery
    Then warmup, zero-volatility, and missing sessions retain the prior valid target exposure or 1x fallback
    And normal exposure sizing resumes automatically only after L consecutive valid returns following a missing session
    And normal market closures and zero-volatility sessions do not reset the consecutive return buffer

  @SP-061
  Scenario: Retained cash dividends, split-aware raw close, active-target DCA, and pending target replacement
    Given a two-asset portfolio with monthly DCA inflows, cash dividends under dividend_mode cash, a base split, and a temporary suspension
    When VolatilityTargetingStrategy runs through suspension, new decision formation, and resumption
    Then cash dividends remain isolated in retained dividend cash outside allocatable equity
    And non-rebalance DCA inflows allocate using the currently active target weights rather than an unexecuted pending target
    And a newer rebalance decision replaces an unexecuted pending target while recording the replaced decision date
    And diagnostics explicitly separate candidate, pending, active, and actual nominal exposure

  @SP-062
  Scenario: Volatility targeting comparison runner evaluates parameter combinations with continuous Research and Out-of-Sample periods
    Given verified synthetic base and leveraged Snapshot inputs across Research and Out-of-Sample windows
    When the volatility targeting runner executes dynamic parameter combinations and baselines
    Then Research, Out-of-Sample, and Full Simulation Period metrics and baseline comparisons are reported against 100/0 base Buy and Hold
    And volatility targeting diagnostics distinguish candidate, active, and actual nominal exposure from portfolio gross exposure
