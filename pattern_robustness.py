#!/usr/bin/env python3
"""形态稳健性检验（pattern_stats.py 的后续分析，复用其形态定义与统计函数）

针对 README「研究进展记录」中已确认发现做的四项验证：
  split   分半检验：2024 vs 2025-2026，看形态优势是否跨时间稳定
  short   做空镜像：形态 A/B 的做空版本 + fade 做多信号（重点 ETH 吞没回调）
  vol     量能过滤：信号 K 线量 > 20 均量，是否提升做多形态表现
  pool    三品种合并：同一形态跨品种 pooling，提升统计功效
  volhalf 放量吞没 × 分半：量能过滤在两个半段是否都成立（防过拟合）
  stop    止损止盈模拟：固定百分比 SL/TP 对 pin bar 期望的影响（ETH 重点）
  yearly  逐年拆分 + 合并组合的季度衰减曲线，替代简单两分

用法:
  python3 pattern_robustness.py            # 全部检验，默认 data/um_*.csv（1h+4h）
  python3 pattern_robustness.py -t split short
  python3 pattern_robustness.py data/um_BTCUSDT_1h.csv
"""

import argparse
import glob
import os
import statistics
from datetime import datetime, timezone

from pattern_stats import (HORIZONS, EMA_FAST, EMA_SLOW, PIN_LOOKBACK,
                           load_klines, ema_series, forward_returns, PATTERNS)

SPLIT_TS = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
VOL_SMA = 20


# ---------------------------------------------------------------- 做空镜像形态
def detect_engulf_pullback_short(bars, i, ema_fast, ema_slow) -> bool:
    """A') 下降趋势反弹看跌吞没（形态 A 镜像）：
    收盘在 EMA50 下方且 EMA20 < EMA50；最高价反弹触及 EMA20；
    前一根阳线，信号 K 线阴线且实体包住前一根实体。"""
    if i < 1 or ema_fast[i] is None or ema_slow[i] is None:
        return False
    cur, prev = bars[i], bars[i - 1]
    trend_dn = cur["c"] < ema_slow[i] and ema_fast[i] < ema_slow[i]
    pullback = cur["h"] >= ema_fast[i]
    engulf = (prev["c"] > prev["o"] and cur["c"] < cur["o"]
              and cur["c"] <= prev["o"] and cur["o"] >= prev["c"])
    return trend_dn and pullback and engulf


def detect_pin_at_high_short(bars, i, *_args) -> bool:
    """B') 高位 pin bar（看空，形态 B 镜像）：
    最高价 = 近 PIN_LOOKBACK 根最高；上影线 >= 2 倍实体；收盘在区间下半部。"""
    if i < PIN_LOOKBACK - 1:
        return False
    cur = bars[i]
    if cur["h"] != max(b["h"] for b in bars[i - PIN_LOOKBACK + 1:i + 1]):
        return False
    body = abs(cur["c"] - cur["o"])
    upper_wick = cur["h"] - max(cur["o"], cur["c"])
    rng = cur["h"] - cur["l"]
    if rng == 0:
        return False
    return upper_wick >= 2 * body and (cur["h"] - cur["c"]) >= 0.5 * rng


SHORT_PATTERNS = {
    "engulf_pullback": detect_engulf_pullback_short,
    "pin_at_low": detect_pin_at_high_short,   # 输出名与做多版对应，便于对比
}


# ---------------------------------------------------------------- 公共工具
def fmt(rs) -> str:
    """一组收益的紧凑统计串。"""
    if not rs:
        return "n=0"
    win = sum(1 for x in rs if x > 0) / len(rs) * 100
    return (f"n={len(rs):<4} 胜率{win:5.1f}% 均值{statistics.mean(rs):+.3f}% "
            f"中位{statistics.median(rs):+.3f}%")


