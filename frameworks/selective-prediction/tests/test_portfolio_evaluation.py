from datetime import UTC, datetime, timedelta
from importlib import import_module
from math import sqrt
from statistics import mean, stdev

import pytest
from pytest_bdd import given, scenario, then, when


def _api():
    api = import_module("selective_prediction")
    assert hasattr(api, "PortfolioStrategyEvaluator"), (
        "PortfolioStrategyEvaluator is not implemented"
    )
    return api


def _result(api, strategy_id, when, nav, *, fees=0.0, financing=0.0, turnover=0.0):
    return api.PortfolioStrategyResult(
        result_id=f"{strategy_id}:{when.isoformat()}",
        decision_time=when,
        nav=nav,
        free_cash=nav,
        restricted_short_collateral=0.0,
        gross_exposure=0.0,
        net_exposure=0.0,
        positions=(),
        turnover=turnover,
        transaction_cost=fees,
        financing_cost=financing,
    )


def _batch(api, strategy_id, navs, *, dates=None, assumptions=None):
    dates = (
        dates
        or [
            datetime(2025, 1, 1, tzinfo=UTC) + timedelta(days=offset)
            for offset in (0, 90, 181, 365)
        ][: len(navs)]
    )
    return api.PortfolioStrategyResultBatch(
        portfolio_id="portfolio-evaluation",
        strategy_id=strategy_id,
        currency="USD",
        results=tuple(
            _result(api, strategy_id, when, nav)
            for when, nav in zip(dates, navs, strict=True)
        ),
        assumptions=assumptions
        or {
            "initial_capital": navs[0],
            "commission_bps": 0.0,
            "slippage_bps": 0.0,
            "short_borrow_bps_per_session": 0.0,
            "short_distribution_bps_per_session": 0.0,
            "cash_return_bps_per_session": 0.0,
        },
    )


def _metric(metrics, name, *, cohort_id=None):
    return next(
        item.value
        for item in metrics.items
        if item.name == name and item.cohort_id == cohort_id
    )


@scenario(
    "../features/portfolio-evaluation.feature",
    "NAV metrics match independent daily calculations",
)
@pytest.mark.requirement("SP-056", "SP-057")
def test_portfolio_nav_metrics_match_independent_values():
    pass


@given(
    "a fixed portfolio NAV curve and annualization factor",
    target_fixture="evaluation_inputs",
)
def fixed_nav_curve():
    api = _api()
    navs = [1000.0, 1100.0, 1050.0, 1200.0]
    results = _batch(api, "dynamic", navs)
    return results, navs


@when("portfolio performance is evaluated", target_fixture="portfolio_metrics")
def evaluate_fixed_curve(evaluation_inputs):
    api = _api()
    results, _ = evaluation_inputs
    evaluator = api.PortfolioStrategyEvaluator(periods_per_year=252)
    return evaluator.evaluate(results)


@then("total return, CAGR, drawdown, volatility and Sharpe match independent values")
def verify_fixed_metrics(evaluation_inputs, portfolio_metrics):
    results, navs = evaluation_inputs
    returns = [navs[index] / navs[index - 1] - 1 for index in range(1, len(navs))]
    elapsed_days = (
        results.results[-1].decision_time - results.results[0].decision_time
    ).days
    expected_cagr = (navs[-1] / navs[0]) ** (365.25 / elapsed_days) - 1
    expected_mdd = min(
        navs[index] / max(navs[: index + 1]) - 1 for index in range(len(navs))
    )
    sample_deviation = stdev(returns)
    assert _metric(portfolio_metrics, "total_return") == pytest.approx(0.2)
    assert _metric(portfolio_metrics, "cagr") == pytest.approx(expected_cagr)
    assert _metric(portfolio_metrics, "mdd") == pytest.approx(expected_mdd)
    assert _metric(portfolio_metrics, "annualized_volatility") == pytest.approx(
        sample_deviation * sqrt(252)
    )
    assert _metric(portfolio_metrics, "sharpe") == pytest.approx(
        mean(returns) / sample_deviation * sqrt(252)
    )
    assert portfolio_metrics.schema_version == 2


@then("the declared currency is serialized with the portfolio metrics")
def verify_metrics_currency(portfolio_metrics):
    assert portfolio_metrics.currency == "USD"
    assert (
        import_module("selective_prediction.contracts").to_primitive(portfolio_metrics)[
            "currency"
        ]
        == "USD"
    )
    assert all(item.strategy_id == "dynamic" for item in portfolio_metrics.items)
    assert all(
        item.portfolio_id == "portfolio-evaluation" for item in portfolio_metrics.items
    )


