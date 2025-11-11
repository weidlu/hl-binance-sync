"""Minimal USDⓈ-M futures testnet order flow."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Any, Dict, Optional

sys.path.insert(0, str(Path(__file__).parent.parent))

from hl_binance_sync.binance_client import BinanceClient  # noqa: E402

logger = logging.getLogger(__name__)


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def _build_payload(args: argparse.Namespace) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "symbol": args.symbol,
        "side": args.side,
        "quantity": args.quantity,
        "order_type": args.type,
    }
    if args.price is not None:
        payload["price"] = args.price
    if args.leverage is not None:
        payload["leverage"] = args.leverage
    if args.reduce_only:
        payload["reduce_only"] = True
    return payload


async def _query_order(client: BinanceClient, symbol: str, order_id: Optional[int]) -> None:
    futures = getattr(client, "_futures", None)
    if futures is None or order_id is None:
        return
    # Prefer query_order; fall back to get_orders if not available
    query = getattr(futures, "query_order", None)
    if callable(query):
        result = await asyncio.to_thread(
            query,
            symbol=symbol.upper(),
            orderId=int(order_id),
        )
    else:
        result = await asyncio.to_thread(
            futures.get_orders,
            symbol=symbol.upper(),
            orderId=int(order_id),
        )
    logger.info("Queried order %s -> %s", order_id, result)


async def _cancel_order(client: BinanceClient, symbol: str, order_id: Optional[int]) -> None:
    futures = getattr(client, "_futures", None)
    if futures is None or order_id is None:
        return
    # cancel_order is available in UMFutures; keep signature consistent
    result = await asyncio.to_thread(
        futures.cancel_order,
        symbol=symbol.upper(),
        orderId=int(order_id),
    )
    logger.info("Cancelled order %s -> %s", order_id, result)


async def async_main(args: argparse.Namespace) -> None:
    _setup_logging(args.log_level)

    base_url = "https://testnet.binance.vision" if args.testnet else "https://api.binance.com"
    futures_url = "https://testnet.binancefuture.com" if args.testnet else None

    client = BinanceClient(
        api_key=args.api_key,
        api_secret=args.api_secret,
        base_url=base_url,
        futures_base_url=futures_url,
        recv_window=args.recv_window,
    )

    payload = _build_payload(args)
    logger.info("Placing order payload=%s", payload)
    response = await client.create_order(**payload)
    logger.info("Order response: %s", response)

    order_id = response.get("orderId")

    if args.query:
        await _query_order(client, args.symbol, order_id)
    if args.cancel:
        await _cancel_order(client, args.symbol, order_id)

    await client.aclose()


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Place a single Binance USDⓈ-M futures testnet order.")
    parser.add_argument("--api-key", required=True, help="Binance API key (testnet when --testnet is set).")
    parser.add_argument("--api-secret", required=True, help="Binance API secret.")
    parser.add_argument("--symbol", default="BTCUSDT", help="Trading symbol, e.g. BTCUSDT.")
    parser.add_argument("--side", default="BUY", help="BUY or SELL.")
    parser.add_argument("--quantity", type=float, default=0.001, help="Order quantity in contract units.")
    parser.add_argument("--type", default="MARKET", dest="type", help="Order type (MARKET, LIMIT, etc.).")
    parser.add_argument("--price", type=float, default=None, help="Price for LIMIT orders.")
    parser.add_argument("--leverage", type=int, default=20, help="Leverage to apply before sending the order.")
    parser.add_argument("--reduce-only", action="store_true", help="Submit order with reduceOnly flag.")
    parser.add_argument("--recv-window", type=int, default=5_000, help="Binance recvWindow in ms.")
    parser.add_argument("--query", action="store_true", help="Query the order after placement.")
    parser.add_argument("--cancel", action="store_true", help="Cancel the order after placement.")
    parser.add_argument("--testnet", dest="testnet", action="store_true", default=True, help="Use Binance futures testnet endpoints.")
    parser.add_argument("--mainnet", dest="testnet", action="store_false", help="Use Binance futures production endpoints.")
    parser.add_argument("--log-level", default="INFO", help="Python logging level.")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    try:
        asyncio.run(async_main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
