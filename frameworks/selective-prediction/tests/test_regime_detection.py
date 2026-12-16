"""Acceptance and unit tests for SP-053 causal market regime detection."""

from __future__ import annotations

import importlib
import importlib.util
from dataclasses import replace
from datetime import UTC, date, timedelta

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
)

FEATURE = "../features/regime-detection.feature"


def _regime_module():
    spec = importlib.util.find_spec("selective_prediction.regime")
    assert spec is not None, "selective_prediction.regime is not implemented"
    return importlib.import_module("selective_prediction.regime")


def _make_md(
    instrument: str, prices: list[float], start: date = date(2025, 1, 2)
) -> MarketData:
    observations = []
    cur = start
    for p in prices:
        while cur.weekday() >= 5:
            cur += timedelta(days=1)
        observations.append(MarketObservation(session_date=cur, price=p))
        cur += timedelta(days=1)
    return MarketData(
        instrument=instrument,
        observations=tuple(observations),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-regime",
        member=f"assets/{instrument}.csv",
        input_sha256="b" * 64,
        price_field="Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="unadjusted_close",
    )


@scenario(FEATURE, "A split at unchanged economic price preserves the causal regime")
@pytest.mark.requirement("SP-053")
def test_split_aware_regime_scenario():
    pass


@given(
    "a raw signal series with a four-for-one split at an unchanged economic price",
    target_fixture="split_series",
)
def split_series():
    md = _make_md("SIGNAL_ETF", [100, 110, 110, 27.5])
    return replace(
        md,
        observations=md.observations[:-1]
        + (replace(md.observations[-1], split_ratio=4),),
    )


@when("split-aware regime detection runs on the series", target_fixture="split_result")
def run_split_detector(split_series):
    mod = _regime_module()
    cfg = mod.RegimeDetectorConfig(
        signal_instrument="SIGNAL_ETF",
        rules=(mod.SmaBandRule("sma3", 3, 0.02),),
        split_mode="raw_split_aware",
    )
    return mod.MarketRegimeDetector(cfg).detect(split_series)


@then(
    "the split session retains the preceding regime without a false break below its SMA"
)
def check_split_result(split_result):
    assert split_result[-2].regime_id == "all_above"
    assert split_result[-1].regime_id == "all_above"
    assert split_result[-1].rule_states["sma3"].sma == pytest.approx(27.5)


@pytest.mark.requirement("SP-053")
def test_split_mode_rejects_unknown_or_adjusted_semantics_and_future_is_causal():
    split_series = _make_md("SIGNAL_ETF", [100, 110, 110, 27.5])
    split_series = replace(
        split_series,
        observations=split_series.observations[:-1]
        + (replace(split_series.observations[-1], split_ratio=4),),
    )
    mod = _regime_module()
    cfg = mod.RegimeDetectorConfig(
        signal_instrument="SIGNAL_ETF",
        rules=(mod.SmaBandRule("sma3", 3, 0.02),),
        split_mode="raw_split_aware",
    )
    detector = mod.MarketRegimeDetector(cfg)
    for semantics in (None, "split_adjusted", "total_return_proxy"):
        with pytest.raises(ContractValidationError):
            detector.detect(replace(split_series, adjustment_semantics=semantics))
    baseline = detector.detect(split_series)
    changed = replace(
        split_series,
        observations=split_series.observations[:-1]
        + (replace(split_series.observations[-1], split_ratio=10, price=11),),
    )
    assert detector.detect(changed)[:-1] == baseline[:-1]


@pytest.mark.requirement("SP-053")
def test_multiple_splits_warmup_missing_and_real_downturn():
    mod = _regime_module()
    md = _make_md("SIGNAL_ETF", [100, 55, 60, 15, 10])
    events = (1, 2, 1, 4, 1)
    md = replace(
        md,
        observations=tuple(
            replace(o, split_ratio=s)
            for o, s in zip(md.observations, events, strict=True)
        ),
    )
    detector = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig(
            "SIGNAL_ETF",
            (mod.SmaBandRule("sma3", 3, 0.02),),
            split_mode="raw_split_aware",
        )
    )
    dates = tuple(o.session_date for o in md.observations)
    missing = dates[-1] + timedelta(days=1)
    result = detector.detect(md, sessions=dates + (missing,))
    assert result[1].is_warmup
    assert result[2].regime_id == "all_above"
    assert result[3].regime_id == "all_above"
    assert result[3].rule_states["sma3"].sma == pytest.approx((13.75 + 15 + 15) / 3)
    assert result[4].regime_id == "all_below"
    assert result[5].signal_available is False
    assert result[5].regime_id == "all_below"


