#!/usr/bin/env python3
"""RSI 单指标回测：RSI < lo 全仓买入，RSI > hi 全仓卖出（信号当根收盘价成交）

规则：空仓且 rsi < lo -> 全仓买入；持仓且 rsi > hi -> 全仓卖出；
期末仍持仓按最后收盘价计价；初始资金 1000。RSI 用 CSV 的 rsi14 列。

用法:
  python3 backtest_rsi.py                       # 默认全部 um_*_4h.csv + BNB 日K
  python3 backtest_rsi.py data/um_BNBUSDT_1d.csv --lo 25 --hi 80
"""

import argparse
import glob
import os
from datetime import datetime, timezone

from pattern_stats import load_klines

CAPITAL = 1000.0


def backtest_div2(bars, lo, hi, fee_side):
    """双背离版：
    买入：RSI < lo 后记 (基准价, 基准RSI)，之后收盘新低且 RSI 高于基准（底背离）买入；
         若收盘与 RSI 双新低，基准下移。
    卖出：RSI > hi 后记基准，之后收盘新高且 RSI 低于基准（顶背离）卖出；
         若双新高，基准上移。"""
    cash, qty = CAPITAL, 0.0
    entry, trades, curve = None, [], []
    arm = None   # (基准价, 基准RSI)，方向由持仓状态决定
    for k, b in enumerate(bars):
        if b["rsi"] is None:
            curve.append((b["t"], cash + qty * b["c"], qty > 0))
            continue
        if qty == 0:
            if arm is None:
                if b["rsi"] < lo:
                    arm = (b["c"], b["rsi"])
            elif b["c"] < arm[0]:
                if b["rsi"] > arm[1]:
                    qty = cash * (1 - fee_side / 100) / b["c"]
                    cash, entry, arm = 0.0, b, None
                else:
                    arm = (b["c"], b["rsi"])   # 双新低，基准下移
        else:
            if arm is None:
                if b["rsi"] > hi:
                    arm = (b["c"], b["rsi"])
            elif b["c"] > arm[0]:
                if b["rsi"] < arm[1]:
                    cash = qty * b["c"] * (1 - fee_side / 100)
                    trades.append((entry, b, (b["c"] - entry["c"]) / entry["c"] * 100))
                    qty, entry, arm = 0.0, None, None
                else:
                    arm = (b["c"], b["rsi"])   # 双新高，基准上移
        curve.append((b["t"], cash + qty * b["c"], qty > 0))
    final = cash if qty == 0 else qty * bars[-1]["c"]
    return final, trades, qty > 0, entry, curve


def sma_series(values, period):
    """严格 SMA 序列，前 period-1 个为 None。"""
    out = [None] * len(values)
    for i in range(period - 1, len(values)):
        out[i] = sum(values[i - period + 1:i + 1]) / period
    return out


