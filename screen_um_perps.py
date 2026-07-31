#!/usr/bin/env python3
"""U 本位永续全品种筛查：按价格行为形态找 4h 持有 5 根期望为正的品种

口径（与 README 第四轮策略化核算一致）：
  形态 A 吞没回调 / 形态 B 低位 pin（定义见 pattern_stats.py），做多，
  信号收盘入场、持有 5 根出场、去重叠（持仓期跳过新信号）、费 0.08% 双边。
  通过条件：信号数 >= MIN_SIG 且 费后均值 > 0 且 跑赢自身基准 且 PF > 1.05。

流程：S3 列表取品种 -> 并发探活 -> 并发下载月度 4h（内存处理，不落盘）-> 逐品种核算。

注意：~500 品种 × 2 形态的多重比较，通过者中必有大量运气成分
（README 第六/七轮已演示），结果只作假设清单，不作交易依据。

用法:
  python3 screen_um_perps.py                 # 全量
  python3 screen_um_perps.py --limit 20      # 调试：只跑前 20 个品种
"""

import argparse
import csv
import io
import os
import statistics
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date

from pattern_stats import EMA_FAST, EMA_SLOW, PATTERNS, ema_series

BASE = "https://data.binance.vision/data/futures/um"
S3 = "https://s3.ap-northeast-1.amazonaws.com/data.binance.vision"
HOLD = 5
FEE_RT = 0.08          # 双边手续费 %
MIN_SIG = 40           # 最少信号数
MIN_BARS = 1000        # 最少 K 线数（约 5.5 个月 4h）
WORKERS = 8


# ---------------------------------------------------------------- 数据获取
def list_symbols():
    """S3 列表拿 UM 永续全部品种目录名。"""
    import re
    url = f"{S3}?list-type=2&delimiter=/&prefix=data/futures/um/daily/klines/"
    with urllib.request.urlopen(url, timeout=30) as r:
        text = r.read().decode()
    return sorted(re.findall(r"<Prefix>data/futures/um/daily/klines/([^/<]+)/</Prefix>", text))


def fetch_month(symbol, interval, stamp):
    """下载一个月度 zip -> list of (t,o,h,l,c,v)；404 返回 False， transient 失败返回 None。"""
    url = f"{BASE}/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{stamp}.zip"
    blob = None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                blob = resp.read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
            time.sleep(min(2 ** attempt, 8))
        except Exception:
            time.sleep(min(2 ** attempt, 8))
    if blob is None:
        return None
    rows = []
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        with zf.open(zf.namelist()[0]) as f:
            for r in csv.reader(io.TextIOWrapper(f, encoding="utf-8")):
                if r and r[0].isdigit():
                    rows.append((int(r[0]), float(r[1]), float(r[2]),
                                 float(r[3]), float(r[4]), float(r[5])))
    return rows


def month_stamps(start: date, end: date):
    y, m = start.year, start.month
    while (y, m) < (end.year, end.month):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m > 12:
            y, m = y + 1, 1


def download_symbol(symbol, interval, stamps, workers):
    """并发下载一个品种全部月份，transient 失败的月份串行补一次，合并去重排序。"""
    seen, failed = {}, []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_month, symbol, interval, s): s for s in stamps}
        for fut in as_completed(futs):
            rows = fut.result()
            if rows is None:
                failed.append(futs[fut])
            elif rows:
                for r in rows:
                    seen[r[0]] = r
    for s in failed:                     # 串行补抓 transient 失败的月份
        rows = fetch_month(symbol, interval, s)
        if rows:
            for r in rows:
                seen[r[0]] = r
        elif rows is None:
            print(f"  [warn] {symbol} {s} 多次失败，缺月")
    return [{"t": t, "o": v[1], "h": v[2], "l": v[3], "c": v[4], "v": v[5]}
            for t, v in sorted(seen.items())]


