"""Acceptance and unit tests for SP-057 cash-flow evaluation and SP-058 regime research execution."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.util
import json
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest
from pytest_bdd import given, scenario, then, when
from selective_prediction.contracts import MarketData, MarketObservation
from selective_prediction.portfolio_contracts import (
    CommonEvaluationWindow,
    PortfolioMarketData,
)
from selective_prediction.portfolio_evaluation import PortfolioEvaluator
from selective_prediction.portfolio_strategy import (
    CashFlowScheduleConfig,
    ExecutionConfig,
    MultiAssetBuyAndHoldStrategy,
    RegimeAllocationConfig,
    RegimeAllocationStrategy,
)
from selective_prediction.regime import RegimeDetectorConfig, SmaBandRule

FEATURE = "../features/portfolio-evaluation-cashflow.feature"
ROOT = Path(__file__).resolve().parents[3]
YAHOO_MANIFEST = (
    ROOT / "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"
)
YAHOO_FILES = ROOT / "datasets/market-data-daily/files/yahoo-finance-20261208"
LEV_MANIFEST = (
    ROOT
    / "datasets/market-data-daily/snapshots/yahoo-finance-leveraged-etfs-20261211.yaml"
)
LEV_FILES = (
    ROOT / "datasets/market-data-daily/files/yahoo-finance-leveraged-etfs-20261211"
)


def _regime_runner():
    spec = importlib.util.find_spec("selective_prediction.regime_runner")
    assert spec is not None, "selective_prediction.regime_runner is not implemented"
    return importlib.import_module("selective_prediction.regime_runner")


def _md(instrument: str, rows: tuple[tuple[date, float], ...]) -> MarketData:
    return MarketData(
        instrument=instrument,
        observations=tuple(MarketObservation(session_date=d, price=p) for d, p in rows),
        source_id="synthetic",
        dataset_id="market-data-daily",
        snapshot_id="syn-eval",
        member=f"assets/{instrument}.csv",
        input_sha256="e" * 64,
        price_field="Close",
        frequency="daily",
        price_unit="USD",
        adjustment_semantics="unadjusted_close",
    )


@scenario(
    FEATURE,
    "Evaluate a portfolio with periodic DCA contributions without treating deposits as investment return",
)
@pytest.mark.requirement("SP-057")
def test_zero_return_dca_evaluation():
    pass


@scenario(
    FEATURE,
    "Run a fixed-parameter three-way regime comparison on verified historical Snapshot data",
)
@pytest.mark.requirement("SP-058")
def test_three_way_historical_regime_comparison(tmp_path):
    pass


@given(
    "a portfolio with initial capital and periodic DCA contributions under flat zero-return prices",
    target_fixture="flat_dca_result",
)
def flat_dca_result():
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 2, 3),
        date(2025, 3, 3),
        date(2025, 4, 1),
    )
    pmd = PortfolioMarketData(
        portfolio_id="flat-dca",
        assets={"ETF": _md("ETF", tuple((d, 100.0) for d in days))},
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"ETF": date(2025, 1, 1)}
    )
    strat = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_flat_dca",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=1000.0,
            frequency="monthly",
            day_of_month=1,
            non_trading_day_rule="next_trading_day",
        ),
    )
    return strat.run(pmd, window)


@when(
    "PortfolioEvaluator evaluates the resulting PortfolioResultBatch",
    target_fixture="flat_dca_metrics",
)
def evaluate_flat_dca(flat_dca_result):
    ev = PortfolioEvaluator()
    return {m.name: m.value for m in ev.evaluate(flat_dca_result).items}


@then("total_invested_capital equals initial capital plus all external cash flows")
def check_invested_capital(flat_dca_metrics):
    assert "total_invested_capital" in flat_dca_metrics
    assert flat_dca_metrics["total_invested_capital"] == pytest.approx(14000.0)


@then("investment_pnl equals final_equity minus total_invested_capital")
def check_investment_pnl(flat_dca_metrics):
    assert flat_dca_metrics["investment_pnl"] == pytest.approx(0.0, abs=1e-9)


@then(
    "TWR, annualized TWR, XIRR, and cash-flow-adjusted MDD reflect zero investment return rather than deposit growth"
)
def check_zero_return_metrics(flat_dca_metrics):
    assert flat_dca_metrics["twr"] == pytest.approx(0.0, abs=1e-9)
    assert flat_dca_metrics["annualized_twr"] == pytest.approx(0.0, abs=1e-9)
    assert flat_dca_metrics["xirr"] == pytest.approx(0.0, abs=1e-6)
    assert flat_dca_metrics["mdd"] == pytest.approx(0.0, abs=1e-9)


@given(
    "verified historical SPY and SSO Snapshot inputs over a common evaluation window",
    target_fixture="historical_spy_sso_args",
)
def historical_spy_sso_args(tmp_path):
    return {
        "signal_prices": YAHOO_FILES / "etfs/SPY.csv",
        "signal_manifest": YAHOO_MANIFEST,
        "signal_member": "etfs/SPY.csv",
        "signal_instrument": "SPY",
        "base_prices": YAHOO_FILES / "etfs/SPY.csv",
        "base_manifest": YAHOO_MANIFEST,
        "base_member": "etfs/SPY.csv",
        "base_instrument": "SPY",
        "leveraged_prices": LEV_FILES / "etfs/SSO.csv",
        "leveraged_manifest": LEV_MANIFEST,
        "leveraged_member": "etfs/SSO.csv",
        "leveraged_instrument": "SSO",
        "start": date(2020, 1, 2),
        "end": date(2024, 12, 31),
        "sma_windows": (10, 250),
        "buffer_pct": 0.02,
        "initial_capital": 10000.0,
        "contribution_amount": 1000.0,
        "output_dir": tmp_path / "spy_sso_study",
    }


@when(
    "the regime-allocation runner executes base Buy and Hold, leveraged Buy and Hold, and Three-State Regime Allocation",
    target_fixture="three_way_output",
)
def run_three_way_comparison(historical_spy_sso_args):
    runner = _regime_runner()
    return runner.run_regime_allocation_study(
        calendar_mode="observed_union", **historical_spy_sso_args
    )


@then(
    "all three strategies share identical initial capital, DCA schedule, and transaction costs"
)
def check_shared_basis(three_way_output):
    for key in ("base_buy_and_hold", "leveraged_buy_and_hold", "three_state_regime"):
        metrics = three_way_output["metrics"][key]
        assert metrics["initial_capital"] == pytest.approx(10000.0)
        assert metrics["total_invested_capital"] == pytest.approx(
            three_way_output["metrics"]["base_buy_and_hold"]["total_invested_capital"]
        )


@then(
    "evaluation outputs report TWR, annualized TWR, XIRR, adjusted MDD, Sharpe, Calmar, and baseline comparisons"
)
def check_three_way_metrics(three_way_output, historical_spy_sso_args):
    for key in ("base_buy_and_hold", "leveraged_buy_and_hold", "three_state_regime"):
        m = three_way_output["metrics"][key]
        for field in (
            "twr",
            "annualized_twr",
            "xirr",
            "mdd",
            "annualized_volatility",
            "sharpe",
            "calmar",
            "trade_count",
            "total_transaction_cost",
        ):
            assert field in m
            assert m[field] is not None
    assert "vs_base_buy_and_hold" in three_way_output["comparisons"]
    assert "vs_leveraged_buy_and_hold" in three_way_output["comparisons"]
    out_dir = historical_spy_sso_args["output_dir"]
    assert (out_dir / "comparison.json").is_file()
    assert (out_dir / "run.json").is_file()


@then(
    "prior freeze status is reported as unverified when no independent freeze evidence exists"
)
def check_prior_freeze_unverified(three_way_output, historical_spy_sso_args):
    out_dir = historical_spy_sso_args["output_dir"]
    run_meta = json.loads((out_dir / "run.json").read_text())
    assert run_meta["parameters_frozen_before_oos"] is False
    assert run_meta["freeze_status"] == "unverified"
    assert three_way_output["parameters_frozen_before_oos"] is False
    assert three_way_output["freeze_status"] == "unverified"


@pytest.mark.requirement("SP-057")
def test_hand_checked_twr_xirr_and_adjusted_mdd():
    # Day 0 (2025-01-02): 10,000 invested at price 100 -> equity 10,000
    # Day 1 (2025-07-03): price 110, +10,000 DCA deposit -> equity 21,000; r1 = 21000/20000 - 1 = 0.05
    # Day 2 (2025-07-04): price 110, DCA 10,000 invests at 110 -> equity 21,000; r2 = 0.0
    # Day 3 (2026-01-02): price 121 (+10%) -> equity 23,100; r3 = 23100/21000 - 1 = 0.10
    # Exact TWR = (1.05 * 1.0 * 1.10) - 1 = 0.155
    days = (
        date(2025, 1, 2),
        date(2025, 7, 3),
        date(2025, 7, 4),
        date(2026, 1, 2),
    )
    pmd = PortfolioMarketData(
        portfolio_id="twr-xirr",
        assets={
            "ETF": _md(
                "ETF",
                (
                    (days[0], 100.0),
                    (days[1], 110.0),
                    (days[2], 110.0),
                    (days[3], 121.0),
                ),
            )
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"ETF": date(2025, 1, 1)}
    )
    strat = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_twr",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=10000.0,
            frequency="custom_dates",
            custom_dates=(days[1],),
        ),
    )
    res = strat.run(pmd, window)
    ev = PortfolioEvaluator()
    m = {item.name: item.value for item in ev.evaluate(res).items}
    assert m["total_invested_capital"] == pytest.approx(20000.0)
    assert m["final_equity"] == pytest.approx(23100.0)
    assert m["investment_pnl"] == pytest.approx(3100.0)
    assert m["twr"] == pytest.approx(0.155, rel=1e-6)
    assert m["mdd"] == pytest.approx(0.0, abs=1e-9)
    # Verify XIRR satisfies exact NPV = 0
    r = m["xirr"]
    assert r is not None
    t0 = (days[-1] - days[0]).days / 365.25
    t1 = (days[1] - days[0]).days / 365.25
    npv = -10000.0 - 10000.0 / ((1.0 + r) ** t1) + 23100.0 / ((1.0 + r) ** t0)
    assert npv == pytest.approx(0.0, abs=1e-4)


@pytest.mark.requirement("SP-058")
def test_cli_regime_allocation_invocation(tmp_path):
    from selective_prediction import cli

    out_dir = tmp_path / "cli_regime"
    parser = cli.parser()
    args = parser.parse_args(
        [
            "regime-allocation",
            "--calendar-mode",
            "observed_union",
            "--signal-prices",
            str(YAHOO_FILES / "etfs/SPY.csv"),
            "--signal-manifest",
            str(YAHOO_MANIFEST),
            "--signal-member",
            "etfs/SPY.csv",
            "--signal-instrument",
            "SPY",
            "--base-prices",
            str(YAHOO_FILES / "etfs/SPY.csv"),
            "--base-manifest",
            str(YAHOO_MANIFEST),
            "--base-member",
            "etfs/SPY.csv",
            "--base-instrument",
            "SPY",
            "--leveraged-prices",
            str(LEV_FILES / "etfs/SSO.csv"),
            "--leveraged-manifest",
            str(LEV_MANIFEST),
            "--leveraged-member",
            "etfs/SSO.csv",
            "--leveraged-instrument",
            "SSO",
            "--start",
            "2023-01-03",
            "--end",
            "2023-12-29",
            "--output",
            str(out_dir),
        ]
    )
    assert args.method == "regime-allocation"
    runner = _regime_runner()
    runner.run_from_cli_args(args)
    assert (out_dir / "comparison.json").is_file()
    payload = json.loads((out_dir / "comparison.json").read_text())
    assert "three_state_regime" in payload["metrics"]


@pytest.mark.requirement("SP-057")
def test_r01_zero_return_dca_total_return_and_cagr_exclude_deposits():
    """R01: Initial 100k + 100k deposit on flat market -> total_return == 0 and cagr == 0."""
    days = (date(2025, 1, 2), date(2025, 7, 3), date(2026, 1, 2))
    pmd = PortfolioMarketData(
        portfolio_id="r01-flat",
        assets={"ETF": _md("ETF", tuple((d, 100.0) for d in days))},
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"ETF": date(2025, 1, 1)}
    )
    strat = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_r01_flat",
        initial_capital=100000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=100000.0,
            frequency="custom_dates",
            custom_dates=(days[1],),
        ),
    )
    res = strat.run(pmd, window)
    ev = PortfolioEvaluator()
    m = {item.name: item.value for item in ev.evaluate(res).items}
    assert m["total_invested_capital"] == pytest.approx(200000.0)
    assert m["final_equity"] == pytest.approx(200000.0)
    assert m["investment_pnl"] == pytest.approx(0.0, abs=1e-9)
    assert m["twr"] == pytest.approx(0.0, abs=1e-9)
    assert m["annualized_twr"] == pytest.approx(0.0, abs=1e-9)
    assert m["xirr"] == pytest.approx(0.0, abs=1e-6)
    assert m["mdd"] == pytest.approx(0.0, abs=1e-9)
    assert m["total_return"] == pytest.approx(0.0, abs=1e-9)
    assert m["cagr"] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.requirement("SP-057")
def test_r03_compare_baseline_validates_cash_flow_schedule_and_periods():
    """R03: compare_baseline rejects mismatched cash-flow dates/amounts or periods_per_year."""
    from selective_prediction.contracts import ContractValidationError

    days = (date(2025, 1, 2), date(2025, 2, 3), date(2025, 3, 3), date(2025, 4, 1))
    pmd = PortfolioMarketData(
        portfolio_id="r03-cf",
        assets={
            "ETF": _md(
                "ETF",
                (
                    (days[0], 100.0),
                    (days[1], 105.0),
                    (days[2], 110.0),
                    (days[3], 120.0),
                ),
            )
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    window = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"ETF": date(2025, 1, 1)}
    )
    s_same_a = MultiAssetBuyAndHoldStrategy(
        strategy_id="s_a",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=1000.0,
            frequency="custom_dates",
            custom_dates=(days[1], days[2]),
        ),
    ).run(pmd, window)
    s_same_b = MultiAssetBuyAndHoldStrategy(
        strategy_id="s_b",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=1000.0,
            frequency="custom_dates",
            custom_dates=(days[1], days[2]),
        ),
    ).run(pmd, window)
    # Same cumulative (2000), different dates (days[1] + days[3] vs days[1] + days[2])
    s_diff_dates = MultiAssetBuyAndHoldStrategy(
        strategy_id="s_diff_dates",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=1000.0,
            frequency="custom_dates",
            custom_dates=(days[1], days[3]),
        ),
    ).run(pmd, window)
    # Same dates (days[1], days[2]), different amount (2000 vs 1000)
    s_diff_amt = MultiAssetBuyAndHoldStrategy(
        strategy_id="s_diff_amt",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=2000.0,
            frequency="custom_dates",
            custom_dates=(days[1], days[2]),
        ),
    ).run(pmd, window)

    ev = PortfolioEvaluator()
    comp = ev.compare_baseline(s_same_a, s_same_b)
    comp_map = {m.name: m.value for m in comp.items}
    assert comp_map["excess_return"] == pytest.approx(comp_map["excess_twr"], abs=1e-9)
    assert comp_map["excess_cagr"] == pytest.approx(
        comp_map["excess_annualized_twr"], abs=1e-9
    )

    with pytest.raises(ContractValidationError, match="cash"):
        ev.compare_baseline(s_same_a, s_diff_dates)
    with pytest.raises(ContractValidationError, match="cash"):
        ev.compare_baseline(s_same_a, s_diff_amt)

    pmd_365 = PortfolioMarketData(
        portfolio_id="r03-cf-365",
        assets={
            "ETF": _md(
                "ETF",
                (
                    (days[0], 100.0),
                    (days[1], 105.0),
                    (days[2], 110.0),
                    (days[3], 120.0),
                ),
            )
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=365,
    )
    s_365 = MultiAssetBuyAndHoldStrategy(
        strategy_id="s_365",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=1000.0,
            frequency="custom_dates",
            custom_dates=(days[1], days[2]),
        ),
    ).run(pmd_365, window)
    with pytest.raises(ContractValidationError, match="periods_per_year"):
        ev.compare_baseline(s_same_a, s_365)


@pytest.mark.requirement("SP-058")
def test_r02_fixed_backtest_reports_unverified_freeze_by_default(tmp_path):
    """R02: Without a pre-OOS freeze record, parameters_frozen_before_oos must NOT be True."""
    runner = _regime_runner()
    out_dir = tmp_path / "r02_unverified"
    runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        signal_prices=YAHOO_FILES / "etfs/SPY.csv",
        signal_manifest=YAHOO_MANIFEST,
        signal_member="etfs/SPY.csv",
        signal_instrument="SPY",
        base_prices=YAHOO_FILES / "etfs/SPY.csv",
        base_manifest=YAHOO_MANIFEST,
        base_member="etfs/SPY.csv",
        base_instrument="SPY",
        leveraged_prices=LEV_FILES / "etfs/SSO.csv",
        leveraged_manifest=LEV_MANIFEST,
        leveraged_member="etfs/SSO.csv",
        leveraged_instrument="SSO",
        start=date(2023, 1, 3),
        end=date(2023, 12, 29),
        output_dir=out_dir,
    )
    run_meta = json.loads((out_dir / "run.json").read_text())
    assert run_meta["parameters_frozen_before_oos"] is False
    assert run_meta["freeze_status"] == "unverified"
    assert run_meta["study_mode"] == "fixed_parameter_backtest"
    assert "parameter_hash" in run_meta


@pytest.mark.requirement("SP-058")
def test_r02_oos_freeze_validation_overlap_modification_and_continuity(tmp_path):
    """R02: Verify non-overlapping research/OOS windows, freeze hash verification, and continuous state."""
    from selective_prediction.contracts import ContractValidationError

    runner = _regime_runner()
    assert hasattr(runner, "ParameterFreezeRecord"), (
        "ParameterFreezeRecord not implemented"
    )
    assert hasattr(runner, "compute_regime_parameter_hash"), (
        "compute_regime_parameter_hash not implemented"
    )

    common_kwargs = {
        "signal_prices": YAHOO_FILES / "etfs/SPY.csv",
        "signal_manifest": YAHOO_MANIFEST,
        "signal_member": "etfs/SPY.csv",
        "signal_instrument": "SPY",
        "base_prices": YAHOO_FILES / "etfs/SPY.csv",
        "base_manifest": YAHOO_MANIFEST,
        "base_member": "etfs/SPY.csv",
        "base_instrument": "SPY",
        "leveraged_prices": LEV_FILES / "etfs/SSO.csv",
        "leveraged_manifest": LEV_MANIFEST,
        "leveraged_member": "etfs/SSO.csv",
        "leveraged_instrument": "SSO",
        "sma_windows": (10, 250),
        "buffer_pct": 0.02,
        "initial_capital": 10000.0,
        "contribution_amount": 1000.0,
    }

    # 1. Reject overlapping research_end >= start
    with pytest.raises(ContractValidationError, match="overlap|precede"):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            **common_kwargs,
            research_start=date(2021, 1, 4),
            research_end=date(2023, 1, 3),
            start=date(2023, 1, 3),
            end=date(2023, 12, 29),
            output_dir=tmp_path / "overlap",
        )

    # 2. Valid freeze record
    param_hash = runner.compute_regime_parameter_hash(
        calendar_mode="observed_union",
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        sma_windows=(10, 250),
        buffer_pct=0.02,
        regime_weights={
            "warmup": {},
            "all_above": {"SSO": 1.0},
            "partial_above": {"SPY": 1.0},
            "all_below": {},
        },
        initial_capital=10000.0,
        contribution_amount=1000.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=0.0,
        sell_fee_bps=0.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="none",
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
    )
    freeze = runner.ParameterFreezeRecord(
        freeze_id="freeze-2022-12-30",
        parameter_hash=param_hash,
        research_start=date(2021, 1, 4),
        research_end=date(2022, 12, 30),
        frozen_at="2022-12-31T00:00:00+00:00",
        freeze_source="pre_oos_review_board",
    )

    # 3. Reject modified parameter (e.g. buffer_pct=0.03 vs frozen 0.02)
    modified_kwargs = dict(common_kwargs)
    modified_kwargs["buffer_pct"] = 0.03
    with pytest.raises(ContractValidationError, match="hash|modified|mismatch"):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            **modified_kwargs,
            research_start=date(2021, 1, 4),
            research_end=date(2022, 12, 30),
            start=date(2023, 1, 3),
            end=date(2023, 12, 29),
            freeze_record=freeze,
            output_dir=tmp_path / "modified",
        )

    # 4. Consistent freeze record without independent evidence remains unverified prior freeze
    out_dir = tmp_path / "valid_oos"
    comp = runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        **common_kwargs,
        research_start=date(2021, 1, 4),
        research_end=date(2022, 12, 30),
        start=date(2023, 1, 3),
        end=date(2023, 12, 29),
        freeze_record=freeze,
        output_dir=out_dir,
    )
    run_meta = json.loads((out_dir / "run.json").read_text())
    assert run_meta["parameters_frozen_before_oos"] is False
    assert run_meta["freeze_status"] == "unverified"
    assert run_meta["study_mode"] == "out_of_sample_unverified_freeze"
    assert run_meta["state_continuity"] == "continuous_carryover"
    assert run_meta["research_cutoff"] == "2022-12-30"
    assert run_meta["parameter_hash"] == param_hash
    fv = run_meta["freeze_verification"]
    assert fv["record_provided"] is True
    assert fv["parameter_consistency"] == "consistent"
    assert fv["temporal_consistency"] == "unverified"
    assert fv["prior_freeze_verification"] == "unverified"
    assert fv["independent_evidence_verified"] is False
    assert comp["parameters_frozen_before_oos"] is False
    assert comp["freeze_status"] == "unverified"
    assert comp["freeze_verification"] == fv


@pytest.mark.requirement("SP-058")
def test_r02a_parameter_freeze_verification_all_acceptance_cases(tmp_path):
    """R02-A: Distinguish parameter consistency, temporal consistency, and prior freeze verification."""
    from selective_prediction.contracts import ContractValidationError

    runner = _regime_runner()
    common_kwargs = {
        "signal_prices": YAHOO_FILES / "etfs/SPY.csv",
        "signal_manifest": YAHOO_MANIFEST,
        "signal_member": "etfs/SPY.csv",
        "signal_instrument": "SPY",
        "base_prices": YAHOO_FILES / "etfs/SPY.csv",
        "base_manifest": YAHOO_MANIFEST,
        "base_member": "etfs/SPY.csv",
        "base_instrument": "SPY",
        "leveraged_prices": LEV_FILES / "etfs/SSO.csv",
        "leveraged_manifest": LEV_MANIFEST,
        "leveraged_member": "etfs/SSO.csv",
        "leveraged_instrument": "SSO",
        "sma_windows": (10, 250),
        "buffer_pct": 0.02,
        "initial_capital": 10000.0,
        "contribution_amount": 1000.0,
    }
    param_hash = runner.compute_regime_parameter_hash(
        calendar_mode="observed_union",
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        sma_windows=(10, 250),
        buffer_pct=0.02,
        regime_weights={
            "warmup": {},
            "all_above": {"SSO": 1.0},
            "partial_above": {"SPY": 1.0},
            "all_below": {},
        },
        initial_capital=10000.0,
        contribution_amount=1000.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=0.0,
        sell_fee_bps=0.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="none",
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
    )

    # Case 1: No freeze record -> executable, unverified
    out_none = tmp_path / "case1_no_record"
    runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        **common_kwargs,
        research_start=date(2022, 1, 3),
        research_end=date(2022, 12, 30),
        start=date(2023, 1, 3),
        end=date(2023, 6, 30),
        output_dir=out_none,
    )
    meta_none = json.loads((out_none / "run.json").read_text())
    assert meta_none["parameters_frozen_before_oos"] is False
    assert meta_none["freeze_status"] == "unverified"
    assert meta_none["freeze_verification"]["record_provided"] is False
    assert meta_none["freeze_verification"]["parameter_consistency"] == "not_provided"
    assert meta_none["freeze_verification"]["temporal_consistency"] == "not_provided"
    assert meta_none["freeze_verification"]["prior_freeze_verification"] == "unverified"
    assert meta_none["freeze_verification"]["independent_evidence_verified"] is False

    # Case 2: Parameter hash mismatch -> reject
    bad_hash_freeze = runner.ParameterFreezeRecord(
        freeze_id="freeze-bad-hash",
        parameter_hash="0" * 64,
        research_start=date(2022, 1, 3),
        research_end=date(2022, 12, 30),
        frozen_at="2022-12-31T00:00:00+00:00",
        freeze_source="local_record",
    )
    with pytest.raises(ContractValidationError, match="hash|mismatch"):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            **common_kwargs,
            research_start=date(2022, 1, 3),
            research_end=date(2022, 12, 30),
            start=date(2023, 1, 3),
            end=date(2023, 6, 30),
            freeze_record=bad_hash_freeze,
            output_dir=tmp_path / "case2_bad_hash",
        )

    # Case 3: Research period mismatch -> reject
    bad_window_freeze = runner.ParameterFreezeRecord(
        freeze_id="freeze-bad-window",
        parameter_hash=param_hash,
        research_start=date(2021, 1, 4),
        research_end=date(2022, 12, 30),
        frozen_at="2022-12-31T00:00:00+00:00",
        freeze_source="local_record",
    )
    with pytest.raises(ContractValidationError, match="research window"):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            **common_kwargs,
            research_start=date(2022, 1, 3),
            research_end=date(2022, 12, 30),
            start=date(2023, 1, 3),
            end=date(2023, 6, 30),
            freeze_record=bad_window_freeze,
            output_dir=tmp_path / "case3_bad_window",
        )

    # Case 4: Invalid frozen_at format or missing explicit timezone -> reject
    for bad_ts in (
        "not-a-timestamp",
        "2022-12-31",
        "2022-12-31T00:00:00",
        "2022-13-45T00:00:00+00:00",
    ):
        with pytest.raises(ContractValidationError, match="frozen_at|timezone"):
            runner.ParameterFreezeRecord(
                freeze_id="freeze-bad-ts",
                parameter_hash=param_hash,
                research_start=date(2022, 1, 3),
                research_end=date(2022, 12, 30),
                frozen_at=bad_ts,
                freeze_source="local_record",
            )

    # Case 5a: Declared frozen_at at or after OOS start boundary -> reject
    for late_ts in (
        "2023-01-03T00:00:00-05:00",  # exact OOS start boundary in America/New_York
        "2023-01-03T10:00:00-05:00",  # during OOS Day 1
        "2024-06-01T00:00:00+00:00",  # post-OOS
    ):
        late_freeze = runner.ParameterFreezeRecord(
            freeze_id="freeze-late",
            parameter_hash=param_hash,
            research_start=date(2022, 1, 3),
            research_end=date(2022, 12, 30),
            frozen_at=late_ts,
            freeze_source="local_record",
        )
        with pytest.raises(ContractValidationError, match="OOS|precede|boundary"):
            runner.run_regime_allocation_study(
                calendar_mode="observed_union",
                **common_kwargs,
                research_start=date(2022, 1, 3),
                research_end=date(2022, 12, 30),
                start=date(2023, 1, 3),
                end=date(2023, 6, 30),
                freeze_record=late_freeze,
                output_dir=tmp_path / f"case5_late_{late_ts[:10]}",
            )

    # Case 5b: Declared frozen_at before research data cutoff boundary -> reject
    # 2022-12-30T00:00:00+00:00 is 2022-12-29T19:00:00-05:00 in America/New_York (< 2022-12-30)
    early_freeze = runner.ParameterFreezeRecord(
        freeze_id="freeze-early",
        parameter_hash=param_hash,
        research_start=date(2022, 1, 3),
        research_end=date(2022, 12, 30),
        frozen_at="2022-12-30T00:00:00+00:00",
        freeze_source="local_record",
    )
    with pytest.raises(ContractValidationError, match="research|cutoff|precedes"):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            **common_kwargs,
            research_start=date(2022, 1, 3),
            research_end=date(2022, 12, 30),
            start=date(2023, 1, 3),
            end=date(2023, 6, 30),
            freeze_record=early_freeze,
            output_dir=tmp_path / "case5_early",
        )

    # Case 6 & 7: Post-hoc JSON record with backdated historical frozen_at and non-empty
    # freeze_source MUST execute cleanly with consistent parameter/temporal status
    # while NEVER asserting verified prior freeze or precise temporal consistency without availability timestamps.
    post_hoc_file = tmp_path / "post_hoc_backdated_freeze.json"
    post_hoc_file.write_text(
        json.dumps(
            {
                "freeze_id": "post-hoc-backdated-001",
                "parameter_hash": param_hash,
                "research_start": "2022-01-03",
                "research_end": "2022-12-30",
                "frozen_at": "2022-12-31T12:00:00Z",
                "freeze_source": "claimed_pre_oos_committee_signoff",
            }
        )
    )
    out_post_hoc = tmp_path / "case6_7_post_hoc"
    comp_post_hoc = runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        **common_kwargs,
        research_start=date(2022, 1, 3),
        research_end=date(2022, 12, 30),
        start=date(2023, 1, 3),
        end=date(2023, 6, 30),
        freeze_record=post_hoc_file,
        output_dir=out_post_hoc,
    )
    meta_post_hoc = json.loads((out_post_hoc / "run.json").read_text())
    assert meta_post_hoc["parameters_frozen_before_oos"] is False
    assert meta_post_hoc["freeze_status"] == "unverified"
    assert meta_post_hoc["study_mode"] == "out_of_sample_unverified_freeze"
    fv = meta_post_hoc["freeze_verification"]
    assert fv["record_provided"] is True
    assert fv["parameter_consistency"] == "consistent"
    assert fv["temporal_consistency"] == "unverified"
    assert fv["prior_freeze_verification"] == "unverified"
    assert fv["independent_evidence_verified"] is False
    assert comp_post_hoc["parameters_frozen_before_oos"] is False
    assert comp_post_hoc["freeze_status"] == "unverified"
    assert comp_post_hoc["freeze_verification"] == fv


@scenario(
    FEATURE,
    "Evaluate independent Research and Out-of-Sample periods under continuous carryover with unverified prior freeze",
)
@pytest.mark.requirement("SP-057")
@pytest.mark.requirement("SP-058")
def test_continuous_carryover_research_and_oos_bdd(tmp_path):
    pass


@given(
    "verified historical SPY and SSO Snapshot inputs with non-overlapping Research and Out-of-Sample windows and a consistent declared freeze record",
    target_fixture="carryover_oos_args",
)
def carryover_oos_args(tmp_path):
    runner = _regime_runner()
    param_hash = runner.compute_regime_parameter_hash(
        calendar_mode="observed_union",
        signal_instrument="SPY",
        base_instrument="SPY",
        leveraged_instrument="SSO",
        sma_windows=(10, 250),
        buffer_pct=0.02,
        regime_weights={
            "warmup": {},
            "all_above": {"SSO": 1.0},
            "partial_above": {"SPY": 1.0},
            "all_below": {},
        },
        initial_capital=10000.0,
        contribution_amount=1000.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=0.0,
        sell_fee_bps=0.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="none",
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
    )
    freeze = runner.ParameterFreezeRecord(
        freeze_id="bdd-spy-sso-freeze",
        parameter_hash=param_hash,
        research_start=date(2021, 1, 4),
        research_end=date(2022, 12, 30),
        frozen_at="2022-12-31T00:00:00+00:00",
        freeze_source="local_declaration",
    )
    return {
        "signal_prices": YAHOO_FILES / "etfs/SPY.csv",
        "signal_manifest": YAHOO_MANIFEST,
        "signal_member": "etfs/SPY.csv",
        "signal_instrument": "SPY",
        "base_prices": YAHOO_FILES / "etfs/SPY.csv",
        "base_manifest": YAHOO_MANIFEST,
        "base_member": "etfs/SPY.csv",
        "base_instrument": "SPY",
        "leveraged_prices": LEV_FILES / "etfs/SSO.csv",
        "leveraged_manifest": LEV_MANIFEST,
        "leveraged_member": "etfs/SSO.csv",
        "leveraged_instrument": "SSO",
        "research_start": date(2021, 1, 4),
        "research_end": date(2022, 12, 30),
        "start": date(2023, 1, 3),
        "end": date(2023, 12, 29),
        "sma_windows": (10, 250),
        "buffer_pct": 0.02,
        "initial_capital": 10000.0,
        "contribution_amount": 1000.0,
        "freeze_record": freeze,
        "output_dir": tmp_path / "bdd_carryover_oos",
    }


@when(
    "the regime-allocation runner executes a continuous carryover study across Research and Out-of-Sample windows",
    target_fixture="carryover_oos_output",
)
def run_carryover_oos_study(carryover_oos_args):
    runner = _regime_runner()
    return runner.run_regime_allocation_study(
        calendar_mode="observed_union", **carryover_oos_args
    )


@then(
    "parameter consistency is verified while temporal consistency and prior freeze remain unverified for date-only Snapshot inputs"
)
def check_carryover_freeze_status(carryover_oos_output, carryover_oos_args):
    out_dir = carryover_oos_args["output_dir"]
    run_meta = json.loads((out_dir / "run.json").read_text())
    assert run_meta["parameters_frozen_before_oos"] is False
    assert run_meta["freeze_status"] == "unverified"
    fv = run_meta["freeze_verification"]
    assert fv["parameter_consistency"] == "consistent"
    assert fv["temporal_consistency"] == "unverified"
    assert fv["prior_freeze_verification"] == "unverified"
    assert fv["independent_evidence_verified"] is False


@then(
    "independent Research Period, Out-of-Sample Period, and Full Simulation Period metrics and baseline comparisons are reported for all three strategies"
)
def check_carryover_period_outputs(carryover_oos_output, carryover_oos_args):
    out_dir = carryover_oos_args["output_dir"]
    periods = carryover_oos_output["periods"]
    assert set(periods.keys()) == {"research", "out_of_sample", "full"}
    for p_name in ("research", "out_of_sample", "full"):
        block = periods[p_name]
        assert "window" in block
        assert "metrics" in block
        assert "comparisons" in block
        assert set(block["metrics"].keys()) == {
            "base_buy_and_hold",
            "leveraged_buy_and_hold",
            "three_state_regime",
        }
        assert set(block["comparisons"].keys()) == {
            "vs_base_buy_and_hold",
            "vs_leveraged_buy_and_hold",
        }
        # All 3 strategies share identical session_count and external_cash_flow within each period
        base_m = block["metrics"]["base_buy_and_hold"]
        for strat_key in ("leveraged_buy_and_hold", "three_state_regime"):
            sm = block["metrics"][strat_key]
            assert sm["session_count"] == base_m["session_count"]
            assert sm["external_cash_flow"] == pytest.approx(
                base_m["external_cash_flow"]
            )
    # OOS starting_equity must match each strategy's actual carried-over equity at research_end
    oos_block = periods["out_of_sample"]
    assert oos_block["prior_session"] == "2022-12-30"
    for strat_key in (
        "base_buy_and_hold",
        "leveraged_buy_and_hold",
        "three_state_regime",
    ):
        with (out_dir / f"{strat_key}_equity.csv").open() as handle:
            rows = {
                r["session"]: float(r["total_equity"]) for r in csv.DictReader(handle)
            }
        prior_eq = rows["2022-12-30"]
        assert oos_block["metrics"][strat_key]["starting_equity"] == pytest.approx(
            prior_eq
        )
        assert oos_block["metrics"][strat_key]["starting_equity"] != pytest.approx(
            10000.0
        )
        assert oos_block["metrics"][strat_key]["twr"] != pytest.approx(
            periods["full"]["metrics"][strat_key]["twr"]
        )


def _write_verified_csv_snapshot(
    directory: Path,
    name: str,
    rows: list[tuple[str, float, float]],
) -> tuple[Path, Path]:
    """Write deterministic OHLC CSV and matching SHA-256 Snapshot manifest in tmp_path."""
    csv_path = directory / f"{name}.csv"
    with csv_path.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Date", "Open", "Close"])
        for dt_str, open_px, close_px in rows:
            writer.writerow([dt_str, f"{open_px:.6f}", f"{close_px:.6f}"])
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    manifest_path = directory / f"{name}_manifest.yaml"
    manifest_path.write_text(
        f"id: syn-{name}\n"
        f"dataset_id: market-data-daily\n"
        f"source_id: synthetic\n"
        f"sha256: {digest}\n"
    )
    return csv_path, manifest_path


@pytest.mark.requirement("SP-058")
def test_split_signal_configuration_is_recorded_independently_of_portfolio_splits(
    tmp_path,
):
    runner = _regime_runner()
    rows = [(f"2025-01-0{i}", float(100 + i), float(100 + i)) for i in range(1, 7)]
    base, manifest = _write_verified_csv_snapshot(tmp_path, "BASE", rows)
    lev, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", rows)
    for path, manifest_path, name in (
        (base, manifest, "BASE"),
        (lev, lev_manifest, "LEV"),
    ):
        lines = path.read_text().splitlines()
        path.write_text(
            "\n".join(
                [lines[0] + ",Stock Splits"] + [line + ",0" for line in lines[1:]]
            )
            + "\n"
        )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(
            f"id: syn-{name}\ndataset_id: market-data-daily\nsource_id: synthetic\nsha256: {digest}\n"
        )
    out = tmp_path / "result"
    runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        signal_prices=base,
        signal_manifest=manifest,
        signal_instrument="BASE",
        base_prices=base,
        base_manifest=manifest,
        base_instrument="BASE",
        leveraged_prices=lev,
        leveraged_manifest=lev_manifest,
        leveraged_instrument="LEV",
        start=date(2025, 1, 1),
        end=date(2025, 1, 6),
        output_dir=out,
        sma_windows=(2, 3),
        signal_split_mode="raw_split_aware",
        adjustment_semantics="unadjusted_close",
        apply_splits=False,
    )
    run = json.loads((out / "run.json").read_text())
    assert run["signal_split_mode"] == "raw_split_aware"
    assert run["signal_action_availability"] == "session_assumed_unverified"
    assert run["provenance"]["BASE"]["adjustment_semantics"] == "unadjusted_close"
    assert run["apply_splits"] is False


@pytest.mark.requirement("SP-053")
def test_split_aware_runner_rejects_absent_action_data(tmp_path):
    runner = _regime_runner()
    rows = [(f"2025-01-0{i}", 100.0, 100.0) for i in range(1, 7)]
    base, manifest = _write_verified_csv_snapshot(tmp_path, "BASE", rows)
    lev, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", rows)
    with pytest.raises(ValueError, match="Stock Splits"):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            signal_prices=base,
            signal_manifest=manifest,
            signal_instrument="BASE",
            base_prices=base,
            base_manifest=manifest,
            base_instrument="BASE",
            leveraged_prices=lev,
            leveraged_manifest=lev_manifest,
            leveraged_instrument="LEV",
            start=date(2025, 1, 1),
            end=date(2025, 1, 6),
            output_dir=tmp_path / "result",
            sma_windows=(2, 3),
            signal_split_mode="raw_split_aware",
            adjustment_semantics="unadjusted_close",
        )


@pytest.mark.requirement("SP-055")
@pytest.mark.parametrize(
    "options,column",
    [
        ({"apply_splits": True}, "Stock Splits"),
        ({"dividend_mode": "cash"}, "Dividends"),
    ],
)
def test_accounting_rejects_missing_action_columns(tmp_path, options, column):
    runner = _regime_runner()
    rows = [(f"2025-01-0{i}", 100.0, 100.0) for i in range(1, 7)]
    base, manifest = _write_verified_csv_snapshot(tmp_path, "BASE", rows)
    lev, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", rows)
    with pytest.raises(ValueError, match=column):
        runner.run_regime_allocation_study(
            calendar_mode="observed_union",
            signal_prices=base,
            signal_manifest=manifest,
            signal_instrument="BASE",
            base_prices=base,
            base_manifest=manifest,
            base_instrument="BASE",
            leveraged_prices=lev,
            leveraged_manifest=lev_manifest,
            leveraged_instrument="LEV",
            start=date(2025, 1, 1),
            end=date(2025, 1, 6),
            output_dir=tmp_path / "out",
            adjustment_semantics="unadjusted_close",
            **options,
        )


@pytest.mark.requirement("SP-048", "SP-058")
def test_runner_calendar_preserves_session_missing_from_both_instruments(tmp_path):
    runner = _regime_runner()
    rows = [("2025-01-02", 100, 100), ("2025-01-06", 101, 101)]
    base, manifest = _write_verified_csv_snapshot(tmp_path, "BASE", rows)
    lev, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", rows)
    calendar = tmp_path / "calendar.json"
    calendar.write_text(
        json.dumps(
            {
                "id": "test-market",
                "version": "1",
                "source": "test",
                "timezone": "UTC",
                "coverage_start": "2025-01-02",
                "coverage_end": "2025-01-06",
                "sessions": ["2025-01-02", "2025-01-03", "2025-01-06"],
            }
        )
    )
    out = tmp_path / "out"
    runner.run_regime_allocation_study(
        signal_prices=base,
        signal_manifest=manifest,
        signal_instrument="BASE",
        base_prices=base,
        base_manifest=manifest,
        base_instrument="BASE",
        leveraged_prices=lev,
        leveraged_manifest=lev_manifest,
        leveraged_instrument="LEV",
        start=date(2025, 1, 2),
        end=date(2025, 1, 6),
        output_dir=out,
        sma_windows=(1, 2),
        timezone="UTC",
        calendar=calendar,
        calendar_sha256=hashlib.sha256(calendar.read_bytes()).hexdigest(),
    )
    run = json.loads((out / "run.json").read_text())
    assert run["calendar"]["id"] == "test-market"
    with (out / "base_buy_and_hold_equity.csv").open() as f:
        equity = list(csv.DictReader(f))
    assert [r["session"] for r in equity] == ["2025-01-02", "2025-01-03", "2025-01-06"]
    assert json.loads(equity[1]["valuation"])["BASE"]["stale"] is True


@pytest.mark.requirement("SP-058")
def test_calendar_identity_changes_parameter_hash():
    runner = _regime_runner()
    params = {
        "signal_instrument": "S",
        "base_instrument": "B",
        "leveraged_instrument": "L",
        "sma_windows": (2, 3),
        "buffer_pct": 0.02,
        "regime_weights": {"all_above": {"L": 1}},
        "initial_capital": 1000,
        "contribution_amount": 0,
        "contribution_day": 1,
        "non_trading_day_rule": "next_trading_day",
        "buy_fee_bps": 0,
        "sell_fee_bps": 0,
        "min_fee": 0,
        "sell_tax_bps": 0,
        "slippage_bps": 0,
        "dividend_mode": "none",
        "apply_splits": False,
        "price_column": "Close",
        "execution_price_column": "Open",
    }
    a = runner.compute_regime_parameter_hash(
        **params, calendar_mode="explicit", calendar_sha256="a" * 64
    )
    b = runner.compute_regime_parameter_hash(
        **params, calendar_mode="explicit", calendar_sha256="b" * 64
    )
    assert a != b
    c = runner.compute_regime_parameter_hash(
        **params, calendar_mode="observed_union", timezone="Asia/Taipei"
    )
    d = runner.compute_regime_parameter_hash(
        **params, calendar_mode="observed_union", timezone="America/New_York"
    )
    assert c != d


@pytest.mark.requirement("SP-058")
def test_regime_cli_accepts_exchange_timezone():
    from selective_prediction.cli import parser

    args = parser().parse_args(
        ["regime-allocation", "--output", "unused", "--timezone", "Asia/Taipei"]
    )
    assert args.timezone == "Asia/Taipei"


@pytest.mark.requirement("SP-057")
def test_r02b_period_evaluation_flat_oos_dca_and_rebased_mdd():
    """R02-B Criteria 1, 2, 3: Flat OOS zero return, OOS-only DCA zero TWR, and rebased OOS MDD."""
    ev = PortfolioEvaluator()

    # Criterion 1: Research doubles (+100%), OOS flat -> OOS return == 0.0, not +100%
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),
        date(2025, 1, 8),
        date(2025, 1, 9),
    )
    prices_flat_oos = (100.0, 150.0, 200.0, 200.0, 200.0, 200.0)
    pmd = PortfolioMarketData(
        portfolio_id="r02b-flat-oos",
        assets={"ETF": _md("ETF", tuple(zip(days, prices_flat_oos, strict=True)))},
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    win = CommonEvaluationWindow(
        start=days[0], end=days[-1], training_cutoffs={"ETF": date(2025, 1, 1)}
    )
    res_flat = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_flat_oos", initial_capital=10000.0, weights={"ETF": 1.0}
    ).run(pmd, win)

    res_m = {
        m.name: m.value
        for m in ev.evaluate(res_flat, period_start=days[0], period_end=days[2]).items
    }
    oos_m = {
        m.name: m.value
        for m in ev.evaluate(res_flat, period_start=days[3], period_end=days[5]).items
    }
    full_m = {m.name: m.value for m in ev.evaluate(res_flat).items}

    assert res_m["starting_equity"] == pytest.approx(10000.0)
    assert res_m["final_equity"] == pytest.approx(20000.0)
    assert res_m["twr"] == pytest.approx(1.0)
    assert res_m["total_return"] == pytest.approx(1.0)
    assert full_m["twr"] == pytest.approx(1.0)

    assert oos_m["starting_equity"] == pytest.approx(20000.0)
    assert oos_m["initial_capital"] == pytest.approx(20000.0)
    assert oos_m["external_cash_flow"] == pytest.approx(0.0)
    assert oos_m["total_invested_capital"] == pytest.approx(20000.0)
    assert oos_m["final_equity"] == pytest.approx(20000.0)
    assert oos_m["investment_pnl"] == pytest.approx(0.0, abs=1e-9)
    assert oos_m["twr"] == pytest.approx(0.0, abs=1e-9)
    assert oos_m["total_return"] == pytest.approx(0.0, abs=1e-9)
    assert oos_m["annualized_twr"] == pytest.approx(0.0, abs=1e-9)
    assert oos_m["cagr"] == pytest.approx(0.0, abs=1e-9)
    assert oos_m["xirr"] == pytest.approx(0.0, abs=1e-6)
    assert oos_m["mdd"] == pytest.approx(0.0, abs=1e-9)

    # Criterion 2: OOS has ONLY an external cash injection (+5000 on OOS Day 1), flat price, zero cost -> OOS TWR == 0
    res_dca = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_oos_dca",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=5000.0,
            frequency="custom_dates",
            custom_dates=(days[3],),
        ),
    ).run(pmd, win)
    oos_dca = {
        m.name: m.value
        for m in ev.evaluate(res_dca, period_start=days[3], period_end=days[5]).items
    }
    res_dca_m = {
        m.name: m.value
        for m in ev.evaluate(res_dca, period_start=days[0], period_end=days[2]).items
    }
    assert res_dca_m["external_cash_flow"] == pytest.approx(0.0)
    assert oos_dca["starting_equity"] == pytest.approx(20000.0)
    assert oos_dca["external_cash_flow"] == pytest.approx(5000.0)
    assert oos_dca["total_invested_capital"] == pytest.approx(25000.0)
    assert oos_dca["final_equity"] == pytest.approx(25000.0)
    assert oos_dca["investment_pnl"] == pytest.approx(0.0, abs=1e-9)
    assert oos_dca["twr"] == pytest.approx(0.0, abs=1e-9)
    assert oos_dca["total_return"] == pytest.approx(0.0, abs=1e-9)
    assert oos_dca["xirr"] == pytest.approx(0.0, abs=1e-6)
    assert oos_dca["mdd"] == pytest.approx(0.0, abs=1e-9)

    # Criterion 3a: Research peak 200 -> 150, OOS 160 -> 144 -> 150 => OOS MDD == -0.10 (NOT -0.28!)
    prices_mdd = (100.0, 200.0, 150.0, 160.0, 144.0, 150.0)
    pmd_mdd = PortfolioMarketData(
        portfolio_id="r02b-mdd",
        assets={"ETF": _md("ETF", tuple(zip(days, prices_mdd, strict=True)))},
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    res_mdd = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_mdd", initial_capital=10000.0, weights={"ETF": 1.0}
    ).run(pmd_mdd, win)
    res_mdd_m = {
        m.name: m.value
        for m in ev.evaluate(res_mdd, period_start=days[0], period_end=days[2]).items
    }
    oos_mdd_m = {
        m.name: m.value
        for m in ev.evaluate(res_mdd, period_start=days[3], period_end=days[5]).items
    }
    full_mdd_m = {m.name: m.value for m in ev.evaluate(res_mdd).items}
    assert res_mdd_m["mdd"] == pytest.approx(150.0 / 200.0 - 1.0)  # -0.25
    assert oos_mdd_m["mdd"] == pytest.approx(144.0 / 160.0 - 1.0)  # -0.10
    assert full_mdd_m["mdd"] == pytest.approx(144.0 / 200.0 - 1.0)  # -0.28

    # Criterion 3b: OOS Day 1 immediate drop (150 -> 135 -> 140 -> 150) is captured from entry peak 1.0
    prices_day1_dd = (100.0, 200.0, 150.0, 135.0, 140.0, 150.0)
    pmd_day1_dd = PortfolioMarketData(
        portfolio_id="r02b-day1-mdd",
        assets={"ETF": _md("ETF", tuple(zip(days, prices_day1_dd, strict=True)))},
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    res_day1_dd = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_day1_mdd", initial_capital=10000.0, weights={"ETF": 1.0}
    ).run(pmd_day1_dd, win)
    oos_day1_dd = {
        m.name: m.value
        for m in ev.evaluate(
            res_day1_dd, period_start=days[3], period_end=days[5]
        ).items
    }
    assert oos_day1_dd["mdd"] == pytest.approx(135.0 / 150.0 - 1.0)  # -0.10


@pytest.mark.requirement("SP-057")
@pytest.mark.requirement("SP-058")
def test_r02b_boundary_pending_trade_day1_costs_and_gap_continuity():
    """R02-B Criteria 4, 5, 6: Carryover pending trade across boundary, OOS Day 1 costs, and gap exclusion."""
    ev = PortfolioEvaluator()

    # Criteria 4 & 5: Pending sell decided on research_end executes on OOS Day 1 Open with jump + 1% fee
    days = (
        date(2025, 1, 2),
        date(2025, 1, 3),
        date(2025, 1, 6),
        date(2025, 1, 7),  # research_end: signal drops below SMA -> schedules exit
        date(2025, 1, 8),  # OOS Day 1: executes sell at Open=130 with 100 bps fee
        date(2025, 1, 9),  # OOS Day 2: 100% cash
    )
    sig_close = (100.0, 120.0, 130.0, 90.0, 80.0, 80.0)
    lev_open = (100.0, 100.0, 100.0, 120.0, 130.0, 130.0)
    lev_close = (100.0, 100.0, 110.0, 120.0, 125.0, 125.0)
    pmd = PortfolioMarketData(
        portfolio_id="r02b-boundary-trade",
        assets={
            "SIG": _md("SIG", tuple(zip(days, sig_close, strict=True))),
            "LEV": _md("LEV", tuple(zip(days, lev_close, strict=True))),
        },
        execution_prices={
            "SIG": _md("SIG", tuple(zip(days, sig_close, strict=True))),
            "LEV": _md("LEV", tuple(zip(days, lev_open, strict=True))),
        },
        calendar=days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    win = CommonEvaluationWindow(
        start=days[0],
        end=days[-1],
        training_cutoffs={"SIG": date(2025, 1, 1), "LEV": date(2025, 1, 1)},
    )
    strat = RegimeAllocationStrategy(
        strategy_id="regime_boundary",
        initial_capital=10000.0,
        allocation_config=RegimeAllocationConfig(
            detector_config=RegimeDetectorConfig(
                signal_instrument="SIG",
                rules=(SmaBandRule(name="sma2", window=2, buffer_pct=0.0),),
            ),
            regime_weights={
                "warmup": {},
                "all_above": {"LEV": 1.0},
                "all_below": {},
            },
        ),
        execution_config=ExecutionConfig(
            buy_fee_bps=100.0,
            sell_fee_bps=100.0,
            execution_price_semantics="next_session_open",
        ),
    )
    result = strat.run(pmd, win)
    assert len(result.trades) == 2
    buy_trade, sell_trade = result.trades
    assert buy_trade.decision_date == days[1]
    assert buy_trade.execution_date == days[2]
    assert sell_trade.decision_date == days[3]  # decided at research_end
    assert sell_trade.execution_date == days[4]  # executed at OOS Day 1

    res_m = {
        m.name: m.value
        for m in ev.evaluate(result, period_start=days[0], period_end=days[3]).items
    }
    oos_m = {
        m.name: m.value
        for m in ev.evaluate(result, period_start=days[4], period_end=days[5]).items
    }

    expected_buy_notional = 10000.0 / 1.01
    expected_buy_fee = expected_buy_notional * 0.01
    expected_qty = expected_buy_notional / 100.0
    expected_res_end_equity = expected_qty * 120.0
    expected_sell_notional = expected_qty * 130.0
    expected_sell_fee = expected_sell_notional * 0.01
    expected_oos_final_equity = expected_sell_notional - expected_sell_fee
    expected_oos_return = expected_oos_final_equity / expected_res_end_equity - 1.0

    assert res_m["trade_count"] == 1
    assert res_m["total_transaction_cost"] == pytest.approx(expected_buy_fee)
    assert res_m["final_equity"] == pytest.approx(expected_res_end_equity)

    assert oos_m["starting_equity"] == pytest.approx(expected_res_end_equity)
    assert oos_m["final_equity"] == pytest.approx(expected_oos_final_equity)
    assert oos_m["twr"] == pytest.approx(expected_oos_return, rel=1e-9)
    assert oos_m["total_return"] == pytest.approx(expected_oos_return, rel=1e-9)
    assert oos_m["trade_count"] == 1
    assert oos_m["total_transaction_cost"] == pytest.approx(expected_sell_fee)
    assert oos_m["turnover"] == pytest.approx(
        expected_sell_notional / expected_oos_final_equity
    )

    # Criterion 6: Date gap between research_end and start maintains state without polluting Research or OOS
    gap_days = (
        date(2025, 1, 2),  # Research
        date(2025, 1, 3),  # Research end
        date(2025, 1, 6),  # Gap day 1 (+5000 DCA, big rally to 150)
        date(2025, 1, 7),  # Gap day 2 (DCA invests at 200)
        date(2025, 1, 8),  # OOS Day 1 (price 200)
        date(2025, 1, 9),  # OOS Day 2 (price 220 -> +10% OOS return)
        date(2025, 1, 10),  # OOS Day 3 (price 220)
    )
    gap_prices = (100.0, 110.0, 150.0, 200.0, 200.0, 220.0, 220.0)
    pmd_gap = PortfolioMarketData(
        portfolio_id="r02b-gap",
        assets={"ETF": _md("ETF", tuple(zip(gap_days, gap_prices, strict=True)))},
        calendar=gap_days,
        calendar_id="syn",
        timezone="UTC",
        currency="USD",
        periods_per_year=252,
    )
    win_gap = CommonEvaluationWindow(
        start=gap_days[0], end=gap_days[-1], training_cutoffs={"ETF": date(2025, 1, 1)}
    )
    res_gap = MultiAssetBuyAndHoldStrategy(
        strategy_id="bh_gap",
        initial_capital=10000.0,
        weights={"ETF": 1.0},
        cash_flow_schedule=CashFlowScheduleConfig(
            contribution_amount=5000.0,
            frequency="custom_dates",
            custom_dates=(gap_days[2],),
        ),
    ).run(pmd_gap, win_gap)

    gap_res_m = {
        m.name: m.value
        for m in ev.evaluate(
            res_gap, period_start=gap_days[0], period_end=gap_days[1]
        ).items
    }
    gap_oos_m = {
        m.name: m.value
        for m in ev.evaluate(
            res_gap, period_start=gap_days[4], period_end=gap_days[6]
        ).items
    }
    # Research excludes gap rally and gap DCA
    assert gap_res_m["twr"] == pytest.approx(0.10)
    assert gap_res_m["external_cash_flow"] == pytest.approx(0.0)
    assert gap_res_m["trade_count"] == 1
    # OOS starts from carried-over equity at end of gap (gap_days[3]: 100*200 + 5000 = 25000)
    assert gap_oos_m["starting_equity"] == pytest.approx(25000.0)
    assert gap_oos_m["external_cash_flow"] == pytest.approx(0.0)
    assert gap_oos_m["trade_count"] == 0  # gap DCA buy on gap_days[3] excluded from OOS
    assert gap_oos_m["twr"] == pytest.approx(0.10)  # 220 / 200 - 1
    assert gap_oos_m["final_equity"] == pytest.approx(27500.0)


@pytest.mark.requirement("SP-058")
def test_r02b_runner_three_way_periods_gap_and_future_perturbation_invariance(tmp_path):
    """R02-B Criteria 6, 7, 8: Runner gap disclosure, future-OOS perturbation invariance, and 3-way parity."""
    runner = _regime_runner()

    # Deterministic 10-session synthetic data:
    # Research: 2025-01-02 .. 2025-01-07 (4 sessions)
    # Gap:      2025-01-08 .. 2025-01-09 (2 sessions)
    # OOS:      2025-01-10 .. 2025-01-15 (4 sessions)
    base_rows_a = [
        ("2025-01-02", 100.0, 100.0),
        ("2025-01-03", 105.0, 105.0),
        ("2025-01-06", 110.0, 110.0),
        ("2025-01-07", 115.0, 115.0),
        ("2025-01-08", 120.0, 120.0),
        ("2025-01-09", 125.0, 125.0),
        ("2025-01-10", 125.0, 130.0),
        ("2025-01-13", 130.0, 135.0),
        ("2025-01-14", 135.0, 140.0),
        ("2025-01-15", 140.0, 145.0),
    ]
    lev_rows_a = [
        ("2025-01-02", 50.0, 50.0),
        ("2025-01-03", 55.0, 55.0),
        ("2025-01-06", 60.0, 60.0),
        ("2025-01-07", 65.0, 65.0),
        ("2025-01-08", 70.0, 70.0),
        ("2025-01-09", 75.0, 75.0),
        ("2025-01-10", 75.0, 80.0),
        ("2025-01-13", 80.0, 85.0),
        ("2025-01-14", 85.0, 90.0),
        ("2025-01-15", 90.0, 95.0),
    ]
    # Perturbed OOS future prices (identical through 2025-01-09, huge crash/rally in OOS!)
    base_rows_b = base_rows_a[:6] + [
        ("2025-01-10", 125.0, 50.0),
        ("2025-01-13", 50.0, 40.0),
        ("2025-01-14", 40.0, 30.0),
        ("2025-01-15", 30.0, 25.0),
    ]
    lev_rows_b = lev_rows_a[:6] + [
        ("2025-01-10", 75.0, 20.0),
        ("2025-01-13", 20.0, 15.0),
        ("2025-01-14", 15.0, 10.0),
        ("2025-01-15", 10.0, 5.0),
    ]

    dir_a = tmp_path / "snap_a"
    dir_b = tmp_path / "snap_b"
    dir_a.mkdir()
    dir_b.mkdir()
    base_csv_a, base_man_a = _write_verified_csv_snapshot(dir_a, "BASE", base_rows_a)
    lev_csv_a, lev_man_a = _write_verified_csv_snapshot(dir_a, "LEV", lev_rows_a)
    base_csv_b, base_man_b = _write_verified_csv_snapshot(dir_b, "BASE", base_rows_b)
    lev_csv_b, lev_man_b = _write_verified_csv_snapshot(dir_b, "LEV", lev_rows_b)

    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"
    comp_a = runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        signal_prices=base_csv_a,
        signal_manifest=base_man_a,
        signal_instrument="BASE",
        base_prices=base_csv_a,
        base_manifest=base_man_a,
        base_instrument="BASE",
        leveraged_prices=lev_csv_a,
        leveraged_manifest=lev_man_a,
        leveraged_instrument="LEV",
        research_start=date(2025, 1, 2),
        research_end=date(2025, 1, 7),
        start=date(2025, 1, 10),
        end=date(2025, 1, 15),
        sma_windows=(2, 3),
        buffer_pct=0.0,
        initial_capital=10000.0,
        contribution_amount=1000.0,
        contribution_day=10,
        timezone="UTC",
        output_dir=out_a,
    )
    comp_b = runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        signal_prices=base_csv_b,
        signal_manifest=base_man_b,
        signal_instrument="BASE",
        base_prices=base_csv_b,
        base_manifest=base_man_b,
        base_instrument="BASE",
        leveraged_prices=lev_csv_b,
        leveraged_manifest=lev_man_b,
        leveraged_instrument="LEV",
        research_start=date(2025, 1, 2),
        research_end=date(2025, 1, 7),
        start=date(2025, 1, 10),
        end=date(2025, 1, 15),
        sma_windows=(2, 3),
        buffer_pct=0.0,
        initial_capital=10000.0,
        contribution_amount=1000.0,
        contribution_day=10,
        timezone="UTC",
        output_dir=out_b,
    )

    # Gap window explicitly disclosed
    assert comp_a["gap_window"]["has_gap_sessions"] is True
    assert comp_a["gap_window"]["session_count"] == 2
    assert comp_a["gap_window"]["first_session"] == "2025-01-08"
    assert comp_a["gap_window"]["last_session"] == "2025-01-09"
    assert comp_a["periods"]["out_of_sample"]["prior_session"] == "2025-01-09"

    # Perturbing OOS future prices MUST NOT change Research Period metrics, decisions, or parameter hash
    meta_a = json.loads((out_a / "run.json").read_text())
    meta_b = json.loads((out_b / "run.json").read_text())
    assert meta_a["parameter_hash"] == meta_b["parameter_hash"]
    assert comp_a["periods"]["research"] == comp_b["periods"]["research"]
    assert (
        comp_a["periods"]["out_of_sample"]["metrics"]["base_buy_and_hold"]["twr"]
        != comp_b["periods"]["out_of_sample"]["metrics"]["base_buy_and_hold"]["twr"]
    )
    for strat_key in (
        "base_buy_and_hold",
        "leveraged_buy_and_hold",
        "three_state_regime",
    ):
        with (
            (out_a / f"{strat_key}_trades.csv").open() as ha,
            (out_b / f"{strat_key}_trades.csv").open() as hb,
        ):
            trades_a = [
                r for r in csv.DictReader(ha) if r["execution_date"] <= "2025-01-07"
            ]
            trades_b = [
                r for r in csv.DictReader(hb) if r["execution_date"] <= "2025-01-07"
            ]
        assert trades_a == trades_b

    # All 3 strategies share identical period dates, session count, and external cash flows
    for p_name in ("research", "out_of_sample", "full"):
        p_block = comp_a["periods"][p_name]
        base_m = p_block["metrics"]["base_buy_and_hold"]
        for strat_key in ("leveraged_buy_and_hold", "three_state_regime"):
            sm = p_block["metrics"][strat_key]
            assert sm["session_count"] == base_m["session_count"]
            assert sm["external_cash_flow"] == pytest.approx(
                base_m["external_cash_flow"]
            )

    # Single-period fixed-parameter backtest remains backward compatible
    out_single = tmp_path / "run_single"
    comp_single = runner.run_regime_allocation_study(
        calendar_mode="observed_union",
        signal_prices=base_csv_a,
        signal_manifest=base_man_a,
        signal_instrument="BASE",
        base_prices=base_csv_a,
        base_manifest=base_man_a,
        base_instrument="BASE",
        leveraged_prices=lev_csv_a,
        leveraged_manifest=lev_man_a,
        leveraged_instrument="LEV",
        start=date(2025, 1, 2),
        end=date(2025, 1, 15),
        sma_windows=(2, 3),
        buffer_pct=0.0,
        initial_capital=10000.0,
        timezone="UTC",
        output_dir=out_single,
    )
    meta_single = json.loads((out_single / "run.json").read_text())
    assert meta_single["study_mode"] == "fixed_parameter_backtest"
    assert meta_single["oos_window"] is None
    assert set(comp_single["periods"].keys()) == {"full"}
    assert "metrics" in comp_single and "comparisons" in comp_single


@pytest.mark.requirement("SP-058")
@pytest.mark.parametrize(
    ("availability", "frozen_at", "expected"),
    [
        ("missing", "2025-01-03T08:00:00Z", "unverified"),
        ("date_only", "2025-01-03T08:00:00Z", "unverified"),
        ("known", "2025-01-03T08:00:00Z", "reject"),
        ("known", "2025-01-03T16:30:00Z", "consistent"),
        ("known", "2025-01-03T17:00:00Z", "consistent"),
        ("partial", "2025-01-03T08:00:00Z", "reject"),
        ("partial", "2025-01-03T17:00:00Z", "unverified"),
        ("late_execution", "2025-01-03T16:45:00Z", "reject"),
    ],
)
def test_r02a_research_availability_cutoff(
    tmp_path, monkeypatch, availability, frozen_at, expected
):
    """Date-only inputs cannot prove temporal consistency; known cutoffs still constrain it."""
    from selective_prediction.contracts import ContractValidationError

    runner = _regime_runner()
    rows = [
        ("2025-01-02", 100.0, 100.0),
        ("2025-01-03", 105.0, 105.0),
        ("2025-01-06", 110.0, 110.0),
        ("2025-01-07", 115.0, 115.0),
    ]
    base, base_manifest = _write_verified_csv_snapshot(tmp_path, "BASE", rows)
    lev, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", rows)
    original_load = runner.SnapshotDataInput.load

    def load_with_availability(self, *args, **kwargs):
        md = original_load(self, *args, **kwargs)
        observations = []
        for obs in md.observations:
            timestamp = datetime.fromisoformat(
                f"{obs.session_date.isoformat()}T16:30:00+00:00"
            )
            if availability == "missing":
                timestamp = None
            elif availability == "date_only":
                timestamp = obs.session_date
            elif (
                availability == "partial"
                and md.instrument == "LEV"
                and md.price_field == "Open"
            ):
                timestamp = None
            elif availability == "late_execution" and md.price_field == "Open":
                timestamp = datetime.fromisoformat(
                    f"{obs.session_date.isoformat()}T17:00:00+00:00"
                )
            observations.append(replace(obs, available_at=timestamp))
        return replace(md, observations=tuple(observations))

    monkeypatch.setattr(runner.SnapshotDataInput, "load", load_with_availability)
    weights = {
        "warmup": {},
        "all_above": {"LEV": 1.0},
        "partial_above": {"BASE": 1.0},
        "all_below": {},
    }
    parameter_hash = runner.compute_regime_parameter_hash(
        calendar_mode="observed_union",
        timezone="UTC",
        signal_instrument="BASE",
        base_instrument="BASE",
        leveraged_instrument="LEV",
        sma_windows=(2, 3),
        buffer_pct=0.02,
        regime_weights=weights,
        initial_capital=100000.0,
        contribution_amount=0.0,
        contribution_day=1,
        non_trading_day_rule="next_trading_day",
        buy_fee_bps=0.0,
        sell_fee_bps=0.0,
        min_fee=0.0,
        sell_tax_bps=0.0,
        slippage_bps=0.0,
        dividend_mode="none",
        apply_splits=False,
        price_column="Close",
        execution_price_column="Open",
    )
    freeze = runner.ParameterFreezeRecord(
        freeze_id="availability-cutoff",
        parameter_hash=parameter_hash,
        research_start=date(2025, 1, 2),
        research_end=date(2025, 1, 3),
        frozen_at=frozen_at,
        freeze_source="declared",
    )
    kwargs = {
        "signal_prices": base,
        "signal_manifest": base_manifest,
        "signal_instrument": "BASE",
        "base_prices": base,
        "base_manifest": base_manifest,
        "base_instrument": "BASE",
        "leveraged_prices": lev,
        "leveraged_manifest": lev_manifest,
        "leveraged_instrument": "LEV",
        "research_start": freeze.research_start,
        "research_end": freeze.research_end,
        "start": date(2025, 1, 6),
        "end": date(2025, 1, 7),
        "sma_windows": (2, 3),
        "timezone": "UTC",
        "freeze_record": freeze,
        "output_dir": tmp_path / "output",
    }
    if expected == "reject":
        with pytest.raises(ContractValidationError, match="availability|cutoff"):
            runner.run_regime_allocation_study(calendar_mode="observed_union", **kwargs)
        return
    result = runner.run_regime_allocation_study(
        calendar_mode="observed_union", **kwargs
    )
    metadata = json.loads((kwargs["output_dir"] / "run.json").read_text())
    assert result["freeze_verification"]["temporal_consistency"] == expected
    assert metadata["freeze_verification"] == result["freeze_verification"]
    assert metadata["parameters_frozen_before_oos"] is False
    assert metadata["freeze_status"] == "unverified"
    if expected == "unverified":
        assert metadata["freeze_basis"]["research_cutoff_boundary"] is None
    else:
        assert metadata["freeze_basis"]["research_cutoff_boundary"] == (
            "2025-01-03T16:30:00+00:00"
        )


@pytest.mark.requirement("SP-058")
def test_independent_action_runner_provenance_and_freeze_identity(tmp_path):
    from selective_prediction.contracts import ContractValidationError

    runner = _regime_runner()
    base, base_manifest = _write_verified_csv_snapshot(
        tmp_path,
        "BASE",
        [("2025-01-02", 100, 100), ("2025-01-06", 25, 25), ("2025-01-07", 25, 25)],
    )
    lev, lev_manifest = _write_verified_csv_snapshot(
        tmp_path,
        "LEV",
        [
            ("2025-01-02", 100, 100),
            ("2025-01-03", 100, 100),
            ("2025-01-06", 100, 100),
            ("2025-01-07", 100, 100),
        ],
    )
    for path, manifest_path, name in (
        (base, base_manifest, "BASE"),
        (lev, lev_manifest, "LEV"),
    ):
        lines = path.read_text().splitlines()
        path.write_text(
            "\n".join(
                [lines[0] + ",Stock Splits"] + [line + ",0" for line in lines[1:]]
            )
            + "\n"
        )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest_path.write_text(
            f"id: syn-{name}\ndataset_id: market-data-daily\n"
            f"source_id: synthetic\nsha256: {digest}\n"
        )
    calendar = tmp_path / "calendar.json"
    calendar.write_text(
        json.dumps(
            {
                "id": "test-market",
                "version": "1",
                "source": "test",
                "timezone": "UTC",
                "coverage_start": "2025-01-02",
                "coverage_end": "2025-01-07",
                "sessions": [
                    "2025-01-02",
                    "2025-01-03",
                    "2025-01-06",
                    "2025-01-07",
                ],
            }
        )
    )
    action_path = tmp_path / "actions.json"
    event = {
        "instrument": "BASE",
        "event_id": "split-1",
        "effective_session": "2025-01-03",
        "kind": "split",
        "value": 4,
        "source_id": "synthetic-actions",
        "source_version": "1",
        "source_sha256": "a" * 64,
        "available_at": "2025-01-02",
    }
    action_path.write_text(json.dumps({"events": [event]}))
    action_sha = hashlib.sha256(action_path.read_bytes()).hexdigest()
    common = {
        "signal_prices": base,
        "signal_manifest": base_manifest,
        "signal_instrument": "BASE",
        "base_prices": base,
        "base_manifest": base_manifest,
        "base_instrument": "BASE",
        "leveraged_prices": lev,
        "leveraged_manifest": lev_manifest,
        "leveraged_instrument": "LEV",
        "research_start": date(2025, 1, 2),
        "research_end": date(2025, 1, 3),
        "start": date(2025, 1, 6),
        "end": date(2025, 1, 7),
        "sma_windows": (1, 2),
        "initial_capital": 1000.0,
        "timezone": "UTC",
        "calendar": calendar,
        "calendar_sha256": hashlib.sha256(calendar.read_bytes()).hexdigest(),
        "apply_splits": True,
        "signal_split_mode": "raw_split_aware",
        "adjustment_semantics": "unadjusted_close",
        "corporate_actions": action_path,
    }
    out = tmp_path / "first"
    runner.run_regime_allocation_study(
        **common, corporate_actions_sha256=action_sha, output_dir=out
    )
    run = json.loads((out / "run.json").read_text())
    assert run["corporate_actions"]["sha256"] == action_sha
    assert run["corporate_actions"]["events"] == [event]
    with (out / "base_buy_and_hold_equity.csv").open() as handle:
        equity = list(csv.DictReader(handle))
    assert float(equity[-1]["total_equity"]) == pytest.approx(1000)
    freeze = runner.ParameterFreezeRecord(
        freeze_id="actions",
        parameter_hash=run["parameter_hash"],
        research_start=common["research_start"],
        research_end=common["research_end"],
        frozen_at="2025-01-04T00:00:00Z",
        freeze_source="declared",
    )
    frozen_out = tmp_path / "fixed"
    runner.run_regime_allocation_study(
        **common,
        corporate_actions_sha256=action_sha,
        freeze_record=freeze,
        output_dir=frozen_out,
    )
    metadata = json.loads((frozen_out / "run.json").read_text())
    assert metadata["freeze_verification"]["temporal_consistency"] == "unverified"
    assert metadata["parameters_frozen_before_oos"] is False
    with pytest.raises(ContractValidationError, match="SHA-256"):
        runner.run_regime_allocation_study(
            **common,
            corporate_actions_sha256="0" * 64,
            output_dir=tmp_path / "bad-digest",
        )
    event["source_version"] = "2"
    action_path.write_text(json.dumps({"events": [event]}))
    with pytest.raises(ContractValidationError, match="hash mismatch"):
        runner.run_regime_allocation_study(
            **common,
            corporate_actions_sha256=hashlib.sha256(
                action_path.read_bytes()
            ).hexdigest(),
            freeze_record=freeze,
            output_dir=tmp_path / "changed",
        )

    # Recompute the identity for each input: a post-freeze timestamp must be
    # rejected even when other research observations have date-only availability.
    for available_at, expected_error in (
        ("2025-01-04T12:00:00+00:00", "precedes research data availability"),
        ("2025-01-02T12:00:00+00:00", "availability is unsafe"),
    ):
        event["available_at"] = available_at
        action_path.write_text(json.dumps({"events": [event]}))
        digest = hashlib.sha256(action_path.read_bytes()).hexdigest()
        parameter_hash = runner.compute_regime_parameter_hash(
            signal_instrument="BASE",
            base_instrument="BASE",
            leveraged_instrument="LEV",
            sma_windows=(1, 2),
            buffer_pct=0.02,
            regime_weights={
                "warmup": {},
                "all_above": {"LEV": 1.0},
                "partial_above": {"BASE": 1.0},
                "all_below": {},
            },
            initial_capital=1000,
            contribution_amount=0,
            contribution_day=1,
            non_trading_day_rule="next_trading_day",
            buy_fee_bps=0,
            sell_fee_bps=0,
            min_fee=0,
            sell_tax_bps=0,
            slippage_bps=0,
            dividend_mode="none",
            apply_splits=True,
            price_column="Close",
            execution_price_column="Open",
            signal_split_mode="raw_split_aware",
            adjustment_semantics="unadjusted_close",
            calendar_mode="explicit",
            calendar_sha256=common["calendar_sha256"],
            timezone="UTC",
            corporate_actions_sha256=digest,
        )
        timed_freeze = runner.ParameterFreezeRecord(
            freeze_id="timed-actions",
            parameter_hash=parameter_hash,
            research_start=common["research_start"],
            research_end=common["research_end"],
            frozen_at="2025-01-04T00:00:00Z",
            freeze_source="declared",
        )
        with pytest.raises(ContractValidationError, match=expected_error):
            runner.run_regime_allocation_study(
                **common,
                corporate_actions_sha256=digest,
                freeze_record=timed_freeze,
                output_dir=tmp_path / ("timed-" + available_at[8:10]),
            )


@pytest.mark.requirement("SP-048", "SP-058")
@pytest.mark.parametrize(
    "calendar_mode,event_day,include_session,expect_rejection",
    [
        ("explicit", "2025-01-02", False, True),
        ("explicit", "2025-01-07", False, True),
        ("observed_union", "2025-01-02", False, True),
        ("observed_union", "2025-01-07", False, True),
        ("explicit", "2025-01-07", True, False),
        ("explicit", "2025-01-08", False, False),
        ("explicit", None, False, False),
    ],
)
def test_runner_rejects_action_missing_at_requested_calendar_boundary(
    tmp_path, calendar_mode, event_day, include_session, expect_rejection
):
    from selective_prediction.contracts import ContractValidationError

    runner = _regime_runner()
    rows = [("2025-01-03", 100, 100), ("2025-01-06", 100, 100)]
    base, base_manifest = _write_verified_csv_snapshot(tmp_path, "BASE", rows)
    lev, lev_manifest = _write_verified_csv_snapshot(tmp_path, "LEV", rows)
    for path, manifest, name in (
        (base, base_manifest, "BASE"),
        (lev, lev_manifest, "LEV"),
    ):
        lines = path.read_text().splitlines()
        path.write_text(
            "\n".join([lines[0] + ",Stock Splits"] + [r + ",0" for r in lines[1:]])
            + "\n"
        )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest.write_text(
            f"id: syn-{name}\ndataset_id: market-data-daily\n"
            f"source_id: synthetic\nsha256: {digest}\n"
        )
    sessions = ["2025-01-03", "2025-01-06"]
    if include_session:
        sessions = sorted([*sessions, event_day])
    calendar = tmp_path / "calendar.json"
    calendar.write_text(
        json.dumps(
            {
                "id": "boundary-market",
                "version": "1",
                "source": "synthetic",
                "timezone": "UTC",
                "coverage_start": "2025-01-02",
                "coverage_end": "2025-01-07",
                "sessions": sessions,
            }
        )
    )
    actions = tmp_path / "actions.json"
    events = (
        [
            {
                "instrument": "BASE",
                "event_id": "boundary-split",
                "effective_session": event_day,
                "kind": "split",
                "value": 4,
                "source_id": "synthetic-actions",
                "source_version": "1",
                "source_sha256": "a" * 64,
                "available_at": "2025-01-01",
            }
        ]
        if event_day is not None
        else []
    )
    actions.write_text(json.dumps({"events": events}))
    common = {
        "signal_prices": base,
        "signal_manifest": base_manifest,
        "signal_instrument": "BASE",
        "base_prices": base,
        "base_manifest": base_manifest,
        "base_instrument": "BASE",
        "leveraged_prices": lev,
        "leveraged_manifest": lev_manifest,
        "leveraged_instrument": "LEV",
        "start": date(2025, 1, 2),
        "end": date(2025, 1, 7),
        "sma_windows": (1, 2),
        "initial_capital": 1000.0,
        "timezone": "UTC",
        "calendar_mode": calendar_mode,
        "apply_splits": True,
        "signal_split_mode": "raw_split_aware",
        "adjustment_semantics": "unadjusted_close",
    }
    if calendar_mode == "explicit":
        common["calendar"] = calendar
        common["calendar_sha256"] = hashlib.sha256(calendar.read_bytes()).hexdigest()
    out = tmp_path / "result"
    kwargs = {
        **common,
        "corporate_actions": actions,
        "corporate_actions_sha256": hashlib.sha256(actions.read_bytes()).hexdigest(),
        "output_dir": out,
    }
    if expect_rejection:
        with pytest.raises(ContractValidationError, match="corporate action session"):
            runner.run_regime_allocation_study(**kwargs)
        assert not out.exists()
        return

    result = runner.run_regime_allocation_study(**kwargs)
    with (out / "base_buy_and_hold_equity.csv").open() as handle:
        equity = list(csv.DictReader(handle))
    assert [row["session"] for row in equity] == sessions
    assert float(equity[-1]["total_equity"]) == pytest.approx(1000)
    if include_session:
        valuation = json.loads(equity[-1]["valuation"])["BASE"]
        assert valuation["stale"] is True
        assert valuation["date"] == "2025-01-06"
    else:
        reference = runner.run_regime_allocation_study(
            **common, output_dir=tmp_path / "reference"
        )
        assert result["metrics"] == reference["metrics"]


@scenario(
    FEATURE,
    "Compare three-state timing against independent static funding allocations",
)
@pytest.mark.requirement("SP-058")
def test_static_funding_comparison():
    pass


@given(
    "fixed synthetic base and leveraged Snapshot inputs with unequal returns, contributions and costs",
    target_fixture="static_study_args",
)
def static_study_args(tmp_path):
    dates = (
        "2025-01-02",
        "2025-01-10",
        "2025-01-13",
        "2025-02-10",
        "2025-02-11",
    )
    base, bm = _write_verified_csv_snapshot(
        tmp_path,
        "STATIC_BASE",
        [(d, p, p) for d, p in zip(dates, (100, 120, 110, 90, 100), strict=True)],
    )
    lev, lm = _write_verified_csv_snapshot(
        tmp_path,
        "STATIC_LEV",
        [(d, p, p) for d, p in zip(dates, (100, 80, 90, 130, 120), strict=True)],
    )
    return {
        "signal_prices": base,
        "signal_manifest": bm,
        "signal_instrument": "BASE",
        "base_prices": base,
        "base_manifest": bm,
        "base_instrument": "BASE",
        "leveraged_prices": lev,
        "leveraged_manifest": lm,
        "leveraged_instrument": "LEV",
        "research_start": date(2025, 1, 2),
        "research_end": date(2025, 1, 13),
        "start": date(2025, 2, 10),
        "end": date(2025, 2, 11),
        "calendar_mode": "observed_union",
        "sma_windows": (2, 3),
        "initial_capital": 10000.0,
        "contribution_amount": 1000.0,
        "contribution_day": 10,
        "buy_fee_bps": 14.25,
        "min_fee": 2.0,
        "timezone": "UTC",
    }


@when(
    "the regime runner includes static funding allocations across research and evaluation periods",
    target_fixture="static_study",
)
def run_static_study(static_study_args, tmp_path):
    runner = _regime_runner()
    output = tmp_path / "static"
    result = runner.run_regime_allocation_study(
        **static_study_args, output_dir=output, include_static_allocations=True
    )
    return result, output


def _read_static_csv(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


@then("each static allocation matches independent funded sleeves without rebalancing")
def check_static_sleeves(static_study, static_study_args, tmp_path):
    result, output = static_study
    runner = _regime_runner()
    for pct in (25, 50, 75):
        key = f"static_{100 - pct}_{pct}_buy_and_hold"
        curves = []
        trades = []
        for role, fraction in (
            ("base", (100 - pct) / 100),
            ("leveraged", pct / 100),
        ):
            sleeve_out = tmp_path / f"{key}_{role}"
            args = {
                **static_study_args,
                "initial_capital": static_study_args["initial_capital"] * fraction,
                "contribution_amount": static_study_args["contribution_amount"]
                * fraction,
            }
            runner.run_regime_allocation_study(**args, output_dir=sleeve_out)
            curves.append(
                _read_static_csv(sleeve_out / f"{role}_buy_and_hold_equity.csv")
            )
            trades.extend(
                _read_static_csv(sleeve_out / f"{role}_buy_and_hold_trades.csv")
            )
        combined = _read_static_csv(output / f"{key}_equity.csv")
        for row, base, lev in zip(combined, *curves, strict=True):
            assert row["session"] == base["session"] == lev["session"]
            for field in (
                "total_equity",
                "cash",
                "external_cash_flow",
                "transaction_cost",
            ):
                assert float(row[field]) == pytest.approx(
                    float(base[field]) + float(lev[field])
                )
        actual = _read_static_csv(output / f"{key}_trades.csv")
        assert len(actual) == len(trades)
        assert all(row["side"] == "buy" for row in actual)
        assert result["metrics"][key]["trade_count"] == len(trades)
        wealth = 1.0
        peak = 1.0
        mdd = 0.0
        prior = static_study_args["initial_capital"]
        for row in combined:
            equity = float(row["total_equity"])
            wealth *= equity / (prior + float(row["external_cash_flow"]))
            peak = max(peak, wealth)
            mdd = min(mdd, wealth / peak - 1)
            prior = equity
        assert result["metrics"][key]["twr"] == pytest.approx(wealth - 1)
        assert result["metrics"][key]["mdd"] == pytest.approx(mdd)


@then(
    "all static portfolios have common external funding, continuous period metrics and comparison evidence"
)
def check_static_periods(static_study):
    result, output = static_study
    run = json.loads((output / "run.json").read_text())
    assert run["static_allocations"] == {
        "static_75_25_buy_and_hold": {"BASE": 0.75, "LEV": 0.25},
        "static_50_50_buy_and_hold": {"BASE": 0.5, "LEV": 0.5},
        "static_25_75_buy_and_hold": {"BASE": 0.25, "LEV": 0.75},
    }
    for block in result["periods"].values():
        assert len(block["metrics"]) == 6
        for key in run["static_allocations"]:
            metrics = block["metrics"][key]
            assert metrics["external_cash_flow"] == pytest.approx(
                block["metrics"]["base_buy_and_hold"]["external_cash_flow"]
            )
            assert (
                metrics["session_count"]
                == block["metrics"]["base_buy_and_hold"]["session_count"]
            )
            assert f"vs_{key}" in block["comparisons"]
            assert all(
                field in metrics
                for field in ("annualized_twr", "sharpe", "calmar", "xirr")
            )
    for key in run["static_allocations"]:
        assert result["periods"]["out_of_sample"]["metrics"][key][
            "starting_equity"
        ] == pytest.approx(
            result["periods"]["research"]["metrics"][key]["final_equity"]
        )


def test_static_flag_parser():
    from selective_prediction.cli import parser

    base_args = ["regime-allocation", "--output", "unused"]
    assert (
        parser()
        .parse_args([*base_args, "--include-static-allocations"])
        .include_static_allocations
    )
    assert not parser().parse_args(base_args).include_static_allocations
