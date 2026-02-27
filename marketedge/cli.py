"""CLI entry point for MarketEdge.

Provides commands for polling markets, scanning for arbitrage, running
calibration analysis, viewing portfolio risk, and generating reports.
"""

from __future__ import annotations

import asyncio
import logging
import sys

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from marketedge.config import load_settings

console = Console()
logger = logging.getLogger("marketedge")


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


async def _build_stack():
    """Instantiate all framework components."""
    from marketedge.db.store import Store
    from marketedge.api.monitor import MarketMonitor
    from marketedge.calibration.engine import CalibrationEngine
    from marketedge.patterns.detector import PatternDetector
    from marketedge.portfolio.risk import PortfolioManager
    from marketedge.execution.router import ExecutionRouter
    from marketedge.dashboard.reporter import Reporter

    settings = load_settings()
    store = Store(db_path=settings.db_path)
    await store.connect()

    monitor = MarketMonitor(settings, store)
    calibration = CalibrationEngine(store)
    patterns = PatternDetector(store)
    portfolio = PortfolioManager(settings.risk)
    execution = ExecutionRouter(settings.execution, store)
    reporter = Reporter(store, calibration, execution)

    return {
        "settings": settings,
        "store": store,
        "monitor": monitor,
        "calibration": calibration,
        "patterns": patterns,
        "portfolio": portfolio,
        "execution": execution,
        "reporter": reporter,
    }


@click.group()
@click.option("--verbose", "-v", is_flag=True, help="Enable debug logging")
def main(verbose: bool) -> None:
    """MarketEdge – Universal prediction market edge-detection framework."""
    _setup_logging(verbose)


@main.command()
@click.option("--limit", "-n", default=50, help="Markets per platform")
def poll(limit: int) -> None:
    """Poll all platforms for current market data."""

    async def _run():
        stack = await _build_stack()
        monitor = stack["monitor"]
        try:
            results = await monitor.poll_all(limit=limit)

            table = Table(title="Market Poll Results")
            table.add_column("Platform", style="cyan")
            table.add_column("Markets", justify="right")
            table.add_column("Avg Price", justify="right")
            table.add_column("Total Volume", justify="right")

            for platform, snaps in results.items():
                if not snaps:
                    table.add_row(platform.value, "0", "-", "-")
                    continue
                import numpy as np
                avg_price = float(np.mean([s.yes_price for s in snaps]))
                total_vol = sum(s.volume_usd for s in snaps)
                table.add_row(
                    platform.value,
                    str(len(snaps)),
                    f"{avg_price:.3f}",
                    f"${total_vol:,.0f}",
                )

            console.print(table)
            console.print(f"\n[green]Total: {monitor.total_markets} markets across {len(results)} platforms[/green]")
        finally:
            await monitor.close()
            await stack["store"].close()

    asyncio.run(_run())


@main.command()
@click.option("--threshold", "-t", default=0.03, help="Minimum price gap for arbitrage")
@click.option("--limit", "-n", default=50, help="Markets per platform")
def arbitrage(threshold: float, limit: int) -> None:
    """Scan for cross-platform arbitrage opportunities."""

    async def _run():
        stack = await _build_stack()
        monitor = stack["monitor"]
        try:
            await monitor.poll_all(limit=limit)
            pairs = monitor.detect_cross_platform_pairs()
            significant = [p for p in pairs if p.price_gap >= threshold]

            if not significant:
                console.print("[yellow]No arbitrage opportunities above threshold[/yellow]")
                return

            table = Table(title=f"Arbitrage Opportunities (gap >= {threshold:.0%})")
            table.add_column("#", justify="right", style="dim")
            table.add_column("Question", max_width=50)
            table.add_column("Platform A", style="cyan")
            table.add_column("Price A", justify="right")
            table.add_column("Platform B", style="magenta")
            table.add_column("Price B", justify="right")
            table.add_column("Gap", justify="right", style="green bold")

            for i, pair in enumerate(significant[:20], 1):
                table.add_row(
                    str(i),
                    pair.question_canonical[:50],
                    pair.market_a.platform.value,
                    f"{pair.market_a.yes_price:.3f}",
                    pair.market_b.platform.value,
                    f"{pair.market_b.yes_price:.3f}",
                    f"{pair.price_gap:.1%}",
                )

            console.print(table)

            if significant:
                console.print(
                    Panel(
                        significant[0].arb_direction,
                        title="Top Arbitrage",
                        border_style="green",
                    )
                )
        finally:
            await monitor.close()
            await stack["store"].close()

    asyncio.run(_run())


