"""Run Research 04 B4 Two-Stage Incremental Value Study via the Framework.

Usage:
    uv run --locked python -m scripts.two_stage_study --help

Outputs are written under outputs/local/two_stage_study/<execution-id>/.
Runs use public pretrained amazon/chronos-t5-tiny (NOT paper fine-tuned T5-Large).
PIT availability and pretraining contamination remain unverified.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ASSET = "two_stage_study"
DEFAULT_MANIFEST = "datasets/market-data-daily/snapshots/yahoo-finance-20261208.yaml"
DEFAULT_VOO_MANIFEST = (
    "datasets/market-data-daily/snapshots/user-supplied-voo-20261208.yaml"
)
DEFAULT_VOO_PRICES = (
    "datasets/market-data-daily/files/user-supplied-voo-20261208/etfs/VOO.csv"
)

INSTRUMENT_MAP: dict[str, dict[str, str]] = {
    "SPY": {
        "prices": "datasets/market-data-daily/files/yahoo-finance-20261208/etfs/SPY.csv",
        "member": "etfs/SPY.csv",
    },
    "QQQ": {
        "prices": "datasets/market-data-daily/files/yahoo-finance-20261208/etfs/QQQ.csv",
        "member": "etfs/QQQ.csv",
    },
    "^GSPC": {
        "prices": "datasets/market-data-daily/files/yahoo-finance-20261208/indices/GSPC.csv",
        "member": "indices/GSPC.csv",
    },
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--instrument", choices=("SPY", "QQQ", "^GSPC"), default="SPY")
    parser.add_argument("--protocol", choices=("E1", "E2", "E3"), default="E3")
    parser.add_argument("--execution-id")
    parser.add_argument("--seeds", default="17")
    parser.add_argument("--m2-learning-rate", type=float, default=0.0003)
    parser.add_argument("--m2-weight-decay", type=float, default=0.01)
    parser.add_argument("--m2-epochs", type=int, default=60)
    parser.add_argument("--m2-patience", type=int, default=8)
    parser.add_argument("--bootstrap-resamples", type=int, default=5000)
    parser.add_argument("--random-control-draws", type=int, default=1000)
    parser.add_argument("--inference-batch-size", type=int, default=64)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--m1-cache", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.inference_batch_size < 1:
        parser.error("--inference-batch-size must be positive")
    repo_root = Path(__file__).resolve().parents[1]
    fw_dir = repo_root / "frameworks" / "selective-prediction"
    inst_cfg = INSTRUMENT_MAP[args.instrument]
    out_dir = args.output.resolve()
    exec_id = args.execution_id or out_dir.name
    analysis: dict[str, Any] = {
        "protocol": args.protocol,
        "seeds": [int(s.strip()) for s in str(args.seeds).split(",") if s.strip()],
        "m2_learning_rate": args.m2_learning_rate,
        "m2_weight_decay": args.m2_weight_decay,
        "m2_epochs": args.m2_epochs,
        "m2_patience": args.m2_patience,
        "bootstrap_resamples": args.bootstrap_resamples,
        "random_control_draws": args.random_control_draws,
        "inference_batch_size": args.inference_batch_size,
    }
    if args.m1_cache is not None:
        analysis["m1_cache_path"] = str(args.m1_cache.resolve())
    if args.instrument in {"SPY", "QQQ"}:
        analysis["voo_prices"] = str((repo_root / DEFAULT_VOO_PRICES).resolve())
        analysis["voo_manifest"] = str((repo_root / DEFAULT_VOO_MANIFEST).resolve())
    cmd = [
        "uv",
        "run",
        "--locked",
        "--extra",
        "two-stage",
        "selective-prediction",
        "two-stage-study",
        "--prices",
        str((repo_root / inst_cfg["prices"]).resolve()),
        "--manifest",
        str((repo_root / DEFAULT_MANIFEST).resolve()),
        "--member",
        inst_cfg["member"],
        "--instrument",
        args.instrument,
        "--output",
        str(out_dir),
        "--execution-id",
        exec_id,
        "--device",
        args.device,
        "--analysis-json",
        json.dumps(analysis, sort_keys=True),
    ]
    if args.dry_run:
        print(json.dumps({"asset": ASSET, "dry_run": True, "command": cmd}, indent=2))
        return 0
    proc = subprocess.run(cmd, cwd=fw_dir, check=False)
    if proc.returncode != 0:
        return proc.returncode
    script_run = {
        "asset": ASSET,
        "execution_id": exec_id,
        "instrument": args.instrument,
        "protocol": args.protocol,
        "command": cmd,
        "returncode": proc.returncode,
        "status": "ok",
    }
    (out_dir / "script_run.json").write_text(
        json.dumps(script_run, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
