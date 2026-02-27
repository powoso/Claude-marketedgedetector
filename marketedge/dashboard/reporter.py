"""Reporting Dashboard.

Generates real-time and historical reports covering P&L, active edge opportunities,
performance attribution, risk exposure, and automated monthly summaries.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

from marketedge.calibration.engine import CalibrationEngine
from marketedge.db.store import Store
from marketedge.execution.router import ExecutionRouter
from marketedge.models import EdgeOpportunity, Platform, Position

logger = logging.getLogger(__name__)


class Reporter:
    """Generates portfolio and performance reports."""

    def __init__(
        self,
        store: Store,
        calibration: CalibrationEngine,
        execution: ExecutionRouter,
    ) -> None:
        self.store = store
        self.calibration = calibration
        self.execution = execution

    # ------------------------------------------------------------------
    # Real-time P&L
    # ------------------------------------------------------------------

    async def realtime_pnl(self) -> dict:
        """Current P&L across all positions and platforms."""
        positions = await self.store.get_open_positions()

        by_platform: dict[str, dict] = defaultdict(lambda: {
            "positions": 0, "unrealized_pnl": 0.0, "total_value": 0.0,
        })
        total_unrealized = 0.0
        total_value = 0.0

        for p in positions:
            plat = p["platform"]
            value = p["shares"] * p["current_price"]
            cost = p["shares"] * p["avg_entry_price"]
            pnl = value - cost

            by_platform[plat]["positions"] += 1
            by_platform[plat]["unrealized_pnl"] += pnl
            by_platform[plat]["total_value"] += value
            total_unrealized += pnl
            total_value += value

        fees = await self.execution.net_pnl_after_fees()

        return {
            "total_positions": len(positions),
            "total_value_usd": round(total_value, 2),
            "total_unrealized_pnl": round(total_unrealized, 2),
            "realized_pnl": fees["net_pnl"],
            "total_fees_paid": fees["total_fees"],
            "combined_pnl": round(total_unrealized + fees["net_pnl"], 2),
            "by_platform": {
                k: {kk: round(vv, 2) for kk, vv in v.items()}
                for k, v in by_platform.items()
            },
        }

    # ------------------------------------------------------------------
    # Active edge opportunities
    # ------------------------------------------------------------------

    def format_opportunities(
        self, opportunities: list[EdgeOpportunity], top_n: int = 20
    ) -> list[dict]:
        """Format and rank edge opportunities for display."""
        ranked = sorted(
            opportunities,
            key=lambda o: (o.ev_per_dollar, o.edge_pct),
            reverse=True,
        )[:top_n]

        return [
            {
                "rank": i + 1,
                "platform": o.platform.value,
                "question": o.question[:80],
                "domain": o.domain,
                "model": o.model_name,
                "predicted_prob": f"{o.predicted_prob:.1%}",
                "market_price": f"{o.market_price:.1%}",
                "edge": f"{o.edge_pct:+.1f}%",
                "liquidity": f"${o.liquidity_usd:,.0f}",
                "recommended_size": f"${o.recommended_size_usd:,.0f}",
                "ev_per_dollar": f"{o.ev_per_dollar:.4f}",
                "confidence": f"{o.confidence:.0%}",
            }
            for i, o in enumerate(ranked)
        ]

    # ------------------------------------------------------------------
    # Historical performance attribution
    # ------------------------------------------------------------------

    async def performance_attribution(self) -> dict:
        """Break down historical performance by domain and model.

        Answers: which domains, models, and edge types are actually making money?
        """
        preds = await self.store.get_predictions(resolved_only=True)
        if not preds:
            return {"message": "no resolved predictions yet"}

        by_domain: dict[str, dict] = defaultdict(lambda: {
            "count": 0, "correct": 0, "total_edge": 0.0,
            "brier_sum": 0.0,
        })
        by_model: dict[str, dict] = defaultdict(lambda: {
            "count": 0, "correct": 0, "total_edge": 0.0,
            "brier_sum": 0.0,
        })

        for p in preds:
            domain = p["domain"]
            model = p["model_name"]
            prob = p["predicted_prob"]
            outcome = float(p["outcome"]) if p["outcome"] is not None else 0.5
            correct = (prob > 0.5 and outcome == 1.0) or (prob < 0.5 and outcome == 0.0)
            brier = (prob - outcome) ** 2

            for group, key in [(by_domain, domain), (by_model, model)]:
                group[key]["count"] += 1
                group[key]["correct"] += int(correct)
                group[key]["total_edge"] += p["edge"]
                group[key]["brier_sum"] += brier

        def _summarize(group: dict) -> dict:
            return {
                k: {
                    "predictions": v["count"],
                    "win_rate": round(v["correct"] / v["count"], 3) if v["count"] > 0 else 0,
                    "avg_edge": round(v["total_edge"] / v["count"], 4) if v["count"] > 0 else 0,
                    "brier_score": round(v["brier_sum"] / v["count"], 4) if v["count"] > 0 else 1,
                }
                for k, v in group.items()
            }

        return {
            "by_domain": _summarize(by_domain),
            "by_model": _summarize(by_model),
            "total_predictions": len(preds),
        }

    # ------------------------------------------------------------------
    # Risk exposure summary
    # ------------------------------------------------------------------

    async def risk_exposure(self) -> dict:
        """Summarize current risk exposure by domain, time horizon, and direction."""
        positions = await self.store.get_open_positions()
        if not positions:
            return {"message": "no open positions"}

        by_domain: dict[str, float] = defaultdict(float)
        by_direction: dict[str, float] = defaultdict(float)
        by_platform: dict[str, float] = defaultdict(float)

        total_exposure = 0.0
        for p in positions:
            value = p["shares"] * p["current_price"]
            by_domain[p.get("domain", "unknown")] += value
            by_direction[p["side"]] += value
            by_platform[p["platform"]] += value
            total_exposure += value

        def _pct(d: dict[str, float]) -> dict[str, str]:
            return {
                k: f"${v:,.0f} ({v/total_exposure*100:.1f}%)"
                for k, v in sorted(d.items(), key=lambda x: -x[1])
            } if total_exposure > 0 else {}

        return {
            "total_exposure_usd": round(total_exposure, 2),
            "by_domain": _pct(by_domain),
            "by_direction": _pct(by_direction),
            "by_platform": _pct(by_platform),
            "num_positions": len(positions),
        }

    # ------------------------------------------------------------------
    # Monthly report generation
    # ------------------------------------------------------------------

    async def generate_monthly_report(
        self,
        year: int,
        month: int,
        output_dir: str = "reports",
    ) -> str:
        """Generate a comprehensive monthly performance report as JSON.

        Returns path to the generated report file.
        """
        pnl = await self.realtime_pnl()
        attribution = await self.performance_attribution()
        exposure = await self.risk_exposure()

        # Calibration summary
        overall_stats = await self.calibration.summary_stats()
        domain_brier = await self.calibration.brier_scores_by_group("domain")
        model_brier = await self.calibration.brier_scores_by_group("model_name")
        bias = await self.calibration.confidence_bias()

        report = {
            "report_type": "monthly",
            "period": f"{year}-{month:02d}",
            "generated_at": datetime.utcnow().isoformat(),
            "pnl_summary": pnl,
            "performance_attribution": attribution,
            "risk_exposure": exposure,
            "calibration": {
                "overall": overall_stats,
                "brier_by_domain": domain_brier,
                "brier_by_model": model_brier,
                "confidence_bias": bias,
            },
        }

        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        filepath = out / f"report_{year}_{month:02d}.json"
        filepath.write_text(json.dumps(report, indent=2, default=str))
        logger.info("Monthly report written to %s", filepath)
        return str(filepath)
