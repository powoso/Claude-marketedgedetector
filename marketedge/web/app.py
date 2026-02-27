"""FastAPI web application for the MarketEdge dashboard.

Serves a single-page dashboard with real-time data via JSON API endpoints.
All heavy lifting is delegated to the existing framework components.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from marketedge.api.monitor import MarketMonitor
from marketedge.calibration.engine import CalibrationEngine
from marketedge.config import load_settings
from marketedge.db.store import Store
from marketedge.execution.router import ExecutionRouter
from marketedge.dashboard.reporter import Reporter
from marketedge.patterns.detector import PatternDetector
from marketedge.portfolio.risk import PortfolioManager

logger = logging.getLogger(__name__)

_HERE = Path(__file__).resolve().parent
_TEMPLATES = _HERE / "templates"
_STATIC = _HERE / "static"

# Shared state populated at startup
_state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize framework components on startup, tear down on shutdown."""
    settings = load_settings()
    store = Store(db_path=settings.db_path)
    await store.connect()

    monitor = MarketMonitor(settings, store)
    calibration = CalibrationEngine(store)
    patterns = PatternDetector(store)
    portfolio = PortfolioManager(settings.risk)
    execution = ExecutionRouter(settings.execution, store)
    reporter = Reporter(store, calibration, execution)

    _state.update({
        "settings": settings,
        "store": store,
        "monitor": monitor,
        "calibration": calibration,
        "patterns": patterns,
        "portfolio": portfolio,
        "execution": execution,
        "reporter": reporter,
    })

    logger.info("MarketEdge web dashboard started")
    yield

    await monitor.close()
    await store.close()
    logger.info("MarketEdge web dashboard stopped")


app = FastAPI(
    title="MarketEdge",
    description="Prediction market edge-detection dashboard",
    version="0.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")
templates = Jinja2Templates(directory=str(_TEMPLATES))


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(request, "index.html")


# ---------------------------------------------------------------------------
# API – Market Data
# ---------------------------------------------------------------------------

@app.get("/api/markets")
async def api_markets(platform: Optional[str] = None, limit: int = 200):
    """Return latest market snapshots from the database."""
    store: Store = _state["store"]
    rows = await store.get_latest_snapshots(platform=platform, limit=limit)
    return rows


@app.post("/api/poll")
async def api_poll(limit: int = Query(default=50)):
    """Trigger a fresh poll of all platforms."""
    monitor: MarketMonitor = _state["monitor"]
    results = await monitor.poll_all(limit=limit)
    summary = {
        p.value: len(snaps) for p, snaps in results.items()
    }
    return {"status": "ok", "markets_fetched": summary, "total": monitor.total_markets}


@app.get("/api/arbitrage")
async def api_arbitrage(threshold: float = 0.02):
    """Return cross-platform arbitrage opportunities."""
    monitor: MarketMonitor = _state["monitor"]
    pairs = monitor.detect_cross_platform_pairs(similarity_threshold=0.65)
    filtered = [p for p in pairs if p.price_gap >= threshold]
    return [
        {
            "question": p.question_canonical,
            "platform_a": p.market_a.platform.value,
            "price_a": round(p.market_a.yes_price, 4),
            "liquidity_a": round(p.market_a.liquidity_usd, 2),
            "platform_b": p.market_b.platform.value,
            "price_b": round(p.market_b.yes_price, 4),
            "liquidity_b": round(p.market_b.liquidity_usd, 2),
            "gap": round(p.price_gap, 4),
            "direction": p.arb_direction,
        }
        for p in filtered[:50]
    ]


@app.get("/api/volume-spikes")
async def api_volume_spikes():
    """Return markets with unusually high volume."""
    monitor: MarketMonitor = _state["monitor"]
    spikes = monitor.detect_volume_spikes()
    return [
        {
            "platform": s.platform.value,
            "market_id": s.market_id,
            "question": s.question,
            "volume_usd": round(s.volume_usd, 2),
            "liquidity_usd": round(s.liquidity_usd, 2),
            "yes_price": round(s.yes_price, 4),
        }
        for s in spikes[:30]
    ]


# ---------------------------------------------------------------------------
# API – Calibration
# ---------------------------------------------------------------------------

@app.get("/api/calibration/summary")
async def api_calibration_summary(
    domain: Optional[str] = None, model: Optional[str] = None
):
    cal: CalibrationEngine = _state["calibration"]
    return await cal.summary_stats(domain=domain, model_name=model)


