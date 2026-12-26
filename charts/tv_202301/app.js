/* TradingView 风格交互 K 线（lightweight-charts v5）
 * 数据由 export_tv_chart.py 生成，与 plot_top20vol.py 同源（EMA20 前 2 个月预热、每币专属色）。
 * 功能：滚轮缩放 / 拖动平移 / 十字光标 / 周期切换 / 单币-全币对比 /
 *       划线（趋势线·射线·水平线·矩形·斐波那契，可拖动编辑、右键删除）。
 */
(function () {
  "use strict";
  var LC = window.LightweightCharts;
  var META = window.TV_META;
  if (!LC || !META) { alert("缺少库或数据文件（lib/ 与 meta.js 需和本页同目录）"); return; }

  // ---------- 与 PNG 同款配色 ----------
  var SURFACE = "#fcfcfb", INK = "#0b0b0b", INK2 = "#52514e", MUTED = "#898781",
      GRID = "#e1e0d9", AXIS = "#c3c2b7", UP = "#d13438", DOWN = "#1a9e54";
  var FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
  var FIBEXT_LEVELS = [0.272, 0.618, 1, 1.272, 1.618, 2.618, 4.236];
  var TOOLS = [
    { id: "cursor", label: "光标" },
    { id: "seg", label: "趋势线" },
    { id: "iseg", label: "倾斜线段" },
    { id: "ray", label: "射线" },
    { id: "hline", label: "水平线" },
    { id: "hseg", label: "水平线段" },
    { id: "rect", label: "矩形" },
    { id: "fib", label: "斐波那契" },
    { id: "fibext", label: "斐波那契扩展" },
    { id: "ret50", label: "50%回调" },
    { id: "abcd", label: "AB=CD" },
    { id: "buy", label: "买点" },
    { id: "sell", label: "卖点" },
  ];
  var RANGES = [
    { id: "all", label: "全部", bars: 0 },
    { id: "7d", label: "7天", bars: 7 },
    { id: "3d", label: "3天", bars: 3 },
    { id: "1d", label: "1天", bars: 1 },
    { id: "12h", label: "12小时", bars: 0.5 },
  ];

  // ---------- 状态 ----------
  var state = {
    iv: null, sym: null, view: "single", tool: "cursor", showVolume: true,
    drawings: {},           // "iv|sym" -> [{type, pts, color}]
    pending: null,          // 拖画中 {type, pts, color, startPx}
    edit: null,             // 拖拽编辑 {key, idx, mode, anchor, startTP, orig}
    ghost: null,            // AB=CD 单击取点时的悬停预览点
    loadSeq: 0,
    replay: {
      active: false, cursor: 0, playing: false, speed: 1,
      frame: null, lastTs: 0, accum: 0,
    },
    paper: {
      initialBalance: 100000, balance: 100000,
      positions: [], history: [], nextId: 1,
      lastProcessed: null, lastBarIndex: null, lastPrice: null,
      notice: "",
    },
  };
  var data = null;          // 当前币数据
  var candleSeries = null, volUp = null, volDn = null, emaSeries = null;
  var cmpSeries = [], cmpBaseLine = null;
  var redrawFrame = null;
  var prec = 2;

  // ---------- DOM ----------
  var $ = function (id) { return document.getElementById(id); };
  var chartEl = $("chart"), overlayEl = $("overlay"), legendEl = $("legend"),
      titleEl = $("title"), hintEl = $("hint"), symSel = $("symSel"),
      ivBar = $("ivBar"), viewBar = $("viewBar"), rangeBar = $("rangeBar"),
      toolBar = $("toolBar"), btnUndo = $("btnUndo"), btnClear = $("btnClear"),
      btnReplay = $("btnReplay"), replayBar = $("replayBar"),
      replayStart = $("replayStart"), btnReplaySet = $("btnReplaySet"),
      btnReplayPrev = $("btnReplayPrev"), btnReplayPlay = $("btnReplayPlay"),
      btnReplayNext = $("btnReplayNext"), btnReplayExit = $("btnReplayExit"),
      replaySpeed = $("replaySpeed"), replayStatus = $("replayStatus"),
      btnVolume = $("btnVolume"), tpPctInput = $("tpPct"),
      slPctInput = $("slPct"), btnPaper = $("btnPaper"),
      paperPanel = $("paperPanel"), btnPaperClose = $("btnPaperClose"),
      paperStatus = $("paperStatus"), paperEquity = $("paperEquity"),
      paperBalance = $("paperBalance"), paperUnrealized = $("paperUnrealized"),
      paperRealized = $("paperRealized"), paperAmount = $("paperAmount"),
      paperTpPct = $("paperTpPct"), paperSlPct = $("paperSlPct"),
      btnPaperBuy = $("btnPaperBuy"), btnPaperSell = $("btnPaperSell"),
      btnPaperCloseLong = $("btnPaperCloseLong"),
      btnPaperCloseShort = $("btnPaperCloseShort"),
      btnPaperCloseAll = $("btnPaperCloseAll"), btnPaperReset = $("btnPaperReset"),
      paperPositions = $("paperPositions"), paperHistory = $("paperHistory");
  var drawSel = null, btnDelete = null;
  var octx = overlayEl.getContext("2d");

  // ---------- 工具函数 ----------
  function fmtVol(v) {
    if (v == null || isNaN(v)) return "–";
    if (v >= 1e9) return (v / 1e9).toFixed(2) + "B";
    if (v >= 1e6) return (v / 1e6).toFixed(2) + "M";
    if (v >= 1e3) return (v / 1e3).toFixed(1) + "K";
    return v.toFixed(0);
  }
  function fmtPrice(p) {
    if (p == null || isNaN(p)) return "–";
    if (p >= 1000) return p.toLocaleString("en-US", { maximumFractionDigits: Math.min(2, prec) });
    if (p >= 1) return p.toFixed(Math.min(2, prec));
    return p.toFixed(prec);
  }
  function fmtTime(t) {
    var d = new Date(t * 1000);
    return d.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" }) +
      " " + d.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  }
  function coinColor() { return data && data.col ? data.col : INK; }
  function dKey() { return state.iv + "|" + state.sym; }
  function evPoint(e) {
    var r = chartEl.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  }
  function coordToTP(pt) {
    var t = chart.timeScale().coordinateToTime(pt.x);
    var p = candleSeries ? candleSeries.coordinateToPrice(pt.y) : null;
    return t == null || p == null ? null : { time: t, price: Math.max(1e-9, p) };
  }
  function tp2px(tp) {
    var vr = chart.timeScale().getVisibleRange();
    if (!vr || vr.from == null || vr.to == null) return null;
    var lo = Math.min(vr.from, vr.to), hi = Math.max(vr.from, vr.to);
    var t = Math.min(Math.max(tp.time, lo), hi);
    var x = chart.timeScale().timeToCoordinate(t);
    var y = candleSeries ? candleSeries.priceToCoordinate(tp.price) : null;
    return x == null || y == null ? null : { x: x, y: y };
  }
  function interp(a, b, t) {
    return { time: a.time + (b.time - a.time) * t, price: a.price + (b.price - a.price) * t };
  }
  function distToSeg(p, a, b) {
    var dx = b.x - a.x, dy = b.y - a.y;
    var len2 = dx * dx + dy * dy;
    if (!len2) return Math.hypot(p.x - a.x, p.y - a.y);
    var t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / len2));
    return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
  }
  function fmtDate(sec) {
    return new Date(sec * 1000).toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
  }
  function fmtAxisDate(sec, tickType) {
    if (!META.multiYear) return fmtDate(sec);
    var d = new Date(sec * 1000);
    var mm = String(d.getMonth() + 1).padStart(2, "0");
    var dd = String(d.getDate()).padStart(2, "0");
    if (tickType === 0) return String(d.getFullYear());
    if (tickType === 1) return d.getFullYear() + "-" + mm;
    if (tickType === 2) return mm + "-" + dd;
    if (tickType === 3) {
      return String(d.getHours()).padStart(2, "0") + ":" +
        String(d.getMinutes()).padStart(2, "0");
    }
    if (tickType === 4) {
      return String(d.getHours()).padStart(2, "0") + ":" +
        String(d.getMinutes()).padStart(2, "0") + ":" +
        String(d.getSeconds()).padStart(2, "0");
    }
    return String(d.getFullYear()).slice(-2) + "-" + mm + "-" + dd;
  }
  function snapBarTime(sec) {
    if (!data || !data.t.length) return sec;
    var lo = 0, hi = data.t.length - 1;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (data.t[mid] < sec) lo = mid + 1;
      else hi = mid;
    }
    if (lo > 0 && Math.abs(data.t[lo - 1] - sec) <= Math.abs(data.t[lo] - sec)) {
      return data.t[lo - 1];
    }
    return data.t[lo];
  }
  function timeVisible(sec) {
    var vr = chart.timeScale().getVisibleRange();
    if (!vr || vr.from == null || vr.to == null) return false;
    var lo = Math.min(vr.from, vr.to), hi = Math.max(vr.from, vr.to);
    return sec >= lo && sec <= hi;
  }
  function toLocalInput(sec) {
    var d = new Date(sec * 1000);
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000)
      .toISOString().slice(0, 16);
  }
  function parseLocalInput(value) {
    var ms = new Date(value).getTime();
    return isNaN(ms) ? null : Math.floor(ms / 1000);
  }

  // ---------- 图表 ----------
  var chart = LC.createChart(chartEl, {
    autoSize: true,
    layout: {
      background: { type: LC.ColorType.Solid, color: SURFACE },
      textColor: INK2, fontSize: 12, attributionLogo: false,
    },
    grid: { vertLines: { color: GRID }, horzLines: { color: GRID } },
    crosshair: {
      mode: LC.CrosshairMode.Normal,
      vertLine: { color: MUTED, width: 1, style: LC.LineStyle.Dashed, labelBackgroundColor: MUTED },
      horzLine: { color: MUTED, width: 1, style: LC.LineStyle.Dashed, labelBackgroundColor: MUTED },
    },
    rightPriceScale: { borderColor: AXIS, scaleMargins: { top: 0.06, bottom: 0.22 } },
    timeScale: {
      borderColor: AXIS, timeVisible: true, secondsVisible: false,
      minBarSpacing: META.multiYear ? 0.01 : 0.5,
      tickMarkFormatter: function (t, type) { return fmtAxisDate(t, type); },
    },
    localization: { locale: "zh-CN", priceFormatter: function (p) { return fmtPrice(p); } },
    handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
    handleScale: { mouseWheel: true, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true },
  });
  try {
    LC.createTextWatermark(chart.panes()[0], {
      lines: [{ text: META.month + " · 币安镜像", color: "rgba(11,11,11,0.05)", fontSize: 42 }],
      horzAlign: "center", vertAlign: "center",
    });
  } catch (e) { /* 版本不支持则忽略 */ }

  // ---------- 数据加载（按需注入 <script>，本地双击即可用） ----------
  function ensureP(iv, sym) {
    return new Promise(function (res, rej) {
      var g = window["TV_" + iv];
      if (g && g[sym]) return res(g[sym]);
      var s = document.createElement("script");
      s.src = "data_" + iv + "/" + sym + ".js";
      s.onload = function () {
        var d = window["TV_" + iv] && window["TV_" + iv][sym];
        d ? res(d) : rej(new Error("数据为空: " + sym));
      };
      s.onerror = function () { rej(new Error("数据加载失败: " + s.src)); };
      document.head.appendChild(s);
    });
  }
  function calcPrec(d) {
    var p = Math.abs(d.last);
    prec = (p > 0) ? Math.max(0, Math.min(8, 2 - Math.floor(Math.log10(p)))) : 2;
  }

  // ---------- 视图渲染 ----------
  function clearSeries() {
    cmpSeries.forEach(function (s) { try { chart.removeSeries(s); } catch (e) { /* ignore */ } });
    cmpSeries = []; cmpBaseLine = null;
    if (candleSeries) { try { chart.removeSeries(candleSeries); } catch (e) { /* ignore */ } }
    if (volUp) { try { chart.removeSeries(volUp); } catch (e) { /* ignore */ } }
    if (volDn) { try { chart.removeSeries(volDn); } catch (e) { /* ignore */ } }
    if (emaSeries) { try { chart.removeSeries(emaSeries); } catch (e) { /* ignore */ } }
    candleSeries = volUp = volDn = emaSeries = null;
  }

  function applyVolumeVisibility() {
    var visible = !!state.showVolume;
    if (volUp) volUp.applyOptions({ visible: visible });
    if (volDn) volDn.applyOptions({ visible: visible });
    if (state.view === "single" && candleSeries) {
      chart.priceScale("right").applyOptions({
        scaleMargins: { top: 0.06, bottom: visible ? 0.22 : 0.04 },
      });
    }
    if (btnVolume) {
      btnVolume.classList.toggle("active", visible);
      btnVolume.setAttribute("aria-pressed", visible ? "true" : "false");
    }
  }

  function currentBarIndex() {
    if (!data) return 0;
    return state.replay.active
      ? Math.min(state.replay.cursor, data.t.length - 1)
      : data.t.length - 1;
  }
  function baseTitle() {
    return META.title || (data.n + " " + state.iv + " · " + META.month +
      " · 交易量第 " + data.r + " 名 · $" + (data.v / 1e9).toFixed(2) +
      "B · 区间 ×" + data.mult.toFixed(2) + " · EMA20（前 2 个月预热，" +
      coinColor() + " 线）");
  }
  function updateChartTitle() {
    if (!data || state.view !== "single") return;
    titleEl.textContent = baseTitle() + (state.replay.active
      ? " · 回放 " + fmtTime(data.t[currentBarIndex()]) : "");
  }
  function followReplayWindow() {
    var end = state.replay.cursor + 1;
    var span = Math.min(180, end);
    chart.timeScale().setVisibleLogicalRange({
      from: Math.max(0, end - span),
      to: end + 6,
    });
  }
  function renderSingleData(count, fit, follow) {
    if (!data || !candleSeries) return;
    var n = Math.max(1, Math.min(data.t.length, count));
    var rows = new Array(n), vu = new Array(n), vdn = new Array(n), ema = new Array(n);
    for (var i = 0; i < n; i++) {
      rows[i] = {
        time: data.t[i], open: data.o[i], high: data.h[i],
        low: data.l[i], close: data.c[i],
      };
      var up = data.c[i] >= data.o[i];
      vu[i] = up ? { time: data.t[i], value: data.vv[i] } : { time: data.t[i], value: null };
      vdn[i] = up ? { time: data.t[i], value: null } : { time: data.t[i], value: data.vv[i] };
      ema[i] = { time: data.t[i], value: data.e[i] };
    }
    candleSeries.setData(rows);
    volUp.setData(vu);
    volDn.setData(vdn);
    emaSeries.setData(ema);
    if (fit) chart.timeScale().fitContent();
    else if (follow) followReplayWindow();
    showLastLegend();
    redrawDrawings();
    updateChartTitle();
    updateReplayUI();
    updatePaperUI();
  }

  function loadSingle() {
    var seq = ++state.loadSeq, iv = state.iv, sym = state.sym;
    hintEl.textContent = "加载 " + sym.replace("USDT", "") + " " + iv + " …";
    ensureP(iv, sym).then(function (d) {
      if (seq !== state.loadSeq) return;
      data = d;
      calcPrec(d);
      clearSeries();
      candleSeries = chart.addSeries(LC.CandlestickSeries, {
        upColor: UP, downColor: DOWN, borderVisible: false,
        wickUpColor: UP, wickDownColor: DOWN,
        priceFormat: { type: "price", precision: prec, minMove: Math.pow(10, -prec) },
      });
      volUp = chart.addSeries(LC.HistogramSeries, {
        priceScaleId: "", priceFormat: { type: "volume" },
        scaleMargins: { top: 0.82, bottom: 0 }, color: "rgba(209,52,56,0.35)",
      });
      volDn = chart.addSeries(LC.HistogramSeries, {
        priceScaleId: "", priceFormat: { type: "volume" },
        scaleMargins: { top: 0.82, bottom: 0 }, color: "rgba(26,158,84,0.35)",
      });
      emaSeries = chart.addSeries(LC.LineSeries, {
        color: coinColor(),
        lineWidth: META.emaLineWidth == null ? 2 : META.emaLineWidth,
        priceLineVisible: false,
        lastValueVisible: false, crosshairMarkerVisible: false,
      });
      chart.priceScale("right").applyOptions({ mode: LC.PriceScaleMode.Normal });
      applyVolumeVisibility();
      if (state.replay.active) {
        state.replay.cursor = Math.min(state.replay.cursor, d.t.length - 1);
        renderSingleData(state.replay.cursor + 1, false, true);
      } else {
        renderSingleData(d.t.length, true, false);
      }
      hintEl.textContent = "滚轮缩放 · 拖动平移 · 双击价轴复位 · 拖动画线，或单击放置买点/卖点（AB=CD、斐波那契扩展单击取 3 点）· 悬停可拖动编辑 · 右键删除或选择后点“删除所选” · Esc 取消";
    }).catch(function (err) { hintEl.textContent = String(err && err.message || err); });
  }

  function loadCompare() {
    var seq = ++state.loadSeq, iv = state.iv;
    hintEl.textContent = "加载对比数据…";
    var coins = META.intervals[iv].coins;
    Promise.all(coins.map(function (c) { return ensureP(iv, c.s); })).then(function (list) {
      if (seq !== state.loadSeq) return;
      clearSeries();
      var ps = chart.priceScale("right");
      ps.applyOptions({ mode: LC.PriceScaleMode.Logarithmic, scaleMargins: { top: 0.05, bottom: 0.05 } });
      var btcSeries = null;
      list.forEach(function (d) {
        var n = d.t.length, rows = new Array(n), i;
        for (i = 0; i < n; i++) rows[i] = { time: d.t[i], value: d.c[i] / d.f * 100 };
        var series = chart.addSeries(LC.LineSeries, {
          color: d.col, lineWidth: d.s === "BTCUSDT" ? 3 : 1.6,
          priceLineVisible: false, lastValueVisible: true,
          title: d.n + " ×" + d.mult.toFixed(2),
        });
        series.setData(rows);
        cmpSeries.push(series);
        if (d.s === "BTCUSDT") btcSeries = series;
      });
      if (btcSeries) {
        cmpBaseLine = btcSeries.createPriceLine({
          price: 100, color: AXIS, lineWidth: 1,
          lineStyle: LC.LineStyle.Dashed, axisLabelVisible: false, title: "",
        });
      }
      chart.timeScale().fitContent();
      titleEl.textContent = META.month + " 币安现货交易量前 20 对比 · 月初收盘 = 100 · 对数轴 · 颜色同单币图";
      legendEl.innerHTML = "归一化对比 · 月初收盘 = 100 · 线尾标签 ×区间涨幅 · 灰线 = 无专属色";
      hintEl.textContent = "滚轮缩放 · 拖动平移 · 双击价轴复位（对比视图暂不支持划线）";
    }).catch(function (err) { hintEl.textContent = String(err && err.message || err); });
  }

  // ---------- 回放 ----------
  function stopReplayPlayback() {
    if (state.replay.frame != null) {
      window.cancelAnimationFrame(state.replay.frame);
    }
    state.replay.frame = null;
    state.replay.playing = false;
    state.replay.lastTs = 0;
    state.replay.accum = 0;
  }
  function updateReplayUI() {
    if (!btnReplay || !replayBar) return;
    var enabled = !!META.replay;
    btnReplay.hidden = !enabled;
    btnReplay.classList.toggle("active", state.replay.active);
    replayBar.hidden = !(enabled && state.replay.active);
    if (!enabled || !data || state.view !== "single") return;

    var last = data.t.length - 1;
    var cursor = currentBarIndex();
    replayStatus.textContent = state.replay.active
      ? fmtTime(data.t[cursor]) + " · " + (cursor + 1) + "/" + data.t.length + " 根"
      : "";
    btnReplaySet.disabled = !state.replay.active;
    btnReplayPrev.disabled = !state.replay.active || cursor <= 0;
    btnReplayNext.disabled = !state.replay.active || cursor >= last;
    btnReplayPlay.disabled = !state.replay.active || cursor >= last;
    btnReplayPlay.textContent = state.replay.playing ? "暂停" : "播放";
    replaySpeed.disabled = !state.replay.active;
  }
  function exitReplay(renderData) {
    stopReplayPlayback();
    state.replay.active = false;
    if (replayBar) replayBar.hidden = true;
    if (renderData && data && candleSeries) {
      renderSingleData(data.t.length, true, false);
    } else {
      updateChartTitle();
      updateReplayUI();
    }
  }
  function enterReplay() {
    if (!META.replay || !data || state.view !== "single" || !replayBar) return;
    cancelTransient();
    stopReplayPlayback();
    state.replay.active = true;
    state.replay.cursor = Math.max(0, Math.min(data.t.length - 1,
      Math.floor((data.t.length - 1) * 0.70)));
    replayStart.min = toLocalInput(data.t[0]);
    replayStart.max = toLocalInput(data.t[data.t.length - 1]);
    replayStart.value = toLocalInput(data.t[state.replay.cursor]);
    setTool("cursor");
    paperResetToCursor(state.replay.cursor);
    renderSingleData(state.replay.cursor + 1, false, true);
  }
  function setReplayStartFromInput() {
    if (!state.replay.active || !data || !replayStart.value) return;
    var target = parseLocalInput(replayStart.value);
    if (target == null) return;
    var idx = 0;
    while (idx < data.t.length && data.t[idx] < target) idx++;
    if (idx >= data.t.length) idx = data.t.length - 1;
    stopReplayPlayback();
    state.replay.cursor = idx;
    replayStart.value = toLocalInput(data.t[idx]);
    paperResetToCursor(idx);
    renderSingleData(idx + 1, false, true);
  }
  function stepReplay(delta) {
    if (!state.replay.active || !data) return;
    stopReplayPlayback();
    var next = Math.max(0, Math.min(data.t.length - 1,
      state.replay.cursor + delta));
    state.replay.cursor = next;
    if (delta < 0) paperResetToCursor(next);
    else paperProcessTo(next);
    renderSingleData(state.replay.cursor + 1, false, true);
  }
  function playbackTick(ts) {
    if (!state.replay.active || !state.replay.playing || !data) return;
    if (!state.replay.lastTs) state.replay.lastTs = ts;
    var elapsed = Math.min(0.25, Math.max(0, (ts - state.replay.lastTs) / 1000));
    state.replay.lastTs = ts;
    state.replay.accum += elapsed * state.replay.speed * 2;
    var steps = Math.floor(state.replay.accum);
    if (steps > 0) {
      state.replay.accum -= steps;
      state.replay.cursor = Math.min(data.t.length - 1,
        state.replay.cursor + steps);
      paperProcessTo(state.replay.cursor);
      renderSingleData(state.replay.cursor + 1, false, true);
      if (state.replay.cursor >= data.t.length - 1) {
        stopReplayPlayback();
        updateReplayUI();
        return;
      }
    }
    state.replay.frame = window.requestAnimationFrame(playbackTick);
  }
  function toggleReplayPlayback() {
    if (!state.replay.active || !data) return;
    if (state.replay.playing) {
      stopReplayPlayback();
      updateReplayUI();
      return;
    }
    if (state.replay.cursor >= data.t.length - 1) return;
    state.replay.playing = true;
    state.replay.lastTs = 0;
    state.replay.accum = 0;
    updateReplayUI();
    state.replay.frame = window.requestAnimationFrame(playbackTick);
  }
  function buildReplayUI() {
    if (!btnReplay || !replayBar) return;
    if (!META.replay) {
      btnReplay.hidden = true;
      replayBar.hidden = true;
      return;
    }
    btnReplay.hidden = false;
    btnReplay.onclick = function () {
      if (state.replay.active) exitReplay(true);
      else enterReplay();
    };
    btnReplaySet.onclick = setReplayStartFromInput;
    btnReplayPrev.onclick = function () { stepReplay(-1); };
    btnReplayNext.onclick = function () { stepReplay(1); };
    btnReplayPlay.onclick = toggleReplayPlayback;
    btnReplayExit.onclick = function () { exitReplay(true); };
    replaySpeed.onchange = function () {
      state.replay.speed = Number(replaySpeed.value) || 1;
    };
    state.replay.speed = Number(replaySpeed.value) || 1;
    updateReplayUI();
  }

  // ---------- 模拟交易 ----------
  function fmtMoney(value, signed) {
    if (value == null || !Number.isFinite(value)) return "–";
    var abs = Math.abs(value).toLocaleString("en-US", {
      minimumFractionDigits: 2, maximumFractionDigits: 2,
    });
    return (value < 0 ? "-" : signed && value > 0 ? "+" : "") + abs;
  }
  function paperDisplayPrice() {
    if (!data) return null;
    if (state.replay.active) return data.c[currentBarIndex()];
    if (state.paper.lastPrice != null) return state.paper.lastPrice;
    return data.c[data.t.length - 1];
  }
  function paperDisplayIndex() {
    if (!data) return 0;
    return state.replay.active ? currentBarIndex()
      : state.paper.lastBarIndex != null
        ? state.paper.lastBarIndex : data.t.length - 1;
  }
  function paperPositionPnl(pos, price) {
    return (pos.side === "buy" ? price - pos.entry : pos.entry - price) * pos.qty;
  }
  function paperResetToCursor(index) {
    if (!data) return;
    index = Math.max(0, Math.min(data.t.length - 1, index));
    state.paper.balance = state.paper.initialBalance;
    state.paper.positions = [];
    state.paper.history = [];
    state.paper.nextId = 1;
    state.paper.lastProcessed = index;
    state.paper.lastBarIndex = index;
    state.paper.lastPrice = data.c[index];
    state.paper.notice = "";
    redrawDrawings();
    updatePaperUI();
  }
  function paperSetNotice(text) {
    state.paper.notice = text;
    updatePaperUI();
  }
  function paperPositionDrawing(pos) {
    var t = data.t[pos.openIndex];
    return {
      type: pos.side,
      pts: [
        { time: t, price: pos.entry },
        { time: t, price: pos.tp },
        { time: t, price: pos.sl },
      ],
      color: pos.side === "buy" ? DOWN : UP,
    };
  }
  function paperOpen(side) {
    if (!data || !paperAmount) return;
    if (!state.replay.active) {
      paperSetNotice("请先启动回放");
      return;
    }
    var amount = parseFloat(paperAmount.value);
    var tpPct = parseFloat(paperTpPct.value);
    var slPct = parseFloat(paperSlPct.value);
    if (!Number.isFinite(amount) || amount <= 0) {
      paperSetNotice("下单金额无效");
      return;
    }
    if (amount > state.paper.balance + 1e-9) {
      paperSetNotice("可用余额不足");
      return;
    }
    if (!Number.isFinite(tpPct) || tpPct <= 0 ||
        !Number.isFinite(slPct) || slPct <= 0) {
      paperSetNotice("止盈止损需大于 0");
      return;
    }
    var idx = state.replay.cursor;
    var entry = data.c[idx];
    var buy = side === "buy";
    var tp = buy ? entry * (1 + tpPct / 100) : entry * (1 - tpPct / 100);
    var sl = buy ? entry * (1 - slPct / 100) : entry * (1 + slPct / 100);
    state.paper.balance -= amount;
    state.paper.positions.push({
      id: state.paper.nextId++, side: side, entry: entry,
      qty: amount / entry, margin: amount, tp: tp, sl: sl,
      tpPct: tpPct, slPct: slPct, openIndex: idx, openTime: data.t[idx],
    });
    state.paper.lastProcessed = idx;
    state.paper.lastBarIndex = idx;
    state.paper.lastPrice = entry;
    state.paper.notice = "";
    redrawDrawings();
    updatePaperUI();
  }
  function paperClosePosition(pos, price, reason, barIndex) {
    var pnl = paperPositionPnl(pos, price);
    state.paper.balance += Math.max(0, pos.margin + pnl);
    var idx = state.paper.positions.indexOf(pos);
    if (idx >= 0) state.paper.positions.splice(idx, 1);
    state.paper.history.unshift({
      id: pos.id, side: pos.side, entry: pos.entry, exit: price,
      qty: pos.qty, pnl: pnl, reason: reason,
      openTime: pos.openTime, closeTime: data.t[barIndex],
    });
    if (state.paper.history.length > 200) state.paper.history.length = 200;
  }
  function paperExitForBar(pos, barIndex) {
    var o = data.o[barIndex], h = data.h[barIndex], l = data.l[barIndex];
    var buy = pos.side === "buy";
    var tpHit = buy ? h >= pos.tp : l <= pos.tp;
    var slHit = buy ? l <= pos.sl : h >= pos.sl;
    if (slHit) {
      return {
        price: buy ? Math.min(o, pos.sl) : Math.max(o, pos.sl),
        reason: "止损",
      };
    }
    if (tpHit) {
      return {
        price: buy ? Math.max(o, pos.tp) : Math.min(o, pos.tp),
        reason: "止盈",
      };
    }
    return null;
  }
  function paperProcessTo(toIndex) {
    if (!data || state.paper.lastProcessed == null) return;
    if (toIndex < state.paper.lastProcessed) {
      paperResetToCursor(toIndex);
      return;
    }
    for (var i = state.paper.lastProcessed + 1; i <= toIndex; i++) {
      var toClose = [];
      for (var p = 0; p < state.paper.positions.length; p++) {
        var pos = state.paper.positions[p];
        var exit = paperExitForBar(pos, i);
        if (exit) toClose.push({ pos: pos, exit: exit });
      }
      for (var c = 0; c < toClose.length; c++) {
        paperClosePosition(toClose[c].pos, toClose[c].exit.price,
          toClose[c].exit.reason, i);
      }
      state.paper.lastPrice = data.c[i];
      state.paper.lastBarIndex = i;
    }
    state.paper.lastProcessed = toIndex;
  }
  function paperCloseSide(side) {
    if (!data) return;
    var price = paperDisplayPrice();
    var barIndex = paperDisplayIndex();
    var list = state.paper.positions.filter(function (pos) {
      return side === "all" || pos.side === side;
    });
    for (var i = 0; i < list.length; i++) {
      paperClosePosition(list[i], price, "手动平仓", barIndex);
    }
    state.paper.notice = "";
    redrawDrawings();
    updatePaperUI();
  }
  function updatePaperUI() {
    if (!paperPanel || !data) return;
    var price = paperDisplayPrice();
    var unrealized = 0, usedMargin = 0;
    for (var i = 0; i < state.paper.positions.length; i++) {
      var pos = state.paper.positions[i];
      unrealized += paperPositionPnl(pos, price);
      usedMargin += pos.margin;
    }
    var equity = state.paper.balance + usedMargin + unrealized;
    var realized = 0;
    for (var h = 0; h < state.paper.history.length; h++) {
      realized += state.paper.history[h].pnl;
    }
    paperEquity.textContent = fmtMoney(equity);
    paperBalance.textContent = fmtMoney(state.paper.balance);
    paperUnrealized.textContent = fmtMoney(unrealized, true);
    paperRealized.textContent = fmtMoney(realized, true);
    paperUnrealized.className = unrealized > 0 ? "paper-profit"
      : unrealized < 0 ? "paper-loss" : "";
    paperRealized.className = realized > 0 ? "paper-profit"
      : realized < 0 ? "paper-loss" : "";
    paperStatus.textContent = state.paper.notice || (state.replay.active
      ? "回放 " + fmtTime(data.t[paperDisplayIndex()]) + " · 价 " + fmtPrice(price)
      : "回放已暂停 · 价 " + fmtPrice(price));
    var canTrade = state.replay.active && !!data;
    btnPaperBuy.disabled = !canTrade;
    btnPaperSell.disabled = !canTrade;
    var longs = state.paper.positions.filter(function (pos) {
      return pos.side === "buy";
    }).length;
    var shorts = state.paper.positions.length - longs;
    btnPaperCloseLong.disabled = longs === 0;
    btnPaperCloseShort.disabled = shorts === 0;
    btnPaperCloseAll.disabled = state.paper.positions.length === 0;
    btnPaperReset.disabled = !data;

    if (!state.paper.positions.length) {
      paperPositions.innerHTML = '<div class="paper-row">暂无持仓</div>';
    } else {
      paperPositions.innerHTML = state.paper.positions.map(function (pos) {
        var pnl = paperPositionPnl(pos, price);
        var cls = pos.side === "buy" ? "paper-buy" : "paper-sell";
        var pnlCls = pnl >= 0 ? "paper-profit" : "paper-loss";
        return '<div class="paper-row"><span class="' + cls + '">' +
          (pos.side === "buy" ? "多" : "空") + "</span> <b>" +
          pos.qty.toFixed(6) + " BTC</b> @ " + fmtPrice(pos.entry) +
          "<br>TP " + fmtPrice(pos.tp) + " (" + pos.tpPct.toFixed(2) +
          "%) · SL " + fmtPrice(pos.sl) + " (" + pos.slPct.toFixed(2) +
          '%)<br>浮动 <span class="' + pnlCls + '">' +
          fmtMoney(pnl, true) + " USDT</span></div>";
      }).join("");
    }
    if (!state.paper.history.length) {
      paperHistory.innerHTML = '<div class="paper-row">暂无成交</div>';
    } else {
      paperHistory.innerHTML = state.paper.history.slice(0, 12).map(function (tr) {
        var cls = tr.side === "buy" ? "paper-buy" : "paper-sell";
        var pnlCls = tr.pnl >= 0 ? "paper-profit" : "paper-loss";
        return '<div class="paper-row"><span class="' + cls + '">' +
          (tr.side === "buy" ? "多" : "空") + "</span> " + tr.reason +
          " · " + fmtPrice(tr.entry) + " → " + fmtPrice(tr.exit) +
          '<br><span class="' + pnlCls + '">' + fmtMoney(tr.pnl, true) +
          " USDT</span> · " + fmtTime(tr.closeTime) + "</div>";
      }).join("");
    }
  }
  function buildPaperUI() {
    if (!btnPaper || !paperPanel) return;
    btnPaper.onclick = function () {
      if (paperPanel.hidden) {
        if (!state.replay.active) enterReplay();
        paperPanel.hidden = false;
        btnPaper.classList.add("active");
      } else {
        paperPanel.hidden = true;
        btnPaper.classList.remove("active");
      }
      updatePaperUI();
    };
    btnPaperClose.onclick = function () {
      paperPanel.hidden = true;
      btnPaper.classList.remove("active");
    };
    btnPaperBuy.onclick = function () { paperOpen("buy"); };
    btnPaperSell.onclick = function () { paperOpen("sell"); };
    btnPaperCloseLong.onclick = function () { paperCloseSide("buy"); };
    btnPaperCloseShort.onclick = function () { paperCloseSide("sell"); };
    btnPaperCloseAll.onclick = function () { paperCloseSide("all"); };
    btnPaperReset.onclick = function () {
      paperResetToCursor(state.replay.active ? state.replay.cursor : currentBarIndex());
    };
    updatePaperUI();
  }

  function setView(v) {
    if (v === state.view) return;
    if (state.replay.active) exitReplay(false);
    state.view = v;
    cancelTransient();
    if (v === "single") loadSingle(); else loadCompare();
    updateButtons();
  }

  // ---------- 图例 ----------
  function legendRow(t, o, h, l, c, v, e) {
    var chg = o ? (c - o) / o * 100 : 0;
    var col = chg >= 0 ? UP : DOWN;
    return '<b style="color:' + coinColor() + '">' + data.n + "</b> " + fmtTime(t) +
      "　O " + fmtPrice(o) + " H " + fmtPrice(h) + " L " + fmtPrice(l) +
      ' C <b style="color:' + col + '">' + fmtPrice(c) + "</b>" +
      ' <span style="color:' + col + '">' + (chg >= 0 ? "+" : "") + chg.toFixed(2) + "%</span>" +
      "　EMA20 " + fmtPrice(e) + (state.showVolume ? "　量 " + fmtVol(v) : "");
  }
  function showLastLegend() {
    if (!data || state.view !== "single") return;
    var i = currentBarIndex();
    legendEl.innerHTML = legendRow(data.t[i], data.o[i], data.h[i], data.l[i], data.c[i], data.vv[i], data.e[i]);
  }
  chart.subscribeCrosshairMove(function (param) {
    if (state.view !== "single" || !candleSeries || !data) return;
    var s = param.seriesData.get(candleSeries);
    if (s && s.time) {
      var t = typeof s.time === "number" ? s.time : 0;
      legendEl.innerHTML = legendRow(t, s.open, s.high, s.low, s.close,
        param.seriesData.get(volUp) ? param.seriesData.get(volUp).value || param.seriesData.get(volDn).value : 0,
        param.seriesData.get(emaSeries) ? param.seriesData.get(emaSeries).value : 0);
    } else {
      showLastLegend();
    }
  });

  // ---------- 划线 ----------
  function drawings() {
    var k = dKey();
    if (!state.drawings[k]) state.drawings[k] = [];
    return state.drawings[k];
  }
  function readRiskPct(input, fallback) {
    if (!input) return fallback;
    var value = parseFloat(input.value);
    if (!Number.isFinite(value)) return fallback;
    return Math.max(0.1, Math.min(100, value));
  }
  function isPosition(d) {
    return d && (d.type === "buy" || d.type === "sell") &&
      d.pts && d.pts.length >= 3;
  }
  function positionReturnPcts(d) {
    if (!isPosition(d)) return null;
    var entry = d.pts[0].price, tp = d.pts[1].price, sl = d.pts[2].price;
    if (d.type === "buy") {
      return {
        tp: (tp / entry - 1) * 100,
        sl: (sl / entry - 1) * 100,
      };
    }
    return {
      tp: (entry - tp) / entry * 100,
      sl: (entry - sl) / entry * 100,
    };
  }
  function setPositionRisk(d, tpPct, slPct) {
    if (!d || (d.type !== "buy" && d.type !== "sell")) return;
    var entry = d.pts[0];
    var buy = d.type === "buy";
    var tpPrice = buy ? entry.price * (1 + tpPct / 100)
      : entry.price * (1 - tpPct / 100);
    var slPrice = buy ? entry.price * (1 - slPct / 100)
      : entry.price * (1 + slPct / 100);
    d.pts[1] = { time: entry.time, price: Math.max(1e-9, tpPrice) };
    d.pts[2] = { time: entry.time, price: Math.max(1e-9, slPrice) };
  }
  function syncRiskInputsFromSelection() {
    if (!drawSel || drawSel.value === "") return;
    var idx = Number(drawSel.value);
    var d = drawings()[idx];
    if (!isPosition(d)) return;
    var entry = d.pts[0].price;
    var tpPct = d.type === "buy"
      ? (d.pts[1].price / entry - 1) * 100
      : (entry - d.pts[1].price) / entry * 100;
    var slPct = d.type === "buy"
      ? (1 - d.pts[2].price / entry) * 100
      : (d.pts[2].price / entry - 1) * 100;
    if (tpPctInput) tpPctInput.value = Math.max(0.1, tpPct).toFixed(2);
    if (slPctInput) slPctInput.value = Math.max(0.1, slPct).toFixed(2);
  }
  function applyRiskSettingsToSelected() {
    if (!drawSel || drawSel.value === "") return;
    var d = drawings()[Number(drawSel.value)];
    if (!isPosition(d)) return;
    setPositionRisk(d, readRiskPct(tpPctInput, 4), readRiskPct(slPctInput, 2));
    redrawDrawings();
    updateButtons();
  }
  function drawingTypeLabel(type) {
    for (var i = 0; i < TOOLS.length; i++) {
      if (TOOLS[i].id === type) return TOOLS[i].label;
    }
    return "画线";
  }
  function drawingSummary(d) {
    if (!d.pts || !d.pts.length) return "";
    var a = d.pts[0], b = d.pts.length > 1 ? d.pts[d.pts.length - 1] : null;
    if (d.type === "buy" || d.type === "sell") {
      var risk = positionReturnPcts(d);
      if (!risk) return fmtDate(a.time) + " " + fmtPrice(a.price);
      return fmtDate(a.time) + " " + fmtPrice(a.price) +
        " · TP " + (risk.tp >= 0 ? "+" : "") + risk.tp.toFixed(2) +
        "% · SL " + risk.sl.toFixed(2) + "%";
    }
    if (d.type === "hline" || d.type === "hseg") {
      return fmtPrice(a.price);
    }
    if (!b) return fmtDate(a.time) + " " + fmtPrice(a.price);
    if (d.type === "rect" || d.type === "fib" || d.type === "ret50") {
      return fmtPrice(a.price) + " → " + fmtPrice(b.price);
    }
    return fmtDate(a.time) + " " + fmtPrice(a.price) + " → " +
      fmtDate(b.time) + " " + fmtPrice(b.price);
  }
  function refreshDrawingOptions() {
    if (!drawSel) return;
    var list = drawings();
    var previous = drawSel.value;
    drawSel.innerHTML = "";
    if (!list.length) {
      drawSel.appendChild(new Option("暂无画线", ""));
      drawSel.disabled = true;
      return;
    }
    drawSel.appendChild(new Option("选择画线（共 " + list.length + " 条）", ""));
    for (var i = 0; i < list.length; i++) {
      var label = drawingTypeLabel(list[i].type) + " " + (i + 1);
      var summary = drawingSummary(list[i]);
      if (summary) label += " · " + summary;
      drawSel.appendChild(new Option(label, String(i)));
    }
    drawSel.disabled = false;
    if (previous !== "" && Number(previous) < list.length) {
      drawSel.value = previous;
    }
  }
  function buildDrawingManager() {
    var group = btnUndo.parentNode;
    drawSel = document.createElement("select");
    drawSel.id = "drawSel";
    drawSel.title = "选择要删除的画线";
    drawSel.onchange = function () {
      if (btnDelete) btnDelete.disabled = drawSel.value === "";
      syncRiskInputsFromSelection();
    };
    btnDelete = document.createElement("button");
    btnDelete.id = "btnDelete";
    btnDelete.textContent = "删除所选";
    btnDelete.onclick = function () {
      var idx = Number(drawSel.value);
      if (drawSel.value !== "" && Number.isInteger(idx) &&
          idx >= 0 && idx < drawings().length) {
        removeAt(idx);
      }
    };
    group.insertBefore(drawSel, btnUndo);
    group.insertBefore(btnDelete, btnUndo);
  }
  function setPanEnabled(on) {
    chart.applyOptions({
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: on,
        horzTouchDrag: on,
        vertTouchDrag: false,
      },
    });
  }
  function setTool(t) {
    state.tool = t;
    cancelTransient();
    setPanEnabled(t === "cursor");
    updateButtons();
  }
  function cancelTransient() {
    state.pending = null;
    state.edit = null;
  }
  function removeAt(idx) {
    var hadSelection = drawSel && drawSel.value !== "";
    drawings().splice(idx, 1);
    if (hadSelection) drawSel.value = "";
    redrawDrawings();
    updateButtons();
  }

  // 命中检测：返回 {idx, mode, anchor?, level?}
  function hitTest(pt, tol) {
    if (state.view !== "single" || !candleSeries) return null;
    var list = drawings();
    for (var i = list.length - 1; i >= 0; i--) {
      var d = list[i], h = hitDrawing(d, pt, tol);
      if (h) return { idx: i, mode: h.mode, anchor: h.anchor, level: h.level };
    }
    return null;
  }
  function deriveD(d) {
    var A = d.pts[0], B = d.pts[1], C = d.pts[2];
    return { time: C.time + (B.time - A.time), price: C.price + (B.price - A.price) };
  }
  function hitDrawing(d, pt, tol) {
    var a, b, k, p;
    if (d.type === "buy" || d.type === "sell") {
      var g = positionGeometry(d);
      if (!g) return null;
      var lx0 = Math.min(g.p.x, g.xEnd) - tol;
      var lx1 = Math.max(g.p.x, g.xEnd) + 72;
      if (Math.abs(pt.x - g.p.x) <= 14 && Math.abs(pt.y - g.p.y) <= 18) {
        return { mode: "whole" };
      }
      if (pt.x >= lx0 && pt.x <= lx1 && Math.abs(pt.y - g.tp.y) <= tol + 2) {
        return { mode: "tp" };
      }
      if (pt.x >= lx0 && pt.x <= lx1 && Math.abs(pt.y - g.sl.y) <= tol + 2) {
        return { mode: "sl" };
      }
      var by0 = Math.min(g.p.y, g.tp.y, g.sl.y);
      var by1 = Math.max(g.p.y, g.tp.y, g.sl.y);
      if (pt.x >= lx0 && pt.x <= lx1 && pt.y >= by0 && pt.y <= by1) {
        return { mode: "whole" };
      }
      return null;
    }
    if (d.type === "hline") {
      var y = candleSeries.priceToCoordinate(d.pts[0].price);
      if (y != null && Math.abs(pt.y - y) <= tol) return { mode: "whole" };
      return null;
    }
    if (d.type === "hseg") {
      a = tp2px(d.pts[0]); b = tp2px(d.pts[1]);
      for (k = 0; k < 2; k++) {
        p = tp2px(d.pts[k]);
        if (p && Math.hypot(pt.x - p.x, pt.y - p.y) <= tol + 3) return { mode: "anchor", anchor: k };
      }
      var hy = candleSeries.priceToCoordinate(d.pts[0].price);
      if (hy != null && a && b && pt.x >= Math.min(a.x, b.x) - tol &&
          pt.x <= Math.max(a.x, b.x) + tol && Math.abs(pt.y - hy) <= tol) return { mode: "whole" };
      return null;
    }
    if (d.type === "rect") {
      a = tp2px(d.pts[0]); b = tp2px(d.pts[1]);
      if (!a || !b) return null;
      var x0 = Math.min(a.x, b.x), x1 = Math.max(a.x, b.x);
      var y0 = Math.min(a.y, b.y), y1 = Math.max(a.y, b.y);
      if (pt.x < x0 - tol || pt.x > x1 + tol || pt.y < y0 - tol || pt.y > y1 + tol) return null;
      if (Math.hypot(pt.x - a.x, pt.y - a.y) <= tol + 3) return { mode: "anchor", anchor: 0 };
      if (Math.hypot(pt.x - b.x, pt.y - b.y) <= tol + 3) return { mode: "anchor", anchor: 1 };
      return { mode: "whole" };
    }
    for (k = 0; k < d.pts.length; k++) {
      p = tp2px(d.pts[k]);
      if (p && Math.hypot(pt.x - p.x, pt.y - p.y) <= tol + 3) return { mode: "anchor", anchor: k };
    }
    if (d.type === "fib") {
      a = tp2px(d.pts[0]); b = tp2px(d.pts[1]);
      if (a && b) {
        if (distToSeg(pt, a, b) <= tol) return { mode: "whole" };
        var fx0 = Math.min(a.x, b.x), fx1 = Math.max(a.x, b.x);
        for (var j = 0; j < FIB_LEVELS.length; j++) {
          var pv = d.pts[0].price + (d.pts[1].price - d.pts[0].price) * FIB_LEVELS[j];
          var yy = candleSeries.priceToCoordinate(pv);
          if (yy != null && pt.x >= fx0 - tol && pt.x <= fx1 + tol &&
              Math.abs(pt.y - yy) <= tol) return { mode: "level", level: FIB_LEVELS[j] };
        }
      }
      return null;
    }
    if (d.type === "ret50") {
      a = tp2px(d.pts[0]); b = tp2px(d.pts[1]);
      if (a && b) {
        if (distToSeg(pt, a, b) <= tol) return { mode: "whole" };
        var midP = (d.pts[0].price + d.pts[1].price) / 2;
        var my = candleSeries.priceToCoordinate(midP);
        if (my != null && pt.x >= Math.min(a.x, b.x) - tol &&
            pt.x <= Math.max(a.x, b.x) + tol && Math.abs(pt.y - my) <= tol) return { mode: "level" };
      }
      return null;
    }
    if (d.type === "abcd") {
      var pa = tp2px(d.pts[0]), pb = tp2px(d.pts[1]), pc = tp2px(d.pts[2]);
      if (pa && pb && pc) {
        if (distToSeg(pt, pa, pb) <= tol || distToSeg(pt, pb, pc) <= tol) return { mode: "whole" };
        var pd = tp2px(deriveD(d));
        if (pd && distToSeg(pt, pc, pd) <= tol) return { mode: "whole" };
      }
      return null;
    }
    if (d.type === "fibext") {
      var fea = tp2px(d.pts[0]), feb = tp2px(d.pts[1]);
      var fec = d.pts.length >= 3 ? tp2px(d.pts[2]) : null;
      if (fea && feb && distToSeg(pt, fea, feb) <= tol) return { mode: "whole" };
      if (feb && fec && distToSeg(pt, feb, fec) <= tol) return { mode: "whole" };
      if (fec) {  // 扩展位线：自 C 点向右
        for (var fj = 0; fj < FIBEXT_LEVELS.length; fj++) {
          var flv = FIBEXT_LEVELS[fj];
          var fpe = d.pts[0].price + (d.pts[1].price - d.pts[0].price) * flv;
          var fpy = candleSeries.priceToCoordinate(fpe);
          if (fpy != null && pt.x >= fec.x - tol && Math.abs(pt.y - fpy) <= tol) return { mode: "level", level: flv };
        }
      }
      return null;
    }
    a = tp2px(d.pts[0]); b = tp2px(d.pts[1]);
    if (!a || !b) return null;
    if (d.type === "iseg" && distToSeg(pt, a, b) <= tol) return { mode: "whole" };
    if (d.type === "seg") {  // 无限趋势线：两端各延伸 10 倍
      var ex = b.x - a.x, ey = b.y - a.y;
      if (distToSeg(pt, { x: a.x - ex * 10, y: a.y - ey * 10 },
                    { x: a.x + ex * 10, y: a.y + ey * 10 }) <= tol) return { mode: "whole" };
    }
    if (d.type === "ray") {
      if (distToSeg(pt, a, b) <= tol) return { mode: "whole" };
      var dx = b.x - a.x, dy = b.y - a.y;
      var len = Math.hypot(dx, dy) || 1;
      var tt = ((pt.x - a.x) * dx + (pt.y - a.y) * dy) / (len * len);
      if (tt >= 0 && distToSeg(pt, a, { x: a.x + dx * 10, y: a.y + dy * 10 }) <= tol) return { mode: "whole" };
    }
    return null;
  }

  // ---------- 画布渲染 ----------
  function sizeOverlay() {
    var dpr = window.devicePixelRatio || 1;
    var w = chartEl.clientWidth, h = chartEl.clientHeight;
    if (!w || !h) return;
    var pxw = Math.round(w * dpr), pxh = Math.round(h * dpr);
    if (overlayEl.width !== pxw) overlayEl.width = pxw;
    if (overlayEl.height !== pxh) overlayEl.height = pxh;
    if (overlayEl.style.width !== w + "px") overlayEl.style.width = w + "px";
    if (overlayEl.style.height !== h + "px") overlayEl.style.height = h + "px";
    octx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  function drawLine(a, b, color, width, dash) {
    octx.strokeStyle = color;
    octx.lineWidth = width;
    octx.setLineDash(dash || []);
    octx.beginPath();
    octx.moveTo(a.x, a.y);
    octx.lineTo(b.x, b.y);
    octx.stroke();
    octx.setLineDash([]);
  }
  function drawAnchor(p, color) {
    octx.fillStyle = SURFACE;
    octx.strokeStyle = color;
    octx.lineWidth = 1.5;
    octx.beginPath();
    octx.arc(p.x, p.y, 3.5, 0, Math.PI * 2);
    octx.fill();
    octx.stroke();
  }
  function drawLabel(p, text, color) {
    octx.font = "11px 'Microsoft YaHei', sans-serif";
    octx.lineWidth = 3;
    octx.strokeStyle = SURFACE;
    octx.strokeText(text, p.x + 4, p.y - 4);
    octx.fillStyle = color;
    octx.fillText(text, p.x + 4, p.y - 4);
  }
  // mode: "seg"=两点间线段 / "line"=无限延长线 / "ray"=自 a 穿过 b 单向延伸
  function renderSegLine(a, b, col, pending, mode) {
    var vr = chart.timeScale().getVisibleRange();
    if (!vr || vr.from == null || vr.to == null) return;
    var lo = Math.min(vr.from, vr.to), hi = Math.max(vr.from, vr.to);
    var span = b.time - a.time;
    var t0 = 0, t1 = 1;
    if (!span) {  // 同一根 K 线内（近似竖直线）
      if (a.time >= lo && a.time <= hi) {
        var va = tp2px(a), vb = tp2px(b);
        if (va && vb) drawLine(va, vb, col, 1.5, pending ? [4, 3] : []);
      }
      return;
    }
    if (mode === "line") {
      t0 = (lo - a.time) / span;
      t1 = (hi - a.time) / span;
    } else if (mode === "ray") {
      if (span > 0) { t0 = Math.max(0, (lo - a.time) / span); t1 = Math.max(1, (hi - a.time) / span); }
      else { t1 = Math.max(0, (lo - a.time) / span); t0 = Math.min(1, (hi - a.time) / span); }
    } else {
      t0 = Math.max(0, (lo - a.time) / span);
      t1 = Math.min(1, (hi - a.time) / span);
    }
    if (t1 <= t0) return;
    var p0 = tp2px(interp(a, b, t0)), p1 = tp2px(interp(a, b, t1));
    if (!p0 || !p1) return;
    drawLine(p0, p1, col, 1.5, pending ? [4, 3] : []);
  }
  function roundRectPath(x, y, w, h, r) {
    octx.beginPath();
    octx.moveTo(x + r, y);
    octx.lineTo(x + w - r, y);
    octx.quadraticCurveTo(x + w, y, x + w, y + r);
    octx.lineTo(x + w, y + h - r);
    octx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    octx.lineTo(x + r, y + h);
    octx.quadraticCurveTo(x, y + h, x, y + h - r);
    octx.lineTo(x, y + r);
    octx.quadraticCurveTo(x, y, x + r, y);
    octx.closePath();
  }
  function positionGeometry(d) {
    if (!isPosition(d) || !timeVisible(d.pts[0].time)) return null;
    var p = tp2px(d.pts[0]), tp = tp2px(d.pts[1]), sl = tp2px(d.pts[2]);
    if (!p || !tp || !sl) return null;
    var lr = chart.timeScale().getVisibleLogicalRange();
    var barWidth = lr && lr.to > lr.from
      ? chartEl.clientWidth / (lr.to - lr.from) : 6;
    var boxWidth = Math.max(72, Math.min(210, barWidth * 72));
    var xEnd = Math.min(chartEl.clientWidth - 88, p.x + boxWidth);
    if (xEnd - p.x < 28) {
      xEnd = Math.min(chartEl.clientWidth - 4, p.x + 28);
    }
    return { p: p, tp: tp, sl: sl, xEnd: xEnd };
  }
  function drawPositionBadge(x, y, text, color) {
    octx.font = "bold 10px 'Microsoft YaHei', sans-serif";
    var width = Math.max(54, octx.measureText(text).width + 12);
    var height = 18;
    var bx = x + 6;
    if (bx + width > chartEl.clientWidth - 4) bx = x - width - 6;
    var by = y - height / 2;
    roundRectPath(bx, by, width, height, 4);
    octx.fillStyle = color;
    octx.fill();
    octx.strokeStyle = SURFACE;
    octx.lineWidth = 1.5;
    octx.stroke();
    octx.fillStyle = "#fff";
    octx.textAlign = "center";
    octx.textBaseline = "middle";
    octx.fillText(text, bx + width / 2, by + height / 2 + 0.5);
    octx.textAlign = "start";
    octx.textBaseline = "alphabetic";
  }
  function renderTradePosition(d) {
    var g = positionGeometry(d);
    if (!g) return;
    var buy = d.type === "buy";
    var entryColor = buy ? DOWN : UP;
    var tpColor = DOWN, slColor = UP;
    var x0 = Math.min(g.p.x, g.xEnd), x1 = Math.max(g.p.x, g.xEnd);

    octx.fillStyle = "rgba(26,158,84,0.12)";
    octx.fillRect(x0, Math.min(g.p.y, g.tp.y), x1 - x0,
      Math.abs(g.tp.y - g.p.y));
    octx.fillStyle = "rgba(209,52,56,0.12)";
    octx.fillRect(x0, Math.min(g.p.y, g.sl.y), x1 - x0,
      Math.abs(g.sl.y - g.p.y));

    drawLine({ x: x0, y: g.tp.y }, { x: x1, y: g.tp.y },
      tpColor, 1.2, [5, 4]);
    drawLine({ x: x0, y: g.sl.y }, { x: x1, y: g.sl.y },
      slColor, 1.2, [5, 4]);
    drawLine({ x: x0, y: g.p.y }, { x: x1, y: g.p.y },
      entryColor, 1.1, [2, 3]);
    var topY = Math.min(g.p.y, g.tp.y, g.sl.y);
    var bottomY = Math.max(g.p.y, g.tp.y, g.sl.y);
    drawLine({ x: g.xEnd, y: topY }, { x: g.xEnd, y: bottomY },
      AXIS, 1, []);

    octx.fillStyle = entryColor;
    octx.strokeStyle = SURFACE;
    octx.lineWidth = 1.5;
    octx.beginPath();
    octx.moveTo(g.p.x, g.p.y);
    if (buy) {
      octx.lineTo(g.p.x - 7, g.p.y + 11);
      octx.lineTo(g.p.x + 7, g.p.y + 11);
    } else {
      octx.lineTo(g.p.x + 7, g.p.y - 11);
      octx.lineTo(g.p.x - 7, g.p.y - 11);
    }
    octx.closePath();
    octx.fill();
    octx.stroke();

    drawAnchor({ x: g.xEnd, y: g.tp.y }, tpColor);
    drawAnchor({ x: g.xEnd, y: g.sl.y }, slColor);
    var risk = positionReturnPcts(d);
    if (risk) {
      drawPositionBadge(g.xEnd, g.tp.y,
        "TP " + (risk.tp >= 0 ? "+" : "") + risk.tp.toFixed(2) + "%", tpColor);
      drawPositionBadge(g.xEnd, g.sl.y,
        "SL " + risk.sl.toFixed(2) + "%", slColor);
    }
  }
  function renderDrawing(d, pending) {
    var a = d.pts[0], b = d.pts[1];
    var ca = tp2px(a), cb = b ? tp2px(b) : null;
    var col = d.color;
    if (d.type === "buy" || d.type === "sell") {
      renderTradePosition(d);
      return;
    }
    if (d.type === "hline") {
      var y = candleSeries.priceToCoordinate(a.price);
      if (y == null) return;
      drawLine({ x: 0, y: y }, { x: chartEl.clientWidth, y: y }, col, 1.5, pending ? [4, 3] : []);
      drawLabel({ x: chartEl.clientWidth - 90, y: y }, fmtPrice(a.price), col);
      drawAnchor({ x: 90, y: y }, col);
      return;
    }
    if (d.type === "hseg") {
      var ha = { time: a.time, price: a.price }, hb = { time: b.time, price: a.price };
      renderSegLine(ha, hb, col, pending, "seg");
      var hca = tp2px(ha), hcb = tp2px(hb);
      if (hca && hcb) {
        drawLabel({ x: Math.max(hca.x, hcb.x), y: hca.y }, fmtPrice(a.price), col);
      }
      return;
    }
    if (d.type === "rect") {
      if (!ca || !cb) return;
      octx.fillStyle = col + "1f";
      octx.fillRect(Math.min(ca.x, cb.x), Math.min(ca.y, cb.y),
        Math.abs(cb.x - ca.x), Math.abs(cb.y - ca.y));
      octx.strokeStyle = col;
      octx.lineWidth = 1.5;
      octx.setLineDash(pending ? [4, 3] : []);
      octx.strokeRect(Math.min(ca.x, cb.x), Math.min(ca.y, cb.y),
        Math.abs(cb.x - ca.x), Math.abs(cb.y - ca.y));
      octx.setLineDash([]);
      drawAnchor(ca, col); drawAnchor(cb, col);
      return;
    }
    if (d.type === "fib") {
      if (!ca || !cb) return;
      drawLine(ca, cb, col, 1.2, [3, 4]);
      var x0 = Math.min(ca.x, cb.x), x1 = Math.max(ca.x, cb.x);
      for (var i = 0; i < FIB_LEVELS.length; i++) {
        var L = FIB_LEVELS[i];
        var pv = a.price + (b.price - a.price) * L;
        var yy = candleSeries.priceToCoordinate(pv);
        if (yy == null) continue;
        drawLine({ x: x0, y: yy }, { x: x1, y: yy }, col, 1, [3, 4]);
        drawLabel({ x: x1, y: yy }, (L * 100).toFixed(1) + "%  " + fmtPrice(pv), col);
      }
      drawAnchor(ca, col); drawAnchor(cb, col);
      return;
    }
    if (d.type === "ret50") {
      if (!ca || !cb) return;
      drawLine(ca, cb, col, 1, [3, 4]);
      var midP = (a.price + b.price) / 2;
      var rx0 = Math.min(ca.x, cb.x), rx1 = Math.max(ca.x, cb.x);
      var my = candleSeries.priceToCoordinate(midP);
      if (my != null) {
        drawLine({ x: rx0, y: my }, { x: rx1, y: my }, col, 1.5, []);
        drawLabel({ x: rx1, y: my }, "50%  " + fmtPrice(midP), col);
      }
      drawAnchor(ca, col); drawAnchor(cb, col);
      return;
    }
    if (d.type === "abcd") {
      var prev = null;
      for (var q = 0; q < d.pts.length; q++) {
        var pq = tp2px(d.pts[q]);
        if (!pq) { prev = null; continue; }
        drawAnchor(pq, col);
        drawLabel(pq, ["A", "B", "C"][q] || "", col);
        if (prev) drawLine(prev, pq, col, 1.2, []);
        prev = pq;
      }
      if (d.pts.length >= 3) {
        var D = deriveD(d);
        var pD = tp2px(D), pC = tp2px(d.pts[2]);
        if (pD && pC) {
          drawLine(pC, pD, col, 1.2, [3, 4]);
          drawAnchor(pD, col);
          drawLabel(pD, "D · AB=CD", col);
          var ratio = Math.abs(d.pts[2].price - d.pts[1].price) /
            Math.max(1e-12, Math.abs(d.pts[1].price - d.pts[0].price));
          drawLabel(pC, "BC/AB " + ratio.toFixed(2), col);
        }
      }
      return;
    }
    if (d.type === "fibext") {
      var prevx = null;
      for (var q2 = 0; q2 < d.pts.length; q2++) {
        var pq2 = tp2px(d.pts[q2]);
        if (!pq2) { prevx = null; continue; }
        drawAnchor(pq2, col);
        if (prevx) drawLine(prevx, pq2, col, 1.2, []);
        prevx = pq2;
      }
      if (d.pts.length >= 3) {
        var fA = d.pts[0], fB = d.pts[1], fC = d.pts[2];
        var pCx = tp2px(fC);
        if (pCx) {
          var rightEdge = chartEl.clientWidth - 4;
          for (var fi = 0; fi < FIBEXT_LEVELS.length; fi++) {
            var fL = FIBEXT_LEVELS[fi];
            var fpv = fA.price + (fB.price - fA.price) * fL;
            var fyy = candleSeries.priceToCoordinate(fpv);
            if (fyy == null) continue;
            drawLine({ x: pCx.x, y: fyy }, { x: rightEdge, y: fyy }, col, 1, [3, 4]);
            drawLabel({ x: rightEdge - 150, y: fyy }, fL + "  " + fmtPrice(fpv), col);
          }
        }
      }
      return;
    }
    // 趋势线（无限）/ 倾斜线段 / 射线：两端不画锚点圆圈，保持干净直线
    if (d.type === "seg") renderSegLine(a, b, col, pending, "line");
    else if (d.type === "iseg") renderSegLine(a, b, col, pending, "seg");
    else if (d.type === "ray") renderSegLine(a, b, col, pending, "ray");
  }
  function redrawDrawings() {
    sizeOverlay();
    octx.clearRect(0, 0, chartEl.clientWidth, chartEl.clientHeight);
    if (state.view !== "single") return;
    var list = drawings();
    for (var i = 0; i < list.length; i++) renderDrawing(list[i], false);
    for (var pp = 0; pp < state.paper.positions.length; pp++) {
      renderDrawing(paperPositionDrawing(state.paper.positions[pp]), false);
    }
    if (state.pending) {
      if (state.pending.type === "abcd" || state.pending.type === "fibext") {
        var pv = { type: state.pending.type, pts: state.pending.pts.slice(), color: state.pending.color };
        if (state.ghost && pv.pts.length < 3) pv.pts.push(state.ghost);
        if (pv.pts.length >= 2) renderDrawing(pv, true);
      } else if (state.pending.pts.length >= (state.pending.type === "hline" ? 1 : 2)) {
        renderDrawing(state.pending, true);
      }
    }
  }
  function scheduleRedrawDrawings() {
    if (redrawFrame != null) return;
    redrawFrame = window.requestAnimationFrame(function () {
      redrawFrame = null;
      redrawDrawings();
    });
  }
  chart.timeScale().subscribeVisibleLogicalRangeChange(scheduleRedrawDrawings);
  if (window.ResizeObserver) {
    new ResizeObserver(scheduleRedrawDrawings).observe(chartEl);
  }

  // ---------- 鼠标交互 ----------
  chartEl.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  chartEl.addEventListener("mousedown", function (e) {
    if (state.view !== "single") return;
    var pt = evPoint(e);
    if (e.button === 2) {
      if (state.pending) { state.pending = null; state.ghost = null; redrawDrawings(); return; }
      var h = hitTest(pt, 8);
      if (h) { removeAt(h.idx); return; }
    }
    if (e.button !== 0) return;
    if (state.tool === "cursor") {
      h = hitTest(pt, 8);
      if (h) {
        var d = drawings()[h.idx];
        state.edit = {
          key: dKey(), idx: h.idx, mode: h.mode, anchor: h.anchor,
          level: h.level, startTP: coordToTP(pt),
          orig: JSON.parse(JSON.stringify(d.pts)),
        };
        setPanEnabled(false);  // 编辑期间禁用图表平移
        e.preventDefault();
        e.stopPropagation();
      }
      return;
    }
    var tp = coordToTP(pt);
    if (!tp) return;
    if (state.tool === "buy" || state.tool === "sell") {
      var markerTime = snapBarTime(tp.time);
      var marker = {
        type: state.tool,
        pts: [
          { time: markerTime, price: tp.price },
          { time: markerTime, price: tp.price },
          { time: markerTime, price: tp.price },
        ],
        color: state.tool === "buy" ? DOWN : UP,
      };
      setPositionRisk(marker, readRiskPct(tpPctInput, 4),
        readRiskPct(slPctInput, 2));
      drawings().push(marker);
      redrawDrawings();
      updateButtons();
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    if (state.tool === "abcd" || state.tool === "fibext") {  // 单击取 3 点
      if (!state.pending) state.pending = { type: state.tool, pts: [], color: coinColor() };
      state.pending.pts.push({ time: tp.time, price: tp.price });
      if (state.pending.pts.length >= 3) {
        drawings().push({ type: state.pending.type, pts: state.pending.pts, color: state.pending.color });
        state.pending = null;
        state.ghost = null;
        updateButtons();
      }
      redrawDrawings();
      e.preventDefault();
      e.stopPropagation();
      return;
    }
    state.pending = { type: state.tool, pts: [{ time: tp.time, price: tp.price }], color: coinColor() };
    if (state.tool !== "hline") state.pending.pts.push({ time: tp.time, price: tp.price });
    e.preventDefault();
    e.stopPropagation();
  });
  chartEl.addEventListener("mousemove", function (e) {
    var pt = evPoint(e);
    if (state.pending) {
      var tp = coordToTP(pt);
      if (!tp) return;
      if (state.pending.type === "abcd" || state.pending.type === "fibext") {
        state.ghost = tp;
        redrawDrawings();
        return;
      }
      if (state.pending.type === "hline") state.pending.pts[0] = tp;
      else state.pending.pts[1] = tp;
      redrawDrawings();
      return;
    }
    if (state.edit) {
      tp = coordToTP(pt);
      if (!tp) return;
      var list = drawings();
      var d = list[state.edit.idx];
      if (!d) { state.edit = null; return; }
      var dT = tp.time - state.edit.startTP.time;
      var dP = tp.price - state.edit.startTP.price;
      if (state.edit.mode === "tp") {
        d.pts[1].price = Math.max(1e-9, state.edit.orig[1].price + dP);
      } else if (state.edit.mode === "sl") {
        d.pts[2].price = Math.max(1e-9, state.edit.orig[2].price + dP);
      } else if (state.edit.mode === "anchor") {
        d.pts[state.edit.anchor] = { time: tp.time, price: tp.price };
      } else if (state.edit.mode === "level") {
        d.pts[0].price = Math.max(1e-9, state.edit.orig[0].price + dP);
        d.pts[1].price = Math.max(1e-9, state.edit.orig[1].price + dP);
      } else if (d.type === "buy" || d.type === "sell") {
        var positionTime = snapBarTime(state.edit.orig[0].time + dT);
        for (var pk = 0; pk < d.pts.length; pk++) {
          d.pts[pk] = {
            time: positionTime,
            price: Math.max(1e-9, state.edit.orig[pk].price + dP),
          };
        }
      } else {
        for (var k = 0; k < d.pts.length; k++) {
          d.pts[k] = {
            time: state.edit.orig[k].time + dT,
            price: Math.max(1e-9, state.edit.orig[k].price + dP),
          };
        }
      }
      redrawDrawings();
    }
  });
  window.addEventListener("mouseup", function () {
    if (state.pending && state.pending.type !== "abcd" && state.pending.type !== "fibext") {
      var p = state.pending;
      var moved = p.type === "hline"
        ? p.pts.length === 1
        : p.pts.length === 2 && (p.pts[1].time !== p.pts[0].time || p.pts[1].price !== p.pts[0].price);
      if (moved) drawings().push({ type: p.type, pts: p.pts, color: p.color });
      state.pending = null;
      redrawDrawings();
      updateButtons();
    }
    if (state.edit) {
      state.edit = null;
      setPanEnabled(state.tool === "cursor");
      updateButtons();
      syncRiskInputsFromSelection();
    }
  });
  chartEl.addEventListener("mouseleave", function () {
    if (state.pending && state.pending.type !== "abcd" && state.pending.type !== "fibext") { state.pending = null; redrawDrawings(); }
    state.ghost = null;
    if (state.edit) {
      state.edit = null;
      setPanEnabled(state.tool === "cursor");
      updateButtons();
      syncRiskInputsFromSelection();
    }
  });
  window.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && (state.pending || state.edit)) {
      state.pending = null;
      state.edit = null;
      state.ghost = null;
      redrawDrawings();
    }
    var tag = e.target && e.target.tagName;
    if (state.replay.active && tag !== "INPUT" && tag !== "SELECT" && tag !== "BUTTON") {
      if (e.code === "Space") {
        e.preventDefault();
        toggleReplayPlayback();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        stepReplay(1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepReplay(-1);
      }
    }
  });

  // ---------- UI 构建 ----------
  function buildUI() {
    buildDrawingManager();
    var ivs = Object.keys(META.intervals);
    state.iv = ivs.length ? ivs[0] : null;
    ivs.forEach(function (iv) {
      var b = document.createElement("button");
      b.textContent = iv;
      b.onclick = function () { switchIv(iv); };
      ivBar.appendChild(b);
    });
    var coins = META.intervals[state.iv].coins;
    state.sym = coins[0].s;
    coins.forEach(function (c) {
      var o = document.createElement("option");
      o.value = c.s;
      o.textContent = c.r + ". " + c.n + "  ×" + c.mult.toFixed(2) + "  $" + (c.v / 1e9).toFixed(2) + "B";
      symSel.appendChild(o);
    });
    symSel.onchange = function () { switchSym(symSel.value); };
    if (coins.length === 1) {
      symSel.style.display = "none";
      if (symSel.previousElementSibling) symSel.previousElementSibling.style.display = "none";
      viewBar.style.display = "none";
    } else {
      [["single", "单币K线"], ["compare", "全币对比"]].forEach(function (p) {
        var b = document.createElement("button");
        b.textContent = p[1];
        b.onclick = function () { setView(p[0]); };
        viewBar.appendChild(b);
      });
    }
    RANGES.forEach(function (r) {
      var b = document.createElement("button");
      b.textContent = r.label;
      b.onclick = function () { applyRange(r); };
      rangeBar.appendChild(b);
    });
    TOOLS.forEach(function (t) {
      var b = document.createElement("button");
      b.textContent = t.label;
      b.onclick = function () { setTool(t.id); };
      toolBar.appendChild(b);
    });
    btnUndo.onclick = function () {
      var list = drawings();
      if (list.length) { list.pop(); redrawDrawings(); }
      updateButtons();
    };
    btnClear.onclick = function () {
      drawings().length = 0;
      redrawDrawings();
      updateButtons();
    };
    if (btnVolume) {
      btnVolume.onclick = function () {
        state.showVolume = !state.showVolume;
        applyVolumeVisibility();
        showLastLegend();
        updateButtons();
      };
    }
    if (tpPctInput) tpPctInput.onchange = applyRiskSettingsToSelected;
    if (slPctInput) slPctInput.onchange = applyRiskSettingsToSelected;
    buildReplayUI();
    buildPaperUI();
    updateButtons();
  }
  function switchIv(iv) {
    if (iv === state.iv) return;
    if (state.replay.active) exitReplay(false);
    state.iv = iv;
    cancelTransient();
    symSel.innerHTML = "";
    var coins = META.intervals[iv].coins;
    coins.forEach(function (c) {
      var o = document.createElement("option");
      o.value = c.s;
      o.textContent = c.r + ". " + c.n + "  ×" + c.mult.toFixed(2) + "  $" + (c.v / 1e9).toFixed(2) + "B";
      symSel.appendChild(o);
    });
    state.sym = coins[0].s;
    setTool("cursor");
    if (state.view === "single") loadSingle(); else loadCompare();
    updateButtons();
  }
  function switchSym(sym) {
    if (sym === state.sym && state.view === "single") return;
    if (state.replay.active) exitReplay(false);
    state.sym = sym;
    cancelTransient();
    setTool("cursor");
    state.view = "single";
    loadSingle();
    updateButtons();
  }
  function applyRange(r) {
    if (!data || state.view !== "single") return;
    var n = state.replay.active ? state.replay.cursor + 1 : data.t.length;
    if (!r.bars || r.bars * META.intervals[state.iv].perDay >= n) {
      chart.timeScale().fitContent();
      return;
    }
    var bars = Math.round(r.bars * META.intervals[state.iv].perDay);
    chart.timeScale().setVisibleLogicalRange({ from: n - bars - 2, to: n + 3 });
  }
  function updateButtons() {
    Array.prototype.forEach.call(ivBar.children, function (b) {
      b.classList.toggle("active", b.textContent === state.iv);
    });
    Array.prototype.forEach.call(viewBar.children, function (b) {
      b.classList.toggle("active",
        (b.textContent === "单币K线" && state.view === "single") ||
        (b.textContent === "全币对比" && state.view === "compare"));
    });
    var drawingOK = state.view === "single";
    Array.prototype.forEach.call(toolBar.children, function (b) {
      var isCur = b.textContent === "光标";
      b.classList.toggle("active", drawingOK && state.tool !== "cursor"
        ? b.textContent === TOOLS.filter(function (t) { return t.id === state.tool; })[0].label
        : isCur && (!drawingOK || state.tool === "cursor"));
      b.disabled = !drawingOK;
    });
    btnUndo.disabled = !drawingOK || !drawings().length;
    btnClear.disabled = !drawingOK || !drawings().length;
    refreshDrawingOptions();
    if (btnDelete) {
      btnDelete.disabled = !drawingOK || !drawings().length ||
        drawSel.value === "";
    }
    updateReplayUI();
    if (btnReplay) btnReplay.disabled = !drawingOK;
    if (btnVolume) {
      btnVolume.disabled = !drawingOK;
      btnVolume.classList.toggle("active", state.showVolume);
      btnVolume.setAttribute("aria-pressed", state.showVolume ? "true" : "false");
    }
  }

  buildUI();
  setTool("cursor");
  loadSingle();
})();
