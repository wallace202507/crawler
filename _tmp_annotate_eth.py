# -*- coding: utf-8 -*-
from PIL import Image, ImageDraw, ImageFont

SRC = r'C:\Users\walla\xwechat_files\heiyanquan_wfq_d74e\temp\RWTemp\2026-12\32946dac0610d48e4a439e62abdacdd2.jpg'
OUT = r'C:\Users\walla\kimicode\workdir\crawler\eth_5m_20261030_annotated.png'

im = Image.open(SRC).convert('RGB')
W, H = im.size

# --- calibration: label text BOTTOM rows sit on the price level (verified vs
# tooltip candle H/L 2359.61/2351.30 and peak 2379.55, residual <= 2 pts) ---
anchors = [(290, 2386.88), (421, 2354.64), (552, 2322.40),
           (683, 2290.15), (814, 2257.91), (942, 2225.67)]
n = len(anchors)
sy = sum(y for y, _ in anchors); sp = sum(p for _, p in anchors)
syy = sum(y * y for y, _ in anchors); syp = sum(y * p for y, p in anchors)
a = (n * syp - sy * sp) / (n * syy - sy * sy)
b = (sp - a * sy) / n
Y = lambda p: int(round((p - b) / a))
print('price/px', round(a, 5), 'intercept', round(b, 2))
print('anchor check', [(y, p, Y(p)) for y, p in anchors])

FONT_B = r'C:\Windows\Fonts\msyhbd.ttc'
FONT_R = r'C:\Windows\Fonts\msyh.ttc'
f_chip = ImageFont.truetype(FONT_B, 28)
f_chip_s = ImageFont.truetype(FONT_B, 24)
f_note = ImageFont.truetype(FONT_R, 26)
f_cap = ImageFont.truetype(FONT_R, 25)

RED = (225, 29, 72)     # short trade
GREEN = (5, 150, 105)   # short take-profit
BLUE = (37, 99, 235)    # rebound long
DRED = (185, 28, 28)    # stop

ov = Image.new('RGBA', (W, H), (0, 0, 0, 0))
d = ImageDraw.Draw(ov)

X0, X1 = 525, 2545

def band(p_hi, p_lo, rgb, fill_a=30, line_w=2):
    y_hi, y_lo = Y(p_hi), Y(p_lo)
    d.rectangle([X0, y_hi, X1, y_lo], fill=rgb + (fill_a,), outline=rgb + (230,), width=line_w)

def dashed(y, rgb, x0=X0, x1=X1, w=4, seg=20, gap=14):
    x = x0
    while x < x1:
        d.line([x, y, min(x + seg, x1), y], fill=rgb + (255,), width=w)
        x += seg + gap

def place_chip(text, cy, fill, tcolor, border=None, font=f_chip, x_left=None, x_right=None):
    bb = d.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    bw, bh = tw + 28, th + 16
    x0 = x_left if x_left is not None else x_right - bw
    x1 = x0 + bw; y0 = cy - bh // 2; y1 = cy + bh // 2
    d.rounded_rectangle([x0, y0, x1, y1], radius=9, fill=fill, outline=border, width=2)
    d.text((x0 + 14 - bb[0], y0 + 8 - bb[1]), text, font=font, fill=tcolor)
    return x0, y0, x1, y1

# --- zones (pixel-verified against actual candle structure) ---
band(2318, 2308, RED)      # short entry: breakdown retest 2,308-2,318
band(2250, 2240, GREEN)    # short cover 2,240-2,250
band(2243, 2233, BLUE)     # rebound long entry: reclaim of 2,233 level
band(2290, 2279, BLUE)     # rebound long exit 2,279-2,290

# --- stop lines ---
dashed(Y(2325), DRED)                      # short stop
dashed(Y(2222), DRED, x0=X0, x1=2200)      # long stop, stop before current-price tag

# --- chips ---
place_chip('开空区 2,308–2,318',      645, RED + (240,), (255, 255, 255, 255), x_left=555)
place_chip('止损 2,325',              Y(2325), (255, 255, 255, 245), DRED, border=DRED + (255,), font=f_chip_s, x_right=2390)
place_chip('平空区 2,240–2,250',      865, GREEN + (240,), (255, 255, 255, 255), x_left=555)
place_chip('抢反弹多 2,233–2,243',    893, BLUE + (240,), (255, 255, 255, 255), x_left=980)
place_chip('平多区 2,279–2,290',      705, BLUE + (240,), (255, 255, 255, 255), x_left=555)
place_chip('止损 2,222',              970, (255, 255, 255, 245), DRED, border=DRED + (255,), font=f_chip_s, x_right=2130)

# --- note near peak ---
d.text((1040, 268), '假突破 2,379.55 后回落', font=f_note, fill=(120, 120, 120, 255))

# --- composite chart + overlay ---
base = Image.alpha_composite(im.convert('RGBA'), ov).convert('RGB')

# --- caption strip ---
cap_h = 98
new = Image.new('RGB', (W, H + cap_h), (255, 255, 255))
new.paste(base, (0, 0))
dd = ImageDraw.Draw(new)
dd.line([0, H, W, H], fill=(200, 200, 200), width=2)
line1 = '复盘标注 | ETH/USDT 5分钟 | 2026-10-29 ~ 30 历史区间（非当前行情）'
line2 = ('红=开空区（跌破 2,305 箱体后反抽入场）　深红虚线=止损位　绿=平空止盈　蓝=抢反弹多单（收回 2,233 支撑上方入场）　|　'
         '当前多单计划的 1,243 入场 / 1,568 第一目标不在本图价格范围；2,279 止盈与图上 2,279–2,290 阻力区一致　|　仅技术复盘，非投资建议')
dd.text((30, H + 14), line1, font=f_cap, fill=(70, 70, 70))
if dd.textlength(line2, font=f_cap) > W - 60:
    f_cap = ImageFont.truetype(FONT_R, 23)
dd.text((30, H + 54), line2, font=f_cap, fill=(110, 110, 110))

new.save(OUT)
print('saved', OUT, new.size)
