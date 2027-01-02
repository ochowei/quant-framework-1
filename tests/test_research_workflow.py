"""Acceptance and contract tests for the unified research execution workflow (REW-001 to REW-007)."""

from __future__ import annotations

import csv
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pytest_bdd import given, parsers, scenario, then, when

ROOT = Path(__file__).resolve().parents[1]
FEATURE = "../features/repository/research-execution-workflow.feature"


def _require_workflow_tool():
    spec = importlib.util.find_spec("tools.research_workflow")
    assert spec is not None, "tools.research_workflow is not implemented"
    return importlib.import_module("tools.research_workflow")


def _load_workflow_yaml(filename: str) -> dict[str, Any]:
    path = ROOT / ".github" / "workflows" / filename
    assert path.is_file(), f"Missing workflow file: {path}"
    return yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _metric_stub(
    *,
    final_equity: float = 250000.0,
    total_invested_capital: float = 150000.0,
    investment_pnl: float = 100000.0,
    twr: float = 0.65,
    annualized_twr: float = 0.145,
    xirr: float | None = 0.132,
    mdd: float = -0.24,
    annualized_volatility: float = 0.19,
    sharpe: float = 0.78,
    calmar: float = 0.604,
    trade_count: int = 12,
    turnover: float = 2.4,
    total_transaction_cost: float = 125.5,
) -> dict[str, Any]:
    return {
        "final_equity": final_equity,
        "total_invested_capital": total_invested_capital,
        "investment_pnl": investment_pnl,
        "twr": twr,
        "annualized_twr": annualized_twr,
        "xirr": xirr,
        "mdd": mdd,
        "annualized_volatility": annualized_volatility,
        "sharpe": sharpe,
        "calmar": calmar,
        "trade_count": trade_count,
        "turnover": turnover,
        "total_transaction_cost": total_transaction_cost,
    }


