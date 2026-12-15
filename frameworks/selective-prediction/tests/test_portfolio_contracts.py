"""Acceptance and contract tests for SP-048 and SP-049."""

from __future__ import annotations

import importlib
import importlib.util
from datetime import date

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
    StrategyResult,
)
from selective_prediction.interfaces import PredictionRequest

FEATURE = "../features/portfolio-contracts.feature"


def _portfolio_contracts():
    spec = importlib.util.find_spec("selective_prediction.portfolio_contracts")
    assert spec is not None, "multi-asset portfolio contracts are not implemented"
    return importlib.import_module("selective_prediction.portfolio_contracts")


def _series(instrument: str, rows: tuple[tuple[date, float], ...]) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(
            MarketObservation(session_date=session, price=price)
            for session, price in rows
        ),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="synthetic-snap",
        member=f"assets/{instrument}.csv",
        input_sha256="a" * 64,
        price_field="Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="unadjusted_close",
    )


@pytest.mark.requirement("SP-048")
def test_stale_valuation_is_distinct_from_missing_execution_price():
    mod = _portfolio_contracts()
    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))
    close = _series("A", ((days[0], 100), (days[2], 110)))
    execution = _series("A", ((days[0], 100),))
    pmd = mod.PortfolioMarketData(
        "p", {"A": close}, days, "market", "UTC", "USD", {"A": execution}
    )
    window = mod.CommonEvaluationWindow(days[0], days[-1], {"A": date(2025, 1, 1)})
    result = mod.align_portfolio_sessions(pmd, window)
    missing = result[1].assets["A"]
    assert missing.status == "missing_data" and not missing.tradable
    assert missing.valuation_price == 100 and missing.valuation_stale is True
    assert missing.valuation_date == days[0] and missing.execution_price is None
    close_only = result[2].assets["A"]
    assert close_only.valuation_price == 110 and close_only.valuation_stale is False
    assert close_only.valuation_date == days[2] and not close_only.tradable


@pytest.mark.requirement("SP-048")
def test_confirmed_suspension_requires_source_and_differs_from_unknown_gap():
    mod = _portfolio_contracts()
    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6), date(2025, 1, 7))
    md = _series("A", ((days[0], 100), (days[3], 100)))
    with pytest.raises(ContractValidationError, match="source"):
        mod.PortfolioMarketData(
            "p",
            {"A": md},
            days,
            "market",
            "UTC",
            "USD",
            confirmed_suspensions={"A": (days[1],)},
        )
    pmd = mod.PortfolioMarketData(
        "p",
        {"A": md},
        days,
        "market",
        "UTC",
        "USD",
        confirmed_suspensions={"A": (days[1],)},
        suspension_source="exchange:notice-1",
    )
    window = mod.CommonEvaluationWindow(days[0], days[-1], {"A": date(2025, 1, 1)})
    states = mod.align_portfolio_sessions(pmd, window)
    assert states[1].assets["A"].status == "suspended"
    assert states[2].assets["A"].status == "missing_data"
    assert not states[1].assets["A"].tradable and not states[2].assets["A"].tradable


@pytest.mark.requirement("SP-027", "SP-048", "SP-051")
def test_known_late_observation_cannot_be_execution_or_valuation_price():
    from dataclasses import replace

    mod = _portfolio_contracts()
    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))
    md = _series("A", ((days[0], 100), (days[1], 200), (days[2], 110)))
    late = replace(md.observations[1], available_at=days[2])
    md = replace(md, observations=(md.observations[0], late, md.observations[2]))
    pmd = mod.PortfolioMarketData("late", {"A": md}, days, "market", "UTC", "USD")
    window = mod.CommonEvaluationWindow(days[0], days[-1], {"A": date(2025, 1, 1)})
    state = mod.align_portfolio_sessions(pmd, window)[1].assets["A"]
    assert state.tradable is False and state.execution_price is None
    assert state.valuation_price == 100 and state.valuation_stale is True
    assert state.valuation_date == days[0]


