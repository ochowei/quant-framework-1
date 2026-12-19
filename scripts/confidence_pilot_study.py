"""Run Research 04 B1 Confidence Pilot study via the Framework.

Place in scripts/ and run from the quant-framework-1 repository root:
    uv run --locked python -m scripts.confidence_pilot_study --help

Evaluates six shared-prediction confidence threshold cases (C00 non-selective,
C01 q=0.50, C02 q=0.70, C03 q=0.80, C04 q=0.90 primary, C05 q=0.95) on SPY
Close (Yahoo Finance yahoo-finance-20261208, split-adjusted non-total-return)
across continuous Research (2015-2019), Historical OOS (2020-2026-12-07), and
Full windows with pre-2015 warmup.

Outputs are written under outputs/local/confidence_pilot_study/<execution-id>/.
Runs are explicitly exploratory (PIT unverified, Historical OOS non-prospective).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ASSET = "confidence_pilot_study"
DEFAULT_MANIFEST = "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"
DEFAULT_PRICES = "datasets/market-data-daily/files/yahoo-finance-20261208/etfs/SPY.csv"
DEFAULT_MEMBER = "etfs/SPY.csv"
DEFAULT_INSTRUMENT = "SPY"
DEFAULT_PRICE_COLUMN = "Close"
DEFAULT_RESEARCH_START = "2015-01-01"
DEFAULT_RESEARCH_END = "2019-12-31"
DEFAULT_OOS_START = "2020-01-01"
DEFAULT_END = "2026-12-07"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Output directory under outputs/local/confidence_pilot_study/<execution-id>/",
    )
    parser.add_argument("--prices", default=DEFAULT_PRICES)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--member", default=DEFAULT_MEMBER)
    parser.add_argument("--instrument", default=DEFAULT_INSTRUMENT)
    parser.add_argument("--price-column", default=DEFAULT_PRICE_COLUMN)
    parser.add_argument("--research-start", default=DEFAULT_RESEARCH_START)
    parser.add_argument("--research-end", default=DEFAULT_RESEARCH_END)
    parser.add_argument("--oos-start", default=DEFAULT_OOS_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--random-control-draws", type=int, default=1000)
    parser.add_argument("--random-control-seed", type=int, default=20261219)
    parser.add_argument("--bootstrap-resamples", type=int, default=5000)
    parser.add_argument("--bootstrap-seed", type=int, default=20261220)
    parser.add_argument("--primary-block-length", type=int, default=20)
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

    prices_path = (repo_root / args.prices).resolve()
    manifest_path = (repo_root / args.manifest).resolve()
    output_dir = args.output.resolve()

    cmd = [
        "uv",
        "run",
        "--locked",
        "--directory",
        str(fw_dir),
        "selective-prediction",
        "confidence-pilot",
        "--prices",
        str(prices_path),
        "--manifest",
        str(manifest_path),
        "--member",
        args.member,
        "--instrument",
        args.instrument,
        "--price-column",
        args.price_column,
        "--research-start",
        args.research_start,
        "--research-end",
        args.research_end,
        "--start",
        args.oos_start,
        "--end",
        args.end,
        "--seed",
        str(args.seed),
        "--random-control-draws",
        str(args.random_control_draws),
        "--random-control-seed",
        str(args.random_control_seed),
        "--bootstrap-resamples",
        str(args.bootstrap_resamples),
        "--bootstrap-seed",
        str(args.bootstrap_seed),
        "--primary-block-length",
        str(args.primary_block_length),
        "--output",
        str(output_dir),
    ]
    if args.dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "asset": ASSET,
                    "command": cmd,
                },
                indent=2,
            )
        )
        return 0
    output_dir.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(cmd, cwd=repo_root, check=False)
    if result.returncode != 0:
        return result.returncode

    script_meta: dict[str, Any] = {
        "asset": ASSET,
        "classification": "exploration",
        "command": cmd,
        "prices": args.prices,
        "manifest": args.manifest,
        "member": args.member,
        "instrument": args.instrument,
        "price_column": args.price_column,
        "research_start": args.research_start,
        "research_end": args.research_end,
        "oos_start": args.oos_start,
        "end": args.end,
        "seed": args.seed,
        "random_control_draws": args.random_control_draws,
        "random_control_seed": args.random_control_seed,
        "bootstrap_resamples": args.bootstrap_resamples,
        "bootstrap_seed": args.bootstrap_seed,
        "primary_block_length": args.primary_block_length,
    }
    (output_dir / "script_run.json").write_text(
        json.dumps(script_meta, indent=2, sort_keys=True), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
