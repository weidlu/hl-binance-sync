# Repository Guidelines

## Project Structure & Module Organization
Core sync logic lives in `src/hl_binance_sync`, with client wrappers (`binance_client.py`, `hyperliquid_client.py`), orchestration (`service.py`), storage, config helpers, and risk gates. The daemon boots via `src/hl_binance_sync/main.py`. Demo smoke scripts under `src/demo` exercise Binance and Hyperliquid without the full service. Unit tests in `tests/` mirror the module layout, and onboarding references stay in `docs/`. Root helpers include example configs plus `setup_env.sh`, `verify_config.sh`, and `run_integration_test.sh`.

## Build, Test, and Development Commands
- Install dependencies: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt` (or `uv sync`).
- Launch locally: `python -m hl_binance_sync.main config.yaml --log-level INFO`; append `--symbol-map custom.yaml` to override pairs.
- Validate config schema quickly with `./verify_config.sh config.test.yaml`.
- Run the integrated test loop via `./run_integration_test.sh`; it loads env vars, validates configs, and starts the service against Binance testnet keys.

## Coding Style & Naming Conventions
Target Python ≥3.9 with four-space indents and snake_case modules under `src`. Apply type hints on public surfaces and rely on module-level loggers (`logging.getLogger(__name__)`). Prefer clear, single-responsibility functions; keep mapping constants and risk thresholds near their consumers (`mapping.py`, `risk.py`). YAML configs stick to lower-case underscore keys (`hyperliquid_addresses`, `use_testnet`); align new sections with the indentation and commenting style in `config.example.yaml`.

## Testing Guidelines
Run unit tests with `pytest`; discovery already scopes to `tests/test_*.py` and `test_*` functions. Use `pytest -v tests/test_storage.py` for focused work and `pytest --cov=src --cov-report=html` when coverage is required—remember to clean up `htmlcov/`. For credential checks, call `uv run python src/demo/test_binance.py --test-order` or `uv run python src/demo/test_hyperliquid.py --address 0x...`. Integration verification relies on `config.test.yaml` plus DEBUG logging so mirrored orders can be audited.

## Commit & Pull Request Guidelines
Match the conventional-commit tone seen in history (`feat:`, `refactor:`, imperative subject; bilingual phrasing is fine when concise). Keep each commit focused, update docs or sample configs alongside behavioral changes, and mention migrations when schemas shift. Pull requests should summarize scope, cite config or env updates, list verification steps (`pytest`, demo scripts, integration run), and attach logs or screenshots that confirm downstream effects.

## Security & Configuration Tips
Do not commit live Binance or Hyperliquid keys—load them via `setup_env.sh` or your secrets manager. Start from `config.example.yaml`, copy to `config.yaml` or `config.test.yaml`, and insert secrets through environment interpolation (`${MYSQL_PASSWORD}`). Run `./verify_config.sh` after every significant config edit. Grant MySQL accounts only the schema they need, and disable websocket ingestion in configs if your deployment environment blocks long-lived sockets.
