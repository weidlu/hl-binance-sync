"""Tests for the Hyperliquid client wrappers."""
from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from hl_binance_sync.hyperliquid_client import HyperliquidClient, HyperliquidTrade, HyperliquidPosition


class _StubInfo:
    def __init__(self) -> None:
        self.calls = []

    def user_fills(self, address: str):
        self.calls.append(address)
        return {
            "fills": [
                {
                    "coin": "BTC",
                    "side": "buy",
                    "price": 50000,
                    "size": 0.002,
                    "szi": "0.002",
                    "usdValue": 100,
                    "time": 1_700_000_000_000,
                    "txHash": "0xabc",
                    "leverage": {"type": "isolated", "value": 10},
                }
            ]
        }

    def user_state(self, address: str):
        self.calls.append(f"state:{address}")
        return {
            "positions": [
                {
                    "coin": "ETH",
                    "positionValue": 250.0,
                    "entryPx": 2500.0,
                    "positionSize": 0.1,
                    "side": "long",
                    "leverage": {"type": "isolated", "value": 8},
                }
            ]
        }


@pytest.mark.asyncio
async def test_fetch_trades_normalises_payload():
    client = HyperliquidClient(info_client=_StubInfo())

    trades = await client.fetch_trades("0xABC")

    assert len(trades) == 1
    trade = trades[0]
    assert isinstance(trade, HyperliquidTrade)
    assert trade.symbol == "BTC"
    assert trade.side == "BUY"
    assert trade.size == 100.0
    assert trade.price == 50000
    assert trade.tx_id == "0xabc"
    assert isinstance(trade.timestamp, datetime)
    assert trade.base_quantity == pytest.approx(0.002)
    assert trade.leverage == pytest.approx(10.0)
    assert trade.margin_type == "isolated"
    assert trade.is_perp is True

    await client.aclose()


@pytest.mark.asyncio
async def test_fetch_positions_extracts_open_positions():
    client = HyperliquidClient(info_client=_StubInfo())

    positions = await client.fetch_positions("0xABC")

    assert len(positions) == 1
    position = positions[0]
    assert isinstance(position, HyperliquidPosition)
    assert position.symbol == "ETH"
    assert position.side == "BUY"
    assert position.notional == pytest.approx(250.0)
    assert position.size == pytest.approx(0.1)
    assert position.price == pytest.approx(2500.0)
    assert position.base_quantity == pytest.approx(0.1)
    assert position.leverage == pytest.approx(8.0)
    assert position.margin_type == "isolated"
    assert position.is_perp is True

    await client.aclose()
