---
hide:
  - toc
  - footer
---

<div class="intro" markdown="1">
<div class="intro-copy" markdown="1">

<span class="eyebrow">Documentation</span>

# US equity data <span>for backtesting.</span> {#usequity}

Build a local database of daily prices, delisted stocks, historical tickers and point-in-time SEC filings. Query it with Python, DuckDB SQL or MCP.

[Quickstart :octicons-arrow-right-16:](getting-started/quickstart.md){ .md-button .md-button--primary }
[Browse 33 datasets](datasets/catalog.md){ .md-button }

</div>
<div class="market-art" aria-hidden="true">
<svg viewBox="0 0 480 366" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <linearGradient id="glass" x2=".8" y2="1">
      <stop stop-color="#f8fffc"/><stop offset="1" stop-color="#a8f4dc"/>
    </linearGradient>
    <linearGradient id="edge">
      <stop stop-color="#8fedcf"/><stop offset=".49" stop-color="#51c5a6"/>
      <stop offset=".5" stop-color="#159981"/><stop offset="1" stop-color="#6ce2bc"/>
    </linearGradient>
    <linearGradient id="core" x2="1" y2=".3">
      <stop stop-color="#19be98"/><stop offset=".5" stop-color="#079479"/><stop offset="1" stop-color="#036452"/>
    </linearGradient>
    <pattern id="grid" width="64" height="32" patternUnits="userSpaceOnUse">
      <path d="M0 0 64 32M0 32 64 0" stroke="#009d79" stroke-opacity=".22" stroke-width=".8"/>
    </pattern>
    <path id="layer" d="M83 160 226 88q14-7 28 0l143 72q16 8 0 16l-143 72q-14 7-28 0L83 176q-16-8 0-16Z"/>
    <path id="rim" d="M75 168v10q0 4 8 8l143 72q14 7 28 0l143-72q8-4 8-8v-10Z"/>
    <g id="node"><circle r="7" fill="#33cc9e" opacity=".18"/><circle r="3" fill="#12b48a"/></g>
  </defs>
  <g stroke="currentColor">
    <path opacity=".2" d="m22 146 360 180M36 193 320 335M33 251 434 51M55 309 462 106M185 340l273-137M102 57l352 176M212 42l247 124M20 95l339 170"/>
    <path stroke-dasharray="4 5" opacity=".7" d="m25 247 105 53 273-137 46 23M21 179l102-51 152 76 147-73M120 275V89l70-35M353 214v79l52 26M307 138l101-51V63"/>
  </g>
  <use href="#node" x="25" y="247"/><use href="#node" x="449" y="186"/>
  <use href="#node" x="190" y="54"/><use href="#node" x="405" y="319"/><use href="#node" x="408" y="63"/>
  <g stroke="#35b395" stroke-width="1.1">
    <g transform="translate(0 78)">
      <use href="#rim" fill="url(#edge)"/><use href="#layer" fill="url(#glass)" fill-opacity=".72"/>
      <use href="#layer" fill="url(#grid)"/>
    </g>
    <g transform="translate(0 39)" stroke="#00866e">
      <use href="#rim" fill="#006657"/><use href="#layer" fill="url(#core)"/>
      <use href="#layer" transform="translate(24 17) scale(.9)" stroke="#7cf2cb" stroke-dasharray="3 4"/>
      <path d="m96 188 3 1.5m5 2.5 3 1.5m5 2.5 3 1.5" stroke="#b6ffe0" stroke-width="3" stroke-linecap="round"/>
    </g>
    <use href="#rim" fill="url(#edge)"/><use href="#layer" fill="url(#glass)" fill-opacity=".95"/>
    <use href="#layer" fill="url(#grid)"/>
    <use href="#layer" transform="translate(14.4 10) scale(.94)" stroke="white"/>
  </g>
  <g stroke="#049478" stroke-width="1.5">
    <path d="m133 190 36 18m10-37 47 23m-1-30 47 23m-1-50 46 23m-1-36 35 17" stroke-width="9" opacity=".14"/>
    <path d="M133 144v46m23-68v55m23-44v38m23-67v58m23-47v49m23-80v63m23-77v67m23-55v53m23-75v64m23-97v81" stroke-width="2"/>
    <path fill="url(#core)" d="M127 155h12v24h-12zM150 132h12v29h-12zM196 117h12v31h-12zM242 98h12v39h-12zM265 82h12v30h-12zM311 71h12v37h-12zM334 41h12v46h-12z"/>
    <path fill="#f2fffc" d="M173 140h12v17h-12zM219 127h12v21h-12zM288 92h12v26h-12z"/>
  </g>
</svg>
</div>
</div>

<div class="demo" markdown="1">
<div markdown="1">

## Try the demo

Run a sample backtest with no API keys.

</div>

```sh
uvx --from usequity useq demo
```

</div>

## Explore the docs {#choose-a-starting-point}

<div class="topics" markdown="1">

- [:octicons-key-24: **Sources and keys**](getting-started/configuration.md)
  Choose data providers and configure access.
- [:octicons-terminal-24: **Python and SQL**](query/guide.md)
  Load prices, adjust for splits and query historical listings.
- [:octicons-table-24: **Field dictionary**](datasets/schema.md)
  Look up columns, data types and primary keys.
- [:octicons-book-24: **Methodology**](methodology.md)
  Trace ticker changes, delisting returns and filing dates.
- [:octicons-plug-24: **Integrations**](query/integrations.md)
  Connect an MCP client or OpenBB to your local data.
- [:octicons-pulse-24: **Daily operations**](operations/runbook.md)
  Schedule updates, check coverage and review repairs.

</div>

Need help with a sync? [Troubleshoot an issue](operations/troubleshooting.md) or
[compare sources](operations/cross-source-monitor.md).

<div class="license" markdown="1">

USEquity is open source under Apache 2.0. Market data remains subject to each source's terms.

</div>