@pytest.mark.requirement("SP-053")
def test_reverse_split_preserves_signal_and_adjusted_prices_are_not_retransformed():
    mod = _regime_module()
    raw = _make_md("SIGNAL_ETF", [100, 110, 110, 220, 180])
    raw = replace(
        raw,
        observations=raw.observations[:3]
        + (replace(raw.observations[3], split_ratio=0.5), raw.observations[4]),
    )
    adjusted = replace(
        raw,
        adjustment_semantics="split_adjusted",
        observations=tuple(
            replace(o, price=o.price * 2 if i < 3 else o.price)
            for i, o in enumerate(raw.observations)
        ),
    )
    rule = (mod.SmaBandRule("sma3", 3, 0.02),)
    causal = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig("SIGNAL_ETF", rule, split_mode="raw_split_aware")
    ).detect(raw)
    preadjusted = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig("SIGNAL_ETF", rule)
    ).detect(adjusted)
    assert causal[3].rule_states["sma3"].sma == pytest.approx(220)
    assert causal[3].regime_id == preadjusted[3].regime_id == "all_above"
    assert causal[4].regime_id == preadjusted[4].regime_id == "all_below"


@pytest.mark.requirement("SP-027", "SP-053", "SP-055")
def test_action_without_price_cannot_be_represented_as_market_observation():
    with pytest.raises(ContractValidationError):
        MarketObservation(session_date=date(2025, 1, 3), price=None, split_ratio=4)


@pytest.mark.requirement("SP-027", "SP-053")
def test_split_event_known_to_be_late_is_not_used_on_its_effective_date():
    mod = _regime_module()
    md = _make_md("SIGNAL_ETF", [100, 110, 110, 27.5])
    split = replace(
        md.observations[-1],
        split_ratio=4,
        available_at=md.observations[-1].session_date + timedelta(days=1),
    )
    md = replace(md, observations=md.observations[:-1] + (split,))
    detector = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig(
            "SIGNAL_ETF",
            (mod.SmaBandRule("sma3", 3, 0.02),),
            split_mode="raw_split_aware",
        )
    )
    with pytest.raises(ContractValidationError, match="availability"):
        detector.detect(md)


@pytest.mark.requirement("SP-027", "SP-053")
def test_timestamped_split_requires_a_defined_decision_cutoff():
    from datetime import datetime

    mod = _regime_module()
    md = _make_md("SIGNAL_ETF", [100, 110, 110, 27.5])
    event = replace(
        md.observations[-1],
        split_ratio=4,
        available_at=datetime(2025, 1, 7, 23, 0, tzinfo=UTC),
    )
    md = replace(md, observations=md.observations[:-1] + (event,))
    detector = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig(
            "SIGNAL_ETF",
            (mod.SmaBandRule("sma3", 3, 0.02),),
            split_mode="raw_split_aware",
        )
    )
    with pytest.raises(ContractValidationError, match="availability"):
        detector.detect(md)


@pytest.mark.requirement("SP-027", "SP-053")
def test_late_signal_price_is_missing_without_reusing_it_as_new_signal():
    mod = _regime_module()
    md = _make_md("SIGNAL_ETF", [100, 110, 130, 140])
    late = replace(md.observations[2], available_at=md.observations[3].session_date)
    md = replace(md, observations=md.observations[:2] + (late,) + md.observations[3:])
    detector = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig(
            "SIGNAL_ETF", (mod.SmaBandRule("sma2", 2),), split_mode="raw_split_aware"
        )
    )
    result = detector.detect(md)
    assert result[1].regime_id == "all_above"
    assert result[2].signal_available is False and result[2].signal_price is None
    assert result[2].regime_id == "all_above"
    assert result[3].rule_states["sma2"].sma == pytest.approx(125)


