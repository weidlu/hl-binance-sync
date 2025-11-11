"""Tests for ratio copy strategy sizing behaviour."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional

import pytest

from hl_binance_sync.config import (
    BinanceCredentialConfig,
    BinanceConfig,
    CopyStrategyConfig,
    DatabaseConfig,
    HyperliquidAddressConfig,
    RiskConfig,
    SyncConfig,
)
from hl_binance_sync.hyperliquid_client import HyperliquidPosition, HyperliquidTrade


class _DummyBinanceClient:
    def __init__(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover - simple stub
        self.orders: list[dict[str, Any]] = []
        self.settings: list[tuple[str, Optional[float], Optional[str]]] = []

    async def create_order(self, **kwargs: Any) -> dict[str, Any]:  # pragma: no cover - simple stub
        self.orders.append(kwargs)
        return {"orderId": f"order-{len(self.orders)}"}

    async def ensure_futures_settings(
        self,
        symbol: str,
        *,
        leverage: Optional[float] = None,
        margin_type: Optional[str] = None,
    ) -> None:  # pragma: no cover - simple stub
        self.settings.append((symbol, leverage, margin_type))

    async def aclose(self) -> None:  # pragma: no cover - simple stub
        return None


class _DummyStorage:
    def __init__(self, *args: Any, **kwargs: Any) -> None:  # pragma: no cover - simple stub
        self.events: list[tuple[str, str]] = []
        self.recorded: list[tuple[str, str | None]] = []

    def has_trade(self, tx_id: str) -> bool:  # pragma: no cover - simple stub
        return False

    def log_event(self, level: str, message: str) -> None:  # pragma: no cover - simple stub
        self.events.append((level, message))

    def record_trade(self, trade: HyperliquidTrade, binance_order_id: str | None) -> None:  # pragma: no cover
        self.recorded.append((trade.tx_id, binance_order_id))

    def close(self) -> None:  # pragma: no cover - simple stub
        return None


class _DummyHLClient:
    def __init__(
        self,
        portfolio_value: float | None = None,
        positions: list[HyperliquidPosition] | None = None,
    ) -> None:
        self._portfolio_value = portfolio_value
        self.fetch_portfolio_value_calls: list[str] = []
        self._positions = positions or []
        self.fetch_positions_calls: list[str] = []

    async def fetch_trades(self, address: str):  # pragma: no cover - polling not used in tests
        return []

    async def fetch_portfolio_value(self, address: str | None) -> float | None:
        self.fetch_portfolio_value_calls.append(address or "")
        return self._portfolio_value

    async def fetch_positions(self, address: str) -> list[HyperliquidPosition]:
        self.fetch_positions_calls.append(address)
        return list(self._positions)

    async def aclose(self) -> None:  # pragma: no cover - simple stub
        return None


def _build_config(strategy: CopyStrategyConfig, *, follow_open_positions: bool = False) -> SyncConfig:
    return SyncConfig(
        hyperliquid_addresses=[
            HyperliquidAddressConfig(
                address="0xABC",
                copy=strategy,
                follow_open_positions=follow_open_positions,
            )
        ],
        binance=BinanceConfig(
            spot=BinanceCredentialConfig(api_key="key", api_secret="secret"),
        ),
        risk=RiskConfig(),
        websocket=False,
        database=DatabaseConfig(),
    )


def _run(coro):
    return asyncio.run(coro)


def test_ratio_mode_uses_trade_percentage(monkeypatch: pytest.MonkeyPatch) -> None:
    from hl_binance_sync import service as service_module

    monkeypatch.setattr(service_module, "HyperliquidClient", lambda *a, **kw: _DummyHLClient())
    monkeypatch.setattr(service_module, "BinanceClient", _DummyBinanceClient)
    monkeypatch.setattr(service_module, "MySQLStorage", lambda *a, **kw: _DummyStorage())

    strategy = CopyStrategyConfig(mode="ratio", reference_notional=200.0)
    config = _build_config(strategy)

    async def _body() -> None:
        svc = service_module.SyncService(config)
        trade = HyperliquidTrade(
            tx_id="t1",
            symbol="ETH",
            side="BUY",
            size=5.0,
            price=2000.0,
            leverage=None,
            timestamp=datetime.utcnow(),
            raw={"portfolioValue": 100.0},
            address="0xABC",
        )

        notional = await svc._compute_effective_notional(trade, config.hyperliquid_addresses[0])
        assert notional == pytest.approx(10.0)

    _run(_body())


def test_ratio_mode_falls_back_to_client(monkeypatch: pytest.MonkeyPatch) -> None:
    from hl_binance_sync import service as service_module

    hl_client = _DummyHLClient(portfolio_value=120.0)
    monkeypatch.setattr(service_module, "HyperliquidClient", lambda *a, **kw: hl_client)
    monkeypatch.setattr(service_module, "BinanceClient", _DummyBinanceClient)
    monkeypatch.setattr(service_module, "MySQLStorage", lambda *a, **kw: _DummyStorage())

    strategy = CopyStrategyConfig(mode="ratio", reference_notional=240.0, ratio=0.5)
    config = _build_config(strategy)
    async def _body() -> None:
        svc = service_module.SyncService(config)

        trade = HyperliquidTrade(
            tx_id="t2",
            symbol="BTC",
            side="SELL",
            size=12.0,
            price=30000.0,
            leverage=None,
            timestamp=datetime.utcnow(),
            raw={},
            address="0xABC",
        )

        notional = await svc._compute_effective_notional(trade, config.hyperliquid_addresses[0])
        assert notional == pytest.approx(12.0)
        assert hl_client.fetch_portfolio_value_calls == ["0xABC"]

    _run(_body())


def test_handle_trade_executes_binance_order(monkeypatch: pytest.MonkeyPatch) -> None:
    from hl_binance_sync import service as service_module

    captured: dict[str, Any] = {}

    def fake_build_order_payload(trade: HyperliquidTrade, mapper: Any, *, target_notional: float) -> dict[str, Any]:
        captured["trade"] = trade
        captured["target_notional"] = target_notional
        return {
            "symbol": "ETHUSDT",
            "side": trade.side,
            "type": "MARKET",
            "quote_order_qty": target_notional,
        }

    storage = _DummyStorage()
    monkeypatch.setattr(service_module, "MySQLStorage", lambda *a, **kw: storage)
    monkeypatch.setattr(service_module, "HyperliquidClient", lambda *a, **kw: _DummyHLClient())
    monkeypatch.setattr(service_module, "BinanceClient", _DummyBinanceClient)
    monkeypatch.setattr(service_module, "build_order_payload", fake_build_order_payload)

    strategy = CopyStrategyConfig(mode="ratio", reference_notional=400.0, ratio=0.5)
    config = _build_config(strategy)
    async def _body() -> None:
        svc = service_module.SyncService(config)
        trade = HyperliquidTrade(
            tx_id="t3",
            symbol="ETH",
            side="BUY",
            size=5.0,
            price=1800.0,
            leverage=None,
            timestamp=datetime.utcnow(),
            raw={"portfolioValue": 100.0},
            address="0xABC",
        )

        await svc._handle_trade(trade, config.hyperliquid_addresses[0])

        assert captured["target_notional"] == pytest.approx(10.0)
        assert isinstance(captured["trade"], HyperliquidTrade)
        assert isinstance(svc._binance, _DummyBinanceClient)
        assert len(svc._binance.orders) == 1
        assert svc._binance.orders[0]["quote_order_qty"] == pytest.approx(10.0)
        assert storage.recorded == [("t3", "order-1")]

    _run(_body())


def test_follow_open_positions_bootstrap(monkeypatch: pytest.MonkeyPatch) -> None:
    from hl_binance_sync import service as service_module

    captured: dict[str, Any] = {}

    def fake_build_order_payload(trade: HyperliquidTrade, mapper: Any, *, target_notional: float) -> dict[str, Any]:
        captured["trade"] = trade
        captured["target_notional"] = target_notional
        return {
            "symbol": "ETHUSDT",
            "side": trade.side,
            "type": "MARKET",
            "quote_order_qty": target_notional,
        }

    position = HyperliquidPosition(
        symbol="ETH",
        side="BUY",
        notional=300.0,
        size=0.15,
        price=2000.0,
        leverage=None,
        raw={"positionValue": 300.0},
    )

    hl_client = _DummyHLClient(positions=[position])
    storage = _DummyStorage()
    monkeypatch.setattr(service_module, "HyperliquidClient", lambda *a, **kw: hl_client)
    monkeypatch.setattr(service_module, "MySQLStorage", lambda *a, **kw: storage)
    monkeypatch.setattr(service_module, "BinanceClient", _DummyBinanceClient)
    monkeypatch.setattr(service_module, "build_order_payload", fake_build_order_payload)

    config = _build_config(CopyStrategyConfig(mode="mirror"), follow_open_positions=True)

    async def _body() -> None:
        svc = service_module.SyncService(config)
        await svc._bootstrap_address(config.hyperliquid_addresses[0])

        assert "target_notional" in captured, (
            f"payload not captured; positions_calls={hl_client.fetch_positions_calls}, "
            f"storage={storage.recorded}"
        )
        assert captured["target_notional"] == pytest.approx(300.0)
        assert len(svc._binance.orders) == 1
        assert svc._binance.orders[0]["quote_order_qty"] == pytest.approx(300.0)
        assert storage.recorded[-1][0].startswith("position-0xABC-ETH")

    _run(_body())
    assert hl_client.fetch_positions_calls == ["0xABC"]
    assert any(item[0].startswith("position-0xABC-ETH") for item in storage.recorded)


def test_futures_trade_routes_to_futures(monkeypatch: pytest.MonkeyPatch) -> None:
    from hl_binance_sync import service as service_module

    storage = _DummyStorage()
    binance_client = _DummyBinanceClient()

    monkeypatch.setattr(service_module, "HyperliquidClient", lambda *a, **kw: _DummyHLClient())
    monkeypatch.setattr(service_module, "MySQLStorage", lambda *a, **kw: storage)
    monkeypatch.setattr(service_module, "BinanceClient", lambda *a, **kw: binance_client)

    config = _build_config(CopyStrategyConfig(mode="mirror"))
    svc = service_module.SyncService(config)

    trade = HyperliquidTrade(
        tx_id="fut-1",
        symbol="BTC",
        side="BUY",
        size=1000.0,
        price=20000.0,
        leverage=10.0,
        timestamp=datetime.utcnow(),
        raw={"portfolioValue": 5000.0},
        address="0xABC",
        base_quantity=0.05,
        margin_type="isolated",
        is_perp=True,
    )

    async def _body() -> None:
        await svc._handle_trade(trade, config.hyperliquid_addresses[0])

    _run(_body())

    assert binance_client.settings == [("BTCUSDT", 10.0, "isolated")]
    assert len(binance_client.orders) == 1
    futures_order = binance_client.orders[0]
    assert futures_order.get("is_futures") is True
    assert pytest.approx(futures_order["quantity"], rel=1e-6) == 0.05
    assert storage.recorded[-1][1] == "order-1"
