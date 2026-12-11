"""Independent Strategy and Strategy Evaluation implementations."""

from __future__ import annotations

import math
from dataclasses import replace as dataclass_replace
from datetime import date, datetime

import numpy as np

from .contracts import (
    ContractValidationError,
    MarketData,
    Metric,
    Metrics,
    PredictionBatch,
    SelectionStatus,
    StrategyOutcome,
    StrategyOutcomeBatch,
    StrategyResult,
    StrategyResultBatch,
    _validate_signal_availability,
    validate_strategy_outcome_links,
)
from .interfaces import Strategy, StrategyEvaluator

STRATEGY_IDS = (
    "buy_and_hold",
    "static_60",
    "ma120",
    "vard_a",
    "vard_b",
    "vard_c",
    "vard_d",
)

__all__ = [
    "StrategyOutcome",
    "StrategyOutcomeBatch",
    "VardAllocationStrategy",
    "VardStrategyEvaluator",
]


class VardAllocationStrategy(Strategy):
    """Adapt the seven existing monthly VARD allocations to StrategyResult."""

    def __init__(self, *, transaction_cost_rate: float = 0.001):
        if not math.isfinite(transaction_cost_rate) or transaction_cost_rate < 0:
            raise ValueError("transaction_cost_rate must be finite and nonnegative")
        self.transaction_cost_rate = float(transaction_cost_rate)

    def run(
        self,
        market_data: MarketData,
        predictions: PredictionBatch | None = None,
    ) -> StrategyResultBatch:
        observations = market_data.observations
        by_month: dict[tuple[int, int], list] = {}
        for item in observations:
            by_month.setdefault(
                (item.session_date.year, item.session_date.month), []
            ).append(item)
        months = sorted(by_month)
        version_two_targets = {
            by_month[month][-1].session_date: by_month[months[position + 1]][
                -1
            ].session_date
            for position, month in enumerate(months[:-1])
        }
        signals: dict[tuple[str, date, date], bool] = {}
        if predictions is not None:
            is_version_two = predictions.schema_version == 2
            if is_version_two:
                _validate_signal_availability(predictions)
            selection = {item.prediction_id: item for item in predictions.selections}
            for prediction in predictions.predictions:
                if is_version_two:
                    decision_session = prediction.target_start
                    if (
                        prediction.instrument != market_data.instrument
                        or prediction.method_id != "vard"
                        or prediction.variant_id not in ("A", "B", "C", "D")
                        or prediction.prediction_type != "expected_return"
                        or type(decision_session) is not date
                        or not isinstance(prediction.decision_time, datetime)
                        or version_two_targets.get(decision_session) is None
                        or prediction.target_end
                        != version_two_targets.get(decision_session)
                    ):
                        raise ContractValidationError("incompatible VARD signal")
                else:
                    if prediction.instrument != market_data.instrument:
                        continue
                    if (
                        prediction.method_id != "vard"
                        or prediction.variant_id not in "ABCD"
                    ):
                        continue
                    decision_session = prediction.decision_time
                if prediction.target_end is None or not isinstance(
                    prediction.target_end, date
                ):
                    continue
                if is_version_two and type(prediction.target_end) is not date:
                    raise ContractValidationError("incompatible VARD signal")
                signals[
                    (
                        prediction.variant_id,
                        decision_session,
                        prediction.target_end,
                    )
                ] = (
                    selection[prediction.prediction_id].status
                    is SelectionStatus.ACCEPTED
                )

        results: list[StrategyResult] = []
        previous = {strategy_id: 1.0 for strategy_id in STRATEGY_IDS}
        for position, month in enumerate(months[:-1]):
            next_month = months[position + 1]
            decision_observation = by_month[month][-1]
            target_end = by_month[next_month][-1].session_date
            decision_time = decision_observation.session_date
            prior_prices = [
                item.price
                for item in observations
                if item.session_date <= decision_time
            ]
            below_ma120 = len(prior_prices) >= 120 and prior_prices[-1] <= float(
                np.mean(prior_prices[-120:])
            )
            exposures = {
                "buy_and_hold": 1.0,
                "static_60": 0.6,
                "ma120": 0.6 if below_ma120 else 1.0,
            }
            for variant in "ABCD":
                defensive = signals.get((variant, decision_time, target_end), False)
                exposures[f"vard_{variant.lower()}"] = 0.6 if defensive else 1.0

            for strategy_id in STRATEGY_IDS:
                exposure = exposures[strategy_id]
                turnover = abs(exposure - previous[strategy_id])
                transaction_cost = self.transaction_cost_rate * turnover
                result_id = (
                    f"{strategy_id}:{market_data.instrument}:"
                    f"{decision_time.isoformat()}:{target_end.isoformat()}"
                )
                results.append(
                    StrategyResult(
                        result_id=result_id,
                        strategy_id=strategy_id,
                        instrument=market_data.instrument,
                        decision_time=decision_time,
                        target_end=target_end,
                        target_exposure=exposure,
                        turnover=turnover,
                        transaction_cost=transaction_cost,
                        intended_execution_time=decision_time,
                        intended_execution_price=decision_observation.price,
                        diagnostics={
                            "transaction_cost_rate": self.transaction_cost_rate,
                            "cash_return": 0.0,
                            "execution_assumption": "same_close_unverified",
                            "tradability_verified": False,
                        },
                    )
                )
                previous[strategy_id] = exposure
        return StrategyResultBatch(tuple(results))


