"""Tests for configuration loading."""

from marketedge.config import load_settings


def test_load_settings():
    settings = load_settings()
    assert settings.polymarket.base_url == "https://clob.polymarket.com"
    assert settings.kalshi.base_url == "https://api.elections.kalshi.com/trade-api/v2"
    assert settings.risk.default_kelly_fraction == 0.5
    assert settings.risk.correlated_kelly_fraction == 0.25
    assert settings.execution.min_edge_threshold_pct == 2.0


def test_settings_defaults():
    settings = load_settings()
    assert settings.risk.max_drawdown_pct == 20.0
    assert settings.risk.max_single_position_pct == 5.0
    assert settings.risk.max_domain_exposure_pct == 25.0
    assert settings.execution.slippage_buffer_pct == 1.0