def collect(bars, detector, direction=+1, cond=None):
    """对满足 cond(i) 且触发 detector 的 K 线收集前向收益。
    direction=-1 时收益取负（做空视角）。返回 {horizon: [rets]}。"""
    closes = [b["c"] for b in bars]
    ema_fast = ema_series(closes, EMA_FAST)
    ema_slow = ema_series(closes, EMA_SLOW)
    rets = {n: [] for n in HORIZONS}
    for i in range(len(bars)):
        if cond and not cond(i):
            continue
        if not detector(bars, i, ema_fast, ema_slow):
            continue
        fr = forward_returns(bars, i)
        if fr:
            for n in HORIZONS:
                rets[n].append(direction * fr[n])
    return rets


def baseline(bars, cond=None):
    rets = {n: [] for n in HORIZONS}
    for i in range(len(bars)):
        if cond and not cond(i):
            continue
        fr = forward_returns(bars, i)
        if fr:
            for n in HORIZONS:
                rets[n].append(fr[n])
    return rets


def sma_series(values, period):
    """严格 SMA 序列，前 period-1 个为 None。"""
    out = [None] * len(values)
    for i in range(period - 1, len(values)):
        out[i] = sum(values[i - period + 1:i + 1]) / period
    return out


def fmt_tail(rs) -> str:
    """fmt() 加最差样本，用于止损模拟。"""
    if not rs:
        return "n=0"
    return f"{fmt(rs)} 最差{min(rs):+.2f}%"


# ---------------------------------------------------------------- 检验 1：分半
def check_split(paths):
    print("\n" + "=" * 100)
    print("检验 1  分半检验（信号时间 2024 vs 2025-2026，做多）")
    print("=" * 100)
    for path in paths:
        bars = load_klines(path)
        print(f"\n=== {os.path.basename(path)} ===")
        halves = [("2024  ", lambda i: bars[i]["t"] < SPLIT_TS),
                  ("2025+ ", lambda i: bars[i]["t"] >= SPLIT_TS)]
        for pname, detector in PATTERNS.items():
            print(f"  [{pname}]")
            for n in HORIZONS:
                cells = []
                for label, cond in halves:
                    rets = collect(bars, detector, cond=cond)
                    cells.append(f"{label} {fmt(rets[n])}")
                print(f"    {n:>2}根 | " + " || ".join(cells))
        for label, cond in halves:
            print(f"  baseline {label}: " +
                  " | ".join(f"{n}根 {fmt(baseline(bars, cond)[n])}" for n in HORIZONS))


# ---------------------------------------------------------------- 检验 2：做空
def check_short(paths):
    print("\n" + "=" * 100)
    print("检验 2  做空镜像形态 + fade 做多信号（收益均为做空视角）")
    print("=" * 100)
    for path in paths:
        bars = load_klines(path)
        print(f"\n=== {os.path.basename(path)} ===")
        for pname, detector in SHORT_PATTERNS.items():
            rets = collect(bars, detector, direction=-1)
            print(f"  short_{pname:<13}: " +
                  " | ".join(f"{n}根 {fmt(rets[n])}" for n in HORIZONS))
        for pname, detector in PATTERNS.items():
            rets = collect(bars, detector, direction=-1)
            print(f"  fade_long_{pname:<8}: " +
                  " | ".join(f"{n}根 {fmt(rets[n])}" for n in HORIZONS))
        base = baseline(bars)
        neg = {n: [-x for x in base[n]] for n in HORIZONS}
        print(f"  baseline(做空)     : " +
              " | ".join(f"{n}根 {fmt(neg[n])}" for n in HORIZONS))


