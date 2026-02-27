# MarketEdge

**Universal prediction market edge-detection framework** — monitor, calibrate, and find alpha across Polymarket, Kalshi, Metaculus, and Manifold Markets from a single dashboard.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

---

## Features

| Layer | What it does |
|---|---|
| **Market Monitoring** | Poll Polymarket, Kalshi, Metaculus & Manifold in parallel; cross-platform arbitrage detection; volume spike scanning |
| **Calibration Engine** | Brier scores, calibration curves, ECE, auto overconfidence/underconfidence detection with adjustment factors |
| **Pattern Recognition** | Price correlations, information cascades, liquidity regime classification, stale market detection |
| **Portfolio Management** | Kelly criterion (half/quarter shrinkage), SLSQP capital optimizer, drawdown protection, diversification scoring |
| **Execution Layer** | Order routing by net cost, slippage estimation from order books, timing analysis, fee tracking |
| **Web Dashboard** | Beautiful real-time SPA with charts, tables, Kelly calculator, and calibration visualizations |

---

## Quick Start (macOS)

### Prerequisites

- **Python 3.10+** (3.11 or 3.12 recommended)
- **pip** (comes with Python)
- **Git**

### 1. Install Python (if needed)

```bash
# Using Homebrew (recommended)
brew install python@3.12

# Or download from https://www.python.org/downloads/macos/
```

### 2. Clone the repository

```bash
git clone https://github.com/powoso/Claude-marketedgedetector.git
cd Claude-marketedgedetector
```

### 3. Create a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 4. Install dependencies

```bash
pip install -e ".[dev]"
```

### 5. (Optional) Configure API keys

```bash
cp config/settings.toml config/settings.local.toml
```

Edit `config/settings.local.toml` with your API keys:

```toml
[polymarket]
api_key = "your-key-here"

[kalshi]
email = "you@example.com"
password = "your-password"

[manifold]
api_key = "your-key-here"
```

> **Note:** The framework works without API keys — some platforms allow unauthenticated read access. Keys enable higher rate limits and trading.

### 6. Launch the dashboard

```bash
marketedge web
```

Open **http://127.0.0.1:8000** in your browser.

### 7. Poll market data

From the dashboard, click **"Poll Markets"** to fetch live data from all platforms. Or use the CLI:

```bash
marketedge poll --limit 50
```

---

## CLI Commands

```
marketedge --help            # Show all commands
marketedge web               # Launch web dashboard (default: http://127.0.0.1:8000)
marketedge poll              # Poll all platforms for market data
marketedge arbitrage         # Scan for cross-platform arbitrage
marketedge calibration       # Show calibration analysis
marketedge volume-spikes     # Detect unusual volume activity
marketedge risk              # View risk exposure summary
marketedge report -y 2026 -m 2  # Generate monthly report
```

---

## Web Dashboard

The dashboard provides 6 views:

- **Dashboard** — KPI cards, platform distribution chart, price histogram, recent markets table
- **Markets** — Full market browser with platform filter
- **Arbitrage** — Cross-platform price gaps with configurable threshold
- **Calibration** — Calibration curve chart, Brier scores by domain, bias detection
- **Patterns** — Liquidity regimes, volume spikes, stale market detection
- **Risk** — Drawdown tracking, interactive Kelly calculator, exposure breakdown
- **Positions** — Open positions and transaction history

Supports dark and light themes with full mobile responsiveness.

---

## Architecture

```
marketedge/
├── api/                 # Platform API clients
│   ├── base.py          # Abstract client with retry/backoff
│   ├── polymarket.py    # Polymarket CLOB + Gamma API
│   ├── kalshi.py        # Kalshi v2 trading API
│   ├── metaculus.py     # Metaculus community predictions
│   ├── manifold.py      # Manifold Markets API
│   └── monitor.py       # Cross-platform orchestrator
├── calibration/
│   └── engine.py        # Brier scores, calibration curves, bias detection
├── patterns/
│   └── detector.py      # Correlations, cascades, liquidity regimes
├── portfolio/
│   └── risk.py          # Kelly criterion, optimization, drawdown
├── execution/
│   └── router.py        # Order routing, slippage, timing
├── dashboard/
│   └── reporter.py      # P&L, attribution, monthly reports
├── web/                 # Web dashboard
│   ├── app.py           # FastAPI backend (20+ API endpoints)
│   ├── templates/       # Jinja2 HTML
│   └── static/          # CSS + JS
├── db/
│   └── store.py         # Async SQLite (6 tables)
├── models.py            # Pydantic domain models
├── config.py            # TOML configuration loader
└── cli.py               # Click CLI entry point
```

---

## Running Tests

```bash
pytest tests/ -v
```

All tests run offline with in-memory SQLite — no API keys required.

---

## Configuration

All settings live in `config/settings.toml`. Override locally with `config/settings.local.toml` (git-ignored).

Key settings:

| Setting | Default | Description |
|---|---|---|
| `risk.default_kelly_fraction` | `0.5` | Half-Kelly for independent bets |
| `risk.correlated_kelly_fraction` | `0.25` | Quarter-Kelly for correlated positions |
| `risk.max_drawdown_pct` | `20.0` | Maximum drawdown before position reduction |
| `risk.max_single_position_pct` | `5.0` | Max allocation per single bet |
| `risk.max_domain_exposure_pct` | `25.0` | Max exposure to any single domain |
| `execution.min_edge_threshold_pct` | `2.0` | Minimum edge after fees to trade |

---

## API Endpoints

The web dashboard exposes a full REST API:

| Endpoint | Description |
|---|---|
| `GET /api/health` | System status |
| `GET /api/markets` | Latest market snapshots |
| `POST /api/poll` | Trigger fresh data poll |
| `GET /api/arbitrage` | Cross-platform arbitrage |
| `GET /api/volume-spikes` | Volume spike detection |
| `GET /api/calibration/summary` | Calibration statistics |
| `GET /api/calibration/curve` | Calibration curve data |
| `GET /api/calibration/bias` | Confidence bias analysis |
| `GET /api/pnl` | Real-time P&L |
| `GET /api/risk/kelly` | Kelly criterion calculator |
| `GET /api/risk/drawdown` | Drawdown status |
| `GET /api/risk/exposure` | Portfolio exposure |
| `GET /api/positions` | Open positions |
| `GET /api/transactions` | Transaction history |
| `GET /api/patterns/stale` | Stale market detection |
| `GET /api/patterns/liquidity-regimes` | Liquidity regime classification |

---

## License

MIT
