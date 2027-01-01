Feature: Rolling U85 paper simulation
  @CSRPS-001 @CSRPS-002
  Scenario: Run the fixed strategies on synthetic rolling daily bars
    Given a complete synthetic U85 market window with drawdown events
    When the rolling paper simulator processes that fixture
    Then the fixed three strategies report recent fills and open positions without publishing raw bars

  @CSRPS-002
  Scenario: Manual paper simulation protects market data access
    Given a rolling paper workflow request
    When its dry-run and restricted execution modes are validated
    Then dry run is safe and unauthorized or formal execution is rejected

  @CSRPS-003
  Scenario: Separate each strategy's recent trades and final simulated holdings
    Given a complete synthetic U85 market window with drawdown events
    When the rolling paper simulator processes that fixture
    Then the report contains independent strategy sections and reconciled final holdings

  @CSRPS-004 @CSRPS-005
  Scenario: Report net VOO-relative returns and a shared Buy and Hold baseline
    Given a complete synthetic U85 market window with drawdown events
    When the rolling paper simulator processes that fixture
    Then closed trade comparisons and the shared VOO baseline reconcile to the same window
