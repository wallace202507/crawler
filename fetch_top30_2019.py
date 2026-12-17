#!/usr/bin/env python3
"""拉取 2019-12-31 市值前30币种 2019 全年日线（币安镜像为主，Gate.io/DefiLlama 补缺口）

名单依据 CMC 2019-12 快照（捷克论文引 CMC 前20 + Wayback 2019-12-17 存档）+ CoinGecko
2019 年报交叉验证；稳定币 USDT/USDC 价格恒定不纳入。

数据源分工：
  币安镜像 USDT 对          多数币
  币安镜像 BTC 对 × BTCUSDT  XMR/DASH/ZEC/BAT/XEM（USDT 对缺年初）
  Gate.io                    LEO/HT/CRO 全年，XTZ 补 2019-01-01~09-23
  DefiLlama                  MKR 全年，BSV 补 2019-04-23~12-31（币安 04-22 下架 BSV）

用法: python3 fetch_top30_2019.py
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
START_MS = 1546300800000   # 2019-01-01T00:00:00Z
END_MS = 1577836799999     # 2019-12-31T23:59:59Z
STEP_MS = 86400000

# (输出文件名, 镜像交易对, 名次) —— USDT 对直接可用
MIRROR = [
    ("BTCUSDT", "BTCUSDT", 1), ("ETHUSDT", "ETHUSDT", 2),
    ("XRPUSDT", "XRPUSDT", 3), ("BCHUSDT", "BCHABCUSDT", 5),  # 2019 全年用 BCHABC 旧符号
    ("LTCUSDT", "LTCUSDT", 6), ("EOSUSDT", "EOSUSDT", 7),
    ("BNBUSDT", "BNBUSDT", 8), ("BSVUSDT", "BCHSVUSDT", 9),   # 仅到 04-22，尾部由 DefiLlama 补
    ("XLMUSDT", "XLMUSDT", 10), ("TRXUSDT", "TRXUSDT", 11),
    ("ADAUSDT", "ADAUSDT", 12), ("NEOUSDT", "NEOUSDT", 19),
    ("IOTAUSDT", "IOTAUSDT", 20), ("ETCUSDT", "ETCUSDT", 22),
    ("ONTUSDT", "ONTUSDT", 26), ("VETUSDT", "VETUSDT", 30),
    ("LINKUSDT", "LINKUSDT", 16), ("ATOMUSDT", "ATOMUSDT", 17),
    ("XMRUSDT", "XMRUSDT", 13), ("DASHUSDT", "DASHUSDT", 25),
    ("ZECUSDT", "ZECUSDT", 27), ("BATUSDT", "BATUSDT", 28),
    ("XTZUSDT", "XTZUSDT", 15),                              # 仅 09-24 起，头部由 Gate 补
]

# (输出文件名, BTC 交易对, 名次) —— USDT 对缺失，用 BTC 对换算
VIA_BTC = [
    ("XMRUSDT", "XMRBTC", 13), ("DASHUSDT", "DASHBTC", 25),
    ("ZECUSDT", "ZECBTC", 27), ("BATUSDT", "BATBTC", 28),
    ("XEMUSDT", "XEMBTC", 29),
]

# (输出文件名, Gate.io 交易对, 名次) —— 币安无此币种
GATE_PAIRS = [("LEOUSDT", "LEO_USDT", 14), ("HTUSDT", "HT_USDT", 18),
              ("CROUSDT", "CRO_USDT", 23)]

# (输出文件名, 镜像交易对, 名次) —— 与既有 CSV 拼接补尾部（BCHABC 止于 11-28，BCHUSDT 续）
MERGE_MIRROR = [("BCHUSDT", "BCHUSDT", 5)]

# (输出文件名, DefiLlama coin id, 起始时间, 名次) —— 币安 2019 无此数据
DEFLI_FULL = [("MKRUSDT", "coingecko:maker", 1546300800, 24)]
# (输出文件名, DefiLlama coin id, 补缺口起点, 名次) —— 与镜像数据拼接
DEFLI_PATCH = [("BSVUSDT", "coingecko:bitcoin-cash-sv", 1555977600, 9)]
# (输出文件名, Gate.io 交易对, 补缺口, 名次)
GATE_PATCH = [("XTZUSDT", "XTZ_USDT", None, 15)]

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
    """币安镜像取 2019 全年日线（一页即可）。"""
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


def fetch_defli(coin_id: str, start_s: int, span: int) -> list:
    """DefiLlama 日线，返回 7 字段行（o=h=l=c=当日价格，无成交量）。"""
    url = (f"{DEFLI_BASE}/chart/{coin_id}?start={start_s}&span={span}&period=1d")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                raw = json.loads(resp.read().decode())
            prices = raw["coins"][coin_id]["prices"]
            rows = []
            for p in prices:
                t = (p["timestamp"] - p["timestamp"] % 86400) * 1000  # 归到 UTC 零点
                px = f"{p['price']:.8g}"
                rows.append([t, px, px, px, px, 0, t + STEP_MS - 1])
            rows.sort(key=lambda r: r[0])
            # 同日多个点归整后时间戳相同，保留每日期最后一个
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
            # 归到当日零点；若取整落到窗口外（23:xx 的点），钳到最后一个交易日的零点
            t = (p["timestamp"] - p["timestamp"] % 86400) * 1000
            t = min(t, END_MS - END_MS % STEP_MS)
            px = f"{p['price']:.8g}"
            return [[t, px, px, px, px, 0, t + STEP_MS - 1]]
        except Exception as e:
            if attempt == 2:
                raise
            print(f"  [重试] {e}")
            time.sleep(2 * (attempt + 1))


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
    """extra 只取 base 覆盖范围之外的日期，按时间合并去重。"""
    base_t = {r[0] for r in base}
    merged = base + [r for r in extra if r[0] not in base_t]
    merged.sort(key=lambda r: r[0])
    return merged


def main():
    out_dir = os.path.join("data", "top30_2019")
    os.makedirs(out_dir, exist_ok=True)
    total = len(MIRROR) + len(VIA_BTC) + len(GATE_PAIRS) + len(DEFLI_FULL) + len(DEFLI_PATCH) + len(GATE_PATCH)
    print(f"2019-01-01 ~ 2019-12-31，共 {total} 个数据源条目")
    btc = {r[0]: float(r[4]) for r in fetch_mirror("BTCUSDT")}
    time.sleep(0.3)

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

    for name, sym, rank in VIA_BTC:
        sys.stdout.write(f"[{rank:>2}] {name:<12} {sym}×BTC ")
        sys.stdout.flush()
        try:
            conv = []
            for r in fetch_mirror(sym):
                if r[0] not in btc:
                    continue
                px = btc[r[0]]
                c = float(r[4]) * px
                conv.append([r[0], f"{float(r[1]) * px:.8g}",
                             f"{float(r[2]) * px:.8g}", f"{float(r[3]) * px:.8g}",
                             f"{c:.8g}", r[5], r[6]])
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), conv)
            print(f"{len(conv):>4} 根  {fmt_time(conv[0][0]) if conv else '-'}")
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

    for name, coin_id, start_s, rank in DEFLI_FULL:
        sys.stdout.write(f"[{rank:>2}] {name:<12} DefiLlama:{coin_id} ")
        sys.stdout.flush()
        try:
            rows = fetch_defli(coin_id, start_s, 366)
            # chart 端点缺 12-31 的点，从 historical 端点补
            if rows and rows[-1][0] < END_MS:
                extra = fetch_defli_day(coin_id, END_MS // 1000)
                rows = merge(rows, extra)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    for name, sym, rank in MERGE_MIRROR:
        sys.stdout.write(f"[{rank:>2}] {name:<12} {sym} 补尾部 ")
        sys.stdout.flush()
        try:
            rows = fetch_mirror(sym)
            merged = merge(read_rows(os.path.join(out_dir, f"{name}_1d.csv")), rows)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), merged)
            print(f"{len(rows):>4} 根  -> 合计 {len(merged)}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    # CRO: Gate 数据 2019-12-01 有一根 $0.0011 的坏点（真实价格区间 0.012~0.07），剔除
    cro_path = os.path.join(out_dir, "CROUSDT_1d.csv")
    cro = read_rows(cro_path)
    bad = [r for r in cro if float(r[4]) < 0.005]
    if bad:
        cro = [r for r in cro if float(r[4]) >= 0.005]
        write_csv(cro_path, cro)
        print(f"[23] CROUSDT      剔除坏点 {bad[0][1]} close={bad[0][4]} -> 剩 {len(cro)} 根")

    for name, coin_id, start_s, rank in DEFLI_PATCH:
        sys.stdout.write(f"[{rank:>2}] {name:<12} DefiLlama 补缺口 ")
        sys.stdout.flush()
        try:
            rows = fetch_defli(coin_id, start_s, 253)
            merged = merge(read_rows(os.path.join(out_dir, f"{name}_1d.csv")), rows)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), merged)
            print(f"{len(rows):>4} 根  -> 合计 {len(merged)}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    for name, pair, _, rank in GATE_PATCH:
        sys.stdout.write(f"[{rank:>2}] {name:<12} Gate 补缺口 ")
        sys.stdout.flush()
        try:
            rows = fetch_gate(pair)
            merged = merge(read_rows(os.path.join(out_dir, f"{name}_1d.csv")), rows)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), merged)
            print(f"{len(rows):>4} 根  -> 合计 {len(merged)}")
        except Exception as e:
            print(f"失败: {e}")


if __name__ == "__main__":
    main()
