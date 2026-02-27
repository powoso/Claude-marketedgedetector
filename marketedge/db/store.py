"""Master database for predictions, snapshots, and performance tracking.

Uses aiosqlite for non-blocking I/O so the event loop stays responsive while
polling multiple APIs.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import aiosqlite

from marketedge.models import MarketSnapshot, Platform, Prediction

_SCHEMA = """
CREATE TABLE IF NOT EXISTS market_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    market_id TEXT NOT NULL,
    slug TEXT DEFAULT '',
    question TEXT NOT NULL,
    category TEXT DEFAULT '',
    yes_price REAL NOT NULL,
    no_price REAL NOT NULL,
    volume_usd REAL DEFAULT 0,
    liquidity_usd REAL DEFAULT 0,
    open_interest_usd REAL DEFAULT 0,
    close_date TEXT,
    fetched_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_snapshots_market
    ON market_snapshots(platform, market_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_fetched
    ON market_snapshots(fetched_at);

CREATE TABLE IF NOT EXISTS predictions (
    prediction_id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    domain TEXT NOT NULL,
    model_name TEXT NOT NULL,
    predicted_prob REAL NOT NULL,
    market_price_at_prediction REAL NOT NULL,
    edge REAL DEFAULT 0,
    timestamp TEXT NOT NULL,
    resolved INTEGER DEFAULT 0,
    outcome INTEGER,
    resolution_date TEXT
);

CREATE INDEX IF NOT EXISTS idx_predictions_domain
    ON predictions(domain, model_name);
CREATE INDEX IF NOT EXISTS idx_predictions_resolved
    ON predictions(resolved);

CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    market_id TEXT NOT NULL,
    yes_price REAL NOT NULL,
    volume_usd REAL DEFAULT 0,
    liquidity_usd REAL DEFAULT 0,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_price_history_market
    ON price_history(platform, market_id, recorded_at);

CREATE TABLE IF NOT EXISTS cross_platform_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question_canonical TEXT NOT NULL,
    platform_a TEXT NOT NULL,
    market_id_a TEXT NOT NULL,
    platform_b TEXT NOT NULL,
    market_id_b TEXT NOT NULL,
    similarity_score REAL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS positions (
    position_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    market_id TEXT NOT NULL,
    question TEXT DEFAULT '',
    domain TEXT DEFAULT '',
    side TEXT NOT NULL,
    shares REAL DEFAULT 0,
    avg_entry_price REAL DEFAULT 0,
    current_price REAL DEFAULT 0,
    unrealized_pnl REAL DEFAULT 0,
    opened_at TEXT NOT NULL,
    closed_at TEXT
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    market_id TEXT NOT NULL,
    side TEXT NOT NULL,
    shares REAL NOT NULL,
    price REAL NOT NULL,
    fee_usd REAL DEFAULT 0,
    executed_at TEXT NOT NULL
);
"""


class Store:
    """Async SQLite store for all framework data."""

    def __init__(self, db_path: str = "marketedge.db") -> None:
        self._db_path = db_path
        self._db: Optional[aiosqlite.Connection] = None

    async def connect(self) -> None:
        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(_SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()

    # -- Snapshots --

    async def save_snapshot(self, snap: MarketSnapshot) -> None:
        await self._db.execute(
            """INSERT INTO market_snapshots
               (platform, market_id, slug, question, category,
                yes_price, no_price, volume_usd, liquidity_usd,
                open_interest_usd, close_date, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                snap.platform.value, snap.market_id, snap.slug,
                snap.question, snap.category,
                snap.yes_price, snap.no_price, snap.volume_usd,
                snap.liquidity_usd, snap.open_interest_usd,
                snap.close_date.isoformat() if snap.close_date else None,
                snap.fetched_at.isoformat(),
            ),
        )
        await self._db.commit()

    async def save_snapshots(self, snapshots: list[MarketSnapshot]) -> None:
        rows = [
            (
                s.platform.value, s.market_id, s.slug,
                s.question, s.category,
                s.yes_price, s.no_price, s.volume_usd,
                s.liquidity_usd, s.open_interest_usd,
                s.close_date.isoformat() if s.close_date else None,
                s.fetched_at.isoformat(),
            )
            for s in snapshots
        ]
        await self._db.executemany(
            """INSERT INTO market_snapshots
               (platform, market_id, slug, question, category,
                yes_price, no_price, volume_usd, liquidity_usd,
                open_interest_usd, close_date, fetched_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )
        await self._db.commit()

    async def get_latest_snapshots(
        self, platform: Optional[str] = None, limit: int = 500
    ) -> list[dict]:
        query = """
            SELECT * FROM market_snapshots
            WHERE id IN (
                SELECT MAX(id) FROM market_snapshots
                GROUP BY platform, market_id
            )
        """
        params: list = []
        if platform:
            query = """
                SELECT * FROM market_snapshots
                WHERE platform = ? AND id IN (
                    SELECT MAX(id) FROM market_snapshots
                    WHERE platform = ?
                    GROUP BY market_id
                )
            """
            params = [platform, platform]
        query += f" ORDER BY fetched_at DESC LIMIT {limit}"
        cursor = await self._db.execute(query, params)
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    # -- Price history --

    async def record_price(
        self, platform: str, market_id: str,
        yes_price: float, volume_usd: float, liquidity_usd: float,
    ) -> None:
        await self._db.execute(
            """INSERT INTO price_history
               (platform, market_id, yes_price, volume_usd, liquidity_usd, recorded_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (platform, market_id, yes_price, volume_usd, liquidity_usd,
             datetime.utcnow().isoformat()),
        )
        await self._db.commit()

    async def get_price_history(
        self, platform: str, market_id: str, since: Optional[str] = None
    ) -> list[dict]:
        query = "SELECT * FROM price_history WHERE platform = ? AND market_id = ?"
        params: list = [platform, market_id]
        if since:
            query += " AND recorded_at >= ?"
            params.append(since)
        query += " ORDER BY recorded_at ASC"
        cursor = await self._db.execute(query, params)
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    # -- Predictions --

    async def save_prediction(self, pred: Prediction) -> None:
        await self._db.execute(
            """INSERT OR REPLACE INTO predictions
               (prediction_id, market_id, platform, domain, model_name,
                predicted_prob, market_price_at_prediction, edge,
                timestamp, resolved, outcome, resolution_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pred.prediction_id, pred.market_id, pred.platform.value,
                pred.domain, pred.model_name,
                pred.predicted_prob, pred.market_price_at_prediction, pred.edge,
                pred.timestamp.isoformat(), int(pred.resolved),
                int(pred.outcome) if pred.outcome is not None else None,
                pred.resolution_date.isoformat() if pred.resolution_date else None,
            ),
        )
        await self._db.commit()

    async def get_predictions(
        self,
        domain: Optional[str] = None,
        model_name: Optional[str] = None,
        resolved_only: bool = False,
    ) -> list[dict]:
        query = "SELECT * FROM predictions WHERE 1=1"
        params: list = []
        if domain:
            query += " AND domain = ?"
            params.append(domain)
        if model_name:
            query += " AND model_name = ?"
            params.append(model_name)
        if resolved_only:
            query += " AND resolved = 1"
        query += " ORDER BY timestamp DESC"
        cursor = await self._db.execute(query, params)
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def resolve_prediction(
        self, prediction_id: str, outcome: bool
    ) -> None:
        await self._db.execute(
            """UPDATE predictions
               SET resolved = 1, outcome = ?, resolution_date = ?
               WHERE prediction_id = ?""",
            (int(outcome), datetime.utcnow().isoformat(), prediction_id),
        )
        await self._db.commit()

    # -- Cross-platform matches --

    async def save_match(
        self,
        question: str,
        platform_a: str, market_id_a: str,
        platform_b: str, market_id_b: str,
        similarity: float,
    ) -> None:
        await self._db.execute(
            """INSERT INTO cross_platform_matches
               (question_canonical, platform_a, market_id_a,
                platform_b, market_id_b, similarity_score, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (question, platform_a, market_id_a,
             platform_b, market_id_b, similarity,
             datetime.utcnow().isoformat()),
        )
        await self._db.commit()

    async def get_matches(self) -> list[dict]:
        cursor = await self._db.execute(
            "SELECT * FROM cross_platform_matches ORDER BY created_at DESC"
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    # -- Positions --

    async def save_position(self, pos_data: dict) -> None:
        await self._db.execute(
            """INSERT OR REPLACE INTO positions
               (position_id, platform, market_id, question, domain,
                side, shares, avg_entry_price, current_price,
                unrealized_pnl, opened_at, closed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                pos_data["position_id"], pos_data["platform"],
                pos_data["market_id"], pos_data.get("question", ""),
                pos_data.get("domain", ""), pos_data["side"],
                pos_data.get("shares", 0), pos_data.get("avg_entry_price", 0),
                pos_data.get("current_price", 0),
                pos_data.get("unrealized_pnl", 0),
                pos_data["opened_at"], pos_data.get("closed_at"),
            ),
        )
        await self._db.commit()

    async def get_open_positions(self) -> list[dict]:
        cursor = await self._db.execute(
            "SELECT * FROM positions WHERE closed_at IS NULL"
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    # -- Transactions --

    async def record_transaction(
        self, platform: str, market_id: str, side: str,
        shares: float, price: float, fee_usd: float = 0.0,
    ) -> None:
        await self._db.execute(
            """INSERT INTO transactions
               (platform, market_id, side, shares, price, fee_usd, executed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (platform, market_id, side, shares, price, fee_usd,
             datetime.utcnow().isoformat()),
        )
        await self._db.commit()

    async def get_transactions(
        self, platform: Optional[str] = None
    ) -> list[dict]:
        query = "SELECT * FROM transactions"
        params: list = []
        if platform:
            query += " WHERE platform = ?"
            params.append(platform)
        query += " ORDER BY executed_at DESC"
        cursor = await self._db.execute(query, params)
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]
