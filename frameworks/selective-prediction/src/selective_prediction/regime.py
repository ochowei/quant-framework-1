"""Causal market regime detection using configurable SMAs and hysteresis buffer bands (I02)."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import Enum

from .contracts import ContractValidationError, MarketData, MarketObservation


class RegimeBandState(str, Enum):
    """Per-SMA hysteresis state relative to its buffer band."""

    WARMUP = "warmup"
    ABOVE = "above"
    BELOW = "below"


@dataclass(frozen=True, slots=True)
class SmaBandRule:
    """Configuration for a single SMA and percentage hysteresis buffer band."""

    name: str
    window: int
    buffer_pct: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ContractValidationError("SmaBandRule.name must be a non-empty string")
        if (
            isinstance(self.window, bool)
            or not isinstance(self.window, int)
            or self.window < 1
        ):
            raise ContractValidationError(
                "SmaBandRule.window must be a positive integer"
            )
        if (
            isinstance(self.buffer_pct, bool)
            or not isinstance(self.buffer_pct, (int, float))
            or not math.isfinite(self.buffer_pct)
            or self.buffer_pct < 0.0
        ):
            raise ContractValidationError(
                "SmaBandRule.buffer_pct must be finite and nonnegative"
            )
        object.__setattr__(self, "buffer_pct", float(self.buffer_pct))


@dataclass(frozen=True, slots=True)
class RegimeDetectorConfig:
    """Configuration for multi-rule causal market regime detection."""

    signal_instrument: str
    rules: tuple[SmaBandRule, ...]
    missing_data_policy: str = "carry_prior"
    split_mode: str = "legacy"

    def __post_init__(self) -> None:
        if (
            not isinstance(self.signal_instrument, str)
            or not self.signal_instrument.strip()
        ):
            raise ContractValidationError(
                "signal_instrument must be a non-empty string"
            )
        if not self.rules:
            raise ContractValidationError(
                "RegimeDetectorConfig.rules must be non-empty"
            )
        names = [rule.name for rule in self.rules]
        if len(set(names)) != len(names):
            raise ContractValidationError(
                "RegimeDetectorConfig.rules names must be unique"
            )
        if self.missing_data_policy not in ("carry_prior", "reject"):
            raise ContractValidationError(
                "missing_data_policy must be 'carry_prior' or 'reject'"
            )
        if self.split_mode not in ("legacy", "raw_split_aware"):
            raise ContractValidationError("invalid split_mode")


@dataclass(frozen=True, slots=True)
class SmaRuleObservation:
    """Causal SMA, buffer band, and hysteresis state at one session."""

    name: str
    window: int
    sma: float | None
    upper_band: float | None
    lower_band: float | None
    state: RegimeBandState


@dataclass(frozen=True, slots=True)
class RegimeObservation:
    """Composite causal market regime state at one session."""

    session_date: date
    signal_instrument: str
    signal_price: float | None
    signal_available: bool
    is_warmup: bool
    above_count: int
    regime_id: str
    rule_states: Mapping[str, SmaRuleObservation]


def _composite_regime_id(
    rule_states: Mapping[str, SmaRuleObservation], total_rules: int
) -> tuple[bool, int, str]:
    if any(obs.state is RegimeBandState.WARMUP for obs in rule_states.values()):
        above_count = sum(
            1 for obs in rule_states.values() if obs.state is RegimeBandState.ABOVE
        )
        return True, above_count, "warmup"
    above_count = sum(
        1 for obs in rule_states.values() if obs.state is RegimeBandState.ABOVE
    )
    if above_count == total_rules:
        return False, above_count, "all_above"
    if above_count == 0:
        return False, 0, "all_below"
    return False, above_count, "partial_above"


class MarketRegimeDetector:
    """Causal SMA-band regime detector with per-rule hysteresis and warmup protection."""

    def __init__(self, config: RegimeDetectorConfig) -> None:
        if not isinstance(config, RegimeDetectorConfig):
            raise ContractValidationError("config must be a RegimeDetectorConfig")
        self.config = config

    def detect(
        self,
        market_data: MarketData,
        *,
        sessions: tuple[date, ...] | None = None,
    ) -> tuple[RegimeObservation, ...]:
        """Compute causal regime states chronologically without future data."""
        if not isinstance(market_data, MarketData):
            raise ContractValidationError("market_data must be a MarketData instance")
        if market_data.instrument != self.config.signal_instrument:
            raise ContractValidationError(
                f"market_data.instrument {market_data.instrument!r} does not match "
                f"configured signal_instrument {self.config.signal_instrument!r}"
            )
        if (
            self.config.split_mode == "raw_split_aware"
            and market_data.adjustment_semantics != "unadjusted_close"
        ):
            raise ContractValidationError(
                "raw split-aware signals require declared unadjusted_close prices"
            )

        obs_by_date: dict[date, MarketObservation] = {
            obs.session_date: obs for obs in market_data.observations
        }
        actions = market_data.actions_by_session()
        independent_dates = {
            event.effective_session for event in market_data.corporate_actions
        }
        if sessions is None:
            target_sessions = tuple(sorted(set(obs_by_date) | independent_dates))
            all_dates = target_sessions
            target_set = set(target_sessions)
        else:
            if not sessions:
                raise ContractValidationError(
                    "sessions must be non-empty when provided"
                )
            if list(sessions) != sorted(set(sessions)):
                raise ContractValidationError("sessions must be unique and ascending")
            target_sessions = sessions
            target_set = set(target_sessions)
            # Include prior signal observations strictly before sessions[0] for causal warmup,
            # plus all target_sessions in chronological order.
            if any(
                target_sessions[0] <= day <= target_sessions[-1]
                and day not in target_set
                for day in independent_dates
            ):
                raise ContractValidationError(
                    "corporate action session missing from calendar"
                )
            prior_dates = tuple(
                sorted(
                    day
                    for day in set(obs_by_date) | independent_dates
                    if day < target_sessions[0]
                )
            )
            all_dates = prior_dates + target_sessions

        buffers: dict[str, deque[float]] = {
            rule.name: deque(maxlen=rule.window) for rule in self.config.rules
        }
        prev_states: dict[str, SmaRuleObservation] = {
            rule.name: SmaRuleObservation(
                name=rule.name,
                window=rule.window,
                sma=None,
                upper_band=None,
                lower_band=None,
                state=RegimeBandState.WARMUP,
            )
            for rule in self.config.rules
        }

        results: list[RegimeObservation] = []
        total_rules = len(self.config.rules)

        for day in all_dates:
            obs = obs_by_date.get(day)
            in_target = day in target_set
            if obs is not None and self.config.split_mode == "raw_split_aware":
                # A timestamp cannot be compared without an intraday cutoff and
                # exchange timezone. A later date is definitely unavailable.
                if isinstance(obs.available_at, datetime):
                    raise ContractValidationError(
                        "signal observation availability needs an explicit decision cutoff"
                    )
                if obs.available_at is not None and obs.available_at > day:
                    obs = None
            if self.config.split_mode == "raw_split_aware":
                for event in actions.get(day, ()):
                    if event.kind != "split":
                        continue
                    event.require_daily_availability()
                    ratio = event.value
                    for rule in self.config.rules:
                        buffers[rule.name] = deque(
                            (value / ratio for value in buffers[rule.name]),
                            maxlen=rule.window,
                        )
                        prior = prev_states[rule.name]
                        if prior.sma is not None:
                            prev_states[rule.name] = replace(
                                prior,
                                sma=prior.sma / ratio,
                                upper_band=(
                                    prior.upper_band / ratio
                                    if prior.upper_band is not None
                                    else None
                                ),
                                lower_band=(
                                    prior.lower_band / ratio
                                    if prior.lower_band is not None
                                    else None
                                ),
                            )
            if obs is None:
                if in_target and self.config.missing_data_policy == "reject":
                    raise ContractValidationError(
                        f"missing signal observation for {self.config.signal_instrument!r} "
                        f"on {day.isoformat()}"
                    )
                if in_target:
                    snapshot_rules = dict(prev_states)
                    is_warmup, above_count, regime_id = _composite_regime_id(
                        snapshot_rules, total_rules
                    )
                    results.append(
                        RegimeObservation(
                            session_date=day,
                            signal_instrument=self.config.signal_instrument,
                            signal_price=None,
                            signal_available=False,
                            is_warmup=is_warmup,
                            above_count=above_count,
                            regime_id=regime_id,
                            rule_states=snapshot_rules,
                        )
                    )
                continue

            price = obs.price
            current_rules: dict[str, SmaRuleObservation] = {}
            for rule in self.config.rules:
                buf = buffers[rule.name]
                buf.append(price)
                prior = prev_states[rule.name]
                if len(buf) < rule.window:
                    rule_obs = SmaRuleObservation(
                        name=rule.name,
                        window=rule.window,
                        sma=None,
                        upper_band=None,
                        lower_band=None,
                        state=RegimeBandState.WARMUP,
                    )
                else:
                    sma = sum(buf) / rule.window
                    upper = sma * (1.0 + rule.buffer_pct)
                    lower = sma * (1.0 - rule.buffer_pct)
                    if price > upper:
                        state = RegimeBandState.ABOVE
                    elif price < lower:
                        state = RegimeBandState.BELOW
                    else:
                        state = prior.state
                    rule_obs = SmaRuleObservation(
                        name=rule.name,
                        window=rule.window,
                        sma=sma,
                        upper_band=upper,
                        lower_band=lower,
                        state=state,
                    )
                prev_states[rule.name] = rule_obs
                current_rules[rule.name] = rule_obs

            if in_target:
                is_warmup, above_count, regime_id = _composite_regime_id(
                    current_rules, total_rules
                )
                results.append(
                    RegimeObservation(
                        session_date=day,
                        signal_instrument=self.config.signal_instrument,
                        signal_price=price,
                        signal_available=True,
                        is_warmup=is_warmup,
                        above_count=above_count,
                        regime_id=regime_id,
                        rule_states=current_rules,
                    )
                )

        return tuple(results)
