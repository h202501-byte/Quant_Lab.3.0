"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  search: '<circle cx="10.5" cy="10.5" r="7.5"/><path d="m16 16 5 5"/>',
  star: '<path d="m12 2 3.1 6.3 7 1-5 5 1.1 7-6.2-3.4-6.2 3.4 1.1-7-5-5 7-1Z"/>',
  plus: '<path d="M12 4v16M4 12h16"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M19 5l-1.5 1.5M5 19l1.5-1.5M19 19l-1.5-1.5"/>',
  moon: '<path d="M21 13A9 9 0 1 1 11 3a8 8 0 0 0 10 10Z"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-1.5 6M20 4v7h-7"/>',
  fit: '<path d="M2 11a10 10 0 1 1 3 8M2 4v7h7"/>',
  expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
  close: '<path d="m5 5 14 14M19 5 5 19"/>',
};
const icon = (name) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
  paths[name] +
  "</svg>";
document
  .querySelectorAll("[data-icon]")
  .forEach((el) => (el.innerHTML = icon(el.dataset.icon)));
const names = {
  AAPL: "apple",
  NVDA: "nvidia",
  MSFT: "microsoft",
  TSLA: "tesla",
  GOOGL: "google",
  GOOG: "google",
  META: "meta",
  AMZN: "amazon",
  AVGO: "broadcom",
  AMD: "amd",
  NFLX: "netflix",
};
const colors = {
  NVDA: "#72ae12",
  TSLA: "#d7293d",
  AMZN: "#ed901a",
  META: "#176cf7",
  GOOGL: "#4285f4",
  GOOG: "#4285f4",
  AVGO: "#d7253b",
  AMD: "#171717",
  NFLX: "#d81022",
  MSFT: "#fff",
};
function logo(s) {
  return (
    '<div class="logo ' +
    s +
    '" style="--brand:' +
    (colors[s] || "#465675") +
    '">' +
    (names[s]
      ? '<img alt="" src="icons/' + names[s] + '.svg">'
      : s.slice(0, 2)) +
    "</div>"
  );
}
const cash = (n) =>
  n.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
const pct = (n) => (n > 0 ? "+" : "") + n.toFixed(2) + "%";
const tone = (n) => (n > 0 ? "up" : n < 0 ? "down" : "");
const compact = (n) =>
  Intl.NumberFormat("en-US", {
    notation: "compact",
    maximumFractionDigits: 2,
  }).format(n);
const first = ["AAPL", "NVDA", "MSFT", "TSLA", "AMZN", "GOOGL", "META"];
const search = $("search"),
  results = $("results");
let symbols = {},
  selected = "",
  favorites = first,
  picks = [],
  focusIndex = 0,
  original = [],
  series = [],
  quotes = null,
  hist = null,
  months = 6,
  frame = 1,
  version = 0,
  chart,
  candles,
  volume,
  lines = {},
  visible = { 20: true, 60: true },
  watched = {},
  hover = null;
const aliases = {
  GOOG: "google 구글",
  GOOGL: "google 구글",
  MSFT: "마소",
  NVDA: "엔비디아 nvidia",
  META: "페이스북 facebook",
  SPCX: "spacex",
  AMD: "에이엠디",
  ARM: "암홀딩스",
};
const store = (k, v) => localStorage.setItem("ql-" + k, JSON.stringify(v));
function read(k, d) {
  try {
    return JSON.parse(localStorage.getItem("ql-" + k)) ?? d;
  } catch {
    return d;
  }
}
function theme(light) {
  document.body.classList.toggle("light", light);
  $("theme").innerHTML = icon(light ? "moon" : "sun");
  store("light", light);
  if (chart) {
    chart.applyOptions(palette());
    paint(false);
  }
}
const css = (key) =>
  getComputedStyle(document.body)
    .getPropertyValue("--" + key)
    .trim();