class VardStrategyEvaluator(StrategyEvaluator):
    """Evaluate results only after their separate market outcomes mature."""

    def evaluate(
        self, results: StrategyResultBatch, outcomes: StrategyOutcomeBatch
    ) -> Metrics:
        validate_strategy_outcome_links(results, outcomes)
        outcome_by_id = {item.result_id: item for item in outcomes.outcomes}
        groups: dict[str, list[StrategyResult]] = {}
        for result in results.results:
            groups.setdefault(result.strategy_id, []).append(result)

        metrics: list[Metric] = []
        for strategy_id, group in groups.items():
            eligible = [
                (result, outcome_by_id[result.result_id])
                for result in group
                if result.result_id in outcome_by_id
                and outcome_by_id[result.result_id].label_matured_at is not None
                and outcome_by_id[result.result_id].target_observed_end is not None
                and outcome_by_id[result.result_id].realized_return is not None
            ]
            eligible.sort(key=lambda pair: pair[0].decision_time)
            returns = np.asarray(
                [
                    result.target_exposure * outcome.realized_return
                    - result.transaction_cost
                    for result, outcome in eligible
                ],
                dtype=float,
            )
            if not np.isfinite(returns).all():
                raise ContractValidationError("strategy returns must be finite")
            wealth = np.r_[1.0, np.cumprod(1.0 + returns)]
            defense = [
                (result, outcome)
                for result, outcome in eligible
                if result.target_exposure < 1.0
            ]
            volatility = (
                float(np.std(returns, ddof=1)) if len(returns) > 1 else math.nan
            )
            terminal = float(wealth[-1])
            cagr = (
                float(terminal ** (12 / len(returns)) - 1)
                if len(returns) and terminal >= 0
                else None
            )
            sharpe = (
                float(math.sqrt(12) * returns.mean() / volatility)
                if len(returns) > 1 and volatility > 0
                else None
            )
            mdd = (
                float((wealth / np.maximum.accumulate(wealth) - 1).min())
                if len(returns)
                else None
            )
            defense_losses = sum(outcome.realized_return < 0 for _, outcome in defense)
            values = {
                "periods": (len(returns), None, None, None),
                "defense_count": (len(defense), None, None, None),
                "defense_hit_rate": (
                    defense_losses / len(defense) if defense else None,
                    defense_losses,
                    len(defense),
                    "matured defensive strategy periods",
                ),
                "coverage": (
                    len(defense) / len(returns) if len(returns) else None,
                    len(defense),
                    len(returns),
                    "all matured strategy periods",
                ),
                "cagr": (cagr, None, None, None),
                "sharpe": (sharpe, None, None, None),
                "mdd": (mdd, None, None, None),
                "transaction_cost": (
                    float(sum(result.transaction_cost for result, _ in eligible)),
                    None,
                    None,
                    None,
                ),
                "terminal_value": (terminal, None, None, None),
            }
            for name, (value, numerator, denominator, definition) in values.items():
                metrics.append(
                    Metric(
                        name=name,
                        value=value,
                        numerator=numerator,
                        denominator=denominator,
                        denominator_definition=definition,
                        method_id=strategy_id,
                    )
                )
        return Metrics(tuple(metrics))


def vard_metrics_from_contract(market_data: MarketData, prediction_rows):
    """Produce the legacy strategy table through StrategyResult contracts."""
    import pandas as pd

    from .adapters import vard_batches

    if prediction_rows.empty:
        return pd.DataFrame()
    realized_rows = prediction_rows.dropna(subset=["actual", "target_end"])
    if realized_rows.empty:
        return pd.DataFrame()
    batches = [vard_batches(prediction_rows, variant) for variant in "ABCD"]
    signals = PredictionBatch(
        predictions=tuple(
            prediction for batch in batches for prediction in batch.predictions
        ),
        selections=tuple(
            selection for batch in batches for selection in batch.selections
        ),
    )
    results = VardAllocationStrategy().run(market_data, signals)
    row_by_decision = {
        pd.Timestamp(row.decision_date).date(): row
        for row in realized_rows.itertuples(index=False)
    }
    selected = sorted(
        (item for item in results.results if item.decision_time in row_by_decision),
        key=lambda item: (
            item.decision_time,
            STRATEGY_IDS.index(item.strategy_id),
        ),
    )
    previous = {strategy_id: 1.0 for strategy_id in STRATEGY_IDS}
    selected_results = []
    for item in selected:
        turnover = abs(item.target_exposure - previous[item.strategy_id])
        selected_results.append(
            dataclass_replace(
                item,
                turnover=turnover,
                transaction_cost=0.001 * turnover,
            )
        )
        previous[item.strategy_id] = item.target_exposure
    selected_results = tuple(selected_results)
    result_batch = StrategyResultBatch(selected_results)
    outcomes = StrategyOutcomeBatch(
        tuple(
            StrategyOutcome(
                result_id=result.result_id,
                target_observed_start=result.decision_time,
                target_observed_end=result.target_end,
                realized_return=float(row_by_decision[result.decision_time].actual),
                label_matured_at=result.target_end,
                outcome_available_at=None,
            )
            for result in selected_results
        )
    )
    performance = VardStrategyEvaluator().evaluate(result_batch, outcomes)
    labels = {
        "buy_and_hold": "Buy and Hold",
        "static_60": "Static 60%",
        "ma120": "MA120",
        **{f"vard_{letter.lower()}": letter for letter in "ABCD"},
    }
    by_strategy = {}
    for metric in performance.items:
        by_strategy.setdefault(metric.method_id, {})[metric.name] = metric.value
    return pd.DataFrame(
        [
            {
                "strategy": labels[strategy_id],
                "months": values["periods"],
                "defense_count": values["defense_count"],
                "defense_hit_rate": values["defense_hit_rate"],
                "coverage": values["coverage"],
                "cagr": values["cagr"],
                "sharpe": values["sharpe"],
                "mdd": values["mdd"],
                "transaction_cost": values["transaction_cost"],
            }
            for strategy_id, values in by_strategy.items()
        ]
    )