@pytest.mark.requirement("SP-027", "SP-048", "SP-051")
def test_late_execution_does_not_block_fresh_close_and_prior_seed_is_causal():
    from dataclasses import replace

    mod = _portfolio_contracts()
    days = (date(2025, 1, 2), date(2025, 1, 3), date(2025, 1, 6))
    md = _series("A", ((days[0], 100), (days[1], 105), (days[2], 110)))
    late_prior = replace(md.observations[0], available_at=days[2])
    close = replace(md, observations=(late_prior, *md.observations[1:]))
    execs = replace(
        md,
        observations=(
            md.observations[0],
            replace(md.observations[1], available_at=days[2]),
            md.observations[2],
        ),
    )
    pmd = mod.PortfolioMarketData(
        "late-exec", {"A": close}, days, "market", "UTC", "USD", {"A": execs}
    )
    window = mod.CommonEvaluationWindow(days[1], days[-1], {"A": date(2025, 1, 2)})
    state = mod.align_portfolio_sessions(pmd, window)[0].assets["A"]
    assert state.tradable is False and state.execution_price is None
    assert state.valuation_price == 105 and state.valuation_stale is False
    missing = replace(close, observations=(late_prior, md.observations[2]))
    pmd_missing = replace(pmd, assets={"A": missing})
    state_missing = mod.align_portfolio_sessions(pmd_missing, window)[0].assets["A"]
    assert (
        state_missing.valuation_price is None and state_missing.valuation_date is None
    )


@scenario(
    FEATURE,
    "Multi-asset alignment distinguishes missing sessions and ignores future perturbations",
)
@pytest.mark.requirement("SP-048")
def test_multi_asset_alignment_and_causality():
    pass


@given(
    "two verified instruments with unequal history lengths and one missing session",
    target_fixture="unequal_assets",
)
def unequal_assets():
    asset_a = _series(
        "AAA",
        (
            (date(2025, 1, 2), 100.0),
            (date(2025, 1, 3), 101.0),
            (date(2025, 1, 6), 102.0),
            (date(2025, 1, 7), 104.0),
            (date(2025, 1, 8), 106.0),
        ),
    )
    # BBB starts later AND is missing 2025-01-07 (holiday / non-tradable session)
    asset_b = _series(
        "BBB",
        (
            (date(2025, 1, 3), 50.0),
            (date(2025, 1, 6), 51.0),
            (date(2025, 1, 8), 55.0),
        ),
    )
    asset_a_perturbed = _series(
        "AAA",
        (
            (date(2025, 1, 2), 100.0),
            (date(2025, 1, 3), 101.0),
            (date(2025, 1, 6), 102.0),
            (date(2025, 1, 7), 104.0),
            (date(2025, 1, 8), 999.0),
        ),
    )
    return asset_a, asset_b, asset_a_perturbed


@when(
    "the multi-asset series are aligned over a predeclared common evaluation window",
    target_fixture="aligned_result",
)
def align_assets(unequal_assets):
    api = _portfolio_contracts()
    asset_a, asset_b, asset_a_perturbed = unequal_assets
    calendar = (
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
    )
    window = api.CommonEvaluationWindow(
        start=date(2025, 1, 6),
        end=date(2025, 1, 8),
        training_cutoffs={"AAA": date(2025, 1, 3), "BBB": date(2025, 1, 3)},
    )
    pmd = api.PortfolioMarketData(
        portfolio_id="demo-port",
        assets={"AAA": asset_a, "BBB": asset_b},
        calendar=calendar,
        calendar_id="synthetic-union",
        timezone="UTC",
        currency="USD",
    )
    pmd_perturbed = api.PortfolioMarketData(
        portfolio_id="demo-port",
        assets={"AAA": asset_a_perturbed, "BBB": asset_b},
        calendar=calendar,
        calendar_id="synthetic-union",
        timezone="UTC",
        currency="USD",
    )
    return (
        api.align_portfolio_sessions(pmd, window),
        api.align_portfolio_sessions(pmd_perturbed, window),
    )


@then(
    "the missing session is marked non-tradable rather than backfilled from future observations"
)
def verify_missing_session_status(aligned_result):
    aligned, _ = aligned_result
    jan7 = aligned[1]
    assert jan7.session_date == date(2025, 1, 7)
    assert jan7.assets["AAA"].tradable is True
    assert jan7.assets["AAA"].status == "observed"
    assert jan7.assets["BBB"].tradable is False
    assert jan7.assets["BBB"].status == "missing_data"
    assert jan7.assets["BBB"].observation is None
    assert (
        jan7.assets["BBB"].valuation_price == 51.0
    )  # prior carry only, never future 55.0


