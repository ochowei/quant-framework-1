"""Fixed, non-PIT integration acceptance for shared portfolio contracts."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, time
from importlib import import_module
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pytest_bdd import given, scenario, then, when

_ROOT = Path(__file__).resolve().parents[3]
_DATA = _ROOT / "datasets/market-data-daily"
_SNAPSHOT_ID = "yahoo-finance-20261208"
_MANIFEST = _DATA / "snapshots" / f"{_SNAPSHOT_ID}.yaml"
_MEMBERS = {
    "SPY": "etfs/SPY.csv",
    "QQQ": "etfs/QQQ.csv",
    "TLT": "etfs/TLT.csv",
}
_INPUT_SHA256 = {
    "SPY": "a761d15c5b1549db6907951b5f1e04dcda6352016b7f53594633f6c7001d8264",
    "QQQ": "04ffba262b351e0824c41fb0e4308319ceb2b66f823d3ae21ae635a9d1908f74",
    "TLT": "6bc18f1b3fe5287d1dd5d8f7508bead74749ab23b489cf3ee950bd2d1f11a239",
}
_SESSION_DATES = tuple(
    date.fromisoformat(value)
    for value in (
        "2026-01-05",
        "2026-01-06",
        "2026-01-07",
        "2026-01-08",
        "2026-01-09",
        "2026-01-12",
    )
)
_NY = ZoneInfo("America/New_York")
_COMMISSION_BPS = 5.0
_SLIPPAGE_BPS = 2.0
_SHORT_BORROW_BPS = 5.0
_COST_RATE = (_COMMISSION_BPS + _SLIPPAGE_BPS) / 10000
_BORROW_RATE = _SHORT_BORROW_BPS / 10000
_INITIAL_CAPITAL = 1000.0
_NAV_TOLERANCE = 1e-8
_EXPECTED_BUY_AND_HOLD_NAV = (
    1000.0,
    1003.9299948253484,
    1005.1223027646848,
    1001.4969854753339,
    1009.2462325631506,
    1009.0599339452441,
)
_EXPECTED_DYNAMIC_NAV = (
    1000.0,
    998.7881042227434,
    998.6910723606861,
    999.8539881133797,
    995.6905423439248,
    998.1939845720026,
)


def _timestamp(session: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(session, time(hour, minute), tzinfo=_NY).astimezone(UTC)


def _close_at(session: date) -> datetime:
    return _timestamp(session, 16)


def _open_at(session: date) -> datetime:
    return _timestamp(session, 9, 30)


def _assert_fixed_tolerance(actual: float, expected: float) -> None:
    assert abs(actual - expected) <= _NAV_TOLERANCE + 1e-6 * abs(expected)


def _method_signals(api, method_outputs):
    controls = (
        ("SPY", _SESSION_DATES[0], 1, "accepted"),
        ("QQQ", _SESSION_DATES[0], 0, "accepted"),
        ("TLT", _SESSION_DATES[0], 1, "rejected"),
        ("QQQ", _SESSION_DATES[1], 1, "accepted"),
        ("QQQ", _SESSION_DATES[2], 0, "accepted"),
        ("QQQ", _SESSION_DATES[3], 1, "rejected"),
    )
    predictions, selections = {}, {}
    for instrument, session, direction, status in controls:
        source = next(
            item
            for item in method_outputs[instrument].predictions
            if item.decision_time == session
        )
        model_name = source.diagnostics["selected_model"]
        training_cutoff = datetime.combine(source.training_cutoff, time.min, UTC)
        close_time = _close_at(session)
        prediction_id = f"controlled:{instrument}:{session.isoformat()}"
        predictions[(instrument, session)] = api.Prediction(
            prediction_id=prediction_id,
            instrument=instrument,
            method_id=source.method_id,
            variant_id=source.variant_id,
            decision_time=close_time,
            information_cutoff=close_time,
            training_cutoff=training_cutoff,
            target_start=_SESSION_DATES[_SESSION_DATES.index(session) + 1],
            target_end=None,
            prediction_type="binary_direction",
            prediction_value=direction,
            reliability=source.reliability,
            diagnostics={
                **source.diagnostics,
                "control_case": "SP-IP04E fixed portfolio scenario",
                "source_prediction_id": source.prediction_id,
                "source_prediction_value": source.prediction_value,
                "control_direction": direction,
                "control_status": status,
            },
            model_revision=(
                f"confidence:{model_name}:seed-42:{source.training_cutoff.isoformat()}"
            ),
            threshold_revision=(f"confidence:q90:{source.training_cutoff.isoformat()}"),
            signal_available_at=close_time,
        )
        selections[(instrument, session)] = api.Selection(
            prediction_id=prediction_id,
            status=status,
            reason=f"sp_ip04e_controlled_{status}_signal",
            diagnostics={"control_case": "SP-IP04E fixed portfolio scenario"},
        )
    return predictions, selections


def _batch(api, predictions, selections, keys):
    return api.PredictionBatch(
        predictions=tuple(predictions[key] for key in keys),
        selections=tuple(selections[key] for key in keys),
        schema_version=2,
    )


def _window_market(api, source, prices, *, field):
    timestamps = _close_at if field == "Close" else _open_at
    observations = tuple(
        api.MarketObservation(
            session_date=session,
            price=prices[session],
            observed_at=timestamps(session),
            available_at=timestamps(session),
            tradable_at=timestamps(session) if field == "Open" else None,
        )
        for session in _SESSION_DATES
    )
    return replace(
        source,
        observations=observations,
        dataset_id="market-data-daily",
        price_unit="USD",
        adjustment_semantics="split_adjusted",
    )


def _portfolio(api, loaded, *, missing_tlt_open=False):
    members = []
    expected_closes = tuple(_close_at(session) for session in _SESSION_DATES)
    for instrument in ("SPY", "QQQ", "TLT"):
        close_data = _window_market(
            api,
            loaded[instrument]["Close"],
            loaded[instrument]["close_prices"],
            field="Close",
        )
        open_data = _window_market(
            api,
            loaded[instrument]["Open"],
            loaded[instrument]["open_prices"],
            field="Open",
        )
        if missing_tlt_open and instrument == "TLT":
            open_data = replace(
                open_data,
                observations=tuple(
                    item
                    for item in open_data.observations
                    if item.session_date != _SESSION_DATES[1]
                ),
            )
        members.append(
            api.PortfolioMarketMember(
                market_data=close_data,
                execution_market_data=open_data,
                oos_start=expected_closes[0],
                oos_end=expected_closes[-1],
                calendar_id="fixed-yahoo-session-subset",
                calendar_version="yahoo-finance-20261208:2026-01-05/2026-01-12",
                expected_session_closes=expected_closes,
            )
        )
    return api.PortfolioMarketData(
        portfolio_id="market-data-daily-yahoo-2026-01-window",
        members=tuple(members),
        common_oos_start=expected_closes[0],
        common_oos_end=expected_closes[-1],
    )


def _strategy_settings(api, *, strategy_id, signal_rules=None):
    return api.PortfolioStrategy(
        strategy_id=strategy_id,
        initial_capital=_INITIAL_CAPITAL,
        signal_rules=signal_rules,
        max_gross_exposure=1.0,
        max_instrument_exposure=1.0,
        commission_bps=_COMMISSION_BPS,
        slippage_bps=_SLIPPAGE_BPS,
        short_borrow_bps_per_session=_SHORT_BORROW_BPS,
    )


def _rules(api):
    return {
        "SPY": api.PortfolioSignalRule(
            instrument="SPY",
            method_id="confidence",
            variant_id="historical",
            reliability_name="confidence_score",
            reliability_unit="confidence_score",
            min_reliability=0.0,
            up_weight=0.4,
            down_weight=-0.4,
            max_holding_sessions=5,
            take_profit_return=0.005,
        ),
        "QQQ": api.PortfolioSignalRule(
            instrument="QQQ",
            method_id="confidence",
            variant_id="historical",
            reliability_name="confidence_score",
            reliability_unit="confidence_score",
            min_reliability=0.0,
            up_weight=0.4,
            down_weight=-0.4,
            max_holding_sessions=2,
            take_profit_return=10.0,
        ),
        "TLT": api.PortfolioSignalRule(
            instrument="TLT",
            method_id="confidence",
            variant_id="historical",
            reliability_name="confidence_score",
            reliability_unit="confidence_score",
            min_reliability=0.0,
            up_weight=0.4,
            down_weight=-0.4,
            max_holding_sessions=5,
        ),
    }


def _metric(metrics, name, *, cohort_id=None):
    return next(
        item.value
        for item in metrics.items
        if item.name == name and item.cohort_id == cohort_id
    )


def _independent_ledger(case, results):
    cash = _INITIAL_CAPITAL
    quantities = dict.fromkeys(_MEMBERS, 0.0)
    navs, fees, financing, turnover = [], [], [], []
    previous_nav = None
    close_prices = {
        instrument: case["loaded"][instrument]["close_prices"]
        for instrument in _MEMBERS
    }
    open_prices = {
        instrument: case["loaded"][instrument]["open_prices"] for instrument in _MEMBERS
    }
    for row in results.results:
        session = row.decision_time.astimezone(_NY).date()
        row_fees = row_turnover = 0.0
        for position in row.positions:
            trade = position.executed_trade
            if trade is None:
                continue
            reference = open_prices[trade.instrument][session]
            _assert_fixed_tolerance(trade.reference_price, reference)
            assert trade.executed_at == _open_at(session)
            commission = abs(trade.quantity * reference) * _COMMISSION_BPS / 10000
            slippage = abs(trade.quantity * reference) * _SLIPPAGE_BPS / 10000
            _assert_fixed_tolerance(trade.commission_amount, commission)
            _assert_fixed_tolerance(trade.slippage_amount, slippage)
            expected_execution = reference * (
                1 + _SLIPPAGE_BPS / 10000
                if trade.quantity > 0
                else 1 - _SLIPPAGE_BPS / 10000
            )
            _assert_fixed_tolerance(trade.execution_price, expected_execution)
            cash -= trade.quantity * reference + commission + slippage
            quantities[trade.instrument] += trade.quantity
            row_fees += commission + slippage
            row_turnover += abs(trade.quantity * reference)
        row_financing = math_fsum(
            -quantity * close_prices[instrument][session] * _BORROW_RATE
            for instrument, quantity in quantities.items()
            if quantity < 0
        )
        cash -= row_financing
        nav = cash + math_fsum(
            quantity * close_prices[instrument][session]
            for instrument, quantity in quantities.items()
        )
        collateral = math_fsum(
            -quantity * close_prices[instrument][session]
            for instrument, quantity in quantities.items()
            if quantity < 0
        )
        free_cash = cash - collateral
        _assert_fixed_tolerance(row.nav, nav)
        _assert_fixed_tolerance(row.transaction_cost, row_fees)
        _assert_fixed_tolerance(row.financing_cost, row_financing)
        _assert_fixed_tolerance(row.free_cash, free_cash)
        _assert_fixed_tolerance(row.restricted_short_collateral, collateral)
        navs.append(nav)
        fees.append(row_fees)
        financing.append(row_financing)
        turnover.append(row_turnover / previous_nav if previous_nav else 0.0)
        previous_nav = nav
    return {
        "navs": tuple(navs),
        "fees": math_fsum(fees),
        "financing": math_fsum(financing),
        "turnover": math_fsum(turnover),
    }


def math_fsum(values):
    from math import fsum

    return fsum(values)


@scenario(
    "../features/portfolio-strategy.feature",
    "Historical prices and controlled signals use shared portfolio contracts",
)
@pytest.mark.requirement("SP-059")
def test_fixed_historical_multi_asset_integration_acceptance():
    pass


@given(
    "byte-verified historical prices and controlled effective signals",
    target_fixture="portfolio_integration_case",
)
def load_fixed_historical_case():
    from selective_prediction.adapters import ConfidenceMethod
    from selective_prediction.data import SnapshotDataInput
    from selective_prediction.interfaces import PredictionRequest

    api = import_module("selective_prediction")
    loader = SnapshotDataInput(_MANIFEST)
    loaded, method_outputs = {}, {}
    for instrument, member in _MEMBERS.items():
        path = _DATA / "files" / _SNAPSHOT_ID / member
        loaded[instrument] = {}
        for field in ("Close", "Open"):
            data = loader.load(
                path,
                instrument=instrument,
                price_field=field,
                member=member,
            )
            assert data.input_sha256 == _INPUT_SHA256[instrument]
            by_date = {item.session_date: item.price for item in data.observations}
            assert set(_SESSION_DATES) <= set(by_date)
            loaded[instrument][field] = data
            loaded[instrument][
                "close_prices" if field == "Close" else "open_prices"
            ] = {session: by_date[session] for session in _SESSION_DATES}
        output = ConfidenceMethod().run(
            PredictionRequest(
                market_data=loaded[instrument]["Close"],
                instrument=instrument,
                settings={
                    "start": _SESSION_DATES[0].isoformat(),
                    "end": _SESSION_DATES[-1].isoformat(),
                    "seed": 42,
                    "quantile": 0.9,
                },
            )
        )
        assert output.schema_version == 1
        assert len(output.predictions) == len(_SESSION_DATES)
        method_outputs[instrument] = output

    predictions, selections = _method_signals(api, method_outputs)
    signal_keys = tuple(predictions)
    signals = _batch(api, predictions, selections, signal_keys)
    return {
        "api": api,
        "loaded": loaded,
        "method_outputs": method_outputs,
        "predictions": predictions,
        "selections": selections,
        "signal_keys": signal_keys,
        "signals": signals,
        "portfolio": _portfolio(api, loaded),
        "rules": _rules(api),
    }


@when(
    "Buy and Hold and a dynamic strategy run through the shared entrypoint",
    target_fixture="portfolio_integration_run",
)
def run_shared_portfolio_entrypoints(portfolio_integration_case):
    api = portfolio_integration_case["api"]
    portfolio = portfolio_integration_case["portfolio"]
    buy_and_hold = _strategy_settings(api, strategy_id="portfolio-buy-and-hold")
    dynamic = _strategy_settings(
        api,
        strategy_id="confidence-controlled-dynamic",
        signal_rules=portfolio_integration_case["rules"],
    )
    buy_and_hold_results = buy_and_hold.run(portfolio)
    dynamic_results = dynamic.run(portfolio, portfolio_integration_case["signals"])
    metrics = api.PortfolioStrategyEvaluator(periods_per_year=252).evaluate(
        dynamic_results, baseline=buy_and_hold_results
    )

    missing_portfolio = _portfolio(
        api, portfolio_integration_case["loaded"], missing_tlt_open=True
    )
    tlt_key = ("TLT", _SESSION_DATES[0])
    tlt_prediction = portfolio_integration_case["predictions"][tlt_key]
    tlt_accepted = api.Selection(
        prediction_id=tlt_prediction.prediction_id,
        status="accepted",
        reason="sp_ip04e_controlled_missing_open_signal",
    )
    missing_open_batch = _batch(
        api,
        portfolio_integration_case["predictions"],
        {**portfolio_integration_case["selections"], tlt_key: tlt_accepted},
        (tlt_key,),
    )
    missing_open_results = dynamic.run(missing_portfolio, missing_open_batch)
    return {
        "buy_and_hold": buy_and_hold_results,
        "dynamic": dynamic_results,
        "metrics": metrics,
        "missing_open": missing_open_results,
        "missing_open_portfolio": missing_portfolio,
    }


@then("independent expectations and timing limitations are recorded")
def verify_fixed_independent_expectations(
    portfolio_integration_case, portfolio_integration_run
):
    case = portfolio_integration_case
    run = portfolio_integration_run
    buy_and_hold = run["buy_and_hold"]
    dynamic = run["dynamic"]
    metrics = run["metrics"]
    assert tuple(row.decision_time for row in dynamic.results) == tuple(
        _close_at(session) for session in _SESSION_DATES
    )
    assert dynamic.currency == "USD"
    assert metrics.currency == "USD"

    buy_hold_trades = [
        position.executed_trade
        for row in buy_and_hold.results
        for position in row.positions
        if position.executed_trade is not None
    ]
    assert len(buy_hold_trades) == 3
    assert {(trade.instrument, trade.action) for trade in buy_hold_trades} == {
        (instrument, "open_long") for instrument in _MEMBERS
    }
    assert {trade.executed_at for trade in buy_hold_trades} == {
        _open_at(_SESSION_DATES[1])
    }
    assert all(
        position.target_weight == pytest.approx(1 / 3)
        for row in buy_and_hold.results
        for position in row.positions
    )

    dynamic_trades = [
        position.executed_trade
        for row in dynamic.results
        for position in row.positions
        if position.executed_trade is not None
    ]
    event_sequence = [
        (trade.executed_at.astimezone(_NY).date(), trade.instrument, trade.action)
        for trade in dynamic_trades
    ]
    assert event_sequence == [
        (_SESSION_DATES[1], "SPY", "open_long"),
        (_SESSION_DATES[1], "QQQ", "open_short"),
        (_SESSION_DATES[2], "SPY", "close_long"),
        (_SESSION_DATES[2], "QQQ", "close_short"),
        (_SESSION_DATES[3], "QQQ", "open_short"),
        (_SESSION_DATES[5], "QQQ", "close_short"),
    ]
    signal_linked_trades = [
        trade for trade in dynamic_trades if trade.prediction_id is not None
    ]
    rule_triggered_exits = [
        trade for trade in dynamic_trades if trade.prediction_id is None
    ]
    assert len(signal_linked_trades) == 4
    assert len(rule_triggered_exits) == 2
    assert all(
        trade.method_id == "confidence"
        and trade.model_revision
        and trade.threshold_revision
        and trade.signal_available_at <= trade.executed_at
        for trade in signal_linked_trades
    )
    assert all(
        trade.action in {"close_long", "close_short"}
        and trade.method_id is None
        and trade.model_revision is None
        and trade.threshold_revision is None
        and trade.signal_available_at is None
        for trade in rule_triggered_exits
    )
    spy_entry = next(
        trade
        for trade in dynamic_trades
        if trade.instrument == "SPY" and trade.action == "open_long"
    )
    spy_close = case["loaded"]["SPY"]["close_prices"][_SESSION_DATES[1]]
    assert spy_close / spy_entry.execution_price - 1 >= 0.005
    qqq_entry = next(
        trade
        for trade in dynamic_trades
        if trade.instrument == "QQQ"
        and trade.action == "open_short"
        and trade.executed_at == _open_at(_SESSION_DATES[3])
    )
    assert not any(
        trade.instrument == "QQQ" and trade.executed_at == _open_at(_SESSION_DATES[4])
        for trade in dynamic_trades
    )
    qqq_jan9 = next(
        row
        for row in dynamic.results
        if row.decision_time == _close_at(_SESSION_DATES[4])
    )
    assert (
        next(
            position for position in qqq_jan9.positions if position.instrument == "QQQ"
        ).actual_weight
        < 0
    )
    assert qqq_entry.executed_at < _open_at(_SESSION_DATES[5])
    assert all(
        row.gross_exposure <= 1.0 + 1e-8
        for row in (*buy_and_hold.results, *dynamic.results)
    )
    first_dynamic = dynamic.results[0]
    first_weights = {
        position.instrument: position.target_weight
        for position in first_dynamic.positions
    }
    assert first_weights["SPY"] == pytest.approx(0.4)
    assert first_weights["QQQ"] == pytest.approx(-0.4)
    assert first_weights["TLT"] == 0.0

    no_fill = run["missing_open"]
    assert _SESSION_DATES[1] not in {
        item.session_date
        for item in run["missing_open_portfolio"]
        .member_for("TLT")
        .execution_market_data.observations
    }
    assert _SESSION_DATES[2] in {
        item.session_date
        for item in run["missing_open_portfolio"]
        .member_for("TLT")
        .execution_market_data.observations
    }
    assert not any(
        position.executed_trade is not None
        for row in no_fill.results
        for position in row.positions
    )

    bh_ledger = _independent_ledger(case, buy_and_hold)
    dynamic_ledger = _independent_ledger(case, dynamic)
    for actual, expected in zip(
        bh_ledger["navs"], _EXPECTED_BUY_AND_HOLD_NAV, strict=True
    ):
        _assert_fixed_tolerance(actual, expected)
    for actual, expected in zip(
        dynamic_ledger["navs"], _EXPECTED_DYNAMIC_NAV, strict=True
    ):
        _assert_fixed_tolerance(actual, expected)
    _assert_fixed_tolerance(bh_ledger["fees"], 0.6995103427600681)
    _assert_fixed_tolerance(bh_ledger["turnover"], 0.99930048965724)
    _assert_fixed_tolerance(dynamic_ledger["fees"], 1.6824005149114092)
    _assert_fixed_tolerance(dynamic_ledger["financing"], 0.6011695301419845)
    _assert_fixed_tolerance(dynamic_ledger["turnover"], 2.4066565423656536)

    _assert_fixed_tolerance(_metric(metrics, "final_equity"), _EXPECTED_DYNAMIC_NAV[-1])
    _assert_fixed_tolerance(
        _metric(metrics, "total_return"), _EXPECTED_DYNAMIC_NAV[-1] / 1000 - 1
    )
    _assert_fixed_tolerance(
        _metric(
            metrics,
            "baseline_total_return",
            cohort_id=buy_and_hold.strategy_id,
        ),
        _EXPECTED_BUY_AND_HOLD_NAV[-1] / 1000 - 1,
    )
    _assert_fixed_tolerance(
        _metric(
            metrics,
            "excess_total_return",
            cohort_id=buy_and_hold.strategy_id,
        ),
        (_EXPECTED_DYNAMIC_NAV[-1] - _EXPECTED_BUY_AND_HOLD_NAV[-1]) / 1000,
    )
    _assert_fixed_tolerance(
        _metric(metrics, "total_transaction_cost"), dynamic_ledger["fees"]
    )
    _assert_fixed_tolerance(
        _metric(metrics, "total_financing_cost"), dynamic_ledger["financing"]
    )
    _assert_fixed_tolerance(_metric(metrics, "turnover"), dynamic_ledger["turnover"])

    provenance = {
        member["instrument"]: member for member in dynamic.assumptions["members"]
    }
    assert {
        name: provenance[name]["input_sha256"] for name in _MEMBERS
    } == _INPUT_SHA256
    assert all(
        provenance[name]["execution_input_sha256"] == _INPUT_SHA256[name]
        for name in _MEMBERS
    )
    assert all(
        item.signal_available_at <= item.decision_time
        and item.model_revision
        and item.threshold_revision
        for item in case["signals"].predictions
    )
