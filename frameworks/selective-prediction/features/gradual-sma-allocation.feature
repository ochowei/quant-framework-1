Feature: Causal gradual SMA allocation strategy and study execution

  @SP-063
  Scenario Outline: Gradual and discrete SMA allocation scale nominal exposure across daily, weekly, and monthly schedules without lookahead
    Given a two-asset portfolio with base and leveraged ETFs across calendar boundaries
    When GradualSMAStrategy runs with policy <policy_mode> and rebalance frequency <frequency>
    Then trend score s_t equals SMA_fast / SMA_slow - 1 from causal base close prices
    And target nominal exposure clips to [0, k] and maps over allocatable equity
    And decisions form at close and execute at the next tradable session without future leakage

    Examples:
      | policy_mode | frequency |
      | gradual     | daily     |
      | gradual     | weekly    |
      | gradual     | monthly   |
      | discrete    | daily     |
      | discrete    | weekly    |
      | discrete    | monthly   |

  @SP-063
  Scenario: Warmup and missing observations fall back without raising leverage to k
    Given a base signal series containing warmup sessions and missing expected-session prices
    When GradualSMAStrategy runs across those anomalies and subsequent recovery
    Then warmup and missing sessions retain the prior valid target exposure or 1x fallback
    And normal exposure sizing resumes automatically only after slow_window consecutive valid prices following a missing session
    And normal market closures do not reset the consecutive price buffer

  @SP-063
  Scenario: Retained cash dividends, split-aware raw close, active-target DCA, and pending target replacement
    Given a two-asset portfolio with monthly DCA inflows, cash dividends under dividend_mode cash, a base split, and a temporary suspension
    When GradualSMAStrategy runs through suspension, new decision formation, and resumption
    Then cash dividends remain isolated in retained dividend cash outside allocatable equity
    And non-rebalance DCA inflows allocate using the currently active target weights rather than an unexecuted pending target
    And a newer rebalance decision replaces an unexecuted pending target while recording the replaced decision date
    And diagnostics explicitly separate candidate, pending, active, and actual nominal exposure

  @SP-064
  Scenario: Gradual SMA comparison runner evaluates gradual and discrete combinations with continuous Research and Out-of-Sample periods
    Given verified synthetic base and leveraged Snapshot inputs across Research and Out-of-Sample windows
    When the gradual SMA runner executes gradual and discrete parameter combinations and baselines
    Then Research, Out-of-Sample, and Full Simulation Period metrics and baseline comparisons are reported against 100/0 base Buy and Hold
    And gradual SMA diagnostics distinguish candidate, active, and actual nominal exposure from portfolio gross exposure
