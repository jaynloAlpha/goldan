# 黄金定价监控

用过去十年的实际金价衡量相对估值，独立展示 12 个月价格动量。样本外回测检验广义美元指数、10 年期 TIPS 实际收益率、央行四季净购金强度和 GLD 季度净申赎对未来美元黄金收益的预测增量。

## 快速开始

```bash
pip install -r requirements.txt

python app.py                              # 跑一次，生成 dashboard.html
python app.py --watch 30                   # 每 30 秒刷新
python app.py --serve --port 8080 --watch 30   # 起 HTTP 服务（部署用）
```

页面自带倒计时，数据超过 3 个周期未更新会显示红色提示。

## 估值和动量

- **估值**。把美元计价的 COMEX 黄金连续期货价格除以该月末已公布的季调 CPI，与此前 120 个完整月末的实际金价比较。估值分等于 100 减历史百分位，分数越高，金价相对历史越便宜。历史不足时估值留空。
- **动量**。最新 COMEX 报价相对 12 个月前月末收盘价的涨跌幅，独立显示。估值区间由历史实际金价的 20%、40%、60%、80% 分位边界生成。相同边界保留可达档位，现货价格线按本次期现比折算。
- **候选锚**。10 年期 TIPS 表示美元实际利率；央行购金强度为过去连续四季官方部门净购金总吨数除以同期矿产金总吨数。看板显示各自的数据日期。矿山 AISC 和手工月度购金量保留为供需背景。

## 离线复现样本外检验

```bash
python backtest.py
python -m unittest discover
```

[回测结果](backtest.md) 包含未来 6、12 个月的共同样本、预测误差、秩相关和配对误差差异。输入数据已随项目保存。每月用当时已经到期的结果重新拟合，至少积累 60 个训练月。从下一月末进入 GLD，持有至期末，以现金累计回报为对照。回测的用途是检验预测增量，仓位另需风险和交易成本验证。

看板和回测用 SEC 申报的 GLD 季度末流通份额计算季度净申赎比例，并记录申报日。回测比较 GLD 在 TIPS 之外的增量，以及央行净购金强度与 TIPS 的乘积能否改善加法模型的预测。GLD 数据代表单只基金。[逐季申报记录](datasets/gld_shares.csv)

美元与 TIPS 的四组模型均使用估值和动量作为基线，逐一加入美元、TIPS 和二者组合。报告列出组合相对单项的误差变化。主检验使用 2019 年 2 月起逐月实际公布的货物与服务贸易广义美元指数；长样本检验在此之前使用当时的商品贸易广义指数。两组各自训练并在组内配对比较。看板的美元行情使用 DXY，回测的广义美元特征来自美联储 H.10。[方法变更说明](https://www.federalreserve.gov/econres/notes/feds-notes/revisions-to-the-federal-reserve-dollar-indexes-20190115.html)

### 历史数据与更新

| 数据 | 入模口径 |
|---|---|
| 黄金 | Yahoo 的 GC=F 交易月末收盘用于信号，GLD 月末收盘用于计算投资回报。 |
| CPI | 读取费城联储 PCPI 月度版本文件。每个历史月只取该列当时公布的最后一期，保存所属月与版本月，缺测时不会使用后来的修订填补。[费城联储说明](https://www.philadelphiafed.org/surveys-and-data/real-time-data-research/pcpi) |
| TIPS | 美债 10 年期通胀保值国债恒定期限实际收益率。月末回测使用至少提前四个自然日的最近观察，并保存实际交易日期。[联储系列说明](https://fred.stlouisfed.org/series/DFII10) |
| 广义美元 | H.10 每周公布的名义贸易加权美元指数。选择月末已公布周报的最后一个有效日值，存下观测日和发布日期；按当时已知换算系数保持点位可比。[现行指数](https://fred.stlouisfed.org/series/DTWEXBGS) · [换基说明](https://www.federalreserve.gov/releases/h10/h10_technical_qa.htm) |
| 央行 | [逐季来源](datasets/official_gold.csv) 保存报告期、发布日期、两项首发吨数和原始报告链接。新季度加入 CSV 后，在报告发布日才可用于计算；后续修订不覆盖使用过的历史值。 |
| GLD 净申赎 | SEC EDGAR 申报中的季度末流通份额较上季度末的变化率。两个季度都须已披露，申报日次日可用。文件逐行保留原始申报链接。[SEC 数据说明](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) |
| 现金 | 使用上个月末的 13 周美国国库券贴现率（^IRX），根据实际天数累积利息，作为美元现金收益代理。 |

更新市场历史时指定一个已经结束的月份。原始下载缓存保存在 `data/market_sources/`。以后每季从当期 WGC 报告补录两项吨数及发布日期，再重新运行回测。在线报价继续使用新浪、gold-api 和 Yahoo。冻结样本结束后，实时看板从日线和当期 CPI 版本续接已结束的月份；回测仅使用保存的历史输入。

```bash
python prepare_market.py --through 2026-11-30
python broad_dollar.py --through 2026-11-30 --refresh-calendar
python gld_shares.py --refresh
python backtest.py
```

如需从原始周报重建 2010 年 8 月至 2019 年 1 月的旧版美元指数，运行 `python legacy_dollar.py`。两个美元数据文件逐月保留原始周报链接。可用日期取美联储归档日期和周报正文日期中较晚的一天。

## 慢变量：本地积累

AISC 和已披露的单月央行购金可手工录入 SQLite 供看板参考。四季强度的数据单独存放在 datasets/official_gold.csv。

```bash
python app.py --set-aisc 1930 --asof 2026-Q2
python app.py --set-cb 85 --asof 2026-10
```

- 存入 `data/gold.db`（`GM_DB` 可改）
- 每次运行还会写一条快照，长期可回看估值分变化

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

- **估值档位变化**（如历史中位转为历史偏高）推一条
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
- 看板每次刷新显示观测日期。更新月末历史后，下次运行会读取新的价格参照。
