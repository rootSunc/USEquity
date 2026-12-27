# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語** · [Español](README.es.md) · [Français](README.fr.md)

**米国株のバックテスト向けローカルデータベース。** ティッカーが変わっても同じ銘柄を追跡し、上場廃止時の受取額をリターンに反映できます。SEC 提出書類は、各取引日の大引けまでに受理されたものに絞り込めます。

![USEquity は株価、SEC 提出書類、経済指標をローカルの Parquet ファイルに保存します。DuckLake が管理し、Python、DuckDB SQL、useq コマンドから参照できます。](docs/assets/data-flow.svg)

[クイックスタート](docs/en/getting-started/quickstart.md) · [Python と SQL](docs/en/query/guide.md) · [データと算出方法](docs/methodology.md) · [実行例](examples/README.md) · [運用](docs/en/operations/runbook.md)

## サンプルを試す

Python 3.11 以上と [uv](https://docs.astral.sh/uv/) を使って、架空の 4 銘柄のデータを `sample-lake/` に作成します。API キーは不要です。

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

[毎日等ウェイトに戻すポートフォリオ](docs/assets/delisting-returns.svg)の 2024 年 1 月のリターンは、各銘柄の最終終値で評価すると **+11.59%** ですが、上場廃止時の受取額を反映すると **−2.41%** になります。

1 月 12 日、`DEAD` の終値は前日比で 1% 上昇しましたが、現金買収の対価はその終値の半額でした。`uv run python` を実行し、Polars のデータフレームで 2 つのリターンを確認できます。

```python
from usequity import open_lake

lake = open_lake("sample-lake")
rows = lake.load(
    "returns", symbols=["DEAD"],
    start="2024-01-12",
)
print(rows.select("ret", "delisting_return", "delisting_basis"))
```

シェルに戻って `uv run useq --root sample-lake serve --open` を実行すると、ブラウザーで [returns テーブル](docs/assets/console-returns.png)を確認できます。

## 過去の時点に合わせた検索

| 引数・列名 | 使用例 |
| :--- | :--- |
| `universe` | `listed_common` を指定すると、各取引日に上場していた普通株を選べます。後に上場廃止となった銘柄も含みます。 |
| `security_id` | `daily_bars` に `symbols=["META"]` を指定すると、同一の ID に紐づく [FB と META の株価](docs/assets/ticker-history.svg)を取得できます。 |
| `as_of` | `fundamentals` に UTC オフセット付きの取引終了日時を指定すると、その時点までに EDGAR が受理した書類だけが対象になります。 |
| `reaction_date` | サンプルの `WIN` は [1 月 17 日の取引終了後](docs/assets/earnings-timing.svg)に決算を発表しました。発表を反映できる最初の終値は翌 18 日のものです。 |

[DuckLake](https://ducklake.select/) がローカルの Parquet ファイルを管理します。`snapshot` でデータのバージョンを指定できます。スナップショットの期限が切れた後も結果を再現できるように、[入力データを保存](docs/en/query/guide.md#reproduce-a-result)しておきます。

## 実データを同期する

[データソースを設定](docs/en/getting-started/configuration.md)し、サンプルとは別のデータベースを作成します。既定の保存先は `~/usequity` です。

- **SEC 提出書類**の取得には `SEC_USER_AGENT` に氏名と連絡先メールアドレスを設定します。初回の全件ダウンロードは約 3 GB です。
- **市場全体の日足**は 2016 年まで遡って取得できます。Alpaca と Massive の認証情報が必要です。

> **Windows ではデータベースのディレクトリを移動、改名、コピーしないでください。** コピーも元のファイルを参照するため、コピーのクリーンアップで元のデータを削除するおそれがあります。

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
```

[過去の株価を取得](docs/en/getting-started/quickstart.md#add-price-history) · [定期更新](docs/en/operations/runbook.md#schedule-a-daily-sync) · [MCP と OpenBB](docs/en/query/integrations.md) · [Yahoo ウォッチリスト](plugins/yahoo/README.md)

## プロジェクト

[貢献ガイド](CONTRIBUTING.md) · [ディレクトリ構成と開発時のチェック](docs/en/development.md) · [変更履歴](CHANGELOG.md) · [セキュリティ](SECURITY.md) · [中国 A 株向け CNEquity](https://github.com/rootSunc/CNEquity)

コードのライセンスは [Apache 2.0](LICENSE) です。データには各提供元の利用規約が適用されます。本プロジェクトは投資助言を提供しません。
