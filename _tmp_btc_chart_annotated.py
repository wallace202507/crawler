# -*- coding: utf-8 -*-
import json
import urllib.request
from datetime import datetime, timezone, timedelta

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.patches import Rectangle

plt.rcParams['font.sans-serif'] = ['Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

URL = 'https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=5m&limit=288'
raw = json.load(urllib.request.urlopen(URL, timeout=30))
TZ = timezone(timedelta(hours=8))
times = [datetime.fromtimestamp(r[0] / 1000, tz=timezone.utc).astimezone(TZ) for r in raw]
x = mdates.date2num([t.replace(tzinfo=None) for t in times])
o, h, l, c = [np.array([float(r[k]) for r in raw]) for k in (1, 2, 3, 4)]
v = np.array([float(r[5]) for r in raw])
qv = np.array([float(r[7]) for r in raw])

last = c[-1]
chg = (last / o[0] - 1) * 100
hi, lo = h.max(), l.min()
print(f'window {times[0]:%m-%d %H:%M} ~ {times[-1]:%m-%d %H:%M} last={last:.2f}')

# --- levels from structure analysis ---
LONG_LO, LONG_HI = 47540, 47640      # shelf 47562-47595 retest
LONG_STOP = 47390                    # below 24h low 47405
SHORT_LO, SHORT_HI = 48600, 48690    # double top 48667/48688 under spike 48745
SHORT_STOP = 48800
MID_LO, MID_HI = 48075, 48100        # range mid + volume node

C_LONG, D_LONG = '#2563EB', '#1E40AF'
C_SHORT, D_SHORT = '#E11D48', '#9F1239'
C_TP, D_TP = '#059669', '#065F46'
C_STOP = '#B91C1C'

fig, (ax, axv) = plt.subplots(2, 1, figsize=(15, 8.6), sharex=True,
                              gridspec_kw={'height_ratios': [4, 1], 'hspace': 0.06})
fig.patch.set_facecolor('white')

w = 5 / 60 / 24 * 0.62
colors = np.where(c >= o, '#2EBD85', '#F6465D')
doji = np.maximum(np.abs(c - o), (hi - lo) * 0.004)
for i in range(len(x)):
    ax.vlines(x[i], l[i], h[i], color=colors[i], linewidth=0.7)
    ax.add_patch(Rectangle((x[i] - w / 2, min(o[i], c[i])), w, doji[i],
                           facecolor=colors[i], edgecolor=colors[i], linewidth=0))
axv.bar(x, v, width=w, color=colors, alpha=0.85, edgecolor='none')

# --- zones ---
for lo_, hi_, col, alpha in [(LONG_LO, LONG_HI, C_LONG, 0.16),
                             (MID_LO, MID_HI, C_TP, 0.12),
                             (SHORT_LO, SHORT_HI, C_SHORT, 0.16)]:
    ax.axhspan(lo_, hi_, color=col, alpha=alpha, zorder=0)
    ax.axhline(lo_, color=col, lw=0.9, alpha=0.7, zorder=1)
    ax.axhline(hi_, color=col, lw=0.9, alpha=0.7, zorder=1)
for y_ in (LONG_STOP, SHORT_STOP):
    ax.axhline(y_, color=C_STOP, ls=(0, (6, 4)), lw=1.4, zorder=1)

def chip(xi, y_, text, fc, ec, tc='white'):
    ax.annotate(text, xy=(x[xi], y_), xytext=(0, 0), textcoords='offset points',
                fontsize=11, fontweight='bold', color=tc, va='center', ha='left',
                bbox=dict(boxstyle='round,pad=0.42', fc=fc, ec=ec, lw=1.2), zorder=5)

chip(156, (LONG_LO + LONG_HI) / 2, '多单开仓 47,540–47,640', C_LONG, D_LONG)
chip(156, LONG_STOP, '多单止损 47,390', 'white', C_STOP, tc=C_STOP)
chip(10, (SHORT_LO + SHORT_HI) / 2, '空单开仓 48,600–48,690', C_SHORT, D_SHORT)
chip(10, SHORT_STOP, '空单止损 48,800', 'white', C_STOP, tc=C_STOP)
chip(70, (MID_LO + MID_HI) / 2, '止盈① 48,075–48,100（中轴）', C_TP, D_TP)

# current price
ax.axhline(last, color='#888', linestyle='--', linewidth=0.8)
ax.annotate(f'{last:,.2f}', xy=(1.0, last), xycoords=('axes fraction', 'data'),
            xytext=(4, 0), textcoords='offset points', va='center',
            fontsize=10, color='white', backgroundcolor='#333')

ax.set_ylim(47320, 48880)
ax.set_title(f'BTC/USDT  5分钟 · 最近24小时 · 区间策略标注    '
             f'{times[0]:%m-%d %H:%M} ~ {times[-1]:%m-%d %H:%M} (UTC+8)   '
             f'现价 {last:,.2f}  ({chg:+.2f}%)    24h高 {hi:,.2f}  低 {lo:,.2f}',
             fontsize=12, loc='left')
axv.set_ylabel('成交量', fontsize=9)
for a in (ax, axv):
    a.yaxis.tick_right()
    a.grid(True, alpha=0.15)
ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
ax.xaxis.set_major_locator(mdates.HourLocator(byhour=range(0, 24, 3)))
ax.tick_params(axis='both', labelsize=9)
axv.set_xlabel('时间 (UTC+8)', fontsize=9)

footer = ('区间策略（回调挂单，现价在区间中部/成交密集区，不追单）：\n'
          '多单：47,540–47,640 入场（47,560–47,600 支撑架两次测试），止损 47,390（跌破 24h 低点 47,405 失效），'
          '止盈① 48,075–48,100（区间中轴/成交密集区，约 2.5R），止盈② 48,600–48,690（对侧阻力，约 5R）。\n'
          '空单：48,600–48,690 入场（双顶 48,667/48,688，尖峰 48,745 下方），止损 48,800（突破前高失效），'
          '止盈① 48,075–48,100（约 3.5R），止盈② 47,540–47,640（对侧支撑，约 6.5R）。仅供技术复盘参考，非投资建议。')
fig.text(0.012, -0.03, footer, fontsize=9.2, va='top', color='#444')

OUT = r'C:\Users\walla\kimicode\workdir\crawler\btc_24h_5m_annotated.png'
fig.savefig(OUT, dpi=150, bbox_inches='tight')
print('saved', OUT)