def backtest_div3(bars, lo, hi, fee_side, ma_period=200, confirm_n=10, entry_div=True):
    """v6：顶背离卖出加两个约束：
    1) 状态过滤：RSI > hi 记基准时收盘必须在 SMA200 上方（只在高位区启用背离卖出，
       过滤"崩盘后修复性反弹"里的误卖）；
    2) 右侧确认：背离出现后不立刻卖，等收盘跌破近 confirm_n 根最低收盘才卖；
       确认前若价与 RSI 双新高则背离失效、重新记基准。
    entry_div=True 时买入用摆动底背离（RSI<lo 记基准，价新低+RSI 不低）；
    False 时买入用简单 RSI<lo（用于隔离退出端改动）。"""
    closes = [b["c"] for b in bars]
    ma = sma_series(closes, ma_period)
    cash, qty = CAPITAL, 0.0
    entry, trades, curve = None, [], []
    arm, pending = None, False   # arm=(基准价,基准RSI)；pending=顶背离已现等确认
    for k, b in enumerate(bars):
        if b["rsi"] is None:
            curve.append((b["t"], cash + qty * b["c"], qty > 0))
            continue
        if qty == 0:
            if not entry_div:
                if b["rsi"] < lo:
                    qty = cash * (1 - fee_side / 100) / b["c"]
                    cash, entry, arm = 0.0, b, None
            elif arm is None:
                if b["rsi"] < lo:
                    arm = (b["c"], b["rsi"])
            elif b["c"] < arm[0]:
                if b["rsi"] > arm[1]:
                    qty = cash * (1 - fee_side / 100) / b["c"]
                    cash, entry, arm = 0.0, b, None
                else:
                    arm = (b["c"], b["rsi"])   # 双新低，基准下移
        else:
            if not pending:
                if arm is None:
                    if b["rsi"] > hi and ma[k] is not None and b["c"] > ma[k]:
                        arm = (b["c"], b["rsi"])
                elif b["c"] > arm[0]:
                    if b["rsi"] < arm[1]:
                        pending = True           # 顶背离出现，转等确认
                    else:
                        arm = (b["c"], b["rsi"])   # 双新高，基准上移
            else:
                if b["c"] > arm[0] and b["rsi"] > arm[1]:
                    arm, pending = (b["c"], b["rsi"]), False   # 背离失效，重记基准
                elif k >= confirm_n and b["c"] < min(closes[k - confirm_n:k]):
                    cash = qty * b["c"] * (1 - fee_side / 100)
                    trades.append((entry, b, (b["c"] - entry["c"]) / entry["c"] * 100))
                    qty, entry, arm, pending = 0.0, None, None, False
        curve.append((b["t"], cash + qty * b["c"], qty > 0))
    final = cash if qty == 0 else qty * bars[-1]["c"]
    return final, trades, qty > 0, entry, curve


def backtest_div(bars, lo, hi, fee_side):
    """背离退出版（摆动口径）：RSI < lo 买入；持仓中 RSI > hi 后记下 (arm_close, arm_rsi)，
    之后收盘价高于 arm_close 且 RSI 低于 arm_rsi（价升 RSI 降的顶背离）时卖出；
    若收盘价与 RSI 双双新高，则基准上移到该点。
    注：严格的"连续 3 根 RSI 递降+价格递升"在 6 品种 5 年日线中出现 0 次（空规则），故用此口径。"""
    cash, qty = CAPITAL, 0.0
    entry, trades, curve = None, [], []
    arm = None
    for k, b in enumerate(bars):
        if b["rsi"] is None:
            curve.append((b["t"], cash + qty * b["c"], qty > 0))
            continue
        if qty == 0:
            if b["rsi"] < lo:
                qty = cash * (1 - fee_side / 100) / b["c"]
                cash, entry, arm = 0.0, b, None
        else:
            if arm is None:
                if b["rsi"] > hi:
                    arm = (b["c"], b["rsi"])
            elif b["c"] > arm[0]:
                if b["rsi"] < arm[1]:
                    cash = qty * b["c"] * (1 - fee_side / 100)
                    trades.append((entry, b, (b["c"] - entry["c"]) / entry["c"] * 100))
                    qty, entry, arm = 0.0, None, None
                else:
                    arm = (b["c"], b["rsi"])   # 价与 RSI 双新高，基准上移
        curve.append((b["t"], cash + qty * b["c"], qty > 0))
    final = cash if qty == 0 else qty * bars[-1]["c"]
    return final, trades, qty > 0, entry, curve


def fmt_date(ts_ms):
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def backtest(bars, lo, hi, fee_side):
    """返回 (最终权益, 交易列表, 是否持仓中, 入场bar, 逐bar权益曲线)。
    交易列表元素: (买bar, 卖bar, 收益率%)。"""
    cash, qty = CAPITAL, 0.0
    entry, trades, curve = None, [], []
    for b in bars:
        if b["rsi"] is None:
            curve.append((b["t"], cash + qty * b["c"], qty > 0))
            continue
        if qty == 0 and b["rsi"] < lo:
            qty = cash * (1 - fee_side / 100) / b["c"]
            cash, entry = 0.0, b
        elif qty > 0 and b["rsi"] > hi:
            cash = qty * b["c"] * (1 - fee_side / 100)
            trades.append((entry, b, (b["c"] - entry["c"]) / entry["c"] * 100))
            qty, entry = 0.0, None
        curve.append((b["t"], cash + qty * b["c"], qty > 0))
    final = cash if qty == 0 else qty * bars[-1]["c"]
    return final, trades, qty > 0, entry, curve


