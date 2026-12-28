<div align="center">

# USEquity：生存者バイアスのない米国株データ

**バックテスト向けのオープンソース米国株データベース。CRSP / Compustat のローカル代替として、Python・DuckDB SQL・AI エージェント（MCP）から使えます。**

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/usequity?label=PyPI&style=flat-square&color=0969da)](https://pypi.org/project/usequity/)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-0969da?style=flat-square)](pyproject.toml)
[![Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-1a7f37?style=flat-square)](LICENSE)
[![Docs](https://img.shields.io/badge/Docs-GitHub%20Pages-0a7a6a?style=flat-square)](https://rootsunc.github.io/USEquity/)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb)

**[ドキュメント](https://rootsunc.github.io/USEquity/)** · **[使い方](docs/en/getting-started/quickstart.md)** · **[Python と SQL](docs/en/query/guide.md)** · **[データ仕様](docs/methodology.md)** · **[Notebook](examples/quickstart.ipynb)**

[English](README.md) | [简体中文](README.zh-CN.md) | **日本語** | [Español](README.es.md) | [Français](README.fr.md)

```sh
uvx --from usequity useq demo
```

<img src="docs/assets/useq-demo.gif" width="900" alt="ターミナルで uvx --from usequity useq demo を実行し、DuckDB SQL で上場廃止リターンを照会するデモ。">

</div>

## 実際の米国株データで見る生存者バイアス

2016 年最初の取引日に、上場していた米国普通株 4,569 銘柄を均等額で購入し、10 年間保有したとします。2025 年末までに 2,059 銘柄が取引所から姿を消しました。現在も残る銘柄だけで計算すると、リターンは **+185.6%** ではなく **+219.4%** となり、約 34 ポイント過大になります。上場廃止時の受取額は残りの銘柄に再投資し、金額が不明な場合は最終終値を使います。[計算スクリプト](examples/survivorship_bias.py)

## 特長

- **当時の上場銘柄で検証** — `universe="listed_common"` を指定すると、各取引日に上場していた普通株を選べます。その後に上場廃止となった銘柄も含みます。
- **ティッカー変更をまたいで追跡** — `META` で 2022 年 6 月の日足を検索すると、同じ `security_id` の下で [FB と META の両方](docs/assets/ticker-history.svg)の株価を取得できます。
- **大引け時点の財務情報を参照** — `fundamentals` の `as_of` に UTC オフセット付きの取引終了日時を指定すると、EDGAR がその後に受理した書類や訂正報告書を除外できます。
- **分析結果を再現** — `snapshot` でデータのバージョンを固定できます。長期の研究では、スナップショットの期限が切れる前に[入力データを保存](docs/en/query/guide.md#reproduce-a-result)しておくと、後で 1 行ずつ照合できます。

## クイックスタート

**1. 1 コマンドで上場廃止バイアスを体験する**

リポジトリのクローンも API キーも不要です。Python 3.11 以上と [uv](https://docs.astral.sh/uv/)（または `pip install usequity`）があれば、すぐに実行できます。

```sh
uvx --from usequity useq demo
```

（または `pip install usequity && useq demo --open` でブラウザーのコンソールも開けます。[Google Colab](https://colab.research.google.com/github/rootSunc/USEquity/blob/main/examples/quickstart.ipynb) でも実行可能です。）

毎日、各銘柄の比率を均等に戻します。2024 年 1 月のリターンは、最終終値で評価すると **+11.59%**、上場廃止時の受取額を反映すると **−2.41%** です。

<p align="center">
<img src="docs/assets/delisting-returns.svg#ja" width="900" alt="2024 年 1 月に 10,000 ドルで始めた架空のポートフォリオ。月末の評価額は最終終値で計算すると 11,159 ドル、1 月 12 日の現金買収の対価を反映すると 9,759 ドルです。">
</p>

**2. Python で差が生じた理由を調べる**

1 月 12 日、`DEAD` の終値は前日比で約 1% 上昇しましたが、現金買収の対価はその終値の半額でした。`uv run python` を実行し、Polars のデータフレームで 2 つのリターンと算出根拠を確認します。

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load("returns", symbols=["DEAD"], start="2024-01-12")
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

<details>
<summary>上場廃止となった 2 銘柄を DuckDB SQL で比較する</summary>

```sh
uv run useq --root sample-lake query "
  SELECT symbol, trade_date, delisting_return, delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

`DEAD` の上場廃止リターンは現金買収（`cash_merger`）により −50% です。`LATE` は最終終値（`last_close`）を受取額と仮定しているため、上場廃止リターンは 0% です。

</details>

**3. ブラウザーでデータを確認する**

ターミナルに戻って `uv run useq --root sample-lake serve --open` を実行し、**Overview** で [`returns` テーブル](docs/assets/console-returns.png)を開きます。同じデータで[モメンタムや決算発表後の株価の動き](examples/README.md)も分析できます。

## AI エージェントと MCP

USEquity には、金融データ特有のハルシネーションを防ぐ読み取り専用 MCP サーバー（`useq mcp`）が組み込まれています（未調整株価の警告、財務データの `as_of` 必須化、件数と打ち切りの正確な返却、読み取り専用 DuckDB SQL）。

<p align="center">
<img src="docs/assets/mcp-guardrails.svg" width="900" alt="AI エージェントが読み取り専用 MCP ガードレール経由で USEquity を検索する構成図。">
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

## データソースと日々の更新

<p align="center">
<img src="docs/assets/data-flow.svg" width="900" alt="USEquity は株価、SEC 提出書類、経済指標をローカルの Parquet ファイルに保存します。DuckLake が管理し、Python、DuckDB SQL、useq コマンドから参照できます。">
</p>

USEquity は [33 種類のデータセット](docs/methodology.md)を扱います。[データソースを設定](docs/en/getting-started/configuration.md)し、実データ用に別のデータレイクを作成します。既定の保存先は `~/usequity` です。

| データソース | 主なデータ | 利用条件 |
| --- | --- | --- |
| Alpaca、Massive（旧 Polygon.io） | 2016 年以降の市場全体の日足、公式終値、株式分割、配当 | 無料プランあり（両社の API キー） |
| SEC EDGAR | 財務諸表、内部者取引（Form 4）、機関投資家の保有銘柄（13F）、FTD | 氏名とメールアドレス（キー不要） |
| FINRA | 取引所外での空売り出来高、空売り残高 | キー不要 |
| 米国財務省、FRED | 米国債の利回り曲線、VIX、実効 FF 金利 | キー不要 |

SEC データを同期する前に、`SEC_USER_AGENT` に氏名と連絡先メールアドレスを設定します。初回の全件ダウンロードは約 3 GB です。`init` は初回のみ実行します。以後は `sync` で直近の取引日を確認し、欠損分の取得を再試行します。

> **Windows ではデータレイクのディレクトリを移動、改名、コピーしないでください。** コピーも元のファイルを参照するため、コピーのクリーンアップで元のデータが削除されるおそれがあります。

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[過去の株価を取得](docs/en/getting-started/quickstart.md#add-price-history) · [定期更新](docs/en/operations/runbook.md#schedule-a-daily-sync) · [欠損の確認](docs/en/operations/runbook.md)

## よくある質問

**データレイクを作らずに株価を取得できますか？** `import usequity` の後に `usequity.bars("AAPL", start="2024-01-01", lake=False)` を実行すると、Yahoo Finance の非公式 API から未調整の日足を取得できます。現在のティッカーを使うため、上場廃止銘柄の履歴は含まれません。[Yahoo プラグイン](plugins/yahoo/README.md)でウォッチリストを同期することもできます。

**取引終了後に発表された決算はいつ反映されますか？** サンプルの `WIN` が決算を発表したのは[ニューヨーク時間の 1 月 17 日 16:05](docs/assets/earnings-timing.svg) です。この日の取引は終了していたため、`reaction_date` は翌取引日の 1 月 18 日になります。

**AI アシスタントからも検索できますか？** MCP クライアントからリポジトリのルートで `uv run useq --root sample-lake mcp` を起動すると、サンプルを読み取り専用で参照できます。「1 月 12 日に上場廃止となった銘柄と、その上場廃止リターンは？」と質問してみてください。[MCP と OpenBB の設定](docs/en/query/integrations.md)

## ドキュメントと参加方法

[開発ガイド](docs/en/development.md) · [貢献ガイド](CONTRIBUTING.md) · [変更履歴](CHANGELOG.md) · [セキュリティ](SECURITY.md) · [中国 A 株向け CNEquity](https://github.com/rootSunc/CNEquity)

コードのライセンスは [Apache 2.0](LICENSE) です。データには各提供元の利用規約が適用されます。本プロジェクトは投資助言を提供しません。