@scenario(
    FEATURE,
    "Detect three-state market regimes using two configurable SMAs and a 2% hysteresis buffer band",
)
@pytest.mark.requirement("SP-053")
def test_three_state_regime_detection():
    pass


@scenario(
    FEATURE,
    "Perturbing future signal prices does not alter earlier regime detections",
)
@pytest.mark.requirement("SP-053")
def test_regime_detection_causality():
    pass


@given(
    'a daily signal price series for "SIGNAL_ETF" with warmup, band-crossing, and buffer-zone sessions',
    target_fixture="signal_series",
)
def signal_series():
    # Crafted deterministic prices for SMA3 & SMA5 with 2% buffer:
    # 0..3: 100, 100, 100, 100 (warmup for SMA5)
    # 4: 110 -> SMA3=(100+100+110)/3=103.333, 103.333*1.02=105.4 < 110 -> ABOVE
    #          SMA5=(400+110)/5=102, 102*1.02=104.04 < 110 -> ABOVE => all_above
    # 5: 105 -> SMA3=(100+110+105)/3=105, band=[102.9, 107.1] -> stays ABOVE
    #          SMA5=(300+110+105)/5=103, band=[100.94, 105.06] -> stays ABOVE => all_above
    # 6: 101 -> SMA3=(110+105+101)/3=105.333, 105.333*0.98=103.226 > 101 -> BELOW
    #          SMA5=(200+110+105+101)/5=103.2, band=[101.136, 105.264] -> 101 < 101.136 -> BELOW
    # Wait: let's make session 6 partial_above (below SMA3, inside SMA5) and session 7 all_below!
    # Let's check: at idx 6, if price=102:
    #   SMA3=(110+105+102)/3=105.667, 105.667*0.98=103.553 > 102 -> BELOW!
    #   SMA5=(200+110+105+102)/5=103.4, lower=103.4*0.98=101.332 <= 102 -> stays ABOVE!
    #   So idx 6 => partial_above (1 above, 1 below)!
    # At idx 7, price=95:
    #   SMA3=(105+102+95)/3=100.667, lower=98.653 > 95 -> BELOW
    #   SMA5=(100+110+105+102+95)/5=102.4, lower=100.352 > 95 -> BELOW => all_below!
    # At idx 8, price=99 (inside both bands, stays all_below):
    #   SMA3=(102+95+99)/3=98.667, band=[96.693, 100.64] -> stays BELOW
    #   SMA5=(110+105+102+95+99)/5=102.2, band=[100.156, 104.244] -> 99 < 100.156 -> BELOW => all_below!
    prices = [100.0, 100.0, 100.0, 100.0, 110.0, 105.0, 102.0, 95.0, 99.0]
    return _make_md("SIGNAL_ETF", prices)


@given(
    'a daily signal price series for "SIGNAL_ETF" with SMA windows 3 and 5 and a 2% buffer band',
    target_fixture="signal_series_causality",
)
def signal_series_causality():
    prices = [100.0, 100.0, 100.0, 100.0, 110.0, 105.0, 102.0, 95.0, 99.0, 120.0]
    return _make_md("SIGNAL_ETF", prices)


@when(
    "MarketRegimeDetector runs with SMA windows 3 and 5 and a 2% buffer band",
    target_fixture="regime_outputs",
)
def run_regime_detector(signal_series):
    mod = _regime_module()
    cfg = mod.RegimeDetectorConfig(
        signal_instrument="SIGNAL_ETF",
        rules=(
            mod.SmaBandRule(name="sma3", window=3, buffer_pct=0.02),
            mod.SmaBandRule(name="sma5", window=5, buffer_pct=0.02),
        ),
    )
    detector = mod.MarketRegimeDetector(cfg)
    return detector.detect(signal_series)


