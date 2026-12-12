"""Decision-only daily allocation and separately matured strategy valuation."""

from __future__ import annotations

import math
import statistics
from datetime import date, datetime
from itertools import pairwise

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

STRATEGY_ID = "buy_and_hold_daily"


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value):
        raise ContractValidationError(f"{name} must be finite")
    return float(value)


class BuyAndHoldStrategy(Strategy):
    """One unconditional entry; the integrated baseline supplies Up signals."""

    def __init__(self, *, fee_bps: float = 0.0, currency: str = "USD"):
        fee = _finite(fee_bps, "fee_bps") / 10000
        if not 0 <= fee < 1:
            raise ContractValidationError("fee_bps must be in [0, 10000)")
        if not currency.strip():
            raise ContractValidationError("currency must be declared")
        self.fee = fee
        self.currency = currency

    def run(
        self,
        market_data: MarketData,
        predictions: PredictionBatch | None = None,
    ) -> StrategyResultBatch:
        dates = [item.session_date for item in market_data.observations]
        if len(dates) < 2 or market_data.frequency != "daily":
            raise ContractValidationError("daily strategy needs at least two sessions")
        if market_data.adjustment_semantics != "total_return_proxy":
            raise ContractValidationError("declare a compatible total-return proxy")
        if predictions is not None:
            is_version_two = predictions.schema_version == 2
            if is_version_two:
                _validate_signal_availability(predictions)
            selected = {item.prediction_id: item for item in predictions.selections}
            signals = {}
            for item in predictions.predictions:
                session = item.target_start if is_version_two else item.decision_time
                timestamp_matches_session = (
                    isinstance(item.decision_time, datetime) and type(session) is date
                )
                if (
                    session in signals
                    or item.instrument != market_data.instrument
                    or (
                        not is_version_two
                        and (
                            item.method_id != "always_up"
                            or item.variant_id != "baseline"
                        )
                    )
                    or item.prediction_type != "binary_direction"
                    or item.prediction_value != 1
                    or (item.target_start != session if is_version_two else False)
                    or (is_version_two and not timestamp_matches_session)
                    or (
                        not is_version_two
                        and (
                            item.reliability is None
                            or item.reliability.name != "fixed_confidence_score"
                            or item.reliability.unit != "fixed_acceptance_score"
                            or item.reliability.value != 1
                        )
                    )
                    or selected[item.prediction_id].status
                    is not SelectionStatus.ACCEPTED
                ):
                    raise ContractValidationError("invalid baseline signal")
                signals[session] = item
            if set(signals) != set(dates):
                raise ContractValidationError("missing or unexpected baseline signals")
            for current, following in pairwise(dates):
                if signals[current].target_end != following:
                    raise ContractValidationError("baseline signal horizon mismatch")

        return StrategyResultBatch(
            tuple(
                StrategyResult(
                    result_id=f"{STRATEGY_ID}:{market_data.instrument}:{session}",
                    strategy_id=STRATEGY_ID,
                    instrument=market_data.instrument,
                    decision_time=session,
                    target_end=dates[min(i + 1, len(dates) - 1)],
                    target_exposure=1.0,
                    turnover=float(i == 0),
                    transaction_cost=self.fee if i == 0 else 0.0,
                    intended_execution_time=session if i == 0 else None,
                    currency=self.currency,
                    diagnostics={
                        "fee_basis": "initial_capital_fraction",
                        "execution_assumption": "precommitted_close_proxy",
                        "tradability_verified": False,
                        "terminal_mark": i == len(dates) - 1,
                    },
                )
                for i, session in enumerate(dates)
            )
        )


def daily_strategy_outcomes(
    results: StrategyResultBatch, market_data: MarketData
) -> StrategyOutcomeBatch:
    """Observe the actual interval returns without modifying decision records."""
    prices = {item.session_date: item.price for item in market_data.observations}
    return StrategyOutcomeBatch(
        tuple(
            StrategyOutcome(
                result_id=item.result_id,
                target_observed_start=item.decision_time,
                target_observed_end=item.target_end,
                realized_return=(
                    prices[item.target_end] / prices[item.decision_time] - 1
                ),
                label_matured_at=item.target_end,
                outcome_available_at=None,
            )
            for item in results.results
            if item.target_end > item.decision_time
        )
    )


