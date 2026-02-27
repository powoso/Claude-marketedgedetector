"""Universal Calibration Engine.

Tracks all predictions, computes Brier scores, calibration curves, and
automatically detects overconfidence/underconfidence to adjust future estimates.

The engine is the backbone of the framework: no edge is real unless it survives
out-of-sample calibration analysis.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Optional

import numpy as np

from marketedge.db.store import Store

logger = logging.getLogger(__name__)


class CalibrationEngine:
    """Tracks prediction quality and provides calibration adjustments."""

    def __init__(self, store: Store) -> None:
        self.store = store

    # ------------------------------------------------------------------
    # Brier score
    # ------------------------------------------------------------------

    async def brier_score(
        self,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> float:
        """Compute Brier score for resolved predictions.

        Brier = (1/N) * Σ(predicted_prob - outcome)²
        Lower is better. 0.25 = coin-flip baseline for binary outcomes.
        """
        preds = await self.store.get_predictions(
            domain=domain, model_name=model_name, resolved_only=True
        )
        if not preds:
            return 1.0  # worst possible

        total = 0.0
        for p in preds:
            prob = p["predicted_prob"]
            outcome = float(p["outcome"]) if p["outcome"] is not None else 0.5
            total += (prob - outcome) ** 2
        return total / len(preds)

    async def brier_scores_by_group(
        self, group_by: str = "domain"
    ) -> dict[str, float]:
        """Brier scores grouped by domain or model_name."""
        preds = await self.store.get_predictions(resolved_only=True)
        groups: dict[str, list[dict]] = defaultdict(list)
        for p in preds:
            key = p.get(group_by, "unknown")
            groups[key].append(p)

        scores: dict[str, float] = {}
        for key, group_preds in groups.items():
            total = sum(
                (p["predicted_prob"] - (float(p["outcome"]) if p["outcome"] is not None else 0.5)) ** 2
                for p in group_preds
            )
            scores[key] = total / len(group_preds)
        return scores

    # ------------------------------------------------------------------
    # Calibration curve
    # ------------------------------------------------------------------

    async def calibration_curve(
        self,
        n_bins: int = 10,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> list[dict]:
        """Compute calibration curve: bin predictions and compare to realized rates.

        Returns list of dicts with:
          bin_lower, bin_upper, mean_predicted, mean_observed, count
        """
        preds = await self.store.get_predictions(
            domain=domain, model_name=model_name, resolved_only=True
        )
        if not preds:
            return []

        bins: list[dict] = []
        bin_edges = np.linspace(0, 1, n_bins + 1)

        for i in range(n_bins):
            lo, hi = float(bin_edges[i]), float(bin_edges[i + 1])
            in_bin = [
                p for p in preds
                if lo <= p["predicted_prob"] < hi or (i == n_bins - 1 and p["predicted_prob"] == hi)
            ]
            if not in_bin:
                bins.append({
                    "bin_lower": lo,
                    "bin_upper": hi,
                    "mean_predicted": (lo + hi) / 2,
                    "mean_observed": None,
                    "count": 0,
                })
                continue

            mean_pred = float(np.mean([p["predicted_prob"] for p in in_bin]))
            mean_obs = float(np.mean([
                float(p["outcome"]) if p["outcome"] is not None else 0.5
                for p in in_bin
            ]))
            bins.append({
                "bin_lower": lo,
                "bin_upper": hi,
                "mean_predicted": mean_pred,
                "mean_observed": mean_obs,
                "count": len(in_bin),
            })

        return bins

    async def calibration_error(
        self,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> float:
        """Expected Calibration Error (ECE): weighted mean of per-bin |predicted - observed|."""
        curve = await self.calibration_curve(domain=domain, model_name=model_name)
        if not curve:
            return 1.0
        total_count = sum(b["count"] for b in curve)
        if total_count == 0:
            return 1.0
        ece = sum(
            b["count"] * abs(b["mean_predicted"] - b["mean_observed"])
            for b in curve
            if b["mean_observed"] is not None
        ) / total_count
        return ece

    # ------------------------------------------------------------------
    # Overconfidence / underconfidence detection
    # ------------------------------------------------------------------

    async def confidence_bias(
        self,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Detect whether predictions are systematically over- or under-confident.

        Returns:
          bias: positive = overconfident (predictions too extreme)
                negative = underconfident (predictions too moderate)
          adjustment_factor: multiply raw edge by this to correct
        """
        curve = await self.calibration_curve(domain=domain, model_name=model_name)
        populated = [b for b in curve if b["mean_observed"] is not None and b["count"] >= 3]
        if not populated:
            return {"bias": 0.0, "adjustment_factor": 1.0, "recommendation": "insufficient data"}

        # Measure bias: average (predicted - observed) weighted by count
        total_count = sum(b["count"] for b in populated)
        bias = sum(
            b["count"] * (b["mean_predicted"] - b["mean_observed"])
            for b in populated
        ) / total_count

        # Compute adjustment: shrink predictions toward 0.5 if overconfident
        if abs(bias) < 0.02:
            adj = 1.0
            rec = "well-calibrated"
        elif bias > 0:
            adj = max(0.5, 1.0 - bias)
            rec = f"overconfident by {bias:.3f} – shrink edges by {(1-adj)*100:.1f}%"
        else:
            adj = min(1.5, 1.0 - bias)
            rec = f"underconfident by {abs(bias):.3f} – expand edges by {(adj-1)*100:.1f}%"

        return {
            "bias": round(bias, 4),
            "adjustment_factor": round(adj, 4),
            "recommendation": rec,
        }

    async def adjusted_probability(
        self,
        raw_prob: float,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> float:
        """Apply calibration adjustment to a raw predicted probability."""
        info = await self.confidence_bias(domain=domain, model_name=model_name)
        adj = info["adjustment_factor"]
        # Shrink toward 0.5
        adjusted = 0.5 + (raw_prob - 0.5) * adj
        return max(0.01, min(0.99, adjusted))

    # ------------------------------------------------------------------
    # Win rate / summary stats
    # ------------------------------------------------------------------

    async def summary_stats(
        self,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
    ) -> dict:
        """Aggregate performance summary."""
        preds = await self.store.get_predictions(
            domain=domain, model_name=model_name, resolved_only=True
        )
        if not preds:
            return {
                "total_predictions": 0,
                "brier_score": None,
                "calibration_error": None,
                "win_rate": None,
                "avg_edge": None,
            }

        outcomes = [float(p["outcome"]) if p["outcome"] is not None else 0.5 for p in preds]
        probabilities = [p["predicted_prob"] for p in preds]
        edges = [p["edge"] for p in preds]

        # Win = predicted direction was correct
        wins = sum(
            1 for p, o in zip(probabilities, outcomes)
            if (p > 0.5 and o == 1.0) or (p < 0.5 and o == 0.0)
        )

        brier = await self.brier_score(domain=domain, model_name=model_name)
        ece = await self.calibration_error(domain=domain, model_name=model_name)

        return {
            "total_predictions": len(preds),
            "brier_score": round(brier, 4),
            "calibration_error": round(ece, 4),
            "win_rate": round(wins / len(preds), 4),
            "avg_edge": round(float(np.mean(edges)), 4),
        }
