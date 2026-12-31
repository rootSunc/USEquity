/* Progressive UX enhancements for the Core console views (Overview, Dataset, Runs, Checks). */
"use strict";

(() => {
  const ICON_MOON = '<svg class="glyph" aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z"/></svg>';
  const ICON_SUN = '<svg class="glyph" aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1"/></svg>';

  const params = new URLSearchParams(location.search);
  const urlTheme = params.get("theme");
  if (urlTheme === "dark" || urlTheme === "light") {
    document.documentElement.dataset.theme = urlTheme;
    localStorage.setItem("lake-console-theme", urlTheme);
  }
  const urlLang = params.get("lang");
  if (urlLang === "en" || urlLang === "zh") {
    localStorage.setItem("lake-console-lang", urlLang);
    const curZh = document.documentElement.lang.startsWith("zh");
    if ((urlLang === "zh") !== curZh) {
      document.getElementById("lang")?.click();
    }
  }

  const isZh = () => document.documentElement.lang.startsWith("zh");
  const tr = (zh, en) => (isZh() ? zh : en);

  function maskHome(text) {
    if (!text) return text;
    return text.replace(/^\/(?:Users|home)\/[^/]+(?=\/|$)/, "~").replace(/^[A-Za-z]:\\Users\\[^\\]+/, "~");
  }

  function upgradeHeader() {
    const themeBtn = document.getElementById("theme");
    if (themeBtn && !themeBtn.querySelector("svg")) {
      themeBtn.innerHTML = ICON_MOON + ICON_SUN;
    }
    const meta = document.getElementById("meta");
    if (meta && meta.textContent) {
      const clean = maskHome(meta.textContent.trim());
      if (meta.textContent !== clean) meta.textContent = clean;
    }
  }

  function enhanceOverview(main) {
    const banner = main.querySelector(".banner");
    if (banner && !banner.querySelector(".studio-cta")) {
      const a = document.createElement("a");
      a.className = "studio-cta";
      a.href = "/explore";
      a.textContent = tr("打开研究探索台 →", "Open Research Studio →");
      banner.appendChild(a);
    }

    const tables = main.querySelectorAll("table");
    const dsTable = tables[tables.length - 1];
    if (!dsTable || main.querySelector(".ds-toolbar")) return;
    const scroll = dsTable.closest(".scroll");
    if (!scroll || !dsTable.querySelector("tr.group")) return;

    const groups = [...dsTable.querySelectorAll("tr.group")].map((r) => r.textContent.trim());
    const toolbar = document.createElement("div");
    toolbar.className = "ds-toolbar";
    const input = document.createElement("input");
    input.type = "search";
    input.placeholder = tr("筛选 33 个数据集…", "Filter 33 datasets…");
    input.setAttribute("aria-label", input.placeholder);
    toolbar.appendChild(input);

    let activeGroup = "";
    const makePill = (label, value) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "pill" + (value === activeGroup ? " on" : "");
      b.textContent = label;
      b.addEventListener("click", () => {
        activeGroup = value;
        toolbar.querySelectorAll(".pill").forEach((el) => el.classList.toggle("on", el === b));
        applyFilter();
      });
      toolbar.appendChild(b);
    };
    makePill(tr("全部", "All"), "");
    groups.forEach((g) => makePill(g, g));

    function applyFilter() {
      const q = input.value.trim().toLowerCase();
      let currentGroup = "";
      let groupRow = null;
      let visibleInGroup = 0;
      const flushGroup = () => {
        if (groupRow) groupRow.hidden = visibleInGroup === 0;
      };
      for (const row of dsTable.querySelectorAll("tbody tr")) {
        if (row.classList.contains("group")) {
          flushGroup();
          groupRow = row;
          currentGroup = row.textContent.trim();
          visibleInGroup = 0;
          continue;
        }
        const matchGroup = !activeGroup || currentGroup === activeGroup;
        const matchText = !q || row.textContent.toLowerCase().includes(q);
        const show = matchGroup && matchText;
        row.hidden = !show;
        if (show) visibleInGroup++;
      }
      flushGroup();
    }

    input.addEventListener("input", applyFilter);
    scroll.parentNode.insertBefore(toolbar, scroll);
  }

  function enhanceDataset(main) {
    const h1 = main.querySelector("h1");
    const lede = main.querySelector("p.lede");
    if (!h1 || !lede || main.querySelector(".lede-box")) return;

    const dsName = h1.querySelector("code")?.textContent?.trim() || "";
    if (!h1.parentElement.classList.contains("ds-head-row")) {
      const row = document.createElement("div");
      row.className = "ds-head-row";
      h1.parentNode.insertBefore(row, h1);
      row.appendChild(h1);
      const a = document.createElement("a");
      a.className = "studio-cta";
      a.href = dsName ? `/explore?dataset=${encodeURIComponent(dsName)}` : "/explore";
      a.textContent = tr("在研究探索台中分析 →", "Analyze in Studio →");
      row.appendChild(a);
    }

    const raw = lede.textContent || "";
    const esc = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    const formatted = esc(raw).replace(/`([^`]+)`/g, "<code>$1</code>");
    const box = document.createElement("div");
    const long = raw.length > 240;
    box.className = "lede-box" + (long ? " collapsed" : "");
    box.innerHTML = `<p class="lede-text">${formatted}</p>`;
    if (long) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "lede-toggle";
      const updateLabel = () => {
        btn.textContent = box.classList.contains("collapsed")
          ? tr("展开完整口径说明 ▾", "Read full methodology ▾")
          : tr("收起说明 ▴", "Hide methodology ▴");
      };
      updateLabel();
      btn.addEventListener("click", () => {
        box.classList.toggle("collapsed");
        updateLabel();
      });
      box.appendChild(btn);
    }
    lede.replaceWith(box);
  }

  function enhance() {
    upgradeHeader();
    const main = document.getElementById("main");
    if (!main) return;
    const h = location.hash.replace(/^#/, "") || "/";
    if (h === "/" || h === "") enhanceOverview(main);
    else if (h.startsWith("/dataset/")) enhanceDataset(main);
  }

  const main = document.getElementById("main");
  const meta = document.getElementById("meta");
  const observer = new MutationObserver(() => enhance());
  if (main) observer.observe(main, { childList: true });
  if (meta) observer.observe(meta, { childList: true, characterData: true, subtree: true });
  upgradeHeader();
  enhance();
})();
