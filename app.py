"""入口：单次刷新 / 定时循环 / 内置 HTTP 服务。"""
from __future__ import annotations

import argparse
import functools
import json
import os
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import core
import notify
import render
from store import Store

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent


def console(r: dict) -> str:
    f = r["factors"]
    structural = f.get("official_intensity") or {}
    gld = f.get("gld_flow") or {}
    fmt = render.fmt
    lines = [
        f"黄金估值监控   {r['ts']} 北京时间",
        "=" * 60,
        f"现货       {r['spot']['price']:,.2f} USD/oz  {r['spot']['chg']:+.2f}%",
        f"GC=F       {r['valuation_quote']['price']:,.2f} USD/oz · {r['valuation_quote']['date']}",
        f"估值分     {fmt(r['score'], '.1f')} / 100 · {r['zone']}",
        f"12月动量   {fmt(f['momentum']['return_pct'], '+.1f', '%')}",
        f"现货等值区间  下沿 {fmt(r.get('add_price'), ',.2f')} / 上沿 {fmt(r.get('trim_price'), ',.2f')} USD/oz",
        f"10Y TIPS   {fmt(r.get('real_yield'), '.2f', '%')} · 观测日 {r.get('real_yield_asof') or '缺失'}",
        f"央行净购金/矿产金  {fmt(structural.get('pct'), '.1f', '%')} · "
        f"{structural.get('period', '缺失')} · 发布日 {structural.get('available_date', '缺失')}",
        f"GLD 季度净申赎  {fmt(gld.get('pct'), '+.2f', '%')} · "
        f"季度末 {gld.get('period', '缺失')} · SEC 申报日 {gld.get('filed', '缺失')}",
        f"金价/AISC  {fmt(f['cost'].get('ratio'), '.2f', ' 倍')} · {f['cost'].get('asof') or '缺失'}",
        f"央行月度报告净购金  {fmt(f['cb'].get('tonnes'), '.1f', ' 吨')} · {f['cb'].get('asof') or '缺失'}",
        f"美元指数   {r['dxy']:.2f} · 60 日 {r['dxy_60d']:+.1f}%",
        f"10Y 名义   {r['tnx']:.2f}% · 200 日黄金均价 {r['ma200']:,.0f} USD/oz",
    ]
    if "implied_cny_g" in r:
        lines.append(f"现货折算   {r['implied_cny_g']:.2f} 元/克")
    for s in r["sources"]:
        if not s["items"]:
            continue
        tag = "手工" if s["manual"] else ("单源" if len(s["items"]) == 1 else f"偏差{s['dev']:.2f}%")
        lines.append(f"  · {s['name']:<10} {len(s['items'])} 源  {tag}")
    return "\n".join(lines)


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_outputs(rep: dict, out_dir: Path, cfg: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    _atomic_write(out_dir / "dashboard.html", render.render_html(rep, cfg))
    _atomic_write(out_dir / "latest.json", json.dumps(rep, ensure_ascii=False, indent=2))


class Handler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".html": "text/html; charset=utf-8",
        ".json": "application/json; charset=utf-8",
    }

    def log_message(self, fmt, *args):  # noqa: A003
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/healthz"):
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/", ""):
            self.send_response(302)
            self.send_header("Location", "/dashboard.html")
            self.end_headers()
            return
        return super().do_GET()


def cycle(cfg: dict, store: Store, out_dir: Path, interval: int) -> None:
    rep = core.build(cfg, store, interval)
    write_outputs(rep, out_dir, cfg)
    print(console(rep), flush=True)
    for key in notify.evaluate(cfg, store, rep):
        print(f"[notify] 已推送 {key}", flush=True)


def serve(out_dir: Path, host: str, port: int, interval: int, cfg: dict, store: Store) -> None:
    def loop():
        while True:
            t0 = time.time()
            try:
                cycle(cfg, store, out_dir, interval)
            except Exception as e:  # noqa: BLE001
                print(f"[error] {type(e).__name__}: {e}", flush=True)
            # 以“写完到下次开跑”为间隔，写入节奏恒定为 interval
            time.sleep(max(0.2, interval - (time.time() - t0)))

    threading.Thread(target=loop, daemon=True).start()
    handler = functools.partial(Handler, directory=str(out_dir))
    with ThreadingHTTPServer((host, port), handler) as httpd:
        print(f"serving http://{host}:{port}  (refresh {interval}s)", flush=True)
        httpd.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description="黄金定价监控")
    ap.add_argument("--watch", type=int, default=0, metavar="SEC", help="循环刷新间隔（服务模式默认 30）")
    ap.add_argument("--serve", action="store_true", help="启动 HTTP 服务")
    ap.add_argument("--host", default=os.environ.get("HOST", "0.0.0.0"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    ap.add_argument("--out", default=str(ROOT))
    ap.add_argument("--db", default=os.environ.get("GM_DB", str(ROOT / "data" / "gold.db")))
    ap.add_argument("--config", default=os.environ.get("GM_CONFIG", str(ROOT / "config.json")))
    ap.add_argument("--set-aisc", type=float, metavar="USD")
    ap.add_argument("--set-cb", type=float, metavar="TONNES")
    ap.add_argument("--test-notify", action="store_true", help="发一条测试推送")
    ap.add_argument("--asof", default="", help="与 --set-aisc/--set-cb 搭配，如 2026-Q3")
    args = ap.parse_args()

    cfg = core.load_config(args.config)
    store = Store(args.db)

    if args.test_notify:
        ok, msg = notify.send(cfg, "黄金监控测试", "收到这条，说明通知链路是通的。")
        print("发送成功" if ok else f"发送失败：{msg}")
        return

    if args.set_aisc is not None:
        store.set_slow("aisc", args.asof or "manual", args.set_aisc, "manual")
        print(f"已写入 AISC {args.set_aisc:,.0f} ({args.asof or 'manual'})")
        if not args.serve and not args.watch:
            return
    if args.set_cb is not None:
        store.set_slow("cb_tonnes", args.asof or "manual", args.set_cb, "manual")
        print(f"已写入 央行购金 {args.set_cb:.0f} 吨/月 ({args.asof or 'manual'})")
        if not args.serve and not args.watch:
            return

    interval = args.watch or (30 if args.serve else 0)
    out_dir = Path(args.out)

    if args.serve:
        serve(out_dir, args.host, args.port, interval, cfg, store)
        return

    while True:
        try:
            cycle(cfg, store, out_dir, interval or 30)
            print(f"\n→ {out_dir / 'dashboard.html'}")
        except Exception as e:  # noqa: BLE001
            print(f"[error] {type(e).__name__}: {e}")
            if not args.watch:
                raise
        if not args.watch:
            break
        time.sleep(args.watch)


if __name__ == "__main__":
    main()
