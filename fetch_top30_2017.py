#!/usr/bin/env python3
"""拉取 2017-12-31 市值前30币种 2017 全年日线

名单依据 Datawrapper 2017-12-31 年末市值榜 + Wayback 2018-01 CMC 存档 +
CoinGecko Q1-2018 报告交叉验证；稳定币 USDT 不纳入。第 26-30 名边界
（BNB/STRAT/ARK/DGB/DCR vs SALT/VEN/VTC）各来源有分歧，按年末市值重建取值。

2017 数据源组合（币安 2017-07-14 才上线，USDT 对 08-17 才有）：
  mirror  币安镜像 USDT 对直取（2017-08 起，真实 OHLC 蜡烛）
  btc     币安镜像 BTC 对 × BTCUSDT 换算（2017-08 起上市币种）
  defli   DefiLlama chart（CoinGecko 2017 数据，仅收盘价，补前段/全年）

先处理者优先：镜像蜡烛段优先，DefiLlama 收盘线补缺口。

用法: python3 fetch_top30_2017.py
"""

import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

REST_BASE = "https://data-api.binance.vision"
DEFLI_BASE = "https://coins.llama.fi"
START_MS = 1483228800000   # 2017-01-01T00:00:00Z
END_MS = 1514764799999     # 2017-12-31T23:59:59Z
STEP_MS = 86400000

# (输出名, 名次, [(来源, 参数), ...])
COINS = {
    "BTCUSDT": (1, [("mirror", "BTCUSDT"), ("defli", "coingecko:bitcoin")]),
    "XRPUSDT": (2, [("btc", "XRPBTC"), ("defli", "coingecko:ripple")]),
    "ETHUSDT": (3, [("mirror", "ETHUSDT"), ("defli", "coingecko:ethereum")]),
    "BCHUSDT": (4, [("btc", "BCCBTC"), ("defli", "coingecko:bitcoin-cash")]),
    "ADAUSDT": (5, [("btc", "ADABTC"), ("defli", "coingecko:cardano")]),
    "LTCUSDT": (6, [("mirror", "LTCUSDT"), ("defli", "coingecko:litecoin")]),
    "XLMUSDT": (7, [("btc", "XLMBTC"), ("defli", "coingecko:stellar")]),
    "IOTAUSDT": (8, [("btc", "IOTABTC"), ("defli", "coingecko:iota")]),
    "XEMUSDT": (9, [("defli", "coingecko:nem")]),
    "DASHUSDT": (10, [("btc", "DASHBTC"), ("defli", "coingecko:dash")]),
    "BTGUSDT": (11, [("btc", "BTGBTC"), ("defli", "coingecko:bitcoin-gold")]),
    "XMRUSDT": (12, [("btc", "XMRBTC"), ("defli", "coingecko:monero")]),
    "EOSUSDT": (13, [("btc", "EOSBTC"), ("defli", "coingecko:eos")]),
    "NEOUSDT": (14, [("btc", "NEOBTC"), ("defli", "coingecko:neo")]),
    "ICXUSDT": (15, [("defli", "coingecko:icon")]),
    "QTUMUSDT": (16, [("btc", "QTUMBTC"), ("defli", "coingecko:qtum")]),
    "LSKUSDT": (17, [("btc", "LSKBTC"), ("defli", "coingecko:lisk")]),
    "NANOUSDT": (18, [("defli", "coingecko:nano")]),
    "XVGUSDT": (19, [("defli", "coingecko:verge")]),
    "ETCUSDT": (20, [("btc", "ETCBTC"), ("defli", "coingecko:ethereum-classic")]),
    "OMGUSDT": (21, [("btc", "OMGBTC"), ("defli", "coingecko:omisego")]),
    "TRXUSDT": (22, [("btc", "TRXBTC"), ("defli", "coingecko:tron")]),
    "ZECUSDT": (23, [("btc", "ZECBTC"), ("defli", "coingecko:zcash")]),
    "BTSUSDT": (24, [("defli", "coingecko:bitshares")]),
    "WAVESUSDT": (25, [("btc", "WAVESBTC"), ("defli", "coingecko:waves")]),
    "BNBUSDT": (26, [("mirror", "BNBUSDT"), ("defli", "coingecko:binancecoin")]),
    "STRATUSDT": (27, [("defli", "coingecko:stratis")]),
    "ARKUSDT": (28, [("defli", "coingecko:ark")]),
    "DGBUSDT": (29, [("defli", "coingecko:digibyte")]),
    "DCRUSDT": (30, [("defli", "coingecko:decred")]),
}

