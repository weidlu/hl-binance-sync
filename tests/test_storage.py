"""Tests for MySQLStorage."""
from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import datetime

import pytest
import pymysql

from hl_binance_sync.config import DatabaseConfig
from hl_binance_sync.hyperliquid_client import HyperliquidTrade
from hl_binance_sync.storage import MySQLStorage


REQUIRED_ENV_VARS = ["MYSQL_TEST_HOST", "MYSQL_TEST_USER", "MYSQL_TEST_PASSWORD"]


def _ensure_mysql_env() -> DatabaseConfig:
    missing = [var for var in REQUIRED_ENV_VARS if not os.getenv(var)]
    if missing:
        pytest.skip(
            "MySQL storage tests skipped; set MYSQL_TEST_HOST, MYSQL_TEST_USER, and MYSQL_TEST_PASSWORD to run."
        )
    return DatabaseConfig(
        host=os.getenv("MYSQL_TEST_HOST"),
        port=int(os.getenv("MYSQL_TEST_PORT", "3306")),
        user=os.getenv("MYSQL_TEST_USER"),
        password=os.getenv("MYSQL_TEST_PASSWORD", ""),
        name=os.getenv("MYSQL_TEST_DB", "hl_binance_sync_test"),
        charset=os.getenv("MYSQL_TEST_CHARSET", "utf8mb4"),
    )


@pytest.fixture
def mysql_storage():
    base_cfg = _ensure_mysql_env()
    db_name = f"{base_cfg.name}_{uuid.uuid4().hex[:8]}"
    admin_conn = pymysql.connect(
        host=base_cfg.host,
        port=base_cfg.port,
        user=base_cfg.user,
        password=base_cfg.password,
        autocommit=True,
        charset=base_cfg.charset,
    )
    quoted_name = f"`{db_name.replace('`', '``')}`"
    try:
        with admin_conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS {quoted_name}")
            cur.execute(
                f"CREATE DATABASE {quoted_name} CHARACTER SET %s",
                (base_cfg.charset,),
            )
    finally:
        admin_conn.close()

    cfg = replace(base_cfg, name=db_name)
    storage = MySQLStorage(cfg)
    try:
        yield storage
    finally:
        storage.close()
        admin_conn = pymysql.connect(
            host=base_cfg.host,
            port=base_cfg.port,
            user=base_cfg.user,
            password=base_cfg.password,
            autocommit=True,
            charset=base_cfg.charset,
        )
        try:
            with admin_conn.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS {quoted_name}")
        finally:
            admin_conn.close()


def _create_trade(tx_id: str) -> HyperliquidTrade:
    return HyperliquidTrade(
        tx_id=tx_id,
        symbol="BTC",
        side="BUY",
        size=1000.0,
        price=50000.0,
        leverage=None,
        timestamp=datetime.utcnow(),
        raw={"example": "data"},
    )


def test_record_and_fetch_trade(mysql_storage: MySQLStorage):
    trade = _create_trade("tx-1")
    mysql_storage.record_trade(trade, binance_order_id="order-1")

    assert mysql_storage.has_trade("tx-1") is True
    assert mysql_storage.has_trade("tx-2") is False

    stored = list(mysql_storage.iter_trades())
    assert len(stored) == 1
    assert stored[0].tx_id == "tx-1"
    assert stored[0].binance_order_id == "order-1"


def test_log_event(mysql_storage: MySQLStorage):
    mysql_storage.log_event("info", "hello")
    mysql_storage.log_event("error", "world")

    with mysql_storage._conn.cursor() as cur:  # noqa: SLF001 - test helper
        cur.execute("SELECT level, message FROM events ORDER BY id")
        rows = cur.fetchall()

    assert rows[0]["level"] == "INFO"
    assert rows[0]["message"] == "hello"
    assert rows[1]["level"] == "ERROR"
    assert rows[1]["message"] == "world"


def test_upsert_trade(mysql_storage: MySQLStorage):
    trade = _create_trade("tx-dup")
    mysql_storage.record_trade(trade, binance_order_id="order-1")

    updated_trade = _create_trade("tx-dup")
    mysql_storage.record_trade(updated_trade, binance_order_id="order-2")

    with mysql_storage._conn.cursor() as cur:  # noqa: SLF001 - test helper
        cur.execute("SELECT binance_order_id FROM trades WHERE tx_id=%s", ("tx-dup",))
        row = cur.fetchone()

    assert row["binance_order_id"] == "order-2"


def test_reconnect_after_connection_loss(mysql_storage: MySQLStorage):
    # Simulate dropped connection by closing and clearing the underlying handle.
    mysql_storage._conn.close()  # noqa: SLF001 - test helper
    mysql_storage._conn = None  # noqa: SLF001 - test helper

    trade = _create_trade("tx-reconnect")
    mysql_storage.record_trade(trade, binance_order_id=None)

    assert mysql_storage.has_trade("tx-reconnect") is True
