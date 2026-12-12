Feature: Multi-asset portfolio data and result contracts
  Portfolio composition uses one predeclared shared period and provable as-of prices.

  @SP-048
  Scenario: Different calendars use the exact common out-of-sample intersection
    Given portfolio members with distinct instruments, calendars and OOS intervals
    When their portfolio market data is constructed
    Then the common period is the exact UTC intersection and all member units agree

  @SP-049
  Scenario: A known closure uses only the latest price already available
    Given member observations with aware observation and availability timestamps
    When portfolio prices are aligned at a decision instant during a known closure
    Then the last available price and its original timestamps are retained

  @SP-049
  Scenario: Missing or unavailable prices are never forward-filled from the future
    Given a missing expected session or a price with unknown or future availability
    When portfolio market data is constructed or aligned
    Then validation fails without filling the price from a later observation

  @SP-049
  Scenario: Later observations do not alter an earlier as-of alignment
    Given portfolio observations with explicit availability timestamps
    When an observation after the decision instant is changed
    Then the earlier aligned price and source timestamps remain identical

  @SP-050
  Scenario: Portfolio results preserve signed weights and reconcile NAV
    Given signed positions with fully reserved short collateral
    When a version one portfolio strategy result is validated
    Then gross and net exposure and NAV reconcile within the declared tolerance

  @SP-053
  Scenario: Exposure validation tolerates only floating-point roundoff
    Given portfolio results just above the exposure cap
    When the result contract validates them
    Then roundoff within 1e-8 passes and a larger excess is rejected
