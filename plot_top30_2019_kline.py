#!/usr/bin/env python3
"""2019-12-31 市值前30币种 2019 年日线蜡烛图 + EMA20

输出 charts/top30_2019/kline/<SYM>_kline.png（28 张，BTC 在内）
归一化总对比图沿用 plot_top30_2019.py 的 overview_normalized.png，本脚本不重复生成。

EMA20 用 2018-11-15 起的收盘价预热（种子），避免年初 EMA 失真：
  币安镜像预热  直接有 2018 数据的交易对
  BTC 对换算预热 XMR/DASH/ZEC/BAT/XEM
  DefiLlama 预热 MKR/LINK/ATOM/XTZ/LEO/HT/CRO（镜像 2018 无数据）
预热失败自动退化为冷启动（仅 2019 内计算）。

MKR 全年与 BSV 4-12 月仅有收盘价（DefiLlama），无真实 OHLC：
  MKR 以收盘线代替蜡烛；BSV 蜡烛段画蜡烛、退化段以收盘线衔接，均注明。

可选 --start/--end 截取可视区间（默认 2019 全年）；EMA 仍按 2018-11-15 预热 +
全年序列计算、仅裁剪显示（与全年版数值一致）。--out 指定输出目录。

用法: python3 plot_top30_2019_kline.py [--start 2019-03-01] [--end 2019-12-31] [--out DIR]
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.collections import LineCollection

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

DATA_DIR = os.path.join("data", "top30_2019")
OUT_DIR = os.path.join("charts", "top30_2019", "kline")
REST_BASE = "https://data-api.binance.vision"
GATE_BASE = "https://api.gateio.ws"
DEFLI_BASE = "https://coins.llama.fi"
STEP_MS = 86400000

T0 = datetime(2019, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2019, 12, 31, tzinfo=timezone.utc)
WARMUP_START_MS = 1542240000000   # 2018-11-15T00:00:00Z
WARMUP_END_MS = 1546300799999     # 2018-12-31T23:59:59Z

# 2019-12-31 市值榜（与 fetch/plot 2019 脚本一致）
RANKS = [
    ("BTCUSDT", 1), ("ETHUSDT", 2), ("XRPUSDT", 3), ("BCHUSDT", 5),
    ("LTCUSDT", 6), ("EOSUSDT", 7), ("BNBUSDT", 8), ("BSVUSDT", 9),
    ("XLMUSDT", 10), ("TRXUSDT", 11), ("ADAUSDT", 12), ("XMRUSDT", 13),
    ("LEOUSDT", 14), ("XTZUSDT", 15), ("LINKUSDT", 16), ("ATOMUSDT", 17),
    ("HTUSDT", 18), ("NEOUSDT", 19), ("IOTAUSDT", 20), ("ETCUSDT", 22),
    ("CROUSDT", 23), ("MKRUSDT", 24), ("DASHUSDT", 25), ("ONTUSDT", 26),
    ("ZECUSDT", 27), ("BATUSDT", 28), ("XEMUSDT", 29), ("VETUSDT", 30),
]

# 预热源：镜像交易对（2018 有数据）
MIRROR_WARMUP = {
    "BTCUSDT": "BTCUSDT", "ETHUSDT": "ETHUSDT", "XRPUSDT": "XRPUSDT",
    "BCHUSDT": "BCHABCUSDT", "LTCUSDT": "LTCUSDT", "EOSUSDT": "EOSUSDT",
    "BNBUSDT": "BNBUSDT", "BSVUSDT": "BCHSVUSDT", "XLMUSDT": "XLMUSDT",
    "TRXUSDT": "TRXUSDT", "ADAUSDT": "ADAUSDT", "NEOUSDT": "NEOUSDT",
    "IOTAUSDT": "IOTAUSDT", "ETCUSDT": "ETCUSDT", "ONTUSDT": "ONTUSDT",
    "VETUSDT": "VETUSDT",
}
# 预热源：BTC 交易对换算（USDT 对 2018 无数据）
BTC_PAIR_WARMUP = {
    "XMRUSDT": "XMRBTC", "DASHUSDT": "DASHBTC", "ZECUSDT": "ZECBTC",
    "BATUSDT": "BATBTC", "XEMUSDT": "XEMBTC",
}
# 预热源：DefiLlama（镜像 2018 无数据或币种不在镜像）
DEFLI_WARMUP = {
    "MKRUSDT": "coingecko:maker", "LINKUSDT": "coingecko:chainlink",
    "ATOMUSDT": "coingecko:cosmos", "XTZUSDT": "coingecko:tezos",
    "LEOUSDT": "coingecko:unus-sed-leo", "HTUSDT": "coingecko:huobi-token",
    "CROUSDT": "coingecko:crypto-com-chain",
}

# 制图规范
SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
UP, DOWN = "#d13438", "#1a9e54"      # 红涨绿跌（仓库惯例）
EMA_COLOR = "#6250d6"                 # EMA20 线（紫）
CLOSE_COLOR = "#2a78d6"               # 退化数据的收盘线（蓝）


def http_json(url: str) -> list:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def warmup_closes(name: str) -> list:
    """返回 2018-11-15~12-31 的预热收盘价列表（可能为空）。"""
    if name in MIRROR_WARMUP:
        sym = MIRROR_WARMUP[name]
        url = (f"{REST_BASE}/api/v3/klines?symbol={sym}&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        rows = http_json(url)
        return [float(r[4]) for r in rows if WARMUP_START_MS <= r[0] <= WARMUP_END_MS]
    if name in BTC_PAIR_WARMUP:
        sym = BTC_PAIR_WARMUP[name]
        url = (f"{REST_BASE}/api/v3/klines?symbol={sym}&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        rows = http_json(url)
        url = (f"{REST_BASE}/api/v3/klines?symbol=BTCUSDT&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        btc = {r[0]: float(r[4]) for r in http_json(url)}
        return [float(r[4]) * btc[r[0]] for r in rows
                if WARMUP_START_MS <= r[0] <= WARMUP_END_MS and r[0] in btc]
    if name in DEFLI_WARMUP:
        cid = DEFLI_WARMUP[name]
        url = (f"{DEFLI_BASE}/chart/{cid}?start={WARMUP_START_MS // 1000}"
               f"&span=47&period=1d")
        try:
            raw = http_json(url)
            prices = raw["coins"][cid]["prices"]
        except (KeyError, TypeError):
            return []          # 该 id 无预热数据（如上市前）→ 冷启动
        out = []
        for p in prices:
            t = p["timestamp"] * 1000
            if WARMUP_START_MS <= t <= WARMUP_END_MS:
                out.append((t, p["price"]))
        out.sort()
        return [p for _, p in out]
    return []


def ema20(values: list) -> list:
    """EWM span=20 adjust=False，与 pandas 一致。返回与输入等长列表。"""
    alpha = 2 / (20 + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else alpha * v + (1 - alpha) * prev
        out.append(prev)
    return out


def load_ohlc(name: str) -> list:
    """读 CSV，返回 [(datetime, o, h, l, c), ...]。"""
    with open(os.path.join(DATA_DIR, f"{name}_1d.csv"), newline="") as f:
        rows = list(csv.reader(f))[1:]
    out = []
    for r in rows:
        t = datetime.strptime(r[1], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        out.append((t, float(r[2]), float(r[3]), float(r[4]), float(r[5])))
    return out


def style_axes(ax):
    ax.set_facecolor(SURFACE)
    ax.tick_params(colors=MUTED, labelsize=8)
    for s in ax.spines.values():
        s.set_color(AXIS)
    ax.grid(True, color=GRID, linewidth=0.7)
    ax.set_axisbelow(True)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))


def plot_one(name: str, rank: int, t_start: datetime, t_end: datetime,
             out_dir: str):
    bars_full = load_ohlc(name)
    if not bars_full:
        print(f"[{rank:>2}] {name}: 无数据，跳过")
        return
    # EMA20：2018-11-15 预热 + 2019 完整序列，再裁到可视区间（与全年版数值一致）
    closes_full = [b[4] for b in bars_full]
    seed = warmup_closes(name)
    ema_full = ema20(seed + closes_full)[len(seed):]
    seed_note = f"（已用 2018-11-15 起 {len(seed)} 天预热）" if seed else "（无预热，年初值近似）"

    # 可视区间切片
    vis = [(i, b) for i, b in enumerate(bars_full) if t_start <= b[0] <= t_end]
    if not vis:
        print(f"[{rank:>2}] {name}: 区间内无数据，跳过")
        return
    i0 = vis[0][0]
    bars = [v[1] for v in vis]
    ema = ema_full[i0:i0 + len(bars)]

    # 蜡烛与 EMA 统一用 matplotlib 日期坐标（整数索引会与日期 xlim 冲突）
    x = mdates.date2num([b[0] for b in bars])
    t_orig = [b[0] for b in bars]
    closes = [b[4] for b in bars]

    # 真实 OHLC 与否
    real = [b[2] > b[3] for b in bars]   # high > low 视为真实蜡烛
    n_real = sum(real)

    fig, ax = plt.subplots(figsize=(13, 7.5))
    style_axes(ax)

    if n_real == 0:
        # 仅收盘价数据：收盘线代替蜡烛
        ax.plot(x, closes, color=CLOSE_COLOR, lw=1.2, zorder=5,
                solid_capstyle="round", label="收盘价")
        data_note = "（数据源仅收盘价，以收盘线代替蜡烛）"
    else:
        # 蜡烛（真实 OHLC 行，x 用 date2num 值）
        idx = [i for i, b in enumerate(bars) if real[i]]
        xr = [x[i] for i in idx]
        colors = [UP if bars[i][4] >= bars[i][1] else DOWN for i in idx]
        wicks = LineCollection([[(x[i], bars[i][3]), (x[i], bars[i][2])]
                                for i in idx],
                               colors=colors, linewidths=0.7, zorder=4)
        ax.add_collection(wicks)
        ax.bar(xr, [bars[i][4] - bars[i][1] for i in idx], width=0.72,
               bottom=[min(bars[i][1], bars[i][4]) for i in idx],
               color=colors, edgecolor=colors, zorder=5)
        data_note = ""
        if n_real < len(bars):
            # 退化段用收盘线衔接
            ax.plot(x, closes, color=CLOSE_COLOR, lw=1.0, zorder=3,
                    solid_capstyle="round")
            data_note = "（部分时段仅收盘价数据，以收盘线衔接）"

    ax.plot(x, ema, color=EMA_COLOR, lw=1.3, zorder=6, label="EMA20")

    ax.set_yscale("log")
    ax.set_ylabel("价格 (USDT，对数)", color=INK2, fontsize=9)
    span = ("2019" if (t_start == T0 and t_end == T1)
            else f"{t_start:%Y-%m} ~ {t_end:%Y-%m}")
    ax.set_title(f"{name.replace('USDT', '')} 日线蜡烛图 + EMA20 · {span}",
                 color=INK, fontsize=14, fontweight="bold", pad=12)
    mult = closes[-1] / closes[0]
    start_note = (f"上市 {t_orig[0]:%Y-%m-%d}  " if t_orig[0] > t_start
                  else f"{t_start:%Y-%m-%d} 起  ")
    ax.text(0.005, 1.012,
            f"{start_note}${closes[0]:,.4g}  →  ${closes[-1]:,.4g}"
            f"  ·  区间 ×{mult:.2f}（市值榜第 {rank} 名）· EMA20{seed_note}"
            f"{data_note}",
            transform=ax.transAxes, color=INK2, fontsize=8)
    ax.legend(loc="upper left", fontsize=8.5, frameon=False, labelcolor=INK2)
    ax.set_xlim(t_start, t_end)

    fig.savefig(os.path.join(out_dir, f"{name.replace('USDT', '')}_kline.png"),
                dpi=150, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(f"[{rank:>2}] {name:<12} {len(bars):>3} 根  预热 {len(seed):>2} 天  蜡烛 {n_real}/{len(bars)}")


def main():
    ap = argparse.ArgumentParser(description="2019 前30币日线蜡烛图 + EMA20")
    ap.add_argument("--start", default="2019-01-01", help="可视区间起点（默认全年）")
    ap.add_argument("--end", default="2019-12-31", help="可视区间终点")
    ap.add_argument("--out", default=OUT_DIR, help="输出目录")
    args = ap.parse_args()
    t_start = datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    t_end = datetime.strptime(args.end, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    os.makedirs(args.out, exist_ok=True)
    print(f"输出 {args.out}，共 {len(RANKS)} 个币种，区间 {args.start} ~ {args.end}")
    for name, rank in RANKS:
        try:
            plot_one(name, rank, t_start, t_end, args.out)
        except Exception as e:
            print(f"[{rank:>2}] {name}: 失败 {e}")


if __name__ == "__main__":
    main()