class DailyStrategyEvaluator(StrategyEvaluator):
    """Evaluate complete daily full-exposure intervals; no invented first return."""

    def __init__(self, *, initial_capital: float = 100000, risk_free_rate: float = 0.0):
        self.initial_capital = _finite(initial_capital, "initial_capital")
        self.risk_free_rate = _finite(risk_free_rate, "risk_free_rate")
        if self.initial_capital <= 0 or self.risk_free_rate <= -1:
            raise ContractValidationError("invalid capital or risk-free rate")

    def equity(
        self, results: StrategyResultBatch, outcomes: StrategyOutcomeBatch
    ) -> list[dict]:
        validate_strategy_outcome_links(results, outcomes)
        rows = results.results
        if len(rows) < 2:
            raise ContractValidationError("at least two daily sessions are required")
        if any(
            row.strategy_id != STRATEGY_ID
            or row.instrument != rows[0].instrument
            or row.currency != rows[0].currency
            or row.target_exposure != 1
            or row.turnover != float(i == 0)
            or row.transaction_cost >= 1
            or (i != 0 and row.transaction_cost != 0)
            or row.realized_return is not None
            or row.total_value is not None
            for i, row in enumerate(rows)
        ):
            raise ContractValidationError("incompatible daily strategy decisions")
        if rows[-1].target_end != rows[-1].decision_time:
            raise ContractValidationError("terminal valuation must not imply a sale")
        linked = {item.result_id: item for item in outcomes.outcomes}
        if set(linked) != {item.result_id for item in rows[:-1]}:
            raise ContractValidationError("incomplete daily interval outcomes")
        capital = self.initial_capital
        value = capital * (1 - rows[0].transaction_cost)
        peak = capital
        equity = []
        for i, row in enumerate(rows):
            session = row.decision_time
            if type(session) is not date:
                raise ContractValidationError("daily valuation requires session dates")
            daily_return = None
            if i:
                previous = rows[i - 1]
                outcome = linked[previous.result_id]
                if (
                    previous.decision_time >= session
                    or previous.target_end != session
                    or outcome.target_observed_start != previous.decision_time
                    or outcome.target_observed_end != session
                    or outcome.label_matured_at != session
                    or (
                        outcome.outcome_available_at is not None
                        and outcome.outcome_available_at > rows[-1].decision_time
                    )
                    or outcome.realized_return is None
                    or outcome.realized_return <= -1
                ):
                    raise ContractValidationError("invalid or immature daily outcome")
                daily_return = outcome.realized_return
                value *= 1 + daily_return
            if not math.isfinite(value) or value <= 0:
                raise ContractValidationError("invalid daily valuation")
            peak = max(peak, value)
            equity.append(
                {
                    "session": session.isoformat(),
                    "asset_value": value,
                    "cash_value": 0.0,
                    "total_value": value,
                    "daily_return": daily_return,
                    "drawdown": value / peak - 1,
                    "exposure": row.target_exposure,
                    "turnover": row.turnover,
                    "fee_amount": capital * row.transaction_cost,
                }
            )
        return equity

    def evaluate(
        self, results: StrategyResultBatch, outcomes: StrategyOutcomeBatch
    ) -> Metrics:
        equity = self.equity(results, outcomes)
        return self.metrics_from_equity(equity)

    def metrics_from_equity(self, equity: list[dict]) -> Metrics:
        """Reusable metric computation over a validated daily equity series."""
        capital = self.initial_capital
        final = equity[-1]["total_value"]
        years = (
            date.fromisoformat(equity[-1]["session"])
            - date.fromisoformat(equity[0]["session"])
        ).days / 365.25
        returns = [row["daily_return"] for row in equity[1:]]
        volatility = statistics.stdev(returns) if len(returns) > 1 else None
        daily_rf = (1 + self.risk_free_rate) ** (1 / 252) - 1
        cagr = (final / capital) ** (1 / years) - 1 if years > 0 else None
        mdd = min(row["drawdown"] for row in equity)
        values = {
            "initial_capital": capital,
            "final_equity": final,
            "total_return": final / capital - 1,
            "cagr": cagr,
            "mdd": mdd,
            "annualized_volatility": (
                volatility * math.sqrt(252) if volatility is not None else None
            ),
            "sharpe": (
                (statistics.mean(returns) - daily_rf) / volatility * math.sqrt(252)
                if volatility is not None and volatility > 0
                else None
            ),
            "calmar": cagr / abs(mdd) if cagr is not None and mdd < 0 else None,
            "session_count": len(equity),
            "trade_count": sum(row["turnover"] > 0 for row in equity),
            "total_transaction_cost": sum(row["fee_amount"] for row in equity),
        }
        return Metrics(
            tuple(
                Metric(name=name, value=value, method_id=STRATEGY_ID)
                for name, value in values.items()
            )
        )