@scenario(
    "../features/portfolio-evaluation.feature",
    "Benchmark comparison requires the same period and capital",
)
@pytest.mark.requirement("SP-058")
def test_benchmark_comparison_requires_matching_inputs():
    pass


@given(
    "strategy and Buy and Hold results on the same portfolio timeline",
    target_fixture="benchmark_inputs",
)
def matching_strategy_and_benchmark():
    api = _api()
    dates = [datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)]
    assumptions = {
        "initial_capital": 1000.0,
        "commission_bps": 5.0,
        "slippage_bps": 2.0,
        "short_borrow_bps_per_session": 0.0,
        "short_distribution_bps_per_session": 0.0,
        "cash_return_bps_per_session": 0.0,
    }
    strategy = _batch(
        api, "dynamic", [1000.0, 1100.0], dates=dates, assumptions=assumptions
    )
    baseline = _batch(
        api, "buy-and-hold", [1000.0, 1050.0], dates=dates, assumptions=assumptions
    )
    return strategy, baseline


@when("their total returns are compared", target_fixture="comparison_metrics")
def compare_strategy_and_benchmark(benchmark_inputs):
    api = _api()
    strategy, baseline = benchmark_inputs
    return api.PortfolioStrategyEvaluator(periods_per_year=252).evaluate(
        strategy, baseline=baseline
    )


@then("excess return is reported and mismatched timelines are rejected")
def verify_benchmark_comparison(benchmark_inputs, comparison_metrics):
    api = _api()
    strategy, baseline = benchmark_inputs
    assert _metric(
        comparison_metrics, "baseline_total_return", cohort_id="buy-and-hold"
    ) == pytest.approx(0.05)
    assert _metric(
        comparison_metrics, "excess_total_return", cohort_id="buy-and-hold"
    ) == pytest.approx(0.05)
    shifted = _batch(
        api,
        "buy-and-hold",
        [1000.0, 1050.0],
        dates=[
            baseline.results[0].decision_time,
            baseline.results[1].decision_time + timedelta(days=1),
        ],
        assumptions=baseline.assumptions,
    )
    with pytest.raises(api.ContractValidationError, match="timeline"):
        api.PortfolioStrategyEvaluator(periods_per_year=252).evaluate(
            strategy, baseline=shifted
        )


@pytest.mark.requirement("SP-057")
def test_constant_and_insufficient_return_samples_are_undefined():
    api = _api()
    evaluator = api.PortfolioStrategyEvaluator(periods_per_year=365)
    constant = _batch(
        api,
        "constant",
        [1000.0, 1010.0, 1020.1],
        dates=[
            datetime(2025, 1, 1, tzinfo=UTC),
            datetime(2025, 1, 2, tzinfo=UTC),
            datetime(2025, 1, 3, tzinfo=UTC),
        ],
    )
    metrics = evaluator.evaluate(constant)
    assert _metric(metrics, "annualized_volatility") == pytest.approx(0.0, abs=1e-12)
    assert _metric(metrics, "sharpe") is None
    short = _batch(
        api,
        "short-sample",
        [1000.0, 1100.0],
        dates=[datetime(2025, 1, 1, tzinfo=UTC), datetime(2025, 1, 2, tzinfo=UTC)],
    )
    short_metrics = evaluator.evaluate(short)
    assert _metric(short_metrics, "annualized_volatility") is None
    assert _metric(short_metrics, "sharpe") is None


@pytest.mark.requirement("SP-057")
def test_24_7_annualization_is_explicit_and_scales_sample_volatility():
    api = _api()
    results = _batch(api, "crypto-dynamic", [1000, 1020, 1000, 1040])
    equity_metrics = api.PortfolioStrategyEvaluator(periods_per_year=252).evaluate(
        results
    )
    crypto_metrics = api.PortfolioStrategyEvaluator(periods_per_year=365).evaluate(
        results
    )
    assert _metric(crypto_metrics, "annualized_volatility") == pytest.approx(
        _metric(equity_metrics, "annualized_volatility") * sqrt(365 / 252)
    )


