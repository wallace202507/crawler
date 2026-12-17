#!/usr/bin/env python3
"""价格行为最小回测器：趋势回调入场（1h，纯标准库）

规则（全部只用已收盘数据，无未来函数）：
  - 摆动点: 第 t 根为摆动高点需 high[t] >= high[t±k]（t+k 收盘后确认），低点同理
  - 趋势: 最近两个已确认摆动点构成 HH+HL 为上涨趋势，LH+LL 为下跌，其余震荡
  - 市价入场（默认）: 趋势中回调摆动点确认后，出现反转 K 线（做多 close>open
    且 close>前高；做空镜像）→ 下一根开盘价成交
  - 限价入场（--limit）: 回调摆动点确认后（须新鲜，确认于 --limit-wait 根内），
    在回调腿中点挂限价单，等待 --limit-wait 根内回踩成交，否则撤单；
    成交价=中点，止损=摆动低点/高点（风险约半条腿）
  - 止损: 摆动点结构止损；目标 R 倍（默认 2R）
  - --trail: 取消固定目标，止损跟随结构上移（让利润奔跑）
  - --htf: 只顺着 4h 结构方向入场
  - 退出: 止损 / 目标 / 最长持有 maxbars 根；成本: 每边 taker 手续费（0.05%）
  - 同时只持一仓/一单；口径: 1 倍仓位，净收益率复利计入净值曲线

用法:
  python price_action_backtest.py [--csv data/um_BTCUSDT_1h.csv]
"""

import argparse
import bisect
import csv
from datetime import datetime, timezone


def load(csv_path):
    rows = []
    with open(csv_path, newline="") as f:
        for r in csv.DictReader(f):
            rows.append({"t": int(r["open_time_ms"]),
                         "o": float(r["open"]), "h": float(r["high"]),
                         "l": float(r["low"]), "c": float(r["close"]),
                         "v": float(r.get("volume") or 0)})
    return rows


def collect_swings(rows, k):
    """全部已确认摆动点：返回 (确认时点, 摆动点索引, 价格, 'H'/'L')，
    按确认时点升序。确认时点 = 摆动点 + k，早于决策时点才可用。"""
    out = []
    n = len(rows)
    for t in range(k, n - k):
        if rows[t]["h"] >= max(rows[x]["h"] for x in range(t - k, t + k + 1)):
            out.append((t + k, t, rows[t]["h"], "H"))
        if rows[t]["l"] <= min(rows[x]["l"] for x in range(t - k, t + k + 1)):
            out.append((t + k, t, rows[t]["l"], "L"))
    out.sort()
    return out


def resample_htf(rows, n=4):
    """1h 合成 HTF K 线（默认 4h），用于高周期结构过滤。"""
    out = []
    for j in range(0, len(rows) - n + 1, n):
        g = rows[j:j + n]
        out.append({"t": g[0]["t"], "o": g[0]["o"],
                    "h": max(x["h"] for x in g), "l": min(x["l"] for x in g),
                    "c": g[-1]["c"]})
    return out


