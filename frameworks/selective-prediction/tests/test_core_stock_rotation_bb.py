"""SP-079/SP-080: causal Bollinger retrigger policies and the fixed study."""

from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when
from selective_prediction.contracts import ContractValidationError
from selective_prediction.core_rotation import (
    CoreRotationConfig,
    CoreStockRotationStrategy,
    DailyBar,
)

scenarios("../features/core-stock-rotation-bb.feature")

REPO = Path(__file__).resolve().parents[3]
POLICIES = ("legacy_once", "dd_once_window10", "dd_bb_retrigger_window10")


def _days(n: int) -> list[date]:
    cur = date(2024, 1, 2)
    result = []
    while len(result) < n:
        if cur.weekday() < 5:
            result.append(cur)
        cur += timedelta(days=1)
    return result


def _bar(d: date, c: float) -> DailyBar:
    return DailyBar(d, c, c, c, c, c)


def _fixture() -> tuple:
    days = _days(46)
    vals = (
        [100 + i % 2 for i in range(20)]
        + [80, 80, 95, 60]
        + [85, 86, 85, 86, 85, 86, 58]
        + [86] * 15
    )
    voo = {d: _bar(d, 100) for d in days}
    spy = dict(voo)
    stock = {d: _bar(d, c) for d, c in zip(days, vals, strict=True)}
    return days, voo, spy, {"AAA": stock}


def _run(ctx: tuple, policy: str, **kwargs):
    days, voo, spy, stocks = ctx
    cfg = CoreRotationConfig(
        drawdown_threshold=0.15, close_signal_policy=policy, **kwargs
    )
    return CoreStockRotationStrategy(cfg).run(
        calendar=tuple(days), core_bars=voo, benchmark_bars=spy, stock_bars=stocks
    )


def _events(batch):
    return [
        e for s in batch.snapshots for e in s.diagnostics.get("close_signal_events", [])
    ]


def _execution(batch):
    return [
        e
        for s in batch.snapshots
        for e in s.diagnostics.get("close_signal_execution_outcomes", [])
    ]


def _buys(batch):
    return [t for t in batch.trades if t.instrument != "VOO" and t.side == "buy"]


@given(
    "a causal drawdown and repeated lower-band crossing fixture",
    target_fixture="bb_ctx",
)
def given_bb_ctx():
    return {"fixture": _fixture()}


@when("legacy and the two fixed-window close-signal policies execute")
def when_bb_runs(bb_ctx):
    bb_ctx["results"] = {p: _run(bb_ctx["fixture"], p) for p in POLICIES}


@then(
    "only the retrigger policy accepts later qualifying BB-A events outside the fixed window"
)
def then_bb_acceptance(bb_ctx):
    days = bb_ctx["fixture"][0]
    a, b = (bb_ctx["results"][p] for p in POLICIES[1:])
    assert [t.decision_date for t in _buys(a)] == [days[20]]
    assert [t.decision_date for t in _buys(b)] == [days[20], days[30]]
    events = _events(b)
    assert [(e["signal_date"], e["event_kind"], e["disposition"]) for e in events] == [
        (days[20].isoformat(), "DD", "selected"),
        (days[23].isoformat(), "R", "lockout"),
        (days[30].isoformat(), "R", "selected"),
    ]


@then(
    "the selected events execute at the next open with separate decision and execution evidence"
)
def then_bb_execution(bb_ctx):
    days = bb_ctx["fixture"][0]
    b = bb_ctx["results"][POLICIES[2]]
    assert [t.execution_date for t in _buys(b)] == [days[21], days[31]]
    assert [t.reason for t in _buys(b)] == [
        "drawdown_signal_entry",
        "bb_retrigger_entry",
    ]
    assert [e["status"] for e in _execution(b)] == ["filled", "filled"]
    assert all(s.cash >= -1e-9 and s.gross_exposure <= 1 + 1e-6 for s in b.snapshots)


@pytest.mark.requirement("SP-079")
def test_bb_policy_causal_and_legacy_defaults():
    ctx = _fixture()
    b = _run(ctx, POLICIES[2])
    days, voo, spy, stocks = ctx
    altered = {"AAA": dict(stocks["AAA"])}
    altered["AAA"][days[31]] = _bar(days[31], 110)
    a = _run((days, voo, spy, altered), POLICIES[2])
    assert [e for e in _events(b) if e["signal_date"] <= days[30].isoformat()] == [
        e for e in _events(a) if e["signal_date"] <= days[30].isoformat()
    ]
    cfg = CoreRotationConfig(drawdown_threshold=0.15)
    original = CoreStockRotationStrategy(cfg).run(
        calendar=tuple(days), core_bars=voo, benchmark_bars=spy, stock_bars=stocks
    )
    assert original == _run(ctx, POLICIES[0])
    assert not _events(original)
    for policy in ("invalid",):
        with pytest.raises(ContractValidationError):
            CoreRotationConfig(drawdown_threshold=0.15, close_signal_policy=policy)
    with pytest.raises(ContractValidationError):
        CoreRotationConfig(
            drawdown_threshold=0.15,
            close_signal_policy=POLICIES[2],
            rs_timing="prior_close",
        )


