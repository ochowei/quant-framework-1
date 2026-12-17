"""Acceptance and unit tests for SP-059 periodic rebalancing and SP-060 matrix comparison."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
import selective_prediction.portfolio_strategy as ps_mod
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

FEATURE = "../features/periodic-rebalance.feature"


def _require_periodic_rebalance():
    for attr in ("PeriodicRebalanceConfig", "PeriodicRebalanceStrategy"):
        assert hasattr(ps_mod, attr), f"{attr} is not implemented"
    return ps_mod.PeriodicRebalanceConfig, ps_mod.PeriodicRebalanceStrategy


def _rebalance_runner():
    spec = importlib.util.find_spec("selective_prediction.rebalance_runner")
    assert spec is not None, "selective_prediction.rebalance_runner is not implemented"
    return importlib.import_module("selective_prediction.rebalance_runner")


def _md(
    instrument: str,
    rows: tuple[tuple[date, float, float, float], ...],
    *,
    adjustment_semantics: str = "unadjusted_close",
    price_field: str = "Close",
) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(
            MarketObservation(
                session_date=d,
                price=p,
                dividend=div,
                split_ratio=split,
            )
            for d, p, div, split in rows
        ),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-rebal",
        member=f"assets/{instrument}.csv",
        input_sha256="f" * 64,
        price_field=price_field,
        frequency="daily",
        price_unit="USD",
        adjustment_semantics=adjustment_semantics,
    )


def _write_verified_csv_snapshot(
    tmp_path: Path,
    name: str,
    rows: list[tuple[str, float, float, float, float]],
) -> tuple[Path, Path]:
    csv_path = tmp_path / f"{name}.csv"
    lines = ["Date,Open,Close,Dividends,Stock Splits"]
    for d_str, open_px, close_px, div, split in rows:
        lines.append(f"{d_str},{open_px},{close_px},{div},{split}")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    csv_path.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    manifest_path = tmp_path / f"{name}_manifest.yaml"
    manifest_path.write_text(
        f"id: syn-{name.lower()}\n"
        "dataset_id: market-data-daily\n"
        "source_id: synthetic\n"
        f"sha256: {digest}\n",
        encoding="utf-8",
    )
    return csv_path, manifest_path


# ---------------------------------------------------------------------------
# BDD Scenarios for SP-059 and SP-060
# ---------------------------------------------------------------------------


@scenario(
    FEATURE,
    "Periodic rebalancing executes sell-before-buy across calendar periods without non-rebalance selling",
)
@pytest.mark.requirement("SP-059")
def test_periodic_rebalance_frequencies_scenario():
    pass


@scenario(
    FEATURE,
    "Monthly DCA inflows allocate proportionally on non-rebalance days while retained cash dividends stay out of rebalancing",
)
@pytest.mark.requirement("SP-059")
def test_periodic_rebalance_dca_and_retained_dividends_scenario():
    pass


@scenario(
    FEATURE,
    "Suspended asset defers rebalancing while preserving original decision date and corporate action accounting",
)
@pytest.mark.requirement("SP-059")
def test_periodic_rebalance_suspension_split_scenario():
    pass


@scenario(
    FEATURE,
    "Periodic rebalancing comparison runner evaluates none and periodic schedules with continuous Research and Out-of-Sample periods",
)
@pytest.mark.requirement("SP-060")
def test_periodic_rebalance_runner_scenario(tmp_path):
    pass


@given(
    "a two-asset portfolio with drifting prices across calendar boundaries",
    target_fixture="freq_context",
)
def freq_context():
    # Span across 2025-01 .. 2026-01 covering month, quarter, half-year, and year boundaries.
    days = (
        date(2025, 1, 2),
        date(2025, 1, 31),  # month end (Jan -> Feb)
        date(2025, 2, 3),  # Feb execute
        date(2025, 3, 31),  # quarter end (Q1 -> Q2)
        date(2025, 4, 1),  # Apr execute
        date(2025, 6, 30),  # semiannual end (H1 -> H2)
        date(2025, 7, 1),  # Jul execute
        date(2025, 12, 31),  # annual end (2025 -> 2026)
        date(2026, 1, 2),  # Jan 2026 execute
        date(2026, 1, 5),
    )
    # Asset A drifts up sharply at each period boundary; Asset B stays flat at 100.
    a_prices = (100.0, 120.0, 120.0, 140.0, 140.0, 160.0, 160.0, 200.0, 200.0, 202.0)
    b_prices = (100.0,) * len(days)
    pmd = PortfolioMarketData(
        portfolio_id="freq-test",
        assets={
            "A": _md(
                "A",
                tuple((d, p, 0.0, 1.0) for d, p in zip(days, a_prices, strict=True)),
            ),
            "B": _md(
                "B",
                tuple((d, p, 0.0, 1.0) for d, p in zip(days, b_prices, strict=True)),
            ),
        },
        calendar=days,
        calendar_id="explicit-cal",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
    )
    return pmd, window, days


@when(
    parsers.parse(
        "PeriodicRebalanceStrategy runs with rebalance frequency {frequency}"
    ),
    target_fixture="freq_result",
)
def run_periodic_frequency(freq_context, frequency):
    cfg_cls, strat_cls = _require_periodic_rebalance()
    pmd, window, days = freq_context
    cfg = cfg_cls(
        target_weights={"A": 0.5, "B": 0.5},
        rebalance_frequency=frequency,
    )
    strat = strat_cls(
        strategy_id=f"rebal_{frequency}",
        initial_capital=10000.0,
        allocation_config=cfg,
        execution_config=ps_mod.ExecutionConfig(buy_fee_bps=10.0, sell_fee_bps=10.0),
    )
    return strat.run(pmd, window), frequency, days


@then("initial capital allocates at fixed target weights on the first tradable session")
def check_initial_allocation(freq_result):
    result, _, days = freq_result
    init_trades = [t for t in result.trades if t.execution_date == days[0]]
    assert [(t.instrument, t.side) for t in init_trades] == [
        ("A", "buy"),
        ("B", "buy"),
    ]


def _expected_boundary_pairs(
    days: tuple[date, ...], frequency: str
) -> list[tuple[date, date]]:
    key_fn = {
        "monthly": lambda d: (d.year, d.month),
        "quarterly": lambda d: (d.year, (d.month - 1) // 3 + 1),
        "semiannual": lambda d: (d.year, (d.month - 1) // 6 + 1),
        "annual": lambda d: (d.year,),
    }[frequency]
    return [
        (days[i], days[i + 1])
        for i in range(len(days) - 1)
        if key_fn(days[i + 1]) != key_fn(days[i])
    ]


@then("non-rebalance sessions execute zero cross-asset rebalance trades")
def check_non_rebalance_zero_trades(freq_result):
    result, frequency, days = freq_result
    expected_exec_dates = {
        exec_day for _, exec_day in _expected_boundary_pairs(days, frequency)
    }
    rebalance_trades = [
        t
        for t in result.trades
        if t.execution_date != days[0] and t.reason.startswith("periodic_rebalance")
    ]
    assert {t.execution_date for t in rebalance_trades} == expected_exec_dates
    # No trades on non-rebalance days such as days[1] (Jan 31) or days[9] (Jan 5)
    assert not [t for t in result.trades if t.execution_date in {days[1], days[9]}]


@then(
    parsers.parse(
        "each {frequency} boundary triggers a sell-before-buy rebalance at the next tradable session"
    )
)
def check_sell_before_buy_by_frequency(freq_result, frequency):
    result, _, days = freq_result
    expected_pairs = _expected_boundary_pairs(days, frequency)
    for dec_day, exec_day in expected_pairs:
        day_trades = [t for t in result.trades if t.execution_date == exec_day]
        assert len(day_trades) == 2
        assert day_trades[0].side == "sell"
        assert day_trades[0].instrument == "A"
        assert day_trades[1].side == "buy"
        assert day_trades[1].instrument == "B"
        assert all(t.decision_date == dec_day for t in day_trades)


@given(
    "a two-asset portfolio with monthly DCA contributions and cash dividends under dividend_mode cash",
    target_fixture="dca_rebal_context",
)
def dca_rebal_context():
    # Feb 3 -> DCA non-rebalance day; Feb 10 -> cash dividend; Mar 31 -> Q1 end + DCA Apr 1!
    days = (
        date(2025, 1, 2),
        date(2025, 2, 3),  # Feb 1 Sat -> DCA arrives Feb 3, executes Feb 4 (buy-only)
        date(2025, 2, 4),
        date(2025, 2, 10),  # A pays $10 dividend/share
        date(2025, 3, 31),  # Q1 end -> rebalance decision
        date(2025, 4, 1),  # Apr 1 DCA arrives AND Q1 rebalance executes!
        date(2025, 4, 2),
    )
    a_rows = (
        (days[0], 100.0, 0.0, 1.0),
        (days[1], 150.0, 0.0, 1.0),  # A drifted up! DCA must NOT sell A
        (days[2], 150.0, 0.0, 1.0),
        (days[3], 150.0, 10.0, 1.0),  # $10 dividend per share of A
        (days[4], 150.0, 0.0, 1.0),
        (days[5], 150.0, 0.0, 1.0),
        (days[6], 150.0, 0.0, 1.0),
    )
    b_rows = tuple((d, 100.0, 0.0, 1.0) for d in days)
    pmd = PortfolioMarketData(
        portfolio_id="dca-rebal",
        assets={"A": _md("A", a_rows), "B": _md("B", b_rows)},
        calendar=days,
        calendar_id="explicit-cal",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
    )
    return pmd, window, days


@when(
    "PeriodicRebalanceStrategy runs with quarterly rebalancing",
    target_fixture="dca_rebal_result",
)
def run_quarterly_dca_rebal(dca_rebal_context):
    cfg_cls, strat_cls = _require_periodic_rebalance()
    pmd, window, days = dca_rebal_context
    cfg = cfg_cls(target_weights={"A": 0.5, "B": 0.5}, rebalance_frequency="quarterly")
    strat = strat_cls(
        strategy_id="rebal_q_dca",
        initial_capital=10000.0,
        allocation_config=cfg,
        execution_config=ps_mod.ExecutionConfig(dividend_mode="cash"),
        cash_flow_schedule=ps_mod.CashFlowScheduleConfig(
            contribution_amount=1000.0,
            frequency="monthly",
            day_of_month=1,
            non_trading_day_rule="next_trading_day",
        ),
    )
    return strat.run(pmd, window), days


@then(
    "non-rebalance monthly DCA inflows buy proportionally without selling overweight holdings"
)
def check_non_rebalance_dca_buy_only(dca_rebal_result):
    result, days = dca_rebal_result
    # Jan 2 DCA executes Jan 3? No, days[1] is Feb 3.
    # Jan 2 has DCA (since Jan 1 holiday -> Jan 2 next trading day) -> executes Feb 3!
    # Feb 3 has DCA -> executes Feb 4!
    feb3_trades = [t for t in result.trades if t.execution_date == days[1]]
    feb4_trades = [t for t in result.trades if t.execution_date == days[2]]
    assert all(t.side == "buy" for t in feb3_trades + feb4_trades)
    assert [(t.instrument, t.notional) for t in feb4_trades] == [
        ("A", pytest.approx(500.0)),
        ("B", pytest.approx(500.0)),
    ]


@then(
    "cash dividends remain in retained dividend cash without reinvestment during rebalancing"
)
def check_retained_dividend_cash_isolated(dca_rebal_result):
    result, days = dca_rebal_result
    snaps = {s.session_date: s for s in result.snapshots}
    div_amount = snaps[days[3]].dividend_income
    assert div_amount > 0.0
    # After Apr 1 rebalance, retained dividend cash stays intact in cash and total_equity
    apr1 = snaps[days[5]]
    assert apr1.diagnostics["retained_dividend_cash"] == pytest.approx(div_amount)
    assert apr1.cash == pytest.approx(div_amount)
    assert apr1.diagnostics["tradable_cash"] == pytest.approx(0.0, abs=1e-7)


@then(
    "same-day DCA inflows and periodic rebalances execute in a single pass without duplicate deployment"
)
def check_same_day_dca_rebalance_no_double_deploy(dca_rebal_result):
    result, days = dca_rebal_result
    # Apr 1 receives $1000 DCA and executes Q1 rebalance in one pass; Apr 2 has zero trades!
    apr1_trades = [t for t in result.trades if t.execution_date == days[5]]
    apr2_trades = [t for t in result.trades if t.execution_date == days[6]]
    assert len(apr1_trades) == 2
    assert apr2_trades == []


@given(
    "a two-asset portfolio where one asset is temporarily suspended across a rebalance boundary and undergoes a split",
    target_fixture="susp_context",
)
def susp_context():
    days = (
        date(2025, 1, 2),
        date(2025, 1, 31),  # month end -> rebalance decision
        date(2025, 2, 3),  # B suspended on Feb 3 and Feb 4 (split 2:1 on Feb 4)
        date(
            2025, 2, 4
        ),  # B resumes on Feb 5? Let's suspend Feb 3, split Feb 4, resume Feb 5!
        date(2025, 2, 5),
    )
    a_md = _md(
        "A",
        (
            (days[0], 100.0, 0.0, 1.0),
            (days[1], 120.0, 0.0, 1.0),
            (days[2], 120.0, 0.0, 1.0),
            (days[3], 120.0, 0.0, 1.0),
            (days[4], 120.0, 0.0, 1.0),
        ),
    )
    b_md = _md(
        "B",
        (
            (days[0], 100.0, 0.0, 1.0),
            (days[1], 100.0, 0.0, 1.0),
            # Feb 3 (days[2]) and Feb 4 (days[3]) missing; Feb 5 resumes with 2:1 split at px 50
            (days[4], 50.0, 0.0, 2.0),
        ),
    )
    pmd = PortfolioMarketData(
        portfolio_id="susp-rebal",
        assets={"A": a_md, "B": b_md},
        calendar=days,
        calendar_id="explicit-cal",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
    )
    return pmd, window, days


@when(
    "PeriodicRebalanceStrategy runs through resumption",
    target_fixture="susp_result",
)
def run_susp_rebal(susp_context):
    cfg_cls, strat_cls = _require_periodic_rebalance()
    pmd, window, days = susp_context
    cfg = cfg_cls(target_weights={"A": 0.5, "B": 0.5}, rebalance_frequency="monthly")
    strat = strat_cls(
        strategy_id="rebal_susp",
        initial_capital=10000.0,
        allocation_config=cfg,
        execution_config=ps_mod.ExecutionConfig(apply_splits=True),
    )
    return strat.run(pmd, window), days


@then("unavailable trades defer without inventing cash or exceeding gross exposure")
def check_susp_deferral(susp_result):
    result, days = susp_result
    # Feb 3: A sells excess, B is non-tradable so B buy defers. Feb 4: B still missing -> no trade.
    assert not [
        t
        for t in result.trades
        if t.instrument == "B" and t.execution_date in days[2:4]
    ]
    assert all(
        s.cash >= -1e-9 and s.gross_exposure <= 1.0 + 1e-6 for s in result.snapshots
    )


@then("deferred trades retain their original decision date upon resumption")
def check_susp_decision_date(susp_result):
    result, days = susp_result
    resumed_b = [
        t for t in result.trades if t.instrument == "B" and t.execution_date == days[4]
    ]
    assert len(resumed_b) == 1
    assert resumed_b[0].decision_date == days[1]
    assert result.snapshots[-1].positions["B"].quantity == pytest.approx(110.0)


@given(
    "verified synthetic base and leveraged Snapshot inputs across Research and Out-of-Sample windows",
    target_fixture="runner_study_args",
)
def runner_study_args(tmp_path):
    dates = [
        ("2025-01-02", 100.0, 100.0, 0.0, 1.0),
        ("2025-01-31", 120.0, 120.0, 0.5, 1.0),
        ("2025-02-03", 120.0, 120.0, 0.0, 1.0),
        ("2025-03-31", 130.0, 130.0, 0.0, 1.0),
        ("2025-04-01", 130.0, 130.0, 0.0, 1.0),
        ("2025-04-10", 140.0, 140.0, 0.0, 1.0),
    ]
    lev_dates = [
        ("2025-01-02", 100.0, 100.0, 0.0, 1.0),
        ("2025-01-31", 140.0, 140.0, 0.0, 1.0),
        ("2025-02-03", 140.0, 140.0, 0.0, 1.0),
        ("2025-03-31", 110.0, 110.0, 0.0, 1.0),
        ("2025-04-01", 110.0, 110.0, 0.0, 1.0),
        ("2025-04-10", 130.0, 130.0, 0.0, 1.0),
    ]
    base_csv, base_manifest = _write_verified_csv_snapshot(tmp_path, "BASE", dates)
    lev_csv, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", lev_dates)
    calendar_path = tmp_path / "calendar.json"
    calendar_bytes = json.dumps(
        {
            "id": "syn-exchange",
            "version": "1",
            "source": "synthetic",
            "timezone": "UTC",
            "coverage_start": "2025-01-02",
            "coverage_end": "2025-04-10",
            "sessions": [row[0] for row in dates],
        }
    ).encode("utf-8")
    calendar_path.write_bytes(calendar_bytes)
    return {
        "base_prices": base_csv,
        "base_manifest": base_manifest,
        "base_instrument": "BASE",
        "leveraged_prices": lev_csv,
        "leveraged_manifest": lev_manifest,
        "leveraged_instrument": "LEV",
        "research_start": date(2025, 1, 2),
        "research_end": date(2025, 3, 31),
        "start": date(2025, 4, 1),
        "end": date(2025, 4, 10),
        "calendar": calendar_path,
        "calendar_sha256": hashlib.sha256(calendar_bytes).hexdigest(),
        "timezone": "UTC",
        "currency": "USD",
        "initial_capital": 10000.0,
        "contribution_amount": 1000.0,
        "contribution_day": 1,
        "buy_fee_bps": 14.25,
        "sell_fee_bps": 14.25,
        "sell_tax_bps": 10.0,
        "dividend_mode": "cash",
        "adjustment_semantics": "unadjusted_close",
        "allocations": ((100, 0), (50, 50), (0, 100)),
        "frequencies": ("none", "monthly", "quarterly"),
    }


@when(
    "the periodic rebalancing runner executes none and periodic schedules",
    target_fixture="runner_study_output",
)
def run_periodic_runner_scenario(runner_study_args, tmp_path):
    runner = _rebalance_runner()
    out_dir = tmp_path / "periodic_study"
    result = runner.run_periodic_rebalance_study(
        **runner_study_args,
        output_dir=out_dir,
    )
    return result, out_dir


@then(
    "the none baseline matches independent-sleeve Buy and Hold execution with identical external funding"
)
def check_runner_none_matches_pr57(runner_study_output, runner_study_args, tmp_path):
    from selective_prediction.regime_runner import run_regime_allocation_study

    result, _ = runner_study_output
    ref_out = tmp_path / "pr57_ref"
    ref = run_regime_allocation_study(
        signal_prices=runner_study_args["base_prices"],
        signal_manifest=runner_study_args["base_manifest"],
        signal_instrument="BASE",
        base_prices=runner_study_args["base_prices"],
        base_manifest=runner_study_args["base_manifest"],
        base_instrument="BASE",
        leveraged_prices=runner_study_args["leveraged_prices"],
        leveraged_manifest=runner_study_args["leveraged_manifest"],
        leveraged_instrument="LEV",
        research_start=runner_study_args["research_start"],
        research_end=runner_study_args["research_end"],
        start=runner_study_args["start"],
        end=runner_study_args["end"],
        calendar=runner_study_args["calendar"],
        calendar_sha256=runner_study_args["calendar_sha256"],
        timezone=runner_study_args["timezone"],
        currency=runner_study_args["currency"],
        initial_capital=runner_study_args["initial_capital"],
        contribution_amount=runner_study_args["contribution_amount"],
        contribution_day=runner_study_args["contribution_day"],
        buy_fee_bps=runner_study_args["buy_fee_bps"],
        sell_fee_bps=runner_study_args["sell_fee_bps"],
        sell_tax_bps=runner_study_args["sell_tax_bps"],
        dividend_mode=runner_study_args["dividend_mode"],
        adjustment_semantics=runner_study_args["adjustment_semantics"],
        sma_windows=(1, 2),
        include_static_allocations=True,
        output_dir=ref_out,
    )
    for period in ("research", "out_of_sample", "full"):
        for key in (
            "base_buy_and_hold",
            "static_50_50_buy_and_hold",
            "leveraged_buy_and_hold",
        ):
            assert result["periods"][period]["metrics"][key] == pytest.approx(
                ref["periods"][period]["metrics"][key]
            )
        base_cf = result["periods"][period]["metrics"]["base_buy_and_hold"][
            "external_cash_flow"
        ]
        for strat_metrics in result["periods"][period]["metrics"].values():
            assert strat_metrics["external_cash_flow"] == pytest.approx(base_cf)


@then(
    "Research, Out-of-Sample, and Full Simulation Period metrics and baseline comparisons are reported against both same-allocation none and 100/0 base baselines"
)
def check_runner_periods_and_comparisons(runner_study_output):
    result, out_dir = runner_study_output
    assert set(result["periods"]) == {"research", "out_of_sample", "full"}
    assert set(result["metrics"]) == {
        "base_buy_and_hold",
        "static_50_50_buy_and_hold",
        "static_50_50_monthly",
        "static_50_50_quarterly",
        "leveraged_buy_and_hold",
    }
    for period in ("research", "out_of_sample", "full"):
        block = result["periods"][period]
        assert "static_50_50_monthly" in block["comparisons_vs_base"]
        assert "static_50_50_monthly" in block["comparisons_vs_same_allocation_none"]
        assert (
            "excess_annualized_twr"
            in block["comparisons_vs_same_allocation_none"]["static_50_50_monthly"]
        )
    assert (out_dir / "comparison.json").is_file()
    assert (out_dir / "run.json").is_file()


# ---------------------------------------------------------------------------
# Direct pytest unit & boundary tests for SP-059 and SP-060
# ---------------------------------------------------------------------------


@pytest.mark.requirement("SP-059")
def test_periodic_rebalance_rejects_invalid_inputs():
    cfg_cls, strat_cls = _require_periodic_rebalance()
    with pytest.raises(ContractValidationError):
        cfg_cls(target_weights={}, rebalance_frequency="monthly")
    with pytest.raises(ContractValidationError):
        cfg_cls(target_weights={"A": -0.1, "B": 1.1}, rebalance_frequency="monthly")
    with pytest.raises(ContractValidationError):
        cfg_cls(
            target_weights={"A": float("nan"), "B": 0.5}, rebalance_frequency="monthly"
        )
    with pytest.raises(ContractValidationError):
        cfg_cls(target_weights={"A": 0.6, "B": 0.6}, rebalance_frequency="monthly")
    with pytest.raises(ContractValidationError):
        cfg_cls(target_weights={"A": 0.5, "B": 0.5}, rebalance_frequency="weekly")
    with pytest.raises(ContractValidationError):
        cfg_cls(
            target_weights={"A": 0.5, "B": 0.5},
            rebalance_frequency="monthly",
            rebalance_timing="invalid",
        )

    days = (date(2025, 1, 2), date(2025, 1, 3))
    pmd = PortfolioMarketData(
        portfolio_id="invalid-run",
        assets={"A": _md("A", tuple((d, 100.0, 0.0, 1.0) for d in days))},
        calendar=days,
        calendar_id="observed-union",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"A": date(2025, 1, 1)}
    )
    # Reject unknown instrument
    with pytest.raises(ContractValidationError):
        strat_cls(
            allocation_config=cfg_cls(
                target_weights={"B": 1.0}, rebalance_frequency="monthly"
            )
        ).run(pmd, window)
    # Reject period_end_close on observed-union calendar (prevents lookahead bias)
    with pytest.raises(ContractValidationError):
        strat_cls(
            allocation_config=cfg_cls(
                target_weights={"A": 1.0},
                rebalance_frequency="monthly",
                rebalance_timing="period_end_close",
            )
        ).run(pmd, window)
    # Reject non-empty PredictionBatch
    pred = Prediction(
        prediction_id="p1",
        instrument="A",
        method_id="always_up",
        variant_id="baseline",
        decision_time=days[0],
        information_cutoff=days[0],
        training_cutoff=None,
        target_start=days[0],
        target_end=days[1],
        prediction_type="binary_direction",
        prediction_value=1,
        reliability=ReliabilityEstimate("score", 1.0, "unit"),
        diagnostics={"class_labels": {"0": "non_up", "1": "up"}},
    )
    batch = PredictionBatch(
        predictions=(pred,),
        selections=(Selection("p1", SelectionStatus.ACCEPTED, "ok"),),
    )
    with pytest.raises(ContractValidationError):
        strat_cls(
            allocation_config=cfg_cls(
                target_weights={"A": 1.0}, rebalance_frequency="monthly"
            )
        ).run(pmd, window, predictions={"A": batch})


@pytest.mark.requirement("SP-059")
def test_periodic_rebalance_hand_checked_costs_and_cash_accounting():
    cfg_cls, strat_cls = _require_periodic_rebalance()
    days = (
        date(2025, 1, 2),  # Init buy: 5000 A, 5000 B at 100
        date(2025, 1, 31),  # A=150 (7500), B=100 (5000) -> Rebalance decision at close
        date(2025, 2, 3),  # Execute sell A, buy B at Open=150 / 100
    )
    pmd = PortfolioMarketData(
        portfolio_id="hand-check",
        assets={
            "A": _md(
                "A",
                (
                    (days[0], 100.0, 0.0, 1.0),
                    (days[1], 150.0, 0.0, 1.0),
                    (days[2], 150.0, 0.0, 1.0),
                ),
            ),
            "B": _md("B", tuple((d, 100.0, 0.0, 1.0) for d in days)),
        },
        calendar=days,
        calendar_id="explicit-cal",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
    )
    exec_cfg = ps_mod.ExecutionConfig(
        buy_fee_bps=100.0,  # 1%
        sell_fee_bps=100.0,  # 1%
        sell_tax_bps=100.0,  # 1% -> total 2% sell cost
        dividend_mode="cash",
    )
    strat = strat_cls(
        strategy_id="hand_check",
        initial_capital=10000.0,
        allocation_config=cfg_cls(
            target_weights={"A": 0.5, "B": 0.5}, rebalance_frequency="monthly"
        ),
        execution_config=exec_cfg,
    )
    res = strat.run(pmd, window)
    # Day 0: buy 5000 / 1.01 = 4950.4950495 of A and B -> ~49.50495 shares each
    init_notional = 5000.0 / 1.01
    q0 = init_notional / 100.0
    assert res.snapshots[0].positions["A"].quantity == pytest.approx(q0)
    assert res.snapshots[0].positions["B"].quantity == pytest.approx(q0)
    assert res.snapshots[0].cash == pytest.approx(0.0, abs=1e-7)

    # Day 1 (Jan 31): A value = q0*150, B value = q0*100; total = q0*250
    eq1 = q0 * 250.0
    assert res.snapshots[1].total_equity == pytest.approx(eq1)

    # Day 2 (Feb 3): Rebalance target = 0.5 * eq1 = q0*125
    # Sell A notional = q0*25; sell cost = 2% * q0*25; net proceeds = 0.98 * q0*25
    # Buy B notional = 0.98 * q0*25 / 1.01
    rebal_trades = [t for t in res.trades if t.execution_date == days[2]]
    assert [(t.instrument, t.side) for t in rebal_trades] == [
        ("A", "sell"),
        ("B", "buy"),
    ]
    expected_sell = q0 * 25.0
    expected_buy = (expected_sell * 0.98) / 1.01
    assert rebal_trades[0].notional == pytest.approx(expected_sell)
    assert rebal_trades[0].fee_amount + rebal_trades[0].tax_amount == pytest.approx(
        expected_sell * 0.02
    )
    assert rebal_trades[1].notional == pytest.approx(expected_buy)
    assert res.snapshots[2].cash == pytest.approx(0.0, abs=1e-7)
    # Target weight remains 0.5 while actual_weight reflects cost-adjusted actual holdings
    assert res.snapshots[2].positions["A"].target_weight == pytest.approx(0.5)
    assert res.snapshots[2].positions["B"].target_weight == pytest.approx(0.5)


@pytest.mark.requirement("SP-059")
def test_observed_union_rebalance_timing_is_causal_under_future_perturbation():
    cfg_cls, strat_cls = _require_periodic_rebalance()
    days_base = (
        date(2025, 1, 2),
        date(2025, 1, 30),
        date(2025, 2, 3),
        date(2025, 2, 4),
    )
    days_extended = (
        date(2025, 1, 2),
        date(2025, 1, 30),
        date(
            2025, 1, 31
        ),  # Adding Jan 31 after Jan 30 must NOT change Jan 30 decision!
        date(2025, 2, 3),
        date(2025, 2, 4),
    )

    def run_for(days):
        pmd = PortfolioMarketData(
            portfolio_id="causal-union",
            assets={
                "A": _md(
                    "A",
                    tuple(
                        (d, 120.0 if d >= date(2025, 1, 30) else 100.0, 0.0, 1.0)
                        for d in days
                    ),
                ),
                "B": _md("B", tuple((d, 100.0, 0.0, 1.0) for d in days)),
            },
            calendar=days,
            calendar_id="observed-union",
            timezone="UTC",
            currency="USD",
        )
        window = CommonEvaluationWindow(
            start=days[0],
            end=date(2025, 1, 30),
            training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
        )
        return strat_cls(
            allocation_config=cfg_cls(
                target_weights={"A": 0.5, "B": 0.5}, rebalance_frequency="monthly"
            )
        ).run(pmd, window)

    res1 = run_for(days_base)
    res2 = run_for(days_extended)
    assert res1.decisions == res2.decisions
    assert res1.snapshots == res2.snapshots
    assert res1.trades == res2.trades


@pytest.mark.requirement("SP-059")
def test_periodic_rebalance_none_matches_pr57_independent_sleeves():
    from selective_prediction.regime_runner import _run_static_allocation

    cfg_cls, strat_cls = _require_periodic_rebalance()
    days = (
        date(2025, 1, 2),
        date(2025, 2, 3),
        date(2025, 2, 4),
        date(2025, 3, 3),
        date(2025, 3, 4),
    )
    pmd = PortfolioMarketData(
        portfolio_id="none-match",
        assets={
            "A": _md(
                "A",
                tuple(
                    (d, 100.0 + i * 10.0, 1.0 if i == 1 else 0.0, 1.0)
                    for i, d in enumerate(days)
                ),
            ),
            "B": _md(
                "B",
                tuple((d, 100.0 - i * 5.0, 0.0, 1.0) for i, d in enumerate(days)),
            ),
        },
        calendar=days,
        calendar_id="explicit-cal",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
    )
    cf = ps_mod.CashFlowScheduleConfig(
        contribution_amount=1000.0,
        frequency="monthly",
        day_of_month=1,
        non_trading_day_rule="next_trading_day",
    )
    ex = ps_mod.ExecutionConfig(
        buy_fee_bps=14.25,
        sell_fee_bps=14.25,
        sell_tax_bps=10.0,
        dividend_mode="cash",
    )
    ref = _run_static_allocation(
        "static_75_25_buy_and_hold",
        {"A": 0.75, "B": 0.25},
        pmd,
        window,
        10000.0,
        cf,
        ex,
    )
    got = strat_cls(
        strategy_id="static_75_25_buy_and_hold",
        initial_capital=10000.0,
        allocation_config=cfg_cls(
            target_weights={"A": 0.75, "B": 0.25}, rebalance_frequency="none"
        ),
        execution_config=ex,
        cash_flow_schedule=cf,
    ).run(pmd, window)

    ev = PortfolioEvaluator()
    ref_m = {m.name: m.value for m in ev.evaluate(ref).items}
    got_m = {m.name: m.value for m in ev.evaluate(got).items}
    assert got_m == pytest.approx(ref_m)
    assert len(got.trades) == len(ref.trades)


@pytest.mark.requirement("SP-060")
def test_periodic_rebalance_cli_and_parameter_hash(tmp_path):
    from selective_prediction import cli

    runner = _rebalance_runner()
    h1 = runner.compute_periodic_rebalance_parameter_hash(
        base_instrument="BASE",
        leveraged_instrument="LEV",
        allocations=((100, 0), (50, 50), (0, 100)),
        frequencies=("none", "monthly"),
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
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
        calendar_mode="observed_union",
        timezone="UTC",
    )
    h2 = runner.compute_periodic_rebalance_parameter_hash(
        base_instrument="BASE",
        leveraged_instrument="LEV",
        allocations=((100, 0), (50, 50), (0, 100)),
        frequencies=("none", "quarterly"),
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
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
        calendar_mode="observed_union",
        timezone="UTC",
    )
    assert h1 != h2

    base_csv, base_manifest = _write_verified_csv_snapshot(
        tmp_path,
        "BASE",
        [
            ("2025-01-02", 100.0, 100.0, 0.0, 1.0),
            ("2025-01-31", 110.0, 110.0, 0.0, 1.0),
            ("2025-02-03", 110.0, 110.0, 0.0, 1.0),
            ("2025-02-04", 110.0, 110.0, 0.0, 1.0),
        ],
    )
    lev_csv, lev_manifest = _write_verified_csv_snapshot(
        tmp_path,
        "LEV",
        [
            ("2025-01-02", 100.0, 100.0, 0.0, 1.0),
            ("2025-01-31", 120.0, 120.0, 0.0, 1.0),
            ("2025-02-03", 120.0, 120.0, 0.0, 1.0),
            ("2025-02-04", 120.0, 120.0, 0.0, 1.0),
        ],
    )
    out_dir = tmp_path / "cli_periodic"
    args = cli.parser().parse_args(
        [
            "periodic-rebalance",
            "--calendar-mode",
            "observed_union",
            "--base-prices",
            str(base_csv),
            "--base-manifest",
            str(base_manifest),
            "--base-instrument",
            "BASE",
            "--leveraged-prices",
            str(lev_csv),
            "--leveraged-manifest",
            str(lev_manifest),
            "--leveraged-instrument",
            "LEV",
            "--allocations",
            "100/0",
            "50/50",
            "0/100",
            "--rebalance-frequencies",
            "none",
            "monthly",
            "--start",
            "2025-01-02",
            "--end",
            "2025-02-04",
            "--timezone",
            "UTC",
            "--dividend-mode",
            "cash",
            "--output",
            str(out_dir),
        ]
    )
    assert args.method == "periodic-rebalance"
    runner.run_from_cli_args(args)
    assert (out_dir / "comparison.json").is_file()
    assert (out_dir / "run.json").is_file()
    payload = json.loads((out_dir / "comparison.json").read_text(encoding="utf-8"))
    assert "static_50_50_monthly" in payload["metrics"]
    assert "static_50_50_buy_and_hold" in payload["metrics"]
    assert (out_dir / "static_50_50_monthly_equity.csv").is_file()
    with (out_dir / "static_50_50_monthly_trades.csv").open(newline="") as handle:
        trades = list(csv.DictReader(handle))
    assert any(row["reason"].startswith("periodic_rebalance") for row in trades)


def _cross_period_halt_case():
    days = tuple(
        date.fromisoformat(day)
        for day in (
            "2025-01-02",
            "2025-01-31",
            "2025-02-03",
            "2025-02-28",
            "2025-03-03",
            "2025-03-04",
        )
    )
    market_data = PortfolioMarketData(
        portfolio_id="cross-period-halt",
        assets={
            "A": _md(
                "A",
                tuple(
                    (day, 100.0 if i == 0 else 150.0, 0.0, 1.0)
                    for i, day in enumerate(days)
                ),
            ),
            "B": _md(
                "B",
                tuple(
                    (day, 100.0, 0.0, 1.0)
                    for i, day in enumerate(days)
                    if i not in (2, 3)
                ),
            ),
        },
        calendar=days,
        calendar_id="explicit-cal",
        timezone="UTC",
        currency="USD",
    )
    window = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"A": date(2024, 12, 31), "B": date(2024, 12, 31)},
    )
    return market_data, window, days


@pytest.mark.requirement("SP-059")
def test_none_rejects_unfunded_sleeve_allocation():
    config, strategy = _require_periodic_rebalance()
    market_data, window, _ = _cross_period_halt_case()
    with pytest.raises(ContractValidationError):
        strategy(
            initial_capital=10000.0,
            allocation_config=config(
                target_weights={"A": 0.75, "B": 0.75},
                max_gross_exposure=1.5,
                rebalance_frequency="none",
            ),
        ).run(market_data, window)


@pytest.mark.requirement("SP-059")
def test_deferred_periodic_trade_keeps_original_date_across_boundary():
    config, strategy = _require_periodic_rebalance()
    market_data, window, days = _cross_period_halt_case()
    result = strategy(
        initial_capital=10000.0,
        allocation_config=config(
            target_weights={"A": 0.5, "B": 0.5},
            rebalance_frequency="monthly",
        ),
    ).run(market_data, window)
    resumed = [
        trade
        for trade in result.trades
        if trade.instrument == "B" and trade.execution_date == days[4]
    ]
    assert len(resumed) == 1
    assert resumed[0].decision_date == days[1]
    assert resumed[0].notional == pytest.approx(1250.0)
