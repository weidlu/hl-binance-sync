"""Hyperliquid monitoring utilities backed by the official Python SDK."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import AsyncIterator, Dict, Iterable, List, Optional, Sequence

logger = logging.getLogger(__name__)


try:  # pragma: no cover - depends on optional external dependency
    from hyperliquid.info import Info  # type: ignore
    from hyperliquid.utils import constants as hl_constants  # type: ignore

    _DEFAULT_INFO_URL = getattr(hl_constants, "MAINNET_API_URL", "https://api.hyperliquid.xyz")
    _DEFAULT_WS_URL = getattr(hl_constants, "MAINNET_WS_URL", "wss://api.hyperliquid.xyz/ws")
except Exception:  # pragma: no cover - handled via runtime error
    Info = None  # type: ignore
    _DEFAULT_INFO_URL = "https://api.hyperliquid.xyz"
    _DEFAULT_WS_URL = "wss://api.hyperliquid.xyz/ws"


try:  # pragma: no cover - depends on optional external dependency
    # Try new SDK version (0.20.0+) with WebsocketManager
    from hyperliquid.websocket_manager import WebsocketManager as _WsClient  # type: ignore[attr-defined]
except Exception:  # pragma: no cover - fall back to older naming
    try:
        # Try old SDK version with ws_client
        from hyperliquid.ws_client import WsClient as _WsClient  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover - fall back to alternate naming
        try:
            from hyperliquid.ws_client import WSClient as _WsClient  # type: ignore[attr-defined]
        except Exception:  # pragma: no cover - handled via runtime error
            _WsClient = None  # type: ignore


@dataclass
class HyperliquidTrade:
    """Normalized trade payload returned by the Hyperliquid SDK."""

    tx_id: str
    symbol: str
    side: str
    size: float
    price: float
    leverage: Optional[float]
    timestamp: datetime
    raw: Dict[str, object]
    address: Optional[str] = None
    base_quantity: Optional[float] = None
    margin_type: Optional[str] = None
    is_perp: bool = False


@dataclass
class HyperliquidPosition:
    """Snapshot of an open Hyperliquid position."""

    symbol: str
    side: str
    notional: float
    size: Optional[float]
    price: Optional[float]
    leverage: Optional[float]
    raw: Dict[str, object]
    base_quantity: Optional[float] = None
    margin_type: Optional[str] = None
    is_perp: bool = False


class HyperliquidClient:
    """Thin async wrapper around the official: class:`hyperliquid.info.Info` client."""

    def __init__(
        self,
        *,
        base_url: Optional[str] = None,
        info_client: Optional[object] = None,
    ) -> None:
        if info_client is not None:
            self._info = info_client
        else:
            if Info is None:  # pragma: no cover - depends on SDK availability
                raise RuntimeError(
                    "hyperliquid-python-sdk is required. Install it with `pip install hyperliquid-python-sdk`."
                )
            endpoint = base_url or _DEFAULT_INFO_URL
            try:
                self._info = Info(endpoint, skip_ws=True)  # type: ignore[call-arg]
            except TypeError:  # pragma: no cover - defensive for older SDK revisions
                self._info = Info(endpoint)  # type: ignore[call-arg]

    async def fetch_trades(self, address: str) -> List[HyperliquidTrade]:
        """Fetch recent fills for the provided wallet address."""

        def _call() -> List[Dict[str, object]]:
            method = _resolve_user_fills(self._info)
            raw = method(address)
            return _normalise_fills(raw)

        fills = await asyncio.to_thread(_call)
        return [_parse_trade(item, address=address) for item in fills]

    async def fetch_portfolio_value(self, address: str) -> Optional[float]:
        """Return the portfolio/account value for a wallet if exposed by the SDK."""

        def _call() -> Optional[float]:
            try:
                method = _resolve_user_state(self._info)
            except AttributeError as exc:  # pragma: no cover - depends on SDK features
                logger.debug("Hyperliquid Info client lacks user_state method: %s", exc)
                return None
            raw = method(address)
            return extract_portfolio_value(raw)

        try:
            return await asyncio.to_thread(_call)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch Hyperliquid portfolio value for %s: %s", address, exc)
            return None

    async def fetch_positions(self, address: str) -> List[HyperliquidPosition]:
        """Return current open positions if the SDK exposes them."""

        def _call() -> List[HyperliquidPosition]:
            try:
                method = _resolve_user_state(self._info)
            except AttributeError as exc:  # pragma: no cover - depends on SDK features
                logger.debug("Hyperliquid Info client lacks user_state method: %s", exc)
                return []
            raw = method(address)
            return extract_positions(raw)

        try:
            return await asyncio.to_thread(_call)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch Hyperliquid positions for %s: %s", address, exc)
            return []

    async def aclose(self) -> None:
        """Close underlying transport if the SDK exposes one."""

        closer = getattr(self._info, "close", None)
        if callable(closer):  # pragma: no cover - depends on SDK implementation
            await asyncio.to_thread(closer)


class HyperliquidWebsocket:
    """Adapter streaming fills through the official websocket client."""

    def __init__(
        self,
        *,
        url: Optional[str] = None,
        websocket_client: Optional[object] = None,
        reconnect_delay: float = 5.0,
    ) -> None:
        if websocket_client is not None:
            self._ws = websocket_client
        else:
            if _WsClient is None:  # pragma: no cover - depends on SDK availability
                raise RuntimeError(
                    "hyperliquid-python-sdk websocket support is required. Install it with `pip install hyperliquid-python-sdk`."
                )
            target = url or _DEFAULT_WS_URL
            # WebsocketManager requires base_url as first positional arg
            # Old WsClient might have different signature, handle both
            try:
                self._ws = _WsClient(target)  # type: ignore[call-arg]
            except TypeError:
                # Try with base_url keyword if positional fails
                self._ws = _WsClient(base_url=target)  # type: ignore[call-arg]
        self._reconnect_delay = reconnect_delay

    async def subscribe_trades(self, addresses: Iterable[str]) -> AsyncIterator[HyperliquidTrade]:
        addresses = [addr for addr in addresses if addr]
        if not addresses:
            return

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Dict[str, object]] = asyncio.Queue()

        def _handler(message: Dict[str, object]) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, message)

        while True:
            try:
                await asyncio.to_thread(_subscribe_ws, self._ws, addresses, _handler)
                while True:
                    payload = await queue.get()
                    trade = _parse_ws_trade(payload)
                    if trade:
                        yield trade
            except Exception as exc:  # noqa: BLE001 - reconnection loop
                logger.exception("Hyperliquid websocket error: %s", exc)
                await asyncio.sleep(self._reconnect_delay)


def _resolve_user_fills(info_client: object):
    candidates = ("user_fills", "userFills", "user_fills_perp", "user_fills_spot")
    for name in candidates:
        method = getattr(info_client, name, None)
        if callable(method):
            return method
    # Some SDK revisions expose a generic POST helper
    post = getattr(info_client, "post", None)
    if callable(post):
        return lambda address: post({"type": "userFills", "user": address})
    raise AttributeError("Info client does not expose a user fills method")


def _resolve_user_state(info_client: object):
    candidates = (
        "user_state",
        "userState",
        "user_state_perp",
        "userStatePerp",
        "user_state_spot",
    )
    for name in candidates:
        method = getattr(info_client, name, None)
        if callable(method):
            return method
    post = getattr(info_client, "post", None)
    if callable(post):
        return lambda address: post({"type": "userState", "user": address})
    raise AttributeError("Info client does not expose a user state method")


def _normalise_fills(raw: object) -> List[Dict[str, object]]:
    if isinstance(raw, list):
        return [dict(item) for item in raw]
    if isinstance(raw, dict):
        for key in ("fills", "data", "result", "userFills", "perps", "spot", "recentFills"):
            value = raw.get(key)
            if isinstance(value, list):
                return [dict(item) for item in value]
        # Occasionally the SDK returns {"fills": {"fills": [...]}}
        fills = raw.get("fills")
        if isinstance(fills, dict):
            nested = fills.get("fills")
            if isinstance(nested, list):
                return [dict(item) for item in nested]
    return []


def extract_portfolio_value(payload: object) -> Optional[float]:
    def _coerce(value: object) -> Optional[float]:
        try:
            return float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None

    if isinstance(payload, (int, float)):
        return float(payload)
    if isinstance(payload, str):
        return _coerce(payload)
    if isinstance(payload, dict):
        direct_keys = (
            "accountValue",
            "portfolioValue",
            "marginBalance",
            "totalWalletValue",
            "totalUsdcValue",
            "equity",
        )
        for key in direct_keys:
            if key in payload:
                coerced = _coerce(payload[key])
                if coerced is not None:
                    return coerced
        nested_keys = (
            "marginSummary",
            "crossMarginSummary",
            "summary",
            "userState",
            "state",
            "result",
            "data",
            "balances",
        )
        for key in nested_keys:
            nested = payload.get(key)
            if nested is payload:
                continue
            value = extract_portfolio_value(nested)
            if value is not None:
                return value
    if isinstance(payload, list):
        for item in payload:
            value = extract_portfolio_value(item)
            if value is not None:
                return value
    return None


def extract_positions(payload: object) -> List[HyperliquidPosition]:
    results: List[HyperliquidPosition] = []

    def _coerce_float(value: object) -> Optional[float]:
        try:
            return float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None

    def _normalise_side(side_raw: object, sign_hint: float) -> str:
        if isinstance(side_raw, str) and side_raw:
            lowered = side_raw.lower()
            if lowered in {"buy", "long", "b"}:
                return "BUY"
            if lowered in {"sell", "short", "s"}:
                return "SELL"
            return side_raw.upper()
        return "SELL" if sign_hint < 0 else "BUY"

    def _maybe_add(item: object) -> None:
        if not isinstance(item, dict):
            return
        raw = dict(item)
        nested = raw.get("position") or raw.get("pos")
        if isinstance(nested, dict):
            merged = dict(nested)
            merged.update({k: v for k, v in raw.items() if k not in {"position", "pos"}})
            raw = merged

        symbol = raw.get("coin") or raw.get("asset") or raw.get("symbol") or raw.get("pair") or raw.get("perp")
        if not symbol:
            return
        symbol = str(symbol)

        size = _coerce_float(
            raw.get("positionSize")
            or raw.get("size")
            or raw.get("sz")
            or raw.get("base")
            or raw.get("baseSize")
        )
        notional = _coerce_float(
            raw.get("positionValue")
            or raw.get("notional")
            or raw.get("usdValue")
            or raw.get("usd")
            or raw.get("usdPos")
            or raw.get("positionNotional")
        )
        price = _coerce_float(raw.get("entryPx") or raw.get("avgEntryPrice") or raw.get("price"))
        leverage = None
        margin_type = None
        leverage_raw = raw.get("leverage")
        if isinstance(leverage_raw, dict):
            margin_type = str(leverage_raw.get("type") or "").lower() or None
            leverage = _coerce_float(leverage_raw.get("value"))
        else:
            leverage = _coerce_float(leverage_raw)
        if notional is None and size is not None and price is not None:
            notional = size * price
        if notional is None:
            return
        sign_source = notional if notional != 0 else (size or 0.0)
        side = _normalise_side(raw.get("side") or raw.get("dir") or raw.get("positionSide"), sign_source)

        magnitude = abs(notional)
        if magnitude <= 0:
            return

        results.append(
            HyperliquidPosition(
                symbol=symbol,
                side=side,
                notional=magnitude,
                size=abs(size) if size is not None else None,
                price=abs(price) if price is not None else None,
                leverage=leverage,
                raw=raw,
                base_quantity=abs(size) if size is not None else None,
                margin_type=margin_type,
                is_perp=margin_type is not None or leverage is not None,
            )
        )

    if isinstance(payload, dict):
        _maybe_add(payload)
        for key in (
            "positions",
            "perpPositions",
            "openPositions",
            "assetPositions",
            "userPositions",
            "data",
            "result",
            "state",
        ):
            value = payload.get(key)
            if isinstance(value, list):
                for item in value:
                    _maybe_add(item)
            elif isinstance(value, dict):
                _maybe_add(value)
        for value in payload.values():
            if isinstance(value, (dict, list)):
                results.extend(extract_positions(value))
    elif isinstance(payload, list):
        for item in payload:
            _maybe_add(item)
            if isinstance(item, (dict, list)):
                results.extend(extract_positions(item))

    unique: Dict[str, HyperliquidPosition] = {}
    for position in results:
        key = f"{position.symbol}-{position.side}"
        if key not in unique:
            unique[key] = position
    return list(unique.values())


def _parse_ws_trade(message: Dict[str, object]) -> Optional[HyperliquidTrade]:
    data = message.get("data") or message.get("fill") or message
    if isinstance(data, dict):
        fills = data.get("fills")
        if isinstance(fills, dict):
            data = fills
        address = (
            data.get("user")
            or message.get("user")
            or message.get("address")
            or message.get("wallet")
        )
        return _parse_trade(dict(data), address=address)
    return None


def _parse_trade(item: Dict[str, object], *, address: Optional[str] = None) -> HyperliquidTrade:
    asset = item.get("coin") or item.get("asset", "UNKNOWN")
    side_raw = item.get("side") or item.get("dir") or item.get("fillside")

    price = float(item.get("price", item.get("px", 0)) or 0)

    notional = item.get("usdValue")
    if notional is None:
        notional = item.get("usd") or item.get("notional")
    if notional is None:
        size_value = float(item.get("size", item.get("sz", 0)) or 0)
        if size_value and price:
            notional = size_value * price
        else:
            notional = 0.0
    size = float(notional or 0.0)

    side_lower = str(side_raw or "").lower()
    if side_lower in {"b", "buy", "bid", "long"}:
        side = "BUY"
    elif side_lower in {"a", "ask", "sell", "short"}:
        side = "SELL"
    else:
        side = str(side_raw or "").upper()

    leverage = None
    margin_type = None
    leverage_raw = item.get("leverage")
    if leverage_raw is not None:
        if isinstance(leverage_raw, dict):
            margin_type = str(leverage_raw.get("type") or "").lower() or None
            try:
                leverage = float(leverage_raw.get("value")) if leverage_raw.get("value") is not None else None
            except (TypeError, ValueError):
                leverage = None
        else:
            try:
                leverage = float(leverage_raw)  # type: ignore[arg-type]
            except (TypeError, ValueError):
                leverage = None

    base_quantity = item.get("szi") or item.get("baseSize") or item.get("base") or item.get("sizeBase")
    if base_quantity is not None:
        try:
            base_quantity = abs(float(base_quantity))
        except (TypeError, ValueError):
            base_quantity = None

    ts_raw = item.get("time") or item.get("timestamp") or item.get("ts")
    timestamp = _coerce_timestamp(ts_raw)

    tx_id = str(
        item.get("oid")
        or item.get("txHash")
        or item.get("txid")
        or item.get("id")
        or f"{asset}-{timestamp.timestamp()}"
    )

    trade_address = address or item.get("user") or item.get("address")

    return HyperliquidTrade(
        tx_id=tx_id,
        symbol=str(asset),
        side=side,
        size=size,
        price=price,
        leverage=leverage,
        timestamp=timestamp,
        address=str(trade_address) if trade_address else None,
        raw=item,
        base_quantity=base_quantity,
        margin_type=margin_type,
        is_perp=margin_type is not None or leverage is not None,
    )


def _subscribe_ws(ws_client: object, addresses: Sequence[str], handler) -> None:
    subscribe = getattr(ws_client, "subscribe", None)
    if not callable(subscribe):
        raise RuntimeError("Hyperliquid websocket client missing `subscribe` method")

    channels = []
    for address in addresses:
        channels.append({"type": "account_trades", "user": address})
        channels.append({"type": "spot_account_trades", "user": address})

    subscribe(channels, handler)


def _coerce_timestamp(raw: object) -> datetime:
    if isinstance(raw, (int, float)):
        value = float(raw)
        if value > 1e12:
            value /= 1000
        try:
            return datetime.utcfromtimestamp(value)
        except (OverflowError, OSError, ValueError):  # pragma: no cover - invalid data
            pass
    return datetime.utcnow()
