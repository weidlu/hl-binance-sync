"""Binance trading client backed by the official binance-connector SDK."""
from __future__ import annotations

import asyncio
import logging
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from typing import Dict, Optional, Tuple

try:  # pragma: no cover - runtime dependency is required in production
    from binance.api import API as _BinanceAPI  # type: ignore
except Exception:  # pragma: no cover - handled by Spot availability checks
    _BinanceAPI = None  # type: ignore

logger = logging.getLogger(__name__)


try:  # pragma: no cover - depends on optional external dependency
    from binance.spot import Spot  # type: ignore
except Exception:  # pragma: no cover - handled at runtime
    Spot = None  # type: ignore


try:  # pragma: no cover - optional dependency for futures support
    from binance.um_futures import UMFutures  # type: ignore
except Exception:  # pragma: no cover - futures support is optional
    UMFutures = None  # type: ignore


class _FallbackUMFutures:
    """Minimal futures client used when the official UMFutures class is unavailable."""

    def __init__(
        self,
        *,
        api_key: str,
        api_secret: str,
        base_url: str,
        recv_window: int,
    ) -> None:
        if _BinanceAPI is None:  # pragma: no cover - sanity guard
            raise RuntimeError(
                "binance-connector API helpers missing; futures support requires binance-connector."
            )
        self._api = _BinanceAPI(
            api_key=api_key,
            api_secret=api_secret,
            base_url=base_url,
        )
        self._recv_window = recv_window

    def new_order(self, **payload) -> Dict[str, object]:
        payload.setdefault("recvWindow", self._recv_window)
        return self._api.sign_request("POST", "/fapi/v1/order", payload)  # type: ignore[return-value]

    def change_leverage(self, symbol: str, leverage: int) -> Dict[str, object]:
        payload = {
            "symbol": symbol.upper(),
            "leverage": int(leverage),
            "recvWindow": self._recv_window,
        }
        return self._api.sign_request("POST", "/fapi/v1/leverage", payload)  # type: ignore[return-value]

    def change_margin_type(self, symbol: str, marginType: str) -> Dict[str, object]:  # noqa: N802 - match SDK casing
        payload = {
            "symbol": symbol.upper(),
            "marginType": marginType,
            "recvWindow": self._recv_window,
        }
        return self._api.sign_request("POST", "/fapi/v1/marginType", payload)  # type: ignore[return-value]

    def close_connection(self) -> None:
        self._api.session.close()

    def exchange_info(self, **payload) -> Dict[str, object]:
        return self._api.query("/fapi/v1/exchangeInfo", payload)


