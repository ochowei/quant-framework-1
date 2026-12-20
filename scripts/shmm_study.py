"""Run Research 04 B2 sHMM study via the Framework.

Place in scripts/ and run from the quant-framework-1 repository root:
    uv run --locked python -m scripts.shmm_study --help

Runs either B2-1B (^GSPC causal approximate reconstruction) or B2-D (SPY modern
causal validation with 2,000-return pre-2015 warmup across continuous Research
2015-2019, Historical OOS 2020-2026-12-07, and Full windows).

Note: B2-1A (paper-style non-causal inference) is BLOCKED because Pidan &
El-Yaniv (NeurIPS 2011) does not unambiguously specify whether test-window
inference uses causal forward filtering or non-causal forward-backward smoothing.

Outputs are written under outputs/local/shmm_study/<execution-id>/.
Runs are explicitly exploratory (PIT unverified, Historical OOS non-prospective).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ASSET = "shmm_study"
DEFAULT_MANIFEST = "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"
DEFAULT_PRICES = "datasets/market-data-daily/files/yahoo-finance-20261208/etfs/SPY.csv"
DEFAULT_MEMBER = "etfs/SPY.csv"
DEFAULT_INSTRUMENT = "SPY"
DEFAULT_PRICE_COLUMN = "Close"
DEFAULT_STUDY_MODE = "spy_validation"
DEFAULT_SAMPLE_START = "2007-01-24"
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
        help="Output directory under outputs/local/shmm_study/<execution-id>/",
    )
    parser.add_argument("--prices", default=DEFAULT_PRICES)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST)
    parser.add_argument("--member", default=DEFAULT_MEMBER)
    parser.add_argument("--instrument", default=DEFAULT_INSTRUMENT)
    parser.add_argument(
        "--study-mode",
        choices=("spy_validation", "gspc_causal"),
        default=DEFAULT_STUDY_MODE,
    )
    parser.add_argument("--price-column", default=DEFAULT_PRICE_COLUMN)
    parser.add_argument("--sample-start", default=DEFAULT_SAMPLE_START)
    parser.add_argument("--research-start", default=DEFAULT_RESEARCH_START)
    parser.add_argument("--research-end", default=DEFAULT_RESEARCH_END)
    parser.add_argument("--oos-start", default=DEFAULT_OOS_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--seed", type=int, default=2011)
    parser.add_argument("--bootstrap-resamples", type=int, default=5000)
    parser.add_argument("--bootstrap-seed", type=int, default=20261220)
    parser.add_argument("--primary-block-length", type=int, default=20)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--checkpoint-dir", type=Path)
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
        "shmm-study",
        "--prices",
        str(prices_path),
        "--manifest",
        str(manifest_path),
        "--member",
        args.member,
        "--instrument",
        args.instrument,
        "--study-mode",
        args.study_mode,
        "--price-column",
        args.price_column,
        "--sample-start",
        args.sample_start,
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
        "--bootstrap-resamples",
        str(args.bootstrap_resamples),
        "--bootstrap-seed",
        str(args.bootstrap_seed),
        "--primary-block-length",
        str(args.primary_block_length),
        "--workers",
        str(args.workers),
        "--output",
        str(output_dir),
    ]
    if args.checkpoint_dir is not None:
        cmd.extend(["--checkpoint-dir", str(args.checkpoint_dir.resolve())])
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
    import os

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
        "command": cmd,
        "prices": args.prices,
        "manifest": args.manifest,
        "member": args.member,
        "instrument": args.instrument,
        "study_mode": args.study_mode,
        "price_column": args.price_column,
        "sample_start": args.sample_start,
        "research_start": args.research_start,
        "research_end": args.research_end,
        "oos_start": args.oos_start,
        "end": args.end,
        "seed": args.seed,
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