@when(
    "future observations after a cutoff session are perturbed",
    target_fixture="causality_pair",
)
def perturb_future_observations(signal_series_causality):
    mod = _regime_module()
    cfg = mod.RegimeDetectorConfig(
        signal_instrument="SIGNAL_ETF",
        rules=(
            mod.SmaBandRule(name="sma3", window=3, buffer_pct=0.02),
            mod.SmaBandRule(name="sma5", window=5, buffer_pct=0.02),
        ),
    )
    detector = mod.MarketRegimeDetector(cfg)
    orig = detector.detect(signal_series_causality)

    cutoff_idx = 6
    perturbed_obs = list(signal_series_causality.observations)
    for i in range(cutoff_idx + 1, len(perturbed_obs)):
        obs = perturbed_obs[i]
        perturbed_obs[i] = MarketObservation(
            session_date=obs.session_date,
            price=obs.price * 2.5 if i % 2 == 0 else obs.price * 0.4,
        )
    perturbed_md = MarketData(
        instrument=signal_series_causality.instrument,
        observations=tuple(perturbed_obs),
        source_id=signal_series_causality.source_id,
        dataset_id=signal_series_causality.dataset_id,
        snapshot_id=signal_series_causality.snapshot_id,
        member=signal_series_causality.member,
        input_sha256=signal_series_causality.input_sha256,
        price_field=signal_series_causality.price_field,
        frequency=signal_series_causality.frequency,
    )
    pert = detector.detect(perturbed_md)
    return orig[: cutoff_idx + 1], pert[: cutoff_idx + 1]


@then('warmup sessions remain in "warmup" without using future prices')
def check_warmup(regime_outputs):
    mod = _regime_module()
    for i in range(4):
        assert regime_outputs[i].is_warmup is True
        assert regime_outputs[i].regime_id == "warmup"
        assert regime_outputs[i].rule_states["sma5"].state is mod.RegimeBandState.WARMUP


@then('prices strictly above SMA times 1.02 transition that SMA rule to "above"')
def check_above(regime_outputs):
    mod = _regime_module()
    assert regime_outputs[4].rule_states["sma3"].state is mod.RegimeBandState.ABOVE
    assert regime_outputs[4].rule_states["sma5"].state is mod.RegimeBandState.ABOVE


@then('prices strictly below SMA times 0.98 transition that SMA rule to "below"')
def check_below(regime_outputs):
    mod = _regime_module()
    assert regime_outputs[6].rule_states["sma3"].state is mod.RegimeBandState.BELOW
    assert regime_outputs[7].rule_states["sma5"].state is mod.RegimeBandState.BELOW


@then(
    "prices inside or equal to the buffer band retain the previous valid per-SMA state"
)
def check_hysteresis(regime_outputs):
    mod = _regime_module()
    # Session 5 stays ABOVE for both rules inside band
    assert regime_outputs[5].rule_states["sma3"].state is mod.RegimeBandState.ABOVE
    assert regime_outputs[5].rule_states["sma5"].state is mod.RegimeBandState.ABOVE
    # Session 6: sma3 drops BELOW, sma5 stays ABOVE inside band
    assert regime_outputs[6].rule_states["sma3"].state is mod.RegimeBandState.BELOW
    assert regime_outputs[6].rule_states["sma5"].state is mod.RegimeBandState.ABOVE
    # Session 8: sma3 stays BELOW inside band
    assert regime_outputs[8].rule_states["sma3"].state is mod.RegimeBandState.BELOW


@then(
    'the composite regime distinguishes "all_above", "partial_above", and "all_below"'
)
def check_composite_regimes(regime_outputs):
    assert regime_outputs[4].regime_id == "all_above"
    assert regime_outputs[5].regime_id == "all_above"
    assert regime_outputs[6].regime_id == "partial_above"
    assert regime_outputs[7].regime_id == "all_below"
    assert regime_outputs[8].regime_id == "all_below"


@then("all regime states and SMA values on or before the cutoff remain identical")
def check_causality(causality_pair):
    orig, pert = causality_pair
    assert orig == pert


