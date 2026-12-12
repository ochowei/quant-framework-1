from datetime import UTC, date, datetime, timedelta, timezone
from importlib import import_module

import pytest
from pytest_bdd import given, scenario, then, when


@scenario(
    "../features/portfolio-data.feature",
    "Different calendars use the exact common out-of-sample intersection",
)
@pytest.mark.requirement("SP-048")
def test_portfolio_uses_exact_common_period():
    pass


@scenario(
    "../features/portfolio-data.feature",
    "A known closure uses only the latest price already available",
)
@pytest.mark.requirement("SP-049")
def test_known_closure_uses_prior_available_price():
    pass


@scenario(
    "../features/portfolio-data.feature",
    "Missing or unavailable prices are never forward-filled from the future",
)
@pytest.mark.requirement("SP-049")
def test_missing_or_unavailable_prices_fail():
    pass


@scenario(
    "../features/portfolio-data.feature",
    "Later observations do not alter an earlier as-of alignment",
)
@pytest.mark.requirement("SP-049")
def test_later_observation_does_not_change_earlier_alignment():
    pass


@scenario(
    "../features/portfolio-data.feature",
    "Portfolio results preserve signed weights and reconcile NAV",
)
@pytest.mark.requirement("SP-050")
def test_portfolio_result_reconciles_signed_positions_and_nav():
    pass


def _contracts():
    api = import_module("selective_prediction.contracts")
    for name in (
        "PortfolioMarketMember",
        "PortfolioMarketData",
        "PortfolioPositionResult",
        "PortfolioStrategyResult",
        "PortfolioStrategyResultBatch",
    ):
        assert hasattr(api, name), f"{name} contract is not implemented"
    return api


def _close(day: int) -> datetime:
    return datetime(2026, 1, day, 16, tzinfo=UTC)


def _market(
    instrument, prices, *, price_unit="USD", availability_delta=timedelta(minutes=5)
):
    api = import_module("selective_prediction.contracts")
    observations = tuple(
        api.MarketObservation(
            session_date=observed_at.date(),
            price=price,
            observed_at=observed_at,
            available_at=(
                None
                if available_at is None
                else available_at
                if isinstance(available_at, date)
                and not isinstance(available_at, datetime)
                else observed_at + availability_delta
                if available_at is True
                else available_at
            ),
        )
        for observed_at, price, available_at in prices
    )
    return api.MarketData(
        instrument=instrument,
        observations=observations,
        source_id="portfolio-test-source",
        dataset_id="portfolio-test-dataset",
        snapshot_id="portfolio-test-snapshot",
        member=f"prices/{instrument}.csv",
        input_sha256=("a" if instrument == "AAA" else "b") * 64,
        price_field="Close",
        frequency="daily",
        price_unit=price_unit,
    )


def _member(
    api,
    instrument,
    market_data,
    *,
    oos_start,
    oos_end,
    expected_closes,
    calendar_id,
):
    return api.PortfolioMarketMember(
        market_data=market_data,
        oos_start=oos_start,
        oos_end=oos_end,
        training_cutoff=datetime(2025, 12, 1, 0, tzinfo=UTC),
        validation_cutoff=datetime(2025, 12, 15, 0, tzinfo=UTC),
        calendar_id=calendar_id,
        calendar_version="2026.1",
        expected_session_closes=tuple(expected_closes),
    )


def _portfolio(*, second_member_prices=None, second_expected=None, second_unit="USD"):
    api = _contracts()
    a_closes = tuple(_close(day) for day in range(1, 6))
    b_closes = (_close(2), _close(4))
    a_market = _market(
        "AAA", tuple((close, 100.0 + i, True) for i, close in enumerate(a_closes))
    )
    b_prices = second_member_prices or tuple(
        (close, 200.0 + i, True) for i, close in enumerate(b_closes)
    )
    b_market = _market("BBB", b_prices, price_unit=second_unit)
    a = _member(
        api,
        "AAA",
        a_market,
        oos_start=_close(1),
        oos_end=_close(5),
        expected_closes=a_closes[1:-1],
        calendar_id="EXCHANGE-A",
    )
    b_start = _close(2).astimezone(timezone(timedelta(hours=-5)))
    b_end = _close(4).astimezone(timezone(timedelta(hours=-5)))
    b = _member(
        api,
        "BBB",
        b_market,
        oos_start=b_start,
        oos_end=b_end,
        expected_closes=second_expected or b_closes,
        calendar_id="EXCHANGE-B",
    )
    return api.PortfolioMarketData(
        portfolio_id="portfolio-1",
        members=(a, b),
        common_oos_start=_close(2),
        common_oos_end=_close(4),
    )