# ---------------------------------------------------------------- 检验 3：量能过滤
def check_vol(paths):
    print("\n" + "=" * 100)
    print(f"检验 3  量能过滤（信号 K 线量 > {VOL_SMA} 根均量，做多形态）")
    print("=" * 100)
    for path in paths:
        bars = load_klines(path)
        vol_sma = sma_series([b["v"] for b in bars], VOL_SMA)
        hi_vol = lambda i: vol_sma[i] is not None and bars[i]["v"] > vol_sma[i]
        lo_vol = lambda i: vol_sma[i] is not None and bars[i]["v"] <= vol_sma[i]
        print(f"\n=== {os.path.basename(path)} ===")
        for pname, detector in PATTERNS.items():
            print(f"  [{pname}]")
            for n in HORIZONS:
                all_r = collect(bars, detector)[n]
                hi_r = collect(bars, detector, cond=hi_vol)[n]
                lo_r = collect(bars, detector, cond=lo_vol)[n]
                print(f"    {n:>2}根 | 全部 {fmt(all_r)} || 放量 {fmt(hi_r)} || 缩量 {fmt(lo_r)}")


# ---------------------------------------------------------------- 检验 4：合并样本
def check_pool(paths):
    print("\n" + "=" * 100)
    print("检验 4  三品种合并样本（按周期分组 pooling，做多）")
    print("=" * 100)
    by_interval = {}
    for path in paths:
        interval = os.path.basename(path).rsplit("_", 1)[-1].replace(".csv", "")
        by_interval.setdefault(interval, []).append(path)
    for interval in sorted(by_interval):
        group = by_interval[interval]
        print(f"\n=== {interval} 合并 ({', '.join(os.path.basename(p) for p in group)}) ===")
        for pname, detector in PATTERNS.items():
            pooled = {n: [] for n in HORIZONS}
            for path in group:
                rets = collect(load_klines(path), detector)
                for n in HORIZONS:
                    pooled[n].extend(rets[n])
            print(f"  {pname:<16}: " +
                  " | ".join(f"{n}根 {fmt(pooled[n])}" for n in HORIZONS))
        base = {n: [] for n in HORIZONS}
        for path in group:
            br = baseline(load_klines(path))
            for n in HORIZONS:
                base[n].extend(br[n])
        print(f"  {'baseline':<16}: " +
              " | ".join(f"{n}根 {fmt(base[n])}" for n in HORIZONS))


# ---------------------------------------------------------------- 检验 5：放量 × 分半
def check_volhalf(paths):
    print("\n" + "=" * 100)
    print(f"检验 5  放量吞没 × 分半（信号量 > {VOL_SMA} 均量的过滤是否在两个半段都成立）")
    print("=" * 100)
    detector = PATTERNS["engulf_pullback"]
    for path in paths:
        bars = load_klines(path)
        vol_sma = sma_series([b["v"] for b in bars], VOL_SMA)
        vol_conds = [("全部", None),
                     ("放量", lambda i: vol_sma[i] is not None and bars[i]["v"] > vol_sma[i]),
                     ("缩量", lambda i: vol_sma[i] is not None and bars[i]["v"] <= vol_sma[i])]
        halves = [("2024", lambda i: bars[i]["t"] < SPLIT_TS),
                  ("2025+", lambda i: bars[i]["t"] >= SPLIT_TS)]
        print(f"\n=== {os.path.basename(path)} [engulf_pullback] ===")
        for hlabel, hcond in halves:
            for vlabel, vcond in vol_conds:
                if vcond is None:
                    cond = hcond
                else:
                    cond = (lambda i, h=hcond, v=vcond: h(i) and v(i))
                rets = collect(bars, detector, cond=cond)
                print(f"  {hlabel} {vlabel}: " +
                      " | ".join(f"{n}根 {fmt(rets[n])}" for n in HORIZONS))
            br = baseline(bars, cond=hcond)
            print(f"  {hlabel} 基准: " +
                  " | ".join(f"{n}根 {fmt(br[n])}" for n in HORIZONS))


# ---------------------------------------------------------------- 检验 6：止损止盈模拟
MAX_HOLD = 20
# (止损%, 止盈%)，None 表示不设；同一根 K 线双触发时保守按止损成交
STOPS = [(None, None), (1.0, None), (1.5, None), (2.0, None), (3.0, None),
         (1.0, 1.0), (1.0, 2.0), (1.5, 3.0), (2.0, 2.0), (2.0, 4.0)]
