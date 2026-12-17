#!/usr/bin/env python3
"""拉取 2024-12-31 市值前30币种 2024 全年日线（币安镜像为主，Gate.io/DefiLlama 补）

名单依据 CMC 2024 年末前20（alwatannews 引 CMC）+ CoinGecko 2024 年报（Q4 新进
HBAR/HYPE/BGB，USDE/APT 重返，POL/ETC 跌出）交叉验证；稳定币（USDT/USDC/DAI/USDe/
USDS）、stETH 与 WBTC 价格无独立走势不纳入。

数据源分工：
  币安镜像 USDT 对   19 个币
  Gate.io             LEO
  DefiLlama chart     BGB 全年；TON 补 2024-01-01~08-07
  DefiLlama 逐日      HYPE（chart 端点无此币，historical 单点有）

用法: python3 fetch_top30_2024.py
"""

import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"
GATE_BASE = "https://api.gateio.ws"
DEFLI_BASE = "https://coins.llama.fi"
START_MS = 1704067200000   # 2024-01-01T00:00:00Z
END_MS = 1735689599999     # 2024-12-31T23:59:59Z
STEP_MS = 86400000

# (输出文件名, 镜像交易对, 名次)
MIRROR = [
    ("BTCUSDT", "BTCUSDT", 1), ("ETHUSDT", "ETHUSDT", 2),
    ("XRPUSDT", "XRPUSDT", 4), ("BNBUSDT", "BNBUSDT", 5),
    ("SOLUSDT", "SOLUSDT", 6), ("DOGEUSDT", "DOGEUSDT", 7),
    ("ADAUSDT", "ADAUSDT", 10), ("TRXUSDT", "TRXUSDT", 11),
    ("AVAXUSDT", "AVAXUSDT", 13), ("LINKUSDT", "LINKUSDT", 14),
    ("SHIBUSDT", "SHIBUSDT", 15), ("SUIUSDT", "SUIUSDT", 16),
    ("HBARUSDT", "HBARUSDT", 17), ("XLMUSDT", "XLMUSDT", 18),
    ("DOTUSDT", "DOTUSDT", 19), ("TONUSDT", "TONUSDT", 12),
    ("BCHUSDT", "BCHUSDT", 22),
    ("UNIUSDT", "UNIUSDT", 24), ("LTCUSDT", "LTCUSDT", 25),
    ("PEPEUSDT", "PEPEUSDT", 27), ("APTUSDT", "APTUSDT", 29),
]

# (输出文件名, Gate.io 交易对, 名次)
GATE_PAIRS = [("LEOUSDT", "LEO_USDT", 23)]

# (输出文件名, DefiLlama coin id, 名次, 模式) —— chart 端点全年 / 逐日端点
DEFLI_FULL = [("BGBUSDT", "coingecko:bitget-token", 21, "chart"),
              ("HYPEUSDT", "coingecko:hyperliquid", 26, "daily")]
# (输出文件名, DefiLlama coin id, 名次) —— 与镜像数据拼接补前段
DEFLI_PATCH = [("TONUSDT", "coingecko:the-open-network", 12)]

CSV_HEADER = ["open_time_ms", "open_time", "open", "high", "low", "close",
              "volume", "close_time"]


def fmt_time(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def fetch_page(symbol: str, start_ms: int) -> list:
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1d"
           f"&startTime={start_ms}&limit=1000")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  [重试] {e}")
            time.sleep(2 * (attempt + 1))


def fetch_mirror(symbol: str) -> list:
    rows = fetch_page(symbol, START_MS)
    return [r for r in rows if START_MS <= r[0] <= END_MS]


def fetch_gate(pair: str) -> list:
    """Gate.io 日线（200 天分块），返回 7 字段行 [t, o, h, l, c, v, close_t]。"""
    rows, cur = [], START_MS // 1000
    while cur <= END_MS // 1000:
        url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
               f"&interval=1d&from={cur}&to={cur + 200 * 86400 - 1}")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=20) as resp:
                    raw = json.loads(resp.read().decode())
                if not isinstance(raw, list):
                    raise ValueError(f"非列表响应: {str(raw)[:100]}")
                for r in raw:
                    t = int(r[0]) * 1000
                    # Gate 行: [t, quote_vol, close, high, low, open, base_vol]
                    rows.append([t, r[5], r[3], r[4], r[2], r[6], t + STEP_MS - 1])
                break
            except Exception as e:
                if attempt == 2:
                    raise
                print(f"  [重试] {e}")
                time.sleep(2 * (attempt + 1))
        cur += 200 * 86400
        time.sleep(0.2)
    rows.sort(key=lambda r: r[0])
    return [r for r in rows if START_MS <= r[0] <= END_MS]


def _defli_row(p: dict) -> list:
    t = (p["timestamp"] - p["timestamp"] % 86400) * 1000  # 归到 UTC 零点
    px = f"{p['price']:.8g}"
    return [t, px, px, px, px, 0, t + STEP_MS - 1]


def fetch_defli(coin_id: str) -> list:
    """DefiLlama chart 端点全年，返回 7 字段行。"""
    url = (f"{DEFLI_BASE}/chart/{coin_id}?start={START_MS // 1000}"
           f"&span=368&period=1d")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                raw = json.loads(resp.read().decode())
            prices = raw["coins"][coin_id]["prices"]
            rows = [_defli_row(p) for p in prices]
            rows.sort(key=lambda r: r[0])
            dedup = {r[0]: r for r in rows}
            return [dedup[t] for t in sorted(dedup) if START_MS <= t <= END_MS]
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  [重试] {e}")
            time.sleep(2 * (attempt + 1))


