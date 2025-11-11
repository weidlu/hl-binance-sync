# 项目重命名说明

## 重命名完成

项目已从 `binance_ai_trade` 重命名为 `hl-binance-sync`。

## 已完成的更改

✅ **本地目录**：`binance_ai_trade` → `hl-binance-sync`  
✅ **Git 远程 URL**：已更新为 `git@github.com:weidlu/hl-binance-sync.git`  
✅ **包名**：`hl_binance_sync`（保持不变，已经很准确）

## 需要手动完成的操作

### 1. GitHub 仓库重命名（如果仓库已存在）

如果 GitHub 上已经有 `binance_ai_trade` 仓库，需要重命名：

1. 访问 GitHub 仓库设置页面
2. 在 "Repository name" 部分，将 `binance_ai_trade` 改为 `hl-binance-sync`
3. 点击 "Rename" 按钮

或者使用 GitHub CLI：
```bash
gh repo rename hl-binance-sync --repo weidlu/binance_ai_trade
```

### 2. 更新本地 Git 配置（如果需要）

如果 GitHub 仓库已重命名，Git 会自动处理重定向。但为了确保一切正常，可以验证：

```bash
git remote -v
# 应该显示：origin  git@github.com:weidlu/hl-binance-sync.git
```

### 3. 更新其他引用（如果有）

- CI/CD 配置（GitHub Actions, GitLab CI 等）
- 文档中的链接
- 其他项目中的依赖引用

## 重命名原因

原项目名 `binance_ai_trade` 暗示了 AI 功能，但实际上项目只是一个 copy trading（跟单交易）工具，与 AI 无关。新名称 `hl-binance-sync` 更准确地反映了项目的实际功能：
- `hl` = Hyperliquid
- `binance` = Binance
- `sync` = 同步/跟单

## 包名说明

Python 包名 `hl_binance_sync` 保持不变，因为：
- 已经在代码中广泛使用
- 名称准确描述了功能
- 避免不必要的代码更改

## 验证

重命名后，请验证：
- ✅ 代码可以正常导入：`python -m hl_binance_sync.main --help`
- ✅ 测试可以正常运行：`pytest`
- ✅ Git 远程连接正常：`git fetch origin`