STOP_FILES = ("um_ETHUSDT_1h.csv", "um_ETHUSDT_4h.csv", "um_BNBUSDT_4h.csv")


def stop_path_ret(bars, i, sl, tp, max_hold=MAX_HOLD):
    """信号收盘入场做多，固定百分比止损/止盈，最长持有 max_hold 根。
    同一根 K 线同时触发两端时保守按止损成交；末尾数据不足的信号由调用方剔除。"""
    entry = bars[i]["c"]
    for j in range(i + 1, i + max_hold + 1):
        if sl is not None and bars[j]["l"] <= entry * (1 - sl / 100):
            return -sl
        if tp is not None and bars[j]["h"] >= entry * (1 + tp / 100):
            return tp
    return (bars[i + max_hold]["c"] - entry) / entry * 100


def check_stop(paths):
    print("\n" + "=" * 100)
    print(f"检验 6  固定止损/止盈模拟（pin_at_low 做多，最长持有 {MAX_HOLD} 根，未计手续费）")
    print("=" * 100)
    detector = PATTERNS["pin_at_low"]
    for path in paths:
        if os.path.basename(path) not in STOP_FILES:
            continue
        bars = load_klines(path)
        closes = [b["c"] for b in bars]
        ema_fast = ema_series(closes, EMA_FAST)
        ema_slow = ema_series(closes, EMA_SLOW)
        sig_idx = [i for i in range(len(bars))
                   if i + MAX_HOLD < len(bars) and detector(bars, i, ema_fast, ema_slow)]
        print(f"\n=== {os.path.basename(path)}  信号 n={len(sig_idx)} ===")
        for sl, tp in STOPS:
            if sl is None:
                label = "无止损持有20根"
            else:
                label = f"SL{sl}%" + (f"/TP{tp}%" if tp is not None else "（仅止损）")
            rets = [stop_path_ret(bars, i, sl, tp) for i in sig_idx]
            print(f"  {label:<16} {fmt_tail(rets)}")


# ---------------------------------------------------------------- 检验 7：逐年拆分
# (标签, 品种过滤, 周期, 形态, 方向, 是否只要放量)
YEARLY_COMBOS = [
    ("合并 1h engulf",     None,  "1h", "engulf_pullback", +1, False),
    ("合并 4h pin",        None,  "4h", "pin_at_low",      +1, False),
    ("BNB 4h pin",         "BNB", "4h", "pin_at_low",      +1, False),
    ("BTC 4h 放量 engulf", "BTC", "4h", "engulf_pullback", +1, True),
    ("ETH 4h fade engulf", "ETH", "4h", "engulf_pullback", -1, False),
]


def year_of(ts_ms):
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).year


