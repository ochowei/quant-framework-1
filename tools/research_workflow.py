"""Unified validation, execution, provenance, and summary runner for manual study workflows."""

from __future__ import annotations

import argparse
import calendar as civil_calendar
import csv
import hashlib
import json
import math
import os
import platform
import re
import shlex
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from libs.market_study_profiles import (
    DATASET,
    PROFILES,
    build_profile_snapshot_specs,
    validate_profile_dates,
)

EXECUTION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
ARTIFACT_PREFIX_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
ALLOCATION_RE = re.compile(r"^(\d{1,3})/(\d{1,3})$")
SMA_PAIR_RE = re.compile(r"^(\d+)[/:](\d+)$")

VALID_MODES = (
    "dry_run",
    "exploration",
    "exploratory_union",
    "explicit_calendar",
    "formal_research",
)
REBALANCE_TIMINGS = ("auto", "period_end_close", "causal_period_boundary")
STATIC_FREQUENCIES = ("none", "monthly", "quarterly", "semiannual", "annual")
VT_FREQUENCIES = ("weekly", "monthly")
VT_CONTROLS = ("static", "us_10bps", "three_state", "voo")
GSA_POLICY_MODES = ("gradual", "discrete")
GSA_FREQUENCIES = ("daily", "weekly", "monthly")
GSA_CONTROLS = ("static", "us_10bps", "three_state", "vt", "voo")

COMMON_INPUT_KEYS = frozenset(
    {
        "study_id",
        "profile",
        "mode",
        "data_rights_confirmed",
        "publish_results_confirmed",
        "calendar_path",
        "calendar_sha256",
        "fixed_period",
        "research_start",
        "research_end",
        "oos_start",
        "end",
        "initial_capital",
        "monthly_contribution",
        "contribution_day",
        "buy_fee_bps",
        "sell_fee_bps",
        "sell_tax_bps",
        "min_fee",
        "slippage_bps",
        "dividend_mode",
        "retention_days",
        "artifact_prefix",
    }
)


class WorkflowValidationError(ValueError):
    """Raised when workflow inputs or rights preconditions fail validation."""


class OutputIntegrityError(ValueError):
    """Raised when study outputs are missing, malformed, or fail checksum checks."""


class _RaisingArgParser(argparse.ArgumentParser):
    """Adapter allowing reuse of libs.market_study_profiles date validators."""

    def error(self, message: str) -> None:  # pragma: no cover - trivial delegation
        raise WorkflowValidationError(message)


@dataclass(frozen=True)
class StudySpec:
    """Registered manual research study specification."""

    study_id: str
    title: str
    script_module: str
    asset: str
    artifact_prefix: str
    allowed_profiles: tuple[str, ...]
    dividend_choices: tuple[str, ...]
    allowed_param_keys: frozenset[str]
    uses_voo: bool
    formal_contract_id: str | None = None
    formal_execution_channels: tuple[str, ...] = ("github_actions",)


def _execution_channel(env: Mapping[str, str]) -> str:
    """Return the execution channel, requiring complete Actions provenance."""
    if env.get("GITHUB_ACTIONS", "").lower() != "true":
        return "direct_rew_runner"
    required = ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_REPOSITORY")
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise WorkflowValidationError(
            "GitHub Actions execution is missing provenance fields: "
            + ", ".join(missing)
        )
    return "github_actions"


STUDY_REGISTRY: dict[str, StudySpec] = {
    "core_rotation_paper": StudySpec(
        study_id="core_rotation_paper",
        title="Core Rotation — U85 Rolling Paper Simulation",
        script_module="scripts.core_rotation_paper_simulation",
        asset="core_rotation_paper",
        artifact_prefix="core-rotation-paper",
        allowed_profiles=("u85",),
        dividend_choices=("cash",),
        allowed_param_keys=frozenset(),
        uses_voo=True,
    ),
    "core_rotation_paper_v2": StudySpec(
        study_id="core_rotation_paper_v2",
        title="Core Rotation — SR-2 U85 V2 Rolling Paper Simulation",
        script_module="scripts.core_rotation_paper_simulation",
        asset="core_rotation_paper_v2",
        artifact_prefix="core-rotation-paper-v2",
        allowed_profiles=("u85",),
        dividend_choices=("none",),
        allowed_param_keys=frozenset(),
        uses_voo=True,
    ),
    "three_state_regime": StudySpec(
        study_id="three_state_regime",
        title="Three-State Regime Study",
        script_module="scripts.three_state_regime_reproduction",
        asset="three_state_regime_reproduction",
        artifact_prefix="three-state-regime",
        allowed_profiles=("tw_2x", "spy_2x", "spy_3x"),
        dividend_choices=("cash", "reinvest"),
        allowed_param_keys=frozenset({"short_sma", "long_sma", "buffer_pct"}),
        uses_voo=False,
    ),
    "static_rebalancing": StudySpec(
        study_id="static_rebalancing",
        title="Static Rebalancing Study",
        script_module="scripts.static_rebalancing_study",
        asset="static_rebalancing_study",
        artifact_prefix="static-rebalancing",
        allowed_profiles=("all", "tw_2x", "spy_2x", "spy_3x"),
        dividend_choices=("none", "cash", "reinvest"),
        allowed_param_keys=frozenset(
            {
                "allocations",
                "rebalance_frequencies",
                "rebalance_timing",
                "rebalance_tolerance",
            }
        ),
        uses_voo=False,
    ),
    "volatility_targeting": StudySpec(
        study_id="volatility_targeting",
        title="Volatility Targeting Study",
        script_module="scripts.volatility_targeting_study",
        asset="volatility_targeting_study",
        artifact_prefix="volatility-targeting",
        allowed_profiles=("all", "tw_2x", "spy_2x", "spy_3x"),
        dividend_choices=("none", "cash", "reinvest"),
        allowed_param_keys=frozenset(
            {
                "target_volatilities",
                "lookback_windows",
                "rebalance_frequencies",
                "rebalance_timing",
                "rebalance_tolerance",
                "controls",
            }
        ),
        uses_voo=True,
    ),
    "gradual_sma": StudySpec(
        study_id="gradual_sma",
        title="Gradual SMA Allocation Study",
        script_module="scripts.gradual_sma_study",
        asset="gradual_sma_study",
        artifact_prefix="gradual-sma",
        allowed_profiles=("all", "tw_2x", "spy_2x", "spy_3x"),
        dividend_choices=("none", "cash", "reinvest"),
        allowed_param_keys=frozenset(
            {
                "sma_pairs",
                "bandwidths",
                "policy_modes",
                "rebalance_frequencies",
                "rebalance_timing",
                "rebalance_tolerance",
                "controls",
            }
        ),
        uses_voo=True,
    ),
    "confidence_pilot": StudySpec(
        study_id="confidence_pilot",
        title="Research 04 — Selective Prediction Confidence Pilot",
        script_module="scripts.confidence_pilot_study",
        asset="confidence_pilot_study",
        artifact_prefix="confidence-pilot",
        allowed_profiles=("spy",),
        dividend_choices=("none", "cash"),
        allowed_param_keys=frozenset(
            {
                "seed",
                "random_control_draws",
                "bootstrap_resamples",
            }
        ),
        uses_voo=False,
    ),
    "shmm_study": StudySpec(
        study_id="shmm_study",
        title="Research 04 — Selective Prediction sHMM Study",
        script_module="scripts.shmm_study",
        asset="shmm_study",
        artifact_prefix="shmm-study",
        allowed_profiles=("spy",),
        dividend_choices=("none", "cash"),
        allowed_param_keys=frozenset(
            {
                "seed",
                "bootstrap_resamples",
                "workers",
                "checkpoint_dir",
            }
        ),
        uses_voo=False,
    ),
    "vard_study": StudySpec(
        study_id="vard_study",
        title="Research 04 — Selective Prediction VARD Study",
        script_module="scripts.vard_study",
        asset="vard_study",
        artifact_prefix="vard-study",
        allowed_profiles=("spy",),
        dividend_choices=("none", "cash"),
        allowed_param_keys=frozenset(
            {
                "study_mode",
                "seed",
                "bootstrap_resamples",
                "workers",
            }
        ),
        uses_voo=False,
    ),
    "two_stage_study": StudySpec(
        study_id="two_stage_study",
        title="Research 04 — Two-Stage Incremental Value Study",
        script_module="scripts.two_stage_study",
        asset="two_stage_study",
        artifact_prefix="two-stage-study",
        allowed_profiles=("spy",),
        dividend_choices=("none", "cash"),
        allowed_param_keys=frozenset(
            {
                "instrument",
                "protocol",
                "seeds",
                "m2_learning_rate",
                "m2_weight_decay",
                "inference_batch_size",
                "execution_id",
                "bootstrap_resamples",
            }
        ),
        uses_voo=True,
        formal_contract_id="SP-074",
        formal_execution_channels=("github_actions", "direct_rew_runner"),
    ),
}


@dataclass(frozen=True)
class ValidatedRequest:
    """Validated, typed request ready for safe Script execution."""

    study_id: str
    spec: StudySpec
    profile: str
    mode: str
    data_rights_confirmed: bool
    publish_results_confirmed: bool
    calendar: Path | None
    calendar_rel: str | None
    calendar_sha256: str | None
    fixed_period: bool
    research_start: date
    research_end: date
    oos_start: date | None
    end: date | None
    initial_capital: float
    monthly_contribution: float
    contribution_day: int
    buy_fee_bps: float | None
    sell_fee_bps: float | None
    sell_tax_bps: float | None
    min_fee: float
    slippage_bps: float
    dividend_mode: str
    study_params: dict[str, Any]
    execution_id: str
    retention_days: int
    artifact_prefix: str


