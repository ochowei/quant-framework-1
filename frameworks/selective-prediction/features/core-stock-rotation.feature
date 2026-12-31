Feature: Core ETF + Selective Stock Rotation V0.2 strategy and study execution

  @SP-075
  Scenario: Drawdown entry fires once per episode at T close and executes at T+1 open funded from core ETF
    Given a core ETF and US equity OHLC and Adj Close series with a causal drawdown below threshold
    When CoreStockRotationStrategy runs across the session calendar
    Then the drawdown event triggers at most once per episode and re-arms only on a new all-time-high close
    And the selected entry fills at T+1 open funded from core ETF proceeds without leverage or negative cash
    And the holding day count begins at 1 on the entry session

  @SP-075
  Scenario: Multiple concurrent candidates rank by RS20, RS60, and ticker within four slots without queuing
    Given more than four equities triggering drawdown signals on the same session close
    When CoreStockRotationStrategy selects candidates using benchmark SPY Adj Close
    Then candidates are ordered by RS20 descending, RS60 descending, and ticker ascending
    And at most four concurrent stock positions are held while unselected candidates are discarded

  @SP-075
  Scenario: Exits handle open gaps, intraday TP/SL conflicts conservatively, and day-10 close sweeps back to core ETF
    Given open stock positions experiencing open gaps, same-day TP and SL touches, and a 10-session timeout
    When CoreStockRotationStrategy evaluates exits and sweeps freed cash
    Then open-gap stop-loss and take-profit execute at the session open for carry-over positions
    And same-bar intraday TP and SL conflicts exit conservatively at the stop-loss price
    And positions open on holding day 10 exit at the session close and sweep proceeds back into the core ETF

  @SP-075
  Scenario: Zero stock signals match core ETF Buy and Hold under split-adjusted prices and dividend reinvestment
    Given a stock universe that never triggers a drawdown entry signal
    When CoreStockRotationStrategy runs alongside a core ETF Buy and Hold baseline
    Then the rotation equity curve matches the core ETF Buy and Hold baseline

  @SP-076
  Scenario: Study script executes E01-E05 and VOO baseline with deterministic canonical hashes
    Given verified synthetic VOO, SPY, and equity snapshot files over a shared calendar
    When the core stock rotation study runner executes E01 through E05 and the VOO baseline
    Then separated canonical research outputs and execution metadata with research disclosures are written
    And running under a distinct execution ID reproduces identical canonical hashes

  @SP-076
  Scenario: Study script forwards configurable position sizing to CoreRotationConfig and records it
    Given verified snapshot inputs and explicit --position-weight 0.15 and --max-positions 3 flags
    When the core stock rotation study runner executes E01 through E05
    Then run.json records position_weight 0.15 and max_positions 3
    And invalid sizing where position_weight * max_positions exceeds 1.0 is rejected
    And distinct execution IDs with the same sizing reproduce identical canonical hashes

  @SP-076
  Scenario: Study script selects nested multi-snapshot universe and experiment subset with provenance and diagnostics
    Given verified multi-snapshot equity manifests for U20, U38, U56, and U85
    When the core stock rotation study runner executes with --universe U38 and --experiments E01,E02,E03
    Then only E01, E02, and E03 trade files and annual columns are emitted alongside the VOO baseline
    And run.json records universe membership, manifest digests, per-member snapshot provenance, and partial universe disclosures
    And diagnostics.json records actual entries, annualized entries, round-trip counts, candidate/slot-limit counts, and per-stock breakdowns without altering canonical hashes
    And distinct execution IDs with identical pinned inputs reproduce identical canonical hashes

  @SP-076
  Scenario: Study script fails closed on invalid universe, experiment subset, tampered snapshot, or polluted output directory
    Given verified snapshot inputs and a non-empty output directory or tampered member file
    When the core stock rotation study runner is invoked with invalid --universe, --experiments, missing rights confirmation, tampered digest, or non-empty --output-dir
    Then the runner exits nonzero without silently downgrading or modifying snapshots
