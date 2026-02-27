"""Centralized configuration loader.

Reads config/settings.toml, overlays config/settings.local.toml when present,
and exposes a typed Settings object used throughout the framework.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_CFG = _ROOT / "config" / "settings.toml"
_LOCAL_CFG = _ROOT / "config" / "settings.local.toml"


def _deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, val in override.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(val, dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = val
    return merged


def load_raw_config() -> dict[str, Any]:
    with open(_DEFAULT_CFG, "rb") as f:
        cfg = tomllib.load(f)
    if _LOCAL_CFG.exists():
        with open(_LOCAL_CFG, "rb") as f:
            local = tomllib.load(f)
        cfg = _deep_merge(cfg, local)
    return cfg


@dataclass(frozen=True)
class PlatformConfig:
    base_url: str
    poll_interval_seconds: int = 60
    api_key: str = ""
    api_secret: str = ""
    email: str = ""
    password: str = ""
    gamma_url: str = ""


@dataclass(frozen=True)
class RiskConfig:
    default_kelly_fraction: float = 0.5
    correlated_kelly_fraction: float = 0.25
    max_drawdown_pct: float = 20.0
    max_single_position_pct: float = 5.0
    max_domain_exposure_pct: float = 25.0


@dataclass(frozen=True)
class ExecutionConfig:
    slippage_buffer_pct: float = 1.0
    min_edge_threshold_pct: float = 2.0
    min_liquidity_usd: float = 100.0


@dataclass(frozen=True)
class Settings:
    polymarket: PlatformConfig = field(default_factory=lambda: PlatformConfig(
        base_url="https://clob.polymarket.com"))
    kalshi: PlatformConfig = field(default_factory=lambda: PlatformConfig(
        base_url="https://api.elections.kalshi.com/trade-api/v2"))
    metaculus: PlatformConfig = field(default_factory=lambda: PlatformConfig(
        base_url="https://www.metaculus.com/api2"))
    manifold: PlatformConfig = field(default_factory=lambda: PlatformConfig(
        base_url="https://api.manifold.markets/v0"))
    risk: RiskConfig = field(default_factory=RiskConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    db_path: str = "marketedge.db"


def load_settings() -> Settings:
    raw = load_raw_config()

    def _platform(section: str) -> PlatformConfig:
        d = raw.get(section, {})
        return PlatformConfig(
            base_url=d.get("base_url", ""),
            poll_interval_seconds=d.get("poll_interval_seconds", 60),
            api_key=d.get("api_key", ""),
            api_secret=d.get("api_secret", ""),
            email=d.get("email", ""),
            password=d.get("password", ""),
            gamma_url=d.get("gamma_url", ""),
        )

    risk_raw = raw.get("risk", {})
    exec_raw = raw.get("execution", {})
    db_raw = raw.get("database", {})

    return Settings(
        polymarket=_platform("polymarket"),
        kalshi=_platform("kalshi"),
        metaculus=_platform("metaculus"),
        manifold=_platform("manifold"),
        risk=RiskConfig(**{k: v for k, v in risk_raw.items()}),
        execution=ExecutionConfig(**{k: v for k, v in exec_raw.items()}),
        db_path=db_raw.get("path", "marketedge.db"),
    )
