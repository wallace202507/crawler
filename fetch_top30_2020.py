#!/usr/bin/env python3
"""拉取 2020-12-31 市值前30币种 2020 全年日线（币安镜像为主，Gate.io/DefiLlama 补缺口）

名单依据 CoinGecko 2020 年报（ForkLog/CoinPost/163 译文）+ 2020-09-01 CMC 法庭存档
交叉验证；稳定币 USDT/USDC/BUSD/DAI 价格恒定不纳入。第 29-30 名边界（SNX vs
SOL/IOTA/YFI）各来源有分歧，按市值重建取 SNX。

数据源分工：
  币安镜像 USDT 对          多数币（DOT/FIL/UNI 自各自上市日起）
  Gate.io                    LEO/CRO 全年
  DefiLlama                  BSV 全年（币安 2019-04 已下架）；AAVE/SNX 补上市前段

用法: python3 fetch_top30_2020.py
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
START_MS = 1577836800000   # 2020-01-01T00:00:00Z
END_MS = 1609459199999     # 2020-12-31T23:59:59Z
STEP_MS = 86400000

# (输出文件名, 镜像交易对, 名次) —— USDT 对直接可用
MIRROR = [
    ("BTCUSDT", "BTCUSDT", 1), ("ETHUSDT", "ETHUSDT", 2),
    ("XRPUSDT", "XRPUSDT", 4), ("LTCUSDT", "LTCUSDT", 5),
    ("DOTUSDT", "DOTUSDT", 6), ("BCHUSDT", "BCHUSDT", 7),
    ("ADAUSDT", "ADAUSDT", 8), ("BNBUSDT", "BNBUSDT", 9),
    ("LINKUSDT", "LINKUSDT", 10), ("XLMUSDT", "XLMUSDT", 13),
    ("XMRUSDT", "XMRUSDT", 14), ("EOSUSDT", "EOSUSDT", 15),
    ("TRXUSDT", "TRXUSDT", 16), ("FILUSDT", "FILUSDT", 17),
    ("XTZUSDT", "XTZUSDT", 19), ("THETAUSDT", "THETAUSDT", 20),
    ("UNIUSDT", "UNIUSDT", 21), ("ATOMUSDT", "ATOMUSDT", 22),
    ("VETUSDT", "VETUSDT", 25), ("AAVEUSDT", "AAVEUSDT", 26),
    ("NEOUSDT", "NEOUSDT", 27), ("DASHUSDT", "DASHUSDT", 28),
    ("SNXUSDT", "SNXUSDT", 30),
]

# (输出文件名, Gate.io 交易对, 名次) —— 币安无此币种
GATE_PAIRS = [("CROUSDT", "CRO_USDT", 18), ("LEOUSDT", "LEO_USDT", 24)]

# (输出文件名, DefiLlama coin id, 名次) —— 币安 2020 无此数据（BSV 已下架）
DEFLI_FULL = [("BSVUSDT", "coingecko:bitcoin-cash-sv", 12)]
# (输出文件名, DefiLlama coin id, 名次) —— 补 USDT 对上市前的缺口
DEFLI_PATCH = [("AAVEUSDT", "coingecko:aave", 26),
               ("SNXUSDT", "coingecko:havven", 30)]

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
    """币安镜像取 2020 全年日线（一页即可）。"""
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


def fill_holes(name: str, coin_id: str, out_dir: str):
    """DefiLlama chart 序列偶有缺日，用 historical 单点端点逐日补齐。"""
    path = os.path.join(out_dir, f"{name}_1d.csv")
    rows = read_rows(path)
    present = {r[0] for r in rows}
    expected = set(range(START_MS, END_MS + 1, STEP_MS))
    missing = sorted(expected - present)
    if not missing:
        return
    added = 0
    for day_ms in missing:
        # 端点语义是"≤该时刻的最新价"，查当日 23:59 才能拿到当天价格
        extra = fetch_defli_day(coin_id, (day_ms + STEP_MS) // 1000 - 1)
        # 端点存储的日期可能落在相邻日零点，±1 天内都吸附到目标日
        extra = [r for r in extra if abs(r[0] - day_ms) <= STEP_MS]
        for r in extra:
            r[0] = day_ms
        if extra:
            rows += extra
            added += 1
        time.sleep(0.2)
    rows.sort(key=lambda r: r[0])
    write_csv(path, rows)
    if added:
        print(f"  补洞 {added}/{len(missing)} 天")


def main():
    out_dir = os.path.join("data", "top30_2020")
    os.makedirs(out_dir, exist_ok=True)
    print(f"2020-01-01 ~ 2020-12-31，共 {len(MIRROR) + len(GATE_PAIRS) + len(DEFLI_FULL) + len(DEFLI_PATCH)} 个数据源条目")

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

    for name, coin_id, rank in DEFLI_FULL:
        sys.stdout.write(f"[{rank:>2}] {name:<12} DefiLlama:{coin_id} ")
        sys.stdout.flush()
        try:
            rows = fetch_defli(coin_id, START_MS // 1000, 367)
            if rows and rows[-1][0] < END_MS:      # chart 端点可能缺 12-31
                rows = merge(rows, fetch_defli_day(coin_id, END_MS // 1000))
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    for name, coin_id, rank in DEFLI_PATCH:
        sys.stdout.write(f"[{rank:>2}] {name:<12} DefiLlama 补缺口 ")
        sys.stdout.flush()
        try:
            rows = fetch_defli(coin_id, START_MS // 1000, 367)
            merged = merge(read_rows(os.path.join(out_dir, f"{name}_1d.csv")), rows)
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), merged)
            print(f"{len(rows):>4} 根  -> 合计 {len(merged)}")
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)

    # DefiLlama chart 序列有缺日，逐日补洞（AAVE 仅 10-05 起为有意截断，不补）
    for name, coin_id, rank in [(n, c, r) for n, c, r in DEFLI_FULL + DEFLI_PATCH
                                if n != "AAVEUSDT"]:
        sys.stdout.write(f"[{rank:>2}] {name:<12} 补缺日 ")
        sys.stdout.flush()
        try:
            fill_holes(name, coin_id, out_dir)
        except Exception as e:
            print(f"失败: {e}")


if __name__ == "__main__":
    main()