@pytest.mark.requirement("SP-079")
def test_bb_missing_bar_and_same_ath_fixed_gate():
    days, voo, spy, stocks = _fixture()
    # Missing one of the 20 causal bars or an invalid band cannot generate a retrigger.
    del stocks["AAA"][days[28]]
    b = _run((days, voo, spy, stocks), POLICIES[2])
    assert not any(
        e["event_kind"] == "R" and e["signal_date"] == days[30].isoformat()
        for e in _events(b)
    )
    # A strictly higher ATH in the existing lockout does not reset lockout.
    days, voo, spy, stocks = _fixture()
    stocks["AAA"][days[25]] = _bar(days[25], 110)
    stocks["AAA"][days[26]] = _bar(days[26], 80)
    b = _run((days, voo, spy, stocks), POLICIES[2])
    e = next(e for e in _events(b) if e["signal_date"] == days[26].isoformat())
    assert e["event_kind"] == "DD" and e["disposition"] == "lockout"


@pytest.mark.requirement("SP-079")
def test_bb_unselected_signals_consume_window_and_stop_exit():
    days, voo, spy, stocks = _fixture()
    # Entry-day Low deliberately touches the fixed SL without changing Close-derived events.
    stocks["AAA"][days[21]] = DailyBar(days[21], 80, 80, 70, 80, 80)
    stocks["BBB"] = dict(stocks["AAA"])
    b = _run(
        (days, voo, spy, stocks),
        POLICIES[2],
        max_positions=1,
        stop_loss_pct=0.08,
        fee_bps=5.0,
        slippage_bps=5.0,
    )
    e = _events(b)
    first = [x for x in e if x["signal_date"] == days[20].isoformat()]
    assert sorted(x["disposition"] for x in first) == ["selected", "slot_limit"]
    denied = next(x for x in first if x["disposition"] == "slot_limit")
    assert any(
        x["ticker"] == denied["ticker"]
        and x["signal_date"] == days[23].isoformat()
        and x["disposition"] == "lockout"
        for x in e
    )
    assert any(t.reason.startswith("stop_loss") for t in b.trades)
    assert all(
        s.cash >= -1e-9 and s.diagnostics["stock_slot_count"] <= 1 for s in b.snapshots
    )


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "csr_bb_runner_test", REPO / "scripts/core_stock_rotation_study.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_pair(tmp_path):
    mod = _load_runner()
    paths = [tmp_path / "one", tmp_path / "two"]
    for i, p in enumerate(paths):
        mod._run_csr_bb_v01_internal(
            repo_root=REPO,
            output_dir=p,
            execution_id=f"bb-test-{i}",
            start=date(2024, 1, 2),
            end=date(2024, 4, 30),
        )
    return paths


def _assert_outputs(paths):
    rows = list(csv.DictReader((paths[0] / "summary.csv").open()))
    by_id = {r["run_id"]: r for r in rows}
    expected = {f"{m}{q}_{sl}" for m in "AB" for q in (15, 20) for sl in ("N", "S")} | {
        "VOO_BH"
    }
    assert set(by_id) == expected
    for rid in expected:
        for stem in ("trades", "transactions", "daily", "events"):
            assert (paths[0] / f"{stem}_{rid}.csv").exists()
    diag = json.loads((paths[0] / "diagnostics.json").read_text())
    for rid in expected - {"VOO_BH"}:
        d = diag["runs"][rid]
        assert d["raw_events"] == sum(d["event_dispositions"].values())
        assert d["event_dispositions"].get("selected", 0) == sum(
            d["execution_dispositions"].values()
        )
        assert d["actual_entries"] == d["execution_dispositions"].get("filled", 0)
    assert json.loads((paths[0] / "canonical_hashes.json").read_text()) == json.loads(
        (paths[1] / "canonical_hashes.json").read_text()
    )


@given(
    "the verified U20 benchmark and core snapshots for a short integration period",
    target_fixture="bb_study_ctx",
)
def given_bb_study(tmp_path):
    return {"tmp": tmp_path}


@when("the fixed CSR-BB internal study runs under two distinct execution IDs")
def when_study_run(bb_study_ctx):
    bb_study_ctx["paths"] = _run_pair(bb_study_ctx["tmp"])


@then(
    "all eight paired configurations and VOO_BH have reconciled event trade and daily equity outputs"
)
def then_study_outputs(bb_study_ctx):
    _assert_outputs(bb_study_ctx["paths"])


@then("the independent execution canonical hashes are identical")
def then_study_hashes(bb_study_ctx):
    p, q = bb_study_ctx["paths"]
    assert (p / "canonical_hashes.json").read_bytes() == (
        q / "canonical_hashes.json"
    ).read_bytes()


@pytest.mark.requirement("SP-080")
def test_bb_matrix_and_locked_cli(tmp_path):
    mod = _load_runner()
    matrix = mod._build_csr_bb_v01_matrix()
    assert len(matrix) == 8 and len({r["id"] for r in matrix}) == 8
    script = REPO / "scripts/core_stock_rotation_study.py"
    for override in (
        ["--start", "2024-01-02"],
        ["--fee-bps", "0"],
        ["--position-weight", "0.2"],
        ["--universe", "U38"],
        ["--experiments", "E02"],
    ):
        p = subprocess.run(
            [
                sys.executable,
                str(script),
                "--data-rights-confirmed",
                "--study-mode",
                "csr-bb-v01",
                "--output-dir",
                str(tmp_path / "bad"),
                *override,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        assert p.returncode != 0 and "locked" in p.stderr.lower()
        assert not (tmp_path / "bad").exists()
