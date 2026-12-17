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
# use naive +8 wall time so the axis labels match the title (matplotlib defaults to UTC)
x = mdates.date2num([t.replace(tzinfo=None) for t in times])
o = np.array([float(r[1]) for r in raw])
h = np.array([float(r[2]) for r in raw])
l = np.array([float(r[3]) for r in raw])
c = np.array([float(r[4]) for r in raw])
v = np.array([float(r[5]) for r in raw])
qv = np.array([float(r[7]) for r in raw])

last = c[-1]
chg = (last / o[0] - 1) * 100
hi, lo = h.max(), l.min()
print(f'window {times[0]:%Y-%m-%d %H:%M} ~ {times[-1]:%Y-%m-%d %H:%M} (UTC+8), candles={len(raw)}')
print(f'last={last:.2f}  open24={o[0]:.2f}  chg={chg:+.2f}%  high={hi:.2f}  low={lo:.2f}  vol={qv.sum()/1e9:.2f}B USDT')

fig, (ax, axv) = plt.subplots(2, 1, figsize=(15, 8), sharex=True,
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

ax.axhline(last, color='#888', linestyle='--', linewidth=0.8)
ax.annotate(f'{last:,.2f}', xy=(1.0, last), xycoords=('axes fraction', 'data'),
            xytext=(4, 0), textcoords='offset points', va='center',
            fontsize=10, color='white', backgroundcolor='#333')
ax.axhline(hi, color='#F6465D', linestyle=':', linewidth=0.7, alpha=0.6)
ax.axhline(lo, color='#2EBD85', linestyle=':', linewidth=0.7, alpha=0.6)

ax.set_title(f'BTC/USDT  5分钟 · 最近24小时   '
             f'{times[0]:%m-%d %H:%M} ~ {times[-1]:%m-%d %H:%M} (UTC+8)   '
             f'现价 {last:,.2f}  ({chg:+.2f}%)    24h高 {hi:,.2f}  低 {lo:,.2f}  量 {qv.sum()/1e9:.2f}B USDT',
             fontsize=12, loc='left')
axv.set_ylabel('成交量', fontsize=9)
for a in (ax, axv):
    a.yaxis.tick_right()
    a.grid(True, alpha=0.15)
ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
ax.xaxis.set_major_locator(mdates.HourLocator(byhour=range(0, 24, 3)))
ax.tick_params(axis='both', labelsize=9)
axv.set_xlabel('时间 (UTC+8)', fontsize=9)

OUT = r'C:\Users\walla\kimicode\workdir\crawler\btc_24h_5m.png'
fig.savefig(OUT, dpi=150, bbox_inches='tight')
print('saved', OUT)
