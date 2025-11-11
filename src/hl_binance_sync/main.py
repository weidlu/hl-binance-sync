"""Entry point for running the synchronisation service."""
from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from .config import load_config
from .service import SyncService

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Hyperliquid -> Binance copy trading daemon")
    parser.add_argument("config", type=Path, help="Path to YAML configuration file")
    parser.add_argument("--symbol-map", type=Path, help="Optional YAML file with symbol overrides")
    parser.add_argument("--log-level", default="INFO", help="Python logging level")
    return parser.parse_args()


def load_symbol_overrides(path: Path | None) -> dict[str, str]:
    if not path:
        return {}
    import yaml

    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return {str(key).upper(): str(value).upper() for key, value in data.items()}


async def async_main(args: argparse.Namespace) -> None:
    logging.basicConfig(level=getattr(logging, args.log_level.upper()), format=LOG_FORMAT)
    config = load_config(args.config)
    symbol_map = load_symbol_overrides(args.symbol_map)
    service = SyncService(config, symbol_overrides=symbol_map)
    await service.start()
    try:
        while True:
            await asyncio.sleep(3600)
    except asyncio.CancelledError:  # pragma: no cover - normal shutdown path
        pass
    finally:
        await service.stop()


def main() -> None:
    args = parse_args()
    try:
        asyncio.run(async_main(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