@then("perturbing prices after a decision date leaves earlier aligned states unchanged")
def verify_alignment_causality(aligned_result):
    aligned, perturbed = aligned_result
    assert aligned[:2] == perturbed[:2]


@scenario(
    FEATURE,
    "Multi-asset portfolio state expresses signed long-short exposure while V1 StrategyResult stays bounded",
)
@pytest.mark.requirement("SP-049")
def test_signed_portfolio_state_and_v1_preservation():
    pass


@given(
    "a multi-asset portfolio snapshot with long and short positions within gross exposure limits",
    target_fixture="snapshot_inputs",
)
def snapshot_inputs():
    return {
        "portfolio_id": "ls-port",
        "strategy_id": "ls-strat",
        "session_date": date(2025, 1, 6),
    }


@when(
    "the portfolio snapshot and a single-instrument V1 StrategyResult are validated",
    target_fixture="validated_states",
)
def validate_states(snapshot_inputs):
    api = _portfolio_contracts()
    pos_long = api.PositionState(
        instrument="AAA",
        quantity=6.0,
        market_price=100.0,
        target_weight=0.6,
        actual_weight=0.6,
        entry_price=100.0,
        entry_date=date(2025, 1, 6),
        holding_sessions=1,
    )
    pos_short = api.PositionState(
        instrument="BBB",
        quantity=-4.0,
        market_price=100.0,
        target_weight=-0.4,
        actual_weight=-0.4,
        entry_price=100.0,
        entry_date=date(2025, 1, 6),
        holding_sessions=1,
    )
    snap = api.PortfolioSnapshot(
        snapshot_id="ls-port:2025-01-06",
        portfolio_id=snapshot_inputs["portfolio_id"],
        strategy_id=snapshot_inputs["strategy_id"],
        session_date=snapshot_inputs["session_date"],
        cash=800.0,
        collateral_reserved=400.0,
        positions={"AAA": pos_long, "BBB": pos_short},
        gross_exposure=1.0,
        net_exposure=0.2,
        total_equity=1000.0,
        turnover=1.0,
        transaction_cost=0.0,
        currency="USD",
        max_gross_exposure=1.0,
    )
    with pytest.raises(ContractValidationError, match="between zero and one") as v1_err:
        StrategyResult(
            result_id="v1-bad",
            strategy_id="legacy",
            instrument="AAA",
            decision_time=date(2025, 1, 6),
            target_end=date(2025, 1, 7),
            target_exposure=-0.4,
            turnover=0.4,
            transaction_cost=0.0,
        )
    return snap, v1_err.value


@then(
    "the portfolio snapshot accepts signed weights and computes gross and net exposure"
)
def verify_signed_snapshot(validated_states):
    snap, _ = validated_states
    assert snap.positions["BBB"].actual_weight == -0.4
    assert snap.gross_exposure == pytest.approx(1.0)
    assert snap.net_exposure == pytest.approx(0.2)


@then("single-instrument V1 StrategyResult still rejects negative exposure")
def verify_v1_unchanged(validated_states):
    _, v1_err = validated_states
    assert isinstance(v1_err, ContractValidationError)


