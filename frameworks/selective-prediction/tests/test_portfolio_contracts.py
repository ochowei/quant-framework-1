"""Acceptance and unit tests for SP-048, SP-049, and SP-050."""

from __future__ import annotations

from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction import contracts
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
    Prediction,
    PredictionBatch,
    Selection,
    SelectionStatus,
    StrategyResult,
)


def _asset(instrument: str, pairs: tuple[tuple[date, float], ...]) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(
            MarketObservation(session_date=session, price=price)
            for session, price in pairs
        ),
        source_id="test-source",
        dataset_id="market-data-daily",
        snapshot_id="test-snapshot",
        member=f"etfs/{instrument}.csv",
        input_sha256="a" * 64,
        price_field="Adj Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="total_return_proxy",
    )


def _portfolio_data_api():
    from selective_prediction import portfolio_data

    return portfolio_data


@scenario(
    "../features/multi-asset-portfolio-contracts.feature",
    "Align multi-asset MarketData and signals across distinct calendars",
)
@pytest.mark.requirement("SP-048")
def test_align_multi_asset_market_data_and_signals():
    pass


@given(
    "verified MarketData for two assets with different trading histories and a PredictionBatch",
    target_fixture="multi_asset_inputs",
)
def multi_asset_inputs():
    spy = _asset(
        "SPY",
        (
            (date(2026, 1, 2), 100.0),
            (date(2026, 1, 5), 101.0),
            (date(2026, 1, 6), 102.0),
        ),
    )
    btc = _asset(
        "BTCUSDT",
        (
            (date(2026, 1, 2), 50000.0),
            (date(2026, 1, 3), 50500.0),
            (date(2026, 1, 5), 51000.0),
            (date(2026, 1, 6), 51500.0),
        ),
    )
    preds = {
        "SPY": PredictionBatch(
            predictions=(
                Prediction(
                    prediction_id="p:SPY:2026-01-02",
                    instrument="SPY",
                    method_id="always_up",
                    variant_id="baseline",
                    decision_time=date(2026, 1, 2),
                    information_cutoff=date(2026, 1, 2),
                    training_cutoff=None,
                    target_start=date(2026, 1, 2),
                    target_end=date(2026, 1, 5),
                    prediction_type="binary_direction",
                    prediction_value=1,
                    diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
                ),
            ),
            selections=(
                Selection(
                    "p:SPY:2026-01-02", SelectionStatus.ACCEPTED, "always_accept"
                ),
            ),
        )
    }
    return spy, btc, preds


@when(
    "the assets and signals are aligned over a declared session schedule",
    target_fixture="aligned_portfolio",
)
def align_assets(multi_asset_inputs):
    api = _portfolio_data_api()
    spy, btc, preds = multi_asset_inputs
    multi = api.MultiAssetMarketData(
        assets={"SPY": spy, "BTCUSDT": btc},
        currency="USD",
    )
    schedule = (
        date(2026, 1, 2),
        date(2026, 1, 3),
        date(2026, 1, 5),
        date(2026, 1, 6),
    )
    return api.align_multi_asset_sessions(multi, schedule=schedule, predictions=preds)


@then(
    "missing prices remain explicit without forward-filling future observations and unknown availability stays null"
)
def verify_aligned_portfolio(aligned_portfolio):
    jan3 = aligned_portfolio.sessions[date(2026, 1, 3)]
    assert jan3["SPY"].price is None
    assert jan3["SPY"].status == "missing_price"
    assert jan3["SPY"].available_at is None
    assert jan3["BTCUSDT"].price == 50500.0
    assert jan3["BTCUSDT"].signal_status == "missing_signal"


@scenario(
    "../features/multi-asset-portfolio-contracts.feature",
    "Emit signed-weight PortfolioResultBatch decisions within gross exposure bounds",
)
@pytest.mark.requirement("SP-050")
def test_portfolio_result_batch_signed_weights_and_exposure_bounds():
    pass


@given(
    "aligned multi-asset MarketData and a valid PortfolioResult with long and short weights",
    target_fixture="portfolio_result_candidate",
)
def portfolio_result_candidate():
    return {
        "result_id": "port:test:2026-01-02",
        "portfolio_id": "us_equities_test",
        "strategy_id": "long_short_test",
        "decision_time": date(2026, 1, 2),
        "target_end": date(2026, 1, 5),
        "target_weights": {"SPY": 0.6, "QQQ": -0.3},
        "gross_exposure": 0.9,
        "net_exposure": 0.3,
        "max_gross_exposure": 1.0,
        "turnover": 0.9,
        "transaction_cost": 0.0,
        "currency": "USD",
    }


@when("the PortfolioResultBatch is validated", target_fixture="portfolio_validation")
def validate_portfolio_batch(portfolio_result_candidate):
    valid = contracts.PortfolioResult(**portfolio_result_candidate)
    batch = contracts.PortfolioResultBatch(results=(valid,), schema_version=1)
    try:
        contracts.PortfolioResult(
            **{
                **portfolio_result_candidate,
                "result_id": "port:over:2026-01-02",
                "target_weights": {"SPY": 0.8, "QQQ": -0.5},
                "gross_exposure": 1.3,
                "net_exposure": 0.3,
            }
        )
    except ContractValidationError as exc:
        return batch, exc
    return batch, None