@pytest.mark.requirement("SP-053")
def test_exact_band_boundary_equality_retains_prior_state():
    mod = _regime_module()
    # Build prices where price == sma * (1 + buffer) or sma * (1 - buffer) exactly.
    # Window=2, buffer=0.10:
    # idx 0: 100 -> warmup
    # idx 1: 130 -> sma=115, upper=126.5 -> 130 > 126.5 -> ABOVE
    # idx 2: 110 -> sma=120, lower=108.0 -> 110 >= 108.0 -> stays ABOVE
    # idx 3: let's hit exact lower boundary:
    #   if p3 = x, sma=(110+x)/2, lower = 0.9 * (110+x)/2 = x => 0.45*110 + 0.45*x = x => 0.55*x = 49.5 => x = 90.0!
    #   Check: sma=(110+90)/2=100.0, lower=100.0*0.9=90.0. price == lower -> MUST retain ABOVE!
    md = _make_md("BND", [100.0, 130.0, 110.0, 90.0])
    cfg = mod.RegimeDetectorConfig(
        signal_instrument="BND",
        rules=(mod.SmaBandRule(name="sma2", window=2, buffer_pct=0.10),),
    )
    out = mod.MarketRegimeDetector(cfg).detect(md)
    assert out[1].rule_states["sma2"].state is mod.RegimeBandState.ABOVE
    assert out[3].rule_states["sma2"].sma == pytest.approx(100.0)
    assert out[3].rule_states["sma2"].lower_band == pytest.approx(90.0)
    assert out[3].rule_states["sma2"].state is mod.RegimeBandState.ABOVE


@pytest.mark.requirement("SP-053")
def test_missing_signal_session_carries_prior_or_rejects():
    mod = _regime_module()
    d0 = date(2025, 1, 2)
    d1 = date(2025, 1, 3)
    d2 = date(2025, 1, 6)  # missing in signal
    d3 = date(2025, 1, 7)
    md = MarketData(
        instrument="SIG",
        observations=(
            MarketObservation(session_date=d0, price=100.0),
            MarketObservation(session_date=d1, price=110.0),
            MarketObservation(session_date=d3, price=112.0),
        ),
        source_id="syn",
        dataset_id="market-data-daily",
        snapshot_id="syn",
        member="SIG.csv",
        input_sha256="c" * 64,
        price_field="Close",
        frequency="daily",
    )
    cfg_carry = mod.RegimeDetectorConfig(
        signal_instrument="SIG",
        rules=(mod.SmaBandRule(name="sma2", window=2, buffer_pct=0.01),),
        missing_data_policy="carry_prior",
    )
    out = mod.MarketRegimeDetector(cfg_carry).detect(md, sessions=(d0, d1, d2, d3))
    assert out[1].regime_id == "all_above"
    assert out[2].signal_available is False
    assert out[2].signal_price is None
    assert out[2].regime_id == "all_above"

    cfg_reject = mod.RegimeDetectorConfig(
        signal_instrument="SIG",
        rules=(mod.SmaBandRule(name="sma2", window=2, buffer_pct=0.01),),
        missing_data_policy="reject",
    )
    with pytest.raises(ContractValidationError):
        mod.MarketRegimeDetector(cfg_reject).detect(md, sessions=(d0, d1, d2, d3))


@pytest.mark.requirement("SP-053")
def test_regime_config_validation_rejects_invalid_inputs():
    mod = _regime_module()
    with pytest.raises(ContractValidationError):
        mod.SmaBandRule(name="bad", window=0, buffer_pct=0.02)
    with pytest.raises(ContractValidationError):
        mod.SmaBandRule(name="bad", window=10, buffer_pct=-0.01)
    with pytest.raises(ContractValidationError):
        mod.RegimeDetectorConfig(signal_instrument="SIG", rules=())
    with pytest.raises(ContractValidationError):
        mod.RegimeDetectorConfig(
            signal_instrument="SIG",
            rules=(
                mod.SmaBandRule(name="dup", window=10),
                mod.SmaBandRule(name="dup", window=20),
            ),
        )


@scenario(
    FEATURE,
    "An independent split during a missing-price session preserves the causal regime",
)
@pytest.mark.requirement("SP-053")
def test_action_only_split_scenario():
    pass


