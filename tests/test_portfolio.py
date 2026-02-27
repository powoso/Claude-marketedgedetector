"""Tests for portfolio & risk management."""

import numpy as np
import pytest

from marketedge.config import RiskConfig
from marketedge.models import EdgeOpportunity, Platform, Position
from marketedge.portfolio.risk import PortfolioManager


@pytest.fixture
def pm():
    return PortfolioManager(
        risk_config=RiskConfig(
            default_kelly_fraction=0.5,
            correlated_kelly_fraction=0.25,
            max_drawdown_pct=20.0,
            max_single_position_pct=5.0,
            max_domain_exposure_pct=25.0,
        ),
        bankroll=10_000.0,
    )


def test_kelly_no_edge(pm):
    """No edge = no bet."""
    assert pm.kelly_fraction(0.50, 0.50) == 0.0
    assert pm.kelly_fraction(0.40, 0.50) == 0.0


def test_kelly_positive_edge(pm):
    """Positive edge should produce positive fraction."""
    frac = pm.kelly_fraction(0.70, 0.50)
    assert frac > 0
    # Half-Kelly: full Kelly for 70% @ 50c = (0.7*2-1)/1 = 0.4, half = 0.2
    assert abs(frac - 0.20) < 0.001


def test_kelly_correlated(pm):
    """Correlated positions get quarter-Kelly."""
    full = pm.kelly_fraction(0.70, 0.50, is_correlated=False)
    corr = pm.kelly_fraction(0.70, 0.50, is_correlated=True)
    assert corr < full
    assert abs(corr / full - 0.5) < 0.01  # quarter vs half


def test_position_size_capped(pm):
    """Position size should not exceed max_single_position_pct."""
    # Huge edge would want large Kelly
    size = pm.position_size_usd(0.99, 0.10)
    max_allowed = 10_000 * 0.05
    assert size <= max_allowed


def test_drawdown_check_ok(pm):
    result = pm.check_drawdown(9_500)
    assert result["drawdown_pct"] == 5.0
    assert not result["should_reduce"]


def test_drawdown_check_triggered(pm):
    result = pm.check_drawdown(7_500)
    assert result["drawdown_pct"] == 25.0
    assert result["should_reduce"]
    assert result["reduction_factor"] == 0.0


def test_drawdown_partial_reduction(pm):
    result = pm.check_drawdown(8_200)
    assert result["drawdown_pct"] == 18.0
    assert result["reduction_factor"] == 0.5


def test_diversification_score_single_domain(pm):
    positions = [
        Position(
            position_id="p1", platform=Platform.POLYMARKET,
            market_id="m1", domain="weather", side="YES",
            shares=100, avg_entry_price=0.60,
        ),
    ]
    result = pm.diversification_score(positions)
    assert result["score"] == 0.0  # single domain = no diversity


def test_diversification_score_multiple_domains(pm):
    positions = [
        Position(
            position_id=f"p{i}", platform=Platform.POLYMARKET,
            market_id=f"m{i}", domain=domain, side=side,
            shares=100, avg_entry_price=0.50,
        )
        for i, (domain, side) in enumerate([
            ("weather", "YES"), ("politics", "NO"),
            ("sports", "YES"), ("finance", "NO"),
        ])
    ]
    result = pm.diversification_score(positions)
    assert result["score"] > 0.5
    assert len(result["warnings"]) == 0


def test_diversification_concentration_warning(pm):
    positions = [
        Position(
            position_id=f"p{i}", platform=Platform.POLYMARKET,
            market_id=f"m{i}", domain="weather", side="YES",
            shares=100, avg_entry_price=0.50,
        )
        for i in range(5)
    ]
    result = pm.diversification_score(positions)
    # 100% in weather exceeds 25% limit
    assert any("weather" in w for w in result["warnings"])


def test_optimize_allocation(pm):
    opps = [
        EdgeOpportunity(
            market_id=f"m{i}", platform=Platform.POLYMARKET,
            question=f"Q{i}", domain=domain,
            model_name="v1", predicted_prob=prob,
            market_price=price, edge_pct=(prob - price) * 100,
            liquidity_usd=10_000, volume_usd=50_000,
            confidence=0.7,
        )
        for i, (domain, prob, price) in enumerate([
            ("weather", 0.75, 0.60),
            ("politics", 0.65, 0.50),
            ("sports", 0.80, 0.55),
        ])
    ]
    result = pm.optimize_allocation(opps)
    assert len(result) == 3
    total_allocated = sum(o.recommended_size_usd for o in result)
    assert total_allocated <= pm.bankroll
    assert all(o.recommended_size_usd >= 0 for o in result)