def _create_three_state_fixture(root: Path, execution_id: str) -> Path:
    out = root / "outputs" / "local" / "three_state_regime_reproduction" / execution_id
    out.mkdir(parents=True, exist_ok=True)
    strategies = (
        "base_buy_and_hold",
        "static_75_25_buy_and_hold",
        "static_50_50_buy_and_hold",
        "static_25_75_buy_and_hold",
        "leveraged_buy_and_hold",
        "three_state_regime",
    )
    for strat in strategies:
        _write_csv(
            out / f"{strat}_equity.csv",
            [{"date": "2024-01-02", "total_equity": 100000.0}],
        )
        _write_csv(
            out / f"{strat}_trades.csv",
            [{"date": "2024-01-02", "instrument": "0050.TW", "shares": 100}],
        )
    periods = {
        "research": ("2015-01-05", "2026-04-09"),
        "out_of_sample": ("2026-04-10", "2026-12-15"),
        "full": ("2015-01-05", "2026-12-15"),
    }
    rows = []
    comp_periods: dict[str, Any] = {}
    for pname, (ws, we) in periods.items():
        p_metrics = {}
        for idx, strat in enumerate(strategies):
            m = _metric_stub(
                annualized_twr=0.10 + 0.01 * idx,
                xirr=None if pname == "out_of_sample" and idx == 5 else 0.12,
            )
            p_metrics[strat] = m
            rows.append({"period": pname, "strategy": strat, **m})
        comp_periods[pname] = {
            "window": {"start": ws, "end": we},
            "metrics": p_metrics,
        }
    _write_csv(out / "metrics.csv", rows)
    (out / "comparison.json").write_text(
        json.dumps(
            {
                "static_allocations": {
                    "static_75_25_buy_and_hold": {},
                    "static_50_50_buy_and_hold": {},
                    "static_25_75_buy_and_hold": {},
                },
                "periods": comp_periods,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "run.json").write_text(
        json.dumps(
            {
                "parameter_hash": "1" * 64,
                "selective_prediction_version": "0.5.0",
                "signal_instrument": "0050.TW",
                "base_instrument": "0050.TW",
                "leveraged_instrument": "00631L.TW",
                "sma_windows": [10, 250],
                "buffer_pct": 0.02,
                "initial_capital": 100000.0,
                "contribution_amount": 10000.0,
                "costs": {
                    "buy_fee_bps": 14.25,
                    "sell_fee_bps": 14.25,
                    "sell_tax_bps": 10.0,
                },
                "freeze_status": "unverified",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "script_run.json").write_text(
        json.dumps(
            {
                "execution_id": execution_id,
                "profile": "tw_2x",
                "currency": "TWD",
                "classification": "exploration",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def _create_static_fixture(
    root: Path, execution_id: str, *, profiles: tuple[str, ...] = ("tw_2x",)
) -> Path:
    out = root / "outputs" / "local" / "static_rebalancing_study" / execution_id
    out.mkdir(parents=True, exist_ok=True)
    metric_rows: list[dict[str, Any]] = []
    comp_rows: list[dict[str, Any]] = []
    for prof in profiles:
        pdir = out / "profiles" / prof
        pdir.mkdir(parents=True, exist_ok=True)
        currency = "TWD" if prof == "tw_2x" else "USD"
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
            "static_50_50_quarterly": {
                "allocation": "50/50",
                "base_weight": 0.5,
                "leveraged_weight": 0.5,
                "rebalance_frequency": "quarterly",
                "same_allocation_none": "static_50_50_buy_and_hold",
            },
        }
        for strat in matrix:
            _write_csv(pdir / f"{strat}_equity.csv", [{"date": "2024-01-02"}])
            _write_csv(pdir / f"{strat}_trades.csv", [{"date": "2024-01-02"}])
        p_metrics = {
            "base_buy_and_hold": _metric_stub(
                annualized_twr=0.12, mdd=-0.30, sharpe=0.72
            ),
            "static_50_50_buy_and_hold": _metric_stub(
                annualized_twr=0.16, mdd=-0.45, sharpe=0.75
            ),
            "static_50_50_quarterly": _metric_stub(
                annualized_twr=0.17, mdd=-0.40, sharpe=0.82
            ),
        }
        periods = {
            "research": {
                "window": {"start": "2015-01-05", "end": "2026-04-09"},
                "metrics": p_metrics,
            },
            "out_of_sample": {
                "window": {"start": "2026-04-10", "end": "2026-12-15"},
                "metrics": p_metrics,
            },
            "full": {
                "window": {"start": "2015-01-05", "end": "2026-12-15"},
                "metrics": p_metrics,
            },
        }
        (pdir / "comparison.json").write_text(
            json.dumps({"matrix": matrix, "periods": periods}, indent=2),
            encoding="utf-8",
        )
        (pdir / "run.json").write_text(
            json.dumps(
                {
                    "parameter_hash": "2" * 64,
                    "selective_prediction_version": "0.5.0",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        for pname, pblock in periods.items():
            for strat, meta in matrix.items():
                vals = pblock["metrics"][strat]
                metric_rows.append(
                    {
                        "profile": prof,
                        "currency": currency,
                        "period": pname,
                        "window_start": pblock["window"]["start"],
                        "window_end": pblock["window"]["end"],
                        "strategy": strat,
                        "allocation": meta["allocation"],
                        "base_weight": meta["base_weight"],
                        "leveraged_weight": meta["leveraged_weight"],
                        "rebalance_frequency": meta["rebalance_frequency"],
                        "same_allocation_none": meta["same_allocation_none"],
                        **vals,
                    }
                )
                comp_rows.append(
                    {
                        "profile": prof,
                        "currency": currency,
                        "period": pname,
                        "strategy": strat,
                        "allocation": meta["allocation"],
                        "rebalance_frequency": meta["rebalance_frequency"],
                        "same_allocation_none": meta["same_allocation_none"],
                        "excess_annualized_twr_vs_same_none": 0.01
                        if strat == "static_50_50_quarterly"
                        else 0.0,
                        "delta_mdd_vs_same_none": 0.05
                        if strat == "static_50_50_quarterly"
                        else 0.0,
                        "excess_annualized_twr_vs_base": vals["annualized_twr"] - 0.12,
                    }
                )
    _write_csv(out / "metrics.csv", metric_rows)
    _write_csv(out / "comparisons.csv", comp_rows)
    (out / "summary.json").write_text(
        json.dumps(
            {
                "total_profiles": len(profiles),
                "total_combinations": 3 * len(profiles),
                "metric_rows": len(metric_rows),
                "comparison_rows": len(comp_rows),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "script_run.json").write_text(
        json.dumps(
            {
                "execution_id": execution_id,
                "profiles": list(profiles),
                "classification": "exploration",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def _create_vt_fixture(
    root: Path,
    execution_id: str,
    *,
    profiles: tuple[str, ...] = ("tw_2x",),
    include_us_10bps: bool = False,
) -> Path:
    out = root / "outputs" / "local" / "volatility_targeting_study" / execution_id
    out.mkdir(parents=True, exist_ok=True)
    metric_rows: list[dict[str, Any]] = []
    comp_rows: list[dict[str, Any]] = []
    pairing: dict[str, Any] = {}
    scenarios = [("primary", p) for p in profiles]
    if include_us_10bps:
        scenarios.extend(
            [("us_10bps", p) for p in profiles if p in ("spy_2x", "spy_3x")]
        )

    if any(p in ("spy_2x", "spy_3x") for p in profiles):
        voo_periods = {
            "research": _metric_stub(annualized_twr=0.125, mdd=-0.32, sharpe=0.72),
            "oos": _metric_stub(annualized_twr=0.11, mdd=-0.08, sharpe=1.1),
            "full": _metric_stub(annualized_twr=0.1235, mdd=-0.3242, sharpe=0.71),
        }
        voo_cost_scenarios = (
            ("primary", "us_10bps") if include_us_10bps else ("primary",)
        )
        for voo_scen in voo_cost_scenarios:
            voo_dir = out / voo_scen / "voo"
            voo_dir.mkdir(parents=True, exist_ok=True)
            (voo_dir / "voo_metrics.json").write_text(
                json.dumps(voo_periods), encoding="utf-8"
            )
            for pname, m in voo_periods.items():
                metric_rows.append(
                    {
                        "profile": "us_voo",
                        "cost_scenario": voo_scen,
                        "strategy": "voo_buy_and_hold",
                        "kind": "voo_benchmark",
                        "period": pname,
                        "mean_actual_nominal_exposure": 0.954,
                        **m,
                    }
                )

    for cost_scen, prof in scenarios:
        base_out = out / cost_scen / prof
        vt_dir = base_out / "vt"
        vt_dir.mkdir(parents=True, exist_ok=True)
        _write_csv(vt_dir / "equity" / "vt_20_20_monthly.csv", [{"date": "2024-01-02"}])
        _write_csv(vt_dir / "trades" / "vt_20_20_monthly.csv", [{"date": "2024-01-02"}])
        vt_sub_rows = []
        for pname in ("research", "oos", "full"):
            m_base = _metric_stub(annualized_twr=0.12, mdd=-0.31, sharpe=0.70)
            m_vt = _metric_stub(annualized_twr=0.18, mdd=-0.27, sharpe=0.95)
            vt_sub_rows.append(
                {
                    "strategy": "base_buy_and_hold",
                    "period": pname,
                    "kind": "baseline",
                    "rebalance_frequency": "none",
                    "mean_actual_nominal_exposure": 0.96,
                    **m_base,
                }
            )
            vt_sub_rows.append(
                {
                    "strategy": "vt_20_20_monthly",
                    "period": pname,
                    "kind": "volatility_targeting",
                    "rebalance_frequency": "monthly",
                    "mean_actual_nominal_exposure": 1.48,
                    **m_vt,
                }
            )
            metric_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": cost_scen,
                    "strategy": "base_buy_and_hold",
                    "kind": "baseline",
                    "period": pname,
                    "rebalance_frequency": "none",
                    "mean_actual_nominal_exposure": 0.96,
                    **m_base,
                }
            )
            metric_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": cost_scen,
                    "strategy": "vt_20_20_monthly",
                    "kind": "volatility_targeting",
                    "period": pname,
                    "rebalance_frequency": "monthly",
                    "mean_actual_nominal_exposure": 1.48,
                    **m_vt,
                }
            )
            metric_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": cost_scen,
                    "strategy": "static_50_50_quarterly",
                    "kind": "static_control",
                    "period": "out_of_sample" if pname == "oos" else pname,
                    "rebalance_frequency": "quarterly",
                    "mean_actual_nominal_exposure": 1.50,
                    **_metric_stub(annualized_twr=0.15, mdd=-0.38, sharpe=0.75),
                }
            )
            metric_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": cost_scen,
                    "strategy": "three_state_regime",
                    "kind": "three_state_reference",
                    "period": "out_of_sample" if pname == "oos" else pname,
                    "rebalance_frequency": "",
                    "mean_actual_nominal_exposure": 1.25,
                    **_metric_stub(annualized_twr=0.14, mdd=-0.29, sharpe=0.77),
                }
            )
            comp_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": cost_scen,
                    "period": pname,
                    "strategy": "vt_20_20_monthly",
                    "annualized_twr": m_vt["annualized_twr"],
                    "mdd": m_vt["mdd"],
                    "sharpe": m_vt["sharpe"],
                    "calmar": m_vt["calmar"],
                    "base_annualized_twr": m_base["annualized_twr"],
                    "base_mdd": m_base["mdd"],
                    "excess_twr_vs_base": 0.06,
                    "mdd_diff_vs_base": 0.04,
                    "voo_annualized_twr": 0.1235 if prof != "tw_2x" else None,
                    "voo_mdd": -0.3242 if prof != "tw_2x" else None,
                    "beats_voo_twr_and_mdd": True if prof != "tw_2x" else None,
                }
            )
        _write_csv(vt_dir / "metrics.csv", vt_sub_rows)
        (vt_dir / "comparison.json").write_text(json.dumps({}), encoding="utf-8")
        (vt_dir / "run.json").write_text(
            json.dumps(
                {
                    "parameter_hash": "3" * 64,
                    "selective_prediction_version": "0.5.0",
                }
            ),
            encoding="utf-8",
        )
        for ctrl in ("static", "three_state"):
            cdir = base_out / ctrl
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "comparison.json").write_text(json.dumps({}), encoding="utf-8")
        pairing[f"{cost_scen}:{prof}"] = {
            "note": "Post-hoc diagnostic only; not a tradable ex-ante strategy.",
            "pareto_frontier_vt_and_static": ["vt_20_20_monthly", "base_buy_and_hold"],
            "pairings": {
                "vt_20_20_monthly": {
                    "equal_exposure": {
                        "matched_strategy": "static_50_50_quarterly",
                        "paired_within_tolerance": True,
                        "vt_annualized_twr": 0.18,
                        "matched_annualized_twr": 0.15,
                        "vt_mdd": -0.27,
                        "matched_mdd": -0.38,
                    },
                    "equal_risk": {
                        "matched_strategy": "static_50_50_quarterly",
                        "paired_within_tolerance": True,
                        "vt_annualized_twr": 0.18,
                        "matched_annualized_twr": 0.15,
                        "vt_mdd": -0.27,
                        "matched_mdd": -0.38,
                    },
                }
            },
        }

    metrics_path = _write_csv(out / "metrics.csv", metric_rows)
    comp_path = _write_csv(out / "comparisons.csv", comp_rows)
    (out / "pairing_diagnostics.json").write_text(
        json.dumps(pairing, indent=2), encoding="utf-8"
    )
    (out / "summary.json").write_text(
        json.dumps(
            {
                "execution_id": execution_id,
                "selective_prediction_version": "0.5.0",
                "metrics_csv_sha256": _sha256_bytes(metrics_path.read_bytes()),
                "comparisons_csv_sha256": _sha256_bytes(comp_path.read_bytes()),
                "row_count": len(metric_rows),
                "comparison_count": len(comp_rows),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


def _create_gsa_fixture(
    root: Path, execution_id: str, *, profiles: tuple[str, ...] = ("tw_2x",)
) -> Path:
    out = root / "outputs" / "local" / "gradual_sma_study" / execution_id
    out.mkdir(parents=True, exist_ok=True)
    metric_rows: list[dict[str, Any]] = []
    comp_rows: list[dict[str, Any]] = []
    pairing: dict[str, Any] = {}
    for prof in profiles:
        base_out = out / "primary" / prof
        gsa_dir = base_out / "gsa"
        gsa_dir.mkdir(parents=True, exist_ok=True)
        _write_csv(gsa_dir / "gsa_10_250_b2_daily_equity.csv", [{"date": "2024-01-02"}])
        _write_csv(gsa_dir / "gsa_10_250_b2_daily_trades.csv", [{"date": "2024-01-02"}])
        gsa_sub_rows = []
        for pname in ("research", "oos", "full"):
            m_base = _metric_stub(annualized_twr=0.12, mdd=-0.30, sharpe=0.70)
            m_gsa = _metric_stub(annualized_twr=0.15, mdd=-0.32, sharpe=0.74)
            m_disc = _metric_stub(annualized_twr=0.14, mdd=-0.35, sharpe=0.69)
            for row in (
                {
                    "strategy": "base_buy_and_hold",
                    "period": pname,
                    "kind": "baseline",
                    "policy_mode": "",
                    "rebalance_frequency": "none",
                    "mean_actual_nominal_exposure": 0.96,
                    **m_base,
                },
                {
                    "strategy": "gsa_10_250_b2_daily",
                    "period": pname,
                    "kind": "sma_gradual",
                    "policy_mode": "gradual",
                    "rebalance_frequency": "daily",
                    "fast_window": 10,
                    "slow_window": 250,
                    "bandwidth": 0.02,
                    "mean_actual_nominal_exposure": 1.35,
                    **m_gsa,
                },
                {
                    "strategy": "disc_10_250_b2_daily",
                    "period": pname,
                    "kind": "sma_discrete",
                    "policy_mode": "discrete",
                    "rebalance_frequency": "daily",
                    "fast_window": 10,
                    "slow_window": 250,
                    "bandwidth": 0.02,
                    "mean_actual_nominal_exposure": 1.38,
                    **m_disc,
                },
            ):
                gsa_sub_rows.append(row)
                metric_rows.append({"profile": prof, "cost_scenario": "primary", **row})
            metric_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": "primary",
                    "strategy": "vt_20_20_monthly",
                    "kind": "vt_reference",
                    "period": pname,
                    "policy_mode": "",
                    "rebalance_frequency": "monthly",
                    "mean_actual_nominal_exposure": 1.48,
                    **_metric_stub(annualized_twr=0.18, mdd=-0.27, sharpe=0.95),
                }
            )
            metric_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": "primary",
                    "strategy": "static_50_50_quarterly",
                    "kind": "static_control",
                    "period": "out_of_sample" if pname == "oos" else pname,
                    "policy_mode": "",
                    "rebalance_frequency": "quarterly",
                    "mean_actual_nominal_exposure": 1.50,
                    **_metric_stub(annualized_twr=0.16, mdd=-0.38, sharpe=0.76),
                }
            )
            comp_rows.append(
                {
                    "profile": prof,
                    "cost_scenario": "primary",
                    "period": pname,
                    "kind": "sma_gradual",
                    "strategy": "gsa_10_250_b2_daily",
                    "fast_window": 10,
                    "slow_window": 250,
                    "bandwidth": 0.02,
                    "rebalance_frequency": "daily",
                    "annualized_twr": m_gsa["annualized_twr"],
                    "mdd": m_gsa["mdd"],
                    "sharpe": m_gsa["sharpe"],
                    "calmar": m_gsa["calmar"],
                    "mean_actual_nominal_exposure": 1.35,
                    "total_transaction_cost": m_gsa["total_transaction_cost"],
                    "base_annualized_twr": m_base["annualized_twr"],
                    "base_mdd": m_base["mdd"],
                    "excess_twr_vs_base": 0.03,
                    "mdd_diff_vs_base": -0.02,
                    "excess_twr_vs_discrete": 0.01,
                    "mdd_diff_vs_discrete": 0.03,
                    "voo_annualized_twr": None,
                    "voo_mdd": None,
                    "beats_voo_twr_and_mdd": None,
                }
            )
        _write_csv(gsa_dir / "metrics.csv", gsa_sub_rows)
        (gsa_dir / "comparison.json").write_text(json.dumps({}), encoding="utf-8")
        (gsa_dir / "run.json").write_text(
            json.dumps(
                {
                    "parameter_hash": "4" * 64,
                    "selective_prediction_version": "0.5.0",
                }
            ),
            encoding="utf-8",
        )
        for ctrl in ("static", "three_state", "vt"):
            cdir = base_out / ctrl
            cdir.mkdir(parents=True, exist_ok=True)
            (cdir / "comparison.json").write_text(json.dumps({}), encoding="utf-8")
        pairing[f"primary:{prof}"] = {
            "note": "Post-hoc diagnostic only; not a tradable ex-ante strategy.",
            "pareto_frontier_gsa_and_static": ["gsa_10_250_b2_daily"],
            "pairings": {
                "gsa_10_250_b2_daily": {
                    "equal_exposure": {
                        "matched_strategy": "static_50_50_quarterly",
                        "paired_within_tolerance": True,
                        "vt_annualized_twr": 0.15,
                        "matched_annualized_twr": 0.16,
                        "vt_mdd": -0.32,
                        "matched_mdd": -0.38,
                    },
                    "equal_risk": {
                        "matched_strategy": "static_50_50_quarterly",
                        "paired_within_tolerance": False,
                        "vt_annualized_twr": 0.15,
                        "matched_annualized_twr": 0.16,
                        "vt_mdd": -0.32,
                        "matched_mdd": -0.38,
                    },
                }
            },
        }

    metrics_path = _write_csv(out / "metrics.csv", metric_rows)
    comp_path = _write_csv(out / "comparisons.csv", comp_rows)
    pairing_path = out / "pairing_diagnostics.json"
    pairing_path.write_text(json.dumps(pairing, indent=2), encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps(
            {
                "execution_id": execution_id,
                "selective_prediction_version": "0.5.0",
                "metrics_csv_sha256": _sha256_bytes(metrics_path.read_bytes()),
                "comparisons_csv_sha256": _sha256_bytes(comp_path.read_bytes()),
                "pairing_diagnostics_json_sha256": _sha256_bytes(
                    pairing_path.read_bytes()
                ),
                "row_count": len(metric_rows),
                "comparison_count": len(comp_rows),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return out


# ---------------------------------------------------------------------------
# BDD Scenarios (REW-002, REW-004, REW-005, REW-007)
# ---------------------------------------------------------------------------


def _create_two_stage_fixture(root: Path, execution_id: str) -> Path:
    out = root / "outputs" / "local" / "two_stage_study" / execution_id
    out.mkdir(parents=True, exist_ok=True)
    canonical = (
        "predictions.csv",
        "outcomes.csv",
        "risk_coverage_metrics.csv",
        "causal_selection_metrics.csv",
        "economic_diagnostics.csv",
        "hypotheses.json",
        "fold_diagnostics.csv",
    )
    for name in canonical:
        if name.endswith(".json"):
            (out / name).write_text("{}\n", encoding="utf-8")
        else:
            (out / name).write_text("col\nvalue\n", encoding="utf-8")
    canonical_hashes = {
        name: _sha256_bytes((out / name).read_bytes()) for name in canonical
    }
    (out / "canonical_hashes.json").write_text(
        json.dumps(canonical_hashes), encoding="utf-8"
    )
    (out / "run.json").write_text(
        json.dumps(
            {
                "execution_id": execution_id,
                "instrument": "SPY",
                "protocol": "E3",
                "point_in_time": "unverified",
                "pretraining_contamination": "unverified",
                "execution_metadata": {"inference_batch_size": 64},
            }
        ),
        encoding="utf-8",
    )
    (out / "script_run.json").write_text(
        json.dumps({"asset": "two_stage_study", "status": "ok"}),
        encoding="utf-8",
    )
    checked = (*canonical, "canonical_hashes.json", "run.json", "script_run.json")
    checksums = {name: _sha256_bytes((out / name).read_bytes()) for name in checked}
    (out / "checksums.json").write_text(json.dumps(checksums), encoding="utf-8")
    return out


@scenario(FEATURE, "Reject non-dry-run execution without both rights confirmations")
def test_bdd_reject_missing_rights():
    pass


@scenario(
    FEATURE,
    "Dry run validates inputs without processing market data or creating outputs",
)
def test_bdd_dry_run_isolation():
    pass


@scenario(
    FEATURE, "Reject out-of-repository calendar path and invalid study parameters"
)
def test_bdd_reject_unsafe_calendar_and_params():
    pass


@scenario(FEATURE, "Fail closed when required study outputs are missing or corrupted")
def test_bdd_fail_closed_corrupted_outputs():
    pass


@scenario(
    FEATURE,
    "Write verified workflow manifest with provenance hashes for valid outputs",
)
def test_bdd_write_verified_manifest():
    pass


@scenario(FEATURE, "Reject formal mode for a study without an approved formal contract")
def test_bdd_reject_unregistered_formal_mode():
    pass


@scenario(FEATURE, "Reject a formal job without both rights confirmations")
def test_bdd_formal_mode_requires_rights():
    pass


@scenario(FEATURE, "Classify a fixed Two-Stage formal job in its manifest")
def test_bdd_formal_two_stage_manifest():
    pass


@scenario(
    FEATURE,
    "Preserve truthful provenance for an opted-in direct formal execution",
)
def test_bdd_direct_formal_runner_provenance():
    pass


@scenario(FEATURE, "Classify an exploration request with the common mode")
def test_bdd_common_exploration_mode():
    pass


@scenario(FEATURE, "Expose common execution modes at every manual research entrypoint")
def test_bdd_common_modes_all_entrypoints():
    pass


@scenario(
    FEATURE,
    "Render GitHub Actions summary strictly from study output metrics and diagnostics",
)
def test_bdd_render_summary_strictly():
    pass


@pytest.fixture
def bdd_state(tmp_path: Path) -> dict[str, Any]:
    return {"root": tmp_path}


@given(
    "the repository's registered manual research entrypoints",
    target_fixture="manual_mode_inputs",
)
def given_registered_manual_entrypoints():
    inputs = {}
    for path in sorted((ROOT / ".github" / "workflows").glob("*study.yml")):
        workflow = _load_workflow_yaml(path.name)
        if "workflow_dispatch" not in workflow["on"]:
            continue
        inputs[path.name] = workflow["on"]["workflow_dispatch"]["inputs"]["mode"]
    return inputs


@when("their workflow mode choices are inspected", target_fixture="manual_mode_options")
def when_inspect_manual_entrypoint_modes(manual_mode_inputs):
    return manual_mode_inputs


@then("every entrypoint offers dry_run and exploration with dry_run as default")
def then_common_modes_are_offered(manual_mode_options):
    assert manual_mode_options
    for mode_input in manual_mode_options.values():
        assert mode_input["default"] == "dry_run"
        assert {"dry_run", "exploration"} <= set(mode_input["options"])


@then("only the contracted Two-Stage entrypoint offers formal_research")
def then_only_contracted_entrypoint_offers_formal_mode(manual_mode_options):
    formal_entrypoints = {
        workflow
        for workflow, mode_input in manual_mode_options.items()
        if "formal_research" in mode_input["options"]
    }
    assert formal_entrypoints == {"two-stage-study.yml"}


@given(
    parsers.parse(
        'a workflow study request for "{study_id}" in mode "{mode}" without publish confirmation'
    )
)
def given_missing_publish_rights(bdd_state: dict[str, Any], study_id: str, mode: str):
    bdd_state["request"] = {
        "study_id": study_id,
        "profile": "spy" if study_id == "two_stage_study" else "all",
        "mode": mode,
        "data_rights_confirmed": True,
        "publish_results_confirmed": False,
    }


@given(
    parsers.parse(
        'an authorized workflow study request for "{study_id}" in mode "{mode}"'
    )
)
def given_authorized_formal_unregistered_request(
    bdd_state: dict[str, Any], study_id: str, mode: str
):
    bdd_state["request"] = {
        "study_id": study_id,
        "profile": "all",
        "mode": mode,
        "data_rights_confirmed": True,
        "publish_results_confirmed": True,
    }


@given(
    parsers.parse(
        'a workflow study request for "{study_id}" in mode "{mode}" with synthetic repository context'
    )
)
def given_dry_run_request(bdd_state: dict[str, Any], study_id: str, mode: str):
    bdd_state["request"] = {
        "study_id": study_id,
        "profile": "all",
        "mode": mode,
        "data_rights_confirmed": False,
        "publish_results_confirmed": False,
    }
    bdd_state["summary_path"] = bdd_state["root"] / "step_summary.md"
    bdd_state["github_output"] = bdd_state["root"] / "github_output.txt"


@given(
    parsers.parse(
        'a workflow study request for "{study_id}" with an out-of-repository calendar path and unsupported parameter key'
    )
)
def given_unsafe_calendar_and_param(bdd_state: dict[str, Any], study_id: str):
    bdd_state["request"] = {
        "study_id": study_id,
        "profile": "tw_2x",
        "mode": "explicit_calendar",
        "data_rights_confirmed": True,
        "publish_results_confirmed": True,
        "calendar_path": "../outside/calendar.json",
        "calendar_sha256": "a" * 64,
        "study_params_json": json.dumps({"arbitrary_shell": "rm -rf /"}),
    }


@given(
    parsers.parse(
        'a completed synthetic study output directory for "{study_id}" with a mismatched metrics checksum'
    )
)
def given_corrupted_outputs(bdd_state: dict[str, Any], study_id: str):
    mod = _require_workflow_tool()
    req = mod.validate_request(
        {
            "study_id": study_id,
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps({"controls": "static three_state"}),
        },
        repo_root=bdd_state["root"],
        execution_id="bdd-corrupt-1",
    )
    out = _create_vt_fixture(bdd_state["root"], "bdd-corrupt-1", profiles=("tw_2x",))
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    summary["metrics_csv_sha256"] = "0" * 64
    (out / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    bdd_state["validated"] = req
    bdd_state["output_dir"] = out


@given(parsers.parse('a valid synthetic study output directory for "{study_id}"'))
def given_valid_static_outputs(bdd_state: dict[str, Any], study_id: str):
    mod = _require_workflow_tool()
    req = mod.validate_request(
        {
            "study_id": study_id,
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=bdd_state["root"],
        execution_id="bdd-valid-1",
    )
    out = _create_static_fixture(bdd_state["root"], "bdd-valid-1", profiles=("tw_2x",))
    bdd_state["validated"] = req
    bdd_state["output_dir"] = out
    bdd_state["before_hashes"] = {
        str(p.relative_to(out)): _sha256_bytes(p.read_bytes())
        for p in sorted(out.rglob("*"))
        if p.is_file()
    }


@given("a valid synthetic formal output directory for the Two-Stage study")
def given_valid_formal_two_stage_outputs(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    bdd_state["validated"] = mod.validate_request(
        {
            "study_id": "two_stage_study",
            "profile": "spy",
            "mode": "formal_research",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps(
                {
                    "instrument": "SPY",
                    "protocol": "E3",
                    "seeds": "17",
                    "inference_batch_size": 64,
                    "m2_learning_rate": 0.0003,
                    "m2_weight_decay": 0.01,
                    "bootstrap_resamples": 5000,
                }
            ),
        },
        repo_root=bdd_state["root"],
        execution_id="bdd-formal-1",
    )
    out = _create_two_stage_fixture(bdd_state["root"], "bdd-formal-1")
    bdd_state["output_dir"] = out
    bdd_state["before_hashes"] = {
        str(path.relative_to(out)): _sha256_bytes(path.read_bytes())
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }


@given(
    parsers.parse(
        'a valid synthetic exploration output directory for the Two-Stage study using mode "{mode}"'
    )
)
def given_valid_exploration_outputs(bdd_state: dict[str, Any], mode: str):
    mod = _require_workflow_tool()
    bdd_state["validated"] = mod.validate_request(
        {
            "study_id": "two_stage_study",
            "profile": "spy",
            "mode": mode,
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps(
                {
                    "instrument": "SPY",
                    "protocol": "E3",
                    "seeds": "17",
                    "inference_batch_size": 64,
                    "m2_learning_rate": 0.0003,
                    "m2_weight_decay": 0.01,
                    "bootstrap_resamples": 5000,
                }
            ),
        },
        repo_root=bdd_state["root"],
        execution_id="bdd-exploration-1",
    )
    out = _create_two_stage_fixture(bdd_state["root"], "bdd-exploration-1")
    bdd_state["output_dir"] = out
    bdd_state["before_hashes"] = {
        str(path.relative_to(out)): _sha256_bytes(path.read_bytes())
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }


@given(
    parsers.parse(
        'a valid synthetic study output directory for "{study_id}" with metrics, comparisons, and pairing diagnostics'
    )
)
def given_valid_gsa_outputs(bdd_state: dict[str, Any], study_id: str):
    mod = _require_workflow_tool()
    req = mod.validate_request(
        {
            "study_id": study_id,
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps({"controls": "static three_state vt"}),
        },
        repo_root=bdd_state["root"],
        execution_id="bdd-gsa-1",
    )
    out = _create_gsa_fixture(bdd_state["root"], "bdd-gsa-1", profiles=("tw_2x",))
    bdd_state["validated"] = req
    bdd_state["output_dir"] = out


@when("the workflow request is validated")
def when_validate_request(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    try:
        bdd_state["validated"] = mod.validate_request(
            bdd_state["request"],
            repo_root=bdd_state["root"],
            execution_id="bdd-validate-1",
        )
        bdd_state["error"] = None
    except Exception as exc:  # noqa: BLE001
        bdd_state["error"] = exc


@when("the workflow runner executes the request")
def when_execute_request(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    invoked: list[list[str]] = []

    def fake_runner(cmd, **kwargs):
        invoked.append(list(cmd))

        class _Proc:
            returncode = 0
            stdout = '{"dry_run": true}'
            stderr = ""

        return _Proc()

    bdd_state["invoked"] = invoked
    bdd_state["result"] = mod.execute_workflow_request(
        bdd_state["request"],
        repo_root=bdd_state["root"],
        execution_id="bdd-dry-1",
        step_summary_path=bdd_state["summary_path"],
        github_output_path=bdd_state["github_output"],
        runner=fake_runner,
    )


@when("output integrity verification runs")
def when_verify_outputs(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    try:
        bdd_state["verification"] = mod.verify_study_outputs(
            bdd_state["validated"], bdd_state["output_dir"]
        )
        bdd_state["error"] = None
    except Exception as exc:  # noqa: BLE001
        bdd_state["error"] = exc


@when("output integrity verification and manifest generation run")
def when_verify_and_write_manifest(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    verification = mod.verify_study_outputs(
        bdd_state["validated"], bdd_state["output_dir"]
    )
    cmd, _ = mod.build_script_command(
        bdd_state["validated"], repo_root=bdd_state["root"]
    )
    manifest_path = mod.write_workflow_manifest(
        bdd_state["validated"],
        bdd_state["output_dir"],
        verification,
        command=cmd,
        repo_root=bdd_state["root"],
    )
    bdd_state["verification"] = verification
    bdd_state["manifest_path"] = manifest_path


@when("the direct REW runner verifies outputs and writes its manifest and summary")
def when_direct_runner_writes_manifest_and_summary(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    req = bdd_state["validated"]
    verification = mod.verify_study_outputs(req, bdd_state["output_dir"])
    cmd, _ = mod.build_script_command(req, repo_root=bdd_state["root"])
    manifest_path = mod.write_workflow_manifest(
        req,
        bdd_state["output_dir"],
        verification,
        command=cmd,
        repo_root=bdd_state["root"],
        env={},
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    bdd_state["verification"] = verification
    bdd_state["manifest_path"] = manifest_path
    bdd_state["summary_md"] = mod.render_study_summary(
        req, bdd_state["output_dir"], verification, manifest=manifest
    )


@when("the GitHub Actions summary is rendered")
def when_render_summary(bdd_state: dict[str, Any]):
    mod = _require_workflow_tool()
    verification = mod.verify_study_outputs(
        bdd_state["validated"], bdd_state["output_dir"]
    )
    bdd_state["summary_md"] = mod.render_study_summary(
        bdd_state["validated"],
        bdd_state["output_dir"],
        verification,
        repo_commit="a53e305121a3ac4d10af787b98d4dbdc8c2e133f",
    )


@then("validation fails with a rights confirmation error")
def then_rights_error(bdd_state: dict[str, Any]):
    assert bdd_state["error"] is not None
    assert "publish_results_confirmed" in str(bdd_state["error"])


@then("validation fails because no formal contract is registered for the study")
def then_formal_mode_study_error(bdd_state: dict[str, Any]):
    assert bdd_state["error"] is not None
    assert "no registered formal contract" in str(bdd_state["error"]).lower()


@then("the run succeeds without creating an output directory or processing market data")
def then_dry_run_no_outputs(bdd_state: dict[str, Any]):
    assert bdd_state["result"]["executed"] is False
    assert not (bdd_state["root"] / "outputs").exists()
    assert len(bdd_state["invoked"]) == 1
    assert "--dry-run" in bdd_state["invoked"][0]
    assert "--data-rights-confirmed" not in bdd_state["invoked"][0]
    assert "executed=false" in bdd_state["github_output"].read_text(encoding="utf-8")


@then("the step summary marks the run as a dry run without performance metrics")
def then_summary_marks_dry_run(bdd_state: dict[str, Any]):
    summary = bdd_state["summary_path"].read_text(encoding="utf-8")
    assert "Dry run" in summary
    assert "no market data was processed" in summary


@then("validation fails rejecting the unsafe calendar path or disallowed parameter")
def then_unsafe_calendar_or_param(bdd_state: dict[str, Any]):
    assert bdd_state["error"] is not None


@then("verification fails closed without writing a workflow manifest")
def then_verification_failed_no_manifest(bdd_state: dict[str, Any]):
    assert bdd_state["error"] is not None
    assert "sha256" in str(bdd_state["error"]).lower()
    assert not (bdd_state["output_dir"] / "workflow_manifest.json").exists()


@then(
    '"workflow_manifest.json" is created exclusively with output SHA-256 digests and exploration classification'
)
def then_manifest_created(bdd_state: dict[str, Any]):
    manifest = json.loads(bdd_state["manifest_path"].read_text(encoding="utf-8"))
    assert manifest["classification"] == "exploration"
    assert manifest["study_id"] == "static_rebalancing"
    assert "metrics.csv" in manifest["output_files"]
    assert len(manifest["output_files"]["metrics.csv"]["sha256"]) == 64


@then(
    '"workflow_manifest.json" records formal classification, fixed matrix inputs, and pending Result registration'
)
def then_formal_manifest_created(bdd_state: dict[str, Any]):
    manifest = json.loads(bdd_state["manifest_path"].read_text(encoding="utf-8"))
    assert manifest["classification"] == "formal"
    assert manifest["execution_mode"] == "formal_research"
    assert manifest["result_registration_status"] == "pending"
    assert manifest["study_id"] == "two_stage_study"
    assert manifest["inputs"]["study_params"] == {
        "instrument": "SPY",
        "protocol": "E3",
        "seeds": [17],
        "inference_batch_size": 64,
        "m2_learning_rate": 0.0003,
        "m2_weight_decay": 0.01,
        "bootstrap_resamples": 5000,
    }


@then("the manifest records direct_rew_runner and pending Result registration")
def then_direct_manifest_is_pending(bdd_state: dict[str, Any]):
    manifest = json.loads(bdd_state["manifest_path"].read_text(encoding="utf-8"))
    assert manifest["execution_channel"] == "direct_rew_runner"
    assert manifest["classification"] == "formal"
    assert manifest["result_registration_status"] == "pending"


@then("the manifest has no GitHub run identifiers and no Actions Artifact metadata")
def then_direct_manifest_has_no_github_artifact_claims(bdd_state: dict[str, Any]):
    manifest = json.loads(bdd_state["manifest_path"].read_text(encoding="utf-8"))
    assert manifest["github_run_id"] is None
    assert manifest["github_run_attempt"] is None
    assert manifest["github_run_url"] is None
    assert manifest["artifact"] is None


@then("the manifest identifies the repository-relative output directory")
def then_direct_manifest_has_relative_output_directory(bdd_state: dict[str, Any]):
    manifest = json.loads(bdd_state["manifest_path"].read_text(encoding="utf-8"))
    expected = str(bdd_state["output_dir"].relative_to(bdd_state["root"]))
    assert manifest["output_directory"] == expected


@then(
    "the summary identifies direct execution without an Actions Artifact retention claim"
)
def then_direct_summary_has_truthful_artifact_status(bdd_state: dict[str, Any]):
    summary = bdd_state["summary_md"]
    assert "Execution channel: `direct_rew_runner`" in summary
    assert "Actions Artifact: none" in summary
    assert "Artifact retention:" not in summary


@then(
    '"workflow_manifest.json" records exploration classification and no formal Result registration'
)
def then_exploration_manifest_created(bdd_state: dict[str, Any]):
    manifest = json.loads(bdd_state["manifest_path"].read_text(encoding="utf-8"))
    assert manifest["classification"] == "exploration"
    assert manifest["execution_mode"] == "exploration"
    assert manifest["result_registration_status"] == "not_applicable"


@then("existing study output files remain byte-unchanged")
def then_existing_outputs_unchanged(bdd_state: dict[str, Any]):
    out = bdd_state["output_dir"]
    for rel, digest in bdd_state["before_hashes"].items():
        assert _sha256_bytes((out / rel).read_bytes()) == digest


@then(
    "the summary contains the exact recorded period metrics, comparisons, diagnostics, and exploration limitations without recalculation"
)
def then_summary_contains_recorded_metrics(bdd_state: dict[str, Any]):
    md = bdd_state["summary_md"]
    assert "Gradual SMA Allocation Study" in md
    assert "15.00%" in md
    assert "18.00%" in md
    assert "gsa_10_250_b2_daily" in md
    assert "Post-hoc diagnostic" in md
    assert "Exploration only" in md


# ---------------------------------------------------------------------------
# Direct Requirement Contract Tests (REW-001 to REW-007)
# ---------------------------------------------------------------------------


@pytest.mark.requirement("REW-001")
def test_workflow_topology_permissions_and_three_state_compatibility():
    _require_workflow_tool()
    workflows_dir = ROOT / ".github" / "workflows"
    expected_files = {
        "ci.yml",
        "integration-tests.yml",
        "reusable-research-study.yml",
        "three-state-regime-study.yml",
        "static-rebalancing-study.yml",
        "volatility-targeting-study.yml",
        "gradual-sma-study.yml",
        "confidence-pilot-study.yml",
        "shmm-study.yml",
        "vard-study.yml",
        "two-stage-study.yml",
        "core-rotation-paper-study.yml",
        "core-rotation-paper-v2-study.yml",
    }
    actual_files = {p.name for p in workflows_dir.glob("*.yml")}
    assert actual_files == expected_files

    reusable = _load_workflow_yaml("reusable-research-study.yml")
    assert list(reusable["on"].keys()) == ["workflow_call"]
    assert reusable["permissions"] == {"contents": "read"}
    study_job = reusable["jobs"]["study"]
    assert study_job["permissions"] == {"contents": "read"}
    assert (
        reusable["on"]["workflow_call"]["inputs"]["timeout_minutes"]["default"] == "45"
    )
    assert study_job["timeout-minutes"] == "${{ inputs.timeout_minutes }}"
    steps = study_job["steps"]
    checkout = next(
        s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@")
    )
    assert checkout["uses"] == "actions/checkout@v6"
    assert checkout["with"]["persist-credentials"] == "false"
    assert checkout["with"]["ref"] == "${{ github.sha }}"
    setup_uv = next(
        s for s in steps if str(s.get("uses", "")).startswith("astral-sh/setup-uv@")
    )
    assert setup_uv["uses"] == "astral-sh/setup-uv@v7"
    assert setup_uv["with"]["python-version"] == "3.13.5"
    for step in steps:
        if "run" in step:
            assert "${{ inputs." not in step["run"]

    study_callers = (
        "three-state-regime-study.yml",
        "static-rebalancing-study.yml",
        "volatility-targeting-study.yml",
        "gradual-sma-study.yml",
        "confidence-pilot-study.yml",
        "shmm-study.yml",
        "vard-study.yml",
        "two-stage-study.yml",
        "core-rotation-paper-study.yml",
        "core-rotation-paper-v2-study.yml",
    )
    for fname in study_callers:
        wf = _load_workflow_yaml(fname)
        assert "workflow_dispatch" in wf["on"]
        dispatch_inputs = wf["on"]["workflow_dispatch"]["inputs"]
        assert 1 <= len(dispatch_inputs) <= 25
        assert wf["permissions"] == {"contents": "read"}
        job_keys = list(wf["jobs"].keys())
        assert len(job_keys) == 1
        caller_job = wf["jobs"][job_keys[0]]
        assert caller_job["uses"] == "./.github/workflows/reusable-research-study.yml"

    ts = _load_workflow_yaml("three-state-regime-study.yml")
    ts_inputs = ts["on"]["workflow_dispatch"]["inputs"]
    required_legacy_inputs = {
        "profile": "tw_2x",
        "mode": "dry_run",
        "data_rights_confirmed": "false",
        "publish_results_confirmed": "false",
        "short_sma": "10",
        "long_sma": "250",
        "buffer_pct": "0.02",
        "initial_capital": "100000",
        "monthly_contribution": "10000",
    }
    for key, default in required_legacy_inputs.items():
        assert key in ts_inputs
        assert str(ts_inputs[key]["default"]) == default
    for opt_key in (
        "calendar_path",
        "calendar_sha256",
        "research_start",
        "research_end",
        "oos_start",
        "end",
        "buy_fee_bps",
        "sell_fee_bps",
        "sell_tax_bps",
    ):
        assert opt_key in ts_inputs


@pytest.mark.requirement("REW-002")
def test_validation_rejects_unsafe_inputs_and_preserves_safe_calendar(tmp_path: Path):
    mod = _require_workflow_tool()
    cal_dir = tmp_path / "calendars"
    cal_dir.mkdir()
    cal_file = cal_dir / "twse.json"
    cal_bytes = b'["2024-01-02"]\n'
    cal_file.write_bytes(cal_bytes)
    cal_hash = _sha256_bytes(cal_bytes)

    ok_req = mod.validate_request(
        {
            "study_id": "three_state_regime",
            "profile": "tw_2x",
            "mode": "explicit_calendar",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "calendar_path": "calendars/twse.json",
            "calendar_sha256": cal_hash,
            "study_params_json": json.dumps({"short_sma": "10", "long_sma": "250"}),
        },
        repo_root=tmp_path,
        execution_id="github-100-1",
    )
    assert ok_req.calendar == cal_file.resolve()

    bad_cases = [
        {"study_id": "unknown_study", "profile": "tw_2x", "mode": "dry_run"},
        {
            "study_id": "three_state_regime",
            "profile": "all",
            "mode": "dry_run",
        },
        {
            "study_id": "static_rebalancing",
            "profile": "all",
            "mode": "explicit_calendar",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "calendar_path": "calendars/twse.json",
            "calendar_sha256": cal_hash,
        },
        {
            "study_id": "static_rebalancing",
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": False,
            "publish_results_confirmed": True,
        },
        {
            "study_id": "three_state_regime",
            "profile": "tw_2x",
            "mode": "explicit_calendar",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "calendar_path": "calendars/twse.json",
            "calendar_sha256": "b" * 64,
        },
        {
            "study_id": "three_state_regime",
            "profile": "tw_2x",
            "mode": "dry_run",
            "study_params_json": json.dumps({"short_sma": "250", "long_sma": "10"}),
        },
        {
            "study_id": "volatility_targeting",
            "profile": "all",
            "mode": "dry_run",
            "study_params_json": json.dumps({"controls": "static unknown_ctrl"}),
        },
        {
            "study_id": "gradual_sma",
            "profile": "all",
            "mode": "dry_run",
            "study_params_json": json.dumps({"sma_pairs": "200/20"}),
        },
        {
            "study_id": "static_rebalancing",
            "profile": "tw_2x",
            "mode": "dry_run",
            "study_params_json": json.dumps({"allocations": "60/60"}),
        },
    ]
    for bad in bad_cases:
        with pytest.raises(mod.WorkflowValidationError):
            mod.validate_request(bad, repo_root=tmp_path, execution_id="github-100-1")

    outside = tmp_path.parent / "outside_cal.json"
    outside.write_bytes(b"[]")
    symlink_cal = cal_dir / "escape.json"
    symlink_cal.symlink_to(outside)
    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "three_state_regime",
                "profile": "tw_2x",
                "mode": "explicit_calendar",
                "data_rights_confirmed": True,
                "publish_results_confirmed": True,
                "calendar_path": "calendars/escape.json",
                "calendar_sha256": _sha256_bytes(b"[]"),
            },
            repo_root=tmp_path,
            execution_id="github-100-1",
        )


@pytest.mark.requirement("REW-003")
def test_study_delegation_and_parameter_mapping(tmp_path: Path):
    mod = _require_workflow_tool()
    expected_modules = {
        "three_state_regime": ("scripts.three_state_regime_reproduction", "tw_2x"),
        "static_rebalancing": ("scripts.static_rebalancing_study", "all"),
        "volatility_targeting": ("scripts.volatility_targeting_study", "all"),
        "gradual_sma": ("scripts.gradual_sma_study", "all"),
    }
    for sid, (module_name, default_prof) in expected_modules.items():
        req = mod.validate_request(
            {
                "study_id": sid,
                "profile": default_prof,
                "mode": "exploratory_union",
                "data_rights_confirmed": True,
                "publish_results_confirmed": True,
            },
            repo_root=tmp_path,
            execution_id="github-555-2",
        )
        cmd, out = mod.build_script_command(req, repo_root=tmp_path)
        assert cmd[:5] == ["uv", "run", "--locked", "python", "-m"]
        assert cmd[5] == module_name
        assert cmd[cmd.index("--execution-id") + 1] == "github-555-2"
        assert cmd[cmd.index("--profile") + 1] == default_prof
        assert "--exploratory-union" in cmd
        assert "--data-rights-confirmed" in cmd
        assert out == tmp_path / "outputs" / "local" / req.spec.asset / "github-555-2"

    vt_req = mod.validate_request(
        {
            "study_id": "volatility_targeting",
            "profile": "spy_2x",
            "mode": "dry_run",
            "study_params_json": json.dumps({"controls": "static voo"}),
        },
        repo_root=tmp_path,
        execution_id="github-556-1",
    )
    vt_cmd, _ = mod.build_script_command(vt_req, repo_root=tmp_path)
    assert "--skip-us-cost-sensitivity" in vt_cmd
    assert "--skip-three-state" in vt_cmd
    assert "--skip-static-controls" not in vt_cmd
    assert "--skip-voo" not in vt_cmd

    gsa_req = mod.validate_request(
        {
            "study_id": "gradual_sma",
            "profile": "tw_2x",
            "mode": "dry_run",
            "study_params_json": json.dumps(
                {"controls": "none", "sma_pairs": "10/250", "policy_modes": "gradual"}
            ),
        },
        repo_root=tmp_path,
        execution_id="github-557-1",
    )
    gsa_cmd, _ = mod.build_script_command(gsa_req, repo_root=tmp_path)
    for skip_flag in (
        "--skip-static-controls",
        "--skip-us-cost-sensitivity",
        "--skip-three-state",
        "--skip-vt",
        "--skip-voo",
    ):
        assert skip_flag in gsa_cmd


@pytest.mark.requirement("REW-004")
def test_output_integrity_verification_and_manifest_across_studies(tmp_path: Path):
    mod = _require_workflow_tool()
    creators = {
        "three_state_regime": lambda r, eid: _create_three_state_fixture(r, eid),
        "static_rebalancing": lambda r, eid: _create_static_fixture(
            r, eid, profiles=("tw_2x", "spy_2x")
        ),
        "volatility_targeting": lambda r, eid: _create_vt_fixture(
            r, eid, profiles=("tw_2x", "spy_2x"), include_us_10bps=True
        ),
        "gradual_sma": lambda r, eid: _create_gsa_fixture(r, eid, profiles=("tw_2x",)),
    }
    for sid, creator in creators.items():
        prof = "tw_2x" if sid == "three_state_regime" else "all"
        if sid in ("static_rebalancing", "volatility_targeting"):
            prof = "all"
        req = mod.validate_request(
            {
                "study_id": sid,
                "profile": prof if sid != "gradual_sma" else "tw_2x",
                "mode": "exploratory_union",
                "data_rights_confirmed": True,
                "publish_results_confirmed": True,
                "study_params_json": (
                    json.dumps({"controls": "static three_state vt"})
                    if sid == "gradual_sma"
                    else "{}"
                ),
            },
            repo_root=tmp_path,
            execution_id=f"test-{sid}-1",
        )
        out = creator(tmp_path, f"test-{sid}-1")
        if sid in ("static_rebalancing", "volatility_targeting"):
            # Fixture covers tw_2x and spy_2x; add spy_3x so profile='all' checks complete.
            if sid == "static_rebalancing":
                out = _create_static_fixture(
                    tmp_path, f"test-{sid}-2", profiles=("tw_2x", "spy_2x", "spy_3x")
                )
            else:
                out = _create_vt_fixture(
                    tmp_path,
                    f"test-{sid}-2",
                    profiles=("tw_2x", "spy_2x", "spy_3x"),
                    include_us_10bps=True,
                )
            req = mod.validate_request(
                {
                    "study_id": sid,
                    "profile": "all",
                    "mode": "exploratory_union",
                    "data_rights_confirmed": True,
                    "publish_results_confirmed": True,
                },
                repo_root=tmp_path,
                execution_id=f"test-{sid}-2",
            )
        verification = mod.verify_study_outputs(req, out)
        cmd, _ = mod.build_script_command(req, repo_root=tmp_path)
        manifest_path = mod.write_workflow_manifest(
            req, out, verification, command=cmd, repo_root=tmp_path
        )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["study_id"] == sid
        assert manifest["classification"] == "exploration"
        assert manifest["rights"]["data_rights_confirmed"] is True
        assert manifest["rights"]["publish_results_confirmed"] is True
        assert "metrics.csv" in manifest["output_files"]

    # Missing required file must fail closed
    bad_ts = _create_three_state_fixture(tmp_path, "bad-ts-1")
    (bad_ts / "three_state_regime_trades.csv").unlink()
    bad_req = mod.validate_request(
        {
            "study_id": "three_state_regime",
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=tmp_path,
        execution_id="bad-ts-1",
    )
    with pytest.raises(mod.OutputIntegrityError):
        mod.verify_study_outputs(bad_req, bad_ts)

    # All consumed snapshot members must appear in workflow_manifest.json (REW-004)
    ts_prov_req = mod.validate_request(
        {
            "study_id": "three_state_regime",
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=ROOT,
        execution_id="prov-ts-1",
    )
    ts_prov_out = _create_three_state_fixture(tmp_path, "prov-ts-1")
    ts_prov_ver = mod.verify_study_outputs(ts_prov_req, ts_prov_out)
    ts_prov_cmd, _ = mod.build_script_command(ts_prov_req, repo_root=ROOT)
    ts_prov_manifest = json.loads(
        mod.write_workflow_manifest(
            ts_prov_req, ts_prov_out, ts_prov_ver, command=ts_prov_cmd, repo_root=ROOT
        ).read_text(encoding="utf-8")
    )
    ts_members = {entry["member"]: entry for entry in ts_prov_manifest["snapshots"]}
    assert {"etfs/0050.TW.csv", "etfs/00631L.TW.csv"}.issubset(ts_members)
    assert all(
        len(str(ts_members[m]["member_sha256"])) == 64
        for m in ("etfs/0050.TW.csv", "etfs/00631L.TW.csv")
    )

    st_prov_req = mod.validate_request(
        {
            "study_id": "static_rebalancing",
            "profile": "all",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=ROOT,
        execution_id="prov-st-1",
    )
    st_prov_out = _create_static_fixture(
        tmp_path, "prov-st-1", profiles=("tw_2x", "spy_2x", "spy_3x")
    )
    st_prov_ver = mod.verify_study_outputs(st_prov_req, st_prov_out)
    st_prov_cmd, _ = mod.build_script_command(st_prov_req, repo_root=ROOT)
    st_prov_manifest = json.loads(
        mod.write_workflow_manifest(
            st_prov_req, st_prov_out, st_prov_ver, command=st_prov_cmd, repo_root=ROOT
        ).read_text(encoding="utf-8")
    )
    st_members = {entry["member"]: entry for entry in st_prov_manifest["snapshots"]}
    expected_st = {
        "etfs/0050.TW.csv",
        "etfs/00631L.TW.csv",
        "etfs/SPY.csv",
        "etfs/SSO.csv",
        "etfs/UPRO.csv",
    }
    assert expected_st.issubset(st_members)
    assert all(len(str(st_members[m]["member_sha256"])) == 64 for m in expected_st)

    vt_prov_req = mod.validate_request(
        {
            "study_id": "volatility_targeting",
            "profile": "all",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=ROOT,
        execution_id="prov-vt-all-1",
    )
    vt_prov_out = _create_vt_fixture(
        tmp_path,
        "prov-vt-all-1",
        profiles=("tw_2x", "spy_2x", "spy_3x"),
        include_us_10bps=True,
    )
    vt_prov_ver = mod.verify_study_outputs(vt_prov_req, vt_prov_out)
    vt_prov_cmd, _ = mod.build_script_command(vt_prov_req, repo_root=ROOT)
    vt_prov_manifest = json.loads(
        mod.write_workflow_manifest(
            vt_prov_req, vt_prov_out, vt_prov_ver, command=vt_prov_cmd, repo_root=ROOT
        ).read_text(encoding="utf-8")
    )
    vt_members = {entry["member"]: entry for entry in vt_prov_manifest["snapshots"]}
    expected_vt = expected_st | {"etfs/VOO.csv"}
    assert expected_vt.issubset(vt_members)
    assert all(len(str(vt_members[m]["member_sha256"])) == 64 for m in expected_vt)

    vt_none_req = mod.validate_request(
        {
            "study_id": "volatility_targeting",
            "profile": "spy_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps({"controls": "none"}),
        },
        repo_root=ROOT,
        execution_id="prov-vt-none-1",
    )
    vt_none_out = _create_vt_fixture(
        tmp_path, "prov-vt-none-1", profiles=("spy_2x",), include_us_10bps=False
    )
    vt_none_ver = mod.verify_study_outputs(vt_none_req, vt_none_out)
    vt_none_cmd, _ = mod.build_script_command(vt_none_req, repo_root=ROOT)
    vt_none_manifest = json.loads(
        mod.write_workflow_manifest(
            vt_none_req,
            vt_none_out,
            vt_none_ver,
            command=vt_none_cmd,
            repo_root=ROOT,
        ).read_text(encoding="utf-8")
    )
    vt_none_members = {
        entry["member"]: entry for entry in vt_none_manifest["snapshots"]
    }
    assert {"etfs/SPY.csv", "etfs/SSO.csv"}.issubset(vt_none_members)
    assert "etfs/VOO.csv" not in vt_none_members


@pytest.mark.requirement("REW-005")
def test_actions_summary_rendering_for_all_studies_and_failure(tmp_path: Path):
    mod = _require_workflow_tool()

    ts_req = mod.validate_request(
        {
            "study_id": "three_state_regime",
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=tmp_path,
        execution_id="sum-ts-1",
    )
    ts_out = _create_three_state_fixture(tmp_path, "sum-ts-1")
    ts_ver = mod.verify_study_outputs(ts_req, ts_out)
    ts_md = mod.render_study_summary(
        ts_req, ts_out, ts_ver, repo_commit="a53e305121a3ac4d10af787b98d4dbdc8c2e133f"
    )
    assert "| --- | ---: | ---: | ---: | ---: | ---: | ---: |" in ts_md
    assert "N/A" in ts_md
    assert "observed union" in ts_md.lower()

    st_req = mod.validate_request(
        {
            "study_id": "static_rebalancing",
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=tmp_path,
        execution_id="sum-st-1",
    )
    st_out = _create_static_fixture(tmp_path, "sum-st-1", profiles=("tw_2x",))
    st_ver = mod.verify_study_outputs(st_req, st_out)
    st_md = mod.render_study_summary(st_req, st_out, st_ver)
    assert "Static Rebalancing Study" in st_md
    assert "static_50_50_quarterly" in st_md

    vt_req = mod.validate_request(
        {
            "study_id": "volatility_targeting",
            "profile": "tw_2x",
            "mode": "exploratory_union",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps({"controls": "static three_state"}),
        },
        repo_root=tmp_path,
        execution_id="sum-vt-1",
    )
    vt_out = _create_vt_fixture(tmp_path, "sum-vt-1", profiles=("tw_2x",))
    vt_ver = mod.verify_study_outputs(vt_req, vt_out)
    vt_md = mod.render_study_summary(vt_req, vt_out, vt_ver)
    assert "Volatility Targeting Study" in vt_md
    assert "Out-of-sample" in vt_md
    assert "static_50_50_quarterly" in vt_md
    assert "1.480x" in vt_md or "1.48x" in vt_md

    fail_md = mod.render_failure_summary(
        "volatility_targeting",
        "Validation failed: publish_results_confirmed must be true",
        execution_id="sum-fail-1",
    )
    assert "Execution failed" in fail_md
    assert "publish_results_confirmed" in fail_md


@pytest.mark.requirement("REW-006")
def test_artifact_upload_policy_and_formal_result_isolation():
    _require_workflow_tool()
    reusable = _load_workflow_yaml("reusable-research-study.yml")
    assert (
        reusable["on"]["workflow_call"]["inputs"]["retention_days"]["default"] == "30"
    )
    steps = reusable["jobs"]["study"]["steps"]
    upload = next(
        s
        for s in steps
        if str(s.get("uses", "")).startswith("actions/upload-artifact@")
    )
    assert upload["uses"] == "actions/upload-artifact@v6"
    assert upload["with"]["if-no-files-found"] == "error"
    assert upload["with"]["retention-days"] == "${{ inputs.retention_days }}"
    assert "steps.execute.outputs.executed == 'true'" in upload["if"]
    assert "steps.execute.outputs.output_dir" in upload["with"]["path"]

    two_stage = _load_workflow_yaml("two-stage-study.yml")
    assert (
        two_stage["jobs"]["study"]["with"]["retention_days"]
        == "${{ inputs.mode == 'formal_research' && 90 || 30 }}"
    )

    for fname in (
        "reusable-research-study.yml",
        "three-state-regime-study.yml",
        "static-rebalancing-study.yml",
        "volatility-targeting-study.yml",
        "gradual-sma-study.yml",
        "confidence-pilot-study.yml",
        "shmm-study.yml",
        "vard-study.yml",
    ):
        wf = _load_workflow_yaml(fname)
        assert wf["permissions"] == {"contents": "read"}


@pytest.mark.requirement("REW-001", "REW-002", "REW-003", "REW-004", "REW-005")
def test_confidence_pilot_workflow_registration_and_dry_run():
    mod = _require_workflow_tool()
    assert "confidence_pilot" in mod.STUDY_REGISTRY
    spec = mod.STUDY_REGISTRY["confidence_pilot"]
    assert spec.script_module == "scripts.confidence_pilot_study"
    assert spec.asset == "confidence_pilot_study"
    assert spec.artifact_prefix == "confidence-pilot"
    assert spec.uses_voo is False

    wf = _load_workflow_yaml("confidence-pilot-study.yml")
    assert wf["name"] == "Research 04 — Selective Prediction Confidence Pilot"
    assert wf["on"]["workflow_dispatch"]["inputs"]["mode"]["default"] == "dry_run"
    assert (
        wf["on"]["workflow_dispatch"]["inputs"]["data_rights_confirmed"]["default"]
        == "false"
    )
    assert (
        wf["on"]["workflow_dispatch"]["inputs"]["publish_results_confirmed"]["default"]
        == "false"
    )

    req = mod.validate_request(
        {
            "study_id": "confidence_pilot",
            "profile": "spy",
            "mode": "dry_run",
            "data_rights_confirmed": False,
            "publish_results_confirmed": False,
        },
        execution_id="cp-dry-1",
        repo_root=ROOT,
    )
    cmd, _ = mod.build_script_command(req, repo_root=ROOT)
    assert "scripts.confidence_pilot_study" in cmd
    assert "--output" in cmd
    assert "--dry-run" in cmd

    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "confidence_pilot",
                "profile": "spy",
                "mode": "exploratory_union",
                "data_rights_confirmed": False,
                "publish_results_confirmed": False,
            },
            execution_id="cp-denied-1",
            repo_root=ROOT,
        )


@pytest.mark.requirement("REW-001", "REW-002", "REW-003", "REW-004", "REW-005")
def test_shmm_study_workflow_registration_and_dry_run():
    mod = _require_workflow_tool()
    assert "shmm_study" in mod.STUDY_REGISTRY
    spec = mod.STUDY_REGISTRY["shmm_study"]
    assert spec.script_module == "scripts.shmm_study"
    assert spec.asset == "shmm_study"
    assert spec.artifact_prefix == "shmm-study"
    assert spec.uses_voo is False

    wf = _load_workflow_yaml("shmm-study.yml")
    assert wf["name"] == "Research 04 — Selective Prediction sHMM Study"
    assert wf["on"]["workflow_dispatch"]["inputs"]["mode"]["default"] == "dry_run"
    assert (
        wf["on"]["workflow_dispatch"]["inputs"]["data_rights_confirmed"]["default"]
        == "false"
    )
    assert (
        wf["on"]["workflow_dispatch"]["inputs"]["publish_results_confirmed"]["default"]
        == "false"
    )

    req = mod.validate_request(
        {
            "study_id": "shmm_study",
            "profile": "spy",
            "mode": "dry_run",
            "data_rights_confirmed": False,
            "publish_results_confirmed": False,
            "workers": 4,
            "checkpoint_dir": "outputs/local/shmm_study/ckpt-test",
        },
        execution_id="shmm-dry-1",
        repo_root=ROOT,
    )
    cmd, _ = mod.build_script_command(req, repo_root=ROOT)
    assert "scripts.shmm_study" in cmd
    assert "--output" in cmd
    assert "--dry-run" in cmd
    assert "--workers" in cmd
    assert "4" in cmd
    assert "--checkpoint-dir" in cmd

    # Reusable workflow supports controlled timeout_minutes (default 45, max 360)
    reusable = _load_workflow_yaml("reusable-research-study.yml")
    assert (
        reusable["on"]["workflow_call"]["inputs"]["timeout_minutes"]["default"] == "45"
    )
    assert int(wf["jobs"]["study"]["with"]["timeout_minutes"]) == 360

    # Reject out-of-range workers and out-of-repo checkpoint_dir
    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "shmm_study",
                "profile": "spy",
                "mode": "dry_run",
                "workers": 99,
            },
            execution_id="shmm-bad-workers",
            repo_root=ROOT,
        )
    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "shmm_study",
                "profile": "spy",
                "mode": "dry_run",
                "checkpoint_dir": "../outside-repo",
            },
            execution_id="shmm-bad-ckpt",
            repo_root=ROOT,
        )

    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "shmm_study",
                "profile": "spy",
                "mode": "exploratory_union",
                "data_rights_confirmed": False,
                "publish_results_confirmed": False,
            },
            execution_id="shmm-denied-1",
            repo_root=ROOT,
        )


@pytest.mark.requirement("REW-001", "REW-002", "REW-003", "REW-004", "REW-005")
def test_vard_study_workflow_registration_and_dry_run():
    mod = _require_workflow_tool()
    assert "vard_study" in mod.STUDY_REGISTRY
    spec = mod.STUDY_REGISTRY["vard_study"]
    assert spec.script_module == "scripts.vard_study"
    assert spec.asset == "vard_study"
    assert spec.artifact_prefix == "vard-study"
    assert spec.uses_voo is False

    wf = _load_workflow_yaml("vard-study.yml")
    assert wf["name"] == "Research 04 — Selective Prediction VARD Study"
    assert wf["on"]["workflow_dispatch"]["inputs"]["mode"]["default"] == "dry_run"
    assert (
        wf["on"]["workflow_dispatch"]["inputs"]["data_rights_confirmed"]["default"]
        == "false"
    )
    assert (
        wf["on"]["workflow_dispatch"]["inputs"]["publish_results_confirmed"]["default"]
        == "false"
    )

    req = mod.validate_request(
        {
            "study_id": "vard_study",
            "profile": "spy",
            "mode": "dry_run",
            "data_rights_confirmed": False,
            "publish_results_confirmed": False,
            "seed": 42,
            "workers": 4,
            "study_mode": "spy_bridge",
        },
        execution_id="vard-dry-1",
        repo_root=ROOT,
    )
    cmd, _ = mod.build_script_command(req, repo_root=ROOT)
    assert "scripts.vard_study" in cmd
    assert "--output" in cmd
    assert "--dry-run" in cmd
    assert "--study-mode" in cmd
    assert "spy_bridge" in cmd
    assert "--workers" in cmd
    assert "4" in cmd

    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "vard_study",
                "profile": "spy",
                "mode": "dry_run",
                "workers": 99,
            },
            execution_id="vard-bad-workers",
            repo_root=ROOT,
        )

    with pytest.raises(mod.WorkflowValidationError):
        mod.validate_request(
            {
                "study_id": "vard_study",
                "profile": "spy",
                "mode": "exploratory_union",
                "data_rights_confirmed": False,
                "publish_results_confirmed": False,
            },
            execution_id="vard-denied-1",
            repo_root=ROOT,
        )


@pytest.mark.requirement("REW-001", "REW-002", "REW-004")
def test_two_stage_study_rew_validation_command_and_integrity(tmp_path):
    _require_workflow_tool()
    import hashlib
    import json

    from tools import research_workflow as rw

    req = rw.validate_request(
        {
            "study_id": "two_stage_study",
            "profile": "spy",
            "mode": "dry_run",
            "study_params_json": json.dumps(
                {
                    "instrument": "SPY",
                    "protocol": "E3",
                    "seeds": "17",
                    "inference_batch_size": "64",
                    "m2_learning_rate": "0.0003",
                    "m2_weight_decay": "0.01",
                    "bootstrap_resamples": "5000",
                }
            ),
        },
        repo_root=ROOT,
        execution_id="ts-rew-test",
    )
    assert req.study_params["inference_batch_size"] == 64
    cmd, out_dir = rw.build_script_command(req, repo_root=ROOT)
    assert "scripts.two_stage_study" in cmd
    assert "--inference-batch-size" in cmd
    assert "64" in cmd
    assert "--dry-run" in cmd

    # Create valid minimal output dir & verify integrity + negative checks
    out_dir = tmp_path / "ts_out"
    out_dir.mkdir()
    canon_files = (
        "predictions.csv",
        "outcomes.csv",
        "risk_coverage_metrics.csv",
        "causal_selection_metrics.csv",
        "economic_diagnostics.csv",
        "hypotheses.json",
        "fold_diagnostics.csv",
    )
    for f in canon_files:
        if f.endswith(".json"):
            (out_dir / f).write_text("{}\n", encoding="utf-8")
        else:
            (out_dir / f).write_text("col\nval\n", encoding="utf-8")
    ch = {
        f: hashlib.sha256((out_dir / f).read_bytes()).hexdigest() for f in canon_files
    }
    (out_dir / "canonical_hashes.json").write_text(json.dumps(ch), encoding="utf-8")
    (out_dir / "run.json").write_text(
        json.dumps(
            {
                "execution_id": "ts-rew-test",
                "instrument": "SPY",
                "protocol": "E3",
                "point_in_time": "unverified",
                "pretraining_contamination": "unverified",
                "execution_metadata": {"inference_batch_size": 64},
            }
        ),
        encoding="utf-8",
    )
    (out_dir / "script_run.json").write_text(
        json.dumps({"asset": "two_stage_study", "status": "ok"}), encoding="utf-8"
    )
    all_files = (*canon_files, "canonical_hashes.json", "run.json")
    cs = {f: hashlib.sha256((out_dir / f).read_bytes()).hexdigest() for f in all_files}
    (out_dir / "checksums.json").write_text(json.dumps(cs), encoding="utf-8")

    ver = rw.verify_study_outputs(req, out_dir)
    assert ver["study_id"] == "two_stage_study"
    summary = rw.render_study_summary(req, out_dir, ver, repo_commit="01f8272")
    assert "two_stage_study" in summary or "Two-Stage" in summary

    # Negative: corrupted hash rejected
    (out_dir / "predictions.csv").write_text("col\ntampered\n", encoding="utf-8")
    with pytest.raises(rw.OutputIntegrityError, match="SHA-256 mismatch"):
        rw.verify_study_outputs(req, out_dir)

    # Negative: missing required file rejected
    (out_dir / "script_run.json").unlink()
    with pytest.raises(rw.OutputIntegrityError, match="missing required"):
        rw.verify_study_outputs(req, out_dir)


@pytest.mark.requirement("REW-007", "SP-074")
def test_formal_two_stage_mode_enforces_frozen_job_matrix(tmp_path):
    mod = _require_workflow_tool()
    workflow = _load_workflow_yaml("two-stage-study.yml")
    mode_options = workflow["on"]["workflow_dispatch"]["inputs"]["mode"]["options"]
    assert "formal_research" in mode_options
    assert "exploration" in mode_options

    def request(
        *,
        instrument="SPY",
        protocol="E3",
        seeds="17",
        batch_size=64,
        learning_rate=0.0003,
        weight_decay=0.01,
        bootstrap_resamples=5000,
        study_id="two_stage_study",
    ):
        return {
            "study_id": study_id,
            "profile": "spy",
            "mode": "formal_research",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps(
                {
                    "instrument": instrument,
                    "protocol": protocol,
                    "seeds": seeds,
                    "inference_batch_size": batch_size,
                    "m2_learning_rate": learning_rate,
                    "m2_weight_decay": weight_decay,
                    "bootstrap_resamples": bootstrap_resamples,
                }
            ),
        }

    baseline = mod.validate_request(
        request(), repo_root=tmp_path, execution_id="formal-spy-e3-s17"
    )
    assert baseline.mode == "formal_research"
    assert baseline.spec.formal_contract_id == "SP-074"
    assert baseline.study_params["seeds"] == "17"

    sensitivity = mod.validate_request(
        request(learning_rate=0.0005, weight_decay=0.0001),
        repo_root=tmp_path,
        execution_id="formal-spy-e3-s17-g3-sensitivity",
    )
    assert sensitivity.study_params["m2_learning_rate"] == 0.0005

    invalid = [
        request(seeds="17,18"),
        request(instrument="^GSPC", protocol="E1"),
        request(batch_size=32),
        request(bootstrap_resamples=1000),
        request(seeds="18", learning_rate=0.0005, weight_decay=0.0001),
        request(seeds="17", learning_rate=0.0005, weight_decay=0.01),
        request(study_id="static_rebalancing"),
        {
            **request(),
            "calendar_path": "calendars/custom.json",
            "calendar_sha256": "a" * 64,
        },
    ]
    for index, raw in enumerate(invalid):
        with pytest.raises(mod.WorkflowValidationError):
            mod.validate_request(
                raw,
                repo_root=tmp_path,
                execution_id=f"formal-invalid-{index}",
            )


@pytest.mark.requirement("REW-004", "REW-007")
def test_formal_two_stage_manifest_classification_and_inputs(tmp_path):
    mod = _require_workflow_tool()
    req = mod.validate_request(
        {
            "study_id": "two_stage_study",
            "profile": "spy",
            "mode": "formal_research",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
            "study_params_json": json.dumps(
                {
                    "instrument": "SPY",
                    "protocol": "E3",
                    "seeds": "17",
                    "inference_batch_size": 64,
                    "m2_learning_rate": 0.0003,
                    "m2_weight_decay": 0.01,
                    "bootstrap_resamples": 5000,
                }
            ),
        },
        repo_root=ROOT,
        execution_id="formal-manifest-test",
    )
    out = _create_two_stage_fixture(tmp_path, req.execution_id)
    verification = mod.verify_study_outputs(req, out)
    command, _ = mod.build_script_command(req, repo_root=ROOT)
    manifest_path = mod.write_workflow_manifest(
        req, out, verification, command=command, repo_root=ROOT, env={}
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["classification"] == "formal"
    assert manifest["execution_mode"] == "formal_research"
    assert manifest["result_registration_status"] == "pending"
    assert manifest["inputs"]["mode"] == "formal_research"
    assert manifest["inputs"]["study_params"]["seeds"] == [17]
    assert (
        "formal research workflow execution"
        in " ".join(manifest["limitations"]).lower()
    )
    summary = mod.render_study_summary(req, out, verification, manifest=manifest)
    assert "Classification: `formal`" in summary
    assert "Result registration status: `pending`" in summary
    assert "Execution channel: `direct_rew_runner`" in summary
    assert "Actions Artifact: none" in summary


@pytest.mark.requirement(
    "REW-003", "REW-004", "REW-005", "REW-006", "REW-007", "SP-074"
)
def test_direct_formal_runner_uses_truthful_provenance_and_prints_summary(
    tmp_path, capsys
):
    mod = _require_workflow_tool()
    execution_id = "local-direct-formal-unique"
    raw = {
        "study_id": "two_stage_study",
        "profile": "spy",
        "mode": "formal_research",
        "data_rights_confirmed": True,
        "publish_results_confirmed": True,
        "study_params_json": json.dumps(
            {
                "instrument": "SPY",
                "protocol": "E3",
                "seeds": "17",
                "inference_batch_size": 64,
                "m2_learning_rate": 0.0003,
                "m2_weight_decay": 0.01,
                "bootstrap_resamples": 5000,
            }
        ),
    }

    def write_fixture(command, *, cwd, env, check):
        assert check is True
        _create_two_stage_fixture(tmp_path, execution_id)

    payload = mod.execute_workflow_request(
        raw,
        repo_root=tmp_path,
        execution_id=execution_id,
        env={},
        runner=write_fixture,
    )

    assert payload["execution_channel"] == "direct_rew_runner"
    assert payload["artifact_name"] is None
    out = tmp_path / payload["output_dir"]
    manifest = json.loads((out / "workflow_manifest.json").read_text(encoding="utf-8"))
    assert manifest["execution_channel"] == "direct_rew_runner"
    assert manifest["github_run_id"] is None
    assert manifest["github_run_attempt"] is None
    assert manifest["github_run_url"] is None
    assert manifest["artifact"] is None
    assert manifest["output_directory"] == payload["output_dir"]
    assert manifest["result_registration_status"] == "pending"

    captured = capsys.readouterr().out
    assert "Execution channel: `direct_rew_runner`" in captured
    assert "Actions Artifact: none" in captured
    assert "Artifact retention:" not in captured


@pytest.mark.requirement("REW-003", "REW-004")
def test_direct_execution_id_is_collision_resistant():
    mod = _require_workflow_tool()
    first = mod._request_from_env({})["execution_id"]
    second = mod._request_from_env({})["execution_id"]
    assert first != second
    assert first.startswith("local-")
    assert len(first.split("-")[-1]) == 12


@pytest.mark.requirement("REW-004", "REW-006")
def test_execution_refuses_to_reuse_existing_output_directory(tmp_path):
    mod = _require_workflow_tool()
    execution_id = "direct-output-already-exists"
    output_dir = tmp_path / "outputs" / "local" / "two_stage_study" / execution_id
    output_dir.mkdir(parents=True)
    called = False

    def should_not_run(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("script must not run when output directory exists")

    with pytest.raises(mod.WorkflowValidationError, match="already exists"):
        mod.execute_workflow_request(
            {
                "study_id": "two_stage_study",
                "profile": "spy",
                "mode": "formal_research",
                "data_rights_confirmed": True,
                "publish_results_confirmed": True,
                "study_params_json": json.dumps(
                    {
                        "instrument": "SPY",
                        "protocol": "E3",
                        "seeds": "17",
                        "inference_batch_size": 64,
                        "m2_learning_rate": 0.0003,
                        "m2_weight_decay": 0.01,
                        "bootstrap_resamples": 5000,
                    }
                ),
            },
            repo_root=tmp_path,
            execution_id=execution_id,
            env={},
            runner=should_not_run,
        )
    assert called is False


def test_two_stage_study_execute_workflow_request_end_to_end(tmp_path, monkeypatch):
    import hashlib
    import subprocess

    import scripts.two_stage_study as ts_script
    from tools import research_workflow as rw

    canon_files = (
        "predictions.csv",
        "outcomes.csv",
        "risk_coverage_metrics.csv",
        "causal_selection_metrics.csv",
        "economic_diagnostics.csv",
        "hypotheses.json",
        "fold_diagnostics.csv",
    )
    exec_id = "ts-e2e-rew-check"

    real_run = subprocess.run

    def _fake_fw_subprocess(cmd, *args, **kwargs):
        if "two-stage-study" not in cmd:
            return real_run(cmd, *args, **kwargs)
        assert kwargs.get("check") is False
        out_idx = cmd.index("--output") + 1
        out_dir = Path(cmd[out_idx])
        out_dir.mkdir(parents=True, exist_ok=True)
        for f in canon_files:
            if f.endswith(".json"):
                (out_dir / f).write_text("{}\n", encoding="utf-8")
            else:
                (out_dir / f).write_text("col\nval\n", encoding="utf-8")
        ch = {
            f: hashlib.sha256((out_dir / f).read_bytes()).hexdigest()
            for f in canon_files
        }
        (out_dir / "canonical_hashes.json").write_text(json.dumps(ch), encoding="utf-8")
        (out_dir / "run.json").write_text(
            json.dumps(
                {
                    "execution_id": exec_id,
                    "instrument": "SPY",
                    "protocol": "E2",
                    "point_in_time": "unverified",
                    "pretraining_contamination": "unverified",
                    "execution_metadata": {"inference_batch_size": 64},
                }
            ),
            encoding="utf-8",
        )
        all_files = (*canon_files, "canonical_hashes.json", "run.json")
        cs = {
            f: hashlib.sha256((out_dir / f).read_bytes()).hexdigest() for f in all_files
        }
        (out_dir / "checksums.json").write_text(json.dumps(cs), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, returncode=0)

    monkeypatch.setattr(ts_script.subprocess, "run", _fake_fw_subprocess)

    def _invoke_real_script(cmd, cwd, env, check):
        assert check is True
        mod_idx = cmd.index("-m") + 1
        assert cmd[mod_idx] == "scripts.two_stage_study"
        rc = ts_script.main(cmd[mod_idx + 1 :])
        if rc != 0:
            raise subprocess.CalledProcessError(rc, cmd)
        return subprocess.CompletedProcess(cmd, returncode=0)

    step_summary = tmp_path / "summary.md"
    gh_output = tmp_path / "gh_output.txt"
    payload = rw.execute_workflow_request(
        {
            "study_id": "two_stage_study",
            "profile": "spy",
            "mode": "exploratory_union",
            "data_rights_confirmed": "true",
            "publish_results_confirmed": "true",
            "study_params_json": json.dumps(
                {
                    "mode": "exploratory_union",
                    "data_rights_confirmed": True,
                    "publish_results_confirmed": True,
                    "instrument": "SPY",
                    "protocol": "E2",
                    "seeds": "17",
                    "inference_batch_size": "64",
                    "m2_learning_rate": "0.0003",
                    "m2_weight_decay": "0.01",
                    "execution_id": exec_id,
                    "bootstrap_resamples": "100",
                }
            ),
        },
        repo_root=tmp_path,
        execution_id=exec_id,
        step_summary_path=step_summary,
        github_output_path=gh_output,
        env={
            "GITHUB_ACTIONS": "true",
            "GITHUB_RUN_ID": "61006",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_REPOSITORY": "ochowei/quant-framework-1",
            "GITHUB_SHA": "d0bb357a1967f69f12cee3bc4c165fc8237feeae",
        },
        runner=_invoke_real_script,
    )

    assert payload["executed"] is True
    assert payload["execution_id"] == exec_id
    assert payload["repository_commit"] == "d0bb357a1967f69f12cee3bc4c165fc8237feeae"
    assert payload["row_count"] == 1
    assert payload["total_output_files"] == 11

    out_dir = tmp_path / payload["output_dir"]
    script_run = json.loads((out_dir / "script_run.json").read_text(encoding="utf-8"))
    assert script_run["asset"] == "two_stage_study"
    assert script_run["execution_id"] == exec_id
    assert script_run["instrument"] == "SPY"
    assert script_run["protocol"] == "E2"
    assert script_run["returncode"] == 0
    assert script_run["status"] == "ok"

    manifest = json.loads(
        (out_dir / "workflow_manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["execution_id"] == exec_id
    assert manifest["repository_commit"] == "d0bb357a1967f69f12cee3bc4c165fc8237feeae"
    assert manifest["inputs"]["study_params"]["inference_batch_size"] == 64

    summary = step_summary.read_text(encoding="utf-8")
    assert exec_id in summary
    assert "d0bb357a1967f69f12cee3bc4c165fc8237feeae" in summary
    assert "64" in summary
