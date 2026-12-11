"""Structural protocols for the shared selective-prediction capabilities."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol, TypeVar

from .contracts import (
    MarketData,
    Metrics,
    OutcomeBatch,
    PortfolioOutcomeBatch,
    PortfolioResultBatch,
    PredictionBatch,
    ReliabilityEstimate,
    Selection,
    StrategyOutcomeBatch,
    StrategyResultBatch,
)

PreparedT = TypeVar("PreparedT")
PredictionValueT = TypeVar("PredictionValueT")
StateT = TypeVar("StateT")


@dataclass(frozen=True, slots=True)
class PredictionRequest:
    market_data: MarketData
    instrument: str
    settings: Mapping[str, Any]
    decision_times: tuple[date | datetime, ...] = ()


class DataInput(Protocol):
    def load(
        self,
        reference: str,
        *,
        instrument: str,
        price_field: str,
        member: str | None = None,
    ) -> MarketData: ...


class FeaturePreparation(Protocol[PreparedT]):
    def prepare(
        self,
        market_data: MarketData,
        *,
        information_cutoff: date | datetime,
        configuration: Mapping[str, Any],
    ) -> PreparedT: ...


class Predictor(Protocol[PreparedT, PredictionValueT, StateT]):
    def fit(
        self, prepared: PreparedT, *, training_cutoff: date | datetime
    ) -> StateT: ...

    def predict(self, prepared: PreparedT, *, state: StateT) -> PredictionValueT: ...


class ReliabilityEstimator(Protocol[PredictionValueT, StateT]):
    def estimate(
        self, prediction: PredictionValueT, *, state: StateT
    ) -> ReliabilityEstimate | None: ...


class Selector(Protocol[PredictionValueT]):
    def select(
        self,
        prediction: PredictionValueT,
        reliability: ReliabilityEstimate | None,
    ) -> Selection: ...


class SelectivePredictionMethod(Protocol):
    def run(self, request: PredictionRequest) -> PredictionBatch: ...


class PredictionEvaluator(Protocol):
    def evaluate(
        self, predictions: PredictionBatch, outcomes: OutcomeBatch
    ) -> Metrics: ...


class Strategy(Protocol):
    def run(
        self,
        market_data: MarketData,
        predictions: PredictionBatch | None = None,
    ) -> StrategyResultBatch: ...


class StrategyEvaluator(Protocol):
    def evaluate(
        self, results: StrategyResultBatch, outcomes: StrategyOutcomeBatch
    ) -> Metrics: ...


class PortfolioStrategy(Protocol):
    def run(
        self,
        market_data: Any,
        predictions: Mapping[str, PredictionBatch] | None = None,
    ) -> PortfolioResultBatch: ...


class PortfolioEvaluator(Protocol):
    def evaluate(
        self, results: PortfolioResultBatch, outcomes: PortfolioOutcomeBatch
    ) -> Metrics: ...