# ---------------------------------------------------------------- 核算
def screen_symbol(bars):
    """对一个品种核算两个形态，返回结果行列表（每形态一行，无信号则空）。"""
    if len(bars) < MIN_BARS:
        return []
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    base = [(bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100
            for i in range(len(bars) - HOLD)]
    base_net = statistics.mean(base) - FEE_RT
    out = []
    for pname, detector in PATTERNS.items():
        sig, next_free = [], -1
        for i in range(len(bars) - HOLD):
            if i < next_free:
                continue
            if detector(bars, i, ema_fast, ema_slow):
                sig.append(i)
                next_free = i + HOLD
        if len(sig) < MIN_SIG:
            continue
        gross = [(bars[i + HOLD]["c"] - bars[i]["c"]) / bars[i]["c"] * 100 for i in sig]
        net = [g - FEE_RT for g in gross]
        wins = [x for x in net if x > 0]
        losses = [x for x in net if x <= 0]
        pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) else float("inf")
        out.append({
            "pattern": pname, "n": len(net),
            "win": len(wins) / len(net) * 100,
            "gross_mean": statistics.mean(gross),
            "net_mean": statistics.mean(net),
            "net_median": statistics.median(net),
            "base_net": base_net, "pf": pf,
        })
    return out


# ---------------------------------------------------------------- 主流程
def main():
    p = argparse.ArgumentParser(description="UM 永续全品种价格行为形态筛查")
    p.add_argument("symbols", nargs="*", default=None,
                   help="指定品种（跳过列表与探活，结果写 _manual 文件）")
    p.add_argument("-i", "--interval", default="4h")
    p.add_argument("--start", default="2024-01")
    p.add_argument("--limit", type=int, default=0, help="只跑前 N 个品种（调试）")
    p.add_argument("--workers", type=int, default=WORKERS)
    args = p.parse_args()

    y, m = args.start.split("-")
    stamps = list(month_stamps(date(int(y), int(m), 1), date.today()))
    print(f"月份区间: {stamps[0]} ~ {stamps[-1]} ({len(stamps)} 个月)")

    if args.symbols:
        alive = [s.upper() for s in args.symbols]
    else:
        symbols = list_symbols()
        print(f"UM 品种目录: {len(symbols)} 个，探活中（{stamps[-1]} 月度）...")
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            alive = [s for s, ok in zip(symbols, ex.map(
                lambda s: bool(fetch_month(s, args.interval, stamps[-1])), symbols)) if ok]
        print(f"活品种: {len(alive)} 个")
    if args.limit:
        alive = alive[:args.limit]

    results, t0 = [], time.time()
    for k, sym in enumerate(alive, 1):
        bars = download_symbol(sym, args.interval, stamps, args.workers)
        for row in screen_symbol(bars):
            row["symbol"] = sym
            row["bars"] = len(bars)
            results.append(row)
        if k % 25 == 0 or k == len(alive):
            print(f"  进度 {k}/{len(alive)}  用时 {time.time() - t0:.0f}s")

    passed = [r for r in results
              if r["net_mean"] > 0 and r["net_mean"] > r["base_net"] and r["pf"] > 1.05]
    passed.sort(key=lambda r: -r["net_mean"])

    tag = "_manual" if args.symbols else ""
    out_path = os.path.join("data", f"screen_um_perps{tag}_{date.today():%Y%m%d}.csv")
    with open(out_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["symbol", "pattern", "n", "win", "gross_mean",
                                          "net_mean", "net_median", "base_net", "pf", "bars"])
        w.writeheader()
        for r in sorted(results, key=lambda r: (r["symbol"], r["pattern"])):
            w.writerow(r)
    print(f"\n全部核算结果 -> {out_path} ({len(results)} 行)")

    print(f"\n=== 期望为正清单（费后均值>0 且 跑赢基准 且 PF>1.05，共 {len(passed)} 条）===")
    print(f"{'品种':<16}{'形态':<18}{'n':>5} {'胜率':>6} {'毛均值':>8} "
          f"{'费后均值':>8} {'基准':>7} {'PF':>6}")
    for r in passed:
        print(f"{r['symbol']:<16}{r['pattern']:<18}{r['n']:>5} "
              f"{r['win']:>5.1f}% {r['gross_mean']:>+7.3f}% {r['net_mean']:>+7.3f}% "
              f"{r['base_net']:>+6.3f}% {r['pf']:>5.2f}")


if __name__ == "__main__":
    main()
