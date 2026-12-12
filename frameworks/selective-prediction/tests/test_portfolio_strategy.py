from datetime import UTC, date, datetime, timedelta
from importlib import import_module

import pytest
from pytest_bdd import given, scenario, then, when

BASE_DAY = date(2026, 2, 2)


def _api():
    api = import_module("selective_prediction")
    required = (
        "PortfolioSignalRule",
        "PortfolioStrategy",
        "PortfolioTradeResult",
    )
    missing = [name for name in required if not hasattr(api, name)]
    assert not missing, f"portfolio strategy API is missing: {missing}"
    return api


def _day(offset: int) -> date:
    return BASE_DAY + timedelta(days=offset)


def _close(offset: int) -> datetime:
    return datetime.combine(_day(offset), datetime.min.time(), UTC) + timedelta(
        hours=21
    )


def _open(offset: int) -> datetime:
    return datetime.combine(_day(offset), datetime.min.time(), UTC) + timedelta(
        hours=14, minutes=30
    )


def _market(api, instrument, field, prices, *, open_times=None):
    observations = []
    for offset, price in enumerate(prices):
        if price is None:
            continue
        observed = _close(offset) if field == "Close" else _open(offset)
        available, tradable = (observed, observed)
        if field == "Open" and open_times and offset in open_times:
            available, tradable = open_times[offset]
        observations.append(
            api.MarketObservation(
                session_date=_day(offset),
                price=price,
                observed_at=observed,
                available_at=available,
                tradable_at=tradable if field == "Open" else None,
            )
        )
    suffix = "a" if instrument == "AAA" else "b"
    return api.MarketData(
        instrument=instrument,
        observations=tuple(observations),
        source_id="portfolio-fixture",
        dataset_id="portfolio-fixture-dataset",
        snapshot_id="portfolio-fixture-snapshot",
        member=f"etfs/{instrument}.csv",
        input_sha256=suffix * 64,
        price_field=field,
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="split_adjusted",
    )


def _portfolio(
    api,
    *,
    closes=None,
    opens=None,
    open_times=None,
    portfolio_id="portfolio-fixture",
):
    closes = closes or {
        "AAA": [100.0, 100.0, 100.0, 100.0],
        "BBB": [100.0, 100.0, 100.0, 100.0],
    }
    names = tuple(closes)
    session_count = len(closes[names[0]])
    expected = tuple(_close(i) for i in range(session_count))
    members = []
    for instrument in names:
        close_data = _market(api, instrument, "Close", closes[instrument])
        open_data = None
        if opens is not None and instrument in opens:
            open_data = _market(
                api,
                instrument,
                "Open",
                opens[instrument],
                open_times=(open_times or {}).get(instrument),
            )
        members.append(
            api.PortfolioMarketMember(
                market_data=close_data,
                execution_market_data=open_data,
                oos_start=expected[0],
                oos_end=expected[-1],
                training_cutoff=datetime(2025, 12, 1, tzinfo=UTC),
                validation_cutoff=datetime(2025, 12, 15, tzinfo=UTC),
                calendar_id="NYSE",
                calendar_version="2026.1",
                expected_session_closes=expected,
            )
        )
    return api.PortfolioMarketData(
        portfolio_id=portfolio_id,
        members=tuple(members),
        common_oos_start=expected[0],
        common_oos_end=expected[-1],
    )


def _prediction(
    api,
    instrument,
    offset,
    direction,
    reliability,
    *,
    method_id="method-a",
    variant_id="v1",
    status="accepted",
    signal_available_at=None,
):
    decision = _close(offset)
    target_start = _day(offset + 1)
    prediction = api.Prediction(
        prediction_id=f"{instrument}:{method_id}:{offset}",
        instrument=instrument,
        method_id=method_id,
        variant_id=variant_id,
        decision_time=decision,
        information_cutoff=decision,
        training_cutoff=datetime(2025, 12, 1, tzinfo=UTC),
        target_start=target_start,
        target_end=target_start + timedelta(days=1),
        prediction_type="binary_direction",
        prediction_value=direction,
        reliability=api.ReliabilityEstimate(
            name=f"{method_id}-native-score",
            value=reliability,
            unit=f"{method_id}-score-unit",
        ),
        diagnostics={"class_labels": {"0": "Down", "1": "Up"}},
        signal_available_at=signal_available_at or decision,
        model_revision=f"{method_id}-model-1",
        threshold_revision=f"{method_id}-threshold-1",
    )
    selection = api.Selection(
        prediction_id=prediction.prediction_id,
        status=status,
        reason="fixture decision",
    )
    return prediction, selection


