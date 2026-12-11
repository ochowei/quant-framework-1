"""Multi-asset portfolio performance evaluation and baseline comparison."""

from __future__ import annotations

import math
import statistics
from datetime import date, datetime

from .contracts import (
    ContractValidationError,
    Metric,
    Metrics,
    PortfolioOutcomeBatch,
    PortfolioResultBatch,
    validate_portfolio_outcome_links,
)
from .interfaces import PortfolioEvaluator


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not math.isfinite(value):
        raise ContractValidationError(f"{name} must be finite")
    return float(value)


def _as_date(value: date | datetime) -> date:
    return value.date() if isinstance(value, datetime) else value


class PortfolioStrategyEvaluator(PortfolioEvaluator):
    """Calendar-aware multi-asset portfolio evaluator (SP-054)."""

    def __init__(
        self,
        *,
        initial_capital: float = 100000.0,
        risk_free_rate: float = 0.0,
        trading_days_per_year: int = 252,
    ) -> None:
        self.initial_capital = _finite(initial_capital, "initial_capital")
        self.risk_free_rate = _finite(risk_free_rate, "risk_free_rate")
        if self.initial_capital <= 0 or self.risk_free_rate <= -1:
            raise ContractValidationError("invalid capital or risk_free_rate")
        if trading_days_per_year < 1:
            raise ContractValidationError("trading_days_per_year must be >= 1")
        self.trading_days_per_year = int(trading_days_per_year)

    def evaluate(
        self, results: PortfolioResultBatch, outcomes: PortfolioOutcomeBatch
    ) -> Metrics:
        validate_portfolio_outcome_links(results, outcomes)
        rows = results.results
        if len(rows) < 2:
            raise ContractValidationError(
                "at least two portfolio sessions are required"
            )
        outcome_by_id = {item.result_id: item for item in outcomes.outcomes}

        value = self.initial_capital - rows[0].transaction_cost
        peak = self.initial_capital
        equity_curve: list[dict] = [
            {
                "session": _as_date(rows[0].decision_time),
                "total_value": value,
                "daily_return": None,
                "drawdown": value / peak - 1.0,
                "turnover": rows[0].turnover,
                "transaction_cost": rows[0].transaction_cost,
                "gross_exposure": rows[0].gross_exposure,
                "net_exposure": rows[0].net_exposure,
            }
        ]

        weights = dict(rows[0].actual_weights or rows[0].target_weights)
        holdings = {sym: value * w for sym, w in weights.items()}

        for idx in range(1, len(rows)):
            prev_row = rows[idx - 1]
            cur_row = rows[idx]
            outcome = outcome_by_id.get(prev_row.result_id)
            if (
                outcome is None
                or outcome.label_matured_at is None
                or outcome.target_observed_end is None
            ):
                raise ContractValidationError(
                    "incomplete or immature portfolio outcome"
                )
            prev_value = value
            if idx > 1 and cur_row.turnover > 0 and cur_row.actual_weights is not None:
                # Re-anchor holdings to actual_weights before applying next period returns if rebalanced
                pass
            updated_holdings: dict[str, float] = {}
            for sym, val in holdings.items():
                ret = outcome.instrument_returns.get(sym, 0.0)
                updated_holdings[sym] = val * (1.0 + ret)
            unallocated_cash = value - sum(holdings.values())
            value = (
                unallocated_cash
                + sum(updated_holdings.values())
                - cur_row.transaction_cost
            )
            if not math.isfinite(value) or value <= 0:
                raise ContractValidationError("invalid portfolio valuation")
            daily_ret = value / prev_value - 1.0
            peak = max(peak, value)
            if cur_row.actual_weights is not None:
                holdings = {sym: value * w for sym, w in cur_row.actual_weights.items()}
            else:
                holdings = updated_holdings
            equity_curve.append(
                {
                    "session": _as_date(cur_row.decision_time),
                    "total_value": value,
                    "daily_return": daily_ret,
                    "drawdown": value / peak - 1.0,
                    "turnover": cur_row.turnover,
                    "transaction_cost": cur_row.transaction_cost,
                    "gross_exposure": cur_row.gross_exposure,
                    "net_exposure": cur_row.net_exposure,
                }
            )

        return self.metrics_from_equity(
            equity_curve,
            strategy_id=rows[0].strategy_id,
            portfolio_id=rows[0].portfolio_id,
        )

    def evaluate_results(self, results: PortfolioResultBatch) -> Metrics:
        rows = results.results
        if len(rows) < 2:
            raise ContractValidationError(
                "at least two portfolio sessions are required"
            )
        peak = self.initial_capital
        equity_curve: list[dict] = []
        for idx, row in enumerate(rows):
            if row.total_value is None:
                raise ContractValidationError(
                    "evaluate_results requires total_value on each PortfolioResult"
                )
            val = float(row.total_value)
            peak = max(peak, val)
            daily_ret = (
                val / float(rows[idx - 1].total_value) - 1.0  # type: ignore[arg-type]
                if idx > 0
                else None
            )
            equity_curve.append(
                {
                    "session": _as_date(row.decision_time),
                    "total_value": val,
                    "daily_return": daily_ret,
                    "drawdown": val / peak - 1.0,
                    "turnover": row.turnover,
                    "transaction_cost": row.transaction_cost,
                    "gross_exposure": row.gross_exposure,
                    "net_exposure": row.net_exposure,
                }
            )
        return self.metrics_from_equity(
            equity_curve,
            strategy_id=rows[0].strategy_id,
            portfolio_id=rows[0].portfolio_id,
        )

    def metrics_from_equity(
        self,
        equity: list[dict],
        *,
        strategy_id: str,
        portfolio_id: str,
    ) -> Metrics:
        capital = self.initial_capital
        final = float(equity[-1]["total_value"])
        years = (equity[-1]["session"] - equity[0]["session"]).days / 365.25
        returns = [float(row["daily_return"]) for row in equity[1:]]
        volatility = statistics.stdev(returns) if len(returns) > 1 else None
        daily_rf = (1.0 + self.risk_free_rate) ** (
            1.0 / self.trading_days_per_year
        ) - 1.0
        cagr = (final / capital) ** (1.0 / years) - 1.0 if years > 0 else None
        mdd = min(float(row["drawdown"]) for row in equity)
        ann_factor = math.sqrt(self.trading_days_per_year)
        values = {
            "initial_capital": capital,
            "final_equity": final,
            "total_return": final / capital - 1.0,
            "cagr": cagr,
            "mdd": mdd,
            "annualized_volatility": (
                volatility * ann_factor if volatility is not None else None
            ),
            "sharpe": (
                (statistics.mean(returns) - daily_rf) / volatility * ann_factor
                if volatility is not None and volatility > 0
                else None
            ),
            "calmar": cagr / abs(mdd) if cagr is not None and mdd < 0 else None,
            "session_count": float(len(equity)),
            "trade_count": float(sum(row["turnover"] > 0 for row in equity)),
            "total_turnover": sum(float(row["turnover"]) for row in equity),
            "total_transaction_cost": sum(
                float(row["transaction_cost"]) for row in equity
            ),
            "mean_gross_exposure": statistics.mean(
                float(row["gross_exposure"]) for row in equity
            ),
            "mean_net_exposure": statistics.mean(
                float(row["net_exposure"]) for row in equity
            ),
        }
        return Metrics(
            tuple(
                Metric(
                    name=name,
                    value=value,
                    method_id=None,
                    strategy_id=strategy_id,
                    portfolio_id=portfolio_id,
                )
                for name, value in values.items()
            )
        )


def excess_return_metric(
    strategy_metrics: Metrics,
    baseline_metrics: Metrics,
    *,
    metric_name: str = "total_return",
) -> Metric:
    """Compute excess return between two compatible portfolio Metrics batches."""
    strat_map = {item.name: item for item in strategy_metrics.items}
    base_map = {item.name: item for item in baseline_metrics.items}
    if metric_name not in strat_map or metric_name not in base_map:
        raise ContractValidationError(f"missing {metric_name!r} for excess return")
    s_item = strat_map[metric_name]
    b_item = base_map[metric_name]
    value = (
        s_item.value - b_item.value
        if s_item.value is not None and b_item.value is not None
        else None
    )
    return Metric(
        name=f"excess_{metric_name}",
        value=value,
        method_id=None,
        strategy_id=s_item.strategy_id,
        portfolio_id=s_item.portfolio_id,
        cohort_id=b_item.strategy_id,
    )
