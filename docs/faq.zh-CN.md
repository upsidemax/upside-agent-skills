# FAQ / 常见问题（中文）

本页汇总常见错误及其解决方法。如未列出您的问题，请查阅页面底部按模块链接的参考文档。

英文版：[faq.md](faq.md)。

## 安装 / 环境

### `ModuleNotFoundError: No module named 'eth_keys'`
运行 `./install.sh` 或 `pip install eth-keys eth-utils requests websocket-client eth-hash[pycryptodome]`。

### `pip install --user ... permission denied`
在 Docker / CI 里权限受限。用 venv：
```bash
python3 -m venv .venv
source .venv/bin/activate
./install.sh
```

### `NotOpenSSLWarning: urllib3 v2 only supports OpenSSL 1.1.1+`
macOS 上 Python 用 LibreSSL 触发的警告，无害，忽略即可。如果实在不想看：`pip install urllib3==1.26.18` 装老版本。

### `install.sh: /bin/bash: bad interpreter`
Windows 上用 Git Bash 或 WSL。或者手动执行 pip 命令。

## 网络连接

### 请求 `https://upsidemax.xyz/info`（或 `https://dev.upsidemax.xyz/info`）超时
端点可能暂时不可用，或您的网络阻断了该请求。
1. 运行 `curl -v -X POST https://upsidemax.xyz/info -H 'Content-Type: application/json' -d '{"type":"configs"}'`（Devnet 用 `https://dev.upsidemax.xyz/info`）查看具体错误。
2. 请稍后重试；若问题持续，请联系 UpsideMAX 团队。

### `POST /info` 返回 HTML 而非 JSON
该端点当前未代理 `/info`。请稍后重试；若问题持续，请联系 UpsideMAX 团队。

### WebSocket 能连上但没消息
您使用的订阅格式不受支持。服务端采用基于 JSON 的订阅协议，使用 `{"method":"subscribe","subscription":{...}}` 帧。请改为：
```json
✗ {"msg":"Subscribe", "channels":["l2Book.1"]}
✓ {"method":"subscribe", "subscription":{"type":"l2Book", "asset":"1"}}
```
详见 [../skills/upside-websocket/references/websocket-protocol.md](../skills/upside-websocket/references/websocket-protocol.md)。

## 注册、签名和资金

主网注册要在信封顶层传 inviteCode，Devnet 无需邀请码。用 accountByAddress 查询已有账户。Typed 签名首字段 upsideChain 为 Mainnet（9788）或 Testnet（9767），Agent 路径省略该字段。详见[签名](../skills/upside-onboarding/_shared/signing.md)。

用 userAccount 查询资金，marketDeployerId 为 0 时查看链上余额，正值时查看对应市场的可用保证金。详见[入金](../skills/upside-onboarding/references/funding.md)。

## 交易和推送

HTTP 200 也可能有逐项拒单，先看 response.data.statuses 和 errorCode。HTTP 202 仅代表受理，超时或查不到挂单时查 orderHistory 和 userFills。参见[五位错误码](../skills/upside-advanced/references/error-codes.md)。

服务端每 30 秒发送 Ping，客户端需回复 Pong。重连后重新订阅并核对账户和订单。[频道参数](../skills/upside-websocket/references/channels.md)。

## 环境 / 配置

### 脚本连的是哪个环境？怎么切换？
默认主网（`https://upsidemax.xyz`，chainId 9788）—— 真实资金。要用 Devnet，在 `.env` 里设
`UPSIDE_BASE_URL=https://dev.upsidemax.xyz`（或 export 环境变量）；WebSocket 地址和 chainId（9767）会随之切换。
连其他地址时还要设 `UPSIDE_CHAIN_ID`。不同环境请用不同私钥。

### 私钥怎么跨脚本运行复用？
`01_register.py` 和 `quick_start.py` 会把私钥写进 `.env`（权限 600）且不打印；也可以把 `.env.example` 拷贝为 `.env` 自己填 `USER_PRIVATE_KEY`。`common.py` 用 `load_user_wallet()` helper 读取。见 [.env.example](../.env.example)。

### 能用 TypeScript / Rust / Go 代替 Python 吗？
可以。移植 `examples/common.py` 里的签名 + HTTP 封装即可。wire format 与语言无关，签名算法详见 [../skills/upside-onboarding/_shared/signing.md](../skills/upside-onboarding/_shared/signing.md)。

## 更多

- 完整错误码表：[../skills/upside-advanced/references/error-codes.md](../skills/upside-advanced/references/error-codes.md)
- 概念入门：[getting-started.zh-CN.md](getting-started.zh-CN.md)
- Skill 索引：[../skills/README.md](../skills/README.md)
- 如果 AI 助手出现困惑，可直接让它阅读 `skills/*/SKILL.md` —— 这些文件供 AI 助手从头到尾阅读。