def quarter_of(ts_ms):
    d = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def check_yearly(paths):
    print("\n" + "=" * 100)
    print("检验 7  逐年拆分（均值后为同年基准及差值；合并组合附季度 5 根差值曲线）")
    print("=" * 100)
    for label, sym, interval, pname, direction, hi_only in YEARLY_COMBOS:
        group = [p for p in paths
                 if p.endswith(f"_{interval}.csv") and (sym is None or sym in p)]
        if not group:
            continue
        print(f"\n=== {label} ===")
        all_bars = [load_klines(p) for p in group]
        t0 = min(b[0]["t"] for b in all_bars)
        t1 = max(b[-1]["t"] for b in all_bars)
        years = list(range(year_of(t0), year_of(t1) + 1))
        for y in years:
            rets = {n: [] for n in HORIZONS}
            base = {n: [] for n in HORIZONS}
            for bars in all_bars:
                if hi_only:
                    vol_sma = sma_series([b["v"] for b in bars], VOL_SMA)
                    cond = (lambda i, y=y, vs=vol_sma, b=bars:
                            year_of(b[i]["t"]) == y and
                            vs[i] is not None and b[i]["v"] > vs[i])
                else:
                    cond = (lambda i, y=y, b=bars: year_of(b[i]["t"]) == y)
                yr = collect(bars, PATTERNS[pname], direction=direction, cond=cond)
                br = baseline(bars, cond=cond)
                for n in HORIZONS:
                    rets[n].extend(yr[n])
                    base[n].extend(direction * x for x in br[n])
            r5, r20 = rets[5], rets[20]
            if not r5:
                print(f"  {y}: n=0")
                continue
            win5 = sum(1 for x in r5 if x > 0) / len(r5) * 100
            m5, m20 = statistics.mean(r5), statistics.mean(r20)
            b5, b20 = statistics.mean(base[5]), statistics.mean(base[20])
            print(f"  {y}: n={len(r5):<4} 胜率5根{win5:5.1f}% "
                  f"5根 {m5:+.3f}% (基准{b5:+.3f}, 差{m5 - b5:+.3f}) "
                  f"20根 {m20:+.3f}% (基准{b20:+.3f}, 差{m20 - b20:+.3f})")
        if sym is None:  # 合并组合：季度 5 根均值-基准差值 衰减曲线
            q0, q1 = quarter_of(t0), quarter_of(t1)
            quarters = []
            for y in range(year_of(t0), year_of(t1) + 1):
                for q in range(1, 5):
                    quarters.append(f"{y}Q{q}")
            quarters = [q for q in quarters if q0 <= q <= q1]
            parts = []
            for q in quarters:
                r5, b5 = [], []
                for bars in all_bars:
                    cond = (lambda i, q=q, b=bars: quarter_of(b[i]["t"]) == q)
                    r5.extend(collect(bars, PATTERNS[pname], cond=cond)[5])
                    b5.extend(baseline(bars, cond=cond)[5])
                if r5:
                    parts.append(f"{q}:{statistics.mean(r5) - statistics.mean(b5):+.3f}"
                                 f"(n={len(r5)})")
            print("  季度 5根差值: " + "  ".join(parts))


# ---------------------------------------------------------------- 检验 8：策略化核算
STRAT_HOLD = 5
FEE_SIDES = (0.04, 0.05)   # 单边手续费 %（U 本位 taker 两档）


def equity_stats(rets_pct):
    """按时间顺序的净值、最大回撤、盈亏比（每笔满仓 1x 复利）。"""
    eq = peak = 1.0
    maxdd = 0.0
    for r in rets_pct:
        eq *= 1 + r / 100
        peak = max(peak, eq)
        maxdd = max(maxdd, peak / eq - 1)
    wins = [r for r in rets_pct if r > 0]
    losses = [r for r in rets_pct if r <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) else float("inf")
    return eq, maxdd, pf


def strat_line(label, trades, fee_side):
    """trades: 按时间排序的毛收益率列表；打印扣双边费后的统计。"""
    if not trades:
        print(f"  {label}: n=0")
        return
    net = [r - 2 * fee_side for r in trades]
    win = sum(1 for x in net if x > 0) / len(net) * 100
    eq, maxdd, pf = equity_stats(net)
    print(f"  {label:<28} n={len(net):<4} 胜率{win:5.1f}% "
          f"均值{statistics.mean(net):+.3f}% 中位{statistics.median(net):+.3f}% "
          f"PF{pf:4.2f} 净值{eq:5.2f} 回撤{maxdd * 100:5.1f}%")


