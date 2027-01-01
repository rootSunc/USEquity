<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="USEquity 標誌">

# USEquity

### 在本機研究美股，開放原始碼的 CRSP 與 Compustat 替代方案

**用當時能取得的資料回測美股。USEquity 將下市股票、股票代號沿革、依 CRSP 方式計算的下市報酬率，以及按 EDGAR 收件時間篩選的 SEC 財報，存入本機的 Parquet 檔案，由 DuckLake 管理。**

<sub>`超過 4.42 億筆資料` · `33 個資料集` · `超過 21,500 檔下市股票` · `SEC 財報精確至 as_of` · `Python · DuckDB SQL · Web 研究平台 · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-線上試用-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[線上文件](https://rootsunc.github.io/USEquity/)** · **[60 秒上手](#60-秒上手)** · **[研究平台](#本機研究平台)** · **[AI 代理與 MCP](#ai-代理與-mcp)** · **[33 個資料集](#33-個資料集一覽)**

[English](README.md) | [简体中文](README.zh-CN.md) | **繁體中文** | [日本語](README.ja.md) | [한국어](README.ko.md) | [Español](README.es.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="USEquity 研究平台示範 SIVB 下市時的全額損失、FB 改名為 META 的股價走勢、歷年 SEC 財報、DuckDB SQL 查詢及十年資料涵蓋率。">

<br>

**一行指令即可試用，無須申請 API 金鑰或下載原始碼**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## 忽略下市股票，十年累積報酬率高估了 34.8 個百分點

在 2016 年第一個交易日，將資金平均投入當天掛牌的 **4,649 檔美國普通股**，持有十年。到 2025 年底，已有 **2,133 檔（45.9%）下市**。原因包括破產（`SIVB`、`BBBY`）、現金收購（`TWTR`、`ATVI`、`SPLK`）和換股合併（`CELG`、`RTN`）。若只用期末仍掛牌的股票回測，十年累積報酬率會從 **+185.8%** 升至 **+220.7%**。

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#zh-TW" width="960" alt="2016 至 2025 年投入 10,000 美元，計入下市股票的期末資產為 28,581 美元，只計入仍掛牌的股票則為 32,065 美元。">
</p>

| 持有期間 | 期初檔數 | 期間下市檔數 | 全部股票報酬率 | 僅計仍掛牌股票 | 高估幅度 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4,649 | 1,387 (29.8%) | +85.7% | +89.8% | **+4.2 個百分點** |
| **2021–2025** | 4,947 | 1,330 (26.9%) | +40.2% | +45.6% | **+5.4 個百分點** |
| **2016–2025** | 4,649 | 2,133 (45.9%) | **+185.8%** | **+220.7%** | **+34.8 個百分點** |

<sub>下市時收到的款項按持股比重再投入其餘股票。若金額不明，則按最後收盤價估值。建好資料湖後，可執行 [`examples/survivorship_bias.py`](examples/survivorship_bias.py) 重現結果。</sub>

---

## 本機研究平台

執行 `useq serve --open` 或 `useq demo --open`，在瀏覽器開啟 Research Studio。可搜尋上市與下市股票、追蹤代號變更、查閱指定時間點的 SEC 財報，或用 DuckDB SQL 查詢本機資料。介面為唯讀，支援中英文及深色與淺色模式。

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png">
        <img src="docs/assets/console-delisting.png" alt="矽谷銀行 SIVB 下市前的完整股價走勢與 −100% 的下市報酬率。">
      </a>
      <br>
      <b>下市股票的歷史資料（<code>SIVB −100%</code>）</b><br>
      <sub>除了歷史股價，還能查看下市報酬率 <code>delisting_return</code> 及其計算依據 <code>delisting_basis</code>，例如歸零、現金收購或換股合併。</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png">
        <img src="docs/assets/console-explore.png" alt="同一張圖串接 FB 與 META 的股價，排除曾使用相同代號的 ETF。">
      </a>
      <br>
      <b>追蹤股票代號變更（<code>FB → META</code>）</b><br>
      <sub>透過固定的 <code>security_id</code> 串接更名前後的交易紀錄，並將沿用相同代號的其他證券分開處理。</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png">
        <img src="docs/assets/console-returns.png" alt="按 EDGAR 收件時間查閱 SEC 財報，並在瀏覽器執行 DuckDB SQL 查詢。">
      </a>
      <br>
      <b>歷史時點財報與 DuckDB SQL</b><br>
      <sub>以 <code>as_of</code> 篩選當時已公開的 10-K 與 10-Q 報告。在隔離環境中可直接對 Parquet 檔案執行 <code>SELECT</code> 查詢。</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png">
        <img src="docs/assets/console-overview.png" alt="涵蓋 4.42 億筆資料的月度熱圖，顯示 33 個資料集在過去十年的涵蓋率。">
      </a>
      <br>
      <b>33 個資料集的十年涵蓋率</b><br>
      <sub>按月檢視資料筆數、缺漏的交易日、供應商已知的資料缺口及 DuckLake 快照版本。</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>查看每日維運與資料品質檢查</b> (<code>/ops</code>)</summary>
<br>
<p align="center">
  <img src="docs/assets/console-ops.png" width="900" alt="維運面板顯示資料是否齊備、每日同步排程、收盤價核對依據與品質檢查結果。">
</p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| 功能 | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| 無倖存者偏誤的歷史股票池（`listed_common`、`liquid_common`、`market_cap`） | ✅ | ❌ | ✅ |
| 依 CRSP 方式計算下市報酬率（`delisting_return`、`otc_settlements`） | ✅ | ❌ | ✅ |
| 以 `security_id` 追蹤代號變更及重複使用（`FB` → `META`） | ✅ | ❌ | ✅ |
| 按 EDGAR 收件時間 `accepted_at` 篩選指定時點的 SEC 財報（`as_of`） | ✅ | ❌ | ✅ |
| 本機 DuckDB SQL、Polars 與互動式研究平台 | ✅ | ❌ | ❌ *（僅支援遠端存取）* |
| 內建資料查詢限制的唯讀 MCP 伺服器 | ✅ | ❌ | ❌ |
| 可重現研究結果的快照與紀錄（`useq snapshot`） | ✅ | ❌ | ❌ |
| 日線資料起始年份 | **2016 年**（全市場） | 依股票而異（僅限仍掛牌股票） | 1925 年（CRSP） |
| 費用 | **免費，採 Apache 2.0 授權** | 免費（非官方） | 企業授權 |

### 避免回測偏誤

- **歷史股票池** — `universe="listed_common"` 或 `universe="liquid_common"` 會按交易日選出當時符合條件的股票，包括日後下市的股票。
- **代號沿革** — 查詢 2022 年 6 月的 `META` 時，系統會串接 [FB 與 META](docs/assets/ticker-history.svg) 的股價，並排除同代號的 ETF。
- **財報截止時間** — 查詢 `fundamentals` 時，將 `as_of` 設為含 UTC 時差的收盤時間，即可排除收盤後才受理的財報與修訂版本。
- **盤後財報** — `earnings_announcements` 將盤後公布的業績（例如美東時間 [16:05](docs/assets/earnings-timing.svg)）對應到下一個交易日的 `reaction_date`。

---

## 60 秒上手

### 1. 不用 API 金鑰即可執行示範

```sh
uvx --from usequity useq demo --open
```

這行指令會建立獨立的 `sample-lake/`，並開啟本機研究平台。以 2024 年 1 月的等權重投資組合為例，若按最後收盤價估值，報酬率為 **+11.59%**。計入下市時實際收到的款項後，報酬率降至 **−2.41%**，相差 **14.00 個百分點**。

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="在終端機執行 uvx --from usequity useq demo --open，並用 DuckDB SQL 查詢下市報酬率。">
</p>

<details>
<summary>使用 pip 安裝、在 Google Colab 執行或查看範例投資組合的走勢</summary>

```sh
pip install usequity
useq demo --open
```

可在 [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) 直接執行，或在本機開啟 [`examples/quickstart.ipynb`](examples/quickstart.ipynb) 和[動能策略與盈餘公告後漂移範例](examples/README.md)。

<p align="center">
  <img src="docs/assets/delisting-returns.svg#zh-TW" width="860" alt="模擬投入 10,000 美元，按最後收盤價估值為 11,159 美元，計入現金收購款後為 9,759 美元。">
</p>

</details>

### 2. 使用 Python（Polars）或 DuckDB SQL 查詢

```python
from usequity import open_lake

