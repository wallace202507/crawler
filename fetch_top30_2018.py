#!/usr/bin/env python3
"""拉取 2018-12-31 市值前30币种 2018 全年日线

名单依据 CMC 2018-12-30 历史快照（前10直接确认）+ CoinGecko 2018 年报（top30 平均
-78.85%，DOGE #27）交叉验证；稳定币 USDT/USDC/TUSD 价格恒定不纳入。第 25-30 名边界
（OMG/WAVES/QTUM/DCR vs ICX/ZRX/LSK）各来源有分歧，按年末市值重建取值。

2018 数据源组合（USDT 对当年多为年中才上市）：
  mirror  币安镜像 USDT 对直取
  btc     币安镜像 BTC 对 × BTCUSDT 收盘换算（补 USDT 对上市前的缺口）
  ven     VENBTC × BTCUSDT / 100（VET 前身 VEN，2018-08 换币 1 VEN = 100 VET）
  gate    Gate.io
  defli   DefiLlama chart 端点（补币安/Gate 均无的时段）

用法: python3 fetch_top30_2018.py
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
START_MS = 1514764800000   # 2018-01-01T00:00:00Z
END_MS = 1546300799999     # 2018-12-31T23:59:59Z
STEP_MS = 86400000

# (输出名, 名次, [(来源, 参数), ...]) —— 按序处理，后源只补前源缺失的日期
COINS = {
    "BTCUSDT": (1, [("mirror", "BTCUSDT")]),
    "XRPUSDT": (2, [("mirror", "XRPUSDT"), ("btc", "XRPBTC")]),
    "ETHUSDT": (3, [("mirror", "ETHUSDT")]),
    "BCHUSDT": (4, [("mirror", "BCCUSDT"), ("mirror", "BCHABCUSDT")]),
    "EOSUSDT": (5, [("mirror", "EOSUSDT"), ("btc", "EOSBTC")]),
    "XLMUSDT": (6, [("mirror", "XLMUSDT"), ("btc", "XLMBTC")]),
    "LTCUSDT": (7, [("mirror", "LTCUSDT")]),
    "TRXUSDT": (9, [("mirror", "TRXUSDT"), ("btc", "TRXBTC")]),
    "ADAUSDT": (10, [("mirror", "ADAUSDT"), ("btc", "ADABTC")]),
    "BSVUSDT": (11, [("mirror", "BCHSVUSDT")]),
    "BNBUSDT": (12, [("mirror", "BNBUSDT")]),
    "XMRUSDT": (13, [("btc", "XMRBTC")]),
    "IOTAUSDT": (14, [("mirror", "IOTAUSDT"), ("btc", "IOTABTC")]),
    "DASHUSDT": (15, [("btc", "DASHBTC")]),
    "NEOUSDT": (16, [("mirror", "NEOUSDT")]),
    "ETCUSDT": (17, [("mirror", "ETCUSDT"), ("btc", "ETCBTC")]),
    "XEMUSDT": (18, [("btc", "XEMBTC"), ("defli", "coingecko:nem")]),
    "ZECUSDT": (19, [("btc", "ZECBTC")]),
    "ONTUSDT": (20, [("mirror", "ONTUSDT"), ("btc", "ONTBTC")]),
    "XTZUSDT": (21, [("defli", "coingecko:tezos")]),
    "MKRUSDT": (22, [("defli", "coingecko:maker")]),
    "DOGEUSDT": (23, [("gate", "DOGE_USDT")]),
    "VETUSDT": (24, [("ven", "VENBTC"), ("mirror", "VETUSDT")]),
    "OMGUSDT": (25, [("btc", "OMGBTC")]),
    "WAVESUSDT": (26, [("btc", "WAVESBTC")]),
    "QTUMUSDT": (27, [("mirror", "QTUMUSDT"), ("btc", "QTUMBTC")]),
    "DCRUSDT": (28, [("defli", "coingecko:decred")]),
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
    """镜像日线 → {t: 7字段行}，仅窗口内。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1d"
           f"&startTime={START_MS}&limit=1000")
    out = {}
    for r in http_json(url):
        if START_MS <= r[0] <= END_MS:
            out[r[0]] = [r[0], r[1], r[2], r[3], r[4], r[5], r[6]]
    return out


