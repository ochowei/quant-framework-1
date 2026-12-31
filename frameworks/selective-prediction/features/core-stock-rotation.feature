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

  @SP-077
  Scenario: Intraday limit-touch pre-selects candidates from T-1 ATH and aligned RS20 without future leakage
    Given a universe with T-1 running ATH closes and calendar-aligned SPY and equity Adj Close histories
    When CoreStockRotationStrategy runs with intraday_limit_touch entry mode and conditional_f1 funding
    Then thresholds and pre-selected candidates depend only on data through T-1
    And only pre-selected candidates fill when Open or Low touches Limit while unselected touches still update episode state at close

  @SP-077
  Scenario: Same-day take-profit requires post-entry confirmation under conservative and hypothetical OHLC/OLHC paths
    Given a pre-selected equity that fills intraday at Limit with High reaching take-profit and Close below take-profit
    When CoreStockRotationStrategy evaluates same-day exits under conservative, ohlc, and olhc path modes
    Then conservative and ohlc modes hold the position and conservative mode records tp_order_ambiguous_count
    And olhc mode triggers take-profit on the post-entry L-to-H-to-C segment

  @SP-077
  Scenario: Pre-funded F2 mode reserves VOO cash at open, skips opening gaps conservatively, and tracks zero-fill round-trip cost
    Given pre-selected candidates under prefunded_f2 funding where no intraday touch occurs on session T
    When CoreStockRotationStrategy runs across session T
    Then VOO is sold at open to reserve full target notional plus costs and unused cash is swept back to VOO at close
    And f2_zero_fill_round_trip_cost records the resulting VOO round-trip transaction cost

  @SP-078
  Scenario: Study script executes CSR-ID V0.1 60-configuration matrix with reconciled diagnostics and deterministic hashes
    Given verified snapshot inputs over a shared trading calendar
    When the core stock rotation study runner executes with --study-mode csr-id-v01
    Then all 60 pre-registered configurations plus VOO_BH are written to summary.csv
    And diagnostics.json reports mutually exclusive reconciled intraday event counts and F2 zero-fill costs
    And distinct execution IDs reproduce identical canonical_hashes.json without altering default v02 behavior

  @SP-077
  Scenario: Pre-trade dividend attribution, OHLC post-entry stop-loss, and F1 open-before-intraday priority are enforced
    Given equities with ex-dividend entries, intraday limit-touch bars under ohlc path with stop-loss, and simultaneous open and intraday touches under conditional_f1
    When CoreStockRotationStrategy runs with pre_trade_holdings dividends and intraday_limit_touch
    Then shares acquired on the ex-dividend date do not receive that session's dividend
    And intraday fills under ohlc trigger stop-loss when Low breaches stop-loss while ignoring pre-entry High take-profit
    And conditional_f1 allocates cash to known opening-gap touches before intraday touches

  @SP-078
  Scenario: CLI csr-id-v01 rejects non-approved parameter overrides while internal helper supports short-period tests
    Given the core stock rotation study runner with --study-mode csr-id-v01
    When invoked via CLI with overridden --start, --end, --initial-capital, or cost parameters
    Then the CLI exits nonzero without writing outputs

  @SP-077
  Scenario: Intraday PortfolioDecision contains only pre-market information while execution outcomes stay in snapshot diagnostics
    Given a universe with pre-selected intraday candidates under conditional_f1
    When CoreStockRotationStrategy emits PortfolioDecision and PortfolioSnapshot for session T
    Then PortfolioDecision target_weights and reasons contain only pre-market T-1 information without intraday fill outcomes
    And PortfolioSnapshot diagnostics records post-session execution outcomes and decision_cutoff separately