@app.get("/api/calibration/curve")
async def api_calibration_curve(
    bins: int = 10, domain: Optional[str] = None, model: Optional[str] = None
):
    cal: CalibrationEngine = _state["calibration"]
    return await cal.calibration_curve(n_bins=bins, domain=domain, model_name=model)


@app.get("/api/calibration/bias")
async def api_calibration_bias(
    domain: Optional[str] = None, model: Optional[str] = None
):
    cal: CalibrationEngine = _state["calibration"]
    return await cal.confidence_bias(domain=domain, model_name=model)


@app.get("/api/calibration/brier-by-group")
async def api_brier_by_group(group_by: str = "domain"):
    cal: CalibrationEngine = _state["calibration"]
    return await cal.brier_scores_by_group(group_by=group_by)


# ---------------------------------------------------------------------------
# API – Patterns
# ---------------------------------------------------------------------------

@app.get("/api/patterns/correlations")
async def api_correlations():
    det: PatternDetector = _state["patterns"]
    return await det.compute_price_correlations()


@app.get("/api/patterns/cascades")
async def api_cascades(hours: int = 24):
    det: PatternDetector = _state["patterns"]
    return await det.detect_information_cascades(lookback_hours=hours)


@app.get("/api/patterns/stale")
async def api_stale_markets():
    det: PatternDetector = _state["patterns"]
    return await det.detect_stale_markets()


@app.get("/api/patterns/liquidity-regimes")
async def api_liquidity_regimes():
    monitor: MarketMonitor = _state["monitor"]
    det: PatternDetector = _state["patterns"]
    all_snaps = [s for snaps in monitor.latest_snapshots.values() for s in snaps]
    regimes = det.classify_liquidity_regime(all_snaps)
    return {
        regime: [
            {"platform": s.platform.value, "question": s.question,
             "liquidity_usd": round(s.liquidity_usd, 2),
             "volume_usd": round(s.volume_usd, 2),
             "yes_price": round(s.yes_price, 4)}
            for s in snaps[:20]
        ]
        for regime, snaps in regimes.items()
    }


# ---------------------------------------------------------------------------
# API – Portfolio & Risk
# ---------------------------------------------------------------------------

@app.get("/api/risk/kelly")
async def api_kelly(predicted_prob: float = 0.7, market_price: float = 0.5):
    pm: PortfolioManager = _state["portfolio"]
    return {
        "kelly_fraction": round(pm.kelly_fraction(predicted_prob, market_price), 4),
        "kelly_correlated": round(
            pm.kelly_fraction(predicted_prob, market_price, is_correlated=True), 4
        ),
        "position_size_usd": round(pm.position_size_usd(predicted_prob, market_price), 2),
        "bankroll": pm.bankroll,
    }


@app.get("/api/risk/drawdown")
async def api_drawdown():
    pm: PortfolioManager = _state["portfolio"]
    reporter: Reporter = _state["reporter"]
    pnl = await reporter.realtime_pnl()
    current = pm.bankroll + pnl.get("combined_pnl", 0)
    return pm.check_drawdown(current)


@app.get("/api/risk/exposure")
async def api_exposure():
    reporter: Reporter = _state["reporter"]
    return await reporter.risk_exposure()


# ---------------------------------------------------------------------------
# API – P&L & Reporting
# ---------------------------------------------------------------------------

@app.get("/api/pnl")
async def api_pnl():
    reporter: Reporter = _state["reporter"]
    return await reporter.realtime_pnl()


@app.get("/api/performance")
async def api_performance():
    reporter: Reporter = _state["reporter"]
    return await reporter.performance_attribution()


@app.get("/api/positions")
async def api_positions():
    store: Store = _state["store"]
    return await store.get_open_positions()


@app.get("/api/transactions")
async def api_transactions(platform: Optional[str] = None):
    store: Store = _state["store"]
    return await store.get_transactions(platform=platform)


@app.get("/api/price-history")
async def api_price_history(platform: str, market_id: str):
    store: Store = _state["store"]
    return await store.get_price_history(platform, market_id)


# ---------------------------------------------------------------------------
# API – System
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def api_health():
    return {
        "status": "ok",
        "markets_loaded": _state["monitor"].total_markets,
        "platforms": [p.value for p in _state["monitor"].latest_snapshots.keys()],
    }


def create_app() -> FastAPI:
    """Factory function for external runners."""
    return app