def fetch_btc_conv(symbol: str, btc: dict, scale: float = 1.0) -> dict:
    """BTC 对 × BTCUSDT 换算 → {t: 7字段行}。scale=1/100 用于 VEN→VET。"""
    url = (f"{REST_BASE}/api/v3/klines?symbol={symbol}&interval=1d"
           f"&startTime={START_MS}&limit=1000")
    out = {}
    for r in http_json(url):
        if START_MS <= r[0] <= END_MS and r[0] in btc:
            px = btc[r[0]]
            c = float(r[4]) * px * scale
            out[r[0]] = [r[0], f"{float(r[1]) * px * scale:.8g}",
                         f"{float(r[2]) * px * scale:.8g}",
                         f"{float(r[3]) * px * scale:.8g}",
                         f"{c:.8g}", r[5], r[6]]
    return out


def fetch_gate(pair: str) -> dict:
    """Gate 日线（200 天分块）→ {t: 7字段行}。"""
    out, cur = {}, START_MS // 1000
    while cur <= END_MS // 1000:
        url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
               f"&interval=1d&from={cur}&to={cur + 200 * 86400 - 1}")
        raw = http_json(url)
        if not isinstance(raw, list):
            break
        for r in raw:
            t = int(r[0]) * 1000
            if START_MS <= t <= END_MS:
                # Gate 行: [t, quote_vol, close, high, low, open, base_vol]
                out[t] = [t, r[5], r[3], r[4], r[2], r[6], t + STEP_MS - 1]
        cur += 200 * 86400
        time.sleep(0.2)
    return out


def fetch_defli(coin_id: str) -> dict:
    """DefiLlama chart 全年（500 点上限内）→ {t: 7字段行}，仅收盘价。"""
    url = (f"{DEFLI_BASE}/chart/{coin_id}?start={START_MS // 1000}"
           f"&span=368&period=1d")
    raw = http_json(url)
    prices = raw["coins"][coin_id]["prices"]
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
            # 归到当日零点；若取整落到窗口外（23:xx 的点），钳到最后一个交易日的零点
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
        # 端点语义是"≤该时刻的最新价"，查当日 23:59；返回点可能落相邻日零点，±1 天吸附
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
    out_dir = os.path.join("data", "top30_2018")
    os.makedirs(out_dir, exist_ok=True)
    print(f"2018-01-01 ~ 2018-12-31，共 {len(COINS)} 个币种")
    btc = {r[0]: float(r[4]) for r in fetch_mirror("BTCUSDT").values()}

    for name, (rank, recipe) in sorted(COINS.items(), key=lambda kv: kv[1][0]):
        merged = {}
        for kind, src in recipe:
            if kind == "mirror":
                rows = fetch_mirror(src)
            elif kind == "btc":
                rows = fetch_btc_conv(src, btc)
            elif kind == "ven":
                rows = fetch_btc_conv(src, btc, scale=0.01)   # 1 VEN = 100 VET
            elif kind == "gate":
                rows = fetch_gate(src)
            elif kind == "defli":
                rows = fetch_defli(src)
            for t, r in rows.items():
                merged.setdefault(t, r)      # 先处理者优先（镜像优先于换算）
            time.sleep(0.2)
        rows = [merged[t] for t in sorted(merged)]
        write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
        print(f"[{rank:>2}] {name:<12} {len(rows):>3} 根  "
              f"{fmt_time(rows[0][0]) if rows else '-'} ~ "
              f"{fmt_time(rows[-1][0]) if rows else '-'}")
        # DefiLlama 来源的币逐日补洞
        for kind, src in recipe:
            if kind == "defli":
                fill_holes(name, src, out_dir)
                break


if __name__ == "__main__":
    main()