@main.command()
@click.option("--domain", "-d", default=None, help="Filter by domain")
@click.option("--model", "-m", default=None, help="Filter by model name")
def calibration(domain: str | None, model: str | None) -> None:
    """Show calibration analysis for predictions."""

    async def _run():
        stack = await _build_stack()
        cal = stack["calibration"]
        try:
            stats = await cal.summary_stats(domain=domain, model_name=model)
            bias = await cal.confidence_bias(domain=domain, model_name=model)
            curve = await cal.calibration_curve(domain=domain, model_name=model)

            # Summary panel
            summary_lines = [
                f"Predictions: {stats['total_predictions']}",
                f"Brier Score: {stats['brier_score']}",
                f"Calibration Error: {stats['calibration_error']}",
                f"Win Rate: {stats['win_rate']}",
                f"Avg Edge: {stats['avg_edge']}",
            ]
            console.print(Panel("\n".join(summary_lines), title="Calibration Summary"))

            # Bias
            console.print(
                f"\n[bold]Confidence Bias:[/bold] {bias['recommendation']}"
                f" (adjustment factor: {bias['adjustment_factor']})"
            )

            # Calibration curve table
            if curve:
                table = Table(title="Calibration Curve")
                table.add_column("Bin", justify="center")
                table.add_column("Predicted", justify="right")
                table.add_column("Observed", justify="right")
                table.add_column("Count", justify="right")
                table.add_column("Delta", justify="right")

                for b in curve:
                    obs = f"{b['mean_observed']:.3f}" if b["mean_observed"] is not None else "-"
                    delta = ""
                    if b["mean_observed"] is not None:
                        d = b["mean_predicted"] - b["mean_observed"]
                        color = "red" if abs(d) > 0.05 else "green"
                        delta = f"[{color}]{d:+.3f}[/{color}]"
                    table.add_row(
                        f"{b['bin_lower']:.1f}-{b['bin_upper']:.1f}",
                        f"{b['mean_predicted']:.3f}",
                        obs,
                        str(b["count"]),
                        delta,
                    )
                console.print(table)
        finally:
            await stack["store"].close()

    asyncio.run(_run())


@main.command()
@click.option("--limit", "-n", default=50, help="Markets per platform")
def volume_spikes(limit: int) -> None:
    """Detect unusual volume spikes across markets."""

    async def _run():
        stack = await _build_stack()
        monitor = stack["monitor"]
        try:
            await monitor.poll_all(limit=limit)
            spikes = monitor.detect_volume_spikes()

            if not spikes:
                console.print("[yellow]No volume spikes detected[/yellow]")
                return

            table = Table(title="Volume Spike Detection")
            table.add_column("Platform", style="cyan")
            table.add_column("Question", max_width=50)
            table.add_column("Volume", justify="right", style="green bold")
            table.add_column("Price", justify="right")
            table.add_column("Liquidity", justify="right")

            for s in spikes[:15]:
                table.add_row(
                    s.platform.value,
                    s.question[:50],
                    f"${s.volume_usd:,.0f}",
                    f"{s.yes_price:.3f}",
                    f"${s.liquidity_usd:,.0f}",
                )
            console.print(table)
        finally:
            await monitor.close()
            await stack["store"].close()

    asyncio.run(_run())


@main.command()
def risk() -> None:
    """Show current risk exposure and diversification."""

    async def _run():
        stack = await _build_stack()
        reporter = stack["reporter"]
        try:
            exposure = await reporter.risk_exposure()
            pnl = await reporter.realtime_pnl()

            console.print(Panel(
                "\n".join(f"{k}: {v}" for k, v in pnl.items() if k != "by_platform"),
                title="P&L Summary",
            ))

            if isinstance(exposure.get("by_domain"), dict):
                table = Table(title="Exposure by Domain")
                table.add_column("Domain")
                table.add_column("Exposure", justify="right")
                for domain, val in exposure["by_domain"].items():
                    table.add_row(domain, str(val))
                console.print(table)
        finally:
            await stack["store"].close()

    asyncio.run(_run())


@main.command()
@click.option("--host", "-h", default="127.0.0.1", help="Bind address")
@click.option("--port", "-p", default=8000, help="Port number")
def web(host: str, port: int) -> None:
    """Launch the web dashboard."""
    import uvicorn
    console.print(f"[green]Starting MarketEdge dashboard at http://{host}:{port}[/green]")
    uvicorn.run("marketedge.web.app:app", host=host, port=port, reload=False, log_level="info")


@main.command()
@click.option("--year", "-y", type=int, required=True)
@click.option("--month", "-m", type=int, required=True)
@click.option("--output-dir", "-o", default="reports")
def report(year: int, month: int, output_dir: str) -> None:
    """Generate a monthly performance report."""

    async def _run():
        stack = await _build_stack()
        reporter = stack["reporter"]
        try:
            path = await reporter.generate_monthly_report(year, month, output_dir)
            console.print(f"[green]Report generated: {path}[/green]")
        finally:
            await stack["store"].close()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