def check_strat(paths):
    print("\n" + "=" * 100)
    print(f"检验 8  策略化核算：4h pin 做多，信号收盘入场、持有 {STRAT_HOLD} 根收盘出场")
    print("=" * 100)
    detector = PATTERNS["pin_at_low"]
    pooled = []
    for path in paths:
        if not path.endswith("_4h.csv"):
            continue
        bars = load_klines(path)
        closes = [b["c"] for b in bars]
        ema_fast = ema_series(closes, EMA_FAST)
        ema_slow = ema_series(closes, EMA_SLOW)
        sig_idx = [i for i in range(len(bars))
                   if i + STRAT_HOLD < len(bars) and detector(bars, i, ema_fast, ema_slow)]
        sym = os.path.basename(path).replace("um_", "").replace("_4h.csv", "")
        print(f"\n=== {sym} 4h pin 持有{STRAT_HOLD}根 ===")
        gross = [(bars[i]["t"], (bars[i + STRAT_HOLD]["c"] - bars[i]["c"])
                  / bars[i]["c"] * 100) for i in sig_idx]
        pooled.extend((sym,) + g for g in gross)
        strat_line("毛收益", [g for _, g in gross], 0)
        for fee in FEE_SIDES:
            strat_line(f"全部信号 费{fee}%/边", [g for _, g in gross], fee)
        # 去重叠：持仓期间（信号后 STRAT_HOLD 根内）跳过新信号
        no_ovl, next_free = [], -1
        for t, g in gross:
            if t >= next_free:
                no_ovl.append((t, g))
                next_free = t + STRAT_HOLD * 4 * 3600 * 1000  # 4h 一根
        for fee in FEE_SIDES:
            strat_line(f"去重叠 费{fee}%/边", [g for _, g in no_ovl], fee)
        # 逐年（去重叠，费 0.04%/边）
        for y in sorted({year_of(t) for t, _ in gross}):
            yr = [g for t, g in no_ovl if year_of(t) == y]
            strat_line(f"  {y} 去重叠 费0.04%/边", yr, 0.04)
    if pooled:
        print(f"\n=== 三品种合并（每笔等权，按时间排序） ===")
        pg = sorted(((t, g) for _, t, g in pooled))
        strat_line("毛收益", [g for _, g in pg], 0)
        for fee in FEE_SIDES:
            strat_line(f"合并 费{fee}%/边", [g for _, g in pg], fee)


# ---------------------------------------------------------------- 检验 9：宽止损逐年
def check_stopyr(paths):
    print("\n" + "=" * 100)
    print(f"检验 9  宽止损逐年一致性（4h pin 做多，仅止损，持有上限 {MAX_HOLD} 根，费后按 0.08% 双边）")
    print("=" * 100)
    variants = [("无止损", None), ("SL2%", 2.0), ("SL3%", 3.0)]
    detector = PATTERNS["pin_at_low"]
    for path in paths:
        if not path.endswith("_4h.csv"):
            continue
        bars = load_klines(path)
        closes = [b["c"] for b in bars]
        ema_fast = ema_series(closes, EMA_FAST)
        ema_slow = ema_series(closes, EMA_SLOW)
        sig_idx = [i for i in range(len(bars))
                   if i + MAX_HOLD < len(bars) and detector(bars, i, ema_fast, ema_slow)]
        sym = os.path.basename(path).replace("um_", "").replace("_4h.csv", "")
        print(f"\n=== {sym} ===")
        years = list(range(year_of(bars[0]["t"]), year_of(bars[-1]["t"]) + 1))
        for y in years:
            idx_y = [i for i in sig_idx if year_of(bars[i]["t"]) == y]
            print(f"  {y} (n={len(idx_y)}):")
            for vlabel, sl in variants:
                rets = [stop_path_ret(bars, i, sl, None) for i in idx_y]
                if not rets:
                    print(f"    {vlabel:<6} n=0")
                    continue
                net_mean = statistics.mean(rets) - 0.08
                print(f"    {vlabel:<6} {fmt_tail(rets)} | 费后均值{net_mean:+.3f}%")


# ---------------------------------------------------------------- 检验 10：机制探查（主动买量）
def tbv_ratio(bars, i, n):
    """i+1..i+n 的主动买量比（Σtaker_buy / Σvolume）；数据不足或量为 0 返回 None。"""
    if i + n >= len(bars):
        return None
    v = sum(bars[j]["v"] for j in range(i + 1, i + n + 1))
    if v <= 0:
        return None
    return sum(bars[j]["tbv"] for j in range(i + 1, i + n + 1)) / v


