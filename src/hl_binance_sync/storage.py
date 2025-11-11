"""Persistence layer storing processed trades and logs in MySQL."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional, TypeVar

import pymysql
from pymysql import OperationalError
from pymysql.err import InterfaceError
from pymysql.cursors import DictCursor

from .config import DatabaseConfig
from .hyperliquid_client import HyperliquidTrade

logger = logging.getLogger(__name__)


@dataclass
class StoredTrade:
    tx_id: str
    symbol: str
    side: str
    size: float
    price: float
    binance_order_id: Optional[str]
    timestamp: datetime


T = TypeVar("T")


class MySQLStorage:
    """Storage implementation backed by a MySQL database."""

    def __init__(self, config: DatabaseConfig) -> None:
        self._config = config
        self._conn = self._connect()
        self._ensure_schema()

    def _reset_connection(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
        except Exception:  # pragma: no cover - best effort cleanup
            logger.debug("Failed to close stale MySQL connection", exc_info=True)
        finally:
            self._conn = self._connect()

    def _connect(self):
        try:
            return pymysql.connect(
                host=self._config.host,
                port=self._config.port,
                user=self._config.user,
                password=self._config.password,
                database=self._config.name,
                charset=self._config.charset,
                autocommit=True,
                cursorclass=DictCursor,
            )
        except OperationalError as exc:  # pragma: no cover - depends on server state
            # 1049 -> Unknown database. Attempt to create it once.
            if exc.args and exc.args[0] == 1049:
                self._create_database()
                return pymysql.connect(
                    host=self._config.host,
                    port=self._config.port,
                    user=self._config.user,
                    password=self._config.password,
                    database=self._config.name,
                    charset=self._config.charset,
                    autocommit=True,
                    cursorclass=DictCursor,
                )
            raise

    def _ensure_connection(self) -> None:
        if self._conn is None:
            self._conn = self._connect()
            return
        try:
            self._conn.ping(reconnect=True)
        except (OperationalError, InterfaceError):
            logger.warning("MySQL connection lost; attempting to reconnect")
            self._reset_connection()

    _RECONNECT_ERROR_CODES = {2006, 2013, 2014, 2045, 2055}

    def _run_with_reconnect(self, operation: Callable[[], T]) -> T:
        self._ensure_connection()
        try:
            return operation()
        except (OperationalError, InterfaceError) as exc:
            error_code = exc.args[0] if exc.args else None
            if isinstance(exc, InterfaceError) or error_code in self._RECONNECT_ERROR_CODES:
                logger.warning("MySQL operation failed due to connection issue; reconnecting", exc_info=True)
                self._reset_connection()
                return operation()
            raise

    def _create_database(self) -> None:
        logger.info("Creating MySQL database %s", self._config.name)
        conn = pymysql.connect(
            host=self._config.host,
            port=self._config.port,
            user=self._config.user,
            password=self._config.password,
            charset=self._config.charset,
            autocommit=True,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS {self._quote_identifier(self._config.name)} CHARACTER SET %s",
                    (self._config.charset,),
                )
        finally:
            conn.close()

    @staticmethod
    def _quote_identifier(identifier: str) -> str:
        return "`" + identifier.replace("`", "``") + "`"

    def _ensure_schema(self) -> None:
        def operation() -> None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS trades (
                        tx_id VARCHAR(128) PRIMARY KEY,
                        symbol VARCHAR(64) NOT NULL,
                        side VARCHAR(8) NOT NULL,
                        size DOUBLE NOT NULL,
                        price DOUBLE NOT NULL,
                        binance_order_id VARCHAR(128),
                        timestamp DATETIME(6) NOT NULL,
                        raw JSON NOT NULL
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                        level VARCHAR(16) NOT NULL,
                        message TEXT NOT NULL,
                        created_at DATETIME(6) NOT NULL
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """
                )

        self._run_with_reconnect(operation)

    def has_trade(self, tx_id: str) -> bool:
        def operation() -> bool:
            with self._conn.cursor() as cur:
                cur.execute("SELECT 1 FROM trades WHERE tx_id=%s LIMIT 1", (tx_id,))
                return cur.fetchone() is not None

        return self._run_with_reconnect(operation)

    def record_trade(self, trade: HyperliquidTrade, *, binance_order_id: Optional[str]) -> None:
        payload = trade.timestamp
        if payload.tzinfo is not None:
            payload = payload.astimezone(timezone.utc).replace(tzinfo=None)
        def operation() -> None:
            with self._conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO trades (tx_id, symbol, side, size, price, binance_order_id, timestamp, raw)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        symbol=VALUES(symbol),
                        side=VALUES(side),
                        size=VALUES(size),
                        price=VALUES(price),
                        binance_order_id=VALUES(binance_order_id),
                        timestamp=VALUES(timestamp),
                        raw=VALUES(raw)
                    """,
                    (
                        trade.tx_id,
                        trade.symbol,
                        trade.side,
                        trade.size,
                        trade.price,
                        binance_order_id,
                        payload,
                        json.dumps(trade.raw, ensure_ascii=False),
                    ),
                )

        self._run_with_reconnect(operation)

    def log_event(self, level: str, message: str) -> None:
        def operation() -> None:
            with self._conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO events (level, message, created_at) VALUES (%s, %s, NOW(6))",
                    (level.upper(), message),
                )

        self._run_with_reconnect(operation)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def iter_trades(self) -> Iterable[StoredTrade]:
        def operation() -> list[dict]:
            with self._conn.cursor() as cur:
                cur.execute("SELECT * FROM trades ORDER BY timestamp DESC")
                return cur.fetchall()

        rows = self._run_with_reconnect(operation)
        for row in rows:
            timestamp = row["timestamp"]
            if isinstance(timestamp, str):  # pragma: no cover - depends on driver config
                timestamp = datetime.fromisoformat(timestamp)
            yield StoredTrade(
                tx_id=row["tx_id"],
                symbol=row["symbol"],
                side=row["side"],
                size=float(row["size"]),
                price=float(row["price"]),
                binance_order_id=row.get("binance_order_id"),
                timestamp=timestamp,
            )
