# Hyperliquid → Binance Copy Trading Daemon

本项目提供一个可部署的异步 Python 服务，用于监听 Hyperliquid 上指定地址的成交并自动在币安（Binance）账户中复制下单。

## ⚠️ 安全警告

**重要：请勿将包含真实API密钥、密码或其他敏感信息的配置文件提交到代码仓库！**

- 所有敏感信息应通过环境变量配置
- 使用 `config.example.yaml` 作为配置模板
- `setup_env.sh` 文件已在 `.gitignore` 中，请复制 `setup_env.sh.example` 并填入你的密钥
- 如果意外提交了敏感信息，请立即轮换所有相关密钥

## API 文档参考

本项目遵循以下官方 API 文档：

- Hyperliquid API 文档：<https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits>
- Hyperliquid Websocket 文档：<https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/websocket>
- Hyperliquid Python SDK 示例：<https://github.com/hyperliquid-official/python-sdk>
- Binance Spot API 文档：<https://binance-docs.github.io/apidocs/spot/cn/>

## 功能模块

| 模块 | 说明 |
| ---- | ---- |
| `HyperliquidClient` | 轮询 Hyperliquid REST 接口 `/info/trades` 获取账户交易。 |
| `HyperliquidWebsocket` | 可选，通过官方 websocket 订阅账户成交。 |
| `SymbolMapper` | 负责将 Hyperliquid 的资产和方向映射到币安下单参数。 |
| `RiskManager` | 执行最大资金、单笔上限及黑白名单等风控校验。 |
| `BinanceClient` | 最小实现的币安签名 REST 客户端，同时支持 Spot (`/api/v3/order`) 与 USDⓈ-M Futures (`/fapi/v1/order`) 跟单。 |
| `MySQLStorage` | 将所有处理过的成交、日志落地至 MySQL，支持去重与审计。 |
| `SyncService` | 协调器，结合上述模块实现无人值守的自动同步。 |

## 快速开始

1. 安装依赖

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. 复制示例配置并填写真实参数

   ```bash
   cp config.example.yaml config.yaml
   ```

   - `hyperliquid_addresses`：需要监听的地址，可配置多个；每个地址可定义独立的轮询间隔、`copy` 策略（`mirror`/`ratio`/`fixed`）以及启动时是否追平对方当前仓位 (`follow_open_positions`)。`ratio` 模式需额外提供 `copy.reference_notional`（我方总资金基数），并可选用 `copy.ratio` 调整仓位倍率。
   - `binance`：分别配置 Spot（现货/杠杆）与 USDⓈ-M Futures（永续合约）密钥，可通过 `use_testnet` 切换默认 endpoints。
   - `risk`：设置最大资金、单笔上限、白名单/黑名单等风控策略。
   - `websocket`：默认 `true`，先通过 Hyperliquid WebSocket 收取成交，同时保留 REST 轮询兜底；如需仅轮询可改为 `false`。
   - `database`：MySQL 连线参数，包含 host/port/user/password/name/charset。

3. 运行同步服务

   ```bash
   python -m hl_binance_sync.main config.yaml --log-level INFO
   ```

   可选参数 `--symbol-map` 支持传入一个 YAML 文件自定义 Hyperliquid 币种到币安交易对的映射，例如 `BTC` → `BTCUSDT`。

## 风险与频控

- Hyperliquid REST 接口默认限制为每秒 20 次（建议 3~5 秒轮询），websocket 订阅可获得更高频率推送。
- 币安 REST 订单接口默认每分钟 1200 次限额，`BinanceClient` 会自动附带 `recvWindow`，调用前需确保账户权限与 IP 白名单正确配置。
- `RiskManager` 在下单前执行风控校验，任何失败都会写入 MySQL 的 `events` 表，便于告警与监控。

## 数据持久化

MySQL 库中包含两张核心表：

- `trades`：存储每笔已处理的 Hyperliquid 成交及其对应的币安订单号，用于去重与审计。
- `events`：记录所有风控/错误/成功日志，可用于对接企业微信、邮件等通知渠道。

## Binance 密钥提示

- 测试网密钥拆分为两个站点：Spot & Margin (<https://testnet.binance.vision/>) 与 USDⓈ-M Futures (<https://testnet.binancefuture.com/>)，需要分别生成并对应填入 `binance.spot` / `binance.futures`。
- 主网密钥统一在 <https://www.binance.com/> 管理，可为同一组密钥勾选 Spot 与 Futures 权限，也可以按需求拆分多组密钥。
- `use_testnet` 为 `true` 时自动切换到测试网 endpoints，否则默认访问主网。

## Copy 策略

- `mirror`（默认）：按 Hyperliquid 原始名义金额下单。
- `ratio`：按比例跟单，服务会读取被跟单账户的实时资产规模（portfolio/account value），计算本次成交占比，再乘以我方的 `copy.reference_notional` 得出下单名义金额；若想缩放仓位，可额外配置 `copy.ratio` 作为倍率（例如 `0.5` => 半仓）。
- `fixed`：固定金额下单，使用 `copy.fixed_notional` 定义 USDC 金额。
- 当 Hyperliquid 侧提供逐仓/杠杆信息时，服务会自动落到 Binance USDⓈ-M Futures，复制原仓位的逐/全仓设置与杠杆，并使用市价单同步仓位；否则默认走现货通道。
- `follow_open_positions`：`true` 时启动会读取 Hyperliquid 当前未平仓仓位并按策略下单追平；`false` 时从下一笔新成交开始跟单，不追历史仓位。

## 开发与扩展建议

- 如果有更偏好的数据库（PostgreSQL、TiDB 等），可基于 `MySQLStorage` 的接口扩展新的实现。
- 如果需要自定义风控逻辑，可继承或扩展 `RiskManager`。
- 为了更高性能，可将解析或下单环节改写为 Go/Rust 微服务，再通过消息队列与 Python 主流程通信。

## 进一步阅读

- `docs/getting-started.md`：浓缩的环境准备与集成测试流程。
- `docs/testing.md`：单元测试、覆盖率和 demo 脚本的统一入口。
- `docs/troubleshooting.md`：常见的 Binance 权限与 SDK 参数问题排查。
- `OPEN_SOURCE_CHECKLIST.md`：开源准备清单和安全审查指南。

## 许可证

本项目采用 [MIT License](LICENSE) 许可证。