@pytest.mark.requirement("SP-048")
def test_common_window_cutoffs_and_signal_alignment_edge_cases():
    api = _portfolio_contracts()

    # Reject training cutoff >= start (lookahead)
    with pytest.raises(ContractValidationError, match="training_cutoff"):
        api.CommonEvaluationWindow(
            start=date(2025, 1, 6),
            end=date(2025, 1, 8),
            training_cutoffs={"AAA": date(2025, 1, 6)},
        )

    # Reject validation cutoff >= start or < training_cutoff
    with pytest.raises(ContractValidationError, match="validation_cutoff"):
        api.CommonEvaluationWindow(
            start=date(2025, 1, 6),
            end=date(2025, 1, 8),
            training_cutoffs={"AAA": date(2025, 1, 2)},
            validation_cutoffs={"AAA": date(2025, 1, 6)},
        )

    # Duplicate signals for same instrument/session rejected
    asset = _series("AAA", ((date(2025, 1, 6), 100.0), (date(2025, 1, 7), 102.0)))
    p1 = Prediction(
        prediction_id="p1",
        instrument="AAA",
        method_id="m",
        variant_id="v",
        decision_time=date(2025, 1, 6),
        information_cutoff=date(2025, 1, 6),
        training_cutoff=date(2025, 1, 3),
        target_start=date(2025, 1, 6),
        target_end=date(2025, 1, 7),
        prediction_type="direction",
        prediction_value=1,
        reliability=ReliabilityEstimate("s", 0.9, "score"),
    )
    p2 = Prediction(
        prediction_id="p2",
        instrument="AAA",
        method_id="m",
        variant_id="v",
        decision_time=date(2025, 1, 6),
        information_cutoff=date(2025, 1, 6),
        training_cutoff=date(2025, 1, 3),
        target_start=date(2025, 1, 6),
        target_end=date(2025, 1, 7),
        prediction_type="direction",
        prediction_value=-1,
        reliability=ReliabilityEstimate("s", 0.8, "score"),
    )
    dup_batch = PredictionBatch(
        (p1, p2),
        (
            Selection("p1", SelectionStatus.ACCEPTED, "ok"),
            Selection("p2", SelectionStatus.ACCEPTED, "ok"),
        ),
    )
    pmd = api.PortfolioMarketData(
        portfolio_id="dup-port",
        assets={"AAA": asset},
        calendar=(date(2025, 1, 6), date(2025, 1, 7)),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    win = api.CommonEvaluationWindow(
        start=date(2025, 1, 6),
        end=date(2025, 1, 7),
        training_cutoffs={"AAA": date(2025, 1, 3)},
    )
    with pytest.raises(ContractValidationError, match="duplicate"):
        api.align_portfolio_sessions(pmd, win, predictions={"AAA": dup_batch})

    # Stale / expired signal policy: with max_signal_age_days=0, Jan 6 signal does NOT carry to Jan 7
    single_batch = PredictionBatch(
        (p1,), (Selection("p1", SelectionStatus.ACCEPTED, "ok"),)
    )
    aligned = api.align_portfolio_sessions(
        pmd,
        win,
        predictions={"AAA": single_batch},
        max_signal_age_days=0,
    )
    assert aligned[0].assets["AAA"].signal_status == "accepted"
    assert aligned[1].assets["AAA"].signal_status == "missing_prediction"
    assert aligned[0].assets["AAA"].observation.available_at is None


@pytest.mark.requirement("SP-049")
def test_portfolio_exposure_rejection_and_prediction_collection():
    api = _portfolio_contracts()

    # Reject exceeded gross exposure
    with pytest.raises(ContractValidationError, match="gross_exposure"):
        api.PortfolioSnapshot(
            snapshot_id="s-bad",
            portfolio_id="p",
            strategy_id="st",
            session_date=date(2025, 1, 6),
            cash=0.0,
            collateral_reserved=0.0,
            positions={},
            gross_exposure=1.2,
            net_exposure=1.2,
            total_equity=1000.0,
            turnover=0.0,
            transaction_cost=0.0,
            currency="USD",
            max_gross_exposure=1.0,
        )

    # Multi-asset prediction collection preserves provenance and isolation
    class _FixedMethod:
        def run(self, request: PredictionRequest) -> PredictionBatch:
            obs = request.market_data.observations[0]
            pid = f"m:{request.instrument}:{obs.session_date}"
            return PredictionBatch(
                (
                    Prediction(
                        prediction_id=pid,
                        instrument=request.instrument,
                        method_id="fixed_dir",
                        variant_id="v1",
                        decision_time=obs.session_date,
                        information_cutoff=obs.session_date,
                        training_cutoff=date(2025, 1, 3),
                        target_start=obs.session_date,
                        target_end=None,
                        prediction_type="direction",
                        prediction_value=1,
                        model_version="fixed-1.0",
                    ),
                ),
                (Selection(pid, SelectionStatus.ACCEPTED, "ok"),),
            )

    pmd = api.PortfolioMarketData(
        portfolio_id="collect-port",
        assets={
            "AAA": _series("AAA", ((date(2025, 1, 6), 100.0),)),
            "BBB": _series("BBB", ((date(2025, 1, 6), 50.0),)),
        },
        calendar=(date(2025, 1, 6),),
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
    )
    collected = api.collect_portfolio_predictions(pmd, method=_FixedMethod())
    assert set(collected) == {"AAA", "BBB"}
    assert collected["AAA"].predictions[0].model_version == "fixed-1.0"
    assert collected["BBB"].predictions[0].instrument == "BBB"