@given(
    "portfolio members with distinct instruments, calendars and OOS intervals",
    target_fixture="portfolio_members",
)
def portfolio_members_with_distinct_calendars():
    _contracts()
    return _portfolio()


@when(
    "their portfolio market data is constructed", target_fixture="constructed_portfolio"
)
def constructed_portfolio(portfolio_members):
    return portfolio_members


@then("the common period is the exact UTC intersection and all member units agree")
def exact_common_period_and_currency(constructed_portfolio):
    assert constructed_portfolio.common_oos_start == _close(2)
    assert constructed_portfolio.common_oos_end == _close(4)
    assert constructed_portfolio.members[1].oos_start == _close(2)
    assert constructed_portfolio.members[0].market_data.price_unit == "USD"


@given(
    "member observations with aware observation and availability timestamps",
    target_fixture="member_observations",
)
def member_observations_with_known_closure():
    return _portfolio()


@when(
    "portfolio prices are aligned at a decision instant during a known closure",
    target_fixture="aligned_price",
)
def aligned_price_during_closure(member_observations):
    return member_observations.align_price("BBB", datetime(2026, 1, 3, 12, tzinfo=UTC))


@then("the last available price and its original timestamps are retained")
def closure_alignment_preserves_source_times(aligned_price):
    assert aligned_price.price == 200.0
    assert aligned_price.observed_at == _close(2)
    assert aligned_price.available_at == _close(2) + timedelta(minutes=5)


@given(
    "a missing expected session or a price with unknown or future availability",
    target_fixture="missing_session_input",
)
def missing_session_or_unavailable_price():
    api = _contracts()
    closes = (_close(2), _close(3), _close(4))
    market = _market(
        "BBB",
        ((_close(2), 200.0, None), (_close(4), 204.0, True)),
    )
    member = _member(
        api,
        "BBB",
        market,
        oos_start=_close(2),
        oos_end=_close(4),
        expected_closes=closes,
        calendar_id="EXCHANGE-B",
    )
    return api, member


@when(
    "portfolio market data is constructed or aligned",
    target_fixture="invalid_portfolio_construction",
)
def invalid_missing_or_unavailable_price(missing_session_input):
    api, member = missing_session_input
    with pytest.raises(api.ContractValidationError):
        return api.PortfolioMarketData(
            portfolio_id="portfolio-1",
            members=(member, _portfolio().members[0]),
            common_oos_start=_close(2),
            common_oos_end=_close(4),
        )


@then("validation fails without filling the price from a later observation")
def missing_or_unavailable_failure(invalid_portfolio_construction):
    assert invalid_portfolio_construction is None


@given(
    "portfolio observations with explicit availability timestamps",
    target_fixture="portfolio_observations",
)
def portfolio_with_explicit_availability():
    return _portfolio()


@when(
    "an observation after the decision instant is changed",
    target_fixture="alignment_comparison",
)
def earlier_alignment_and_perturbed_alignment(portfolio_observations):
    original = portfolio_observations
    decision_time = datetime(2026, 1, 3, 12, tzinfo=UTC)
    before = original.align_price("BBB", decision_time)
    changed = _portfolio(
        second_member_prices=((_close(2), 200.0, True), (_close(4), 9999.0, True))
    )
    return before, changed.align_price("BBB", decision_time)


@then("the earlier aligned price and source timestamps remain identical")
def earlier_alignment_unchanged(alignment_comparison):
    before, after = alignment_comparison
    assert before == after


@given(
    "signed positions with fully reserved short collateral",
    target_fixture="signed_positions",
)
def signed_positions_and_full_short_collateral():
    api = _contracts()
    return api, _signed_portfolio_result(api)


def _signed_portfolio_result(api):
    positions = (
        api.PortfolioPositionResult(
            position_id="long-AAA",
            instrument="AAA",
            target_weight=0.45,
            actual_weight=0.40,
        ),
        api.PortfolioPositionResult(
            position_id="short-BBB",
            instrument="BBB",
            target_weight=-0.15,
            actual_weight=-0.15,
        ),
    )
    result = api.PortfolioStrategyResult(
        result_id="portfolio-1:2026-01-02T16:00:00Z",
        decision_time=_close(2),
        nav=1000.0,
        free_cash=600.0,
        restricted_short_collateral=150.0,
        gross_exposure=0.55,
        net_exposure=0.25,
        positions=positions,
    )
    return result


