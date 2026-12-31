"""Tests for Core ETF + Selective Stock Rotation V0.2 study script (SP-076)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.requirement("SP-076")
def test_study_script_matrix_outputs_and_reproduction(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"
    assert script.is_file(), "core_stock_rotation_study.py must exist"

    out_dir_1 = tmp_path / "run_1"
    out_dir_2 = tmp_path / "run_2"
    cmd_base = [
        sys.executable,
        str(script),
        "--repo-root",
        str(repo_root),
        "--data-rights-confirmed",
        "--start",
        "2024-01-02",
        "--end",
        "2024-06-28",
        "--fee-bps",
        "5.0",
        "--slippage-bps",
        "5.0",
    ]
    r1 = subprocess.run(
        [*cmd_base, "--execution-id", "test-repro-1", "--output-dir", str(out_dir_1)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r1.returncode == 0
    r2 = subprocess.run(
        [*cmd_base, "--execution-id", "test-repro-2", "--output-dir", str(out_dir_2)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r2.returncode == 0

    for fname in (
        "summary.csv",
        "annual_returns.csv",
        "stock_breakdown.csv",
        "canonical_hashes.json",
        "run.json",
        "checksums.json",
    ):
        assert (out_dir_1 / fname).is_file(), f"missing {fname}"

    h1 = json.loads((out_dir_1 / "canonical_hashes.json").read_text())
    h2 = json.loads((out_dir_2 / "canonical_hashes.json").read_text())
    assert h1 == h2

    meta = json.loads((out_dir_1 / "run.json").read_text())
    assert meta["execution_id"] == "test-repro-1"
    assert meta["point_in_time"] == "unverified"
    assert "survivorship_bias" in meta["disclosures"]


@pytest.mark.requirement("SP-076")
def test_study_script_configurable_position_sizing(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"

    out_dir_1 = tmp_path / "run_15x3_1"
    out_dir_2 = tmp_path / "run_15x3_2"
    cmd_base = [
        sys.executable,
        str(script),
        "--repo-root",
        str(repo_root),
        "--data-rights-confirmed",
        "--start",
        "2024-01-02",
        "--end",
        "2024-06-28",
        "--fee-bps",
        "5.0",
        "--slippage-bps",
        "5.0",
        "--position-weight",
        "0.15",
        "--max-positions",
        "3",
    ]
    r1 = subprocess.run(
        [*cmd_base, "--execution-id", "test-15x3-1", "--output-dir", str(out_dir_1)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r1.returncode == 0
    r2 = subprocess.run(
        [*cmd_base, "--execution-id", "test-15x3-2", "--output-dir", str(out_dir_2)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert r2.returncode == 0

    meta = json.loads((out_dir_1 / "run.json").read_text())
    assert meta["parameters"]["position_weight"] == pytest.approx(0.15)
    assert meta["parameters"]["max_positions"] == 3

    h1 = json.loads((out_dir_1 / "canonical_hashes.json").read_text())
    h2 = json.loads((out_dir_2 / "canonical_hashes.json").read_text())
    assert h1 == h2

    # Invalid sizing: 0.40 * 3 = 1.20 > 1.0 must fail closed
    bad = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo_root),
            "--data-rights-confirmed",
            "--start",
            "2024-01-02",
            "--end",
            "2024-06-28",
            "--position-weight",
            "0.40",
            "--max-positions",
            "3",
            "--execution-id",
            "test-invalid-sizing",
            "--output-dir",
            str(tmp_path / "run_bad"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0


def _load_runner_module() -> object:
    import importlib.util

    script = (
        Path(__file__).resolve().parent.parent
        / "scripts"
        / "core_stock_rotation_study.py"
    )
    spec = importlib.util.spec_from_file_location("core_stock_rotation_study", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy_minimal_dataset(
    dst_root: Path, repo_root: Path, *, include_expansion: bool = False
) -> Path:
    import shutil

    snaps = [
        "user-supplied-voo-20261208",
        "yahoo-finance-20261208",
        "yahoo-finance-us-equities-20261224",
    ]
    if include_expansion:
        snaps.append("yahoo-finance-u100-expansion-partial-20261231")

    src_ds = repo_root / "datasets" / "market-data-daily"
    dst_ds = dst_root / "datasets" / "market-data-daily"
    for snap in snaps:
        (dst_ds / "snapshots").mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            src_ds / "snapshots" / f"{snap}.yaml",
            dst_ds / "snapshots" / f"{snap}.yaml",
        )
        shutil.copytree(
            src_ds / "files" / snap,
            dst_ds / "files" / snap,
        )
    return dst_ds


@pytest.mark.requirement("SP-076")
def test_legacy_default_u20_canonical_hashes_and_diagnostics(tmp_path: Path) -> None:
    import csv

    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"
    out_dir = tmp_path / "legacy_u20"
    res = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo_root),
            "--data-rights-confirmed",
            "--start",
            "2024-01-02",
            "--end",
            "2024-06-28",
            "--fee-bps",
            "5.0",
            "--slippage-bps",
            "5.0",
            "--execution-id",
            "test-legacy-u20",
            "--output-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert res.returncode == 0

    expected_legacy_hashes = {
        "annual_returns.csv": "c6ee2a34618aa6878cfd9b9f996cdd5afd8bcff6dc3bee6abdfe55f01e3b780c",
        "stock_breakdown.csv": "db8a3585ff9e04fa80bdcae79d5de1abfcf8f9eb16dbc337c3d4979f5b9d850c",
        "summary.csv": "750f0518f2ff5a596883909ea1912878bb8f246f001be8b7bd3364e5258b4075",
        "trades_E01.csv": "971ee027202451395e4e0c6bb83039680eb325be46b0929763825bc38683f9f1",
        "trades_E02.csv": "36bfb498dd8080b78ab54240a332a40d236da11cc198ca2067d9afa6d0243611",
        "trades_E03.csv": "f7ebf092f7cb73caf7d6138638cf2d3e676a977abed96d70c9d64288d2f3e99c",
        "trades_E04.csv": "ec377715b617d1911bffa501aa5a319716a363b83e48c19a938f5ce63ecee33f",
        "trades_E05.csv": "d2afc4242995bbf95172913301863df4b70d6ce388f76175ca57232cc3679f57",
    }
    hashes = json.loads((out_dir / "canonical_hashes.json").read_text())
    assert hashes == expected_legacy_hashes

    meta = json.loads((out_dir / "run.json").read_text())
    assert meta["parameters"]["universe"] == "U20"
    assert meta["parameters"]["experiments"] == ["E01", "E02", "E03", "E04", "E05"]
    assert meta["snapshots"]["universe"]["id"] == "U20"
    assert meta["snapshots"]["universe"]["member_count"] == 20
    assert meta["snapshots"]["universe"]["is_partial"] is False
    assert meta["snapshots"]["universe"]["reference_full_universe"] == "U20"
    assert "yahoo-finance-us-equities-20261224" in meta["snapshots"]["stock_manifests"]
    assert len(meta["snapshots"]["stock_sources"]) == 20

    diag_path = out_dir / "diagnostics.json"
    assert diag_path.is_file(), "diagnostics.json must exist"
    checksums = json.loads((out_dir / "checksums.json").read_text())
    assert "diagnostics.json" in checksums
    assert "diagnostics.json" not in hashes

    diag = json.loads(diag_path.read_text())
    assert diag["counterfactual_stock_excess_vs_voo"] == (
        "not_derivable_from_existing_batch_records"
    )
    assert set(diag["experiments"].keys()) == {"E01", "E02", "E03", "E04", "E05"}
    with (out_dir / "summary.csv").open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        required_summary_cols = {
            "round_trip_trades",
            "win_rate",
            "avg_holding_days",
            "avg_trade_return",
            "total_transaction_cost",
            "turnover",
            "slot_utilization",
            "avg_stock_exposure",
            "max_stock_exposure",
            "active_days",
            "active_window_excess_twr",
            "excess_ann_twr_pp",
        }
        assert reader.fieldnames is not None
        assert required_summary_cols.issubset(set(reader.fieldnames))
        summary_by_exp = {row["experiment"]: row for row in reader}
    for eid in ("E01", "E02", "E03", "E04", "E05"):
        ed = diag["experiments"][eid]
        assert ed["round_trip_trades"] == int(summary_by_exp[eid]["round_trip_trades"])
        assert ed["actual_entries"] >= ed["round_trip_trades"]
        assert (
            ed["actual_entries"] - ed["round_trip_trades"]
            == (ed["unclosed_entries_at_end"])
        )
        assert ed["annualized_entries"] is not None
        assert "total_candidates" in ed
        assert "total_selected" in ed
        assert "discarded_slot_limit" in ed
        assert "slot_limited_days" in ed
        assert len(ed["per_stock"]) == 20
        assert (
            sum(v["actual_entries"] for v in ed["per_stock"].values())
            == ed["actual_entries"]
        )
        assert (
            sum(v["round_trip_trades"] for v in ed["per_stock"].values())
            == ed["round_trip_trades"]
        )
        assert (
            sum(v["unclosed_entries_at_end"] for v in ed["per_stock"].values())
            == ed["unclosed_entries_at_end"]
        )

    # E01 in 2024-01-02..2024-06-28 genuinely holds 3 unclosed positions at period end
    e01_diag = diag["experiments"]["E01"]
    assert e01_diag["actual_entries"] == 20
    assert e01_diag["round_trip_trades"] == 17
    assert e01_diag["unclosed_entries_at_end"] == 3
    for sym in ("AVGO", "MU", "QCOM"):
        assert e01_diag["per_stock"][sym]["unclosed_entries_at_end"] == 1


@pytest.mark.requirement("SP-076")
def test_universe_sizes_nested_and_cross_snapshot_provenance(tmp_path: Path) -> None:
    import csv

    mod = _load_runner_module()
    assert hasattr(mod, "UNIVERSE_MEMBERS"), (
        "single authoritative UNIVERSE_MEMBERS required"
    )
    universes = mod.UNIVERSE_MEMBERS
    assert set(universes.keys()) == {"U20", "U38", "U56", "U85"}
    assert len(universes["U20"]) == 20
    assert len(universes["U38"]) == 38
    assert len(universes["U56"]) == 56
    assert len(universes["U85"]) == 85
    for uid, members in universes.items():
        tickers = [m[0] for m in members]
        assert len(tickers) == len(set(tickers)), f"duplicate member in {uid}"
    assert set(universes["U20"]).issubset(set(universes["U38"]))
    assert set(universes["U38"]).issubset(set(universes["U56"]))
    assert set(universes["U56"]).issubset(set(universes["U85"]))

    u85_map = {sym: snap for sym, snap in universes["U85"]}
    assert u85_map["BRK.B"] == "yahoo-finance-u100-expansion-partial-20261231"
    assert u85_map["CTL"] == "yahoo-finance-u100-expansion-partial-20261231"
    assert u85_map["PCLN"] == "yahoo-finance-u100-expansion-partial-20261231"

    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"

    def _run(uid: str, exps: str, run_id: str, out_dir: Path) -> None:
        subprocess.run(
            [
                sys.executable,
                str(script),
                "--repo-root",
                str(repo_root),
                "--data-rights-confirmed",
                "--universe",
                uid,
                "--experiments",
                exps,
                "--start",
                "2024-01-02",
                "--end",
                "2024-03-28",
                "--execution-id",
                run_id,
                "--output-dir",
                str(out_dir),
            ],
            capture_output=True,
            text=True,
            check=True,
        )

    out_u20 = tmp_path / "u20_sub"
    out_u38_a = tmp_path / "u38_a"
    out_u38_b = tmp_path / "u38_b"
    out_u56 = tmp_path / "u56_sub"
    out_u85 = tmp_path / "u85_sub"
    _run("U20", "E01,E02,E03", "u20-sub-1", out_u20)
    _run("U38", "E01,E02,E03", "u38-sub-1", out_u38_a)
    _run("U38", "E01,E02,E03", "u38-sub-2", out_u38_b)
    _run("U56", "E01", "u56-sub-1", out_u56)
    _run("U85", "E01", "u85-sub-1", out_u85)

    assert (out_u38_a / "trades_E01.csv").is_file()
    assert (out_u38_a / "trades_E02.csv").is_file()
    assert (out_u38_a / "trades_E03.csv").is_file()
    assert not (out_u38_a / "trades_E04.csv").exists()
    assert not (out_u38_a / "trades_E05.csv").exists()

    with (out_u38_a / "summary.csv").open(newline="", encoding="utf-8") as fh:
        u38_summary = list(csv.DictReader(fh))
    with (out_u20 / "summary.csv").open(newline="", encoding="utf-8") as fh:
        u20_summary = list(csv.DictReader(fh))
    assert [r["experiment"] for r in u38_summary] == ["VOO_BH", "E01", "E02", "E03"]
    assert u38_summary[0] == u20_summary[0]

    with (out_u38_a / "annual_returns.csv").open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames is not None
        assert "E04" not in reader.fieldnames
        assert "E05" not in reader.fieldnames
        assert "E01" in reader.fieldnames
        assert "E02" in reader.fieldnames
        assert "E03" in reader.fieldnames

    with (out_u38_a / "stock_breakdown.csv").open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 38 * 3
    assert any(r["instrument"] == "BRK.B" for r in rows)

    meta38 = json.loads((out_u38_a / "run.json").read_text())
    assert meta38["parameters"]["universe"] == "U38"
    assert meta38["parameters"]["experiments"] == ["E01", "E02", "E03"]
    assert meta38["snapshots"]["universe"]["is_partial"] is True
    assert meta38["snapshots"]["universe"]["reference_full_universe"] == "U40"
    assert meta38["snapshots"]["universe"]["member_count"] == 38
    assert set(meta38["snapshots"]["stock_manifests"].keys()) == {
        "yahoo-finance-us-equities-20261224",
        "yahoo-finance-u100-expansion-partial-20261231",
    }
    assert (
        meta38["snapshots"]["stock_sources"]["BRK.B"]["snapshot_id"]
        == "yahoo-finance-u100-expansion-partial-20261231"
    )
    assert "partial_universe" in meta38["disclosures"]
    assert "data_availability_bias" in meta38["disclosures"]

    h1 = json.loads((out_u38_a / "canonical_hashes.json").read_text())
    h2 = json.loads((out_u38_b / "canonical_hashes.json").read_text())
    assert h1 == h2

    meta56 = json.loads((out_u56 / "run.json").read_text())
    assert meta56["snapshots"]["universe"]["member_count"] == 56
    assert meta56["snapshots"]["universe"]["reference_full_universe"] == "U60"
    meta85 = json.loads((out_u85 / "run.json").read_text())
    assert meta85["snapshots"]["universe"]["member_count"] == 85
    assert meta85["snapshots"]["universe"]["reference_full_universe"] == "U100"
    assert "PCLN" in meta85["snapshots"]["stock_sources"]
    assert "CTL" in meta85["snapshots"]["stock_sources"]


@pytest.mark.requirement("SP-076")
def test_diagnostics_zero_trade_semantics(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"
    out_dir = tmp_path / "zero_trade"
    subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo_root),
            "--data-rights-confirmed",
            "--universe",
            "U20",
            "--experiments",
            "E03",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-05",
            "--execution-id",
            "test-zero-trade",
            "--output-dir",
            str(out_dir),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    diag = json.loads((out_dir / "diagnostics.json").read_text())
    e03 = diag["experiments"]["E03"]
    assert e03["actual_entries"] == 0
    assert e03["round_trip_trades"] == 0
    assert e03["unclosed_entries_at_end"] == 0
    assert e03["win_rate"] is None
    assert e03["avg_holding_days"] is None
    assert e03["avg_trade_return"] is None
    assert e03["annualized_entries"] == pytest.approx(0.0)


@pytest.mark.requirement("SP-076")
def test_fail_closed_rejections(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"

    base_cmd = [
        sys.executable,
        str(script),
        "--repo-root",
        str(repo_root),
        "--data-rights-confirmed",
        "--start",
        "2024-01-02",
        "--end",
        "2024-01-10",
    ]

    bad_cases = [
        ["--universe", "U99"],
        ["--experiments", "E99"],
        ["--experiments", "E01,E01"],
        ["--experiments", ""],
    ]
    for i, extra in enumerate(bad_cases):
        r = subprocess.run(
            [*base_cmd, *extra, "--output-dir", str(tmp_path / f"bad_{i}")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert r.returncode != 0, f"Expected failure for {extra}"

    # Missing rights confirmation
    no_rights = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(repo_root),
            "--output-dir",
            str(tmp_path / "no_rights"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert no_rights.returncode != 0

    # Polluted output directory must fail closed without touching existing file
    polluted = tmp_path / "polluted"
    polluted.mkdir()
    marker = polluted / "stale.txt"
    marker.write_text("keep-me", encoding="utf-8")
    r_pol = subprocess.run(
        [*base_cmd, "--output-dir", str(polluted)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_pol.returncode != 0
    assert marker.read_text(encoding="utf-8") == "keep-me"

    fw_python_cmd = [
        "uv",
        "run",
        "--locked",
        "--project",
        str(repo_root / "frameworks" / "selective-prediction"),
        "python",
    ]

    # Tampered member CSV must fail closed on digest mismatch
    tamper_root = tmp_path / "tamper_repo"
    dst_ds = _copy_minimal_dataset(tamper_root, repo_root)
    aapl_csv = (
        dst_ds / "files" / "yahoo-finance-us-equities-20261224" / "stocks" / "AAPL.csv"
    )
    aapl_csv.write_text(aapl_csv.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    r_tamper = subprocess.run(
        [
            *fw_python_cmd,
            str(script),
            "--repo-root",
            str(tamper_root),
            "--data-rights-confirmed",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-10",
            "--output-dir",
            str(tmp_path / "tamper_out"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_tamper.returncode != 0
    assert (
        "Input bytes differ from the registered SHA-256"
        in r_tamper.stderr + r_tamper.stdout
    )

    # Missing member CSV must fail closed
    miss_root = tmp_path / "miss_repo"
    miss_ds = _copy_minimal_dataset(miss_root, repo_root)
    (
        miss_ds / "files" / "yahoo-finance-us-equities-20261224" / "stocks" / "AAPL.csv"
    ).unlink()
    r_miss = subprocess.run(
        [
            *fw_python_cmd,
            str(script),
            "--repo-root",
            str(miss_root),
            "--data-rights-confirmed",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-10",
            "--output-dir",
            str(tmp_path / "miss_out"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_miss.returncode != 0
    assert "Missing member CSV" in r_miss.stderr + r_miss.stdout

    # Cross-snapshot tampered expansion member CSV (BRK.B.csv in U38) must fail closed
    x_tamper_root = tmp_path / "x_tamper_repo"
    x_ds = _copy_minimal_dataset(x_tamper_root, repo_root, include_expansion=True)
    brkb_csv = (
        x_ds
        / "files"
        / "yahoo-finance-u100-expansion-partial-20261231"
        / "stocks"
        / "BRK.B.csv"
    )
    brkb_csv.write_text(brkb_csv.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    r_x_tamper = subprocess.run(
        [
            *fw_python_cmd,
            str(script),
            "--repo-root",
            str(x_tamper_root),
            "--data-rights-confirmed",
            "--universe",
            "U38",
            "--experiments",
            "E01",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-10",
            "--output-dir",
            str(tmp_path / "x_tamper_out"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_x_tamper.returncode != 0
    err_text = r_x_tamper.stderr + r_x_tamper.stdout
    assert "Input bytes differ from the registered SHA-256" in err_text


@pytest.mark.requirement("SP-078")
def test_study_script_csr_id_v01_matrix_and_reproduction(tmp_path: Path) -> None:
    import csv

    repo_root = Path(__file__).resolve().parent.parent
    script = repo_root / "scripts" / "core_stock_rotation_study.py"

    # CLI must reject overridden period / capital / cost parameters under csr-id-v01
    for bad_args in (
        ["--start", "2024-01-02"],
        ["--end", "2024-05-31"],
        ["--initial-capital", "50000"],
        ["--fee-bps", "1.0"],
        ["--slippage-bps", "1.0"],
        ["--universe", "U38"],
    ):
        proc = subprocess.run(
            [
                sys.executable,
                str(script),
                "--repo-root",
                str(repo_root),
                "--data-rights-confirmed",
                "--study-mode",
                "csr-id-v01",
                *bad_args,
                "--output-dir",
                str(tmp_path / "should_fail"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode != 0, f"Expected failure for {bad_args}"

    # Short-period test uses internal helper executed in locked framework venv
    out1 = tmp_path / "csrid_run_1"
    out2 = tmp_path / "csrid_run_2"
    fw_dir = repo_root / "frameworks" / "selective-prediction"
    for exec_id, out_d in (("csrid-repro-1", out1), ("csrid-repro-2", out2)):
        py_code = (
            "from datetime import date; from pathlib import Path; "
            "from scripts.core_stock_rotation_study import _run_csr_id_v01_internal; "
            f"_run_csr_id_v01_internal(repo_root=Path({str(repo_root)!r}), "
            f"output_dir=Path({str(out_d)!r}), execution_id={exec_id!r}, "
            "start=date(2024, 1, 2), end=date(2024, 5, 31))"
        )
        subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                "--project",
                str(fw_dir),
                "python",
                "-c",
                py_code,
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )

    rows = list(csv.DictReader((out1 / "summary.csv").open()))
    assert len(rows) == 61
    assert rows[0]["run_id"] == "VOO_BH"
    assert float(rows[0]["voo_funding_transfer_cost"]) == pytest.approx(0.0)
    assert float(rows[0]["total_transaction_cost"]) > 0.0
    by_id = {r["run_id"]: r for r in rows}
    # B0 and B1 MUST report non-zero daily_entry_notional_total when trades occurred
    if int(by_id["B0_E01_A"]["actual_entries"]) > 0:
        assert float(by_id["B0_E01_A"]["daily_entry_notional_total"]) > 0.0
    if int(by_id["B1_E01_A"]["actual_entries"]) > 0:
        assert float(by_id["B1_E01_A"]["daily_entry_notional_total"]) > 0.0

    diag = json.loads((out1 / "diagnostics.json").read_text())
    assert len(diag["runs"]) == 60
    for rid, d in diag["runs"].items():
        if rid.startswith("ID_"):
            assert d["total_intraday_drawdown_events"] == (
                d["filled_events"]
                + d["already_held_events"]
                + d["rs_history_insufficient_events"]
                + d["touched_not_selected_events"]
                + d["opening_gap_funding_ambiguity_events"]
                + d["insufficient_funds_events"]
            )

    h1 = json.loads((out1 / "canonical_hashes.json").read_text())
    h2 = json.loads((out2 / "canonical_hashes.json").read_text())
    assert h1 == h2
