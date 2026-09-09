#!/usr/bin/env python3
"""山寨币大涨结构分析：用 data/um_*_1d.csv 日 K 数据刻画本轮山寨行情

回答四个问题（全部基于行情数据本身，不涉及新闻面）：
  1) 涨了多少、从什么时候开始涨（定位拐点）
  2) 是 BTC 带动的普涨，还是山寨独立走强（相对强度 / 资金轮动）
  3) 宽度与领涨结构：哪些板块/品种在带节奏
  4) 量能与情绪：成交量是否放大、RSI 是否过热

用法: python3 alt_rally_scan.py [--days 45]
"""

import argparse
import csv
import glob
import math
import os
import sys
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DATA_GLOB = "data/um_*_1d.csv"
MAJORS = {"BTCUSDT"}   # 除 BTC 外都算山寨（ETH/BNB 计入山寨截面）


def load(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if not r["close"]:
                continue
            rows.append({
                "date": r["open_time"][:10],
                "close": float(r["close"]),
                "qv": float(r["quote_volume"] or 0),
                "rsi": float(r["rsi14"]) if r.get("rsi14") else None,
            })
    return rows


def pct(a, b):
    return (a / b - 1) * 100 if b else float("nan")


def ret_over(rows, n):
    """最近 n 根收盘价收益 %（n 根前收盘 -> 最新收盘）。"""
    if len(rows) < n + 1:
        return float("nan")
    return pct(rows[-1]["close"], rows[-1 - n]["close"])


def median(xs):
    xs = sorted(x for x in xs if not math.isnan(x))
    n = len(xs)
    if n == 0:
        return float("nan")
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def fmt(x, w=8, d=2, suffix=""):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return " " * (w - len(suffix)) + suffix
    return f"{x:{w}.{d}f}{suffix}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=45, help="逐日明细表回看天数")
    args = ap.parse_args()

    data = {}
    for path in sorted(glob.glob(DATA_GLOB)):
        sym = os.path.basename(path)[3:-7]        # um_XXX_1d.csv
        rows = load(path)
        if not rows:
            continue
        # 剔除已下架/冻结品种（近7天成交额全为 0，如 MKR）
        if all(r["qv"] == 0 for r in rows[-7:]):
            print(f"[剔除] {sym} 近7天零成交（已下架/冻结）")
            continue
        data[sym] = rows

    if "BTCUSDT" not in data:
        raise SystemExit("缺 BTCUSDT 数据")
    btc = data["BTCUSDT"]
    last_date = btc[-1]["date"]
    alts = {s: r for s, r in data.items() if s not in MAJORS and s != "BTCUSDT"}
    # 只保留与 BTC 同步更新到最新日期的品种（剔除已下架/停滞）
    alts = {s: r for s, r in alts.items() if r[-1]["date"] == last_date}
    print(f"数据截至 {last_date}，品种数 {len(data)}（山寨 {len(alts)}）\n")

    # ---------- 1) 区间收益总览 ----------
    windows = [("7d", 7), ("14d", 14), ("30d", 30), ("60d", 60), ("90d", 90)]
    print("== 区间收益（%，U本位永续日K收盘）==")
    print(f"{'品种':<12}" + "".join(f"{name:>9}" for name, _ in windows) +
          f"{'RSI14':>8}{'量比*':>7}")
    stats = {}
    for sym in data:
        rows = data[sym]
        rets = {name: ret_over(rows, n) for name, n in windows}
        # 量比：近7日日均成交额 / 之前60日日均成交额
        recent = [r["qv"] for r in rows[-7:]]
        prior = [r["qv"] for r in rows[-67:-7]]
        vol_ratio = (sum(recent) / len(recent)) / (sum(prior) / len(prior)) if prior and sum(prior) > 0 else float("nan")
        rsi = rows[-1]["rsi"]
        stats[sym] = {**rets, "rsi": rsi, "vol_ratio": vol_ratio}
    for sym in ["BTCUSDT"] + sorted(alts):
        tag = "" if sym != "BTCUSDT" else "  <-- 基准"
        print(f"{sym:<12}" + "".join(fmt(stats[sym][n], 9) for n, _ in windows) +
              fmt(stats[sym]["rsi"], 8, 1) + fmt(stats[sym]["vol_ratio"], 7, 2) + tag)

    alt_rets = {name: [stats[s][name] for s in alts if not math.isnan(stats[s][name])]
                for name, _ in windows}
    print("\n== 山寨截面汇总 ==")
    print(f"{'窗口':<6}{'中位数':>9}{'上涨占比':>10}{'跑赢BTC占比':>12}{'BTC收益':>9}")
    for name, _ in windows:
        xs = alt_rets[name]
        n_up = sum(1 for x in xs if x > 0)
        n_beat = sum(1 for x in xs if x > stats["BTCUSDT"][name])
        print(f"{name:<6}{fmt(median(xs), 9)}{n_up / len(xs) * 100:>9.0f}%"
              f"{n_beat / len(xs) * 100:>11.0f}%{fmt(stats['BTCUSDT'][name], 9)}")

    # ---------- 2) 逐日明细：定位拐点 ----------
    # 对齐到 BTC 的日期轴
    idx = {r["date"]: i for i, r in enumerate(btc)}
    alt_by_date = {}
    for s, rows in alts.items():
        for i in range(1, len(rows)):
            alt_by_date.setdefault(rows[i]["date"], []).append(
                pct(rows[i]["close"], rows[i - 1]["close"]))
    print(f"\n== 近 {args.days} 天逐日：BTC vs 山寨中位数 vs 宽度 ==")
    print(f"{'日期':<12}{'BTC日收益':>10}{'山寨中位':>9}{'上涨占比':>9}{'山寨>BTC':>9}  备注")
    days = [r for r in btc if r["date"] in alt_by_date][-args.days:]
    for r in days:
        d = r["date"]
        i = idx[d]
        bret = pct(btc[i]["close"], btc[i - 1]["close"]) if i > 0 else float("nan")
        xs = alt_by_date[d]
        med = median(xs)
        up = sum(1 for x in xs if x > 0) / len(xs) * 100
        beat = sum(1 for x in xs if x > bret) / len(xs) * 100
        note = ""
        if beat >= 70 and med > 1:
            note = "<-- 山寨强势日"
        elif bret < -2 and med < bret:
            note = "<-- 山寨领跌"
        print(f"{d:<12}{fmt(bret, 10)}{fmt(med, 9)}{up:>8.0f}%{beat:>8.0f}%  {note}")

    # ---------- 3) 等权山寨指数 vs BTC ----------
    print("\n== 等权山寨指数 / BTC 相对强度（近90天，每周一行）==")
    common = [d for d in (r["date"] for r in btc) if d in alt_by_date]
    # 用可复基因：以 common[0] 为 1.0 的累计指数
    alt_idx, btc_idx, ratios = [], [], []
    a = b = 1.0
    for d in common[-90:]:
        i = idx[d]
        a *= 1 + median(alt_by_date[d]) / 100
        b *= 1 + (pct(btc[i]["close"], btc[i - 1]["close"]) if i > 0 else 0) / 100
        alt_idx.append(a)
        btc_idx.append(b)
        ratios.append(a / b)
    for k in range(0, len(common[-90:]), 7):
        d = common[-90:][k]
        print(f"{d}  山寨指数 {alt_idx[k]:.3f}  BTC指数 {btc_idx[k]:.3f}  "
              f"相对强度 {ratios[k]:.3f}")
    print(f"最新: 相对强度 {ratios[-1]:.3f}（90天起点=1.000，"
          f"{'山寨跑赢' if ratios[-1] > 1 else '山寨跑输'} {abs(ratios[-1] - 1) * 100:.1f}%）")

    # ---------- 4) 领涨/领跌 ----------
    print("\n== 近30天领涨 Top10 ==")
    top = sorted(alts, key=lambda s: stats[s]["30d"], reverse=True)[:10]
    for s in top:
        print(f"  {s:<12} 30d {stats[s]['30d']:+.1f}%  60d {stats[s]['60d']:+.1f}%  "
              f"RSI {stats[s]['rsi']:.0f}  量比 {stats[s]['vol_ratio']:.2f}")
    print("== 近30天领跌 Bottom5 ==")
    bot = sorted(alts, key=lambda s: stats[s]["30d"])[:5]
    for s in bot:
        print(f"  {s:<12} 30d {stats[s]['30d']:+.1f}%  60d {stats[s]['60d']:+.1f}%  "
              f"RSI {stats[s]['rsi']:.0f}  量比 {stats[s]['vol_ratio']:.2f}")

    # ---------- 5) 过热与量能 ----------
    overbought = [s for s in data if stats[s]["rsi"] and stats[s]["rsi"] >= 70]
    vol_up = [s for s in data if stats[s]["vol_ratio"] >= 2]
    print(f"\n== 情绪/量能 ==")
    print(f"RSI≥70 品种数: {len(overbought)}/{len(data)}"
          + (f"  ({', '.join(sorted(overbought))})" if overbought else ""))
    print(f"近7日量比≥2 品种数: {len(vol_up)}/{len(data)}"
          + (f"  ({', '.join(sorted(vol_up))})" if vol_up else ""))
    all_vol = [stats[s]["vol_ratio"] for s in data if not math.isnan(stats[s]["vol_ratio"])]
    print(f"全场量比中位数: {median(all_vol):.2f}（>1 表示近7日成交额较此前60日放大）")

    print("\n* 量比 = 近7日日均成交额 / 之前60日日均成交额")


if __name__ == "__main__":
    main()
