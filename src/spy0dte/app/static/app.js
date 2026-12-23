// The dashboard: reads the local API every few seconds and draws the views.
// Everything that came from data (headlines, names, the log) is inserted as text, never
// as HTML.

const REFRESH_MS = 15000;
const NY = "America/New_York";
const main = document.getElementById("main");
const state = {
  view: "today", dayTab: "today", day: null, minutes: 1, shown: null, status: null,
  strategies: null, trading: [], checked: new Set(), sort: { key: "pnl", asc: false },
  style: "", family: "", filter: "", chipsOpen: false, strategy: null, labFor: null, failures: 0,
  studies: loadSetting("studies", { price: [], lower: "" }), studyData: null,
  showLevels: loadSetting("levels", true), plan: null, knownTrades: null,
  gradeFilter: "", skipping: new Set(),
};

// Remembered choices (which studies are on); the page works the same without them.
function loadSetting(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(`spybot.${key}`)) ?? fallback;
  } catch {
    return fallback;
  }
}

function saveSetting(key, value) {
  try {
    localStorage.setItem(`spybot.${key}`, JSON.stringify(value));
  } catch { /* private window or storage off: just don't remember */ }
}

// --- small helpers ---

const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children) if (child != null && child !== false) node.append(child);
  return node;
}

// Icons are our own constant shapes, never data.
const ICONS = {
  check: '<path d="M20 6 9 17l-5-5"/>',
  pause: '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
  alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4M12 17h.01"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  up: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
  down: '<path d="m22 17-8.5-8.5-5 5L2 7"/><path d="M16 17h6v-6"/>',
  chevron: '<path d="m9 18 6-6-6-6"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  dash: '<path d="M6 12h12"/>',
  calendar: '<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7.5h.01"/>',
};

function icon(name, cls = "icon") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = ICONS[name];
  return svg;
}

function money(x) {
  const sign = x > 0 ? "+" : x < 0 ? "−" : "";
  // U+2060 (word joiner): the browser would otherwise break a line between "−" and "$"
  return `${sign}\u2060$${Math.abs(x).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

const dollars = (x) => `$${x.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const tone = (x) => (x > 0 ? "gain" : x < 0 ? "loss" : "");
const pct = (x, digits = 2) => (x == null ? "–" : `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(digits)}%`);
const plural = (n, one, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

function time(iso) {
  return new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: NY });
}

function dayLabel(iso) {
  return new Date(iso).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: NY });
}

// "2026-09-29" -> "Tuesday, September 29"
function longDay(isoDate, options = { weekday: "long", month: "long", day: "numeric" }) {
  return new Date(`${isoDate}T12:00:00Z`).toLocaleDateString("en-US", { ...options, timeZone: "UTC" });
}

function todayNY() {
  return new Date().toLocaleDateString("en-CA", { timeZone: NY });
}

// The trading day before today: the server's, which knows the market's holidays; until
// the status is in, the weekday before.
function yesterdayNY() {
  if (state.status && state.status.previous_session) return state.status.previous_session;
  const d = new Date(`${todayNY()}T12:00:00Z`);
  do d.setUTCDate(d.getUTCDate() - 1); while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
  return d.toISOString().slice(0, 10);
}

function held(minutes) {
  if (minutes < 10) return `${Number(minutes.toFixed(1))} min`;
  if (minutes < 60) return `${Math.round(minutes)} min`;
  const h = Math.floor(minutes / 60), m = Math.round(minutes % 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}

function ago(iso) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

function span(minutes) {
  const m = Math.max(0, Math.ceil(minutes));
  const h = Math.floor(m / 60);
  return h ? `${h}h ${m % 60}m` : `${m}m`;
}

// New York's weekday (0 = Sunday) and minutes since midnight, now.
function nyNow() {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", {
    timeZone: NY, hourCycle: "h23", weekday: "short", hour: "numeric", minute: "numeric", second: "numeric",
  }).formatToParts(new Date()).map((p) => [p.type, p.value]));
  return {
    dow: ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(parts.weekday),
    minutes: Number(parts.hour) * 60 + Number(parts.minute) + Number(parts.second) / 60,
  };
}

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function alpha(hex, a) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a})`;
}

// Times from the API ("2026-09-29T10:12:03-04:00") as the charts' clock: New York wall
// time, counted as if it were UTC (the server shifts candle times the same way).
function chartTime(iso) {
  return Date.parse(`${iso.slice(0, 19)}Z`) / 1000;
}

function clock12(t) {
  return new Date(t * 1000).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" });
}

async function api(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

// Changes carry this header, which only the app's own page can send.
async function post(path, body = {}) {
  const response = await fetch(path, {
    method: "POST", headers: { "Content-Type": "application/json", "X-SPY-Bot": "1" }, body: JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = await response.text();
    try { detail = JSON.parse(detail).detail || detail; } catch { /* plain text */ }
    throw new Error(detail);
  }
  return response.json();
}

function fill(node, children) {
  node.replaceChildren(...children.filter((c) => c != null && c !== false));
}

// Set a number's text and its gain/loss color.
function setText(id, text, toneClass) {
  const node = $(id);
  node.textContent = text;
  node.classList.remove("gain", "loss");
  if (toneClass) node.classList.add(toneClass);
}

// --- toasts and the dialog ---

function toast(message, kind = "ok") {
  const note = el("div", { class: `toast ${kind}` }, icon(kind === "error" ? "alert" : "check"), el("span", { text: message }));
  $("toasts").append(note);
  setTimeout(() => {
    note.classList.add("leaving");
    setTimeout(() => note.remove(), 300);
  }, kind === "error" ? 6000 : 3200);
}

function ask({ title, body, ok = "OK", danger = false }) {
  const modal = $("modal");
  $("modal-title").textContent = title;
  $("modal-body").textContent = body;
  const okButton = $("modal-ok");
  okButton.textContent = ok;
  okButton.classList.toggle("danger", danger);
  modal.classList.remove("hidden");
  okButton.focus();
  return new Promise((resolve) => {
    const done = (answer) => {
      modal.classList.add("hidden");
      okButton.onclick = $("modal-cancel").onclick = modal.onclick = null;
      document.removeEventListener("keydown", onKey, true);
      resolve(answer);
    };
    const onKey = (event) => {
      if (event.key === "Escape") { event.preventDefault(); done(false); }
    };
    okButton.onclick = () => done(true);
    $("modal-cancel").onclick = () => done(false);
    modal.onclick = (event) => { if (event.target === modal) done(false); };
    document.addEventListener("keydown", onKey, true);
  });
}

// --- navigation ---

function show(view, strategy = null) {
  if (view === "yesterday") { openDay("yesterday"); return; }
  if (view === "strategy" && !strategy) view = "strategies";
  const changed = state.view !== view || state.strategy !== strategy;
  if (changed && state.calc) closeCalcCalendar();  // (the Calculator's, left open)
  state.view = view;
  state.strategy = strategy;
  const nav = view === "today" ? state.dayTab : view === "strategy" || view === "builder" ? "strategies" : view === "report" ? "performance" : view;
  document.body.classList.toggle("on-report", view === "report");  // (what a print shows)
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === nav));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  const hash = view === "builder" ? "#builder" : strategy ? `#strategy/${encodeURIComponent(strategy)}` : `#${nav}`;
  if (location.hash !== hash) history.replaceState(null, "", `${location.search}${hash}`);
  if (changed) main.scrollTop = 0;
  main.classList.toggle("scrolled", main.scrollTop > 2);
  if (view === "strategy") {
    openStrategy(strategy);
    refreshStatus().catch(() => {});
  } else if (view === "builder") {
    refreshStatus().catch(() => {});
  } else refresh();
  requestAnimationFrame(() => { reportDragRegions(); measureHead(); });
}

// The page header's height, for the tables' column names to stick just below it.
function measureHead() {
  const head = document.querySelector(".view.active .view-head");
  if (head) main.style.setProperty("--head-h", `${head.offsetHeight}px`);
}
// A subtitle cut short in a narrow window says the rest when pointed at
document.addEventListener("mouseover", (event) => {
  const sub = event.target instanceof Element ? event.target.closest(".subtitle") : null;
  if (!sub) return;
  if (sub.scrollWidth > sub.clientWidth + 1) sub.title = sub.textContent;
  else sub.removeAttribute("title");
});
// It changes without the window's size changing: a header's tools go under a long title
if (window.ResizeObserver) {
  const heads = new ResizeObserver(() => requestAnimationFrame(() => { reportDragRegions(); measureHead(); }));
  document.querySelectorAll(".view-head").forEach((head) => heads.observe(head));
}

document.querySelectorAll(".nav-item").forEach((button) => {
  button.addEventListener("click", () => (button.dataset.view === "today" ? openDay("today") : show(button.dataset.view)));
});

// Today and Yesterday are one page showing a day: each tab opens its own day there (the
// arrows still step to any other).
async function openDay(tab) {
  if (tab === "yesterday" && !state.status) await refreshStatus().catch(() => {});  // (its holidays)
  state.dayTab = tab;
  dayInput.value = tab === "yesterday" ? yesterdayNY() : todayNY();
  show("today");
}

// The tab that names the day shown is lit; on any other past day, the one it was reached from.
function markDayTab(day) {
  if (day === todayNY()) state.dayTab = "today";
  else if (day === yesterdayNY()) state.dayTab = "yesterday";
  if (state.view !== "today") return;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === state.dayTab));
  if (location.hash !== `#${state.dayTab}`) history.replaceState(null, "", `${location.search}#${state.dayTab}`);
}

main.addEventListener("scroll", () => main.classList.toggle("scrolled", main.scrollTop > 2), { passive: true });

// --- the sidebar: market, bot, clock ---

const OPEN = 9 * 60 + 30, CLOSE = 16 * 60, PRE = 4 * 60, POST = 20 * 60;

function market() {
  const { dow, minutes: t } = nyNow();
  // The clock knows weekends; the bot's status knows the market's holidays too
  const s = state.status || {};
  const weekday = dow >= 1 && dow <= 5 && !s.holiday;
  const nextOpen = () => {
    if (weekday && t < OPEN) return `Opens in ${span(OPEN - t)}`;
    if (!s.next_session) return `Opens ${dow === 5 || dow === 6 ? "Monday" : "tomorrow"} at 9:30 AM`;
    const days = Math.round((Date.parse(`${s.next_session}T12:00:00Z`) - Date.parse(`${todayNY()}T12:00:00Z`)) / 86400000);
    const when = days === 1 ? "tomorrow" : longDay(s.next_session, days < 7 ? { weekday: "long" } : { weekday: "long", month: "short", day: "numeric" });
    return `${s.holiday ? `${s.holiday}: opens` : "Opens"} ${when} at 9:30 AM`;
  };
  if (weekday && t >= OPEN && t < CLOSE) {
    return { label: "Market open", level: "good", detail: `Closes in ${span(CLOSE - t)}`, progress: (t - OPEN) / (CLOSE - OPEN) };
  }
  if (weekday && t >= PRE && t < OPEN) return { label: "Pre-market", level: "hollow", detail: nextOpen() };
  if (weekday && t >= CLOSE && t < POST) return { label: "After hours", level: "hollow", detail: nextOpen() };
  return { label: "Market closed", level: "", detail: nextOpen() };
}

function botState(s) {
  const { dow, minutes: t } = nyNow();
  if (!s.installed) return ["Service not installed", "critical"];
  const quiet = s.prices_at ? (Date.now() - Date.parse(s.prices_at)) / 60000 : null;
  if (s.running && s.market_hours && quiet != null && quiet > 1) return [`No prices for ${span(quiet)}: reconnecting`, "warning"];
  if (s.running) return ["Bot running", "good"];
  if (s.stopped_today) return ["Stopped for today", "warning"];
  if (s.holiday) return [`Bot off for ${s.holiday}`, "hollow"];
  if (s.market_hours && !s.closed_today) return ["Bot not running", "critical"];
  if (dow === 0 || dow === 6) return ["Bot off for the weekend", "hollow"];
  if (t < 9 * 60 + 20) return ["Bot starts at 9:20 AM", "hollow"];
  return ["Bot done for today", "hollow"];
}

function tick() {
  const m = market();
  $("market-state").textContent = m.label;
  $("market-dot").className = `dot ${m.level}`;
  $("market-detail").textContent = m.detail;
  $("session-bar").classList.toggle("hidden", m.progress == null);
  if (m.progress != null) $("session-fill").style.width = `${(m.progress * 100).toFixed(1)}%`;
  $("clock").textContent = `${new Date().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", second: "2-digit", timeZone: NY })} New York`;
  if (state.plan && !$("plan").classList.contains("hidden")) $("plan-sub").textContent = planSub(state.plan);
  document.querySelectorAll("[data-since]").forEach((node) => {
    node.textContent = held((Date.now() - Date.parse(node.dataset.since)) / 60000);
  });
}

async function refreshStatus(coverage = false) {
  const s = await api(`/api/status${coverage ? "" : "?coverage=false"}`);
  state.status = s;
  const [text, level] = botState(s);
  $("bot-state").textContent = text;
  $("bot-dot").className = `dot ${level}`;
  return s;
}

// --- charts ---

const charts = [];

function chartTheme() {
  const line = { color: css("--border-strong"), width: 1, style: 2, labelBackgroundColor: css("--text-secondary") };
  return {
    layout: {
      background: { type: "solid", color: css("--surface") }, textColor: css("--text-muted"), fontSize: 11,
      fontFamily: "-apple-system, BlinkMacSystemFont, sans-serif", attributionLogo: false,  // credited on the Data page
    },
    grid: { vertLines: { visible: false }, horzLines: { color: css("--grid") } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderVisible: false },
    crosshair: { vertLine: line, horzLine: line },
  };
}

function makeChart(box, options = {}) {
  const c = LightweightCharts.createChart(box, { autoSize: true });
  c.applyOptions(chartTheme());
  c.applyOptions(options);
  charts.push(c);
  return c;
}

// Time-axis labels for one day: 12-hour clock.
function tickLabel(t, type) {
  const d = new Date(t * 1000);
  if (type >= 3) return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "UTC" }).replace(/ [AP]M$/, "");
  return d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

// --- Today ---

const dayInput = $("day");
dayInput.value = todayNY();
dayInput.max = todayNY();
dayInput.addEventListener("change", () => {
  if (!dayInput.value || dayInput.value > todayNY()) dayInput.value = todayNY();
  refreshToday();
});
$("day-prev").addEventListener("click", () => stepDay(-1));
$("day-next").addEventListener("click", () => stepDay(1));
$("day-today").addEventListener("click", () => { dayInput.value = todayNY(); refreshToday(); });

// Move the Today view a trading day (skipping weekends) back or forward.
function stepDay(delta) {
  if (state.view !== "today") show("today");
  const d = new Date(`${dayInput.value || todayNY()}T12:00:00Z`);
  do d.setUTCDate(d.getUTCDate() + delta); while (d.getUTCDay() === 0 || d.getUTCDay() === 6);
  const next = d.toISOString().slice(0, 10);
  if (next > todayNY()) return;
  dayInput.value = next;
  refreshToday();
}

document.querySelectorAll("#interval button").forEach((button) => {
  button.addEventListener("click", () => {
    state.minutes = Number(button.dataset.minutes);
    document.querySelectorAll("#interval button").forEach((b) => b.classList.toggle("active", b === button));
    if (state.bars) renderChart(state.bars, true);
    refreshStudies().catch(console.error);
  });
});

let chart, candleSeries, volumeSeries, vwapSeries;

function ensureChart() {
  if (chart) return;
  chart = makeChart($("chart"), {
    rightPriceScale: { scaleMargins: { top: 0.1, bottom: 0.24 }, minimumWidth: PRICE_SCALE_WIDTH },
    timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 4, tickMarkFormatter: tickLabel },
    localization: { timeFormatter: clock12, priceFormatter: (p) => p.toFixed(2) },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  });
  volumeSeries = chart.addHistogramSeries({
    priceScaleId: "volume", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false,
  });
  chart.priceScale("volume").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 }, visible: false });
  candleSeries = chart.addCandlestickSeries({ borderVisible: false, priceLineStyle: 1, priceLineWidth: 1 });
  vwapSeries = chart.addLineSeries({
    lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: "VWAP", crosshairMarkerVisible: false,
  });
  chart.subscribeCrosshairMove((param) => {
    showOhlc(param.time ?? null);
    followCrosshair(lowerChart, lowerSeries, param.time);
  });
  chart.timeScale().subscribeVisibleLogicalRangeChange((range) => followRange(lowerChart, range));
}

const MARKERS_EACH_UP_TO = 3;  // strategies whose every fill gets its own chart marker

// Candles of `minutes` each, built from the 1-minute ones.
function aggregate(bars, minutes) {
  const size = minutes * 60;
  const key = (t) => t - (t % size);
  const volumes = new Map((bars.volume || []).map((v) => [v.time, v.value]));
  const candles = [], volume = [];
  for (const c of bars.candles) {
    const k = key(c.time), last = candles[candles.length - 1], v = volumes.get(c.time) || 0;
    if (last && last.time === k) {
      last.high = Math.max(last.high, c.high);
      last.low = Math.min(last.low, c.low);
      last.close = c.close;
      volume[volume.length - 1].value += v;
    } else {
      candles.push({ time: k, open: c.open, high: c.high, low: c.low, close: c.close });
      volume.push({ time: k, value: v });
    }
  }
  const vwap = new Map();
  for (const p of bars.vwap) vwap.set(key(p.time), p.value);  // each candle's last VWAP
  let markers = bars.markers
    .filter((m) => !state.tradeFilter || m.strategy === state.tradeFilter)
    .map((m) => ({ ...m, time: key(m.time), texts: [m.text] }));
  // With many strategies, one marker per candle and side, with how many fills it stands for
  if (new Set(markers.map((m) => m.strategy)).size > MARKERS_EACH_UP_TO) {
    const groups = new Map();
    for (const m of markers) {
      const k = `${m.time}|${m.buy}`;
      if (groups.has(k)) groups.get(k).texts.push(m.text);
      else groups.set(k, { ...m, texts: [m.text] });
    }
    markers = [...groups.values()];
  }
  return {
    candles, volume, vwap, markers,
    byTime: new Map(candles.map((c) => [c.time, c])), volByTime: new Map(volume.map((v) => [v.time, v.value])),
  };
}

function renderChart(bars, fit) {
  ensureChart();
  const shown = aggregate(bars, state.minutes);
  state.shown = shown;
  const empty = shown.candles.length === 0;
  $("chart-empty").classList.toggle("hidden", !empty);
  $("ohlc").classList.toggle("hidden", empty);
  const up = css("--up"), down = css("--down");
  candleSeries.applyOptions({ upColor: up, downColor: down, wickUpColor: up, wickDownColor: down });
  vwapSeries.applyOptions({ color: css("--reference") });
  candleSeries.setData(shown.candles);
  volumeSeries.setData(shown.volume.map((v, i) => {
    const c = shown.candles[i];
    return { time: v.time, value: v.value, color: alpha(c.close >= c.open ? up : down, 0.28) };
  }));
  vwapSeries.setData([...shown.vwap].map(([t, value]) => ({ time: t, value })));
  const ink = css("--text-primary");
  candleSeries.setMarkers(shown.markers.map((m) => ({
    time: m.time, position: m.buy ? "belowBar" : "aboveBar", color: ink, shape: m.buy ? "arrowUp" : "arrowDown", size: 0.9,
    text: m.texts.length > 1 ? String(m.texts.length) : undefined,
  })));
  if (fit) chart.timeScale().fitContent();

  // The price above the chart, against the last close (else the day's open)
  const live = (dayInput.value || todayNY()) === todayNY();
  $("session-badge").classList.toggle("hidden", bars.session !== "premarket" || empty);
  if (empty) {
    $("spy-last").textContent = "";
    $("spy-change").textContent = "";
    const waiting = live && market().label === "Pre-market";
    $("chart-empty-title").textContent = waiting ? "Waiting for the pre-market" : "No candles for this day";
    $("chart-empty-note").textContent = waiting
      ? "Pre-market prices arrive with the snapshot from 7 AM, and live from 9:20 AM."
      : "The bot records SPY from 9:20 AM on trading days.";
  } else {
    const first = shown.candles[0].open, last = shown.candles[shown.candles.length - 1].close;
    const base = bars.prev_close || first;
    const change = last - base;
    const since = bars.prev_close ? (live ? "today" : "on the day") : live ? "since the open" : "from the open";
    $("spy-last").textContent = last.toFixed(2);
    setText("spy-change", `${change >= 0 ? "+" : "−"}${Math.abs(change).toFixed(2)} (${pct((change / base) * 100)}) ${since}`, tone(change));
  }
  showOhlc(null);
  drawLevels();
}

// The prices in the chart's corner: the candle under the pointer, else the latest.
function showOhlc(t) {
  const box = $("ohlc");
  const shown = state.shown;
  if (!shown || !shown.candles.length) return box.replaceChildren();
  const bar = (t != null && shown.byTime.get(t)) || shown.candles[shown.candles.length - 1];
  const vwap = shown.vwap.get(bar.time), vol = shown.volByTime.get(bar.time);
  const field = (label, value) => el("span", {}, el("b", { text: label }), value);
  const change = bar.close - bar.open;
  const all = shown.markers.filter((m) => m.time === bar.time).flatMap((m) => m.texts);
  const fills = all.length > 4 ? [...all.slice(0, 3), `and ${all.length - 3} more fills`] : all;
  fill(box, [
    el("span", { text: clock12(bar.time) }),
    field("O", bar.open.toFixed(2)), field("H", bar.high.toFixed(2)), field("L", bar.low.toFixed(2)),
    field("C", bar.close.toFixed(2)),
    el("span", { class: tone(change), text: pct((change / bar.open) * 100) }),
    vwap ? field("VWAP", vwap.toFixed(2)) : null,
    vol ? field("Vol", compact.format(vol)) : null,
    ...studyValues("price", bar.time).map(([label, value]) => el("span", { class: "study" }, el("b", { text: label }), value)),
    fills.length ? el("span", { class: "fills", text: fills.join(" · ") }) : null,
  ]);
}

function drawSpark(svg, values) {
  svg.replaceChildren();
  if (values.length < 3) return;
  const W = 160, H = 48, pad = 4;
  const lo = Math.min(0, ...values), hi = Math.max(0, ...values), range = hi - lo || 1;
  const x = (i) => ((i / (values.length - 1)) * W).toFixed(1);
  const y = (v) => (pad + (1 - (v - lo) / range) * (H - 2 * pad)).toFixed(1);
  const ns = "http://www.w3.org/2000/svg";
  const zero = document.createElementNS(ns, "line");
  zero.setAttribute("class", "zero");
  zero.setAttribute("x1", 0); zero.setAttribute("x2", W);
  zero.setAttribute("y1", y(0)); zero.setAttribute("y2", y(0));
  const path = document.createElementNS(ns, "path");
  path.setAttribute("class", "line");
  path.setAttribute("d", values.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(""));
  path.setAttribute("stroke", values[values.length - 1] >= 0 ? css("--up") : css("--down"));
  svg.append(zero, path);
}

// Related markets and SPY's order flow that day (markets.py); hidden without any.
function drawMarkets(m) {
  const card = $("markets-card");
  card.classList.toggle("hidden", !m || !m.markets.length);
  if (!m || !m.markets.length) return;
  const tiles = m.markets.map((x) => {
    const spark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    spark.setAttribute("class", "spark");
    spark.setAttribute("viewBox", "0 0 160 48");
    spark.setAttribute("preserveAspectRatio", "none");
    spark.setAttribute("aria-hidden", "true");
    const open = x.last / (1 + x.change / 100);
    drawSpark(spark, x.spark.map((c) => (c / open - 1) * 100));
    return el("div", { class: "market", title: `${x.symbol}: ${x.name}, ${pct(x.change)} today` },
      el("div", { class: "top" }, el("b", { text: x.symbol }), el("span", { class: `value ${tone(x.change)}`, text: pct(x.change) })),
      el("div", { class: "name", text: x.name }),
      spark);
  });
  const f = m.flow;
  const split = el("div", { class: "split" }, el("i", { class: "win" }), el("i", { class: "loss" }));
  if (f.share_30 != null) {
    split.children[0].style.flex = f.share_30;
    split.children[1].style.flex = 1 - f.share_30;
  }
  tiles.push(el("div", { class: "market", title: "SPY's volume in the last half hour: bought at the ask (blue) against sold at the bid (red)" },
    el("div", { class: "top" }, el("b", { text: "Order flow" }), el("span", { class: "value", text: f.share_30 == null ? "–" : `${Math.round(f.share_30 * 100)}%` })),
    el("div", { class: "name", text: "of SPY's last 30 min bought at the ask" }),
    f.share_30 == null ? null : split));
  fill($("markets-row"), tiles);
  fill($("markets-reading"), m.reading.map((r) => el("li", { text: r })));
}

// SPY on every timeframe (timeframes.py): each one's trend, what its last finished bar did,
// and how often the next bar closed higher after the same before. A description, not a forecast.
const TF_FLAGS = {
  inside: ["Inside bar", "inside-bar"], outside: ["Outside bar", "outside-bar"], nr7: ["NR7", "nr7"],
  up_streak: [null, "bar-streak"], down_streak: [null, "bar-streak"],
  high_20: ["20-bar high", "bar-extreme"], low_20: ["20-bar low", "bar-extreme"],
  rsi_high: ["RSI 70 or over", "rsi"], rsi_low: ["RSI 30 or under", "rsi"],
};
const TF_FEW = 30;  // fewer times before than this: too few to say
const upShare = (r) => (r && r.n >= TF_FEW ? `${Math.round(r.up * 100)}%` : null);

function tfAsOf(r) {
  if (r.frame === "day") return longDay(r.as_of, { weekday: "short", month: "short", day: "numeric" });
  if (r.frame === "week") return `week to ${longDay(r.as_of, { month: "short", day: "numeric" })}`;
  if (r.frame === "month") return longDay(r.as_of, { month: "long", year: "numeric" });
  if (r.frame === "year") return r.as_of.slice(0, 4);
  return r.as_of;
}

// The day-before patterns that passed their check (timeframe_study.py): how big the session
// after such a day ran. A size, never a direction, and kept forward until November 2027.
const TF_NAMES = { nr7: "an NR7 day", up_streak: "a run of higher closes", down_streak: "a run of lower closes",
  high_20: "a 20-day high", low_20: "a 20-day low", trend_up: "an up trend" };
function tfNextSession(found) {
  if (!found || !found.length) return null;
  const ways = ["bigger", "smaller"].map((way) => {
    const these = found.filter((f) => f.way === way).map((f) => TF_NAMES[f.pattern] || f.pattern);
    return these.length ? `${way} after ${these.join(" or ")}` : null;
  }).filter(Boolean);
  const detail = found.map((f) => `${TF_NAMES[f.pattern] || f.pattern}: ${f.checked > 0 ? "+" : "−"}${Math.abs(f.checked).toFixed(2)} on 2021–2026`).join("; ");
  return el("div", { class: "tf-next small", title: `How much bigger or smaller the session's range ran against the usual, logged (${detail}). Being kept on days to come until November 2027.` },
    el("span", { "data-term": "session-size", text: "Next session" }),
    `: sessions ran ${ways.join(", and ")}, and that held up on years it wasn't found on.`);
}

function drawTimeframes(t) {
  const rows = t ? t.rows : [];
  $("timeframes-card").classList.toggle("hidden", !rows.length);
  if (!rows.length) return;
  $("timeframes-sub").textContent = t.live
    ? `Each timeframe's last finished bar, as of ${time(t.as_of)}`
    : `Each timeframe's last finished bar, at ${longDay(t.day)}'s close`;
  fill($("timeframes-rows"), rows.map((r) => {
    const trendShare = upShare(r.trend_rate);
    const flags = r.flags.map((f) => {
      const [label, term] = TF_FLAGS[f.flag] || [f.flag, null];
      const text = label || `${Math.abs(r.streak)} ${r.streak > 0 ? "up" : "down"} in a row`;
      const share = upShare(f);
      const before = share
        ? `The next bar closed higher ${share} of ${f.n.toLocaleString("en-US")} times before.`
        : `Too few times before to say (${(f.n || 0).toLocaleString("en-US")}).`;
      return el("span", { class: "badge", "data-term": term, title: `${f.says}. ${before}` },
        share ? `${text} · ${share} up next` : text);
    });
    const form = r.forming;
    const now = !form ? el("span", { class: "muted", text: "–" })
      : el("span", { class: form.where === "above" ? "gain" : form.where === "below" ? "loss" : "",
        text: { above: "Above its high", below: "Below its low", inside: "Within it" }[form.where] });
    return el("tr", {},
      el("td", {}, el("div", { class: "strong", text: r.name }), el("div", { class: "muted small", text: tfAsOf(r) })),
      el("td", { title: trendShare ? `After a bar in this trend, the next closed higher ${trendShare} of ${r.trend_rate.n.toLocaleString("en-US")} times before.` : null },
        el("span", { class: r.trend === "up" ? "gain" : r.trend === "down" ? "loss" : "muted",
          text: { up: "Up", down: "Down", mixed: "Mixed" }[r.trend] }),
        trendShare ? el("span", { class: "muted small", text: ` · ${trendShare} up next` }) : null),
      el("td", { class: "tf-flags" }, ...(flags.length ? flags : [el("span", { class: "muted", text: "Nothing of note" })]),
        tfNextSession(r.next_session)),
      el("td", { class: "num", text: r.rsi == null ? "–" : r.rsi.toFixed(0) }),
      el("td", {}, now),
      el("td", { class: "num", text: upShare(r.usual) || "–", title: r.usual ? `Of ${r.usual.n.toLocaleString("en-US")} bars, ${r.source} from ${r.rates_from}` : null }));
  }));
  const made = t.rates_made ? ` Worked out on ${longDay(t.rates_made.slice(0, 10), { month: "short", day: "numeric" })}.` : "";
  $("timeframes-note").textContent = "\"Up next\" is how often the next bar closed higher after the same before: "
    + "SPY's minutes since 2016 for a minute to a day, the S&P 500's closes since 1975 for weeks to years. "
    + `It describes the past, it isn't a forecast, and nothing trades on it. Under ${TF_FEW} times before is too few to say.${made}`;
}

// The fear gauge at the close before the day shown (fear.py): information only.
const FEAR_PARTS = {
  momentum: ["Momentum", "SPY against its 125-day average"],
  strength: ["Strength", "Stocks at 52-week highs against lows"],
  breadth: ["Breadth", "Volume of rising stocks against falling, 20 days"],
  put_call: ["Put/call", "Puts traded against calls, 5 days"],
  volatility: ["Volatility", "VIX against its 50-day average"],
  safe_haven: ["Safe havens", "Stocks against long Treasuries, 20 days"],
  junk: ["Junk bonds", "High-yield bonds against Treasuries, 20 days"],
};
const fearTone = (x) => (x < 45 ? "loss" : x >= 55 ? "gain" : "");
const fearWord = (band) => band ? band.charAt(0).toUpperCase() + band.slice(1) : "";

function drawFear(f) {
  const latest = f && f.latest;
  $("fear-card").classList.toggle("hidden", !latest);
  if (!latest) return;
  $("fear-as-of").textContent = `at ${longDay(latest.day, { weekday: "short", month: "short", day: "numeric" })}'s close`;
  const value = $("fear-value");
  value.textContent = latest.gauge.toFixed(0);
  value.className = `fear-value ${fearTone(latest.gauge)}`;
  $("fear-band").textContent = fearWord(latest.band);
  $("fear-marker").style.left = `${Math.max(0, Math.min(100, latest.gauge))}%`;
  drawSpark($("fear-spark"), f.history.map((h) => h.gauge - 50));
  $("fear-spark-note").textContent = f.history.length
    ? `The last ${f.history.length} closes, from ${longDay(f.history[0].day, { month: "short", day: "numeric" })}` : "";
  fill($("fear-parts"), f.parts.map((name) => {
    const [label, says] = FEAR_PARTS[name] || [name, ""];
    const score = latest.scores[name];
    const bar = el("div", { class: "fear-part-bar" }, el("i", { class: score == null ? "" : fearTone(score) }));
    bar.firstChild.style.width = `${score == null ? 0 : score}%`;
    return el("li", { title: says },
      el("div", { class: "fear-part-name" }, el("b", { text: label }), el("span", { class: "muted small", text: says })),
      bar,
      el("span", { class: `num ${score == null ? "muted" : ""}`, text: score == null ? "not kept" : String(score) }));
  }));
  $("fear-note").textContent = "0 is extreme fear and 100 extreme greed, built as CNN's Fear & Greed Index is described: "
    + "each part ranked against the year before it, then averaged. It's known at a close and shown for the session after. "
    + "Information only: on 2023-2024, fear told neither the strategies' calls from their puts nor SPY's next days beyond luck.";
}

const hhmm12 = (hhmm) => {  // "21:00" -> "9:00 PM"
  if (!hhmm) return "";
  const [h, m] = hhmm.split(":").map(Number);
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
};
const usualWord = (x) => (x == null ? "" : x >= 1.25 ? "busier than usual" : x <= 0.8 ? "quieter than usual" : "about usual");

// The day's review (day_review.py): made by the evening run, worded by the server, shown as text.
function drawReview(r) {
  const found = r && r.found;
  $("review-card").classList.toggle("hidden", !found);
  if (!found) return;
  $("review-headline").textContent = r.title;
  $("review-made").textContent = r.made_at
    ? `made ${new Date(r.made_at).toLocaleString("en-US", { weekday: "short", hour: "numeric", minute: "2-digit", timeZone: NY })}`
    : "";
  const parts = $("review-parts");
  parts.replaceChildren();
  for (const s of r.sections) {
    const part = el("details", { class: "review-part" },
      el("summary", {}, el("span", { text: s.title }), icon("chevron")),
      el("ul", { class: "review-lines" }, ...s.lines.map((line) => el("li", { text: line }))));
    part.open = s.title !== "The running";
    if (s.table && s.table.length > 1) {
      const [head, ...rows] = s.table;
      part.append(el("div", { class: "table-wrap" }, el("table", { class: "table review-table" },
        el("thead", {}, el("tr", {}, ...head.map((h, i) => el("th", { class: i ? "num" : null, text: h })))),
        el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map((cell, i) => el("td", {
          class: i === 0 ? null : i === row.length - 1 ? `num ${cell.startsWith("+") ? "gain" : cell.startsWith("−") ? "loss" : ""}` : "num",
          text: cell,
        }))))))));
    }
    parts.append(part);
  }
}

function drawNight(n) {
  const found = n && n.found;
  $("night-card").classList.toggle("hidden", !found);
  if (!found) return;
  const night = n.night || {};
  $("night-as-of").textContent = n.source === "morning"
    ? `the morning's look, to ${hhmm12(n.as_of)}` : "the whole night, to 9:30 AM";
  const move = $("night-move");
  move.textContent = pct(n.move * 100);
  move.className = `night-move ${n.move > 0 ? "gain" : n.move < 0 ? "loss" : ""}`;
  $("night-move-label").textContent = `since the last close, to $${n.last.toFixed(2)}`;
  drawSpark($("night-spark"), n.path);
  $("night-spark-note").textContent = "From the last close to the open, in percent";
  const usual = (key) => {
    const x = n.vs_usual[key];
    return x == null ? "" : ` · ${x.toFixed(2)}× the usual, ${usualWord(x)}`;
  };
  const rows = [
    ["After hours", `${n.minutes["after hours"]} minutes traded, from the close to 8 PM`],
    ["The night", night.minutes
      ? `${night.minutes} minutes traded, 8 PM to 4 AM · range ${(night.range * 100).toFixed(2)}%${usual("night_range")}`
      : "no trading between 8 PM and 4 AM"],
  ];
  if (night.minutes) {
    rows.push(["Its high and low", `$${night.high.toFixed(2)} at ${hhmm12(night.high_at)} · $${night.low.toFixed(2)} at ${hhmm12(night.low_at)}`]);
    rows.push(["Its volume", `${compact.format(night.volume)} shares${usual("night_volume")}`]);
  }
  rows.push(["Before the open", `${n.minutes["before the open"]} minutes, ${compact.format(n.pre_volume)} shares, 4:00 to 9:30${usual("pre_volume")}`]);
  fill($("night-rows"), rows.map(([label, says]) => el("tr", {}, el("td", { text: label }), el("td", { text: says }))));
  const early = n.nights_behind < n.usual_from
    ? ` "The usual" starts once ${n.usual_from} nights stand behind it (${n.nights_behind} so far).` : "";
  $("night-note").textContent = "SPY has traded through the night since 23-hour trading began on Dec 6, 2026. "
    + `Information only: whether the night tells how big the day will be is judged once, at its ${n.judge_at}th day (about March 2027).${early}`;
}

async function refreshToday() {
  const day = dayInput.value || todayNY();
  const isToday = day === todayNY(), isYesterday = day === yesterdayNY();
  markDayTab(day);
  if (!isToday) {  // a day gone by's plan takes a moment (its 9:45 straddle): the rest doesn't wait
    if (state.plan && state.plan.day !== day) hidePlan();
    if (!state.plan) refreshPastPlan(day).catch((error) => { console.error("the day's plan", error); hidePlan(); });
  }
  const [report, bars, markets, frames, fearNow, nightNow, review] = await Promise.all([
    api(`/api/day?day=${day}`), api(`/api/chart?day=${day}`),
    api(`/api/markets?day=${day}`).catch((error) => { console.error("the markets", error); return null; }),
    api(`/api/timeframes?day=${day}`).catch((error) => { console.error("the timeframes", error); return null; }),
    api(`/api/fear?day=${day}`).catch((error) => { console.error("the fear gauge", error); return null; }),
    api(`/api/night?day=${day}`).catch((error) => { console.error("the night", error); return null; }),
    api(`/api/review?day=${day}`).catch((error) => { console.error("the review", error); return null; }),
    isToday ? refreshPlan().catch((error) => console.error("the plan", error)) : null,
  ]);
  drawMarkets(markets);
  drawTimeframes(frames);
  drawFear(fearNow);
  drawNight(nightNow);
  drawReview(review);
  const m = market();
  $("today-title").textContent = isToday ? "Today" : isYesterday ? "Yesterday" : longDay(day);
  $("today-sub").textContent = isToday
    ? `${longDay(day)} · updated ${new Date().toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: NY })}`
    : isYesterday ? `${longDay(day)} · the last trading day before today` : `A past day · ${day.slice(0, 4)}`;
  $("live").classList.toggle("hidden", !(isToday && m.label === "Market open" && state.status && state.status.running));
  $("day-today").classList.toggle("hidden", isToday);
  $("day-next").disabled = isToday;
  dayInput.max = todayNY();

  // Tiles
  const strategies = [...report.strategies].sort((a, b) => b.pnl - a.pnl);
  const trades = strategies.flatMap((s) => s.trade_list.map((t) => ({ ...t, strategy: s.name })));
  const pnl = strategies.reduce((sum, s) => sum + s.pnl, 0);
  const fees = strategies.reduce((sum, s) => sum + s.fees, 0);
  const wins = trades.filter((t) => t.pnl > 0).length;
  const open = strategies.filter((s) => s.open).length;
  const positions = strategies.filter((s) => s.position);
  const openPnl = positions.reduce((sum, s) => sum + (s.position.pnl || 0), 0);
  setText("t-pnl", strategies.length ? money(pnl) : "–", strategies.length ? tone(pnl) : "");
  $("t-pnl-note").textContent = strategies.length
    ? `${plural(trades.length, "trade")} · ${dollars(fees)} in fees${positions.length ? ` · ${money(openPnl)} open` : ""}`
    : isToday ? "No trades yet today" : "No paper trades this day";
  const byClose = [...trades].sort((a, b) => a.closed.localeCompare(b.closed));
  let running = 0;
  drawSpark($("t-spark"), [0, ...byClose.map((t) => (running += t.pnl))]);

  $("t-trades").textContent = trades.length;
  const split = $("t-split");
  split.classList.toggle("hidden", !trades.length);
  split.children[0].style.flex = wins;
  split.children[1].style.flex = trades.length - wins;
  $("t-trades-note").textContent = trades.length
    ? `${wins} won · ${trades.length - wins} lost${open ? ` · ${open} open` : ""}` : open ? `${open} open` : "";
  $("t-win").textContent = trades.length ? `${Math.round((wins / trades.length) * 100)}%` : "–";
  if (trades.length) {
    const best = Math.max(...trades.map((t) => t.pnl)), worst = Math.min(...trades.map((t) => t.pnl));
    $("t-win-note").textContent = `Best ${money(best)} · worst ${money(worst)}`;
  } else $("t-win-note").textContent = "";
  $("t-strats").textContent = strategies.length || "–";
  $("t-strats-note").textContent = strategies.length ? strategies.map((s) => s.name).join(", ") : "None traded";
  $("t-strats-note").title = strategies.map((s) => s.name).join(", ");

  // Chart
  const newDay = state.day !== day;
  state.day = day;
  state.bars = bars;
  renderChart(bars, newDay);
  await refreshStudies();

  // Strategies table
  $("strategy-count").textContent = strategies.length ? plural(strategies.length, "strategy", "strategies") : "";
  const cut = !state.allStrategyRows && strategies.length > STRATEGY_ROWS + 3;
  closePaths($("strategy-rows"));
  fill($("strategy-rows"), (cut ? strategies.slice(0, STRATEGY_ROWS) : strategies).map((s) => {
    const key = `strategy|${s.name}`;
    const row = el("tr", { class: "clickable", title: `Open ${s.name}`, "data-path": key },
      el("td", { class: "strong" }, el("span", { class: "path-name" }, pathToggle(key, s.name, "trades"), s.name)),
      el("td", { class: "num", text: s.trades }),
      el("td", { class: "num", text: s.wins }),
      el("td", { class: "num", text: s.trades ? `${Math.round((s.wins / s.trades) * 100)}%` : "–" }),
      el("td", { class: "num", text: dollars(s.fees) }),
      el("td", { class: `num strong ${tone(s.pnl)}`, text: money(s.pnl) }),
      el("td", {}, s.open
        ? el("span", { class: "position-cell" }, el("span", { class: "badge open" }, el("span", { class: "dot good" }), "Open"),
          s.position && s.position.pnl != null ? el("span", { class: `strong ${tone(s.position.pnl)}`, text: money(s.position.pnl) }) : null)
        : el("span", { class: "badge", text: "Flat" })),
    );
    row.addEventListener("click", () => show("strategy", s.name));
    return row;
  }));
  if (strategies.length > STRATEGY_ROWS + 3) {
    const toggle = el("button", { class: "link-button muted-link", text: cut
      ? `Show all ${strategies.length} strategies` : `Show the top ${STRATEGY_ROWS}` });
    toggle.addEventListener("click", () => { state.allStrategyRows = !state.allStrategyRows; refreshToday(); });
    $("strategy-rows").append(el("tr", { class: "more-row" }, el("td", { colspan: "7" }, toggle)));
  }
  openPaths($("strategy-rows"), day);
  drawPositions(positions);
  $("strategy-empty").classList.toggle("hidden", strategies.length > 0);
  $("strategy-empty-note").textContent = isToday
    ? "Trades show up here as the bot makes them." : "The bot didn't trade on this day.";

  // Trades table, newest first; ones new since the last look flash once. With many
  // strategies, pick one to see only its trades (and its fills on the chart).
  const picker = $("trade-filter");
  const traded = strategies.filter((s) => s.trade_list.length || s.open).map((s) => s.name).sort();
  if (state.tradeFilter && !traded.includes(state.tradeFilter)) traded.push(state.tradeFilter);
  const options = ["", ...traded];
  if ([...picker.options].map((o) => o.value).join() !== options.join()) {
    picker.replaceChildren(...options.map((n) => el("option", { value: n, text: n || `All strategies (${strategies.length})` })));
  }
  picker.value = state.tradeFilter || "";
  picker.classList.toggle("hidden", strategies.length < 2);
  trades.sort((a, b) => b.opened.localeCompare(a.opened));
  const key = (t) => `${t.strategy}|${t.opened}`;
  const known = state.knownTrades && state.knownTrades.day === day ? state.knownTrades.keys : null;
  state.knownTrades = { day, keys: new Set(trades.map(key)) };
  const listed = state.tradeFilter ? trades.filter((t) => t.strategy === state.tradeFilter) : trades;
  fill($("trade-rows"), listed.map((t) => {
    const row = el("tr", { class: `clickable${known && !known.has(key(t)) ? " flash" : ""}`, title: "Replay this trade", "data-key": tradeKey(t) },
      el("td", {}, time(t.opened), el("span", { class: "muted", text: ` → ${time(t.closed)}` })),
      el("td", { text: t.strategy }),
      el("td", { text: t.option }),
      el("td", { class: "num", text: held(t.minutes) }),
      el("td", { class: `num strong ${tone(t.pnl)}`, text: money(t.pnl) }),
    );
    row.addEventListener("click", () => openReplay({ ...t, day }, listed.map((x) => ({ ...x, day }))));
    return row;
  }));
  $("trade-empty").classList.toggle("hidden", listed.length > 0);
  $("view-today").querySelector(".view-body").classList.remove("loading");
}

function focusTrade(t, row) {
  if (!chart || !state.shown || !state.shown.candles.length) return;
  chart.timeScale().setVisibleRange({ from: chartTime(t.opened) - 20 * 60, to: chartTime(t.closed) + 20 * 60 });
  $("chart").scrollIntoView({ behavior: "smooth", block: "center" });
  if (!row) return;  // e.g. hidden by the strategy filter
  row.classList.remove("flash");
  void row.offsetWidth;  // restart the highlight
  row.classList.add("flash");
}

// --- trade replay: one trade, from just before it to half an hour after ---

// `list`: the trades it can step through with ← and →, in time order
const replay = { trade: null, list: [], index: -1, data: null, view: loadSetting("replayView", "pnl"), series: [] };
let replayChart = null, replaySpyChart = null, replaySpy = null, replaySyncing = false;

const clockSeconds = (t) => new Date(t * 1000).toLocaleTimeString("en-US", {
  hour: "numeric", minute: "2-digit", second: "2-digit", timeZone: "UTC",
});
const capitalized = (text) => text.charAt(0).toUpperCase() + text.slice(1);
const tradeKey = (t) => `${t.strategy}|${t.opened}`;

// `t` and each of `list` carry their `day` (YYYY-MM-DD) besides what a trade row shows.
async function openReplay(t, list = [t]) {
  const ordered = [...list].sort((a, b) => Date.parse(a.opened) - Date.parse(b.opened));
  const index = ordered.findIndex((x) => tradeKey(x) === tradeKey(t));
  Object.assign(replay, { trade: t, list: ordered, index, data: null });
  const stepping = ordered.length > 1;
  $("replay-nav").classList.toggle("hidden", !stepping);
  $("replay-count").textContent = stepping ? `${index + 1} of ${ordered.length}` : "";
  $("replay-prev").disabled = index <= 0;
  $("replay-next").disabled = index >= ordered.length - 1;
  $("replay").classList.remove("hidden");
  $("replay-body").classList.remove("hidden");
  $("replay-body").classList.add("loading");
  $("replay-message").classList.add("hidden");
  $("replay-title").textContent = `${t.strategy} · ${t.option}`;
  $("replay-sub").textContent = `${time(t.opened)} → ${time(t.closed)} · held ${held(t.minutes)}`;
  document.querySelector(".replay-card").focus();  // for the keys; Esc closes
  reportDragRegions();
  ensureReplayCharts();
  try {
    const query = new URLSearchParams({ day: t.day, strategy: t.strategy, opened: t.opened });
    const data = await api(`/api/replay?${query}`);
    if (replay.trade !== t) return;  // another trade was opened meanwhile
    replay.data = data;
    drawReplay();
  } catch (error) {
    if (replay.trade !== t) return;
    console.error("the replay", error);
    $("replay-body").classList.add("hidden");
    const message = $("replay-message");
    message.textContent = "Couldn't load this trade's replay. Its fills or quotes may not be recorded.";
    message.classList.remove("hidden");
  } finally {
    if (replay.trade === t) $("replay-body").classList.remove("loading");
  }
}

function closeReplay() {
  $("replay").classList.add("hidden");
  replay.trade = null;
  reportDragRegions();
}

// Today's trade, until what came after it is in: fetched again with the page's refresh.
async function refreshReplay() {
  const r = replay.data, t = replay.trade;
  const live = r && r.day === todayNY() && nyNow().minutes < 16 * 60 + 5 && r.after.length < 3;
  if (!live) return;
  const query = new URLSearchParams({ day: t.day, strategy: t.strategy, opened: t.opened });
  const data = await api(`/api/replay?${query}`);
  if (replay.trade !== t) return;
  replay.data = data;
  drawReplay(true);
}

function stepReplay(delta) {
  const next = replay.list[replay.index + delta];
  if (next) openReplay(next, replay.list);
}

function ensureReplayCharts() {
  if (replayChart) return;
  replayChart = makeChart($("replay-chart"), {
    rightPriceScale: { minimumWidth: PRICE_SCALE_WIDTH, scaleMargins: { top: 0.12, bottom: 0.08 } },
    timeScale: { visible: false, rightOffset: 2, minBarSpacing: 0.05 },  // the SPY pane below carries the clock
    localization: { timeFormatter: clockSeconds },
  });
  replaySpyChart = makeChart($("replay-spy"), {
    rightPriceScale: { minimumWidth: PRICE_SCALE_WIDTH, scaleMargins: { top: 0.15, bottom: 0.12 } },
    timeScale: { timeVisible: true, secondsVisible: false, rightOffset: 2, minBarSpacing: 0.05, tickMarkFormatter: tickLabel },
    localization: { timeFormatter: clockSeconds, priceFormatter: (p) => p.toFixed(2) },
  });
  replaySpy = replaySpyChart.addLineSeries({ lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
  // Both panes share the replay's clock (one point per step), so their bars line up.
  for (const [from, to] of [[replayChart, replaySpyChart], [replaySpyChart, replayChart]]) {
    from.timeScale().subscribeVisibleLogicalRangeChange((range) => {
      if (replaySyncing || !range) return;
      replaySyncing = true;
      to.timeScale().setVisibleLogicalRange(range);
      replaySyncing = false;
    });
    from.subscribeCrosshairMove((param) => {
      if (replaySyncing || !replay.data) return;
      const target = to === replaySpyChart ? replaySpy : replay.series[0];
      const values = to === replaySpyChart ? replay.spyAt : replay.topAt;
      const value = param.time == null ? null : values.get(param.time);
      replaySyncing = true;
      if (value == null || !target) to.clearCrosshairPosition();
      else to.setCrosshairPosition(value, param.time, target);
      replaySyncing = false;
    });
  }
}

// `keepView`: a live update, keeping where the charts are zoomed unless they show it all.
function drawReplay(keepView = false) {
  const r = replay.data;
  if (!r) return;
  const before = keepView ? replayChart.timeScale().getVisibleLogicalRange() : null;
  const shownAll = !before || before.to >= (replay.points || 0) - 1;
  replay.points = r.times.length;
  const single = r.legs.length === 1;
  $("replay-price-tab").textContent = single ? "Option price" : "Spread price";
  document.querySelectorAll("#replay-view button").forEach((b) => b.classList.toggle("active", b.dataset.view === replay.view));

  // Heading: the trade, its legs if a spread
  const legs = single ? "" : ` · ${r.legs.map((l) => `${l.qty < 0 ? "sold" : "bought"} ${l.option}`).join(", ")}`;
  $("replay-sub").textContent = `${dayLabel(r.opened)} · ${time(r.opened)} → ${time(r.closed)} · held ${held(r.minutes)}`
    + ` · ${plural(r.contracts, "contract")}${legs}`;
  const plan = r.plan;

  // Tiles
  const when = (x) => (x.exit ? "at the exit" : `at ${clockSeconds(x.time)}`);
  setText("rp-result", money(r.pnl), tone(r.pnl));
  $("rp-result-note").textContent = plan ? `${capitalized(plan.reason)} · ${dollars(r.fees)} in fees` : `after ${dollars(r.fees)} in fees`;
  setText("rp-best", r.best ? money(r.best.pnl) : "–", r.best ? tone(r.best.pnl) : "");
  $("rp-best-note").textContent = r.best ? when(r.best) : "";
  setText("rp-worst", r.worst ? money(r.worst.pnl) : "–", r.worst ? tone(r.worst.pnl) : "");
  $("rp-worst-note").textContent = r.worst ? when(r.worst) : "";
  const after = new Map(r.after.map((a) => [a.minutes, a.pnl]));
  const later = after.get(15);
  const closesFirst = chartTime(r.closed) + 15 * 60 > chartTime(`${r.day}T16:00:00`);
  setText("rp-later", later != null ? money(later) : "–", later != null ? tone(later) : "");
  $("rp-later-note").textContent = later != null
    ? [5, 30].filter((m) => after.get(m) != null).map((m) => `${m} min ${money(after.get(m))}`).join(" · ")
    : closesFirst ? "The market closed first"
      : r.day === todayNY() ? `Known at ${clock12(chartTime(r.closed) + 15 * 60)}` : "Not recorded";
  setText("rp-close", r.at_close != null ? money(r.at_close) : "–", r.at_close != null ? tone(r.at_close) : "");
  const exitedLate = chartTime(r.closed) >= chartTime(`${r.day}T15:55:00`);
  const liveDay = r.day === todayNY() && nyNow().minutes < 16 * 60;
  $("rp-close-note").textContent = r.at_close != null ? "Sold at 3:59 PM"
    : exitedLate ? "It exited at the close" : liveDay ? "The market hasn't closed" : "Not recorded to the close";

  // Charts
  for (const s of replay.series) replayChart.removeSeries(s);
  replay.series = [];
  const up = css("--up"), down = css("--down"), neutral = css("--reference"), muted = css("--text-muted");
  const markers = (series, pick) => series.setMarkers(r.fills.filter(pick).map((f) => ({
    time: f.time, position: f.buy ? "belowBar" : "aboveBar", shape: f.buy ? "arrowUp" : "arrowDown",
    color: f.buy ? up : down, size: 1,  // prices are in the orders below: text here would sit on the line
  })));
  const legend = [];
  if (replay.view === "pnl") {
    replayChart.applyOptions({ localization: { timeFormatter: clockSeconds, priceFormatter: (p) => money(p) } });
    const during = replayChart.addBaselineSeries({
      baseValue: { type: "price", price: 0 }, lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
      topLineColor: up, topFillColor1: alpha(up, 0.22), topFillColor2: alpha(up, 0.02),
      bottomLineColor: down, bottomFillColor1: alpha(down, 0.02), bottomFillColor2: alpha(down, 0.22),
    });
    const afterwards = replayChart.addLineSeries({
      color: muted, lineWidth: 2, lineStyle: LightweightCharts.LineStyle.Dashed,
      priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    });
    during.setData(r.during);
    afterwards.setData(r.later);
    during.createPriceLine({ price: 0, color: css("--border-strong"), lineWidth: 1, lineStyle: 2, axisLabelVisible: false });
    markers(during, () => true);
    replay.series = [during, afterwards];
    replay.topAt = new Map([...r.later, ...r.during].filter((p) => p.value != null).map((p) => [p.time, p.value]));
    legend.push(["pnl", "While held: what closing then would have made"], ["dashed", "Had it been held on"]);
  } else {
    replayChart.applyOptions({ localization: { timeFormatter: clockSeconds, priceFormatter: (p) => `$${p.toFixed(2)}` } });
    const line = (color, style) => replayChart.addLineSeries({
      color, lineWidth: 2, lineStyle: style, priceLineVisible: false, lastValueVisible: true,
    });
    const bid = line(neutral, LightweightCharts.LineStyle.Solid);
    bid.setData(r.price.bid);
    replay.series = [bid];
    if (single) {
      const ask = line(muted, LightweightCharts.LineStyle.Dashed);
      ask.setData(r.price.ask);
      replay.series.push(ask);
      markers(bid, (f) => !f.buy);  // sold at the bid
      markers(ask, (f) => f.buy);  // bought at the ask
      legend.push(["reference", "Bid (what selling gets)"], ["dashed", "Ask (what buying costs)"]);
    } else {
      markers(bid, () => true);
      legend.push(["reference", r.price.label]);
    }
    replay.topAt = new Map(r.price.bid.filter((p) => p.value != null).map((p) => [p.time, p.value]));
  }
  legend.push(["buy", "Bought"], ["sell", "Sold"]);
  $("replay-legend").replaceChildren(...legend.map(([kind, label]) => el("span", { class: "key" },
    el("span", { class: kind === "buy" || kind === "sell" ? `dot-key ${kind}` : `swatch ${kind}` }), label)));

  replaySpy.applyOptions({ color: neutral });
  replaySpy.setData(r.spy);
  // The trade's plan, as SPY prices: its target and stop (and where a trailing stop ended)
  for (const line of replay.planLines || []) replaySpy.removePriceLine(line);
  replay.planLines = [];
  replaySpy.applyOptions({ autoscaleInfoProvider: undefined });
  if (plan && plan.stop) {
    const line = (price, title, color, style) => replay.planLines.push(replaySpy.createPriceLine({
      price, title, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true,
    }));
    const levels = [plan.target, plan.stop, plan.final_stop].filter((v) => v != null);  // no target: none to show
    replaySpy.applyOptions({ autoscaleInfoProvider: (original) => {  // keep the levels in view
      const res = original();
      if (!res) return res;
      const { minValue, maxValue } = res.priceRange;
      return { ...res, priceRange: { minValue: Math.min(minValue, ...levels), maxValue: Math.max(maxValue, ...levels) } };
    } });
    if (plan.target != null) line(plan.target, "Target", up, LightweightCharts.LineStyle.Dashed);
    line(plan.stop, "Stop", down, LightweightCharts.LineStyle.Dashed);
    if (Math.abs(plan.final_stop - plan.stop) >= 0.005) line(plan.final_stop, "Trailed stop", down, LightweightCharts.LineStyle.Dotted);
  }
  replay.spyAt = new Map(r.spy.filter((p) => p.value != null).map((p) => [p.time, p.value]));
  replaySpy.setMarkers(r.fills.filter((f) => replay.spyAt.has(f.time)).map((f) => ({
    time: f.time, position: "inBar", shape: "circle", color: f.buy ? up : down, size: 0.6,
  })));
  const spyValues = [...replay.spyAt.values()];
  $("replay-spy-note").textContent = spyValues.length
    ? `${spyValues[0].toFixed(2)} → ${spyValues[spyValues.length - 1].toFixed(2)}` : "no 5-second bars recorded";
  if (shownAll) {
    replayChart.timeScale().fitContent();
    replaySpyChart.timeScale().fitContent();
  } else replayChart.timeScale().setVisibleLogicalRange(before);  // the SPY pane follows

  // Orders
  fill($("replay-fills"), r.fills.map((f) => el("tr", {},
    el("td", { text: new Date(f.ts).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", second: "2-digit", timeZone: NY }) }),
    el("td", { text: `${capitalized(f.text)}${f.contracts > 1 ? ` × ${f.contracts}` : ""}` }),
    el("td", { class: "num", text: `$${f.price.toFixed(2)}${single ? "" : f.credit ? " credit" : " debit"}` }),
    el("td", { class: "num", text: dollars(f.fees) }),
  )));
}

document.querySelectorAll("#replay-view button").forEach((button) => {
  button.addEventListener("click", () => {
    replay.view = button.dataset.view;
    saveSetting("replayView", replay.view);
    drawReplay();
  });
});
$("replay-close").addEventListener("click", closeReplay);
$("replay").addEventListener("click", (event) => { if (event.target === $("replay")) closeReplay(); });
$("replay-show").addEventListener("click", async () => {
  const t = replay.trade;
  closeReplay();
  if (!t) return;
  if (state.view !== "today" || state.day !== t.day) {
    dayInput.value = t.day;  // before show(), so its refresh loads that day
    show("today");
    await refreshToday();
  }
  focusTrade(t, [...$("trade-rows").children].find((r) => r.dataset.key === tradeKey(t)));
});
$("replay-prev").addEventListener("click", () => stepReplay(-1));
$("replay-next").addEventListener("click", () => stepReplay(1));

// --- studies: indicators on the chart, from the bot's own code ---

const PRICE_SCALE_WIDTH = 72;
const STUDY_LIST = [
  { id: "ema", label: "EMAs", pane: "price", note: "9 and 21" },
  { id: "vwap-bands", label: "VWAP bands", pane: "price", note: "1σ and 2σ" },
  { id: "bollinger", label: "Bollinger Bands", pane: "price", note: "20, 2σ" },
  { id: "keltner", label: "Keltner Channels", pane: "price", note: "20, 2 ATR" },
  { id: "donchian", label: "Donchian Channels", pane: "price", note: "20" },
  { id: "supertrend", label: "Supertrend", pane: "price", note: "10, 3" },
  { id: "psar", label: "Parabolic SAR", pane: "price", note: "0.02, 0.2" },
  { id: "ichimoku", label: "Ichimoku", pane: "price", note: "9, 26, 52" },
  { id: "gamma", label: "Dealer gamma", pane: "price", note: "flip and walls" },
  { id: "htf", label: "30-minute trend", pane: "price", note: "its EMAs 9 and 21" },
  { id: "swings", label: "Swing highs and lows", pane: "price", note: "confirmed 3 candles later" },
  { id: "rsi", label: "RSI", pane: "lower", note: "14" },
  { id: "macd", label: "MACD", pane: "lower", note: "12, 26, 9" },
  { id: "stochastic", label: "Stochastic", pane: "lower", note: "14, 3, 3" },
  { id: "adx", label: "ADX and DI", pane: "lower", note: "14" },
  { id: "cci", label: "CCI", pane: "lower", note: "20" },
  { id: "obv", label: "On-balance volume", pane: "lower", note: "with EMA 20" },
  { id: "orderflow", label: "Order flow", pane: "lower", note: "bought − sold" },
  { id: "chop", label: "Choppiness", pane: "lower", note: "over 61.8 is sideways" },
  { id: "fisher", label: "Fisher Transform", pane: "lower", note: "9" },
  { id: "vix", label: "VIX", pane: "lower", note: "the fear gauge, live" },
];
const studySeries = new Map();  // "study:label" -> series on the main chart
const lowerSeries = new Map();  // ...on the lower pane
let lowerChart = null, lowerLines = [], syncing = false;
let lowerFollows = false;  // the lower pane only steers the main chart once it's in step

function buildStudiesMenu() {
  const menu = $("studies-menu");
  const item = (study, type) => {
    const input = el("input", { type, name: type === "radio" ? "lower-study" : null, value: study.id });
    input.checked = type === "radio" ? state.studies.lower === study.id : state.studies.price.includes(study.id);
    input.addEventListener("change", () => {
      if (type === "radio") state.studies.lower = study.id;
      else if (input.checked) state.studies.price = [...state.studies.price, study.id];
      else state.studies.price = state.studies.price.filter((x) => x !== study.id);
      saveSetting("studies", state.studies);
      updateStudiesCount();
      refreshStudies().catch(console.error);
    });
    return el("label", { class: "menu-item" }, input, el("span", { text: study.label }), el("span", { class: "muted", text: study.note }));
  };
  const none = { id: "", label: "None", note: "" };
  const levels = el("input", { type: "checkbox", value: "levels" });
  levels.checked = state.showLevels;
  levels.addEventListener("change", () => {
    state.showLevels = levels.checked;
    saveSetting("levels", state.showLevels);
    updateStudiesCount();
    drawLevels();
  });
  menu.replaceChildren(
    el("div", { class: "menu-label", text: "On the chart" }),
    el("label", { class: "menu-item" }, levels, el("span", { text: "Key levels" }), el("span", { class: "muted", text: "today's plan" })),
    ...STUDY_LIST.filter((x) => x.pane === "price").map((x) => item(x, "checkbox")),
    el("div", { class: "menu-label", text: "Below the chart" }),
    ...[none, ...STUDY_LIST.filter((x) => x.pane === "lower")].map((x) => item(x, "radio")),
  );
  updateStudiesCount();
}

function updateStudiesCount() {
  const n = state.studies.price.length + (state.studies.lower ? 1 : 0) + (state.showLevels ? 1 : 0);
  $("studies-count").textContent = n ? ` ${n}` : "";
}

$("studies-button").addEventListener("click", (event) => {
  event.stopPropagation();
  const menu = $("studies-menu");
  const opening = menu.classList.contains("hidden");
  menu.classList.toggle("hidden", !opening);
  $("studies-button").setAttribute("aria-expanded", String(opening));
});
document.addEventListener("click", (event) => {
  if (!event.target.closest(".popover-wrap")) closeMenus();
});

function closeMenus() {
  $("studies-menu").classList.add("hidden");
  $("studies-button").setAttribute("aria-expanded", "false");
}

async function refreshStudies() {
  const names = [...state.studies.price, ...(state.studies.lower ? [state.studies.lower] : [])];
  if (!names.length || !state.bars || !state.bars.candles.length) {
    state.studyData = null;
    drawStudies();
    return;
  }
  const day = dayInput.value || todayNY();
  state.studyData = await api(`/api/studies?day=${day}&minutes=${state.minutes}&names=${names.join(",")}`);
  drawStudies();
}

function studyStyle(s) {
  const base = { priceLineVisible: false, crosshairMarkerVisible: false, lastValueVisible: s.role === "fast" || s.role === "slow" };
  if (s.role === "fast") return { ...base, color: css("--study-fast"), lineWidth: 2, lineStyle: 0 };
  if (s.role === "slow") return { ...base, color: css("--study-slow"), lineWidth: 2, lineStyle: 2 };
  if (s.role === "band") return { ...base, color: css("--study-band"), lineWidth: 1, lineStyle: 1 };
  if (s.role === "up" || s.role === "down") return { ...base, color: css(`--${s.role}`), lineWidth: 1, lineStyle: 0, lastValueVisible: true };
  if (s.role === "dots") {  // big dots (swing points) in the study hue, small ones (the SAR) neutral
    return { ...base, color: css(s.radius ? "--study-fast" : "--text-secondary"), lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: s.radius || 1.5 };
  }
  return base;
}

// One study line as the chart's data: gaps where it isn't ready (or, for a trend line,
// where the trend points the other way).
function studyData(s, keep = () => true) {
  const up = css("--up"), down = css("--down");
  return s.points.map((p) => {
    if (p.value == null || !keep(p)) return { time: p.time };
    if (s.role === "histogram") return { time: p.time, value: p.value, color: alpha(p.value >= 0 ? up : down, 0.45) };
    return { time: p.time, value: p.value };
  });
}

function drawStudies() {
  const wanted = new Set();
  const data = state.studyData ? state.studyData.studies : {};
  const keys = [];
  for (const [name, list] of Object.entries(data)) {
    for (const s of list) {
      const lower = s.pane === "lower";
      const target = lower ? ensureLowerChart() : chart;
      const map = lower ? lowerSeries : studySeries;
      // A trend line is two lines, one per direction, so it breaks where it flips.
      const parts = s.role === "trend"
        ? [[`${name}:${s.label}:up`, { ...studyStyle(s), color: css("--up"), lineWidth: 2, lastValueVisible: false }, (p) => p.dir > 0],
           [`${name}:${s.label}:down`, { ...studyStyle(s), color: css("--down"), lineWidth: 2, lastValueVisible: false }, (p) => p.dir < 0]]
        : [[`${name}:${s.label}`, { ...studyStyle(s), title: s.role === "band" || s.role === "dots" ? "" : s.label }, () => true]];
      for (const [key, style, keep] of parts) {
        wanted.add(key);
        let series = map.get(key);
        if (!series) {
          series = s.role === "histogram"
            ? target.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false })
            : target.addLineSeries(style);
          series.study = s;
          map.set(key, series);
        }
        series.study = s;
        if (s.role !== "histogram") series.applyOptions(style);
        series.setData(studyData(s, keep));
      }
    }
    const first = list[0];
    const meta = STUDY_LIST.find((x) => x.id === name);
    if (first && first.pane === "price") keys.push(el("span", { class: "key" }, el("i", { class: `study-key ${first.role === "fast" ? "" : first.role}` }), meta ? meta.label : name));
  }
  for (const [map, target] of [[studySeries, chart], [lowerSeries, lowerChart]]) {
    for (const [key, series] of map) {
      if (!wanted.has(key)) {
        target.removeSeries(series);
        map.delete(key);
      }
    }
  }
  fill($("study-keys"), keys);
  drawLowerLevels();
  $("lower").classList.toggle("hidden", lowerSeries.size === 0);
  if (lowerChart && lowerSeries.size) {
    // Bring the lower pane in step with the chart, then let it steer too (after its own
    // first redraw, which would otherwise pull the chart to the lower pane's default).
    lowerFollows = false;
    followRange(lowerChart, chart.timeScale().getVisibleLogicalRange());
    requestAnimationFrame(() => requestAnimationFrame(() => {
      followRange(lowerChart, chart.timeScale().getVisibleLogicalRange());
      lowerFollows = true;
    }));
  }
  showOhlc(null);
  showLowerReadout(null);
}

function ensureLowerChart() {
  if (lowerChart) return lowerChart;
  $("lower").classList.remove("hidden");
  lowerChart = makeChart($("lower-chart"), {
    rightPriceScale: { minimumWidth: PRICE_SCALE_WIDTH, scaleMargins: { top: 0.2, bottom: 0.08 } },
    timeScale: { visible: false, rightOffset: 4 },
    // Volumes (on-balance volume, order flow) as 600K, not 600000.00
    localization: { timeFormatter: clock12, priceFormatter: (p) => (Math.abs(p) >= 10000 ? compact.format(p) : p.toFixed(2)) },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
    handleScroll: true, handleScale: true,
  });
  lowerChart.subscribeCrosshairMove((param) => {
    showLowerReadout(param.time ?? null);
    followCrosshair(chart, new Map([["candles", candleSeries]]), param.time);
  });
  lowerChart.timeScale().subscribeVisibleLogicalRangeChange((range) => {
    if (lowerFollows) followRange(chart, range);
  });
  return lowerChart;
}

// Dashed reference levels on the lower pane, e.g. RSI's 30 and 70.
function drawLowerLevels() {
  const holder = lowerSeries.values().next().value;
  for (const [series, line] of lowerLines) {
    try { series.removePriceLine(line); } catch { /* its series is gone */ }
  }
  lowerLines = [];
  if (!holder || !holder.study.levels) return;
  for (const level of holder.study.levels) {
    lowerLines.push([holder, holder.createPriceLine({ price: level, color: css("--study-band"), lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "" })]);
  }
}

function followRange(other, range) {
  if (!other || !range || syncing || (other === lowerChart && !lowerSeries.size)) return;
  syncing = true;
  other.timeScale().setVisibleLogicalRange(range);
  syncing = false;
}

function followCrosshair(other, seriesMap, time) {
  if (!other || !seriesMap.size || syncing) return;
  syncing = true;
  const series = seriesMap.values().next().value;
  const value = time == null ? null : valueAt(series, time);
  if (value == null) other.clearCrosshairPosition();
  else other.setCrosshairPosition(value, time, series);
  syncing = false;
}

// A series' value at a time, from the data we gave it.
function valueAt(series, time) {
  const s = series.study;
  if (s) {
    const p = s.points.find((x) => x.time === time);
    return p ? p.value : null;
  }
  const bar = state.shown && state.shown.byTime.get(time);
  return bar ? bar.close : null;
}

// Labels and values of the studies on one pane at `time` (the latest when null).
function studyValues(pane, time) {
  if (!state.studyData) return [];
  const out = [];
  for (const list of Object.values(state.studyData.studies)) {
    for (const s of list) {
      if (s.pane !== pane || s.role === "band") continue;
      const points = s.points;
      const p = time == null ? points[points.length - 1] : points.find((x) => x.time === time);
      if (p && p.value != null) out.push([s.label, Math.abs(p.value) >= 10000 ? compact.format(p.value) : p.value.toFixed(2)]);
    }
  }
  return out;
}

function showLowerReadout(time) {
  fill($("lower-readout"), studyValues("lower", time).map(([label, value]) => el("span", {}, el("b", { text: label }), value)));
}

// --- Performance: the paper trading record ---

let perfChart, perfSeries;

$("perf-strategy").addEventListener("change", () => refreshPerformance());
document.querySelectorAll("#perf-run button").forEach((b) => b.addEventListener("click", () => {
  state.perfRun = b.dataset.run === "run";
  saveSetting("perfRun", state.perfRun);
  refreshPerformance().catch(console.error);
}));

// --- the week in review ---

state.week = null;  // the day whose week is shown; null: this week

async function refreshWeek() {
  const asked = state.week;
  const w = await api(`/api/weekly${asked ? `?week=${asked}` : ""}`);
  if (state.week !== asked) return;
  const monday = w.week;
  $("week-label").textContent = `Week of ${longDay(monday, { month: "short", day: "numeric" })}`;
  $("week-next").disabled = !asked || asked >= todayNY();
  const open = !asked && nyNow().dow >= 1 && nyNow().dow <= 5 && nyNow().minutes < 16 * 60 + 5;
  $("week-headline").textContent = `${w.headline}${open ? " Today joins after the close." : ""}`;
  const box = (label, value, cls, items, none) => el("div", { class: "week-box" },
    el("div", { class: "label", text: label }),
    value != null ? el("div", { class: `value ${cls || ""}`, text: value }) : null,
    items.length ? el("ul", {}, ...items.map((t) => el("li", { text: t, title: t }))) : none ? el("div", { class: "none", text: none }) : null);
  const d = w.data, live = w.live;
  const problems = Object.entries(d.problems).map(([day, p]) => `${longDay(day, { weekday: "short" })}: ${p.join("; ")}`);
  const missing = d.missing.map((day) => `${longDay(day, { weekday: "short" })}: not recorded`);
  fill($("week-grid"), [
    box("Days recorded", `${d.recorded.length} of ${d.weekdays}`, d.missing.length ? "loss" : "", [...missing, ...problems], "Every weekday complete"),
    box("Paper trading", live.strategies ? money(live.pnl) : "–", tone(live.pnl),
      [...live.best.map((s) => `Best: ${s.name} ${money(s.pnl)}`), ...live.worst.map((s) => `Worst: ${s.name} ${money(s.pnl)}`)], "No paper trades this week"),
    box("One account", w.account ? money(w.account.pnl) : "–", w.account ? tone(w.account.pnl) : "",
      w.account ? [`${w.account.green_days} of ${w.account.days} days green`, `${plural(w.account.taken, "trade")} taken, skipping the losers`] : [], "No backtested trades yet"),
    box("Live against the backtest", w.reconcile ? money(w.reconcile.diff) : "–", w.reconcile ? tone(w.reconcile.diff) : "",
      w.reconcile ? [`Over ${plural(w.reconcile.compared_days, "day")}`, ...w.reconcile.drifting.map((n) => `Drifting: ${n}`)] : [], "No days compared this week"),
    box("Grades changed", String(w.grades.changed.length), "",
      w.grades.changed.slice(0, 5).map((g) => `${g.name}: ${g.from} → ${g.to}`), "None: most are still too early"),
    box("New findings", String(w.findings.new.length), "", w.findings.new.slice(0, 4).map((f) => `${f.condition}, ${f.group.toLowerCase()}: ${f.verdict}`), "Nothing new stands out from luck"),
    box("Warnings", String(w.alerts.length), w.alerts.length ? "loss" : "", w.alerts.map((a) => `${capitalized(a.name)} (${plural(a.days, "day")})`), "None"),
    box("Machine learning", w.ml && w.ml.days != null ? `${w.ml.days} days` : "–", "",
      w.ml ? [`${(w.ml.trades || 0).toLocaleString("en-US")} trades to learn from`, `Mode: ${w.ml.mode || "shadow"}`] : [], "Not started"),
  ]);
}

$("week-prev").addEventListener("click", () => {
  const base = new Date(`${state.week || todayNY()}T12:00:00Z`);
  base.setUTCDate(base.getUTCDate() - 7);
  state.week = base.toISOString().slice(0, 10);
  refreshWeek().catch(console.error);
});
$("week-next").addEventListener("click", () => {
  const base = new Date(`${state.week || todayNY()}T12:00:00Z`);
  base.setUTCDate(base.getUTCDate() + 7);
  const next = base.toISOString().slice(0, 10);
  state.week = next >= todayNY() ? null : next;
  refreshWeek().catch(console.error);
});

// --- the week on one page, to print or keep as a PDF ---

state.report = { week: null, data: null };

function openReport(week = null) {
  state.report.week = week;
  state.report.data = null;
  show("report");
}

async function refreshReport() {
  const asked = state.report.week;
  const r = await api(`/api/report${asked ? `?week=${asked}` : ""}`);
  if (state.report.week !== asked) return;
  state.report.data = r;
  drawReport();
}

function drawReport() {
  const r = state.report.data;
  if (!r) return;
  const w = r.review, live = w.live, acct = w.account;
  const full = { month: "long", day: "numeric" };
  const done = r.days.filter((d) => d.trades != null || d.data);
  const sum = (key) => done.reduce((n, d) => n + (d[key] || 0), 0);
  const trades = sum("trades"), wins = sum("wins");
  $("report-label").textContent = `Week of ${longDay(r.week, { month: "short", day: "numeric" })}`;
  $("report-next").disabled = !state.report.week;
  const made = new Date(r.made_at);
  const madeAt = `${made.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: NY })} at ${time(r.made_at)}`;
  const span = r.over ? `All ${plural(r.days.length, "trading day")}`
    : `${done.length} of ${plural(r.days.length, "trading day")} so far (the rest join as they close)`;
  const closed = r.holidays.map((h) => `Closed ${longDay(h.day, { weekday: "long" })} for ${h.name}.`).join(" ");
  const cell = (text, cls = "") => el("td", { class: cls, text });
  const num = (x, signed = true) => (x == null ? cell("–", "num") : cell(signed ? money(x) : dollars(x), `num ${signed ? tone(x) : ""}`));
  const tile = (label, value, cls, note) => el("div", {},
    el("div", { class: "label", text: label }), el("div", { class: `value ${cls}`, text: value }), el("div", { class: "under", text: note }));
  const names = (list) => (list.length ? el("ul", {}, ...list.map((s) => el("li", {}, el("span", { text: s.name }), el("span", { class: tone(s.pnl), text: money(s.pnl) }))))
    : el("p", { text: "No strategy traded." }));
  const grades = w.grades.counts;
  const rec = w.reconcile;
  const section = (title, ...children) => el("section", {}, el("h2", { text: title }), ...children);
  fill($("report"), [
    el("div", { class: "kicker", text: "SPY Bot · paper trading" }),
    el("h1", { text: `The week of ${longDay(r.week, full)} to ${longDay(r.ends, { ...full, year: "numeric" })}` }),
    el("div", { class: "sub", text: `${span}. ${closed ? `${closed} ` : ""}Made ${madeAt}.` }),
    el("div", { class: "report-tiles" },
      tile("Net P&L, after fees", done.length ? money(live.pnl) : "–", tone(live.pnl), `${plural(live.strategies, "strategy", "strategies")}, each in its own paper account`),
      tile("Trades", trades ? trades.toLocaleString("en-US") : "–", "", trades ? `${Math.round((wins / trades) * 100)}% won` : "none yet"),
      tile("One account following the bot", acct && acct.days ? money(acct.pnl) : "–", acct ? tone(acct.pnl) : "", acct && acct.days ? `down ${dollars(acct.max_drawdown)} at its worst, ${plural(acct.taken, "trade")}` : "not worked out yet"),
      tile("Days recorded", `${w.data.recorded.length} of ${w.data.weekdays}`, "", Object.keys(w.data.problems).length ? `${plural(Object.keys(w.data.problems).length, "day")} with gaps` : "nothing missing")),
    section("Day by day",
      el("table", {},
        el("thead", {}, el("tr", {}, ...[["Day", ""], ["Trades", "num"], ["Won", "num"], ["At the midpoint", "num"], ["Spread paid", "num"], ["Fees", "num"], ["Net", "num"], ["Data", ""], ["This Mac's recording", ""]].map(([t, c]) => el("th", { class: c, text: t })))),
        el("tbody", {}, ...r.days.map((d) => el("tr", {},
          cell(longDay(d.day, { weekday: "short", month: "short", day: "numeric" }), "strong"),
          cell(d.trades == null ? "–" : String(d.trades), "num"),
          cell(d.trades ? `${Math.round((d.wins / d.trades) * 100)}%` : "–", "num"),
          num(d.mid), num(d.spread == null ? null : -d.spread), num(d.fees == null ? null : -d.fees), num(d.net),
          cell(d.data ? d.data.detail.split(":")[0] : "–"),
          cell(d.mac ? d.mac.detail : d.trades == null ? "Not traded yet" : "–"))))),
      el("p", { text: "At the midpoint is what the trades would have made at the price halfway between the bid and the ask: the idea itself. The spread and the fees are what trading it cost." })),
    el("section", { class: "columns" },
      el("div", {}, el("h2", { text: "Made the most" }), names(live.best)),
      el("div", {}, el("h2", { text: "Lost the most" }), names(live.worst))),
    section("Live against the backtest", el("p", { text: rec && rec.compared_days
      ? `Over ${plural(rec.compared_days, "compared day")}, live paper trading made ${money(rec.live)} and the backtest of the same days ${money(rec.backtest)}: a difference of ${money(rec.diff)}.${rec.drifting.length ? ` ${plural(rec.drifting.length, "strategy", "strategies")} did worse live than in the backtest by more than luck.` : ""}`
      : "No day of this week has been compared yet: each is, the evening after it." })),
    section("The report card", el("p", { text: `Of the strategies graded so far: ${grades.promising} promising, ${grades.unclear} unclear, ${grades.losing} losing, ${grades["too early"]} too early to say.${w.grades.changed.length ? ` Changed this week: ${w.grades.changed.map((g) => `${g.name} (${g.from} to ${g.to})`).join(", ")}.` : " No grade changed this week."}` })),
    section("What changed in the bot",
      r.changes.length ? el("ul", {}, ...r.changes.map((c) => el("li", {},
        el("span", { text: c.title }),
        el("span", { class: "flag", text: `${c.trading ? "changes how it trades · " : ""}${new Date(c.at).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: NY })}` }))))
        : el("p", { text: "Nothing changed this week." }),
      r.changes.some((c) => c.trading) ? el("p", { text: "A change to how it trades starts a new run: results from before and after it aren't one experiment." })
        : r.changes.length ? el("p", { text: "None of these changed how the bot trades." }) : null),
    section("Ready for real money?", el("p", { text: r.readiness.headline }),
      el("div", {}, ...r.readiness.lines.map((line) => el("div", { class: "bar-line" },
        el("span", { class: `mark ${line.met ? "met" : "unmet"}`, text: line.met ? "✓" : "–" }),
        el("span", { class: "strong", text: line.label }),
        el("span", { class: "detail", text: line.detail }))))),
    el("footer", { text: "Paper trading only: simulated orders, filled at the ask when buying and the bid when selling, with fees on every fill. No real money is involved, and a result here is no promise of one." }),
  ]);
}

$("week-report").addEventListener("click", () => openReport(state.week));
$("report-back").addEventListener("click", () => show("performance"));
$("report-print").addEventListener("click", () => window.print());
$("report-prev").addEventListener("click", () => {
  const base = new Date(`${state.report.week || todayNY()}T12:00:00Z`);
  base.setUTCDate(base.getUTCDate() - 7);
  openReport(base.toISOString().slice(0, 10));
});
$("report-next").addEventListener("click", () => {
  const base = new Date(`${state.report.week || todayNY()}T12:00:00Z`);
  base.setUTCDate(base.getUTCDate() + 7);
  const next = base.toISOString().slice(0, 10);
  openReport(next >= todayNY() ? null : next);
});

// --- one account: what a single real account following the bot would have made ---

state.acct = { mode: loadSetting("acctMode", "all"), open: loadSetting("acctOpen", 2) };

async function refreshAccount() {
  const { mode, open } = state.acct;
  document.querySelectorAll("#acct-mode button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  document.querySelectorAll("#acct-open button").forEach((b) => b.classList.toggle("active", Number(b.dataset.n) === open));
  const a = await api(`/api/portfolio?mode=${mode}&max_open=${open}`);
  if (state.acct.mode !== mode || state.acct.open !== open) return;
  const n = a.days.length;
  setText("a-pnl", n ? money(a.pnl) : "–", n ? tone(a.pnl) : "");
  $("a-pnl-note").textContent = n ? `over ${plural(n, "day")}` : "";
  setText("a-day", n ? money(a.per_day) : "–", n ? tone(a.per_day) : "");
  $("a-day-note").textContent = n ? `best ${money(a.best_day)} · worst ${money(a.worst_day)}` : "";
  $("a-green").textContent = n ? `${a.green_days} of ${n}` : "–";
  $("a-green-note").textContent = n ? "days that made money" : "";
  setText("a-dd", n ? money(-a.max_drawdown) : "–", n && a.max_drawdown ? "loss" : "");
  $("a-taken").textContent = n ? a.taken.toLocaleString("en-US") : "–";
  $("a-taken-note").textContent = n ? `skipped ${a.same_option} same option · ${a.full} full · ${a.loss_limit} past the limit` : "";
  if (n) barChart($("acct-chart"), a.days.map((d) => ({
    label: longDay(d.day, { month: "numeric", day: "numeric" }), value: d.pnl,
    note: `${plural(d.taken, "trade")}, following ${plural(d.followed, "strategy", "strategies")}`,
  })));
  else $("acct-chart").replaceChildren();
  $("acct-note").textContent = n
    ? `The same strategies, each in an account of its own, made ${money(a.separately)}: a total no one account could have traded.${a.estimated_holds ? ` (${plural(a.estimated_holds, "trade")} saved before closes were recorded assumed a 10-minute hold.)` : ""}`
    : "No backtested trades yet: they're saved each night after the close.";
}

document.querySelectorAll("#acct-mode button").forEach((b) => b.addEventListener("click", () => {
  state.acct.mode = b.dataset.mode;
  saveSetting("acctMode", state.acct.mode);
  refreshAccount().catch(console.error);
}));
document.querySelectorAll("#acct-open button").forEach((b) => b.addEventListener("click", () => {
  state.acct.open = Number(b.dataset.n);
  saveSetting("acctOpen", state.acct.open);
  refreshAccount().catch(console.error);
}));

const RECON_ROWS = 10;

async function refreshReconcile() {
  const r = await api("/api/reconcile");
  const skipped = r.days.filter((d) => !d.comparable).length;
  const not = skipped ? ` ${plural(skipped, "day")} not compared: the trading code changed while the bot was running, so the backtest ran newer code.` : "";
  if (!r.compared_days) {
    $("recon-summary").textContent = `Nothing compared yet: each night's check needs a day the paper trader ran the same trading code as the backtest.${not}`;
    $("recon-table").classList.add("hidden");
    return;
  }
  const verdict = r.drifting.length
    ? ` Live is doing worse than the backtest for ${plural(r.drifting.length, "strategy", "strategies")} (flagged): their backtest results are too rosy.`
    : Math.abs(r.diff) < 10 * r.compared_days ? " They agree: the backtests are trustworthy so far." : "";
  const matched = r.matched ? ` ${plural(r.matched, "trade")} were in both (${Math.round(r.match_rate * 100)}%), live ${money(r.per_matched_trade)} a trade against the backtest.` : "";
  $("recon-summary").textContent = `Over ${plural(r.compared_days, "compared day")}: live ${money(r.live)}, backtest ${money(r.backtest)}, a difference of ${money(r.diff)}.${matched}${verdict}${not}`;
  const rows = state.allRecon ? r.strategies : r.strategies.slice(0, RECON_ROWS);
  fill($("recon-rows"), rows.map((s) => {
    const row = el("tr", { class: "clickable", title: `Open ${s.name}` },
      el("td", {}, el("span", { class: "strong", text: s.name }), s.drifting ? el("span", { class: "flag", text: "drifting" }) : null),
      el("td", { class: "num", text: s.days }),
      el("td", { class: `num ${tone(s.live)}`, text: money(s.live) }),
      el("td", { class: `num ${tone(s.backtest)}`, text: money(s.backtest) }),
      el("td", { class: `num strong ${tone(s.diff)}`, text: money(s.diff) }),
      el("td", { class: "num", text: s.live_trades ? `${s.matched} of ${s.live_trades}` : "–" }),
      el("td", { class: "muted", text: s.only_live || s.only_backtest ? `${s.only_live} live, ${s.only_backtest} backtest` : "" }),
    );
    row.addEventListener("click", () => show("strategy", s.name));
    return row;
  }));
  if (r.strategies.length > RECON_ROWS) {
    const toggle = el("button", { class: "link-button muted-link", text: state.allRecon ? `Show the ${RECON_ROWS} furthest apart` : `Show all ${r.strategies.length}` });
    toggle.addEventListener("click", () => { state.allRecon = !state.allRecon; refreshReconcile(); });
    $("recon-rows").append(el("tr", { class: "more-row" }, el("td", { colspan: "7" }, toggle)));
  }
  $("recon-table").classList.remove("hidden");
}

const COST_ROWS = 10;

async function refreshCosts() {
  const chosen = $("perf-strategy").value;
  const c = await api(`/api/costs${chosen ? `?strategy=${encodeURIComponent(chosen)}` : ""}`);
  if ($("perf-strategy").value !== chosen) return;
  const t = c.total;
  const TERMS = { "At the midpoint": "midpoint", "The spread": "spread", Fees: "fees" };
  const stat = (label, value, note, cls = "") => el("div", { class: "stat" }, el("div", { class: "stat-label", text: label, "data-term": TERMS[label] }),
    el("div", { class: `stat-value ${cls}`, text: value }), note ? el("div", { class: "stat-note", text: note }) : null);
  if (!t.trades) {
    $("costs-flow").replaceChildren();
    $("costs-summary").textContent = "Nothing yet: each finished day's paper trades are priced against the recorded quotes after the close.";
    for (const id of ["costs-table", "costs-by", "costs-by-note", "costs-greeks", "costs-greeks-note"]) $(id).classList.add("hidden");
    return;
  }
  fill($("costs-flow"), [
    stat("At the midpoint", money(t.mid), `${money(t.mid_per_trade)} a trade`, tone(t.mid)),
    stat("The spread", money(-t.spread), `${money(-t.spread / t.trades)} a trade`, t.spread ? "loss" : ""),
    stat("Fees", money(-t.fees), `${money(-t.fees / t.trades)} a trade`, t.fees ? "loss" : ""),
    stat("Net", money(t.net), `${plural(t.trades, "trade")}`, tone(t.net)),
  ]);
  const share = t.net < 0 ? Math.min(1, (t.spread + t.fees) / -t.net) : null;
  const verdict = t.mid > 0 && t.net < 0
    ? " The ideas made money; the costs took it all."
    : t.mid <= 0 && share != null ? ` Costs are ${Math.round(share * 100)}% of the loss; the ideas themselves lost ${dollars(-t.mid)}.` : "";
  const many = c.strategies.length > 1;
  const counts = many ? ` ${c.green_at_mid} of ${plural(c.strategies.length, "strategy", "strategies")} were green at the midpoint, ${c.green_net} after costs.` : "";
  const check = t.off_quote || t.unquoted ? ` Check: ${plural(t.off_quote, "fill")} outside the recorded quote, ${t.unquoted} without one.` : "";
  $("costs-summary").textContent = `Costs average ${dollars(t.cost_per_trade)} a trade.${verdict}${counts}${check} Finished days only; today's trades join after the close.`;
  const rows = state.allCosts ? c.strategies : c.strategies.slice(0, COST_ROWS);
  fill($("costs-rows"), rows.map((s) => {
    const eaten = s.mid > 0 && s.net < 0;
    const row = el("tr", { class: "clickable", title: `Open ${s.name}` },
      el("td", {}, el("span", { class: "strong", text: s.name }), eaten ? el("span", { class: "flag", text: "costs made it red", title: "Green at the midpoint, red after the spread and fees" }) : null),
      el("td", { class: "num", text: s.trades }),
      el("td", { class: `num ${tone(s.mid)}`, text: money(s.mid) }),
      el("td", { class: "num muted", text: money(-s.spread) }),
      el("td", { class: "num muted", text: money(-s.fees) }),
      el("td", { class: `num strong ${tone(s.net)}`, text: money(s.net) }),
      el("td", { class: "num", text: money(-s.cost_per_trade) }),
    );
    row.addEventListener("click", () => show("strategy", s.name));
    return row;
  }));
  if (c.strategies.length > COST_ROWS) {
    const toggle = el("button", { class: "link-button muted-link", text: state.allCosts ? `Show the top ${COST_ROWS}` : `Show all ${c.strategies.length}` });
    toggle.addEventListener("click", () => { state.allCosts = !state.allCosts; refreshCosts().catch(console.error); });
    $("costs-rows").append(el("tr", { class: "more-row" }, el("td", { colspan: "7" }, toggle)));
  }
  $("costs-table").classList.remove("hidden");
  drawCostsBy(c);
  drawGreeks(c);
}

// Each trade's result at the midpoint split by the Greeks, by style, then the same trades'
// spread, fees and net: every dollar accounted for (costs.py's greek_split).
const GREEK_ROWS = [
  ["delta", "Direction (delta)", "greeks", "What SPY's move the trade's way made it, at the option's delta"],
  ["gamma", "Size of the moves (gamma)", "greeks", "What the option's curve added beyond delta: a bigger move pays more than in proportion"],
  ["time", "Time decay (theta)", "greeks", "What the option lost to time passing"],
  ["vol", "Volatility (vega)", "implied-volatility", "What changes in the option's implied volatility did"],
  ["other", "Other", null, "The recorded quotes' own steps, apart from the model's"],
  ["mid", "At the midpoint", "midpoint", "What the parts add up to: the result before any cost"],
  ["spread", "Spread", "spread", "Crossing from the midpoint to the bid or ask, in and out"],
  ["fees", "Fees", "fees", "Commissions and exchange fees"],
  ["net", "Net", null, "After everything"],
];

function drawGreeks(c) {
  const groups = c.greeks || [];
  for (const id of ["costs-greeks", "costs-greeks-note"]) $(id).classList.toggle("hidden", !groups.length);
  if (!groups.length) return;
  fill($("costs-greeks-head"), [el("th", { text: "By the Greeks, a trade", "data-term": "greek-split" }),
    ...groups.map((g) => el("th", { class: "num", text: g.label }))]);
  fill($("costs-greeks-rows"), [
    ...GREEK_ROWS.map(([key, label, term, title]) => {
      const total = key === "mid" || key === "net";
      return el("tr", { title },
        el("td", { class: total ? "strong" : null }, el("span", { text: label, "data-term": term })),
        ...groups.map((g) => {
          const v = key === "spread" || key === "fees" ? -g.per_trade[key] : g.per_trade[key];
          return el("td", { class: `num ${total ? "strong" : ""} ${tone(v)}`, text: money(v) });
        }));
    }),
    el("tr", {}, el("td", { class: "muted", text: "Trades" }),
      ...groups.map((g) => el("td", { class: "num muted", text: g.trades.toLocaleString("en-US") }))),
  ]);
  $("costs-greeks-note").textContent = "Averages for one trade, worked out minute by minute from each trade's own option and SPY's recorded prices: direction is what SPY's move the trade's way made at the option's delta; the size of the moves, what the option's curve added beyond that; time decay, what time took; volatility, what changes in the option's implied volatility did. They add up to the result at the midpoint, and the spread and fees take it to the net. A spread sells options as well as buying them, so its time decay comes in and bigger moves go against it. \"All\" counts strategies no longer on the list too.";
}

// The same costs weigh most where a trade moves least: a trade's averages by the option's
// price going in, and by how long it was held.
function drawCostsBy(c) {
  const shown = c.by.price.length + c.by.hold.length > 0;
  $("costs-by").classList.toggle("hidden", !shown);
  $("costs-by-note").classList.toggle("hidden", !shown);
  if (!shown) return;
  const row = (g) => {
    const few = g.trades < c.few;
    return el("tr", { class: few ? "few" : null, title: few ? `Under ${c.few} trades: too few to read much into` : null },
      el("td", { class: "strong", text: g.label[0].toUpperCase() + g.label.slice(1) }),
      el("td", { class: "num", text: g.trades.toLocaleString("en-US") }),
      el("td", { class: `num ${tone(g.mid_per_trade)}`, text: money(g.mid_per_trade) }),
      el("td", { class: `num strong ${tone(g.net_per_trade)}`, text: money(g.net_per_trade) }),
      el("td", { class: "num", text: g.cost_share == null ? "–" : `${Math.round(g.cost_share * 100)}%` }),
    );
  };
  fill($("costs-price-rows"), c.by.price.map(row));
  fill($("costs-hold-rows"), c.by.hold.map(row));
  $("costs-by-note").textContent = `Averages for one trade. Costs are much the same for every trade (about ${dollars(c.total.cost_per_trade)}), so they weigh most where a trade moves least: "Costs take" sets them against how far a trade's result at the midpoint was from zero. An option's price is known going in, so it's a setting that can be tested (the strike in the backtest lab). How long a trade was held is a result, not a choice: one stopped out within a minute is a loser by definition, so that table describes and doesn't advise; exits are tested in the exit lab. Groups under ${c.few} trades are grayed.`;
}

// Ready for real money? The bar's lines (set before the results), and the owner's own limits.
const READY_LOOK = { true: ["ok", "check"], false: ["wait", "clock"], null: ["none", "dash"] };

function drawReady(r) {
  const set = new Date(`${r.set_on}T12:00:00`).toLocaleDateString("en-US", { month: "long", day: "numeric" });
  $("ready-sub").textContent = `Every line must hold. The bar was set on ${set}, before the results, so a lucky run can't move it.`;
  const pill = $("ready-pill");
  pill.className = `ready-pill ${r.ready ? "ok" : ""}`;
  pill.replaceChildren(icon(r.ready ? "check" : "clock"), r.ready ? "Ready" : `${r.met} of ${r.of} hold`);
  fill($("ready-lines"), r.lines.map((line) => {
    const [level, shape] = READY_LOOK[String(line.met)];
    return el("li", { class: level }, icon(shape), el("span", { class: "label", text: line.label }),
      el("span", { class: "detail", text: line.detail }));
  }));
  const kept = r.limits, unset = kept.starting_money == null;
  for (const [id, key] of [["ready-money", "starting_money"], ["ready-loss", "max_loss"]]) {
    const field = $(id);
    if (document.activeElement !== field) field.value = unset ? "" : kept[key];
    field.placeholder = r.suggested[key];
  }
  drawAhead(r.ahead);
  const whole = (x) => `$${Math.round(x).toLocaleString("en-US")}`;
  if (!state.readySaved) $("ready-note").textContent = unset
    ? `Yours to choose: ${whole(r.suggested.starting_money)} and ${whole(r.suggested.max_loss)} are only a suggestion.` : "";
}

// What the app is waiting for, soonest first: the same counts as the bar, read forwards.
function drawAhead(a) {
  const shown = a && a.waiting.length > 0;
  $("ahead-card").classList.toggle("hidden", !shown);
  if (!shown) return;
  fill($("ahead-rows"), a.waiting.map((w) => {
    const days = Math.round((Date.parse(`${w.on}T12:00:00Z`) - Date.parse(`${a.today}T12:00:00Z`)) / 86400000);
    const soon = days <= 0 ? "today" : days === 1 ? "tomorrow" : days < 7 ? `in ${days} days` : "";
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: longDay(w.on, { weekday: "short", month: "short", day: "numeric" }) }),
        soon ? el("span", { class: "why", text: soon }) : null),
      el("td", {}, el("span", { class: "what", text: w.label }), el("span", { class: "why", text: w.detail })),
      el("td", { class: "num muted", text: w.need == null ? "" : `${w.have} of ${w.need}` }),
    );
  }));
  const note = $("ahead-note");
  note.classList.toggle("hidden", !a.reached.length);
  note.textContent = a.reached.length ? `Already there: ${a.reached.map((x) => x[0].toLowerCase() + x.slice(1)).join("; ")}.` : "";
}

async function refreshReady() {
  drawReady(await api("/api/readiness"));
}

$("ready-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const note = $("ready-note");
  try {
    const r = await post("/api/readiness", {
      starting_money: Number($("ready-money").value), max_loss: Number($("ready-loss").value),
    });
    state.readySaved = true;
    drawReady(r);
    note.textContent = "Saved.";
  } catch (error) {
    note.textContent = `Not saved: ${error.message}.`;
  }
});

async function refreshPerformance() {
  refreshReady().catch((error) => console.error("ready for real money", error));
  refreshCosts().catch((error) => console.error("the costs", error));
  refreshIdeas().catch((error) => console.error("the cheaper ways", error));
  refreshReal().catch((error) => console.error("the real prices", error));
  refreshReconcile().catch((error) => console.error("live against the backtest", error));
  refreshAccount().catch((error) => console.error("one account", error));
  refreshWeek().catch((error) => console.error("the week", error));
  const chosen = $("perf-strategy").value;
  if (state.perfRun === undefined) state.perfRun = loadSetting("perfRun", false);
  const asked = new URLSearchParams({ ...(chosen ? { strategy: chosen } : {}), ...(state.perfRun ? { run: "true" } : {}) }).toString();
  const p = await api(`/api/performance${asked ? `?${asked}` : ""}`);
  state.perf = p;
  const select = $("perf-strategy");
  const listed = chosen && !p.strategies.includes(chosen) ? [...p.strategies, chosen] : p.strategies;
  if (select.options.length !== listed.length + 1) {
    select.replaceChildren(el("option", { value: "", text: "Every strategy" }),
      ...listed.map((n) => el("option", { value: n, text: n })));  // one without trades stays chosen
    select.value = chosen;
  }
  drawPerformance(p);
}

// The day trades re-tested two cheaper ways each night (cost_ideas.py), against as they trade now
const IDEA_VERDICTS = { helps: "Helps, beyond luck", hurts: "Hurts, beyond luck", unclear: "Within luck", "too early": "Too early to judge" };

async function refreshIdeas() {
  const s = await api("/api/cost-ideas");
  const any = Boolean(s && s.ways.some((w) => w.days));
  $("ideas-card").classList.toggle("hidden", !any);
  if (!any) return;
  $("ideas-sub").textContent = `The ${s.strategies} day trades backtested two cheaper ways on every scored day, each set against how they trade now, day by day`;
  fill($("ideas-rows"), s.ways.map((w) => {
    const judged = w.verdict === "helps" || w.verdict === "hurts";
    return el("tr", {},
      el("td", { class: "strong", text: w.label }),
      el("td", { class: "num", text: String(w.days) }),
      el("td", { class: "num", text: `${w.trades} (now ${w.trades_now})` }),
      el("td", { class: `num ${judged ? `strong ${tone(w.per_day)}` : ""}`, text: w.per_day == null ? "–" : money(w.per_day),
        title: w.low == null ? null : `The range of its average day: ${money(w.low)} to ${money(w.high)}` }),
      el("td", { class: "num", text: `${w.better} / ${w.worse}` }),
      el("td", { class: judged ? "" : "muted", text: IDEA_VERDICTS[w.verdict] }),
    );
  }));
  const days = Math.max(...s.ways.map((w) => w.days));
  const fresh = s.ways.filter((w) => w.fresh.days).map((w) => `${w.label.toLowerCase()} ${money(w.fresh.per_day)} a day, better on ${w.fresh.better} of ${w.fresh.days}`);
  const since = longDay(s.fresh_from, { month: "short", day: "numeric" });
  const d = s.decision;
  const decided = !d
    ? `You decided on Oct 29: if buying at the midpoint helps when it's judged, it switches on for the day trades by itself from the next trading day; otherwise it stays off. One strike in the money stays your call.`
    : d.since
      ? `Judged on ${longDay(d.judged, { month: "short", day: "numeric" })}: buying at the midpoint helps, so the day trades buy at the midpoint from ${longDay(d.since, { month: "short", day: "numeric" })}, as you asked. Its row counts only the days before.`
      : `Judged on ${longDay(d.judged, { month: "short", day: "numeric" })}: buying at the midpoint was ${IDEA_VERDICTS[d.verdict].toLowerCase()}, so it stays off. One strike in the money stays your call.`;
  $("ideas-note").textContent = `Buying at the midpoint is a limit order that fills only if a seller comes down to it, so some entries are missed. One strike in the money costs more but moves more with SPY, against the same fees. The rule was fixed before these days: judged once ${s.judge_days} days are in (${Math.max(0, s.judge_days - days)} to go), and it "helps" only if even the cautious end of its range is a gain, allowing for both ways tried. ${fresh.length ? `Since ${since}, days no one had seen when the ideas were chosen: ${fresh.join("; ")}.` : `Days from ${since} on, which no one had seen when the ideas were chosen, are counted apart too.`} ${decided}`;
}

// The strategies over the years at real option prices (real_prices.py), as the evening run kept it
const REAL_GROUPS = { "every option buyer": "Every option buyer", scalp: "Scalps", day: "Day trades", spread: "Credit spreads" };
const REAL_VARIANTS = { "half stop": "Stop at half its distance", breakeven: "Stop to the entry at +½ risk", both: "Both" };

async function refreshReal() {
  const s = await api("/api/real-prices");
  const any = Boolean(s && s.days);
  $("real-card").classList.toggle("hidden", !any);
  if (!any) return;
  const span = `${longDay(s.first, { month: "short", year: "numeric" })} to ${longDay(s.last, { month: "short", day: "numeric", year: "numeric" })}`;
  $("real-sub").textContent = `${plural(s.days, "day")}, ${span}: the strategies the history can follow and the credit spreads, through the bot's own engine at the options' real bid and ask, each with its own exits`;
  const styles = s.styles || {};
  fill($("real-rows"), Object.keys(REAL_GROUPS).filter((g) => styles[g]).map((g) => {
    const r = styles[g];
    return el("tr", {},
      el("td", { class: "strong", text: REAL_GROUPS[g] }),
      el("td", { class: "num", text: String(r.strategies) }),
      el("td", { class: "num", text: r.trades.toLocaleString() }),
      el("td", { class: `num ${tone(r.per_trade)}`, text: r.per_trade == null ? "–" : money(r.per_trade) }),
      el("td", { class: `num strong ${tone(r.per_day)}`, text: money(r.per_day) }),
      el("td", { class: "num", text: `${Math.round(r.green * 100)}%` }),
      el("td", { class: "num loss", text: money(r.worst) }),
    );
  }));
  const buyers = styles["every option buyer"];
  const variants = buyers && buyers.variants ? buyers.variants : {};
  fill($("real-variant-rows"), Object.keys(REAL_VARIANTS).filter((v) => variants[v]).map((v) => {
    const r = variants[v];
    const judged = r.verdict === "helps" || r.verdict === "hurts";
    return el("tr", {},
      el("td", { class: "strong", text: REAL_VARIANTS[v] }),
      el("td", { class: `num ${judged ? `strong ${tone(r.per_day)}` : ""}`, text: money(r.per_day),
        title: r.low == null ? null : `The range of its average day: ${money(r.low)} to ${money(r.high)}` }),
      el("td", { class: "num", text: `${r.better} / ${r.worse}` }),
      el("td", { class: "num", text: `${Math.round(r.green * 100)}%` }),
      el("td", { class: judged ? "" : "muted", text: IDEA_VERDICTS[r.verdict] }),
    );
  }));
  const notes = [s.said];
  const f = s.fidelity;
  if (f && f.days) notes.push(`Checked first on the ${f.days} days the bot recorded every quote: the same strategies replayed from the recording made ${money(f.recorded_per_trade)} a trade, and by the minute ${money(f.minute_per_trade)}; the two agreed on whether a day was up or down ${Math.round(f.same_sign_days * 100)}% of the time.`);
  const est = s.estimate || {};
  const years = Object.keys(est).filter((y) => est[y].estimate_per_trade != null && est[y].real_per_trade != null);
  if (years.length) notes.push(`What the history's estimates said a trade made, against the real prices: ${years.map((y) => `${y} ${money(est[y].estimate_per_trade)} estimated, ${money(est[y].real_per_trade)} real`).join("; ")}.`);
  const h = s.holdout;
  if (h && h.days) notes.push(`The kept-apart years (2020-2022, ${plural(h.days, "day")}): ${h.said}`);
  notes.push("A strategy \"makes money\" only if even the cautious end of its average day is a gain, allowing for every strategy and way tried, and both halves of its days were up: the rule was set before any day was replayed. It changes no trade.");
  $("real-note").textContent = notes.join(" ");
}

function hourLabel(h) {
  const twelve = (x) => ((x + 11) % 12) + 1;
  return `${twelve(h)}–${twelve(h + 1)}`;
}

function drawPerformance(p) {
  if (!p) return;
  const days = p.days.length;
  // Every day, or only the run now on (the days since the trading code last changed)
  const run = p.run || { on: false, changes: 0 };
  $("perf-run-row").classList.toggle("hidden", !run.changes);
  if (run.changes) {
    const since = longDay(run.since, { weekday: "long", month: "short", day: "numeric" });
    $("perf-run").querySelectorAll("button").forEach((b) => b.classList.toggle("active", (b.dataset.run === "run") === run.on));
    $("perf-run-note").textContent = run.on
      ? `Only the ${plural(run.days, "day")} since ${since}, when the trading code last changed: one run, under one code.`
      : `Days from before ${since} ran different trading code: "This run" leaves them out.`;
  }
  $("perf-sub").textContent = run.on
    ? `This run's paper trades, after fees · ${plural(days, "day")} since ${longDay(run.since, { month: "short", day: "numeric" })}`
    : days
      ? `Every paper trade, after fees · ${plural(days, "day")} since ${longDay(p.days[0].day, { month: "short", day: "numeric" })}`
      : "No paper trades yet: they show up after the bot's first trading day.";
  setText("p-pnl", p.trades ? money(p.pnl) : "–", p.trades ? tone(p.pnl) : "");
  $("p-pnl-note").textContent = p.trades ? `${plural(p.trades, "trade")} over ${plural(days, "day")}` : "";
  $("p-win").textContent = p.win_rate == null ? "–" : `${Math.round(p.win_rate * 100)}%`;
  $("p-win-note").textContent = p.trades
    ? `Avg win ${p.avg_win == null ? "–" : money(p.avg_win)} · avg loss ${p.avg_loss == null ? "–" : money(p.avg_loss)}` : "";
  $("p-pf").textContent = p.profit_factor == null ? "–" : p.profit_factor.toFixed(2);
  $("p-pf-note").textContent = p.profit_factor == null
    ? (p.trades ? "No losing trades yet" : "")
    : p.profit_factor >= 1 ? "Made more than it lost" : `Won $${p.profit_factor.toFixed(2)} per $1 lost`;
  setText("p-dd", p.trades ? money(-p.max_drawdown) : "–", p.max_drawdown ? "loss" : "");
  const best = p.days.reduce((a, d) => (!a || d.pnl > a.pnl ? d : a), null);
  const worst = p.days.reduce((a, d) => (!a || d.pnl < a.pnl ? d : a), null);
  $("p-dd-note").textContent = best ? `Best day ${money(best.pnl)} · worst ${money(worst.pnl)}` : "";

  const stat = (label, value, note, cls = "") => el("div", { class: "stat" }, el("div", { class: "stat-label", text: label }),
    el("div", { class: `stat-value ${cls}`, text: value }), note ? el("div", { class: "stat-note", text: note }) : null);
  const green = p.days.filter((d) => d.pnl > 0).length;
  fill($("p-stats"), [
    stat("Per trade", p.expectancy == null ? "–" : money(p.expectancy), "average, after fees", p.expectancy == null ? "" : tone(p.expectancy)),
    stat("Average hold", p.minutes == null ? "–" : `${p.minutes} min`, ""),
    stat("Trades a day", days ? (p.trades / days).toFixed(1) : "–", ""),
    stat("Green days", days ? `${green} of ${days}` : "–", "days that made money"),
    stat("Sharpe ratio", p.sharpe == null ? "–" : p.sharpe.toFixed(2), p.sharpe == null ? "needs 5+ days" : "from daily P&L, yearly"),
    stat("Strategies", String(p.by_strategy.length), "with trades"),
  ]);

  // Equity curve
  const empty = !p.equity.length;
  $("p-equity-empty").classList.toggle("hidden", !empty);
  $("p-equity").classList.toggle("hidden", empty);
  if (!perfChart) {
    perfChart = makeChart($("p-equity"), {
      localization: { priceFormatter: money, timeFormatter: clock12 },
      timeScale: { timeVisible: true, secondsVisible: false, tickMarkFormatter: tickLabel },
    });
    perfSeries = perfChart.addBaselineSeries({ baseValue: { type: "price", price: 0 }, lineWidth: 2, priceLineVisible: false });
  }
  paintBaseline(perfSeries);
  perfSeries.setData(p.equity);
  perfChart.timeScale().fitContent();
  const seen = perfChart.timeScale().getVisibleLogicalRange();  // a little room on the left:
  if (seen) perfChart.timeScale().setVisibleLogicalRange({ from: seen.from - (seen.to - seen.from) * 0.035, to: seen.to });  // its first date isn't cut off
  // Where the trading code changed: results on either side of a mark aren't one run
  const marks = p.code_changes || [];
  perfSeries.setMarkers(marks.map((m) => ({ time: m.time, position: "aboveBar", shape: "square", color: css("--text-secondary") })));
  const note = $("p-equity-note");
  note.classList.toggle("hidden", p.days.length < 2);
  const named = marks.map((m) => longDay(m.day, { month: "short", day: "numeric" }));
  note.textContent = marks.length
    ? `The ${marks.length === 1 ? "square marks the day" : "squares mark the days"} that began with changed trading code (${named.join(", ")}). Results on either side of one aren't one run; What's new lists each change.`
    : "The same trading code ran on every day shown: one run.";

  drawCalendar(p.days);
  const tip = (g) => `${plural(g.trades, "trade")}, ${Math.round(g.win_rate * 100)}% won`;
  barChart($("p-hour"), p.by_hour.map((g) => ({ label: hourLabel(g.hour), value: g.pnl, note: tip(g) })));
  barChart($("p-hold"), p.by_hold.map((g) => ({ label: g.bucket, value: g.pnl, note: tip(g) })));
  barChart($("p-weekday"), p.by_weekday.map((g) => ({ label: g.weekday, value: g.pnl, note: tip(g) })));
  const DIRECTIONS = { call: "Calls", put: "Puts", spread: "Spreads" };
  barChart($("p-direction"), p.by_direction.map((g) => ({ label: DIRECTIONS[g.direction] || g.direction, value: g.pnl, note: tip(g) })));

  fill($("p-strategies"), p.by_strategy.map((g) => {
    const row = el("tr", { class: "clickable", title: `Open ${g.name}` },
      el("td", { class: "strong", text: g.name }),
      el("td", { class: "num", text: g.trades }),
      el("td", { class: "num", text: `${Math.round(g.win_rate * 100)}%` }),
      el("td", { class: "num", text: g.profit_factor == null ? "–" : g.profit_factor.toFixed(2) }),
      el("td", { class: "num", text: `${g.minutes} min` }),
      el("td", { class: `num strong ${tone(g.pnl)}`, text: money(g.pnl) }),
    );
    row.addEventListener("click", () => show("strategy", g.name));
    return row;
  }));
  fill($("p-trades"), p.recent.map((t) => {
    const row = el("tr", { class: "clickable", title: "Replay this trade" },
      el("td", { text: longDay(t.day, { weekday: "short", month: "short", day: "numeric" }) }),
      el("td", {}, time(t.opened), el("span", { class: "muted", text: ` → ${time(t.closed)}` })),
      el("td", { text: t.strategy }),
      el("td", { text: t.option }),
      el("td", { class: "num", text: held(t.minutes) }),
      el("td", { class: `num strong ${tone(t.pnl)}`, text: money(t.pnl) }),
    );
    row.addEventListener("click", () => openReplay(t, p.recent));
    return row;
  }));
}

function paintBaseline(series) {
  const up = css("--up"), down = css("--down");
  series.applyOptions({
    topLineColor: up, topFillColor1: alpha(up, 0.2), topFillColor2: alpha(up, 0.03),
    bottomLineColor: down, bottomFillColor1: alpha(down, 0.03), bottomFillColor2: alpha(down, 0.2),
  });
}

// Each month's trading days (Monday to Friday), colored by that day's P&L.
function drawCalendar(days) {
  const box = $("p-calendar");
  if (!days.length) {
    box.replaceChildren(el("div", { class: "muted", text: "Days show up here once the bot has traded." }));
    return;
  }
  const byDay = new Map(days.map((d) => [d.day, d]));
  const spread = Math.max(1, ...days.map((d) => Math.abs(d.pnl)));
  const neutral = css("--surface-2"), up = css("--up"), down = css("--down");
  const today = todayNY();
  const start = new Date(`${days[0].day.slice(0, 7)}-01T12:00:00Z`);
  const end = new Date(`${(today > days[days.length - 1].day ? today : days[days.length - 1].day).slice(0, 7)}-01T12:00:00Z`);
  const months = [];
  for (const m = new Date(start); m <= end; m.setUTCMonth(m.getUTCMonth() + 1)) {
    const grid = el("div", { class: "month" }, ...["Mon", "Tue", "Wed", "Thu", "Fri"].map((d) => el("div", { class: "dow", text: d })));
    const first = new Date(m);
    const lead = (first.getUTCDay() + 6) % 7;  // Monday = 0
    if (lead < 5) for (let i = 0; i < lead; i++) grid.append(el("div", { class: "day blank" }));
    for (const d = new Date(first); d.getUTCMonth() === first.getUTCMonth(); d.setUTCDate(d.getUTCDate() + 1)) {
      const dow = d.getUTCDay();
      if (dow === 0 || dow === 6) continue;
      const iso = d.toISOString().slice(0, 10);
      const record = byDay.get(iso);
      const cell = el("div", { class: `day ${record ? "traded" : ""} ${iso === today ? "today" : ""}` },
        el("span", { class: "date", text: String(d.getUTCDate()) }),
        record ? el("span", { class: "amount", text: money(record.pnl) }) : null);
      if (record) {
        const t = Math.min(1, Math.abs(record.pnl) / spread), strength = 0.15 + 0.75 * t;
        cell.style.background = mix(neutral, record.pnl >= 0 ? up : down, strength);
        if (strength > 0.55) cell.style.color = "#fff";
        cell.title = `${longDay(iso)}: ${money(record.pnl)} over ${plural(record.trades, "trade")}`;
        if (strength > 0.55) cell.querySelector(".date").style.color = "rgba(255,255,255,.8)";
      }
      grid.append(cell);
    }
    months.push(el("div", {}, el("div", { class: "month-name", text: first.toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" }) }), grid));
  }
  box.replaceChildren(...months);
}

// --- the strategy builder ---

const NEW_SPEC = {
  name: "", description: "", indicators: ["supertrend", "vwap"], candle_minutes: 1, direction: 0,
  hours: null, regime: null, target_r: 2, stop_scale: 1, max_hold_minutes: 20, trail_r: 0,
  max_trades_per_day: 6, strike_offset: 0,
};
state.builder = { editing: null, spec: { ...NEW_SPEC }, catalog: null, lastRun: null };
let builderChart, builderSeries;

const HOURS_NAMES = { open: "First hour", morning: "Morning", "no-lunch": "Skip lunch", afternoon: "Afternoon" };
const REGIME_NAMES = { calm: "Calm days (VIX1D well under VIX9D)", stressed: "Stressed days (VIX1D well over VIX9D)" };

async function openBuilder(name = null) {
  state.builder.catalog = await api("/api/custom");
  state.builder.editing = name;
  const existing = name && state.builder.catalog.strategies.find((s) => s.name === name);
  state.builder.spec = existing ? { ...existing } : { ...NEW_SPEC, indicators: [...NEW_SPEC.indicators] };
  state.builder.lastRun = null;
  $("b-result").classList.add("hidden");
  $("b-status").textContent = "Try it on every recorded day before saving it.";
  show("builder", name);
  renderBuilder();
}

function selectOf(id, options, value, onChange) {
  const select = $(id);
  fill(select, options.map(([v, label]) => el("option", { value: String(v), text: label })));
  select.value = String(value);
  select.onchange = () => onChange(select.value);
}

function renderBuilder() {
  const b = state.builder, spec = b.spec, catalog = b.catalog;
  if (!catalog) return;
  $("builder-title").textContent = b.editing ? `Edit ${b.editing}` : "Build a strategy";
  $("builder-delete").classList.toggle("hidden", !b.editing);
  $("b-name").value = spec.name.replace(/^my-/, "");
  $("b-description").value = spec.description || "";
  const update = () => { describeBuilder(); };

  // Entry: the indicators that must agree
  const chosen = new Set(spec.indicators);
  fill($("b-votes"), catalog.votes.map((v) => {
    const on = chosen.has(v.id);
    const card = el("button", { class: `vote ${on ? "on" : ""}`, "aria-pressed": String(on) },
      el("div", { class: "vote-name", text: v.name }), el("div", { class: "vote-meaning", text: v.meaning }));
    card.disabled = !on && chosen.size >= 5;
    card.addEventListener("click", () => {
      spec.indicators = on ? spec.indicators.filter((x) => x !== v.id) : [...spec.indicators, v.id];
      renderBuilder();
    });
    return card;
  }));
  $("b-count").textContent = `${spec.indicators.length} of 5 chosen`;

  segmentedOf("b-candles", ["1 min", "3 min", "5 min"], [1, 3, 5].indexOf(spec.candle_minutes), (i) => { spec.candle_minutes = [1, 3, 5][i]; renderBuilder(); });
  segmentedOf("b-direction", ["Both", "Calls only", "Puts only"], [0, 1, -1].indexOf(spec.direction), (i) => { spec.direction = [0, 1, -1][i]; renderBuilder(); });
  selectOf("b-hours", [["", "All day"], ...catalog.hours.map((h) => [h, HOURS_NAMES[h] || h])], spec.hours || "", (v) => { spec.hours = v || null; update(); });
  selectOf("b-regime", [["", "Any day"], ...catalog.regimes.map((r) => [r, REGIME_NAMES[r] || r])], spec.regime || "", (v) => { spec.regime = v || null; update(); });
  selectOf("b-trades", [1, 2, 3, 4, 6, 8, 10].map((n) => [n, String(n)]), spec.max_trades_per_day, (v) => { spec.max_trades_per_day = Number(v); update(); });
  selectOf("b-strike", [[-2, "2 out of the money"], [-1, "1 out of the money"], [0, "Nearest SPY"], [1, "1 in the money"], [2, "2 in the money"]], spec.strike_offset, (v) => { spec.strike_offset = Number(v); update(); });
  selectOf("b-target", [[0.5, "0.5 : 1"], [1, "1 : 1"], [1.5, "1.5 : 1"], [2, "2 : 1"], [3, "3 : 1"], [5, "5 : 1"], [100, "No target"]], spec.target_r, (v) => { spec.target_r = Number(v); update(); });
  selectOf("b-stop", [[0.5, "0.5x the swing"], [0.75, "0.75x"], [1, "The swing (1x)"], [1.5, "1.5x"], [2, "2x"]], spec.stop_scale, (v) => { spec.stop_scale = Number(v); update(); });
  selectOf("b-hold", [[5, "5 min"], [10, "10 min"], [20, "20 min"], [30, "30 min"], [60, "1 hour"], [120, "2 hours"], [390, "All day"]], spec.max_hold_minutes, (v) => { spec.max_hold_minutes = Number(v); update(); });
  selectOf("b-trail", [[0, "Off"], [0.5, "0.5 risks behind"], [1, "1 risk behind"], [1.5, "1.5 risks behind"]], spec.trail_r, (v) => { spec.trail_r = Number(v); update(); });
  describeBuilder();
  requestAnimationFrame(reportDragRegions);
}

// The rules in a sentence, as they're chosen.
function describeBuilder() {
  const spec = state.builder.spec, catalog = state.builder.catalog;
  const names = spec.indicators.map((id) => catalog.votes.find((v) => v.id === id).name);
  const agree = !names.length ? "(choose indicators below)" : names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  const side = { 1: "calls only", "-1": "puts only" }[spec.direction] || "calls or puts";
  const hours = spec.hours ? ` in the ${(HOURS_NAMES[spec.hours] || spec.hours).toLowerCase()}` : "";
  const regime = spec.regime ? ` on ${spec.regime} days` : "";
  const target = spec.target_r >= 100 ? "no target" : `a ${spec.target_r} : 1 target`;
  const hold = spec.max_hold_minutes >= 390 ? "the close" : `${spec.max_hold_minutes} minutes`;
  const trail = spec.trail_r ? `, trailing ${spec.trail_r} risks behind` : "";
  $("builder-rules").textContent =
    `Buys ${side}${hours}${regime} the moment ${agree} agree on ${spec.candle_minutes}-minute candles; ` +
    `stop ${spec.stop_scale === 1 ? "past the latest swing" : `${spec.stop_scale}x the swing`}, ${target}${trail}, out by ${hold}.`;
}

function builderSpec() {
  const spec = { ...state.builder.spec };
  const typed = $("b-name").value.trim().toLowerCase().replace(/\s+/g, "-");
  spec.name = typed ? `my-${typed.replace(/^my-/, "")}` : "";
  spec.description = $("b-description").value.trim();
  return spec;
}

$("new-strategy").addEventListener("click", () => openBuilder());
$("builder-back").addEventListener("click", () => show("strategies"));
$("s-edit").addEventListener("click", () => openBuilder(state.strategy));

$("builder-test").addEventListener("click", async () => {
  const button = $("builder-test");
  button.disabled = true;
  button.classList.add("busy");
  $("b-status").textContent = "Backtesting every recorded day…";
  try {
    const spec = builderSpec();
    const r = await post("/api/custom/backtest", { ...spec, name: spec.name || "my-draft" });
    showBuilderRun(r);
    $("b-status").textContent = r.days.length ? `${plural(r.days.length, "recorded day")}, as the bot would have traded them.` : "No recorded days yet.";
  } catch (error) {
    $("b-status").textContent = error.message;
  } finally {
    button.disabled = false;
    button.classList.remove("busy");
  }
});

function showBuilderRun(r) {
  $("b-result").classList.remove("hidden");
  setText("b-pnl", money(r.net_pnl), tone(r.net_pnl));
  const prev = $("b-prev"), last = state.builder.lastRun;
  prev.replaceChildren();
  if (last) {
    const delta = r.net_pnl - last.net_pnl;
    prev.append(el("span", { class: `delta ${tone(delta)}`, text: money(delta) }), " vs. the last try");
  }
  state.builder.lastRun = r;
  $("b-trades-n").textContent = r.trades;
  $("b-win").textContent = r.win_rate == null ? "–" : `${Math.round(r.win_rate * 100)}%`;
  const ratio = r.avg_win != null && r.avg_loss ? r.avg_win / -r.avg_loss : null;
  $("b-wl").textContent = ratio == null ? "–" : `${ratio.toFixed(2)}×`;
  setText("b-dd", r.max_drawdown ? money(-r.max_drawdown) : "$0.00", r.max_drawdown ? "loss" : "");
  if (!builderChart) {
    builderChart = makeChart($("b-equity"), {
      handleScroll: false, handleScale: false, localization: { priceFormatter: money, timeFormatter: clock12 },
      timeScale: { timeVisible: true, secondsVisible: false, tickMarkFormatter: tickLabel },
    });
    builderSeries = builderChart.addBaselineSeries({ baseValue: { type: "price", price: 0 }, lineWidth: 2, priceLineVisible: false });
  }
  paintBaseline(builderSeries);
  builderSeries.setData(r.equity);
  builderChart.timeScale().fitContent();
}

$("builder-save").addEventListener("click", async () => {
  const spec = builderSpec();
  try {
    const saved = await post("/api/custom", { ...spec, replace: state.builder.editing });
    toast(`Saved ${saved.name}. It's scored with the others after each close; check it in the picks to paper trade it.`);
    state.strategies = null;
    await loadStrategies();
    show("strategy", saved.name);
  } catch (error) {
    toast(error.message, "error");
  }
});

$("builder-delete").addEventListener("click", async () => {
  const name = state.builder.editing;
  const ok = await ask({ title: `Delete ${name}?`, body: "Its settings are removed, and it stops trading if it was picked. Its past paper trades stay in the record.", ok: "Delete", danger: true });
  if (!ok) return;
  try {
    const response = await fetch(`/api/custom/${encodeURIComponent(name)}`, { method: "DELETE", headers: { "X-SPY-Bot": "1" } });
    if (!response.ok) throw new Error((await response.json()).detail);
    toast(`Deleted ${name}.`);
    state.strategies = null;
    show("strategies");
  } catch (error) {
    toast(`Couldn't delete it: ${error.message}`, "error");
  }
});

// --- swing trades: the rules over SPY's years, and the swing desk's paper trades ---

const swingDay = (iso) => longDay(iso, { month: "short", day: "numeric" });

// "SPY261120P00760000" -> "Nov 20 $760 put"
function optionName(symbol) {
  const m = /^SPY(\d\d)(\d\d)(\d\d)([CP])(\d{8})$/.exec(symbol || "");
  if (!m) return symbol || "–";
  const strike = Number(m[5]) / 1000;
  return `${swingDay(`20${m[1]}-${m[2]}-${m[3]}`)} $${strike % 1 ? strike.toFixed(1) : strike} ${m[4] === "C" ? "call" : "put"}`;
}

async function refreshSwing() {
  const data = await api("/api/swing");
  drawSwing(data.research, data.desk);
  drawShares(data.shares);
  drawWider(data.wider);
  drawMonthEnd(data.month_end);
}

// 10-year Treasuries held for a month's last three trading days, on paper from December 2026
function drawMonthEnd(m) {
  const v = m && m.verdict;
  const trades = m ? m.trades : [];
  $("sw-month-sub").textContent = !m ? ""
    : v ? `Judged once, on ${longDay(v.judged, { month: "long", day: "numeric", year: "numeric" })}: ${v.verdict}. ${v.words}`
    : `IEF, a fund of 7- to 10-year Treasuries, bought three trading days before a month's last and sold on the last, both at 3:56 PM. Judged once, at its ${m.judge}th month: ${plural(trades.length, "month")} so far.`;
  $("sw-month-empty").classList.toggle("hidden", trades.length > 0);
  $("sw-month-table").classList.toggle("hidden", !trades.length);
  if (m) {
    $("sw-month-next").textContent = m.open
      ? `Bought on paper ${swingDay(m.open.bought.day)} at ${m.open.bought.price.toFixed(2)}, to be sold ${swingDay(m.open.sells)}.`
      : `The next is bought on paper ${swingDay(m.next.buys)} and sold ${swingDay(m.next.sells)}.`;
  }
  const note = (text) => el("span", { class: "flag below", text });
  fill($("sw-month-rows"), trades.slice().reverse().map((t) => el("tr", {},
    el("td", { class: "strong nowrap", text: longDay(`${t.month}-01`, { month: "long", year: "numeric" }) }),
    el("td", { class: "nowrap" }, swingDay(t.bought.day), note(`at ${t.bought.price.toFixed(2)}`)),
    el("td", { class: "nowrap" }, swingDay(t.sold.day), note(`at ${t.sold.price.toFixed(2)}`)),
    el("td", { class: `num strong ${tone(t.pct)}`, text: pct(t.pct) }),
    el("td", { class: `num ${tone(t.dollars)}`, text: money(t.dollars) }),
  )));
}

// The shares desk: nine rules that buy SPY after a fall, kept in $10,000 of shares each
function drawShares(s) {
  const dated = { month: "long", day: "numeric", year: "numeric" };
  const v = s && s.verdict;
  $("sw-shares-empty").classList.toggle("hidden", Boolean(s));
  $("sw-shares-table").classList.toggle("hidden", !s);
  $("sw-shares-sub").textContent = !s ? ""
    : v ? `Judged once, on ${longDay(v.judged, dated)}: ${v.verdict}`
    : `Nine rules that buy SPY after a fall, from ${longDay(s.since, dated)}. Judged once, at its ${s.judge.trades}th trade in at least ${s.judge.bets} weeks or on ${longDay(s.judge.by, dated)}: ${plural(s.closed, "trade")} so far, in ${plural(s.bets, "week")}.`;
  fill($("sw-shares-rows"), (s ? s.rules : []).map((x) => {
    const open = x.open;
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: x.rule }), el("span", { class: "flag", text: x.source })),
      el("td", { class: "num", text: String(x.closed) }),
      el("td", { class: "num", text: x.closed ? String(x.won) : "–" }),
      el("td", { class: `num ${x.closed ? tone(x.pnl) : "muted"}`, text: x.closed ? money(x.pnl) : "–" }),
      el("td", { class: `num ${x.against == null ? "muted" : ""}`, text: x.against == null ? "–" : money(x.against) }),
      el("td", { class: open ? "" : "muted", text: open ? `Bought ${swingDay(open.bought.day)}, ${money(open.pnl)} so far` : "–" }),
    );
  }));
  const held = s && s.held_spy;
  $("sw-shares-note").textContent = !s ? "" : [
    v ? v.words : "",
    held ? `The same $10,000 held in SPY since ${swingDay(held.from)}: ${money(held.pnl)}, what any of this has to beat.` : "",
    "Against chance: what a trade made beyond the same $10,000 bought at 3:55 PM on any day of the record and held as long, with the same costs. SPY rises most years, so anything that buys looks good; what counts is what a rule adds. At the judgment, the trades bought in the same week count as one bet.",
  ].filter(Boolean).join(" ");

  // Every trade, newest first
  const trades = (s ? s.rules.flatMap((x) => x.trades) : []).sort((a, b) => (a.bought.day < b.bought.day ? 1 : a.bought.day > b.bought.day ? -1 : 0));
  $("sw-share-trades-empty").classList.toggle("hidden", trades.length > 0);
  $("sw-share-trades-table").classList.toggle("hidden", !trades.length);
  fill($("sw-share-trade-rows"), trades.map((b) => {
    const note = (text) => el("span", { class: "flag below", text });
    const sold = b.open
      ? el("td", { class: "nowrap" }, "Still held", note(`worth on ${swingDay(b.sold.day)}`))
      : el("td", { class: "nowrap", title: `Held ${plural(b.held, "trading day")}` }, swingDay(b.sold.day), note(`SPY ${b.sold.spy.toFixed(2)}`));
    return el("tr", {},
      el("td", { class: "strong nowrap", text: b.rule }),
      el("td", { class: "nowrap" }, swingDay(b.bought.day), note(`SPY ${b.bought.spy.toFixed(2)}`)),
      el("td", { class: "num", text: String(b.bought.shares) }),
      sold,
      el("td", { class: `num ${tone(b.spy_move)}`, text: pct(b.spy_move) }),
      el("td", { class: `num strong ${tone(b.pnl)}`, text: money(b.pnl), title: b.open ? "Worth its latest 3:55 PM price, if sold then" : `After $${b.fees.toFixed(2)} of fees` }),
      el("td", { class: `num ${b.open || b.against == null ? "muted" : ""}`, text: b.open || b.against == null ? "–" : money(b.against) }),
    );
  }));
}

function drawWider(w) {
  const dated = { month: "long", day: "numeric", year: "numeric" };
  const names = { dips: "the dips", calendar: "the calendar rules" };
  const verdicts = (w && w.verdicts) || {};
  for (const id of ["sw-wider-table", "sw-wider-funds"]) $(id).classList.toggle("hidden", !w);
  $("sw-wider-empty").classList.toggle("hidden", Boolean(w));
  $("sw-wider-sub").textContent = !w ? ""
    : `Thirteen rules in SPY, QQQ, IWM and DIA, $10,000 of shares each, from ${longDay(w.since, dated)}. ${Object.entries(w.families).map(([f, x]) => (verdicts[f]
      ? `${names[f][0].toUpperCase()}${names[f].slice(1)}: judged ${verdicts[f].verdict}.`
      : `${names[f][0].toUpperCase()}${names[f].slice(1)}: ${x.bets} of ${w.judge.bets} bets.`)).join(" ")} Each family is judged once then, or on ${longDay(w.judge.by, dated)}.`;
  const family = (r) => (r.family ? `${names[r.family]} · judged` : "described only");
  fill($("sw-wider-rows"), (w ? w.rules : []).map((x) => el("tr", {},
    el("td", { title: x.source }, el("span", { class: "strong", text: x.rule }), el("span", { class: "flag", text: family(x) })),
    el("td", { class: "num", text: String(x.closed) }),
    el("td", { class: "num", text: x.closed ? String(x.won) : "–" }),
    el("td", { class: `num ${x.closed ? tone(x.pnl) : "muted"}`, text: x.closed ? money(x.pnl) : "–" }),
    el("td", { class: `num ${x.against == null ? "muted" : ""}`, text: x.against == null ? "–" : money(x.against) }),
    el("td", { class: `num ${x.open ? "" : "muted"}`, text: x.open ? String(x.open) : "–" }),
  )));
  fill($("sw-wider-fund-rows"), (w ? w.markets : []).map((m) => {
    const x = w.by_market[m];
    return el("tr", {},
      el("td", { class: "strong", text: m }),
      el("td", { class: "num", text: String(x.closed) }),
      el("td", { class: `num ${x.closed ? tone(x.pnl) : "muted"}`, text: x.closed ? money(x.pnl) : "–" }),
      el("td", { class: `num ${x.against == null ? "muted" : ""}`, text: x.against == null ? "–" : money(x.against) }),
      el("td", { class: `num ${x.held ? tone(x.held.pnl) : "muted"}`, text: x.held ? money(x.held.pnl) : "–" }),
    );
  }));
  $("sw-wider-note").textContent = !w ? "" : [
    ...Object.values(verdicts).map((v) => v.words),
    "Against chance: what a trade made beyond the same $10,000 in the same fund bought (or, for breakout-20's shorts, sold short) at 3:55 PM on any day of the record and held as long, with the same costs. At the judgment, a family's trades open on the same days or bought in the same week count as one bet, whatever the fund or rule.",
  ].join(" ");

  const trades = (w ? w.trades : []).slice().sort((a, b) => (a.bought.day < b.bought.day ? 1 : a.bought.day > b.bought.day ? -1 : 0)).slice(0, 40);
  $("sw-wider-trades-empty").classList.toggle("hidden", trades.length > 0);
  $("sw-wider-trades-table").classList.toggle("hidden", !trades.length);
  fill($("sw-wider-trade-rows"), trades.map((b) => {
    const note = (text) => el("span", { class: "flag below", text });
    const sold = b.open
      ? el("td", { class: "nowrap" }, "Still held", note(`worth on ${swingDay(b.sold.day)}`))
      : el("td", { class: "nowrap", title: `Held ${plural(b.held, "trading day")}` }, swingDay(b.sold.day), note(`at ${b.sold.price.toFixed(2)}`));
    return el("tr", {},
      el("td", { class: "strong nowrap" }, b.rule, note(b.way < 0 ? `${b.market}, sold short` : b.market)),
      el("td", { class: "nowrap" }, swingDay(b.bought.day), note(`at ${b.bought.price.toFixed(2)}`)),
      sold,
      el("td", { class: `num ${tone(b.move)}`, text: pct(b.move) }),
      el("td", { class: `num strong ${tone(b.pnl)}`, text: money(b.pnl), title: b.open ? "Worth its latest 3:55 PM price, if sold then" : `After $${b.fees.toFixed(2)} of fees` }),
      el("td", { class: `num ${b.open || b.against == null ? "muted" : ""}`, text: b.open || b.against == null ? "–" : money(b.against) }),
    );
  }));
}

function drawSwing(r, d) {
  const rules = r ? r.rules : [];
  const ahead = rules.filter((x) => x.informed).length;
  const asOptions = rules.filter((x) => x.option && x.option.informed).length;
  $("sw-beyond").textContent = r ? `${ahead} of ${rules.length}` : "–";
  $("sw-beyond-note").textContent = r ? `on SPY's moves; ${asOptions} as options (an estimate)` : "not tested yet";
  $("sw-closed").textContent = d ? d.closed.toLocaleString("en-US") : "–";
  $("sw-closed-note").textContent = d ? `${d.closed ? `${d.won} won, ` : ""}since ${swingDay(d.since)}` : "";
  $("sw-pnl").textContent = d && d.closed ? money(d.pnl) : "–";
  $("sw-pnl").className = `tile-value ${d && d.closed ? tone(d.pnl) : ""}`;
  $("sw-open").textContent = d ? String(d.open.length) : "–";
  $("sw-open-note").textContent = d && d.open.length ? [...new Set(d.open.map((b) => b.rule))].join(", ") : "none";

  // The desk, rule by rule
  $("sw-desk-empty").classList.toggle("hidden", Boolean(d));
  $("sw-desk-table").classList.toggle("hidden", !d);
  $("sw-desk-sub").textContent = d && d.through
    ? `Each rule's trades from the day the desk took it on, through ${longDay(d.through, { month: "long", day: "numeric" })}`
    : "";
  fill($("sw-desk-rows"), (d ? d.rules : []).map((x) => {
    const won = x.trades.filter((b) => !b.open && b.pnl > 0).length;
    const open = x.open;
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: x.rule }), el("span", { class: "flag", text: x.source })),
      el("td", { class: "nowrap", text: swingDay(x.since) }),
      el("td", { class: "num", text: String(x.closed) }),
      el("td", { class: "num", text: x.closed ? String(won) : "–" }),
      el("td", { class: `num ${x.closed ? tone(x.pnl) : "muted"}`, text: x.closed ? money(x.pnl) : "–" }),
      el("td", { class: open ? "" : "muted", text: open ? `Bought ${swingDay(open.bought.day)}${open.pnl == null ? "" : `, ${money(open.pnl)} so far`}` : "–" }),
    );
  }));

  // Every trade, newest first
  const trades = (d ? d.rules.flatMap((x) => x.trades) : []).sort((a, b) => (a.bought.day < b.bought.day ? 1 : -1));
  $("sw-trades-empty").classList.toggle("hidden", trades.length > 0);
  $("sw-trades-table").classList.toggle("hidden", !trades.length);
  fill($("sw-trade-rows"), trades.map((b) => {
    const note = (text) => el("span", { class: "flag below", text });
    const sold = b.open
      ? el("td", { class: "nowrap" }, "Still held", note(`worth on ${swingDay(b.sold.day)}`))
      : el("td", { class: "nowrap" }, swingDay(b.sold.day), b.sold.early ? note("a week before expiry") : null);
    return el("tr", {},
      el("td", { class: "strong nowrap", text: b.rule }),
      el("td", { class: "nowrap" }, swingDay(b.bought.day), note(`SPY ${b.bought.spy.toFixed(2)}`)),
      el("td", { class: "nowrap", text: optionName(b.bought.symbol) }),
      el("td", { class: "num", text: b.bought.ask == null ? "–" : dollars(b.bought.ask) }),
      sold,
      el("td", { class: "num", text: b.sold.bid == null ? "–" : dollars(b.sold.bid) }),
      el("td", { class: `num ${tone(b.spy_move)}`, text: pct(b.spy_move) }),
      el("td", { class: `num strong ${b.pnl == null ? "muted" : tone(b.pnl)}`, text: b.pnl == null ? "no price" : money(b.pnl), title: b.open ? "Worth at the latest bid, if sold now" : null }),
    );
  }));

  // The rules over the years
  const dated = r ? { month: "short", year: "numeric" } : null;
  $("sw-rules-sub").textContent = r
    ? `${plural(r.days, "trading day")} of SPY (${longDay(r.first, dated)} to ${longDay(r.last, dated)}): each rule's trades against holding as long at random`
    : "Not tested yet: the evening run tests them after the next close.";
  fill($("sw-rule-rows"), rules.map((x) => {
    const o = x.option || {};
    const verdict = x.informed ? "More than luck" : o.informed ? "Within luck; as an option, ahead" : "Within luck";
    const range = (low, fmt) => (low == null ? "" : ` The cautious end of its range: ${fmt(low)}.`);
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: x.rule }), el("span", { class: "flag", text: x.source })),
      el("td", { class: "num", text: x.trades ? `${x.trades} (${x.per_year} a year)` : "0" }),
      el("td", { class: "num", text: x.won == null ? "–" : `${Math.round(x.won * 100)}%` }),
      el("td", { class: `num ${x.informed ? `strong ${tone(x.edge)}` : ""}`, text: x.edge == null ? "–" : pct(x.edge, 2),
        title: x.edge == null ? null : `SPY's move a trade, beyond holding as long at random.${range(x.edge_low, (v) => pct(v, 2))}` }),
      el("td", { class: `num ${o.informed ? `strong ${tone(o.edge)}` : ""}`, text: o.edge == null ? "–" : money(o.edge),
        title: o.edge == null ? null : `A contract, beyond the same option held as long at random (an estimate).${range(o.edge_low, money)}` }),
      el("td", { class: x.informed || o.informed ? "" : "muted", text: verdict }),
    );
  }));
  if (r) {
    const c = r.calibration || {};
    const priced = c.used ? `VIX times ${c.ratio.toFixed(2)}, as measured` : "VIX itself, until the recordings calibrate it";
    $("sw-rules-note").textContent = `SPY rose ${Math.round(r.held_all)}% over these days, so any rule that buys looks good just by holding: what counts is what it adds to holding as long. The bar is raised for ${r.tried} rules, each judged two ways (${r.judged || r.tried * 2} judgments): a result colored here is beyond luck even at the cautious end of its range. As an option: the month-out option nearest SPY's price, priced from ${priced}, less a $${r.spread_used.toFixed(2)} spread a share and $${r.fees.toFixed(2)} of fees. Point at a number for its range.`;
  } else $("sw-rules-note").textContent = "";

  // The estimate's prices against the recorded ones
  const c = r && r.calibration;
  $("sw-cal-text").textContent = !c || c.ratio == null
    ? "Not measured yet: it starts with the first recorded day of month-out options."
    : `Over ${plural(c.days, "recorded day")}, month-out options near SPY's price were priced at ${Math.round(c.ratio * 100)}% of VIX's volatility, so the estimate, which prices them at VIX, makes them ${c.ratio < 1 ? "dearer" : "cheaper"} than they are. ${c.used ? "The estimate above now uses the measured ratio." : `The estimate starts using the ratio once ${c.needed} days stand behind it (${c.needed - c.days} to go); until then it prices at VIX itself.`} The swing desk never estimates: it books every trade at the recorded prices.`;
}

// --- Big & ordinary days: which strategies make money on SPY's biggest days, the rest, both ---

const KIND_GROUPS = [
  { id: "both", title: "Good on both", text: "Made money on SPY's biggest days and on the rest as well. The rarest kind.",
    order: (p) => Math.min(p.ordinary.pnl, p.big.pnl) },
  { id: "big", title: "Good on big days", text: "Made money on the biggest days and lost on the rest: they need SPY to move.",
    order: (p) => p.big.pnl },
  { id: "ordinary", title: "Good on ordinary days", text: "Made money on ordinary days and lost on the biggest ones: they need a calmer day.",
    order: (p) => p.ordinary.pnl },
  { id: "neither", title: "Good on neither", text: "Lost on both kinds of day. The closest to breaking even come first.",
    order: (p) => p.ordinary.pnl + p.big.pnl },
];
const KIND_ROWS = 8;  // rows a group shows before "Show all"
const KIND_TITLE = { ...Object.fromEntries(KIND_GROUPS.map((g) => [g.id, g.title])), few: "Not sorted yet" };
// --- the scanner: stocks with news of their own (scanner.py) ---

const SCAN_KINDS = {
  earnings: "Earnings", guidance: "Guidance", rating: "Analyst ratings", health: "Drugs & trials",
  deal: "Deals", offering: "Share offerings", other: "Other news",
};
state.scan = { data: null, at: 0, day: null, show: loadSetting("scanShow", "all"), kind: "", find: "", open: new Set() };

async function refreshScanner(force = false) {
  // The scanner writes its list every minute while the bot trades: fetched every 30 seconds at most
  if (!force && state.scan.data && Date.now() - state.scan.at < 30 * 1000) return;
  const query = state.scan.day ? `?day=${encodeURIComponent(state.scan.day)}` : "";
  const data = await api(`/api/scanner${query}`);
  const made = (d) => (d && d.list ? d.list.made : null);
  const changed = force || !state.scan.data || made(state.scan.data) !== made(data) || state.scan.data.day !== data.day;
  state.scan.data = data;
  state.scan.at = Date.now();
  if (changed) drawScanner();
}

document.querySelectorAll("#scan-show button").forEach((button) => button.addEventListener("click", () => {
  state.scan.show = button.dataset.show;
  saveSetting("scanShow", state.scan.show);
  if (state.scan.data) drawScanner();
}));
$("scan-search").addEventListener("input", (event) => {
  state.scan.find = event.target.value.trim().toLowerCase();
  if (state.scan.data) drawScanRows();
});
$("scan-day").addEventListener("change", (event) => {
  state.scan.day = event.target.value || null;
  state.scan.open.clear();
  refreshScanner(true).catch((error) => console.error("scanner", error));
});

function scanStatus(data) {
  const list = data.list;
  if (!list) {
    return `Nothing scanned yet. The scanner runs while the bot trades, from ${data.from} to the close, starting with the next trading day. It watches the news and records quotes; it never trades.`;
  }
  const made = new Date(list.made);
  const live = list.day === todayNY() && Date.now() - made.getTime() < 3 * 60 * 1000;
  if (live) return `Live: updated ${time(list.made)}. Every minute while the bot trades it reads the news, these stocks' quotes, and the options nearest the money of the ${data.most} that moved most. It never trades.`;
  if (list.day === todayNY()) return `Last updated ${time(list.made)}: the scanner isn't running now. It runs while the bot trades, from ${data.from} to the close.`;
  return `${longDay(list.day)}, as the scanner left it at ${time(list.made)}. It never trades.`;
}

function drawScanner() {
  const data = state.scan.data;
  const list = data.list;
  document.querySelectorAll("#scan-show button").forEach((b) => b.classList.toggle("active", b.dataset.show === state.scan.show));
  const select = $("scan-day");
  select.replaceChildren(...(data.days.length
    ? data.days.map((d) => el("option", { value: d, text: d === todayNY() ? `Today, ${longDay(d, { month: "short", day: "numeric" })}` : longDay(d, { weekday: "short", month: "short", day: "numeric" }) }))
    : [el("option", { value: "", text: "No days yet" })]));
  select.value = data.day || "";
  select.disabled = !data.days.length;
  $("scan-note").textContent = scanStatus(data);
  const rows = list ? list.stocks : [];
  const jolts = rows.filter((r) => r.jolt);
  const overnight = rows.filter((r) => r.moment === "overnight").length;
  $("scan-watched").textContent = list ? list.stocks_today.toLocaleString("en-US") : "–";
  $("scan-own").textContent = list ? rows.length.toLocaleString("en-US") : "–";
  $("scan-own-note").textContent = list ? `${overnight} before the open, ${rows.length - overnight} in the session` : "";
  $("scan-jolts").textContent = list ? jolts.length.toLocaleString("en-US") : "–";
  $("scan-jolts-note").textContent = `moved ${Math.round(data.jolt.session * 100)}% of a usual day in the session, ${Math.round(data.jolt.overnight * 100)}% overnight`;
  const top = rows.find((r) => r.size != null);
  $("scan-top").textContent = top ? top.symbol : "–";
  $("scan-top-note").textContent = top ? `${top.size.toFixed(1)}× a usual day · ${top.headline}` : "";
  $("scan-top-note").title = top ? top.headline : "";
  drawScanKinds();
  drawScanRows();
  drawScanResearch(data.research);
  $("scan-how").replaceChildren(...[
    "The stocks it watches: every US-listed stock (not funds) that closed at $10 or more and traded at least a million shares a day over the 20 sessions before, about 1,400 of them.",
    "News of their own: a story on Alpaca's news feed (Benzinga's) tagged with that one stock and no other, from the close the session before. A story about several companies isn't anyone's own news.",
    "The kind of news comes from the headline's words: earnings, guidance, an analyst's rating, a drug or trial, a deal, a share offering, or other.",
    "Moved: how far the stock has gone since its first story came out (since the close before, for news before the open), against its usual day's range (its ATR, the average of the last 14 days). A jolt is a quarter of that in the session, or half of it overnight: the moves the research tests.",
    "Call and put: the bid and ask of the options nearest the money in the nearest expiration after today, from tastytrade, recorded every minute for the stocks that moved most. After ThetaData's subscription ends, this recording is the only source of these prices.",
  ].map((t) => el("li", { text: t })));
}

function scanFiltered() {
  const { data, show, kind, find } = state.scan;
  const rows = data.list ? data.list.stocks : [];
  return rows.filter((r) => (show !== "jolts" || r.jolt) && (!kind || r.kind === kind)
    && (!find || r.symbol.toLowerCase().startsWith(find) || r.stories.some((s) => s.headline.toLowerCase().includes(find))));
}

function drawScanKinds() {
  const { data } = state.scan;
  const rows = (data.list ? data.list.stocks : []).filter((r) => state.scan.show !== "jolts" || r.jolt);
  const counts = {};
  for (const r of rows) counts[r.kind] = (counts[r.kind] || 0) + 1;
  if (state.scan.kind && !counts[state.scan.kind]) state.scan.kind = "";
  const chip = (kind, label, n) => {
    const button = el("button", { class: `scan-kind${state.scan.kind === kind ? " active" : ""}`, type: "button", "aria-pressed": state.scan.kind === kind ? "true" : "false" },
      el("span", { text: label }), el("span", { class: "count", text: n.toLocaleString("en-US") }));
    button.addEventListener("click", () => { state.scan.kind = kind; drawScanKinds(); drawScanRows(); });
    return button;
  };
  $("scan-kinds").replaceChildren(chip("", "All", rows.length),
    ...data.kinds.filter((k) => counts[k]).map((k) => chip(k, SCAN_KINDS[k] || k, counts[k])));
  $("scan-kinds").classList.toggle("hidden", !rows.length);
}

function scanOption(o) {
  if (!o || o.bid == null || o.ask == null) return el("span", { class: "muted", text: "–" });
  return el("div", {}, el("div", { class: "scan-option", text: `${o.bid.toFixed(2)}–${o.ask.toFixed(2)}` }),
    el("div", { class: "muted scan-strike", text: `${o.strike} strike` }));
}

function scanMoved(r, scale) {
  if (r.size == null) return el("span", { class: "muted", text: "–" });
  const cell = el("div", { class: "scan-moved" });
  const track = el("div", { class: "scan-track" });
  const bar = el("i", { class: `scan-bar ${r.up ? "up" : "down"}` });
  bar.style.width = `${Math.min(100, (r.size / scale) * 100)}%`;
  const line = el("b", { class: "scan-jolt-line" });
  line.style.left = `${Math.min(100, ((r.moment === "overnight" ? state.scan.data.jolt.overnight : state.scan.data.jolt.session) / scale) * 100)}%`;
  track.append(bar, line);
  const label = el("span", { class: `scan-size${r.jolt ? " jolt" : ""}`, text: `${r.size.toFixed(1)}×` });
  if (r.jolt) label.prepend(icon(r.up ? "up" : "down", "icon scan-jolt-icon"));
  cell.append(track, label);
  cell.title = `${r.size.toFixed(2)} times its usual day's range${r.jolt ? ": a jolt" : ""}`;
  return cell;
}

function drawScanRows() {
  const { data } = state.scan;
  const rows = scanFiltered();
  const all = data.list ? data.list.stocks.length : 0;
  $("scan-list-sub").textContent = data.list
    ? (rows.length === all ? `${plural(all, "stock")}, the farthest moved first` : `${rows.length} of ${plural(all, "stock")}, the farthest moved first`)
    : "";
  const body = $("scan-rows");
  if (!rows.length) {
    const text = !data.list ? "Nothing scanned yet: the first stocks show here once the scanner runs."
      : all ? "No stock matches." : "No stock has had news of its own yet today.";
    body.replaceChildren(el("tr", {}, el("td", { colspan: "8", class: "muted scan-empty", text })));
    return;
  }
  const scale = Math.max(1, ...rows.map((r) => r.size || 0).slice(0, 5));
  const out = [];
  for (const r of rows) {
    const open = state.scan.open.has(r.symbol);
    const when = r.moment === "overnight" ? "before the open" : time(r.published);
    const tr = el("tr", { class: `clickable scan-row${open ? " open" : ""}`, "aria-expanded": open ? "true" : "false" },
      el("td", {}, el("div", { class: "scan-sym", text: r.symbol }), el("div", { class: "muted small", text: when })),
      el("td", { class: "scan-news" },
        el("div", { class: "scan-head" }, el("span", { class: `badge scan-badge kind-${r.kind}`, text: SCAN_KINDS[r.kind] || r.kind }),
          r.count > 1 ? el("span", { class: "muted small", text: `+${r.count - 1} more` }) : null),
        el("div", { class: "scan-headline", text: r.headline, title: r.headline })),
      el("td", { class: "num", text: r.price == null ? "–" : dollars(r.price) }),
      el("td", { class: `num scan-close-col ${tone(r.change)}`, text: r.change == null ? "–" : pct(r.change * 100) }),
      el("td", { class: `num ${tone(r.since_news)}`, text: r.since_news == null ? "–" : pct(r.since_news * 100) }),
      el("td", { class: "scan-moved-col" }, scanMoved(r, scale)),
      el("td", { class: "num scan-option-col" }, scanOption(r.call)),
      el("td", { class: "num scan-option-col" }, scanOption(r.put)));
    tr.addEventListener("click", () => {
      if (state.scan.open.has(r.symbol)) state.scan.open.delete(r.symbol); else state.scan.open.add(r.symbol);
      drawScanRows();
    });
    out.push(tr);
    if (open) {
      const stories = el("ul", { class: "scan-stories" }, ...r.stories.slice().reverse().map((s) => el("li", {},
        el("span", { class: "muted scan-story-time", text: new Date(s.at).toLocaleDateString("en-CA", { timeZone: NY }) === data.list.day ? time(s.at) : `${dayLabel(s.at)} ${time(s.at)}` }),
        el("span", { class: `badge scan-badge kind-${s.kind}`, text: SCAN_KINDS[s.kind] || s.kind }),
        el("span", { text: s.headline }))));
      const facts = [
        `Closed at ${dollars(r.prev_close)} the session before; a usual day's range is ${dollars(r.atr)}.`,
        r.expires && r.call ? `Its options: the ${r.call.strike} strike, expiring ${longDay(r.expires, { weekday: "short", month: "short", day: "numeric" })}.` : "Its options aren't recorded: it isn't among the stocks that moved most, or it has none listed within 45 days.",
      ];
      out.push(el("tr", { class: "scan-detail" }, el("td", { colspan: "8" }, stories, el("p", { class: "muted small scan-facts", text: facts.join(" ") }))));
    }
  }
  body.replaceChildren(...out);
}

function drawScanResearch(r) {
  const box = $("scan-research");
  if (!r) {
    box.replaceChildren(el("p", { class: "muted", text: "Not tested yet. The test is written down before any result (docs/STOCK-NEWS.md): when a stock jolts on news of its own, buy the option nearest the money the jolt's way, or against it, $1,000 a trade at the real bid and ask after fees, and hold it to a stop, a target or 3:55 PM. It's tried on 2023 and 2024 first, at ThetaData's real prices; anything that makes money beyond luck gets one check on 2025 and 2026." }));
    return;
  }
  const best = r.best;
  const verdict = r.finalists.length
    ? `${plural(r.finalists.length, "version")} made money beyond luck on ${r.days} days of 2023 and 2024, and go${r.finalists.length === 1 ? "es" : ""} to the one check on 2025 and 2026.`
    : `None of the ${r.tried} versions made money beyond luck on ${r.days} days of 2023 and 2024, so nothing goes to the check.`;
  const parts = [el("p", { text: verdict })];
  if (best) parts.push(el("p", { class: "muted small", text: `Best by total: ${best.name}, ${money(best.net)} over ${plural(best.trades, "trade")} (${best.per_trade == null ? "–" : money(best.per_trade)} a trade).` }));
  box.replaceChildren(...parts);
}

state.kinds = { data: null, at: 0, span: loadSetting("kindsSpan", "all"), open: {} };

// Whole dollars, always signed: "+$1,302", "−$13,484"
const wholeMoney = (x) => `${x > 0 ? "+" : x < 0 ? "−" : ""}⁠$${Math.abs(Math.round(x)).toLocaleString("en-US")}`;
// A tick's label: "+$5k", "−$500", "$0"
const tickMoney = (x) => (x === 0 ? "$0" : `${x > 0 ? "+" : "−"}$${Math.abs(x) >= 1000 ? `${Math.abs(x) / 1000}k` : Math.abs(x)}`);
const kindDay = (iso) => longDay(iso, { month: "short", day: "numeric" });

async function refreshKinds() {
  // It changes once an evening: fetched when the page opens, then every few minutes at most
  if (state.kinds.data && Date.now() - state.kinds.at < 5 * 60 * 1000) return;
  const data = await api("/api/day-kinds");
  const made = data.summary ? data.summary.made : null;
  const changed = !state.kinds.data || (state.kinds.data.summary ? state.kinds.data.summary.made : null) !== made;
  state.kinds.data = data;
  state.kinds.at = Date.now();
  if (changed) drawKinds();
}

document.querySelectorAll("#kinds-span button").forEach((button) => button.addEventListener("click", () => {
  if (state.kinds.span === button.dataset.span) return;
  state.kinds.span = button.dataset.span;
  saveSetting("kindsSpan", state.kinds.span);
  if (state.kinds.data) drawKinds();
}));
document.querySelectorAll(".kinds-tile").forEach((tile) => tile.addEventListener("click", () => {
  const card = $(`kinds-${tile.dataset.group}`);
  if (card) card.scrollIntoView({ block: "start", behavior: "smooth" });
}));

function drawKinds() {
  const { summary: s, fresh_from: freshFrom } = state.kinds.data;
  const fresh = state.kinds.span === "fresh";
  document.querySelectorAll("#kinds-span button").forEach((b) => b.classList.toggle("active", b.dataset.span === state.kinds.span));
  if (!s) {
    $("kinds-note").textContent = "Not sorted yet: the evening run sorts every strategy after the next close.";
    for (const id of ["days", "n-both", "n-big", "n-ordinary", "n-neither"]) $(`kinds-${id}`).textContent = "–";
    $("kinds-days-note").textContent = "";
    for (const id of ["kinds-map", "kinds-strip"]) $(id).replaceChildren(kindsEmpty("Nothing to show yet", "The evening run fills this in after the next close."));
    for (const id of ["kinds-groups", "kinds-years", "kinds-legend", "kinds-how"]) $(id).replaceChildren();
    $("kinds-map-note").textContent = "";
    $("kinds-few-card").classList.add("hidden");
    return;
  }
  const rows = s.strategies.map((r) => ({ ...r, at: fresh ? r.fresh : r }));
  const counts = fresh ? s.fresh_counts : s.counts;
  const none = fresh && !s.fresh.days;

  // The note, and the tiles
  const cutPct = `${(s.cut * 100).toFixed(2)}%`;
  const older = s.older_code ? ` ${plural(s.older_code, "day is", "days are")} still from the trading code before its latest change; the evening run replays ${s.nightly_most} of them again a night.` : "";
  $("kinds-note").textContent = fresh
    ? `Only the days after ${longDay(s.fresh.after, { month: "long", day: "numeric" })}, which no study has looked at: the honest test of where each strategy belongs. A strategy is sorted once it has ${s.min_trades} trades on each kind of day, so this fills in over months.${older}`
    : `Every strategy, replayed through the bot's own engine on every trading day since January 2023 at the options' real prices, after fees, one contract a trade. A day is big when SPY's range was in the biggest fifth of all of them (at least ${cutPct} this evening). The evening run adds each new day.${older}`;
  $("kinds-days").textContent = fresh ? String(s.fresh.days) : s.days.toLocaleString("en-US");
  $("kinds-days-note").textContent = none
    ? `the first is ${longDay(freshFrom, { weekday: "long", month: "short", day: "numeric" })}`
    : fresh ? `${s.fresh.big_days} big · through ${kindDay(s.through)}`
      : `${s.big_days} big · ${s.first.slice(0, 4)} to ${kindDay(s.through)}`;
  for (const g of KIND_GROUPS) $(`kinds-n-${g.id}`).textContent = none ? "–" : String(counts[g.id]);

  // The map
  const sorted = rows.filter((r) => r.at.group !== "few");
  $("kinds-map-sub").replaceChildren("Each dot is a strategy: across, what it made on ",
    el("span", { "data-term": "day-kinds", text: "ordinary days" }), "; up, what it made on big days");
  drawKindsMap(sorted, none ? kindsEmpty("No new days yet", `The first is ${longDay(freshFrom, { weekday: "long", month: "long", day: "numeric" })}: the evening run adds it after the close.`)
    : !sorted.length ? kindsEmpty("None sorted yet", `A strategy shows here once it has ${s.min_trades} trades on each kind of day.`) : null);
  $("kinds-map-note").textContent = sorted.length && !none
    ? `The scale is squeezed toward the ends so the small results near the middle can be told apart. Point at a dot for its numbers, click it for the strategy's page.${counts.few ? ` ${plural(counts.few, "strategy", "strategies")} with fewer than ${s.min_trades} trades on either kind of day ${counts.few === 1 ? "isn't" : "aren't"} drawn.` : ""}`
    : "";

  // The four groups
  fill($("kinds-groups"), KIND_GROUPS.map((g) => kindsCard(g, rows.filter((r) => r.at.group === g.id), none, freshFrom)));

  // Not sorted yet
  const few = rows.filter((r) => r.at.group === "few").sort((a, b) => a.name.localeCompare(b.name));
  $("kinds-few-card").classList.toggle("hidden", !few.length || none);
  $("kinds-few-sub").textContent = `Fewer than ${s.min_trades} trades on big days or on ordinary days${fresh ? " since the new days began" : ""}: too few to say which kind of day suits them`;
  fill($("kinds-few"), few.map((r) => {
    const n = r.at.ordinary.trades + r.at.big.trades;
    const chip = el("button", { class: "kinds-chip", title: r.description || null },
      el("span", { text: r.name }), el("span", { class: "muted", text: ` ${plural(n, "trade")}` }));
    chip.addEventListener("click", () => show("strategy", r.name));
    return chip;
  }));

  // The days
  drawKindsStrip(s);
  fill($("kinds-legend"), [
    el("span", { class: "key" }, el("i", { class: "swatch big" }), `Big day (${plural(s.big_days, "day")})`),
    el("span", { class: "key" }, el("i", { class: "swatch ordinary" }), `Ordinary day (${plural(s.ordinary_days, "day")})`),
    el("span", { class: "key" }, el("i", { class: "swatch cut" }), `The line: ${cutPct}`),
    s.fresh.days ? el("span", { class: "key" }, el("i", { class: "swatch fresh" }), `New days, after ${kindDay(s.fresh.after)}`) : null,
  ]);
  fill($("kinds-years"), Object.entries(s.by_year).map(([year, n]) => {
    const all = n.big + n.ordinary;
    return el("div", { class: "kinds-year" },
      el("div", { class: "kinds-year-head" }, el("b", { text: year }), el("span", { class: "muted", text: `${n.big} big of ${all}` })),
      el("div", { class: "meter" }, el("i", { style: `width: ${Math.round((n.big / all) * 100)}%` })));
  }));

  // How to read it
  const beyond = rows.filter((r) => r.at.group !== "few" && (r.at.ordinary.luck === "helps" || r.at.big.luck === "helps")).length;
  fill($("kinds-how"), [
    `A big day is one where SPY's high and low were furthest apart, against its open: the biggest fifth of every day here (${plural(s.big_days, "day")} of ${s.days.toLocaleString("en-US")}). The line moves a little as days come.`,
    "That's known only after the close. So this sorts the past and can't say which strategy to trade tomorrow. The nearest thing to telling ahead is the 9:45 big-day flag on Today's day odds card, right about 7 times in 10.",
    `A strategy is good on a kind of day when its trades on those days made money in total, after fees. With ${rows.length} strategies, some land in every group by chance, so a small total says little. ${beyond ? `${plural(beyond, "strategy", "strategies")} made money beyond luck on one kind of day.` : "None made money beyond luck on either kind of day."} A number in bold was beyond luck (point at it for its trades).`,
    `Every day through ${longDay(s.fresh.after, { month: "long", day: "numeric", year: "numeric" })} has been looked at many times in the research, so those places are descriptions. "New days" counts only the days after it, which nothing has been chosen on: that's where a place is earned.`,
    "Each day trades the exits each strategy had then: through November 13 the ones in force that day, after it the ones the paper trader used. Nothing here changes a trade.",
  ].map((text) => el("li", { text })));
}

function kindsEmpty(title, text) {
  return el("div", { class: "empty" }, el("div", { class: "empty-title", text: title }), el("div", { text }));
}

function kindsCard(g, mine, none, freshFrom) {
  mine.sort((a, b) => g.order(b.at) - g.order(a.at));
  const open = state.kinds.open[g.id];
  const shown = open ? mine : mine.slice(0, KIND_ROWS);
  const body = el("tbody", {}, ...shown.map(kindsRow));
  if (mine.length > KIND_ROWS) {
    const toggle = el("button", { class: "link-button muted-link", text: open ? `Show the first ${KIND_ROWS}` : `Show all ${mine.length}` });
    toggle.addEventListener("click", () => { state.kinds.open[g.id] = !open; drawKinds(); });
    body.append(el("tr", { class: "more-row" }, el("td", { colspan: "4" }, toggle)));
  }
  const table = el("table", { class: "table kinds-table" },
    el("thead", {}, el("tr", {},
      el("th", { text: "Strategy" }),
      el("th", { class: "num", title: "What its trades made on every ordinary day, after fees" }, el("span", { "data-term": "day-kinds", text: "Ordinary days" })),
      el("th", { class: "num", title: "What its trades made on every big day, after fees", text: "Big days" }),
      el("th", { class: "num", text: "Trades" }))),
    body);
  const empty = none
    ? kindsEmpty("No new days yet", `The first is ${longDay(freshFrom, { weekday: "long", month: "long", day: "numeric" })}.`)
    : kindsEmpty("None here", g.id === "both" ? "No strategy has made money on both kinds of day yet." : "No strategy is in this group now.");
  return el("section", { class: `card flush kinds-group ${g.id}`, id: `kinds-${g.id}`, "aria-labelledby": `kinds-${g.id}-title` },
    el("div", { class: "card-head padded" },
      el("div", {},
        el("h2", { id: `kinds-${g.id}-title` }, el("i", { class: `kinds-mark ${g.id}`, "aria-hidden": "true" }), g.title),
        el("div", { class: "muted small", text: g.text })),
      el("span", { class: "kinds-count", text: none ? "–" : String(mine.length) })),
    mine.length ? table : empty);
}

function kindsRow(r) {
  const p = r.at;
  const cell = (part) => {
    if (!part.trades) return el("td", { class: "num muted", text: "–" });
    const luck = part.luck === "helps" ? "Beyond luck." : part.luck === "hurts" ? "A loss beyond luck." : "Within luck.";
    return el("td", { class: `num ${tone(part.pnl)}${part.luck !== "unclear" ? " strong" : ""}`, text: wholeMoney(part.pnl),
      title: `${plural(part.trades, "trade")} on ${plural(part.days, "day")}: ${money(part.per_trade)} a trade, ${Math.round(part.won * 100)}% won. ${luck}` });
  };
  const fresh = state.kinds.span === "fresh";
  const moved = !fresh && r.was && r.was !== p.group && r.since
    ? el("span", { class: "kinds-moved", text: `new here ${kindDay(r.since)}`, title: `In "${KIND_TITLE[r.was] || r.was}" before` })
    : null;
  const years = fresh ? [] : Object.entries(r.years).map(([y, v]) => `${y}: ordinary days ${wholeMoney(v.ordinary)}, big days ${wholeMoney(v.big)}`);
  const row = el("tr", { class: "clickable", title: [r.description, ...years].filter(Boolean).join("\n") || null },
    el("td", { class: "kinds-name" },
      el("div", { class: "kinds-name-line" }, el("span", { class: "strong", text: r.name }), moved),
      r.description ? el("div", { class: "muted small kinds-desc", text: r.description }) : null),
    cell(p.ordinary), cell(p.big),
    el("td", { class: "num", text: (p.ordinary.trades + p.big.trades).toLocaleString("en-US") }));
  row.addEventListener("click", () => show("strategy", r.name));
  return row;
}

// Every sorted strategy as a dot: across, ordinary days; up, big days (a signed square-root
// scale, so the many small results near zero don't sit on top of each other).
function drawKindsMap(rows, empty) {
  const box = $("kinds-map");
  box.classList.toggle("is-empty", Boolean(empty));
  if (empty) { box.replaceChildren(empty); return; }
  const W = Math.max(300, box.clientWidth || 640), H = box.clientHeight || 380;
  const pad = { left: 58, right: 16, top: 12, bottom: 38 };
  const f = (v) => Math.sign(v) * Math.sqrt(Math.abs(v));
  const span = (values) => {
    const lo = Math.min(0, ...values), hi = Math.max(0, ...values), m = (hi - lo) * 0.07 || 10;
    return [lo - m, hi + m];
  };
  const [x0, x1] = span(rows.map((r) => f(r.at.ordinary.pnl))), [y0, y1] = span(rows.map((r) => f(r.at.big.pnl)));
  const x = (v) => pad.left + ((f(v) - x0) / (x1 - x0)) * (W - pad.left - pad.right);
  const y = (v) => pad.top + (1 - (f(v) - y0) / (y1 - y0)) * (H - pad.top - pad.bottom);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Each strategy's result on ordinary days against big days" });
  const zx = x(0), zy = y(0), right = W - pad.right, bottom = H - pad.bottom;
  svg.append(
    svgEl("rect", { class: "kinds-q both", x: zx, y: pad.top, width: right - zx, height: zy - pad.top }),
    svgEl("rect", { class: "kinds-q neither", x: pad.left, y: zy, width: zx - pad.left, height: bottom - zy }),
  );
  // Ticks at round amounts, leaving out those too close to the one before
  const STEPS = [500, 2000, 5000, 10000, 20000, 50000, 100000];
  const ticks = (scale, lo, hi, gap) => {
    const out = [0];
    for (const sign of [1, -1]) {
      for (const v of STEPS.map((s) => s * sign)) {
        if (f(v) <= lo || f(v) >= hi) continue;
        if (out.every((t) => Math.abs(scale(t) - scale(v)) >= gap)) out.push(v);
      }
    }
    return out;
  };
  for (const v of ticks(x, x0, x1, 46)) {
    if (v) svg.append(svgEl("line", { class: "gridline", x1: x(v), x2: x(v), y1: pad.top, y2: bottom }));
    svg.append(svgEl("text", { x: x(v), y: bottom + 15, "text-anchor": "middle" }, tickMoney(v)));
  }
  for (const v of ticks(y, y0, y1, 24)) {
    if (v) svg.append(svgEl("line", { class: "gridline", x1: pad.left, x2: right, y1: y(v), y2: y(v) }));
    svg.append(svgEl("text", { x: pad.left - 8, y: y(v) + 4, "text-anchor": "end" }, tickMoney(v)));
  }
  svg.append(
    svgEl("line", { class: "axis", x1: zx, x2: zx, y1: pad.top, y2: bottom }),
    svgEl("line", { class: "axis", x1: pad.left, x2: right, y1: zy, y2: zy }),
    svgEl("text", { class: "title", x: right, y: H - 4, "text-anchor": "end" }, "Ordinary days →"),
    svgEl("text", { class: "title", x: 12, y: pad.top + 4, transform: `rotate(-90 12 ${pad.top + 4})`, "text-anchor": "end" }, "Big days →"),
  );
  // Each quadrant's name, in its corner, where there's room for it
  const placed = [];  // the names drawn so far, as boxes, so none covers another
  const corner = (label, cx, cy, anchor, room) => {
    const w = label.length * 6.6;
    if (room < w + 16) return;
    svg.append(svgEl("text", { class: "kinds-q-label", x: cx, y: cy, "text-anchor": anchor }, label));
    placed.push({ x: anchor === "end" ? cx - w : cx, y: cy - 11, w, h: 14 });
  };
  corner("Good on both", right - 8, pad.top + 15, "end", right - zx);
  corner("Good on big days", pad.left + 8, pad.top + 15, "start", zx - pad.left);
  corner("Good on ordinary days", right - 8, bottom - 8, "end", right - zx);
  corner("Good on neither", pad.left + 8, bottom - 8, "start", zx - pad.left);

  // The dots, the two-sided ones on top; a few named beside them
  const rank = { neither: 0, big: 1, ordinary: 1, both: 2 };
  const named = new Set([
    ...rows.filter((r) => r.at.group === "both").map((r) => r.name),
    ...[...rows].sort((a, b) => b.at.big.pnl - a.at.big.pnl).slice(0, 2).map((r) => r.name),
    ...[...rows].sort((a, b) => b.at.ordinary.pnl - a.at.ordinary.pnl).slice(0, 2).map((r) => r.name),
  ]);
  const tip = el("div", { class: "kinds-tip hidden", role: "status" });
  for (const r of [...rows].sort((a, b) => rank[a.at.group] - rank[b.at.group])) {
    const cx = x(r.at.ordinary.pnl), cy = y(r.at.big.pnl);
    const g = svgEl("g", { class: "kinds-point" });
    g.append(svgEl("circle", { class: `kinds-dot ${r.at.group}`, cx, cy, r: 4.5 }), svgEl("circle", { class: "kinds-hit", cx, cy, r: 11 }));
    const dot = g.firstChild;
    g.addEventListener("mouseenter", () => {
      dot.setAttribute("r", 7);
      fill(tip, [
        el("div", { class: "strong", text: r.name }),
        el("div", {}, "Ordinary days ", el("b", { class: tone(r.at.ordinary.pnl), text: wholeMoney(r.at.ordinary.pnl) })),
        el("div", {}, "Big days ", el("b", { class: tone(r.at.big.pnl), text: wholeMoney(r.at.big.pnl) })),
        el("div", { class: "muted", text: `${plural(r.at.ordinary.trades + r.at.big.trades, "trade")} · ${KIND_TITLE[r.at.group]}` }),
      ]);
      tip.classList.remove("hidden");
      const left = cx + 14 + 190 > W ? cx - 14 - tip.offsetWidth : cx + 14;
      tip.style.left = `${Math.max(0, left)}px`;
      tip.style.top = `${Math.max(0, Math.min(H - tip.offsetHeight, cy - 18))}px`;
    });
    g.addEventListener("mouseleave", () => { dot.setAttribute("r", 4.5); tip.classList.add("hidden"); });
    g.addEventListener("click", () => show("strategy", r.name));
    svg.append(g);
  }
  // Names beside a few dots: the two-sided ones first, each where it covers no other name or dot
  const dots = rows.map((r) => [x(r.at.ordinary.pnl), y(r.at.big.pnl)]);
  const order = [...rows].sort((a, b) => (a.at.group === "both" ? 0 : 1) - (b.at.group === "both" ? 0 : 1));
  for (const r of order.filter((q) => named.has(q.name))) {
    const cx = x(r.at.ordinary.pnl), cy = y(r.at.big.pnl), w = r.name.length * 6.2, h = 13;
    const spots = [[cx + 9, cy - 6.5, "start"], [cx - 9 - w, cy - 6.5, "end"], [cx - w / 2, cy - 20, "middle"], [cx - w / 2, cy + 8, "middle"]];
    for (const [bx, by, anchor] of spots) {
      const b = { x: bx, y: by, w, h };
      if (b.x < pad.left + 2 || b.x + w > right - 2 || b.y < pad.top || b.y + h > bottom) continue;
      const hits = (o) => b.x < o.x + o.w + 3 && o.x < b.x + w + 3 && b.y < o.y + o.h && o.y < b.y + h;
      if (placed.some(hits) || dots.some(([dx, dy]) => (dx !== cx || dy !== cy) && hits({ x: dx - 5, y: dy - 5, w: 10, h: 10 }))) continue;
      placed.push(b);
      const tx = anchor === "start" ? bx : anchor === "end" ? bx + w : cx;
      svg.append(svgEl("text", { class: "kinds-label", x: tx, y: by + 10, "text-anchor": anchor }, r.name));
      break;
    }
  }
  box.replaceChildren(svg, tip);
}

// Every day's range as a thin bar, big ones dark, with the line between them and the new days
function drawKindsStrip(s) {
  const box = $("kinds-strip");
  const days = s.sizes;
  if (!days.length) { box.replaceChildren(kindsEmpty("No days yet", "")); return; }
  const W = Math.max(300, box.clientWidth || 640), H = box.clientHeight || 150;
  const pad = { left: 40, right: 8, top: 10, bottom: 20 };
  const top = Math.max(s.cut * 3, 0.01);  // taller bars are cut off at the top
  const step = (W - pad.left - pad.right) / days.length;
  const x = (i) => pad.left + (i + 0.5) * step;
  const y = (v) => pad.top + (1 - Math.min(v, top) / top) * (H - pad.top - pad.bottom);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "SPY's range each day, big days marked" });
  const freshAt = days.findIndex(([d]) => d > s.fresh.after);
  if (freshAt >= 0) {
    svg.append(svgEl("rect", { class: "kinds-fresh", x: pad.left + freshAt * step, y: pad.top, width: (days.length - freshAt) * step, height: H - pad.top - pad.bottom }));
  }
  for (let v = 0.01; v < top; v += 0.01) {
    svg.append(svgEl("line", { class: "gridline", x1: pad.left, x2: W - pad.right, y1: y(v), y2: y(v) }),
      svgEl("text", { x: pad.left - 6, y: y(v) + 4, "text-anchor": "end" }, `${Math.round(v * 100)}%`));
  }
  const width = Math.max(0.6, Math.min(step * 0.7, 4));
  const paths = { big: "", ordinary: "" };
  days.forEach(([, v], i) => { paths[v >= s.cut ? "big" : "ordinary"] += `M${x(i).toFixed(2)} ${y(0).toFixed(1)}V${y(v).toFixed(1)}`; });
  svg.append(svgEl("path", { class: "kinds-bars ordinary", d: paths.ordinary, "stroke-width": width }),
    svgEl("path", { class: "kinds-bars big", d: paths.big, "stroke-width": width }),
    svgEl("line", { class: "kinds-cut", x1: pad.left, x2: W - pad.right, y1: y(s.cut), y2: y(s.cut) }),
    svgEl("line", { class: "axis", x1: pad.left, x2: W - pad.right, y1: y(0), y2: y(0) }));
  let year = null;
  days.forEach(([d], i) => {
    if (d.slice(0, 4) === year) return;
    year = d.slice(0, 4);
    svg.append(svgEl("line", { class: "axis", x1: x(i), x2: x(i), y1: y(0), y2: y(0) + 4 }),
      svgEl("text", { x: x(i) + 3, y: H - 4 }, year));
  });
  // Pointing at a day says what it was
  const mark = svgEl("line", { class: "kinds-hover hidden", y1: pad.top, y2: y(0) });
  const tip = el("div", { class: "kinds-tip hidden", role: "status" });
  const area = svgEl("rect", { class: "kinds-hit", x: pad.left, y: pad.top, width: W - pad.left - pad.right, height: H - pad.top - pad.bottom });
  area.addEventListener("mousemove", (event) => {
    const r = svg.getBoundingClientRect();
    const at = ((event.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(days.length - 1, Math.floor((at - pad.left) / step)));
    const [d, v] = days[i];
    mark.setAttribute("x1", x(i)); mark.setAttribute("x2", x(i));
    mark.classList.remove("hidden");
    fill(tip, [el("div", { class: "strong", text: longDay(d, { weekday: "short", month: "short", day: "numeric", year: "numeric" }) }),
      el("div", { text: `SPY's range ${(v * 100).toFixed(2)}%` }),
      el("div", { class: "muted", text: v >= s.cut ? "A big day" : "An ordinary day" })]);
    tip.classList.remove("hidden");
    tip.style.left = `${x(i) + 12 + tip.offsetWidth > W ? x(i) - 12 - tip.offsetWidth : x(i) + 12}px`;
    tip.style.top = `${pad.top}px`;
  });
  area.addEventListener("mouseleave", () => { mark.classList.add("hidden"); tip.classList.add("hidden"); });
  svg.append(mark, area);
  box.replaceChildren(svg, tip);
}

let kindsResize = null;
window.addEventListener("resize", () => {
  clearTimeout(kindsResize);
  kindsResize = setTimeout(() => { if (state.view === "kinds" && state.kinds.data) drawKinds(); }, 150);
});

// --- the calculator: a sum of money through the strategies chosen (app/calculator.py) ---

const CALC_MOST_AMOUNT = 100000000;  // (calculator.MOST_AMOUNT)
const CALC_MOST_CONTRACTS = 100;  // (calculator.MOST_CONTRACTS)
// A setting saved by an older page that this one wouldn't take goes back to its default
const calcSaved = (key, fallback, fits) => {
  const v = loadSetting(key, fallback);
  return v === fallback || fits(v) ? v : fallback;
};
state.calc = {
  source: calcSaved("calcSource", "replay", (v) => v === "paper"),
  amount: calcSaved("calcAmount", null, (v) => typeof v === "number" && v > 0 && v <= CALC_MOST_AMOUNT),  // null: the owner's own, else $10,000
  span: loadSetting("calcSpan", "1y"),
  first: loadSetting("calcFirst", null), last: loadSetting("calcLast", null),
  contracts: calcSaved("calcContracts", 1, (v) => Number.isInteger(v) && v >= 1 && v <= CALC_MOST_CONTRACTS),
  grow: loadSetting("calcGrow", false) === true,
  stop: calcSaved("calcStop", null, (v) => typeof v === "number" && v >= 0),  // null: the owner's own most to lose; 0: never
  risk: calcSaved("calcRisk", 0, (v) => typeof v === "number" && v >= 0 && v <= 100),  // percent of the account a trade; 0: any
  leave: new Set(loadSetting("calcLeave", [])),  // left out, so a new strategy comes in chosen
  show: "all", family: "", find: "", sort: { key: "pnl", asc: false }, picked: null,
  data: null, at: 0, asked: "", seq: 0, timer: null, error: "", hint: "", index: new Map(), start: null, axisCents: false,
  // the calendar: which end it's choosing ("first", "last" or null: closed), showing a month's
  // days or a year's months, and the day the keyboard is on
  cal: { open: null, view: "days", month: null, year: null, focus: null },
};
const CALC_BEST = 10;  // "the best of the days before" chooses up to this many
// Money on this page: cents while the account is small (under $1,000), else whole dollars; a
// figure for one day or one trade (`fine`) in cents too while it's under $100. A sum that rounds
// to nothing has no sign.
const calcSmall = () => Boolean(state.calc.data && state.calc.data.summary && state.calc.data.summary.amount < 1000);
const CENTS = { minimumFractionDigits: 2, maximumFractionDigits: 2 };
function calcMoney(x, fine = false) {
  if (x == null || !Number.isFinite(x)) return "–";
  const cents = calcSmall() || (fine && Math.abs(x) < 99.995);
  const shown = cents ? Math.round(x * 100) / 100 : Math.round(x);
  const sign = shown > 0 ? "+" : shown < 0 ? "−" : "";
  return `${sign}⁠$${Math.abs(shown).toLocaleString("en-US", cents ? CENTS : {})}`;
}
function bare(x) {  // a balance: no sign
  if (x == null || !Number.isFinite(x)) return "–";
  const cents = calcSmall();
  return `$${(cents ? Math.round(x * 100) / 100 : Math.round(x)).toLocaleString("en-US", cents ? CENTS : {})}`;
}
// The chart's prices: cents only while all it shows is under $1,000 (set as it's drawn)
const calcPrice = (x) => {
  const cents = state.calc.axisCents;
  return `$${(cents ? Math.round(x * 100) / 100 : Math.round(x)).toLocaleString("en-US", cents ? CENTS : {})}`;
};
// A share as a percentage with its sign, none once it rounds to nothing
function calcPct(share, digits = 1) {
  if (share == null || !Number.isFinite(share)) return "–";
  const x = Number((share * 100).toFixed(digits));
  return `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(digits)}%`;
}
const calcDay = (iso) => longDay(iso, { month: "short", day: "numeric", year: "numeric" });
const calcTime = (iso) => Date.UTC(Number(iso.slice(0, 4)), Number(iso.slice(5, 7)) - 1, Number(iso.slice(8, 10))) / 1000;
const calcDayBefore = (iso) => new Date((calcTime(iso) - 86400) * 1000).toISOString().slice(0, 10);
// A month's sum, short enough for its cell: cents under $10, thousands as "k"
function shortMoney(x) {
  const a = Math.abs(x);
  const body = a >= 999500 ? `${(a / 1e6).toFixed(a >= 9.95e6 ? 0 : 1)}M` : a >= 9950 ? `${Math.round(a / 1000)}k`
    : a >= 999.5 ? `${(a / 1000).toFixed(1)}k` : a >= 9.995 ? String(Math.round(a)) : a.toFixed(2);
  if (/^0(\.0+)?$/.test(body)) return "$0";
  return `${x > 0 ? "+" : "−"}⁠$${body}`;
}
const contractWords = (n) => `${n} contract${n === 1 ? "" : "s"} a trade`;

function calcAmount() {
  const c = state.calc, limits = c.data ? c.data.limits : null;
  return c.amount || (limits && limits.starting_money) || 10000;
}

function calcStop() {
  const c = state.calc, limits = c.data ? c.data.limits : null;
  if (c.stop === 0) return null;
  return c.stop || (limits && limits.max_loss) || null;
}

function calcQuery() {
  const c = state.calc;
  const q = new URLSearchParams({ source: c.source, amount: String(calcAmount()), span: c.span,
    contracts: String(c.contracts), grow: c.grow ? "true" : "false" });
  if (c.span === "custom") {
    if (c.first) q.set("first", c.first);
    if (c.last) q.set("last", c.last);
  }
  const stop = calcStop();
  if (stop) q.set("stop_after", String(stop));
  if (c.risk) q.set("risk", String(c.risk));
  // The shorter of the two lists; the names known only once this source has answered
  const names = c.data && c.data.source === c.source && c.data.strategies ? c.data.strategies.map((s) => s.name) : null;
  const left = names ? names.filter((n) => c.leave.has(n)) : [...c.leave];
  if (names && left.length > names.length / 2) q.set("only", names.filter((n) => !c.leave.has(n)).join(","));
  else if (left.length) q.set("leave", left.join(","));
  return `/api/calculator?${q}`;
}

async function refreshCalc(force = false) {
  const c = state.calc, url = calcQuery();
  if (!force && c.data && url === c.asked && Date.now() - c.at < 5 * 60 * 1000) return;
  const seq = ++c.seq;
  const response = await fetch(url, { cache: "no-store" });
  if (seq !== c.seq) return;  // a newer question was asked meanwhile
  if (!response.ok) {
    let detail = await response.text();
    try { detail = JSON.parse(detail).detail || detail; } catch { /* plain text */ }
    if (seq !== c.seq) return;
    c.error = typeof detail === "string" && detail ? `${capitalized(detail)}${/[.!?]$/.test(detail) ? "" : "."}`
      : "That can't be worked out: check the numbers above.";
    drawCalcInputs();
    return;
  }
  const data = await response.json();
  if (seq !== c.seq) return;
  const firstAnswer = !c.data;
  c.data = data;
  c.asked = url;
  c.at = Date.now();
  c.error = "";
  c.index = new Map((data.days || []).map((r, i) => [calcTime(r[0]), i]));
  // The owner's own numbers (Ready for real money) stand in until something else is typed
  if (firstAnswer && calcQuery() !== url) { refreshCalc(true).catch(console.error); return; }
  drawCalc();
}

function calcSoon(wait = 250) {
  clearTimeout(state.calc.timer);
  state.calc.timer = setTimeout(() => refreshCalc(true).catch((error) => console.error("the calculator", error)), wait);
}

// --- what to try ---

document.querySelectorAll("#calc-source button").forEach((button) => button.addEventListener("click", () => {
  if (state.calc.source === button.dataset.source) return;
  state.calc.source = button.dataset.source;
  saveSetting("calcSource", state.calc.source);
  drawCalcInputs();
  calcSoon(0);
}));
// A number typed that can't be used: say so, and keep showing what was asked before
function calcHint(text) {
  state.calc.hint = text;
  drawCalcInputs();
}
// Once the field is left, a number that couldn't be used (or none, where one is needed) goes
// back to the one in use
function calcSettle(id, inUse, emptyIsOne = false) {
  $(id).addEventListener("change", () => {
    if (!state.calc.hint && (emptyIsOne || $(id).value.trim())) return;
    state.calc.hint = "";
    $(id).value = inUse();
    drawCalcInputs();
  });
}
$("calc-amount").addEventListener("input", (event) => {
  const text = event.target.value.trim(), v = Number(text);
  if (!text) return;  // (being typed)
  if (!(v > 0 && v <= CALC_MOST_AMOUNT)) {
    calcHint(`Starting money goes from a cent to $100,000,000. Still showing ${bare(calcAmount())}.`);
    return;
  }
  state.calc.hint = "";
  state.calc.amount = v;
  saveSetting("calcAmount", v);
  calcSoon();
});
calcSettle("calc-amount", () => String(calcAmount()));
document.querySelectorAll("#calc-span button").forEach((button) => button.addEventListener("click", () => {
  Object.assign(state.calc, { span: button.dataset.span, first: null, last: null });
  saveSetting("calcSpan", state.calc.span);
  drawCalcInputs();
  calcSoon(0);
}));
$("calc-first").addEventListener("click", () => openCalcCalendar("first"));
$("calc-last").addEventListener("click", () => openCalcCalendar("last"));
$("calc-contracts").addEventListener("input", (event) => {
  const text = event.target.value.trim(), v = Number(text);
  if (!text) return;  // (being typed)
  if (!(Number.isInteger(v) && v >= 1 && v <= CALC_MOST_CONTRACTS)) {
    calcHint(`Contracts a trade go from 1 to ${CALC_MOST_CONTRACTS}, in whole contracts. Still showing ${state.calc.contracts}.`);
    return;
  }
  state.calc.hint = "";
  state.calc.contracts = v;
  saveSetting("calcContracts", v);
  calcSoon();
});
calcSettle("calc-contracts", () => String(state.calc.contracts));
document.querySelectorAll("#calc-grow button").forEach((button) => button.addEventListener("click", () => {
  state.calc.grow = button.dataset.grow === "1";
  saveSetting("calcGrow", state.calc.grow);
  drawCalcInputs();
  calcSoon(0);
}));
$("calc-stop").addEventListener("input", (event) => {
  const text = event.target.value.trim(), v = Number(text);
  if (text && !(v > 0 && Number.isFinite(v))) {
    calcHint(`The most to lose has to be more than $0, or left empty for never. Still showing ${calcStop() ? bare(calcStop()) : "never"}.`);
    return;
  }
  state.calc.hint = "";
  state.calc.stop = text ? v : 0;
  saveSetting("calcStop", state.calc.stop);
  calcSoon();
});
calcSettle("calc-stop", () => (calcStop() ? String(calcStop()) : ""), true);  // (empty: never)
$("calc-risk").addEventListener("input", (event) => {
  const text = event.target.value.trim(), v = Number(text);
  if (text && !(v > 0 && v <= 100)) {
    calcHint(`The most to risk a trade goes from just over 0% to 100% of the account, or left empty for any. Still showing ${state.calc.risk ? `${state.calc.risk}%` : "any"}.`);
    return;
  }
  state.calc.hint = "";
  state.calc.risk = text ? v : 0;
  saveSetting("calcRisk", state.calc.risk);
  calcSoon();
});
calcSettle("calc-risk", () => (state.calc.risk ? String(state.calc.risk) : ""), true);  // (empty: any)
$("calc-choose").addEventListener("click", () => $("calc-strategies-card").scrollIntoView({ block: "start", behavior: "smooth" }));

function drawCalcInputs() {
  const c = state.calc, d = c.data;
  document.querySelectorAll("#calc-source button").forEach((b) => b.classList.toggle("active", b.dataset.source === c.source));
  document.querySelectorAll("#calc-span button").forEach((b) => b.classList.toggle("active", b.dataset.span === c.span));
  document.querySelectorAll("#calc-grow button").forEach((b) => b.classList.toggle("active", (b.dataset.grow === "1") === c.grow));
  const typing = (id) => document.activeElement === $(id);  // (what's being typed stays as typed)
  if (!typing("calc-amount")) $("calc-amount").value = String(calcAmount());
  if (!typing("calc-contracts")) $("calc-contracts").value = String(c.contracts);
  if (!typing("calc-stop")) $("calc-stop").value = calcStop() ? String(calcStop()) : "";
  if (!typing("calc-risk")) $("calc-risk").value = c.risk ? String(c.risk) : "";
  // the days asked for, even before (or without) an answer, so a wrong one can be seen and fixed
  const [first, last] = calcShownRange();
  const open = Boolean(d && d.kept && d.kept.dates && d.kept.dates.length);
  for (const [id, day, which] of [["calc-first", first, "First day"], ["calc-last", last, "Last day"]]) {
    $(id).textContent = day ? calcDay(day) : "–";
    $(id).disabled = !open;
    $(id).setAttribute("aria-label", `${which}: ${day ? calcDay(day) : "none yet"}. Choose another`);
  }
  if (c.cal.open) drawCalcCalendar();  // (the days, or the ones asked for, may have changed under it)
  const all = d && d.strategies ? d.strategies.length : 0;
  fill($("calc-chosen"), d && d.strategies ? [el("b", { text: `${all - d.strategies.filter((s) => c.leave.has(s.name)).length} of ${all}` }), " strategies chosen"]
    : ["Strategies: –"]);
  // A question the server couldn't answer leaves the last answer on the page, dimmed
  $("view-calculator").classList.toggle("calc-stale", Boolean(c.error));
  const say = (text, bad = false) => {
    $("calc-note").classList.toggle("bad", bad);
    fill($("calc-note"), [icon(bad ? "alert" : "info"), el("span", { text })]);
  };
  if (c.hint || c.error) { say(c.hint || c.error, true); return; }
  if (!d) { say("Working it out…"); return; }
  if (!d.kept) {
    say(c.source === "paper" ? "Nothing to count yet: paper trading days show here once a session is over."
      : "Nothing to count yet: the evening run keeps the replay at real option prices (the Big & ordinary days page's) after the close.");
    return;
  }
  const s = d.summary;
  if (!s.days) { say(`No trading days kept between those dates. This source has ${calcDay(d.kept.first)} to ${calcDay(d.kept.through)}.`); return; }
  const where = c.source === "paper" ? "in the bot's own paper trading" : "replayed at the options' real prices";
  const span = `From ${bare(s.amount)} on ${calcDay(d.first)} to ${calcDay(d.last)}: ${plural(s.days, "trading day")}`;
  if (!d.chosen) { say(`${span}, and no strategies chosen yet: choose some under The strategies, below.`); return; }
  say(`${span}, ${d.chosen} of ${plural(d.strategies.length, "strategy", "strategies")}, `
    + `${contractWords(s.contracts.asked)}${s.contracts.grow ? " to start, growing with the account" : ""}`
    + `${s.risk_share ? `, risking at most ${+(s.risk_share * 100).toFixed(2)}% of the account a trade` : ""}, ${where}, after fees.`);
}

// --- the calendar: only days with data can be chosen, and the rest are grayed out ---

const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
let calcKept = { from: null, list: [], has: new Set(), months: new Set() };

// The days this source has data for: in order, as a set, and the months they fall in
function calcDates() {
  const d = state.calc.data, list = d && d.kept && d.kept.dates ? d.kept.dates : [];
  if (calcKept.from !== list) calcKept = { from: list, list, has: new Set(list), months: new Set(list.map((x) => x.slice(0, 7))) };
  return calcKept;
}

// The first and last day shown: the ones chosen, else the answer's
function calcShownRange() {
  const c = state.calc, d = c.data;
  const shown = (key) => (c.span === "custom" && c[key] ? c[key] : (d && d.kept && d[key]) || null);
  return [shown("first"), shown("last")];
}

const calcShift = (iso, days) => new Date((calcTime(iso) + days * 86400) * 1000).toISOString().slice(0, 10);
function calcMonthShift(month, by) {
  const [y, m] = month.split("-").map(Number), n = y * 12 + (m - 1) + by;
  return `${Math.floor(n / 12)}-${String((n % 12) + 1).padStart(2, "0")}`;
}
// The day with data nearest `iso`: at it or after (`dir` 1), or at it or before (-1); null: none
function calcKeptFrom(iso, dir) {
  const list = calcDates().list;
  let lo = 0, hi = list.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (list[mid] < iso) lo = mid + 1; else hi = mid; }
  if (dir > 0) return lo < list.length ? list[lo] : null;
  return lo < list.length && list[lo] === iso ? iso : lo > 0 ? list[lo - 1] : null;
}
const calcKeptNear = (iso, dir = 1) => calcKeptFrom(iso, dir) || calcKeptFrom(iso, -dir);

// What the first and last day would become if `day` were chosen for the end being chosen: one
// that would put them out of order moves the other end to the last (or first) day with data
function calcProspect(day) {
  const c = state.calc, [first, last] = calcShownRange(), list = calcDates().list;
  if (c.cal.open === "first") return [day, last && last >= day ? last : list[list.length - 1]];
  return [first && first <= day ? first : list[0], day];
}

function openCalcCalendar(which) {
  const c = state.calc, list = calcDates().list;
  if (!list.length) return;
  if (c.cal.open === which) { closeCalcCalendar(true); return; }
  const [first, last] = calcShownRange();
  const day = calcKeptNear((which === "first" ? first : last) || list[list.length - 1], which === "first" ? 1 : -1);
  Object.assign(c.cal, { open: which, view: "days", month: day.slice(0, 7), year: Number(day.slice(0, 4)), focus: day });
  drawCalcCalendar(".cal-day[tabindex='0']");
}

function closeCalcCalendar(refocus = false) {
  const cal = state.calc.cal, was = cal.open;
  if (!was) return;
  const inside = $("calc-calendar").contains(document.activeElement);
  cal.open = null;
  drawCalcCalendar();
  if (refocus || inside) $(was === "first" ? "calc-first" : "calc-last").focus();
}

function calcPickDay(day) {
  const c = state.calc, which = c.cal.open;
  if (!which || !calcDates().has.has(day)) return;
  const [before, after] = calcShownRange(), [first, last] = calcProspect(day);
  const moved = which === "first" ? (last !== after ? "calc-last" : null) : (first !== before ? "calc-first" : null);
  Object.assign(c, { span: "custom", first, last });
  saveSetting("calcSpan", "custom");
  saveSetting("calcFirst", first);
  saveSetting("calcLast", last);
  closeCalcCalendar(true);
  drawCalcInputs();
  if (moved) {  // (said by a flash: the other end moved too)
    $(moved).classList.remove("moved");
    void $(moved).offsetWidth;
    $(moved).classList.add("moved");
  }
  calcSoon(0);
}

// Draw the calendar (or take it away), then put the keyboard on `focus` (a selector, or a list
// tried in order), or back where it was if it was in the calendar
function drawCalcCalendar(focus = null) {
  const c = state.calc, cal = c.cal, box = $("calc-calendar");
  $("calc-first").setAttribute("aria-expanded", String(cal.open === "first"));
  $("calc-last").setAttribute("aria-expanded", String(cal.open === "last"));
  if (!cal.open || !calcDates().list.length) {
    cal.open = null;
    box.classList.add("hidden");
    fill(box, []);
    return;
  }
  const hadFocus = box.contains(document.activeElement);
  box.setAttribute("aria-label", cal.open === "first" ? "Choose the first day" : "Choose the last day");
  fill(box, [...(cal.view === "months" ? calcMonthsView() : calcDaysView()), calcCalendarFoot()]);
  box.classList.remove("hidden");
  placeCalcCalendar();
  const tried = focus ? [].concat(focus) : hadFocus ? ["[tabindex='0']"] : [];
  const target = tried.map((selector) => box.querySelector(selector)).find(Boolean);
  if (target) target.focus();
}

// Under the end being chosen, inside the card
function placeCalcCalendar() {
  const box = $("calc-calendar"), card = box.parentElement;
  const a = $(state.calc.cal.open === "first" ? "calc-first" : "calc-last").getBoundingClientRect(), b = card.getBoundingClientRect();
  box.style.left = `${Math.max(12, Math.min(a.left - b.left - 10, b.width - box.offsetWidth - 12))}px`;
  box.style.top = `${a.bottom - b.top + 9}px`;
}

function calcNavButton(dir, label, disabled, go) {
  const button = el("button", { type: "button", class: `icon-button cal-nav ${dir}`, "aria-label": label, title: label, disabled }, icon("chevron"));
  button.addEventListener("click", go);
  return button;
}

// Why a day can't be chosen
function calcNoData(day, list) {
  const weekday = new Date(calcTime(day) * 1000).getUTCDay();
  if (weekday === 0 || weekday === 6) return "A weekend: no trading";
  if (day < list[0]) return `No data this early: it starts ${calcDay(list[0])}`;
  if (day > list[list.length - 1]) return `No data yet: it runs through ${calcDay(list[list.length - 1])}`;
  return state.calc.source === "paper" ? "No paper trading kept for this day"
    : "No data for this day: the market was closed, or the day wasn't replayed";
}

function calcDaysView() {
  const cal = state.calc.cal, kept = calcDates(), list = kept.list;
  const [first, last] = calcShownRange();
  const [y, m] = cal.month.split("-").map(Number);
  const before = calcMonthShift(cal.month, -1), after = calcMonthShift(cal.month, 1);
  const title = el("button", { type: "button", class: "cal-title", "aria-label": `${MONTH_NAMES[m - 1]} ${y}: choose another month` },
    `${MONTH_NAMES[m - 1]} ${y}`, icon("chevron"));
  title.addEventListener("click", () => { Object.assign(cal, { view: "months", year: y }); drawCalcCalendar([".cal-month.current", ".cal-month[tabindex='0']"]); });
  const go = (month, where) => () => {
    cal.month = month;
    const inMonth = (day) => day && day.slice(0, 7) === month;
    if (!inMonth(cal.focus)) cal.focus = [calcKeptFrom(`${month}-01`, 1), calcKeptFrom(`${month}-31`, -1)].find(inMonth) || cal.focus;
    drawCalcCalendar(where);
  };
  const head = el("div", { class: "cal-head" },
    calcNavButton("prev", "Previous month", before < list[0].slice(0, 7), go(before, [".cal-nav.prev:not(:disabled)", ".cal-title"])),
    title,
    calcNavButton("next", "Next month", after > list[list.length - 1].slice(0, 7), go(after, [".cal-nav.next:not(:disabled)", ".cal-title"])));
  const cells = WEEKDAYS.map((w) => el("div", { class: "cal-weekday", "aria-hidden": "true", text: w }));
  const lead = new Date(Date.UTC(y, m - 1, 1)).getUTCDay(), days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  for (let i = 0; i < lead; i += 1) cells.push(el("div", { class: "cal-blank" }));
  // the keyboard's day: the one it was on, else the first with data this month
  const target = cal.focus && cal.focus.slice(0, 7) === cal.month && kept.has.has(cal.focus) ? cal.focus : calcKeptFrom(`${cal.month}-01`, 1);
  for (let n = 1; n <= days; n += 1) {
    const day = `${cal.month}-${String(n).padStart(2, "0")}`, has = kept.has.has(day), column = (lead + n - 1) % 7;
    const said = longDay(day, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
    cells.push(el("button", {
      type: "button", "data-day": day, tabindex: day === target ? "0" : "-1",
      class: ["cal-day", has ? "has" : "none", column === 0 || n === 1 ? "row-start" : "", column === 6 || n === days ? "row-end" : ""].join(" ").trim(),
      "aria-label": has ? said : `${said}: no data`, "aria-disabled": has ? null : "true", title: has ? null : calcNoData(day, list),
    }, el("span", { text: String(n) })));
  }
  const grid = el("div", { class: "cal-grid" }, ...cells);
  calcMarkRange(grid, first, last);
  return [head, grid];
}

// The days from `a` to `b` banded, their ends filled
function calcMarkRange(grid, a, b) {
  grid.querySelectorAll(".cal-day").forEach((cell) => {
    const day = cell.dataset.day;
    cell.classList.toggle("in-range", Boolean(a && b && day >= a && day <= b));
    cell.classList.toggle("start", day === a);
    cell.classList.toggle("end", day === b);
  });
}

function calcMonthsView() {
  const cal = state.calc.cal, kept = calcDates(), list = kept.list, y = cal.year;
  const [first, last] = calcShownRange();
  const title = el("button", { type: "button", class: "cal-title up", "aria-label": `${y}: back to the days` }, String(y), icon("chevron"));
  title.addEventListener("click", () => { cal.view = "days"; drawCalcCalendar(".cal-day[tabindex='0']"); });
  const year = (by, where) => () => { cal.year = y + by; drawCalcCalendar(where); };
  const head = el("div", { class: "cal-head" },
    calcNavButton("prev", "Previous year", y - 1 < Number(list[0].slice(0, 4)), year(-1, [".cal-nav.prev:not(:disabled)", ".cal-title"])),
    title,
    calcNavButton("next", "Next year", y + 1 > Number(list[list.length - 1].slice(0, 4)), year(1, [".cal-nav.next:not(:disabled)", ".cal-title"])));
  const grid = el("div", { class: "cal-months" }, ...MONTH_NAMES.map((name, i) => {
    const month = `${y}-${String(i + 1).padStart(2, "0")}`, has = kept.months.has(month);
    const banded = Boolean(first && last && month >= first.slice(0, 7) && month <= last.slice(0, 7));
    const button = el("button", {
      type: "button", class: `cal-month ${has ? "has" : "none"}${banded ? " in-range" : ""}${month === cal.month ? " current" : ""}`,
      tabindex: has ? "0" : "-1", "aria-label": `${name} ${y}${has ? "" : ": no data"}`, "aria-disabled": has ? null : "true",
      title: has ? null : "No data this month",
    }, el("span", { text: name.slice(0, 3) }));
    if (has) {
      button.addEventListener("click", () => {
        Object.assign(cal, { view: "days", month, focus: calcKeptFrom(`${month}-01`, 1) });
        drawCalcCalendar(".cal-day[tabindex='0']");
      });
    }
    return button;
  }));
  return [head, grid];
}

// What the gray means, and the quickest way to either end of the data
function calcCalendarFoot() {
  const cal = state.calc.cal, list = calcDates().list;
  const day = cal.open === "first" ? list[0] : list[list.length - 1];
  const jump = el("button", { type: "button", class: "link-button" }, `${cal.open === "first" ? "Earliest" : "Latest"}: ${calcDay(day)}`);
  jump.addEventListener("click", () => calcPickDay(day));
  return el("div", { class: "cal-foot" }, el("span", { text: "Grayed out: no data" }), jump);
}

(() => {
  const box = $("calc-calendar");
  // A grayed-out day or month doesn't even take the keyboard's place
  box.addEventListener("mousedown", (event) => {
    if (event.target.closest("[aria-disabled='true']")) event.preventDefault();
  });
  // A click inside stays inside (the calendar may have been drawn again under it)
  box.addEventListener("click", (event) => {
    event.stopPropagation();
    const cell = event.target.closest(".cal-day");
    if (cell && cell.classList.contains("has")) calcPickDay(cell.dataset.day);
  });
  // Pointing at a day shows what the days would become
  box.addEventListener("mouseover", (event) => {
    const grid = box.querySelector(".cal-grid");
    if (!grid) return;
    const cell = event.target.closest(".cal-day.has");
    const [a, b] = cell ? calcProspect(cell.dataset.day) : calcShownRange();
    calcMarkRange(grid, a, b);
  });
  box.addEventListener("mouseleave", () => {
    const grid = box.querySelector(".cal-grid");
    if (grid) calcMarkRange(grid, ...calcShownRange());
  });
  box.addEventListener("keydown", (event) => {
    const cal = state.calc.cal;
    if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); closeCalcCalendar(true); return; }
    const cell = event.target.closest(".cal-day");
    if (!cell) return;
    const day = cell.dataset.day, month = day.slice(0, 7);
    const keys = {
      ArrowLeft: () => calcKeptFrom(calcShift(day, -1), -1),
      ArrowRight: () => calcKeptFrom(calcShift(day, 1), 1),
      ArrowUp: () => calcKeptFrom(calcShift(day, -7), -1),
      ArrowDown: () => calcKeptFrom(calcShift(day, 7), 1),
      PageUp: () => calcKeptNear(`${calcMonthShift(month, -1)}${day.slice(7)}`, -1),
      PageDown: () => calcKeptNear(`${calcMonthShift(month, 1)}${day.slice(7)}`, 1),
      Home: () => calcKeptFrom(`${month}-01`, 1),
      End: () => calcKeptFrom(`${month}-31`, -1),
    };
    if (!keys[event.key]) return;
    event.preventDefault();
    const to = keys[event.key]();
    if (!to) return;
    Object.assign(cal, { focus: to, month: to.slice(0, 7) });
    drawCalcCalendar(".cal-day[tabindex='0']");
  });
  // Leaving it by the keyboard, or clicking anywhere else, closes it
  box.addEventListener("focusout", (event) => {
    const to = event.relatedTarget;
    if (to && !box.contains(to) && !to.closest(".calc-date")) closeCalcCalendar();
  });
  document.addEventListener("click", (event) => {
    if (state.calc.cal.open && !event.target.closest(".calc-date")) closeCalcCalendar();
  });
})();

function drawCalc() {
  const d = state.calc.data;
  drawCalcInputs();
  if (!d || !d.kept) {
    for (const id of ["end", "made", "drop", "green", "trades", "spy"]) { setText(`calc-${id}`, "–"); $(`calc-${id}-note`).textContent = ""; }
    $("calc-stopped").classList.add("hidden");
    drawCalcChart(null);
    fill($("calc-months"), []);
    fill($("calc-rows"), []);
    drawCalcHow();
    return;
  }
  drawCalcTiles();
  drawCalcChart(d);
  drawCalcMonths();
  drawCalcStrategies();
  drawCalcHow();
}

function drawCalcTiles() {
  const d = state.calc.data, s = d.summary;
  const box = $("calc-stopped"), said = calcWarnings(d);
  box.classList.toggle("hidden", !said);
  fill(box, said ? [icon("alert"), el("div", { class: "calc-alert-body" },
    el("div", { class: "calc-alert-title", text: said.title }),
    said.points.length ? el("ul", {}, ...said.points.map((point) => el("li", { text: point }))) : null,
    said.tip ? el("div", { class: "calc-alert-tip", text: said.tip }) : null)] : []);
  setText("calc-end", bare(s.balance), tone(s.made));
  $("calc-end-note").textContent = `from ${bare(s.amount)}`;
  setText("calc-made", calcMoney(s.made), tone(s.made));
  // (a note in two parts goes on two lines, never broken at its middle dot)
  const lines = (id, ...parts) => fill($(id), parts.map((text) => el("div", { text })));
  lines("calc-made-note", ...(s.days ? [calcPct(s.share), `${calcMoney(s.per_day, true)} a day`] : []));
  $("calc-made-note").title = s.days ? `${calcPct(s.share)} of what it started with; ${calcMoney(s.per_day, true)} a trading day on average` : "";
  setText("calc-drop", s.drop.amount ? calcMoney(-s.drop.amount) : bare(0), s.drop.amount ? "loss" : "");
  $("calc-drop-note").textContent = s.drop.amount ? `${calcPct(-s.drop.share, 0)} from its high` : "never below its high";
  setText("calc-green", s.traded_days ? `${Math.round((s.green / s.traded_days) * 100)}%` : "–");
  $("calc-green-note").textContent = s.traded_days ? `${s.green} of ${plural(s.traded_days, "day")}\u00a0traded` : "no trades";
  $("calc-green-note").title = s.traded_days ? `${s.green} of the ${plural(s.traded_days, "day")} it traded ended up after fees` : "";
  setText("calc-trades", s.trades.toLocaleString("en-US"));
  if (s.trades) lines("calc-trades-note", `${Math.round(s.won * 100)}% won`, `${calcMoney(s.per_trade, true)} a trade`);
  else lines("calc-trades-note", !d.chosen ? "no strategies chosen" : s.skipped ? "none it could pay for" : "none");
  if (s.spy) {
    setText("calc-spy", bare(s.spy.balance), tone(s.spy.made));
    lines("calc-spy-note", calcPct(s.spy.share), `worst drop ${calcPct(-s.spy.drop.share, 0)}`);
    $("calc-spy-note").title = `${calcPct(s.spy.share)} over these days; its worst drop ${calcMoney(-s.spy.drop.amount)} (${calcPct(-s.spy.drop.share, 0)})`;
  } else {
    setText("calc-spy", "–");
    $("calc-spy-note").textContent = "SPY's prices aren't kept for these days";
  }
}

// What the money changed, cause first: the account stopped, couldn't pay for a single trade,
// was asked for more contracts than it could pay for, or skipped trades. As a headline, its
// points and what would help; null: nothing to say.
function calcWarnings(d) {
  const s = d.summary, asked = s.contracts.asked, cost = s.typical_cost;
  const near = cost ? `an option near the money cost about ${bare(cost)} a contract on these days` : null;
  const were = (n, what) => `${n.toLocaleString("en-US")} ${what}${n === 1 ? " was" : "s were"}`;  // "3 trades were"
  const points = [];
  let title = null, tip = null;
  if (s.stopped) {
    const at = d.days.findIndex((r) => r[0] === s.stopped.day);
    const left = at >= 0 ? d.days[at][2] : s.balance, when = `trading day ${at + 1} of ${s.days}`;
    if (s.stopped.why === "empty") {
      title = `The money ran out on ${calcDay(s.stopped.day)}`;
      points.push(`That was ${when}: from then on it couldn't trade.`);
    } else {
      title = `It stopped for good on ${calcDay(s.stopped.day)}, past your most to lose`;
      points.push(`By then, ${when}, it had lost ${bare(s.amount - left)}, more than your most to lose (${bare(s.stop_after)}). It stopped there, with ${bare(left)} left.`);
    }
  }
  if (s.over_budget) {
    const pct = `${+(s.risk_share * 100).toFixed(2)}%`, they = s.over_budget === 1 ? "its" : "their";
    const why = `one contract of ${they === "its" ? "it" : "each"} cost more than ${pct} of the account the evening before${near ? ` (${near})` : ""}`;
    if (!s.trades) {
      title = title || `No trade fit within ${pct} of the account`;
      points.push(`All ${s.over_budget.toLocaleString("en-US")} trades were skipped: ${why}.`);
      if (cost) tip = `${pct} of the account has to be at least ${bare(cost)} for one contract near the money: about ${bare(cost / s.risk_share)} or more.`;
      return { title, points, tip };
    }
    if (title) points.push(`${were(s.over_budget, "trade")} skipped by the risk budget: ${why}.`);
    else { title = `${were(s.over_budget, "trade")} skipped by the risk budget`; points.push(`${capitalized(why)}.`); }
  }
  if (!s.trades && s.skipped) {
    const cheapest = s.cheapest_cost && cost && s.cheapest_cost < cost ? `, the cheapest ${bare(s.cheapest_cost)}` : "";
    title = title || `${bare(s.amount)} couldn't pay for a single trade`;
    if (near) points.push(`${capitalized(near)}${cheapest}.`);
    if (cost) tip = `One contract of one strategy at a time needs about ${bare(cost)}; several at once need that for each.`;
    return { title, points, tip };
  }
  const tooMany = Boolean(cost && asked * cost > s.amount && (s.cut || s.skipped));
  if (tooMany) {
    const can = Math.floor(s.amount / cost);
    title = title || `${contractWords(asked)} cost more than the ${bare(s.amount)} it starts with`;
    points.push(`At about ${bare(cost)} a contract (an option near the money, on these days), ${asked} cost about ${bare(asked * cost)}. `
      + `So each trade was bought in as many contracts as the free cash could pay for${can ? `, about ${can} at first` : ""}, often all of it, and one trade could swing the whole account.`);
    tip = `For ${asked} at a time, start with at least ${bare(asked * cost)} for each trade open at once.`;
  }
  if (s.skipped) {
    const they = s.skipped === 1 ? ["it", "it"] : ["they", "them"];
    const why = `when ${they[0]} came, the cash not already in other trades couldn't pay for ${they[1]}${!tooMany && near ? ` (${near})` : ""}`;
    if (title) points.push(`${were(s.skipped, "trade")} skipped: ${why}.`);
    else { title = `${were(s.skipped, "trade")} skipped`; points.push(`${capitalized(why)}.`); }
  } else if (s.cut && !tooMany) {
    const why = `the cash free when ${s.cut === 1 ? "it" : "they"} came couldn't pay for all of them`;
    if (title) points.push(`${were(s.cut, "trade")} bought in fewer contracts than asked: ${why}.`);
    else { title = `${were(s.cut, "trade")} bought in fewer contracts than asked`; points.push(`${capitalized(why)}.`); }
  }
  if (s.too_small_from && !s.stopped) {
    title = title || `It ran low from ${calcDay(s.too_small_from)}`;
    points.push(`From ${calcDay(s.too_small_from)} on it had less than an option usually cost, so it could take hardly any.`);
  }
  // Why the account and the strategies on their own differ: the money it took to ride them out
  const rideOut = Boolean(s.free && s.free.drop >= s.amount);
  if ((s.skipped || s.cut) && s.free && d.chosen) {
    const who = d.chosen === 1 ? "strategy" : `${d.chosen} strategies`;
    const fell = s.free.drop ? `, falling as much as ${bare(s.free.drop)} from a high along the way` : "";
    points.push(`Money no object, the same ${who} at ${contractWords(asked)} made ${calcMoney(s.free.made)} over these days${fell}.`
      + `${rideOut ? ` That fall is more than the ${bare(s.amount)} here, so this account couldn't ride it out.` : ""}`);
  }
  if ((s.skipped || s.cut) && !s.stopped && !rideOut && !tip) {
    tip = d.chosen > 1 ? "More money, or fewer strategies at once, would take more of them." : "More money would take more of them.";
  }
  return title ? { title, points, tip } : null;
}

// --- the account, day by day ---

let calcChart = null, calcBalance = null, calcHeld = null, calcStartLine = null;

function ensureCalcChart() {
  if (calcChart) return;
  calcChart = makeChart($("calc-chart"), {
    handleScroll: false, handleScale: false,
    localization: { priceFormatter: calcPrice, timeFormatter: (t) => calcDay(new Date(t * 1000).toISOString().slice(0, 10)) },
    rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.1, bottom: 0.08 } },
  });
  calcHeld = calcChart.addLineSeries({ lineWidth: 2, lineStyle: LightweightCharts.LineStyle.Dashed, priceLineVisible: false, crosshairMarkerVisible: false });
  calcBalance = calcChart.addBaselineSeries({ lineWidth: 2, priceLineVisible: false });
  calcChart.subscribeCrosshairMove((param) => {
    const c = state.calc;
    if (!c.data || !c.data.days || !c.data.days.length) return;
    const pointing = Boolean(param && param.time != null);
    if (pointing && param.time === c.start) { calcReadoutStart(); return; }
    const i = pointing && c.index.has(param.time) ? c.index.get(param.time) : c.data.days.length - 1;
    calcReadout(c.data.days[i], pointing);
  });
}

// The chart's first point: what it started with, before the first day
function calcReadoutStart() {
  const d = state.calc.data;
  fill($("calc-readout"), [el("b", { text: "The start" }), " · ", el("span", { text: `${bare(d.summary.amount)}, before ${calcDay(d.first)}` })]);
}

function paintCalcChart(amount) {
  if (!calcBalance) return;
  paintBaseline(calcBalance);
  calcBalance.applyOptions({ baseValue: { type: "price", price: amount } });
  calcHeld.applyOptions({ color: css("--reference") });
  if (calcStartLine) calcBalance.removePriceLine(calcStartLine);
  calcStartLine = calcBalance.createPriceLine({ price: amount, color: css("--text-muted"), lineWidth: 1,
    lineStyle: LightweightCharts.LineStyle.Dotted, axisLabelVisible: false, title: "" });
}

function calcReadout(row, pointing) {
  const [day, pnl, balance, trades, size, held] = row;
  const grow = state.calc.data.summary.contracts.grow;
  const parts = [el("b", { text: calcDay(day) }), " · ", el("span", { text: `Balance ${bare(balance)}` }), " · ",
    trades ? el("span", {}, "That day ", el("b", { class: tone(pnl), text: calcMoney(pnl, true) }),
      ` over ${plural(trades, "trade")}${grow ? `, up to ${size} contract${size === 1 ? "" : "s"} each` : ""}`)
      : el("span", { class: "muted", text: "No trades that day" })];
  if (held != null) parts.push(" · ", el("span", { text: `SPY held ${bare(held)}` }));
  if (!pointing) parts.unshift(el("span", { class: "muted", text: "Last day: " }));
  fill($("calc-readout"), parts);
}

function drawCalcChart(d) {
  const has = Boolean(d && d.days && d.days.length);
  $("calc-chart").classList.toggle("hidden", !has);
  $("calc-chart-empty").classList.toggle("hidden", has);
  if (!has) {
    $("calc-chart-empty").textContent = d && d.kept ? "No trading days kept between those dates." : "Nothing to draw yet.";
    fill($("calc-legend"), []);
    fill($("calc-readout"), []);
    fill($("calc-facts"), []);
    return;
  }
  ensureCalcChart();
  const s = d.summary;
  state.calc.axisCents = Math.max(s.amount, ...d.days.map((r) => Math.max(r[2], r[5] == null ? 0 : r[5]))) < 1000;
  paintCalcChart(s.amount);
  // It starts from what it started with, on the day before the first (the last kept, if any)
  const start = calcTime(d.before && d.before.last ? d.before.last : calcDayBefore(d.days[0][0]));
  state.calc.start = start;
  calcBalance.setData([{ time: start, value: s.amount }, ...d.days.map((r) => ({ time: calcTime(r[0]), value: r[2] }))]);
  calcHeld.setData(s.spy ? [{ time: start, value: s.amount }, ...d.days.filter((r) => r[5] != null).map((r) => ({ time: calcTime(r[0]), value: r[5] }))] : []);
  calcChart.timeScale().fitContent();
  fill($("calc-legend"), [
    el("span", { class: "key" }, el("i", { class: "swatch up" }), el("i", { class: "swatch down" }), "The account: blue above what it started with, red below"),
    s.spy ? el("span", { class: "key" }, el("i", { class: "line-key dashed" }), "The same money held in SPY") : null,
    el("span", { class: "key" }, el("i", { class: "line-key dotted" }), `What it started with, ${bare(s.amount)}`),
  ]);
  calcReadout(d.days[d.days.length - 1], false);
  // Under the chart, a few facts of the way there: [label, value, note, tone]
  const facts = [];
  if (s.drop.amount) {
    const from = s.drop.high ? `From its high on ${calcDay(s.drop.high)}` : "From the start";
    facts.push(["Worst drop", `${calcMoney(-s.drop.amount)} (${calcPct(-s.drop.share, 0)})`,
      `${from} to ${calcDay(s.drop.low)}; ${s.drop.back ? `back above it by ${calcDay(s.drop.back)}` : "not back above it by the end"}`, "loss"]);
  }
  if (s.trades && s.under.days > 1 && !s.stopped) {
    facts.push(["Longest without a new high", plural(s.under.days, "trading day"),
      `${s.under.from ? `After ${calcDay(s.under.from)}` : "From the start"}${s.under.back ? "" : ", and still counting"}`]);
  }
  if (s.most_open.positions) {
    facts.push(["Most in trades at once", bare(s.tied_up.amount),
      `${s.tied_up.share ? `${Math.round(s.tied_up.share * 100)}% of what it had then, ` : ""}on ${calcDay(s.tied_up.day)}`]);
    const size = s.most_open.contracts !== s.most_open.positions ? `${plural(s.most_open.contracts, "contract")} in all` : "";
    const usual = s.usual_open && s.usual_open !== s.most_open.positions ? `on a usual day up to ${s.usual_open}` : "";
    facts.push(["Trades open together", s.most_open.positions === 1 ? "One at a time" : `Up to ${s.most_open.positions}`,
      capitalized([size, usual].filter(Boolean).join("; "))]);
  }
  if (s.contracts.grow && s.trades) facts.push(["Contracts a trade", `${s.contracts.least} to ${s.contracts.most}`, "As the account changed"]);
  fill($("calc-facts"), facts.map(([label, value, note, shade]) => el("div", { class: "calc-fact" },
    el("div", { class: "calc-fact-label", text: label }),
    el("div", { class: `calc-fact-value${shade ? ` ${shade}` : ""}`, text: value }),
    el("div", { class: "calc-fact-note", text: note }))));
}

// --- month by month ---

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function drawCalcMonths() {
  const d = state.calc.data, box = $("calc-months");
  const years = Object.keys(d.years).sort();
  const spread = Math.max(1, ...Object.values(d.months).map(([p]) => Math.abs(p)));
  const neutral = css("--surface-2"), up = css("--up"), down = css("--down");
  const cells = [el("div", { class: "calc-month-head" }), ...MONTHS.map((m) => el("div", { class: "calc-month-head", text: m })),
    el("div", { class: "calc-month-head", text: "Year" }), el("div", { class: "calc-month-head", text: "%" })];
  for (const year of years) {
    cells.push(el("div", { class: "calc-month-year", text: year }));
    MONTHS.forEach((name, i) => {
      const key = `${year}-${String(i + 1).padStart(2, "0")}`, found = d.months[key];
      if (!found) { cells.push(el("div", { class: "calc-month blank" })); return; }
      const [pnl, trades] = found;
      if (!trades) { cells.push(el("div", { class: "calc-month blank", title: `${name} ${year}: no trades` })); return; }
      const cell = el("div", { class: "calc-month", text: shortMoney(pnl),
        title: `${name} ${year}: ${money(pnl)} over ${plural(trades, "trade")}` });
      const strength = pnl ? 0.12 + 0.78 * Math.min(1, Math.abs(pnl) / spread) : 0;
      cell.style.background = mix(neutral, pnl >= 0 ? up : down, strength);
      if (strength > 0.55) cell.style.color = "#fff";
      cells.push(cell);
    });
    const y = d.years[year];
    cells.push(el("div", { class: `calc-month-total ${tone(y.pnl)}`, text: y.trades ? shortMoney(y.pnl) : "–", title: `${year}: ${money(y.pnl)} over ${plural(y.trades, "trade")}, from ${dollars(y.start)} to ${dollars(y.end)}` }));
    cells.push(el("div", { class: `calc-month-total ${tone(y.pnl)}`, text: y.trades && y.start > 0 ? calcPct(y.pnl / y.start, 0) : "–",
      title: "What the year made against the balance it began with" }));
  }
  fill(box, cells);
}

// --- the strategies ---

document.querySelectorAll("#calc-show button").forEach((button) => button.addEventListener("click", () => {
  state.calc.show = button.dataset.show;
  drawCalcStrategies();
}));
$("calc-family").addEventListener("change", (event) => { state.calc.family = event.target.value; drawCalcStrategies(); });
$("calc-find").addEventListener("input", (event) => { state.calc.find = event.target.value.trim().toLowerCase(); drawCalcStrategies(); });
document.querySelectorAll("#calc-table th[data-key]").forEach((th) => th.addEventListener("click", () => {
  const key = th.dataset.key, c = state.calc;
  c.sort = { key, asc: c.sort.key === key ? !c.sort.asc : key === "name" };
  drawCalcStrategies();
}));

function calcChoose(names, chosen, picked = null) {
  const c = state.calc;
  for (const name of names) {
    if (chosen) c.leave.delete(name); else c.leave.add(name);
  }
  c.picked = picked;
  saveSetting("calcLeave", [...c.leave]);
  drawCalcInputs();
  drawCalcStrategies();
  calcSoon();
}

const calcNames = () => (state.calc.data && state.calc.data.strategies ? state.calc.data.strategies.map((s) => s.name) : []);
$("calc-all").addEventListener("click", () => calcChoose(calcNames(), true));
$("calc-none").addEventListener("click", () => calcChoose(calcNames(), false));
// The best of the days before: up to ten that made money then, never one that lost
$("calc-before").addEventListener("click", () => {
  const d = state.calc.data;
  if (!d || !d.before || !d.before.days) return;
  const best = d.strategies.filter((s) => s.before > 0).sort((a, b) => b.before - a.before || a.name.localeCompare(b.name))
    .slice(0, CALC_BEST).map((s) => s.name);
  calcChoose(calcNames(), false);
  calcChoose(best, true, { source: d.source, first: d.before.first, last: d.before.last, found: best.length });
});
$("calc-check-all").addEventListener("change", (event) => calcChoose(calcShown().map((s) => s.name), event.target.checked));

function calcShown() {
  const c = state.calc;
  if (!c.data || !c.data.strategies) return [];
  const rows = c.data.strategies.filter((s) => (c.show === "all" || (c.show === "chosen") !== c.leave.has(s.name))
    && (!c.family || s.family === c.family)
    && (!c.find || s.name.includes(c.find) || (s.description || "").toLowerCase().includes(c.find)));
  const { key, asc } = c.sort, sign = asc ? 1 : -1;
  const value = (s) => (key === "name" ? s.name : key === "account" ? (s.account ? s.account.pnl : null) : s[key]);
  return rows.sort((a, b) => {
    const x = value(a), y = value(b);
    if (x == null || y == null) return (x == null) - (y == null) || a.name.localeCompare(b.name);  // (none: last)
    return (x < y ? -1 : x > y ? 1 : 0) * sign || a.name.localeCompare(b.name);
  });
}

function drawCalcStrategies() {
  const c = state.calc, d = c.data;
  if (!d || !d.strategies) return;
  document.querySelectorAll("#calc-show button").forEach((b) => b.classList.toggle("active", b.dataset.show === c.show));
  document.querySelectorAll("#calc-table th[data-key]").forEach((th) => {
    th.classList.toggle("sorted", th.dataset.key === c.sort.key);
    th.classList.toggle("asc", th.dataset.key === c.sort.key && c.sort.asc);
  });
  const families = [...new Set(d.strategies.map((s) => s.family))].sort();
  const select = $("calc-family");
  if (select.dataset.key !== families.join("|")) {
    select.dataset.key = families.join("|");
    select.replaceChildren(el("option", { value: "", text: "All families" }), ...families.map((f) => el("option", { value: f, text: f })));
    if (!families.includes(c.family)) c.family = "";
    select.value = c.family;
  }
  const chosen = d.strategies.filter((s) => !c.leave.has(s.name)).length;
  const asked = d.summary ? d.summary.contracts : { asked: c.contracts, grow: c.grow };
  const size = asked.grow ? `${contractWords(asked.asked)} (the starting size)` : contractWords(asked.asked);
  $("calc-strategies-sub").textContent = `${chosen} of ${d.strategies.length} chosen. Every amount is after fees.`;
  fill($("calc-key"), [
    el("dt", { text: "In this account" }),
    el("dd", { text: "What its trades added to the balance above: only the ones the money paid for. The chosen ones add up to the account's result." }),
    el("dt", { text: "On its own" }),
    el("dd", { text: `What it made by itself over these days, ${size}, as if money were no object.` }),
  ]);
  const before = d.before.days ? `the ${plural(d.before.days, "trading day")} before these (${calcDay(d.before.first)} to ${calcDay(d.before.last)})` : null;
  const button = $("calc-before");
  button.disabled = !before;
  button.title = before ? `Chooses up to ${CALC_BEST} that made the most over ${before}, of those that made money then: what choosing by past results would really have chosen`
    : "No days are kept before these to choose by";
  // The choice by the days before holds only for the days it was made by
  const p = c.picked, held = p && before && p.source === d.source && p.first === d.before.first && p.last === d.before.last;
  const few = held && p.found < CALC_BEST ? (p.found ? ` Only ${plural(p.found, "strategy", "strategies")} made money then, so ${p.found === 1 ? "that one is" : `those ${p.found} are`} chosen.` : " None of them made money then, so none is chosen.") : "";
  fill($("calc-pick-note"), held ? [`Chosen by what they made over ${before}, as you'd have had to choose.${few}`]
    : p ? ["Those were chosen by the days before other dates: press the button again to choose by the days before these."]
      : chosen < d.strategies.length ? ["Choosing by what made money on these same days is ", el("span", { "data-term": "hindsight", text: "hindsight" }),
        ": it always looks good, and says little about the days to come."] : []);
  const shown = calcShown();
  const all = $("calc-check-all"), listedIn = shown.filter((s) => !c.leave.has(s.name)).length;
  all.checked = shown.length > 0 && listedIn === shown.length;
  all.indeterminate = listedIn > 0 && listedIn < shown.length;
  if (!shown.length) {
    fill($("calc-rows"), [el("tr", {}, el("td", { colspan: "7", class: "muted calc-none", text: "No strategy here matches." }))]);
    return;
  }
  fill($("calc-rows"), shown.map((s) => {
    const box = el("input", { type: "checkbox", "aria-label": `Choose ${s.name}` });
    box.checked = !c.leave.has(s.name);
    box.addEventListener("click", (event) => event.stopPropagation());
    box.addEventListener("change", () => calcChoose([s.name], box.checked));
    const row = el("tr", { class: `clickable${c.leave.has(s.name) ? "" : " chosen"}`, title: s.description || null },
      el("td", { class: "check-col" }, box),
      el("td", { class: "calc-name" }, el("div", { class: "strong", text: s.name }), el("div", { class: "muted small", text: s.family })),
      el("td", { class: "num", text: s.trades.toLocaleString("en-US") }),
      el("td", { class: "num calc-won-col", text: s.won == null ? "–" : `${Math.round(s.won * 100)}%` }),
      calcAccountCell(s, !c.leave.has(s.name)),
      el("td", { class: `num ${tone(s.pnl)}`, text: s.trades ? calcMoney(s.pnl) : "–" }),
      el("td", { class: `num calc-before-col ${tone(s.before || 0)}`, text: s.before == null ? "–" : calcMoney(s.before) }));
    row.addEventListener("click", () => calcChoose([s.name], c.leave.has(s.name)));
    return row;
  }));
}

// What a chosen strategy's trades did in this account (the answer for the choice just made comes
// a moment after it), and how many of its trades the money paid for
function calcAccountCell(s, chosen) {
  const a = s.account;
  if (!chosen) return el("td", { class: "num muted", text: "–", title: "Not chosen" });
  if (!a) return el("td", { class: "num muted", text: "…", title: "Working it out" });
  const missed = a.skipped || a.cut;
  const title = `${plural(a.trades, "trade")} of its ${s.trades.toLocaleString("en-US")} taken here`
    + `${a.skipped ? `; ${a.skipped.toLocaleString("en-US")} skipped, the cash free then couldn't pay for them` : ""}`
    + `${a.cut ? `; ${a.cut.toLocaleString("en-US")} in fewer contracts than asked` : ""}`;
  return el("td", { class: "num calc-account", title },
    el("div", { class: `strong ${tone(a.pnl)}`, text: s.trades ? calcMoney(a.pnl) : "–" }),  // (none taken: $0)
    missed && s.trades ? el("div", { class: "muted small", text: `took ${a.trades.toLocaleString("en-US")} of ${s.trades.toLocaleString("en-US")}` }) : null);
}

// --- how it's counted ---

function drawCalcHow() {
  const c = state.calc, d = c.data, kept = d && d.kept;
  const since = kept ? calcDay(kept.first) : null;
  fill($("calc-how"), [
    el("li", { text: c.source === "paper"
      ? `Paper trading: every fill each strategy made in the bot's own paper accounts, on each finished session${since ? ` since ${since}` : ""}. A strategy that didn't run on a day adds nothing that day.`
      : `The replay at real option prices: every day${since ? ` since ${since}` : " since 2023"} through the bot's own engine, limits and fees, at the real bid and ask of each same-day option by the minute, each strategy as it trades now. It's the Big & ordinary days page's replay, and the evening run adds each new day.` }),
    el("li", { text: "Each trade there is one contract after fees. Here it's multiplied by your contracts a trade, fees and all: a bigger order is counted at the same prices, which a real one may not get." }),
    el("li", { text: `"Grow with it" sets the contracts each morning from the balance the evening before: your number of contracts for every ${bare(calcAmount())} in the account, rounded, at least 1 and at most ${d ? d.most_contracts : 100}.` }),
    el("li", { text: "The strategies chosen trade from one account, each as it traded on its own, and every trade has to be paid for when it opens: an option bought ties up what it cost, a credit spread its width, until it closes. A trade the free cash can't pay for is bought in fewer contracts, or skipped, as a real account would have to. Asked for more contracts than the money pays for, each trade takes what the free cash buys, often all of it, so one trade can swing the whole account." }),
    el("li", { text: c.source === "paper"
      ? "What a trade cost is its own fill in paper trading."
      : "The replay keeps each trade's result, not its price, so a trade is counted as costing what the option nearest the money asked that minute, times what that strategy's own paper trades paid against it (one that buys cheap far-out options pays a fraction of it, one that buys in the money more). Set that way, the estimate matches the paper trades in the middle; one trade at a time, half come within 4% under to 17% over what was really paid." }),
    el("li", { text: "The strategies list shows each one two ways. In this account: what its trades added here, only the ones the money paid for and at the contracts it could pay for, so the chosen ones add up to the account's result. On its own: what it made by itself at your contracts a trade, as if money were no object, which is what to compare strategies by." }),
    el("li", { text: "The account stops for good once it has nothing left, or once it has lost your most to lose in all (checked at each day's close, so that day can go past it). A most to lose of all it starts with, or more, is the same as none. The starting money and the most to lose begin as your own numbers from Ready for real money, once they're set there." }),
    el("li", { text: "Holding SPY: the same money buys SPY at the first day's open and holds it to the last day's close. Price only: its dividends, a little over 1% a year, are left out." }),
    el("li", { text: "This describes days gone and changes no trade. The years since 2023 were looked at again and again while these strategies were built and tested, and choosing them by what they made on the same days always looks good. The honest test is days not yet seen: paper trading from here, and the Big & ordinary days page's New days." }),
  ]);
}

window.addEventListener("resize", () => { if (state.view === "calculator" && state.calc.data) drawCalcInputs(); });

// --- the command palette (⌘K) ---

const PAGES = [
  ["today", "Today"], ["yesterday", "Yesterday"], ["scanner", "Scanner"], ["performance", "Performance"], ["calculator", "Calculator"], ["strategies", "Strategies"],
  ["kinds", "Big & ordinary days"], ["swing", "Swing trades"], ["research", "Exit lab"], ["conditions", "Conditions"], ["learning", "Machine learning"], ["news", "News"],
  ["data", "Data & service"], ["glossary", "Glossary"], ["changes", "What's new"],
  ["messages", "Messages"], ["help", "Help: what to do when…"],
];
state.palette = { items: [], active: 0 };

function paletteItems() {
  const keys = (id) => (VIEWS.includes(id) ? `⌘${(VIEWS.indexOf(id) + 1) % 10}` : id === "help" ? "⌘?" : "");
  const pages = PAGES.map(([id, label]) => ({ group: "Pages", label, hint: keys(id), icon: "chevron", run: () => (id === "today" ? openDay("today") : show(id)) }));
  const actions = [
    { label: "New strategy", hint: "build your own", run: () => openBuilder() },
    { label: "This week on a page (to print)", hint: "report", run: () => openReport() },
    { label: "Take the tour", hint: "each page, briefly", run: () => startTour() },
    { label: "Refresh now", hint: "⌘R", run: () => refresh() },
    { label: "Keyboard shortcuts", hint: "?", run: () => showKeys() },
    { label: "Previous trading day", hint: "⌘[", run: () => stepDay(-1) },
    { label: "Back to today", run: () => { dayInput.value = todayNY(); show("today"); refreshToday(); } },
    { label: "Turn off chart studies", run: () => { state.studies = { price: [], lower: "" }; saveSetting("studies", state.studies); buildStudiesMenu(); show("today"); refreshStudies(); } },
  ].map((a) => ({ group: "Commands", icon: "check", ...a }));
  const rows = state.strategies ? state.strategies.rows : [];
  const strategies = rows.map((r) => ({ group: "Strategies", label: r.name, hint: r.family, icon: "up", run: () => show("strategy", r.name) }));
  const labs = rows.filter((r) => r.style !== "spread").map((r) => ({
    group: "Exit lab", label: `Exit lab: ${r.name}`, hint: "other exits", icon: "up",
    run: () => { state.research.scope = `strategy:${r.name}`; state.research.data = null; state.research.hold = null; show("research"); refreshResearch(); },
  }));
  const terms = Object.values(state.glossary.byId).map((t) => ({
    group: "Glossary", label: t.term, also: t.also.join(" "), hint: "what it means", icon: "chevron", run: () => openTerm(t.id),
  }));
  const help = Object.values(state.help.byId).map((e) => ({
    group: "Help", label: e.title, also: e.also.join(" "), hint: "what to do", icon: "chevron", run: () => openGuide(e.id),
  }));
  return [...pages, ...actions, ...strategies, ...labs, ...terms, ...help];
}

// How well `label` matches what's typed: whole-word starts beat substrings beat letters in order.
function matchScore(label, query) {
  const l = label.toLowerCase(), q = query.toLowerCase().trim();
  if (!q) return 1;
  if (l.startsWith(q)) return 4;
  if (l.includes(` ${q}`) || l.includes(`-${q}`) || l.includes(`:${q}`)) return 3;
  if (l.includes(q)) return 2;
  let i = 0;
  for (const ch of l) if (ch === q[i]) i++;
  return i === q.length ? 1 : 0;
}

function renderPalette() {
  const query = $("palette-input").value;
  const all = paletteItems();
  // (a glossary term also answers to its other names; it and the exit labs only when typed for)
  const scored = all.map((item, order) => ({ item, order, score: Math.max(matchScore(item.label, query), item.also ? matchScore(item.also, query) - 1 : 0) }))
    .filter((x) => x.score > 0 && (query.trim() || !["Exit lab", "Glossary", "Help"].includes(x.item.group)))
    .sort((a, b) => b.score - a.score || a.order - b.order)
    .slice(0, 40);
  const items = scored.map((x) => x.item);
  state.palette.items = items;
  state.palette.active = Math.min(state.palette.active, Math.max(items.length - 1, 0));
  const list = $("palette-list");
  if (!items.length) {
    list.replaceChildren(el("div", { class: "palette-empty", text: "Nothing matches." }));
    return;
  }
  const kids = [];
  let group = null;
  items.forEach((item, i) => {
    if (!query.trim() && item.group !== group) {
      group = item.group;
      kids.push(el("div", { class: "palette-group", text: group }));
    }
    const row = el("div", { class: `palette-item ${i === state.palette.active ? "active" : ""}`, role: "option" },
      icon(item.icon), el("span", { text: item.label }), item.hint ? el("span", { class: "hint", text: item.hint }) : null);
    row.addEventListener("mousemove", () => { if (state.palette.active !== i) { state.palette.active = i; renderPalette(); } });
    row.addEventListener("click", () => runPalette(i));
    kids.push(row);
  });
  list.replaceChildren(...kids);
  const active = list.querySelector(".palette-item.active");
  if (active) active.scrollIntoView({ block: "nearest" });
}

async function openPalette() {
  closeMenus();
  $("palette").classList.remove("hidden");
  $("palette-input").value = "";
  state.palette.active = 0;
  renderPalette();
  $("palette-input").focus();
  if (!state.strategies) {
    await loadStrategies();
    renderPalette();
  }
}

function closePalette() {
  $("palette").classList.add("hidden");
}

function runPalette(i) {
  const item = state.palette.items[i];
  closePalette();
  if (item) item.run();
}

$("palette-input").addEventListener("input", () => { state.palette.active = 0; renderPalette(); });
$("palette").addEventListener("click", (event) => { if (event.target === $("palette")) closePalette(); });
$("palette-input").addEventListener("keydown", (event) => {
  const n = state.palette.items.length;
  if (event.key === "ArrowDown") { event.preventDefault(); state.palette.active = (state.palette.active + 1) % Math.max(n, 1); renderPalette(); }
  else if (event.key === "ArrowUp") { event.preventDefault(); state.palette.active = (state.palette.active - 1 + n) % Math.max(n, 1); renderPalette(); }
  else if (event.key === "Enter") { event.preventDefault(); runPalette(state.palette.active); }
  else if (event.key === "Escape") { event.preventDefault(); closePalette(); }
  event.stopPropagation();
});

// --- Strategies ---

const STYLE_NAMES = { scalp: "Scalp", day: "Day trade", spread: "Spread" };

document.querySelectorAll("#style-filter button").forEach((button) => {
  button.addEventListener("click", () => {
    state.style = button.dataset.style;
    document.querySelectorAll("#style-filter button").forEach((b) => b.classList.toggle("active", b === button));
    drawScoreboard();
  });
});

$("family-filter").addEventListener("change", (event) => {
  state.family = event.target.value;
  drawScoreboard();
});

$("filter").addEventListener("input", (event) => {
  state.filter = event.target.value.trim().toLowerCase();
  drawScoreboard();
});

document.querySelectorAll("#scoreboard th[data-key]").forEach((th) => {
  th.addEventListener("click", () => {
    const key = th.dataset.key;
    state.sort = { key, asc: state.sort.key === key ? !state.sort.asc : ["name", "style", "family"].includes(key) };
    drawScoreboard();
  });
});

function styleBadge(style) {
  return el("span", { class: `badge style-${style}`, text: STYLE_NAMES[style] || style });
}

// The report card's grades: label, badge class, what it means
const GRADES = {
  promising: ["Promising", "grade-promising", "A gain, even allowing for luck"],
  unclear: ["Unclear", "grade-unclear", "Can't tell skill from luck yet"],
  losing: ["Losing", "grade-losing", "A loss, even read optimistically"],
  "too early": ["Too early", "grade-early", "Not enough trades or days yet"],
};
const GRADE_ORDER = Object.keys(GRADES);

function gradeBadge(g) {
  if (!g) return el("span", { class: "badge grade-early", text: "Not scored", title: "Scored after the next close" });
  const [label, cls] = GRADES[g.verdict];
  return el("span", { class: `badge ${cls}`, text: label, title: g.explanation });
}

// A strategy's grade in the candle test: its entries replayed on weeks of minute candles.
function candlesBadge(c) {
  if (!c) return el("span", { class: "muted", text: "–" });
  if (c.left_out) return el("span", { class: "badge grade-early", text: "n/a", title: `Not replayed from candles: it ${c.left_out}.` });
  const [label, cls] = GRADES[c.verdict];
  const cents = (x) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x * 100).toFixed(1)}¢`;
  const years = Object.entries(c.years || {});
  const byYear = years.length > 1 ? ` By year, an average day: ${years.map(([y, v]) => `${y} ${money(v)}`).join(", ")}.` : "";
  const share = c.alike == null ? "" : `${Math.round(c.alike * 100)}% of its entries on these candles are the ones the bot's own feed gives`;
  const alike = !share ? "" : c.relative
    ? ` Only ${share}: the two feeds count volume differently, so this is about a near relative of the strategy.`
    : ` ${share}.`;
  const f = c.fresh;
  const fresh = !f ? "" : f.per_trade == null
    ? " No entries on 2016 to 2022, the years none of the strategies was built on."
    : ` On 2016 to 2022, years none of the strategies was built on: ${cents(f.move)} its way, ${money(f.per_trade)} a trade, ${GRADES[f.verdict][0].toLowerCase()}, a gain in ${f.years_up} of the 7 years: ${f.holds ? "it holds up" : "it doesn't hold up"} by the rule fixed before testing.`;
  const title = c.trades
    ? `${plural(c.trades, "entry", "entries")} on ${plural(c.days, "day")} of minute candles: SPY went their way by ${cents(c.move)} on average (an option needs about ${cents(c.needs)}), about ${money(c.per_trade)} a trade after costs.${byYear}${alike}${fresh}`
    : `No entries on ${plural(c.days, "day")} of minute candles.${fresh}`;
  return el("span", { class: `badge ${cls}${c.relative ? " relative" : ""}`, text: label, title });
}

function drawCandlesCheck(c) {
  const box = $("candles-check");
  box.classList.toggle("hidden", !c || !c.days);
  if (!c || !c.days) return;
  const dated = { month: "short", day: "numeric", ...(c.first.slice(0, 4) !== c.last.slice(0, 4) ? { year: "numeric" } : {}) };
  const span = `${longDay(c.first, dated)} to ${longDay(c.last, dated)}`;
  const grades = GRADE_ORDER.map((v) => `${c.counts[v] || 0} ${GRADES[v][0].toLowerCase()}`).join(", ");
  const needs = ((c.cost + c.drag) / 50 * 100).toFixed(1);
  const checked = c.checked.days
    ? ` The estimate is set against real option prices on the ${plural(c.checked.days, "recorded day")}, and what it overstated there ($${c.drag.toFixed(2)} a trade) is taken off.`
    : "";
  const a = c.alike;
  const alike = a && a.share != null
    ? ` On the ${plural(a.days, "day")} that also have candles from the bot's own feed, ${Math.round(a.share * 100)}% of the entries are the same${a.relatives ? `; ${plural(a.relatives, "strategy has", "strategies have")} under half in common (outlined): they read volume, which the two feeds count differently, so theirs is a near relative's result` : ""}.`
    : "";
  const f = c.fresh;
  const held = f && (f.holds.length ? `${f.holds.join(", ")} held up` : "none held up");
  const fresh = !f ? "" : ` Then on ${plural(f.days, "day")} of 2016 to 2022, years none of them was built on, the ${f.tested} that can be replayed there, by a rule fixed before testing (promising there, a gain in 5 of the 7 years, and over 2023 on): ${held}.`;
  box.textContent = `Candles: each strategy's entries were also replayed on ${plural(c.days, "day")} of minute candles (${span}), following SPY to the strategy's own exit: ${grades}; ${c.left_out} can't be replayed from candles. An option needs SPY to go its way by about ${needs}¢ a trade to pay for itself.${checked}${alike}${fresh} It can rule entries out; it can't prove a profit.`;
}

// The switching account: each month the ten strategies that did best lately, on paper.
function drawSwitching(s) {
  $("switching-card").classList.toggle("hidden", !s);
  if (!s) return;
  const t = s.totals, v = s.verdict;
  const dated = { month: "long", day: "numeric", year: "numeric" };
  const monthOf = (m, more = {}) => longDay(`${m}-01`, { month: "long", ...more });
  $("switching-sub").textContent = v
    ? `Judged once, on ${longDay(v.judged, dated)}. ${v.words}`
    : `Each month, the ${s.top} strategies that made the most over the ${s.memory} trading days before it. Judged once, at its ${s.judge.days}th day: ${plural(t.days, "day")} so far.`;
  $("switching-table").classList.toggle("hidden", !t.days);
  $("switching-empty").classList.toggle("hidden", t.days > 0);
  $("switching-next").textContent = t.months.length
    ? `${monthOf(t.months[0].month)}'s ${s.top} are chosen. The first day is ${longDay(s.since, dated)}.`
    : `The first ${s.top} are chosen the evening before ${longDay(s.since, dated)}, its first day.`;
  const result = (mine, average) => el("td", { class: "num" },
    el("span", { class: `strong ${tone(mine)}`, text: money(mine) }),
    el("span", { class: "flag below", text: `${s.top} average ones: ${money(average)}` }));
  const row = (name, m) => el("tr", {},
    el("td", { class: "strong nowrap", text: name }),
    el("td", { class: "num", text: String(m.days) }),
    el("td", { class: "num muted", text: String(m.quiet) }),
    result(m.switching, m.average),
    result(m.switching_all, m.average_all),
  );
  const months = t.months.filter((m) => m.days).reverse();
  fill($("switching-rows"), [
    ...(months.length > 1 ? [row("In all", t)] : []),
    ...months.map((m) => row(monthOf(m.month, { year: "numeric" }), m)),
  ]);
  const last = t.months[t.months.length - 1];
  const names = !last ? "" : Object.entries(last.by).map(([n, x]) => (last.days ? `${n} ${money(x)}` : n)).join(", ");
  $("switching-note").textContent = [
    last ? `${monthOf(last.month)}'s ${s.top}: ${names}.` : "",
    t.days ? `Its worst fall so far, sitting out the quiet days: ${money(-t.worst_drop)}.` : "",
    s.left_out ? `${plural(s.left_out, "day")} left out, when the paper trader didn't start most of the strategies.` : "",
    "One contract a trade, from the bot's own paper fills. It changes nothing about how the bot trades. Over the past years, following recent winners didn't beat luck, so the likeliest answer is \u201cunclear\u201d.",
  ].filter(Boolean).join(" ");
}

// Whether picking past winners would have worked: the picker's rule over the minute history.
function drawWinners(w) {
  const card = $("winners-card");
  card.classList.toggle("hidden", !w || !w.days);
  if (!w || !w.days) return;
  const dated = { month: "short", day: "numeric", ...(w.first.slice(0, 4) !== w.last.slice(0, 4) ? { year: "numeric" } : {}) };
  $("winners-sub").textContent = `The picker's rule, replayed over ${plural(w.days, "day")} of minute candles (${longDay(w.first, dated)} to ${longDay(w.last, dated)})`;
  $("winners-summary").textContent = w.verdict;
  // The verdict is enough most days: the numbers behind it open on demand
  if (state.winnersOpen === undefined) state.winnersOpen = loadSetting("winnersOpen", false);
  const toggle = $("winners-toggle");
  toggle.textContent = state.winnersOpen ? "Hide the numbers" : "Show the numbers";
  toggle.setAttribute("aria-expanded", String(state.winnersOpen));
  $("winners-table").classList.toggle("hidden", !state.winnersOpen);
  $("winners-note").classList.toggle("hidden", !state.winnersOpen);
  $("winners-random").textContent = `${w.top} at random`;
  fill($("winners-rows"), w.rules.map((r, i) => {
    const judged = r.verdict !== "too early";
    const [label, cls] = GRADES[r.verdict];
    const years = Object.entries(r.years);
    const byYear = years.length > 1 ? ` By year: ${years.map(([y, v]) => `${y} ${money(v)}`).join(", ")}.` : "";
    const range = judged
      ? `Somewhere between ${money(r.low)} and ${money(r.high)} a day, allowing for the ${plural(w.rules.length, "memory", "memories")} tried.${byYear}`
      : `${plural(r.trades, "trade")} on ${plural(r.test_days, "test day")} so far: too few to grade.`;
    const luck = r.edge == null ? "" : r.informed
      ? `More than luck: even the cautious end of its range, ${money(r.edge_low)} a day, is ahead.`
      : `Could be luck: the cautious end of its range is ${money(r.edge_low)} a day.`;
    const picked = r.picked.slice(0, 3).map(([name]) => name).join(", ");
    const shares = r.picked.map(([name, share]) => `${name} on ${Math.round(share * 100)}% of days`).join(", ");
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: plural(r.lookback, "day") }), i === 0 ? el("span", { class: "flag", text: "the picker's" }) : null),
      el("td", { class: "num", text: r.test_days.toLocaleString("en-US") }),
      el("td", { class: `num strong ${judged ? tone(r.per_day) : "muted"}`, text: r.test_days ? money(r.per_day) : "–", title: range }),
      el("td", {}, el("span", { class: `badge ${cls}`, text: label, title: range })),
      el("td", { class: "num muted", text: r.random == null ? "–" : money(r.random) }),
      el("td", { class: `num ${r.informed ? `strong ${tone(r.edge)}` : "muted"}`, text: r.edge == null ? "–" : money(r.edge), title: luck }),
      el("td", { class: "muted", text: picked || "–", title: shares ? `${shares}. ${Math.round(r.day_trades * 100)}% of its picks were day trades.` : "" }),
    );
  }));
  $("winners-note").textContent = `Each day's picks are the ${w.top} strategies that made the most over the days before it, among those that made money, as the bot's picker chooses; a day with none is sat out. Estimated from SPY's candles, as the Candles column is. ${w.top} at random: what ${w.top} strategies picked without looking made on the same days. Trade for trade: the picks against as many trades of the same kind (scalp or day trade) picked at random that day, which takes out the advantage of simply trading less; it's colored only when it's more than luck.`;
}

$("winners-toggle").addEventListener("click", () => {
  state.winnersOpen = !state.winnersOpen;
  saveSetting("winnersOpen", state.winnersOpen);
  drawWinners(state.strategies && state.strategies.winners);
});

// How many separate ideas the strategies are: the groups that end up in the same trades.
function drawOverlap(o) {
  $("overlap-card").classList.toggle("hidden", !o);
  if (!o) return;
  $("overlap-sub").textContent = `Every backtested trade on ${plural(o.days, "recorded day")}, set against every other strategy's`;
  $("overlap-summary").textContent = o.verdict;
  if (state.overlapOpen === undefined) state.overlapOpen = loadSetting("overlapOpen", false);
  const open = state.overlapOpen && o.groups.length > 0;
  const toggle = $("overlap-toggle");
  toggle.classList.toggle("hidden", !o.groups.length);
  toggle.textContent = open ? "Hide the groups" : "Show the groups";
  toggle.setAttribute("aria-expanded", String(open));
  $("overlap-table").classList.toggle("hidden", !open);
  $("overlap-note").classList.toggle("hidden", !open);
  fill($("overlap-rows"), o.groups.map((g) => el("tr", {},
    el("td", { class: "strong", text: g.stands_for }),
    el("td", { text: g.members.slice(1).join(", ") }),
    el("td", { class: "num strong", text: `${Math.round(g.alike * 100)}%` }),
    el("td", { class: "num", text: g.trades.toLocaleString("en-US") }),
    el("td", { class: "num", text: g.different.toLocaleString("en-US") }),
  )));
  const alone = o.alone.length ? ` ${plural(o.alone.length, "strategy stands", "strategies stand")} alone: ${o.alone.join(", ")}.` : "";
  const thin = o.thin.length ? ` ${plural(o.thin.length, "strategy hasn't", "strategies haven't")} made ${o.min_trades} trades yet, so ${o.thin.length === 1 ? "it isn't" : "they aren't"} placed.` : "";
  $("overlap-note").textContent = `Two trades count as one when they face the same way (both calls, both puts, or the same kind of spread) and are held together for at least half of the shorter one. A group is strategies that share at least ${Math.round(o.alike * 100)}% of their trades on average.${alone}${thin} Nothing is pruned and no grade changes: when the list is next gone through, there's little point keeping more than one of a group.`;
}

$("overlap-toggle").addEventListener("click", () => {
  state.overlapOpen = !state.overlapOpen;
  saveSetting("overlapOpen", state.overlapOpen);
  drawOverlap(state.strategies && state.strategies.overlap);
});

// Whether option sellers were paid: what was priced for SPY's day against what came.
function drawPremium(p) {
  const card = $("premium-card");
  card.classList.toggle("hidden", !p || !p.days);
  if (!p || !p.days) return;
  const dated = { month: "short", day: "numeric", ...(p.first.slice(0, 4) !== p.last.slice(0, 4) ? { year: "numeric" } : {}) };
  $("premium-sub").textContent = `What options priced for SPY's day (Cboe's VIX1D) against what SPY did, over ${plural(p.days, "day")} (${longDay(p.first, dated)} to ${longDay(p.last, dated)})`;
  $("premium-summary").textContent = p.verdict;
  if (state.premiumOpen === undefined) state.premiumOpen = loadSetting("premiumOpen", false);
  const toggle = $("premium-toggle");
  toggle.textContent = state.premiumOpen ? "Hide the numbers" : "Show the numbers";
  toggle.setAttribute("aria-expanded", String(state.premiumOpen));
  $("premium-table").classList.toggle("hidden", !state.premiumOpen);
  $("premium-note").classList.toggle("hidden", !state.premiumOpen);
  const share = (x) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(Math.round(x * 100))}%`;
  fill($("premium-rows"), p.measures.filter((m) => m.days).map((m) => {
    const luck = m.more_than_luck
      ? `More than luck: even the cautious end of its range, ${share(m.kept_low)}, is a gain.`
      : `Could be luck: the cautious end of its range is ${share(m.kept_low)}.`;
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: m.label }), el("span", { class: "flag", text: m.note })),
      el("td", { class: "num", text: m.days.toLocaleString("en-US") }),
      el("td", { class: "num", text: `±${m.implied.toFixed(2)}%` }),
      el("td", { class: "num", text: `±${m.actual.toFixed(2)}%` }),
      el("td", { class: `num ${m.more_than_luck ? `strong ${tone(m.kept)}` : "muted"}`, text: share(m.kept), title: luck }),
      el("td", { class: "num muted", text: `${Math.round(m.beyond * 100)}%` }),
      el("td", { class: "muted", text: Object.entries(m.years).map(([y, kept]) => `${y} ${share(kept)}`).join(", ") }),
    );
  }));
  const s = p.straddle, own = p.own;
  const straddle = s
    ? ` The straddle: one call and one put at SPY's price, sold at 9:35 and held to the close, priced at ${Math.round(s.ratio * 100)}% of the index's formula (what real ones cost on ${plural(s.calibrated_on, "recorded day")}). By year, an average day before costs: ${Object.entries(s.years).map(([y, x]) => `${y} ${money(x)}`).join(", ")}.`
    : "";
  const sellers = own
    ? ` Your own sellers so far (${own.strategies} spread strategies, in paper): ${plural(own.trades, "trade")} on ${plural(own.days, "day")}, ${money(own.mid)} at the midpoint, ${money(own.net)} after ${dollars(own.costs)} of costs. Far too few to judge.`
    : "";
  $("premium-note").textContent = `Sellers kept: of what the whole range of options was paid for the day's movement, the share the movement didn't take back; it's colored only when it's more than luck. Moved more: the days SPY moved more than was priced.${straddle}${sellers} It measures the market, not a strategy: a covered spread buys its wings and pays its costs out of this.`;
}

$("premium-toggle").addEventListener("click", () => {
  state.premiumOpen = !state.premiumOpen;
  saveSetting("premiumOpen", state.premiumOpen);
  drawPremium(state.strategies && state.strategies.premium);
});

function drawReportCard(rc) {
  const counts = rc.counts;
  fill($("grade-counts"), GRADE_ORDER.map((v) => {
    const [label, , meaning] = GRADES[v];
    const n = counts[v] || 0;
    const button = el("button", { class: `grade-count${state.gradeFilter === v ? " active" : ""}`, title: `Show only the ${label.toLowerCase()} ones` },
      el("span", { class: `n ${n && v === "promising" ? "gain" : n && v === "losing" ? "loss" : ""}`, text: n }),
      el("span", { class: "label", text: label }),
      el("span", { class: "meaning", text: meaning }));
    button.addEventListener("click", () => {
      state.gradeFilter = state.gradeFilter === v ? "" : v;
      drawReportCard(rc);
      drawScoreboard();
    });
    return button;
  }));
  document.querySelectorAll("#skip-mode button").forEach((b) => b.classList.toggle("active", b.dataset.mode === rc.mode));
  const graded = GRADE_ORDER.some((v) => v !== "too early" && counts[v]);
  const skipping = rc.skipping.length
    ? ` Skipping ${plural(rc.skipping.length, "strategy", "strategies")} graded losing from the next start.`
    : rc.mode === "auto" ? " Nothing is skipped until it earns trust." : rc.mode === "off" ? " Nothing is skipped." : "";
  $("report-check").textContent = graded || rc.test_days
    ? `${rc.check}${skipping}`
    : `No grades yet: a verdict needs ${rc.min.trades} trades over ${rc.min.days} recorded days, so the first come in about two weeks. ${rc.check}`;
}

document.querySelectorAll("#skip-mode button").forEach((button) => {
  button.addEventListener("click", async () => {
    const mode = button.dataset.mode;
    try {
      await post("/api/report-card", { skip_losers: mode });
      toast({ auto: "Losers will be skipped once the walk-forward check trusts it.",
              on: "Strategies graded losing are skipped from the next start.",
              off: "Every strategy trades, whatever its grade." }[mode]);
      await refreshStrategies();
    } catch (error) {
      toast(`Couldn't change it: ${error.message}`, "error");
    }
  });
});

function visibleRows() {
  const { key, asc } = state.sort;
  return state.strategies.rows
    .filter((r) => !state.gradeFilter || (r.grade ? r.grade.verdict : "too early") === state.gradeFilter)
    .filter((r) => !state.style || r.style === state.style)
    .filter((r) => !state.family || r.family === state.family)
    .filter((r) => !state.filter || [r.name, r.summary, r.family].some((x) => x.toLowerCase().includes(state.filter)))
    .sort((a, b) => {
      if (!a.trades !== !b.trades && !["name", "style", "family"].includes(key)) return a.trades ? -1 : 1;  // untraded last
      const x = a[key] ?? -Infinity, y = b[key] ?? -Infinity;
      const order = typeof x === "string" ? x.localeCompare(y) : x - y;
      return (asc ? order : -order) || a.name.localeCompare(b.name);
    });
}

const sameSet = (a, b) => a.size === b.size && [...a].every((x) => b.has(x));

function checksChanged() {
  const dirty = !sameSet(state.checked, new Set(state.trading));
  $("picks-bar").classList.toggle("hidden", !dirty);
  const n = state.checked.size;
  $("picks-bar-count").textContent = plural(n, "strategy", "strategies");
  $("picks-bar-note").textContent = n ? "checked · trading them starts at the next 9:20 AM start" : "checked";
  $("picks-save").textContent = n ? "Trade the checked strategies" : "Go back to automatic picks";
}

function drawScoreboard() {
  const data = state.strategies;
  if (!data) return;
  const { key, asc } = state.sort;
  document.querySelectorAll("#scoreboard th[data-key]").forEach((th) => {
    th.classList.toggle("sorted", th.dataset.key === key);
    th.classList.toggle("asc", th.dataset.key === key && asc);
  });
  const rows = visibleRows();
  const biggest = Math.max(1, ...rows.map((r) => Math.abs(r.pnl)));
  fill($("score-rows"), rows.map((r) => {
    const bar = el("div", { class: "bar-cell" }, el("div", { class: "axis" }));
    if (r.pnl) {
      const b = el("div", { class: `bar ${r.pnl > 0 ? "pos" : "neg"}`, title: money(r.pnl) });
      b.style.width = `calc(${(Math.abs(r.pnl) / biggest) * 50}% - 1px)`;
      bar.append(b);
    }
    const box = el("input", { type: "checkbox", "aria-label": `Trade ${r.name}` });
    box.checked = state.checked.has(r.name);
    box.addEventListener("click", (event) => event.stopPropagation());
    box.addEventListener("change", () => {
      if (box.checked) state.checked.add(r.name); else state.checked.delete(r.name);
      syncCheckAll(rows);
      checksChanged();
    });
    const row = el("tr", { class: "clickable" },
      el("td", { class: "check-col" }, box),
      el("td", { class: "name-cell" }, el("div", { class: "name", text: r.name, title: r.name }),
        // Under the name: which idea it's a copy of (if the overlap map groups it), then what it does
        r.summary || r.idea ? el("div", { class: "desc", title: r.summary || null }, r.idea ? el("span", {
          class: "idea-tag", text: r.idea.stands_for === r.name ? `+${r.idea.size - 1} like it` : `≈ ${r.idea.stands_for}`,
          title: r.idea.stands_for === r.name
            ? `${plural(r.idea.size - 1, "other strategy", "other strategies")} make${r.idea.size === 2 ? "s" : ""} much the same trades as this one: one idea under ${r.idea.size} names (see "How many separate ideas?" above)`
            : `Makes much the same trades as ${r.idea.stands_for}: one of ${r.idea.size} names for one idea (see "How many separate ideas?" above)`,
        }) : null, r.idea && r.summary ? " · " : null, r.summary || null) : null),
      el("td", { class: "family", text: r.family }),
      el("td", { class: "style-cell" }, styleBadge(r.style)),
      el("td", {}, gradeBadge(r.grade), state.skipping.has(r.name) ? el("span", { class: "badge skipped", text: "skipped" }) : null),
      el("td", {}, candlesBadge(r.candles)),
      el("td", { class: `num strong ${r.trades ? tone(r.pnl) : ""}`, text: r.trades ? money(r.pnl) : "–" }),
      el("td", {}, bar),
      el("td", { class: "num", text: r.trades }),
      el("td", { class: "num", text: r.win_rate == null ? "–" : `${Math.round(r.win_rate * 100)}%` }),
      el("td", { class: "num green-days", text: r.active_days ? `${r.green_days} of ${r.active_days}` : "–" }),
      el("td", { class: "go" }, icon("chevron")),
    );
    row.addEventListener("click", () => show("strategy", r.name));
    return row;
  }));
  syncCheckAll(rows);
  $("score-empty").classList.toggle("hidden", data.days.length > 0);
  $("filter-empty").classList.toggle("hidden", rows.length > 0 || !data.rows.length);
  $("score-days").textContent = data.days.length
    ? `${plural(data.days.length, "day")}, ${longDay(data.days[0], { month: "short", day: "numeric" })}` +
      (data.days.length > 1 ? ` to ${longDay(data.days[data.days.length - 1], { month: "short", day: "numeric" })}` : "")
    : "";
}

function syncCheckAll(rows) {
  const all = $("check-all");
  const checked = rows.filter((r) => state.checked.has(r.name)).length;
  all.checked = rows.length > 0 && checked === rows.length;
  all.indeterminate = checked > 0 && checked < rows.length;
}

$("check-all").addEventListener("change", (event) => {
  for (const r of visibleRows()) {
    if (event.target.checked) state.checked.add(r.name); else state.checked.delete(r.name);
  }
  drawScoreboard();
  checksChanged();
});

async function loadStrategies() {
  state.strategies = await api("/api/strategies");
  const { picks, manual } = state.strategies;
  const before = state.trading;
  state.trading = manual.length ? manual : picks ? picks.strategies : [];
  // Keep unsaved checks; otherwise show what's actually trading next.
  if (sameSet(state.checked, new Set(before))) state.checked = new Set(state.trading);
  return state.strategies;
}

async function refreshStrategies() {
  const data = await loadStrategies();
  const { picks, manual, rows, days, everything } = data;
  $("strategies-sub").textContent =
    `${plural(rows.length, "strategy", "strategies")} · ${days.length ? plural(days.length, "scored day") : "not scored yet"}`;

  // The family menu
  const families = [...new Set(rows.map((r) => r.family))].sort();
  const select = $("family-filter");
  if (select.options.length !== families.length + 1) {
    select.replaceChildren(el("option", { value: "", text: "All families" }),
      ...families.map((f) => el("option", { value: f, text: `${f} (${rows.filter((r) => r.family === f).length})` })));
    select.value = state.family;
  }

  // Counts on the style filter
  document.querySelectorAll("#style-filter button").forEach((b) => {
    const n = b.dataset.style ? rows.filter((r) => r.style === b.dataset.style).length : rows.length;
    let count = b.querySelector(".count");
    if (!count) b.append(count = el("span", { class: "count" }));
    count.textContent = n;
  });

  // Trading next
  $("picks-count").textContent = state.trading.length || "–";
  const method = $("picks-method");
  if (everything) [method.textContent, method.className] = ["Every strategy", "badge accent"];
  else if (manual.length) [method.textContent, method.className] = ["Chosen by hand", "badge accent"];
  else if (picks) [method.textContent, method.className] = [`Automatic · ${picks.method === "similar" ? "similar days" : "recent winners"}`, "badge"];
  else [method.textContent, method.className] = ["Automatic", "badge"];
  const skipped = data.report_card.skipping.length;
  $("picks-note").textContent = everything
    ? `Every strategy paper trades, each in its own account, including ones added later${skipped ? `, except the ${skipped} the report card grades losing` : ""}. Check strategies below to choose some instead.`
    : manual.length
    ? "Applies from the bot's next start (9:20 AM on a trading day). Check strategies below to change them."
    : picks ? `${picks.reason}. Check strategies below to choose them by hand.` : "Picks are made after each close. Check strategies below to choose them by hand.";
  $("picks-auto").classList.toggle("hidden", !manual.length);
  $("picks-all").classList.toggle("hidden", Boolean(everything));
  state.skipping = new Set(data.report_card.skipping);
  for (const r of rows) {
    r.grade_rank = GRADE_ORDER.indexOf(r.grade ? r.grade.verdict : "too early");
    r.candles_day = r.candles && r.candles.verdict ? r.candles.per_day : null;  // untested last
  }
  drawReportCard(data.report_card);
  drawCandlesCheck(data.candles);
  drawOverlap(data.overlap);
  drawWinners(data.winners);
  drawSwitching(data.switching);
  drawPremium(data.premium);
  const LIMIT = 14;
  const names = state.chipsOpen ? state.trading : state.trading.slice(0, LIMIT);
  const chips = names.map((n) => {
    const chip = el("button", { class: "chip", text: n, title: `Open ${n}` });
    chip.addEventListener("click", () => show("strategy", n));
    return chip;
  });
  if (state.trading.length > LIMIT) {
    const more = el("button", { class: "chip more", text: state.chipsOpen ? "Show fewer" : `+${state.trading.length - LIMIT} more` });
    more.addEventListener("click", () => { state.chipsOpen = !state.chipsOpen; refreshStrategies(); });
    chips.push(more);
  }
  fill($("picks"), chips);
  drawScoreboard();
  checksChanged();
  requestAnimationFrame(reportDragRegions);
}

async function savePicks(names, message, everything = false) {
  try {
    const saved = await post("/api/picks", { strategies: names, all: everything });
    names = saved.manual;
    state.trading = names;
    state.checked = new Set(names);
    toast(message);
  } catch (error) {
    toast(`Couldn't save the picks: ${error.message}`, "error");
  }
  await refreshStrategies();
}

$("picks-save").addEventListener("click", () => {
  const names = state.strategies.rows.map((r) => r.name).filter((n) => state.checked.has(n));
  savePicks(names, names.length
    ? `Saved. The bot trades ${plural(names.length, "strategy", "strategies")} from its next start.`
    : "Back to automatic picks.");
});
$("picks-discard").addEventListener("click", () => {
  state.checked = new Set(state.trading);
  drawScoreboard();
  checksChanged();
});
$("picks-auto").addEventListener("click", () => savePicks([], "Back to automatic picks."));
$("picks-all").addEventListener("click", () => savePicks([], "Saved. Every strategy trades from the bot's next start, each in its own account.", true));

// --- One strategy: details and the backtest lab ---

let dailyChart, dailySeries, equityChart, equitySeries, lastRun = null, lastDaily = [];

async function openStrategy(name) {
  let d;
  try {
    [d] = await Promise.all([api(`/api/strategy/${encodeURIComponent(name)}`), state.strategies ? null : loadStrategies()]);
  } catch (error) {
    if (state.strategy !== name) return;
    $("s-name").textContent = name;
    $("s-style").textContent = $("s-family").textContent = "";
    $("s-summary").textContent = "There's no strategy by this name (any more).";
    $("s-about").textContent = "";
    return;
  }
  if (state.strategy !== name) return;  // moved on while loading
  $("s-name").textContent = d.name;
  const badge = styleBadge(d.style);
  $("s-style").className = badge.className;
  $("s-style").textContent = badge.textContent;
  $("s-family").textContent = d.family;
  $("s-edit").classList.toggle("hidden", !d.name.startsWith("my-"));
  $("s-summary").textContent = d.summary;
  $("s-about").textContent = d.about;
  const like = d.look_alikes, alike = $("s-alike");
  alike.classList.toggle("hidden", !like);
  if (like && like.near.length) {
    const names = like.near.flatMap((n, i) => {
      const link = el("button", { class: "link-button", text: n.name, title: `Open ${n.name}` });
      link.addEventListener("click", () => show("strategy", n.name));
      return [i ? ", " : "", link, ` (${Math.round(n.alike * 100)}%)`];
    });
    fill(alike, [el("span", {}, "Makes much the same trades as ", ...names, ": the share of their trades in common. One idea under several names counts once; the Strategies page's \"How many separate ideas?\" shows the groups.")]);
  } else if (like) {
    fill(alike, [el("span", { text: "Like no other strategy so far: it shares under 30% of its trades with any other." })]);
  }
  $("s-grade").classList.toggle("hidden", !d.grade);
  if (d.grade) fill($("s-grade"), [gradeBadge(d.grade), el("span", { text: d.grade.explanation })]);
  $("s-trade").checked = state.trading.includes(name);
  fill($("s-settings"), d.settings.flatMap((x) => [el("dt", { text: x.name }), el("dd", { text: x.value })]));

  // Scoreboard numbers
  const pnl = d.daily.reduce((s, x) => s + x.pnl, 0);
  const trades = d.daily.reduce((s, x) => s + x.trades, 0);
  const wins = d.daily.reduce((s, x) => s + (x.wins || 0), 0);
  const active = d.daily.filter((x) => x.trades > 0);
  setText("k-pnl", trades ? money(pnl) : "–", trades ? tone(pnl) : "");
  $("k-pnl-note").textContent = d.daily.length ? `over ${plural(d.daily.length, "scored day")}` : "Not scored yet";
  $("k-trades").textContent = trades;
  $("k-trades-note").textContent = active.length ? `${(trades / active.length).toFixed(1)} a day when trading` : "";
  $("k-win").textContent = trades ? `${Math.round((wins / trades) * 100)}%` : "–";
  $("k-win-note").textContent = trades ? `${wins} won · ${trades - wins} lost` : "";
  $("k-green").textContent = active.length ? `${active.filter((x) => x.pnl > 0).length} of ${active.length}` : "–";
  $("k-green-note").textContent = active.length ? "days it traded and made money" : "";

  if (!dailyChart) {
    dailyChart = makeChart($("s-daily"), {
      handleScroll: false, handleScale: false, localization: { priceFormatter: money },
    });
    dailySeries = dailyChart.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false });
  }
  lastDaily = d.daily.map((x) => ({ time: x.day, value: x.pnl }));
  $("s-daily-empty").classList.toggle("hidden", lastDaily.length > 0);
  $("s-daily").classList.toggle("hidden", lastDaily.length === 0);
  paintDaily();
  dailyChart.timeScale().fitContent();

  if (state.labFor !== name) {
    state.labFor = name;
    lastRun = null;
    $("lab-result").classList.add("hidden");
    $("lab-status").textContent = "Pick options, then run. Each run replays every recorded day.";
  }
  applyPendingLab();
  requestAnimationFrame(reportDragRegions);
}

function paintDaily() {
  if (!dailySeries) return;
  const up = css("--up"), down = css("--down");
  dailySeries.setData(lastDaily.map((p) => ({ ...p, color: p.value >= 0 ? up : down })));
}

$("back").addEventListener("click", () => show("strategies"));

// The chart studies for the indicators a strategy's name mentions: e.g. stoch-pullback
// shows the Stochastic, combo-supertrend-adx the Supertrend and ADX.
const STUDY_WORDS = [
  ["ema", "ema"], ["vwap", "vwap-bands"], ["bollinger", "bollinger"], ["squeeze", "keltner"],
  ["squeeze", "bollinger"], ["keltner", "keltner"], ["donchian", "donchian"], ["supertrend", "supertrend"],
  ["psar", "psar"], ["ichimoku", "ichimoku"], ["trend", "ema"],
  ["htf", "htf"], ["fvg", "htf"], ["structure", "swings"], ["structure", "htf"],
];
const LOWER_WORDS = [
  ["stoch", "stochastic"], ["rsi", "rsi"], ["macd", "macd"], ["elder", "macd"], ["cci", "cci"],
  ["obv", "obv"], ["adx", "adx"], ["vortex", "adx"], ["psar", "adx"], ["trend-pullback", "adx"],
  ["fisher", "fisher"], ["chop", "chop"], ["flow", "orderflow"], ["absorption", "orderflow"], ["vix", "vix"],
];

function studiesFor(name) {
  const words = name.split("-");
  const has = (w) => w.includes("-") ? name.includes(w) : words.includes(w) || words.some((x) => x.startsWith(w));
  const price = [...new Set(STUDY_WORDS.filter(([w]) => has(w)).map(([, id]) => id))];
  const lower = (LOWER_WORDS.find(([w]) => has(w)) || [])[1] || "";
  return { price: price.length ? price : ["ema"], lower };
}

// Its live paper record: the Performance page, filtered to it (chosen before the page
// loads, so its refresh asks for this strategy).
$("s-paper").addEventListener("click", () => {
  const name = state.strategy, select = $("perf-strategy");
  if (![...select.options].some((o) => o.value === name)) select.append(el("option", { value: name, text: name }));
  select.value = name;
  show("performance");
});

$("s-chart").addEventListener("click", () => {
  state.studies = studiesFor(state.strategy);
  saveSetting("studies", state.studies);
  buildStudiesMenu();
  show("today");
  toast(`Showing ${[...state.studies.price, state.studies.lower].filter(Boolean).map((id) => STUDY_LIST.find((x) => x.id === id).label).join(", ")}.`);
});

$("s-trade").addEventListener("change", (event) => {
  const name = state.strategy;
  const names = event.target.checked
    ? [...new Set([...state.trading, name])]
    : state.trading.filter((n) => n !== name);
  savePicks(names, !names.length ? "Back to automatic picks."
    : event.target.checked ? `${name} will trade from the bot's next start.`
    : `${name} won't trade from the bot's next start.`);
});

$("run").addEventListener("click", async () => {
  const value = (id) => $(id).value;
  const body = { strategy: state.strategy };
  if (value("o-risk")) body.risk = value("o-risk");
  if (value("o-trail")) body.trail_r = Number(value("o-trail"));
  if (value("o-hours")) body.hours = value("o-hours");
  if (value("o-regime")) body.regime = value("o-regime");
  if (value("o-debit")) body.debit_width = Number(value("o-debit"));
  if (value("o-target")) body.fixed_target_r = Number(value("o-target"));
  if (value("o-stop")) body.stop_scale = Number(value("o-stop"));
  if (value("o-hold")) body.max_hold_minutes = Number(value("o-hold"));
  if ($("o-mid").checked) body.entry_at_mid = true;
  if ($("o-breadth").checked) body.breadth_filter = true;
  const button = $("run");
  const status = $("lab-status");
  button.disabled = true;
  button.classList.add("busy");
  button.querySelector(".run-label").textContent = "Running…";
  status.textContent = "Backtesting every recorded day. This can take a minute.";
  const started = performance.now();
  try {
    const r = await post("/api/backtest", body);
    showRun(r);
    const seconds = ((performance.now() - started) / 1000).toFixed(1);
    status.textContent = r.days.length
      ? `${plural(r.days.length, "day")}, ${longDay(r.days[0], { month: "short", day: "numeric" })}` +
        `${r.days.length > 1 ? ` to ${longDay(r.days[r.days.length - 1], { month: "short", day: "numeric" })}` : ""}, in ${seconds} s.`
      : "No recorded days to test on yet.";
  } catch (error) {
    status.textContent = `The backtest failed: ${error.message}`;
  } finally {
    button.disabled = false;
    button.classList.remove("busy");
    button.querySelector(".run-label").textContent = "Run backtest";
  }
});

function showRun(r) {
  $("lab-result").classList.remove("hidden");
  setText("r-pnl", money(r.net_pnl), tone(r.net_pnl));
  const prev = $("r-prev");
  prev.replaceChildren();
  if (lastRun) {
    const delta = r.net_pnl - lastRun.net_pnl;
    prev.append(el("span", { class: `delta ${tone(delta)}`, text: money(delta) }), " vs. the last run");
  }
  $("r-trades").textContent = r.trades;
  $("r-fees").textContent = `${dollars(r.fees)} in fees`;
  $("r-win").textContent = r.win_rate == null ? "–" : `${Math.round(r.win_rate * 100)}%`;
  const ratio = r.avg_win != null && r.avg_loss ? r.avg_win / -r.avg_loss : null;
  $("r-wl").textContent = ratio == null ? "–" : `${ratio.toFixed(2)}×`;
  $("r-wl-note").textContent =
    `Avg win ${r.avg_win == null ? "–" : money(r.avg_win)} · avg loss ${r.avg_loss == null ? "–" : money(r.avg_loss)}`;
  setText("r-dd", r.max_drawdown ? money(-r.max_drawdown) : "$0.00", r.max_drawdown ? "loss" : "");
  lastRun = r;

  if (!equityChart) {
    equityChart = makeChart($("r-equity"), {
      handleScroll: false, handleScale: false, localization: { priceFormatter: money, timeFormatter: clock12 },
      timeScale: { timeVisible: true, secondsVisible: false, tickMarkFormatter: tickLabel },
    });
    equitySeries = equityChart.addBaselineSeries({ baseValue: { type: "price", price: 0 }, lineWidth: 2, priceLineVisible: false });
    paintEquity();
  }
  equitySeries.setData(r.equity);
  equityChart.timeScale().fitContent();

  fill($("r-trades-rows"), r.trade_list.map((t) => el("tr", {},
    el("td", { text: `${dayLabel(t.opened)}, ${time(t.opened)}` }),
    el("td", { text: t.option }),
    el("td", { class: "num", text: held(t.minutes) }),
    el("td", { class: `num strong ${tone(t.pnl)}`, text: money(t.pnl) }),
  )));
}

function paintEquity() {
  if (!equitySeries) return;
  const up = css("--up"), down = css("--down");
  equitySeries.applyOptions({
    topLineColor: up, topFillColor1: alpha(up, 0.2), topFillColor2: alpha(up, 0.03),
    bottomLineColor: down, bottomFillColor1: alpha(down, 0.03), bottomFillColor2: alpha(down, 0.2),
  });
}

// --- the exit lab ---

const EXIT_MIN_TRADES = 5;
state.research = { scope: "all", data: null, hold: null, trail: null, metric: "pnl", selected: null };

const SVG_NS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text != null) node.textContent = text;
  return node;
}

const targetLabel = (t) => (t == null ? "None" : `${t} : 1`);
const holdLabel = (h) => (h == null ? "All day" : h < 60 ? `${h} min` : `${h / 60} h`);
const trailLabel = (t) => (t ? `${t}R` : "Off");

// Where an exit sits in the grid (built as targets x stops x holds x trails).
function exitIndex(axes, ti, si, hi, tri) {
  return ((ti * axes.stops.length + si) * axes.holds.length + hi) * axes.trails.length + tri;
}

// --- conditions: when trades have worked, by every fact at entry ---

state.cond = { scope: "all", data: null };
const VERDICTS = { better: ["Better", "grade-promising"], worse: ["Worse", "grade-losing"] };

async function buildConditionsMenu() {
  if (!state.strategies) await loadStrategies();
  const rows = state.strategies.rows;
  const option = (value, text) => el("option", { value, text });
  const families = [...new Set(rows.map((r) => r.family))].sort();
  $("cond-scope").replaceChildren(
    option("all", `Every strategy (${rows.length})`),
    option("style:scalp", "Scalps"), option("style:day", "Day trades"), option("style:spread", "Credit spreads"),
    el("optgroup", { label: "Families" }, ...families.map((f) => option(`family:${f}`, f))),
    ...families.map((f) => el("optgroup", { label: f },
      ...rows.filter((r) => r.family === f).map((r) => option(`strategy:${r.name}`, r.name)))),
  );
  $("cond-scope").value = state.cond.scope;
}

$("cond-scope").addEventListener("change", (event) => {
  state.cond.scope = event.target.value;
  state.cond.data = null;
  refreshConditions().catch(console.error);
});

async function refreshConditions() {
  if ($("cond-scope").options.length === 0) await buildConditionsMenu();
  $("cond-scope").value = state.cond.scope;
  const scope = state.cond.scope;
  refreshTimes().catch(console.error);
  const d = await api(`/api/conditions?scope=${encodeURIComponent(scope)}`);
  if (scope !== state.cond.scope) return;
  state.cond.data = d;
  drawConditions(d);
}

function drawConditions(d) {
  $("cond-sub").textContent = d.trades
    ? `${plural(d.trades, "backtested trade")} over ${plural(d.days, "day")}, ${money(d.per_trade)} a trade on average · ${plural(d.comparisons, "group")} compared`
    : "When trades have worked, by everything known at the entry";
  $("cond-count").textContent = d.findings.length ? plural(d.findings.length, "finding") : "";
  fill($("cond-findings"), d.findings.length ? d.findings.map((f) => {
    const [label, cls] = VERDICTS[f.verdict];
    return el("li", {}, el("span", { class: `badge ${cls}`, text: label }),
      el("span", { class: "finding-text" }, f.text,
        f.hint ? el("span", { class: "finding-hint muted" }, "Test it: ", el("code", { text: `uv run ${f.hint}` })) : null));
  }) : [el("li", { class: "empty" },
    el("div", { class: "empty-title", text: d.trades ? "Nothing stands out from luck yet" : "No backtested trades yet" }),
    el("div", { text: d.trades
      ? `A group needs ${d.min.trades} trades on ${d.min.days} days with other trades to compare, and a difference clear of luck across all ${d.comparisons} comparisons. That takes a few weeks of recorded days.`
      : "The service backtests every strategy after each close and saves each trade's facts; they show up here then." }))]);
  const biggest = Math.max(1, ...d.conditions.flatMap((c) => c.groups.map((g) => Math.abs(g.diff || 0))));
  fill($("cond-grid"), d.conditions.filter((c) => c.groups.some((g) => g.trades)).map((c) => el("div", { class: "card cond-card" },
    el("div", { class: "card-head" }, el("div", {}, el("h2", { text: c.title }), el("div", { class: "muted small", text: c.question }))),
    el("div", { class: "cond-rows" }, ...c.groups.map((g) => {
      const bar = el("div", { class: "bar-cell" }, el("div", { class: "axis" }));
      if (g.diff) {
        const b = el("div", { class: `bar ${g.diff > 0 ? "pos" : "neg"}${VERDICTS[g.verdict] ? "" : " faint"}` });
        b.style.width = `calc(${(Math.abs(g.diff) / biggest) * 50}% - 1px)`;
        bar.append(b);
      }
      const verdict = VERDICTS[g.verdict];
      return el("div", { class: "cond-row", title: g.verdict === "all trades" ? "Every trade was in this group: nothing to compare it with"
        : g.diff == null ? "Too few trades to compare"
        : `${money(g.diff)} a trade against the others on the same days, ranging ${money(g.low)} to ${money(g.high)} allowing for luck${g.held == null ? "" : g.held ? "; same way in both halves" : "; flipped between the halves"}` },
        el("span", { class: "label", text: g.label }),
        el("span", { class: `num ${g.trades ? tone(g.per_trade) : "muted"}`, text: g.trades ? money(g.per_trade) : "–" }),
        bar,
        el("span", { class: "num muted", text: g.trades ? plural(g.trades, "trade") : "none" }),
        verdict ? el("span", { class: `badge ${verdict[1]}`, text: verdict[0] + (g.held ? "" : "?") })
          : el("span", { class: "muted small", text: ["too few", "all trades"].includes(g.verdict) ? g.verdict : "" }));
    })),
    c.hint ? el("div", { class: "muted small cond-hint" }, "Test a filter: ", el("code", { text: `uv run ${c.hint}` })) : null)));
}

// --- times of day over the years: every entry by the half hour it went in (timeofday.py) ---

state.times = { scope: "all", lens: "own", data: undefined };

async function refreshTimes() {
  if (state.times.data === undefined) state.times.data = await api("/api/times");
  drawTimes();
}

for (const [id, key] of [["times-scope", "scope"], ["times-lens", "lens"]]) {
  $(id).addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    state.times[key] = button.dataset[key];
    for (const b of $(id).querySelectorAll("button")) b.classList.toggle("active", b === button);
    drawTimes();
  });
}

function drawTimes() {
  const d = state.times.data;
  if (!d || !d.days) {
    $("times-sub").textContent = "Every entry since 2023 by the half hour it went in";
    fill($("times-rows"), [el("div", { class: "empty" },
      el("div", { class: "empty-title", text: "Not sorted yet" }),
      el("div", { text: "The evening run sorts the minute history's trades by the time of day after the close; they show up here then." }))]);
    $("times-said").textContent = "";
    $("times-note").textContent = "";
    return;
  }
  const g = d.lenses[state.times.lens][state.times.scope];
  const exits = state.times.lens === "own" ? "their own exits" : "no target, held to the 3:45 PM flatten";
  $("times-sub").textContent = `${plural(g.trades, "trade")} over ${plural(d.days, "day")} from ${longDay(d.first, { month: "short", day: "numeric", year: "numeric" })}, ${exits}: ${money(g.per_trade)} a trade after ${dollars(d.cost)} of costs`;
  const shown = g.slots.filter((s) => s.trades);
  const biggest = Math.max(1, ...shown.map((s) => Math.abs(s.vs || 0)));
  const head = el("div", { class: "cond-row head" }, el("span", { text: "Entered" }),
    el("span", { class: "num", text: "A trade" }), el("span", { text: "Against the day's other trades" }),
    el("span", { class: "num", text: "Trades" }), el("span"));
  fill($("times-rows"), [head, ...shown.map((s) => {
    const bar = el("div", { class: "bar-cell" }, el("div", { class: "axis" }));
    if (s.vs) {
      const b = el("div", { class: `bar ${s.vs > 0 ? "pos" : "neg"}${VERDICTS[s.verdict] ? "" : " faint"}` });
      b.style.width = `calc(${(Math.abs(s.vs) / biggest) * 50}% - 1px)`;
      bar.append(b);
    }
    const verdict = VERDICTS[s.verdict];
    const title = s.vs == null ? `${money(s.per_trade)} a trade after costs over ${plural(s.trades, "trade")}: too few to judge`
      : `${money(s.per_trade)} a trade after costs; SPY moved ${s.move.toFixed(1)}¢ their way, before costs. `
        + `Against the other trades of the same days: ${money(s.vs)} a trade, ranging ${money(s.low)} to ${money(s.high)} allowing for luck`
        + `${s.held ? "; the same way in both halves of the days" : "; flipped between the halves of the days"}. `
        + `On their own, ranging ${money(s.made_low)} to ${money(s.made_high)} a trade: ${s.made_verdict}.`;
    return el("div", { class: "cond-row", title },
      el("span", { class: "label", text: `${s.slot}–${s.until}` }),
      el("span", { class: `num ${s.vs == null ? "muted" : tone(s.per_trade)}`, text: money(s.per_trade) }),
      bar,
      el("span", { class: "num muted", text: s.trades.toLocaleString("en-US") }),
      verdict ? el("span", { class: `badge ${verdict[1]}`, text: verdict[0] + (s.held ? "" : "?") })
        : el("span", { class: "muted small", text: s.verdict === "too few" ? "too few" : "" }));
  })]);
  $("times-said").textContent = `Over the years: ${g.said}`;
  $("times-note").textContent = `Each trade priced as the same-day option nearest SPY, so the time decay and the option prices of each hour count; SPY's own move their way is in each row's tip. Judged by day, allowing for luck across ${plural(d.comparisons, "comparison")}; "?" means it flipped between the earlier and later days. ${d.run_one} The Time of day card below is the recorded days alone, as the bot traded them. This describes and changes no trade: try an hours setting in a strategy's backtest lab before trusting one.`;
}

$("s-conditions").addEventListener("click", () => {
  state.cond.scope = `strategy:${state.strategy}`;
  state.cond.data = null;
  show("conditions");
});

async function buildScopeMenu() {
  if (!state.strategies) await loadStrategies();
  const rows = state.strategies.rows.filter((r) => r.style !== "spread");
  const select = $("research-scope");
  const option = (value, text) => el("option", { value, text });
  const families = [...new Set(rows.map((r) => r.family))].sort();
  const groups = families.map((f) => el("optgroup", { label: f },
    ...rows.filter((r) => r.family === f).map((r) => option(`strategy:${r.name}`, r.name))));
  select.replaceChildren(
    option("all", `Every strategy that buys options (${rows.length})`),
    option("style:scalp", "Scalps"),
    option("style:day", "Day trades"),
    el("optgroup", { label: "Families" }, ...families.map((f) => option(`family:${f}`, f))),
    ...groups,
  );
  select.value = state.research.scope;
}

$("research-scope").addEventListener("change", (event) => {
  state.research.scope = event.target.value;
  state.research.selected = state.research.hold = state.research.trail = null;
  refreshResearch();
});

document.querySelectorAll("#heat-metric button").forEach((button) => {
  button.addEventListener("click", () => {
    state.research.metric = button.dataset.metric;
    document.querySelectorAll("#heat-metric button").forEach((b) => b.classList.toggle("active", b === button));
    drawResearch();
  });
});

// --- targets and trailing stops over the years of minutes (reward_risk.py) ---

const RR_ROWS = 12;
const RR_VERDICTS = { helps: "Helps, beyond luck", hurts: "Hurts, beyond luck", unclear: "Within luck" };

async function refreshRewardRisk() {
  const d = await api("/api/reward-risk");
  const any = Boolean(d && d.days);
  $("rr-card").classList.toggle("hidden", !any);
  if (any) drawRewardRisk(d);
}

function drawRewardRisk(d) {
  const span = (iso) => longDay(iso, { month: "short", year: "numeric" });
  $("rr-sub").textContent = `Every entry of the ${d.strategies} strategies the candle test can replay, ${span(d.first)} to ${span(d.last)} (${plural(d.days, "day")}), followed again to 5 targets, 3 trailing stops and 5 time limits, and to each target alone held to the close, each priced as a 0DTE option`;
  $("rr-said").textContent = d.said;
  const at = (target, trail, hold = "own") => d.exits.findIndex((e) => e.target === target && e.trail === trail && e.hold === hold);
  const judged = (x) => (x.verdict === "unclear" ? "" : `strong ${tone(x.per_day)}`);
  const ranged = (x) => (x.low == null ? null : `${RR_VERDICTS[x.verdict]}: its range ${money(x.low)} to ${money(x.high)} a day`);
  // Each style: a trade at each target, with and without trailing stops
  fill($("rr-styles"), d.groups.filter((g) => g.kind === "style").map((g) => {
    const name = g.name === "day" ? "Day trades" : "Scalps";
    const cell = (v) => el("td", { class: `num ${v == null ? "muted" : tone(v)}`, text: v == null ? "–" : money(v) });
    const rows = d.targets.map((target) => el("tr", {},
      el("td", { text: target == null ? "No target" : `${target}:1` }),
      ...d.trails.map((trail) => cell(g.cells[at(target, trail)]))));
    rows.push(el("tr", {}, el("td", { class: "muted", text: "Its own exits" }), cell(g.as_is), el("td", {}), el("td", {})));
    rows.push(el("tr", {}, el("td", { class: "muted", text: "Trailing, against none" }), el("td", {}),
      ...g.trailing.map((x) => el("td", { class: `num ${judged(x)}`, text: `${money(x.per_day)} a day`, title: ranged(x) }))));
    return el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", { text: `${name} · a trade` }),
        ...d.trails.map((trail) => el("th", { class: "num", text: trail ? `Trailing ${trail}R` : "No trailing" })))),
      el("tbody", {}, ...rows));
  }).concat(d.groups.filter((g) => g.kind === "style").map((g) => {
    // ...the reward : risk alone, held to the close: what each strategy chooses among from Nov 9
    const name = g.name === "day" ? "Day trades" : "Scalps";
    const cell = (v) => el("td", { class: `num ${v == null ? "muted" : tone(v)}`, text: v == null ? "–" : money(v) });
    const rows = d.targets.map((target) => el("tr", {},
      el("td", { text: target == null ? "No target" : `${target}:1` }), cell(g.cells[at(target, 0, null)])));
    return el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", { text: `${name} · held to the close` }), el("th", { class: "num", text: "A trade" }))),
      el("tbody", {}, ...rows));
  })).concat(d.groups.filter((g) => g.kind === "style" && g.holds).map((g) => {
    // ...and its time limits, each against its own exits, by day
    const name = g.name === "day" ? "Day trades" : "Scalps";
    const judgedBy = Object.fromEntries(g.holds.map((h) => [h.exit, h]));
    const cell = (c) => {
      const v = c === d.exits.length ? g.as_is : g.cells[c];
      const h = judgedBy[c];
      return el("td", { class: `num ${v == null ? "muted" : h && h.verdict !== "unclear" ? `strong ${tone(v)}` : tone(v)}`,
        text: v == null ? "–" : money(v), title: h ? `Against as many trades with its own exits: ${money(h.per_day)} a day. ${ranged(h)}` : "Its own exits" });
    };
    const limits = [["Its own", "own"], ["30 minutes", 30], ["An hour", 60], ["2 hours", 120], ["All day", null]];
    const rows = limits.map(([text, hold]) => el("tr", {}, el("td", { text }),
      cell(hold === "own" ? d.exits.length : at("own", "own", hold)), cell(at(null, "own", hold))));
    const all = judgedBy[d.all_day];
    rows.push(el("tr", {}, el("td", { class: "muted", text: "All day, against its own" }), el("td", {}),
      el("td", { class: `num ${all ? judged(all) : ""}`, text: all ? `${money(all.per_day)} a day` : "–", title: all ? ranged(all) : null })));
    return el("table", { class: "table" },
      el("thead", {}, el("tr", {}, el("th", { text: `${name} · time limit` }),
        el("th", { class: "num", text: "Its own target" }), el("th", { class: "num", text: "No target" }))),
      el("tbody", {}, ...rows));
  })));
  // Each strategy
  const shown = state.rrAll ? d.rows : d.rows.slice(0, RR_ROWS);
  fill($("rr-rows"), shown.map((r) => {
    const w = r.walk;
    const row = el("tr", { class: "clickable", title: `Open ${r.name}` },
      el("td", {}, el("span", { class: "strong", text: r.name }), el("span", { class: "flag", text: r.style === "day" ? "day trade" : "scalp" })),
      el("td", { class: "num", text: r.trades.toLocaleString("en-US") }),
      el("td", { class: `num ${r.own.per_trade == null ? "muted" : tone(r.own.per_trade)}`, text: r.own.per_trade == null ? "–" : money(r.own.per_trade) }),
      el("td", {}, r.best ? r.best.label : "–", r.best ? el("span", { class: "flag", text: money(r.best.per_trade) }) : null),
      el("td", { class: `num ${w.per_day == null ? "muted" : judged(w)}`, text: w.per_day == null ? "–" : `${money(w.per_day)} a day`, title: ranged(w) }),
      ...r.trailing.map((x) => el("td", { class: `num ${judged(x)}`, text: x.per_day == null ? "–" : `${money(x.per_day)} a day`, title: ranged(x) })),
      el("td", { class: `num ${r.all_day ? judged(r.all_day) : "muted"}`, text: r.all_day && r.all_day.per_day != null ? `${money(r.all_day.per_day)} a day` : "–", title: r.all_day ? ranged(r.all_day) : null }),
    );
    row.addEventListener("click", () => show("strategy", r.name));
    return row;
  }));
  if (d.rows.length > RR_ROWS) {
    const toggle = el("button", { class: "link-button muted-link", text: state.rrAll ? `Show the ${RR_ROWS} with the most trades` : `Show all ${d.rows.length}` });
    toggle.addEventListener("click", () => { state.rrAll = !state.rrAll; drawRewardRisk(d); });
    $("rr-rows").append(el("tr", { class: "more-row" }, el("td", { colspan: "8" }, toggle)));
  }
  const k = d.checked || {};
  const check = ["scalp", "day"].filter((s) => k[s] && k[s].real != null)
    .map((s) => `${s === "day" ? "day trades" : "scalps"} ${money(k[s].estimate)} a trade estimated against ${money(k[s].real)} real (${plural(k[s].real_trades, "trade")})`);
  const c = d.curve;
  const w = d.walk;
  const fair = w.fair && w.fair.days ? ` It made ${Math.round(Math.abs(1 - w.trades / w.trades_own) * 100)}% ${w.trades < w.trades_own ? "fewer" : "more"} trades, and fewer trades lose less while the average trade loses, so it's also set against as many of each strategy's own trades: ${money(w.fair.per_day)} a day, ${w.fair.verdict === "unclear" ? "within luck" : "beyond luck"}.` : "";
  $("rr-note").textContent = `R is the distance to the strategy's own stop: a 2:1 target is twice that away, and a trailing stop 1R behind follows SPY's best price since the entry at that distance. The targets keep the strategy's own stop and time limit; the time limits keep its own stop and trailing stop. Entries are taken one at a time, and the stop comes first when a candle holds both.${fair} The trailing stops and time limits are judged the same way, each against as many trades without it. Each trade is priced by Black and Scholes at VIX1D's open times what real 0DTE options were priced at, against it, at that time of day on ${plural(c.days, "recorded day")} (they cheapen into the afternoon and grow dear into the close), less $${d.costs.toFixed(2)} of costs a trade. ${check.length ? `On the recorded days, their own exits came to: ${check.join("; ")}.` : ""} "Chosen from the past" picks each strategy's best exit from the months before only, then trades it; "Best, in hindsight" is the best of all ${d.exits.length + 1} over all the years, which one always is by luck. A colored figure is beyond luck, allowing for every comparison made. From November 9 the bot trades the choice among the reward : risk exits alone: each strategy the minute history can follow trades the ratio chosen from its own past (its own stop at 1R, the target or none, nothing else but the 3:45 PM close; shown on its page), chosen again every 21 trading days, and the others 2:1; the spreads, the strategies built in the app and vwap-pullback (the baseline) keep theirs.`;
}

async function refreshResearch() {
  if ($("research-scope").options.length === 0) await buildScopeMenu();
  const data = await api(`/api/research?scope=${encodeURIComponent(state.research.scope)}`);
  state.research.data = data;
  const { axes, best } = data;
  // Start on the best exit's hold and trailing stop, if there is one.
  if (state.research.hold == null) {
    const b = best[0] && best[0].exit;
    state.research.hold = b ? axes.holds.indexOf(b.hold) : axes.holds.indexOf(10);
    state.research.trail = b ? axes.trails.indexOf(b.trail) : 0;
    state.research.selected = b ? { ti: axes.targets.indexOf(b.target), si: axes.stops.indexOf(b.stop) } : null;
  }
  drawResearch();
}

function segmentedOf(id, labels, active, onPick) {
  fill($(id), labels.map((label, i) => {
    const b = el("button", { class: i === active ? "active" : "", text: label });
    b.addEventListener("click", () => onPick(i));
    return b;
  }));
}

function drawResearch() {
  const r = state.research, data = r.data;
  if (!data) return;
  const { axes } = data;
  const single = data.scope.startsWith("strategy:");
  const days = data.days.length;
  $("research-sub").textContent = days
    ? `${single ? data.names[0] : plural(data.strategies, "strategy", "strategies")} · ${plural(days, "day")} of entry signals, replayed with ${(axes.targets.length * axes.stops.length * axes.holds.length * axes.trails.length).toLocaleString("en-US")} exits`
    : "Nothing researched yet: it runs after each close.";
  const note = $("research-note");
  note.classList.toggle("hidden", days >= 20);
  fill(note, [icon("alert"), el("span", {
    text: `Based on ${plural(days, "day")}. With this little data the best exit is mostly luck; ` +
      "trust a pattern once it holds for about 20 days and in the walk-forward check (choosing each day's exit from earlier days only).",
  })]);

  // Tiles
  const asIs = data.as_is, top = data.best[0];
  setText("x-asis", asIs.trades ? money(asIs.pnl) : "–", asIs.trades ? tone(asIs.pnl) : "");
  $("x-asis-note").textContent = asIs.trades
    ? `${plural(asIs.trades, "trade")} · ${Math.round(asIs.win_rate * 100)}% won · ${asIs.minutes} min average` : "No trades";
  setText("x-best", top ? money(top.pnl) : "–", top ? tone(top.pnl) : "");
  $("x-best-note").textContent = top ? top.describe : `No exit with ${EXIT_MIN_TRADES}+ trades yet`;
  $("x-best-note").title = top ? top.describe : "";
  const walk = data.walk_forward;
  setText("x-walk", walk.days ? money(walk.chosen) : "–", walk.days ? tone(walk.chosen) : "");
  $("x-walk-note").textContent = walk.days
    ? `vs ${money(walk.as_is)} as is, over ${plural(walk.days, "test day")}` : "Needs 2 or more days";
  if (single) {
    $("x-signals").textContent = data.signals.length;
    $("x-signals-note").textContent = "entries it would have made";
  } else {
    $("x-signals").textContent = data.strategies;
    $("x-signals-note").textContent = "strategies added up";
  }

  // Controls
  segmentedOf("heat-hold", axes.holds.map(holdLabel), r.hold, (i) => { r.hold = i; drawResearch(); });
  segmentedOf("heat-trail", axes.trails.map(trailLabel), r.trail, (i) => { r.trail = i; drawResearch(); });

  drawHeatmap(data);
  drawHoldChart(data);
  drawPathCharts(data, single);
  drawBestExits(data, single);
}

function mix(a, b, t) {
  const pa = parseInt(a.slice(1), 16), pb = parseInt(b.slice(1), 16);
  const ch = (p, s) => (p >> s) & 255;
  const c = (s) => Math.round(ch(pa, s) + (ch(pb, s) - ch(pa, s)) * t);
  return `rgb(${c(16)}, ${c(8)}, ${c(0)})`;
}

function drawHeatmap(data) {
  const r = state.research, { axes, grid } = data;
  const metric = r.metric;
  const value = (row) => {
    const [pnl, trades, wins] = row;
    if (!trades) return null;
    return metric === "pnl" ? pnl : metric === "per" ? pnl / trades : wins / trades;
  };
  const cells = [];
  let bestKey = null, bestPnl = -Infinity;
  for (let si = 0; si < axes.stops.length; si++) {
    for (let ti = 0; ti < axes.targets.length; ti++) {
      const row = grid[exitIndex(axes, ti, si, r.hold, r.trail)];
      cells.push({ ti, si, row, v: value(row) });
      if (row[1] >= EXIT_MIN_TRADES && row[0] > bestPnl) { bestPnl = row[0]; bestKey = `${ti}:${si}`; }
    }
  }
  const center = metric === "win" ? 0.5 : 0;
  const spread = Math.max(1e-9, ...cells.filter((c) => c.v != null).map((c) => Math.abs(c.v - center)));
  const neutral = css("--surface-2"), up = css("--up"), down = css("--down");
  const box = $("heatmap");
  box.style.gridTemplateColumns = `64px repeat(${axes.targets.length}, minmax(0, 1fr))`;
  const kids = [el("div", { class: "axis-label", text: "Stop ↓ Target →" })];
  for (const t of axes.targets) kids.push(el("div", { class: "axis-label", text: targetLabel(t) }));
  for (let si = 0; si < axes.stops.length; si++) {
    kids.push(el("div", { class: "axis-label row-label", text: `${axes.stops[si]}x` }));
    for (let ti = 0; ti < axes.targets.length; ti++) {
      const c = cells[si * axes.targets.length + ti];
      const cell = el("div", { class: "cell", role: "button", tabindex: "0" });
      if (c.v == null) {
        cell.style.background = neutral;
        cell.append(el("span", { class: "v muted", text: "–" }));
      } else {
        const t = Math.min(1, Math.abs(c.v - center) / spread);
        const strength = 0.12 + 0.78 * t;
        cell.style.background = mix(neutral.startsWith("#") ? neutral : "#fafaf8", c.v >= center ? up : down, strength);
        cell.style.color = strength > 0.55 ? "#fff" : "";
        const shown = metric === "win" ? `${Math.round(c.v * 100)}%` : money(c.v);
        cell.append(el("span", { class: "v", text: shown }), el("span", { class: "n", text: plural(c.row[1], "trade") }));
      }
      if (`${ti}:${si}` === bestKey) cell.classList.add("best");
      if (r.selected && r.selected.ti === ti && r.selected.si === si) cell.classList.add("selected");
      cell.title = `${targetLabel(axes.targets[ti])} target, ${axes.stops[si]}x stop, ${holdLabel(axes.holds[r.hold])}, trailing ${trailLabel(axes.trails[r.trail])}: ` +
        (c.row[1] ? `${money(c.row[0])} over ${plural(c.row[1], "trade")}, ${Math.round((c.row[2] / c.row[1]) * 100)}% won` : "no trades");
      const pick = () => { r.selected = { ti, si }; drawResearch(); };
      cell.addEventListener("click", pick);
      cell.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
      kids.push(cell);
    }
  }
  box.replaceChildren(...kids);
  const trail = axes.trails[r.trail];
  $("heat-caption").textContent = `${holdLabel(axes.holds[r.hold])} at most, ${trail ? `trailing ${trail}R behind` : "no trailing stop"}`;
}

// Bars with a zero line: [{label, value, note}], blue up and red down, values labeled.
function barChart(box, bars, { format = money, neutral = false } = {}) {
  const W = Math.max(280, box.clientWidth || 520), H = box.clientHeight || 210;
  const left = 8, right = 8, top = 22, bottom = 38;
  const values = bars.map((b) => b.value ?? 0);
  const hi = Math.max(0, ...values), lo = Math.min(0, ...values);
  const range = hi - lo || 1;
  const y = (v) => top + (1 - (v - lo) / range) * (H - top - bottom);
  const slot = (W - left - right) / bars.length;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  svg.append(svgEl("line", { class: "axis", x1: left, x2: W - right, y1: y(0), y2: y(0) }));
  // Many narrow bars: values only on hover, and every nth label, so nothing overlaps.
  const showValues = slot >= 64, labelEvery = Math.ceil(40 / slot);
  bars.forEach((b, i) => {
    const x = left + i * slot + slot * 0.18, w = slot * 0.64;
    const v = b.value;
    if (v != null) {
      const y0 = y(Math.max(v, 0)), h = Math.max(1.5, Math.abs(y(v) - y(0)));
      const rect = svgEl("rect", { x, y: v >= 0 ? y0 : y(0), width: w, height: h, rx: 3,
        class: neutral ? "bar-neutral" : v >= 0 ? "bar-up" : "bar-down" });
      rect.append(svgEl("title", {}, `${b.label}: ${format(v)}${b.note ? ` (${b.note})` : ""}`));
      svg.append(rect);
      if (showValues) svg.append(svgEl("text", { class: "value", x: x + w / 2, y: v >= 0 ? y0 - 5 : y(v) + 13, "text-anchor": "middle" }, format(v)));
    }
    if (i % labelEvery === 0) svg.append(svgEl("text", { x: x + w / 2, y: H - 4, "text-anchor": "middle" }, b.label));
  });
  box.replaceChildren(svg);
}

function drawHoldChart(data) {
  const r = state.research, { axes, grid } = data;
  const sel = r.selected || { ti: axes.targets.indexOf(2), si: axes.stops.indexOf(1) };
  const bars = axes.holds.map((h, hi) => {
    const [pnl, trades] = grid[exitIndex(axes, sel.ti, sel.si, hi, r.trail)];
    return { label: holdLabel(h), value: trades ? pnl : null, note: plural(trades, "trade") };
  });
  const trail = axes.trails[r.trail];
  $("hold-caption").textContent = `${targetLabel(axes.targets[sel.ti])} target, ${axes.stops[sel.si]}x stop, ${trail ? `trailing ${trail}R` : "no trailing"}`;
  barChart($("hold-chart"), bars);
}

function drawPathCharts(data, single) {
  const box = $("path-chart"), timing = $("best-time-chart");
  const signals = single ? data.signals : [];
  // Without entries, one message in place of both charts (not a blank chart under it).
  box.classList.toggle("fill-center", !signals.length);
  timing.classList.toggle("hidden", !signals.length);
  if (!signals.length) {
    box.replaceChildren(el("div", { class: "empty" },
      el("div", { class: "empty-title", text: single ? "No entries to show yet" : "One strategy at a time" }),
      el("div", { text: single ? "Its entries show up here once it has traded on a recorded day."
        : "Pick a strategy in the menu at the top to see how far each of its entries went, for and against it." })));
    timing.replaceChildren();
    $("best-time-caption").classList.add("hidden");
    return;
  }
  $("best-time-caption").classList.remove("hidden");
  // Each entry: how far it went against the trade (left) and for it (up), in its first hour.
  const W = Math.max(280, box.clientWidth || 520), H = box.clientHeight || 210;
  const left = 34, bottom = 24, top = 10, right = 10;
  const maxUp = Math.max(3, ...signals.map((s) => Math.min(s.mfe_hour, 8)));
  const maxDown = Math.max(2, ...signals.map((s) => Math.min(-s.mae_hour, 5)));
  const clipped = signals.some((s) => -s.mae_hour > maxDown);
  const x = (v) => left + ((v + maxDown) / maxDown) * (W - left - right);
  const y = (v) => top + (1 - v / maxUp) * (H - top - bottom);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img" });
  for (let v = 1; v <= Math.floor(maxUp); v++) {
    svg.append(svgEl("line", { class: "gridline", x1: left, x2: W - right, y1: y(v), y2: y(v) }),
      svgEl("text", { x: left - 6, y: y(v) + 4, "text-anchor": "end" }, `+${v}`));
  }
  svg.append(
    svgEl("line", { class: "ref", x1: x(-1), x2: x(-1), y1: top, y2: H - bottom }),
    svgEl("text", { x: x(-1) + 4, y: top + 10 }, "the stop"),
    svgEl("line", { class: "axis", x1: left, x2: W - right, y1: H - bottom, y2: H - bottom }),
    svgEl("text", { x: left, y: H - 6 }, `−${maxDown.toFixed(0)}${clipped ? "+" : ""} against`),
    svgEl("text", { x: W - right, y: H - 6, "text-anchor": "end" }, "0"),
  );
  for (const s of signals) {
    const dot = svgEl("circle", {
      class: `dot ${s.direction > 0 ? "call" : "put"}`, r: 4.5,
      cx: x(Math.max(s.mae_hour, -maxDown)), cy: y(Math.min(s.mfe_hour, maxUp)),
    });
    dot.append(svgEl("title", {}, `${s.day} ${s.time} ${s.direction > 0 ? "call" : "put"}: up to +${s.mfe_hour} for, ${s.mae_hour} against in its first hour; best by the close +${s.mfe}, ${s.minutes_to_best} min in` +
      (s.option_best != null ? `; the option was up ${Math.round(s.option_best * 100)}% at best` : "")));
    svg.append(dot);
  }
  box.replaceChildren(svg);

  // When did each entry reach its best price (by the close)?
  const buckets = [["<5 min", 0, 5], ["5–10", 5, 10], ["10–20", 10, 20], ["20–30", 20, 30], ["30–60", 30, 60], ["1–2 h", 60, 120], ["2 h+", 120, 1e9]];
  barChart(timing, buckets.map(([label, a, b]) => ({
    label, value: signals.filter((s) => s.minutes_to_best >= a && s.minutes_to_best < b).length,
  })), { format: (v) => String(v), neutral: true });
}

let researchResize = null;
window.addEventListener("resize", () => {
  clearTimeout(researchResize);
  researchResize = setTimeout(() => { if (state.view === "research") drawResearch(); }, 150);
});

function drawBestExits(data, single) {
  fill($("best-rows"), data.best.map((b, i) => {
    const row = el("tr", {},
      el("td", { class: "muted", text: i + 1 }),
      el("td", { text: b.describe }),
      el("td", { class: "num", text: b.trades }),
      el("td", { class: "num", text: `${Math.round(b.win_rate * 100)}%` }),
      el("td", { class: `num ${tone(b.per_trade)}`, text: money(b.per_trade) }),
      el("td", { class: "num", text: `${b.minutes} min` }),
      el("td", { class: `num strong ${tone(b.pnl)}`, text: money(b.pnl) }),
      el("td", {}, single ? (() => {
        const test = el("button", { class: "button subtle compact", text: "Test", title: "Run a full backtest with this exit" });
        test.addEventListener("click", () => testExit(data.names[0], b.exit));
        return test;
      })() : null),
    );
    return row;
  }));
  $("best-empty").classList.toggle("hidden", data.best.length > 0);
}

// Open the strategy's backtest lab with this exit and run it.
function testExit(name, exit) {
  state.pendingLab = exit;
  show("strategy", name);
}

function applyPendingLab() {
  const exit = state.pendingLab;
  if (!exit) return;
  state.pendingLab = null;
  $("o-target").value = exit.target == null ? "100" : String(exit.target);
  $("o-stop").value = exit.stop === 1 ? "" : String(exit.stop);
  $("o-hold").value = exit.hold == null ? "390" : String(exit.hold);
  $("o-trail").value = exit.trail ? String(exit.trail) : "0";
  document.querySelector(".lab").scrollIntoView({ behavior: "smooth", block: "start" });
  $("run").click();
}

// --- News ---

async function refreshNews() {
  const n = await api("/api/news");
  renderBriefing(n.briefing);
  renderEvents(n.events);

  fill($("moves"), n.moves.length ? n.moves.map((m) => el("li", {},
    el("span", { class: `move-icon ${m.pct > 0 ? "pos" : "neg"}` }, icon(m.pct > 0 ? "up" : "down")),
    el("span", { class: "when", text: time(m.end) }),
    el("div", { class: "grow" },
      el("div", {}, el("b", { class: tone(m.pct), text: `SPY ${m.pct > 0 ? "jumped" : "dropped"} ${Math.abs(m.pct).toFixed(2)}%` }),
        ` from ${m.from.toFixed(2)} to ${m.to.toFixed(2)}, ${m.note}`),
      el("div", { class: "reasons", text: m.reasons.length ? m.reasons.join(" · ") : "No matching headline or scheduled news." }),
    ),
  )) : [el("li", { class: "muted", text: "No sharp moves today." })]);

  fill($("headlines"), n.headlines.length ? n.headlines.map((h) => {
    const [text, source] = headlineSource(h);
    const title = h.link ? el("a", { href: h.link, target: "_blank", rel: "noopener", text }) : el("span", { text });
    return el("li", {},
      el("span", { class: "when", text: time(h.published), title: ago(h.published) }),
      el("div", { class: "grow" }, title, el("div", { class: "source", text: `${source} · ${ago(h.published)}` })),
      el("span", { class: `score ${h.score > 0 ? "pos" : h.score < 0 ? "neg" : ""}`, text: h.score ? `${h.score > 0 ? "+" : "−"}${Math.abs(h.score).toFixed(2)}` : "0.00" }),
    );
  }) : [el("li", { class: "muted", text: "No market headlines yet." })]);
}

const FEED_NAMES = { cnbc: "CNBC", google: "Google News", investing: "Investing.com" };

// A headline's title and who published it. Google News titles end in " - Publisher".
function headlineSource(h) {
  const feed = FEED_NAMES[h.source.split("-")[0]] || h.source;
  const cut = h.title.lastIndexOf(" - ");
  if (feed === "Google News" && cut > 20) return [h.title.slice(0, cut), `${h.title.slice(cut + 3)} via Google News`];
  return [h.title, feed];
}

function renderBriefing(b) {
  const box = $("briefing");
  $("briefing-time").textContent = !b ? "" : b.kind === "early"
    ? `Pre-market snapshot, ${time(b.made_at)} · the bot makes its own at 9:20`
    : `Made at ${time(b.made_at)}`;
  if (!b) {
    box.replaceChildren(el("div", { class: "empty" },
      el("div", { class: "empty-title", text: "No briefing yet today" }),
      el("div", { text: "The bot makes one when it starts, around 9:20 AM." })));
    return;
  }
  const score = b.score == null ? null : Math.max(-1, Math.min(1, b.score));
  const gauge = el("div", { class: "gauge" });
  if (score != null) {
    const needle = el("i");
    needle.style.left = `${((score + 1) / 2) * 100}%`;
    gauge.append(needle);
  }
  const stat = (label, value, note, cls = "") => el("div", { class: "stat" },
    el("div", { class: "stat-label", text: label, title: label }),
    el("div", { class: `stat-value ${cls}`, text: value }),
    note ? el("div", { class: "stat-note", text: note }) : null);
  const change = (x) => [pct(x), x == null ? "" : tone(x)];
  const [fut, futTone] = change(b.futures), [pre, preTone] = change(b.premarket), [after, afterTone] = change(b.after_hours);
  box.replaceChildren(
    el("div", { class: "mood" },
      el("span", { class: "mood-label", text: b.label }),
      score == null ? null : el("span", { class: `tabular ${tone(score)}`, text: `${score > 0 ? "+" : score < 0 ? "−" : ""}${Math.abs(score).toFixed(2)}` }),
      el("span", { class: "muted small", text: "overnight read" })),
    gauge,
    el("div", { class: "gauge-scale" }, el("span", { text: "Bearish" }), el("span", { text: "Neutral" }), el("span", { text: "Bullish" })),
    el("div", { class: "stats" },
      stat("S&P futures overnight", fut, "since the 4 PM close", futTone),
      stat("SPY pre-market", pre, b.spy_last ? `at ${b.spy_last.toFixed(2)}` : "vs. yesterday's close", preTone),
      stat("SPY after hours", after, "to 8 PM", afterTone),
      stat("VIX", b.vix ? b.vix.toFixed(2) : "–", b.vix_change == null ? "" : `${pct(b.vix_change)} vs. close`),
      stat("VIX1D", b.vix1d ? b.vix1d.toFixed(2) : "–", b.vix1d_change == null ? "" : `${pct(b.vix1d_change)} vs. close`),
      stat("Headline mood", b.headline_mood == null ? "–" : `${b.headline_mood > 0 ? "+" : b.headline_mood < 0 ? "−" : ""}${Math.abs(b.headline_mood).toFixed(2)}`,
        `from ${plural(b.headline_count, "headline")}`, b.headline_mood == null ? "" : tone(b.headline_mood)),
    ),
  );
}

function renderEvents(events) {
  const box = $("events");
  if (!events.length) {
    box.replaceChildren(el("div", { class: "empty" }, el("div", { class: "empty-title", text: "A quiet week" }),
      el("div", { text: "Nothing medium- or high-impact on the calendar." })));
    return;
  }
  const today = todayNY(), now = Date.now();
  const groups = new Map();
  for (const e of events) {
    const day = new Date(e.when).toLocaleDateString("en-CA", { timeZone: NY });
    if (!groups.has(day)) groups.set(day, []);
    groups.get(day).push(e);
  }
  box.replaceChildren(...[...groups].map(([day, list]) => el("div", { class: `day-group ${day === today ? "today" : ""}` },
    el("div", { class: "day-name", text: `${day === today ? "Today · " : ""}${longDay(day, { weekday: "long", month: "short", day: "numeric" })}` }),
    ...list.map((e) => el("div", { class: `event ${new Date(e.when).getTime() < now ? "past" : ""}` },
      el("span", { class: "when", text: time(e.when) }),
      el("div", { class: "grow" }, el("div", { text: e.name }),
        e.forecast || e.previous ? el("div", { class: "detail", text: [e.forecast && `Forecast ${e.forecast}`, e.previous && `previous ${e.previous}`].filter(Boolean).join(" · ") }) : null),
      el("span", { class: `impact ${e.impact === "high" ? "high" : ""}`, text: e.impact === "high" ? "High" : "Medium" }),
    )),
  )));
}

// --- Data & service ---

function serviceState(s) {
  if (!s.installed) return ["critical", "alert", "Not installed", "Install it with: uv run spy0dte-daily install"];
  if (s.running) return ["good", "check", "Running", "Paper trading and recording the market until the 4:00 PM close."];
  if (s.stopped_today) return ["warning", "pause", "Stopped for today", "It starts again on its own next trading day, or press Resume."];
  if (s.market_hours && !s.closed_today) return ["critical", "alert", "Not running", "It should be running now. Check the log below, or run: uv run spy0dte-daily status"];
  if (s.closed_today) return ["", "moon", "Done for today", "It starts again on its own at 9:20 AM next trading day."];
  return ["", "moon", "Idle", "It starts on its own at 9:20 AM on weekdays and stops after the 4:00 PM close."];
}

async function refreshBackup() {
  const b = await api("/api/backup");
  if (!b.set_up) {
    $("backup-summary").textContent = "Not set up. A Raspberry Pi (or any always-on computer) can record the market alongside your Mac, so a day your Mac sleeps through isn't lost: see docs/raspberry-pi.md.";
    $("backup-table").classList.add("hidden");
    return;
  }
  const h = b.health;
  const state = h && h.level !== "wait" ? ` ${h.detail}.` : "";
  const code = b.code ? ` Its copy of the bot's code: ${b.code.result} (checked ${ago(b.code.at)}).` : "";
  $("backup-summary").textContent = `Last data from the backup recorder: ${b.last_sync ? ago(b.last_sync) : "none yet"}.${state}${code}`;
  // Its machine, as it answered when last asked (each evening): heat, power, room, its clock
  const d = b.device, device = $("backup-device");
  device.classList.toggle("hidden", !d);
  if (d) {
    const wrong = d.error || d.troubles.length > 0;
    const facts = d.error ? "" : [
      d.temp_c == null ? null : `${Math.round(d.temp_c)}°C`,
      d.disk_free_gb == null ? null : `${d.disk_free_gb} of ${d.disk_total_gb} GB free on its card`,
      d.mem_free_mb == null ? null : `${Math.round(d.mem_free_mb)} MB of memory to spare`,
      d.clock_off == null ? null : `its clock ${Math.abs(d.clock_off).toFixed(1)} s from this Mac's`,
      d.booted ? `running since ${longDay(d.booted.slice(0, 10), { weekday: "short", month: "short", day: "numeric" })}` : null,
    ].filter(Boolean).join(", ");
    device.replaceChildren(
      wrong ? el("span", { class: "dot warning inline" }) : "",
      `Its machine, asked ${ago(d.at)}: ${wrong ? `${d.error || d.troubles.join(". ")}.` : "nothing wrong."}${facts ? ` (${facts}.)` : ""}`,
    );
  }
  fill($("backup-rows"), b.days.slice(0, 10).map((d) => {
    const c = d.compared, f = d.filled;
    const filled = !Object.keys(f.rows).length ? "Nothing needed"
      : f.whole_day ? "The whole day" : `${plural(f.minutes, "minute")} (${Object.keys(f.rows).join(", ")})`;
    return el("tr", {},
      el("td", { text: longDay(d.day, { weekday: "short", month: "short", day: "numeric" }) }),
      el("td", { class: "num", text: `${c.mac_minutes} min` }),
      el("td", { class: "num", text: `${c.pi_minutes} min` }),
      el("td", { class: "num", text: c.max_diff == null ? "–" : c.max_diff < 0.02 ? "Exact" : `within ${dollars(c.max_diff)}` }),
      el("td", { class: Object.keys(f.rows).length ? "strong" : "muted", text: filled }));
  }));
  $("backup-table").classList.toggle("hidden", !b.days.length);
}

const QUALITY = { good: ["Good", "quality-good"], usable: ["Usable", "quality-usable"], poor: ["Poor", "quality-poor"] };
const asShare = (x) => `${(x * 100).toFixed(x >= 0.995 ? 0 : 1)}%`;

async function refreshQuality() {
  const days = await api("/api/quality");
  if (!days.length) {
    $("quality-summary").textContent = "No days checked yet: each finished day is checked after the close.";
    $("quality-table").classList.add("hidden");
    return;
  }
  const count = (g) => days.filter((d) => d.grade === g).length;
  const poor = count("poor");
  $("quality-summary").textContent = `${plural(days.length, "day")} checked: ${count("good")} good, ${count("usable")} usable with gaps, ${poor} poor.`
    + (poor ? " A poor day has too little data to judge a strategy on; tuning should set it aside." : "")
    + " Gaps at the end of a day usually mean the Mac slept (the lid closed).";
  fill($("quality-rows"), days.slice(0, 15).map((d) => {
    const [label, cls] = QUALITY[d.grade];
    return el("tr", {},
      el("td", { text: longDay(d.day, { weekday: "short", month: "short", day: "numeric" }) }),
      el("td", {}, el("span", { class: `badge ${cls}`, text: label })),
      el("td", { class: "num", text: asShare(d.spy) }),
      el("td", { class: "num", text: asShare(d.near_money) }),
      el("td", { class: "num", text: asShare(d.bars) }),
      el("td", { class: "found" }, ...(d.problems.length
        ? d.problems.map((p) => el("div", { class: p.level === "bad" ? "bad" : "", text: p.text }))
        : [el("div", { text: "Nothing wrong" })])));
  }));
  $("quality-table").classList.remove("hidden");
}

async function refreshSafeCopy() {
  const c = await api("/api/safe-copy");
  if (!c.to) {
    $("safe-copy-summary").textContent = "Not set up. Each night the bot can copy its recordings and paper trades to a USB stick, an external drive, or a cloud drive's folder, in case this Mac's disk fails. To choose where, run this in Terminal from the project folder: uv run spy0dte-safe-copy --to \"<folder>\"";
    return;
  }
  const where = c.connected ? `to ${c.place}` : `to ${c.place}, which can't be reached right now`;
  const held = c.days ? `: ${plural(c.days, "day")} copied, ${bytes(c.size)}` : "";
  const days = c.last ? (Date.now() - Date.parse(c.last)) / 86400000 : null;
  const late = days == null || days > 3 ? " Copies have stopped: check that it's connected." : "";
  const problem = c.error ? ` Last try: ${c.error}.` : "";
  // A copy nobody has tried to bring back isn't known to work: the weekly restore test
  const v = c.verified, named = (d) => longDay(d, { weekday: "short", month: "short", day: "numeric" });
  const tested = !v ? " Restore test: not run yet (it's weekly: copies are fetched back and set against the files here)."
    : v.ok ? ` Restore test: passed ${ago(v.at)} (${v.days.map(named).join(" and ")} fetched back and matched, ${plural(v.files, "file")}).`
    : ` Restore test FAILED ${ago(v.at)}: ${v.problems.join("; ")}.`;
  $("safe-copy-summary").textContent = `Last copy: ${c.last ? ago(c.last) : "none yet"}, ${where}${held}.${problem}${late}${tested}`;
}

// --- the glossary: every term the app uses, a hover or a click away ---

state.glossary = { groups: null, byId: {}, query: "", focus: null, drawn: null };

async function loadGlossary() {
  if (state.glossary.groups) return;
  const g = await api("/api/glossary");
  for (const group of g.groups) for (const t of group.terms) state.glossary.byId[t.id] = t;
  state.glossary.groups = g.groups;
}

async function refreshGlossary() {
  await loadGlossary();
  drawGlossary();
}

function drawGlossary() {
  const g = state.glossary;
  if (!g.groups) return;
  const q = g.query.trim().toLowerCase();
  const match = (t) => !q || [t.term, t.text, ...t.also].some((s) => s.toLowerCase().includes(q));
  const groups = g.groups.map((x) => ({ name: x.name, terms: x.terms.filter(match) })).filter((x) => x.terms.length);
  const shown = groups.reduce((n, x) => n + x.terms.length, 0);
  $("glossary-sub").textContent = q ? `${plural(shown, "term")} matching "${g.query.trim()}"` : `${plural(shown, "term")}, in plain words, as this bot means them`;
  $("glossary-empty").classList.toggle("hidden", shown > 0);
  if (g.drawn !== q) {  // rebuilt only when the search changes
    g.drawn = q;
    fill($("glossary-list"), groups.flatMap((x) => [
      el("div", { class: "changes-day", text: x.name }),
      el("dl", { class: "card glossary-group" }, ...x.terms.flatMap((t) => [
        el("dt", { id: `term-${t.id}` }, t.term, t.also.length ? el("span", { class: "also", text: `also: ${t.also.join(", ")}` }) : null),
        el("dd", { text: t.text }),
      ])),
    ]));
  }
  if (g.focus) {  // opened for one term: bring it into view, and show which it is
    const found = document.getElementById(`term-${g.focus}`);
    g.focus = null;
    if (found) {
      found.scrollIntoView({ block: "center" });
      found.classList.add("found");
      setTimeout(() => found.classList.remove("found"), 2200);
    }
  }
}

function openTerm(id) {
  state.glossary.focus = id;
  state.glossary.query = "";
  $("glossary-search").value = "";
  show("glossary");
}

$("glossary-search").addEventListener("input", (event) => {
  state.glossary.query = event.target.value;
  drawGlossary();
});

// A label marked data-term: what it means on hover (after its own tip, if it has one), and
// the glossary, at that term, on a click
document.addEventListener("mouseover", (event) => {
  const node = event.target instanceof Element && event.target.closest("[data-term]");
  if (!node || node.dataset.termTip) return;
  const t = state.glossary.byId[node.dataset.term];
  if (!t) return;
  node.dataset.termTip = "1";
  node.title = `${node.title ? `${node.title}\n\n` : ""}${t.term}: ${t.text} (Click for the glossary.)`;
});
document.addEventListener("click", (event) => {
  const node = event.target instanceof Element && event.target.closest("[data-term]");
  if (node && state.glossary.byId[node.dataset.term]) openTerm(node.dataset.term);
});
loadGlossary().catch((error) => console.error("the glossary", error));

// --- the tour: each page of the app in a sentence or two, one after another ---

const TOUR = [
  { view: "today", title: "Today: the day at a glance",
    text: () => "Before the open this is the game plan: a checklist of everything the bot needs, what happened overnight, and the price levels to watch. During the day it's SPY's chart, each strategy's result and every paper trade. The arrow beside an open position or a strategy shows the option's price through each trade; click a trade to replay it. After the close, the evening run adds the day's review, the day from every side in plain words. Yesterday, just below it, is the same page for the trading day before, with its game plan as it stood that morning." },
  { view: "scanner", title: "Scanner: stocks with news of their own",
    text: () => "Every US stock at $10 or more with a million shares a day, watched for news about it alone: earnings, an analyst's rating, a drug trial, a deal. Each one is listed by how far it has moved since its news, against its usual day, with its options' bid and ask, every minute while the bot trades. It only watches and records; whether trading on it pays is tested on the years before." },
  { view: "performance", title: "Performance: the record",
    text: () => "Every paper trade the bot has made, added up: profit and loss after fees, the win rate, the equity curve, and where the money goes. \"This run\" counts only the days since the trading code last changed. \"The years at real option prices\" replays the strategies since 2023 at the options' real prices. \"Ready for real money?\" is the bar a strategy has to clear first, and the week card opens as one page to print." },
  { view: "calculator", title: "Calculator: what a sum of money would have made",
    text: () => "Put in a starting amount, choose the days and the strategies, and see what the money would have become: the balance day by day, its worst drop, month by month, and the same money simply held in SPY. It counts from the replay at real option prices since 2023, or from the bot's own paper trading. It describes days gone: choosing strategies by those same days always looks better than it would have been." },
  { view: "strategies", title: "Strategies: the scoreboard",
    text: () => `${state.strategies ? `All ${state.strategies.rows.length} strategies` : "Every strategy"}, each backtested on every recorded day. The report card grades them, allowing for luck, and "How many separate ideas?" shows which are one idea under several names. Click a strategy for its own page and a backtest lab.` },
  { view: "kinds", title: "Big & ordinary days: who wins when",
    text: () => "Every strategy sorted by the days it makes money on: SPY's biggest days, the ordinary rest, both, or neither, at real option prices since 2023. The evening run adds each new day, and \"New days\" shows only the days since this page began, the honest test of where a strategy belongs. Click a strategy for its own page." },
  { view: "swing", title: "Swing trades: held for days",
    text: () => "Published rules for trades held for days, tested on SPY's years of history against holding as long at random. The swing desk keeps seven on paper at the real recorded prices of the option each would have bought, the shares desk nine that buy SPY after a fall, in $10,000 of its shares each, from November 23, and the wider desk thirteen in SPY, QQQ, IWM and DIA from December 23, judged over about four years. Below them, Treasuries held for the end of each month, the one published rule to pass its check here after costs. Nothing here trades yet." },
  { view: "research", title: "Exit lab and Conditions: research",
    text: () => "Two pages for digging. The Exit lab replays every entry with other targets, stops, holding times and trailing stops, on the recorded days and over years of minutes; Conditions shows when trades have worked, by everything known at the entry, and by the time of day over the years. Both are for exploring: a finding counts only once a full backtest confirms it." },
  { view: "learning", title: "Machine learning",
    text: () => "A model learns from every strategy's trades which setups tend to lose. It runs in shadow mode: it gives its opinion on each trade and blocks none, until its own test shows that listening to it helps." },
  { view: "news", title: "News",
    text: () => "The morning briefing, the week's economic calendar, and market headlines with their mood. The bot pauses around the big scheduled releases." },
  { view: "data", title: "Data & service: is everything running?",
    text: () => "Whether the bot's background service is running, what was recorded today, and the track record: each trading day on four counts. The evening run, the backup recorder and the safe copy of your data each report here." },
  { view: "messages", title: "Messages and Help: when the bot tells you something",
    text: () => "Every notification the bot sends is kept under Messages. Help says what each one means and what to do about it. The Glossary explains every term the app uses, and What's new lists each change to the bot in plain words." },
  { view: "today", title: "That's the tour",
    text: () => "Three more things: the SPY mark in the Mac's menu bar shows the bot's state without opening the app, Command-K goes to anything by name, and this tour is on the Help page whenever you want it again." },
];
state.tour = -1;  // the step shown; -1: not on the tour

function tourStep(i) {
  state.tour = i;
  const on = i >= 0 && i < TOUR.length;
  $("tour").classList.toggle("hidden", !on);
  if (!on) { state.tour = -1; return; }
  const step = TOUR[i];
  $("tour-step").textContent = `${i + 1} of ${TOUR.length}`;
  $("tour-title").textContent = step.title;
  $("tour-text").textContent = step.text();
  $("tour-back").classList.toggle("hidden", i === 0);
  $("tour-next").textContent = i === TOUR.length - 1 ? "Done" : "Next";
  if (state.view !== step.view) show(step.view);
  // (a step that counts what its page shows says it again once the page has loaded)
  setTimeout(() => { if (state.tour === i) $("tour-text").textContent = step.text(); }, 1500);
  $("tour-next").focus();
}

function startTour() {
  saveSetting("tourOffered", true);
  $("tour-offer").classList.add("hidden");
  tourStep(0);
}

$("tour-next").addEventListener("click", () => tourStep(state.tour + 1));
$("tour-back").addEventListener("click", () => tourStep(Math.max(state.tour - 1, 0)));
$("tour-end").addEventListener("click", () => tourStep(-1));
$("tour-start").addEventListener("click", startTour);
$("help-tour").addEventListener("click", startTour);
$("tour-later").addEventListener("click", () => {
  saveSetting("tourOffered", true);
  $("tour-offer").classList.add("hidden");
});
// Offered once, on Today, to someone who hasn't seen it
$("tour-offer").classList.toggle("hidden", loadSetting("tourOffered", false));

// --- Messages: everything the bot has told you, kept ---

state.messages = { data: null, filter: "all", drawn: null };

async function refreshMessages() {
  state.messages.data = await api("/api/messages");
  drawMessages();
}

function drawMessages() {
  const m = state.messages, d = m.data;
  if (!d) return;
  document.querySelectorAll("#messages-filter button").forEach((b) => b.classList.toggle("active", b.dataset.filter === m.filter));
  const shown = d.messages.filter((x) => m.filter === "all" || x.matters);
  const needed = d.messages.filter((x) => x.matters).length;
  const since = d.since ? longDay(d.since, { month: "long", day: "numeric" }) : "";
  $("messages-sub").textContent = m.filter === "all"
    ? `${plural(shown.length, "message")} in the last ${d.days} days, newest first`
    : `${plural(shown.length, "message")} that asked something of you`;
  $("messages-lead").textContent = !d.since
    ? "Nothing has been kept yet. From now on every notification the bot sends (to this Mac and to your phone) is kept here too, so one that's swiped away isn't lost."
    : `Every notification the bot has sent since ${since}, to this Mac and to your phone, the backup recorder's included. ${needed ? `${needed} of them asked something of you (marked with a dot): each links to what to do.` : "None so far asked anything of you: they were all news."}`;
  // Rebuilt only when it changes, so a message being read doesn't jump
  const drawn = `${m.filter}:${d.messages.length}:${d.messages.length ? d.messages[0].at : ""}`;
  if (m.drawn === drawn) return;
  m.drawn = drawn;
  const groups = [];
  for (const x of shown) {
    const day = new Date(x.at).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: NY });
    if (!groups.length || groups[groups.length - 1].day !== day) groups.push({ day, items: [] });
    groups[groups.length - 1].items.push(x);
  }
  fill($("messages-list"), groups.flatMap((g) => [
    el("div", { class: "changes-day", text: g.day }),
    el("div", { class: "card flush changes-group" }, ...g.items.map((x) => {
      const advice = x.matters ? el("button", { class: "link-button", text: "What to do" }) : null;
      if (advice) advice.addEventListener("click", () => openGuide(x.help));
      return el("div", { class: `message-row${x.matters ? " matters" : ""}` },
        el("span", { class: "when", text: new Date(x.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: NY }) }),
        el("span", { class: "what" }, x.title, x.by === "recorder" ? el("span", { class: "by", text: "from the backup recorder" }) : null),
        advice || el("span", {}),
        el("span", { class: "text", text: x.message }));
    })),
  ]));
}

document.querySelectorAll("#messages-filter button").forEach((button) => button.addEventListener("click", () => {
  state.messages.filter = button.dataset.filter;
  drawMessages();
}));

// --- Help: what to do when the bot tells you something ---

state.help = { groups: null, byId: {}, byCheck: {}, query: "", focus: null, drawn: null };

async function loadGuide() {
  if (state.help.groups) return;
  const g = await api("/api/guide");
  for (const group of g.groups) {
    for (const e of group.entries) {
      state.help.byId[e.id] = e;
      for (const label of e.checks) state.help.byCheck[label] = e.id;
    }
  }
  state.help.groups = g.groups;
}

async function refreshHelp() {
  await loadGuide();
  drawHelp();
}

function drawHelp() {
  const h = state.help;
  if (!h.groups) return;
  const q = h.query.trim().toLowerCase();
  const match = (e) => !q || [e.title, e.means, ...e.steps, ...e.also, ...e.where].some((s) => s.toLowerCase().includes(q));
  const groups = h.groups.map((x) => ({ name: x.name, entries: x.entries.filter(match) })).filter((x) => x.entries.length);
  const shown = groups.reduce((n, x) => n + x.entries.length, 0);
  $("help-sub").textContent = q
    ? `${plural(shown, "entry", "entries")} matching "${h.query.trim()}"`
    : "Every alert, email and warning the bot can send, and the steps to take";
  $("help-empty").classList.toggle("hidden", shown > 0);
  if (h.drawn !== q) {  // rebuilt only when the search changes, so an entry you've opened stays open
    h.drawn = q;
    fill($("help-list"), groups.flatMap((x) => [
      el("div", { class: "changes-day", text: x.name }),
      el("div", { class: "card flush changes-group" }, ...x.entries.map((e) => el("details", { class: "help-entry", id: `help-${e.id}`, open: Boolean(q) && shown <= 3 },
        el("summary", {},
          el("span", { class: "what" }, e.title, el("span", { class: "where", text: `Shows up: ${e.where.join(", ")}` })),
          el("span", { class: `badge soon-${e.soon}`, text: e.how_soon }),
          icon("chevron")),
        el("div", { class: "help-body" },
          el("p", { text: e.means }),
          e.steps.length ? el("ol", {}, ...e.steps.map((s) => el("li", { text: s }))) : null),
      ))),
    ]));
  }
  if (h.focus) {  // opened for one entry: open it, bring it into view, and show which it is
    const found = document.getElementById(`help-${h.focus}`);
    h.focus = null;
    if (found) {
      found.open = true;
      found.scrollIntoView({ block: "center" });
      found.classList.add("found");
      setTimeout(() => found.classList.remove("found"), 2200);
    }
  }
}

function openGuide(id) {
  state.help.focus = id;
  state.help.query = "";
  $("help-search").value = "";
  show("help");
}

$("help-search").addEventListener("input", (event) => {
  state.help.query = event.target.value;
  drawHelp();
});
loadGuide().catch((error) => console.error("the help page", error));

// --- What's new: every change to the bot, in its own words ---

state.changes = { data: null, filter: "all" };

async function refreshChanges() {
  state.changes.data = await api("/api/changes");
  drawUpdated(state.changes.data);
  drawChanges();
}

// At the foot of the sidebar: when the bot's code last changed
function drawUpdated(c) {
  const line = $("updated");
  line.classList.toggle("hidden", !c.commits.length);
  if (c.commits.length) line.textContent = `Updated ${new Date(c.commits[0].at).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: NY })} · what's new`;
}
$("updated").addEventListener("click", () => show("changes"));
api("/api/changes").then(drawUpdated).catch(() => {});

function drawChanges() {
  const c = state.changes.data;
  if (!c) return;
  const trading = state.changes.filter === "trading";
  document.querySelectorAll("#changes-filter button").forEach((b) => b.classList.toggle("active", b.dataset.filter === state.changes.filter));
  const shown = c.commits.filter((x) => !trading || x.trading);
  const lead = $("changes-lead");
  if (!c.commits.length) {
    lead.textContent = "No change history here: it's read from the project's git history.";
  } else if (c.last_trading_change) {
    const day = new Date(c.last_trading_change).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: NY });
    const since = c.since_trading_change;
    const f = c.freeze, until = f ? longDay(f.until, { month: "long", day: "numeric" }) : "";
    const frozen = !f ? "" : f.held
      ? ` It's frozen until ${until}, so the days recorded stay comparable: a change to it before then fails the bot's tests.`
      : ` It's meant to be frozen until ${until}, but it has changed: the days from now on won't be comparable with those before.`;
    lead.textContent = `How the bot trades last changed on ${day}. ${since ? `The ${plural(since, "change")} since ${since === 1 ? "was" : "were"} to its analysis and the app only, so` : "So"} every day traded since then is one run of the same trading code.${frozen} Changes marked "changes how it trades" are the ones to know about when reading results: the Performance page's equity curve is marked where they took effect.`;
  } else {
    lead.textContent = "None of these changed how the bot trades.";
  }
  $("changes-sub").textContent = `${plural(shown.length, "change")}${trading ? " to how it trades" : ""}, newest first`;
  // The list is rebuilt only when it changes, so an entry you've opened stays open
  const drawn = `${state.changes.filter}:${c.commits.length}:${c.commits.length ? c.commits[0].hash : ""}`;
  if (state.changes.drawn === drawn) return;
  state.changes.drawn = drawn;
  // Grouped by the New York day they were made on
  const groups = [];
  for (const x of shown) {
    const day = new Date(x.at).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", timeZone: NY });
    if (!groups.length || groups[groups.length - 1].day !== day) groups.push({ day, items: [] });
    groups[groups.length - 1].items.push(x);
  }
  fill($("changes-list"), groups.flatMap((g) => [
    el("div", { class: "changes-day", text: g.day }),
    el("div", { class: "card flush changes-group" }, ...g.items.map((x) => el("details", { class: "change" },
      el("summary", {},
        el("span", { class: "when", text: new Date(x.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: NY }) }),
        el("span", { class: "what", text: x.title }),
        x.trading ? el("span", { class: "badge trading", text: "changes how it trades", title: "It touched the code that decides trades: results before and after it aren't one run" }) : null),
      el("p", { class: "change-body", text: x.body || "No further explanation was written for this one." }),
    ))),
  ]));
}

document.querySelectorAll("#changes-filter button").forEach((b) => b.addEventListener("click", () => {
  state.changes.filter = b.dataset.filter;
  drawChanges();
}));

// The evening run's own record: what each step did, how long it took, what went wrong.
const STEP_SAYS = { ok: "Done", failed: "Failed", problem: "Couldn't tonight", stopped: "Cut off here", running: "Running" };

async function refreshNightly() {
  const { runs } = await api("/api/nightly");
  const r = runs[0], toggle = $("nightly-toggle");
  if (!r) {
    $("nightly-summary").textContent = "No run recorded yet: the next one after the close will be.";
    for (const id of ["nightly-table", "nightly-toggle"]) $(id).classList.add("hidden");
    return;
  }
  const day = longDay(r.day, { weekday: "long", month: "short", day: "numeric" });
  const earlier = runs.slice(1), bad = earlier.filter((x) => x.failed || x.state === "stopped");
  const before = !earlier.length ? "" : bad.length
    ? ` Of the ${plural(earlier.length, "run")} before it, ${bad.length} had trouble (${bad.map((x) => longDay(x.day, { month: "short", day: "numeric" })).join(", ")}).`
    : ` The ${plural(earlier.length, "run")} before it ${earlier.length === 1 ? "was" : "were"} clean.`;
  $("nightly-summary").textContent = `${day}${r.finished ? `, finished ${time(r.finished)}` : ""}: ${r.headline}${before}`;
  const strip = $("nightly-strip");
  strip.classList.toggle("hidden", runs.length < 2);
  fill(strip, [el("span", { text: `The last ${runs.length} runs:` }), ...[...runs].reverse().map((x) => el("span", {
    class: `run-dot ${x.state === "running" ? "live" : x.failed || x.state === "stopped" ? "bad" : x.problems ? "warn" : ""}`,
    title: `${longDay(x.day, { weekday: "short", month: "short", day: "numeric" })}: ${x.headline}`,
  }))]);
  // Trouble is always listed; every step, on demand
  const trouble = r.steps.filter((s) => s.status !== "ok");
  const rows = state.nightlyOpen ? r.steps : trouble;
  toggle.classList.toggle("hidden", r.steps.length === trouble.length);
  toggle.textContent = state.nightlyOpen ? "Show only the trouble" : `Show all ${r.steps.length} steps`;
  toggle.setAttribute("aria-expanded", String(Boolean(state.nightlyOpen)));
  $("nightly-table").classList.toggle("hidden", !rows.length);
  const took = (seconds) => (seconds == null ? "–" : seconds < 90 ? `${seconds.toFixed(seconds < 10 ? 1 : 0)} s` : `${(seconds / 60).toFixed(1)} min`);
  fill($("nightly-rows"), rows.map((s) => el("tr", { class: s.status },
    el("td", { class: "strong", text: s.doing[0].toUpperCase() + s.doing.slice(1) }),
    el("td", { class: "num", text: took(s.seconds) }),
    el("td", { text: s.status === "ok" ? (s.detail || "Done") : `${STEP_SAYS[s.status]}${s.detail ? `: ${s.detail}` : ""}` }),
  )));
}

$("nightly-toggle").addEventListener("click", () => {
  state.nightlyOpen = !state.nightlyOpen;
  refreshNightly().catch(console.error);
});

// The track record: each trading day on four counts (the nightly checks' own findings)
async function refreshTrack() {
  const t = await api("/api/track");
  $("track-card").classList.toggle("hidden", !t.days.length);
  if (!t.days.length) return;
  const n = t.days.length;
  const clean = t.streak === n ? `All ${n === 1 ? "of it" : n} clean on every count.`
    : t.streak ? `The last ${plural(t.streak, "day")} ${t.streak === 1 ? "was" : "were"} clean on every count.`
      : "The latest day wasn't clean on every count: point at a mark to see why.";
  $("track-summary").textContent = `The last ${plural(n, "trading day")}, the oldest on the left. ${clean}`;
  const when = (d) => longDay(d.day, { weekday: "long", month: "long", day: "numeric" });
  const months = t.days.map((d, i) => (i === 0 || d.day.slice(0, 7) !== t.days[i - 1].day.slice(0, 7)
    ? longDay(d.day, { month: "short" }) : ""));
  // (a line before each Monday, or the first day after a gap of days, marks the weeks)
  const week = (i) => i > 0 && new Date(`${t.days[i].day}T12:00:00`).getDay() <= new Date(`${t.days[i - 1].day}T12:00:00`).getDay();
  fill($("track"), [
    el("thead", {},
      el("tr", {}, el("th", {}), ...t.days.map((d, i) => el("td", { class: "track-month", text: months[i] }))),
      el("tr", {}, el("th", {}), ...t.days.map((d, i) => el("td", { class: week(i) ? "track-week" : "", text: String(Number(d.day.slice(8))), title: when(d) })))),
    el("tbody", {}, ...t.rows.map((row) => el("tr", {},
      el("th", { scope: "row" }, row.label, el("span", { class: "count", text: row.of ? `${row.ok} of ${row.of}` : "" })),
      ...t.days.map((d, i) => {
        const cell = d[row.key], said = `${when(d)}: ${cell.detail}`;
        return el("td", { class: week(i) ? "track-week" : "", title: said }, el("i", { class: `track-mark ${cell.level}`, role: "img", "aria-label": said }));
      })))),
  ]);
}

function refreshData(s) {
  const [level, symbol, title, detail] = serviceState(s);
  const mark = $("svc-mark");
  mark.className = `status-mark ${level}`;
  mark.replaceChildren(icon(symbol));
  $("svc-title").textContent = title;
  $("svc-detail").textContent = detail;
  $("svc-stop").classList.toggle("hidden", s.stopped_today || !s.installed || !s.market_hours);
  $("svc-resume").classList.toggle("hidden", !s.stopped_today);

  const facts = [
    ["Installed", s.installed ? "Yes, as a background service (launchd)" : "No"],
    ["Runs", "Weekdays, 9:20 AM to 4:00 PM New York time"],
    ["Right now", s.market_hours ? "Inside market hours" : "Outside market hours"],
  ];
  if (s.picks) {
    facts.push(["Automatic picks", s.picks.strategies.join(", ")]);
    if (s.picks.through && s.picks.through !== "None") {
      facts.push(["Picked from", `results through ${longDay(s.picks.through, { month: "short", day: "numeric" })}`]);
    }
  }
  fill($("service"), facts.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v })]));

  const c = s.coverage;
  const stat = (label, value, note) => el("div", { class: "stat" }, el("div", { class: "stat-label", text: label }),
    el("div", { class: "stat-value", text: value }), note ? el("div", { class: "stat-note", text: note }) : null);
  const count = (n) => n.toLocaleString("en-US");
  fill($("coverage"), [
    stat("SPY quotes", c.spy_from ? `${time(c.spy_from)} – ${time(c.spy_to)}` : "None yet", c.spy_from ? "first to latest" : ""),
    stat("Quotes", count(c.quotes), `${c.options} options · ${c.indexes} of 3 VIX indexes`),
    stat("5-second bars", count(c.bars), "SPY candles"),
    stat("Option snapshots", count(c.option_stats), "Greeks, volume, open interest"),
    stat("Order flow", count(c.flow || 0), "5-second buy and sell volume"),
    stat("Option market", count(c.market || 0), "put/call volume and IV, each minute"),
    stat("Related markets", count(c.context || 0), "QQQ, IWM, bonds, sectors: 1-minute candles"),
    stat("Pre-market", count(c.premarket), "SPY minutes before 9:30"),
    stat("Headlines", count(c.headlines), "since 4 AM"),
  ]);
  const problems = c.problems;
  const after = nyNow().minutes >= CLOSE;
  fill($("coverage-problems"), problems.length
    ? problems.map((p) => el("li", {}, icon("alert", "icon bad"), el("span", { text: p })))
    : after ? [el("li", {}, icon("check", "icon ok"), el("span", { text: "Nothing missing today." }))] : []);

  // The log, with each line's time dimmed
  fill($("log"), s.log.length ? s.log.flatMap((line, i) => {
    const match = line.match(/^(\d\d:\d\d:\d\d)(.*)$/);
    const parts = match ? [el("span", { class: "t", text: match[1] }), match[2]] : [line];
    return i ? ["\n", ...parts] : parts;
  }) : ["No log yet today."]);
  const log = $("log");
  log.scrollTop = log.scrollHeight;
}

function bytes(n) {
  const units = ["bytes", "KB", "MB", "GB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${i ? n.toFixed(n >= 100 ? 0 : 1) : n} ${units[i]}`;
}

async function refreshStorage() {
  const s = await api("/api/storage");
  $("storage-total").textContent = `${bytes(s.total)} in all`;
  const biggest = Math.max(1, ...s.folders.map((f) => f.bytes));
  fill($("storage"), s.folders.flatMap((f) => {
    const bar = el("div", { class: "bar-fill" });
    bar.style.width = `${(f.bytes / biggest) * 100}%`;
    return [
      el("span", { text: f.name, title: `data/${f.folder}: ${plural(f.files, "file")}` }),
      el("div", { class: "bar-track" }, bar),
      el("span", { class: "size", text: bytes(f.bytes) }),
    ];
  }));
}

$("svc-stop").addEventListener("click", async () => {
  const ok = await ask({
    title: "Stop the bot for today?",
    body: "It closes any open paper positions and stops recording. It starts again on its own next trading day, or you can resume it today.",
    ok: "Stop for today", danger: true,
  });
  if (!ok) return;
  try {
    await post("/api/service/stop");
    toast("Stopped for today.");
  } catch (error) {
    toast(`Couldn't stop it: ${error.message}`, "error");
  }
  refresh();
});

$("svc-resume").addEventListener("click", async () => {
  try {
    await post("/api/service/resume");
    toast("Resumed. It starts again within a minute if it's market hours.");
  } catch (error) {
    toast(`Couldn't resume it: ${error.message}`, "error");
  }
  refresh();
});

$("trade-filter").addEventListener("change", () => {
  state.tradeFilter = $("trade-filter").value;
  if (state.bars) renderChart(state.bars, false);
  refreshToday().catch(console.error);
});

// --- open positions ---

const POSITION_ROWS = 8;  // open positions listed until asked for all

function drawPositions(positions) {
  $("positions-card").classList.toggle("hidden", positions.length === 0);
  const newest = [...positions].sort((a, b) => b.position.opened.localeCompare(a.position.opened));
  const valued = positions.filter((s) => s.position.pnl != null);
  const total = valued.reduce((sum, s) => sum + s.position.pnl, 0);
  $("positions-note").textContent = positions.length
    ? `${positions.length} open${valued.length ? ` · ${money(total)} if closed now` : ""}` : "";
  const cut = !state.allPositions && newest.length > POSITION_ROWS + 2;
  closePaths($("position-rows"));
  fill($("position-rows"), (cut ? newest.slice(0, POSITION_ROWS) : newest).map((s) => {
    const p = s.position;
    const credit = p.entry < 0;
    const price = (x) => (x == null ? "–" : dollars(Math.abs(x)));
    const key = `position|${s.name}`;
    const row = el("tr", { class: "clickable", title: `Open ${s.name}`, "data-path": key },
      el("td", { class: "strong" }, el("span", { class: "path-name" }, pathToggle(key, s.name, "position"), s.name)),
      el("td", { text: `${p.contracts > 1 ? `${p.contracts} × ` : ""}${p.option}` }),
      el("td", { class: "num", text: time(p.opened) }),
      el("td", { class: "num held-live", "data-since": p.opened, text: held((Date.now() - Date.parse(p.opened)) / 60000) }),
      el("td", { class: "num", text: `${price(p.entry)}${credit ? " credit" : ""} → ${price(p.mark)}` }),
      el("td", { class: `num strong ${p.pnl == null ? "" : tone(p.pnl)}`, text: p.pnl == null ? "No quote yet" : money(p.pnl) }),
    );
    row.addEventListener("click", () => show("strategy", s.name));
    return row;
  }));
  if (newest.length > POSITION_ROWS + 2) {
    const toggle = el("button", { class: "link-button muted-link", text: cut
      ? `Show all ${newest.length} open positions` : `Show the newest ${POSITION_ROWS}` });
    toggle.addEventListener("click", () => { state.allPositions = !state.allPositions; drawPositions(positions); });
    $("position-rows").append(el("tr", { class: "more-row" }, el("td", { colspan: "6" }, toggle)));
  }
  openPaths($("position-rows"), dayInput.value || todayNY());
}

// --- each trade's price from entry to exit, in a panel under its row ---
// (open positions: the trade still open; strategies: every trade of the day)

const pathsOpen = new Set();  // "position|NAME" and "strategy|NAME" whose panel is open
const pathData = new Map();  // `${day}|${name}` -> { at, data }, so a refresh doesn't refetch
const PATH_REFRESH_MS = 30000;

function pathToggle(key, name, what) {
  const opened = pathsOpen.has(key);
  const label = `${opened ? "Hide" : "Show"} the price through ${name}'s ${what === "position" ? "open trade" : "trades"}`;
  const button = el("button", { class: `icon-button path-toggle${opened ? " open" : ""}`, title: label,
    "aria-label": label, "aria-expanded": String(opened) }, icon("chevron"));
  button.addEventListener("click", (event) => {
    event.stopPropagation();  // the row itself opens the strategy's page
    if (pathsOpen.has(key)) pathsOpen.delete(key); else pathsOpen.add(key);
    const tbody = button.closest("tbody");
    closePaths(tbody, key);
    const row = button.closest("tr");
    const now = pathsOpen.has(key);
    button.classList.toggle("open", now);
    button.setAttribute("aria-expanded", String(now));
    const again = `${now ? "Hide" : "Show"} the price through ${name}'s ${what === "position" ? "open trade" : "trades"}`;
    button.title = again;
    button.setAttribute("aria-label", again);
    if (now) openPath(row, dayInput.value || todayNY());
  });
  return button;
}

// Remove the panels under `tbody`'s rows (only `key`'s, if given), and their charts.
function closePaths(tbody, key = null) {
  tbody.querySelectorAll("tr.path-row").forEach((row) => {
    if (key && row.dataset.for !== key) return;
    for (const c of row._charts || []) {
      c.remove();
      const i = charts.indexOf(c);
      if (i >= 0) charts.splice(i, 1);
    }
    row.remove();
  });
}

function openPaths(tbody, day) {
  tbody.querySelectorAll("tr[data-path]").forEach((row) => {
    if (pathsOpen.has(row.dataset.path)) openPath(row, day);
  });
}

async function openPath(row, day) {
  const key = row.dataset.path;
  const [kind, name] = [key.slice(0, key.indexOf("|")), key.slice(key.indexOf("|") + 1)];
  const box = el("div", { class: "trade-paths" }, el("div", { class: "muted small", text: "Loading…" }));
  const panel = el("tr", { class: "path-row", "data-for": key }, el("td", { colspan: String(row.children.length) }, box));
  row.after(panel);
  const cached = pathData.get(`${day}|${name}`);
  const live = day === todayNY() && nyNow().minutes < 16 * 60 + 5;
  let data = cached && (!live || Date.now() - cached.at < PATH_REFRESH_MS) ? cached.data : null;
  if (!data) {
    try {
      data = await api(`/api/trade-paths?${new URLSearchParams({ day, strategy: name })}`);
      pathData.set(`${day}|${name}`, { at: Date.now(), data });
    } catch (error) {
      console.error("the trade's prices", error);
      if (cached) data = cached.data;
      else { fill(box, [el("div", { class: "muted small", text: "Couldn't load this trade's prices. Its fills or quotes may not be recorded." })]); return; }
    }
  }
  if (!panel.isConnected) return;  // closed, or the table redrawn, meanwhile
  const trades = kind === "position" ? data.trades.filter((t) => t.open) : [...data.trades].reverse();
  if (!trades.length) { fill(box, [el("div", { class: "muted small", text: "No trades to show." })]); return; }
  panel._charts = [];
  box.classList.toggle("single", trades.length === 1);
  fill(box, trades.map((t) => drawPath(t, panel)));
}

// One trade: what closing it would have got at each moment (blue above what it was opened at,
// red below; for a credit spread the cost to close, where lower is better), its fills marked.
function drawPath(t, panel) {
  const up = css("--up"), down = css("--down");
  const good = t.credit ? down : up, bad = t.credit ? up : down;  // a credit spread wants its cost to fall
  const when = t.open ? `${time(t.opened)} → now` : `${time(t.opened)} → ${time(t.closed)}`;
  const minutes = ((t.open ? Date.now() : Date.parse(t.closed)) - Date.parse(t.opened)) / 60000;
  const result = t.pnl == null ? "–" : money(t.pnl);
  const resultNote = t.open ? "if closed now, before the fees to close" : `after ${dollars(t.fees)} in fees`;
  const priceWord = t.credit ? "Cost to close" : "What selling gets";
  const readout = el("div", { class: "path-readout muted small" });
  const resting = `${priceWord}, per share. Hover to see a moment.`;
  readout.textContent = resting;
  const chartBox = el("div", { class: "path-chart" });
  const card = el("div", { class: "path" },
    el("div", { class: "path-head" },
      el("span", { class: "strong", text: `${t.contracts > 1 ? `${t.contracts} × ` : ""}${t.option}` }),
      el("span", { class: "muted", text: `${when} · ${held(minutes)}` }),
      el("span", { class: "path-prices", text: `${t.credit ? "Credit" : "Bought at"} ${dollars(t.entry)}${t.exit != null ? ` → ${t.credit ? "bought back at" : "sold at"} ${dollars(t.exit)}` : ""}` }),
      el("span", { class: `strong ${t.pnl == null ? "" : tone(t.pnl)}`, title: resultNote, text: result })),
    chartBox, readout);
  const short = minutes < 10;  // a scalp of a few minutes: its clock in seconds
  const ticks = short ? (s) => clockSeconds(s).replace(/ [AP]M$/, "") : tickLabel;
  const chart = makeChart(chartBox, {
    rightPriceScale: { minimumWidth: 56, scaleMargins: { top: 0.15, bottom: 0.12 } },
    timeScale: { timeVisible: true, secondsVisible: short, tickMarkFormatter: ticks, rightOffset: 1, fixLeftEdge: true, fixRightEdge: true },
    handleScroll: false, handleScale: false,
    localization: { timeFormatter: clockSeconds, priceFormatter: (p) => `$${p.toFixed(2)}` },
  });
  panel._charts.push(chart);
  const line = chart.addBaselineSeries({
    baseValue: { type: "price", price: t.entry }, lineWidth: 2, priceLineVisible: false, lastValueVisible: true,
    topLineColor: good, topFillColor1: alpha(good, 0.2), topFillColor2: alpha(good, 0.02),
    bottomLineColor: bad, bottomFillColor1: alpha(bad, 0.02), bottomFillColor2: alpha(bad, 0.2),
  });
  line.setData(t.price);
  line.createPriceLine({ price: t.entry, color: css("--border-strong"), lineWidth: 1, lineStyle: 2,
    axisLabelVisible: true, title: t.credit ? "credit" : "entry" });
  line.setMarkers(t.fills.map((f) => ({ time: f.time, position: f.buy ? "belowBar" : "aboveBar",
    shape: f.buy ? "arrowUp" : "arrowDown", color: f.buy ? up : down, size: 1 })));
  chart.timeScale().fitContent();
  const price = new Map(t.price.filter((x) => x.value != null).map((x) => [x.time, x.value]));
  const made = new Map(t.made.filter((x) => x.value != null).map((x) => [x.time, x.value]));
  chart.subscribeCrosshairMove((param) => {
    const v = param.time == null ? null : price.get(param.time);
    if (v == null) { readout.textContent = resting; return; }
    const m = made.get(param.time);
    readout.textContent = `${clockSeconds(param.time)} · ${priceWord.toLowerCase()} ${dollars(v)}`
      + (m != null ? ` · closing then: ${money(m)} before the fees to close` : "");
  });
  return card;
}

// --- the game plan: what's set up for the session, before the open ---

const PLAN_TITLES = { premarket: "Before the open", session: "Market open", next: "Next session", past: "Looking back" };

function hidePlan() {
  $("plan").classList.add("hidden");
  state.plan = null;
  drawLevels();
}

async function refreshPlan() {
  const p = await api("/api/plan");
  state.plan = p;
  renderPlan(p);
  return p;
}

// A day gone by: its plan as it stood that morning (none for a day the market was shut).
async function refreshPastPlan(day) {
  const p = await api(`/api/plan?day=${day}`);
  if ((dayInput.value || todayNY()) !== day) return null;  // moved to another day meanwhile
  if (!p) { hidePlan(); return null; }
  state.plan = p;
  renderPlan(p);
  return p;
}

function planSub(p) {
  const m = market();
  const { minutes: t } = nyNow();
  const s = state.status || {};
  if (p.phase === "past") return "What was set up that morning, as it stood then; how the day went is below";
  if (p.phase === "session") return `${m.detail} · ${s.running ? "the bot is trading" : "the bot isn't running"}`;
  if (p.phase === "premarket") {
    const bot = s.running ? "the bot is connected" : t < 9 * 60 + 20 ? `the bot starts in ${span(9 * 60 + 20 - t)}` : "the bot should be starting";
    return `Opens in ${span(9 * 60 + 30 - t)} · ${bot}`;
  }
  return `Opens ${longDay(p.day, { weekday: "long" })} at 9:30 AM · the bot starts by itself at 9:20 AM`;
}

// Open or not is remembered per day and phase; for days gone by, once for them all.
const planKey = (p) => (p.phase === "past" ? "plan.past" : `plan.${p.day}.${p.phase}`);

function planOpen(p) {
  return loadSetting(planKey(p), p.phase !== "session" && p.phase !== "past");
}

function setPlanOpen(open) {
  const p = state.plan;
  if (!p) return;
  saveSetting(planKey(p), open);
  applyPlanOpen(open);
}

function applyPlanOpen(open) {
  $("plan-body").classList.toggle("hidden", !open);
  $("plan-strip").classList.toggle("hidden", open);
  $("plan-toggle").setAttribute("aria-expanded", String(open));
  $("plan-toggle").querySelector("span").textContent = open ? "Hide" : "Show plan";
  requestAnimationFrame(reportDragRegions);
}

$("plan-toggle").addEventListener("click", () => setPlanOpen($("plan-toggle").getAttribute("aria-expanded") !== "true"));
$("plan-ready").addEventListener("click", () => setPlanOpen(true));
$("plan-change").addEventListener("click", () => show("strategies"));
$("plan-coming").addEventListener("click", () => {
  show("performance");
  setTimeout(() => $("ahead-card").scrollIntoView({ block: "start", behavior: "smooth" }), 600);
});

function readiness(checks) {
  const bad = checks.filter((c) => c.level === "bad").length, warn = checks.filter((c) => c.level === "warn").length;
  if (bad) return { level: "bad", icon: "alert", text: "Needs attention" };
  if (warn) return { level: "warn", icon: "alert", text: `${warn} ${warn === 1 ? "thing" : "things"} to check` };
  return { level: "ok", icon: "check", text: "All set" };
}

const CHECK_ICONS = { ok: "check", warn: "alert", bad: "alert", wait: "clock" };

function renderPlan(p) {
  $("plan").classList.remove("hidden");
  const dayName = longDay(p.day, { weekday: "long" });
  $("plan-eyebrow").textContent = PLAN_TITLES[p.phase];
  $("plan-title").textContent = p.phase === "session" ? "Today's plan" : `${dayName}'s game plan`;
  $("plan-sub").textContent = planSub(p);
  const past = p.phase === "past";  // no checklist: that's about now
  const ready = readiness(p.checks);
  const pill = $("plan-ready");
  pill.className = `ready-pill ${ready.level}${past ? " hidden" : ""}`;
  pill.replaceChildren(icon(ready.icon), ready.text);
  $("plan-checks-card").classList.toggle("hidden", past);
  $("plan-change").classList.toggle("hidden", past);
  $("plan-strategies-title").textContent = past ? "What it traded" : "Set to trade";

  const next = p.coming, coming = $("plan-coming");
  coming.classList.toggle("hidden", !next);
  if (next) {
    const count = next.need == null ? "" : ` (${next.have} of ${next.need} so far)`;
    coming.textContent = `Next: ${next.label[0].toLowerCase()}${next.label.slice(1)}, after ${longDay(next.on, { weekday: "long" })}'s close${count}`;
  }
  // Ready to trade
  fill($("plan-checks"), p.checks.map((c) => {
    // A line that needs attention leads to what to do about it (Help)
    const advice = ["warn", "bad"].includes(c.level) ? state.help.byCheck[c.label] : null;
    const link = advice ? el("button", { class: "link-button what-to-do", text: "What to do" }) : null;
    if (link) link.addEventListener("click", () => openGuide(advice));
    return el("li", { class: c.level },
      icon(CHECK_ICONS[c.level]), el("span", { class: "label", text: c.label }), el("span", { class: "detail", text: c.detail }), link);
  }));
  $("plan-checked").textContent = past ? "" : `checked ${time(p.now)}`;

  renderNight(p);
  renderLadder(p);
  renderPlanEvents(p);
  renderPlanStrategies(p);
  renderPlanForecast(p);
  renderPlanEventOdds(p);
  renderStrip(p);
  applyPlanOpen(planOpen(p));
  drawLevels();
}

function signed(x, digits = 2) {
  return `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(digits)}`;
}

function termLabel(term) {
  if (term == null) return "";
  return term > 1.1 ? "a stressed day priced" : term < 0.85 ? "a calm day priced" : "a normal day priced";
}

function renderNight(p) {
  const b = p.briefing && p.briefing.made_at ? p.briefing : null;
  const box = $("plan-night");
  $("plan-night-title").textContent = b ? "Overnight" : "Since the close";
  $("plan-night-time").textContent = b ? `${b.kind === "final" ? "briefing" : "snapshot"} at ${time(b.made_at)}` : "";
  const stat = (label, value, note, cls = "") => el("div", { class: "stat" },
    el("div", { class: "stat-label", text: label, title: label }),
    el("div", { class: `stat-value ${cls}`, text: value }),
    note ? el("div", { class: "stat-note", text: note }) : null);
  const gauge = (score) => {
    const g = el("div", { class: "gauge" });
    if (score != null) {
      const needle = el("i");
      needle.style.left = `${((Math.max(-1, Math.min(1, score)) + 1) / 2) * 100}%`;
      g.append(needle);
    }
    return g;
  };
  const parts = [];
  if (b) {
    parts.push(
      el("div", { class: "mood" },
        el("span", { class: "mood-label", text: b.label }),
        b.score == null ? null : el("span", { class: `tabular ${tone(b.score)}`, text: signed(b.score) }),
        el("span", { class: "muted small", text: "overnight read" })),
      gauge(b.score),
      el("div", { class: "gauge-scale" }, el("span", { text: "Bearish" }), el("span", { text: "Neutral" }), el("span", { text: "Bullish" })),
      el("div", { class: "night-stats" },
        stat("S&P futures", pct(b.futures), "since the 4 PM close", b.futures == null ? "" : tone(b.futures)),
        stat("SPY pre-market", pct(b.premarket), b.spy_last ? `at ${b.spy_last.toFixed(2)}` : "vs. the last close", b.premarket == null ? "" : tone(b.premarket)),
        stat("VIX", b.vix ? b.vix.toFixed(2) : "–", b.vix_change == null ? "" : `${pct(b.vix_change)} vs. close`),
        b.term ? stat("VIX1D / VIX9D", b.term.toFixed(2), termLabel(b.term))
          : stat("VIX1D", b.vix1d ? b.vix1d.toFixed(2) : "–", b.vix1d_change == null ? "today's expected swing" : `${pct(b.vix1d_change)} vs. close`),
      ),
    );
  } else {
    const mood = p.mood;
    parts.push(
      el("div", { class: "mood" },
        el("span", { class: "mood-label", text: mood ? mood.label : "No read yet" }),
        mood ? el("span", { class: `tabular ${tone(mood.score)}`, text: signed(mood.score) }) : null,
        el("span", { class: "muted small", text: mood ? `from ${plural(mood.count, "headline")}` : "" })),
      gauge(mood ? mood.score : null),
      el("div", { class: "gauge-scale" }, el("span", { text: "Bearish" }), el("span", { text: "Neutral" }), el("span", { text: "Bullish" })),
      el("div", { class: "night-note", text: p.phase === "next"
        ? "Futures, SPY's pre-market, and the VIX come in from 7 AM, with a fresh snapshot every 15 minutes."
        : p.phase === "past" ? "No morning briefing was kept for this day; the headlines are those before the open."
          : "Waiting for the first pre-market snapshot (from 7 AM, every 15 minutes)." }),
    );
  }
  if (p.headlines.length) {
    parts.push(el("ul", { class: "headline-list" }, ...p.headlines.slice(0, 3).map((h) => {
      const [text] = headlineSource(h);
      return el("li", {},
        el("span", { class: `score ${h.score > 0 ? "pos" : "neg"}`, text: signed(h.score) }),
        h.link ? el("a", { href: h.link, target: "_blank", rel: "noopener", text, title: text }) : el("span", { class: "title", text, title: text }));
    })));
  }
  box.replaceChildren(...parts);
}

function planLevels(p) {
  const L = p.levels, rungs = [];
  const add = (name, price, key, chart) => { if (price != null) rungs.push({ name, price, key, chart }); };
  if (L.expected && L.expected.high != null) {
    add("Expected move high", L.expected.high, "expected", "EM high");
    add("Expected move low", L.expected.low, "expected", "EM low");
  }
  if (L.prior) {
    const who = longDay(L.prior.day, { weekday: "short" });
    add(`${who} high`, L.prior.high, "", `${who} high`);
    add(`${who} low`, L.prior.low, "", `${who} low`);
    add(`${who} close`, L.prior.close, "", `${who} close`);
  }
  if (L.premarket) {
    add("Pre-market high", L.premarket.high, "dotted", "PM high");
    add("Pre-market low", L.premarket.low, "dotted", "PM low");
  }
  if (L.pivots) {
    add("Pivot", L.pivots.P, "solid");
    add("Pivot R1", L.pivots.R1, "solid");
    add("Pivot S1", L.pivots.S1, "solid");
  }
  if (p.gamma) {
    add("Gamma flip", p.gamma.flip, "");
    add("Put wall", p.gamma.put_wall, "put-wall");
    add("Call wall", p.gamma.call_wall, "call-wall");
  }
  return rungs;
}

function renderLadder(p) {
  const rungs = planLevels(p).map((r) => ({ ...r }));
  const spot = p.spot;
  const past = p.phase === "past";
  const nowPrice = p.phase === "next" ? null : spot;
  if (nowPrice != null) rungs.push({ name: past ? "SPY at the close" : "SPY now", price: nowPrice, now: true });
  rungs.sort((a, b) => b.price - a.price);
  const ref = nowPrice ?? (p.levels.prior ? p.levels.prior.close : null);
  const box = $("plan-levels");
  if (!rungs.length) {
    box.replaceChildren(el("div", { class: "empty" }, el("div", { class: "empty-title", text: "No levels yet" }),
      el("div", { text: "They come from the last trading day and the pre-market." })));
    $("plan-levels-note").textContent = "";
    return;
  }
  $("plan-levels-note").textContent = ref == null ? "" : nowPrice != null ? (past ? "distance from where it closed" : "distance from SPY") : "distance from the close";
  const e = p.levels.expected;
  const notes = [];
  if (e && e.move) notes.push(`Expected move ±$${e.move.toFixed(2)}${e.pct ? ` (${e.pct.toFixed(2)}%)` : ""}, from ${e.source}.`);
  if (p.gamma) {
    const at = p.gamma_at ? ` at ${p.gamma_at}` : "";
    notes.push(past
      ? `Dealers were ${p.gamma.net >= 0 ? "long" : "short"} gamma${at} (${p.gamma.net < 0 ? "−\u2060" : ""}$${Math.abs(p.gamma.net).toFixed(0)}M per 1% move): their hedging ${p.gamma.net >= 0 ? "leaned against moves" : "added to moves"}.`
      : `Dealers are ${p.gamma.net >= 0 ? "long" : "short"} gamma (${p.gamma.net < 0 ? "−\u2060" : ""}$${Math.abs(p.gamma.net).toFixed(0)}M per 1% move): their hedging ${p.gamma.net >= 0 ? "leans against moves" : "adds to moves"}.`);
  }
  if (p.levels.prior && p.levels.prior.partial) notes.push(`${longDay(p.levels.prior.day, { weekday: "long" })}'s range is as far as the bot recorded it.`);
  fill(box, [
    ...rungs.map((r) => el("div", { class: `rung${r.now ? " now" : ""}` },
      el("i", { class: `level-key ${r.now ? "none" : r.key}` }),
      el("span", { class: "name", text: r.name, title: r.name }),
      el("span", { class: "level", text: r.price.toFixed(2) }),
      el("span", { class: "dist", text: r.now || ref == null ? "" : signed(r.price - ref) }))),
    notes.length ? el("div", { class: "ladder-note", text: notes.join(" ") }) : null,
  ]);
}

function renderPlanEvents(p) {
  const now = Date.now();
  const events = p.events.map((e) => el("div", { class: `plan-event${Date.parse(e.time) < now ? " past" : ""}` },
    el("span", { class: "when", text: time(e.time) }),
    el("span", { class: "what", text: e.name }),
    el("span", { class: `impact ${e.impact === "high" ? "high" : ""}`, text: e.impact === "high" ? "High" : "Medium" }),
    e.explain ? el("span", { class: "why", text: e.explain.charAt(0).toUpperCase() + e.explain.slice(1) }) : null,
    e.forecast || e.previous ? el("span", { class: "numbers", text: [e.forecast && `Forecast ${e.forecast}`, e.previous && `previous ${e.previous}`].filter(Boolean).join(" · ") }) : null,
    e.pause_from ? el("span", { class: "pause-chip" }, icon("pause"), `The bot pauses ${time(e.pause_from)}–${time(e.pause_to)} and closes positions`)
      : e.before_open && e.impact === "high" ? el("span", { class: "pause-chip" }, icon("clock"), "Before the open: expect a jumpy start") : null,
  ));
  const notes = p.calendar.map((n) => el("div", { class: "day-note" },
    icon("calendar"), el("b", { text: n.name }), el("span", { text: n.note })));
  const box = $("plan-events");
  const list = events.length ? events : [el("div", { class: "muted", text: "No medium- or high-impact releases." })];
  box.className = `plan-calendar${notes.length ? "" : " single"}`;
  fill(box, [el("div", {}, ...list), notes.length ? el("div", { class: "day-notes" }, ...notes) : null]);
  const high = p.events.filter((e) => e.impact === "high").length;
  $("plan-events-note").textContent = p.events.length
    ? `${plural(p.events.length, "release")}${high ? `, ${high} high-impact` : ""}` : "";
}

const PLAN_LIST_UP_TO = 5;
const STRATEGY_ROWS = 12;  // Today's strategies table shows the best dozen until asked for all

const DAY_TYPES = [
  ["quiet", "Quiet", "day-quiet"],
  ["choppy", "Choppy", "day-choppy"],
  ["trend", "Trend", "trend-day"],
];

function renderPlanForecast(p) {
  const card = $("plan-forecast-card");
  const f = p.forecast;
  card.classList.toggle("hidden", !f);
  if (!f) return;
  const today = f.today;
  const share = (x) => `${Math.round(x * 100)}%`;
  const parts = [];
  if (today) {
    const likeliest = DAY_TYPES.reduce((a, b) => (today.chances[b[0]] > today.chances[a[0]] ? b : a));
    $("plan-forecast-note").textContent = `Made at ${time(today.made_at)} from what was known by then`;
    parts.push(el("div", { class: "odds" }, ...DAY_TYPES.map(([key, label, term]) =>
      el("div", { class: `odds-row${key === likeliest[0] ? " likeliest" : ""}` },
        el("span", { class: "odds-label", "data-term": term, text: label }),
        el("span", { class: "odds-bar" }, el("i", { style: `width:${Math.round(today.chances[key] * 100)}%` })),
        el("b", { class: "odds-value", text: share(today.chances[key]) })))));
    const size = today.range_dollars != null
      ? `About ${dollars(today.range_dollars)} from high to low (${today.size.toFixed(2)} times the usual ${dollars(today.usual_range)})`
      : `${today.size.toFixed(2)} times the usual range`;
    parts.push(el("div", { class: "plan-how", text: `${size}. Closing above the open: ${share(today.up)}, about a coin flip as always before the open.` }));
    const came = today.came;
    if (came) {
      const kind = (DAY_TYPES.find(([key]) => key === came.type) || [came.type, came.type])[1].toLowerCase();
      parts.push(el("div", { class: "plan-came", text: `What came: a ${kind} day, ${came.size.toFixed(2)} times the usual range, closing ${came.up ? "above" : "below"} the open.` }));
    }
    const honest = today.honest && today.honest[likeliest[0]];
    if (honest) {
      const bin = Object.entries(honest).find(([range]) => {
        const [lo, hi] = range.replace("%", "").split("-").map(Number);
        return today.chances[likeliest[0]] * 100 >= lo && today.chances[likeliest[0]] * 100 < (hi === 100 ? 101 : hi);
      });
      if (bin) parts.push(el("div", { class: "muted small", text: `Of past days given ${bin[0]} for a ${likeliest[1].toLowerCase()} day, ${share(bin[1][1])} were (${plural(bin[1][0], "day")}, each forecast from the days before only).` }));
    }
  } else {
    $("plan-forecast-note").textContent = "";
    parts.push(el("div", { class: "muted small", text: p.phase === "past" ? "No forecast was made for this day (they began on November 9, 2026)." : "No forecast for this day yet: it's made about 9:12 AM on a trading morning." }));
  }
  const r = f.record;
  if (r && r.days) {
    parts.push(el("div", { class: "muted small", text: `So far: the likeliest type came true on ${r.likeliest_right} of ${plural(r.days, "day")}; the size was nearer the forecast than a usual day's on ${r.size_closer}.` }));
  }
  const big = f.big;
  if (big) {
    const past = p.phase === "past";
    const words = past
      ? { big: "BIG: the rest of the day looked bigger than usual", quiet: "QUIET: the rest of the day looked smaller than usual", usual: "USUAL: neither big nor quiet stood out" }
      : { big: "BIG: the rest of today is likely bigger than usual", quiet: "QUIET: the rest of today is likely smaller than usual", usual: "USUAL: neither big nor quiet stands out" };
    const flagged = big.today && big.today.flag;
    const unflagged = big.today && big.today.missing ? `Not made ${past ? "that day" : "today"}: ${big.today.missing}`
      : past ? "No flag was made for this day" : "Made about 9:47 AM on a trading morning";
    parts.push(el("div", { class: "big-flag" },
      el("span", { class: "odds-label", "data-term": "big-day-flag", text: "The 9:45 big-day flag" }),
      el("b", { class: `big-flag-value${flagged ? ` is-${flagged}` : ""}`, text: flagged ? words[flagged] : unflagged })));
    if (flagged) parts.push(el("div", { class: "muted small", text: `Chance of a big rest of the day ${share(big.today.chance)}, made at ${time(big.today.made_at)}.` }));
    if (big.came) {
      const size = big.came.rest_size == null ? "" : `: ${big.came.rest_size.toFixed(2)} times the usual after 9:45`;
      parts.push(el("div", { class: "plan-came", text: `What came: the rest of the day ${big.came.big ? "was" : "wasn't"} big${size}.` }));
    }
    const rec = big.record;
    parts.push(el("div", { class: "muted small", text: `On ${plural(rec.days, "past day")} since ${longDay(rec.since, { month: "long", day: "numeric", year: "numeric" })}, each from the days before only: ${share(rec.big_when_flagged_big)} of days flagged big were big, ${share(rec.big_when_flagged_quiet)} of days flagged quiet were, against ${share(rec.big_usually)} of all days.` }));
    const live = Object.entries(big.live || {}).filter(([, v]) => v[0]);
    if (live.length) parts.push(el("div", { class: "muted small", text: `Live so far: ${live.map(([k, v]) => `flagged ${k}, ${v[1]} of ${plural(v[0], "day")} big`).join("; ")}.` }));
  }
  parts.push(el("div", { class: "muted small", text: "Information only: no strategy trades on it." }));
  fill($("plan-forecast"), parts);
}

function renderPlanEventOdds(p) {
  const card = $("plan-event-odds-card");
  const e = p.events_odds;
  card.classList.toggle("hidden", !e);
  if (!e) return;
  const share = (x) => `${Math.round(x * 100)}%`;
  const signed = (x) => `${x >= 0 ? "+" : "\u2212"}${Math.abs(x).toFixed(2)}%`;
  const parts = [];
  if (e.scheduled.length) {
    parts.push(el("div", { class: "plan-how", text: `Scheduled ${p.phase === "past" ? "that day" : "today"}, and what the hour after a card for each has been like:` }));
    parts.push(el("ul", { class: "plan-list" }, ...e.scheduled.map((s) => {
      const h = s.history;
      const said = h
        ? `${plural(h.events, "past one")}: the first move kept going over the next hour ${share(h.kept_going_60)} of the time; SPY typically moved ${h.typical_size_60.toFixed(2)}% either way.`
        : "no past ones yet.";
      return el("li", {}, el("b", { text: `${s.at} ${s.name}` }), ` \u2014 ${said}`);
    })));
  }
  if (e.cards.length) {
    parts.push(el("div", { class: "plan-how", text: `${p.phase === "past" ? "That day's" : "Today's"} cards (${e.cards.length}):` }));
    parts.push(el("ul", { class: "plan-list" }, ...e.cards.slice().reverse().map((c) => {
      const came = c.came && c.came.pct_60 != null
        ? ` The hour after: SPY ${signed(c.came.pct_60 * c.event.side)}${c.came.lean_right == null ? "" : c.came.lean_right ? " (the lean came true)" : " (the lean didn't)"}.`
        : "";
      return el("li", {}, el("b", { text: c.event.card }), ` ${c.told}${came}`);
    })));
  } else {
    parts.push(el("div", { class: "muted small", text: p.phase === "past" ? "No cards that day." : "No cards today yet: one comes 5 minutes after a release in the session (9:32 for those before the open), and after each sharp move with its news." }));
  }
  const how = e.how || {};
  const rel = how.release, jolt = how.jolt;
  if (rel && jolt) {
    parts.push(el("div", { class: "muted small", text: `How much to trust a card: on ${rel.cards.toLocaleString()} past releases and ${jolt.cards.toLocaleString()} news jolts since 2021 (each from the events before it only), the matches' lean over the hour came true ${share(rel.right)} and ${share(jolt.right)} of the time \u2014 a coin flip. The cards say how far moves like this tend to run, not which way.` }));
  }
  if (e.record && e.record.cards) {
    parts.push(el("div", { class: "muted small", text: `Live so far: ${plural(e.record.cards, "card")}, the lean came true on ${share(e.record.lean_right)}.` }));
  }
  parts.push(el("div", { class: "muted small", text: "Information only: no strategy trades on it." }));
  $("plan-event-odds-note").textContent = e.cards.length ? `Last at ${e.cards[e.cards.length - 1].event.card}` : "";
  fill($("plan-event-odds"), parts);
}

function renderPlanStrategies(p) {
  const st = p.strategies;
  const many = st.rows.length > PLAN_LIST_UP_TO;
  // With many, the ones doing best in recent backtests, after a count of each style
  const listed = many ? [...st.rows].sort((a, b) => b.pnl - a.pnl).slice(0, 3) : st.rows;
  const rows = listed.map((r) => {
    const name = el("button", { class: "link-button", text: r.name, title: `Open ${r.name}` });
    name.addEventListener("click", () => show("strategy", r.name));
    const record = r.days
      ? `Last ${plural(r.days, "day")} in backtests: ${plural(r.trades, "trade")}${r.win_rate != null ? `, ${Math.round(r.win_rate * 100)}% won` : ""}, `
      : "No backtest results yet";
    if (many) {
      const brief = r.days ? `${plural(r.trades, "trade")}${r.win_rate != null ? ` · ${Math.round(r.win_rate * 100)}% won` : ""}` : "no results yet";
      return el("div", { class: "plan-strategy compact" },
        el("div", { class: "top" }, name, styleBadge(r.style),
          r.days ? el("span", { class: `amount ${tone(r.pnl)}`, text: money(r.pnl) }) : null),
        el("div", { class: "record", text: brief }));
    }
    return el("div", { class: "plan-strategy" },
      el("div", { class: "top" }, name, styleBadge(r.style)),
      r.summary ? el("div", { class: "desc", text: r.summary }) : null,
      el("div", { class: "record" }, record, r.days ? el("span", { class: `nowrap ${tone(r.pnl)}`, text: money(r.pnl) }) : null));
  });
  const risk = p.risk;
  let head = null;
  if (many) {
    const styles = ["scalp", "day", "spread"].map((k) => [k, st.rows.filter((r) => r.style === k).length]).filter(([, n]) => n);
    const more = el("button", { class: "link-button muted-link", text: `See all ${st.rows.length} on the Strategies page` });
    more.addEventListener("click", () => show("strategies"));
    head = el("div", { class: "plan-many" },
      el("div", { class: "plan-many-count" }, el("b", { text: st.everything ? `Every strategy · ${st.rows.length}` : `${st.rows.length} strategies` }),
        el("span", { class: "muted small", text: styles.map(([k, n]) => `${n} ${STYLE_NAMES[k].toLowerCase()}${n === 1 ? "" : "s"}`).join(" · ") })),
      el("div", { class: "section-label tight", text: `Best in backtests, last ${plural(Math.max(0, ...listed.map((r) => r.days || 0)), "day")}` }));
    rows.push(more);
  }
  fill($("plan-strategies"), [  // fill skips the empty slots (replaceChildren would print "null")
    head,
    ...rows,
    st.everything ? null : el("div", { class: "plan-how", text: st.how }),  // "every strategy" says it already
    el("ul", { class: "limits" },
      el("li", {}, el("b", { text: `−\u2060$${risk.max_daily_loss.toFixed(0)}` }), "a day, then it stops"),
      el("li", {}, el("b", { text: `${risk.max_open_contracts} contracts` }), "open at most"),
      el("li", {}, el("b", { text: risk.last_entry }), "last new trade"),
      el("li", {}, el("b", { text: risk.flat_by }), "flat by"),
    ),
  ]);
}

function renderStrip(p) {
  const item = (cls, ...children) => el("span", { class: `strip-item ${cls}` }, ...children);
  const items = [];  // how ready it is shows beside the title
  const names = p.strategies.rows.map((r) => r.name);
  const trading = p.phase === "past" ? "Traded " : "Trading ";
  if (p.strategies.everything) items.push(item("", trading, el("b", { text: `every strategy (${names.length})` })));
  else if (names.length) items.push(item("", trading, el("b", { text: names.length > 2 ? `${names.slice(0, 2).join(", ")} +${names.length - 2}` : names.join(", ") })));
  const e = p.levels.expected;
  if (e && e.high != null) items.push(item("", "Expected ", el("b", { text: `${e.low.toFixed(2)}–${e.high.toFixed(2)}` }), ` ±$${e.move.toFixed(2)}`));
  if (p.gamma) items.push(item("", "Dealers ", el("b", { text: p.gamma.net >= 0 ? "long gamma" : "short gamma" }), p.gamma.flip ? ` · flip ${p.gamma.flip.toFixed(2)}` : ""));
  const next = p.events.find((x) => Date.parse(x.time) > Date.now());
  if (next) items.push(item("", "Next ", el("b", { text: `${time(next.time)} ${next.name}` }), next.pause_from ? " · bot pauses" : ""));
  if (p.briefing && p.briefing.label) items.push(item("", "Overnight ", el("b", { text: p.briefing.label })));
  fill($("plan-strip"), items);
}

// The plan's levels on today's chart: price lines, each labeled, in the studies' styles.
let levelLines = [];
function drawLevels() {
  if (!candleSeries) return;
  for (const line of levelLines) candleSeries.removePriceLine(line);
  levelLines = [];
  const p = state.plan;
  const shown = dayInput.value || todayNY();  // (a past day's plan is that day's)
  const show = state.showLevels && p && p.phase !== "next" && p.day === shown && state.shown && state.shown.candles.length;
  $("levels-key").classList.toggle("hidden", !show);
  if (!show) return;
  const styles = {
    "": { color: css("--study-slow"), lineStyle: 2 },
    dotted: { color: css("--study-slow"), lineStyle: 1 },
    expected: { color: css("--study-fast"), lineStyle: 2 },
  };
  for (const r of planLevels(p)) {
    if (!r.chart) continue;
    levelLines.push(candleSeries.createPriceLine({
      price: r.price, lineWidth: 1, title: r.chart, ...styles[r.key],
      // the name shows beside a quiet price label, so the live price stays the loud one
      axisLabelVisible: true, axisLabelColor: css("--border-strong"), axisLabelTextColor: css("--text-primary"),
    }));
  }
}

// --- Machine learning ---

const ML_PHASES = { collecting: "Collecting data", testing: "Trained · shadow mode", on: "On · vetting entries" };
const shortDay = (iso) => longDay(iso, { weekday: "long", month: "short", day: "numeric" });

async function refreshLearning() {
  const d = await api("/api/ml");
  state.learning = d;
  renderLearning(d);
}

// The search for an edge: a model of every entry on the years of candles, walked forward.
function drawEdge(e) {
  const card = $("edge-card");
  card.classList.toggle("hidden", !e || !e.days);
  if (!e || !e.days) return;
  const dated = { month: "short", day: "numeric", year: "numeric" };
  $("edge-sub").textContent = e.test_days
    ? `${e.entries.toLocaleString("en-US")} entries on ${plural(e.days, "day")} of minute candles; the ${plural(e.test_days, "day")} since ${longDay(e.first_test, dated)} were each forecast by a model that had only seen the days before`
    : `${e.entries.toLocaleString("en-US")} entries on ${plural(e.days, "day")} of minute candles so far`;
  $("edge-summary").textContent = e.verdict;
  if (state.edgeOpen === undefined) state.edgeOpen = loadSetting("edgeOpen", false);
  const open = state.edgeOpen && e.test_days > 0;
  const toggle = $("edge-toggle");
  toggle.classList.toggle("hidden", !e.test_days);
  toggle.textContent = open ? "Hide the numbers" : "Show the numbers";
  toggle.setAttribute("aria-expanded", String(open));
  $("edge-table").classList.toggle("hidden", !open);
  $("edge-note").classList.toggle("hidden", !open);
  if (!e.test_days) return;
  const rows = e.rules.map((r) => {
    const judged = r.verdict !== "too early";
    const [label, cls] = GRADES[r.verdict];
    const years = Object.entries(r.years);
    const byYear = years.length > 1 ? ` By year: ${years.map(([y, v]) => `${y} ${money(v)}`).join(", ")}.` : "";
    const range = judged
      ? `Somewhere between ${money(r.low)} and ${money(r.high)} a day, allowing for everything tried.${byYear}`
      : `${plural(r.trades, "trade")} on ${plural(r.traded_days, "day")}: too few to grade.`;
    const luck = r.edge == null ? "" : r.informed
      ? `More than luck: even the cautious end of its range, ${money(r.edge_low)} a day, is ahead.`
      : `Could be luck: on the ${plural(r.traded_days, "day")} it traded, the cautious end of its range is ${money(r.edge_low)} a day.`;
    return el("tr", {},
      el("td", {}, el("span", { class: "strong", text: r.label }), el("span", { class: "flag", text: r.note })),
      el("td", { class: "num", text: r.passed == null ? "–" : `${(r.passed * 100).toFixed(r.passed < 0.01 ? 2 : 1)}%` }),
      el("td", { class: "num", text: r.trades.toLocaleString("en-US") }),
      el("td", { class: `num ${r.trades ? tone(r.per_trade) : "muted"}`, text: r.trades ? money(r.per_trade) : "–" }),
      el("td", { class: `num strong ${judged ? tone(r.per_day) : "muted"}`, text: r.trades ? money(r.per_day) : "–", title: range }),
      el("td", {}, el("span", { class: `badge ${cls}`, text: label, title: range })),
      el("td", { class: `num ${r.informed ? `strong ${tone(r.edge)}` : "muted"}`, text: r.edge == null ? "–" : money(r.edge), title: luck }),
    );
  });
  const all = e.everything;
  rows.push(el("tr", {},
    el("td", {}, el("span", { class: "strong", text: "Every entry" }), el("span", { class: "flag", text: "no model: what the strategies do by themselves" })),
    el("td", { class: "num muted", text: "100%" }),
    el("td", { class: "num muted", text: all.trades.toLocaleString("en-US") }),
    el("td", { class: "num muted", text: all.trades ? money(all.per_day * e.test_days / all.trades) : "–" }),
    el("td", { class: `num ${tone(all.per_day)}`, text: money(all.per_day) }),
    el("td", {}), el("td", {}),
  ));
  fill($("edge-rows"), rows);
  const t = e.trainings, m = e.model;
  const kept = !m ? "" : m.rounds
    ? ` The latest model learned from ${m.entries.toLocaleString("en-US")} entries through ${longDay(m.trained_through, dated)}${m.leans_on.length ? `, and leans most on ${m.leans_on.slice(0, 3).map(([, , phrase]) => phrase).join("; ")}` : ""}.`
    : ` The latest model (${m.entries.toLocaleString("en-US")} entries through ${longDay(m.trained_through, dated)}) kept to the plain average: nothing it learned held up.`;
  const f = e.forward;
  const forward = f.days
    ? ` Since the recipe was last changed (${longDay(f.since, dated)}), ${plural(f.days, "day")} it couldn't have been tuned to: ${f.rules.map((r) => `${r.label.toLowerCase()}, ${r.trades ? `${money(r.per_day)} a day` : "no trades"}`).join("; ")}.`
    : ` Days after ${longDay(f.since, dated)}, when its recipe was last changed, will be the cleanest test: it couldn't have been tuned to them.`;
  $("edge-note").textContent = `Every ${e.refit_days} trading days the model learns again from all the days before, from ${e.facts} facts known when an entry is made: the time, the trend, the distance from VWAP, the gap, what options priced for the day, how entries have been going lately, which strategy it is. ${t.count} models so far, ${t.held_up} of which forecast days held out from them better than the plain average, by more than luck; the others traded nothing.${kept}${forward} Estimated from SPY's candles after $${e.cost.toFixed(2)} a trade of costs; it changes no trade.`;
}

$("edge-toggle").addEventListener("click", () => {
  state.edgeOpen = !state.edgeOpen;
  saveSetting("edgeOpen", state.edgeOpen);
  drawEdge(state.learning && state.learning.edge);
});

function renderLearning(d) {
  drawEdge(d.edge);
  const s = d.status, days = s.days.length, trained = d.model, wf = s.walk_forward;
  const phase = !trained ? "collecting" : d.mode === "on" ? "on" : "testing";
  document.querySelectorAll("#ml-mode button").forEach((b) => {
    b.classList.toggle("active", b.dataset.mode === d.mode);
    b.disabled = b.dataset.mode === "on" && !trained;
  });
  $("ml-phase").textContent = ML_PHASES[phase];
  const when = d.schedule;
  if (phase === "collecting") {
    $("ml-headline").textContent = `${days} of ${s.min_days} days recorded`;
    $("ml-sub").textContent = when.first_model
      ? `The first model trains after the close on ${shortDay(when.first_model)}, if the Mac records each trading day until then. Until it has 5 days, a model would memorize noise.`
      : "It trains after the next close.";
  } else {
    $("ml-headline").textContent = s.model
      ? `Trained on ${s.model.trades.toLocaleString("en-US")} trades through ${shortDay(s.model.trained_through)}`
      : "A model is saved";  // its summary comes with the next nightly update
    $("ml-sub").textContent = phase === "on"
      ? "It skips the entries it expects to lose. Switch back to shadow mode any time; it applies from the bot's next start."
      : "It gives its opinion on every live entry but blocks none. Turn it on only once the walk-forward test shows it picks better than chance.";
  }
  const meter = (id, value, goal, text) => {
    $(id).textContent = text;
    $(`${id}-bar`).style.width = `${Math.min(100, (value / goal) * 100)}%`;
  };
  meter("ml-days", days, s.min_days, `${days} / ${s.min_days}`);
  meter("ml-trades", s.trades, s.min_trades, `${s.trades.toLocaleString("en-US")} / ${s.min_trades}`);

  const collected = days >= s.min_days && s.trades >= s.min_trades;
  const steps = [
    ["Collect", `Every night, each strategy's trades are saved with ${s.features} facts about each entry.`, collected, null],
    ["Train", "A cautious model learns which facts go with losing trades, from every strategy at once.", trained, when.first_model],
    ["Prove it", `Each new day is judged by a model trained only on the days before it. Its picks must beat as many picked at random, over ${s.trust_days} test days.`, Boolean(wf && wf.trusted && wf.helps), when.first_test],
    ["Use it", "You turn it on here once it has earned it; it then skips entries it expects to lose.", d.mode === "on", null],
  ];
  const current = steps.findIndex(([, , done]) => !done);
  fill($("ml-steps"), steps.map(([title, text, done, date], i) => el("li", { class: done ? "done" : i === current ? "current" : "" },
    el("span", { class: "step-mark" }, done ? icon("check") : String(i + 1)),
    el("div", {}, el("b", { text: title }),
      date && !done ? el("span", { class: "step-date", text: ` · after ${shortDay(date)}` }) : null,
      el("div", { class: "muted small", text })))));

  renderWalkForward(d, wf);
  renderLive(d);
  const rules = s.model ? s.model.rules : [];
  $("ml-model-note").textContent = s.model ? `strongest first` : "";
  $("ml-rules").classList.toggle("fill-center", !rules.length);
  fill($("ml-rules"), rules.length ? rules.map((r) => {
    const lose = r.includes("likely to lose");
    return el("li", {}, el("span", { class: `rule-mark ${lose ? "neg" : "pos"}`, text: lose ? "−" : "+" }), el("span", { text: r }));
  }) : [s.model && s.model.kept === false
    ? el("li", { class: "empty" },
      el("div", { class: "empty-title", text: "Nothing has held up yet" }),
      el("div", { text: `Before it gets a say, it's checked on its latest ${s.model.check.held_out_days} training days, held out from it: its chances have to forecast those days' wins better than the plain win rate (${Math.round(s.model.base_rate * 100)}%), by more than luck. They didn't, so it takes every trade.` }))
    : el("li", { class: "empty" },
      el("div", { class: "empty-title", text: "Nothing learned yet" }),
      el("div", { text: "It trains once there are enough recorded days. Then this lists the patterns it found, such as the setups that tend to lose." }))]);
  $("ml-features-note").textContent = `${d.features.length} facts about every entry`;
  fill($("ml-features"), d.features.map((f) => el("li", { text: f.phrase.charAt(0).toUpperCase() + f.phrase.slice(1), title: f.name })));
  renderShadow(d);
}

function renderWalkForward(d, wf) {
  const box = $("ml-wf");
  if (!wf || !wf.test_days.length) {
    $("ml-wf-note").textContent = "";
    const first = d.schedule.first_test;
    box.replaceChildren(el("div", { class: "empty" },
      el("div", { class: "empty-title", text: "Not tested yet" }),
      el("div", { text: first
        ? `The first test comes after the close on ${shortDay(first)}: a model trained only on the days before judges that day's trades, as if it had been live.`
        : "It runs after the next close." })));
    return;
  }
  $("ml-wf-note").textContent = `${plural(wf.test_days.length, "test day")}, each judged by a model trained only on earlier days`;
  const each = (t) => (t.trades ? ` · ${money(t.pnl / t.trades)} a trade` : "");
  const side = (label, t, cls = "", note = null) => el("div", { class: `ml-side ${cls}` },
    el("div", { class: "stat-label", text: label }),
    el("div", { class: `ml-side-value ${tone(t.pnl)}`, text: money(t.pnl) }),
    el("div", { class: "stat-note", text: note ?? `${plural(t.trades, "trade")}${each(t)}` }));
  // While the average trade loses, skipping any trades loses less. So the model's picks are
  // set against as many of the same days' trades picked at random.
  const proven = wf.trusted && wf.helps;
  const rows = wf.by_strategy.filter((r) => r.before.trades || r.after.trades);
  const shown = [...rows.slice(0, 6), ...(rows.length > 12 ? rows.slice(-6) : rows.slice(6))];
  box.replaceChildren(
    el("div", { class: "ml-compare" },
      side("Every trade", wf.before),
      side("The trades it would take", wf.taken, "with"),
      side("As many picked at random", { pnl: wf.chance, trades: wf.taken.trades }, "", `${plural(wf.taken.trades, "trade")} · what luck makes, on average`)),
    el("div", { class: "ml-edge" },
      el("span", { text: "Its picks against chance" }),
      el("b", { class: tone(wf.edge), text: money(wf.edge) }),
      el("span", { class: "muted", text: `better on ${wf.better_days} of ${plural(wf.test_days.length, "day")}, worse on ${wf.worse_days}` })),
    el("div", { class: `note ${proven ? "" : "neutral"}` }, icon(proven ? "check" : wf.trusted ? "alert" : "clock"), el("span", { text: wf.verdict })),
    el("div", { class: "muted small ml-rerun", text: `Re-run with the model on, where skipping a trade can let a later one in: ${plural(wf.after.trades, "trade")}, ${money(wf.after.pnl)}. By strategy:` }),
    el("table", { class: "table compact-table" },
      el("thead", {}, el("tr", {}, el("th", { text: "Strategy" }), el("th", { class: "num", text: "Without" }), el("th", { class: "num", text: "Re-run with it" }), el("th", { class: "num", text: "Change" }))),
      el("tbody", {}, ...shown.map((r) => el("tr", {},
        el("td", { class: "strong", text: r.name }),
        el("td", { class: "num" }, el("span", { class: tone(r.before.pnl), text: money(r.before.pnl) }), el("span", { class: "muted", text: ` · ${r.before.trades}` })),
        el("td", { class: "num" }, el("span", { class: tone(r.after.pnl), text: money(r.after.pnl) }), el("span", { class: "muted", text: ` · ${r.after.trades}` })),
        el("td", { class: `num strong ${tone(r.after.pnl - r.before.pnl)}`, text: money(r.after.pnl - r.before.pnl) }))))),
  );
}

// Its live opinions, judged each night against the trades that followed them (opinions.py):
// how often the trades it gave each chance really won, and its picks against chance.
function renderLive(d) {
  const box = $("ml-live"), live = d.live;
  const j = live && live.recipes && live.recipes[0];
  if (!j || !j.trades) {
    $("ml-live-sub").textContent = "";
    box.replaceChildren(el("div", { class: "empty" },
      el("div", { class: "empty-title", text: "Nothing to check yet" }),
      el("div", { text: "Each night its opinions on the day's live entries are set against how those trades went." })));
    return;
  }
  const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);
  $("ml-live-sub").textContent = `${j.recipe === live.recipe ? "" : "The last recipe · "}${shortDay(j.first)} to ${shortDay(j.last)} · ${plural(j.trades, "trade")}`;
  const later = j.recipe === live.recipe ? ""
    : ` Recipe ${live.recipe} began after ${shortDay(d.status.recipe_since)}: its own record starts with its first trading day, and is judged apart.`;
  box.replaceChildren(
    el("div", { class: `note ${j.helps ? "" : "neutral"}` }, icon(j.helps ? "check" : j.trusted ? "alert" : "clock"), el("span", { text: j.verdict })),
    el("table", { class: "table compact-table" },
      el("thead", {}, el("tr", {},
        el("th", { text: "The chance it gave" }), el("th", { class: "num", text: "Trades" }),
        el("th", { class: "num", text: "On average it said" }), el("th", { class: "num", text: "How many won" }),
        el("th", { class: "num", text: "Average result" }))),
      el("tbody", {}, ...j.bands.filter((b) => b.trades).map((b) => el("tr", {},
        el("td", { class: "strong", text: `${pct(b.from)} to ${pct(b.to)}` }),
        el("td", { class: "num", text: b.trades.toLocaleString("en-US") }),
        el("td", { class: "num", text: pct(b.said) }),
        el("td", { class: "num strong", text: pct(b.won) }),
        el("td", { class: `num ${tone(b.per_trade)}`, text: money(b.per_trade) }))))),
    el("div", { class: "muted small ml-rerun" },
      el("span", { "data-term": "recipe", text: `Recipe ${j.recipe}` }),
      el("span", { text: ` of ${live.tried} tried. Each one tried raises the bar its picks must clear, so trying versions until one looks good can't pass for a finding.${later}` })));
}

function renderShadow(d) {
  const sh = d.shadow;
  $("ml-shadow-title").textContent = d.mode === "on" ? "Its call on each trade" : "Its opinion on each trade (shadow mode)";
  $("ml-shadow-rows").replaceChildren();
  $("ml-shadow-summary").replaceChildren();
  $("ml-shadow-empty").classList.toggle("hidden", Boolean(sh && sh.trades.length));
  if (!sh || !sh.trades.length) {
    $("ml-shadow-note").textContent = "";
    $("ml-shadow-empty-note").textContent = !d.model
      ? "Once there's a model, it gives its opinion on every live entry here, next to how the trade went."
      : "Opinions appear here as the strategies enter trades.";
    return;
  }
  $("ml-shadow-note").textContent = `${d.shadow_today ? "Today" : shortDay(sh.day)} · ${plural(sh.opinions, "opinion")}`;
  const part = (label, t) => el("div", { class: "stat" },
    el("div", { class: "stat-label", text: label }),
    el("div", { class: `stat-value ${tone(t.pnl)}`, text: money(t.pnl) }),
    el("div", { class: "stat-note", text: `${plural(t.trades, "trade")} · ${t.trades ? Math.round((t.wins / t.trades) * 100) : 0}% won${t.trades ? ` · ${money(t.pnl / t.trades)} a trade` : ""}` }));
  fill($("ml-shadow-summary"), [part("The trades it would take", sh.would_take), part("The trades it would skip", sh.would_skip)]);
  fill($("ml-shadow-rows"), sh.trades.map((t) => el("tr", {},
    el("td", { text: time(t.time) }),
    el("td", { class: "strong", text: t.strategy }),
    el("td", { text: t.option }),
    el("td", {}, el("span", { class: `badge ${t.take ? "accent" : ""}`, text: t.take ? "Would take" : "Would skip" })),
    el("td", { class: "num", text: `${Math.round(t.win_chance * 100)}%` }),
    el("td", { class: `num ${tone(t.expected)}`, text: money(t.expected) }),
    el("td", { class: `num strong ${tone(t.pnl)}`, text: money(t.pnl) }))));
}

document.querySelectorAll("#ml-mode button").forEach((button) => {
  button.addEventListener("click", async () => {
    const mode = button.dataset.mode, d = state.learning;
    if (!d || d.mode === mode) return;
    if (mode === "on") {
      const wf = d.status.walk_forward;
      const proven = wf && wf.trusted && wf.helps;
      const ok = await ask({
        title: "Turn machine learning on?",
        body: proven
          ? `It will skip the entries it expects to lose, from the bot's next start. Its walk-forward test shows it picks better than chance.${wf.profitable ? "" : " The trades it takes still lose on average, so it will lose less, not make money."}`
          : "Its walk-forward test hasn't shown it picks better than chance, so it may skip good trades as easily as bad ones. It applies from the bot's next start; you can switch back any time.",
        ok: "Turn it on", danger: !proven,
      });
      if (!ok) return;
    }
    try {
      await post("/api/ml/mode", { mode });
      toast(mode === "on" ? "Machine learning is on from the bot's next start." : "Back to shadow mode from the bot's next start.");
    } catch (error) {
      toast(`Couldn't switch: ${error.message}`, "error");
    }
    refreshLearning();
  });
});

// --- the refresh loop ---

async function refresh() {
  try {
    const s = await refreshStatus(state.view === "data");
    if (state.view === "today") await refreshToday();
    else if (state.view === "strategies") await refreshStrategies();
    else if (state.view === "swing") await refreshSwing();
    else if (state.view === "kinds") await refreshKinds();
    else if (state.view === "calculator") await refreshCalc();
    else if (state.view === "scanner") await refreshScanner();
    else if (state.view === "news") await refreshNews();
    else if (state.view === "performance") await refreshPerformance();
    else if (state.view === "research") {
      if (!state.research.data) await refreshResearch();
      refreshRewardRisk().catch((error) => console.error("targets and trailing stops", error));
    }
    else if (state.view === "conditions" && !state.cond.data) await refreshConditions();
    else if (state.view === "learning") await refreshLearning();
    else if (state.view === "changes") await refreshChanges();
    else if (state.view === "glossary") await refreshGlossary();
    else if (state.view === "help") await refreshHelp();
    else if (state.view === "messages") await refreshMessages();
    else if (state.view === "report") await refreshReport();
    else if (state.view === "data") {
      refreshData(s);
      await refreshStorage();
      refreshTrack().catch((error) => console.error("the track record", error));
      refreshNightly().catch((error) => console.error("the evening run", error));
      refreshBackup().catch((error) => console.error("the backup recorder", error));
      refreshQuality().catch((error) => console.error("the data quality", error));
      refreshSafeCopy().catch((error) => console.error("the safe copy", error));
    }
    // the strategy page refreshes only when opened, so a backtest's results stay put
    if (replay.trade) refreshReplay().catch((error) => console.error("the replay", error));
    state.failures = 0;
    $("banner").classList.add("hidden");
    setTimeout(fillJumps, 700);  // (once the page's cards have filled in)
  } catch (error) {
    console.error(error);
    if (++state.failures >= 2) {
      $("banner").textContent = `Can't load the bot's data (${error.message}). Trying again every 15 seconds.`;
      $("banner").classList.remove("hidden");
    }
  }
  reportDragRegions();
}

// --- a "Jump to" list in each long page's header, made from its cards' titles ---

function jumpCards(select) {
  return [...select.closest(".view").querySelectorAll(".view-body .card")]
    .filter((card) => card.getClientRects().length && card.querySelector(":scope > .card-head h2, :scope > .card-head > div > h2"));
}

function fillJumps() {
  document.querySelectorAll(".view.active select[data-jump]").forEach((select) => {
    const names = jumpCards(select).map((card) => card.querySelector("h2").textContent.trim());
    const key = names.join("|");
    if (select.dataset.key === key) return;
    select.dataset.key = key;
    select.replaceChildren(el("option", { value: "", text: "Jump to…" }), ...names.map((name, i) => el("option", { value: String(i), text: name })));
  });
}

document.querySelectorAll("select[data-jump]").forEach((select) => select.addEventListener("change", () => {
  const card = jumpCards(select)[Number(select.value)];
  select.value = "";
  if (card) card.scrollIntoView({ block: "start", behavior: "smooth" });
}));

// --- keyboard ---

// ⌘1 to ⌘9, then ⌘0, in this order (a gap is a shortcut not in use)
const VIEWS = ["today", "performance", "strategies", "research", "conditions", "learning", "news", "data", "glossary", "changes"];

function showKeys(open = true) {
  $("keys").classList.toggle("hidden", !open);
  if (open) $("keys-done").focus();
}
$("keys-done").addEventListener("click", () => showKeys(false));
$("keys").addEventListener("click", (event) => { if (event.target === $("keys")) showKeys(false); });

document.addEventListener("keydown", (event) => {
  if (!$("modal").classList.contains("hidden")) return;
  if (!$("replay").classList.contains("hidden")) {
    if (event.key === "Escape") { event.preventDefault(); closeReplay(); }
    else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      stepReplay(event.key === "ArrowLeft" ? -1 : 1);
    }
    return;
  }
  if (!$("keys").classList.contains("hidden")) {
    if (event.key === "Escape" || event.key === "Enter") { event.preventDefault(); showKeys(false); }
    return;
  }
  if (event.key === "?" && !(event.target instanceof Element && event.target.matches("input, select, textarea"))) {
    event.preventDefault();
    showKeys();
    return;
  }
  const typing = event.target instanceof Element && event.target.matches("input, select, textarea");
  if (event.key === "Escape" && state.tour >= 0) { event.preventDefault(); tourStep(-1); return; }
  if (event.key === "Escape") { closeMenus(); closeCalcCalendar(); }
  if (event.metaKey && event.key.toLowerCase() === "k") {
    event.preventDefault();
    openPalette();
    return;
  }
  if (event.metaKey && event.key === "?") {  // (in the window, the Go menu's own shortcut)
    event.preventDefault();
    show("help");
    return;
  }
  if (event.metaKey && /^[0-9]$/.test(event.key) && VIEWS[(Number(event.key) + 9) % 10]) {
    event.preventDefault();
    const view = VIEWS[(Number(event.key) + 9) % 10];
    if (view === "today") openDay("today");
    else show(view);
  } else if (event.metaKey && event.key.toLowerCase() === "r") {
    event.preventDefault();
    refresh();
  } else if (event.metaKey && (event.key === "[" || event.key === "]")) {
    event.preventDefault();
    stepDay(event.key === "[" ? -1 : 1);
  } else if ((event.metaKey && event.key.toLowerCase() === "f") || (event.key === "/" && !typing)) {
    event.preventDefault();
    if (state.view !== "strategies") show("strategies");
    $("filter").focus();
    $("filter").select();
  } else if (event.key === "Escape" && event.target === $("filter")) {
    $("filter").value = "";
    state.filter = "";
    drawScoreboard();
    $("filter").blur();
  } else if (!typing && !event.metaKey && state.view === "today" && (event.key === "ArrowLeft" || event.key === "ArrowRight")) {
    stepDay(event.key === "ArrowLeft" ? -1 : 1);
  }
});

// --- the Mac window ---

// The window can't see the page, so tell it where the page's drag areas are (its
// headers), minus the controls in them; it drags the window from what's left.
let lastRegions = "";
function reportDragRegions() {
  const bridge = window.pywebview && window.pywebview.api;
  if (!bridge || !bridge.drag_regions) return;
  const shown = (node) => node.getClientRects().length > 0;
  const box = (node) => {
    const r = node.getBoundingClientRect();
    return [Math.floor(r.left), Math.floor(r.top), Math.ceil(r.width), Math.ceil(r.height)];
  };
  const covered = document.querySelector(".modal:not(.hidden), .palette-wrap:not(.hidden)");
  const areas = covered ? [] : [...document.querySelectorAll("[data-drag]")].filter(shown);
  const holes = areas.flatMap((a) => [...a.querySelectorAll("button, input, select, a, label")]).filter(shown);
  const regions = [areas.map(box), holes.map(box)];
  const key = JSON.stringify(regions);
  if (key === lastRegions) return;
  lastRegions = key;
  bridge.drag_regions(...regions);
}

window.addEventListener("pywebviewready", async () => {
  try {
    const chrome = await window.pywebview.api.chrome();
    document.documentElement.classList.toggle("vibrant", Boolean(chrome.vibrant));
  } catch { /* a plain window */ }
  reportDragRegions();
});
window.addEventListener("resize", () => requestAnimationFrame(() => { reportDragRegions(); measureHead(); }));

// --- theme changes: recolor the charts ---

window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  for (const c of charts) c.applyOptions(chartTheme());
  if (state.bars) renderChart(state.bars, false);
  drawStudies();
  drawResearch();
  if (perfSeries) paintBaseline(perfSeries);
  drawPerformance(state.perf);
  paintDaily();
  paintEquity();
  if (state.view === "today" && state.bars) refreshToday();
  if (replay.trade) drawReplay();
  if (state.calc.data) drawCalc();
});

// --- start ---

$("view-today").querySelector(".view-body").classList.add("loading");
buildStudiesMenu();
tick();
setInterval(tick, 1000);
const start = decodeURIComponent(location.hash.slice(1));
if (start.startsWith("strategy/")) show("strategy", start.slice(9));
else if (start === "builder") openBuilder();
else if (start === "yesterday") openDay("yesterday");
else if (start && !["strategy", "report"].includes(start) && document.getElementById(`view-${start}`)) show(start);
else show("today");
setInterval(() => {
  const viewingPast = state.view === "today" && dayInput.value !== todayNY();
  if (viewingPast || state.view === "strategy") refreshStatus().catch(() => {});
  else refresh();
}, REFRESH_MS);