def check_mech(paths):
    print("\n" + "=" * 100)
    print("检验 10  BNB pin 优势机制探查：信号后主动买量（taker_buy_volume/volume）是否结构性偏高")
    print("=" * 100)
    detector = PATTERNS["pin_at_low"]
    data = {}
    for path in paths:
        if not path.endswith("_4h.csv"):
            continue
        bars = load_klines(path)
        closes = [b["c"] for b in bars]
        ema_fast = ema_series(closes, EMA_FAST)
        ema_slow = ema_series(closes, EMA_SLOW)
        sig = [i for i in range(len(bars))
               if i + 5 < len(bars) and detector(bars, i, ema_fast, ema_slow)]
        sym = os.path.basename(path).replace("um_", "").replace("_4h.csv", "")
        data[sym] = (bars, sig)

    print("\n[A] 描述性：pin 信号的主动买量比 vs 品种基准")
    for sym, (bars, sig) in data.items():
        r0 = [bars[i]["tbv"] / bars[i]["v"] for i in sig if bars[i]["v"] > 0]
        r5 = [x for x in (tbv_ratio(bars, i, 5) for i in sig) if x is not None]
        b0 = [b["tbv"] / b["v"] for b in bars if b["v"] > 0]
        b5 = sum(b["tbv"] for b in bars) / sum(b["v"] for b in bars)
        print(f"  {sym:<9} n={len(sig):<4} 信号棒 {statistics.mean(r0):.3f} "
              f"(基准 {statistics.mean(b0):.3f})  后5根 {statistics.mean(r5):.3f} "
              f"(基准 {b5:.3f})")

    print("\n[B] 事后分组（按信号后 5 根主动买量比中位数分高低）的 5 根前向收益")
    print("    （用了未来信息，不可交易，只验证机制是否驱动收益）")
    for sym, (bars, sig) in data.items():
        pairs = [(tbv_ratio(bars, i, 5),
                  (bars[i + 5]["c"] - bars[i]["c"]) / bars[i]["c"] * 100)
                 for i in sig]
        pairs = [(r, f) for r, f in pairs if r is not None]
        med = statistics.median(r for r, _ in pairs)
        hi = [f for r, f in pairs if r >= med]
        lo = [f for r, f in pairs if r < med]
        print(f"  {sym:<9} 高买量 {fmt(hi)} || 低买量 {fmt(lo)}")

    print("\n[C] 可交易分组（按信号棒主动买量比中位数分高低）的 5 根前向收益")
    for sym, (bars, sig) in data.items():
        pairs = [(bars[i]["tbv"] / bars[i]["v"] if bars[i]["v"] > 0 else 0.0,
                  (bars[i + 5]["c"] - bars[i]["c"]) / bars[i]["c"] * 100)
                 for i in sig]
        med = statistics.median(r for r, _ in pairs)
        hi = [f for r, f in pairs if r >= med]
        lo = [f for r, f in pairs if r < med]
        print(f"  {sym:<9} 高买量 {fmt(hi)} || 低买量 {fmt(lo)}")


CHECKS = {"split": check_split, "short": check_short,
          "vol": check_vol, "pool": check_pool,
          "volhalf": check_volhalf, "stop": check_stop,
          "yearly": check_yearly, "strat": check_strat,
          "stopyr": check_stopyr, "mech": check_mech}


def main():
    p = argparse.ArgumentParser(description="形态稳健性检验（分半/做空/量能/合并）")
    p.add_argument("csv", nargs="*", default=None,
                   help="CSV 路径，默认 data/um_*.csv")
    p.add_argument("-t", "--tests", action="append", choices=CHECKS.keys(),
                   default=None, help="要跑的检验（可重复 -t），默认全部")
    args = p.parse_args()
    tests = args.tests or list(CHECKS.keys())
    paths = args.csv or sorted(glob.glob(os.path.join("data", "um_*.csv")))
    if not paths:
        print("没有找到数据文件，先运行 download_um_klines.py")
        return
    for name in tests:
        CHECKS[name](paths)


if __name__ == "__main__":
    main()
