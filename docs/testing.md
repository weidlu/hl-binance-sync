# Testing Reference

This note consolidates all test-related snippets into one place: unit tests, integration runs, and the standalone demo scripts for Binance/Hyperliquid.

## 1. Unit Test Suite
```bash
# run everything
pytest

# run a focused module
pytest tests/test_storage.py -v
pytest tests/test_config.py -v

# enable asyncio-friendly output
pytest -v -s
```
Suggested loop while developing:
1. Activate the virtualenv (`source .venv/bin/activate`) or use `uv run`.
2. Re-run the targeted test until the change stabilises.

## 2. Coverage (optional)
```bash
pip install pytest-cov
pytest --cov=src --cov-report=html
open htmlcov/index.html   # macOS
```
Remove the `htmlcov` directory once you finish inspecting the report.

## 3. Integration Test Against Binance Testnet
Prerequisites:
- `BINANCE_TESTNET_SPOT_API_KEY` / `BINANCE_TESTNET_SPOT_API_SECRET` exported (see `docs/getting-started.md`).
- If you want to exercise perpetual orders, also export `BINANCE_TESTNET_FUTURES_API_KEY` / `BINANCE_TESTNET_FUTURES_API_SECRET`.
- `config.test.yaml` present or another config pointing at the testnet.

Run the service in DEBUG mode and inspect side effects:
```bash
python -m hl_binance_sync.main config.test.yaml --log-level DEBUG
```
Watch the logs for order submission messages and inspect the MySQL tables afterward:
```bash
mysql -h localhost -P 3306 -u hl_sync -p -D hl_sync \
  -e "SELECT COUNT(*) FROM trades;"
mysql -h localhost -P 3306 -u hl_sync -p -D hl_sync \
  -e "SELECT * FROM events ORDER BY id DESC LIMIT 10;"
```
Stop the run with `Ctrl+C`.

## 4. Demo Smoke Tests
These quick scripts validate that the upstream APIs accept your credentials and network path without spinning up the full daemon.

### Binance client
```bash
uv run python src/demo/test_binance.py           # uses env vars
uv run python src/demo/test_binance.py --help
uv run python src/demo/test_binance.py --test-order   # creates a MARKET order on testnet
```
Expected log snippets include `✅ 客户端创建成功` and a balance summary. Failures with code `-2015` usually mean permission issues (see troubleshooting doc).

### Hyperliquid client
```bash
uv sync                                       # if dependencies are missing
uv run python src/demo/test_hyperliquid.py --address 0xYourAddress
uv run python src/demo/test_hyperliquid.py    # prompts for confirmation
```
Success output shows the number of retrieved fills and prints a few recent trades.

## 5. Debugging Tips
- Increase verbosity with `--log-level DEBUG` when running `hl_binance_sync.main`.
- Re-run `./verify_config.sh <config>` whenever configuration changes fail silently.
- If MySQL reports locking or deadlock errors, ensure only one instance of the service is mirroring trades or adjust transaction isolation accordingly.
- For flaky HTTP interactions, run the demo scripts with `--log-level DEBUG` or temporarily patch them to print raw responses.

## Appendix: Hyperliquid Monitoring Sketch
For deeper experiments (alerting, persistence, dashboards), follow this outline:
- Define the wallet scope and whether you care about spot fills, perps fills, or order-state events.
- Choose between REST polling (`/info/trades`) or the websocket feed depending on latency requirements.
- Deduplicate and persist events (MySQL is now the default store; the original SQLite prototype can still inform lightweight experiments).
- Trigger notifications when notional size, leverage, or symbol filters trips your thresholds.
- Package the script in Docker/systemd once the workflow is stable.

Use `src/demo/test_hyperliquid.py` as the minimal building block and extend it with the ideas above when productionising a monitor.
