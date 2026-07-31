#!/usr/bin/env python3
"""从币安官方公开数据站批量下载 U 本位永续期货历史 K 线（月度+每日 zip）

数据源: https://data.binance.vision （官方行情归档，fapi 不可直连时的替代）
产物:   data/um_<SYMBOL>_<INTERVAL>.csv ，格式与 binance_kline.py 一致
        （先写原始 12 列，再调用 ensure_indicator_columns 补 rsi14/obv 列）

用法:
  python3 download_um_klines.py                       # BTCUSDT/ETHUSDT/BNBUSDT, 1h, 2024-01 起
  python3 download_um_klines.py BTCUSDT -i 4h --start 2025-01
"""

import argparse
import csv
import io
import os
import time
import urllib.request
import zipfile
from datetime import date, timedelta

from binance_kline import ensure_indicator_columns, fmt_time

BASE = "https://data.binance.vision/data/futures/um"


def fetch_zip_rows(symbol: str, interval: str, kind: str, stamp: str) -> list:
    """下载一个 zip 并解析出 K 线行，kind 为 monthly/daily，stamp 为 YYYY-MM 或 YYYY-MM-DD。
    返回统一 dict 列表；404 返回空列表。"""
    fname = f"{symbol}-{interval}-{stamp}.zip"
    url = f"{BASE}/{kind}/klines/{symbol}/{interval}/{fname}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=30) as resp:
                blob = resp.read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                print(f"  [skip] {fname}: 404 不存在")
                return []
            if attempt == 4:
                print(f"  [skip] {fname}: {e}")
                return []
        except Exception as e:
            if attempt == 4:
                print(f"  [skip] {fname}: {e}")
                return []
        print(f"  [retry] {fname} 第 {attempt + 1} 次失败，{min(2 ** attempt, 8)}s 后重试")
        time.sleep(min(2 ** attempt, 8))
    else:
        return []
    rows = []
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        with zf.open(zf.namelist()[0]) as f:
            text = io.TextIOWrapper(f, encoding="utf-8")
            for r in csv.reader(text):
                if not r or not r[0].isdigit():      # 跳过表头行
                    continue
                rows.append({"t": int(r[0]), "o": r[1], "h": r[2], "l": r[3],
                             "c": r[4], "v": r[5], "T": int(r[6]), "q": r[7],
                             "n": r[8], "V": r[9]})
    return rows


def month_stamps(start: date, end: date):
    """start~end 之间所有完整月份（不含 end 当月），YYYY-MM 列表。"""
    y, m = start.year, start.month
    while (y, m) < (end.year, end.month):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m > 12:
            y, m = y + 1, 1


def download(symbol: str, interval: str, start: date, out_dir: str = "data"):
    today = date.today()
    seen = {}
    # 1) 完整月份
    for stamp in month_stamps(start, today):
        rows = fetch_zip_rows(symbol, interval, "monthly", stamp)
        for k in rows:
            seen[k["t"]] = k
        print(f"[{symbol}] {stamp}: {len(rows)} 行")
    # 2) 当月每日（截至昨天，避开未完结的今天）
    d = today.replace(day=1)
    while d < today:
        rows = fetch_zip_rows(symbol, interval, "daily", d.isoformat())
        for k in rows:
            seen[k["t"]] = k
        d += timedelta(days=1)
    if d == today:
        print(f"[{symbol}] 当月每日数据已补齐至 {today - timedelta(days=1)}")

    klines = [seen[t] for t in sorted(seen)]
    if not klines:
        print(f"[{symbol}] 没有数据")
        return None
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, f"um_{symbol}_{interval}.csv")
    header = ["open_time_ms", "open_time", "open", "high", "low", "close", "volume",
              "close_time_ms", "close_time", "quote_volume", "trades", "taker_buy_volume"]
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for k in klines:
            w.writerow([k["t"], fmt_time(k["t"]), k["o"], k["h"], k["l"], k["c"], k["v"],
                        k["T"], fmt_time(k["T"]), k["q"], k["n"], k["V"]])
    ensure_indicator_columns(csv_path)   # 补 rsi14/obv 列
    print(f"[{symbol}] 共 {len(klines)} 根 -> {csv_path} "
          f"({fmt_time(klines[0]['t'])} ~ {fmt_time(klines[-1]['t'])})")
    return csv_path


def main():
    p = argparse.ArgumentParser(description="下载币安 U 本位永续期货历史 K 线（data.binance.vision）")
    p.add_argument("symbols", nargs="*", default=["BTCUSDT", "ETHUSDT", "BNBUSDT"])
    p.add_argument("-i", "--interval", default="1h")
    p.add_argument("--start", default="2024-01", help="起始月份 YYYY-MM，默认 2024-01")
    args = p.parse_args()

    y, m = args.start.split("-")
    start = date(int(y), int(m), 1)
    for symbol in args.symbols:
        download(symbol.upper(), args.interval, start)


if __name__ == "__main__":
    main()
