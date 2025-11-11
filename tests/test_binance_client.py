"""BinanceClient integration with the official binance-connector SDK."""
from __future__ import annotations

import sys
import types
from unittest.mock import MagicMock

import pytest

# Provide lightweight stubs when the real SDK is not installed.
if "binance" not in sys.modules:  # pragma: no cover - executed in test env only
    binance_pkg = types.ModuleType("binance")
    spot_module = types.ModuleType("binance.spot")
    futures_module = types.ModuleType("binance.um_futures")

    class _FakeSpot:  # noqa: D401 - simple stub
        """Stub mimicking Spot client behaviour."""

        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.new_order = MagicMock(return_value={"orderId": 1, "status": "FILLED"})
            self.close_connection = MagicMock()

    class _FakeUMFutures:  # noqa: D401 - simple stub
        """Stub mimicking UMFutures client behaviour."""

        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.new_order = MagicMock(return_value={"orderId": 2})
            self.change_leverage = MagicMock()
            self.close_connection = MagicMock()

    spot_module.Spot = _FakeSpot  # type: ignore[attr-defined]
    futures_module.UMFutures = _FakeUMFutures  # type: ignore[attr-defined]
    binance_pkg.spot = spot_module
    binance_pkg.um_futures = futures_module

    sys.modules["binance"] = binance_pkg
    sys.modules["binance.spot"] = spot_module
    sys.modules["binance.um_futures"] = futures_module

from hl_binance_sync import binance_client as client_module
from hl_binance_sync.binance_client import BinanceClient, _format_float


class _FakeSpot:  # noqa: D401 - simple stub
    """Stub mimicking Spot client behaviour."""

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.new_order = MagicMock(return_value={"orderId": 1, "status": "FILLED"})
        self.close_connection = MagicMock()


    class _FakeUMFutures:  # noqa: D401 - simple stub
        """Stub mimicking UMFutures client behaviour."""

        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.new_order = MagicMock(return_value={"orderId": 2})
            self.change_leverage = MagicMock()
            self.change_margin_type = MagicMock()
            self.close_connection = MagicMock()
            self._lot_size = {"filterType": "LOT_SIZE", "minQty": "0.001", "stepSize": "0.001"}

        def exchange_info(self, **kwargs):
            symbol = kwargs.get("symbol", "BTCUSDT")
            return {
                "symbols": [
                    {
                        "symbol": symbol,
                        "filters": [dict(self._lot_size)],
                    }
                ]
            }


client_module.Spot = _FakeSpot  # type: ignore[attr-defined]
client_module.UMFutures = _FakeUMFutures  # type: ignore[attr-defined]


def _build_client(*, include_futures: bool = False) -> BinanceClient:
    kwargs = {
        "spot_api_key": "k",
        "spot_api_secret": "s",
        "spot_base_url": "https://api.binance.com",
    }
    if include_futures:
        kwargs.update(
            {
                "futures_api_key": "fk",
                "futures_api_secret": "fs",
                "futures_base_url": "https://fapi.binance.com",
            }
        )
    return BinanceClient(**kwargs)


@pytest.mark.asyncio
async def test_spot_market_order_calls_new_order(monkeypatch):
    client = _build_client()

    client._spot.new_order.return_value = {"orderId": 999, "status": "FILLED"}  # type: ignore[attr-defined]

    result = await client.create_order(symbol="BTCUSDT", side="BUY", quote_order_qty=100)

    client._spot.new_order.assert_called_once_with(  # type: ignore[attr-defined]
        symbol="BTCUSDT",
        side="BUY",
        type="MARKET",
        quoteOrderQty="100",
        recvWindow=5_000,
    )
    assert result["orderId"] == 999
    await client.aclose()


@pytest.mark.asyncio
async def test_spot_limit_order_sets_price():
    client = _build_client()
    client._spot.new_order.return_value = {"orderId": 321}  # type: ignore[attr-defined]

    await client.create_order(
        symbol="ETHUSDT",
        side="SELL",
        quantity=0.5,
        order_type="LIMIT",
        price=2000.1234,
    )

    client._spot.new_order.assert_called_once_with(  # type: ignore[attr-defined]
        symbol="ETHUSDT",
        side="SELL",
        type="LIMIT",
        quantity="0.5",
        recvWindow=5_000,
        price="2000.1234",
        timeInForce="GTC",
    )