def _clean_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_bool(value: Any, *, default: bool, field: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text == "":
            return default
        if text == "true":
            return True
        if text == "false":
            return False
    raise WorkflowValidationError(f"{field} must be a boolean ('true' or 'false')")


def _parse_int(value: Any, *, default: int | None, field: str) -> int:
    if value is None or (isinstance(value, str) and not value.strip()):
        if default is None:
            raise WorkflowValidationError(f"{field} is required")
        return default
    if isinstance(value, bool):
        raise WorkflowValidationError(f"{field} must be an integer")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("non-integer float")
        parsed = int(value) if not isinstance(value, str) else int(value.strip())
    except ValueError as exc:
        raise WorkflowValidationError(f"{field} must be a valid integer") from exc
    return parsed


def _parse_float(value: Any, *, default: float | None, field: str) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if isinstance(value, bool):
        raise WorkflowValidationError(f"{field} must be a number")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise WorkflowValidationError(f"{field} must be a finite number") from exc
    if not math.isfinite(parsed):
        raise WorkflowValidationError(f"{field} must be finite")
    return parsed


def _parse_optional_date(value: Any, field: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = _clean_str(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise WorkflowValidationError(
            f"{field} must be an ISO date (YYYY-MM-DD), got {text!r}"
        ) from exc


def _tokenize(value: Any, *, default_tokens: Sequence[str], field: str) -> list[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return list(default_tokens)
    if isinstance(value, (list, tuple)):
        tokens = [_clean_str(item) for item in value if _clean_str(item)]
    elif isinstance(value, str):
        tokens = [tok for tok in re.split(r"[\s,]+", value.strip()) if tok]
    else:
        raise WorkflowValidationError(f"{field} must be a space-separated string")
    if not tokens:
        raise WorkflowValidationError(f"{field} must not be empty")
    return list(dict.fromkeys(tokens))


def _resolve_repo_calendar(
    repo_root: Path, raw_path: str, raw_sha: str
) -> tuple[Path, str]:
    if not raw_path or not raw_sha:
        raise WorkflowValidationError(
            "Explicit calendar requires both calendar_path and calendar_sha256"
        )
    if not SHA256_RE.fullmatch(raw_sha):
        raise WorkflowValidationError("calendar_sha256 must be 64 hexadecimal digits")
    rel = Path(raw_path)
    if rel.is_absolute() or ".." in rel.parts:
        raise WorkflowValidationError(
            "calendar_path must be relative inside the checked-out repository"
        )
    root_resolved = repo_root.resolve()
    candidate = root_resolved
    for part in rel.parts:
        candidate = candidate / part
        if candidate.is_symlink():
            raise WorkflowValidationError(
                "calendar_path must not traverse or reference symlinks"
            )
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_resolved) or resolved == root_resolved:
        raise WorkflowValidationError(
            "calendar_path must resolve inside the checked-out repository"
        )
    if not resolved.is_file():
        raise WorkflowValidationError(
            f"calendar_path does not exist as a regular file: {raw_path}"
        )
    actual_sha = hashlib.sha256(resolved.read_bytes()).hexdigest()
    expected_sha = raw_sha.lower()
    if actual_sha != expected_sha:
        raise WorkflowValidationError(
            f"Calendar SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
        )
    return resolved, expected_sha


def _parse_controls(
    raw_value: Any, *, allowed: tuple[str, ...], field: str
) -> tuple[str, ...]:
    if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
        return allowed
    tokens = _tokenize(raw_value, default_tokens=allowed, field=field)
    lowered = [tok.lower() for tok in tokens]
    if lowered == ["none"]:
        return ()
    if "none" in lowered:
        raise WorkflowValidationError(
            f"{field} cannot combine 'none' with other control names"
        )
    invalid = [tok for tok in lowered if tok not in allowed]
    if invalid:
        raise WorkflowValidationError(
            f"{field} contains unsupported controls {invalid}; allowed: {list(allowed)} or ['none']"
        )
    return tuple(dict.fromkeys(lowered))


def _validate_study_specific_params(
    spec: StudySpec, raw: Mapping[str, Any], study_params: Mapping[str, Any]
) -> dict[str, Any]:
    def get_param(key: str) -> Any:
        if key in study_params and study_params[key] not in (None, ""):
            return study_params[key]
        return raw.get(key)

    if spec.study_id == "three_state_regime":
        short_sma = _parse_int(get_param("short_sma"), default=10, field="short_sma")
        long_sma = _parse_int(get_param("long_sma"), default=250, field="long_sma")
        buffer_pct = _parse_float(
            get_param("buffer_pct"), default=0.02, field="buffer_pct"
        )
        assert buffer_pct is not None
        if not 0 < short_sma < long_sma:
            raise WorkflowValidationError("require 0 < short_sma < long_sma")
        if not 0.0 <= buffer_pct < 1.0:
            raise WorkflowValidationError("buffer_pct must be in [0, 1)")
        return {
            "short_sma": short_sma,
            "long_sma": long_sma,
            "buffer_pct": buffer_pct,
        }

    if spec.study_id == "static_rebalancing":
        alloc_tokens = _tokenize(
            get_param("allocations"),
            default_tokens=("100/0", "75/25", "50/50", "25/75", "0/100"),
            field="allocations",
        )
        for tok in alloc_tokens:
            m = ALLOCATION_RE.fullmatch(tok)
            if not m or int(m.group(1)) + int(m.group(2)) != 100:
                raise WorkflowValidationError(
                    f"invalid allocation {tok!r}; expected BASE/LEV summing to 100"
                )
        freqs = _tokenize(
            get_param("rebalance_frequencies"),
            default_tokens=STATIC_FREQUENCIES,
            field="rebalance_frequencies",
        )
        bad_freqs = [f for f in freqs if f not in STATIC_FREQUENCIES]
        if bad_freqs:
            raise WorkflowValidationError(
                f"invalid rebalance_frequencies {bad_freqs}; allowed: {list(STATIC_FREQUENCIES)}"
            )
        timing = _clean_str(get_param("rebalance_timing")) or "auto"
        if timing not in REBALANCE_TIMINGS:
            raise WorkflowValidationError(
                f"invalid rebalance_timing {timing!r}; allowed: {list(REBALANCE_TIMINGS)}"
            )
        tol = _parse_float(
            get_param("rebalance_tolerance"), default=0.0, field="rebalance_tolerance"
        )
        assert tol is not None
        if tol < 0.0:
            raise WorkflowValidationError("rebalance_tolerance must be nonnegative")
        return {
            "allocations": tuple(alloc_tokens),
            "rebalance_frequencies": tuple(freqs),
            "rebalance_timing": timing,
            "rebalance_tolerance": tol,
        }

    if spec.study_id == "volatility_targeting":
        vol_tokens = _tokenize(
            get_param("target_volatilities"),
            default_tokens=("0.10", "0.15", "0.20"),
            field="target_volatilities",
        )
        vols: list[float] = []
        for tok in vol_tokens:
            v = _parse_float(tok, default=None, field="target_volatilities")
            if v is None or v <= 0.0:
                raise WorkflowValidationError(
                    f"target_volatilities entries must be positive, got {tok!r}"
                )
            if v not in vols:
                vols.append(v)
        win_tokens = _tokenize(
            get_param("lookback_windows"),
            default_tokens=("20", "60", "120"),
            field="lookback_windows",
        )
        wins: list[int] = []
        for tok in win_tokens:
            w = _parse_int(tok, default=None, field="lookback_windows")
            if w < 2:
                raise WorkflowValidationError(
                    f"lookback_windows entries must be >= 2, got {w}"
                )
            if w not in wins:
                wins.append(w)
        freqs = _tokenize(
            get_param("rebalance_frequencies"),
            default_tokens=VT_FREQUENCIES,
            field="rebalance_frequencies",
        )
        bad_freqs = [f for f in freqs if f not in VT_FREQUENCIES]
        if bad_freqs:
            raise WorkflowValidationError(
                f"invalid VT rebalance_frequencies {bad_freqs}; allowed: {list(VT_FREQUENCIES)}"
            )
        timing = _clean_str(get_param("rebalance_timing")) or "auto"
        if timing not in REBALANCE_TIMINGS:
            raise WorkflowValidationError(
                f"invalid rebalance_timing {timing!r}; allowed: {list(REBALANCE_TIMINGS)}"
            )
        tol = _parse_float(
            get_param("rebalance_tolerance"), default=0.0, field="rebalance_tolerance"
        )
        assert tol is not None
        if tol < 0.0:
            raise WorkflowValidationError("rebalance_tolerance must be nonnegative")
        controls = _parse_controls(
            get_param("controls"), allowed=VT_CONTROLS, field="controls"
        )
        return {
            "target_volatilities": tuple(vols),
            "lookback_windows": tuple(wins),
            "rebalance_frequencies": tuple(freqs),
            "rebalance_timing": timing,
            "rebalance_tolerance": tol,
            "controls": controls,
        }

    # gradual_sma
    pair_tokens = _tokenize(
        get_param("sma_pairs"),
        default_tokens=("10/250", "20/200"),
        field="sma_pairs",
    )
    pairs: list[str] = []
    for tok in pair_tokens:
        m = SMA_PAIR_RE.fullmatch(tok)
        if not m:
            raise WorkflowValidationError(
                f"invalid sma_pair {tok!r}; expected FAST/SLOW"
            )
        fast, slow = int(m.group(1)), int(m.group(2))
        if fast < 1 or slow <= fast:
            raise WorkflowValidationError(
                f"sma_pairs require 1 <= fast < slow, got {tok!r}"
            )
        norm = f"{fast}/{slow}"
        if norm not in pairs:
            pairs.append(norm)
    bw_tokens = _tokenize(
        get_param("bandwidths"),
        default_tokens=("0.02", "0.05", "0.10"),
        field="bandwidths",
    )
    bws: list[float] = []
    for tok in bw_tokens:
        bw = _parse_float(tok, default=None, field="bandwidths")
        if bw is None or bw <= 0.0:
            raise WorkflowValidationError(
                f"bandwidths entries must be positive, got {tok!r}"
            )
        if bw not in bws:
            bws.append(bw)
    policies = _tokenize(
        get_param("policy_modes"),
        default_tokens=GSA_POLICY_MODES,
        field="policy_modes",
    )
    bad_pols = [p for p in policies if p not in GSA_POLICY_MODES]
    if bad_pols:
        raise WorkflowValidationError(
            f"invalid policy_modes {bad_pols}; allowed: {list(GSA_POLICY_MODES)}"
        )
    freqs = _tokenize(
        get_param("rebalance_frequencies"),
        default_tokens=GSA_FREQUENCIES,
        field="rebalance_frequencies",
    )
    bad_freqs = [f for f in freqs if f not in GSA_FREQUENCIES]
    if bad_freqs:
        raise WorkflowValidationError(
            f"invalid GSA rebalance_frequencies {bad_freqs}; allowed: {list(GSA_FREQUENCIES)}"
        )
    timing = _clean_str(get_param("rebalance_timing")) or "auto"
    if timing not in REBALANCE_TIMINGS:
        raise WorkflowValidationError(
            f"invalid rebalance_timing {timing!r}; allowed: {list(REBALANCE_TIMINGS)}"
        )
    tol = _parse_float(
        get_param("rebalance_tolerance"), default=0.0, field="rebalance_tolerance"
    )
    assert tol is not None
    if tol < 0.0:
        raise WorkflowValidationError("rebalance_tolerance must be nonnegative")
    controls = _parse_controls(
        get_param("controls"), allowed=GSA_CONTROLS, field="controls"
    )
    return {
        "sma_pairs": tuple(pairs),
        "bandwidths": tuple(bws),
        "policy_modes": tuple(policies),
        "rebalance_frequencies": tuple(freqs),
        "rebalance_timing": timing,
        "rebalance_tolerance": tol,
        "controls": controls,
    }


def _validate_confidence_pilot_params(
    get_param: Callable[[str], Any],
) -> dict[str, Any]:
    seed = _parse_int(get_param("seed"), default=42, field="seed")
    draws = _parse_int(
        get_param("random_control_draws"),
        default=1000,
        field="random_control_draws",
    )
    resamples = _parse_int(
        get_param("bootstrap_resamples"),
        default=5000,
        field="bootstrap_resamples",
    )
    if draws < 1 or draws > 20000:
        raise WorkflowValidationError("random_control_draws must be in [1, 20000]")
    if resamples < 1 or resamples > 50000:
        raise WorkflowValidationError("bootstrap_resamples must be in [1, 50000]")
    return {
        "seed": seed,
        "random_control_draws": draws,
        "bootstrap_resamples": resamples,
    }


def _validate_shmm_study_params(
    get_param: Callable[[str], Any],
) -> dict[str, Any]:
    seed = _parse_int(get_param("seed"), default=2011, field="seed")
    resamples = _parse_int(
        get_param("bootstrap_resamples"),
        default=5000,
        field="bootstrap_resamples",
    )
    workers = _parse_int(get_param("workers"), default=4, field="workers")
    if seed < 0:
        raise WorkflowValidationError("seed must be nonnegative")
    if resamples < 1 or resamples > 50000:
        raise WorkflowValidationError("bootstrap_resamples must be in [1, 50000]")
    if workers < 1 or workers > 16:
        raise WorkflowValidationError("workers must be in [1, 16]")
    ckpt_raw = _clean_str(get_param("checkpoint_dir"))
    checkpoint_dir: str | None = None
    if ckpt_raw:
        if ckpt_raw.startswith("/") or "\\" in ckpt_raw or ".." in Path(ckpt_raw).parts:
            raise WorkflowValidationError(
                "checkpoint_dir must be a safe repository-relative path without '..'"
            )
        checkpoint_dir = ckpt_raw
    return {
        "seed": seed,
        "bootstrap_resamples": resamples,
        "workers": workers,
        "checkpoint_dir": checkpoint_dir,
    }


def _validate_vard_study_params(
    get_param: Callable[[str], Any],
) -> dict[str, Any]:
    study_mode = _clean_str(get_param("study_mode")) or "spy_bridge"
    if study_mode not in ("spy_bridge", "gspc_long_history"):
        raise WorkflowValidationError(
            f"Unsupported study_mode {study_mode!r}; allowed: ['spy_bridge', 'gspc_long_history']"
        )
    seed = _parse_int(get_param("seed"), default=42, field="seed")
    resamples = _parse_int(
        get_param("bootstrap_resamples"),
        default=10000,
        field="bootstrap_resamples",
    )
    workers = _parse_int(get_param("workers"), default=4, field="workers")
    if seed < 0:
        raise WorkflowValidationError("seed must be nonnegative")
    if resamples < 1 or resamples > 50000:
        raise WorkflowValidationError("bootstrap_resamples must be in [1, 50000]")
    if workers < 1 or workers > 16:
        raise WorkflowValidationError("workers must be in [1, 16]")
    return {
        "study_mode": study_mode,
        "seed": seed,
        "bootstrap_resamples": resamples,
        "workers": workers,
    }


def _validate_two_stage_study_params(
    get_param: Callable[[str], Any],
) -> dict[str, Any]:
    instrument = _clean_str(get_param("instrument")) or "SPY"
    if instrument not in ("SPY", "QQQ", "^GSPC"):
        raise WorkflowValidationError(
            f"Unsupported instrument {instrument!r}; allowed: ['SPY', 'QQQ', '^GSPC']"
        )
    protocol = _clean_str(get_param("protocol")) or "E3"
    if protocol not in ("E1", "E2", "E3"):
        raise WorkflowValidationError(
            f"Unsupported protocol {protocol!r}; allowed: ['E1', 'E2', 'E3']"
        )
    seeds_raw = _clean_str(get_param("seeds")) or "17"
    try:
        seed_ints = [int(s.strip()) for s in seeds_raw.split(",") if s.strip()]
    except ValueError as exc:
        raise WorkflowValidationError(f"Invalid seeds {seeds_raw!r}: {exc}") from exc
    if not seed_ints or any(s < 0 for s in seed_ints):
        raise WorkflowValidationError(
            "seeds must be nonnegative comma-separated integers"
        )
    batch_size = _parse_int(
        get_param("inference_batch_size"),
        default=64,
        field="inference_batch_size",
    )
    if batch_size < 1 or batch_size > 256:
        raise WorkflowValidationError("inference_batch_size must be in [1, 256]")
    lr_raw = _clean_str(get_param("m2_learning_rate")) or "0.0003"
    wd_raw = _clean_str(get_param("m2_weight_decay")) or "0.01"
    try:
        m2_lr = float(lr_raw)
        m2_wd = float(wd_raw)
    except ValueError as exc:
        raise WorkflowValidationError(f"Invalid M2 hyperparameter: {exc}") from exc
    if not (0 < m2_lr < 1) or not (0 <= m2_wd < 1):
        raise WorkflowValidationError(
            "m2_learning_rate must be in (0, 1) and m2_weight_decay in [0, 1)"
        )
    resamples = _parse_int(
        get_param("bootstrap_resamples"),
        default=5000,
        field="bootstrap_resamples",
    )
    if resamples < 1 or resamples > 50000:
        raise WorkflowValidationError("bootstrap_resamples must be in [1, 50000]")
    return {
        "instrument": instrument,
        "protocol": protocol,
        "seeds": ",".join(str(s) for s in seed_ints),
        "inference_batch_size": batch_size,
        "m2_learning_rate": m2_lr,
        "m2_weight_decay": m2_wd,
        "bootstrap_resamples": resamples,
    }


def _validate_formal_two_stage_params(study_params: Mapping[str, Any]) -> None:
    """Fail closed unless one request is a member of the approved formal job matrix."""
    seeds = str(study_params["seeds"]).split(",")
    if len(seeds) != 1 or seeds[0] not in {"17", "18", "19"}:
        raise WorkflowValidationError(
            "formal_research requires exactly one seed from 17, 18, or 19"
        )
    seed = int(seeds[0])
    instrument = study_params["instrument"]
    protocol = study_params["protocol"]
    if instrument == "^GSPC" and protocol == "E1":
        raise WorkflowValidationError(
            "formal_research does not include the ^GSPC/E1 matrix cell"
        )
    if study_params["inference_batch_size"] != 64:
        raise WorkflowValidationError(
            "formal_research requires inference_batch_size 64"
        )
    if study_params["bootstrap_resamples"] != 5000:
        raise WorkflowValidationError(
            "formal_research requires bootstrap_resamples 5000"
        )

    primary = (
        study_params["m2_learning_rate"] == 0.0003
        and study_params["m2_weight_decay"] == 0.01
    )
    seed_17_sensitivity = (
        seed == 17
        and study_params["m2_learning_rate"] == 0.0005
        and study_params["m2_weight_decay"] == 0.0001
    )
    if not primary and not seed_17_sensitivity:
        raise WorkflowValidationError(
            "formal_research requires M2 primary parameters or the approved seed-17 sensitivity pair"
        )


FORMAL_CONTRACT_VALIDATORS: dict[str, Callable[[Mapping[str, Any]], None]] = {
    "SP-074": _validate_formal_two_stage_params,
}


def _normalized_execution_mode(mode: str) -> str:
    if mode == "formal_research":
        return "formal_research"
    if mode == "dry_run":
        return "dry_run"
    return "exploration"


def _summary_execution_label(req: ValidatedRequest) -> str:
    return (
        "Formal research execution"
        if req.mode == "formal_research"
        else "Exploration only"
    )


def validate_request(
    raw: Mapping[str, Any],
    *,
    repo_root: Path,
    execution_id: str | None = None,
) -> ValidatedRequest:
    """Validate workflow inputs against strict per-study allowlists and repository boundaries."""
    study_id = _clean_str(raw.get("study_id"))
    if study_id not in STUDY_REGISTRY:
        raise WorkflowValidationError(
            f"Unsupported study_id {study_id!r}; expected one of {sorted(STUDY_REGISTRY)}"
        )
    spec = STUDY_REGISTRY[study_id]

    profile = _clean_str(raw.get("profile"))
    if profile not in spec.allowed_profiles:
        raise WorkflowValidationError(
            f"Unsupported profile {profile!r} for {study_id}; allowed: {list(spec.allowed_profiles)}"
        )

    mode = _clean_str(raw.get("mode")) or "dry_run"
    if mode not in VALID_MODES:
        raise WorkflowValidationError(
            f"Unsupported mode {mode!r}; allowed: {list(VALID_MODES)}"
        )
    if mode == "formal_research" and spec.formal_contract_id is None:
        raise WorkflowValidationError(
            f"Study {study_id!r} has no registered formal contract"
        )

    raw_params = raw.get("study_params_json")
    if raw_params is None or (isinstance(raw_params, str) and not raw_params.strip()):
        study_params: dict[str, Any] = {}
    elif isinstance(raw_params, Mapping):
        study_params = dict(raw_params)
    elif isinstance(raw_params, str):
        try:
            loaded = json.loads(raw_params)
        except json.JSONDecodeError as exc:
            raise WorkflowValidationError(
                f"study_params_json must be valid JSON: {exc}"
            ) from exc
        if not isinstance(loaded, dict):
            raise WorkflowValidationError("study_params_json must decode to an object")
        study_params = loaded
    else:
        raise WorkflowValidationError("study_params_json must be a JSON string or dict")

    allowed_keys = COMMON_INPUT_KEYS | spec.allowed_param_keys
    unknown_keys = sorted(set(study_params) - allowed_keys)
    if unknown_keys:
        raise WorkflowValidationError(
            f"Unsupported input parameter(s) for {study_id}: {unknown_keys}"
        )

    def common_val(key: str) -> Any:
        if key in raw and raw[key] not in (None, ""):
            return raw[key]
        return study_params.get(key)

    data_rights = _parse_bool(
        common_val("data_rights_confirmed"),
        default=False,
        field="data_rights_confirmed",
    )
    publish_rights = _parse_bool(
        common_val("publish_results_confirmed"),
        default=False,
        field="publish_results_confirmed",
    )
    if mode != "dry_run" and (not data_rights or not publish_rights):
        raise WorkflowValidationError(
            "Verify both data_rights_confirmed and publish_results_confirmed before non-dry-run execution."
        )

    fixed_period = _parse_bool(
        common_val("fixed_period"), default=False, field="fixed_period"
    )
    if study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        if mode not in ("dry_run", "exploration") or not fixed_period:
            raise WorkflowValidationError(
                "Rolling paper simulation requires fixed_period and dry_run or exploration"
            )
        if any(
            _clean_str(common_val(key))
            for key in (
                "research_start",
                "research_end",
                "oos_start",
                "end",
                "calendar_path",
                "calendar_sha256",
            )
        ):
            raise WorkflowValidationError(
                "Rolling paper simulation fixes the date window and calendar at execution"
            )
        as_of = datetime.now(UTC)
        anchor = as_of.astimezone(ZoneInfo("America/New_York")).date()
        year, month_zero = divmod(anchor.year * 12 + anchor.month - 1 - 6, 12)
        month = month_zero + 1
        research_start = date(
            year, month, min(anchor.day, civil_calendar.monthrange(year, month)[1])
        )
        research_end = anchor
        end = anchor
        oos_start = None
    elif study_id in (
        "confidence_pilot",
        "shmm_study",
        "vard_study",
        "two_stage_study",
    ):
        research_start = _parse_optional_date(
            common_val("research_start"), "research_start"
        ) or date(2015, 1, 1)
        research_end = _parse_optional_date(
            common_val("research_end"), "research_end"
        ) or date(2019, 12, 31)
        oos_start = _parse_optional_date(common_val("oos_start"), "oos_start") or date(
            2020, 1, 1
        )
        end = _parse_optional_date(common_val("end"), "end") or date(2026, 12, 7)
        if not (research_start <= research_end < oos_start <= end):
            raise WorkflowValidationError(
                f"{study_id} dates must satisfy research_start <= research_end < oos_start <= end"
            )
    else:
        research_start = _parse_optional_date(
            common_val("research_start"), "research_start"
        ) or date(2015, 1, 5)
        research_end = _parse_optional_date(
            common_val("research_end"), "research_end"
        ) or date(2026, 4, 9)
        oos_start = _parse_optional_date(common_val("oos_start"), "oos_start")
        end = _parse_optional_date(common_val("end"), "end")

        eff_start = (
            oos_start
            if oos_start is not None
            else (research_start if fixed_period else date(2026, 4, 10))
        )
        selected_profiles = tuple(PROFILES) if profile == "all" else (profile,)
        date_parser = _RaisingArgParser()
        for prof_name in selected_profiles:
            prof = PROFILES[prof_name]
            prof_end = end if end is not None else prof.coverage_end
            validate_profile_dates(
                date_parser,
                prof_name,
                prof,
                fixed_period=fixed_period,
                research_start=research_start,
                research_end=research_end,
                start=eff_start,
                end=prof_end,
            )

    initial_capital = _parse_float(
        common_val("initial_capital"), default=100000.0, field="initial_capital"
    )
    monthly_contribution = _parse_float(
        common_val("monthly_contribution"),
        default=10000.0,
        field="monthly_contribution",
    )
    assert initial_capital is not None and monthly_contribution is not None
    if initial_capital <= 0.0:
        raise WorkflowValidationError("initial_capital must be positive")
    if monthly_contribution < 0.0:
        raise WorkflowValidationError("monthly_contribution must be nonnegative")

    contribution_day = _parse_int(
        common_val("contribution_day"), default=1, field="contribution_day"
    )
    if not 1 <= contribution_day <= 28:
        raise WorkflowValidationError("contribution_day must be in 1..28")

    buy_fee_bps = _parse_float(
        common_val("buy_fee_bps"), default=None, field="buy_fee_bps"
    )
    sell_fee_bps = _parse_float(
        common_val("sell_fee_bps"), default=None, field="sell_fee_bps"
    )
    sell_tax_bps = _parse_float(
        common_val("sell_tax_bps"), default=None, field="sell_tax_bps"
    )
    for fee_name, fee_val in (
        ("buy_fee_bps", buy_fee_bps),
        ("sell_fee_bps", sell_fee_bps),
        ("sell_tax_bps", sell_tax_bps),
    ):
        if fee_val is not None and fee_val < 0.0:
            raise WorkflowValidationError(f"{fee_name} must be nonnegative")

    min_fee = _parse_float(common_val("min_fee"), default=0.0, field="min_fee")
    slippage_bps = _parse_float(
        common_val("slippage_bps"), default=0.0, field="slippage_bps"
    )
    assert min_fee is not None and slippage_bps is not None
    if min_fee < 0.0 or slippage_bps < 0.0:
        raise WorkflowValidationError("min_fee and slippage_bps must be nonnegative")

    dividend_mode = _clean_str(common_val("dividend_mode")) or "cash"
    if dividend_mode not in spec.dividend_choices:
        raise WorkflowValidationError(
            f"Unsupported dividend_mode {dividend_mode!r} for {study_id}; allowed: {list(spec.dividend_choices)}"
        )

    cal_raw = _clean_str(common_val("calendar_path"))
    cal_sha_raw = _clean_str(common_val("calendar_sha256"))
    if mode == "formal_research" and (cal_raw or cal_sha_raw):
        raise WorkflowValidationError(
            "formal_research does not allow an explicit calendar"
        )
    if profile == "all" and (mode == "explicit_calendar" or cal_raw or cal_sha_raw):
        raise WorkflowValidationError(
            "Explicit calendar applies to a single profile and cannot be combined with profile='all'"
        )
    calendar_resolved: Path | None = None
    calendar_sha: str | None = None
    if mode == "explicit_calendar" or cal_raw or cal_sha_raw:
        calendar_resolved, calendar_sha = _resolve_repo_calendar(
            repo_root, cal_raw, cal_sha_raw
        )

    resolved_exec_id = _clean_str(execution_id or raw.get("execution_id"))
    if not resolved_exec_id or not EXECUTION_ID_RE.fullmatch(resolved_exec_id):
        raise WorkflowValidationError(
            f"Invalid execution_id {resolved_exec_id!r}; must be safe single path component"
        )

    retention_days = _parse_int(
        common_val("retention_days"), default=30, field="retention_days"
    )
    if not 1 <= retention_days <= 90:
        raise WorkflowValidationError("retention_days must be between 1 and 90")

    artifact_prefix = _clean_str(common_val("artifact_prefix")) or spec.artifact_prefix
    if not ARTIFACT_PREFIX_RE.fullmatch(artifact_prefix):
        raise WorkflowValidationError(f"Invalid artifact_prefix {artifact_prefix!r}")

    if spec.study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        if (
            initial_capital,
            monthly_contribution,
            buy_fee_bps,
            sell_fee_bps,
            sell_tax_bps,
            slippage_bps,
            min_fee,
        ) != (100000.0, 0.0, 5.0, 5.0, 0.0, 5.0, 0.0):
            raise WorkflowValidationError(
                "Rolling paper simulation requires the fixed capital, cash flow and cost model"
            )
        validated_study_params = {"as_of": as_of.isoformat()}
    elif spec.study_id == "confidence_pilot":

        def _get_cp_param(key: str) -> Any:
            if key in raw and raw[key] not in (None, ""):
                return raw[key]
            return study_params.get(key)

        validated_study_params = _validate_confidence_pilot_params(_get_cp_param)
    elif spec.study_id == "shmm_study":

        def _get_shmm_param(key: str) -> Any:
            if key in raw and raw[key] not in (None, ""):
                return raw[key]
            return study_params.get(key)

        validated_study_params = _validate_shmm_study_params(_get_shmm_param)
    elif spec.study_id == "vard_study":

        def _get_vard_param(key: str) -> Any:
            if key in raw and raw[key] not in (None, ""):
                return raw[key]
            return study_params.get(key)

        validated_study_params = _validate_vard_study_params(_get_vard_param)
    elif spec.study_id == "two_stage_study":

        def _get_ts_param(key: str) -> Any:
            if key in raw and raw[key] not in (None, ""):
                return raw[key]
            return study_params.get(key)

        validated_study_params = _validate_two_stage_study_params(_get_ts_param)
    else:
        validated_study_params = _validate_study_specific_params(
            spec, raw, study_params
        )

    if mode == "formal_research":
        formal_validator = FORMAL_CONTRACT_VALIDATORS.get(spec.formal_contract_id or "")
        if formal_validator is None:
            raise WorkflowValidationError(
                f"Study {study_id!r} has no validator for registered formal contract "
                f"{spec.formal_contract_id!r}"
            )
        formal_validator(validated_study_params)

    return ValidatedRequest(
        study_id=study_id,
        spec=spec,
        profile=profile,
        mode=mode,
        data_rights_confirmed=data_rights,
        publish_results_confirmed=publish_rights,
        calendar=calendar_resolved,
        calendar_rel=cal_raw or None,
        calendar_sha256=calendar_sha,
        fixed_period=fixed_period,
        research_start=research_start,
        research_end=research_end,
        oos_start=oos_start,
        end=end,
        initial_capital=initial_capital,
        monthly_contribution=monthly_contribution,
        contribution_day=contribution_day,
        buy_fee_bps=buy_fee_bps,
        sell_fee_bps=sell_fee_bps,
        sell_tax_bps=sell_tax_bps,
        min_fee=min_fee,
        slippage_bps=slippage_bps,
        dividend_mode=dividend_mode,
        study_params=validated_study_params,
        execution_id=resolved_exec_id,
        retention_days=retention_days,
        artifact_prefix=artifact_prefix,
    )


def build_script_command(
    req: ValidatedRequest, *, repo_root: Path
) -> tuple[list[str], Path]:
    """Build exact subprocess argv delegating execution to the target research Script."""
    root_resolved = repo_root.resolve()
    output_dir = root_resolved / "outputs" / "local" / req.spec.asset / req.execution_id
    if req.study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        cmd = [
            "uv",
            "run",
            "--locked",
            "--project",
            "frameworks/selective-prediction",
            "--extra",
            "paper-simulation",
            "python",
            "-m",
            req.spec.script_module,
            "--as-of",
            req.study_params["as_of"],
            "--execution-id",
            req.execution_id,
            "--output",
            str(output_dir),
        ]
        if req.study_id == "core_rotation_paper_v2":
            cmd.extend(["--strategy-version", "v2"])
        if req.mode == "dry_run":
            cmd.append("--dry-run")
        else:
            cmd.extend(["--data-rights-confirmed", "--publish-results-confirmed"])
        return cmd, output_dir
    if req.study_id == "two_stage_study":
        sp = req.study_params
        cmd = [
            "uv",
            "run",
            "--locked",
            "python",
            "-m",
            req.spec.script_module,
            "--output",
            str(output_dir),
            "--instrument",
            str(sp["instrument"]),
            "--protocol",
            str(sp["protocol"]),
            "--execution-id",
            req.execution_id,
            "--seeds",
            str(sp["seeds"]),
            "--inference-batch-size",
            str(sp["inference_batch_size"]),
            "--m2-learning-rate",
            str(sp["m2_learning_rate"]),
            "--m2-weight-decay",
            str(sp["m2_weight_decay"]),
            "--bootstrap-resamples",
            str(sp["bootstrap_resamples"]),
        ]
        if req.mode == "dry_run":
            cmd.append("--dry-run")
        return cmd, output_dir
    if req.study_id == "vard_study":
        sp = req.study_params
        cmd = [
            "uv",
            "run",
            "--locked",
            "python",
            "-m",
            req.spec.script_module,
            "--output",
            str(output_dir),
            "--study-mode",
            str(sp["study_mode"]),
            "--execution-id",
            req.execution_id,
            "--seed",
            str(sp["seed"]),
            "--bootstrap-resamples",
            str(sp["bootstrap_resamples"]),
            "--workers",
            str(sp["workers"]),
        ]
        if req.mode == "dry_run":
            cmd.append("--dry-run")
        return cmd, output_dir
    if req.study_id == "shmm_study":
        sp = req.study_params
        cmd = [
            "uv",
            "run",
            "--locked",
            "python",
            "-m",
            req.spec.script_module,
            "--output",
            str(output_dir),
            "--research-start",
            req.research_start.isoformat(),
            "--research-end",
            req.research_end.isoformat(),
            "--oos-start",
            (req.oos_start or date(2020, 1, 1)).isoformat(),
            "--end",
            (req.end or date(2026, 12, 7)).isoformat(),
            "--seed",
            str(sp["seed"]),
            "--bootstrap-resamples",
            str(sp["bootstrap_resamples"]),
            "--workers",
            str(sp["workers"]),
        ]
        if sp.get("checkpoint_dir"):
            ckpt_path = (root_resolved / sp["checkpoint_dir"]).resolve()
            try:
                ckpt_path.relative_to(root_resolved)
            except ValueError as exc:
                raise WorkflowValidationError(
                    "checkpoint_dir resolves outside repository root"
                ) from exc
            cmd.extend(["--checkpoint-dir", str(ckpt_path)])
        if req.mode == "dry_run":
            cmd.append("--dry-run")
        return cmd, output_dir
    if req.study_id == "confidence_pilot":
        sp = req.study_params
        cmd = [
            "uv",
            "run",
            "--locked",
            "python",
            "-m",
            req.spec.script_module,
            "--output",
            str(output_dir),
            "--research-start",
            req.research_start.isoformat(),
            "--research-end",
            req.research_end.isoformat(),
            "--oos-start",
            (req.oos_start or date(2020, 1, 1)).isoformat(),
            "--end",
            (req.end or date(2026, 12, 7)).isoformat(),
            "--seed",
            str(sp["seed"]),
            "--random-control-draws",
            str(sp["random_control_draws"]),
            "--bootstrap-resamples",
            str(sp["bootstrap_resamples"]),
        ]
        if req.mode == "dry_run":
            cmd.append("--dry-run")
        return cmd, output_dir
    cmd: list[str] = [
        "uv",
        "run",
        "--locked",
        "python",
        "-m",
        req.spec.script_module,
        "--repo-root",
        str(root_resolved),
        "--profile",
        req.profile,
        "--execution-id",
        req.execution_id,
        "--initial-capital",
        str(req.initial_capital),
        "--contribution-amount",
        str(req.monthly_contribution),
        "--contribution-day",
        str(req.contribution_day),
        "--min-fee",
        str(req.min_fee),
        "--slippage-bps",
        str(req.slippage_bps),
        "--dividend-mode",
        req.dividend_mode,
    ]
    if req.fixed_period:
        cmd.append("--fixed-period")
    else:
        cmd.extend(
            [
                "--research-start",
                req.research_start.isoformat(),
                "--research-end",
                req.research_end.isoformat(),
            ]
        )
    if req.oos_start is not None:
        cmd.extend(["--start", req.oos_start.isoformat()])
    if req.end is not None:
        cmd.extend(["--end", req.end.isoformat()])
    if req.buy_fee_bps is not None:
        cmd.extend(["--buy-fee-bps", str(req.buy_fee_bps)])
    if req.sell_fee_bps is not None:
        cmd.extend(["--sell-fee-bps", str(req.sell_fee_bps)])
    if req.sell_tax_bps is not None:
        cmd.extend(["--sell-tax-bps", str(req.sell_tax_bps)])

    sp = req.study_params
    if req.study_id == "three_state_regime":
        cmd.extend(
            [
                "--sma-windows",
                str(sp["short_sma"]),
                str(sp["long_sma"]),
                "--buffer-pct",
                str(sp["buffer_pct"]),
            ]
        )
    elif req.study_id == "static_rebalancing":
        cmd.extend(
            [
                "--allocations",
                *sp["allocations"],
                "--rebalance-frequencies",
                *sp["rebalance_frequencies"],
                "--rebalance-timing",
                sp["rebalance_timing"],
                "--rebalance-tolerance",
                str(sp["rebalance_tolerance"]),
            ]
        )
    elif req.study_id == "volatility_targeting":
        cmd.extend(
            [
                "--target-volatilities",
                *(str(v) for v in sp["target_volatilities"]),
                "--lookback-windows",
                *(str(w) for w in sp["lookback_windows"]),
                "--rebalance-frequencies",
                *sp["rebalance_frequencies"],
                "--rebalance-timing",
                sp["rebalance_timing"],
                "--rebalance-tolerance",
                str(sp["rebalance_tolerance"]),
            ]
        )
        controls = set(sp["controls"])
        if "static" not in controls:
            cmd.append("--skip-static-controls")
        if "us_10bps" not in controls:
            cmd.append("--skip-us-cost-sensitivity")
        if "three_state" not in controls:
            cmd.append("--skip-three-state")
        if "voo" not in controls:
            cmd.append("--skip-voo")
    elif req.study_id == "gradual_sma":
        cmd.extend(
            [
                "--sma-pairs",
                *sp["sma_pairs"],
                "--bandwidths",
                *(str(b) for b in sp["bandwidths"]),
                "--policy-modes",
                *sp["policy_modes"],
                "--rebalance-frequencies",
                *sp["rebalance_frequencies"],
                "--rebalance-timing",
                sp["rebalance_timing"],
                "--rebalance-tolerance",
                str(sp["rebalance_tolerance"]),
            ]
        )
        controls = set(sp["controls"])
        if "static" not in controls:
            cmd.append("--skip-static-controls")
        if "us_10bps" not in controls:
            cmd.append("--skip-us-cost-sensitivity")
        if "three_state" not in controls:
            cmd.append("--skip-three-state")
        if "vt" not in controls:
            cmd.append("--skip-vt")
        if "voo" not in controls:
            cmd.append("--skip-voo")

    if req.calendar is not None:
        assert req.calendar_sha256 is not None
        cmd.extend(
            [
                "--calendar",
                str(req.calendar),
                "--calendar-sha256",
                req.calendar_sha256,
            ]
        )
    else:
        cmd.append("--exploratory-union")

    if req.mode == "dry_run":
        cmd.append("--dry-run")
    else:
        cmd.append("--data-rights-confirmed")
    return cmd, output_dir


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise OutputIntegrityError(f"Missing required JSON output: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OutputIntegrityError(f"Invalid JSON output {path}: {exc}") from exc


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise OutputIntegrityError(f"Missing required CSV output: {path}")
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, csv.Error) as exc:
        raise OutputIntegrityError(f"Invalid CSV output {path}: {exc}") from exc
    if not rows:
        raise OutputIntegrityError(f"CSV output is empty: {path}")
    return rows


def _require_nonempty_csv(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise OutputIntegrityError(f"Missing or empty CSV artifact: {path}")


def _selected_profiles(req: ValidatedRequest) -> tuple[str, ...]:
    return tuple(PROFILES) if req.profile == "all" else (req.profile,)


def _expected_cost_scenarios(req: ValidatedRequest) -> list[tuple[str, str]]:
    selected = _selected_profiles(req)
    controls = set(req.study_params.get("controls", ()))
    scenarios = [("primary", prof) for prof in selected]
    if "us_10bps" in controls:
        scenarios.extend(
            [("us_10bps", prof) for prof in selected if prof in ("spy_2x", "spy_3x")]
        )
    return scenarios


def _verify_paper_comparisons(data, req, first, last):
    """Reconcile report rows with verified ledgers without re-running the strategy."""
    key_fields = ("strategy", "instrument", "entry_date", "exit_date")

    def key(row):
        return tuple(row[field] for field in key_fields)

    def numeric(row, field):
        value = float(row[field])
        if not math.isfinite(value):
            raise ValueError(f"non-finite VOO comparison field: {field}")
        return value

    def equal(a, b):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-7)

    v2 = req.study_id == "core_rotation_paper_v2"
    closed = {key(row): row for row in data["recent_closed_trades.csv"]}
    trades = {key(row): row for row in data["recent_trade_relative.csv"]}
    if (
        len(closed) != len(data["recent_closed_trades.csv"])
        or len(trades) != len(data["recent_trade_relative.csv"])
        or set(closed) != set(trades)
    ):
        raise ValueError("relative trade comparison keys do not match closed trades")
    buy_rate = (req.buy_fee_bps + req.slippage_bps) / 10000
    sell_rate = (req.sell_fee_bps + req.sell_tax_bps + req.slippage_bps) / 10000
    for trade_key, row in trades.items():
        original = closed[trade_key]
        a, b = (date.fromisoformat(row[k]) for k in ("entry_date", "exit_date"))
        if (
            not first <= a <= b <= last
            or row["provider_symbol"] != original["provider_symbol"]
            or row["method"]
            != (
                "isolated_fully_voo_funded_price_only_open"
                if v2
                else "isolated_fully_voo_funded"
            )
        ):
            raise ValueError("invalid relative trade identity or timing")
        vals = {
            k: numeric(row, k)
            for k in row
            if k
            not in (
                "strategy",
                "instrument",
                "provider_symbol",
                "entry_date",
                "exit_date",
                "method",
            )
        }
        entry = numeric(original, "entry_notional")
        exit_notional = numeric(original, "exit_notional")
        initial = vals["initial_voo_value"]
        entry_price = vals["voo_entry_price"]
        exit_price = vals["voo_exit_price"]
        retention_factor = vals["voo_dividend_factor"]
        exit_factor = vals["voo_exit_dividend_factor"]
        repurchase = (exit_notional - vals["stock_sell_cost"]) / (1.0 + buy_rate)
        if (
            initial <= 0
            or entry_price <= 0
            or exit_price <= 0
            or retention_factor < 1.0
            or exit_factor < 1.0
            or exit_factor > retention_factor + 1e-9
            or vals["stock_dividend_cash"] < 0
            or vals["stock_dividend_voo_shares_at_exit"] < 0
            or (
                vals["stock_dividend_cash"] == 0
                and vals["stock_dividend_voo_shares_at_exit"] != 0
            )
        ):
            raise ValueError("invalid relative trade funding or dividend values")
        if v2 and (
            retention_factor != 1.0
            or exit_factor != 1.0
            or vals["stock_dividend_cash"] != 0.0
            or vals["stock_dividend_voo_shares_at_exit"] != 0.0
        ):
            raise ValueError("V2 report must be strictly price-only")
        expected = {
            "stock_net_return": numeric(original, "net_return"),
            "stock_buy_cost": entry * buy_rate,
            "stock_sell_cost": exit_notional * sell_rate,
            "initial_voo_value": entry * (1.0 + buy_rate) / (1.0 - sell_rate),
            "voo_sale_cost": initial * sell_rate,
            "voo_buy_cost": repurchase * buy_rate,
            "total_conversion_cost": (
                numeric(original, "total_cost")
                + vals["voo_sale_cost"]
                + vals["voo_buy_cost"]
            ),
            "retained_voo_shares": initial / entry_price * retention_factor,
            "rotated_voo_shares": (
                repurchase / exit_price * exit_factor
                + vals["stock_dividend_voo_shares_at_exit"]
            ),
            "delta_voo_shares": vals["rotated_voo_shares"]
            - vals["retained_voo_shares"],
            "hold_ending_value": vals["retained_voo_shares"] * exit_price,
            "rotation_ending_value": vals["rotated_voo_shares"] * exit_price,
            "net_rotation_return": vals["rotation_ending_value"] / initial - 1.0,
            "voo_total_return": vals["hold_ending_value"] / initial - 1.0,
            "net_excess_return": vals["net_rotation_return"] - vals["voo_total_return"],
            "excess_pnl_usd": vals["delta_voo_shares"] * exit_price,
        }
        if any(not equal(vals[k], value) for k, value in expected.items()):
            raise ValueError(
                "relative trade cost, share or return reconciliation mismatch"
            )

    metrics = {row["strategy"]: row for row in data["metrics.csv"]}
    comparisons = data["portfolio_comparison.csv"]
    if len(comparisons) != len(metrics) or {
        row["strategy"] for row in comparisons
    } != set(metrics):
        raise ValueError("incomplete portfolio VOO comparisons")
    benchmark = None
    for row in comparisons:
        strat = row["strategy"]
        metric = metrics[strat]
        vals = {k: numeric(row, k) for k in row if k != "strategy"}
        price = vals["voo_final_price"]
        equity = vals["voo_final_equity"]
        common = tuple(
            vals[k]
            for k in (
                "voo_twr",
                "voo_mdd",
                "voo_final_equity",
                "voo_final_price",
                "voo_equivalent_shares",
                "voo_total_cost",
            )
        )
        if benchmark is None:
            benchmark = common
        if (
            price <= 0
            or equity <= 0
            or not -1.0 <= vals["voo_mdd"] <= 0.0
            or not all(equal(a, b) for a, b in zip(benchmark, common, strict=True))
        ):
            raise ValueError("inconsistent portfolio VOO baseline")
        for holding in data["final_holdings.csv"]:
            if (
                holding["strategy"] == strat
                and holding["instrument"] == "VOO"
                and not equal(price, numeric(holding, "market_price"))
            ):
                raise ValueError("portfolio VOO final price mismatch with holdings")
        expected = {
            "strategy_twr": numeric(metric, "twr"),
            "strategy_mdd": numeric(metric, "mdd"),
            "strategy_final_equity": numeric(metric, "final_equity"),
            "strategy_total_cost": numeric(metric, "total_transaction_cost"),
            "voo_twr": equity / req.initial_capital - 1.0,
            "voo_total_cost": req.initial_capital * buy_rate / (1.0 + buy_rate),
            "excess_twr": vals["strategy_twr"] - vals["voo_twr"],
            "mdd_difference": vals["strategy_mdd"] - vals["voo_mdd"],
            "equity_difference": vals["strategy_final_equity"] - equity,
            "strategy_voo_equivalent_shares": vals["strategy_final_equity"] / price,
            "voo_equivalent_shares": equity / price,
            "voo_equivalent_share_difference": vals["equity_difference"] / price,
            "cost_difference": vals["strategy_total_cost"] - vals["voo_total_cost"],
        }
        if any(not equal(vals[k], value) for k, value in expected.items()):
            raise ValueError("portfolio VOO comparison reconciliation mismatch")


def _verify_paper_outputs(req: ValidatedRequest, output_dir: Path) -> dict[str, Any]:
    fields = {
        "recent_trades.csv": {
            "strategy",
            "instrument",
            "provider_symbol",
            "decision_date",
            "execution_date",
            "side",
            "quantity_delta",
            "execution_price",
            "notional",
            "fee_amount",
            "slippage_amount",
            "tax_amount",
            "reason",
        },
        "recent_closed_trades.csv": {
            "strategy",
            "instrument",
            "provider_symbol",
            "decision_date",
            "entry_date",
            "exit_date",
            "holding_days",
            "entry_price",
            "exit_price",
            "entry_notional",
            "exit_notional",
            "gross_pnl",
            "net_pnl",
            "gross_return",
            "net_return",
            "total_cost",
            "exit_reason",
        },
        "open_positions.csv": {
            "strategy",
            "instrument",
            "provider_symbol",
            "entry_date",
            "quantity",
            "entry_price",
            "market_price",
            "actual_weight",
            "holding_sessions",
        },
        "recent_trade_relative.csv": {
            "strategy",
            "instrument",
            "provider_symbol",
            "entry_date",
            "exit_date",
            "method",
            "stock_net_return",
            "stock_dividend_cash",
            "stock_dividend_voo_shares_at_exit",
            "voo_entry_price",
            "voo_exit_price",
            "voo_dividend_factor",
            "voo_exit_dividend_factor",
            "initial_voo_value",
            "stock_buy_cost",
            "stock_sell_cost",
            "voo_sale_cost",
            "voo_buy_cost",
            "total_conversion_cost",
            "retained_voo_shares",
            "rotated_voo_shares",
            "delta_voo_shares",
            "hold_ending_value",
            "rotation_ending_value",
            "net_rotation_return",
            "voo_total_return",
            "net_excess_return",
            "excess_pnl_usd",
        },
        "portfolio_comparison.csv": {
            "strategy",
            "strategy_twr",
            "voo_twr",
            "excess_twr",
            "strategy_mdd",
            "voo_mdd",
            "mdd_difference",
            "strategy_final_equity",
            "voo_final_equity",
            "equity_difference",
            "voo_final_price",
            "strategy_voo_equivalent_shares",
            "voo_equivalent_shares",
            "voo_equivalent_share_difference",
            "strategy_total_cost",
            "voo_total_cost",
            "cost_difference",
        },
        "final_holdings.csv": {
            "strategy",
            "valuation_date",
            "instrument",
            "provider_symbol",
            "asset_type",
            "quantity",
            "market_price",
            "market_value",
            "actual_weight",
            "entry_date",
            "entry_price",
        },
        "metrics.csv": {
            "strategy",
            "position_weight",
            "final_equity",
            "twr",
            "cagr",
            "mdd",
            "total_transaction_cost",
            "trade_count",
            "recent_fill_count",
            "recent_stock_entry_count",
            "recent_closed_trade_count",
            "open_stock_count",
        },
    }
    files = set(fields) | {"run.json", "checksums.json"}
    if {p.name for p in output_dir.iterdir()} != files or any(
        not (output_dir / f).is_file() for f in files
    ):
        raise OutputIntegrityError("Unexpected or missing paper simulation outputs")
    checks = _read_json(output_dir / "checksums.json")
    if not isinstance(checks, dict) or set(checks) != files - {"checksums.json"}:
        raise OutputIntegrityError("Paper simulation checksum coverage mismatch")
    for f, digest in checks.items():
        if not isinstance(digest, str) or _sha256_file(output_dir / f) != digest:
            raise OutputIntegrityError(f"Paper simulation checksum mismatch: {f}")
    run = _read_json(output_dir / "run.json")
    weights = {"S2": 0.20, "S3": 0.15, "S4": 0.25}
    v2 = req.study_id == "core_rotation_paper_v2"
    if v2:
        weights = {f"{key}-V2": weight for key, weight in weights.items()}
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.core_stock_rotation_study",
            "--list-universe",
            "U85",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=True,
    )
    members = {"VOO", "SPY"} | set(json.loads(proc.stdout))
    mapping = {
        sym: {"BRK.B": "BRK-B", "CTL": "LUMN", "PCLN": "BKNG"}.get(sym, sym)
        for sym in members
    }
    try:
        if (
            run["execution_id"] != req.execution_id
            or run["as_of"] != req.study_params["as_of"]
            or run["classification"] != "rolling_historical_paper_simulation"
            or run["strategies"] != weights
            or set(run["members"]) != members
            or run["member_count"] != 87
            or run["request_start"] != req.research_start.isoformat()
        ):
            raise ValueError("run identity, dates, strategy or members mismatch")
        if v2:
            expected_parameters = {
                "universe": "U85",
                "drawdown_threshold": 0.15,
                "take_profit_pct": 0.05,
                "stop_loss_pct": 0.08,
                "max_holding_days": 20,
                "max_positions": 3,
                "close_signal_policy": "dd_once_window10",
                "fee_bps": 5,
                "slippage_bps": 5,
                "initial_capital": 100000,
                "apply_splits": False,
                "strategy_version": "v2",
                "drawdown_price": "stock_voo_ratio_running_ath",
                "ranking": "absolute_drawdown_desc_ticker_asc",
                "exit_timing": "close_signal_next_open",
                "dividend_timing": "none",
                "price_basis": "vendor_adjusted_open_close_price_only",
                "signal_lock_sessions": 10,
            }
            if run["parameters"] != expected_parameters:
                raise ValueError("incorrect fixed V2 strategy/accounting parameters")
        first, last, report = (
            date.fromisoformat(run[key])
            for key in ("first_session", "last_session", "report_start")
        )
        if (
            not (req.research_start <= first <= report <= last <= req.research_end)
            or run["session_count"] < 61
        ):
            raise ValueError("invalid window")
        if any(
            row["rows"] != run["session_count"]
            or row["provider_symbol"] != mapping[sym]
            or not SHA256_RE.fullmatch(row["sha256"])
            for sym, row in run["members"].items()
        ):
            raise ValueError("invalid member integrity")
        if not SHA256_RE.fullmatch(run["calendar"]["sessions_sha256"]):
            raise ValueError("invalid calendar hash")
        data = {}
        for name, expected_fields in fields.items():
            with (output_dir / name).open(newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                if set(reader.fieldnames or ()) != expected_fields:
                    raise ValueError(f"invalid CSV schema: {name}")
                data[name] = list(reader)
        metrics = data["metrics.csv"]
        if len(metrics) != 3 or {m["strategy"] for m in metrics} != set(weights):
            raise ValueError("incomplete strategy metrics")
        for name, date_field in (
            ("recent_trades.csv", "execution_date"),
            ("recent_closed_trades.csv", "exit_date"),
            ("open_positions.csv", "entry_date"),
        ):
            for row in data[name]:
                d = date.fromisoformat(row[date_field])
                if (
                    row["strategy"] not in weights
                    or row["instrument"] not in mapping
                    or row["instrument"] == "SPY"
                    or row["provider_symbol"] != mapping[row["instrument"]]
                    or not (first <= d <= last)
                    or (name != "open_positions.csv" and d < report)
                    or (
                        name == "recent_trades.csv"
                        and (
                            row["side"] not in ("buy", "sell")
                            or date.fromisoformat(row["decision_date"]) > d
                        )
                    )
                ):
                    raise ValueError(f"invalid reported row in {name}")
        holding_rows = data["final_holdings.csv"]
        holding_keys = {(r["strategy"], r["instrument"]) for r in holding_rows}
        if len(holding_keys) != len(holding_rows) or {
            r["strategy"] for r in holding_rows
        } != set(weights):
            raise ValueError("duplicate or missing final holdings")
        for metric in metrics:
            strategy = metric["strategy"]
            if v2 and float(metric["position_weight"]) != weights[strategy]:
                raise ValueError("V2 weight mismatch")
            holdings = [r for r in holding_rows if r["strategy"] == strategy]
            equity = float(metric["final_equity"])
            if not math.isfinite(equity) or equity <= 0.0:
                raise ValueError("invalid final holdings equity")
            cash_rows = [r for r in holdings if r["instrument"] == "CASH"]
            if len(cash_rows) != 1:
                raise ValueError("exactly one cash holding is required")
            open_stocks = {
                r["instrument"]: r
                for r in data["open_positions.csv"]
                if r["strategy"] == strategy
            }
            if {
                r["instrument"]
                for r in holdings
                if r["instrument"] not in ("VOO", "CASH")
            } != set(open_stocks):
                raise ValueError("final stock holdings do not match open positions")
            for holding in holdings:
                symbol = holding["instrument"]
                value = float(holding["market_value"])
                weight = float(holding["actual_weight"])
                if (
                    date.fromisoformat(holding["valuation_date"]) != last
                    or not math.isfinite(value)
                    or not math.isfinite(weight)
                    or not math.isclose(
                        weight, value / equity, rel_tol=1e-9, abs_tol=1e-8
                    )
                ):
                    raise ValueError("invalid final holding valuation or weight")
                if symbol == "CASH":
                    if (
                        holding["asset_type"] != "cash"
                        or value < -1e-6
                        or any(
                            holding[k]
                            for k in (
                                "provider_symbol",
                                "quantity",
                                "market_price",
                                "entry_date",
                                "entry_price",
                            )
                        )
                    ):
                        raise ValueError("invalid cash holding")
                    continue
                if (
                    symbol not in mapping
                    or symbol == "SPY"
                    or holding["provider_symbol"] != mapping[symbol]
                    or holding["asset_type"] != ("core" if symbol == "VOO" else "stock")
                ):
                    raise ValueError("invalid final holding instrument")
                quantity = float(holding["quantity"])
                price = float(holding["market_price"])
                if (
                    not math.isfinite(quantity)
                    or not math.isfinite(price)
                    or quantity <= 0
                    or price <= 0
                    or not math.isclose(
                        value, quantity * price, rel_tol=1e-9, abs_tol=1e-6
                    )
                ):
                    raise ValueError(
                        "final holding value does not match quantity and price"
                    )
                if holding["entry_date"] and not (
                    first <= date.fromisoformat(holding["entry_date"]) <= last
                ):
                    raise ValueError("invalid final holding entry date")
                if holding["entry_price"] and (
                    not math.isfinite(float(holding["entry_price"]))
                    or float(holding["entry_price"]) <= 0
                ):
                    raise ValueError("invalid final holding entry price")
                if symbol in open_stocks:
                    opened = open_stocks[symbol]
                    for field in ("quantity", "market_price", "actual_weight"):
                        if not math.isclose(
                            float(holding[field]),
                            float(opened[field]),
                            rel_tol=1e-9,
                            abs_tol=1e-8,
                        ):
                            raise ValueError(
                                "final holding does not match open position"
                            )
                    if (
                        holding["entry_date"] != opened["entry_date"]
                        or holding["entry_price"] != opened["entry_price"]
                    ):
                        raise ValueError(
                            "final holding entry does not match open position"
                        )
            if not math.isclose(
                sum(float(r["market_value"]) for r in holdings),
                equity,
                rel_tol=1e-9,
                abs_tol=1e-6,
            ) or not math.isclose(
                sum(float(r["actual_weight"]) for r in holdings),
                1.0,
                rel_tol=1e-9,
                abs_tol=1e-8,
            ):
                raise ValueError("final holdings do not reconcile to final equity")
        for metric in metrics:
            strategy = metric["strategy"]
            fills = [r for r in data["recent_trades.csv"] if r["strategy"] == strategy]
            if float(metric["position_weight"]) != weights[strategy] or int(
                metric["recent_fill_count"]
            ) != len(fills):
                raise ValueError("strategy weight or recent fill count mismatch")
            if int(metric["recent_stock_entry_count"]) != sum(
                r["instrument"] != "VOO" and r["side"] == "buy" for r in fills
            ):
                raise ValueError("recent stock entries mismatch")
            for key, name in (
                ("recent_closed_trade_count", "recent_closed_trades.csv"),
                ("open_stock_count", "open_positions.csv"),
            ):
                if int(metric[key]) != sum(
                    r["strategy"] == strategy for r in data[name]
                ):
                    raise ValueError(f"{key} mismatch")
        _verify_paper_comparisons(data, req, first, last)
    except (KeyError, TypeError, ValueError) as exc:
        raise OutputIntegrityError(f"Invalid paper simulation outputs: {exc}") from exc
    top = {
        name: {
            "sha256": _sha256_file(output_dir / name),
            "size_bytes": (output_dir / name).stat().st_size,
        }
        for name in sorted(files)
    }
    return {
        "study_id": req.study_id,
        "row_count": len(metrics),
        "comparison_count": len(data["portfolio_comparison.csv"]),
        "subruns": {
            m["strategy"]: {"recent_fill_count": int(m["recent_fill_count"])}
            for m in metrics
        },
        "total_output_files": len(top),
        "output_files": top,
    }


def _render_paper_summary(req, output_dir, verification, commit):
    run = _read_json(output_dir / "run.json")
    metrics = {
        row["strategy"]: row for row in _read_csv_rows(output_dir / "metrics.csv")
    }
    holdings = _read_csv_rows(output_dir / "final_holdings.csv")
    comparisons = {
        row["strategy"]: row
        for row in _read_csv_rows(output_dir / "portfolio_comparison.csv")
    }
    v2 = req.study_id == "core_rotation_paper_v2"
    strategies = ("S2-V2", "S3-V2", "S4-V2") if v2 else ("S2", "S3", "S4")
    benchmark = comparisons[strategies[0]]
    with (output_dir / "recent_trade_relative.csv").open(
        newline="", encoding="utf-8"
    ) as f:
        relative = list(csv.DictReader(f))
    with (output_dir / "recent_trades.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    lines = [
        "## U85 rolling paper simulation — S2-V2 / S3-V2 / S4-V2 (price-only)"
        if v2
        else "## U85 rolling paper simulation — S2 / S3 / S4",
        "",
        f"- Execution: `{req.execution_id}`; commit: `{commit or 'unknown'}`",
        f"- Six-month replay: {run['first_session']} through {run['last_session']} ({run['session_count']} sessions)",
        f"- Recent trade report: {run['report_start']} through {run['last_session']} (execution dates)",
        f"- Source: {run['provider']}; {run['member_count']} verified input members; raw market data not retained",
        *[f"- {item}" for item in run["limitations"]],
        "",
        "### VOO Buy & Hold baseline — same six-month window",
        "",
        "| TWR | MDD | Final equity (USD) | VOO-equivalent shares | Total costs (USD) |",
        "| ---: | ---: | ---: | ---: | ---: |",
        f"| {float(benchmark['voo_twr']):.2%} | {float(benchmark['voo_mdd']):.2%} | {float(benchmark['voo_final_equity']):,.2f} | {float(benchmark['voo_equivalent_shares']):.4f} | {float(benchmark['voo_total_cost']):,.2f} |",
    ]
    for strategy in strategies:
        m = metrics[strategy]
        c = comparisons[strategy]
        lines.extend(
            [
                "",
                f"### {strategy} — {float(m['position_weight']):.0%} × 3",
                "",
                "| Six-month TWR | MDD | Final equity (USD) | Recent fills | Stock buys | Closed trips | Open stocks |",
                "| ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
                f"| {float(m['twr']):.2%} | {float(m['mdd']):.2%} | {float(m['final_equity']):,.2f} | {m['recent_fill_count']} | {m['recent_stock_entry_count']} | {m['recent_closed_trade_count']} | {m['open_stock_count']} |",
                "",
                "#### Relative to VOO Buy & Hold",
                "",
                "| TWR difference (pp) | MDD difference (pp) | Equity difference (USD) | Equivalent shares | Share difference | Cost difference (USD) |",
                "| ---: | ---: | ---: | ---: | ---: | ---: |",
                f"| {100 * float(c['excess_twr']):+.2f} | {100 * float(c['mdd_difference']):+.2f} | {float(c['equity_difference']):+,.2f} | {float(c['strategy_voo_equivalent_shares']):.4f} | {float(c['voo_equivalent_share_difference']):+.4f} | {float(c['cost_difference']):+,.2f} |",
                "",
                f"#### Final holdings — {run['last_session']} close (simulated)",
                "",
                "| Symbol | Asset | Shares | Entry date | Entry price (USD) | Last price (USD) | Value (USD) | Weight |",
                "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for holding in holdings:
            if holding["strategy"] != strategy:
                continue
            symbol = holding["provider_symbol"] or holding["instrument"]
            shares = (
                f"{float(holding['quantity']):,.4f}" if holding["quantity"] else "—"
            )
            entry = (
                f"{float(holding['entry_price']):,.4f}"
                if holding["entry_price"]
                else "—"
            )
            price = (
                f"{float(holding['market_price']):,.4f}"
                if holding["market_price"]
                else "—"
            )
            lines.append(
                f"| {symbol} | {holding['asset_type']} | {shares} | {holding['entry_date'] or '—'} | {entry} | {price} | {float(holding['market_value']):,.2f} | {float(holding['actual_weight']):.2%} |"
            )
        lines.extend(
            [
                "",
                "#### Recent simulated fills (including VOO transfers)",
                "",
                "| Date | Symbol | Side | Quantity | Simulated price (USD) | Reason |",
                "| --- | --- | --- | ---: | ---: | --- |",
            ]
        )
        strategy_rows = [r for r in rows if r["strategy"] == strategy]
        for row in strategy_rows:
            lines.append(
                f"| {row['execution_date']} | {row['provider_symbol']} | {row['side']} | {float(row['quantity_delta']):.4f} | {float(row['execution_price']):.4f} | {row['reason']} |"
            )
        if not strategy_rows:
            lines.extend(["", "No simulated fills in the recent reporting window."])
        lines.extend(
            [
                "",
                "#### VOO-relative closed trades (isolated, fully VOO-funded)",
                "",
                "| Symbol | Entry | Exit | Net stock return | Net rotation return | VOO total return | Net excess (pp) | Share difference | Stock dividends (USD) | Four-leg costs (USD) | Excess (USD) |",
                "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        paired = [r for r in relative if r["strategy"] == strategy]
        for row in paired:
            lines.append(
                f"| {row['provider_symbol']} | {row['entry_date']} | {row['exit_date']} | {float(row['stock_net_return']):.2%} | {float(row['net_rotation_return']):.2%} | {float(row['voo_total_return']):.2%} | {100 * float(row['net_excess_return']):+.2f} | {float(row['delta_voo_shares']):+.4f} | {float(row['stock_dividend_cash']):,.2f} | {float(row['total_conversion_cost']):,.2f} | {float(row['excess_pnl_usd']):+,.2f} |"
            )
        if not paired:
            lines.extend(["", "No closed stock trades in the recent reporting window."])
    lines.extend(
        [
            "",
            "Download the run artifact for complete trade, holdings, VOO-relative and portfolio comparison CSVs.",
            "",
            f"- Trade CSV SHA-256: `{verification['output_files']['recent_trades.csv']['sha256']}`",
            f"- Holdings CSV SHA-256: `{verification['output_files']['final_holdings.csv']['sha256']}`",
            f"- VOO-relative CSV SHA-256: `{verification['output_files']['recent_trade_relative.csv']['sha256']}`",
            f"- Portfolio comparison CSV SHA-256: `{verification['output_files']['portfolio_comparison.csv']['sha256']}`",
            "- Historical simulation only; not a forward OOS test or live order.",
        ]
    )
    return "\n".join(lines) + "\n"


def verify_study_outputs(req: ValidatedRequest, output_dir: Path) -> dict[str, Any]:
    """Verify completeness, row consistency, and internal SHA-256 integrity of outputs."""
    if not output_dir.is_dir():
        raise OutputIntegrityError(f"Study output directory missing: {output_dir}")

    subruns: dict[str, Any] = {}
    if req.study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        return _verify_paper_outputs(req, output_dir)
    if req.study_id == "two_stage_study":
        required_files = (
            "predictions.csv",
            "outcomes.csv",
            "risk_coverage_metrics.csv",
            "causal_selection_metrics.csv",
            "economic_diagnostics.csv",
            "hypotheses.json",
            "fold_diagnostics.csv",
            "canonical_hashes.json",
            "run.json",
            "checksums.json",
            "script_run.json",
        )
        missing = [f for f in required_files if not (output_dir / f).is_file()]
        if missing:
            raise OutputIntegrityError(
                f"two_stage_study missing required output(s): {missing}"
            )
        checksums = _read_json(output_dir / "checksums.json")
        for fname, expected_sha in checksums.items():
            fpath = output_dir / fname
            if not fpath.is_file():
                raise OutputIntegrityError(
                    f"checksums.json references missing file: {fname}"
                )
            actual_sha = _sha256_file(fpath)
            if actual_sha != expected_sha:
                raise OutputIntegrityError(
                    f"SHA-256 mismatch for {fname}: expected {expected_sha}, got {actual_sha}"
                )
        pred_rows = _read_csv_rows(output_dir / "predictions.csv")
        if not pred_rows:
            raise OutputIntegrityError("predictions.csv is empty")
        top_files: dict[str, dict[str, Any]] = {}
        for fpath in sorted(output_dir.iterdir()):
            if fpath.is_file() and fpath.name != "workflow_manifest.json":
                top_files[fpath.name] = {
                    "sha256": _sha256_file(fpath),
                    "size_bytes": fpath.stat().st_size,
                }
        return {
            "study_id": req.study_id,
            "row_count": len(pred_rows),
            "comparison_count": 9,
            "total_output_files": len(top_files),
            "output_files": top_files,
            "subruns": subruns,
            "file_count": len(top_files),
            "files": top_files,
            "predictions_rows": len(pred_rows),
        }
    if req.study_id == "vard_study":
        required_files = (
            "predictions.csv",
            "outcomes.csv",
            "selections.csv",
            "hypotheses.json",
            "prediction_metrics.json",
            "calibration.json",
            "volatility_control.json",
            "economic_value.json",
            "random_controls.json",
            "paper_diagnostics.json",
            "canonical_hashes.json",
            "fit_evidence.json",
            "run.json",
            "checksums.json",
            "script_run.json",
        )
        missing = [f for f in required_files if not (output_dir / f).is_file()]
        if missing:
            raise OutputIntegrityError(
                f"vard_study missing required output(s): {missing}"
            )
        checksums = _read_json(output_dir / "checksums.json")
        for fname, expected_sha in checksums.items():
            fpath = output_dir / fname
            if not fpath.is_file():
                raise OutputIntegrityError(
                    f"checksums.json references missing file: {fname}"
                )
            actual_sha = _sha256_file(fpath)
            if actual_sha != expected_sha:
                raise OutputIntegrityError(
                    f"SHA-256 mismatch for {fname}: expected {expected_sha}, got {actual_sha}"
                )
        pred_rows = _read_csv_rows(output_dir / "predictions.csv")
        if not pred_rows:
            raise OutputIntegrityError("predictions.csv is empty")
        top_files: dict[str, dict[str, Any]] = {}
        for fpath in sorted(output_dir.iterdir()):
            if fpath.is_file() and fpath.name != "workflow_manifest.json":
                top_files[fpath.name] = {
                    "sha256": _sha256_file(fpath),
                    "size_bytes": fpath.stat().st_size,
                }
        return {
            "study_id": req.study_id,
            "file_count": len(top_files),
            "files": top_files,
            "subruns": subruns,
            "prediction_rows": len(pred_rows),
        }
    if req.study_id == "shmm_study":
        required_files = (
            "predictions.csv",
            "outcomes.csv",
            "risk_coverage_metrics.csv",
            "common_coverage_comparison.csv",
            "fold_diagnostics.csv",
            "h04_state_risk.json",
            "h05_market_state.json",
            "state_stability.json",
            "hypotheses.json",
            "canonical_hashes.json",
            "run.json",
            "checksums.json",
            "script_run.json",
        )
        missing = [f for f in required_files if not (output_dir / f).is_file()]
        if missing:
            raise OutputIntegrityError(
                f"shmm_study missing required output(s): {missing}"
            )
        checksums = _read_json(output_dir / "checksums.json")
        files_map = checksums.get("files", checksums)
        for fname, expected_sha in files_map.items():
            fpath = output_dir / fname
            if not fpath.is_file():
                raise OutputIntegrityError(
                    f"checksums.json references missing file: {fname}"
                )
            actual_sha = _sha256_file(fpath)
            if actual_sha != expected_sha:
                raise OutputIntegrityError(
                    f"SHA-256 mismatch for {fname}: expected {expected_sha}, got {actual_sha}"
                )
        rc_rows = _read_csv_rows(output_dir / "risk_coverage_metrics.csv")
        if not rc_rows:
            raise OutputIntegrityError("risk_coverage_metrics.csv is empty")
        top_files: dict[str, dict[str, Any]] = {}
        for fpath in sorted(output_dir.iterdir()):
            if fpath.is_file() and fpath.name != "workflow_manifest.json":
                top_files[fpath.name] = {
                    "sha256": _sha256_file(fpath),
                    "size_bytes": fpath.stat().st_size,
                }
        return {
            "study_id": req.study_id,
            "file_count": len(top_files),
            "files": top_files,
            "subruns": subruns,
            "risk_coverage_rows": len(rc_rows),
        }
    if req.study_id == "confidence_pilot":
        required_files = (
            "predictions.csv",
            "outcomes.csv",
            "case_decisions.csv",
            "calibration_scores.csv",
            "case_metrics.csv",
            "block_diagnostics.csv",
            "return_distributions.csv",
            "risk_coverage.json",
            "random_controls.json",
            "hypotheses.json",
            "run.json",
            "checksums.json",
            "script_run.json",
        )
        missing = [f for f in required_files if not (output_dir / f).is_file()]
        if missing:
            raise OutputIntegrityError(
                f"confidence_pilot missing required output(s): {missing}"
            )
        checksums = _read_json(output_dir / "checksums.json")
        for fname, expected_sha in checksums.items():
            fpath = output_dir / fname
            if not fpath.is_file():
                raise OutputIntegrityError(
                    f"checksums.json references missing file: {fname}"
                )
            actual_sha = _sha256_file(fpath)
            if actual_sha != expected_sha:
                raise OutputIntegrityError(
                    f"SHA-256 mismatch for {fname}: expected {expected_sha}, got {actual_sha}"
                )
        case_rows = _read_csv_rows(output_dir / "case_metrics.csv")
        if not case_rows:
            raise OutputIntegrityError("case_metrics.csv is empty")
        top_files: dict[str, dict[str, Any]] = {}
        for name in required_files:
            fpath = output_dir / name
            top_files[name] = {
                "sha256": _sha256_file(fpath),
                "bytes": fpath.stat().st_size,
            }
        total_files = sum(1 for p in output_dir.rglob("*") if p.is_file())
        return {
            "study_id": req.study_id,
            "row_count": len(case_rows),
            "comparison_count": 3,
            "total_output_files": total_files,
            "output_files": top_files,
            "subruns": subruns,
        }
    if req.study_id == "three_state_regime":
        run_doc = _read_json(output_dir / "run.json")
        comp_doc = _read_json(output_dir / "comparison.json")
        script_run = _read_json(output_dir / "script_run.json")
        metrics_rows = _read_csv_rows(output_dir / "metrics.csv")
        expected_strats = {
            "base_buy_and_hold",
            "static_75_25_buy_and_hold",
            "static_50_50_buy_and_hold",
            "static_25_75_buy_and_hold",
            "leveraged_buy_and_hold",
            "three_state_regime",
        }
        periods = comp_doc.get("periods", {})
        if not periods:
            raise OutputIntegrityError("comparison.json contains no evaluation periods")
        for pname, block in periods.items():
            if set(block.get("metrics", {})) != expected_strats:
                raise OutputIntegrityError(
                    f"Unexpected strategies in comparison.json period {pname}"
                )
        if len(metrics_rows) != len(expected_strats) * len(periods):
            raise OutputIntegrityError(
                f"metrics.csv row count {len(metrics_rows)} != {len(expected_strats) * len(periods)}"
            )
        for strat in sorted(expected_strats):
            _require_nonempty_csv(output_dir / f"{strat}_equity.csv")
            _require_nonempty_csv(output_dir / f"{strat}_trades.csv")
        subruns[req.profile] = {
            "parameter_hash": run_doc.get("parameter_hash"),
            "selective_prediction_version": run_doc.get("selective_prediction_version"),
            "periods": list(periods),
            "script_profile": script_run.get("profile"),
        }
        row_count = len(metrics_rows)
        comp_count = 0

    elif req.study_id == "static_rebalancing":
        summary_doc = _read_json(output_dir / "summary.json")
        script_run = _read_json(output_dir / "script_run.json")
        metrics_rows = _read_csv_rows(output_dir / "metrics.csv")
        comp_rows = _read_csv_rows(output_dir / "comparisons.csv")
        selected = _selected_profiles(req)
        if summary_doc.get("total_profiles") != len(selected):
            raise OutputIntegrityError("summary.json total_profiles mismatch")
        if summary_doc.get("metric_rows") != len(metrics_rows):
            raise OutputIntegrityError("summary.json metric_rows mismatch")
        if summary_doc.get("comparison_rows") != len(comp_rows):
            raise OutputIntegrityError("summary.json comparison_rows mismatch")
        total_combos = 0
        for prof in selected:
            pdir = output_dir / "profiles" / prof
            run_doc = _read_json(pdir / "run.json")
            comp_doc = _read_json(pdir / "comparison.json")
            matrix = comp_doc.get("matrix", {})
            if not matrix:
                raise OutputIntegrityError(
                    f"Empty matrix in {pdir / 'comparison.json'}"
                )
            total_combos += len(matrix)
            for strat in matrix:
                _require_nonempty_csv(pdir / f"{strat}_equity.csv")
                _require_nonempty_csv(pdir / f"{strat}_trades.csv")
            subruns[prof] = {
                "parameter_hash": run_doc.get("parameter_hash"),
                "selective_prediction_version": run_doc.get(
                    "selective_prediction_version"
                ),
                "combinations": len(matrix),
            }
        if summary_doc.get("total_combinations") != total_combos:
            raise OutputIntegrityError(
                f"summary.json total_combinations {summary_doc.get('total_combinations')} != {total_combos}"
            )
        if script_run.get("profiles") != list(selected):
            raise OutputIntegrityError("script_run.json profile list mismatch")
        row_count = len(metrics_rows)
        comp_count = len(comp_rows)

    elif req.study_id == "volatility_targeting":
        summary_doc = _read_json(output_dir / "summary.json")
        _read_json(output_dir / "pairing_diagnostics.json")
        metrics_path = output_dir / "metrics.csv"
        comp_path = output_dir / "comparisons.csv"
        metrics_rows = _read_csv_rows(metrics_path)
        comp_rows = _read_csv_rows(comp_path)
        actual_metrics_sha = _sha256_file(metrics_path)
        if summary_doc.get("metrics_csv_sha256") != actual_metrics_sha:
            raise OutputIntegrityError(
                "summary.json metrics_csv_sha256 does not match metrics.csv"
            )
        actual_comp_sha = _sha256_file(comp_path)
        if summary_doc.get("comparisons_csv_sha256") != actual_comp_sha:
            raise OutputIntegrityError(
                "summary.json comparisons_csv_sha256 does not match comparisons.csv"
            )
        if summary_doc.get("row_count") != len(metrics_rows):
            raise OutputIntegrityError("summary.json row_count mismatch")
        if summary_doc.get("comparison_count") != len(comp_rows):
            raise OutputIntegrityError("summary.json comparison_count mismatch")
        controls = set(req.study_params["controls"])
        scenarios = _expected_cost_scenarios(req)
        for cost_scen, prof in scenarios:
            base_out = output_dir / cost_scen / prof
            vt_dir = base_out / "vt"
            vt_run = _read_json(vt_dir / "run.json")
            _read_json(vt_dir / "comparison.json")
            _read_csv_rows(vt_dir / "metrics.csv")
            eq_files = sorted((vt_dir / "equity").glob("*.csv"))
            tr_files = sorted((vt_dir / "trades").glob("*.csv"))
            if not eq_files or not tr_files:
                raise OutputIntegrityError(f"Missing VT equity/trade CSVs in {vt_dir}")
            for csv_path in eq_files + tr_files:
                _require_nonempty_csv(csv_path)
            if "static" in controls:
                _read_json(base_out / "static" / "comparison.json")
            if "three_state" in controls:
                _read_json(base_out / "three_state" / "comparison.json")
            subruns[f"{cost_scen}:{prof}"] = {
                "parameter_hash": vt_run.get("parameter_hash"),
                "selective_prediction_version": vt_run.get(
                    "selective_prediction_version"
                ),
            }
        if "voo" in controls and any(
            p in ("spy_2x", "spy_3x") for p in _selected_profiles(req)
        ):
            _read_json(output_dir / "primary" / "voo" / "voo_metrics.json")
            if "us_10bps" in controls:
                _read_json(output_dir / "us_10bps" / "voo" / "voo_metrics.json")
        row_count = len(metrics_rows)
        comp_count = len(comp_rows)

    else:  # gradual_sma
        summary_doc = _read_json(output_dir / "summary.json")
        pairing_path = output_dir / "pairing_diagnostics.json"
        _read_json(pairing_path)
        metrics_path = output_dir / "metrics.csv"
        comp_path = output_dir / "comparisons.csv"
        metrics_rows = _read_csv_rows(metrics_path)
        comp_rows = _read_csv_rows(comp_path)
        if summary_doc.get("metrics_csv_sha256") != _sha256_file(metrics_path):
            raise OutputIntegrityError(
                "summary.json metrics_csv_sha256 does not match metrics.csv"
            )
        if summary_doc.get("comparisons_csv_sha256") != _sha256_file(comp_path):
            raise OutputIntegrityError(
                "summary.json comparisons_csv_sha256 does not match comparisons.csv"
            )
        if summary_doc.get("pairing_diagnostics_json_sha256") != _sha256_file(
            pairing_path
        ):
            raise OutputIntegrityError(
                "summary.json pairing_diagnostics_json_sha256 does not match pairing_diagnostics.json"
            )
        if summary_doc.get("row_count") != len(metrics_rows):
            raise OutputIntegrityError("summary.json row_count mismatch")
        if summary_doc.get("comparison_count") != len(comp_rows):
            raise OutputIntegrityError("summary.json comparison_count mismatch")
        controls = set(req.study_params["controls"])
        scenarios = _expected_cost_scenarios(req)
        for cost_scen, prof in scenarios:
            base_out = output_dir / cost_scen / prof
            gsa_dir = base_out / "gsa"
            gsa_run = _read_json(gsa_dir / "run.json")
            _read_json(gsa_dir / "comparison.json")
            _read_csv_rows(gsa_dir / "metrics.csv")
            eq_files = sorted(gsa_dir.glob("*_equity.csv"))
            tr_files = sorted(gsa_dir.glob("*_trades.csv"))
            if not eq_files or not tr_files:
                raise OutputIntegrityError(
                    f"Missing GSA equity/trade CSVs in {gsa_dir}"
                )
            for csv_path in eq_files + tr_files:
                _require_nonempty_csv(csv_path)
            if "static" in controls:
                _read_json(base_out / "static" / "comparison.json")
            if "three_state" in controls:
                _read_json(base_out / "three_state" / "comparison.json")
            if "vt" in controls:
                _read_json(base_out / "vt" / "comparison.json")
            subruns[f"{cost_scen}:{prof}"] = {
                "parameter_hash": gsa_run.get("parameter_hash"),
                "selective_prediction_version": gsa_run.get(
                    "selective_prediction_version"
                ),
            }
        if "voo" in controls and any(
            p in ("spy_2x", "spy_3x") for p in _selected_profiles(req)
        ):
            _read_json(output_dir / "primary" / "voo" / "voo_metrics.json")
            if "us_10bps" in controls:
                _read_json(output_dir / "us_10bps" / "voo" / "voo_metrics.json")
        row_count = len(metrics_rows)
        comp_count = len(comp_rows)

    top_files: dict[str, dict[str, Any]] = {}
    for name in (
        "metrics.csv",
        "comparisons.csv",
        "comparison.json",
        "pairing_diagnostics.json",
        "summary.json",
        "run.json",
        "script_run.json",
    ):
        fpath = output_dir / name
        if fpath.is_file():
            top_files[name] = {
                "sha256": _sha256_file(fpath),
                "bytes": fpath.stat().st_size,
            }
    total_files = sum(1 for p in output_dir.rglob("*") if p.is_file())
    return {
        "study_id": req.study_id,
        "row_count": row_count,
        "comparison_count": comp_count,
        "total_output_files": total_files,
        "output_files": top_files,
        "subruns": subruns,
    }


def _collect_snapshot_provenance(
    req: ValidatedRequest, repo_root: Path
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if req.study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        return records
    if req.study_id == "confidence_pilot":
        manifest_path = (
            repo_root
            / "datasets"
            / "market-data-daily"
            / "snapshots"
            / "yahoo-finance-20261208.yaml"
        )
        prices_path = (
            repo_root
            / "datasets"
            / "market-data-daily"
            / "files"
            / "yahoo-finance-20261208"
            / "etfs"
            / "SPY.csv"
        )
        if manifest_path.is_file():
            manifest_data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
            records.append(
                {
                    "dataset": DATASET,
                    "snapshot_id": "yahoo-finance-20261208",
                    "manifest_path": str(manifest_path.relative_to(repo_root)),
                    "manifest_sha256": _sha256_file(manifest_path),
                    "declared_sha256": manifest_data.get("sha256"),
                    "member": "etfs/SPY.csv",
                    "member_sha256": (
                        _sha256_file(prices_path) if prices_path.is_file() else None
                    ),
                    "point_in_time": manifest_data.get("validation", {}).get(
                        "point_in_time"
                    ),
                }
            )
        return records
    if req.study_id == "two_stage_study":
        instrument = str(req.study_params.get("instrument", "SPY"))
        inst_members = {
            "SPY": ("yahoo-finance-20261208", "etfs/SPY.csv"),
            "QQQ": ("yahoo-finance-20261208", "etfs/QQQ.csv"),
            "^GSPC": ("yahoo-finance-20261208", "indices/GSPC.csv"),
        }
        entries = [inst_members[instrument]]
        if instrument in ("SPY", "QQQ"):
            entries.append(("user-supplied-voo-20261208", "etfs/VOO.csv"))
        for snap_id, member in entries:
            manifest_path = (
                repo_root
                / "datasets"
                / "market-data-daily"
                / "snapshots"
                / f"{snap_id}.yaml"
            )
            prices_path = (
                repo_root
                / "datasets"
                / "market-data-daily"
                / "files"
                / snap_id
                / member
            )
            if manifest_path.is_file():
                manifest_data = yaml.safe_load(
                    manifest_path.read_text(encoding="utf-8")
                )
                records.append(
                    {
                        "dataset": DATASET,
                        "snapshot_id": snap_id,
                        "manifest_path": str(manifest_path.relative_to(repo_root)),
                        "manifest_sha256": _sha256_file(manifest_path),
                        "declared_sha256": manifest_data.get("sha256"),
                        "member": member,
                        "member_sha256": (
                            _sha256_file(prices_path) if prices_path.is_file() else None
                        ),
                        "point_in_time": manifest_data.get("validation", {}).get(
                            "point_in_time"
                        ),
                    }
                )
        return records
    seen_members: set[tuple[Path, str]] = set()
    for prof_name in _selected_profiles(req):
        specs = build_profile_snapshot_specs(
            repo_root, PROFILES[prof_name], dataset=DATASET
        )
        for role in ("base", "leveraged"):
            spec = specs[role]
            manifest_path = Path(str(spec["manifest"]))
            prices_path = Path(str(spec["prices"]))
            if not manifest_path.is_file():
                continue
            member_name = str(spec["member"])
            key = (manifest_path.resolve(), member_name)
            if key in seen_members:
                continue
            seen_members.add(key)
            manifest_data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
            records.append(
                {
                    "dataset": DATASET,
                    "snapshot_id": spec["snapshot"],
                    "manifest_path": str(manifest_path.relative_to(repo_root)),
                    "manifest_sha256": _sha256_file(manifest_path),
                    "declared_sha256": manifest_data.get("sha256"),
                    "member": member_name,
                    "member_sha256": (
                        _sha256_file(prices_path) if prices_path.is_file() else None
                    ),
                    "point_in_time": manifest_data.get("validation", {}).get(
                        "point_in_time"
                    ),
                }
            )
    if (
        req.spec.uses_voo
        and "voo" in req.study_params.get("controls", ())
        and any(p in ("spy_2x", "spy_3x") for p in _selected_profiles(req))
    ):
        voo_manifest = (
            repo_root
            / "datasets"
            / DATASET
            / "snapshots"
            / "user-supplied-voo-20261208.yaml"
        )
        voo_prices = (
            repo_root
            / "datasets"
            / DATASET
            / "files"
            / "user-supplied-voo-20261208"
            / "etfs"
            / "VOO.csv"
        )
        voo_key = (voo_manifest.resolve(), "etfs/VOO.csv")
        if voo_manifest.is_file() and voo_key not in seen_members:
            seen_members.add(voo_key)
            manifest_data = yaml.safe_load(voo_manifest.read_text(encoding="utf-8"))
            records.append(
                {
                    "dataset": DATASET,
                    "snapshot_id": "user-supplied-voo-20261208",
                    "manifest_path": str(voo_manifest.relative_to(repo_root)),
                    "manifest_sha256": _sha256_file(voo_manifest),
                    "declared_sha256": manifest_data.get("sha256"),
                    "member": "etfs/VOO.csv",
                    "member_sha256": (
                        _sha256_file(voo_prices) if voo_prices.is_file() else None
                    ),
                    "point_in_time": manifest_data.get("validation", {}).get(
                        "point_in_time"
                    ),
                }
            )
    return records


def _git_metadata(repo_root: Path) -> tuple[str | None, bool | None]:
    if not (repo_root / ".git").exists():
        return None, None
    commit_proc = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    status_proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    commit = commit_proc.stdout.strip() if commit_proc.returncode == 0 else None
    clean = (
        not bool(status_proc.stdout.strip()) if status_proc.returncode == 0 else None
    )
    return commit, clean


def write_workflow_manifest(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    *,
    command: Sequence[str],
    repo_root: Path,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Exclusively create workflow_manifest.json without mutating existing outputs."""
    env_map = env if env is not None else os.environ
    git_commit, worktree_clean = _git_metadata(repo_root)
    script_rel = Path(*req.spec.script_module.split(".")).with_suffix(".py")
    script_path = repo_root / script_rel
    root_lock = repo_root / "uv.lock"
    fw_lock = repo_root / "frameworks" / "selective-prediction" / "uv.lock"

    channel = _execution_channel(env_map)
    if (
        req.mode == "formal_research"
        and channel not in req.spec.formal_execution_channels
    ):
        raise WorkflowValidationError(
            f"Study {req.study_id!r} does not authorize formal execution "
            f"through {channel!r}"
        )
    run_id = env_map.get("GITHUB_RUN_ID") if channel == "github_actions" else None
    run_attempt = (
        env_map.get("GITHUB_RUN_ATTEMPT") if channel == "github_actions" else None
    )
    repo_slug = (
        env_map.get("GITHUB_REPOSITORY") if channel == "github_actions" else None
    )
    server_url = env_map.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = (
        f"{server_url}/{repo_slug}/actions/runs/{run_id}"
        if repo_slug and run_id
        else None
    )
    try:
        output_directory = str(output_dir.resolve().relative_to(repo_root.resolve()))
    except ValueError:
        output_directory = None

    is_formal = req.mode == "formal_research"
    limitations = [
        (
            "Formal research workflow execution is complete; Result registration remains pending until complete-output integrity, research analysis, independent reproduction, and Result acceptance pass."
            if is_formal
            else "Exploratory workflow execution; not a formal registered result index (RESULT-003)."
        ),
        "Dataset snapshot point_in_time availability remains unverified.",
        "Historical out_of_sample / oos partition is not an independent prospective holdout.",
        "US primary 0 bps fee/tax defaults are scenario modeling assumptions (10 bps sensitivity evaluated where applicable).",
    ]
    if req.mode == "exploratory_union":
        limitations.append(
            "exploratory_union calendar cannot detect simultaneous missing sessions across all instruments."
        )

    manifest_payload = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).isoformat(),
        "study_id": req.study_id,
        "asset": req.spec.asset,
        "execution_id": req.execution_id,
        "execution_channel": channel,
        "output_directory": output_directory,
        "classification": "formal" if is_formal else "exploration",
        "execution_mode": _normalized_execution_mode(req.mode),
        "result_registration_status": "pending" if is_formal else "not_applicable",
        "repository_commit": (
            env_map.get("GITHUB_SHA") if channel == "github_actions" else None
        )
        or git_commit,
        "git_ref": env_map.get("GITHUB_REF") if channel == "github_actions" else None,
        "worktree_clean_before_execution": worktree_clean,
        "github_run_id": run_id,
        "github_run_attempt": run_attempt,
        "github_run_url": run_url,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "uv_lock_sha256": _sha256_file(root_lock) if root_lock.is_file() else None,
        "framework_uv_lock_sha256": (
            _sha256_file(fw_lock) if fw_lock.is_file() else None
        ),
        "script_sha256": _sha256_file(script_path) if script_path.is_file() else None,
        "snapshots": _collect_snapshot_provenance(req, repo_root),
        "inputs": {
            "profile": req.profile,
            "mode": req.mode,
            "fixed_period": req.fixed_period,
            "research_start": req.research_start.isoformat(),
            "research_end": req.research_end.isoformat(),
            "oos_start": req.oos_start.isoformat() if req.oos_start else None,
            "end": req.end.isoformat() if req.end else None,
            "initial_capital": req.initial_capital,
            "monthly_contribution": req.monthly_contribution,
            "contribution_day": req.contribution_day,
            "buy_fee_bps": req.buy_fee_bps,
            "sell_fee_bps": req.sell_fee_bps,
            "sell_tax_bps": req.sell_tax_bps,
            "min_fee": req.min_fee,
            "slippage_bps": req.slippage_bps,
            "dividend_mode": req.dividend_mode,
            "calendar_path": req.calendar_rel,
            "calendar_sha256": req.calendar_sha256,
            "study_params": {
                k: (
                    [int(seed) for seed in v.split(",")]
                    if req.study_id == "two_stage_study" and k == "seeds"
                    else list(v)
                    if isinstance(v, tuple)
                    else v
                )
                for k, v in req.study_params.items()
            },
        },
        "rights": {
            "data_rights_confirmed": req.data_rights_confirmed,
            "publish_results_confirmed": req.publish_results_confirmed,
            "attestation": "operator_confirmed_not_independently_verified",
        },
        "artifact": (
            {
                "name": f"{req.artifact_prefix}-{req.execution_id}",
                "retention_days": req.retention_days,
            }
            if channel == "github_actions"
            else None
        ),
        "command": list(command),
        "subruns": verification["subruns"],
        "row_count": verification["row_count"],
        "comparison_count": verification["comparison_count"],
        "total_output_files": verification["total_output_files"],
        "output_files": verification["output_files"],
        "limitations": limitations,
    }
    if req.study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        run = _read_json(output_dir / "run.json")
        manifest_payload["rolling_inputs"] = {
            "manifest": "run.json",
            "manifest_sha256": _sha256_file(output_dir / "run.json"),
            "provider": run["provider"],
            "provider_version": run["provider_version"],
            "members": run["members"],
            "calendar": run["calendar"],
        }
        manifest_payload["limitations"] = list(run["limitations"])
    manifest_path = output_dir / "workflow_manifest.json"
    with manifest_path.open("x", encoding="utf-8") as handle:
        json.dump(manifest_payload, handle, indent=2, allow_nan=False)
        handle.write("\n")
    return manifest_path


def _fmt(value: Any, fmt: str) -> str:
    if value is None or value == "":
        return "N/A"
    return format(float(value), fmt)


def _norm_period(period: str) -> str:
    return "oos" if period in ("oos", "out_of_sample") else period


def _period_label(period: str) -> str:
    norm = _norm_period(period)
    return {
        "research": "Research",
        "oos": "Out-of-sample (historical partition)",
        "full": "Full period",
    }.get(norm, period)


def _render_three_state_summary(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    commit: str | None,
) -> str:
    run = _read_json(output_dir / "run.json")
    rows = _read_csv_rows(output_dir / "metrics.csv")
    comparison = _read_json(output_dir / "comparison.json")
    script_run = _read_json(output_dir / "script_run.json")
    currency = script_run["currency"]
    fields = [
        ("final_equity", f"Final equity ({currency})", ",.2f"),
        ("total_invested_capital", f"Invested capital ({currency})", ",.2f"),
        ("investment_pnl", f"Investment PnL ({currency})", ",.2f"),
        ("twr", "TWR", ".2%"),
        ("annualized_twr", "Annualized TWR", ".2%"),
        ("xirr", "XIRR", ".2%"),
        ("mdd", "MDD", ".2%"),
        ("annualized_volatility", "Annualized volatility", ".2%"),
        ("sharpe", "Sharpe", ".3f"),
        ("calmar", "Calmar", ".3f"),
        ("trade_count", "Trades", ",.0f"),
        ("turnover", "Turnover (sum)", ",.3f"),
        ("total_transaction_cost", f"Transaction costs ({currency})", ",.2f"),
    ]
    strategies = {
        "base_buy_and_hold": f"{run['base_instrument']} 100/0",
        "static_75_25_buy_and_hold": "75/25 B&H",
        "static_50_50_buy_and_hold": "50/50 B&H",
        "static_25_75_buy_and_hold": "25/75 B&H",
        "leveraged_buy_and_hold": f"{run['leveraged_instrument']} 0/100",
        "three_state_regime": "Three-state",
    }
    lines = [
        "## Three-state regime study",
        "",
        f"**{_summary_execution_label(req)}.** Not verified PIT, prior freeze, or exact reproduction.",
        "",
        f"- Execution ID: `{req.execution_id}`",
        f"- Commit: `{commit or 'unknown'}`",
        f"- Mode: `{req.mode}`",
        f"- Profile: `{script_run['profile']}` ({currency})",
        f"- Signal: {run['signal_instrument']}; allocation: {run['base_instrument']} / {run['leveraged_instrument']} / Cash",
        f"- Costs (bps): buy {run['costs']['buy_fee_bps']}; sell {run['costs']['sell_fee_bps']}; sell tax {run['costs']['sell_tax_bps']}",
        f"- SMA: {run['sma_windows']}; buffer: {run['buffer_pct']}",
        f"- Initial capital: {run['initial_capital']}; contribution: {run['contribution_amount']}",
        f"- Freeze status: {run['freeze_status']}",
        "- Static percentages are base/leveraged initial funding and each contribution; independent sleeves, no rebalancing or cash transfers.",
        "- Portfolio risk and return metrics are evaluated on aggregate daily equity, not averaged sleeve metrics.",
        "",
    ]
    if req.mode == "exploratory_union":
        lines += [
            "**Calendar warning:** observed union does not prove complete market sessions.",
            "",
        ]
    for period, block in comparison["periods"].items():
        subset = [row for row in rows if row["period"] == period]
        by_strategy = {row["strategy"]: row for row in subset}
        window = block["window"]
        lines += [
            f"### {_period_label(period)} ({window['start']} to {window['end']})",
            "",
            "| Metric | " + " | ".join(strategies.values()) + " |",
            "| --- | " + " | ".join(["---:"] * len(strategies)) + " |",
        ]
        for key, label, fmt in fields:
            values = [_fmt(by_strategy[name].get(key), fmt) for name in strategies]
            lines.append("| " + " | ".join([label, *values]) + " |")
        lines.append("")
    lines += [
        "### Output Provenance",
        "",
        f"- Artifact retention: {req.retention_days} days (`{req.artifact_prefix}-{req.execution_id}`)",
    ]
    for fname, meta in verification["output_files"].items():
        lines.append(f"- `{fname}` SHA-256: `{meta['sha256']}`")
    lines += [
        "",
        "All metrics are from the Framework; only display rounding is applied. Download the artifact for complete unrounded metrics, equity, trades, and provenance.",
        "",
    ]
    return "\n".join(lines)


def _render_static_summary(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    commit: str | None,
) -> str:
    summary = _read_json(output_dir / "summary.json")
    metric_rows = _read_csv_rows(output_dir / "metrics.csv")
    comp_rows = _read_csv_rows(output_dir / "comparisons.csv")
    comp_idx = {
        (r["profile"], _norm_period(r["period"]), r["strategy"]): r for r in comp_rows
    }

    lines = [
        f"## {req.spec.title}",
        "",
        f"**{_summary_execution_label(req)}.** Not verified PIT, prior freeze, or formal registered result.",
        "",
        f"- Execution ID: `{req.execution_id}`",
        f"- Commit: `{commit or 'unknown'}`",
        f"- Mode: `{req.mode}` | Profile selection: `{req.profile}`",
        f"- Total combinations: {summary['total_combinations']} across {summary['total_profiles']} profile(s)",
        f"- Allocations: `{', '.join(req.study_params['allocations'])}`",
        f"- Frequencies: `{', '.join(req.study_params['rebalance_frequencies'])}` | Timing: `{req.study_params['rebalance_timing']}`",
        f"- Initial capital: {req.initial_capital} | Monthly contribution: {req.monthly_contribution} (day {req.contribution_day}) | Dividend: `{req.dividend_mode}`",
        "",
    ]
    if req.mode == "exploratory_union":
        lines += [
            "**Calendar warning:** `exploratory_union` observed union cannot detect simultaneous missing market sessions; `spy_2x`/`spy_3x` assume 0 bps fees unless overridden.",
            "",
        ]

    for prof in _selected_profiles(req):
        prof_rows = [r for r in metric_rows if r["profile"] == prof]
        currency = PROFILES[prof].currency
        lines += [f"### Profile `{prof}` ({currency})", ""]
        periods_seen = list(dict.fromkeys(_norm_period(r["period"]) for r in prof_rows))
        for pname in periods_seen:
            sub = [r for r in prof_rows if _norm_period(r["period"]) == pname]
            ws = sub[0].get("window_start", "")
            we = sub[0].get("window_end", "")
            lines += [
                f"#### {_period_label(pname)} ({ws} to {we})",
                "",
                "| Strategy | Alloc | Freq | Ann TWR | MDD | Sharpe | Calmar | XIRR | Final Equity | Trades | Costs | ΔTWR vs None | ΔMDD vs None |",
                "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
            for r in sub:
                c = comp_idx.get((prof, pname, r["strategy"]), {})
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            r["strategy"],
                            r["allocation"],
                            r["rebalance_frequency"],
                            _fmt(r.get("annualized_twr"), ".2%"),
                            _fmt(r.get("mdd"), ".2%"),
                            _fmt(r.get("sharpe"), ".3f"),
                            _fmt(r.get("calmar"), ".3f"),
                            _fmt(r.get("xirr"), ".2%"),
                            _fmt(r.get("final_equity"), ",.2f"),
                            _fmt(r.get("trade_count"), ",.0f"),
                            _fmt(r.get("total_transaction_cost"), ",.2f"),
                            _fmt(c.get("excess_annualized_twr_vs_same_none"), "+.2%"),
                            _fmt(c.get("delta_mdd_vs_same_none"), "+.2%"),
                        ]
                    )
                    + " |"
                )
            lines.append("")

    lines += ["### Output Provenance", ""]
    lines.append(
        f"- Artifact retention: {req.retention_days} days (`{req.artifact_prefix}-{req.execution_id}`)"
    )
    for fname, meta in verification["output_files"].items():
        lines.append(f"- `{fname}` SHA-256: `{meta['sha256']}`")
    lines += [
        "",
        "All metrics are taken directly from existing study outputs without recalculation. Download the artifact for full equity curves, trade logs, and run metadata.",
        "",
    ]
    return "\n".join(lines)


def _render_vt_summary(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    commit: str | None,
) -> str:
    summary = _read_json(output_dir / "summary.json")
    metric_rows = _read_csv_rows(output_dir / "metrics.csv")
    comp_rows = _read_csv_rows(output_dir / "comparisons.csv")
    pairing = _read_json(output_dir / "pairing_diagnostics.json")

    lines = [
        f"## {req.spec.title}",
        "",
        f"**{_summary_execution_label(req)}.** Post-hoc pairing diagnostics and historical OOS are not prospective validation.",
        "",
        f"- Execution ID: `{req.execution_id}`",
        f"- Commit: `{commit or 'unknown'}`",
        f"- Mode: `{req.mode}` | Profile selection: `{req.profile}`",
        f"- Target volatilities: `{req.study_params['target_volatilities']}` | Lookbacks: `{req.study_params['lookback_windows']}` | Frequencies: `{req.study_params['rebalance_frequencies']}`",
        f"- Controls enabled: `{', '.join(req.study_params['controls']) or 'none'}`",
        f"- Metric rows: {summary['row_count']} | Comparison rows: {summary['comparison_count']} | Selective Prediction: `{summary.get('selective_prediction_version')}`",
        "",
    ]
    if req.mode == "exploratory_union":
        lines += [
            "**Calendar & cost note:** `exploratory_union` observed union cannot detect simultaneous market-wide holidays; US primary assumes 0 bps costs alongside `us_10bps` sensitivity.",
            "",
        ]

    for cost_scen, prof in _expected_cost_scenarios(req):
        lines += [f"### `{cost_scen}` / `{prof}`", ""]
        periods_seen = list(
            dict.fromkeys(
                _norm_period(r["period"])
                for r in metric_rows
                if r["profile"] == prof and r["cost_scenario"] == cost_scen
            )
        )
        for pname in periods_seen:
            vt_rows = [
                r
                for r in metric_rows
                if r["profile"] == prof
                and r["cost_scenario"] == cost_scen
                and _norm_period(r["period"]) == pname
                and r.get("kind") == "volatility_targeting"
            ]
            ref_rows = [
                r
                for r in metric_rows
                if (
                    (
                        r["profile"] == prof
                        and r["cost_scenario"] == cost_scen
                        and r.get("kind") in ("baseline", "three_state_reference")
                    )
                    or (
                        prof in ("spy_2x", "spy_3x")
                        and r["profile"] == "us_voo"
                        and r["cost_scenario"] == cost_scen
                        and r.get("kind") == "voo_benchmark"
                    )
                )
                and _norm_period(r["period"]) == pname
            ]
            static_refs = sorted(
                [
                    r
                    for r in metric_rows
                    if r["profile"] == prof
                    and r["cost_scenario"] == cost_scen
                    and _norm_period(r["period"]) == pname
                    and r.get("kind") == "static_control"
                ],
                key=lambda r: (
                    float(r["sharpe"]) if r.get("sharpe") not in (None, "") else -999.0
                ),
                reverse=True,
            )[:2]
            vt_sorted = sorted(
                vt_rows,
                key=lambda r: (
                    float(r["sharpe"]) if r.get("sharpe") not in (None, "") else -999.0
                ),
                reverse=True,
            )[:6]
            display_rows = ref_rows + static_refs + vt_sorted
            lines += [
                f"#### {_period_label(pname)} (references + top {len(vt_sorted)} VT by Sharpe)",
                "",
                "| Strategy | Kind | Ann TWR | MDD | Sharpe | Calmar | XIRR | Final Equity | Actual Exp | Trades | Costs |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
            for r in display_rows:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            r["strategy"],
                            r.get("kind", ""),
                            _fmt(r.get("annualized_twr"), ".2%"),
                            _fmt(r.get("mdd"), ".2%"),
                            _fmt(r.get("sharpe"), ".3f"),
                            _fmt(r.get("calmar"), ".3f"),
                            _fmt(r.get("xirr"), ".2%"),
                            _fmt(r.get("final_equity"), ",.2f"),
                            (
                                f"{float(r['mean_actual_nominal_exposure']):.3f}x"
                                if r.get("mean_actual_nominal_exposure")
                                not in (None, "")
                                else "N/A"
                            ),
                            _fmt(r.get("trade_count"), ",.0f"),
                            _fmt(r.get("total_transaction_cost"), ",.2f"),
                        ]
                    )
                    + " |"
                )
            lines.append("")

        diag = pairing.get(f"{cost_scen}:{prof}", {})
        pairings_map = diag.get("pairings", {})
        eq_exp_paired = sum(
            1
            for p in pairings_map.values()
            if p.get("equal_exposure", {}).get("paired_within_tolerance")
        )
        eq_risk_paired = sum(
            1
            for p in pairings_map.values()
            if p.get("equal_risk", {}).get("paired_within_tolerance")
        )
        voo_beats = sum(
            1
            for c in comp_rows
            if c["profile"] == prof
            and c["cost_scenario"] == cost_scen
            and _norm_period(c["period"]) == "full"
            and str(c.get("beats_voo_twr_and_mdd", "")).lower() == "true"
        )
        frontier = diag.get("pareto_frontier_vt_and_static", [])
        lines += [
            f"- {diag.get('note', 'Post-hoc diagnostic only; not a tradable ex-ante strategy.')}",
            f"- Full-period equal-exposure paired (±0.10x): {eq_exp_paired}/{len(pairings_map)}",
            f"- Full-period equal-risk paired (±1.5% vol): {eq_risk_paired}/{len(pairings_map)}",
            f"- Beats VOO on both full-period TWR & |MDD|: {voo_beats}/{len(pairings_map)}"
            if prof in ("spy_2x", "spy_3x") and "voo" in req.study_params["controls"]
            else "- VOO comparison: N/A",
            f"- Post-hoc Pareto frontier (VT + Static): `{', '.join(frontier) or 'none'}`",
            "",
        ]

    lines += ["### Output Provenance", ""]
    lines.append(
        f"- Artifact retention: {req.retention_days} days (`{req.artifact_prefix}-{req.execution_id}`)"
    )
    for fname, meta in verification["output_files"].items():
        lines.append(f"- `{fname}` SHA-256: `{meta['sha256']}`")
    lines += [
        "",
        f"All metrics are read directly from `metrics.csv`, `comparisons.csv`, and `pairing_diagnostics.json` without recalculation. Download the artifact for the complete {summary['row_count']:,}-row matrix and all equity/trade CSVs.",
        "",
    ]
    return "\n".join(lines)


def _render_gsa_summary(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    commit: str | None,
) -> str:
    summary = _read_json(output_dir / "summary.json")
    metric_rows = _read_csv_rows(output_dir / "metrics.csv")
    comp_rows = _read_csv_rows(output_dir / "comparisons.csv")
    pairing = _read_json(output_dir / "pairing_diagnostics.json")

    lines = [
        f"## {req.spec.title}",
        "",
        f"**{_summary_execution_label(req)}.** Post-hoc pairing diagnostics and historical OOS are not prospective validation.",
        "",
        f"- Execution ID: `{req.execution_id}`",
        f"- Commit: `{commit or 'unknown'}`",
        f"- Mode: `{req.mode}` | Profile selection: `{req.profile}`",
        f"- SMA pairs: `{req.study_params['sma_pairs']}` | Bandwidths: `{req.study_params['bandwidths']}` | Policies: `{req.study_params['policy_modes']}` | Frequencies: `{req.study_params['rebalance_frequencies']}`",
        f"- Controls enabled: `{', '.join(req.study_params['controls']) or 'none'}`",
        f"- Metric rows: {summary['row_count']} | Comparison rows: {summary['comparison_count']} | Selective Prediction: `{summary.get('selective_prediction_version')}`",
        "",
    ]
    if req.mode == "exploratory_union":
        lines += [
            "**Calendar & cost note:** `exploratory_union` observed union cannot detect simultaneous market-wide holidays; US primary assumes 0 bps costs alongside `us_10bps` sensitivity.",
            "",
        ]

    for cost_scen, prof in _expected_cost_scenarios(req):
        lines += [f"### `{cost_scen}` / `{prof}`", ""]
        periods_seen = list(
            dict.fromkeys(
                _norm_period(r["period"])
                for r in metric_rows
                if r["profile"] == prof and r["cost_scenario"] == cost_scen
            )
        )
        for pname in periods_seen:
            gsa_rows = [
                r
                for r in metric_rows
                if r["profile"] == prof
                and r["cost_scenario"] == cost_scen
                and _norm_period(r["period"]) == pname
                and r.get("kind") in ("sma_gradual", "sma_discrete")
            ]
            ref_rows = [
                r
                for r in metric_rows
                if (
                    (
                        r["profile"] == prof
                        and r["cost_scenario"] == cost_scen
                        and r.get("kind")
                        in ("baseline", "three_state_reference", "vt_reference")
                    )
                    or (
                        prof in ("spy_2x", "spy_3x")
                        and r["profile"] == "us_voo"
                        and r["cost_scenario"] == cost_scen
                        and r.get("kind") == "voo_benchmark"
                    )
                )
                and _norm_period(r["period"]) == pname
            ]
            # Keep baseline/three_state + top 2 static + top 2 VT + top 6 SMA strategies
            non_vt_refs = [r for r in ref_rows if r.get("kind") != "vt_reference"]
            static_refs = sorted(
                [
                    r
                    for r in metric_rows
                    if r["profile"] == prof
                    and r["cost_scenario"] == cost_scen
                    and _norm_period(r["period"]) == pname
                    and r.get("kind") == "static_control"
                ],
                key=lambda r: (
                    float(r["sharpe"]) if r.get("sharpe") not in (None, "") else -999.0
                ),
                reverse=True,
            )[:2]
            vt_refs = sorted(
                [r for r in ref_rows if r.get("kind") == "vt_reference"],
                key=lambda r: (
                    float(r["sharpe"]) if r.get("sharpe") not in (None, "") else -999.0
                ),
                reverse=True,
            )[:2]
            top_gsa = sorted(
                gsa_rows,
                key=lambda r: (
                    float(r["sharpe"]) if r.get("sharpe") not in (None, "") else -999.0
                ),
                reverse=True,
            )[:6]
            display_rows = non_vt_refs + static_refs + vt_refs + top_gsa
            lines += [
                f"#### {_period_label(pname)} (references + top {len(top_gsa)} SMA paths by Sharpe)",
                "",
                "| Strategy | Kind | Ann TWR | MDD | Sharpe | Calmar | XIRR | Final Equity | Actual Exp | Trades | Costs |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
            for r in display_rows:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            r["strategy"],
                            r.get("kind", ""),
                            _fmt(r.get("annualized_twr"), ".2%"),
                            _fmt(r.get("mdd"), ".2%"),
                            _fmt(r.get("sharpe"), ".3f"),
                            _fmt(r.get("calmar"), ".3f"),
                            _fmt(r.get("xirr"), ".2%"),
                            _fmt(r.get("final_equity"), ",.2f"),
                            (
                                f"{float(r['mean_actual_nominal_exposure']):.3f}x"
                                if r.get("mean_actual_nominal_exposure")
                                not in (None, "")
                                else "N/A"
                            ),
                            _fmt(r.get("trade_count"), ",.0f"),
                            _fmt(r.get("total_transaction_cost"), ",.2f"),
                        ]
                    )
                    + " |"
                )
            lines.append("")

        grad_full_comps = [
            c
            for c in comp_rows
            if c["profile"] == prof
            and c["cost_scenario"] == cost_scen
            and _norm_period(c["period"]) == "full"
            and c.get("kind") == "sma_gradual"
        ]
        twr_wins = sum(
            1
            for c in grad_full_comps
            if c.get("excess_twr_vs_discrete") not in (None, "")
            and float(c["excess_twr_vs_discrete"]) > 0
        )
        mdd_wins = sum(
            1
            for c in grad_full_comps
            if c.get("mdd_diff_vs_discrete") not in (None, "")
            and float(c["mdd_diff_vs_discrete"]) > 0
        )
        voo_beats = sum(
            1
            for c in grad_full_comps
            if str(c.get("beats_voo_twr_and_mdd", "")).lower() == "true"
        )
        diag = pairing.get(f"{cost_scen}:{prof}", {})
        pairings_map = diag.get("pairings", {})
        eq_exp_paired = sum(
            1
            for p in pairings_map.values()
            if p.get("equal_exposure", {}).get("paired_within_tolerance")
        )
        eq_risk_paired = sum(
            1
            for p in pairings_map.values()
            if p.get("equal_risk", {}).get("paired_within_tolerance")
        )
        frontier = diag.get("pareto_frontier_gsa_and_static", [])
        lines += [
            f"- {diag.get('note', 'Post-hoc diagnostic only; not a tradable ex-ante strategy.')}",
            f"- Gradual vs Matched Discrete (Full): TWR wins {twr_wins}/{len(grad_full_comps)}, MDD shallower {mdd_wins}/{len(grad_full_comps)}",
            f"- Full-period equal-exposure paired (±0.10x): {eq_exp_paired}/{len(pairings_map)} | equal-risk (±1.5% vol): {eq_risk_paired}/{len(pairings_map)}",
            f"- Beats VOO on both full-period TWR & |MDD|: {voo_beats}/{len(grad_full_comps)}"
            if prof in ("spy_2x", "spy_3x") and "voo" in req.study_params["controls"]
            else "- VOO comparison: N/A",
            f"- Post-hoc Pareto frontier (GSA + Static): `{', '.join(frontier) or 'none'}`",
            "",
        ]

    lines += ["### Output Provenance", ""]
    lines.append(
        f"- Artifact retention: {req.retention_days} days (`{req.artifact_prefix}-{req.execution_id}`)"
    )
    for fname, meta in verification["output_files"].items():
        lines.append(f"- `{fname}` SHA-256: `{meta['sha256']}`")
    lines += [
        "",
        f"All metrics are read directly from `metrics.csv`, `comparisons.csv`, and `pairing_diagnostics.json` without recalculation. Download the artifact for the complete {summary['row_count']:,}-row matrix and all equity/trade CSVs.",
        "",
    ]
    return "\n".join(lines)


def _render_confidence_pilot_summary(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    commit: str | None,
) -> str:
    case_rows = _read_csv_rows(output_dir / "case_metrics.csv")
    hyp_doc = _read_json(output_dir / "hypotheses.json")
    run_doc = _read_json(output_dir / "run.json")
    checksums = _read_json(output_dir / "checksums.json")

    lines = [
        f"## {req.spec.title}",
        "",
        f"- **Execution ID:** `{req.execution_id}`",
        f"- **Commit:** `{commit or 'unknown'}`",
        f"- **Classification:** `{run_doc.get('classification', 'exploration')}`",
        f"- **PIT Status:** `{run_doc.get('point_in_time', 'unverified')}`",
        "- **Historical OOS:** non-prospective historical sample (not untouched future data)",
        f"- **Price Series:** `SPY` `{run_doc.get('price_column', 'Close')}` (split-adjusted, non-total-return)",
        f"- **Parameter Hash:** `{run_doc.get('parameter_hash', 'N/A')}`",
        "",
        "### Confidence Threshold Matrix (Historical OOS primary inference; Research/Full descriptive)",
        "",
        "| Period | Case | Quantile | Evaluated | Accepted | Coverage | Accuracy | Selective Risk | Balanced Acc | MCC | AURC |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in case_rows:
        q_str = row.get("quantile") or "non-sel"
        lines.append(
            f"| {row['period']} | {row['case_id']} | {q_str} | {row['evaluated']} | "
            f"{row['accepted']} | {_fmt(row.get('coverage'), '.4f')} | "
            f"{_fmt(row.get('accuracy'), '.4f')} | {_fmt(row.get('selective_risk'), '.4f')} | "
            f"{_fmt(row.get('balanced_accuracy'), '.4f')} | {_fmt(row.get('mcc'), '.4f')} | "
            f"{_fmt(row.get('aurc'), '.4f')} |"
        )

    oos_h = hyp_doc.get("historical_oos", {}).get("hypotheses", {})
    lines.extend(
        [
            "",
            "### Primary Hypotheses — Historical OOS (Paired Circular Block Bootstrap, L=20, B=5000)",
            "",
            "| Hypothesis | Point Est. | 95% CI | 98.333% Bonferroni CI | Invalid % | Verdict |",
            "| --- | ---: | --- | --- | ---: | --- |",
        ]
    )
    for hid in ("H01", "H02", "H03"):
        h = oos_h.get(hid, {})
        ci95 = h.get("ci_95", [None, None])
        cib = h.get("ci_98_333_bonferroni", [None, None])
        inv = h.get("invalid_resample_ratio")
        inv_str = f"{float(inv) * 100:.2f}%" if inv is not None else "N/A"
        lines.append(
            f"| {hid} | {_fmt(h.get('point_estimate'), '+.4f')} | "
            f"[{_fmt(ci95[0], '+.4f')}, {_fmt(ci95[1], '+.4f')}] | "
            f"[{_fmt(cib[0], '+.4f')}, {_fmt(cib[1], '+.4f')}] | "
            f"{inv_str} | `{h.get('verdict', 'inconclusive')}` |"
        )

    lines.extend(
        [
            "",
            "### Key Output SHA-256 Digests",
            "",
            "| File | SHA-256 |",
            "| --- | --- |",
        ]
    )
    for fname in sorted(checksums):
        lines.append(f"| `{fname}` | `{checksums[fname]}` |")
    lines.extend(
        [
            "",
            f"Total output files verified: **{verification.get('total_output_files', 0)}**.",
            "",
            f"> **Limitations:** {_summary_execution_label(req)}. Random controls are post-hoc diagnostics, not tradable strategies. PIT availability is `unverified`. Historical OOS is not prospective validation. Actions Artifacts are temporary evidence under the configured retention period and do not replace formal `RESULT-002` or `RESULT-008`–`RESULT-010` acceptance.",
        ]
    )
    return "\n".join(lines)


def render_study_summary(
    req: ValidatedRequest,
    output_dir: Path,
    verification: Mapping[str, Any],
    *,
    manifest: Mapping[str, Any] | None = None,
    repo_commit: str | None = None,
) -> str:
    """Render Markdown execution summary strictly from verified study outputs."""
    commit = repo_commit or (manifest.get("repository_commit") if manifest else None)
    if req.study_id in ("core_rotation_paper", "core_rotation_paper_v2"):
        summary = _render_paper_summary(req, output_dir, verification, commit)
    elif req.study_id == "three_state_regime":
        summary = _render_three_state_summary(req, output_dir, verification, commit)
    elif req.study_id == "static_rebalancing":
        summary = _render_static_summary(req, output_dir, verification, commit)
    elif req.study_id == "volatility_targeting":
        summary = _render_vt_summary(req, output_dir, verification, commit)
    elif req.study_id == "confidence_pilot":
        summary = _render_confidence_pilot_summary(
            req, output_dir, verification, commit
        )
    elif req.study_id == "two_stage_study":
        run = _read_json(output_dir / "run.json")
        meta = run.get("execution_metadata") or {}
        lines = [
            f"## {req.spec.title}",
            "",
            f"- Execution ID: `{req.execution_id}`",
            f"- Commit: `{commit or 'unknown'}`",
            f"- Mode: `{req.mode}`",
            f"- Classification: `{(manifest or {}).get('classification', 'exploration')}`",
            f"- Instrument: `{run.get('instrument', 'unknown')}`",
            f"- Protocol: `{run.get('protocol', 'unknown')}`",
            f"- Inference batch size: `{meta.get('inference_batch_size', 'unknown')}`",
            f"- PIT verification: `{run.get('point_in_time', 'unverified')}`",
            f"- Pretraining contamination: `{run.get('pretraining_contamination', 'unverified')}`",
        ]
        summary = "\n".join(lines) + "\n"
    elif req.study_id == "vard_study":
        hyp = _read_json(output_dir / "hypotheses.json")
        run = _read_json(output_dir / "run.json")
        analysis = run.get("analysis") or {}
        study_mode = analysis.get("study_mode", "unknown")
        primary_period = (
            "primary_long_history" if study_mode == "gspc_long_history" else "bridge"
        )
        hyps = hyp.get(primary_period) or {}
        lines = [
            f"## {req.spec.title}",
            "",
            f"- Execution ID: `{req.execution_id}`",
            f"- Commit: `{commit or 'unknown'}`",
            f"- Study mode: `{study_mode}`",
            f"- Freeze ID: `{analysis.get('freeze_id', 'unknown')}`",
            f"- Trained months: `{run.get('trained_months', 'unknown')}`",
            f"- Checkpoint cache hits: `{run.get('checkpoint_cache_hits', 'unknown')}`",
            "- B3-C KOSPI 200 status: `BLOCKED`",
            "- PIT verification: `unverified`; Historical OOS is NOT prospective.",
            "",
            f"### Hypotheses ({primary_period}, Bonferroni 99% CI, L=6)",
            "",
            "| Hypothesis | Estimate | 95% CI | 99% CI (Bonf.) | Verdict |",
            "| --- | ---: | --- | --- | --- |",
        ]
        for hid in ("H01", "H02", "H03", "H04"):
            h = hyps.get(hid) or {}
            est = h.get("estimate")
            ci95 = h.get("ci95") or [None, None]
            ci99 = h.get("ci99") or [None, None]
            est_s = f"{est:.5f}" if isinstance(est, (int, float)) else "NA"
            c95_s = (
                f"[{ci95[0]:.5f}, {ci95[1]:.5f}]"
                if all(isinstance(x, (int, float)) for x in ci95)
                else "NA"
            )
            c99_s = (
                f"[{ci99[0]:.5f}, {ci99[1]:.5f}]"
                if all(isinstance(x, (int, float)) for x in ci99)
                else "NA"
            )
            lines.append(
                f"| {hid} | {est_s} | {c95_s} | {c99_s} | `{h.get('status', 'NA')}` |"
            )
        h05 = hyps.get("H05") or {}
        lines.append(
            f"| H05 | intersection-union | - | - | `{h05.get('status', 'NA')}` |"
        )
        lines.append("")
        summary = "\n".join(lines)
    elif req.study_id == "shmm_study":
        hyp = _read_json(output_dir / "hypotheses.json")
        run = _read_json(output_dir / "run.json")
        primary_period = hyp.get("primary_period", "historical_oos")
        hyps = hyp.get("periods", {}).get(primary_period, {}).get("hypotheses", {})
        lines = [
            f"## {req.spec.title}",
            "",
            f"- Execution ID: `{req.execution_id}`",
            f"- Commit: `{commit or 'unknown'}`",
            f"- Study mode: `{run.get('study_mode', 'unknown')}`",
            f"- Parameter hash: `{run.get('parameter_hash', 'unknown')}`",
            f"- B2-1A paper-style non-causal status: `{run.get('b2_1a_status', 'blocked')}`",
            "- PIT verification: `unverified`; Historical OOS is NOT prospective.",
            "",
            f"### Confirmatory Hypotheses ({primary_period}, Bonferroni 99% CI, L=20)",
            "",
            "| Hypothesis | Point Est | Materiality | 95% CI | 99% CI (Bonf.) | Verdict |",
            "| --- | ---: | ---: | --- | --- | --- |",
        ]
        for hid in ("H01", "H02", "H03", "H04", "H05"):
            h = hyps.get(hid, {})
            ci95 = h.get("ci_95", [None, None])
            ci99 = h.get("ci_99_bonferroni", [None, None])
            pt = h.get("point_estimate")
            mat = h.get("materiality_metric")
            pt_s = f"{pt:.5f}" if isinstance(pt, (int, float)) else "NA"
            mat_s = f"{mat:.5f}" if isinstance(mat, (int, float)) else "NA"
            c95_s = (
                f"[{ci95[0]:.5f}, {ci95[1]:.5f}]"
                if all(isinstance(x, (int, float)) for x in ci95)
                else "NA"
            )
            c99_s = (
                f"[{ci99[0]:.5f}, {ci99[1]:.5f}]"
                if all(isinstance(x, (int, float)) for x in ci99)
                else "NA"
            )
            lines.append(
                f"| {hid} | {pt_s} | {mat_s} | {c95_s} | {c99_s} | `{h.get('verdict', 'NA')}` |"
            )
        lines.append("")
        summary = "\n".join(lines)
    else:
        summary = _render_gsa_summary(req, output_dir, verification, commit)

    channel = (manifest or {}).get("execution_channel", "unverified")
    summary = summary.rstrip() + f"\n\n- Execution channel: `{channel}`\n"
    if channel == "direct_rew_runner":
        output_directory = (manifest or {}).get("output_directory")
        location = f" in `{output_directory}`" if output_directory else ""
        summary += f"- Actions Artifact: none; preserve direct workspace output{location} through required Result gates.\n"
    elif channel == "github_actions":
        artifact = (manifest or {}).get("artifact") or {}
        days = artifact.get("retention_days", req.retention_days)
        artifact_name = artifact.get(
            "name", f"{req.artifact_prefix}-{req.execution_id}"
        )
        summary += (
            f"- Artifact: temporary transfer evidence for {days} days "
            f"(`{artifact_name}`); it is not a permanent Result record.\n"
        )
    else:
        summary += "- Artifact and workspace provenance: unverified.\n"
    if req.mode == "formal_research":
        summary += "- Result registration status: `pending`; a successful workflow execution is not a registered formal Result.\n"
    return summary


def render_dry_run_summary(req: ValidatedRequest, command: Sequence[str]) -> str:
    """Render dry-run Markdown summary without market data or performance numbers."""
    return "\n".join(
        [
            f"## Dry run — {req.spec.title}",
            "",
            "Command validated; no market data was processed and no performance results were generated.",
            "",
            f"- Execution ID: `{req.execution_id}`",
            f"- Profile: `{req.profile}`",
            f"- Resolved script command: `{shlex.join(command)}`",
            "",
        ]
    )


def render_failure_summary(
    study_id: str, error_message: str, *, execution_id: str | None = None
) -> str:
    """Render a concise sanitized error summary without exposing secrets."""
    safe_msg = re.sub(r"[\r\n]+", " ", error_message).strip()[:500]
    title = (
        STUDY_REGISTRY[study_id].title
        if study_id in STUDY_REGISTRY
        else study_id or "Research Workflow"
    )
    return "\n".join(
        [
            f"## Execution failed — {title}",
            "",
            f"- Execution ID: `{execution_id or 'unknown'}`",
            f"- Error: `{safe_msg}`",
            "",
        ]
    )


def _append_text(path: Path | None, text: str) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")


def _clean_subprocess_env(env: Mapping[str, str]) -> dict[str, str]:
    cleaned = dict(env)
    for key in (
        "VIRTUAL_ENV",
        "PYTHONHOME",
        "UV_PROJECT_ENVIRONMENT",
        "UV_WORKING_DIR",
        "UV_PROJECT",
    ):
        cleaned.pop(key, None)
    return cleaned


def execute_workflow_request(
    raw: Mapping[str, Any],
    *,
    repo_root: Path,
    execution_id: str | None = None,
    step_summary_path: Path | None = None,
    github_output_path: Path | None = None,
    env: Mapping[str, str] | None = None,
    runner: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Validate request, invoke Script, verify outputs, write manifest, and emit summary."""
    env_map = env if env is not None else os.environ
    study_id_raw = _clean_str(raw.get("study_id"))
    exec_id_raw = _clean_str(execution_id or raw.get("execution_id"))
    try:
        channel = _execution_channel(env_map)
        req = validate_request(raw, repo_root=repo_root, execution_id=execution_id)
        if (
            req.mode == "formal_research"
            and channel not in req.spec.formal_execution_channels
        ):
            raise WorkflowValidationError(
                f"Study {req.study_id!r} does not authorize formal execution "
                f"through {channel!r}"
            )
        cmd, output_dir = build_script_command(req, repo_root=repo_root)
        if req.mode == "dry_run":
            runner(
                cmd,
                cwd=repo_root,
                env=_clean_subprocess_env(env_map),
                check=True,
            )
            dry_summary = render_dry_run_summary(req, cmd)
            if step_summary_path is not None:
                _append_text(step_summary_path, dry_summary)
            if channel == "direct_rew_runner":
                print(dry_summary)
            if channel == "github_actions":
                _append_text(
                    github_output_path,
                    "\n".join(
                        [
                            "executed=false",
                            f"execution_id={req.execution_id}",
                            "output_dir=",
                            "artifact_name=",
                        ]
                    ),
                )
            payload = {
                "executed": False,
                "mode": "dry_run",
                "study_id": req.study_id,
                "execution_id": req.execution_id,
                "execution_channel": channel,
                "command": cmd,
            }
            print(json.dumps(payload, indent=2))
            return payload
        if output_dir.exists():
            raise WorkflowValidationError(
                f"Output directory already exists for execution ID {req.execution_id!r}; "
                "use a new execution ID to preserve prior outputs."
            )

        runner(
            cmd,
            cwd=repo_root,
            env=_clean_subprocess_env(env_map),
            check=True,
        )
        verification = verify_study_outputs(req, output_dir)
        manifest_path = write_workflow_manifest(
            req,
            output_dir,
            verification,
            command=cmd,
            repo_root=repo_root,
            env=env_map,
        )
        manifest = _read_json(manifest_path)
        summary_md = render_study_summary(
            req, output_dir, verification, manifest=manifest
        )
        if step_summary_path is not None:
            _append_text(step_summary_path, summary_md)
        if channel == "direct_rew_runner":
            print(summary_md)
        rel_output = str(output_dir.relative_to(repo_root.resolve()))
        artifact_name = (
            f"{req.artifact_prefix}-{req.execution_id}"
            if channel == "github_actions"
            else None
        )
        if channel == "github_actions":
            _append_text(
                github_output_path,
                "\n".join(
                    [
                        "executed=true",
                        f"execution_id={req.execution_id}",
                        f"output_dir={rel_output}",
                        f"artifact_name={artifact_name}",
                    ]
                ),
            )
        payload = {
            "executed": True,
            "mode": req.mode,
            "study_id": req.study_id,
            "execution_id": req.execution_id,
            "execution_channel": channel,
            "repository_commit": manifest.get("repository_commit"),
            "output_dir": rel_output,
            "artifact_name": artifact_name,
            "row_count": verification["row_count"],
            "comparison_count": verification["comparison_count"],
            "total_output_files": verification["total_output_files"],
            "output_files": verification["output_files"],
            "manifest_sha256": _sha256_file(manifest_path),
        }
        print(json.dumps(payload, indent=2))
        return payload
    except (
        WorkflowValidationError,
        OutputIntegrityError,
        OSError,
        subprocess.CalledProcessError,
    ) as exc:
        failure_summary = render_failure_summary(
            study_id_raw, str(exc), execution_id=exec_id_raw or None
        )
        if step_summary_path is not None:
            _append_text(step_summary_path, failure_summary)
        elif env_map.get("GITHUB_ACTIONS", "").lower() != "true":
            print(failure_summary, file=sys.stderr)
        raise


def _request_from_env(env: Mapping[str, str]) -> dict[str, Any]:
    prefix = "REW_"
    mapping: dict[str, Any] = {}
    for key in (
        "study_id",
        "profile",
        "mode",
        "data_rights_confirmed",
        "publish_results_confirmed",
        "calendar_path",
        "calendar_sha256",
        "fixed_period",
        "research_start",
        "research_end",
        "oos_start",
        "end",
        "initial_capital",
        "monthly_contribution",
        "contribution_day",
        "buy_fee_bps",
        "sell_fee_bps",
        "sell_tax_bps",
        "min_fee",
        "slippage_bps",
        "dividend_mode",
        "study_params_json",
        "retention_days",
        "artifact_prefix",
        "execution_id",
    ):
        env_key = f"{prefix}{key.upper()}"
        if env_key in env:
            mapping[key] = env[env_key]
    if not mapping.get("execution_id"):
        if env.get("GITHUB_ACTIONS", "").lower() == "true":
            run_id = env.get("GITHUB_RUN_ID")
            run_attempt = env.get("GITHUB_RUN_ATTEMPT")
            if run_id and run_attempt:
                mapping["execution_id"] = f"github-{run_id}-{run_attempt}"
        if not mapping.get("execution_id"):
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            mapping["execution_id"] = f"local-{stamp}-{uuid.uuid4().hex[:12]}"
    return mapping


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for GitHub Actions reusable research workflow execution."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="subcommand", required=True)
    run_parser = subparsers.add_parser("run", help="Execute from REW_* env vars")
    run_parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(os.environ.get("GITHUB_WORKSPACE") or Path.cwd()),
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.subcommand == "run":
        try:
            channel = _execution_channel(os.environ)
            raw = _request_from_env(os.environ)
            step_summary = (
                Path(os.environ["GITHUB_STEP_SUMMARY"])
                if channel == "github_actions" and os.environ.get("GITHUB_STEP_SUMMARY")
                else None
            )
            github_output = (
                Path(os.environ["GITHUB_OUTPUT"])
                if channel == "github_actions" and os.environ.get("GITHUB_OUTPUT")
                else None
            )
            execute_workflow_request(
                raw,
                repo_root=args.repo_root.resolve(),
                step_summary_path=step_summary,
                github_output_path=github_output,
                env=os.environ,
            )
            return 0
        except (
            WorkflowValidationError,
            OutputIntegrityError,
            OSError,
            subprocess.CalledProcessError,
        ) as exc:
            if os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
                print(f"::error::{exc}", file=sys.stderr)
            else:
                print(f"error: {exc}", file=sys.stderr)
            return 1
    return 1  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
