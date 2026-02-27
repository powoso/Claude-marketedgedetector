"""Portfolio & Risk Management.

Implements Kelly criterion with shrinkage, correlation-adjusted position sizing,
drawdown limits, diversification scoring, and capital allocation optimization.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Optional

import numpy as np
from scipy.optimize import minimize

from marketedge.config import RiskConfig
from marketedge.models import EdgeOpportunity, Position

logger = logging.getLogger(__name__)


class PortfolioManager:
    """Manages position sizing, risk limits, and capital allocation."""

    def __init__(
        self,
        risk_config: RiskConfig,
        bankroll: float = 10_000.0,
    ) -> None:
        self.cfg = risk_config
        self.bankroll = bankroll
        self._positions: list[Position] = []
        self._peak_bankroll: float = bankroll

    # ------------------------------------------------------------------
    # Kelly criterion
    # ------------------------------------------------------------------

    def kelly_fraction(
        self,
        predicted_prob: float,
        market_price: float,
        is_correlated: bool = False,
    ) -> float:
        """Compute Kelly fraction for a binary bet.

        Full Kelly: f* = (p * (b+1) - 1) / b
        where p = predicted probability, b = odds = (1/price - 1)

        We default to half-Kelly (or quarter-Kelly for correlated positions)
        for safety.
        """
        if market_price <= 0 or market_price >= 1:
            return 0.0
        if predicted_prob <= market_price:
            return 0.0  # No edge

        # Bet on YES: pay market_price, win 1 if YES
        b = (1.0 / market_price) - 1.0
        f_star = (predicted_prob * (b + 1) - 1) / b

        if f_star <= 0:
            return 0.0

        shrinkage = (
            self.cfg.correlated_kelly_fraction
            if is_correlated
            else self.cfg.default_kelly_fraction
        )
        return f_star * shrinkage

    def position_size_usd(
        self,
        predicted_prob: float,
        market_price: float,
        is_correlated: bool = False,
    ) -> float:
        """Dollar amount to allocate based on Kelly criterion."""
        frac = self.kelly_fraction(predicted_prob, market_price, is_correlated)
        size = frac * self.bankroll

        # Cap at max single position
        max_size = self.bankroll * (self.cfg.max_single_position_pct / 100)
        return min(size, max_size)

    # ------------------------------------------------------------------
    # Correlation-adjusted sizing
    # ------------------------------------------------------------------

    def correlation_adjusted_sizes(
        self,
        opportunities: list[EdgeOpportunity],
        correlation_matrix: Optional[np.ndarray] = None,
    ) -> list[EdgeOpportunity]:
        """Adjust position sizes when opportunities are correlated.

        If no correlation matrix provided, assumes independence.
        When correlated positions exist, reduces each proportionally to
        keep total effective exposure within limits.
        """
        n = len(opportunities)
        if n == 0:
            return opportunities

        # Compute raw Kelly sizes
        raw_sizes = []
        for opp in opportunities:
            size = self.position_size_usd(opp.predicted_prob, opp.market_price)
            opp.kelly_fraction = self.kelly_fraction(
                opp.predicted_prob, opp.market_price
            )
            opp.recommended_size_usd = size
            raw_sizes.append(size)

        if correlation_matrix is None:
            # No correlation data – just apply individual caps
            return opportunities

        # Scale down correlated positions
        raw = np.array(raw_sizes)
        total_raw = raw.sum()
        if total_raw == 0:
            return opportunities

        # Effective exposure = w^T * Σ * w (portfolio variance proxy)
        weights = raw / total_raw
        port_var = float(weights @ correlation_matrix @ weights)

        # If high correlation, scale down to quarter-Kelly
        if port_var > 1.5 * (1.0 / n):  # > independent baseline
            scale = self.cfg.correlated_kelly_fraction / self.cfg.default_kelly_fraction
            for opp in opportunities:
                opp.recommended_size_usd *= scale
                opp.kelly_fraction *= scale

        return opportunities

    # ------------------------------------------------------------------
    # Drawdown protection
    # ------------------------------------------------------------------

    def check_drawdown(self, current_value: float) -> dict:
        """Check whether we've hit maximum drawdown limits.

        Returns dict with drawdown_pct and whether positions should be reduced.
        """
        self._peak_bankroll = max(self._peak_bankroll, current_value)
        drawdown_pct = (
            (self._peak_bankroll - current_value) / self._peak_bankroll * 100
            if self._peak_bankroll > 0
            else 0.0
        )

        should_reduce = drawdown_pct >= self.cfg.max_drawdown_pct
        reduction_factor = 1.0
        if drawdown_pct >= self.cfg.max_drawdown_pct:
            reduction_factor = 0.0  # Close all
        elif drawdown_pct >= self.cfg.max_drawdown_pct * 0.75:
            reduction_factor = 0.5  # Half positions

        return {
            "current_value": current_value,
            "peak_value": self._peak_bankroll,
            "drawdown_pct": round(drawdown_pct, 2),
            "max_drawdown_pct": self.cfg.max_drawdown_pct,
            "should_reduce": should_reduce,
            "reduction_factor": reduction_factor,
        }

    # ------------------------------------------------------------------
    # Diversification scoring
    # ------------------------------------------------------------------

    def diversification_score(self, positions: list[Position]) -> dict:
        """Score portfolio diversification across domains, platforms, and direction.

        Returns a score from 0 (concentrated) to 1 (well-diversified) plus
        concentration warnings.
        """
        if not positions:
            return {"score": 0.0, "warnings": ["no positions"]}

        warnings: list[str] = []

        # Domain concentration
        domain_exposure: dict[str, float] = defaultdict(float)
        platform_exposure: dict[str, float] = defaultdict(float)
        direction_balance = {"YES": 0.0, "NO": 0.0}

        total_value = sum(
            p.shares * p.avg_entry_price for p in positions
        )
        if total_value == 0:
            return {"score": 0.0, "warnings": ["zero total value"]}

        for p in positions:
            val = p.shares * p.avg_entry_price
            domain_exposure[p.domain] += val
            platform_exposure[p.platform.value] += val
            direction_balance[p.side] += val

        # Check domain concentration
        for domain, val in domain_exposure.items():
            pct = val / total_value * 100
            if pct > self.cfg.max_domain_exposure_pct:
                warnings.append(
                    f"domain '{domain}' at {pct:.1f}% "
                    f"(limit: {self.cfg.max_domain_exposure_pct}%)"
                )

        # Herfindahl index for diversification (lower = more diverse)
        domain_weights = [v / total_value for v in domain_exposure.values()]
        hhi = sum(w ** 2 for w in domain_weights)
        # Normalize: HHI of 1/n (perfect) maps to score 1, HHI of 1 maps to 0
        n_domains = len(domain_weights)
        if n_domains <= 1:
            diversity = 0.0
        else:
            min_hhi = 1.0 / n_domains
            diversity = max(0.0, min(1.0, (1.0 - hhi) / (1.0 - min_hhi)))

        # Direction balance
        yes_pct = direction_balance["YES"] / total_value * 100
        if yes_pct > 80 or yes_pct < 20:
            warnings.append(
                f"directional imbalance: {yes_pct:.0f}% YES / {100-yes_pct:.0f}% NO"
            )

        return {
            "score": round(diversity, 4),
            "domain_exposure": {k: round(v / total_value * 100, 1) for k, v in domain_exposure.items()},
            "platform_exposure": {k: round(v / total_value * 100, 1) for k, v in platform_exposure.items()},
            "direction_balance": {k: round(v / total_value * 100, 1) for k, v in direction_balance.items()},
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # Capital allocation optimizer
    # ------------------------------------------------------------------

    def optimize_allocation(
        self,
        opportunities: list[EdgeOpportunity],
        correlation_matrix: Optional[np.ndarray] = None,
    ) -> list[EdgeOpportunity]:
        """Optimally allocate bankroll across +EV opportunities.

        Maximizes expected log-wealth (Kelly objective) subject to:
        - Total allocation <= bankroll
        - Single position <= max_single_position_pct
        - Domain exposure <= max_domain_exposure_pct
        - Accounts for correlations if provided
        """
        n = len(opportunities)
        if n == 0:
            return opportunities

        edges = np.array([
            max(0, o.predicted_prob - o.market_price)
            for o in opportunities
        ])
        prices = np.array([o.market_price for o in opportunities])

        # Objective: maximize sum of Kelly-weighted edges
        # Simplified: maximize Σ edge_i * w_i - 0.5 * w^T Σ w
        if correlation_matrix is None:
            corr = np.eye(n)
        else:
            corr = correlation_matrix

        def neg_objective(w: np.ndarray) -> float:
            ret = float(edges @ w)
            risk = float(0.5 * w @ corr @ w)
            return -(ret - risk)

        # Constraints
        bounds = [
            (0, self.bankroll * self.cfg.max_single_position_pct / 100)
            for _ in range(n)
        ]
        constraints = [
            {"type": "ineq", "fun": lambda w: self.bankroll - np.sum(w)},
        ]

        # Domain constraints
        domain_groups: dict[str, list[int]] = defaultdict(list)
        for i, opp in enumerate(opportunities):
            domain_groups[opp.domain].append(i)
        max_domain = self.bankroll * self.cfg.max_domain_exposure_pct / 100
        for domain, indices in domain_groups.items():
            constraints.append({
                "type": "ineq",
                "fun": lambda w, idx=indices: max_domain - sum(w[i] for i in idx),
            })

        x0 = np.full(n, self.bankroll / (n * 2))
        result = minimize(
            neg_objective, x0, method="SLSQP",
            bounds=bounds, constraints=constraints,
        )

        if result.success:
            for i, opp in enumerate(opportunities):
                opp.recommended_size_usd = round(float(result.x[i]), 2)
        else:
            logger.warning("Optimization did not converge; using Kelly sizing")
            for opp in opportunities:
                opp.recommended_size_usd = self.position_size_usd(
                    opp.predicted_prob, opp.market_price
                )

        return opportunities
