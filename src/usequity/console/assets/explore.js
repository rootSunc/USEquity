/* USEquity Research Studio (/explore): Interactive Security Lineage, Charts, PIT SEC, and DuckDB SQL. */
"use strict";

(() => {
  const main = document.getElementById("main");
  main.classList.add("explore");
  const language = document.getElementById("lang");
  const themeButton = document.getElementById("theme");
  const html = document.documentElement;

  const params = new URLSearchParams(location.search);
  const urlLang = params.get("lang");
  const savedLang = localStorage.getItem("lake-console-lang");
  let zh = urlLang ? urlLang === "zh" : savedLang ? savedLang === "zh" : navigator.languages.some((l) => l.startsWith("zh"));
  const tr = (cn, en) => (zh ? cn : en);

  const urlTheme = params.get("theme");
  const savedTheme = localStorage.getItem("lake-console-theme");
  if (urlTheme === "dark" || urlTheme === "light") html.dataset.theme = urlTheme;
  else if (savedTheme) html.dataset.theme = savedTheme;

  const ICONS = {
    moon: '<svg class="glyph" aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z"/></svg>',
    sun: '<svg class="glyph" aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/></svg>',
    search: '<svg class="glyph" aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
    play: '<svg class="glyph" aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M6 4.8v14.4a1 1 0 0 0 1.5.85l12-7.2a1 1 0 0 0 0-1.7l-12-7.2A1 1 0 0 0 6 4.8Z"/></svg>',
    shield: '<svg class="glyph" aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2 4 5v6q0 7 8 11 8-4 8-11V5Z"/><path d="m9 12 2 2 4-4"/></svg>',
  };

  themeButton.innerHTML = ICONS.moon + ICONS.sun;
  themeButton.addEventListener("click", () => {
    const dark =
      html.dataset.theme === "dark" ||
      (!html.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
    html.dataset.theme = dark ? "light" : "dark";
    localStorage.setItem("lake-console-theme", html.dataset.theme);
  });

  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtInt = (n) => (n == null ? "–" : Number(n).toLocaleString("en-US"));
  const fmtCompact = (n) => {
    if (n == null) return "–";
    const a = Math.abs(n);
    const sign = n < 0 ? "−" : "";
    if (a >= 1e12) return `${sign}$${(a / 1e12).toFixed(2)}T`;
    if (a >= 1e9) return `${sign}$${(a / 1e9).toFixed(2)}B`;
    if (a >= 1e6) return `${sign}$${(a / 1e6).toFixed(1)}M`;
    if (a >= 1e3) return `${sign}$${(a / 1e3).toFixed(1)}K`;
    return `${sign}$${a.toFixed(2)}`;
  };
  const fmtRows = (n) => {
    if (n == null) return "–";
    if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
    if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
    return String(n);
  };
  const fmtPrice = (n) => (n == null ? "–" : `$${Number(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
  const fmtPct = (n, signed = true) => {
    if (n == null) return "–";
    const v = n * 100;
    const prefix = signed && v > 0 ? "+" : v < 0 ? "−" : "";
    return `${prefix}${Math.abs(v).toFixed(2)}%`;
  };

  async function api(path) {
    const res = await fetch(path, { headers: { Accept: "application/json" }, cache: "no-store" });
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch { /* plain error */ }
      throw new Error(detail);
    }
    return res.json();
  }

  const state = {
    boot: null,
    symbol: params.get("symbol") || "",
    securityId: params.get("security_id") || "",
    adjust: params.get("adjust") || "total_return",
    range: params.get("range") || "MAX",
    asOf: params.get("as_of") || "",
    sec: null,
    secLoading: false,
    secError: "",
    statusFilter: "all",
    searchQuery: "",
    searchResults: [],
    searchOpen: false,
    detailTab: "fundamentals",
    sqlText: "",
    sqlPreset: params.get("preset") || "",
    sqlResult: null,
    sqlLoading: false,
    sqlError: "",
  };

  document.getElementById("title").textContent = "USEquity";
  const tab = document.querySelector('[data-tab="explore"]');
  if (tab) {
    tab.classList.add("on");
    tab.setAttribute("aria-current", "page");
  }

  function applyLangChrome() {
    document.title = tr("研究探索台", "Research Studio") + " · USEquity";
    html.lang = zh ? "zh-CN" : "en";
    language.textContent = tr("EN", "中文");
    language.setAttribute("aria-label", tr("Switch to English", "切换到中文"));
    themeButton.setAttribute("aria-label", tr("切换主题", "Toggle theme"));
    document.querySelectorAll("[data-zh]").forEach((el) => {
      el.textContent = tr(el.dataset.zh, el.dataset.en);
    });
  }

  language.addEventListener("click", () => {
    zh = !zh;
    localStorage.setItem("lake-console-lang", tr("zh", "en"));
    applyLangChrome();
    render();
  });

  async function loadSecurity(opts = {}) {
    if (opts.symbol !== undefined) {
      state.symbol = opts.symbol;
      state.securityId = opts.securityId || "";
      state.asOf = opts.asOf ?? "";
    }
    if (opts.adjust !== undefined) state.adjust = opts.adjust;
    if (opts.range !== undefined) state.range = opts.range;
    if (opts.asOf !== undefined) state.asOf = opts.asOf;

    if (!state.symbol && !state.securityId) return;
    state.secLoading = true;
    state.secError = "";
    renderSecuritySection();

    const q = new URLSearchParams();
    if (state.securityId) q.set("security_id", state.securityId);
    if (state.symbol) q.set("symbol", state.symbol);
    q.set("adjust", state.adjust);
    q.set("range", state.range);
    if (state.asOf) q.set("as_of", state.asOf);

    try {
      state.sec = await api(`/api/explore/security?${q}`);
      state.symbol = state.sec.security.symbol;
      state.securityId = state.sec.security.security_id;
    } catch (err) {
      state.secError = err.message || String(err);
    } finally {
      state.secLoading = false;
      renderSecuritySection();
      renderFundamentalsPanel();
      updateFeaturedActive();
    }
  }

  async function runSqlQuery(sqlOverride) {
    if (sqlOverride !== undefined) state.sqlText = sqlOverride;
    const editor = document.getElementById("sql-editor");
    if (editor && sqlOverride === undefined) state.sqlText = editor.value;
    if (!state.sqlText.trim()) return;

    state.sqlLoading = true;
    state.sqlError = "";
    renderSqlResults();
    try {
      const q = new URLSearchParams({ q: state.sqlText, limit: "100" });
      state.sqlResult = await api(`/api/explore/sql?${q}`);
    } catch (err) {
      state.sqlError = err.message || String(err);
      state.sqlResult = null;
    } finally {
      state.sqlLoading = false;
      renderSqlResults();
    }
  }

  let searchTimer = null;
  async function performSearch(term) {
    state.searchQuery = term;
    const q = new URLSearchParams({ q: term, status: state.statusFilter, limit: "14" });
    try {
      const res = await api(`/api/explore/search?${q}`);
      state.searchResults = res.results || [];
      state.searchOpen = true;
      renderDropdown();
    } catch {
      state.searchResults = [];
      renderDropdown();
    }
  }

  function renderDropdown() {
    const box = document.getElementById("search-dropdown");
    if (!box) return;
    if (!state.searchOpen || !state.searchResults.length) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    box.innerHTML = state.searchResults
      .map((item) => {
        const lineage = item.tickers && item.tickers.length > 1 ? `<span class="hist">${esc(item.tickers.join(" → "))}</span>` : "";
        const pill =
          item.status === "delisted"
            ? `<span class="pill-status delisted">${tr("已退市", "Delisted")}${item.end_date ? " · " + esc(item.end_date.slice(0, 7)) : ""}</span>`
            : `<span class="pill-status listed">${esc(item.exchange || tr("在市", "Listed"))}</span>`;
        return `<button type="button" class="search-item" data-sym="${esc(item.symbol)}" data-sid="${esc(item.security_id)}">
          <span class="sym">${esc(item.symbol)}</span>
          <span class="nm">${esc(item.name || item.security_id)}</span>
          ${lineage}${pill}
        </button>`;
      })
      .join("");
    box.querySelectorAll(".search-item").forEach((btn) => {
      btn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        state.searchOpen = false;
        box.hidden = true;
        const input = document.getElementById("sec-search");
        if (input) input.value = btn.dataset.sym;
        loadSecurity({ symbol: btn.dataset.sym, securityId: btn.dataset.sid });
      });
    });
  }

  function updateFeaturedActive() {
    document.querySelectorAll(".feat-pill").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.sym === state.symbol);
    });
  }

  function niceAxis(minVal, maxVal, tickCount = 4) {
    if (maxVal <= minVal) {
      minVal = Math.max(0, minVal * 0.9);
      maxVal = maxVal * 1.1 + 1;
    }
    const rawStep = (maxVal - minVal) / tickCount;
    const pow10 = Math.pow(10, Math.floor(Math.log10(rawStep || 1)));
    const frac = rawStep / pow10;
    const niceFrac = frac <= 1 ? 1 : frac <= 2 ? 2 : frac <= 2.5 ? 2.5 : frac <= 5 ? 5 : 10;
    const step = niceFrac * pow10;
    const lo = Math.max(0, Math.floor(minVal / step) * step);
    const hi = Math.ceil(maxVal / step) * step;
    const values = [];
    for (let v = lo; v <= hi + step * 0.01; v += step) values.push(v);
    return { yMin: lo, yMax: hi, ticks: values };
  }

  function buildSvgChart(sec) {
    const pts = sec.series || [];
    if (!pts.length) {
      return `<p class="muted" style="padding:28px;text-align:center">${tr("该区间暂无日线数据", "No daily bars in this window")}</p>`;
    }
    const W = 980;
    const H = 250;
    const padL = 64;
    const padR = 24;
    const padT = 22;
    const padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const isTotal = sec.adjust === "total_return";
    const ys = pts.map((p) => (isTotal ? p.growth * 10000 : p.adj_close ?? p.close ?? 0));
    const vols = pts.map((p) => p.volume || 0);
    const maxVol = Math.max(...vols, 1);

    let rawMin = Math.min(...ys);
    let rawMax = Math.max(...ys);
    if (sec.delisting && isTotal) rawMin = Math.min(rawMin, 0);
    const axis = niceAxis(rawMin, rawMax, 4);
    const yMin = axis.yMin;
    const yMax = axis.yMax;

    const xOf = (i) => padL + (pts.length === 1 ? plotW / 2 : (i / (pts.length - 1)) * plotW);
    const yOf = (v) => padT + (1 - (v - yMin) / (yMax - yMin)) * plotH;

    const isLoss =
      (sec.delisting && sec.delisting.delisting_return < 0) ||
      (sec.metrics.total_return != null && sec.metrics.total_return < 0);
    const stroke = isLoss ? "#f87171" : "var(--brand)";
    const gradId = isLoss ? "chartGradNeg" : "chartGradPos";

    const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${xOf(i).toFixed(1)},${yOf(ys[i]).toFixed(1)}`).join(" ");
    const areaPath = `${linePath} L${xOf(pts.length - 1).toFixed(1)},${(padT + plotH).toFixed(1)} L${xOf(0).toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

    // Horizontal grid & crisp round Y-axis labels
    let gridSvg = "";
    axis.ticks.forEach((val, idx) => {
      const y = yOf(val);
      const lbl = isTotal
        ? val >= 100000
          ? `$${(val / 1000).toFixed(0)}k`
          : `$${Math.round(val).toLocaleString("en-US")}`
        : val >= 1000
          ? `$${Math.round(val).toLocaleString("en-US")}`
          : Number.isInteger(val)
            ? `$${val}`
            : `$${val.toFixed(2)}`;
      gridSvg += `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--grid)" stroke-dasharray="${idx === 0 ? "" : "3 4"}" opacity="0.85"/>
        <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="var(--text-secondary)" font-size="11" font-family="ui-monospace, monospace">${lbl}</text>`;
    });

    // X axis labels
    const xCount = Math.min(6, pts.length);
    let xSvg = "";
    for (let k = 0; k < xCount; k++) {
      const idx = xCount === 1 ? 0 : Math.round((k / (xCount - 1)) * (pts.length - 1));
      const x = xOf(idx);
      const anchor = k === 0 ? "start" : k === xCount - 1 ? "end" : "middle";
      xSvg += `<text x="${x.toFixed(1)}" y="${H - 10}" text-anchor="${anchor}" fill="var(--text-secondary)" font-size="11" font-family="ui-monospace, monospace">${esc(pts[idx].date)}</text>`;
    }

    // Subtle volume histogram along bottom 18%
    const barW = Math.max(1.2, Math.min(6, (plotW / pts.length) * 0.72));
    const volH = plotH * 0.18;
    const volSvg = pts
      .map((p, i) => {
        const h = (vols[i] / maxVol) * volH;
        const x = xOf(i) - barW / 2;
        const y = padT + plotH - h;
        return `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="${stroke}" opacity="0.16" rx="1"/>`;
      })
      .join("");

    // Ticker rename vertical annotations (e.g. FB -> META)
    let annSvg = "";
    for (const rn of sec.renames || []) {
      const idx = pts.findIndex((p) => p.date >= rn.trade_date);
      if (idx > 0) {
        const x = xOf(idx);
        const label = `${rn.from} → ${rn.to}`;
        const boxW = label.length * 7.2 + 16;
        const boxX = Math.max(padL + 4, Math.min(W - padR - boxW - 4, x - boxW / 2));
        annSvg += `<line x1="${x.toFixed(1)}" y1="${padT}" x2="${x.toFixed(1)}" y2="${padT + plotH}" stroke="#f5b942" stroke-width="1.5" stroke-dasharray="4 4"/>
          <rect x="${boxX.toFixed(1)}" y="${padT + 2}" width="${boxW.toFixed(1)}" height="21" rx="6" fill="var(--surface-1)" stroke="#f5b942" stroke-width="1.2"/>
          <text x="${(boxX + boxW / 2).toFixed(1)}" y="${padT + 16}" text-anchor="middle" fill="#f5b942" font-size="11" font-weight="700" font-family="ui-monospace, monospace">${esc(label)}</text>`;
      }
    }

    // Split markers (up to 4 most recent within window)
    const splits = (sec.actions || []).filter((a) => a.action_type === "split").slice(0, 4);
    for (const sp of splits) {
      const idx = pts.findIndex((p) => p.date >= sp.ex_date);
      if (idx > 0 && idx < pts.length - 1) {
        const x = xOf(idx);
        const ratio = sp.split_to && sp.split_from ? `${Math.round(sp.split_to)}:${Math.round(sp.split_from)}` : "SPLIT";
        annSvg += `<line x1="${x.toFixed(1)}" y1="${padT + 26}" x2="${x.toFixed(1)}" y2="${padT + plotH}" stroke="var(--brand)" stroke-width="1" stroke-dasharray="2 4" opacity="0.55"/>
          <circle cx="${x.toFixed(1)}" cy="${yOf(ys[idx]).toFixed(1)}" r="4" fill="var(--surface-1)" stroke="var(--brand)" stroke-width="2"/>
          <text x="${x.toFixed(1)}" y="${padT + 22}" text-anchor="middle" fill="var(--text-secondary)" font-size="10.5" font-family="ui-monospace, monospace">${esc(ratio)}</text>`;
      }
    }

    // Terminal delisting marker
    if (sec.delisting) {
      const lastI = pts.length - 1;
      const lx = xOf(lastI);
      const ly = yOf(ys[lastI]);
      const tag = `${tr("退市", "DELISTED")} ${fmtPct(sec.delisting.delisting_return)}`;
      const tagW = tag.length * 6.8 + 18;
      const tagX = Math.max(padL + 6, lx - tagW - 12);
      const tagY = Math.max(padT + 8, Math.min(padT + plotH - 30, ly - 28));
      annSvg += `<circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="10" fill="${stroke}" opacity="0.22"/>
        <circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="4.8" fill="${stroke}" stroke="var(--surface-1)" stroke-width="2"/>
        <rect x="${tagX.toFixed(1)}" y="${tagY.toFixed(1)}" width="${tagW.toFixed(1)}" height="22" rx="6" fill="var(--surface-1)" stroke="${stroke}" stroke-width="1.3"/>
        <text x="${(tagX + tagW / 2).toFixed(1)}" y="${(tagY + 14.5).toFixed(1)}" text-anchor="middle" fill="${stroke}" font-size="11" font-weight="700" font-family="ui-monospace, monospace">${esc(tag)}</text>`;
    } else {
      const lastI = pts.length - 1;
      annSvg += `<circle cx="${xOf(lastI).toFixed(1)}" cy="${yOf(ys[lastI]).toFixed(1)}" r="4.5" fill="${stroke}" stroke="var(--surface-1)" stroke-width="2"/>`;
    }

    const modeCaption = isTotal
      ? tr("含分红与退市兑付 · $10,000 净值曲线", "Total Return Index · Growth of $10,000 (incl. dividends & delistings)")
      : sec.adjust === "split"
        ? tr("前复权收盘价（拆股与分拆调整）", "Split-Adjusted Close (latest-bar scale)")
        : tr("原始未复权收盘价", "Unadjusted Stored Close");

    return `
      <div class="chart-legend">
        <div class="dots">
          <span><i style="background:${stroke}"></i>${modeCaption}</span>
          ${(sec.renames || []).length ? `<span><i style="background:#f5b942"></i>${tr("代码更名边界", "Ticker rename")}</span>` : ""}
        </div>
        <span class="mono">${esc(sec.metrics.first_date)} → ${esc(sec.metrics.last_date)} · ${fmtInt(sec.metrics.sessions)} ${tr("交易日", "sessions")}</span>
      </div>
      <div id="chart-hover" class="chart-hover" hidden></div>
      <svg id="sec-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(sec.security.symbol)} chart">
        <defs>
          <linearGradient id="chartGradPos" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#32dfa9" stop-opacity="0.30"/>
            <stop offset="100%" stop-color="#32dfa9" stop-opacity="0.01"/>
          </linearGradient>
          <linearGradient id="chartGradNeg" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#f87171" stop-opacity="0.30"/>
            <stop offset="100%" stop-color="#f87171" stop-opacity="0.01"/>
          </linearGradient>
        </defs>
        ${gridSvg}
        ${volSvg}
        <path d="${areaPath}" fill="url(#${gradId})"/>
        <path d="${linePath}" fill="none" stroke="${stroke}" stroke-width="2.3" stroke-linejoin="round" stroke-linecap="round"/>
        ${annSvg}
        ${xSvg}
        <line id="cross-x" x1="0" y1="${padT}" x2="0" y2="${padT + plotH}" stroke="var(--text-secondary)" stroke-dasharray="3 3" opacity="0"/>
        <circle id="cross-dot" cx="0" cy="0" r="4.5" fill="${stroke}" stroke="var(--surface-1)" stroke-width="2" opacity="0"/>
        <rect id="chart-hit" x="${padL}" y="${padT}" width="${plotW}" height="${plotH}" fill="transparent" style="cursor:crosshair"/>
      </svg>`;
  }

  function wireChartHover(sec) {
    const svg = document.getElementById("sec-svg");
    const hit = document.getElementById("chart-hit");
    const hover = document.getElementById("chart-hover");
    const crossX = document.getElementById("cross-x");
    const crossDot = document.getElementById("cross-dot");
    const pts = sec.series || [];
    if (!svg || !hit || !pts.length) return;

    const W = 980, H = 250, padL = 64, padR = 24, padT = 22, padB = 30;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const isTotal = sec.adjust === "total_return";
    const ys = pts.map((p) => (isTotal ? p.growth * 10000 : p.adj_close ?? p.close ?? 0));
    let rawMin = Math.min(...ys), rawMax = Math.max(...ys);
    if (sec.delisting && isTotal) rawMin = Math.min(rawMin, 0);
    const { yMin, yMax } = niceAxis(rawMin, rawMax, 4);
    const xOf = (i) => padL + (pts.length === 1 ? plotW / 2 : (i / (pts.length - 1)) * plotW);
    const yOf = (v) => padT + (1 - (v - yMin) / (yMax - yMin)) * plotH;

    hit.addEventListener("mousemove", (e) => {
      const rect = svg.getBoundingClientRect();
      const svgX = ((e.clientX - rect.left) / rect.width) * W;
      const frac = Math.max(0, Math.min(1, (svgX - padL) / plotW));
      const idx = Math.round(frac * (pts.length - 1));
      const p = pts[idx];
      const cx = xOf(idx);
      const cy = yOf(ys[idx]);
      crossX.setAttribute("x1", cx.toFixed(1));
      crossX.setAttribute("x2", cx.toFixed(1));
      crossX.setAttribute("opacity", "0.75");
      crossDot.setAttribute("cx", cx.toFixed(1));
      crossDot.setAttribute("cy", cy.toFixed(1));
      crossDot.setAttribute("opacity", "1");

      const retClass = p.ret == null ? "" : p.ret >= 0 ? "pos" : "neg";
      hover.hidden = false;
      hover.innerHTML = `
        <b>${esc(p.date)}</b>
        <span>${tr("代码", "Ticker")}: <b>${esc(p.symbol)}</b></span>
        <span>${tr("收盘", "Close")}: <b>${fmtPrice(p.close)}</b></span>
        <span>${tr("日收益", "1D")}: <span class="${retClass}">${fmtPct(p.ret)}</span></span>
        ${isTotal ? `<span>$10k → <b>${fmtPrice(p.growth * 10000)}</b></span>` : ""}
        ${p.delisting_return != null ? `<span class="neg">${tr("退市收益", "Delist")}: ${fmtPct(p.delisting_return)}</span>` : ""}
      `;
    });
    hit.addEventListener("mouseleave", () => {
      crossX.setAttribute("opacity", "0");
      crossDot.setAttribute("opacity", "0");
      hover.hidden = true;
    });
  }

  function renderSecuritySection() {
    const slot = document.getElementById("sec-slot");
    if (!slot) return;
    if (state.secLoading && !state.sec) {
      slot.innerHTML = `<section class="sec-card"><p class="muted">${tr("正在加载证券研究档案…", "Loading security profile…")}</p></section>`;
      return;
    }
    if (state.secError) {
      slot.innerHTML = `<section class="sec-card"><p class="err">${esc(state.secError)}</p></section>`;
      return;
    }
    if (!state.sec) {
      slot.innerHTML = `<section class="sec-card"><p class="muted">${tr("请在上方搜索或选择一个证券代码。", "Search or pick a security above to inspect its full history.")}</p></section>`;
      return;
    }
    const sec = state.sec;
    const s = sec.security;
    const m = sec.metrics;
    const val = sec.valuation;

    const lineageNodes = (sec.lineage || [])
      .map((item) => {
        const span = `${item.start_date || "…"} → ${item.end_date || tr("至今", "present")}`;
        return `<span class="lineage-node"><b>${esc(item.symbol)}</b><span>${esc(span)}</span></span>`;
      })
      .join('<span class="lineage-arrow">→</span>');

    const collisionTag =
      sec.collisions && sec.collisions.length
        ? `<span class="collision-tag" title="${esc(sec.collisions.map((c) => `${c.symbol}: ${c.name} (${c.start_date || "?"}–${c.end_date || "now"})`).join("; "))}">
            ${ICONS.shield} ${sec.collisions.length} ${tr("条同名复用标的已隔离", sec.collisions.length === 1 ? "reused-ticker collision isolated" : "reused-ticker collisions isolated")}
          </span>`
        : "";

    const delistHtml = sec.delisting
      ? `<div class="delist-banner ${sec.delisting.delisting_return >= 0 ? "pos" : ""}">
          <div>
            <strong>${tr("CRSP 风格退市事件", "CRSP-Style Delisting Event")} · ${esc(sec.delisting.symbol)} (${esc(sec.delisting.trade_date)})</strong>
            <small>${tr("最后交易日收盘", "Last traded close")} ${fmtPrice(sec.delisting.last_close)} (${fmtPct(sec.delisting.ret)}) ·
              ${tr("结算口径", "Basis")}: <code>${esc(sec.delisting.delisting_basis || "unknown")}</code>
              ${sec.delisting.estimated ? ` · <em>${tr("估算", "estimated")}</em>` : ""}</small>
          </div>
          <div class="delist-figures">
            <span>${tr("退市收益", "Delisting return")}<b class="${sec.delisting.delisting_return >= 0 ? "val-pos" : "val-neg"}">${fmtPct(sec.delisting.delisting_return)}</b></span>
          </div>
        </div>`
      : "";

    const totalRetClass = m.total_return == null ? "" : m.total_return >= 0 ? "pos" : "neg";
    const kpi4 = val && val.market_cap
      ? `<div class="kpi-box">
          <div class="k-label">${tr("最新市值 · P/E (TTM)", "Market Cap · P/E (TTM)")}</div>
          <div class="k-val">${fmtCompact(val.market_cap)}</div>
          <div class="k-sub">${val.pe_ttm != null ? `P/E ${val.pe_ttm.toFixed(1)}× · ` : ""}${val.revenue_ttm ? `${tr("营收", "Rev")} ${fmtCompact(val.revenue_ttm)}` : esc(val.trade_date)}</div>
        </div>`
      : `<div class="kpi-box">
          <div class="k-label">${tr("覆盖区间", "Coverage Span")}</div>
          <div class="k-val">${fmtInt(m.sessions)} <small style="font-size:13px;font-weight:500">${tr("日", "days")}</small></div>
          <div class="k-sub">${esc(m.first_date || "–")} → ${esc(m.last_date || "–")}</div>
        </div>`;

    slot.innerHTML = `
      <section class="sec-card">
        <div class="sec-top">
          <div>
            <div class="sec-title-line">
              <span class="sec-symbol">${esc(s.symbol)}</span>
              <span class="pill-status ${s.status}">${s.status === "delisted" ? tr("已退市", "Delisted") : tr("在市", "Listed")}</span>
              <span class="meta-chip">security_id: ${esc(s.security_id)}</span>
              ${s.exchange ? `<span class="meta-chip">${esc(s.exchange)}</span>` : ""}
              ${s.cik ? `<span class="meta-chip">CIK ${esc(s.cik)}</span>` : ""}
            </div>
            <div class="sec-name">${esc(s.name || s.security_id)}</div>
          </div>
          <div class="sec-controls">
            <div class="seg" role="group" aria-label="Adjustment mode">
              ${[
                ["total_return", tr("全收益", "Total Return")],
                ["split", tr("前复权", "Split Adj")],
                ["none", tr("未复权", "Raw Close")],
              ]
                .map(([k, lbl]) => `<button type="button" data-adjust="${k}" class="${state.adjust === k ? "on" : ""}">${lbl}</button>`)
                .join("")}
            </div>
            <div class="seg" role="group" aria-label="Date range">
              ${["1Y", "3Y", "5Y", "MAX"]
                .map((r) => `<button type="button" data-range="${r}" class="${state.range === r ? "on" : ""}">${r}</button>`)
                .join("")}
            </div>
          </div>
        </div>

        ${lineageNodes || collisionTag ? `<div class="lineage-strip"><span class="lineage-label">${tr("代码谱系", "Ticker lineage")}:</span>${lineageNodes}${collisionTag}</div>` : ""}
        ${delistHtml}

        <div class="chart-wrap">${buildSvgChart(sec)}</div>

        <div class="kpi-grid">
          <div class="kpi-box">
            <div class="k-label">${s.status === "delisted" ? tr("最后交易日收盘", "Last Traded Close") : tr("最新收盘价", "Latest Close")}</div>
            <div class="k-val">${fmtPrice(m.last_close)}</div>
            <div class="k-sub">${esc(m.last_date || "–")}</div>
          </div>
          <div class="kpi-box">
            <div class="k-label">${tr("区间总收益（含退市）", "Total Return (incl. Delist)")}</div>
            <div class="k-val ${totalRetClass}">${fmtPct(m.total_return)}</div>
            <div class="k-sub">${tr("$10,000 → ", "$10,000 → ")}${m.total_return != null ? fmtPrice(10000 * (1 + m.total_return)) : "–"}</div>
          </div>
          <div class="kpi-box">
            <div class="k-label">${tr("最大回撤", "Max Drawdown")}</div>
            <div class="k-val neg">${fmtPct(m.max_drawdown, false)}</div>
            <div class="k-sub">${m.actions_count ? `${m.actions_count} ${tr("条公司行动记录", "corporate actions")}` : tr("按日复权收益计", "Daily total-return peak-to-trough")}</div>
          </div>
          ${kpi4}
        </div>
      </section>`;

    slot.querySelectorAll("[data-adjust]").forEach((btn) =>
      btn.addEventListener("click", () => loadSecurity({ adjust: btn.dataset.adjust }))
    );
    slot.querySelectorAll("[data-range]").forEach((btn) =>
      btn.addEventListener("click", () => loadSecurity({ range: btn.dataset.range }))
    );
    wireChartHover(sec);
  }

  function renderFundamentalsPanel() {
    const body = document.getElementById("pit-body");
    const tabs = document.getElementById("pit-tabs");
    if (!body || !tabs) return;
    const sec = state.sec;
    if (!sec) {
      body.innerHTML = `<p class="muted">–</p>`;
      return;
    }

    const tabDefs = [
      ["fundamentals", tr("SEC 财报 (PIT)", "SEC Financials (PIT)") + ` · ${(sec.fundamentals || []).length}`],
      ["actions", tr("拆股与分红", "Corporate Actions") + ` · ${(sec.actions || []).length}`],
      ["earnings", tr("财报发布时点", "Earnings Timing") + ` · ${(sec.earnings || []).length}`],
    ];
    tabs.innerHTML = tabDefs
      .map(([k, lbl]) => `<button type="button" data-ptab="${k}" class="${state.detailTab === k ? "on" : ""}">${lbl}</button>`)
      .join("");
    tabs.querySelectorAll("[data-ptab]").forEach((b) =>
      b.addEventListener("click", () => {
        state.detailTab = b.dataset.ptab;
        renderFundamentalsPanel();
      })
    );

    if (state.detailTab === "fundamentals") {
      const rows = sec.fundamentals || [];
      if (!rows.length) {
        body.innerHTML = `<p class="muted">${tr("当前标的或数据湖无 Point-in-Time SEC 财报记录（完整数据湖接入 SEC EDGAR 后自动展示）。", "No point-in-time SEC fundamentals stored for this security in this lake.")}</p>`;
        return;
      }
      body.innerHTML = `<div class="scroll" style="max-height:360px"><table class="compact-table">
        <thead><tr>
          <th>${tr("报告期", "Period")}</th><th>${tr("表", "Form")}</th><th>${tr("披露日", "Filed")}</th>
          <th class="num">${tr("营收", "Revenue")}</th><th class="num">${tr("净利润", "Net Income")}</th>
          <th class="num">EPS</th>
        </tr></thead>
        <tbody>${rows
          .map((r) => {
            const mt = r.metrics || {};
            return `<tr>
              <td class="mono"><b>${esc(r.period)}</b> <span class="muted">${r.period_type === "year" ? "FY" : "Q"}</span></td>
              <td><code>${esc(r.form || "–")}</code></td>
              <td class="mono muted">${esc(r.filed || "–")}</td>
              <td class="num">${fmtCompact(mt.revenue)}</td>
              <td class="num ${mt.net_income < 0 ? "val-neg" : ""}">${fmtCompact(mt.net_income)}</td>
              <td class="num">${mt.eps_diluted != null ? "$" + mt.eps_diluted.toFixed(2) : "–"}</td>
            </tr>`;
          })
          .join("")}</tbody></table></div>`;
    } else if (state.detailTab === "actions") {
      const rows = sec.actions || [];
      if (!rows.length) {
        body.innerHTML = `<p class="muted">${tr("该区间暂无拆股或分红记录。", "No splits or dividends in this range.")}</p>`;
        return;
      }
      body.innerHTML = `<div class="scroll" style="max-height:330px"><table class="compact-table">
        <thead><tr><th>${tr("除权日", "Ex-Date")}</th><th>${tr("代码", "Symbol")}</th><th>${tr("类型", "Type")}</th><th class="num">${tr("详情", "Detail")}</th></tr></thead>
        <tbody>${rows
          .map((a) => {
            const detail =
              a.action_type === "split"
                ? `${a.split_to ?? "?"} : ${a.split_from ?? "?"}`
                : a.cash != null
                  ? `$${a.cash.toFixed(4)} ${a.currency || "USD"}`
                  : "–";
            return `<tr>
              <td class="mono">${esc(a.ex_date)}</td>
              <td class="mono"><b>${esc(a.symbol)}</b></td>
              <td><span class="basis-pill ${a.action_type === "split" ? "merger" : ""}">${esc(a.action_type)}</span></td>
              <td class="num mono">${esc(detail)}</td>
            </tr>`;
          })
          .join("")}</tbody></table></div>`;
    } else {
      const rows = sec.earnings || [];
      if (!rows.length) {
        body.innerHTML = `<p class="muted">${tr("暂无业绩公告时点记录。", "No earnings announcement timing rows stored for this security.")}</p>`;
        return;
      }
      body.innerHTML = `<div class="scroll" style="max-height:330px"><table class="compact-table">
        <thead><tr><th>${tr("公告时间 (UTC)", "Announced (UTC)")}</th><th>${tr("时段", "Timing")}</th><th>${tr("反应交易日", "Reaction Date")}</th></tr></thead>
        <tbody>${rows
          .map(
            (e) => `<tr>
              <td class="mono">${esc(String(e.announced_at || "").replace("T", " ").slice(0, 16))}</td>
              <td><span class="basis-pill merger">${esc(e.timing || "–")}</span></td>
              <td class="mono"><b>${esc(e.reaction_date || "–")}</b></td>
            </tr>`
          )
          .join("")}</tbody></table></div>`;
    }
  }

  function formatSqlCell(colName, colType, value) {
    if (value == null) return '<span class="muted">null</span>';
    const isNum = /Int|Float|Decimal/i.test(colType);
    if (colName === "delisting_basis") {
      const cls = value === "worthless" ? "worthless" : /merger/i.test(String(value)) ? "merger" : "";
      return `<span class="basis-pill ${cls}">${esc(value)}</span>`;
    }
    if (isNum && /pct|ret/i.test(colName)) {
      const n = Number(value);
      const cls = n > 0 ? "val-pos" : n < 0 ? "val-neg" : "";
      const txt = colName.endsWith("_pct") ? `${n > 0 ? "+" : ""}${n.toFixed(2)}%` : `${n > 0 ? "+" : ""}${(n * 100).toFixed(2)}%`;
      return `<span class="${cls}">${txt}</span>`;
    }
    if (isNum) {
      return esc(Number(value).toLocaleString("en-US", { maximumFractionDigits: 4 }));
    }
    return esc(value);
  }

  function renderSqlResults() {
    const out = document.getElementById("sql-output");
    const meta = document.getElementById("sql-meta");
    if (!out || !meta) return;
    if (state.sqlLoading) {
      meta.innerHTML = `<span class="muted">${tr("DuckDB 查询执行中…", "Running in DuckDB…")}</span>`;
      return;
    }
    if (state.sqlError) {
      meta.innerHTML = `<span class="err">${esc(state.sqlError)}</span>`;
      out.innerHTML = "";
      return;
    }
    const res = state.sqlResult;
    if (!res) {
      meta.innerHTML = `<span class="muted">${tr("点击「执行查询」或选择上方预设", "Pick a preset or run any read-only SELECT")}</span>`;
      out.innerHTML = "";
      return;
    }
    meta.innerHTML = `
      <span class="sql-badge">${res.elapsed_ms} ms</span>
      <span>${fmtInt(res.returned)} / ${fmtInt(res.total)} ${tr("行", "rows")}${res.truncated ? tr("（已截断）", " (truncated)") : ""}</span>
      <span class="muted">snapshot #${fmtInt(res.snapshot)}</span>`;
    const head = res.columns
      .map((c) => `<th class="${/Int|Float|Decimal/i.test(c.type) ? "num" : ""}" title="${esc(c.type)}">${esc(c.name)}</th>`)
      .join("");
    const body = res.rows
      .map(
        (r) =>
          `<tr>${r
            .map((v, i) => {
              const c = res.columns[i];
              const isNum = /Int|Float|Decimal/i.test(c.type);
              return `<td class="${isNum ? "num" : ""} ${c.name === "symbol" ? "mono" : ""}">${formatSqlCell(c.name, c.type, v)}</td>`;
            })
            .join("")}</tr>`
      )
      .join("");
    out.innerHTML = `<div class="scroll" style="max-height:300px"><table class="compact-table">
      <thead><tr>${head}</tr></thead>
      <tbody>${body || `<tr><td colspan="${res.columns.length}" class="muted">${tr("无返回行", "No rows returned")}</td></tr>`}</tbody>
    </table></div>`;
  }

  function render() {
    applyLangChrome();
    const b = state.boot;
    if (!b) {
      main.innerHTML = `<p class="muted">${tr("正在连接本地 DuckLake…", "Connecting to local DuckLake…")}</p>`;
      return;
    }
    const metaEl = document.getElementById("meta");
    if (metaEl && metaEl.tagName === "SPAN") {
      metaEl.textContent = b.display_root;
    }

    const featuredHtml = (b.featured || [])
      .map(
        (f) => `<button type="button" class="feat-pill ${f.status === "delisted" ? "is-delisted" : ""} ${state.symbol === f.symbol ? "on" : ""}"
          data-sym="${esc(f.symbol)}" data-sid="${esc(f.security_id)}">
          <strong>${esc(f.symbol)}</strong><span>${esc(f.tag)}</span>
        </button>`
      )
      .join("");

    const presetsHtml = (b.presets || [])
      .map(
        (p) => `<button type="button" class="sql-preset ${state.sqlPreset === p.id ? "on" : ""}" data-preset="${esc(p.id)}">
          ${esc(zh ? p.title_zh : p.title_en)}
        </button>`
      )
      .join("");

    main.innerHTML = `
      <div class="explore-ribbon">
        <h1>${tr("研究探索台", "Research Studio")} <span class="explore-badge">DuckLake · Read-Only</span></h1>
        <div class="ribbon-stats">
          <span class="stat-chip"><strong>${fmtRows(b.total_rows)}</strong> ${tr("行数据", "rows")}</span>
          <span class="stat-chip"><strong>${b.datasets_populated}/${b.datasets_total}</strong> ${tr("数据集", "datasets")}</span>
          <span class="stat-chip"><strong>${fmtInt(b.securities_total)}</strong> ${tr("只证券", "securities")}</span>
          <span class="stat-chip delisted"><strong>${fmtInt(b.securities_delisted)}</strong> ${tr("已退市", "delisted")}</span>
          <span class="stat-chip"><strong>#${fmtInt(b.snapshot)}</strong> ${tr("快照", "snapshot")}</span>
        </div>
      </div>

      <section class="search-shell">
        <div class="search-row">
          <div class="search-box">
            ${ICONS.search}
            <input id="sec-search" type="search" autocomplete="off" value="${esc(state.searchQuery)}"
              placeholder="${tr("搜索现存或已退市美股（支持历史代码，如 FB、META、SIVB、TWTR、DEAD）…", "Search active or delisted stocks (e.g. FB, META, SIVB, TWTR, NVDA, DEAD)…")}">
            <div id="search-dropdown" class="search-dropdown" hidden></div>
          </div>
          <div class="seg" id="status-filter" role="group" aria-label="Listing status">
            ${[
              ["all", tr("全部", "All")],
              ["listed", tr("在市", "Listed")],
              ["delisted", tr("已退市", "Delisted")],
            ]
              .map(([k, lbl]) => `<button type="button" data-status="${k}" class="${state.statusFilter === k ? "on" : ""}">${lbl}</button>`)
              .join("")}
          </div>
        </div>
        ${featuredHtml ? `<div class="featured-row"><span class="featured-label">${tr("精选案例", "Try")}:</span>${featuredHtml}</div>` : ""}
      </section>

      <div id="sec-slot"></div>

      <div class="studio-grid">
        <section class="studio-panel">
          <div class="studio-head">
            <h2>${tr("Point-in-Time SEC 与公司事件", "Point-in-Time SEC & Events")}</h2>
            <div class="pit-bar">
              <label for="pit-date">as_of</label>
              <input id="pit-date" type="date" value="${esc(state.asOf ? state.asOf.slice(0, 10) : "")}">
              <button type="button" id="pit-apply">${tr("穿越查账", "Apply")}</button>
            </div>
          </div>
          <div class="studio-body">
            <div id="pit-tabs" class="mini-tabs"></div>
            <div id="pit-body"></div>
          </div>
        </section>

        <section class="studio-panel">
          <div class="studio-head">
            <h2>${tr("本地 DuckDB SQL 实验室", "DuckDB SQL Studio")}</h2>
            <span class="explore-badge">${ICONS.shield} SELECT Only · data/</span>
          </div>
          <div class="studio-body">
            <div class="sql-presets">${presetsHtml}</div>
            <textarea id="sql-editor" class="sql-editor" spellcheck="false" aria-label="SQL query">${esc(state.sqlText)}</textarea>
            <div class="sql-actions">
              <button type="button" id="run-sql" class="btn-primary">${ICONS.play} ${tr("执行查询", "Run SELECT")}</button>
              <div id="sql-meta" class="sql-meta"></div>
            </div>
            <div id="sql-output"></div>
          </div>
        </section>
      </div>`;

    const input = document.getElementById("sec-search");
    input.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => performSearch(input.value), 120);
    });
    input.addEventListener("focus", () => {
      if (state.searchResults.length) {
        state.searchOpen = true;
        renderDropdown();
      } else {
        performSearch(input.value);
      }
    });
    input.addEventListener("blur", () => setTimeout(() => { state.searchOpen = false; renderDropdown(); }, 150));
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && input.value.trim()) {
        state.searchOpen = false;
        renderDropdown();
        loadSecurity({ symbol: input.value.trim().toUpperCase() });
      }
    });

    document.querySelectorAll("#status-filter button").forEach((b) =>
      b.addEventListener("click", () => {
        state.statusFilter = b.dataset.status;
        document.querySelectorAll("#status-filter button").forEach((el) => el.classList.toggle("on", el === b));
        performSearch(input.value);
      })
    );

    document.querySelectorAll(".feat-pill").forEach((b) =>
      b.addEventListener("click", () => {
        loadSecurity({ symbol: b.dataset.sym, securityId: b.dataset.sid });
      })
    );

    document.getElementById("pit-apply").addEventListener("click", () => {
      const v = document.getElementById("pit-date").value;
      loadSecurity({ asOf: v ? `${v}T21:00:00Z` : "" });
    });

    document.querySelectorAll(".sql-preset").forEach((b) =>
      b.addEventListener("click", () => {
        const preset = (b.dataset.preset && (state.boot.presets || []).find((p) => p.id === b.dataset.preset));
        if (!preset) return;
        state.sqlPreset = preset.id;
        state.sqlText = preset.sql;
        document.getElementById("sql-editor").value = preset.sql;
        document.querySelectorAll(".sql-preset").forEach((el) => el.classList.toggle("on", el === b));
        runSqlQuery(preset.sql);
      })
    );

    document.getElementById("run-sql").addEventListener("click", () => runSqlQuery());
    document.getElementById("sql-editor").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        runSqlQuery();
      }
    });

    renderSecuritySection();
    renderFundamentalsPanel();
    renderSqlResults();
  }

  async function start() {
    applyLangChrome();
    render();
    try {
      state.boot = await api("/api/explore/bootstrap");
    } catch (err) {
      main.innerHTML = `<p class="err">${esc(err.message || err)}</p>`;
      return;
    }
    if (!state.symbol && state.boot.featured && state.boot.featured.length) {
      state.symbol = state.boot.featured[0].symbol;
      state.securityId = state.boot.featured[0].security_id;
    }
    const presets = state.boot.presets || [];
    const chosen = presets.find((p) => p.id === state.sqlPreset) || presets[0];
    if (chosen && !state.sqlText) {
      state.sqlPreset = chosen.id;
      state.sqlText = chosen.sql;
    }
    render();
    await Promise.all([loadSecurity(), state.sqlText ? runSqlQuery(state.sqlText) : Promise.resolve()]);
  }

  start();
})();
