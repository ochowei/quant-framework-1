"""Tests for scripts/static_rebalancing_study.py matrix, commands, and aggregation."""

from __future__ import annotations

import csv
import importlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


def _require_study_script():
    spec = importlib.util.find_spec("scripts.static_rebalancing_study")
    assert spec is not None, "scripts.static_rebalancing_study is not implemented"
    return importlib.import_module("scripts.static_rebalancing_study")


def test_default_matrix_has_51_combinations(tmp_path):
    study = _require_study_script()
    args = study.parse_args(
        ["--repo-root", str(tmp_path), "--exploratory-union", "--dry-run"]
    )
    assert args.profile == "all"
    plan = study.build_execution_plan(args)
    assert len(plan) == 3
    total_combos = 0
    for item in plan:
        combos = item["combinations"]
        # 5 allocations * none (with 100/0 and 0/100 having only none) + 3 multi-asset * 4 periodic = 17
        assert len(combos) == 17
        none_count = sum(1 for c in combos if c["rebalance_frequency"] == "none")
        rebal_count = sum(1 for c in combos if c["rebalance_frequency"] != "none")
        assert none_count == 5
        assert rebal_count == 12
        total_combos += len(combos)
    assert total_combos == 51


def test_build_commands_for_each_profile_respects_defaults(tmp_path):
    study = _require_study_script()
    args = study.parse_args(
        ["--repo-root", str(tmp_path), "--exploratory-union", "--dry-run"]
    )
    plan = {item["profile"]: item for item in study.build_execution_plan(args)}

    tw_cmd = plan["tw_2x"]["command"]
    assert tw_cmd[:3] == ["uv", "run", "--project"]
    assert tw_cmd[4:7] == ["--locked", "selective-prediction", "periodic-rebalance"]
    assert tw_cmd[tw_cmd.index("--base-instrument") + 1] == "0050.TW"
    assert tw_cmd[tw_cmd.index("--leveraged-instrument") + 1] == "00631L.TW"
    assert tw_cmd[tw_cmd.index("--end") + 1] == "2026-12-15"
    assert float(tw_cmd[tw_cmd.index("--buy-fee-bps") + 1]) == 14.25
    assert float(tw_cmd[tw_cmd.index("--sell-tax-bps") + 1]) == 10.0
    assert tw_cmd[tw_cmd.index("--dividend-mode") + 1] == "cash"
    assert "--apply-splits" in tw_cmd

    spy2_cmd = plan["spy_2x"]["command"]
    assert spy2_cmd[spy2_cmd.index("--leveraged-instrument") + 1] == "SSO"
    assert spy2_cmd[spy2_cmd.index("--end") + 1] == "2026-12-07"
    assert float(spy2_cmd[spy2_cmd.index("--buy-fee-bps") + 1]) == 0.0
    assert "--apply-splits" not in spy2_cmd

    spy3_cmd = plan["spy_3x"]["command"]
    assert spy3_cmd[spy3_cmd.index("--leveraged-instrument") + 1] == "UPRO"
    assert spy3_cmd[spy3_cmd.index("--end") + 1] == "2026-12-07"


def test_execution_requires_rights_confirmation():
    study = _require_study_script()
    with pytest.raises(SystemExit):
        study.parse_args(["--exploratory-union"])


def test_explicit_calendar_rejected_for_all_profiles(tmp_path):
    study = _require_study_script()
    with pytest.raises(SystemExit):
        study.parse_args(
            [
                "--profile",
                "all",
                "--calendar",
                str(tmp_path / "cal.json"),
                "--calendar-sha256",
                "a" * 64,
                "--dry-run",
            ]
        )


