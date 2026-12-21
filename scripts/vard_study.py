"""Run Research 04 B3 VARD study via the Framework.

Place in scripts/ and run from the quant-framework-1 repository root:
    uv run --locked python -m scripts.vard_study --help

Supports the frozen B3D-F1 study configurations:
- gspc_long_history: ^GSPC 1936-01..2026-11 (primary long history),
  1995-01..2026-11 (modern robustness), 2015-2019 (research),
  2020-2026-11 (historical_oos), and 2015-2026-11 (full).
- spy_bridge: SPY 2000-09..2026-11 (ETF bridge), 2015-2019 (research),
  2020-2026-11 (historical_oos), and 2015-2026-11 (full).

Note: B3-C (KOSPI 200 paper approximate reconstruction) remains BLOCKED
pending resolution of historical KRX calendar gaps (1995-02-02 / 1995-02-03).

Outputs are written under outputs/local/vard_study/<execution-id>/.
Runs are explicitly exploratory (PIT unverified, Historical OOS non-prospective).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ASSET = "vard_study"
DEFAULT_MANIFEST = "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"

STUDY_DEFAULTS: dict[str, dict[str, Any]] = {
    "gspc_long_history": {
        "prices": "datasets/market-data-daily/files/yahoo-finance-20261208/indices/GSPC.csv",
        "member": "indices/GSPC.csv",
        "instrument": "^GSPC",
        "start_month": "1936-01",
        "end_month": "2026-11",
        "periods": {
            "primary_long_history": ["1936-01", "2026-11"],
            "modern_robustness": ["1995-01", "2026-11"],
            "research": ["2015-01", "2019-12"],
            "historical_oos": ["2020-01", "2026-11"],
            "full": ["2015-01", "2026-11"],
        },
    },
    "spy_bridge": {
        "prices": "datasets/market-data-daily/files/yahoo-finance-20261208/etfs/SPY.csv",
        "member": "etfs/SPY.csv",
        "instrument": "SPY",
        "start_month": "2000-09",
        "end_month": "2026-11",
        "periods": {
            "bridge": ["2000-09", "2026-11"],
            "research": ["2015-01", "2019-12"],
            "historical_oos": ["2020-01", "2026-11"],
            "full": ["2015-01", "2026-11"],
        },
    },
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Output directory under outputs/local/vard_study/<execution-id>/",
    )
    parser.add_argument(
        "--study-mode",
        choices=("gspc_long_history", "spy_bridge"),
        default="spy_bridge",
    )
    parser.add_argument("--prices")
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--member")
    parser.add_argument("--instrument")
    parser.add_argument("--start-month")
    parser.add_argument("--end-month")
    parser.add_argument("--execution-id")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--bootstrap-resamples", type=int, default=10000)
    parser.add_argument("--bootstrap-seed", type=int, default=20261220)
    parser.add_argument("--random-control-draws", type=int, default=1000)
    parser.add_argument("--random-control-seed", type=int, default=20261219)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-fits", type=int)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print resolved framework command without reading market data or writing outputs",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    repo_root = Path(__file__).resolve().parents[1]
    fw_dir = repo_root / "frameworks" / "selective-prediction"

    defaults = STUDY_DEFAULTS[args.study_mode]
    prices_rel = args.prices or defaults["prices"]
    member = args.member or defaults["member"]
    instrument = args.instrument or defaults["instrument"]
    start_month = args.start_month or defaults["start_month"]
    end_month = args.end_month or defaults["end_month"]
    output_dir = args.output.resolve()
    execution_id = args.execution_id or output_dir.name

    analysis = {
        "study_mode": args.study_mode,
        "freeze_id": "B3D-F1",
        "periods": defaults["periods"],
        "bootstrap_resamples": args.bootstrap_resamples,
        "block_lengths": [6, 3, 12],
        "bootstrap_seed": args.bootstrap_seed,
        "random_control_draws": args.random_control_draws,
        "random_control_seed": args.random_control_seed,
        "thresholds": [round(i / 10, 1) for i in range(1, 10)],
    }

    prices_path = (repo_root / prices_rel).resolve()
    manifest_path = (repo_root / args.manifest).resolve()
    cmd = [
        "uv",
        "run",
        "--locked",
        "--directory",
        str(fw_dir),
        "selective-prediction",
        "vard-study",
        "--prices",
        str(prices_path),
        "--manifest",
        str(manifest_path),
        "--member",
        member,
        "--instrument",
        instrument,
        "--start-month",
        start_month,
        "--end-month",
        end_month,
        "--execution-id",
        execution_id,
        "--seed",
        str(args.seed),
        "--iterations",
        "500",
        "--ensembles",
        "100",
        "--depth",
        "6",
        "--learning-rate",
        "0.03",
        "--threads",
        "1",
        "--rank-window",
        "36",
        "--threshold",
        "0.60",
        "--min-train-rows",
        "1000",
        "--workers",
        str(args.workers),
        "--analysis-json",
        json.dumps(analysis, sort_keys=True, separators=(",", ":")),
        "--output",
        str(output_dir),
    ]
    if args.resume:
        cmd.append("--resume")
    if args.max_fits is not None:
        cmd.extend(["--max-fits", str(args.max_fits)])

    if args.dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "asset": ASSET,
                    "study_mode": args.study_mode,
                    "execution_id": execution_id,
                    "command": cmd,
                },
                indent=2,
            )
        )
        return 0

    run_env = os.environ.copy()
    if args.workers > 1:
        run_env.setdefault("OMP_NUM_THREADS", "1")
        run_env.setdefault("OPENBLAS_NUM_THREADS", "1")
        run_env.setdefault("MKL_NUM_THREADS", "1")
    result = subprocess.run(cmd, cwd=repo_root, env=run_env, check=False)
    if result.returncode != 0:
        return result.returncode

    script_meta: dict[str, Any] = {
        "asset": ASSET,
        "classification": "exploration",
        "study_mode": args.study_mode,
        "execution_id": execution_id,
        "command": cmd,
        "prices": prices_rel,
        "manifest": args.manifest,
        "member": member,
        "instrument": instrument,
        "start_month": start_month,
        "end_month": end_month,
        "seed": args.seed,
        "workers": args.workers,
        "analysis": analysis,
    }
    (output_dir / "script_run.json").write_text(
        json.dumps(script_meta, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
