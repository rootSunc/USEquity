/* Same language and theme preferences as the Core console. No external resources. */
"use strict";

(() => {
  const main = document.getElementById("main");
  main.classList.add("ops");
  main.closest(".viz-root").classList.add("ops-page");
  const language = document.getElementById("lang");
  const urlParams = new URLSearchParams(location.search);
  const urlLang = urlParams.get("lang");
  const saved = localStorage.getItem("lake-console-lang");
  let zh = urlLang ? urlLang === "zh" : saved ? saved === "zh" : navigator.languages.some(l => l.startsWith("zh"));
  let data;
  let loading = false;
  let loadFailed = false;
  const tr = (cn, en) => zh ? cn : en;
  const esc = value => String(value ?? "–").replace(/[&<>"']/g, c =>
    ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
  // The API emits New York offsets, including across daylight-saving transitions.
  const day = stamp => stamp.slice(0, 10);
  const clock = stamp => stamp.slice(11, 16);
  const when = stamp => stamp ? esc(day(stamp) + " " + clock(stamp)) : "–";
  const finished = run => tr("结束 ", "Finished ") +
    (day(run.started) === day(run.finished) ? clock(run.finished) : when(run.finished));
  const help = topic => `/docs/operations/troubleshooting/#${topic}`;
  const label = key => ({
    active: tr("已启用", "Active"), inactive: tr("未启用", "Inactive"),
    not_installed: tr("未安装", "Not installed"), unknown: tr("待确认", "Unknown"),
    missing: tr("暂无报告", "No report"), unreadable: tr("无法读取", "Unreadable"),
    covered: tr("已覆盖", "Covered"), gap: tr("有缺口", "Gap"),
    pending_sync: tr("待同步", "Awaiting sync"),
    lost: tr("已标丢失", "Marked lost"), empty: tr("空答复", "Empty response"),
    partial: tr("部分缺失", "Incomplete"), unverified: tr("待核对市场范围", "Unverified universe"),
    blocked: tr("输入不全", "Blocked"), not_due: tr("未到期", "Not due"),
    current: tr("快照一致", "Current"), stale: tr("报告过期", "Stale"),
    warnings: tr("有警告", "Warnings"),
    success: tr("成功", "Success"), failed: tr("失败", "Failed"),
    degraded: tr("部分完成", "Degraded"), interrupted: tr("中断", "Interrupted"),
    running: tr("运行中", "Running"), queued: tr("排队中", "Queued"),
    cancelled: tr("已取消", "Cancelled"), rejected: tr("未启动", "Rejected"),
    clear: tr("无差异", "Clear"), alert: tr("有差异", "Alert"),
    incomplete: tr("未完成", "Incomplete"), done: tr("已结束", "Finished"),
  })[key] || tr("待确认", "Unknown");
  const tone = key => {
    if (["covered", "success", "active", "current", "clear"].includes(key)) return "ok";
    if (["failed", "interrupted", "rejected"].includes(key)) return "fail";
    if (["running", "queued", "pending_sync", "not_due", "missing", "not_installed", "done"].includes(key)) return "info";
    return "warn";
  };
  const paths = {
    refresh: "M20 5v6h-6 M20 11a8 8 0 1 0-2 7",
    calendar: "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM7 3v4m10-4v4M3 10h18M7 15h2m4 0h2",
    snapshot: "m12 3 10 5-10 5L2 8ZM2 12l10 5 10-5M2 16l10 5 10-5",
    history: "M3 5v5h5m-5 0a9 9 0 1 1 2 8M12 7v5l3 2",
    clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2",
    queue: "M4 5h16M4 10h16M4 15h8m-8 5h8m4-2 2 2 4-5",
    daily_bars: "M6 3v3m0 9v4M4 6h4v9H4ZM17 5v5m0 7v4m-2-11h4v7h-4Z",
    official_closes: "M3 19V5m0 14h18M6 14l5-5 4 3 6-7",
    short_volume: "M4 20v-7h3v7zm7 0V4h3v16zm7 0V9h3v11z",
    filings: "M5 3h9l5 5v13H5ZM14 3v6h5M9 13h6m-6 4h6",
    checks: "M12 2 4 5v6q0 7 8 11 8-4 8-11V5ZM8.5 12l2.5 2.5 5-5",
    compare: "M3 8h17l-4-4M21 16H4l4 4",
    arrow: "M4 12h16m-6-6 6 6-6 6",
    warn: "M10 5q2-4 4 0l8 14q1 2-2 2H4q-3 0-2-2ZM12 10v4m0 3v.2",
    fail: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM9 9l6 6m0-6-6 6",
    ok: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM8 12l3 3 5-6",
    info: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5m0-9v.2",
    moon: "M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z",
    sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1",
  };
  const icon = key => `<svg class="glyph" aria-hidden="true" width="20" height="20" viewBox="0 0 24 24"
    fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
    <path d="${paths[key]}"/></svg>`;
  const badge = (text, kind) => `<span class="status ${kind}">${esc(text)}</span>`;
  const row = (title, detail, state, symbol) => `<div class="ops-row">
    ${symbol ? `<span class="row-icon">${icon(symbol)}</span>` : ""}<div>${title}
    <small>${detail}</small></div>${badge(label(state), tone(state))}</div>`;
  const jobState = job => job.state !== "done" || job.exit == null ? job.state :
    job.exit === 0 ? "success" : job.exit === 2 ? "degraded" : "failed";
  const runLabel = run => !run.repaired ? label(run.state) : run.state === "failed" ?
    tr("同步失败，已修复", "Sync failed, now repaired") : tr("同步不完整，已修复", "Incomplete sync, now repaired");
  const runTone = run => run.repaired ? "ok" : tone(run.state);
  const runLink = (run, text) => `<a href="/#/runs/${encodeURIComponent(run.id)}">${esc(text)}</a>`;
  const names = () => ({
    daily_bars: tr("日线", "Daily bars"), official_closes: tr("官方收盘", "Official closes"),
    corporate_actions: tr("公司行动刷新", "Corporate actions refresh"),
    short_volume: tr("场外卖空量", "FINRA short volume"), filings: tr("SEC 日索引", "SEC index")
  });
  const topics = {daily_bars:"bars", official_closes:"bars", short_volume:"short-volume", filings:"sec"};
  const action = topic => ({
    calendar: tr("排查交易日历", "Check the calendar"),
    "short-volume": tr("排查卖空量缺口", "Check the FINRA file"),
    "cross-source": tr("如何复核差异", "Review discrepancies"),
    network: tr("查看重试规则", "Read the retry rules"),
    check: tr("核对检查快照", "Compare snapshots"),
    run: tr("排查同步结果", "Interpret sync results"),
    schedule: tr("检查调度", "Check the timer"),
    sources: tr("检查数据源", "Check sources"),
  })[topic] || tr("查看排障指南", "Open troubleshooting guide");

  function headline(d) {
    const {queue, claims, timer, check, readiness: r} = d;
    const run = d.runs?.[0];
    const latest = queue?.attempts[0];
    if (d.changed) return ["info", tr("读取期间快照已变化，请刷新", "Snapshot changed during this read. Refresh to compare."), "check"];
    if (!queue || claims.unreadable) return ["warn", tr("调度或任务记录无法读取", "Could not read the schedule or job records"), "schedule"];
    if (claims.waiting) return ["warn", claims.waiting === "sleep" ?
      tr("等待电脑唤醒", "Waiting for wake") : tr("等待域名解析恢复", "Waiting for DNS recovery"), "network"];
    if (claims.retry_at) return ["info", tr("最早可在 ", "Network retry eligible from ") + clock(claims.retry_at) + tr(" 重试", ""), "network"];
    if (check.state === "running") return ["info", tr("正在执行全湖检查", "Whole-lake check in progress"), "check"];
    if (queue.active.length || run?.state === "running") return ["info", tr("写入尚未结束", "Write activity in progress"), "queue"];
    if (!d.runs) return ["warn", tr("无法读取同步记录", "Sync history unavailable"), "run"];
    if (claims.attempt && !latest)
      return ["warn", tr("已领取今日同步，尚未看到入队记录", "Daily sync claimed with no queue record yet"), "schedule"];
    if (latest && !latest.repaired && ["failed", "cancelled", "interrupted", "rejected"].includes(jobState(latest)))
      return ["fail", tr("定时同步未成功", "Scheduled sync did not succeed"), "run"];
    if (run && !run.repaired && ["failed", "interrupted"].includes(run.state))
      return ["fail", tr("最近一次同步未成功", "Latest sync did not succeed"), "run"];
    if (check.state === "current" && check.failures)
      return ["fail", tr("当前快照未通过全湖检查", "The current snapshot failed its whole-lake check"), "check"];
    if (check.state === "interrupted")
      return ["fail", tr("自动全湖检查中断", "Automatic whole-lake check interrupted"), "check"];
    const scheduled = timer.state === "active" && timer.at;
    if (scheduled && clock(d.now) >= timer.at && !latest && !claims.attempt)
      return ["warn", tr("已过调度时间，未见今日定时任务", "Past the scheduled time with no daily job"), "schedule"];
    if (!r.calendar_through || r.calendar_through < d.target)
      return ["warn", tr("交易日历尚未覆盖目标交易日", "Calendar does not reach the target session"), "calendar"];
    if (!r.sources_known) return ["warn", tr("无法读取来源设置", "Source settings unavailable"), "sources"];
    for (const [name, table] of Object.entries(r.tables)) {
      if (table.pending_sync) continue;
      if (name === "short_volume" && table.source && table.state === "gap")
        return ["warn", tr("场外卖空量缺少 ", "Missing FINRA short volume for ") + d.target, topics[name]];
      if (table.source && table.state !== "covered")
        return ["warn", names()[name] + " · " + label(table.state), topics[name]];
    }
    if ((run?.state === "degraded" && !run.repaired) || (latest && !latest.repaired && jobState(latest) === "degraded"))
      return ["warn", tr("同步有未完成的步骤", "Some sync steps remain incomplete"), "run"];
    if (timer.state === "inactive" || timer.state === "unknown")
      return ["warn", tr("请核对每日定时器状态", "Check the daily timer"), "schedule"];
    if (Object.values(r.tables).some(table => !table.source))
      return ["info", tr("部分数据集没有可用来源", "Some datasets have no available source"), "sources"];
    if (check.state === "current" && check.warnings)
      return ["warn", tr("全湖检查有待复核项", "Review the whole-lake check"), "check"];
    if (Object.values(r.tables).some(table => table.pending_sync)) {
      if (run?.repaired) return ["ok", runLabel(run), "repairs"];
      return ["info", tr("等待下一次定时同步", "Awaiting the next scheduled sync"), "schedule"];
    }
    if (check.state !== "current") return ["warn", tr("当前快照缺少全湖检查", "Current snapshot needs a check"), "check"];
    if (["alert", "incomplete"].includes(d.monitor.state))
      return ["warn", tr("最近一次跨源核对需要复核", "Review the latest cross-source check"), "cross-source"];
    if (!run) return ["info", tr("尚无同步记录", "No sync recorded"), "schedule"];
    if (run.repaired) return ["ok", runLabel(run), "repairs"];
    return ["ok", tr("目标数据已覆盖，当前快照已检查", "Target data covered and snapshot checked"), "check"];
  }

  const warningCount = n => n + tr(" 警告", n === 1 ? " warning" : " warnings");
  const sourceNames = {alpaca: "Alpaca", finra: "FINRA", sec: "SEC", massive: "Massive"};
  function progress(d) {
    const {claims, timer, queue, monitor} = d;
    const items = [];
    function event(stamp, title, detail, kind) {
      const at = stamp ? clock(stamp) : "–";
      items.push({order: stamp ? Date.parse(stamp) : 0, html:
        `<div class="ops-event"><time>${esc(at)}</time><span class="marker ${kind}"></span>
        <div>${esc(title)}<small>${esc(detail)}</small></div></div>`});
    }
    const daily = tr("每日定时器", "Daily timer") + (timer.at ? " · " + timer.at : "");

    for (const [i, job] of [...(queue?.attempts || [])].reverse().entries()) {
      const sync = d.runs?.find(run => run.id === job.sync_id);
      const state = sync?.state ?? jobState(job);
      const result = sync ?? job;
      const attempt = tr("第 ", "Attempt ") + (i + 1) + tr(" 次尝试", "");
      event(job.created, tr("定时同步入队", "Scheduled sync queued"),
        result.finished ? attempt : attempt + " · " + label(state), result.finished ? "info" : tone(state));
      if (result.finished) {
        const exit = result.exit == null ? "" : tr(" · 退出码 ", " · exit ") + result.exit;
        event(result.finished, tr("定时同步", "Scheduled sync") + " · " + label(state), attempt + exit, tone(state));
      }
    }
    if (claims.attempt && !queue?.attempts.length) {
      event(null, tr("已领取日更", "Daily sync claimed"), tr("尝试次数 ", "Attempt ") + claims.attempt, "info");
    }
    if (claims.waiting) event(claims.since, tr("暂缓入队", "Queueing deferred"),
      claims.waiting === "sleep" ? tr("等待唤醒", "Sleeping") : tr("等待域名解析", "Waiting for DNS"), "warn");
    if (claims.retry_at) event(claims.retry_at, tr("最早可重试时间", "Earliest retry"),
      tr("由定时器重新检查网络", "The timer checks connectivity again"), "info");
    for (const run of d.runs || []) {
      for (const repair of run.repairs || []) {
        if (!repair.finished || day(repair.finished) !== day(d.now)) continue;
        const state = repairState(repair);
        event(repair.finished, tr("修复", "Repair") + " · " + label(state),
          tr("原始同步 ", "Original sync ") + when(run.started), tone(state));
      }
    }
    if (monitor.finished && day(monitor.finished) === day(d.now))
      event(monitor.finished, tr("跨源核对", "Cross-source check") + " · " + label(monitor.state),
        tr("独立任务 · ", "Independent job · ") + monitor.day, tone(monitor.state));
    if (d.check.at && day(d.check.at) === day(d.now))
      event(d.check.at, tr("全湖检查", "Whole-lake check") + " · #" + d.check.snapshot,
        d.check.failures + tr(" 失败 · ", " failed · ") + warningCount(d.check.warnings),
        d.check.failures ? "fail" : d.check.warnings ? "warn" : "ok");
    const count = queue ? queue.active.length : "–";
    const timeline = items.sort((a, b) => a.order - b.order).map(item => item.html).join("");
    const jobs = queue?.active.map(job => row(`<code>useq ${esc(job.command)}</code>`,
      when(job.created) + (job.scheduled ? tr(" · 定时", " · scheduled") : tr(" · 手动", " · manual")), job.state)).join("");
    return `<div class="schedule-line">${icon("clock")}${esc(daily)}${badge(label(timer.state), tone(timer.state))}</div>
      ${timeline ? `<div class="timeline">${timeline}</div>` : ""}
      <div class="schedule-line">${icon("queue")}${tr("写入队列", "Write queue")}<span class="count">${count}</span></div>
      ${jobs || `<small class="queue-empty">${queue ? tr("暂无排队或运行中的写入", "No active writers") : label("unreadable")}</small>`}
      <div class="schedule-footer"><a href="${help("schedule")}">${tr("调度排查", "Timer help")}${icon("arrow")}</a>
        <a href="${help("network")}">${tr("重试规则", "Retry rules")}${icon("arrow")}</a></div>`;
  }

  function closeReviews(check) {
    if (!check.reviews?.length) return "";
    const items = check.reviews;
    const pending = items.filter(item => item.state === "changed").length;
    const open = main.querySelector("#close-reviews")?.open;
    const state = check.state !== "current" ? badge(tr("上次检查结果", "Previous check"), "info") :
      pending ? badge(tr(pending + " 条待复核", pending + " to revisit"), "warn") :
      badge(tr("已核实，保留末笔价", "Verified · last sale retained"), "ok");
    const changeNames = {
      daily:tr("日线", "daily bar"), marker:tr("回放选价", "replayed close"),
      prints:tr("收盘逐笔", "closing prints"), reference:tr("参照日线", "reference bar"),
      published:tr("官方收盘记录", "published close"), listing:tr("上市交易所", "listing venue")
    };
    const seconds = stamp => esc(stamp.slice(11, 19));
    const price = value => value == null ? "–" : "$" + esc(value);
    function entry(item) {
      const changed = item.state === "changed";
      const names = item.changed.map(key => changeNames[key]).join(tr("、", ", "));
      const warning = changed ? `<p class="review-change">${tr("数据已变，需重新核实", "Changed since review")} · ${names}<br>
        ${tr("当前日线", "Current bar")} ${price(item.current_close)} · ${tr("当前回放", "Current replay")} ${price(item.current_marker)}</p>` : "";
      return `<article>
        <div class="review-title"><strong>${esc(item.symbol)}</strong> ${esc(item.date)}
          ${badge(changed ? tr("待复核", "Review needed") : tr("已核实", "Verified"), changed ? "warn" : "ok")}
        </div>${warning}
        <div class="review-prices">
          <div>${tr("核实保留的末笔价", "Retained last sale")}<b>${price(item.last)}</b>
            <small>${seconds(item.last_sale_at)} · ${esc(item.last_sale_venue)} · ${esc(item.last_sale_size.toLocaleString("en-US"))} ${tr("股", "shares")}</small></div>
          <div>${item.listing === "XNAS" ? "Nasdaq" : esc(item.listing)} ${tr("收盘标记 M", "close marker M")}<b>${price(item.marker)}</b>
            <small>${seconds(item.marker_at)} · ${esc(item.venue)} · ${esc(item.quantity)} ${tr("股", "shares")}</small></div>
        </div>
        <p>${tr("Alpaca 与 Massive 的未复权日线均为 ", "Alpaca and Massive unadjusted daily closes both show ")}${price(item.reference)}${tr("，", ". ")}${esc(item.minutes)}${tr(" 根分钟线的收盘价逐一吻合。", " minute closes agree.")}</p>
        <p>${tr("收盘标记的价格和数量与上市地 ", "The marker matches the price and size of the listing venue’s ")}${seconds(item.odd_lot_at)}${tr(" 的最后一笔零股成交一致。未见收盘竞价或更正标记。", " odd lot. No closing auction or correction was found.")}</p>
        <small>${tr("核实于 ", "Reviewed ")}${when(item.reviewed_at)} · #${esc(item.snapshot)}</small>
      </article>`;
    }
    return `<details id="close-reviews"${open ? " open" : ""}>
      <summary><span>${tr("收盘价核实依据", "Closing price evidence")} · ${items.length}</span>${state}</summary>
      <small>${tr("以下为核实时的记录，时间均为纽约时间。", "Evidence at review time. All times are New York time.")}</small>
      ${items.map(entry).join("")}
      <small class="review-note">${tr("核实的是保留末笔价的依据。未能用 Massive 逐笔或 Nasdaq 历史官方价独立确认收盘标记。相关数据变化时，全湖检查将重新告警。", "The review supports retaining the last sale. Massive trades and the Nasdaq historical official close were unavailable for independent confirmation. A change to the evidence triggers a new alert.")}</small>
    </details>`;
  }

  function readiness(d) {
    const r = d.readiness;
    let html = "";
    for (const [name, item] of Object.entries(r.tables)) {
      const notes = [!r.sources_known ? tr("来源设置无法读取", "Source settings unavailable") :
        item.source ? esc(sourceNames[item.source] || item.source) : tr("无可用来源", "No available source")];
      if (name === "filings") {
        if (item.through) notes.push(tr("已核至 ", "Through ") + esc(item.through));
        notes.push(tr("目标 ", "Due ") + esc(item.expected));
        if (item.includes_facts) notes.push(tr("含财务事实", "Includes facts"));
      } else {
        if (name === "daily_bars" && r.missing_symbols) notes.push(tr("缺少代码 ", "Missing symbols ") + r.missing_symbols);
        if (item.older_gaps) notes.push(tr("历史缺口 ", "Older gaps ") + item.older_gaps);
        if (item.lost) notes.push(tr("已标丢失 ", "Marked lost ") + item.lost);
      }
      const guide = item.source ? topics[name] : "sources";
      if (!item.pending_sync) notes.push(`<a href="${help(guide)}">${tr("排查", "Help")}</a>`);
      html += row(`<a href="/#/dataset/${name}">${names()[name]}</a>`,
        notes.join(" · "), item.pending_sync ? "pending_sync" : item.state, name);
    }
    const tables = Object.values(r.tables);
    const covered = tables.filter(table => table.state === "covered" && !table.pending_sync).length;
    const segments = tables.map((_, i) => `<i class="${i < covered ? "filled" : ""}"></i>`).join("");
    return `<div class="panel-title"><h2>${tr("数据就绪", "Data readiness")}</h2>
      <span class="coverage"><span aria-hidden="true">${segments}</span>
      ${covered} / ${tables.length} ${tr("已覆盖", "covered")}</span></div>${html}`;
  }

  function checksPanel(d) {
    const {check: c, monitor: m} = d;
    const checks = [tr("当前 #", "Current #") + esc(d.snapshot)];
    if (c.snapshot != null) {
      checks.push(tr("已查 #", "Checked #") + esc(c.snapshot), when(c.at),
        esc(c.failures) + tr(" 失败", " failed"), warningCount(c.warnings));
    }
    const pending = new Map();
    for (const [name, date] of Object.entries(c.pending_sync || {})) {
      if (!pending.has(date)) pending.set(date, []);
      pending.get(date).push(esc(names()[name]));
    }
    const details = [...pending].map(([date, items]) =>
      `<span class="ops-pending">${esc(date)} · ${items.join(zh ? "、" : ", ")}</span>`
    ).join("");
    const verdict = c.state !== "current" ? c.state : c.failures ? "failed" :
      c.warnings ? "warnings" : pending.size ? "pending_sync" : "current";
    let html = row(`<a href="/#/checks">${tr("全湖检查", "Whole-lake check")}</a>`,
      checks.join(" · ") + ` · <a href="${help("check")}">${tr("排查", "Help")}</a>` +
      (details ? `<span class="ops-pending">${tr("检查时待同步", "Awaiting sync at check time")}</span>${details}` : ""), verdict, "checks");
    html += closeReviews(c);
    const title = tr("最近一次跨源核对", "Latest cross-source check");
    const stamp = m.day ? esc(m.day) + " · " + when(m.finished) : tr("独立可选任务", "Optional independent job");
    if (m.state === "alert") {
      html += `<div class="ops-row"><span class="row-icon">${icon("compare")}</span><div>${title}<small>${stamp}
        · <a href="${help("cross-source")}">${tr("排查", "Help")}</a></small></div>
        <button id="show-diff" aria-controls="diff" aria-expanded="${expanded}">
        ${badge(label(m.state), "warn")} <span id="diff-action">${diffAction()}</span></button></div>`;
    } else {
      html += row(`<a href="${help("cross-source")}">${title}</a>`, stamp, m.state, "compare");
    }
    return html;
  }

  let expanded = false, report = null, category = "prices", query = "", field = "", page = 0;
  const pageSize = 12;
  const diffAction = () => expanded ? tr("收起明细 ▴", "Hide details ▴") : tr("展开明细 ▾", "Show details ▾");
  const priceNames = () => ({
    open:tr("开盘", "Open"), high:tr("最高", "High"), low:tr("最低", "Low"), last:tr("末笔", "Last sale")
  });
  const number = value => value.toLocaleString("en-US", {maximumFractionDigits: 9});
  const signed = value => (value > 0 ? "+" : "") + number(value);
  const symbolCount = rows => new Set(rows.map(r => r.symbol)).size;

  async function toggleDetails() {
    expanded = !expanded;
    const button = main.querySelector("#show-diff");
    button.setAttribute("aria-expanded", expanded);
    main.querySelector("#diff-action").textContent = diffAction();
    drawDetails();
    if (expanded) main.querySelector("#diff").scrollIntoView({block:"start"});
    if (!expanded || report) return;
    const source = data.monitor;
    let result;
    try {
      const response = await fetch("/api/ops/cross-source", {cache:"no-store"});
      if (response.ok) result = await response.json();
    } catch { /* Report availability is independent of the status request. */ }
    if (source !== data?.monitor) return;
    report = result || {state:"unreadable"};
    if (report.state === "alert") {
      if (report.day !== source.day || report.finished !== source.finished) report = {state:"changed"};
      else category = report.prices.length ? "prices" : report.volume.length ? "volume" : "issues";
    }
    drawDetails();
    if (expanded) main.querySelector("#diff").scrollIntoView({block:"start"});
  }

  function drawDetails() {
    const panel = main.querySelector("#diff");
    if (!panel) return;
    panel.hidden = !expanded;
    if (!expanded) return;
    if (!report || report.state !== "alert") {
      panel.textContent = !report ? tr("正在读取差异明细…", "Reading details…") :
        ["missing", "unreadable"].includes(report.state) ?
          tr("无法读取对应日期的明细，请检查本地跨源报告。", "Cannot read the dated report. Check the local monitor files.") :
          tr("核对报告已更新，请刷新运维页。", "The monitor report changed. Refresh Operations.");
      return;
    }
    const search = tr("搜索证券代码", "Search symbol");
    panel.innerHTML = `<div class="ops-links"><h2>${tr("差异明细", "Discrepancies")} · ${esc(report.day)}
      <span class="muted"> · ${tr("核对快照", "Snapshot")} #${esc(report.snapshot)}</span></h2>
      <input type="search" id="diff-search" aria-label="${search}" placeholder="${search}" value="${esc(query)}"></div>
      <div id="diff-tabs" class="diff-controls"></div><div id="diff-body"></div>`;
    drawRows();
  }

  function drawRows() {
    const {prices, volume, issues} = report;
    const groups = {prices: tr("日线价格", "Daily prices"), volume: tr("15:42 成交", "15:42 trades")};
    if (issues.length) groups.issues = tr("其他异常", "Other issues");
    const matches = r => r.symbol.includes(query.trim().toUpperCase());
    const controls = (items, name, selected) => Object.entries(items).map(([key, text]) =>
      `<button data-${name}="${key}" aria-pressed="${selected === key}">${esc(text)}</button>`).join("");
    for (const key of Object.keys(groups)) {
      groups[key] += " · " + number(symbolCount(report[key].filter(matches)));
    }
    main.querySelector("#diff-tabs").innerHTML = controls(groups, "category", category);
    let rows = report[category].filter(matches);
    let columns, cells, note, filters = "";
    if (category === "prices") {
      const names = priceNames();
      const options = {"": tr("全部字段", "All fields") + " " + number(rows.length)};
      for (const [k, title] of Object.entries(names))
        options[k] = title + " " + number(rows.filter(r => r.field === k).length);
      filters = `<div class="diff-controls">${controls(options, "field", field)}</div>`;
      if (field) rows = rows.filter(r => r.field === field);
      note = tr(`核对 ${number(report.price_compared)} 个代码。价差为 Alpaca 减 Massive（美元）。末笔为最后成交价。首次匹配为 Massive 日线值首次出现在同字段的纽约时间。`,
        `${number(report.price_compared)} symbols compared. Delta is Alpaca minus Massive (USD). First match is the first regular minute matching the same Massive daily field, in New York time.`);
      columns = [tr("字段", "Field"), "Alpaca", "Massive", tr("价差", "Delta"), tr("首次匹配", "First match")];
      cells = r => [names[r.field], number(r.primary), number(r.reference), signed(r.delta), r.minute || "–"];
    } else if (category === "volume") {
      note = report.volume_compared == null ? tr("提前收盘，跳过 15:42 核对。", "Early close. No 15:42 check.") :
        tr(`核对 ${number(report.volume_compared)} 个代码。差额为 Alpaca SIP 逐笔汇总减去纽约时间 15:42 的一分钟线。`,
          `${number(report.volume_compared)} symbols compared. Delta is eligible Alpaca SIP trades minus the 15:42 New York minute bar.`);
      columns = [tr("分钟线股数", "Bar shares"), tr("逐笔股数", "SIP shares"), tr("股数差", "Δ shares"),
        tr("分钟线笔数", "Bar trades"), tr("逐笔笔数", "SIP trades"), tr("笔数差", "Δ trades")];
      cells = r => [number(r.bar_volume), number(r.bar_volume + r.volume_delta), signed(r.volume_delta),
        number(r.bar_trades), number(r.bar_trades + r.trade_delta), signed(r.trade_delta)];
    } else {
      const reasons = {
        missing_flags: tr("日线缺少差异标记", "Missing daily price flag"),
        stale_flags: tr("日线差异标记已失效", "Stale daily price flag"),
        eligible_without_bar: tr("15:42 有合格成交但无分钟线", "Eligible trades without a 15:42 bar"),
        ohlc_mismatch: tr("15:42 分钟价格不一致", "15:42 OHLC mismatch")
      };
      note = tr("该报告仅记录了以下异常的代码和类型。", "The report records these issues by symbol and type.");
      columns = [tr("异常类型", "Issue")];
      cells = r => [reasons[r.kind]];
    }
    const start = page * pageSize;
    const body = rows.slice(start, start + pageSize).map(r =>
      `<tr><th scope="row">${esc(r.symbol)}</th>${cells(r).map(x => `<td>${esc(x)}</td>`).join("")}</tr>`).join("");
    main.querySelector("#diff-body").innerHTML = `<small>${esc(note)}</small>${filters}` + (rows.length ?
      `<div class="scroll"><table><thead><tr><th>${tr("代码", "Symbol")}</th>${columns.map(x => `<th>${x}</th>`).join("")}</tr></thead>
      <tbody>${body}</tbody></table></div><div class="diff-controls pager">
      <span aria-live="polite">${number(start + 1)}–${number(Math.min(start + pageSize, rows.length))} / ${number(rows.length)}</span>
      <button data-step="-1" ${!page ? "disabled" : ""}>${tr("上一页", "Previous")}</button>
      <button data-step="1" ${start + pageSize >= rows.length ? "disabled" : ""}>${tr("下一页", "Next")}</button></div>` :
      `<p role="status">${tr("没有符合条件的差异", "No matching discrepancies")}</p>`);
  }

  const repairState = repair => repair.state === "success" && !repair.complete ? "incomplete" : repair.state;

  function repairs(run) {
    if (!run?.repairs?.length) return "";
    const stepNames = {
      "daily bars": tr("日线", "Daily bars"), "official closes": tr("官方收盘", "Official closes"),
      "short volume": tr("场外卖空量", "FINRA short volume"), "sec": tr("SEC 申报及财务事实", "SEC filings and facts"),
      "cover pages": tr("申报封面", "Cover pages"), "insider transactions": tr("内部人交易", "Insider transactions"),
      "institutional holdings": tr("机构持仓", "Institutional holdings"), "fails to deliver": tr("交割失败数据", "Fails to deliver"),
      "short interest": tr("空头持仓", "Short interest")
    };
    const rows = run.repairs.map(repair => {
      const period = when(repair.started) + (repair.finished ? " – " +
        (day(repair.started) === day(repair.finished) ? clock(repair.finished) : when(repair.finished)) : "");
      const steps = repair.steps.map(name => esc(stepNames[name] || name)).join(tr("、", ", "));
      const details = [];
      if (repair.dates.length) details.push(tr("数据日期 ", "Data date ") + esc(repair.dates.join(", ")));
      if (repair.snapshot != null)
        details.push(tr("快照 ", "Snapshot ") + (repair.base != null ? "#" + esc(repair.base) + " → " : "") + "#" + esc(repair.snapshot));
      if (repair.exit != null) details.push(tr("退出码 ", "Exit ") + esc(repair.exit));
      const state = repairState(repair);
      return `<div class="ops-repair">
        <div class="ops-links">${runLink(repair, period + " ↗")}${badge(label(state), tone(state))}</div>
        ${steps ? `<div>${steps}</div>` : ""}<small>${details.join(" · ")}</small></div>`;
    }).join("");
    const original = tr("原始同步", "Original sync") +
      (run.exit != null ? tr(" · 退出码 ", " · exit ") + run.exit : "");
    return `<section class="ops-repairs" id="repairs-${esc(run.id)}">
      <div class="ops-links"><h2>${tr("修复详情", "Repair details")} · ${run.repairs.length}</h2>
        ${runLink(run, original + " ↗")}</div>${rows}</section>`;
  }

  function history(d) {
    if (!d.runs?.length) return `<div class="history-empty">${icon("history")}
      ${d.runs ? tr("尚无同步记录", "No sync recorded") : label("unreadable")}</div>`;
    return d.runs.map((run, index) => {
      const detail = [];
      if (run.finished) detail.push(finished(run));
      if (run.exit != null) detail.push((run.repaired ? tr("原退出码 ", "Original exit ") : tr("退出码 ", "Exit ")) + esc(run.exit));
      if (run.missing && !run.repaired) detail.push(esc(run.missing) + tr(" 天待补", run.missing === 1 ? " missing day" : " missing days"));
      if (run.failed && !run.repaired) detail.push(esc(run.failed) + tr(" 个失败步骤", run.failed === 1 ? " failed step" : " failed steps"));
      const linked = run.repairs?.length;
      const title = tr("修复详情", "Repair details") + " · " + linked;
      if (linked && index === 0) detail.push(`<a href="#repairs-${encodeURIComponent(run.id)}">${title}</a>`);
      return `<div class="ops-row"><div>${runLink(run, when(run.started))}
        <small>${detail.join(" · ")}</small></div>${badge(runLabel(run), runTone(run))}</div>` +
        (linked && index > 0 ? `<details><summary>${title}</summary>${repairs(run)}</details>` : "");
    }).join("");
  }

  function render() {
    document.title = tr("运维", "Operations") + " · USEquity";
    document.documentElement.lang = zh ? "zh-CN" : "en";
    language.textContent = tr("EN", "中文");
    language.setAttribute("aria-label", tr("Switch to English", "切换到中文"));
    themeButton.setAttribute("aria-label", tr("切换主题", "Toggle theme"));
    const docs = document.getElementById("docs");
    document.querySelectorAll("[data-zh]").forEach(el => { el.textContent = tr(el.dataset.zh, el.dataset.en); });
    const refresh = `<button id="refresh" type="button" ${loading ? "disabled" : ""}>
      ${icon("refresh")}${loading ? tr("刷新中", "Refreshing") : tr("刷新", "Refresh")}</button>`;
    const heading = `<div class="ops-heading"><h1>${tr("今日运维", "Operations")}</h1>
      ${data ? `<span class="clock">${icon("clock")}${tr("纽约时间", "New York")} · ${when(data.now)}</span>` : ""}${refresh}</div>`;
    const error = loadFailed ? `<p role="alert">${data ?
      tr("刷新失败，以下仍为上次读取的状态。", "Refresh failed. Showing the last available status.") :
      tr("无法读取当前状态。请用 useq status 核对。", "Could not read the lake. Try useq status.")}</p>` : "";
    if (!data) {
      main.innerHTML = heading + (loading ? tr("正在读取本地状态…", "Reading local state…") : error);
      return;
    }
    const d = data;
    const [kind, title, topic] = headline(d);
    const latest = d.runs?.[0];
    const recovered = topic === "repairs";
    const showRunbook = kind === "ok" && docs;
    const destination = recovered ? "#repairs-" + encodeURIComponent(latest.id) :
      showRunbook ? docs.pathname + "operations/runbook/" : help(topic);
    const prompt = recovered ? tr("查看修复详情", "View repairs") :
      showRunbook ? tr("阅读日更指南", "Read the daily guide") : action(topic);
    const outcome = latest ? runLink(latest, runLabel(latest)) :
      d.runs ? tr("尚无同步记录", "No sync recorded") : label("unreadable");
    let subline = tr("日历已结算至 ", "Last settled session in lake ") + esc(d.readiness.calendar_through);
    if (recovered) {
      const done = latest.repairs.filter(r => r.complete);
      const dates = [...new Set(done.flatMap(r => r.dates))].sort();
      const scope = dates.length === 1 ? tr("数据日期 ", "Data date ") + esc(dates[0]) + " · " : "";
      subline = scope + tr("修复完成于 ", "Repaired at ") + when(done.at(-1).finished);
    }
    const metric = (key, name, value) => `<div><dt>${icon(key)}${name}</dt><dd>${value}</dd></div>`;
    main.innerHTML = heading + error + `
      <section class="ops-overview card">
        <div class="ops-summary ${kind}">${icon(kind)}
          <div><h2>${esc(title)}</h2><small>${subline}</small></div>
          <a class="guide-link" href="${destination}">${prompt}${icon("arrow")}</a>
        </div>
        <dl class="metrics">
          ${metric("calendar", tr("目标交易日", "Target session"), esc(d.target))}
          ${metric("snapshot", tr("当前快照", "Current snapshot"), d.snapshot == null ? "–" : "#" + esc(d.snapshot))}
          ${metric("history", tr("最近同步", "Latest sync"), `<span class="sync-state ${latest ? runTone(latest) : "muted"}">${outcome}</span>
            ${latest ? `<small>${esc(day(latest.started))}</small>` : ""}`)}
          ${metric("queue", tr("写入队列", "Write queue"), d.queue ?
            `${d.queue.active.length} <small>${tr("运行或排队", "active or queued")}</small>` : label("unreadable"))}
        </dl>
      </section>
      <div class="ops-columns">
        <div>
          <section class="panel card">${readiness(d)}</section>
          <section class="panel card"><div class="panel-title"><h2>${tr("质量检查", "Quality checks")}</h2>
            <a href="/#/checks">${tr("查看检查", "All checks")}${icon("arrow")}</a></div>${checksPanel(d)}</section>
        </div>
        ${d.monitor.state === "alert" ? '<section class="card" id="diff" hidden></section>' : ""}
        <div>
          <section class="panel card"><div class="panel-title"><h2>${tr("今日调度", "Today's schedule")}</h2>
            <span class="muted">${tr("纽约时间", "New York time")}</span></div>${progress(d)}</section>
          ${repairs(latest)}
          <section class="panel card ops-history"><div class="panel-title"><h2>${tr("最近同步", "Recent syncs")}</h2>
            <a href="/#/runs">${tr("全部运行", "All runs")}${icon("arrow")}</a></div>${history(d)}</section>
        </div>
      </div>`;
    drawDetails();
  }

  async function refresh() {
    if (loading) return;
    loading = true;
    render();
    try {
      const response = await fetch("/api/ops/status", {cache:"no-store"});
      if (!response.ok) throw new Error("Status unavailable");
      data = await response.json();
      loadFailed = false;
      report = null;
      expanded = false;
      query = field = "";
      page = 0;
    } catch { loadFailed = true; }
    loading = false;
    render();
  }

  document.getElementById("title").textContent = "USEquity";
  const ops = document.querySelector('[data-tab="ops"]');
  ops.classList.add("on");
  ops.setAttribute("aria-current", "page");
  main.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.id === "refresh") return refresh();
    if (button.id === "show-diff") return toggleDetails();
    if (!button.closest("#diff")) return;
    const action = button.dataset;
    if (action.category) { category = action.category; field = ""; }
    if ("field" in action) field = action.field;
    page = action.step ? page + Number(action.step) : 0;
    drawRows();
    if (action.step) main.querySelector("#diff .scroll").scrollIntoView({block:"nearest"});
  });
  main.addEventListener("input", event => {
    if (event.target.id !== "diff-search") return;
    query = event.target.value;
    page = 0;
    drawRows();
  });
  language.addEventListener("click", () => {
    zh = !zh;
    localStorage.setItem("lake-console-lang", tr("zh", "en"));
    render();
  });
  const html = document.documentElement;
  const urlTheme = urlParams.get("theme");
  const theme = urlTheme === "dark" || urlTheme === "light" ? urlTheme : localStorage.getItem("lake-console-theme");
  if (theme) html.dataset.theme = theme;
  const themeButton = document.getElementById("theme");
  themeButton.innerHTML = icon("moon") + icon("sun");
  themeButton.addEventListener("click", () => {
    const dark = html.dataset.theme === "dark" || (!html.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
    html.dataset.theme = dark ? "light" : "dark";
    localStorage.setItem("lake-console-theme", html.dataset.theme);
  });
  function showReviews() {
    const details = document.getElementById("close-reviews");
    if (location.hash !== "#close-reviews" || !details) return;
    details.open = true;
    details.scrollIntoView({block: "start"});
  }
  window.addEventListener("hashchange", showReviews);
  refresh().then(showReviews);
})();