class BinanceClient:
    """Async-friendly wrapper exposing unified spot/futures order placement."""

    def __init__(
        self,
        *,
        spot_api_key: str,
        spot_api_secret: str,
        spot_base_url: str,
        recv_window: int = 5_000,
        futures_api_key: Optional[str] = None,
        futures_api_secret: Optional[str] = None,
        futures_base_url: Optional[str] = None,
    ) -> None:
        if Spot is None:  # pragma: no cover - depends on SDK availability
            raise RuntimeError(
                "binance-connector is required. Install it with `pip install binance-connector`."
            )

        # New API uses api_key and api_secret as positional arguments
        self._spot = Spot(api_key=spot_api_key, api_secret=spot_api_secret, base_url=spot_base_url)
        self._recv_window = recv_window

        self._futures = None
        self._futures_filters: Dict[str, Tuple[Decimal, Decimal]] = {}
        fut_key = futures_api_key or spot_api_key
        fut_secret = futures_api_secret or spot_api_secret
        fut_base = futures_base_url or _infer_futures_base_url(spot_base_url)
        wants_futures = futures_api_key is not None or futures_api_secret is not None or futures_base_url is not None
        if UMFutures is not None and (wants_futures or fut_key or fut_secret):
            self._futures = UMFutures(key=fut_key, secret=fut_secret, base_url=fut_base)
        elif wants_futures or fut_key or fut_secret:
            try:
                self._futures = _FallbackUMFutures(
                    api_key=fut_key,
                    api_secret=fut_secret,
                    base_url=fut_base,
                    recv_window=self._recv_window,
                )
                logger.info(
                    "binance-connector UMFutures module unavailable; using REST fallback for futures endpoints."
                )
            except Exception as exc:  # pragma: no cover - fallback initialisation failure
                logger.warning("Failed to initialise fallback futures client: %s", exc)
                self._futures = None

    async def create_order(
        self,
        *,
        symbol: str,
        side: str,
        quantity: Optional[float] = None,
        quote_order_qty: Optional[float] = None,
        order_type: str = "MARKET",
        reduce_only: Optional[bool] = None,
        price: Optional[float] = None,
        leverage: Optional[int] = None,
        is_futures: bool = False,
        position_side: Optional[str] = None,
    ) -> Dict[str, object]:
        """Create either a spot or futures order depending on the payload."""

        upper_type = order_type.upper()
        wants_futures = is_futures or reduce_only is not None or leverage is not None or position_side is not None

        if wants_futures:
            if self._futures is None:
                raise RuntimeError(
                    "Futures order requested but binance-connector UMFutures client is not available."
                )
            if quantity is None:
                raise ValueError("Futures orders require a quantity")
            return await self._create_futures_order(
                symbol=symbol,
                side=side,
                quantity=quantity,
                order_type=upper_type,
                price=price,
                reduce_only=reduce_only,
                leverage=leverage,
                position_side=position_side,
            )

        return await self._create_spot_order(
            symbol=symbol,
            side=side,
            quantity=quantity,
            quote_order_qty=quote_order_qty,
            order_type=upper_type,
            price=price,
        )

    async def aclose(self) -> None:
        close_spot = getattr(self._spot, "close_connection", None)
        if callable(close_spot):  # pragma: no cover - depends on SDK implementation
            await asyncio.to_thread(close_spot)
        if self._futures is not None:
            close_futures = getattr(self._futures, "close_connection", None)
            if callable(close_futures):  # pragma: no cover
                await asyncio.to_thread(close_futures)

    async def _create_spot_order(
        self,
        *,
        symbol: str,
        side: str,
        quantity: Optional[float],
        quote_order_qty: Optional[float],
        order_type: str,
        price: Optional[float],
    ) -> Dict[str, object]:
        upper_symbol = symbol.upper()
        payload: Dict[str, object] = {
            "symbol": upper_symbol,
            "side": side.upper(),
            "type": order_type,
            "recvWindow": self._recv_window,
        }
        if quantity is not None:
            payload["quantity"] = _format_float(quantity)
        elif quote_order_qty is not None and order_type == "MARKET":
            payload["quoteOrderQty"] = _format_float(quote_order_qty)
        else:
            raise ValueError("Spot order requires quantity or quote_order_qty")
        if order_type != "MARKET" and price is not None:
            payload["price"] = _format_float(price)
            payload.setdefault("timeInForce", "GTC")

        logger.debug("Submitting Binance spot order: %s", payload)
        return await asyncio.to_thread(self._spot.new_order, **payload)

    async def _create_futures_order(
        self,
        *,
        symbol: str,
        side: str,
        quantity: float,
        order_type: str,
        price: Optional[float],
        reduce_only: Optional[bool],
        leverage: Optional[int],
        position_side: Optional[str],
    ) -> Dict[str, object]:
        assert self._futures is not None  # for type-checkers

        if leverage is not None:
            await asyncio.to_thread(
                self._futures.change_leverage,
                symbol.upper(),
                int(leverage),
            )

        quantised_quantity = await self._quantise_futures_quantity(symbol, quantity)
        if quantised_quantity <= 0:
            raise ValueError(f"Quantity {quantity} below Binance minimum after precision adjustment")

        payload: Dict[str, object] = {
            "symbol": symbol.upper(),
            "side": side.upper(),
            "type": order_type,
            "quantity": await self._format_futures_quantity(symbol, Decimal(str(quantised_quantity))),
            "recvWindow": self._recv_window,
        }

        if order_type != "MARKET" and price is not None:
            payload["price"] = _format_float(price)
            payload.setdefault("timeInForce", "GTC")
        if reduce_only is not None:
            payload["reduceOnly"] = reduce_only
        if position_side:
            payload["positionSide"] = position_side.upper()

        logger.debug("Submitting Binance futures order: %s", payload)
        return await asyncio.to_thread(self._futures.new_order, **payload)

    async def _quantise_futures_quantity(self, symbol: str, quantity: float) -> float:
        filters = await self._resolve_futures_filters(symbol)
        if filters is None:
            return quantity
        step, min_qty = filters
        if step <= 0:
            return quantity
        try:
            quantised = (Decimal(str(quantity)) / step).to_integral_value(rounding=ROUND_DOWN) * step
            if quantised < min_qty:
                logger.warning(
                    "Calculated futures quantity %s fell below Binance minimum %s for %s after precision adjustment",
                    quantity,
                    min_qty,
                    symbol,
                )
                return 0.0
            return float(quantised)
        except (ArithmeticError, InvalidOperation):
            logger.warning("Failed to quantise futures quantity %s for %s", quantity, symbol)
            return quantity

    async def _resolve_futures_filters(self, symbol: str) -> Optional[Tuple[Decimal, Decimal]]:
        if self._futures is None:
            return None
        key = symbol.upper()
        cached = self._futures_filters.get(key)
        if cached:
            return cached
        try:
            # First try scoped query
            info = await asyncio.to_thread(self._futures.exchange_info, symbol=key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Unable to fetch futures exchange info for %s: %s", key, exc)
            return None
        symbols = info.get("symbols") if isinstance(info, dict) else None
        details = None
        if symbols:
            # Some endpoints return multiple symbols even when filtering; ensure exact match
            for entry in symbols:
                if (entry.get("symbol") or "").upper() == key:
                    details = entry
                    break
        # Fallback: fetch full list and search
        if details is None:
            try:
                all_info = await asyncio.to_thread(self._futures.exchange_info)
                all_symbols = all_info.get("symbols") if isinstance(all_info, dict) else None
                if all_symbols:
                    for entry in all_symbols:
                        if (entry.get("symbol") or "").upper() == key:
                            details = entry
                            break
            except Exception as exc:  # noqa: BLE001
                logger.warning("Unable to fetch full futures exchange info for %s: %s", key, exc)
        if details is None:
            return None

        step = Decimal("0")
        min_qty = Decimal("0")
        filters = details.get("filters", [])

        # Prefer MARKET_LOT_SIZE for market orders if available
        market_lot = next((f for f in filters if f.get("filterType") == "MARKET_LOT_SIZE"), None)
        lot_size = next((f for f in filters if f.get("filterType") == "LOT_SIZE"), None)
        chosen = market_lot or lot_size
        if chosen:
            try:
                step = Decimal(str(chosen.get("stepSize", "0")))
                min_qty = Decimal(str(chosen.get("minQty", "0")))
            except (ArithmeticError, InvalidOperation):
                step = Decimal("0")
                min_qty = Decimal("0")

        # If step is still zero, infer from quantityPrecision
        if step <= 0:
            try:
                qty_prec = int(details.get("quantityPrecision", 0))
                if qty_prec > 0:
                    step = Decimal(1).scaleb(-qty_prec)  # 10^-qty_prec
            except Exception:  # noqa: BLE001
                step = Decimal("0")

        if step <= 0:
            return None
        self._futures_filters[key] = (step, min_qty)
        return self._futures_filters[key]

    async def _format_futures_quantity(self, symbol: str, quantity: Decimal) -> str:
        """Format futures quantity to comply with stepSize precision strictly.

        We use LOT_SIZE.stepSize to determine the maximum number of decimals allowed
        and round down to the nearest increment. This avoids -1111 precision errors.
        """
        filters = await self._resolve_futures_filters(symbol)
        if not filters:
            # Fallback to generic formatting
            return _format_float(float(quantity))

        step, _min_qty = filters
        try:
            if step > 0:
                # Ensure quantity is a multiple of step (already attempted upstream)
                quantised = (quantity / step).to_integral_value(rounding=ROUND_DOWN) * step
                # Derive allowed decimal places from step
                decimals = max(0, -step.as_tuple().exponent)
                if decimals <= 0:
                    return f"{quantised.quantize(Decimal('1'), rounding=ROUND_DOWN)}"
                fmt = quantised.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_DOWN)
                s = format(fmt, 'f')
                # Trim trailing zeros and dot
                return s.rstrip('0').rstrip('.')
        except (ArithmeticError, InvalidOperation):
            pass
        return _format_float(float(quantity))

    async def ensure_futures_settings(
        self,
        symbol: str,
        *,
        leverage: Optional[float] = None,
        margin_type: Optional[str] = None,
    ) -> None:
        if self._futures is None:
            raise RuntimeError("Futures client is not configured")

        upper_symbol = symbol.upper()
        if margin_type:
            desired = margin_type.upper()

            def _change_margin() -> None:
                try:
                    self._futures.change_margin_type(upper_symbol, marginType=desired)
                except Exception as exc:  # noqa: BLE001
                    message = getattr(exc, "message", str(exc))
                    if "No need to change margin type" not in message:
                        raise

            await asyncio.to_thread(_change_margin)

        if leverage is not None:
            await asyncio.to_thread(self._futures.change_leverage, upper_symbol, int(leverage))


def _infer_futures_base_url(spot_base_url: str) -> str:
    spot_base_url = spot_base_url.rstrip("/")
    if "testnet" in spot_base_url:
        return "https://testnet.binancefuture.com"
    return "https://fapi.binance.com"


def _format_float(value: float) -> str:
    return f"{value:.8f}".rstrip("0").rstrip(".")