@pytest.mark.requirement("SP-055", "SP-056")
def test_metrics_report_trade_cost_turnover_and_gross_net_exposure():
    api = _api()
    first = datetime(2025, 1, 1, tzinfo=UTC)
    second = datetime(2025, 1, 2, tzinfo=UTC)
    trade = api.PortfolioTradeResult(
        trade_id="trade-1",
        instrument="XYZ",
        action="open_long",
        executed_at=first,
        quantity=2.5,
        reference_price=10.0,
        execution_price=10.0,
        commission_amount=0.1,
        slippage_amount=0.1,
    )
    first_position = api.PortfolioPositionResult(
        position_id="position-1",
        instrument="XYZ",
        target_weight=0.25,
        actual_weight=0.25,
        quantity=2.5,
        mark_price=10.0,
        price_observed_at=first,
        price_available_at=first + timedelta(minutes=5),
        executed_trade=trade,
    )
    second_position = api.PortfolioPositionResult(
        position_id="position-1",
        instrument="XYZ",
        target_weight=0.25,
        actual_weight=0.25,
        quantity=2.5,
        mark_price=11.0,
        price_observed_at=second,
        price_available_at=second + timedelta(minutes=5),
    )
    results = api.PortfolioStrategyResultBatch(
        portfolio_id="portfolio-evaluation",
        strategy_id="dynamic",
        currency="USD",
        results=(
            api.PortfolioStrategyResult(
                result_id="result-1",
                decision_time=first,
                nav=100.0,
                free_cash=75.0,
                restricted_short_collateral=0.0,
                gross_exposure=0.25,
                net_exposure=0.25,
                positions=(first_position,),
                turnover=0.25,
                transaction_cost=0.2,
                financing_cost=0.05,
                cash_return=0.02,
            ),
            api.PortfolioStrategyResult(
                result_id="result-2",
                decision_time=second,
                nav=110.0,
                free_cash=82.5,
                restricted_short_collateral=0.0,
                gross_exposure=0.25,
                net_exposure=0.25,
                positions=(second_position,),
                turnover=0.1,
                transaction_cost=0.3,
                financing_cost=0.15,
                cash_return=0.04,
            ),
        ),
        assumptions={"initial_capital": 100.0},
    )

    metrics = api.PortfolioStrategyEvaluator(periods_per_year=252).evaluate(results)

    first_result = results.results[0]
    assert first_result.nav == pytest.approx(
        first_result.free_cash
        + first_result.restricted_short_collateral
        + sum(
            position.actual_weight * first_result.nav
            for position in first_result.positions
        )
    )
    assert first_result.positions[0].quantity == pytest.approx(2.5)
    assert first_result.positions[0].mark_price == pytest.approx(10.0)
    assert first_result.positions[0].price_observed_at == first
    assert first_result.positions[0].price_available_at == first + timedelta(minutes=5)
    assert first_result.positions[0].executed_trade == trade
    assert first_result.turnover == pytest.approx(0.25)
    assert first_result.transaction_cost == pytest.approx(0.2)
    assert first_result.financing_cost == pytest.approx(0.05)
    assert _metric(metrics, "trade_count") == 1
    assert _metric(metrics, "turnover") == pytest.approx(0.35)
    assert _metric(metrics, "total_transaction_cost") == pytest.approx(0.5)
    assert _metric(metrics, "total_financing_cost") == pytest.approx(0.2)
    assert _metric(metrics, "total_cash_return") == pytest.approx(0.06)
    assert _metric(metrics, "average_gross_exposure") == pytest.approx(0.25)
    assert _metric(metrics, "maximum_gross_exposure") == pytest.approx(0.25)
    assert _metric(metrics, "average_net_exposure") == pytest.approx(0.25)


@pytest.mark.requirement("SP-058")
def test_benchmark_cost_assumptions_must_match():
    api = _api()
    dates = [datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)]
    active_assumptions = {
        "initial_capital": 1000.0,
        "commission_bps": 5.0,
        "slippage_bps": 2.0,
        "short_borrow_bps_per_session": 0.0,
        "short_distribution_bps_per_session": 0.0,
        "cash_return_bps_per_session": 0.0,
    }
    baseline_assumptions = {**active_assumptions, "commission_bps": 0.0}
    active = _batch(
        api, "dynamic", [1000, 1100], dates=dates, assumptions=active_assumptions
    )
    baseline = _batch(
        api, "buy-and-hold", [1000, 1050], dates=dates, assumptions=baseline_assumptions
    )
    with pytest.raises(api.ContractValidationError, match="assumptions"):
        api.PortfolioStrategyEvaluator(periods_per_year=252).evaluate(
            active, baseline=baseline
        )