@given(
    "a raw signal series with a separately recorded split during a missing-price session",
    target_fixture="action_only_signal",
)
def action_only_signal():
    from selective_prediction import contracts

    event_type = getattr(contracts, "CorporateActionEvent", None)
    assert event_type is not None, "independent corporate action contract is missing"
    md = _make_md("SIGNAL_ETF", [100, 110, 110, 27.5, 27.5])
    days = tuple(obs.session_date for obs in md.observations)
    event = event_type(
        event_id="split-1",
        effective_session=days[3],
        kind="split",
        value=4.0,
        available_at=days[2],
        source_id="synthetic-actions",
        source_version="1",
        source_sha256="a" * 64,
    )
    md = replace(
        md,
        observations=md.observations[:3] + md.observations[4:],
        corporate_actions=(event,),
    )
    return md, days


@when(
    "split-aware regime detection includes the missing-price session",
    target_fixture="action_only_result",
)
def run_action_only_detector(action_only_signal):
    md, days = action_only_signal
    mod = _regime_module()
    cfg = mod.RegimeDetectorConfig(
        "SIGNAL_ETF",
        (mod.SmaBandRule("sma3", 3, 0.02),),
        split_mode="raw_split_aware",
    )
    return mod.MarketRegimeDetector(cfg).detect(md, sessions=days)


@then("the split converts the carried SMA basis without creating a new signal")
def check_action_only_carried_basis(action_only_result):
    before, split = action_only_result[2:4]
    assert split.signal_available is False
    assert split.signal_price is None
    assert split.regime_id == before.regime_id == "all_above"
    assert split.rule_states["sma3"].sma == pytest.approx(
        before.rule_states["sma3"].sma / 4
    )


@then("the next observed price uses the converted history exactly once")
def check_action_only_resumption(action_only_result):
    resumed = action_only_result[4]
    assert resumed.signal_available is True
    assert resumed.regime_id == "all_above"
    assert resumed.rule_states["sma3"].sma == pytest.approx(27.5)


@pytest.mark.requirement("SP-027", "SP-053")
def test_independent_reverse_and_multiple_splits_are_causal_and_deduplicated():
    from selective_prediction.contracts import CorporateActionEvent

    md = _make_md("SIGNAL_ETF", [100, 110, 110, 27.5, 55, 55])
    days = tuple(obs.session_date for obs in md.observations)
    first = CorporateActionEvent(
        "first", days[3], "split", 4.0, "actions", "1", "a" * 64, days[2]
    )
    second = CorporateActionEvent(
        "reverse", days[4], "split", 0.5, "actions", "1", "a" * 64, days[3]
    )
    obs = md.observations
    md = replace(
        md,
        observations=obs[:3] + (replace(obs[3], split_ratio=4),) + obs[5:],
        corporate_actions=(first, second),
    )
    mod = _regime_module()
    detector = mod.MarketRegimeDetector(
        mod.RegimeDetectorConfig(
            "SIGNAL_ETF",
            (mod.SmaBandRule("sma3", 3, 0.02),),
            split_mode="raw_split_aware",
        )
    )
    out = detector.detect(md, sessions=days)
    assert out[3].rule_states["sma3"].sma == pytest.approx(27.5)
    assert out[4].signal_available is False
    assert out[4].rule_states["sma3"].sma == pytest.approx(55)
    assert out[5].rule_states["sma3"].sma == pytest.approx(55)
    assert out[5].regime_id == "all_above"
    prior = detector.detect(replace(md, corporate_actions=(first,)), sessions=days[:4])
    assert prior == out[:4]
    with pytest.raises(ContractValidationError, match="duplicate"):
        replace(md, corporate_actions=(first, first))
    with pytest.raises(ContractValidationError, match="conflicting"):
        replace(md, corporate_actions=(replace(first, value=2),))
    with pytest.raises(ContractValidationError, match="availability"):
        detector.detect(
            replace(
                md,
                corporate_actions=(first, replace(second, available_at=days[5])),
            ),
            sessions=days,
        )
