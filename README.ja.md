<div align="center">

<img src="docs/assets/logo.svg" width="60" height="60" alt="USEquity ロゴ">

# USEquity

### CRSP・Compustat のローカル代替となる、オープンソース米国株データベース

**生存者バイアスのないバックテストへ。上場廃止銘柄・ティッカー変更履歴・CRSP 式の上場廃止リターン・EDGAR 受理時刻ベース（Point-in-Time）の財務データをローカル Parquet + DuckLake で。**

<sub>`4.42億行超` · `33 データセット` · `21,500+ 上場廃止銘柄` · `Point-in-Time SEC` · `Python · DuckDB SQL · Web Studio · MCP`</sub>

<br>

[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=for-the-badge&color=00775f&labelColor=0d151e)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-00775f?style=for-the-badge&labelColor=0d151e)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-00775f?style=for-the-badge&labelColor=0d151e)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/rootSunc/USEquity/ci.yml?branch=main&style=for-the-badge&label=CI&labelColor=0d151e)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Open in Colab](https://img.shields.io/badge/Colab-今すぐ試す-f59e0b?style=for-the-badge&logo=googlecolab&logoColor=white&labelColor=0d151e)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[ドキュメント](https://rootsunc.github.io/USEquity/)** · **[60 秒クイックスタート](#60-秒クイックスタート)** · **[Web 研究スタジオ](#ローカル-web-研究スタジオ)** · **[AI / MCP](#ai-エージェントと-mcp)** · **[33 データセット](#33-データセットとアーキテクチャ)**

[English](README.md) | [简体中文](README.zh-CN.md) | [繁體中文](README.zh-TW.md) | **日本語** | [한국어](README.ko.md) | [Español](README.es.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [Português (Brasil)](README.pt-BR.md)

<br>

<img src="docs/assets/useq-demo.gif" width="960" alt="USEquity Web 研究スタジオのデモ：SIVB の −100% 上場廃止リターン、FB から META へのティッカー変更と再利用 ETF の分離、Point-in-Time SEC 財務データと DuckDB SQL、4.42億行のカバレッジ・ヒートマップ。">

<br>

**API キー不要・クローン不要で今すぐ実行：**

```sh
uvx --from usequity useq demo --open
```

</div>

---

## 実際の米国株データで見る生存者バイアス（+34.8 ポイント過大評価）

2016 年最初の取引日に上場していた米国普通株 **4,649 銘柄**を均等額で購入し、10 年間保有した場合、2025 年末までに **2,133 銘柄（45.9%）が取引所から姿を消しました**（`SIVB`・`BBBY` の破綻、`TWTR`・`ATVI`・`SPLK` の買収など）。現在も残る銘柄だけで計算すると、リターンは **+185.8%** ではなく **+220.7%** となり、**+34.8 ポイント**も過大評価されます。

<p align="center">
  <img src="docs/assets/survivorship-bias-real.svg#ja" width="960" alt="2016–2025 米国株全市場の生存者バイアス実測グラフ：全 4,649 銘柄は +185.8%（$28,581）、存続 2,516 銘柄のみでは +220.7%（$32,065）となり +34.8 ポイント過大評価。">
</p>

| 保有期間 | 購入銘柄数 | 期間中に上場廃止 | 全銘柄（実測） | 存続銘柄のみ | 過大評価 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **2016–2020** | 4,649 | 1,387 (29.8%) | +85.7% | +89.8% | **+4.2 pp** |
| **2021–2025** | 4,947 | 1,330 (26.9%) | +40.2% | +45.6% | **+5.4 pp** |
| **2016–2025** | 4,649 | 2,133 (45.9%) | **+185.8%** | **+220.7%** | **+34.8 pp** |

<sub>上場廃止時の受取額は残りの銘柄に再投資し、不明分は最終終値を使用。[`examples/survivorship_bias.py`](examples/survivorship_bias.py) で再現できます。</sub>

---

## ローカル Web 研究スタジオ

`useq serve --open`（または `useq demo --open`）でローカル専用・読み取り専用の Web 研究スタジオが起動します。

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-delisting.png"><img src="docs/assets/console-delisting.png" alt="SIVB の −100% 上場廃止イベント画面"></a>
      <br><b>上場廃止銘柄を完全保持（<code>SIVB −100%</code>）</b><br>
      <sub>破綻・買収までの全推移と CRSP 式の <code>delisting_return</code> / <code>delisting_basis</code> を可視化。</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-explore.png"><img src="docs/assets/console-explore.png" alt="FB から META へのティッカー変更と衝突分離画面"></a>
      <br><b>ティッカー変更と再利用分離（<code>FB → META</code>）</b><br>
      <sub><code>security_id</code> で <code>FB → META</code> を連続追跡し、同一コードを再利用した別 ETF を分離。</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="docs/assets/console-returns.png"><img src="docs/assets/console-returns.png" alt="Point-in-Time SEC 財務と DuckDB SQL スタジオ"></a>
      <br><b>Point-in-Time SEC 財務 + DuckDB SQL</b><br>
      <sub><code>as_of</code> で当時の SEC 開示内容を再現し、ブラウザーから読み取り専用 SQL をミリ秒実行。</sub>
    </td>
    <td width="50%" valign="top">
      <a href="docs/assets/console-overview.png"><img src="docs/assets/console-overview.png" alt="33 データセット・4.42億行の月次カバレッジ・ヒートマップ"></a>
      <br><b>4.42 億行・10 年カバレッジ・ヒートマップ</b><br>
      <sub>33 データセットの月次行数密度・欠損・DuckLake スナップショットを一望。</sub>
    </td>
  </tr>
</table>

<details>
<summary><b>日次運用・データ品質チェック画面（<code>/ops</code>）を見る</b></summary>
<br>
<p align="center"><img src="docs/assets/console-ops.png" width="900" alt="USEquity 運用ダッシュボード"></p>
</details>

---

## USEquity vs. `yfinance` vs. WRDS (CRSP / Compustat)

| 機能 | **USEquity** | `yfinance` | WRDS (CRSP / Compustat) |
| --- | :---: | :---: | :---: |
| 生存者バイアスのない歴史的ユニバース（`listed_common`・`liquid_common`・`market_cap`） | ✅ | ❌ | ✅ |
| CRSP 式の上場廃止リターン（`delisting_return`・`otc_settlements`） | ✅ | ❌ | ✅ |
| 安定キー `security_id` によるティッカー変更・再利用の追跡（`FB` → `META`） | ✅ | ❌ | ✅ |
| EDGAR 受理時刻で厳密に絞る Point-in-Time 財務データ（`as_of`） | ✅ | ❌ | ✅ |
| ローカル DuckDB SQL + Polars + Web 研究スタジオ | ✅ | ❌ | ❌ *（リモートのみ）* |
| ハルシネーション防止ガードレール付き AI エージェント MCP サーバー | ✅ | ❌ | ❌ |
| 再現可能なスナップショット凍結（`useq snapshot`） | ✅ | ❌ | ❌ |
| コスト | **無料・Apache 2.0** | 無料 *（非公式）* | 機関向け有償 |

---

## 60 秒クイックスタート

```sh
uvx --from usequity useq demo --open
```

<p align="center">
  <img src="docs/assets/cli-quickstart.gif" width="880" alt="uvx --from usequity useq demo --open と DuckDB SQL 実行のターミナルデモ">
</p>

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("trade_date", "symbol", "ret", "delisting_return", "delisting_basis"))
```

<details>
<summary>サンプルポートフォリオの対比チャート（+11.59% vs −2.41%）と補足</summary>

<p align="center"><img src="docs/assets/delisting-returns.svg#ja" width="860" alt="2024年1月のサンプル試算：最終終値 $11,159 対 上場廃止対価込み $9,759"></p>

- ティッカー変更の仕組み：[FB と META](docs/assets/ticker-history.svg) · 引け後決算の扱い：[ニューヨーク時間 16:05](docs/assets/earnings-timing.svg)
- レイク不要の簡易取得：`usequity.bars("AAPL", start="2024-01-01", adjust="split", lake=False)`（Yahoo 非公式 API・現行銘柄のみ）
- [Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) · [分析サンプル集](examples/README.md)

</details>

---

## AI エージェントと MCP

USEquity は金融ハルシネーションを防ぐ読み取り専用 MCP サーバー（`useq mcp`）を標準搭載しています。

<p align="center">
  <img src="docs/assets/mcp-guardrails.svg" width="960" alt="USEquity 読み取り専用 MCP ガードレール構成図">
</p>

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

<sub>本データレイク（<code>~/usequity</code>）を構築後は <code>"--root", "sample-lake"</code> を外してください。詳細：[MCP と統合ガイド](docs/en/query/integrations.md)</sub>

---

## 33 データセットとアーキテクチャ

<p align="center">
  <img src="docs/assets/data-flow.svg" width="960" alt="USEquity DuckLake アーキテクチャ図">
</p>

| データソース | 主なデータ | 利用条件 |
| --- | --- | --- |
| **SEC EDGAR** | 財務諸表、Form 4、13F 保有銘柄、FTD | 氏名・メール（`SEC_USER_AGENT`）· **キー不要** |
| **FINRA** | 取引所外空売り出来高・空売り残高 | **キー不要** |
| **米国財務省・FRED** | 国債利回り曲線、VIX、HY スプレッド、FF 金利 | **キー不要** |
| **Yahoo プラグイン**（[`usequity-yahoo`](plugins/yahoo/README.md)） | ウォッチリスト日足・分割・配当 | **キー不要** *（非公式）* |
| **Alpaca**・**Massive** *（旧 Polygon.io）* | 2016 年以降の全市場日足・公式終値・上場廃止履歴 | **無料プランあり** *（API キー）* |

```sh
pip install usequity
useq init && useq doctor && useq sources
useq sync && useq serve --open
```

> **Windows での注意：** データレイクのディレクトリを移動・改名・コピーしないでください。

[ドキュメント](https://rootsunc.github.io/USEquity/) · [データ仕様](docs/methodology.md) · [データソース設定](docs/en/getting-started/configuration.md) · [OpenBB 連携](plugins/openbb/README.md) · [中国 A 株向け CNEquity](https://github.com/rootSunc/CNEquity) · [開発ガイド](docs/en/development.md) · [変更履歴](CHANGELOG.md) · [セキュリティ](SECURITY.md)

<sub>コードは <a href="LICENSE">Apache 2.0</a> ライセンスです。各データ提供元の利用規約が適用されます。本プロジェクトは投資助言を提供しません。</sub>
