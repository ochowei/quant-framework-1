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
