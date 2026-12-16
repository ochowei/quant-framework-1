Feature: Causal market regime detection with SMA buffer hysteresis

  @SP-053
  Scenario: Detect three-state market regimes using two configurable SMAs and a 2% hysteresis buffer band
    Given a daily signal price series for "SIGNAL_ETF" with warmup, band-crossing, and buffer-zone sessions
    When MarketRegimeDetector runs with SMA windows 3 and 5 and a 2% buffer band
    Then warmup sessions remain in "warmup" without using future prices
    And prices strictly above SMA times 1.02 transition that SMA rule to "above"
    And prices strictly below SMA times 0.98 transition that SMA rule to "below"
    And prices inside or equal to the buffer band retain the previous valid per-SMA state
    And the composite regime distinguishes "all_above", "partial_above", and "all_below"

  @SP-053
  Scenario: Perturbing future signal prices does not alter earlier regime detections
    Given a daily signal price series for "SIGNAL_ETF" with SMA windows 3 and 5 and a 2% buffer band
    When future observations after a cutoff session are perturbed
    Then all regime states and SMA values on or before the cutoff remain identical

  @SP-053
  Scenario: A split at unchanged economic price preserves the causal regime
    Given a raw signal series with a four-for-one split at an unchanged economic price
    When split-aware regime detection runs on the series
    Then the split session retains the preceding regime without a false break below its SMA

  @SP-053
  Scenario: An independent split during a missing-price session preserves the causal regime
    Given a raw signal series with a separately recorded split during a missing-price session
    When split-aware regime detection includes the missing-price session
    Then the split converts the carried SMA basis without creating a new signal
    And the next observed price uses the converted history exactly once
