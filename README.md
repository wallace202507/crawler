# Binance K 线数据管道 + 价格行为形态统计

纯 Python 标准库实现（零第三方依赖），包含三部分：

| 文件 | 作用 |
|---|---|
| `binance_kline.py` | 现货 K 线爬虫：REST 回填 + WebSocket 实时推送，写 CSV，自动计算 RSI(14)/OBV |
| `download_um_klines.py` | U 本位永续期货历史批量下载（官方行情归档 zip），用于研究统计 |
| `pattern_stats.py` | 价格行为形态的前向收益统计（胜率/均值/中位数 + 基准对比） |

## 网络环境说明（重要）

本机网络无法直连 `api.binance.com` / `fapi.binance.com` / `stream.binance.com`，
当前走币安官方公开行情镜像，数据与主站一致：

- 现货 REST：`https://data-api.binance.vision`
- 现货 WebSocket：`wss://data-stream.binance.vision:443/ws`（9443 端口不通，443 可用）
- 期货历史归档：`https://data.binance.vision`（月度 + 每日 zip）

网络环境变化后，改 `binance_kline.py` 顶部 `REST_BASE` / `WS_BASE` 即可切回官方域名。

## 用法

```bash
# 现货：回填 + 实时（默认 BTCUSDT 1h，存 data/BTCUSDT_1h.csv）
python3 binance_kline.py
python3 binance_kline.py backfill --start 2025-01-01   # 只回填
python3 binance_kline.py -s ETHUSDT -i 1m              # 换交易对/周期

# 期货：批量下载历史（默认 BTCUSDT/ETHUSDT/BNBUSDT，1h，2024-01 起）
python3 download_um_klines.py
python3 download_um_klines.py BTCUSDT -i 4h --start 2025-01

# 形态统计
python3 pattern_stats.py                          # 默认统计 data/um_*_1h.csv
python3 pattern_stats.py data/um_BTCUSDT_4h.csv   # 指定文件
```

## CSV 格式

`open_time_ms, open_time, open, high, low, close, volume, close_time_ms, close_time,
quote_volume, trades, taker_buy_volume, rsi14, obv`

- 只写**已收盘** K 线；`rsi14` 前 14 行为空（需 14 根历史起算）
- OBV 为累计型指标，绝对值依赖数据起点，分析时用其方向/斜率
- 旧格式 CSV 启动时自动补算缺失的指标列（`ensure_indicator_columns`）

`binance_kline.py` 的稳健性设计：断线自动重连、重连前 REST 补缺口、
收盘事件驱动缺口自愈（订阅生效前错过的收盘会回填补齐）、
180s 无数据帧主动重连（防"TCP 活着但数据停滞"）。

`data/` 不入库，可用上面两条下载命令重新生成。

---

# 研究进展记录

## 数据基础（2026-07-21 建立）

- U 本位永续 BTCUSDT / ETHUSDT / BNBUSDT
- 1h：22344 根/品种（2024-01-01 ~ 2026-07-19），已校验无重复、无缺口
- 4h：5586 根/品种（同区间）

## 统计对象（做多，信号收盘价入场，观察其后 5/10/20 根收益）

- **形态 A 吞没回调**：EMA50 上方且 EMA20>EMA50，最低价回踩 EMA20，看涨吞没
- **形态 B 低位 pin bar**：创 20 根新低，下影线 ≥ 2 倍实体，收盘在区间上半部

## 已确认的发现

1. **品种性格真实存在**：同一形态 BTC 上两个周期都有正期望，BNB 温和有效，
   ETH 上吞没回调做多直接为负（1h 胜率 47%，4h 短期胜率 36.6%，跨周期印证，
   约 2.9σ）。主观经验不能跨品种平移。
2. **ETH pin bar 是高胜率陷阱**（4h）：胜率 63.5%（5根）、中位数 +1.423%，
   但均值为负——小赚多次、几次巨亏打穿期望。没有尾部管理时中位数无意义。
3. **BNB 是这套做多形态最友好的品种**：4h 吞没 20 根均值 +0.633%（基准两倍），
   pin bar 5 根 +0.636%、胜率 61%，单笔优势可覆盖 ~0.1% 手续费。
4. **4h 并非天然优于 1h**：单笔优势变大但样本缩到 ~110（胜率标准误 ±4.7pp），
   除 ETH 吞没负偏外，单项结论都只是"迹象"。

## 注意事项 / 已知局限

- 基准为该区间全部 K 线的无条件前向收益；品种本身在涨时，"跑赢基准"才是真优势
- 未计手续费与滑点（U 本位 taker 单边约 0.04–0.05%）
- 已观察 6 种组合 × 2 个周期，存在多重比较带来的运气成分
- 现货爬虫与期货研究数据是两套来源（现货镜像 WS vs 期货归档 zip），不混用

## 下一步

- [ ] 分半检验（2024 vs 2025–2026），验证发现是否稳定
- [ ] 做空镜像形态（重点：ETH 吞没回调的 fade 价值）
- [ ] 量能过滤增量（信号 K 线量 > 20 均量是否提升胜率）
- [ ] 三品种合并样本提升统计功效