lake = open_lake("sample-lake")

# 同時查看一般報酬率、下市報酬率與結算依據
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

```sh
useq --root sample-lake query "
  SELECT symbol, trade_date, ret, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

> **還沒建立資料湖？** 使用 `usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)` 即可取得經股票分割調整的價格。這項功能透過 Yahoo 非官方介面查詢，僅支援現行股票代號。使用資料湖時，`adjust` 支援 `"split"`（`"qfq"`）、`"backward"`（`"hfq"`）、`"split_only"` 及 `"total_return"`。

---

## AI 代理與 MCP

`useq mcp` 會啟動唯讀的 **Model Context Protocol（MCP）** 伺服器。伺服器會說明股價調整方式、要求指定財報截止時間，並標示查詢結果的總筆數與是否已截斷。SQL 查詢僅限在隔離環境中執行 `SELECT`。

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="USEquity 的 MCP 查詢限制涵蓋股價調整、as_of 截止時間、分頁資訊與唯讀 DuckDB SQL。">
</p>

將以下設定加入 **Claude Desktop**、**Cursor**、**Claude Code** 或其他 MCP 用戶端。

```json
{
  "mcpServers": {
    "usequity": {
      "command": "uvx",
      "args": ["--from", "usequity", "useq", "--root", "sample-lake", "mcp"]
    }
  }
}
```

<sub>在 <code>~/usequity</code> 初始化完整資料湖後，移除 <code>"--root", "sample-lake"</code> 即可改用該資料湖。詳見 <a href="docs/en/query/integrations.md">MCP 與即時報價指南</a>。</sub>

---

## 33 個資料集一覽

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="USEquity 將各來源的資料同步至本機，由 DuckLake 管理 Parquet 檔案，供 Python、DuckDB SQL、研究平台與 MCP 查詢。">
</p>

| 類別 | 資料集 | 研究用途 |
| --- | --- | --- |
| **行情與報酬率** | `daily_bars`, `official_closes`, `returns`, `otc_settlements`, `corporate_actions`, `adj_factors`, `market_breadth`, `valuation_metrics` | 官方收盤價、股票分割、股利、企業分割、總報酬率與下市報酬率、52 週市場廣度及滾動估值指標 |
| **SEC 財報與公告** | `fundamentals`, `financial_facts`, `filings`, `filing_events`, `earnings_announcements`, `cover_pages`, `shares_outstanding`, `issuers`, `industry_classification` | 依 EDGAR 的 `accepted_at` 查閱當時可取得的美國 GAAP 與 IFRS 財報，以及盤後公告的 `reaction_date` |
| **內部人與機構持股** | `insider_transactions`, `insider_owners`, `insider_footnotes`, `institutional_holdings`, `institutional_reports`, `security_cusips` | Form 4 內部人交易與附註、Form 13F 機構季度持股 |
| **放空與市場微結構** | `short_volume`, `short_interest`, `fails_to_deliver` | FINRA 每日場外放空量、每月兩次的放空餘額，以及 SEC 公布的 CNS 交割失敗資料 |
| **證券基本資料與行事曆** | `trading_calendar`, `securities`, `security_attributes`, `security_aliases`, `security_events` | 代號使用期間、交易所與證券類別變更、上市、更名及下市紀錄 |
| **總體經濟與利率** | `treasury_rates`, `macro_indicators` | 美國公債殖利率曲線、VIX、高收益債券選擇權調整利差及聯邦基金有效利率 |

<sub>欄位定義與計算方式請參閱 [`docs/methodology.md`](docs/methodology.md) 和 [`contracts/v1.3.0.json`](contracts/v1.3.0.json)。</sub>

---

## 建立涵蓋全市場的資料湖

不用 API 金鑰即可同步 SEC EDGAR、FINRA、美國財政部與 FRED 資料，也可選用 [`usequity-yahoo`](plugins/yahoo/README.md) 追蹤自選股。若要取得 2016 年以來的全市場行情與下市股票紀錄，請設定 **Alpaca 與 Massive 免費方案的 API 金鑰**。

| 資料來源 | 提供的資料 | 存取條件 |
| --- | --- | --- |
| **SEC EDGAR** | 財報、Form 4 內部人交易、13F 持股及交割失敗紀錄 | 姓名與電子郵件（`SEC_USER_AGENT`），**無須金鑰** |
| **FINRA** | 場外放空量與放空餘額 | **無須金鑰** |
| **美國財政部與 FRED** | 殖利率曲線、VIX、高收益債券利差及聯邦基金利率 | **無須金鑰** |
| **Yahoo 外掛**（[`usequity-yahoo`](plugins/yahoo/README.md)） | 仍掛牌自選股的日線、股票分割與股利 | **無須金鑰**（非官方介面） |
| **Alpaca** 與 **Massive**（原 Polygon.io） | 2016 年以來的全市場日線、官方收盤價、股票分割、股利與下市紀錄 | **提供免費方案**（需要 API 金鑰） |

```sh
pip install usequity          # 也可使用 uv tool install usequity
useq init                     # 首次執行時建立 ~/usequity
useq doctor && useq sources   # 檢查 DuckDB 擴充功能與啟用的資料來源
useq sync                     # 同步新增資料並重試先前缺漏的部分
useq serve --open             # 開啟本機研究平台與維運面板
```

- **補齊歷史行情** — [設定 Alpaca 與 Massive 金鑰](docs/en/getting-started/configuration.md)，再[從 2016 年開始補齊資料](docs/en/getting-started/quickstart.md#add-price-history)。
- **略過首次約 3 GB 的 SEC 下載** — 使用 `useq sec verify <path-or-url>` 驗證現成的副本，再用 `useq sec import <path-or-url>` 匯入。

> **Windows 使用者請注意**，請將資料湖保留在原始位置。移動、重新命名或複製資料夾會影響 DuckLake 的檔案參照，清理副本時可能刪除原始檔案。

---

## 整合與社群

- **OpenBB 平台** — 透過 [`openbb-usequity`](plugins/openbb/README.md) 在 OpenBB 讀取本機的 USEquity 資料。
- **盤中即時報價** — 使用 `useq quote AAPL MSFT`、`useq quote --board nasdaq --top 20` 或 `usequity.bars("AAPL", adjust="split", include_now=True)`。
- **中國 A 股** — [CNEquity](https://github.com/rootSunc/CNEquity) 採用相同的 DuckLake 引擎與 MCP 介面規格。

[線上文件](https://rootsunc.github.io/USEquity/) · [日常維運手冊](docs/en/operations/runbook.md) · [開發指南](docs/en/development.md) · [貢獻指南](CONTRIBUTING.md) · [更新日誌](CHANGELOG.md) · [安全性政策](SECURITY.md)

<sub>程式碼採用 <a href="LICENSE">Apache 2.0</a> 授權。市場資料的使用須遵守各供應商的條款。本專案不提供投資建議。</sub>
