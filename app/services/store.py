from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from threading import Lock
from typing import Any

from app.models import MarketQuote, PriceLevel, PricePoint
from app.services.normalize import normalize_item_name, normalized_key


def _dt_to_str(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _dt_from_str(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def quote_to_dict(quote: MarketQuote) -> dict[str, Any]:
    return {
        "market": quote.market,
        "label": quote.label,
        "name": quote.name,
        "normalized_name": quote.normalized_name,
        "price": quote.price,
        "currency": quote.currency,
        "sell_orders": quote.sell_orders,
        "sales_14d": quote.sales_14d,
        "history": [
            {"timestamp": _dt_to_str(point.timestamp), "price": point.price, "volume": point.volume}
            for point in quote.history
        ],
        "asks": [{"price": level.price, "quantity": level.quantity} for level in quote.asks],
        "bids": [{"price": level.price, "quantity": level.quantity} for level in quote.bids],
        "hold_days": quote.hold_days,
        "fee_pct": quote.fee_pct,
        "fetched_at": _dt_to_str(quote.fetched_at),
        "unavailable_reason": quote.unavailable_reason,
        "extra": quote.extra,
    }


def quote_from_dict(payload: dict[str, Any]) -> MarketQuote:
    return MarketQuote(
        market=str(payload.get("market") or ""),
        label=str(payload.get("label") or payload.get("market") or ""),
        name=normalize_item_name(str(payload.get("name") or "")),
        normalized_name=str(payload.get("normalized_name") or normalized_key(payload.get("name"))),
        price=payload.get("price"),
        currency=str(payload.get("currency") or "RUB"),
        sell_orders=payload.get("sell_orders"),
        sales_14d=payload.get("sales_14d"),
        history=[
            PricePoint(
                timestamp=_dt_from_str(point.get("timestamp")),
                price=float(point.get("price") or 0.0),
                volume=point.get("volume"),
            )
            for point in payload.get("history", [])
            if isinstance(point, dict)
        ],
        asks=[
            PriceLevel(price=float(level.get("price") or 0.0), quantity=float(level.get("quantity") or 1.0))
            for level in payload.get("asks", [])
            if isinstance(level, dict)
        ],
        bids=[
            PriceLevel(price=float(level.get("price") or 0.0), quantity=float(level.get("quantity") or 1.0))
            for level in payload.get("bids", [])
            if isinstance(level, dict)
        ],
        hold_days=int(payload.get("hold_days") or 0),
        fee_pct=float(payload.get("fee_pct") or 0.0),
        fetched_at=_dt_from_str(payload.get("fetched_at")),
        unavailable_reason=payload.get("unavailable_reason"),
        extra=dict(payload.get("extra") or {}),
    )


class ScanStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        if path != ":memory:":
            if not self.path.is_absolute():
                self.path = Path.cwd() / self.path
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._conn = sqlite3.connect(path if path == ":memory:" else self.path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._ensure_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS quotes (
                    market TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    normalized_name TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    is_available INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    PRIMARY KEY (market, normalized_name)
                );
                CREATE INDEX IF NOT EXISTS idx_quotes_fetched_at ON quotes(fetched_at);

                CREATE TABLE IF NOT EXISTS scan_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    scan_scope TEXT NOT NULL,
                    seed_market TEXT NOT NULL,
                    discovered_items INTEGER NOT NULL,
                    evaluated_pairs INTEGER NOT NULL,
                    returned_rows INTEGER NOT NULL,
                    warnings TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS opportunities (
                    scan_run_id INTEGER NOT NULL,
                    item_name TEXT NOT NULL,
                    buy_market TEXT,
                    sell_market TEXT,
                    hold_adjusted_profit REAL,
                    risk_score REAL,
                    recommendation TEXT,
                    payload TEXT NOT NULL,
                    FOREIGN KEY(scan_run_id) REFERENCES scan_runs(id)
                );

                CREATE TABLE IF NOT EXISTS api_errors (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    market TEXT NOT NULL,
                    item_name TEXT,
                    error TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def get_quote(self, market: str, item_name: str, max_age_seconds: int) -> MarketQuote | None:
        normalized = normalized_key(item_name)
        with self._lock:
            row = self._conn.execute(
                "SELECT fetched_at, payload FROM quotes WHERE market = ? AND normalized_name = ?",
                (market, normalized),
            ).fetchone()
        if row is None:
            return None

        fetched_at = _dt_from_str(row[0])
        age = (datetime.now(timezone.utc) - fetched_at).total_seconds()
        if age > max_age_seconds:
            return None
        return quote_from_dict(json.loads(row[1]))

    def record_quote(self, quote: MarketQuote) -> None:
        payload = json.dumps(quote_to_dict(quote), ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO quotes(market, item_name, normalized_name, fetched_at, is_available, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(market, normalized_name) DO UPDATE SET
                    item_name = excluded.item_name,
                    fetched_at = excluded.fetched_at,
                    is_available = excluded.is_available,
                    payload = excluded.payload
                """,
                (
                    quote.market,
                    quote.name,
                    quote.normalized_name,
                    _dt_to_str(quote.fetched_at),
                    1 if quote.is_available else 0,
                    payload,
                ),
            )
            self._conn.commit()

    def record_api_error(self, market: str, item_name: str | None, error: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO api_errors(created_at, market, item_name, error) VALUES (?, ?, ?, ?)",
                (_dt_to_str(datetime.now(timezone.utc)), market, item_name, error),
            )
            self._conn.commit()

    def record_scan(
        self,
        *,
        scan_scope: str,
        seed_market: str,
        discovered_items: int,
        evaluated_pairs: int,
        returned_rows: int,
        warnings: list[str],
        rows: list[dict[str, Any]],
    ) -> int:
        warnings_json = json.dumps(warnings, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT INTO scan_runs(created_at, scan_scope, seed_market, discovered_items, evaluated_pairs, returned_rows, warnings)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _dt_to_str(datetime.now(timezone.utc)),
                    scan_scope,
                    seed_market,
                    discovered_items,
                    evaluated_pairs,
                    returned_rows,
                    warnings_json,
                ),
            )
            scan_run_id = int(cursor.lastrowid)
            self._conn.executemany(
                """
                INSERT INTO opportunities(scan_run_id, item_name, buy_market, sell_market, hold_adjusted_profit, risk_score, recommendation, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        scan_run_id,
                        row.get("name") or "",
                        row.get("buy_market"),
                        row.get("sell_market"),
                        row.get("hold_adjusted_profit"),
                        row.get("risk_score"),
                        row.get("recommendation"),
                        json.dumps(row, ensure_ascii=False, separators=(",", ":")),
                    )
                    for row in rows
                ],
            )
            self._conn.commit()
            return scan_run_id
