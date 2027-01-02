"""Traceable network-free verification for the opt-in V2 rolling caller."""

import csv
import hashlib
import json
import subprocess
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
import yaml
from pytest_bdd import given, scenarios, then, when

from tools import research_workflow as rew

ROOT = Path(__file__).resolve().parents[2]
scenarios("../../features/scripts/core-rotation-paper-v2.feature")
WEIGHTS = {"S2-V2": 0.20, "S3-V2": 0.15, "S4-V2": 0.25}
RAW = {
    "study_id": "core_rotation_paper_v2",
    "profile": "u85",
    "mode": "dry_run",
    "fixed_period": True,
    "initial_capital": 100000,
    "monthly_contribution": 0,
    "buy_fee_bps": 5,
    "sell_fee_bps": 5,
    "slippage_bps": 5,
    "sell_tax_bps": 0,
    "dividend_mode": "none",
}
RIGHTS = {
    "mode": "exploration",
    "data_rights_confirmed": True,
    "publish_results_confirmed": True,
}


@given(
    "a complete synthetic V2 market window containing relative drawdowns, gaps and dividends"
)
def market():
    return True


@when("the V2 paper simulator replays the window", target_fixture="v2_output")
def replay(tmp_path):
    out = tmp_path / "v2"
    r = subprocess.run(
        [
            "uv",
            "run",
            "--locked",
            "--project",
            "frameworks/selective-prediction",
            "--extra",
            "paper-simulation",
            "python",
            "-m",
            "tests.scripts.paper_v2_fixture",
            str(out),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return out


@then(
    "its locked relative signals, absolute ranking, next-open fills and price-only ledger match the expected outcomes"
)
def check_fills(v2_output):
    run = json.loads((v2_output / "run.json").read_text())
    assert run["strategies"] == WEIGHTS
    assert run["parameters"]["strategy_version"] == "v2"
    assert run["parameters"]["dividend_timing"] == "none"
    assert run["parameters"]["ranking"] == "absolute_drawdown_desc_ticker_asc"
    assert run["parameters"]["drawdown_price"] == "stock_voo_ratio_running_ath"
    assert run["parameters"]["exit_timing"] == "close_signal_next_open"


def request(out, study_id="core_rotation_paper_v2"):
    run = json.loads((out / "run.json").read_text())
    raw = {**RAW, **RIGHTS, "study_id": study_id}
    if study_id == "core_rotation_paper":
        raw["dividend_mode"] = "cash"
    req = rew.validate_request(raw, repo_root=ROOT, execution_id=run["execution_id"])
    return replace(
        req,
        research_start=date.fromisoformat(run["request_start"]),
        research_end=date(2026, 12, 7),
        study_params={"as_of": run["as_of"]},
    )


@then(
    "the verified V2 report contains three strategy sections, recent fills, final holdings and price-only VOO comparisons without raw bars"
)
def check_report(v2_output):
    req = request(v2_output)
    verification = rew.verify_study_outputs(req, v2_output)
    assert set(verification["subruns"]) == set(WEIGHTS)
    summary = rew.render_study_summary(req, v2_output, verification)
    assert all(f"### {k} —" in summary for k in WEIGHTS)
    assert (
        "price-only" in summary.lower()
        and "Final holdings" in summary
        and "Recent simulated fills" in summary
    )
    with pytest.raises(rew.OutputIntegrityError):
        rew.verify_study_outputs(request(v2_output, "core_rotation_paper"), v2_output)
    zero = v2_output.parent / "v2-zero"
    zr = request(zero)
    check = rew.verify_study_outputs(zr, zero)
    assert "No simulated fills" in rew.render_study_summary(zr, zero, check)
    rows = list(csv.DictReader((zero / "portfolio_comparison.csv").open()))
    assert len(rows) == 3 and all(
        abs(float(r["equity_difference"])) < 1e-7 for r in rows
    )
    # Rehash a semantically incorrect V2 dividend factor: integrity alone cannot pass.
    file = v2_output / "recent_trade_relative.csv"
    rows = list(csv.DictReader(file.open()))
    rows[0]["voo_dividend_factor"] = "1.01"
    with file.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)
    checks = v2_output / "checksums.json"
    data = json.loads(checks.read_text())
    data[file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    checks.write_text(json.dumps(data))
    with pytest.raises(rew.OutputIntegrityError):
        rew.verify_study_outputs(req, v2_output)


@pytest.mark.requirement("CSRPS-006", "CSRPS-007")
def test_v2_dispatch_and_v1_isolation():
    req = rew.validate_request(RAW, repo_root=ROOT, execution_id="v2-check")
    cmd, out = rew.build_script_command(req, repo_root=ROOT)
    assert cmd[cmd.index("--strategy-version") + 1] == "v2"
    assert (
        "--dry-run" in cmd
        and out.parts[-2] == "core_rotation_paper_v2"
        and not out.exists()
    )
    legacy = rew.validate_request(
        {**RAW, "study_id": "core_rotation_paper", "dividend_mode": "cash"},
        repo_root=ROOT,
        execution_id="legacy-check",
    )
    legacy_cmd, old = rew.build_script_command(legacy, repo_root=ROOT)
    assert (
        "--strategy-version" not in legacy_cmd
        and old.parts[-2] == "core_rotation_paper"
    )
    for bad in (
        {**RAW, "mode": "exploration"},
        {**RAW, **RIGHTS, "publish_results_confirmed": False},
        {**RAW, **RIGHTS, "data_rights_confirmed": False},
        {**RAW, **RIGHTS, "mode": "formal_research"},
        {**RAW, "dividend_mode": "cash"},
        {**RAW, "buy_fee_bps": 0},
    ):
        with pytest.raises(rew.WorkflowValidationError):
            rew.validate_request(bad, repo_root=ROOT, execution_id="bad")
    caller = yaml.load(
        (ROOT / ".github/workflows/core-rotation-paper-v2-study.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    assert set(caller["on"]) == {"workflow_dispatch"}
    assert caller["permissions"] == {"contents": "read"}
    assert (
        caller["jobs"]["study"]["uses"]
        == "./.github/workflows/reusable-research-study.yml"
    )
    opts = caller["on"]["workflow_dispatch"]["inputs"]
    assert (
        opts["mode"]["default"] == "dry_run"
        and opts["data_rights_confirmed"]["default"]
        == opts["publish_results_confirmed"]["default"]
        == "false"
    )
    assert caller["jobs"]["study"]["with"]["study_id"] == "core_rotation_paper_v2"
