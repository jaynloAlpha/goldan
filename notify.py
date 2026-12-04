"""推送通知：Bark / ntfy / 企业微信·飞书 Webhook / iMessage。"""
from __future__ import annotations

import json
import platform
import subprocess
import time
import urllib.parse
import urllib.request


def _req(url: str, data: bytes | None = None, headers: dict | None = None, method: str = "POST"):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=12) as r:
        return r.status


def send(cfg: dict, title: str, body: str) -> tuple[bool, str]:
    n = cfg.get("notify") or {}
    ch = n.get("channel")
    try:
        if ch == "bark":
            key = n.get("bark_key", "")
            if not key:
                return False, "bark_key 为空"
            url = (f"https://api.day.app/{key}/{urllib.parse.quote(title)}/"
                   f"{urllib.parse.quote(body)}?group=gold&level=timeSensitive")
            _req(url, method="GET")
        elif ch == "ntfy":
            topic = n.get("ntfy_topic", "")
            server = (n.get("ntfy_server") or "https://ntfy.sh").rstrip("/")
            if not topic:
                return False, "ntfy_topic 为空"
            payload = json.dumps({
                "topic": topic, "title": title, "message": body,
                "priority": 4, "tags": ["moneybag"],
            }).encode()
            _req(server, payload, {"Content-Type": "application/json"})
        elif ch == "webhook":
            url = n.get("webhook_url", "")
            if not url:
                return False, "webhook_url 为空"
            if n.get("webhook_type") == "feishu":
                payload = {"msg_type": "text", "content": {"text": f"{title}\n{body}"}}
            else:
                payload = {"msgtype": "text", "text": {"content": f"{title}\n{body}"}}
            _req(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        elif ch == "imessage":
            to = n.get("imessage_to", "")
            if platform.system() != "Darwin":
                return False, "iMessage 仅支持 macOS"
            if not to:
                return False, "imessage_to 为空"
            text = f"{title}：{body}".replace('"', "'")
            script = (
                'tell application "Messages"\n'
                'set s to 1st account whose service type = iMessage\n'
                f'set b to participant "{to}" of s\n'
                f'send "{text}" to b\n'
                'end tell'
            )
            subprocess.run(["osascript", "-e", script], check=True, timeout=20)
        else:
            return False, f"未知通道 {ch}"
        return True, "ok"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def evaluate(cfg: dict, store, rep: dict) -> list[str]:
    """只在状态变化时推送；首次运行静默建档，不发消息。"""
    n = cfg.get("notify") or {}
    if not n.get("enabled"):
        return []
    cd = int(n.get("cooldown_min", 60)) * 60
    now = int(time.time())
    sent: list[str] = []

    def fire(key: str, value: str, title: str, body: str) -> None:
        prev = store.get_alert(key)
        if prev is None:                    # 首次见到：静默记录
            store.set_alert(key, value, now)
            return
        if str(prev["value"]) == value and now - prev["ts"] < 86400:
            return
        if now - prev["ts"] < cd:
            return
        ok, msg = send(cfg, title, body)
        if ok:
            store.set_alert(key, value, now)
            sent.append(key)
        else:
            print(f"[notify] 失败 {key}: {msg}", flush=True)

    price = rep["spot"]["price"]
    add, trim = rep.get("add_price"), rep.get("trim_price")
    if rep.get("score") is not None:
        low = f"{add:,.2f}" if add is not None else "无下沿"
        high = f"{trim:,.2f}" if trim is not None else "无上沿"
        body = (f"现货 {price:,.2f} 美元/盎司 · 估值 {rep['score']:.1f} 分"
                f"\n按当前基差折算，现货区间 {low} 至 {high}")
        fire("valuation_v3", rep["zone"], f"黄金估值 · {rep['zone']}", body)

    bad = [s for s in rep.get("sources", [])
           if len(s["items"]) > 1 and s["dev"] > s["tol"]]
    if bad:
        s = bad[0]
        fire("src", s["name"], "黄金：数据源异常",
             f"{s['name']} 多源偏差 {s['dev']:.2f}% > {s['tol']}%")
    return sent