function palette() {
  return {
    layout: {
      background: { type: "solid", color: css("surface") },
      textColor: css("axis"),
      fontFamily: "Arial, sans-serif",
      fontSize: 11,
    },
    grid: { vertLines: { visible: false }, horzLines: { color: css("grid") } },
  };
}
function initChart() {
  const L = window.LightweightCharts;
  chart = L.createChart($("canvas"), {
    ...palette(),
    autoSize: true,
    localization: { locale: "ko-KR", dateFormat: "yyyy-MM-dd" },
    rightPriceScale: {
      borderVisible: false,
      scaleMargins: { top: 0.065, bottom: 0.26 },
    },
    timeScale: { borderVisible: false, minBarSpacing: 0.08, rightOffset: 3 },
    crosshair: { mode: L.CrosshairMode.Normal },
    handleScroll: { vertTouchDrag: false },
  });
  candles = chart.addSeries(L.CandlestickSeries, { borderVisible: false });
  volume = chart.addSeries(L.HistogramSeries, {
    priceScaleId: "vol",
    priceFormat: { type: "volume" },
    lastValueVisible: false,
    priceLineVisible: false,
  });
  chart
    .priceScale("vol")
    .applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  for (const n of [20, 60])
    lines[n] = chart.addSeries(L.LineSeries, {
      lineWidth: 1.5,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });
  chart.subscribeCrosshairMove((e) => {
    hover = series.find((b) => b.time === e.time);
    legend();
  });
}
function aggregate(rows) {
  const a = [];
  for (const [time, open, high, low, close, vol] of rows) {
    const dt = new Date(time);
    dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7));
    const key =
      frame === 1
        ? time
        : frame === 7
          ? dt.toISOString().slice(0, 10)
          : time.slice(0, 7);
    const prev = a.at(-1);
    if (prev?.key === key) {
      prev.high = Math.max(prev.high, high);
      prev.low = Math.min(prev.low, low);
      prev.close = close;
      prev.vol += vol;
      prev.time = time;
    } else a.push({ key, time, open, high, low, close, vol });
  }
  for (const n of [20, 60]) {
    let sum = 0;
    a.forEach((b, i) => {
      sum += b.close;
      if (i >= n) sum -= a[i - n].close;
      if (i >= n - 1) b[n] = sum / n;
    });
  }
  return a;
}
function legend() {
  const b = hover || series.at(-1);
  $("legend").innerHTML = b
    ? "<span>" +
      b.time +
      "</span>" +
      [
        ["시", b.open],
        ["고", b.high],
        ["저", b.low],
        ["종", b.close],
        ["거래량", b.vol],
      ]
        .map(
          ([k, n]) =>
            "<span>" +
            k +
            ' <b class="' +
            tone(b.close - b.open) +
            '">' +
            (k === "거래량" ? compact(n) : cash(n)) +
            "</b></span>",
        )
        .join("")
    : "";
  document.querySelectorAll(".overlay button").forEach((el) => {
    el.querySelector("span").textContent = b?.[el.dataset.n]
      ? cash(b[el.dataset.n])
      : "—";
  });
}
function fit() {
  if (!series.length) return;
  const last = new Date(series.at(-1).time);
  const day = last.getUTCDate();
  last.setUTCDate(1);
  last.setUTCMonth(last.getUTCMonth() - months);
  last.setUTCDate(
    Math.min(
      day,
      new Date(
        Date.UTC(last.getUTCFullYear(), last.getUTCMonth() + 1, 0),
      ).getUTCDate(),
    ),
  );
  const start = series.findIndex((x) => new Date(x.time) >= last);
  chart.timeScale().setVisibleLogicalRange({
    from: Math.max(0, start) - 0.7,
    to: series.length + 1.5,
  });
  chart.priceScale("right").applyOptions({ autoScale: true });
}
function paint(reset = true) {
  const up = css("up"),
    down = css("down");
  candles.applyOptions({
    upColor: up,
    downColor: down,
    wickUpColor: up,
    wickDownColor: down,
  });
  series = aggregate(original);
  hover = null;
  candles.setData(series);
  volume.setData(
    series.map((b) => ({
      time: b.time,
      value: b.vol,
      color: (b.close >= b.open ? up : down) + "70",
    })),
  );
  for (const n of [20, 60]) {
    lines[n].applyOptions({
      visible: visible[n],
      color: css(n === 20 ? "line1" : "line2"),
    });
    lines[n].setData(
      series
        .filter((b) => b[n] != null)
        .map((b) => ({ time: b.time, value: b[n] })),
    );
  }
  legend();
  if (reset) fit();
}
function controls() {
  for (const key of ["ranges", "frames"])
    document.querySelectorAll("#" + key + " button").forEach((el) => {
      const on = Number(el.dataset.n) === (key === "ranges" ? months : frame);
      el.classList.toggle("on", on);
      el.setAttribute("aria-pressed", on);
      el.onclick = () => {
        if (key === "ranges") {
          months = +el.dataset.n;
          fit();
        } else {
          frame = +el.dataset.n;
          paint();
        }
        controls();
      };
    });
  document.querySelectorAll(".overlay button").forEach((el) => {
    const n = el.dataset.n;
    el.classList.toggle("off", !visible[n]);
    el.setAttribute("aria-pressed", visible[n]);
    el.onclick = () => {
      visible[n] = !visible[n];
      lines[n].applyOptions({ visible: visible[n] });
      controls();
    };
  });
}
function expand() {
  const on = $("plot").classList.toggle("big");
  $("expand").innerHTML = icon(on ? "close" : "expand");
  $("expand").title = on ? "확대 닫기" : "차트 확대";
  $("expand").setAttribute("aria-label", $("expand").title);
  requestAnimationFrame(() => requestAnimationFrame(fit));
}
function hideSearch() {
  results.hidden = true;
  search.setAttribute("aria-expanded", "false");
  search.removeAttribute("aria-activedescendant");
}
function searchList() {
  const norm = (x) => x.toLowerCase().replaceAll(/\s/g, "");
  const q = norm(search.value);
  const all = Object.keys(symbols);
  picks = q
    ? all
        .filter((s) =>
          norm([s, ...symbols[s], aliases[s] || ""].join(" ")).includes(q),
        )
        .sort(
          (a, b) =>
            Number(b.toLowerCase().startsWith(q)) -
            Number(a.toLowerCase().startsWith(q)),
        )
    : [...new Set([...favorites, ...all])];
  focusIndex = 0;
  results.hidden = false;
  search.setAttribute("aria-expanded", "true");
  results.innerHTML =
    picks
      .map(
        (s, i) =>
          '<button id="opt' +
          i +
          '" class="item" role="option" data-symbol="' +
          s +
          '">' +
          logo(s) +
          "<b>" +
          s +
          "</b><em>" +
          symbols[s][1] +
          " · " +
          symbols[s][0] +
          "</em>" +
          (favorites.includes(s) ? '<span class="picked">★</span>' : "") +
          "</button>",
      )
      .join("") ||
    '<div class="message">일치하는 나스닥100 종목이 없어요</div>';
  highlight();
}
function highlight() {
  [...results.children].forEach((el, i) => {
    el.classList.toggle("active", i === focusIndex);
    el.setAttribute("aria-selected", i === focusIndex);
  });
  if (picks.length) {
    search.setAttribute("aria-activedescendant", "opt" + focusIndex);
    results.children[focusIndex].scrollIntoView({ block: "nearest" });
  }
}
search.onfocus = search.oninput = search.onclick = searchList;
results.onclick = (e) => {
  const opt = e.target.closest("[data-symbol]");
  if (opt) choose(opt.dataset.symbol);
};
document.addEventListener("pointerdown", (e) => {
  if (!e.target.closest(".search")) hideSearch();
});
document.addEventListener("keydown", (e) => {
  if (e.isComposing) return;
  if (e.key === "Escape") {
    hideSearch();
    search.blur();
    if ($("plot").classList.contains("big")) expand();
  }
  if (
    e.key === "/" &&
    e.target !== search &&
    !$("plot").classList.contains("big")
  ) {
    e.preventDefault();
    search.focus();
    search.select();
  }
  if (e.target !== search || results.hidden || !picks.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    focusIndex =
      (focusIndex + (e.key === "ArrowDown" ? 1 : -1) + picks.length) %
      picks.length;
    highlight();
  }
  if (e.key === "Enter") {
    e.preventDefault();
    choose(picks[focusIndex]);
  }
});
function spark(rows) {
  const values = rows.map((x) => x[4]),
    min = Math.min(...values),
    spread = Math.max(...values) - min || 1;
  const points = values
    .map(
      (v, i) =>
        (i * 62) / (values.length - 1) + "," + (27 - (23 * (v - min)) / spread),
    )
    .join(" ");
  return (
    '<svg class="' +
    tone(values.at(-1) - values[0]) +
    '" viewBox="-1 0 65 32" aria-hidden="true"><polygon points="0,32 ' +
    points +
    ' 62,32" fill="currentColor" opacity=".08"/><polyline points="' +
    points +
    '" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" fill="none"/></svg>'
  );
}
function watch() {
  $("count").textContent = favorites.length;
  const saved = favorites.includes(selected);
  $("star").setAttribute("aria-pressed", saved);
  $("star").title = saved ? "관심 종목에서 삭제" : "관심 종목에 추가";
  $("list").innerHTML =
    favorites
      .map((s) => {
        const item = watched[s],
          r = item?.rows,
          last = r?.at(-1),
          price = last?.[4],
          change = r ? (price / r.at(-2)[4] - 1) * 100 : 0;
        return (
          '<button data-symbol="' +
          s +
          '" title="' +
          (r ? last[0] + (item.stale ? " 저장본" : " 정규장") : "") +
          '" class="row ' +
          (s === selected ? "selected" : "") +
          '">' +
          logo(s) +
          '<span class="name"><b>' +
          s +
          "</b><small>" +
          symbols[s][1] +
          "</small></span>" +
          (r ? spark(r) : "") +
          '<span class="numbers"><b>' +
          (r ? cash(price) : "—") +
          '</b><small class="' +
          tone(change) +
          '">' +
          (r ? pct(change) + (item.stale ? " *" : "") : "") +
          "</small></span></button>"
        );
      })
      .join("") || '<p class="message">종목 옆 별을 눌러 추가하세요</p>';
  $("watchNote").textContent =
    "정규장 일봉 기준 · USD" +
    (favorites.some((s) => watched[s]?.stale) ? " · * 저장본" : "");
}
$("list").onclick = (e) => {
  const el = e.target.closest("button");
  if (el) choose(el.dataset.symbol);
};
$("star").onclick = () => {
  if (favorites.includes(selected))
    favorites = favorites.filter((s) => s !== selected);
  else favorites.unshift(selected);
  store("favorites", favorites);
  watch();
};
$("add").onclick = () => {
  search.focus();
  search.select();
};
const sessions = {
  "Market Open": "정규장",
  "Market Closed": "장 마감",
  "Pre-Market": "장전",
  "After-Hours": "시간외",
  "Global Trading Session": "야간장",
  Closed: "장 마감",
  Open: "정규장",
  "Pre-Market Session": "장전",
  "After Hours": "시간외",
};
function details() {
  const b = original.at(-1),
    prev = original.at(-2);
  const q = quotes;
  const last = q?.price ?? b?.[4],
    change = q?.change ?? last - prev?.[4],
    pctChange = q?.percent ?? (change / prev?.[4]) * 100;
  $("price").textContent = last != null ? cash(last) : "—";
  $("move").className = tone(change);
  $("move").textContent = Number.isFinite(change)
    ? (change > 0 ? "+" : "") + cash(change) + " (" + pct(pctChange) + ")"
    : "";
  const age = q?.checked - q?.traded;
  const live =
    q?.real && !q?.stale && q.traded != null && age >= -30 && age <= 120;
  $("status").classList.toggle("live", !!live);
  $("status").textContent = q
    ? [
        "Nasdaq",
        sessions[q.session] || q.session,
        q.stale
          ? "저장 시세"
          : live
            ? "실시간 · 15초 갱신"
            : q.real
              ? "마지막 체결"
              : "지연 가능",
        q.time,
      ].join(" · ")
    : b
      ? "시세 연결 대기 · " + b[0] + " 일봉 기준"
      : "시세를 확인할 수 없어요";
  $("regular").innerHTML = b
    ? "정규장 일봉 · " +
      b[0] +
      "<b>" +
      cash(b[4]) +
      ' <span class="' +
      tone(b[4] - prev[4]) +
      '">' +
      pct((b[4] / prev[4] - 1) * 100) +
      "</span></b>"
    : "";
  $("asof").textContent = b?.[0] || "";
  $("stats").innerHTML = b
    ? [
        ["전일 종가", cash(prev[4])],
        ["시가", cash(b[1])],
        ["고가", cash(b[2])],
        ["저가", cash(b[3])],
        ["거래량", b[5].toLocaleString("en-US")],
      ]
        .map(
          ([k, v]) => '<div class="statsline">' + k + "<b>" + v + "</b></div>",
        )
        .join("")
    : "";
}
async function get(kind, s) {
  try {
    const res = await fetch("/api/" + kind + "/" + s, {
      signal: AbortSignal.timeout(12000),
    });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}
async function loadQuote() {
  const v = version;
  const data = await get("quote", selected);
  if (v !== version) return;
  quotes = data || (quotes ? { ...quotes, stale: true } : null);
  details();
}
let predictionRequest = 0;
async function loadPrediction() {
  const id = ++predictionRequest,
    s = selected;
  const messages = {
    settling: "정규장 마감 후 뉴욕 시간 18시부터 새 예측을 계산해요.",
    missing: "최근 정규장 일봉을 확인할 수 없어 예측을 보류했어요.",
    incomplete: "예측에는 연속된 21거래일의 일봉이 필요해요.",
  };
  const panel = $("forecast");
  const details = $("modelDetails");
  let data;
  try {
    const response = await fetch("/api/forecast/" + s, {
      signal: AbortSignal.timeout(22000),
    });
    data = await response.json();
  } catch {
    data = null;
  }
  if (id !== predictionRequest || s !== selected) return;
  if (!data || data.error || data.symbol !== s) {
    details.hidden = true;
    panel.textContent =
      messages[data?.error] ||
      "모델 또는 시장 지표를 확인할 수 없어요. 잠시 후 새로고침해 주세요.";
    return;
  }
  const percent = data.predicted_return * 100;
  panel.innerHTML =
    '<div class="title"><b>다음 거래일 예측</b><span>Ridge ' +
    data.model +
    "</span></div>" +
    '<div class="estimate"><small>' +
    data.target +
    " 예상 종가</small><div><strong>$" +
    cash(data.predicted_close) +
    '</strong> <b class="' +
    tone(percent) +
    '">' +
    pct(percent) +
    "</b></div></div>" +
    '<div class="reference"><small>' +
    data.as_of +
    " 정규장 종가</small><b>$" +
    cash(data.close) +
    "</b></div>";
  details.hidden = false;
  const testError = (data.mae * 100).toFixed(3),
    reference = (data.baseline_mae * 100).toFixed(3);
  $("caution").textContent =
    "테스트 평균 절대 오차 " +
    testError +
    "%p · 종가 유지 기준 " +
    reference +
    "%p";
  $("method").textContent =
    "테스트에서 종가 유지 기준보다 오차가 컸어요. 보합을 제외한 방향 일치율은 " +
    (data.direction * 100).toFixed(2) +
    "%예요. 예상 종가는 기준일 종가에 예측 변동률을 적용한 값이며 장중·시간외 시세는 사용하지 않아요. 뉴욕 시간 18시 이후 데이터를 확인해 갱신해요. 주가 출처는 " +
    data.price_source +
    (data.cached ? " 저장본" : "") +
    ", 시장 지표는 " +
    (data.market_source === "SQLite"
      ? "저장된 일별 자료"
      : "온라인 일별 자료") +
    "예요.";
}

async function loadBars() {
  const v = version,
    s = selected;
  const data = await get("bars", s);
  if (v !== version) return;
  const reset = !original.length;
  hist = data || (hist ? { ...hist, stale: true } : null);
  if (hist) {
    original = hist.rows;
    watched[s] = { ...hist, rows: original.slice(-22) };
    watch();
    paint(reset);
    $("history").textContent =
      hist.source +
      " · " +
      (hist.stale ? "저장본 · " : "") +
      original.at(-1)[0] +
      " · 정규장";
  }
  $("empty").hidden = !!hist;
  if (!hist)
    $("empty").textContent =
      "가격 이력을 불러오지 못했어요. 새로고침해 주세요.";
  details();
}
async function refresh() {
  const v = version;
  $("refresh").disabled = true;
  loadPrediction();
  await Promise.all([loadQuote(), loadBars()]);
  if (v === version) $("refresh").disabled = false;
}
async function updateList() {
  const pending = favorites.filter((s) => s !== selected);
  async function worker() {
    while (pending.length) {
      const s = pending.shift(),
        d = await get("mini", s);
      if (d) watched[s] = d;
      else if (watched[s]) watched[s].stale = true;
      watch();
    }
  }
  await Promise.all([worker(), worker(), worker()]);
}
function choose(s) {
  search.value = "";
  search.blur();
  hideSearch();
  version++;
  $("forecast").textContent = "예측에 필요한 데이터를 확인하고 있어요.";
  $("modelDetails").hidden = true;
  $("modelDetails").open = false;
  selected = s;
  store("symbol", s);
  document.title = s + " · Quant Lab";
  $("company").textContent = symbols[s][1];
  $("ticker").textContent = s;
  $("english").textContent = symbols[s][0] + "  ·  NASDAQ";
  $("logo").innerHTML = logo(s);
  original = [];
  hist = null;
  quotes = null;
  paint();
  details();
  $("status").textContent = "시세 확인 중";
  $("history").textContent = "";
  $("empty").hidden = false;
  $("empty").textContent = "가격 이력을 불러오는 중…";
  watch();
  refresh();
  if (innerWidth < 951) window.scrollTo(0, 0);
}
function clock() {
  const time = new Date().toLocaleTimeString("en-GB", {
    timeZone: "America/New_York",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  $("clock").innerHTML = "뉴욕 <b>" + time + "</b> ET";
}
async function start() {
  clock();
  setInterval(clock, 1000);
  theme(read("light", false));
  $("theme").onclick = () => theme(!document.body.classList.contains("light"));
  $("expand").onclick = expand;
  $("reset").onclick = fit;
  $("refresh").onclick = refresh;
  symbols = await (await fetch("symbols.json")).json();
  favorites = read("favorites", first).filter((x) => Object.hasOwn(symbols, x));
  initChart();
  controls();
  let resizeTimer;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(fit, 100);
  });
  document.addEventListener("focusin", (event) => {
    if (!event.target.closest(".search")) hideSearch();
  });
  const s = read("symbol", "AAPL");
  choose(Object.hasOwn(symbols, s) ? s : "AAPL");
  updateList();
  setInterval(() => {
    if (!document.hidden && !$("refresh").disabled) loadQuote();
  }, 15000);
  setInterval(() => {
    if (!document.hidden) {
      loadBars();
      loadPrediction();
      updateList();
    }
  }, 120000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });
}
start().catch((e) => {
  console.error(e);
  $("empty").textContent = "앱을 시작하지 못했어요. 페이지를 다시 열어 주세요.";
});
