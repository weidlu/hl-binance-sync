# Getting Started

This guide captures the minimal steps to bring the copy-trading daemon online in a test environment and explains the moving pieces referenced across the repo’s legacy notes.

## 1. Prepare The Environment
- Create a virtualenv (or use `uv`) and install dependencies: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`.
- Copy the example config: `cp config.example.yaml config.yaml`.
- For the bundled test flow copy `config.test.yaml`, which expects Binance Testnet credentials to come from environment variables.

## 2. Binance Testnet Credentials
1. **现货 / 杠杆（Spot & Margin）**：访问 <https://testnet.binance.vision/>，登录后在 *API Key* 页面生成一对密钥，勾选 *Enable Reading* 和 *Enable Spot & Margin Trading*。
2. **永续合约（USDⓈ-M Futures）**：访问 <https://testnet.binancefuture.com/>，进入 *API Management* 创建 Futures 专用密钥，勾选 *Enable Futures*
3. 将密钥写入环境变量或 `setup_env.sh`：
   ```bash
   # Spot & margin testnet keys
   export BINANCE_TESTNET_SPOT_API_KEY="<spot-testnet-key>"
   export BINANCE_TESTNET_SPOT_API_SECRET="<spot-testnet-secret>"

   # USDⓈ-M futures testnet keys (optional, required for perpetual testing)
   export BINANCE_TESTNET_FUTURES_API_KEY="<futures-testnet-key>"
   export BINANCE_TESTNET_FUTURES_API_SECRET="<futures-testnet-secret>"
   ```
4. 快速确认：
   ```bash
   echo $BINANCE_TESTNET_SPOT_API_KEY
   curl -s https://testnet.binance.vision/api/v3/ping
   curl -s https://testnet.binancefuture.com/fapi/v1/ping
   ```

## 2b. Mainnet Credentials (参考)
- 主网 API 管理统一在 <https://www.binance.com/>。创建一组 API Key 后，可在权限里同时勾选 *Enable Spot & Margin Trading* 与 *Enable Futures*（或分开创建多组密钥以隔离权限）。
- 主网与测试网密钥完全独立，请勿混用；生产环境务必开启 IP 白名单。

## 2c. Copy Strategy Options
- `copy.mode`：`mirror`（默认，按原始名义金额）、`ratio`（按比例）或 `fixed`（固定金额）。
- `copy.ratio`：`ratio` 模式下必填，`0.1` 表示同步 10% 的名义金额。
- `copy.fixed_notional`：`fixed` 模式下必填，指定每笔订单的 USDC 金额。
- `follow_open_positions`：`true` 时启动会读取 Hyperliquid 当前未平仓仓位并尝试追平；`false` 时忽略历史仓位，等待下一笔新成交。

## 2d. Prepare MySQL Access
- Ensure a MySQL instance is reachable from the host running the daemon.
- Create a dedicated schema (the storage code will create it automatically if the credentials have `CREATE DATABASE` permission).
- Create a user with `SELECT`, `INSERT`, `UPDATE`, and `CREATE` privileges on that schema.
- Update the `database` section in the config to reflect the chosen host/port/user/password/name values (environment variable placeholders like `${MYSQL_PASSWORD}` are supported).

## 3. Configuration Checklist
- `config.yaml` (or `config.test.yaml`) drives the service; run `./verify_config.sh config.test.yaml` to confirm required fields.
- Important sections:
- `hyperliquid_addresses`: address list plus poll intervals.
- `binance`: `spot`/`futures` credentials and `use_testnet` flag (true switches to Binance testnet endpoints). Remove the `futures` block if you are not placing perpetual orders.
- `risk`: caps for total notional, per-order limits, and optional allow/deny lists.
- `database`: MySQL connection settings (`host`, `port`, `user`, `password`, `name`, `charset`).
- `websocket`: defaults to `true` to stream fills in real time while the pollers provide a fallback; set to `false` to disable websockets entirely.
- Optional: pass a symbol map via `--symbol-map custom_symbols.yaml` when starting the service.

## 4. One-Command Integration Smoke Test
```bash
./run_integration_test.sh
```
The script sources `setup_env.sh`, validates the config, and launches the sync service in DEBUG mode using `config.test.yaml`.

During the run you should see log lines similar to:
```
INFO [hl_binance_sync.service] Starting sync service for 1 addresses
INFO [hl_binance_sync.poller] Polling trades for 0x...
```

## 5. Manual Start (if you prefer explicit steps)
```bash
source setup_env.sh         # or export the env vars by hand
python -m hl_binance_sync.main config.test.yaml --log-level DEBUG
```

Useful follow-up commands while the service is running (adjust credentials as needed):
```bash
mysql -h localhost -P 3306 -u hl_sync -p -D hl_sync \
  -e "SELECT * FROM trades ORDER BY timestamp DESC LIMIT 5;"
mysql -h localhost -P 3306 -u hl_sync -p -D hl_sync \
  -e "SELECT * FROM events ORDER BY id DESC LIMIT 10;"
```

## 6. Next Steps
- Adjust `config.yaml` for production keys once confidence is built (remember to flip `use_testnet`).
- Tailor `risk` thresholds or extend the risk manager for custom controls.
- Review the testing guide (`docs/testing.md`) for unit tests, demo scripts, and coverage tips before deploying changes.
- Check `docs/troubleshooting.md` when Binance returns auth or permission errors.