@pytest.mark.asyncio
async def test_futures_order_changes_leverage_and_sets_reduce_only():
    client = _build_client(include_futures=True)
    # Access protected members of the stub for assertions
    futures = client._futures  # type: ignore[attr-defined]
    assert futures is not None
    futures.new_order.return_value = {"orderId": 555}  # type: ignore[attr-defined]

    result = await client.create_order(
        symbol="BTCUSDT",
        side="SELL",
        quantity=0.01,
        reduce_only=True,
        leverage=15,
        is_futures=True,
    )

    futures.change_leverage.assert_called_once_with("BTCUSDT", 15)  # type: ignore[attr-defined]
    futures.new_order.assert_called_once_with(  # type: ignore[attr-defined]
        symbol="BTCUSDT",
        side="SELL",
        type="MARKET",
        quantity="0.01",
        recvWindow=5_000,
        reduceOnly=True,
    )
    assert result["orderId"] == 555


@pytest.mark.asyncio
async def test_futures_fallback_used_when_umfutures_missing(monkeypatch):
    from hl_binance_sync import binance_client as module

    class _StubFallback:  # noqa: D401 - simple stub for fallback client
        """Stub mimicking minimal futures client behaviour."""

        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.new_order = MagicMock(return_value={"orderId": 123})
            self.change_leverage = MagicMock()
            self.change_margin_type = MagicMock()
            self.close_connection = MagicMock()
            self.exchange_info = MagicMock(
                side_effect=lambda **params: {
                    "symbols": [
                        {
                            "symbol": params.get("symbol", "BTCUSDT"),
                            "filters": [
                                {"filterType": "LOT_SIZE", "minQty": "0.001", "stepSize": "0.001"}
                            ],
                        }
                    ]
                }
            )

    monkeypatch.setattr(module, "UMFutures", None)
    monkeypatch.setattr(module, "_FallbackUMFutures", _StubFallback)

    client = module.BinanceClient(
        spot_api_key="k",
        spot_api_secret="s",
        spot_base_url="https://api.binance.com",
    )

    result = await client.create_order(
        symbol="BTCUSDT",
        side="BUY",
        quantity=1.0,
        is_futures=True,
        leverage=7,
    )

    fallback = client._futures  # type: ignore[attr-defined]
    assert isinstance(fallback, _StubFallback)
    fallback.change_leverage.assert_called_once_with("BTCUSDT", 7)  # type: ignore[attr-defined]
    fallback.new_order.assert_called_once()
    assert result["orderId"] == 123

    await client.ensure_futures_settings("BTCUSDT", margin_type="ISOLATED")
    fallback.change_margin_type.assert_called_once_with("BTCUSDT", marginType="ISOLATED")  # type: ignore[attr-defined]

    await client.aclose()
    fallback.close_connection.assert_called_once()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_futures_quantity_quantised_to_step():
    client = _build_client(include_futures=True)
    futures = client._futures  # type: ignore[attr-defined]
    assert futures is not None
    futures.exchange_info = MagicMock(
        return_value={
            "symbols": [
                {
                    "symbol": "XRPUSDT",
                    "filters": [
                        {"filterType": "LOT_SIZE", "minQty": "0.1", "stepSize": "0.1"}
                    ],
                }
            ]
        }
    )
    futures.new_order.return_value = {"orderId": 777}  # type: ignore[attr-defined]

    result = await client.create_order(
        symbol="XRPUSDT",
        side="BUY",
        quantity=0.1234,
        is_futures=True,
    )

    sent_payload = futures.new_order.call_args.kwargs  # type: ignore[attr-defined]
    assert sent_payload["quantity"] == "0.1"
    assert result["orderId"] == 777
    await client.aclose()


def test_format_float_helper():
    assert _format_float(0.001) == "0.001"
    assert _format_float(100.0) == "100"
    assert _format_float(100.123456789).startswith("100.1234567")
    assert _format_float(0.00000001) == "0.00000001"
