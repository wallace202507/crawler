#!/usr/bin/env python3
"""拉取 2023-12-31 市值前30币种 2023 全年日线（币安镜像为主，Gate.io/DefiLlama 补）

名单依据 CMC 2023-12-31 历史快照（前11名）+ CoinGecko 2023 年报（新进 ICP/NEAR/OP/INJ，
跌出 HBAR/XMR/BUSD/TUSD）交叉验证；稳定币 USDT/USDC/DAI 与 WBTC 不纳入。
第 26-30 名边界（INJ/OKB/OP/ETC/FIL/XMR）各来源有分歧，按年末市值重建取值。

数据源分工：
  币安镜像 USDT 对  23 个币
  Gate.io            LEO/OKB（币安无此币种）
  DefiLlama          TON（币安 2024-08 才上市，2023 无数据）

用法: python3 fetch_top30_2023.py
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
START_MS = 1672531200000   # 2023-01-01T00:00:00Z
END_MS = 1704067199999     # 2023-12-31T23:59:59Z
STEP_MS = 86400000

# (输出文件名, 镜像交易对, 名次)
MIRROR = [
    ("BTCUSDT", "BTCUSDT", 1), ("ETHUSDT", "ETHUSDT", 2),
    ("BNBUSDT", "BNBUSDT", 4), ("SOLUSDT", "SOLUSDT", 5),
    ("XRPUSDT", "XRPUSDT", 6), ("ADAUSDT", "ADAUSDT", 8),
    ("AVAXUSDT", "AVAXUSDT", 9), ("DOGEUSDT", "DOGEUSDT", 10),
    ("TRXUSDT", "TRXUSDT", 11), ("DOTUSDT", "DOTUSDT", 12),
    ("LINKUSDT", "LINKUSDT", 13), ("MATICUSDT", "MATICUSDT", 14),
    ("SHIBUSDT", "SHIBUSDT", 16), ("LTCUSDT", "LTCUSDT", 18),
    ("ICPUSDT", "ICPUSDT", 19), ("BCHUSDT", "BCHUSDT", 20),
    ("UNIUSDT", "UNIUSDT", 21), ("ATOMUSDT", "ATOMUSDT", 22),
    ("XLMUSDT", "XLMUSDT", 23), ("NEARUSDT", "NEARUSDT", 24),
    ("INJUSDT", "INJUSDT", 26), ("OPUSDT", "OPUSDT", 28),
    ("FILUSDT", "FILUSDT", 29),
]

# (输出文件名, Gate.io 交易对, 名次)
GATE_PAIRS = [("LEOUSDT", "LEO_USDT", 25), ("OKBUSDT", "OKB_USDT", 27)]

# (输出文件名, DefiLlama coin id, 名次)
DEFLI_FULL = [("TONUSDT", "coingecko:the-open-network", 15)]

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


def write_csv(path: str, rows: list):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for r in rows:
            w.writerow([r[0], fmt_time(r[0]), r[1], r[2], r[3], r[4], r[5],
                        fmt_time(r[6])])


def main():
    out_dir = os.path.join("data", "top30_2023")
    os.makedirs(out_dir, exist_ok=True)
    print(f"2023-01-01 ~ 2023-12-31，共 {len(MIRROR) + len(GATE_PAIRS) + len(DEFLI_FULL)} 个币种")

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
                rows = sorted({r[0]: r for r in rows + fetch_defli_day(
                    coin_id, END_MS // 1000)}.values())
            write_csv(os.path.join(out_dir, f"{name}_1d.csv"), rows)
            print(f"{len(rows):>4} 根  {fmt_time(rows[0][0]) if rows else '-'}")
            fill_holes(name, coin_id, out_dir)
        except Exception as e:
            print(f"失败: {e}")
        time.sleep(0.3)


if __name__ == "__main__":
    main()