def test_aggregate_outputs_writes_metrics_and_comparisons(tmp_path):
    study = _require_study_script()
    profile_dir = tmp_path / "profiles" / "tw_2x"
    profile_dir.mkdir(parents=True)
    matrix = {
        "base_buy_and_hold": {
            "allocation": "100/0",
            "base_weight": 1.0,
            "leveraged_weight": 0.0,
            "rebalance_frequency": "none",
            "same_allocation_none": "base_buy_and_hold",
        },
        "static_50_50_buy_and_hold": {
            "allocation": "50/50",
            "base_weight": 0.5,
            "leveraged_weight": 0.5,
            "rebalance_frequency": "none",
            "same_allocation_none": "static_50_50_buy_and_hold",
        },
        "static_50_50_monthly": {
            "allocation": "50/50",
            "base_weight": 0.5,
            "leveraged_weight": 0.5,
            "rebalance_frequency": "monthly",
            "same_allocation_none": "static_50_50_buy_and_hold",
        },
    }
    base_metrics = {
        "final_equity": 200000.0,
        "total_invested_capital": 150000.0,
        "investment_pnl": 50000.0,
        "twr": 0.30,
        "annualized_twr": 0.10,
        "xirr": 0.09,
        "mdd": -0.20,
        "annualized_volatility": 0.18,
        "sharpe": 0.55,
        "calmar": 0.50,
        "trade_count": 5,
        "turnover": 1.1,
        "total_transaction_cost": 100.0,
    }
    none_metrics = {
        **base_metrics,
        "final_equity": 220000.0,
        "annualized_twr": 0.12,
        "mdd": -0.30,
        "sharpe": 0.50,
        "calmar": 0.40,
    }
    rebal_metrics = {
        **base_metrics,
        "final_equity": 230000.0,
        "annualized_twr": 0.13,
        "mdd": -0.25,
        "sharpe": 0.60,
        "calmar": 0.52,
        "total_transaction_cost": 250.0,
        "trade_count": 15,
        "turnover": 2.5,
    }
    period_block = {
        "window": {"start": "2015-01-05", "end": "2026-04-09"},
        "metrics": {
            "base_buy_and_hold": base_metrics,
            "static_50_50_buy_and_hold": none_metrics,
            "static_50_50_monthly": rebal_metrics,
        },
        "comparisons_vs_base": {
            name: {
                "excess_twr": m["twr"] - 0.30,
                "excess_annualized_twr": m["annualized_twr"] - 0.10,
            }
            for name, m in (
                ("base_buy_and_hold", base_metrics),
                ("static_50_50_buy_and_hold", none_metrics),
                ("static_50_50_monthly", rebal_metrics),
            )
        },
        "comparisons_vs_same_allocation_none": {
            "base_buy_and_hold": {"excess_twr": 0.0, "excess_annualized_twr": 0.0},
            "static_50_50_buy_and_hold": {
                "excess_twr": 0.0,
                "excess_annualized_twr": 0.0,
            },
            "static_50_50_monthly": {"excess_twr": 0.0, "excess_annualized_twr": 0.01},
        },
    }
    (profile_dir / "comparison.json").write_text(
        json.dumps(
            {
                "matrix": matrix,
                "periods": {"research": period_block, "full": period_block},
            }
        ),
        encoding="utf-8",
    )
    summary = study.aggregate_outputs(tmp_path, [("tw_2x", profile_dir)])
    assert summary["total_combinations"] == 3
    with (tmp_path / "metrics.csv").open(newline="", encoding="utf-8") as handle:
        metric_rows = list(csv.DictReader(handle))
    assert len(metric_rows) == 6
    with (tmp_path / "comparisons.csv").open(newline="", encoding="utf-8") as handle:
        comp_rows = list(csv.DictReader(handle))
    monthly_research = next(
        r
        for r in comp_rows
        if r["period"] == "research" and r["strategy"] == "static_50_50_monthly"
    )
    assert float(
        monthly_research["excess_annualized_twr_vs_same_none"]
    ) == pytest.approx(0.01)
    assert float(monthly_research["delta_mdd_vs_same_none"]) == pytest.approx(0.05)
    assert float(
        monthly_research["delta_total_transaction_cost_vs_same_none"]
    ) == pytest.approx(150.0)


def test_module_invocation_dry_run_cli():
    repo_root = Path(__file__).resolve().parents[1]
    for module_name in (
        "scripts.static_rebalancing_study",
        "scripts.three_state_regime_reproduction",
    ):
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                module_name,
                "--repo-root",
                str(repo_root),
                "--execution-id",
                "dry-run-smoke",
                "--exploratory-union",
                "--dry-run",
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, (
            f"{module_name} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}"
        )