def report(csv_path, lo, hi, fee_side, yearly=False, div=False, div2=False, div3=False,
           plain_entry=False, ma_period=200):
    bars = load_klines(csv_path)
    name = os.path.basename(csv_path).replace("um_", "").replace(".csv", "")
    if div3:
        fn = lambda b, l, h, f: backtest_div3(b, l, h, f, ma_period=ma_period,
                                              entry_div=not plain_entry)
    elif div2:
        fn = backtest_div2
    elif div:
        fn = backtest_div
    else:
        fn = backtest
    print(f"\n=== {name}  ({len(bars)} 根, {fmt_date(bars[0]['t'])} ~ {fmt_date(bars[-1]['t'])}) ===")
    variants = [(f"费后{fee_side}%/边", fee_side)] if yearly else \
        [("毛收益", 0.0), (f"费后{fee_side}%/边", fee_side)]
    for label, fee in variants:
        final, trades, holding, entry, curve = fn(bars, lo, hi, fee)
        print(f"  {label:<12} 最终 {final:>9.2f}  ({(final / CAPITAL - 1) * 100:+.1f}%)"
              f"  交易 {len(trades)} 笔" + ("  [期末仍持仓]" if holding else ""))
        for buy, sell, ret in trades:
            print(f"    {fmt_date(buy['t'])} @{buy['c']:.4g} -> {fmt_date(sell['t'])} "
                  f"@{sell['c']:.4g}  {ret:+.1f}%")
        if holding:
            unr = (bars[-1]["c"] - entry["c"]) / entry["c"] * 100
            print(f"    {fmt_date(entry['t'])} @{entry['c']:.4g} -> 持有中  浮动 {unr:+.1f}%")
        if yearly:
            year_marks = {}   # 年 -> [年末权益, 当年平仓笔数, 年末是否持仓]
            for t, eq, held in curve:
                y = datetime.fromtimestamp(t / 1000, tz=timezone.utc).year
                year_marks[y] = [eq, year_marks.get(y, [0, 0, False])[1], held]
            for buy, sell, _ in trades:
                y = datetime.fromtimestamp(sell["t"] / 1000, tz=timezone.utc).year
                year_marks[y][1] += 1
            prev = CAPITAL
            for y in sorted(year_marks):
                eq, n_closed, held = year_marks[y]
                note = "  年末持仓中" if held else ""
                print(f"    {y}: 年初 {prev:>8.2f} -> 年末 {eq:>8.2f} "
                      f"({(eq / prev - 1) * 100:+.1f}%)  平仓 {n_closed} 笔{note}")
                prev = eq
    bh = (bars[-1]["c"] - bars[0]["c"]) / bars[0]["c"] * 100
    print(f"  同期买入持有: {CAPITAL * bars[-1]['c'] / bars[0]['c']:.2f}  ({bh:+.1f}%)")


