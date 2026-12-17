#!/usr/bin/env python3
"""2018-12-31 市值前30币种 2018 年日线蜡烛图 + EMA20

输出 charts/top30_2018/kline/<SYM>_kline.png（27 张，BTC 在内）

EMA20 用 2017-11-15 起的收盘价预热（种子），避免年初 EMA 失真：
  镜像 USDT 对    BTC/ETH/LTC/BNB/NEO，BCH 用 BCC 旧符号（2017 已上市）
  镜像 BTC 对换算  XRP/EOS/XLM/TRX/ADA/IOTA/ETC/QTUM/XMR/DASH/ZEC/OMG/WAVES
  VEN 换算        VET（2017 年以 VEN 交易，1 VEN = 100 VET）
  Gate.io         DOGE
  DefiLlama       XTZ/MKR/DCR/XEM（镜像 2017 无数据）
冷启动：BSV（2018-11-15 分叉才诞生）、ONT（2018-03 上市）。

退化数据自动处理：XTZ/MKR/DCR 及 XEM 1-3 月仅收盘价（DefiLlama），
对应图以收盘线代替/衔接蜡烛并注明。

可选 --start/--end 截取可视区间（默认 2018 全年）；EMA 仍按 2017-11-15 预热 +
全年序列计算、仅裁剪显示（与全年版数值一致）。--out 指定输出目录。

用法: python3 plot_top30_2018_kline.py [--start 2018-03-01] [--end 2018-12-31] [--out DIR]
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

DATA_DIR = os.path.join("data", "top30_2018")
OUT_DIR = os.path.join("charts", "top30_2018", "kline")
REST_BASE = "https://data-api.binance.vision"
GATE_BASE = "https://api.gateio.ws"
DEFLI_BASE = "https://coins.llama.fi"
STEP_MS = 86400000

T0 = datetime(2018, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2018, 12, 31, tzinfo=timezone.utc)
WARMUP_START_MS = 1510704000000   # 2017-11-15T00:00:00Z
WARMUP_END_MS = 1514764799999     # 2017-12-31T23:59:59Z

# 2018-12-31 市值榜（与 fetch_top30_2018.py 一致）
RANKS = [
    ("BTCUSDT", 1), ("XRPUSDT", 2), ("ETHUSDT", 3), ("BCHUSDT", 4),
    ("EOSUSDT", 5), ("XLMUSDT", 6), ("LTCUSDT", 7), ("TRXUSDT", 9),
    ("ADAUSDT", 10), ("BSVUSDT", 11), ("BNBUSDT", 12), ("XMRUSDT", 13),
    ("IOTAUSDT", 14), ("DASHUSDT", 15), ("NEOUSDT", 16), ("ETCUSDT", 17),
    ("XEMUSDT", 18), ("ZECUSDT", 19), ("ONTUSDT", 20), ("XTZUSDT", 21),
    ("MKRUSDT", 22), ("DOGEUSDT", 23), ("VETUSDT", 24), ("OMGUSDT", 25),
    ("WAVESUSDT", 26), ("QTUMUSDT", 27), ("DCRUSDT", 28),
]

# 预热源：镜像 USDT 对（2017 已上市）
MIRROR_WARMUP = {
    "BTCUSDT": "BTCUSDT", "ETHUSDT": "ETHUSDT", "LTCUSDT": "LTCUSDT",
    "BNBUSDT": "BNBUSDT", "NEOUSDT": "NEOUSDT", "BCHUSDT": "BCCUSDT",
}
# 预热源：镜像 BTC 对 × BTCUSDT 换算
BTC_PAIR_WARMUP = {
    "XRPUSDT": "XRPBTC", "EOSUSDT": "EOSBTC", "XLMUSDT": "XLMBTC",
    "TRXUSDT": "TRXBTC", "ADAUSDT": "ADABTC", "IOTAUSDT": "IOTABTC",
    "ETCUSDT": "ETCBTC", "QTUMUSDT": "QTUMBTC", "XMRUSDT": "XMRBTC",
    "DASHUSDT": "DASHBTC", "ZECUSDT": "ZECBTC", "OMGUSDT": "OMGBTC",
    "WAVESUSDT": "WAVESBTC",
}
# 预热源：Gate.io（币安 2017 无此币种）
GATE_WARMUP = {"DOGEUSDT": "DOGE_USDT"}
# 预热源：DefiLlama
DEFLI_WARMUP = {"XTZUSDT": "coingecko:tezos", "MKRUSDT": "coingecko:maker",
                "DCRUSDT": "coingecko:decred", "XEMUSDT": "coingecko:nem"}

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


def http_json(url: str):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                return json.loads(resp.read().decode())
        except Exception as e:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def warmup_closes(name: str) -> list:
    """返回 2017-11-15~12-31 的预热收盘价列表（可能为空）。"""
    if name in MIRROR_WARMUP:
        sym = MIRROR_WARMUP[name]
        url = (f"{REST_BASE}/api/v3/klines?symbol={sym}&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        rows = http_json(url)
        return [float(r[4]) for r in rows
                if WARMUP_START_MS <= r[0] <= WARMUP_END_MS]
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
    if name == "VETUSDT":
        # 2017 年以 VEN 交易，1 VEN = 100 VET
        url = (f"{REST_BASE}/api/v3/klines?symbol=VENBTC&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        rows = http_json(url)
        url = (f"{REST_BASE}/api/v3/klines?symbol=BTCUSDT&interval=1d"
               f"&startTime={WARMUP_START_MS}&limit=100")
        btc = {r[0]: float(r[4]) for r in http_json(url)}
        return [float(r[4]) * btc[r[0]] / 100 for r in rows
                if WARMUP_START_MS <= r[0] <= WARMUP_END_MS and r[0] in btc]
    if name in GATE_WARMUP:
        pair = GATE_WARMUP[name]
        url = (f"{GATE_BASE}/api/v4/spot/candlesticks?currency_pair={pair}"
               f"&interval=1d&from={WARMUP_START_MS // 1000}"
               f"&to={WARMUP_END_MS // 1000}")
        raw = http_json(url)
        if not isinstance(raw, list):
            return []
        out = [(int(r[0]) * 1000, float(r[2])) for r in raw]   # close = r[2]
        out.sort()
        return [p for _, p in out]
    if name in DEFLI_WARMUP:
        cid = DEFLI_WARMUP[name]
        url = (f"{DEFLI_BASE}/chart/{cid}?start={WARMUP_START_MS // 1000}"
               f"&span=47&period=1d")
        try:
            raw = http_json(url)
            prices = raw["coins"][cid]["prices"]
        except (KeyError, TypeError):
            return []          # 该 id 无预热数据 → 冷启动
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
    # EMA20：2017-11-15 预热 + 2018 完整序列，再裁到可视区间（与全年版数值一致）
    closes_full = [b[4] for b in bars_full]
    seed = warmup_closes(name)
    ema_full = ema20(seed + closes_full)[len(seed):]
    seed_note = (f"（已用 2017-11-15 起 {len(seed)} 天预热）" if seed
                 else "（无预热，年初值近似）")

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
    span = ("2018" if (t_start == T0 and t_end == T1)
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
    ap = argparse.ArgumentParser(description="2018 前30币日线蜡烛图 + EMA20")
    ap.add_argument("--start", default="2018-01-01", help="可视区间起点（默认全年）")
    ap.add_argument("--end", default="2018-12-31", help="可视区间终点")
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
