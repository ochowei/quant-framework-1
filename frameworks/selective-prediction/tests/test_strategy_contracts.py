import importlib.util
from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when


def _strategy_module():
    spec = importlib.util.find_spec("selective_prediction.strategy")
    assert spec is not None, "strategy contracts are not implemented"
    import selective_prediction.strategy as api

    return api


@scenario(
    "../features/strategy-contracts.feature",
    "A strategy without prediction signals emits valid decisions",
)
@pytest.mark.requirement("SP-032", "SP-033")
def test_vard_strategy_without_prediction_signals():
    pass


def _market_data():
    from selective_prediction.contracts import MarketData, MarketObservation

    closes = (
        (date(2026, 1, 29), 100.0),
        (date(2026, 1, 30), 101.0),
        (date(2026, 2, 2), 102.0),
        (date(2026, 2, 27), 104.0),
        (date(2026, 3, 2), 103.0),
        (date(2026, 3, 31), 105.0),
    )
    return MarketData(
        instrument="XYZ",
        observations=tuple(
            MarketObservation(session_date=session, price=price)
            for session, price in closes
        ),
        source_id="test-source",
        dataset_id="test-dataset",
        snapshot_id="test-snapshot",
        member="prices/XYZ.csv",
        input_sha256="b" * 64,
        price_field="Close",
        frequency="daily",
    )


@given(
    "a verified daily market series without prediction signals",
    target_fixture="strategy_data",
)
def strategy_data():
    return _market_data()


@when("the seven existing VARD allocations run", target_fixture="strategy_results")
def run_strategy(strategy_data):
    api = _strategy_module()
    return api.VardAllocationStrategy().run(strategy_data)


@then("Buy and Hold, Static 60%, MA120 and A through D are represented")
def verify_strategy_allocations(strategy_results):
    strategies = {item.strategy_id for item in strategy_results.results}
    assert strategies == {
        "buy_and_hold",
        "static_60",
        "ma120",
        "vard_a",
        "vard_b",
        "vard_c",
        "vard_d",
    }
    assert all(item.realized_return is None for item in strategy_results.results)
    static = [
        item for item in strategy_results.results if item.strategy_id == "static_60"
    ]
    assert [item.turnover for item in static] == [0.4, 0.0]
    assert [item.transaction_cost for item in static] == [0.0004, 0.0]


@scenario(
    "../features/strategy-contracts.feature",
    "A future market outcome is joined only during strategy evaluation",
)
@pytest.mark.requirement("SP-032", "SP-033")
def test_strategy_evaluator_uses_separate_outcomes():
    pass


@given(
    "strategy decisions and separately matured monthly returns",
    target_fixture="strategy_inputs",
)
def strategy_inputs():
    api = _strategy_module()
    results = api.VardAllocationStrategy().run(_market_data())
    outcomes = api.StrategyOutcomeBatch(
        outcomes=tuple(
            api.StrategyOutcome(
                result_id=result.result_id,
                target_observed_start=result.decision_time,
                target_observed_end=result.target_end,
                realized_return=0.02,
                label_matured_at=result.target_end,
                outcome_available_at=None,
            )
            for result in results.results
        )
    )
    return results, outcomes


@when(
    "strategy evaluation computes portfolio metrics", target_fixture="strategy_metrics"
)
def evaluate_strategy(strategy_inputs):
    api = _strategy_module()
    results, outcomes = strategy_inputs
    return api.VardStrategyEvaluator().evaluate(results, outcomes)


@then("it applies monthly exposure and transaction cost semantics")
def verify_strategy_metrics(strategy_metrics):
    import pandas as pd
    from selective_prediction.vard_strategy import strategy_metrics as legacy_metrics

    by_strategy = {}
    for metric in strategy_metrics.items:
        by_strategy.setdefault(metric.method_id, {})[metric.name] = metric
    assert set(by_strategy) == {
        "buy_and_hold",
        "static_60",
        "ma120",
        "vard_a",
        "vard_b",
        "vard_c",
        "vard_d",
    }
    assert by_strategy["buy_and_hold"]["transaction_cost"].value == 0
    assert by_strategy["static_60"]["transaction_cost"].value == pytest.approx(0.0004)
    assert by_strategy["static_60"]["cagr"].value is not None
    legacy_rows = pd.DataFrame(
        [
            {
                "target_month": "2026-02",
                "actual": 0.02,
                "below_ma120": False,
                **{f"accepted_{variant}": False for variant in "ABCD"},
            },
            {
                "target_month": "2026-03",
                "actual": 0.02,
                "below_ma120": False,
                **{f"accepted_{variant}": False for variant in "ABCD"},
            },
        ]
    )
    legacy = legacy_metrics(legacy_rows).set_index("strategy")
    assert by_strategy["static_60"]["cagr"].value == pytest.approx(
        legacy.loc["Static 60%", "cagr"]
    )
    assert by_strategy["static_60"]["mdd"].value == pytest.approx(
        legacy.loc["Static 60%", "mdd"]
    )


@pytest.mark.requirement("SP-032")
def test_strategy_decisions_do_not_accept_or_depend_on_outcomes():
    from selective_prediction.strategy import VardAllocationStrategy

    market_data = _market_data()
    strategy = VardAllocationStrategy()
    first = strategy.run(market_data)
    second = strategy.run(market_data, predictions=None)
    assert first == second
    assert all(result.realized_return is None for result in first.results)
    assert all(result.actual_exposure is None for result in first.results)