def fetch_defli_day(coin_id: str, ts_s: int) -> list:
    """DefiLlama historical 端点取单日价格，返回 7 字段行（可能为空）。"""
    url = f"{DEFLI_BASE}/prices/historical/{ts_s}/{coin_id}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                raw = json.loads(resp.read().decode())
            p = raw["coins"].get(coin_id)
            if not p:
                return []
            t = min((p["timestamp"] - p["timestamp"] % 86400) * 1000,
                    END_MS - END_MS % STEP_MS)
            px = f"{p['price']:.8g}"
            return [[t, px, px, px, px, 0, t + STEP_MS - 1]]
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  [重试] {e}")
            time.sleep(2 * (attempt + 1))


def fetch_defli_daily_loop(coin_id: str) -> list:
    """chart 端点无数据的币（如 HYPE），从年末向前逐日拉，连续 10 天无数据即停。"""
    rows, miss = [], 0
    day = END_MS - END_MS % STEP_MS
    while day >= START_MS and miss < 10:
        extra = fetch_defli_day(coin_id, (day + STEP_MS) // 1000 - 1)
        extra = [r for r in extra if abs(r[0] - day) <= STEP_MS]
        if extra:
            for r in extra:
                r[0] = day
            rows += extra
            miss = 0
        else:
            miss += 1
        day -= STEP_MS
        time.sleep(0.15)
    rows.sort(key=lambda r: r[0])
    return rows


def fill_holes(name: str, coin_id: str, out_dir: str):
    """DefiLlama chart 序列偶有缺日，用 historical 单点端点逐日补齐。"""
    path = os.path.join(out_dir, f"{name}_1d.csv")
    with open(path, newline="") as f:
        rows = list(csv.reader(f))[1:]
    rows = [[int(r[0]), r[2], r[3], r[4], r[5], r[6], int(r[0]) + STEP_MS - 1]
            for r in rows if r and r[0].isdigit()]
    present = {r[0] for r in rows}
    expected = set(range(START_MS, END_MS + 1, STEP_MS))
    missing = sorted(expected - present)
    if not missing:
        return
    added = 0
    for day_ms in missing:
        extra = fetch_defli_day(coin_id, (day_ms + STEP_MS) // 1000 - 1)
        extra = [r for r in extra if abs(r[0] - day_ms) <= STEP_MS]
        for r in extra:
            r[0] = day_ms
        if extra:
            rows += extra
            added += 1
        time.sleep(0.15)
    rows.sort(key=lambda r: r[0])
    write_csv(path, rows)
    if added:
        print(f"  补洞 {added}/{len(missing)} 天")


def write_csv(path: str, rows: list):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in rows:
            w.writerow([r[0], fmt_time(r[0]), r[1], r[2], r[3], r[4], r[5],
                        fmt_time(r[6])])


def read_rows(path: str) -> list:
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        rows = list(csv.reader(f))[1:]
    return [[int(r[0]), r[2], r[3], r[4], r[5], r[6], int(r[0]) + STEP_MS - 1]
            for r in rows if r and r[0].isdigit()]


def merge(base: list, extra: list) -> list:
    base_t = {r[0] for r in base}
    merged = base + [r for r in extra if r[0] not in base_t]
    merged.sort(key=lambda r: r[0])
    return merged


def main():
    out_dir = os.path.join("data", "top30_2024")
    os.makedirs(out_dir, exist_ok=True)
    print(f"2024-01-01 ~ 2024-12-31，共 {len(MIRROR) + len(GATE_PAIRS) + len(DEFLI_FULL) + len(DEFLI_PATCH)} 个数据源条目")

    for name, sym, rank in MIRROR:
        sys.stdout.write(f"[{rank:>2}] {name:<12} {sym} ")
        sys.stdout.flush()
        try:
            rows = fetch_mirror(sym)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    for name, pair, rank in GATE_PAIRS:
        sys.stdout.write(f"[{rank:>2}] {name:<12} Gate:{pair} ")
        sys.stdout.flush()
        try:
            rows = fetch_gate(pair)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
        except Exception as e:
            print(f"失败: {e}")

    for name, coin_id, rank, mode in DEFLI_FULL:
        sys.stdout.write(f"[{rank:>2}] {name:<12} DefiLlama:{mode} ")
        sys.stdout.flush()
        try:
            rows = (fetch_defli(coin_id) if mode == "chart"
                    else fetch_defli_daily_loop(coin_id))
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
            if mode == "chart":
                fill_holes(name, coin_id, out_dir)
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    for name, coin_id, rank in DEFLI_PATCH:
        sys.stdout.write(f"[{rank:>2}] {name:<12} DefiLlama 补前段 ")
        sys.stdout.flush()
        try:
            rows = fetch_defli(coin_id)
            merged = merge(read_rows(os.path.join(out_dir, f"{name}_1d.csv")), rows)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), merged)
            print(f"{len(rows):>4} 根  -> 合计 {len(merged)}")
            fill_holes(name, coin_id, out_dir)
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