def monthly_table(paths, lo, hi, fee_side, div=False, div2=False, div3=False,
                  plain_entry=False, ma_period=200):
    """各品种逐月末权益合并表（费后口径）。"""
    per_sym, months = {}, set()
    if div3:
        fn = lambda b, l, h, f: backtest_div3(b, l, h, f, ma_period=ma_period,
                                              entry_div=not plain_entry)
    elif div2:
        fn = backtest_div2
    elif div:
        fn = backtest_div
    else:
        fn = backtest
    for path in paths:
        bars = load_klines(path)
        name = os.path.basename(path).replace("um_", "").replace(".csv", "")
        _, _, _, _, curve = fn(bars, lo, hi, fee_side)
        m = {}
        for t, eq, _held in curve:
            d = datetime.fromtimestamp(t / 1000, tz=timezone.utc)
            m[(d.year, d.month)] = eq
        per_sym[name] = m
        months |= set(m)
    months = sorted(months)
    syms = list(per_sym)
    print(f"\n=== 逐月末权益表（费后 {fee_side}%/边，初始 {CAPITAL:.0f}） ===")
    print("月份    | " + " | ".join(f"{s:>12}" for s in syms))
    for ym in months:
        cells = []
        for s in syms:
            eq = per_sym[s].get(ym)
            cells.append(f"{eq:12.0f}" if eq is not None else "         —  ")
        print(f"{ym[0]}-{ym[1]:02d}  | " + " | ".join(cells))
    cells = []
    for s in syms:
        last = per_sym[s][max(per_sym[s])]
        cells.append(f"{(last / CAPITAL - 1) * 100:+11.1f}%")
    print("总收益  | " + " | ".join(cells))


def main():
    p = argparse.ArgumentParser(description="RSI 单指标回测（低买高卖）")
    p.add_argument("csv", nargs="*", default=None)
    p.add_argument("-i", "--interval", default="4h", help="默认文件周期后缀，默认 4h")
    p.add_argument("--lo", type=float, default=20, help="买入阈值，默认 20")
    p.add_argument("--hi", type=float, default=90, help="卖出阈值，默认 90")
    p.add_argument("--fee", type=float, default=0.04, help="单边手续费 %%，默认 0.04")
    p.add_argument("--yearly", action="store_true", help="列出逐年权益分解")
    p.add_argument("--monthly", action="store_true", help="输出各品种逐月末权益合并表")
    p.add_argument("--div", action="store_true",
                   help="背离退出：RSI>hi 记基准，价新高+RSI 低于基准(摆动顶背离)卖出")
    p.add_argument("--div2", action="store_true",
                   help="双向背离：买入也用摆动底背离（RSI<lo 记基准，价新低+RSI 不低），卖出同 --div")
    p.add_argument("--div3", action="store_true",
                   help="v6：底背离买 + 顶背离卖（仅 SMA200 上方启用）+ 跌破近10根最低收盘确认")
    p.add_argument("--plain-entry", action="store_true",
                   help="仅配合 --div3：买入改回简单 RSI<lo（隔离退出端改动）")
    p.add_argument("--ma", type=int, default=200,
                   help="--div3 状态过滤的均线周期，默认 200")
    args = p.parse_args()
    paths = args.csv or sorted(glob.glob(os.path.join("data", f"um_*_{args.interval}.csv")))
    if args.div3:
        rule = (f"底背离买(RSI<{args.lo}), 顶背离卖(RSI>{args.hi}且在SMA{args.ma}上方) "
                f"+ 跌破近10根最低收盘确认")
    elif args.div2:
        rule = (f"底背离买(RSI<{args.lo}后价新低+RSI不低), "
                f"顶背离卖(RSI>{args.hi}后价新高+RSI不高)")
    elif args.div:
        rule = (f"RSI(14) < {args.lo} 买入, RSI > {args.hi} 后记基准, "
                f"价新高+RSI 低于基准(摆动顶背离)卖出")
    else:
        rule = f"RSI(14) < {args.lo} 买入, RSI(14) > {args.hi} 卖出"
    print(f"规则: {rule}, 信号收盘成交, 初始资金 {CAPITAL:.0f}")
    for path in paths:
        report(path, args.lo, args.hi, args.fee, args.yearly, args.div, args.div2,
               args.div3, args.plain_entry, args.ma)
    if args.monthly:
        monthly_table(paths, args.lo, args.hi, args.fee, args.div, args.div2,
                      args.div3, args.plain_entry, args.ma)


if __name__ == "__main__":
    main()