def fmt_ts(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")


def atr_series(rows, period=14):
    """Wilder ATR 序列，供缓冲止损使用。"""
    n = len(rows)
    tr = [rows[0]["h"] - rows[0]["l"]]
    for i in range(1, n):
        c_prev = rows[i - 1]["c"]
        tr.append(max(rows[i]["h"] - rows[i]["l"],
                      abs(rows[i]["h"] - c_prev), abs(rows[i]["l"] - c_prev)))
    atr = [0.0] * n
    atr[period - 1] = sum(tr[:period]) / period
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    return atr


def run(rows, k, r_mult, fee, maxbars, htf=False, trail=False,
        limit=False, limit_wait=6, atr_buf=0.0, atr_min=0.0,
        hour_exclude=None, be_r=0.0, close_frac=0.0, vol_mult=0.0):
    n = len(rows)
    for r in rows:
        r["hour_utc"] = datetime.fromtimestamp(r["t"] / 1000,
                                               tz=timezone.utc).hour
    vol_avg = [0.0] * n   # 20 期均量（信号 K 线成交量对比）
    if vol_mult:
        s = 0.0
        for i in range(n):
            s += rows[i]["v"]
            if i >= 20:
                s -= rows[i - 20]["v"]
            vol_avg[i] = s / min(i + 1, 20)
    atr = atr_series(rows)
    # 波动率环境: ATR 相对自身 200 期 EMA 的比值（>1 高波动, <1 低波动）
    atr_ratio = [1.0] * n
    ema = atr[13] if n > 13 else (atr[0] if atr else 0.0)
    for i in range(14, n):
        ema = ema * (1 - 2 / 201) + atr[i] * (2 / 201)
        atr_ratio[i] = atr[i] / ema if ema else 1.0
    sw = collect_swings(rows, k)
    # 按确认时点拆两个有序列表: (确认时点, 摆动点索引, 价格)
    hs_conf = [(c, p, v) for c, p, v, kind in sw if kind == "H"]
    ls_conf = [(c, p, v) for c, p, v, kind in sw if kind == "L"]
    hs_t = [x[0] for x in hs_conf]
    ls_t = [x[0] for x in ls_conf]

    def last_two(conf, conf_t, i):
        """截至决策时点 i，最近两个已确认摆动点 (前一个, 后一个)。
        确认序与摆动点时间序一致，因此这即是结构上的相邻两次摆动。"""
        j = bisect.bisect_right(conf_t, i) - 1
        if j < 0:
            return None, None
        return (conf[j - 1] if j >= 1 else None), conf[j]

    def trend_of(hs_c, ls_c, hs_t2, ls_t2, i):
        h1, h2 = last_two(hs_c, hs_t2, i)
        l1, l2 = last_two(ls_c, ls_t2, i)
        if not (h1 and h2 and l1 and l2):
            return None
        if h2[2] > h1[2] and l2[2] > l1[2]:
            return "up"     # HH + HL
        if h2[2] < h1[2] and l2[2] < l1[2]:
            return "down"   # LH + LL
        return None

    def trend_at(i):
        return trend_of(hs_conf, ls_conf, hs_t, ls_t, i)

    # 4h 结构（htf 过滤用）：4h 柱 j 收盘后才能用其确认的摆动点
    if htf:
        rows4 = resample_htf(rows, 4)
        sw4 = collect_swings(rows4, 2)
        hs4 = [(c, p, v) for c, p, v, kind in sw4 if kind == "H"]
        ls4 = [(c, p, v) for c, p, v, kind in sw4 if kind == "L"]
        hs4_t = [x[0] for x in hs4]
        ls4_t = [x[0] for x in ls4]

        def htf_trend_at(i):
            return trend_of(hs4, ls4, hs4_t, ls4_t, i // 4 - 1)

    trades = []

    def close_trade(pos, exit_px, reason, i):
        pnl_pct = (exit_px - pos["entry"]) / pos["entry"] * pos["side"] - 2 * fee
        r_net = pnl_pct * pos["entry"] / pos["risk"]
        trades.append({"t": pos["entry_i"], "side": "多" if pos["side"] == 1 else "空",
                       "trend": pos["trend"], "entry": pos["entry"],
                       "stop": pos["stop"], "target": pos["target"] or 0.0,
                       "exit": exit_px, "reason": reason,
                       "bars": i - pos["entry_i"], "r_net": r_net,
                       "pnl_pct": pnl_pct,
                       "hour": pos["hour"], "depth": pos["depth"],
                       "atr_ratio": pos["atr_ratio"]})

    def exit_check(pos, bar, i):
        """持仓中每根检查出场；--trail 时先随结构更新止损。"""
        side = pos["side"]
        if be_r > 0 and not pos.get("be_done"):
            if side == 1 and bar["h"] >= pos["entry"] + be_r * pos["risk"]:
                pos["stop"] = max(pos["stop"], pos["entry"])   # 保本
                pos["be_done"] = True
            elif side == -1 and bar["l"] <= pos["entry"] - be_r * pos["risk"]:
                pos["stop"] = min(pos["stop"], pos["entry"])
                pos["be_done"] = True
        if trail:
            buf = atr_buf * atr[i] if atr else 0.0
            if side == 1:
                _, l2 = last_two(ls_conf, ls_t, i)
                if l2 and l2[2] - buf > pos["stop"]:
                    pos["stop"] = l2[2] - buf
            else:
                _, h2 = last_two(hs_conf, hs_t, i)
                if h2 and h2[2] + buf < pos["stop"]:
                    pos["stop"] = h2[2] + buf
        stop, target = pos["stop"], pos["target"]
        if side == 1:
            if bar["l"] <= stop:
                return stop, "stop"
            if target and bar["h"] >= target:
                return target, "target"
        else:
            if bar["h"] >= stop:
                return stop, "stop"
            if target and bar["l"] <= target:
                return target, "target"
        if i - pos["entry_i"] >= maxbars:
            return bar["c"], "time"
        return None, None

    pos = None
    order = None
    i = 2 * k + 1
    while i < n:
        bar = rows[i]
        if pos:   # ---------- 持仓: 检查出场 ----------
            ex_px, ex_reason = exit_check(pos, bar, i)
            if ex_px is not None:
                close_trade(pos, ex_px, ex_reason, i)
                pos = None
            i += 1
            continue
        if order:   # ---------- 挂单: 成交或超时撤单 ----------
            if order["side"] == 1:
                filled = bar["l"] <= order["price"]
            else:
                filled = bar["h"] >= order["price"]
            if filled:
                pos = order["pos"]
                pos["entry_i"] = i
                order = None
                ex_px, ex_reason = exit_check(pos, bar, i)
                if ex_px is not None:   # 同一根成交即触发出场
                    close_trade(pos, ex_px, ex_reason, i)
                    pos = None
            elif i - order["i0"] >= limit_wait:
                order = None   # 超时取消
            i += 1
            continue
        # ---------- 空仓无单: 找信号 ----------
        if i < n - 1 and atr_min and atr_ratio[i + 1] < atr_min:
            i += 1
            continue
        if i < n - 1 and hour_exclude and rows[i + 1]["hour_utc"] in hour_exclude:
            i += 1
            continue
        trend = trend_at(i)
        if trend and i < n - 1:
            if htf and htf_trend_at(i) != trend:
                i += 1
                continue
            _, l2 = last_two(ls_conf, ls_t, i)
            _, h2 = last_two(hs_conf, hs_t, i)
            prev = rows[i - 1]
            buf = atr_buf * atr[i] if atr else 0.0
            if limit:   # 限价入场：回调腿中点挂单，等回踩
                if trend == "up" and l2 and h2 and l2[0] >= i - limit_wait:
                    mid = (h2[2] + l2[2]) / 2
                    stop = l2[2] - buf
                    if mid > stop and bar["l"] > stop:
                        order = {"side": 1, "price": mid, "i0": i,
                                 "pos": {"side": 1, "entry": mid, "stop": stop,
                                         "risk": mid - stop,
                                         "target": (mid + r_mult * (mid - stop))
                                         if not trail else None,
                                         "trend": "up",
                                         "hour": -1,
                                         "depth": (h2[2] - mid) / (h2[2] - l2[2]),
                                         "atr_ratio": atr_ratio[i]}}
                elif trend == "down" and h2 and l2 and h2[0] >= i - limit_wait:
                    mid = (h2[2] + l2[2]) / 2
                    stop = h2[2] + buf
                    if mid < stop and bar["h"] < stop:
                        order = {"side": -1, "price": mid, "i0": i,
                                 "pos": {"side": -1, "entry": mid, "stop": stop,
                                         "risk": stop - mid,
                                         "target": (mid - r_mult * (stop - mid))
                                         if not trail else None,
                                         "trend": "down",
                                         "hour": -1,
                                         "depth": (mid - l2[2]) / (h2[2] - l2[2]),
                                         "atr_ratio": atr_ratio[i]}}
            else:   # 市价入场：反转 K 线后下一根开盘成交
                if trend == "up" and l2:
                    ok_close = (not close_frac or bar["c"] >= bar["l"]
                                + close_frac * (bar["h"] - bar["l"]))
                    ok_vol = (not vol_mult or vol_avg[i] > 0
                              and bar["v"] >= vol_mult * vol_avg[i])
                    if (bar["c"] > bar["o"] and bar["c"] > prev["h"]
                            and bar["l"] > l2[2] and ok_close and ok_vol):
                        entry = rows[i + 1]["o"]
                        stop = l2[2] - buf
                        if entry > stop:
                            pos = {"side": 1, "entry": entry, "stop": stop,
                                   "risk": entry - stop,
                                   "target": (entry + r_mult * (entry - stop))
                                   if not trail else None,
                                   "entry_i": i + 1, "trend": "up",
                                   "hour": datetime.fromtimestamp(
                                       rows[i + 1]["t"] / 1000,
                                       tz=timezone.utc).hour,
                                   "depth": ((h2[2] - entry) / (h2[2] - l2[2])
                                             if h2 and h2[2] > l2[2] else 0.0),
                                   "atr_ratio": atr_ratio[i + 1]}
                elif trend == "down" and h2:
                    ok_close = (not close_frac or bar["c"] <= bar["h"]
                                - close_frac * (bar["h"] - bar["l"]))
                    ok_vol = (not vol_mult or vol_avg[i] > 0
                              and bar["v"] >= vol_mult * vol_avg[i])
                    if (bar["c"] < bar["o"] and bar["c"] < prev["l"]
                            and bar["h"] < h2[2] and ok_close and ok_vol):
                        entry = rows[i + 1]["o"]
                        stop = h2[2] + buf
                        if entry < stop:
                            pos = {"side": -1, "entry": entry, "stop": stop,
                                   "risk": stop - entry,
                                   "target": (entry - r_mult * (stop - entry))
                                   if not trail else None,
                                   "entry_i": i + 1, "trend": "down",
                                   "hour": datetime.fromtimestamp(
                                       rows[i + 1]["t"] / 1000,
                                       tz=timezone.utc).hour,
                                   "depth": ((entry - l2[2]) / (h2[2] - l2[2])
                                             if l2 and h2[2] > l2[2] else 0.0),
                                   "atr_ratio": atr_ratio[i + 1]}
        i += 1
    return trades


def report(trades, rows):
    if not trades:
        print("没有产生交易（信号过于严格或数据不足）")
        return
    wins = [t for t in trades if t["r_net"] > 0]
    losses = [t for t in trades if t["r_net"] <= 0]
    eq, peak, max_dd = 1.0, 1.0, 0.0
    for t in trades:
        eq *= 1 + t["pnl_pct"]
        peak = max(peak, eq)
        max_dd = max(max_dd, 1 - eq / peak)
    gross_loss = abs(sum(t["r_net"] for t in losses))
    pf = sum(t["r_net"] for t in wins) / gross_loss if gross_loss else float("inf")
    avg_win = sum(t["r_net"] for t in wins) / len(wins) if wins else 0.0
    avg_loss = sum(t["r_net"] for t in losses) / len(losses) if losses else 0.0

    rs = sorted(t["r_net"] for t in trades)
    median_r = rs[len(rs) // 2]
    print(f"\n===== 回测汇总（{len(trades)} 笔） =====")
    print(f"  胜率: {len(wins) / len(trades) * 100:.1f}%   "
          f"平均 R: {sum(t['r_net'] for t in trades) / len(trades):+.3f}"
          f"   中位 R: {median_r:+.3f}")
    print(f"  盈利因子: {pf:.2f}   均盈/均亏: {avg_win:.2f} / {avg_loss:.2f}")
    print(f"  净值: {eq:.4f}（{(eq - 1) * 100:+.2f}%）   最大回撤: {max_dd * 100:.2f}%")
    print(f"  平均持仓: {sum(t['bars'] for t in trades) / len(trades):.1f} 根")
    print(f"  出场构成: 止损 {sum(1 for t in trades if t['reason'] == 'stop')}  "
          f"目标 {sum(1 for t in trades if t['reason'] == 'target')}  "
          f"超时 {sum(1 for t in trades if t['reason'] == 'time')}")

    def stat(name, subset):
        if not subset:
            return
        w = [t for t in subset if t["r_net"] > 0]
        r = sum(t["r_net"] for t in subset) / len(subset)
        print(f"  {name:<10} {len(subset):>4} 笔  胜率 {len(w) / len(subset) * 100:5.1f}%  "
              f"平均R {r:+.3f}")

    print("\n  分方向:")
    stat("多头", [t for t in trades if t["side"] == "多"])
    stat("空头", [t for t in trades if t["side"] == "空"])
    print("  分趋势状态:")
    stat("上涨趋势", [t for t in trades if t["trend"] == "up"])
    stat("下跌趋势", [t for t in trades if t["trend"] == "down"])
    print("  分年度:")
    years = sorted({datetime.fromtimestamp(rows[t["t"]]["t"] / 1000,
                                           tz=timezone.utc).year for t in trades})
    for y in years:
        stat(str(y), [t for t in trades
                      if datetime.fromtimestamp(rows[t["t"]]["t"] / 1000,
                                                tz=timezone.utc).year == y])


def report_diag(trades):
    """亏损分解诊断：按退出原因/时段/回调深度/波动率环境分桶看平均 R。"""
    def bucket(name, key_fn, bounds):
        print(f"\n  按{name}分桶:")
        for lo, hi, label in bounds:
            sub = [t for t in trades if lo <= key_fn(t) < hi]
            if not sub:
                continue
            r = sum(t["r_net"] for t in sub) / len(sub)
            w = sum(1 for t in sub if t["r_net"] > 0) / len(sub) * 100
            print(f"    {label:<16} {len(sub):>4} 笔  胜率 {w:5.1f}%  平均R {r:+.3f}")
    bucket("退出原因", lambda t: {"stop": 0, "time": 1, "target": 2}[t["reason"]],
           [(0, 1, "止损"), (1, 2, "超时"), (2, 3, "目标")])
    bucket("入场时段(UTC)", lambda t: t["hour"],
           [(0, 6, "00-06 亚盘"), (6, 12, "06-12 欧盘早段"),
            (12, 16, "12-16 欧盘"), (16, 20, "16-20 美盘开盘"),
            (20, 24, "20-24 美盘尾段")])
    bucket("回调深度", lambda t: t["depth"],
           [(0, 0.25, "浅(<25%)"), (0.25, 0.5, "中浅(25-50%)"),
            (0.5, 0.75, "中深(50-75%)"), (0.75, 2, "深(>75%)")])
    bucket("波动率环境", lambda t: t["atr_ratio"],
           [(0, 0.8, "低(<0.8)"), (0.8, 1.1, "中(0.8-1.1)"),
            (1.1, 1.5, "高(1.1-1.5)"), (1.5, 99, "极高(>1.5)")])


def main():
    p = argparse.ArgumentParser(description="价格行为最小回测：趋势回调入场（1h）")
    p.add_argument("--csv", default="data/um_BTCUSDT_1h.csv")
    p.add_argument("--k", type=int, default=3, help="摆动点确认窗口（默认 3 根）")
    p.add_argument("--r", type=float, default=2.0, help="目标 R 倍数")
    p.add_argument("--fee", type=float, default=0.0005, help="单边手续费率（默认 0.05%）")
    p.add_argument("--maxbars", type=int, default=48, help="最长持有根数")
    p.add_argument("--htf", action="store_true", help="只顺着 4h 结构方向入场")
    p.add_argument("--trail", action="store_true",
                   help="取消固定目标，止损跟随结构（让利润奔跑）")
    p.add_argument("--limit", action="store_true", help="限价入场（回调腿中点挂单）")
    p.add_argument("--limit-wait", type=int, default=6, help="挂单最长等待根数")
    p.add_argument("--atr-buffer", type=float, default=0.0,
                   help="止损距结构位的 ATR 缓冲倍数（0=紧贴结构位）")
    p.add_argument("--atr-min", type=float, default=0.0,
                   help="波动率过滤：ATR/ATR_EMA200 低于该值不交易（0=不过滤）")
    p.add_argument("--hour-exclude", default="",
                   help="剔除入场时段（UTC 小时，逗号分隔，如 12,13,14,15）")
    p.add_argument("--be-r", type=float, default=0.0,
                   help="浮盈 N R 后止损移至保本（0=关闭，常用 1.0）")
    p.add_argument("--close-frac", type=float, default=0.0,
                   help="信号 K 线收盘须在 K 线实体上/下该比例内（如 0.67）")
    p.add_argument("--vol-mult", type=float, default=0.0,
                   help="信号 K 线成交量须 >= N 倍 20 期均量（如 1.5）")
    p.add_argument("--side", default="both", choices=["both", "long", "short"],
                   help="只做多 / 只做空 / 双向（默认）")
    p.add_argument("--start", default="", help="只统计该时间之后的数据 YYYY-MM-DD")
    p.add_argument("--end", default="", help="只统计该时间之前的数据 YYYY-MM-DD")
    p.add_argument("--diag", action="store_true", help="输出亏损分解诊断")
    p.add_argument("--out", default="", help="成交明细 CSV 输出路径（默认不写）")
    args = p.parse_args()

    rows = load(args.csv)
    if args.start:
        lo = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
        rows = [r for r in rows if datetime.fromtimestamp(r["t"] / 1000,
                                                         tz=timezone.utc) >= lo]
    if args.end:
        hi = datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
        rows = [r for r in rows if datetime.fromtimestamp(r["t"] / 1000,
                                                         tz=timezone.utc) < hi]
    print(f"数据 {len(rows)} 根（{fmt_ts(rows[0]['t'])} ~ {fmt_ts(rows[-1]['t'])}）"
          f"  [k={args.k} r={args.r} htf={args.htf} trail={args.trail} "
          f"limit={args.limit} side={args.side} atr={args.atr_buffer}]")
    hour_exclude = ({int(x) for x in args.hour_exclude.split(",") if x.strip()}
                    if args.hour_exclude else None)
    trades = run(rows, args.k, args.r, args.fee, args.maxbars,
                 htf=args.htf, trail=args.trail,
                 limit=args.limit, limit_wait=args.limit_wait,
                 atr_buf=args.atr_buffer, atr_min=args.atr_min,
                 hour_exclude=hour_exclude, be_r=args.be_r,
                 close_frac=args.close_frac, vol_mult=args.vol_mult)
    if args.side == "long":
        trades = [t for t in trades if t["side"] == "多"]
    elif args.side == "short":
        trades = [t for t in trades if t["side"] == "空"]
    report(trades, rows)
    if args.diag:
        report_diag(trades)

    if args.out and trades:
        with open(args.out, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["entry_time", "side", "trend", "entry", "stop", "target",
                        "exit", "reason", "bars", "r_net", "pnl_pct"])
            for t in trades:
                w.writerow([fmt_ts(rows[t["t"]]["t"]), t["side"], t["trend"],
                            f"{t['entry']:.2f}", f"{t['stop']:.2f}",
                            f"{t['target']:.2f}", f"{t['exit']:.2f}",
                            t["reason"], t["bars"], f"{t['r_net']:.4f}",
                            f"{t['pnl_pct']*100:.4f}%"])
        print(f"明细 -> {args.out}")


if __name__ == "__main__":
    main()
