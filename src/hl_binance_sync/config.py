"""Configuration models and loader for the Hyperliquid to Binance copier."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import yaml


@dataclass
class CopyStrategyConfig:
    """Copy-trading strategy configuration for a single address."""

    mode: str = "mirror"  # mirror | ratio | fixed
    ratio: Optional[float] = None
    fixed_notional: Optional[float] = None
    reference_notional: Optional[float] = None


@dataclass
class HyperliquidAddressConfig:
    """Configuration describing a single Hyperliquid wallet to follow."""

    address: str
    poll_interval: float = 3.0
    enabled: bool = True
    copy: CopyStrategyConfig = field(default_factory=CopyStrategyConfig)
    follow_open_positions: bool = False


@dataclass
class BinanceCredentialConfig:
    """API key/secret pair with an optional custom base URL."""

    api_key: str
    api_secret: str
    base_url: Optional[str] = None


@dataclass
class ResolvedBinanceCredential:
    """Concrete credentials ready for client instantiation."""

    api_key: str
    api_secret: str
    base_url: str


@dataclass
class BinanceConfig:
    """Credentials and behaviour settings for the Binance client."""

    spot: BinanceCredentialConfig
    futures: Optional[BinanceCredentialConfig] = None
    recv_window: int = 5_000
    use_testnet: bool = False

    def resolved_spot(self) -> ResolvedBinanceCredential:
        base = self.spot.base_url or self._default_spot_base_url()
        return ResolvedBinanceCredential(
            api_key=self.spot.api_key,
            api_secret=self.spot.api_secret,
            base_url=base,
        )

    def resolved_futures(self) -> ResolvedBinanceCredential:
        default_base = "https://testnet.binancefuture.com" if self.use_testnet else "https://fapi.binance.com"
        if self.futures:
            base = self.futures.base_url or default_base
            return ResolvedBinanceCredential(
                api_key=self.futures.api_key,
                api_secret=self.futures.api_secret,
                base_url=base,
            )
        # Fall back to spot credentials when dedicated futures keys are absent.
        return ResolvedBinanceCredential(
            api_key=self.spot.api_key,
            api_secret=self.spot.api_secret,
            base_url=default_base,
        )

    def _default_spot_base_url(self) -> str:
        if self.use_testnet:
            return "https://testnet.binance.vision"
        return "https://api.binance.com"


@dataclass
class RiskConfig:
    """Risk management thresholds applied before copying an order."""

    max_notional: Optional[float] = None
    max_order_notional: Optional[float] = None
    allowed_symbols: Optional[List[str]] = None
    blocked_symbols: Optional[List[str]] = None


@dataclass
class DatabaseConfig:
    """MySQL connection settings."""

    host: str = "localhost"
    port: int = 3306
    user: str = "root"
    password: str = ""
    name: str = "hl_binance_sync"
    charset: str = "utf8mb4"


@dataclass
class SyncConfig:
    """Top level configuration for the synchronisation service."""

    hyperliquid_addresses: List[HyperliquidAddressConfig] = field(default_factory=list)
    binance: Optional[BinanceConfig] = None
    risk: RiskConfig = field(default_factory=RiskConfig)
    websocket: bool = True
    database: Optional[DatabaseConfig] = None


def _parse_address(item: Dict[str, object]) -> HyperliquidAddressConfig:
    copy_raw = item.get("copy") or {}
    mode = str(copy_raw.get("mode", item.get("copy_mode", "mirror"))).lower()
    ratio = copy_raw.get("ratio", item.get("copy_ratio"))
    fixed = copy_raw.get("fixed_notional", item.get("copy_fixed_notional"))
    reference = copy_raw.get("reference_notional")
    if reference is None:
        reference = copy_raw.get("base_notional", copy_raw.get("account_notional"))

    copy_cfg = CopyStrategyConfig(
        mode=mode,
        ratio=_to_optional_float(ratio),
        fixed_notional=_to_optional_float(fixed),
        reference_notional=_to_optional_float(reference),
    )

    follow_positions = bool(
        item.get(
            "follow_open_positions",
            item.get(
                "follow_existing_positions",
                item.get("backfill_existing_trades", False),
            ),
        )
    )

    return HyperliquidAddressConfig(
        address=str(item["address"]),
        poll_interval=float(item.get("poll_interval", 3.0)),
        enabled=bool(item.get("enabled", True)),
        copy=copy_cfg,
        follow_open_positions=follow_positions,
    )


def _resolve_env_var(value: str) -> str:
    """Resolve environment variable references in config values.
    
    Supports:
    - ${VAR_NAME} format
    - Plain string values (no change)
    """
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        env_name = value[2:-1]
        env_value = os.getenv(env_name)
        if env_value is None:
            raise ValueError(f"Environment variable {env_name} is not set")
        return env_value
    return value


def load_config(path: Path) -> SyncConfig:
    """Load configuration from a YAML file."""

    with Path(path).open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}

    addresses = [
        _parse_address(item)
        for item in raw.get("hyperliquid_addresses", [])
        if item.get("address")
    ]
    binance_cfg = None
    if "binance" in raw:
        b = raw["binance"] or {}

        def _parse_credentials(data: Dict[str, object]) -> BinanceCredentialConfig:
            return BinanceCredentialConfig(
                api_key=_resolve_env_var(str(data["api_key"])),
                api_secret=_resolve_env_var(str(data["api_secret"])),
                base_url=str(data.get("base_url")) if data.get("base_url") else None,
            )

        if "spot" in b:
            spot_cfg = _parse_credentials(b["spot"])
        elif "api_key" in b and "api_secret" in b:
            # Backward compatibility with legacy flat config.
            spot_cfg = _parse_credentials(b)
        else:
            raise ValueError("Binance configuration requires a 'spot' section with api_key and api_secret")

        futures_cfg = None
        futures_raw = b.get("futures")
        if futures_raw:
            futures_cfg = _parse_credentials(futures_raw)

        binance_cfg = BinanceConfig(
            spot=spot_cfg,
            futures=futures_cfg,
            recv_window=int(b.get("recv_window", 5_000)),
            use_testnet=bool(b.get("use_testnet", False)),
        )

    risk_raw = raw.get("risk", {})
    risk_cfg = RiskConfig(
        max_notional=(_to_optional_float(risk_raw.get("max_notional"))),
        max_order_notional=_to_optional_float(risk_raw.get("max_order_notional")),
        allowed_symbols=_to_optional_list(risk_raw.get("allowed_symbols")),
        blocked_symbols=_to_optional_list(risk_raw.get("blocked_symbols")),
    )

    database_cfg = None
    if "database" in raw:
        d = raw["database"] or {}
        database_cfg = DatabaseConfig(
            host=str(_resolve_env_var(str(d.get("host", "localhost")))),
            port=int(d.get("port", 3306)),
            user=str(_resolve_env_var(str(d.get("user", "root")))),
            password=str(_resolve_env_var(str(d.get("password", "")))),
            name=str(_resolve_env_var(str(d.get("name", "hl_binance_sync")))),
            charset=str(d.get("charset", "utf8mb4")),
        )

    return SyncConfig(
        hyperliquid_addresses=addresses,
        binance=binance_cfg,
        risk=risk_cfg,
        websocket=bool(raw.get("websocket", True)),
        database=database_cfg,
    )


def _to_optional_float(value: Optional[object]) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid float value: {value}")


def _to_optional_list(value: Optional[Iterable[object]]) -> Optional[List[str]]:
    if not value:
        return None
    return [str(item).upper() for item in value]