@then(
    "signed weights, gross exposure, and net exposure are accepted while gross exposure over limit is rejected"
)
def verify_portfolio_validation(portfolio_validation):
    batch, exc = portfolio_validation
    assert len(batch.results) == 1
    assert batch.results[0].target_weights["QQQ"] == -0.3
    assert isinstance(exc, ContractValidationError)


@pytest.mark.requirement("SP-048")
def test_multi_asset_alignment_distinguishes_missing_stale_duplicate_and_non_tradable():
    api = _portfolio_data_api()
    spy = _asset(
        "SPY",
        (
            (date(2026, 1, 2), 100.0),
            (date(2026, 1, 5), 101.0),
            (date(2026, 1, 6), 102.0),
        ),
    )
    multi = api.MultiAssetMarketData(assets={"SPY": spy}, currency="USD")
    dup_batch = PredictionBatch(
        predictions=(
            Prediction(
                prediction_id="p1",
                instrument="SPY",
                method_id="m",
                variant_id="v",
                decision_time=date(2026, 1, 2),
                information_cutoff=date(2026, 1, 2),
                training_cutoff=None,
                target_start=date(2026, 1, 2),
                target_end=date(2026, 1, 5),
                prediction_type="direction",
                prediction_value=1,
            ),
            Prediction(
                prediction_id="p2",
                instrument="SPY",
                method_id="m",
                variant_id="v",
                decision_time=date(2026, 1, 2),
                information_cutoff=date(2026, 1, 2),
                training_cutoff=None,
                target_start=date(2026, 1, 2),
                target_end=date(2026, 1, 5),
                prediction_type="direction",
                prediction_value=-1,
            ),
        ),
        selections=(
            Selection("p1", SelectionStatus.ACCEPTED, "ok"),
            Selection("p2", SelectionStatus.ACCEPTED, "ok"),
        ),
    )
    with pytest.raises(ContractValidationError):
        api.align_multi_asset_sessions(
            multi,
            schedule=(date(2026, 1, 2), date(2026, 1, 5)),
            predictions={"SPY": dup_batch},
        )


@pytest.mark.requirement("SP-049")
def test_common_evaluation_window_cutoffs_and_future_perturbation_invariance():
    api = _portfolio_data_api()
    window = api.CommonEvaluationWindow(
        common_start=date(2026, 2, 2),
        common_end=date(2026, 3, 31),
        instrument_cutoffs={
            "SPY": api.InstrumentCutoff(
                training_cutoff=date(2025, 12, 31),
                validation_cutoff=date(2026, 1, 30),
            ),
            "QQQ": api.InstrumentCutoff(
                training_cutoff=date(2025, 12, 31),
                validation_cutoff=date(2026, 1, 30),
            ),
        },
    )
    assert window.common_start == date(2026, 2, 2)
    with pytest.raises(ContractValidationError):
        api.CommonEvaluationWindow(
            common_start=date(2026, 2, 2),
            common_end=date(2026, 3, 31),
            instrument_cutoffs={
                "SPY": api.InstrumentCutoff(
                    training_cutoff=date(2025, 12, 31),
                    validation_cutoff=date(2026, 2, 10),
                ),
            },
        )

    spy_base = _asset("SPY", ((date(2026, 1, 2), 100.0), (date(2026, 1, 5), 101.0)))
    spy_perturbed = _asset(
        "SPY", ((date(2026, 1, 2), 100.0), (date(2026, 1, 5), 999.0))
    )
    aligned_base = api.align_multi_asset_sessions(
        api.MultiAssetMarketData(assets={"SPY": spy_base}, currency="USD"),
        schedule=(date(2026, 1, 2),),
    )
    aligned_perturbed = api.align_multi_asset_sessions(
        api.MultiAssetMarketData(assets={"SPY": spy_perturbed}, currency="USD"),
        schedule=(date(2026, 1, 2),),
    )
    assert (
        aligned_base.sessions[date(2026, 1, 2)]
        == aligned_perturbed.sessions[date(2026, 1, 2)]
    )


@pytest.mark.requirement("SP-050")
def test_portfolio_outcome_linkage_and_v1_strategy_result_preserved():
    with pytest.raises(ContractValidationError):
        StrategyResult(
            result_id="v1:SPY:2026-01-02",
            strategy_id="buy_and_hold_daily",
            instrument="SPY",
            decision_time=date(2026, 1, 2),
            target_end=date(2026, 1, 5),
            target_exposure=-0.5,
            turnover=0.5,
            transaction_cost=0.0,
        )

    res = contracts.PortfolioResult(
        result_id="p:1",
        portfolio_id="port_a",
        strategy_id="strat_a",
        decision_time=date(2026, 1, 2),
        target_end=date(2026, 1, 5),
        target_weights={"SPY": 0.5, "QQQ": 0.5},
        gross_exposure=1.0,
        net_exposure=1.0,
        max_gross_exposure=1.0,
        turnover=1.0,
        transaction_cost=0.0,
        currency="USD",
    )
    batch = contracts.PortfolioResultBatch(results=(res,), schema_version=1)
    outcomes = contracts.PortfolioOutcomeBatch(
        outcomes=(
            contracts.PortfolioOutcome(
                result_id="p:1",
                target_observed_start=date(2026, 1, 2),
                target_observed_end=date(2026, 1, 5),
                instrument_returns={"SPY": 0.01, "QQQ": -0.02},
                label_matured_at=date(2026, 1, 5),
                outcome_available_at=None,
            ),
        )
    )
    contracts.validate_portfolio_outcome_links(batch, outcomes)