def _batch(api, signals):
    pairs = [_prediction(api, **signal) for signal in signals]
    return api.PredictionBatch(
        predictions=tuple(pair[0] for pair in pairs),
        selections=tuple(pair[1] for pair in pairs),
        schema_version=2,
    )


def _rule(
    api,
    instrument,
    *,
    method_id="method-a",
    minimum=0.5,
    up_weight=0.6,
    down_weight=0.0,
    max_holding_sessions=None,
    take_profit_return=None,
):
    return api.PortfolioSignalRule(
        instrument=instrument,
        method_id=method_id,
        variant_id="v1",
        reliability_name=f"{method_id}-native-score",
        reliability_unit=f"{method_id}-score-unit",
        min_reliability=minimum,
        up_weight=up_weight,
        down_weight=down_weight,
        max_holding_sessions=max_holding_sessions,
        take_profit_return=take_profit_return,
    )


def _trades(batch, instrument=None):
    return [
        position.executed_trade
        for result in batch.results
        for position in result.positions
        if position.executed_trade is not None
        and (instrument is None or position.instrument == instrument)
    ]


def _position(result, instrument):
    return next(item for item in result.positions if item.instrument == instrument)


@scenario(
    "../features/portfolio-strategy.feature",
    "Configured 60/40 Buy and Hold does not rebalance",
)
@pytest.mark.requirement("SP-052", "SP-055")
def test_configured_buy_and_hold_does_not_rebalance():
    pass


@given(
    "two instruments with available daily Close and Open streams",
    target_fixture="buy_hold_portfolio",
)
def two_instruments_with_open_streams():
    api = _api()
    portfolio = _portfolio(
        api,
        closes={"AAA": [100, 110, 110, 110], "BBB": [100, 90, 90, 90]},
        opens={"AAA": [100, 100, 110, 110], "BBB": [100, 100, 90, 90]},
    )
    return portfolio


@when(
    "configured 60/40 Buy and Hold runs with capital 1000",
    target_fixture="buy_hold_results",
)
def configured_buy_hold_runs(buy_hold_portfolio):
    api = _api()
    strategy = api.PortfolioStrategy(
        strategy_id="buy-and-hold-60-40",
        initial_capital=1000,
        initial_weights={"AAA": 0.6, "BBB": 0.4},
    )
    return strategy.run(buy_hold_portfolio)


@then("terminal NAV is 1020 and only the initial orders execute")
def buy_hold_terminal_value(buy_hold_results):
    assert buy_hold_results.results[-1].nav == pytest.approx(1020)
    assert len(_trades(buy_hold_results)) == 2


@scenario(
    "../features/portfolio-strategy.feature",
    "Threshold rules use each instrument's native reliability scale",
)
@pytest.mark.requirement("SP-052", "SP-053")
def test_threshold_rules_use_native_reliability_scale():
    pass


@given(
    "instruments with separate method-native reliability thresholds",
    target_fixture="threshold_inputs",
)
def method_native_threshold_inputs():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    predictions = _batch(
        api,
        [
            {
                "instrument": "AAA",
                "offset": 0,
                "direction": 1,
                "reliability": 0.9,
                "method_id": "method-a",
            },
            {
                "instrument": "BBB",
                "offset": 0,
                "direction": 0,
                "reliability": 0.65,
                "method_id": "method-b",
            },
        ],
    )
    rules = {
        "AAA": _rule(api, "AAA", method_id="method-a", minimum=0.8, up_weight=0.75),
        "BBB": _rule(
            api,
            "BBB",
            method_id="method-b",
            minimum=0.6,
            up_weight=0.2,
            down_weight=-0.5,
        ),
    }
    return portfolio, predictions, rules


@when(
    "accepted direction signals meet their own thresholds",
    target_fixture="threshold_results",
)
def run_method_native_thresholds(threshold_inputs):
    api = _api()
    portfolio, predictions, rules = threshold_inputs
    strategy = api.PortfolioStrategy(
        strategy_id="threshold-portfolio",
        initial_capital=1000,
        signal_rules=rules,
        max_gross_exposure=1,
    )
    return strategy.run(portfolio, predictions)


@then("requested weights scale proportionally without ranking scores")
def check_pro_rata_thresholds(threshold_results):
    result = next(
        item
        for item in threshold_results.results
        if item.decision_time.date() == _day(1)
    )
    assert _position(result, "AAA").target_weight == pytest.approx(0.6)
    assert _position(result, "BBB").target_weight == pytest.approx(-0.4)
    assert result.gross_exposure == pytest.approx(1.0)


