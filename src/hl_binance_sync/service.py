"""Orchestration logic for syncing Hyperliquid trades to Binance."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Dict, Iterable, Optional

from .binance_client import BinanceClient
from .config import HyperliquidAddressConfig, SyncConfig
from .hyperliquid_client import (
    HyperliquidClient,
    HyperliquidPosition,
    HyperliquidTrade,
    HyperliquidWebsocket,
    extract_portfolio_value,
)
from .mapping import SymbolMapper, build_order_payload
from .risk import RiskManager
from .storage import MySQLStorage

logger = logging.getLogger(__name__)


class SyncService:
    """Main service that manages monitoring and mirroring trades."""

    def __init__(self, config: SyncConfig, *, symbol_overrides: Optional[Dict[str, str]] = None) -> None:
        if not config.binance:
            raise ValueError("Binance configuration is required")
        self._config = config
        self._hl_client = HyperliquidClient()
        spot_creds = config.binance.resolved_spot()
        futures_creds = config.binance.resolved_futures()
        self._binance = BinanceClient(
            spot_api_key=spot_creds.api_key,
            spot_api_secret=spot_creds.api_secret,
            spot_base_url=spot_creds.base_url,
            recv_window=config.binance.recv_window,
            futures_api_key=futures_creds.api_key,
            futures_api_secret=futures_creds.api_secret,
            futures_base_url=futures_creds.base_url,
        )
        self._risk = RiskManager(
            max_notional=config.risk.max_notional,
            max_order_notional=config.risk.max_order_notional,
            allowed_symbols=config.risk.allowed_symbols,
            blocked_symbols=config.risk.blocked_symbols,
        )
        if not config.database:
            raise ValueError("Database configuration is required")
        self._storage = MySQLStorage(config.database)
        self._mapper = SymbolMapper(symbol_overrides)
        self._websocket: Optional[HyperliquidWebsocket] = None
        self._use_websocket = config.websocket
        if self._use_websocket:
            try:
                self._websocket = HyperliquidWebsocket()
            except RuntimeError as exc:
                logger.warning("Hyperliquid websocket unavailable, falling back to polling only: %s", exc)
                self._use_websocket = False
        self._tasks: list[asyncio.Task[None]] = []
        self._portfolio_cache: Dict[str, float] = {}

    async def start(self) -> None:
        enabled = list(self.enabled_addresses)
        logger.info("Starting sync service for %d addresses", len(enabled))
        for cfg in enabled:
            await self._bootstrap_address(cfg)
        if self._use_websocket and self._websocket is not None:
            self._tasks.append(asyncio.create_task(self._ws_worker(enabled)))
        for address in enabled:
            self._tasks.append(asyncio.create_task(self._poll_worker(address)))

    @property
    def enabled_addresses(self) -> Iterable[HyperliquidAddressConfig]:
        return [addr for addr in self._config.hyperliquid_addresses if addr.enabled]

    async def _poll_worker(self, address_cfg: HyperliquidAddressConfig) -> None:
        logger.info("Polling trades for %s (interval: %ds)", address_cfg.address, address_cfg.poll_interval)
        processed: set[str] = set()
        while True:
            try:
                poll_start = time.time()
                trades = await self._hl_client.fetch_trades(address_cfg.address)
                poll_end = time.time()
                if trades:
                    logger.debug(
                        "Poll found %d trades for %s (fetch took %.3fs)",
                        len(trades),
                        address_cfg.address,
                        poll_end - poll_start,
                    )
                for trade in trades:
                    if trade.tx_id in processed or self._storage.has_trade(trade.tx_id):
                        continue
                    trade.address = trade.address or address_cfg.address
                    await self._handle_trade(trade, address_cfg)
                    processed.add(trade.tx_id)
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed to fetch Hyperliquid trades: %s", exc)
                self._storage.log_event("ERROR", f"Polling error for {address_cfg.address}: {exc}")
            await asyncio.sleep(address_cfg.poll_interval)

    async def _ws_worker(self, addresses_cfg: Iterable[HyperliquidAddressConfig]) -> None:
        if self._websocket is None:
            logger.warning("Websocket worker started without client; exiting")
            return
        cfg_map: Dict[str, HyperliquidAddressConfig] = {}
        addresses: list[str] = []
        for cfg in addresses_cfg:
            if cfg.address:
                addresses.append(cfg.address)
                cfg_map[cfg.address.lower()] = cfg
        if not addresses:
            logger.info("Websocket worker has no addresses to follow; exiting")
            return
        logger.info("Subscribing to Hyperliquid websocket for %d addresses", len(addresses))
        trade_count = 0
        async for trade in self._websocket.subscribe_trades(addresses):
            ws_received_time = time.time()
            trade_time = trade.timestamp.timestamp() if trade.timestamp else ws_received_time
            latency = ws_received_time - trade_time
            trade_count += 1
            logger.debug(
                "WebSocket received trade %s (HL timestamp: %s, latency: %.3fs)",
                trade.tx_id,
                trade.timestamp.isoformat() if trade.timestamp else "unknown",
                latency,
            )
            if self._storage.has_trade(trade.tx_id):
                continue
            address = (trade.address or trade.raw.get("user") or "").lower()
            address_cfg = cfg_map.get(address)
            if not address_cfg:
                if len(cfg_map) == 1:
                    address_cfg = next(iter(cfg_map.values()))
                else:
                    logger.debug("Received trade for untracked address %s: %s", address, trade.tx_id)
                    continue
            trade.address = trade.address or address_cfg.address
            await self._handle_trade(trade, address_cfg)

    async def _handle_trade(self, trade: HyperliquidTrade, address_cfg: HyperliquidAddressConfig) -> None:
        received_time = time.time()
        trade_time = trade.timestamp.timestamp() if trade.timestamp else received_time
        latency_detection = received_time - trade_time
        if latency_detection > 1.0:  # 如果检测到超过1秒的延迟，记录警告
            logger.warning(
                "Trade %s has %.2fs delay from Hyperliquid timestamp to processing start",
                trade.tx_id,
                latency_detection,
            )
        logger.debug(
            "Processing trade %s (HL timestamp: %s, received at: %.3f)",
            trade.tx_id,
            trade.timestamp.isoformat() if trade.timestamp else "unknown",
            received_time,
        )
        effective_notional = await self._compute_effective_notional(trade, address_cfg)
        if effective_notional <= 0:
            logger.info("Trade skipped due to non-positive notional after scaling: %s", trade)
            self._storage.log_event("INFO", f"Trade skipped (scaled notional <= 0): {trade.tx_id}")
            self._storage.record_trade(trade, binance_order_id=None)
            return
        if not self._risk.validate(trade, effective_notional=effective_notional):
            self._storage.log_event("INFO", f"Trade skipped by risk manager: {trade.tx_id}")
            return
        response: Optional[Dict[str, object]] = None
        if trade.is_perp:
            symbol = self._mapper.to_binance_symbol(trade.symbol)
            if not symbol:
                logger.warning(
                    "Trade %s skipped: unable to map symbol %s for futures order",
                    trade.tx_id,
                    trade.symbol,
                )
                self._storage.log_event("WARNING", f"Symbol mapping failed for futures trade {trade.symbol}")
                return
            side = self._mapper.to_binance_side(trade.side)
            response = await self._submit_futures_order(
                trade=trade,
                symbol=symbol,
                side=side,
                effective_notional=effective_notional,
            )
            if response is None:
                return
        else:
            try:
                payload = build_order_payload(trade, self._mapper, target_notional=effective_notional)
            except ValueError as exc:
                logger.warning("Trade %s skipped: %s", trade.tx_id, exc)
                self._storage.log_event("WARNING", f"Trade mapping failed: {exc}")
                return
            try:
                submit_time = time.time()
                logger.debug("Submitting Binance order for trade %s at %.3f", trade.tx_id, submit_time)
                response = await self._binance.create_order(**payload)
                completed_time = time.time()
                processing_latency = completed_time - received_time
                logger.debug(
                    "Binance order completed for trade %s at %.3f (total processing: %.3fs)",
                    trade.tx_id,
                    completed_time,
                    processing_latency,
                )
            except Exception as exc:  # noqa: BLE001
                logger.exception("Failed to mirror trade %s: %s", trade.tx_id, exc)
                self._storage.log_event("ERROR", f"Order failed for {trade.tx_id}: {exc}")
                return

        order_id = str(response.get("orderId"))
        final_time = time.time()
        total_latency = final_time - trade_time if trade.timestamp else None
        logger.info(
            "Mirrored trade %s as Binance order %s%s",
            trade.tx_id,
            order_id,
            f" (total latency: {total_latency:.2f}s from HL timestamp)" if total_latency else "",
        )
        self._storage.record_trade(trade, binance_order_id=order_id)
        self._storage.log_event("INFO", f"Mirrored trade {trade.tx_id} -> order {order_id}")

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._binance.aclose()
        await self._hl_client.aclose()
        self._storage.close()

    async def _bootstrap_address(self, address_cfg: HyperliquidAddressConfig) -> None:
        try:
            trades = await self._hl_client.fetch_trades(address_cfg.address)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Failed to bootstrap trades for %s: %s", address_cfg.address, exc)
            self._storage.log_event("ERROR", f"Bootstrap fetch failed for {address_cfg.address}: {exc}")
            return

        if trades:
            trades.sort(key=lambda t: t.timestamp)
            skipped = 0
            for trade in trades:
                if self._storage.has_trade(trade.tx_id):
                    continue
                trade.address = trade.address or address_cfg.address
                self._storage.record_trade(trade, binance_order_id=None)
                skipped += 1
            if skipped:
                logger.info("Marked %d historical trades as processed for %s", skipped, address_cfg.address)
                self._storage.log_event(
                    "INFO",
                    f"Skip {skipped} historical trades for {address_cfg.address}; waiting for new activity.",
                )

        if address_cfg.follow_open_positions:
            await self._sync_open_positions(address_cfg)

    async def _compute_effective_notional(
        self,
        trade: HyperliquidTrade,
        address_cfg: HyperliquidAddressConfig,
    ) -> float:
        strategy = address_cfg.copy
        mode = (strategy.mode or "mirror").lower()
        if mode == "fixed":
            value = strategy.fixed_notional
            if value is None or value <= 0:
                logger.warning(
                    "Fixed copy mode configured but `fixed_notional` missing or non-positive for %s",
                    address_cfg.address,
                )
                return 0.0
            return float(value)
        if mode == "ratio":
            base_notional = strategy.reference_notional
            if base_notional is None or base_notional <= 0:
                logger.warning(
                    "Ratio copy mode requires a positive `reference_notional` for %s",
                    address_cfg.address,
                )
                return 0.0
            multiplier = strategy.ratio if strategy.ratio is not None else 1.0
            if multiplier <= 0:
                logger.warning(
                    "Ratio copy mode configured but `ratio` multiplier is non-positive for %s",
                    address_cfg.address,
                )
                return 0.0
            portfolio_value = await self._resolve_portfolio_value(trade, address_cfg.address)
            if portfolio_value is None or portfolio_value <= 0:
                logger.warning(
                    "Unable to determine Hyperliquid portfolio value for %s; skipping trade %s",
                    address_cfg.address,
                    trade.tx_id,
                )
                return 0.0
            trade_share = trade.size / portfolio_value if portfolio_value else 0.0
            if trade_share <= 0:
                logger.info(
                    "Trade share non-positive after evaluating Hyperliquid portfolio value: %s",
                    trade.tx_id,
                )
                return 0.0
            return max(float(base_notional) * trade_share * float(multiplier), 0.0)
        # mirror by default
        return max(trade.size, 0.0)

    async def _resolve_portfolio_value(self, trade: HyperliquidTrade, address: str) -> Optional[float]:
        address_key = (address or "").lower()
        inferred = extract_portfolio_value(trade.raw)
        if inferred is not None and inferred > 0:
            self._portfolio_cache[address_key] = float(inferred)
            return float(inferred)
        cached = self._portfolio_cache.get(address_key)
        if cached is not None and cached > 0:
            return cached
        fetched = await self._hl_client.fetch_portfolio_value(address)
        if fetched is not None and fetched > 0:
            self._portfolio_cache[address_key] = float(fetched)
            return float(fetched)
        return fetched

    async def _submit_futures_order(
        self,
        *,
        trade: HyperliquidTrade,
        symbol: str,
        side: str,
        effective_notional: float,
    ) -> Optional[Dict[str, object]]:
        if effective_notional <= 0:
            logger.info("Futures trade %s skipped due to non-positive notional", trade.tx_id)
            return None

        quantity: Optional[float] = None
        if trade.size and trade.size > 0 and trade.base_quantity is not None:
            scale = effective_notional / trade.size if trade.size else None
            if scale is not None:
                quantity = trade.base_quantity * scale
        if (quantity is None or quantity <= 0) and trade.price and trade.price > 0:
            quantity = effective_notional / trade.price

        if quantity is None or quantity <= 0:
            logger.warning("Unable to derive futures quantity for trade %s", trade.tx_id)
            self._storage.log_event("WARNING", f"Quantity derivation failed for {trade.tx_id}")
            return None

        quantity = max(quantity, 0.0)

        try:
            await self._binance.ensure_futures_settings(
                symbol,
                leverage=trade.leverage,
                margin_type=trade.margin_type,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to configure futures settings for %s: %s", symbol, exc)
            self._storage.log_event("ERROR", f"Futures settings failed for {trade.tx_id}: {exc}")
            return None

        try:
            return await self._binance.create_order(
                symbol=symbol,
                side=side,
                quantity=quantity,
                order_type="MARKET",
                is_futures=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("Failed to mirror futures trade %s: %s", trade.tx_id, exc)
            self._storage.log_event("ERROR", f"Futures order failed for {trade.tx_id}: {exc}")
            return None

    async def _sync_open_positions(self, address_cfg: HyperliquidAddressConfig) -> None:
        try:
            positions = await self._hl_client.fetch_positions(address_cfg.address)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch open positions for %s: %s", address_cfg.address, exc)
            self._storage.log_event("WARNING", f"Position sync failed for {address_cfg.address}: {exc}")
            return

        if not positions:
            logger.info("No open positions detected for %s during bootstrap", address_cfg.address)
            self._storage.log_event(
                "INFO",
                f"No open positions to follow for {address_cfg.address}",
            )
            return

        for idx, position in enumerate(positions):
            synthetic_trade = self._position_to_trade(position, address_cfg.address, idx)
            if self._storage.has_trade(synthetic_trade.tx_id):
                continue
            await self._handle_trade(synthetic_trade, address_cfg)

    @staticmethod
    def _position_to_trade(position: HyperliquidPosition, address: str, index: int) -> HyperliquidTrade:
        price = position.price or 0.0
        size = position.notional
        if price <= 0 and position.size:
            # If entry price missing, approximate using notional / size.
            if position.size > 0:
                price = size / position.size
        timestamp = datetime.utcnow()
        tx_id = f"position-{address}-{position.symbol}-{index}-{int(timestamp.timestamp())}"
        return HyperliquidTrade(
            tx_id=tx_id,
            symbol=position.symbol,
            side=position.side,
            size=size,
            price=price,
            leverage=position.leverage,
            timestamp=timestamp,
            raw=position.raw,
            address=address,
            base_quantity=position.base_quantity,
            margin_type=position.margin_type,
            is_perp=position.is_perp,
        )
