"""Checkpointed execution of the existing sHMM walk-forward folds."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from .shmm import ShmmSettings, shmm, shmm_fold_count

_STATE_NAME = "batch-state.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    os.replace(temporary, path)


def _runtime() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "numpy": importlib.metadata.version("numpy"),
        "pandas": importlib.metadata.version("pandas"),
        "selective_prediction": importlib.metadata.version("selective-prediction"),
        "platform": platform.platform(),
    }


def _fingerprint(
    *,
    input_sha256: str,
    instrument: str,
    start: str,
    end: str,
    settings: ShmmSettings,
) -> str:
    payload = {
        "input_sha256": input_sha256,
        "instrument": instrument,
        "start": start,
        "end": end,
        "settings": asdict(settings),
        "runtime": _runtime(),
        "implementation_sha256": _sha256(Path(__file__).with_name("shmm.py")),
        "batcher_sha256": _sha256(Path(__file__)),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _load_state(
    checkpoint_dir: Path,
    *,
    fingerprint: str,
    total_folds: int,
    batch_folds: int,
) -> dict:
    state_path = checkpoint_dir / _STATE_NAME
    if not state_path.is_file():
        raise ValueError("Cannot resume: batch-state.json is missing")
    state = json.loads(state_path.read_text())
    if (
        state.get("schema_version") != 1
        or state.get("fingerprint") != fingerprint
        or state.get("total_folds") != total_folds
        or state.get("batch_folds") != batch_folds
    ):
        raise ValueError(
            "Cannot resume: input, settings, implementation, runtime, or batch plan changed"
        )
    completed = state.get("completed_batches")
    if not isinstance(completed, list):
        raise TypeError("Cannot resume: completed batch manifest is invalid")
    next_fold = 0
    for batch in completed:
        if batch.get("start_fold") != next_fold:
            raise ValueError("Cannot resume: batch manifest has a gap or reordering")
        expected_count = min(batch_folds, total_folds - next_fold)
        path = checkpoint_dir / batch.get("file", "")
        if (
            batch.get("fold_count") != expected_count
            or path.parent != checkpoint_dir
            or not path.is_file()
            or _sha256(path) != batch.get("sha256")
        ):
            raise ValueError("Cannot resume: a committed batch is missing or changed")
        next_fold += expected_count
    state["next_fold"] = next_fold
    return state


def _expected_targets(close: pd.Series, start: str, end: str) -> int:
    index = pd.DatetimeIndex(pd.to_datetime(close.index))
    if len(index) < 2:
        return 0
    dates = index[1:]
    return int(((dates >= pd.Timestamp(start)) & (dates <= pd.Timestamp(end))).sum())


def run_shmm_batched(
    close: pd.Series,
    instrument: str,
    start: str,
    end: str,
    settings: ShmmSettings,
    checkpoint_dir: str | Path,
    *,
    batch_folds: int,
    input_sha256: str,
    resume: bool = False,
    max_batches: int | None = None,
    on_batch_complete: Callable[[int, int], None] | None = None,
) -> pd.DataFrame:
    """Run and checkpoint contiguous folds from the same complete sample.

    Each committed CSV is durable before the manifest advances. Repeated runs
    require an exact input/settings/runtime fingerprint; resume continues from
    the next complete fold batch. The returned DataFrame preserves monolithic
    fold and method ordering.
    """
    if batch_folds < 1:
        raise ValueError("batch_folds must be positive")
    if max_batches is not None and max_batches < 1:
        raise ValueError("max_batches must be positive")
    if len(input_sha256) != 64 or any(
        c not in "0123456789abcdefABCDEF" for c in input_sha256
    ):
        raise ValueError("input_sha256 must be a 64-character SHA-256 digest")
    checkpoint_dir = Path(checkpoint_dir)
    total_folds = shmm_fold_count(close, start, end, settings)
    fingerprint = _fingerprint(
        input_sha256=input_sha256.lower(),
        instrument=instrument,
        start=start,
        end=end,
        settings=settings,
    )
    state_path = checkpoint_dir / _STATE_NAME
    if resume:
        if not checkpoint_dir.is_dir():
            raise ValueError("Cannot resume: checkpoint directory does not exist")
        state = _load_state(
            checkpoint_dir,
            fingerprint=fingerprint,
            total_folds=total_folds,
            batch_folds=batch_folds,
        )
    else:
        if checkpoint_dir.exists():
            raise FileExistsError(
                f"Checkpoint directory already exists: {checkpoint_dir}"
            )
        checkpoint_dir.mkdir(parents=True)
        state = {
            "schema_version": 1,
            "fingerprint": fingerprint,
            "input_sha256": input_sha256.lower(),
            "instrument": instrument,
            "requested_period": [start, end],
            "settings": asdict(settings),
            "runtime": _runtime(),
            "total_folds": total_folds,
            "batch_folds": batch_folds,
            "completed_batches": [],
            "next_fold": 0,
            "status": "in_progress",
        }
        _atomic_json(state_path, state)

    batch_index = len(state["completed_batches"])
    next_fold = state["next_fold"]
    while next_fold < total_folds:
        batch_started = time.perf_counter()
        fold_count = min(batch_folds, total_folds - next_fold)
        rows = shmm(
            close,
            instrument,
            start,
            end,
            settings,
            start_fold=next_fold,
            fold_limit=fold_count,
        )
        expected_targets = 0
        target_count = _expected_targets(close, start, end)
        for fold in range(next_fold, next_fold + fold_count):
            first_target = settings.training_window + fold * settings.test_window
            expected_targets += min(settings.test_window, target_count - first_target)
        expected_rows = expected_targets * len(settings.methods)
        if len(rows) != expected_rows:
            raise RuntimeError(
                f"Fold batch returned {len(rows)} rows; expected {expected_rows}"
            )
        if set(rows["method"].unique()) != set(settings.methods):
            raise RuntimeError("Fold batch did not return every configured method")
        if rows.duplicated(["instrument", "method", "target_end"]).any():
            raise RuntimeError(
                "Fold batch contains duplicate instrument/method/target rows"
            )

        filename = f"batch-{next_fold:05d}-{next_fold + fold_count - 1:05d}.csv"
        path = checkpoint_dir / filename
        temporary = path.with_suffix(path.suffix + ".tmp")
        rows.to_csv(temporary, index=False)
        os.replace(temporary, path)
        state["completed_batches"].append(
            {
                "start_fold": next_fold,
                "fold_count": fold_count,
                "file": filename,
                "sha256": _sha256(path),
                "rows": len(rows),
                "elapsed_seconds": time.perf_counter() - batch_started,
            }
        )
        next_fold += fold_count
        state["next_fold"] = next_fold
        state["status"] = "complete" if next_fold == total_folds else "in_progress"
        _atomic_json(state_path, state)
        if on_batch_complete is not None:
            on_batch_complete(batch_index, next_fold)
        batch_index += 1
        if max_batches is not None and batch_index >= max_batches:
            break

    frames = [
        pd.read_csv(checkpoint_dir / batch["file"])
        for batch in state["completed_batches"]
    ]
    result = pd.concat(frames, ignore_index=True)
    target_count = _expected_targets(close, start, end)
    completed_targets = max(
        0,
        min(next_fold * settings.test_window, target_count - settings.training_window),
    )
    expected_rows = completed_targets * len(settings.methods)
    if len(result) != expected_rows:
        raise RuntimeError("Committed checkpoints do not cover their complete folds")
    if result.duplicated(["instrument", "method", "target_end"]).any():
        raise RuntimeError("Completed checkpoint set contains duplicate target rows")
    if set(result["method"].unique()) != set(settings.methods):
        raise RuntimeError("Completed checkpoint set is missing a configured method")
    return result
