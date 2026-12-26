#!/usr/bin/env python3
"""导出单品种区间 K 线为可交互的 TradingView 风格网页数据。

默认拉取币安现货 BTCUSDT 2026-10-01 至 2026-11-30 的 1 小时 K 线，
生成 charts/tv_btc_202610_11/ 下的 meta.js 与 data_1h/BTCUSDT.js。
EMA20 使用区间前 240 根 K 线预热，图表只展示区间内数据。
"""

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timedelta, timezone


REST_BASE = "https://data-api.binance.vision"
INTERVAL_MS = {
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}
PER_DAY = {"5m": 288, "15m": 96, "1h": 24, "4h": 6, "1d": 1}
INTERVAL_LABEL = {
    "5m": "5分钟K线",
    "15m": "15分钟K线",
    "1h": "1小时K线",
    "4h": "4小时K线",
    "1d": "日K线",
}


def http_json(url):
    last_error = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"请求失败: {url}") from last_error


def parse_day(value):
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def fetch_range(symbol, interval, start_ms, end_ms):
    step = INTERVAL_MS[interval]
    rows = []
    cursor = start_ms
    while cursor < end_ms:
        url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval={interval}"
               f"&startTime={cursor}&endTime={end_ms - 1}&limit=1000")
        batch = http_json(url)
        if not batch:
            break
        rows.extend(batch)
        next_cursor = int(batch[-1][0]) + step
        if len(batch) < 1000 or next_cursor <= cursor:
            break
        cursor = next_cursor
    unique = {int(r[0]): r for r in rows if start_ms <= int(r[0]) < end_ms}
    return [unique[t] for t in sorted(unique)]


def ema(values, period=20):
    if not values:
        return []
    alpha = 2.0 / (period + 1)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1.0 - alpha) * out[-1])
    return out


def main():
    ap = argparse.ArgumentParser(description="导出单品种区间 TradingView 风格 K 线")
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="1h", choices=tuple(INTERVAL_MS))
    ap.add_argument("--start", default="2026-10-01", help="开始日期，含当日")
    ap.add_argument("--end", default="2026-12-01", help="结束日期，不含当日")
    ap.add_argument("--prewarm", type=int, default=240,
                    help="区间前用于 EMA20 预热的 K 线数量")
    default_out = os.path.join("charts", "tv_btc_202610_11")
    ap.add_argument("--out", default=default_out)
    ap.add_argument("--tag", default=None,
                    help="输出数据标签，默认取输出目录名")
    args = ap.parse_args()

    start = parse_day(args.start)
    end = parse_day(args.end)
    if end <= start:
        raise SystemExit("--end 必须晚于 --start")

    step = INTERVAL_MS[args.interval]
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)
    fetch_start_ms = start_ms - args.prewarm * step
    rows = fetch_range(args.symbol, args.interval, fetch_start_ms, end_ms)
    if not rows:
        raise SystemExit("接口返回空数据")

    closes = [float(r[4]) for r in rows]
    ema_values = ema(closes)
    visible = [(r, e) for r, e in zip(rows, ema_values)
               if start_ms <= int(r[0]) < end_ms]
    if not visible:
        raise SystemExit("区间内没有 K 线")

    ts, opens, highs, lows, cs, volumes, emas = [], [], [], [], [], [], []
    quote_volume = 0.0
    for row, ema_value in visible:
        ts.append(int(row[0]) // 1000)
        opens.append(round(float(row[1]), 2))
        highs.append(round(float(row[2]), 2))
        lows.append(round(float(row[3]), 2))
        cs.append(round(float(row[4]), 2))
        volumes.append(round(float(row[5]), 4))
        emas.append(round(ema_value, 2))
        quote_volume += float(row[7])

    expected = int((end_ms - start_ms) / step)
    if len(ts) != expected:
        print(f"[warn] 预期 {expected} 根，实际 {len(ts)} 根（可能存在交易所维护缺口）")

    if args.tag:
        tag = args.tag
    elif os.path.normcase(os.path.abspath(args.out)) == os.path.normcase(
            os.path.abspath(default_out)):
        tag = "btc_202610_11"
    else:
        tag = os.path.basename(os.path.normpath(args.out)).removeprefix("tv_")
    symbol_label = args.symbol.removesuffix("USDT")
    payload = {
        "n": symbol_label,
        "r": 1,
        "v": round(quote_volume, 0),
        "col": "#f7931a",
        "mult": round(cs[-1] / cs[0], 4),
        "f": cs[0],
        "last": cs[-1],
        "t": ts,
        "o": opens,
        "h": highs,
        "l": lows,
        "c": cs,
        "vv": volumes,
        "e": emas,
    }

    data_dir = os.path.join(args.out, f"data_{args.interval}")
    os.makedirs(data_dir, exist_ok=True)
    data_path = os.path.join(data_dir, f"{args.symbol}.js")
    with open(data_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f'window["TV_{args.interval}"]=window["TV_{args.interval}"]||{{}};\n')
        f.write(f'window["TV_{args.interval}"]["{args.symbol}"]='
                f'{json.dumps(payload, separators=(",", ":"))};\n')

    month_label = f"{start:%Y年%m月}–{(end - timedelta(days=1)):%Y年%m月}"
    title = (f"{symbol_label} {month_label} · "
             f"{INTERVAL_LABEL[args.interval]} + EMA20")
    meta = {
        "tag": tag,
        "month": month_label,
        "title": title,
        "emaLineWidth": 1,
        "replay": True,
        "multiYear": start.year != (end - timedelta(days=1)).year,
        "intervals": {
            args.interval: {
                "perDay": PER_DAY[args.interval],
                "coins": [{
                    "s": args.symbol,
                    "n": symbol_label,
                    "r": 1,
                    "v": round(quote_volume, 0),
                    "c": payload["col"],
                    "mult": payload["mult"],
                }],
            },
        },
    }
    meta_path = os.path.join(args.out, "meta.js")
    with open(meta_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("window.TV_META=" + json.dumps(meta, ensure_ascii=False,
                                              separators=(",", ":")) + ";\n")

    first = datetime.fromtimestamp(ts[0], tz=timezone.utc)
    last = datetime.fromtimestamp(ts[-1], tz=timezone.utc)
    print(f"[{args.symbol} {args.interval}] {len(ts)} 根 "
          f"{first:%Y-%m-%d %H:%M} ~ {last:%Y-%m-%d %H:%M} UTC")
    print(f"区间涨跌 {payload['mult']:.4f}x，收盘 {payload['last']:,.2f} USDT")
    print(f"输出 {data_path}")
    print(f"输出 {meta_path}")


if __name__ == "__main__":
    main()
