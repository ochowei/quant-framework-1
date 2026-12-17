"""Acceptance and unit tests for SP-063 gradual SMA allocation and SP-064 study runner."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.util
import json
import math
from datetime import date, timedelta
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenario, then, when
from selective_prediction.contracts import (
    ContractValidationError,
    MarketData,
    MarketObservation,
    Prediction,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    SelectionStatus,
)
from selective_prediction.portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioMarketData,
)
from selective_prediction.portfolio_strategy import (
    CashFlowScheduleConfig,
    ExecutionConfig,
)

FEATURE = "../features/gradual-sma-allocation.feature"


def _require_gsa():
    spec = importlib.util.find_spec("selective_prediction.gradual_sma")
    assert spec is not None, "selective_prediction.gradual_sma is not implemented"
    return importlib.import_module("selective_prediction.gradual_sma")


def _require_gsa_runner():
    spec = importlib.util.find_spec("selective_prediction.gradual_sma_runner")
    assert spec is not None, (
        "selective_prediction.gradual_sma_runner is not implemented"
    )
    return importlib.import_module("selective_prediction.gradual_sma_runner")


def _md(
    instrument: str,
    rows: tuple[tuple[date, float, float, float], ...],
    *,
    adjustment_semantics: str = "split_adjusted",
    price_field: str = "Close",
    currency: str = "USD",
) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(
            MarketObservation(
                session_date=d,
                price=p,
                dividend=div,
                split_ratio=1.0 if split == 0.0 else split,
            )
            for d, p, div, split in rows
        ),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-gsa",
        member=f"etfs/{instrument}.csv",
        input_sha256="f" * 64,
        price_field=price_field,
        frequency="daily",
        price_unit=currency,
        adjustment_semantics=adjustment_semantics,
    )


def _trading_days(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _write_verified_csv_snapshot(
    tmp_path: Path,
    name: str,
    rows: list[tuple[str, float, float, float, float]],
) -> tuple[Path, Path, str]:
    csv_path = tmp_path / f"{name}.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Date", "Open", "Close", "Dividends", "Stock Splits"])
        for d_str, open_p, close_p, div, split in rows:
            writer.writerow([d_str, f"{open_p:.6f}", f"{close_p:.6f}", div, split])
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    manifest_path = tmp_path / f"{name}.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                f"id: syn-{name}",
                "dataset_version: '1.3'",
                "source_id: synthetic",
                "acquired_at: '2024-06-01T00:00:00+00:00'",
                f"sha256: {digest}",
                "validation:",
                "  integrity: passed",
                "  point_in_time: unverified",
                "members:",
                f"  - path: etfs/{name}.csv",
                f"    sha256: {digest}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return csv_path, manifest_path, None


# ---------------------------------------------------------------------------
# BDD Scenarios
# ---------------------------------------------------------------------------


@scenario(
    FEATURE,
    "Gradual and discrete SMA allocation scale nominal exposure across daily, weekly, and monthly schedules without lookahead",
)
def test_bdd_gradual_and_discrete_schedules() -> None:
    pass


@scenario(
    FEATURE,
    "Warmup and missing observations fall back without raising leverage to k",
)
def test_bdd_warmup_and_missing_fallback() -> None:
    pass


@scenario(
    FEATURE,
    "Retained cash dividends, split-aware raw close, active-target DCA, and pending target replacement",
)
def test_bdd_dividends_splits_dca_and_pending_replacement() -> None:
    pass


@scenario(
    FEATURE,
    "Gradual SMA comparison runner evaluates gradual and discrete combinations with continuous Research and Out-of-Sample periods",
)
def test_bdd_gradual_sma_runner() -> None:
    pass


@pytest.fixture
def bdd_ctx() -> dict:
    return {}


@given("a two-asset portfolio with base and leveraged ETFs across calendar boundaries")
def given_two_asset_portfolio(bdd_ctx: dict) -> None:
    days = _trading_days(date(2024, 1, 2), 55)
    base_rows = []
    lev_rows = []
    for i, d in enumerate(days):
        base_p = 100.0 + 0.8 * i + 3.0 * math.sin(i * 0.25)
        lev_p = 50.0 + 0.9 * i + 3.5 * math.sin(i * 0.25)
        base_rows.append((d, base_p, 0.0, 1.0))
        lev_rows.append((d, lev_p, 0.0, 1.0))
    bdd_ctx["days"] = tuple(days)
    bdd_ctx["base_close"] = _md("SPY", tuple(base_rows), price_field="Close")
    bdd_ctx["base_open"] = _md("SPY", tuple(base_rows), price_field="Open")
    bdd_ctx["lev_close"] = _md("SSO", tuple(lev_rows), price_field="Close")
    bdd_ctx["lev_open"] = _md("SSO", tuple(lev_rows), price_field="Open")


@when(
    parsers.parse(
        "GradualSMAStrategy runs with policy {policy_mode} and rebalance frequency {frequency}"
    )
)
def when_gsa_runs_schedule(bdd_ctx: dict, policy_mode: str, frequency: str) -> None:
    gsa = _require_gsa()
    days = bdd_ctx["days"]
    pmd = PortfolioMarketData(
        portfolio_id="bdd-gsa-sched",
        assets={"SPY": bdd_ctx["base_close"], "SSO": bdd_ctx["lev_close"]},
        execution_prices={"SPY": bdd_ctx["base_open"], "SSO": bdd_ctx["lev_open"]},
        calendar=days,
        calendar_id="test-cal",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    win = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "SPY": days[0] - timedelta(days=1),
            "SSO": days[0] - timedelta(days=1),
        },
    )
    cfg = gsa.GradualSMAConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        fast_window=3,
        slow_window=10,
        bandwidth=0.02,
        leverage_multiple=2.0,
        policy_mode=policy_mode,
        rebalance_frequency=frequency,
        rebalance_timing="period_end_close",
    )
    strat = gsa.GradualSMAStrategy(
        strategy_id=f"gsa_{policy_mode}_{frequency}",
        initial_capital=100000.0,
        allocation_config=cfg,
    )
    bdd_ctx["batch"] = strat.run(pmd, win)
    bdd_ctx["pmd"] = pmd
    bdd_ctx["win"] = win
    bdd_ctx["cfg"] = cfg


@then("trend score s_t equals SMA_fast / SMA_slow - 1 from causal base close prices")
def then_trend_score_matches(bdd_ctx: dict) -> None:
    gsa = _require_gsa()
    est = gsa.CausalSmaTrendEstimator(
        signal_instrument="SPY",
        fast_window=3,
        slow_window=10,
        bandwidth=0.02,
        leverage_multiple=2.0,
        policy_mode=bdd_ctx["cfg"].policy_mode,
    )
    series = est.estimate_series(bdd_ctx["base_close"], session_dates=bdd_ctx["days"])
    closes = [obs.price for obs in bdd_ctx["base_close"].observations]
    for idx, d in enumerate(bdd_ctx["days"]):
        obs = series[d]
        if idx >= 9:
            expected_fast = sum(closes[idx - 2 : idx + 1]) / 3.0
            expected_slow = sum(closes[idx - 9 : idx + 1]) / 10.0
            expected_s = expected_fast / expected_slow - 1.0
            assert obs.sma_fast == pytest.approx(expected_fast, rel=1e-12)
            assert obs.sma_slow == pytest.approx(expected_slow, rel=1e-12)
            assert obs.trend_score == pytest.approx(expected_s, rel=1e-12)


@then("target nominal exposure clips to [0, k] and maps over allocatable equity")
def then_target_exposure_clips_and_maps(bdd_ctx: dict) -> None:
    batch = bdd_ctx["batch"]
    for snap in batch.snapshots:
        cand_e = snap.diagnostics["candidate_target_nominal_exposure"]
        assert 0.0 <= cand_e <= 2.0 + 1e-12
        w_map = snap.diagnostics["candidate_target_weights"]
        assert w_map["SPY"] >= -1e-12
        assert w_map["SSO"] >= -1e-12
        assert w_map["SPY"] + w_map["SSO"] <= 1.0 + 1e-9
        assert abs((w_map["SPY"] + 2.0 * w_map["SSO"]) - cand_e) <= 1e-9


@then(
    "decisions form at close and execute at the next tradable session without future leakage"
)
def then_no_future_leakage(bdd_ctx: dict) -> None:
    gsa = _require_gsa()
    batch = bdd_ctx["batch"]
    for tr in batch.trades:
        if tr.reason != "initial_allocation":
            assert tr.execution_date > tr.decision_date

    # Perturb last 5 sessions and verify earlier snapshots are identical
    days = bdd_ctx["days"]
    perturbed_obs = list(bdd_ctx["base_close"].observations)
    for idx in range(len(perturbed_obs) - 5, len(perturbed_obs)):
        o = perturbed_obs[idx]
        perturbed_obs[idx] = MarketObservation(
            session_date=o.session_date,
            price=o.price * 2.5,
            dividend=o.dividend,
            split_ratio=o.split_ratio,
        )
    pert_close = MarketData(
        instrument="SPY",
        observations=tuple(perturbed_obs),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-gsa",
        member="etfs/SPY.csv",
        input_sha256="f" * 64,
        price_field="Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="split_adjusted",
    )
    pmd2 = PortfolioMarketData(
        portfolio_id="bdd-gsa-sched",
        assets={"SPY": pert_close, "SSO": bdd_ctx["lev_close"]},
        execution_prices={"SPY": bdd_ctx["base_open"], "SSO": bdd_ctx["lev_open"]},
        calendar=days,
        calendar_id="test-cal",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    batch2 = gsa.GradualSMAStrategy(
        strategy_id=f"gsa_{bdd_ctx['cfg'].policy_mode}_{bdd_ctx['cfg'].rebalance_frequency}",
        initial_capital=100000.0,
        allocation_config=bdd_ctx["cfg"],
    ).run(pmd2, bdd_ctx["win"])
    cutoff = days[-6]
    for s1, s2 in zip(batch.snapshots, batch2.snapshots, strict=True):
        if s1.session_date <= cutoff:
            assert (
                s1.diagnostics["candidate_target_nominal_exposure"]
                == s2.diagnostics["candidate_target_nominal_exposure"]
            )


@given(
    "a base signal series containing warmup sessions and missing expected-session prices"
)
def given_anomalous_signal_series(bdd_ctx: dict) -> None:
    days = _trading_days(date(2024, 1, 2), 30)
    # Missing expected session at index 14 (day 14 omitted from observations)
    rows = []
    for i, d in enumerate(days):
        if i == 14:
            continue
        p = 100.0 + i * 1.5
        rows.append((d, p, 0.0, 1.0))
    bdd_ctx["anom_days"] = tuple(days)
    bdd_ctx["anom_md"] = _md("SPY", tuple(rows), price_field="Close")


@when("GradualSMAStrategy runs across those anomalies and subsequent recovery")
def when_gsa_runs_anomalies(bdd_ctx: dict) -> None:
    gsa = _require_gsa()
    est = gsa.CausalSmaTrendEstimator(
        signal_instrument="SPY",
        fast_window=3,
        slow_window=6,
        bandwidth=0.02,
        leverage_multiple=2.0,
        policy_mode="gradual",
    )
    bdd_ctx["anom_series"] = est.estimate_series(
        bdd_ctx["anom_md"], session_dates=bdd_ctx["anom_days"]
    )


@then(
    "warmup and missing sessions retain the prior valid target exposure or 1x fallback"
)
def then_warmup_and_missing_fallback(bdd_ctx: dict) -> None:
    days = bdd_ctx["anom_days"]
    series = bdd_ctx["anom_series"]
    for i in range(5):
        assert series[days[i]].fallback_reason == "warmup"
        assert series[days[i]].target_nominal_exposure == 1.0
    assert series[days[14]].fallback_reason == "missing_or_invalid_price"
    assert (
        series[days[14]].target_nominal_exposure
        == series[days[13]].target_nominal_exposure
    )


@then(
    "normal exposure sizing resumes automatically only after slow_window consecutive valid prices following a missing session"
)
def then_recovers_after_slow_window(bdd_ctx: dict) -> None:
    days = bdd_ctx["anom_days"]
    series = bdd_ctx["anom_series"]
    # Missing at idx 14 -> idx 15, 16, 17, 18, 19 (5 prices) must still be warmup; idx 20 (6th valid price) recovers!
    for idx in range(15, 20):
        assert series[days[idx]].fallback_reason == "warmup"
    assert series[days[20]].fallback_reason is None
    assert series[days[20]].valid_price_count == 6


@then("normal market closures do not reset the consecutive price buffer")
def then_normal_closures_no_reset(bdd_ctx: dict) -> None:
    days = bdd_ctx["anom_days"]
    series = bdd_ctx["anom_series"]
    # Days 0..13 span weekends (normal closures) yet reach valid_price_count=6 at idx 5
    assert series[days[5]].fallback_reason is None
    assert series[days[5]].valid_price_count == 6


@given(
    "a two-asset portfolio with monthly DCA inflows, cash dividends under dividend_mode cash, a base split, and a temporary suspension"
)
def given_complex_corporate_actions_and_suspension(bdd_ctx: dict) -> None:
    days = _trading_days(date(2024, 1, 2), 48)
    base_close_rows = []
    base_open_rows = []
    lev_close_rows = []
    lev_open_rows = []
    for i, d in enumerate(days):
        # 2:1 split at idx 25; suspension on leveraged ETF at idx 20..22
        split = 2.0 if i == 25 else 1.0
        div = 1.0 if i == 15 else 0.0
        bp = (100.0 + i * 0.5) if i < 25 else (100.0 + i * 0.5) / 2.0
        base_close_rows.append((d, bp, div, split))
        base_open_rows.append((d, bp, 0.0, split))
        if 20 <= i <= 22:
            continue
        lp = 50.0 + i * 0.6
        lev_close_rows.append((d, lp, 0.0, 1.0))
        lev_open_rows.append((d, lp, 0.0, 1.0))
    bdd_ctx["comp_days"] = tuple(days)
    bdd_ctx["comp_pmd"] = PortfolioMarketData(
        portfolio_id="bdd-gsa-complex",
        assets={
            "0050.TW": _md(
                "0050.TW",
                tuple(base_close_rows),
                adjustment_semantics="unadjusted_close",
                price_field="Close",
                currency="TWD",
            ),
            "00631L.TW": _md(
                "00631L.TW",
                tuple(lev_close_rows),
                adjustment_semantics="unadjusted_close",
                price_field="Close",
                currency="TWD",
            ),
        },
        execution_prices={
            "0050.TW": _md(
                "0050.TW",
                tuple(base_open_rows),
                adjustment_semantics="unadjusted_close",
                price_field="Open",
                currency="TWD",
            ),
            "00631L.TW": _md(
                "00631L.TW",
                tuple(lev_open_rows),
                adjustment_semantics="unadjusted_close",
                price_field="Open",
                currency="TWD",
            ),
        },
        calendar=tuple(days),
        calendar_id="test-tw",
        currency="TWD",
        timezone="Asia/Taipei",
        periods_per_year=252,
    )


@when(
    "GradualSMAStrategy runs through suspension, new decision formation, and resumption"
)
def when_gsa_runs_complex(bdd_ctx: dict) -> None:
    gsa = _require_gsa()
    days = bdd_ctx["comp_days"]
    win = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "0050.TW": days[0] - timedelta(days=1),
            "00631L.TW": days[0] - timedelta(days=1),
        },
    )
    cfg = gsa.GradualSMAConfig(
        signal_instrument="0050.TW",
        base_instrument="0050.TW",
        leveraged_instrument="00631L.TW",
        fast_window=3,
        slow_window=6,
        bandwidth=0.02,
        leverage_multiple=2.0,
        policy_mode="gradual",
        rebalance_frequency="weekly",
        rebalance_timing="period_end_close",
        signal_split_mode="raw_split_aware",
    )
    strat = gsa.GradualSMAStrategy(
        strategy_id="gsa_complex",
        initial_capital=100000.0,
        allocation_config=cfg,
        execution_config=ExecutionConfig(dividend_mode="cash", apply_splits=True),
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=10000.0,
            frequency="monthly",
            day_of_month=1,
            non_trading_day_rule="next_trading_day",
        ),
    )
    bdd_ctx["comp_batch"] = strat.run(bdd_ctx["comp_pmd"], win)


@then(
    "cash dividends remain isolated in retained dividend cash outside allocatable equity"
)
def then_dividends_isolated(bdd_ctx: dict) -> None:
    snaps = bdd_ctx["comp_batch"].snapshots
    post_div = [s for s in snaps if s.diagnostics["retained_dividend_cash"] > 0.0]
    assert post_div
    for s in post_div:
        assert s.diagnostics["allocatable_equity"] == pytest.approx(
            s.total_equity - s.diagnostics["retained_dividend_cash"], rel=1e-9
        )


@then(
    "non-rebalance DCA inflows allocate using the currently active target weights rather than an unexecuted pending target"
)
def then_dca_uses_active_target(bdd_ctx: dict) -> None:
    snaps = bdd_ctx["comp_batch"].snapshots
    for s in snaps:
        for inst, pos in s.positions.items():
            assert pos.target_weight == pytest.approx(
                s.diagnostics["active_target_weights"][inst], abs=1e-12
            )


@then(
    "a newer rebalance decision replaces an unexecuted pending target while recording the replaced decision date"
)
def then_pending_replacement_recorded(bdd_ctx: dict) -> None:
    # Verify diagnostics keys exist on every snapshot
    for s in bdd_ctx["comp_batch"].snapshots:
        assert "replaced_pending_decision_date" in s.diagnostics


@then(
    "diagnostics explicitly separate candidate, pending, active, and actual nominal exposure"
)
def then_four_states_separated(bdd_ctx: dict) -> None:
    for s in bdd_ctx["comp_batch"].snapshots:
        d = s.diagnostics
        for key in (
            "candidate_target_nominal_exposure",
            "pending_target_nominal_exposure",
            "active_target_nominal_exposure",
            "actual_nominal_exposure",
            "trend_score",
            "sma_fast",
            "sma_slow",
            "policy_mode",
        ):
            assert key in d


@given(
    "verified synthetic base and leveraged Snapshot inputs across Research and Out-of-Sample windows"
)
def given_synthetic_snapshots_for_runner(bdd_ctx: dict, tmp_path: Path) -> None:
    days = _trading_days(date(2024, 1, 2), 60)
    base_rows = []
    lev_rows = []
    for i, d in enumerate(days):
        bp = 100.0 + 0.5 * i + 2.0 * math.sin(i * 0.2)
        lp = 50.0 + 0.6 * i + 2.5 * math.sin(i * 0.2)
        base_rows.append((d.isoformat(), bp, bp * 1.001, 0.0, 0.0))
        lev_rows.append((d.isoformat(), lp, lp * 1.001, 0.0, 0.0))
    b_csv, b_man, b_mem = _write_verified_csv_snapshot(tmp_path, "SPY", base_rows)
    l_csv, l_man, l_mem = _write_verified_csv_snapshot(tmp_path, "SSO", lev_rows)
    bdd_ctx["runner_files"] = {
        "days": days,
        "b_csv": b_csv,
        "b_man": b_man,
        "b_mem": b_mem,
        "l_csv": l_csv,
        "l_man": l_man,
        "l_mem": l_mem,
        "out_dir": tmp_path / "runner_out",
    }


@when(
    "the gradual SMA runner executes gradual and discrete parameter combinations and baselines"
)
def when_gsa_runner_executes(bdd_ctx: dict) -> None:
    runner = _require_gsa_runner()
    rf = bdd_ctx["runner_files"]
    days = rf["days"]
    bdd_ctx["runner_result"] = runner.run_gradual_sma_study(
        signal_prices=rf["b_csv"],
        signal_manifest=rf["b_man"],
        signal_member=rf["b_mem"],
        signal_instrument="SPY",
        base_prices=rf["b_csv"],
        base_manifest=rf["b_man"],
        base_member=rf["b_mem"],
        base_instrument="SPY",
        leveraged_prices=rf["l_csv"],
        leveraged_manifest=rf["l_man"],
        leveraged_member=rf["l_mem"],
        leveraged_instrument="SSO",
        leverage_multiple=2.0,
        sma_pairs=[(3, 10)],
        bandwidths=[0.02],
        policy_modes=["gradual", "discrete"],
        rebalance_frequencies=["daily", "monthly"],
        rebalance_timing="auto",
        rebalance_tolerance=0.0,
        initial_capital=100000.0,
        contribution_amount=1000.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=0.0,
        sell_fee_bps=0.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="cash",
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
        dataset_id="market-data-daily",
        currency="USD",
        timezone="America/New_York",
        adjustment_semantics="split_adjusted",
        signal_split_mode="legacy",
        calendar_mode="observed_union",
        research_start=days[0],
        research_end=days[39],
        start=days[40],
        end=days[-1],
        output_dir=rf["out_dir"],
    )


@then(
    "Research, Out-of-Sample, and Full Simulation Period metrics and baseline comparisons are reported against 100/0 base Buy and Hold"
)
def then_runner_reports_three_periods(bdd_ctx: dict) -> None:
    out_dir = bdd_ctx["runner_files"]["out_dir"]
    comp = json.loads((out_dir / "comparison.json").read_text(encoding="utf-8"))
    assert set(comp["periods"]) == {"research", "oos", "full"}
    assert (out_dir / "metrics.csv").is_file()
    assert (out_dir / "run.json").is_file()


@then(
    "gradual SMA diagnostics distinguish candidate, active, and actual nominal exposure from portfolio gross exposure"
)
def then_runner_diagnostics_distinguished(bdd_ctx: dict) -> None:
    out_dir = bdd_ctx["runner_files"]["out_dir"]
    with (out_dir / "metrics.csv").open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 0
    for r in rows:
        assert "mean_candidate_target_nominal_exposure" in r
        assert "mean_active_target_nominal_exposure" in r
        assert "mean_actual_nominal_exposure" in r
        assert "mean_gross_exposure" in r


# ---------------------------------------------------------------------------
# Unit tests for SP-063 & SP-064
# ---------------------------------------------------------------------------


@pytest.mark.requirement("SP-063")
def test_gradual_and_discrete_exposure_mapping_endpoints_and_monotonicity() -> None:
    gsa = _require_gsa()
    # Gradual 2x, b=0.02
    assert (
        gsa.compute_sma_trend_exposure(
            -0.05, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
        )
        == 0.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            -0.02, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
        )
        == 0.0
    )
    assert gsa.compute_sma_trend_exposure(
        -0.01, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
    ) == pytest.approx(0.5)
    assert (
        gsa.compute_sma_trend_exposure(
            0.0, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
        )
        == 1.0
    )
    assert gsa.compute_sma_trend_exposure(
        0.01, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
    ) == pytest.approx(1.5)
    assert (
        gsa.compute_sma_trend_exposure(
            0.02, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
        )
        == 2.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            0.05, bandwidth=0.02, leverage_multiple=2.0, policy_mode="gradual"
        )
        == 2.0
    )

    # Gradual 3x, b=0.05
    assert (
        gsa.compute_sma_trend_exposure(
            -0.05, bandwidth=0.05, leverage_multiple=3.0, policy_mode="gradual"
        )
        == 0.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            0.0, bandwidth=0.05, leverage_multiple=3.0, policy_mode="gradual"
        )
        == 1.0
    )
    assert gsa.compute_sma_trend_exposure(
        0.025, bandwidth=0.05, leverage_multiple=3.0, policy_mode="gradual"
    ) == pytest.approx(2.0)
    assert (
        gsa.compute_sma_trend_exposure(
            0.05, bandwidth=0.05, leverage_multiple=3.0, policy_mode="gradual"
        )
        == 3.0
    )

    # Monotonicity
    scores = [-0.10, -0.05, -0.02, -0.01, 0.0, 0.01, 0.02, 0.05, 0.10]
    vals = [
        gsa.compute_sma_trend_exposure(
            s, bandwidth=0.05, leverage_multiple=3.0, policy_mode="gradual"
        )
        for s in scores
    ]
    assert vals == sorted(vals)

    # Discrete ablation: s < -b -> 0, -b <= s <= b -> 1, s > b -> k
    assert (
        gsa.compute_sma_trend_exposure(
            -0.020001, bandwidth=0.02, leverage_multiple=2.0, policy_mode="discrete"
        )
        == 0.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            -0.02, bandwidth=0.02, leverage_multiple=2.0, policy_mode="discrete"
        )
        == 1.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            0.0, bandwidth=0.02, leverage_multiple=2.0, policy_mode="discrete"
        )
        == 1.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            0.02, bandwidth=0.02, leverage_multiple=2.0, policy_mode="discrete"
        )
        == 1.0
    )
    assert (
        gsa.compute_sma_trend_exposure(
            0.020001, bandwidth=0.02, leverage_multiple=2.0, policy_mode="discrete"
        )
        == 2.0
    )


def test_gradual_sma_config_validation_and_rejection() -> None:
    gsa = _require_gsa()
    with pytest.raises(ContractValidationError):
        gsa.GradualSMAConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            fast_window=20,
            slow_window=20,
            bandwidth=0.02,
            leverage_multiple=2.0,
        )
    with pytest.raises(ContractValidationError):
        gsa.GradualSMAConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            fast_window=10,
            slow_window=250,
            bandwidth=0.0,
            leverage_multiple=2.0,
        )
    with pytest.raises(ContractValidationError):
        gsa.GradualSMAConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            fast_window=10,
            slow_window=250,
            bandwidth=0.02,
            leverage_multiple=2.0,
            policy_mode="invalid",
        )
    with pytest.raises(ContractValidationError):
        gsa.GradualSMAConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            fast_window=10,
            slow_window=250,
            bandwidth=0.02,
            leverage_multiple=2.0,
            rebalance_frequency="quarterly",
        )


def test_raw_split_aware_sma_consistency_and_double_adjust_rejection() -> None:
    gsa = _require_gsa()
    days = _trading_days(date(2024, 1, 2), 10)
    # Constant economic value: 100 before split, 25 after 4:1 split at idx 5
    rows = [
        (d, 100.0 if i < 5 else 25.0, 0.0, 4.0 if i == 5 else 1.0)
        for i, d in enumerate(days)
    ]
    md_raw = _md(
        "0050.TW",
        tuple(rows),
        adjustment_semantics="unadjusted_close",
        currency="TWD",
    )
    est = gsa.CausalSmaTrendEstimator(
        signal_instrument="0050.TW",
        fast_window=2,
        slow_window=5,
        bandwidth=0.02,
        leverage_multiple=2.0,
        policy_mode="gradual",
        split_mode="raw_split_aware",
    )
    series = est.estimate_series(md_raw, session_dates=tuple(days))
    for i in range(4, len(days)):
        assert series[days[i]].trend_score == pytest.approx(0.0, abs=1e-12)
        assert series[days[i]].target_nominal_exposure == pytest.approx(1.0, abs=1e-12)

    md_adj = _md("SPY", tuple(rows), adjustment_semantics="split_adjusted")
    with pytest.raises(ContractValidationError):
        est.estimate_series(md_adj, session_dates=tuple(days))


def test_period_end_close_on_observed_union_rejected() -> None:
    gsa = _require_gsa()
    days = tuple(_trading_days(date(2024, 1, 2), 15))
    rows = tuple((d, 100.0 + i, 0.0, 1.0) for i, d in enumerate(days))
    pmd = PortfolioMarketData(
        portfolio_id="obs-union",
        assets={"SPY": _md("SPY", rows), "SSO": _md("SSO", rows)},
        execution_prices={
            "SPY": _md("SPY", rows, price_field="Open"),
            "SSO": _md("SSO", rows, price_field="Open"),
        },
        calendar=days,
        calendar_id="observed-union",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    win = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "SPY": days[0] - timedelta(days=1),
            "SSO": days[0] - timedelta(days=1),
        },
    )
    cfg = gsa.GradualSMAConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        fast_window=2,
        slow_window=5,
        bandwidth=0.02,
        leverage_multiple=2.0,
        rebalance_frequency="weekly",
        rebalance_timing="period_end_close",
    )
    strat = gsa.GradualSMAStrategy(allocation_config=cfg)
    with pytest.raises(ContractValidationError):
        strat.run(pmd, win)


def test_non_empty_prediction_batch_rejected() -> None:
    gsa = _require_gsa()
    days = tuple(_trading_days(date(2024, 1, 2), 10))
    rows = tuple((d, 100.0 + i, 0.0, 1.0) for i, d in enumerate(days))
    pmd = PortfolioMarketData(
        portfolio_id="pred-rej",
        assets={"SPY": _md("SPY", rows), "SSO": _md("SSO", rows)},
        execution_prices={
            "SPY": _md("SPY", rows, price_field="Open"),
            "SSO": _md("SSO", rows, price_field="Open"),
        },
        calendar=days,
        calendar_id="test-cal",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    win = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={
            "SPY": days[0] - timedelta(days=1),
            "SSO": days[0] - timedelta(days=1),
        },
    )
    cfg = gsa.GradualSMAConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        fast_window=2,
        slow_window=5,
        bandwidth=0.02,
        leverage_multiple=2.0,
        rebalance_frequency="daily",
    )
    strat = gsa.GradualSMAStrategy(allocation_config=cfg)
    pred = PredictionBatch(
        predictions=(
            Prediction(
                prediction_id="p1",
                method_id="always_up",
                variant_id="baseline",
                instrument="SPY",
                decision_time=days[0],
                information_cutoff=days[0],
                training_cutoff=days[0] - timedelta(days=1),
                target_start=days[1],
                target_end=days[2],
                prediction_type="direction",
                prediction_value=1,
                reliability=ReliabilityEstimate(
                    name="p1",
                    value=1.0,
                    unit="fixed",
                ),
            ),
        ),
        selections=(
            Selection(
                prediction_id="p1",
                status=SelectionStatus.ACCEPTED,
                reason="always_accept",
            ),
        ),
    )
    with pytest.raises(ContractValidationError):
        strat.run(pmd, win, predictions={"SPY": pred})


@pytest.mark.requirement("SP-064")
def test_gradual_sma_parameter_hash_determinism_and_sensitivity() -> None:
    runner = _require_gsa_runner()
    kwargs = {
        "base_instrument": "SPY",
        "leveraged_instrument": "SSO",
        "leverage_multiple": 2.0,
        "sma_pairs": [(10, 250), (20, 200)],
        "bandwidths": [0.02, 0.05, 0.10],
        "policy_modes": ["gradual", "discrete"],
        "rebalance_frequencies": ["daily", "weekly", "monthly"],
        "rebalance_timing": "auto",
        "rebalance_tolerance": 0.0,
        "initial_capital": 100000.0,
        "contribution_amount": 10000.0,
        "contribution_day": 1,
        "non_trading_day_rule": "next_trading_day",
        "buy_fee_bps": 0.0,
        "sell_fee_bps": 0.0,
        "min_fee": 0.0,
        "sell_tax_bps": 0.0,
        "slippage_bps": 0.0,
        "dividend_mode": "cash",
        "apply_splits": False,
        "price_column": "Close",
        "execution_price_column": "Open",
    }
    h1 = runner.compute_gradual_sma_parameter_hash(**kwargs)
    h2 = runner.compute_gradual_sma_parameter_hash(**kwargs)
    assert h1 == h2
    assert len(h1) == 64

    h_diff_bw = runner.compute_gradual_sma_parameter_hash(
        **{**kwargs, "bandwidths": [0.02, 0.05]}
    )
    assert h_diff_bw != h1

    h_diff_policy = runner.compute_gradual_sma_parameter_hash(
        **{**kwargs, "policy_modes": ["gradual"]}
    )
    assert h_diff_policy != h1