@scenario(
    "../features/portfolio-strategy.feature",
    "Short positions reserve collateral and respect gross exposure",
)
@pytest.mark.requirement("SP-053", "SP-055")
def test_short_collateral_and_gross_limit():
    pass


@given(
    "concurrent long and short requests whose gross exposure exceeds one",
    target_fixture="short_portfolio",
)
def concurrent_long_short_requests():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    predictions = _batch(
        api,
        [
            {"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9},
            {
                "instrument": "BBB",
                "offset": 0,
                "direction": 0,
                "reliability": 0.65,
                "method_id": "method-b",
            },
        ],
    )
    rules = {
        "AAA": _rule(api, "AAA", method_id="method-a", up_weight=0.75),
        "BBB": _rule(
            api,
            "BBB",
            method_id="method-b",
            up_weight=0.2,
            down_weight=-0.5,
        ),
    }
    return portfolio, predictions, rules


@when(
    "the deterministic portfolio allocation is applied",
    target_fixture="short_results",
)
def apply_deterministic_portfolio_allocation(short_portfolio):
    api = _api()
    portfolio, predictions, rules = short_portfolio
    strategy = api.PortfolioStrategy(
        strategy_id="long-short-portfolio",
        initial_capital=1000,
        signal_rules=rules,
        max_gross_exposure=1,
        max_instrument_exposure=1,
    )
    return strategy.run(portfolio, predictions)


@then("requests scale to the limit and short collateral equals short notional")
def check_short_collateral(short_results):
    result = next(
        item for item in short_results.results if item.decision_time.date() == _day(1)
    )
    assert result.gross_exposure == pytest.approx(1.0)
    assert result.restricted_short_collateral == pytest.approx(400.0)
    assert result.free_cash == pytest.approx(400.0)


@scenario(
    "../features/portfolio-strategy.feature",
    "A reverse signal exits at Open without an immediate reversal",
)
@pytest.mark.requirement("SP-053", "SP-054")
def test_reverse_signal_exits_without_immediate_reversal():
    pass


@given(
    "an open long position and a close-confirmed Down signal",
    target_fixture="reverse_inputs",
)
def open_long_then_down_signal():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    predictions = _batch(
        api,
        [
            {"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9},
            {
                "instrument": "AAA",
                "offset": 1,
                "direction": 0,
                "reliability": 0.9,
            },
        ],
    )
    return portfolio, predictions


@when("the next scheduled Open is processed", target_fixture="reverse_results")
def process_reverse_open(reverse_inputs):
    api = _api()
    portfolio, predictions = reverse_inputs
    strategy = api.PortfolioStrategy(
        strategy_id="reverse-portfolio",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA", down_weight=-0.5)},
    )
    return strategy.run(portfolio, predictions)


@then("the long closes at Open and no short opens at that same Open")
def verify_reverse_exit_only(reverse_results):
    result = next(
        item for item in reverse_results.results if item.decision_time.date() == _day(2)
    )
    assert _position(result, "AAA").actual_weight == pytest.approx(0.0)
    actions = [trade.action for trade in _trades(reverse_results, "AAA")]
    assert actions == ["open_long", "close_long"]


@scenario(
    "../features/portfolio-strategy.feature",
    "A close-confirmed take-profit uses the next Open after a gap",
)
@pytest.mark.requirement("SP-054", "SP-055")
def test_take_profit_uses_open_after_gap():
    pass


@given(
    "a long position with a five percent take-profit rule",
    target_fixture="take_profit_inputs",
)
def take_profit_position():
    api = _api()
    portfolio = _portfolio(
        api,
        closes={"AAA": [100, 106, 120, 120], "BBB": [100, 100, 100, 100]},
        opens={"AAA": [100, 100, 120, 120], "BBB": [100, 100, 100, 100]},
    )
    prediction = _batch(
        api,
        [{"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9}],
    )
    return portfolio, prediction


@when(
    "a Close confirms the threshold and the next Open gaps higher",
    target_fixture="take_profit_results",
)
def run_take_profit_gap(take_profit_inputs):
    api = _api()
    portfolio, predictions = take_profit_inputs
    strategy = api.PortfolioStrategy(
        strategy_id="take-profit-portfolio",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA", take_profit_return=0.05, up_weight=0.5)},
    )
    return strategy.run(portfolio, predictions)


@then("the exit uses the observed Open price rather than the threshold price")
def verify_take_profit_open_fill(take_profit_results):
    closes = [
        trade
        for trade in _trades(take_profit_results, "AAA")
        if trade.action == "close_long"
    ]
    assert len(closes) == 1
    assert closes[0].reference_price == pytest.approx(120)
    assert closes[0].execution_price == pytest.approx(120)


@scenario(
    "../features/portfolio-strategy.feature",
    "An unavailable next Open is never replaced by a later session",
)
@pytest.mark.requirement("SP-051", "SP-054")
def test_missing_next_open_is_not_substituted():
    pass


@given(
    "the next scheduled Open is missing or unavailable",
    target_fixture="missing_open_inputs",
)
def missing_next_open():
    api = _api()
    late = _open(1) + timedelta(minutes=5)
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, None, 100, 100], "BBB": [100, 100, 100, 100]},
        open_times={"AAA": {2: (_open(2) + timedelta(minutes=5), _open(2))}},
    )
    predictions = _batch(
        api,
        [{"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9}],
    )
    return api, portfolio, predictions, late


@when("a portfolio order is processed", target_fixture="missing_open_results")
def process_missing_open_order(missing_open_inputs):
    api, portfolio, predictions, _ = missing_open_inputs
    strategy = api.PortfolioStrategy(
        strategy_id="missing-open-portfolio",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA")},
    )
    return strategy.run(portfolio, predictions)


@then("no fill uses the same Close or a later Open")
def verify_missing_open_is_not_filled(missing_open_results):
    assert _trades(missing_open_results, "AAA") == []


@scenario(
    "../features/portfolio-strategy.feature",
    "Configured costs and trade details reconcile with the ledger",
)
@pytest.mark.requirement("SP-054", "SP-055")
def test_costs_and_trade_ledger_reconcile():
    pass


@given("explicit commission and slippage settings", target_fixture="cost_inputs")
def explicit_cost_settings():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    return portfolio


@when("a portfolio order executes at Open", target_fixture="cost_results")
def execute_portfolio_order_with_costs(cost_inputs):
    api = _api()
    strategy = api.PortfolioStrategy(
        strategy_id="costed-portfolio",
        initial_capital=1000,
        initial_weights={"AAA": 0.3, "BBB": 0.3},
        commission_bps=10,
        slippage_bps=5,
    )
    return strategy.run(cost_inputs)


@then("its fill, costs, cash, positions and NAV reconcile")
def verify_cost_ledger(cost_results):
    trades = _trades(cost_results)
    assert len(trades) == 2
    assert all(trade.commission_amount > 0 for trade in trades)
    assert all(trade.slippage_amount > 0 for trade in trades)
    for result in cost_results.results:
        assert result.nav == pytest.approx(
            result.free_cash
            + result.restricted_short_collateral
            + sum(position.actual_weight * result.nav for position in result.positions),
            abs=1e-6,
        )


@pytest.mark.requirement("SP-052")
def test_buy_and_hold_defaults_to_equal_initial_weights():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    results = api.PortfolioStrategy(
        strategy_id="equal-weight-buy-and-hold", initial_capital=1000
    ).run(portfolio)
    entry = next(
        item for item in results.results if item.decision_time.date() == _day(1)
    )
    assert _position(entry, "AAA").actual_weight == pytest.approx(0.5)
    assert _position(entry, "BBB").actual_weight == pytest.approx(0.5)


@pytest.mark.requirement("SP-052")
def test_unavailable_or_future_signal_fails_closed():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    future, selection = _prediction(
        api,
        "AAA",
        0,
        1,
        0.9,
        signal_available_at=_close(0) + timedelta(minutes=1),
    )
    batch = api.PredictionBatch((future,), (selection,), schema_version=2)
    strategy = api.PortfolioStrategy(
        strategy_id="future-signal-check",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA")},
    )
    with pytest.raises(
        api.ContractValidationError, match="signal_available_at follows"
    ):
        strategy.run(portfolio, batch)


@pytest.mark.requirement("SP-052")
def test_rejected_and_below_threshold_signals_do_not_exit_position():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    accepted = _prediction(api, "AAA", 0, 1, 0.9)
    rejected = _prediction(api, "AAA", 1, 0, 0.9, status="rejected")
    below_threshold = _prediction(api, "AAA", 2, 0, 0.4)
    batch = api.PredictionBatch(
        (accepted[0], rejected[0], below_threshold[0]),
        (accepted[1], rejected[1], below_threshold[1]),
        schema_version=2,
    )
    strategy = api.PortfolioStrategy(
        strategy_id="selection-safety",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA", down_weight=-0.6)},
    )
    result = strategy.run(portfolio, batch)
    final = next(
        item for item in result.results if item.decision_time.date() == _day(2)
    )
    assert _position(final, "AAA").actual_weight > 0
    assert [trade.action for trade in _trades(result, "AAA")] == ["open_long"]


@pytest.mark.requirement("SP-051")
def test_late_or_unknown_open_timestamps_do_not_fill():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
        open_times={
            "AAA": {
                1: (_open(1) + timedelta(minutes=5), _open(1)),
                2: (None, None),
            }
        },
    )
    predictions = _batch(
        api,
        [{"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9}],
    )
    results = api.PortfolioStrategy(
        strategy_id="late-open-check",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA")},
    ).run(portfolio, predictions)
    assert _trades(results, "AAA") == []


@pytest.mark.requirement("SP-051")
def test_portfolio_member_rejects_incompatible_open_stream():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )
    member = portfolio.members[0]
    bad_open = _market(api, "AAA", "Close", [100, 100, 100, 100])
    with pytest.raises(api.ContractValidationError, match="price_field.*Open"):
        api.PortfolioMarketMember(
            market_data=member.market_data,
            execution_market_data=bad_open,
            oos_start=member.oos_start,
            oos_end=member.oos_end,
            training_cutoff=member.training_cutoff,
            validation_cutoff=member.validation_cutoff,
            calendar_id=member.calendar_id,
            calendar_version=member.calendar_version,
            expected_session_closes=member.expected_session_closes,
        )


@pytest.mark.requirement("SP-053")
def test_exposure_limits_and_reversals_are_applied_deterministically():
    api = _api()
    portfolio = _portfolio(
        api,
        opens={"AAA": [100, 100, 100, 100], "BBB": [100, 100, 100, 100]},
    )

    capped = api.PortfolioStrategy(
        strategy_id="instrument-cap-check",
        initial_capital=1000,
        signal_rules={"AAA": _rule(api, "AAA", up_weight=0.8)},
        max_gross_exposure=0.8,
        max_instrument_exposure=0.45,
    ).run(
        portfolio,
        _batch(
            api,
            [{"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9}],
        ),
    )
    capped_entry = next(
        item for item in capped.results if item.decision_time.date() == _day(1)
    )
    assert _position(capped_entry, "AAA").target_weight == pytest.approx(0.45)
    assert _position(capped_entry, "AAA").actual_weight == pytest.approx(0.45)

    predictions = _batch(
        api,
        [
            {"instrument": "AAA", "offset": 0, "direction": 1, "reliability": 0.9},
            {
                "instrument": "BBB",
                "offset": 0,
                "direction": 0,
                "reliability": 0.9,
                "method_id": "method-b",
            },
            {"instrument": "AAA", "offset": 1, "direction": 0, "reliability": 0.9},
            {
                "instrument": "BBB",
                "offset": 1,
                "direction": 1,
                "reliability": 0.9,
                "method_id": "method-b",
            },
        ],
    )
    scaled = api.PortfolioStrategy(
        strategy_id="pro-rata-reversal-check",
        initial_capital=1000,
        signal_rules={
            "AAA": _rule(api, "AAA", up_weight=0.6, down_weight=-0.6),
            "BBB": _rule(
                api,
                "BBB",
                method_id="method-b",
                up_weight=0.6,
                down_weight=-0.6,
            ),
        },
        max_gross_exposure=0.8,
        max_instrument_exposure=0.7,
    ).run(portfolio, predictions)
    scaled_entry = next(
        item for item in scaled.results if item.decision_time.date() == _day(1)
    )
    assert _position(scaled_entry, "AAA").actual_weight == pytest.approx(0.4)
    assert _position(scaled_entry, "BBB").actual_weight == pytest.approx(-0.4)
    assert scaled_entry.gross_exposure == pytest.approx(0.8)
    assert scaled_entry.free_cash >= 0
    assert scaled_entry.restricted_short_collateral == pytest.approx(
        scaled_entry.nav * 0.4
    )
    assert scaled_entry.nav == pytest.approx(
        scaled_entry.free_cash
        + scaled_entry.restricted_short_collateral
        + sum(
            position.actual_weight * scaled_entry.nav
            for position in scaled_entry.positions
        )
    )

    reversed_entry = next(
        item for item in scaled.results if item.decision_time.date() == _day(2)
    )
    reversed_trades = [
        position.executed_trade
        for position in reversed_entry.positions
        if position.executed_trade is not None
    ]
    assert {trade.action for trade in reversed_trades} == {"close_long", "close_short"}