@when(
    "a version one portfolio strategy result is validated",
    target_fixture="valid_portfolio_result",
)
def valid_portfolio_result(signed_positions):
    api, result = signed_positions
    return api.PortfolioStrategyResultBatch(
        portfolio_id="portfolio-1",
        strategy_id="test-strategy",
        currency="USD",
        max_gross_exposure=0.70,
        results=(result,),
    )


@then("gross and net exposure and NAV reconcile within the declared tolerance")
def portfolio_result_reconciles(valid_portfolio_result):
    batch = valid_portfolio_result
    result = batch.results[0]
    assert batch.schema_version == 1
    assert result.gross_exposure == pytest.approx(0.55)
    assert result.net_exposure == pytest.approx(0.25)
    assert sum(p.actual_weight for p in result.positions) == pytest.approx(0.25)
    assert any(p.actual_weight < 0 for p in result.positions)


@pytest.mark.requirement("SP-048")
def test_portfolio_requires_nonempty_intersection_and_known_shared_price_unit():
    api = _contracts()
    with pytest.raises(api.ContractValidationError):
        _portfolio(second_unit="EUR")


@pytest.mark.requirement("SP-048")
def test_portfolio_rejects_expected_session_missing_from_market_data():
    api = _contracts()
    with pytest.raises(api.ContractValidationError):
        _portfolio(second_expected=(_close(2), _close(3), _close(4)))


@pytest.mark.requirement("SP-049")
@pytest.mark.parametrize("unavailable_at", [None, date(2026, 1, 2)])
def test_alignment_rejects_unknown_or_date_only_price_availability(unavailable_at):
    api = _contracts()
    market = _market(
        "BBB",
        ((_close(2), 200.0, unavailable_at), (_close(4), 204.0, True)),
    )
    member = _member(
        api,
        "BBB",
        market,
        oos_start=_close(2),
        oos_end=_close(4),
        expected_closes=(_close(2), _close(4)),
        calendar_id="EXCHANGE-B",
    )
    portfolio = api.PortfolioMarketData(
        portfolio_id="portfolio-1",
        members=(member, _portfolio().members[0]),
        common_oos_start=_close(2),
        common_oos_end=_close(4),
    )
    with pytest.raises(api.ContractValidationError):
        portfolio.align_price("BBB", datetime(2026, 1, 3, 12, tzinfo=UTC))


@pytest.mark.requirement("SP-049")
def test_alignment_uses_prior_price_when_next_price_is_not_yet_available():
    api = _contracts()
    future_availability = datetime(2026, 1, 3, 21, tzinfo=UTC)
    market = _market(
        "BBB",
        (
            (_close(2), 200.0, True),
            (_close(3), 203.0, future_availability),
            (_close(4), 204.0, True),
        ),
    )
    member = _member(
        api,
        "BBB",
        market,
        oos_start=_close(2),
        oos_end=_close(4),
        expected_closes=(_close(2), _close(3), _close(4)),
        calendar_id="EXCHANGE-B",
    )
    portfolio = api.PortfolioMarketData(
        portfolio_id="portfolio-1",
        members=(member, _portfolio().members[0]),
        common_oos_start=_close(2),
        common_oos_end=_close(4),
    )
    aligned = portfolio.align_price("BBB", datetime(2026, 1, 3, 20, tzinfo=UTC))
    assert aligned.price == 200.0
    assert aligned.observed_at == _close(2)


@pytest.mark.requirement("SP-049")
def test_portfolio_predictions_must_match_member_and_common_period():
    api = _contracts()
    portfolio = _portfolio()
    prediction = api.Prediction(
        prediction_id="pred-1",
        instrument="UNKNOWN",
        method_id="always_up",
        variant_id="baseline",
        decision_time=datetime(2026, 1, 3, 12, tzinfo=UTC),
        information_cutoff=datetime(2026, 1, 3, 11, tzinfo=UTC),
        training_cutoff=None,
        target_start=date(2026, 1, 3),
        target_end=date(2026, 1, 4),
        prediction_type="binary_direction",
        prediction_value=1,
        diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
    )
    batch = api.PredictionBatch(
        predictions=(prediction,),
        selections=(api.Selection("pred-1", "accepted", "baseline"),),
        schema_version=1,
    )
    with pytest.raises(api.ContractValidationError):
        portfolio.validate_predictions(batch)


