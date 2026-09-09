#!/usr/bin/env python3
"""BNB 4h pin 前向跟踪：滚动记录新信号表现（第十二轮最优策略规格的真样本外）

规格（README 第十二轮）：4h 低位 pin bar 做多、信号收盘入场、持有 5 根收盘出场、
持仓期跳过新信号（去重叠）、无止损、taker 双边费 0.08%。
数据：data/BNBUSDT_4h.csv（现货，data-api.binance.vision，仅已收盘 K 线）。
每次运行先增量回填（复用 binance_kline.backfill），再幂等重算跟踪窗口内的
信号与交易，结果写 data/bnb_pin_trades.csv；跟踪起点（首次运行时间）存
data/bnb_pin_state.json。

用法:
  python3 forward_track_pin.py    # 建议由系统计划任务每天运行数次
"""

import csv
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import binance_kline
from pattern_stats import load_klines, PIN_LOOKBACK, detect_pin_at_low

SYM, INTERVAL = "BNBUSDT", "4h"
HOLD = 5
FEE_RT = 0.08          # 双边手续费 %（与既往轮次口径一致）
CSV_PATH = os.path.join("data", f"{SYM}_{INTERVAL}.csv")
TRADES_PATH = os.path.join("data", "bnb_pin_trades.csv")
STATE_PATH = os.path.join("data", "bnb_pin_state.json")
TRADES_HEADER = ["signal_ms", "signal_utc", "entry", "exit_ms", "exit_utc",
                 "exit", "gross_pct", "net_pct", "status"]


def fmt_utc(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def load_state():
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH) as f:
            return json.load(f)
    return {"track_start_ms": int(time.time() * 1000)}


def main():
    # 1) 数据增量回填（只写已收盘 K 线）
    binance_kline.ensure_indicator_columns(CSV_PATH)
    binance_kline.backfill(SYM, INTERVAL, CSV_PATH)
    bars = load_klines(CSV_PATH)
    if len(bars) < PIN_LOOKBACK + HOLD:
        print(f"K 线不足（{len(bars)} 根），等数据积累后再运行")
        return

    # 2) 跟踪起点（首次运行 = 当下，之后保持不变）
    state = load_state()
    start = state["track_start_ms"]
    with open(STATE_PATH, "w") as f:
        json.dump(state, f)

    # 3) 信号 + 去重叠（与第四轮 check_strat 同口径）
    raw = [i for i in range(len(bars)) if detect_pin_at_low(bars, i)]
    sig, next_free = [], -1
    for i in raw:
        if i < next_free:
            continue
        sig.append(i)
        next_free = i + HOLD
    tracked = [i for i in sig if bars[i]["t"] >= start]

    # 4) 交易幂等重建（按信号时间重算；只有最后一个信号可能处于 open）
    rows = []
    for i in tracked:
        entry = bars[i]["c"]
        if i + HOLD < len(bars):
            exit_p = bars[i + HOLD]["c"]
            gross = (exit_p - entry) / entry * 100
            rows.append([bars[i]["t"], fmt_utc(bars[i]["t"]), f"{entry:.8g}",
                         bars[i + HOLD]["t"], fmt_utc(bars[i + HOLD]["t"]),
                         f"{exit_p:.8g}", f"{gross:.4f}", f"{gross - FEE_RT:.4f}",
                         "closed"])
        else:
            rows.append([bars[i]["t"], fmt_utc(bars[i]["t"]), f"{entry:.8g}",
                         "", "", "", "", "", "open"])
    with open(TRADES_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(TRADES_HEADER)
        w.writerows(rows)

    # 5) 摘要
    net = [float(r[7]) for r in rows if r[8] == "closed"]
    print(f"\nBNB 4h pin 前向跟踪（规格：低位 pin 做多，持有 {HOLD} 根，去重叠，无止损，费 {FEE_RT}% 双边）")
    print(f"数据: {CSV_PATH}  {len(bars)} 根，最新收盘 {fmt_utc(bars[-1]['t'])}")
    print(f"跟踪开始: {fmt_utc(start)}   窗口内信号 {len(tracked)} 笔"
          f"（全部信号 {len(raw)}，去重叠跳过 {len(raw) - len(sig)}）")
    if not net:
        print(f"已完结: 0 笔  持仓中: {sum(1 for r in rows if r[8] == 'open')} 笔")
        print("（历史样本外参考：有利周期费后 +0.17%~+0.66%/笔、胜率 52~56%、PF 1.2~1.3；"
              "信号频率约 1~2 笔/月，样本积累需要时间）")
        return
    win = sum(1 for x in net if x > 0) / len(net) * 100
    wins = [x for x in net if x > 0]
    losses = [x for x in net if x <= 0]
    pf = sum(wins) / abs(sum(losses)) if losses and sum(losses) else float("inf")
    print(f"已完结: {len(net)} 笔  持仓中: {sum(1 for r in rows if r[8] == 'open')} 笔")
    print(f"费后: 胜率 {win:.1f}%  均值 {statistics.mean(net):+.3f}%/笔  "
          f"中位 {statistics.median(net):+.3f}%  最差 {min(net):+.2f}%  PF {pf:.2f}")
    print("（历史样本外参考：有利周期费后 +0.17%~+0.66%/笔、胜率 52~56%、PF 1.2~1.3）")


if __name__ == "__main__":
    main()
