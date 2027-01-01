from __future__ import annotations

import csv
import importlib
import json
import subprocess
from datetime import date
from pathlib import Path

import pytest
from pytest_bdd import given, scenarios, then, when

ROOT = Path(__file__).resolve().parents[2]
scenarios("../../features/scripts/core-rotation-paper-simulation.feature")


@given("a complete synthetic U85 market window with drawdown events")
def synthetic_market():
    return True


@when(
    "the rolling paper simulator processes that fixture", target_fixture="paper_output"
)
def simulate_fixture(tmp_path):
    mod = importlib.import_module("scripts.core_rotation_paper_simulation")
    assert mod.WEIGHTS == {"S2": 0.20, "S3": 0.15, "S4": 0.25}
    path = tmp_path / "paper"
    proc = subprocess.run(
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
            "tests.scripts.paper_simulation_fixture",
            str(path),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return path


@then(
    "the fixed three strategies report recent fills and open positions without publishing raw bars"
)
def assert_fixture(paper_output):
    data = json.loads((paper_output / "run.json").read_text())
    assert data["member_count"] == 87
    assert data["strategies"] == {"S2": 0.20, "S3": 0.15, "S4": 0.25}
    assert data["classification"] == "rolling_historical_paper_simulation"
    rows = list(csv.DictReader((paper_output / "recent_trades.csv").open()))
    assert {r["strategy"] for r in rows} == {"S2", "S3", "S4"}
    assert all(r["execution_date"] >= data["report_start"] for r in rows)
    assert any(r["instrument"] == "VOO" for r in rows)
    assert any(r["instrument"] != "VOO" for r in rows)
    assert (paper_output / "open_positions.csv").is_file()
    assert not any(p.name.endswith("prices.csv") for p in paper_output.iterdir())
    from dataclasses import replace

    from tools import research_workflow as rew

    raw = {
        "study_id": "core_rotation_paper",
        "profile": "u85",
        "mode": "exploration",
        "fixed_period": True,
        "monthly_contribution": 0,
        "buy_fee_bps": 5,
        "sell_fee_bps": 5,
        "slippage_bps": 5,
        "sell_tax_bps": 0,
        "data_rights_confirmed": True,
        "publish_results_confirmed": True,
    }
    req = rew.validate_request(raw, repo_root=ROOT, execution_id=data["execution_id"])
    req = replace(
        req,
        research_start=date.fromisoformat(data["request_start"]),
        research_end=date(2026, 12, 7),
        study_params={"as_of": data["as_of"]},
    )
    verified = rew.verify_study_outputs(req, paper_output)
    assert verified["row_count"] == 3
    summary = rew.render_study_summary(
        req, paper_output, verified, repo_commit="fixture"
    )
    assert "Recent simulated fills" in summary and "MSFT" in summary
    manifest_path = rew.write_workflow_manifest(
        req, paper_output, verified, command=["fixture"], repo_root=ROOT, env={}
    )
    manifest = json.loads(manifest_path.read_text())
    assert (
        manifest["snapshots"] == [] and len(manifest["rolling_inputs"]["members"]) == 87
    )
    assert manifest["classification"] == "exploration"
    manifest_path.unlink()
    report = paper_output / "recent_trades.csv"
    report.write_text(report.read_text() + "corruption\n")
    with pytest.raises(rew.OutputIntegrityError, match="checksum mismatch"):
        rew.verify_study_outputs(req, paper_output)
    zero = paper_output.parent / "paper-zero"
    zero_run = json.loads((zero / "run.json").read_text())
    zero_req = replace(req, execution_id=zero_run["execution_id"])
    zero_verification = rew.verify_study_outputs(zero_req, zero)
    assert "No simulated fills" in rew.render_study_summary(
        zero_req, zero, zero_verification
    )


@given("a rolling paper workflow request", target_fixture="paper_request")
def request():
    return {
        "study_id": "core_rotation_paper",
        "profile": "u85",
        "mode": "dry_run",
        "fixed_period": True,
        "monthly_contribution": 0,
        "buy_fee_bps": 5,
        "sell_fee_bps": 5,
        "slippage_bps": 5,
        "sell_tax_bps": 0,
    }


@when(
    "its dry-run and restricted execution modes are validated",
    target_fixture="validated_paper",
)
def validate(paper_request):
    from tools import research_workflow as rew

    req = rew.validate_request(paper_request, repo_root=ROOT, execution_id="test-paper")
    command, output = rew.build_script_command(req, repo_root=ROOT)
    return rew, req, command, output, paper_request


@then("dry run is safe and unauthorized or formal execution is rejected")
def assert_dispatch(validated_paper):
    rew, req, cmd, output, raw = validated_paper
    assert req.mode == "dry_run"
    assert "--dry-run" in cmd
    assert "scripts.core_rotation_paper_simulation" in cmd
    assert not output.exists()
    for invalid in (
        {**raw, "mode": "exploration"},
        {
            **raw,
            "mode": "formal_research",
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        {
            **raw,
            "mode": "exploration",
            "data_rights_confirmed": True,
            "publish_results_confirmed": False,
        },
        {**raw, "buy_fee_bps": 0},
    ):
        with pytest.raises(rew.WorkflowValidationError):
            rew.validate_request(invalid, repo_root=ROOT, execution_id="test-invalid")


@pytest.mark.requirement("CSRPS-001")
def test_fixed_mapping_and_calendar():
    mod = importlib.import_module("scripts.core_rotation_paper_simulation")
    assert mod.subtract_months(date(2026, 8, 31), 6) == date(2026, 2, 28)
    assert mod.subtract_months(date(2027, 1, 1), 3) == date(2026, 10, 1)
    symbols = mod.member_mapping()
    assert len(symbols) == len(set(symbols.values())) == 87
    assert symbols["BRK.B"] == "BRK-B"
    assert symbols["CTL"] == "LUMN"
    assert symbols["PCLN"] == "BKNG"


@pytest.mark.requirement("CSRPS-002")
def test_workflow_caller():
    import yaml

    workflow = yaml.load(
        (ROOT / ".github/workflows/core-rotation-paper-study.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    assert set(workflow["on"]) == {"workflow_dispatch"}
    assert (
        workflow["jobs"]["study"]["uses"]
        == "./.github/workflows/reusable-research-study.yml"
    )
    assert workflow["permissions"] == {"contents": "read"}
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["mode"]["default"] == "dry_run"
    assert set(inputs["mode"]["options"]) == {"dry_run", "exploration"}
    assert (
        inputs["data_rights_confirmed"]["default"]
        == inputs["publish_results_confirmed"]["default"]
        == "false"
    )


@then("the report contains independent strategy sections and reconciled final holdings")
def assert_final_holdings(paper_output):
    import hashlib
    import re
    from dataclasses import replace

    from tools import research_workflow as rew

    run = json.loads((paper_output / "run.json").read_text())
    req = rew.validate_request(
        {
            "study_id": "core_rotation_paper",
            "profile": "u85",
            "mode": "exploration",
            "fixed_period": True,
            "monthly_contribution": 0,
            "buy_fee_bps": 5,
            "sell_fee_bps": 5,
            "slippage_bps": 5,
            "sell_tax_bps": 0,
            "data_rights_confirmed": True,
            "publish_results_confirmed": True,
        },
        repo_root=ROOT,
        execution_id=run["execution_id"],
    )
    req = replace(
        req,
        research_start=date.fromisoformat(run["request_start"]),
        research_end=date(2026, 12, 7),
        study_params={"as_of": run["as_of"]},
    )
    holdings_path = paper_output / "final_holdings.csv"
    assert holdings_path.is_file(), "Complete final holdings report is missing"
    holdings = list(csv.DictReader(holdings_path.open()))
    metrics = {
        row["strategy"]: row
        for row in csv.DictReader((paper_output / "metrics.csv").open())
    }
    verified = rew.verify_study_outputs(req, paper_output)
    assert "final_holdings.csv" in verified["output_files"]
    summary = rew.render_study_summary(req, paper_output, verified)
    sections = re.split(r"(?m)^### (S[234]) — .*\n", summary)
    assert sections[1::2] == ["S2", "S3", "S4"]
    for strategy, section in zip(sections[1::2], sections[2::2], strict=True):
        rows = [row for row in holdings if row["strategy"] == strategy]
        assert {row["instrument"] for row in rows} == {"VOO", "MSFT", "CASH"}
        assert {row["valuation_date"] for row in rows} == {run["last_session"]}
        assert sum(float(row["market_value"]) for row in rows) == pytest.approx(
            float(metrics[strategy]["final_equity"])
        )
        assert sum(float(row["actual_weight"]) for row in rows) == pytest.approx(1)
        cash = next(row for row in rows if row["instrument"] == "CASH")
        assert cash["quantity"] == cash["market_price"] == ""
        assert "Recent simulated fills" in section and "Final holdings" in section
        assert "| VOO |" in section and "| MSFT |" in section and "| CASH |" in section
        assert all(
            f"| {other} |" not in section for other in {"S2", "S3", "S4"} - {strategy}
        )

    zero = paper_output.parent / "paper-zero"
    zero_req = replace(req, execution_id="zero-fixture")
    zero_verification = rew.verify_study_outputs(zero_req, zero)
    zero_summary = rew.render_study_summary(zero_req, zero, zero_verification)
    zero_positions = list(csv.DictReader((zero / "final_holdings.csv").open()))
    assert len(zero_positions) == 6
    assert {row["instrument"] for row in zero_positions} == {"VOO", "CASH"}
    assert zero_summary.count("No simulated fills") == 3
    assert zero_summary.count("Final holdings") == 3

    # A modified but re-hashed position must still fail economic reconciliation.
    holdings[0]["market_value"] = str(float(holdings[0]["market_value"]) + 100)
    with holdings_path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(holdings[0]))
        writer.writeheader()
        writer.writerows(holdings)
    checks_path = paper_output / "checksums.json"
    checks = json.loads(checks_path.read_text())
    checks["final_holdings.csv"] = hashlib.sha256(
        holdings_path.read_bytes()
    ).hexdigest()
    checks_path.write_text(json.dumps(checks))
    with pytest.raises(rew.OutputIntegrityError, match="holding"):
        rew.verify_study_outputs(req, paper_output)
