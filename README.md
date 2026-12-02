# 黄金定价监控

把「成本 / 实际价格 / 利率 / 央行 / 现价」压成一个 0–100 的估值分，给出加仓价、减仓价和一页可部署的看板。
**决策纪律工具，不是预测模型。**

## 快速开始

```bash
pip install -r requirements.txt

python app.py                              # 跑一次，生成 dashboard.html
python app.py --watch 30                   # 每 30 秒刷新
python app.py --serve --port 8080 --watch 30   # 起 HTTP 服务（部署用）
```

页面自带倒计时，数据超过 3 个周期未更新会显示红色提示。

## 页面结构

| 区块 | 内容 |
|---|---|
| 结论条 | 现在该做什么 + 距加仓/减仓价还有多少 |
| 主图 | COMEX 金价 1 年 + 200MA + 加仓/减仓线 |
| 宏观环境 | 美元、实际利率、金/美元 60 日相关性（只做背景，权重 0） |
| 四个锚定 | 实际价格锚、成本锚、利率模型、央行购金，各带近一年迷你图 |
| 数据源与校验 | 每个指标的来源、数值、时间、多源一致性 |
| 操作纪律 | 三条规则 |

估值分 = 0.45 × 实际价格锚 + 0.30 × 成本锚 + 0.25 × 利率模型，央行购金 ±3 分调节。

## 数据源

| 指标 | 来源 | 频率 | 校验 |
|---|---|---|---|
| 现货 XAU/USD | 新浪 `hf_XAU` + gold-api.com | 实时 | 双源中位数，偏差 >0.5% 报警 |
| 美元指数 | Yahoo `DX-Y.NYB` + 新浪 `DINIW` | 实时 | 偏差 >0.3% 报警 |
| USD/CNY | Yahoo `CNY=X` + 新浪 `fx_susdcny` | 实时 | 偏差 >0.3% 报警 |
| 沪金主连 | 新浪 `nf_AU0` | 实时 | 与折算价对比 |
| 金 / 美元 / 10Y 历史 | Yahoo Finance | 日 | 5 分钟缓存 |
| 10Y 实际利率 | 10Y 名义 − 盈亏平衡（config） | 日 | 单源 |
| AISC | WGC，手工/脚本录入 | 季度 | 单源 |
| 央行购金 | WGC，手工/脚本录入 | 月度 | 单源 |

## 慢变量：本地积累

没有免费 API 的指标（AISC、央行购金）存本地 SQLite，录入即生效：

```bash
python app.py --set-aisc 1930 --asof 2026-Q2
python app.py --set-cb 85 --asof 2026-10
```

- 存入 `data/gold.db`（`GM_DB` 可改）
- 每次运行还会写一条快照，长期可回看估值分变化
- 央行购金录满 2 期后，卡片自动从单点条变成折线图

## 部署

Docker：

```bash
docker build -t gold-monitor .
docker run -d --name gold -p 8080:8080 -v $(pwd)/data:/app/data gold-monitor
```

systemd（裸机）：

```ini
[Unit]
Description=Gold Monitor
After=network.target
[Service]
WorkingDirectory=/opt/gold-monitor
ExecStart=/usr/bin/python3 app.py --serve --port 8080 --watch 30
Restart=always
[Install]
WantedBy=multi-user.target
```

环境变量：`PORT`、`GM_DB`、`GM_CONFIG`。

## 通知（iPhone）

Mac 的系统通知**不会**同步到 iPhone，跨设备只能走 iMessage 或第三方推送。内置四种通道，改 `config.json` 的 `notify` 即可：

| 通道 | 配置 | 说明 |
|---|---|---|
| Bark | `"channel":"bark"` + `bark_key` | App Store 装 Bark，复制 key；国内最稳 |
| ntfy | `"channel":"ntfy"` + `ntfy_topic` | 开源，可自建服务器（`ntfy_server`） |
| 企业微信 / 飞书 | `"channel":"webhook"` + `webhook_url` | 群机器人，不用装新 App |
| iMessage | `"channel":"imessage"` + `imessage_to` | 零第三方，需给终端「自动化」权限，可能被系统拦 |

```bash
python app.py --test-notify     # 先验证链路
```

触发规则（存在 SQLite 的 `alert_state`）：

- **档位变化**（持有→加仓、减仓→卖出等）推一条
- **数据源偏差超阈值**推一条
- 同一状态 24 小时内不重复，任意推送间隔不小于 `cooldown_min`（默认 60 分钟）
- 首次运行只建档、不发消息，避免启动即轰炸

## macOS 部署

```bash
cd ~/gold-monitor
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py --serve --port 8080 --watch 30
```

开机自启（`~/Library/LaunchAgents/com.user.goldmonitor.plist`）：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.user.goldmonitor</string>
  <key>ProgramArguments</key><array>
    <string>/Users/你/gold-monitor/.venv/bin/python</string>
    <string>/Users/你/gold-monitor/app.py</string>
    <string>--serve</string><string>--port</string><string>8080</string>
    <string>--watch</string><string>30</string>
  </array>
  <key>WorkingDirectory</key><string>/Users/你/gold-monitor</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/tmp/goldmonitor.log</string>
  <key>StandardErrorPath</key><string>/tmp/goldmonitor.err</string>
</dict></plist>
```

```bash
launchctl load ~/Library/LaunchAgents/com.user.goldmonitor.plist
caffeinate -s &        # 防止 Mac mini 休眠断更
```

## Ubuntu 部署

```bash
sudo useradd -r -m -d /opt/gold-monitor gold
sudo -u gold python3 -m venv /opt/gold-monitor/.venv
sudo -u gold /opt/gold-monitor/.venv/bin/pip install -r requirements.txt
sudo cp deploy/gold-monitor.service /etc/systemd/system/
sudo systemctl enable --now gold-monitor
```

服务绑定 `127.0.0.1`，公网访问用 Nginx 反代 + Basic Auth（`deploy/nginx-gold.conf`）：

```bash
sudo apt install nginx apache2-utils
sudo htpasswd -c /etc/nginx/.htpasswd gold
```

不想暴露公网就跳过 Nginx，用 SSH 隧道或 Tailscale 访问。

**通知在 Ubuntu 上同样可用**——Bark / ntfy / 企业微信 都是 HTTPS 推送，与系统无关；只有 `imessage` 通道依赖 macOS，在 Ubuntu 上会直接返回“仅支持 macOS”。

## 注意

- 服务无鉴权，公网部署请加 Nginx + Basic Auth 或只绑内网。
- 新浪 / gold-api / Yahoo 都是非官方接口，有速率限制和失效风险；失效时页面会降级而不是崩溃。
- 未回测校准，权重与分档是主观设定，改 `config.json` 即可调。
- 慢变量是滞后指标，只改变分区，不产生交易时点。