@pytest.mark.requirement("SP-050")
def test_portfolio_result_rejects_leverage_or_inconsistent_nav():
    api = _contracts()
    result = _signed_portfolio_result(api)
    with pytest.raises(api.ContractValidationError):
        api.PortfolioStrategyResultBatch(
            portfolio_id="portfolio-1",
            strategy_id="test-strategy",
            currency="USD",
            max_gross_exposure=1.01,
            results=(result,),
        )

    with pytest.raises(api.ContractValidationError):
        bad_result = api.PortfolioStrategyResult(
            result_id=result.result_id,
            decision_time=result.decision_time,
            nav=result.nav,
            free_cash=result.free_cash + 1.0,
            restricted_short_collateral=result.restricted_short_collateral,
            gross_exposure=result.gross_exposure,
            net_exposure=result.net_exposure,
            positions=result.positions,
        )
        api.PortfolioStrategyResultBatch(
            portfolio_id="portfolio-1",
            strategy_id="test-strategy",
            currency="USD",
            max_gross_exposure=0.70,
            results=(bad_result,),
        )


@pytest.mark.requirement("SP-050")
def test_portfolio_result_rejects_gross_exposure_above_limit():
    api = _contracts()
    positions = (
        api.PortfolioPositionResult("long-AAA", "AAA", 0.45, 0.5500002),
        api.PortfolioPositionResult("short-BBB", "BBB", -0.15, -0.15),
    )
    result = api.PortfolioStrategyResult(
        result_id="portfolio-1:over-limit",
        decision_time=_close(2),
        nav=1000.0,
        free_cash=449.9998,
        restricted_short_collateral=150.0,
        gross_exposure=0.7000002,
        net_exposure=0.4000002,
        positions=positions,
    )
    with pytest.raises(api.ContractValidationError, match="max_gross_exposure"):
        api.PortfolioStrategyResultBatch(
            portfolio_id="portfolio-1",
            strategy_id="test-strategy",
            currency="USD",
            max_gross_exposure=0.70,
            results=(result,),
        )


@scenario(
    "../features/portfolio-data.feature",
    "Exposure validation tolerates only floating-point roundoff",
)
@pytest.mark.requirement("SP-053")
def test_exposure_validation_tolerates_only_float_roundoff():
    pass


def _result_above_gross_cap(api, excess):
    cap = 0.55
    actual_gross = cap + excess
    positions = (
        api.PortfolioPositionResult("long-AAA", "AAA", 0.30, 0.30 + excess),
        api.PortfolioPositionResult("long-BBB", "BBB", 0.25, 0.25),
    )
    return api.PortfolioStrategyResult(
        result_id=f"portfolio-1:roundoff-{excess}",
        decision_time=_close(2),
        nav=1000.0,
        free_cash=1000.0 * (1 - actual_gross),
        restricted_short_collateral=0.0,
        gross_exposure=actual_gross,
        net_exposure=actual_gross,
        positions=positions,
    )


@given(
    "portfolio results just above the exposure cap",
    target_fixture="roundoff_results",
)
def results_around_the_exposure_tolerance():
    api = _contracts()
    return api, _result_above_gross_cap(api, 5e-9), _result_above_gross_cap(api, 2e-7)


@when("the result contract validates them", target_fixture="roundoff_validation")
def validate_roundoff_and_material_excess(roundoff_results):
    api, within_tolerance, material_excess = roundoff_results
    tolerated = api.PortfolioStrategyResultBatch(
        portfolio_id="portfolio-1",
        strategy_id="test-strategy",
        currency="USD",
        max_gross_exposure=0.55,
        results=(within_tolerance,),
    )
    with pytest.raises(api.ContractValidationError, match="max_gross_exposure"):
        api.PortfolioStrategyResultBatch(
            portfolio_id="portfolio-1",
            strategy_id="test-strategy",
            currency="USD",
            max_gross_exposure=0.55,
            results=(material_excess,),
        )
    return tolerated, within_tolerance.gross_exposure - tolerated.max_gross_exposure


@then("roundoff within 1e-8 passes and a larger excess is rejected")
def verify_roundoff_tolerance(roundoff_validation):
    _, excess = roundoff_validation
    assert 0 < excess <= 1e-8