CSV_HEADER = ["open_time_ms", "open_time", "open", "high", "low", "close",
              "volume", "close_time"]


def fmt_time(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def http_json(url: str):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  [重试] {e}")
            time.sleep(2 * (attempt + 1))


def fetch_mirror(symbol: str) -> dict:
    """镜像 USDT 对日线 → {t: 7字段行}，仅窗口内。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1d"
           f"&startTime={START_MS}&limit=1000")
    out = {}
    for r in http_json(url):
        if START_MS <= r[0] <= END_MS:
            out[r[0]] = [r[0], r[1], r[2], r[3], r[4], r[5], r[6]]
    return out


def fetch_btc_conv(symbol: str, btc: dict) -> dict:
    """BTC 对 × BTCUSDT 换算 → {t: 7字段行}。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1d"
           f"&startTime={START_MS}&limit=1000")
    out = {}
    for r in http_json(url):
        if START_MS <= r[0] <= END_MS and r[0] in btc:
            px = btc[r[0]]
            c = float(r[4]) * px
            out[r[0]] = [r[0], f"{float(r[1]) * px:.8g}",
                         f"{float(r[2]) * px:.8g}",
                         f"{float(r[3]) * px:.8g}",
                         f"{c:.8g}", r[5], r[6]]
    return out


def fetch_defli(coin_id: str) -> dict:
    """DefiLlama chart 全年 → {t: 7字段行}，仅收盘价。"""
    url = (f"{DEFLI_BASE}/chart/{coin_id}?start={START_MS // 1000}"
           f"&span=368&period=1d")
    try:
        raw = http_json(url)
        prices = raw["coins"][coin_id]["prices"]
    except (KeyError, TypeError):
        return {}
    out = {}
    for p in prices:
        t = (p["timestamp"] - p["timestamp"] % 86400) * 1000
        if START_MS <= t <= END_MS:
            px = f"{p['price']:.8g}"
            out[t] = [t, px, px, px, px, 0, t + STEP_MS - 1]
    return out


def fetch_defli_day(coin_id: str, ts_s: int) -> list:
    """DefiLlama historical 端点取单日价格，返回 7 字段行（可能为空）。"""
    url = f"{DEFLI_BASE}/prices/historical/{ts_s}/{coin_id}"
    for attempt in range(3):
        try:
            raw = http_json(url)
            p = raw["coins"].get(coin_id)
            if not p:
                return []
            t = (p["timestamp"] - p["timestamp"] % 86400) * 1000
            t = min(t, END_MS - END_MS % STEP_MS)
            px = f"{p['price']:.8g}"
            return [[t, px, px, px, px, 0, t + STEP_MS - 1]]
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def fill_holes(name: str, coin_id: str, out_dir: str):
    """DefiLlama chart 序列缺日，用 historical 单点端点逐日补齐。"""
    path = os.path.join(out_dir, f"{name}_1d.csv")
    with open(path, newline="") as f:
        rows = list(csv.reader(f))[1:]
    rows = [[int(r[0]), r[2], r[3], r[4], r[5], r[6], int(r[0]) + STEP_MS - 1]
            for r in rows if r and r[0].isdigit()]
    present = {r[0] for r in rows}
    missing = [m for m in range(START_MS, END_MS + 1, STEP_MS)
               if m not in present]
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


def main():
    out_dir = os.path.join("data", "top30_2017")
    os.makedirs(out_dir, exist_ok=True)
    print(f"2017-01-01 ~ 2017-12-31，共 {len(COINS)} 个币种")
    btc = {r[0]: float(r[4]) for r in fetch_mirror("BTCUSDT").values()}

    for name, (rank, recipe) in sorted(COINS.items(), key=lambda kv: kv[1][0]):
        merged = {}
        for kind, src in recipe:
            if kind == "mirror":
                rows = fetch_mirror(src)
            elif kind == "btc":
                rows = fetch_btc_conv(src, btc)
            elif kind == "defli":
                rows = fetch_defli(src)
            for t, r in rows.items():
                merged.setdefault(t, r)      # 先处理者优先（蜡烛优先于收盘线）
            time.sleep(0.2)
        rows = [merged[t] for t in sorted(merged)]
        write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
        if rows:
            print(f"[{rank:>2}] {name:<12} {len(rows):>3} 根  "
                  f"{fmt_time(rows[0][0])} ~ {fmt_time(rows[-1][0])}")
        else:
            print(f"[{rank:>2}] {name:<12} 无数据!")
        for kind, src in recipe:
            if kind == "defli":
                fill_holes(name, src, out_dir)
                break


if __name__ == "__main__":
    main()
