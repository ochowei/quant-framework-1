"""Acceptance and unit tests for SP-061 volatility targeting and SP-062 study runner."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.util
import json
import math
import statistics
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
from selective_prediction.portfolio_evaluation import PortfolioEvaluator
from selective_prediction.portfolio_strategy import (
    CashFlowScheduleConfig,
    ExecutionConfig,
)

FEATURE = "../features/volatility-targeting.feature"


def _require_vt():
    spec = importlib.util.find_spec("selective_prediction.volatility_targeting")
    assert spec is not None, (
        "selective_prediction.volatility_targeting is not implemented"
    )
    return importlib.import_module("selective_prediction.volatility_targeting")


def _require_vt_runner():
    spec = importlib.util.find_spec("selective_prediction.volatility_targeting_runner")
    assert spec is not None, (
        "selective_prediction.volatility_targeting_runner is not implemented"
    )
    return importlib.import_module("selective_prediction.volatility_targeting_runner")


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
        snapshot_id="syn-vt",
        member=f"etfs/{instrument}.csv",
        input_sha256="e" * 64,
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
    "Volatility targeting scales nominal exposure across weekly and monthly schedules without lookahead",
)
@pytest.mark.requirement("SP-061")
def test_bdd_vt_weekly_monthly_scaling():
    pass


@given(
    "a two-asset portfolio with base and leveraged ETFs across calendar boundaries",
    target_fixture="vt_ctx",
)
def given_two_asset_vt_portfolio():
    days = _trading_days(date(2024, 1, 2), 65)
    base_rows = []
    lev_rows = []
    p_base = 100.0
    p_lev = 50.0
    for idx, d in enumerate(days):
        ret = 0.012 if idx % 2 == 0 else -0.008
        if idx > 0:
            p_base *= 1.0 + ret
            p_lev *= 1.0 + 2.0 * ret
        base_rows.append((d, p_base, 0.0, 0.0))
        lev_rows.append((d, p_lev, 0.0, 0.0))
    return {
        "days": days,
        "base_rows": tuple(base_rows),
        "lev_rows": tuple(lev_rows),
    }


@when(
    parsers.parse(
        "VolatilityTargetingStrategy runs with rebalance frequency {frequency}"
    )
)
def when_vt_runs_with_frequency(vt_ctx, frequency: str):
    vt = _require_vt()
    base_md = _md("SPY", vt_ctx["base_rows"])
    lev_md = _md("SSO", vt_ctx["lev_rows"])
    pmd = PortfolioMarketData(
        portfolio_id="vt-bdd",
        assets={"SPY": base_md, "SSO": lev_md},
        calendar=tuple(vt_ctx["days"]),
        calendar_id="explicit-syn",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        target_volatility=0.15,
        lookback_window=20,
        leverage_multiple=2.0,
        rebalance_frequency=frequency,
        rebalance_timing="period_end_close",
    )
    strat = vt.VolatilityTargetingStrategy(
        strategy_id=f"vt_{frequency}",
        initial_capital=100000.0,
        allocation_config=cfg,
        execution_config=ExecutionConfig(),
    )
    window = CommonEvaluationWindow(
        start=vt_ctx["days"][0],
        end=vt_ctx["days"][-1],
        training_cutoffs={
            "SPY": vt_ctx["days"][0] - timedelta(days=1),
            "SSO": vt_ctx["days"][0] - timedelta(days=1),
        },
    )
    vt_ctx["result"] = strat.run(pmd, window)
    vt_ctx["cfg"] = cfg
    vt_ctx["pmd"] = pmd
    vt_ctx["strat"] = strat


@then("daily volatility uses sample standard deviation ddof=1 annualized by sqrt(252)")
def then_vol_uses_ddof1_sqrt252(vt_ctx):
    res = vt_ctx["result"]
    snap_idx = 25
    snap = res.snapshots[snap_idx]
    closes = [r[1] for r in vt_ctx["base_rows"][: snap_idx + 1]]
    rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
    expected_vol = statistics.stdev(rets[-20:]) * math.sqrt(252.0)
    assert snap.diagnostics["estimated_volatility"] == pytest.approx(
        expected_vol, rel=1e-12, abs=1e-12
    )


@then("target nominal exposure clips to [0, k] and maps over allocatable equity")
def then_target_exposure_clips_and_maps(vt_ctx):
    res = vt_ctx["result"]
    for snap in res.snapshots:
        e_t = snap.diagnostics["target_nominal_exposure"]
        assert 0.0 <= e_t <= 2.0 + 1e-12
        w_base = snap.positions["SPY"].target_weight
        w_lev = snap.positions["SSO"].target_weight
        assert w_base >= 0.0 and w_lev >= 0.0
        assert w_base + w_lev <= 1.0 + 1e-9


@then(
    "decisions form at close and execute at the next tradable session without future leakage"
)
def then_decisions_causal(vt_ctx):
    res = vt_ctx["result"]
    for tr in res.trades:
        if tr.reason != "initial_allocation":
            assert tr.decision_date < tr.execution_date
    # Perturb last 5 days and confirm earlier snapshots/decisions are identical
    _require_vt()
    pert_base = list(vt_ctx["base_rows"])
    for idx in range(len(pert_base) - 5, len(pert_base)):
        d, p, div, sp = pert_base[idx]
        pert_base[idx] = (d, p * 1.4, div, sp)
    pmd2 = PortfolioMarketData(
        portfolio_id="vt-bdd",
        assets={
            "SPY": _md("SPY", tuple(pert_base)),
            "SSO": _md("SSO", vt_ctx["lev_rows"]),
        },
        calendar=tuple(vt_ctx["days"]),
        calendar_id="explicit-syn",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    res2 = vt_ctx["strat"].run(
        pmd2,
        CommonEvaluationWindow(
            start=vt_ctx["days"][0],
            end=vt_ctx["days"][-1],
            training_cutoffs={
                "SPY": vt_ctx["days"][0] - timedelta(days=1),
                "SSO": vt_ctx["days"][0] - timedelta(days=1),
            },
        ),
    )
    cutoff = len(vt_ctx["days"]) - 6
    for s1, s2 in zip(res.snapshots[:cutoff], res2.snapshots[:cutoff], strict=True):
        assert (
            s1.diagnostics["estimated_volatility"]
            == s2.diagnostics["estimated_volatility"]
        )
        assert (
            s1.diagnostics["target_nominal_exposure"]
            == s2.diagnostics["target_nominal_exposure"]
        )


@scenario(
    FEATURE,
    "Zero volatility, warmup, and missing observations fall back without raising leverage to k",
)
@pytest.mark.requirement("SP-061")
def test_bdd_vt_anomalies_and_recovery():
    pass


@given(
    "a base signal series containing warmup sessions, zero-volatility segments, and missing expected-session prices",
    target_fixture="anom_ctx",
)
def given_anomaly_series():
    days = _trading_days(date(2024, 1, 2), 35)
    base_rows = []
    lev_rows = []
    for idx, d in enumerate(days):
        # Days 0..10: constant 100.0 (zero volatility after warmup if window=5)
        if idx <= 12:
            p_base = 100.0
            p_lev = 50.0
        elif idx == 18:
            # Missing expected session for base
            p_base = None
            p_lev = 55.0
        else:
            p_base = 100.0 + (idx - 12) * (1.2 if idx % 2 == 0 else -0.5)
            p_lev = 50.0 + (idx - 12) * (2.4 if idx % 2 == 0 else -1.0)
        if p_base is not None:
            base_rows.append((d, p_base, 0.0, 0.0))
        lev_rows.append((d, p_lev, 0.0, 0.0))
    return {"days": days, "base_rows": tuple(base_rows), "lev_rows": tuple(lev_rows)}


@when("VolatilityTargetingStrategy runs across those anomalies and subsequent recovery")
def when_vt_runs_anomalies(anom_ctx):
    vt = _require_vt()
    pmd = PortfolioMarketData(
        portfolio_id="vt-anom",
        assets={
            "SPY": _md("SPY", anom_ctx["base_rows"]),
            "SSO": _md("SSO", anom_ctx["lev_rows"]),
        },
        calendar=tuple(anom_ctx["days"]),
        calendar_id="explicit-syn",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        target_volatility=0.15,
        lookback_window=5,
        leverage_multiple=2.0,
        rebalance_frequency="weekly",
        rebalance_timing="period_end_close",
    )
    strat = vt.VolatilityTargetingStrategy(
        strategy_id="vt_anom",
        initial_capital=100000.0,
        allocation_config=cfg,
    )
    anom_ctx["result"] = strat.run(
        pmd,
        CommonEvaluationWindow(
            start=anom_ctx["days"][0],
            end=anom_ctx["days"][-1],
            training_cutoffs={
                "SPY": anom_ctx["days"][0] - timedelta(days=1),
                "SSO": anom_ctx["days"][0] - timedelta(days=1),
            },
        ),
    )


@then(
    "warmup, zero-volatility, and missing sessions retain the prior valid target exposure or 1x fallback"
)
def then_anomalies_retain_fallback(anom_ctx):
    res = anom_ctx["result"]
    # Warmup & zero-vol early sessions must be 1.0, never 2.0
    for snap in res.snapshots[:12]:
        assert snap.diagnostics["target_nominal_exposure"] == pytest.approx(1.0)
        assert snap.diagnostics["fallback_reason"] in ("warmup", "zero_volatility")
    missing_snap = res.snapshots[18]
    assert missing_snap.diagnostics["fallback_reason"] == "missing_or_invalid_price"


@then(
    "normal exposure sizing resumes automatically only after L consecutive valid returns following a missing session"
)
def then_recovery_resumes(anom_ctx):
    res = anom_ctx["result"]
    # Missing session at idx=18; recovery requires L=5 consecutive returns (6 valid prices: idx 19..24)
    for idx in range(19, 24):
        assert res.snapshots[idx].diagnostics["fallback_reason"] == "warmup"
    assert res.snapshots[24].diagnostics["fallback_reason"] is None
    last_snap = res.snapshots[-1]
    assert last_snap.diagnostics["fallback_reason"] is None
    assert last_snap.diagnostics["estimated_volatility"] > 0.0


@then(
    "normal market closures and zero-volatility sessions do not reset the consecutive return buffer"
)
def then_closures_and_zero_vol_do_not_reset(anom_ctx):
    res = anom_ctx["result"]
    # idx 5..12 are zero-volatility after L=5 warmup; buffer stays full so fallback_reason is zero_volatility
    assert res.snapshots[10].diagnostics["fallback_reason"] == "zero_volatility"
    # Weekends (normal closures) between trading days do not trigger missing_or_invalid_price
    assert all(
        s.diagnostics["fallback_reason"] != "missing_or_invalid_price"
        for i, s in enumerate(res.snapshots)
        if i != 18
    )


@scenario(
    FEATURE,
    "Retained cash dividends, split-aware raw close, active-target DCA, and pending target replacement",
)
@pytest.mark.requirement("SP-061")
def test_bdd_vt_dividends_splits_dca_replacement():
    pass


@given(
    "a two-asset portfolio with monthly DCA inflows, cash dividends under dividend_mode cash, a base split, and a temporary suspension",
    target_fixture="corp_ctx",
)
def given_corp_action_and_suspension_portfolio():
    # Cover 2024-01-25 through 2024-03-15 (two month boundaries + DCA on 2/1 & 3/1)
    days = _trading_days(date(2024, 1, 2), 55)
    base_rows = []
    lev_rows = []
    for idx, d in enumerate(days):
        # 2:1 split on idx == 15 for base
        if idx < 15:
            p_base = 100.0 + (idx % 3) * 1.5
            sp = 0.0
        else:
            p_base = (100.0 + (idx % 3) * 1.5) / 2.0
            sp = 2.0 if idx == 15 else 0.0
        div = 1.0 if idx == 10 else 0.0
        # Suspend leveraged ETF around second month boundary (idx 42..44)
        if 42 <= idx <= 44:
            pass
        else:
            p_lev = 50.0 + (idx % 4) * 2.0
            lev_rows.append((d, p_lev, 0.0, 0.0))
        base_rows.append((d, p_base, div, sp))
    return {"days": days, "base_rows": tuple(base_rows), "lev_rows": tuple(lev_rows)}


@when(
    "VolatilityTargetingStrategy runs through suspension, new decision formation, and resumption"
)
def when_vt_runs_corp_and_suspension(corp_ctx):
    vt = _require_vt()
    pmd = PortfolioMarketData(
        portfolio_id="vt-corp",
        assets={
            "0050.TW": _md(
                "0050.TW",
                corp_ctx["base_rows"],
                adjustment_semantics="unadjusted_close",
                currency="TWD",
            ),
            "00631L.TW": _md(
                "00631L.TW",
                corp_ctx["lev_rows"],
                adjustment_semantics="unadjusted_close",
                currency="TWD",
            ),
        },
        calendar=tuple(corp_ctx["days"]),
        calendar_id="explicit-tw",
        currency="TWD",
        timezone="Asia/Taipei",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="0050.TW",
        base_instrument="0050.TW",
        leveraged_instrument="00631L.TW",
        target_volatility=0.15,
        lookback_window=10,
        leverage_multiple=2.0,
        rebalance_frequency="weekly",
        rebalance_timing="period_end_close",
        signal_split_mode="raw_split_aware",
    )
    strat = vt.VolatilityTargetingStrategy(
        strategy_id="vt_corp",
        initial_capital=100000.0,
        allocation_config=cfg,
        execution_config=ExecutionConfig(dividend_mode="cash", apply_splits=True),
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=10000.0,
            frequency="monthly",
            day_of_month=1,
        ),
    )
    corp_ctx["result"] = strat.run(
        pmd,
        CommonEvaluationWindow(
            start=corp_ctx["days"][0],
            end=corp_ctx["days"][-1],
            training_cutoffs={
                "0050.TW": corp_ctx["days"][0] - timedelta(days=1),
                "00631L.TW": corp_ctx["days"][0] - timedelta(days=1),
            },
        ),
    )


@then(
    "cash dividends remain isolated in retained dividend cash outside allocatable equity"
)
def then_retained_dividend_cash_isolated(corp_ctx):
    res = corp_ctx["result"]
    final_snap = res.snapshots[-1]
    assert final_snap.diagnostics["retained_dividend_cash"] > 0.0
    assert final_snap.diagnostics["allocatable_equity"] == pytest.approx(
        final_snap.total_equity - final_snap.diagnostics["retained_dividend_cash"]
    )


@then(
    "non-rebalance DCA inflows allocate using the currently active target weights rather than an unexecuted pending target"
)
def then_dca_uses_active_target(corp_ctx):
    res = corp_ctx["result"]
    assert any(tr.reason == "cash_flow_buy_only" for tr in res.trades)
    for snap in res.snapshots:
        assert snap.cash >= -1e-9
        assert "allocatable_target_nominal_exposure" in snap.diagnostics
        assert "actual_nominal_exposure" in snap.diagnostics


@then(
    "a newer rebalance decision replaces an unexecuted pending target while recording the replaced decision date"
)
def then_pending_replacement_recorded(corp_ctx):
    res = corp_ctx["result"]
    assert len(res.decisions) == len(res.snapshots)
    assert all(
        "replaced_pending_decision_date" in snap.diagnostics for snap in res.snapshots
    )


@then(
    "diagnostics explicitly separate candidate, pending, active, and actual nominal exposure"
)
def then_four_state_diagnostics_separated(corp_ctx):
    res = corp_ctx["result"]
    for snap in res.snapshots:
        diag = snap.diagnostics
        assert "candidate_target_nominal_exposure" in diag
        assert "pending_target_nominal_exposure" in diag
        assert "active_target_nominal_exposure" in diag
        assert "actual_nominal_exposure" in diag
        assert "is_rebalance_decision_day" in diag


@scenario(
    FEATURE,
    "Volatility targeting comparison runner evaluates parameter combinations with continuous Research and Out-of-Sample periods",
)
@pytest.mark.requirement("SP-062")
def test_bdd_vt_runner():
    pass


@given(
    "verified synthetic base and leveraged Snapshot inputs across Research and Out-of-Sample windows",
    target_fixture="runner_ctx",
)
def given_runner_snapshots(tmp_path: Path):
    days = _trading_days(date(2024, 1, 2), 90)
    base_rows = []
    lev_rows = []
    p_base = 100.0
    p_lev = 50.0
    for idx, d in enumerate(days):
        ret = 0.01 if idx % 3 != 0 else -0.012
        if idx > 0:
            p_base *= 1.0 + ret
            p_lev *= 1.0 + 2.0 * ret
        base_rows.append((d.isoformat(), p_base, p_base, 0.0, 0.0))
        lev_rows.append((d.isoformat(), p_lev, p_lev, 0.0, 0.0))
    b_csv, b_man, b_mem = _write_verified_csv_snapshot(tmp_path, "SPY", base_rows)
    l_csv, l_man, l_mem = _write_verified_csv_snapshot(tmp_path, "SSO", lev_rows)
    cal_path = tmp_path / "calendar.json"
    cal_path.write_text(json.dumps([d.isoformat() for d in days]), encoding="utf-8")
    cal_sha = hashlib.sha256(cal_path.read_bytes()).hexdigest()
    return {
        "days": days,
        "tmp_path": tmp_path,
        "base": (b_csv, b_man, b_mem),
        "lev": (l_csv, l_man, l_mem),
        "cal_path": cal_path,
        "cal_sha": cal_sha,
    }


@when(
    "the volatility targeting runner executes dynamic parameter combinations and baselines"
)
def when_vt_runner_executes(runner_ctx):
    runner = _require_vt_runner()
    days = runner_ctx["days"]
    out_dir = runner_ctx["tmp_path"] / "vt_out"
    runner_ctx["summary"] = runner.run_volatility_targeting_study(
        signal_prices=runner_ctx["base"][0],
        signal_manifest=runner_ctx["base"][1],
        signal_member=runner_ctx["base"][2],
        signal_instrument="SPY",
        base_prices=runner_ctx["base"][0],
        base_manifest=runner_ctx["base"][1],
        base_member=runner_ctx["base"][2],
        base_instrument="SPY",
        leveraged_prices=runner_ctx["lev"][0],
        leveraged_manifest=runner_ctx["lev"][1],
        leveraged_member=runner_ctx["lev"][2],
        leveraged_instrument="SSO",
        target_volatilities=(0.15,),
        lookback_windows=(20,),
        rebalance_frequencies=("weekly", "monthly"),
        leverage_multiple=2.0,
        research_start=days[25],
        research_end=days[60],
        start=days[61],
        end=days[-1],
        calendar=runner_ctx["cal_path"],
        calendar_sha256=runner_ctx["cal_sha"],
        calendar_mode="explicit",
        output_dir=out_dir,
    )
    runner_ctx["out_dir"] = out_dir


@then(
    "Research, Out-of-Sample, and Full Simulation Period metrics and baseline comparisons are reported against 100/0 base Buy and Hold"
)
def then_runner_reports_three_periods(runner_ctx):
    summary = runner_ctx["summary"]
    assert summary["strategy_count"] == 3  # base B&H + 2 VT strategies
    for period in ("research", "oos", "full"):
        assert period in summary["periods"]
    assert (runner_ctx["out_dir"] / "run.json").is_file()
    assert (runner_ctx["out_dir"] / "metrics.csv").is_file()
    assert (runner_ctx["out_dir"] / "comparison.json").is_file()


@then(
    "volatility targeting diagnostics distinguish candidate, active, and actual nominal exposure from portfolio gross exposure"
)
def then_runner_diagnostics_present(runner_ctx):
    summary = runner_ctx["summary"]
    vt_entries = [
        row for row in summary["metrics_rows"] if row["strategy"].startswith("vt_")
    ]
    assert len(vt_entries) == 6  # 2 strategies x 3 periods
    for row in vt_entries:
        assert "mean_candidate_target_nominal_exposure" in row
        assert "mean_active_target_nominal_exposure" in row
        assert "mean_actual_nominal_exposure" in row
        assert "exposure_deviation_vs_active" in row
        assert "exposure_deviation_vs_candidate" in row
        assert "mean_gross_exposure" in row
        assert "retained_dividend_cash_ratio" in row
        assert "clipped_ratio" in row
        assert "fallback_ratio" in row


# ---------------------------------------------------------------------------
# Direct Unit & Edge-Case Tests (SP-061 & SP-062)
# ---------------------------------------------------------------------------


@pytest.mark.requirement("SP-061")
def test_exposure_to_weight_mapping_boundaries():
    vt = _require_vt()
    w0 = vt.compute_target_weights_from_exposure(
        0.0, base_instrument="SPY", leveraged_instrument="SSO", leverage_multiple=2.0
    )
    assert w0 == {"SPY": 0.0, "SSO": 0.0}

    w1 = vt.compute_target_weights_from_exposure(
        1.0, base_instrument="SPY", leveraged_instrument="SSO", leverage_multiple=2.0
    )
    assert w1 == {"SPY": 1.0, "SSO": 0.0}

    w15_2x = vt.compute_target_weights_from_exposure(
        1.5, base_instrument="SPY", leveraged_instrument="SSO", leverage_multiple=2.0
    )
    assert w15_2x["SPY"] == pytest.approx(0.5)
    assert w15_2x["SSO"] == pytest.approx(0.5)

    w2_2x = vt.compute_target_weights_from_exposure(
        2.0, base_instrument="SPY", leveraged_instrument="SSO", leverage_multiple=2.0
    )
    assert w2_2x == {"SPY": 0.0, "SSO": 1.0}

    w2_3x = vt.compute_target_weights_from_exposure(
        2.0, base_instrument="SPY", leveraged_instrument="UPRO", leverage_multiple=3.0
    )
    assert w2_3x["SPY"] == pytest.approx(0.5)
    assert w2_3x["UPRO"] == pytest.approx(0.5)

    w3_3x = vt.compute_target_weights_from_exposure(
        3.0, base_instrument="SPY", leveraged_instrument="UPRO", leverage_multiple=3.0
    )
    assert w3_3x == {"SPY": 0.0, "UPRO": 1.0}


@pytest.mark.requirement("SP-061")
def test_invalid_config_and_signal_rejection():
    vt = _require_vt()
    with pytest.raises(ContractValidationError):
        vt.VolatilityTargetingConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            target_volatility=0.0,
            lookback_window=20,
            leverage_multiple=2.0,
        )
    with pytest.raises(ContractValidationError):
        vt.VolatilityTargetingConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            target_volatility=0.15,
            lookback_window=1,
            leverage_multiple=2.0,
        )
    with pytest.raises(ContractValidationError):
        vt.VolatilityTargetingConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            target_volatility=0.15,
            lookback_window=20,
            leverage_multiple=1.0,
        )
    with pytest.raises(ContractValidationError):
        vt.VolatilityTargetingConfig(
            signal_instrument="SPY",
            base_instrument="SPY",
            leveraged_instrument="SSO",
            target_volatility=0.15,
            lookback_window=20,
            leverage_multiple=2.0,
            rebalance_frequency="quarterly",
        )


@pytest.mark.requirement("SP-061")
def test_rejects_period_end_close_on_observed_union():
    vt = _require_vt()
    days = _trading_days(date(2024, 1, 2), 30)
    rows = tuple((d, 100.0 + i, 0.0, 0.0) for i, d in enumerate(days))
    pmd = PortfolioMarketData(
        portfolio_id="vt-union",
        assets={"SPY": _md("SPY", rows), "SSO": _md("SSO", rows)},
        calendar=tuple(days),
        calendar_id="observed-union",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        target_volatility=0.15,
        lookback_window=10,
        leverage_multiple=2.0,
        rebalance_frequency="monthly",
        rebalance_timing="period_end_close",
    )
    strat = vt.VolatilityTargetingStrategy(allocation_config=cfg)
    with pytest.raises(ContractValidationError):
        strat.run(
            pmd,
            CommonEvaluationWindow(
                start=days[0],
                end=days[-1],
                training_cutoffs={
                    "SPY": days[0] - timedelta(days=1),
                    "SSO": days[0] - timedelta(days=1),
                },
            ),
        )


@pytest.mark.requirement("SP-061")
def test_rejects_non_empty_prediction_batch():
    vt = _require_vt()
    days = _trading_days(date(2024, 1, 2), 10)
    rows = tuple((d, 100.0 + i, 0.0, 0.0) for i, d in enumerate(days))
    pmd = PortfolioMarketData(
        portfolio_id="vt-pred",
        assets={"SPY": _md("SPY", rows), "SSO": _md("SSO", rows)},
        calendar=tuple(days),
        calendar_id="explicit-syn",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        target_volatility=0.15,
        lookback_window=5,
        leverage_multiple=2.0,
    )
    strat = vt.VolatilityTargetingStrategy(allocation_config=cfg)
    dummy_batch = PredictionBatch(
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
                reason="ok",
            ),
        ),
    )
    with pytest.raises(ContractValidationError):
        strat.run(
            pmd,
            CommonEvaluationWindow(
                start=days[0],
                end=days[-1],
                training_cutoffs={
                    "SPY": days[0] - timedelta(days=1),
                    "SSO": days[0] - timedelta(days=1),
                },
            ),
            predictions={"SPY": dummy_batch},
        )


@pytest.mark.requirement("SP-062")
def test_parameter_hash_determinism_and_PortfolioEvaluator_compatibility():
    vt = _require_vt()
    runner = _require_vt_runner()
    h1 = runner.compute_volatility_targeting_parameter_hash(
        base_instrument="SPY",
        leveraged_instrument="SSO",
        leverage_multiple=2.0,
        target_volatilities=(0.10, 0.15, 0.20),
        lookback_windows=(20, 60, 120),
        rebalance_frequencies=("weekly", "monthly"),
        rebalance_timing="auto",
        rebalance_tolerance=0.0,
        initial_capital=100000.0,
        contribution_amount=10000.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=0.0,
        sell_fee_bps=0.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="cash",
        apply_splits=True,
        price_column="Close",
        execution_price_column="Open",
    )
    h2 = runner.compute_volatility_targeting_parameter_hash(
        base_instrument="SPY",
        leveraged_instrument="SSO",
        leverage_multiple=2.0,
        target_volatilities=(0.10, 0.15, 0.20),
        lookback_windows=(20, 60, 120),
        rebalance_frequencies=("weekly", "monthly"),
        rebalance_timing="auto",
        rebalance_tolerance=0.0,
        initial_capital=100000.0,
        contribution_amount=10000.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=10.0,
        sell_fee_bps=10.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="cash",
        apply_splits=True,
        price_column="Close",
        execution_price_column="Open",
    )
    assert h1 != h2

    # Verify PortfolioEvaluator works on VolatilityTargetingStrategy output
    days = _trading_days(date(2024, 1, 2), 40)
    b_rows = tuple((d, 100.0 + i * 0.5, 0.0, 0.0) for i, d in enumerate(days))
    l_rows = tuple((d, 50.0 + i * 0.5, 0.0, 0.0) for i, d in enumerate(days))
    pmd = PortfolioMarketData(
        portfolio_id="vt-eval",
        assets={"SPY": _md("SPY", b_rows), "SSO": _md("SSO", l_rows)},
        calendar=tuple(days),
        calendar_id="explicit-syn",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        target_volatility=0.15,
        lookback_window=10,
        leverage_multiple=2.0,
    )
    batch = vt.VolatilityTargetingStrategy(allocation_config=cfg).run(
        pmd,
        CommonEvaluationWindow(
            start=days[0],
            end=days[-1],
            training_cutoffs={
                "SPY": days[0] - timedelta(days=1),
                "SSO": days[0] - timedelta(days=1),
            },
        ),
    )
    metrics = {
        item.name: item.value for item in PortfolioEvaluator().evaluate(batch).items
    }
    assert metrics["final_equity"] > 0.0
    assert metrics["twr"] is not None


@pytest.mark.requirement("SP-061")
def test_r03_missing_price_resets_return_buffer_and_requires_L_plus_1_consecutive_prices():
    vt = _require_vt()
    days = _trading_days(date(2024, 1, 2), 20)
    rows = []
    for idx, d in enumerate(days):
        if idx == 8:
            continue  # Missing expected trading session after L=5 is already filled
        p = 100.0 + (idx * 1.1 if idx % 2 == 0 else -idx * 0.4)
        rows.append((d, p, 0.0, 0.0))
    est = vt.CausalVolatilityEstimator(
        signal_instrument="SPY",
        target_volatility=0.15,
        lookback_window=5,
        leverage_multiple=2.0,
    )
    res = est.estimate_series(_md("SPY", tuple(rows)), session_dates=tuple(days))
    # Before missing day (idx 7): warmed up with 5 valid returns
    assert res[days[7]].fallback_reason is None
    assert res[days[7]].valid_return_count == 5
    # Missing day (idx 8): buffer reset
    assert res[days[8]].fallback_reason == "missing_or_invalid_price"
    assert res[days[8]].valid_return_count == 0
    # First valid price after gap (idx 9): 0 consecutive returns -> warmup
    assert res[days[9]].fallback_reason == "warmup"
    assert res[days[9]].valid_return_count == 0
    # idx 10..13 (1..4 returns): still warmup (< L=5)
    for k_idx in range(10, 14):
        assert res[days[k_idx]].fallback_reason == "warmup"
        assert res[days[k_idx]].valid_return_count == k_idx - 9
    # idx 14 (6th consecutive valid price = L=5 consecutive valid returns): recovers!
    assert res[days[14]].fallback_reason is None
    assert res[days[14]].valid_return_count == 5
    assert res[days[14]].estimated_volatility > 0.0


@pytest.mark.requirement("SP-061")
def test_r02_four_state_target_exposure_semantics():
    vt = _require_vt()
    days = _trading_days(date(2024, 1, 2), 30)
    b_rows = tuple(
        (d, 100.0 + (i % 2) * 1.5 + i * 0.1, 0.0, 0.0) for i, d in enumerate(days)
    )
    l_rows = tuple(
        (d, 50.0 + (i % 2) * 1.5 + i * 0.1, 0.0, 0.0) for i, d in enumerate(days)
    )
    pmd = PortfolioMarketData(
        portfolio_id="vt-r02",
        assets={"SPY": _md("SPY", b_rows), "SSO": _md("SSO", l_rows)},
        calendar=tuple(days),
        calendar_id="explicit-syn",
        currency="USD",
        timezone="America/New_York",
        periods_per_year=252,
    )
    cfg = vt.VolatilityTargetingConfig(
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        target_volatility=0.15,
        lookback_window=5,
        leverage_multiple=2.0,
        rebalance_frequency="monthly",
        rebalance_timing="period_end_close",
    )
    batch = vt.VolatilityTargetingStrategy(allocation_config=cfg).run(
        pmd,
        CommonEvaluationWindow(
            start=days[0],
            end=days[-1],
            training_cutoffs={
                "SPY": days[0] - timedelta(days=1),
                "SSO": days[0] - timedelta(days=1),
            },
        ),
    )
    # Non-rebalance day before first month end (e.g., idx 6):
    # candidate target is computed, but active_target stays 1.0 and decision is hold_no_rebalance
    s6 = batch.snapshots[6]
    d6 = batch.decisions[6]
    assert s6.diagnostics["is_rebalance_decision_day"] is False
    assert s6.diagnostics["pending_target_nominal_exposure"] is None
    assert s6.diagnostics["active_target_nominal_exposure"] == pytest.approx(1.0)
    assert s6.diagnostics["candidate_target_nominal_exposure"] != pytest.approx(1.0)
    assert d6.reasons["SPY"] == "hold_no_rebalance"
    assert d6.target_weights == {"SPY": 1.0, "SSO": 0.0}
