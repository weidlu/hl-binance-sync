# Troubleshooting

Consolidated fixes for common Binance-facing issues encountered by this project.

## 1. `(401, -2015, 'Invalid API-key, IP, or permissions for action.')`
Typical causes and fixes:
- **Missing permissions**: in Binance Testnet API Management enable both *Enable Reading* and *Enable Trading*.
- **IP whitelist**: turn off “Restrict access to trusted IPs only” while testing.
- **Wrong environment**: use testnet keys when `use_testnet: true` and mainnet keys otherwise.
- **Testnet mismatch**: Futures API 请求必须使用 <https://testnet.binancefuture.com/> 申请的密钥；Spot 请求必须使用 <https://testnet.binance.vision/> 的密钥。
- **Copy errors**: re-paste the key/secret and ensure there are no trailing spaces.

Validation steps:
```bash
# quick format check
python - <<'PY'
import os
spot_k = os.getenv('BINANCE_TESTNET_SPOT_API_KEY')
spot_s = os.getenv('BINANCE_TESTNET_SPOT_API_SECRET')
fut_k = os.getenv('BINANCE_TESTNET_FUTURES_API_KEY')
fut_s = os.getenv('BINANCE_TESTNET_FUTURES_API_SECRET')
print('Spot key len:', len(spot_k) if spot_k else 'unset')
print('Spot secret len:', len(spot_s) if spot_s else 'unset')
print('Futures key len:', len(fut_k) if fut_k else 'unset')
print('Futures secret len:', len(fut_s) if fut_s else 'unset')
PY

# connectivity
curl -s https://testnet.binance.vision/api/v3/ping
curl -s https://testnet.binancefuture.com/fapi/v1/ping

# smoke test
uv run python src/demo/test_binance.py
```
If the smoke test still fails, regenerate the key pair and repeat the steps above.

## 2. `TypeError: API.__init__() got an unexpected keyword argument 'key'`
Recent `binance-connector` versions renamed constructor arguments to `api_key` / `api_secret`.
- The repository already uses the new names inside `src/hl_binance_sync/binance_client.py`.
- If you copy code elsewhere, make sure to pass `api_key=` not `key=`.

Re-run the demo script to confirm the client builds:
```bash
uv run python src/demo/test_binance.py --api-key <key> --api-secret <secret>
```

## 3. Miscellaneous notes
- Keep local system time in sync; error `-1021` indicates the request timestamp drifted outside Binance’s `recvWindow`.
- Error `-1003` means you hit rate limits—slow down polling intervals or retry with backoff.
- When MySQL reports lock timeouts or deadlocks, stop extra processes competing for the same rows and re-run the operation once the service is idle.

## 4. MySQL connection errors
- `Access denied for user`: double-check the credentials in the `database` section and ensure the user has permissions on the target schema.
- `Can't connect to MySQL server`: verify host/port reachability (e.g., `mysqladmin ping -h <host> -P <port>`), and confirm firewalls allow traffic.
- `Unknown database`: either pre-create the schema or grant `CREATE DATABASE` to the configured user so the service can bootstrap it automatically.
