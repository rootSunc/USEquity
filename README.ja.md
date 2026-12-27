# USEquity

[![CI](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml/badge.svg)](https://github.com/rootSunc/USEquity/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-green)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · **日本語** · [Español](README.es.md) · [Français](README.fr.md)

**USEquity は米国株のバックテストに使えるローカルデータベースです。** ティッカーが変わっても同じ銘柄を追跡でき、上場廃止時の受取額をリターンに反映できます。SEC への提出書類は、指定時点までに受理されたものに絞り込めます。

日足、コーポレートアクション、SEC 提出書類をローカルの Parquet ファイルに保存し、[DuckLake](https://ducklake.select/) で管理します。Python、SQL、`useq` コマンドから利用できます。

[サンプルを試す](#サンプルを試す) · [データソースの設定](#データソースの設定) · [過去のデータを調べる](#過去のデータを調べる) · [収録範囲](#収録範囲) · [運用ガイド](docs/en/operations/runbook.md)

## サンプルを試す

2024 年 1 月に架空の 4 銘柄に **10,000 ドル**を投資し、毎営業日、各銘柄の比率が均等になるように調整します。各銘柄の最終終値で評価すると月末は **11,159 ドル**（+11.59%）、上場廃止時の受取額を反映すると **9,759 ドル**（−2.41%）になります。

![1 月 12 日に DEAD が最終終値の半額で買収され、月末の評価額に約 1,400 ドルの差が生じます。](docs/assets/delisting-returns.svg)

Python 3.11 以上と [uv](https://docs.astral.sh/uv/) があれば、アカウントや API キーなしで再現できます。

```sh
git clone https://github.com/rootSunc/USEquity.git
cd USEquity
uv sync --locked
uv run python examples/delisting_returns.py
```

### 1,400 ドルの差が生じた理由

スクリプトは `sample-lake/` を作成し、既にあれば再利用します。`uv run useq --root sample-lake serve --open` で **returns** を開き、開始日と終了日を **2024 年 1 月 12 日**に設定してください。先頭の `DEAD` は終値で 1% 上昇しましたが、買収で受け取った現金は終値の半額でした。

![1 月 12 日のコンソール。DEAD の ret は 0.01、delisting_return は −0.5、delisting_basis は cash_merger です。](docs/assets/console-returns.png)

サンプルは 1 か月分のため、取引カレンダーの古さや欠損に関する警告が出ることがあります。Ctrl+C でコンソールを終了し、次の DuckDB SQL で 2 件の上場廃止を確認できます。

```sh
uv run useq --root sample-lake query "
  SELECT trade_date, symbol,
         delisting_return,
         delisting_basis
  FROM returns
  WHERE delisting_return IS NOT NULL
  ORDER BY trade_date"
```

| 銘柄 | 上場廃止時のリターン | 評価方法 |
| --- | ---: | --- |
| `DEAD` | −50% | 1 月 12 日、現金による買収。対価は最終終値の半額 |
| `LATE` | 0% | 1 月 24 日、受取額を最終終値で推定 |

### 取引終了後の決算発表をどう扱うか

`WIN` の決算発表はニューヨーク時間の **1 月 17 日 16:05** で、取引終了の 5 分後です。発表を反映できる最初の終値は 1 月 18 日のものです。

![1 月 17 日 16 時に取引が終了し、16 時 5 分に決算発表。反応を測る最初の取引日は 1 月 18 日です。](docs/assets/earnings-timing.svg)

同じディレクトリで `uv run python` を実行し、Polars のデータフレームで `reaction_date` を確認します。

```python
from usequity import open_lake

lake = open_lake("sample-lake")
events = lake.load(
    "earnings_announcements",
    columns=[
        "event_date",
        "timing",
        "reaction_date",
    ],
)
print(events)
```

同じデータで[決算発表後のドリフトとモメンタムの例](examples/README.md)も試せます。

## データソースの設定

実データはサンプルとは別に保存します。環境変数を設定するか、リポジトリの外に[認証情報ファイル](docs/en/getting-started/configuration.md)を作成します。

| データ | 設定 |
| --- | --- |
| SEC 提出書類・財務データ | `SEC_USER_AGENT` に氏名と連絡先メールアドレスを指定 |
| 市場全体の株価・コーポレートアクション | [Alpaca](https://alpaca.markets/) の `APCA_API_KEY_ID` と `APCA_API_SECRET_KEY`、[Massive](https://massive.com/) の `MASSIVE_API_KEY` を設定 |
| ウォッチリスト | 非公式の [Yahoo プラグイン](plugins/yahoo/README.md)を `lake.toml` で設定。キーは不要ですが、上場廃止銘柄は含まれません |

保存先は既定で `~/usequity` です。変更する場合は初期化前に `USEQUITY_ROOT` を設定します。

> **Windows ではデータベースのディレクトリを移動、改名、コピーしないでください。** 移動や改名をするとファイルを参照できなくなります。コピーも元のファイルを参照するため、コピーのクリーンアップで元のデータが削除されるおそれがあります。

```sh
uv run useq init      # 初回のみ
uv run useq doctor    # 設定を確認
uv run useq sources   # データソースを確認
uv run useq sync      # 初回の SEC 取得は約 3 GB
uv run useq status    # 収録範囲を確認
```

Alpaca と Massive を設定し、`status` で `security_attributes` にデータがあることを確認します。次に FB が META に変わった月の日足を取得し、公式終値を補います。

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
```

`uv run useq sync --start 2016-01-01 --detach` で 2016 年以降の日足をバックグラウンドで取得できます。`uv run useq schedule install` で[毎日の更新](docs/en/operations/runbook.md)を設定すると、既定ではニューヨーク時間の 06:30 に実行されます。

## 過去のデータを調べる

**ティッカー変更をまたいで追跡する。** 2022 年 6 月の `META` を検索すると、変更前の `FB` と変更後の `META` が同じ `security_id` で返ります。

![2022 年 6 月 8 日までは FB、9 日からは META。銘柄の識別子は共通です。](docs/assets/ticker-history.svg)

```python
from usequity import open_lake

lake = open_lake()
bars = lake.load(
    "daily_bars",
    symbols=["META"],
    start="2022-06-01",
    end="2022-06-30",
    adjust="total_return",
)
prices = bars.select(
    "trade_date", "security_id",
    "symbol", "close", "adj_close",
)
print(prices)
```

**開示時点を指定する。** SEC データの取得後、`as_of` を使って、ニューヨーク時間の 2024 年 5 月 2 日の取引終了時点までに EDGAR が受理した書類に絞ります。

```python
from usequity import open_lake

facts = open_lake().load(
    "fundamentals",
    symbols=["AAPL"],
    as_of="2024-05-02T16:00:00-04:00",
)
print(facts.head())
```

**結果を再現する。** `snapshot` は保存データのバージョンを、`as_of` はその時点で利用できた情報の範囲を指定します。長期の研究では、定期クリーンアップの前に[入力データを保存して再実行](docs/en/query/guide.md#reproduce-a-result)できるようにします。

## 収録範囲

| 分野 | 主なデータ |
| --- | --- |
| 株価・リターン | 2016 年以降の通常取引時間の日足、公式終値、株式分割、配当、調整係数、上場廃止時のリターン |
| 銘柄履歴 | 上場、ティッカー変更、上場廃止、業種コード |
| 財務 | SEC 提出書類、XBRL、米国会計基準（US GAAP）と国際財務報告基準（IFRS）の一部の項目、株式数、決算発表日 |
| 保有状況 | 内部者取引（様式 3、4、5）、機関投資家の保有銘柄（13F） |
| 空売り | 取引所外の空売り出来高、空売り残高、決済不履行 |
| 市場の広がりとバリュエーション | `market_breadth` で値上がり・値下がり銘柄数と配当込みの52週高値・安値を集計。`valuation_metrics` で時価総額、PER、PBR、PSR を取得 |
| 金利・マクロ指標 | 米国債のイールドカーブ（日次）と、FRED から取得する `macro_indicators`（VIX、ハイイールド債スプレッド、実効FF金利） |

FRED でダウンロードできるハイイールド債スプレッドは直近3年分です。`end` は観測日で絞り込みます。CSV に公表時刻と改訂履歴がないため、`macro_indicators` に `as_of` を指定するとエラーになります。

取引所上場株式、ADR、ETF、クローズドエンド型ファンドが対象です。OTC 銘柄、オプション、時間外取引は含みません。

リターン計算前に `security_id` の欠損を確認してください。`returns.flags` の `delisting_return_estimated` は最終終値による推定値、`delisting_return_missing` は受取額が不明な欠損値を示します。

[算出方法と制約](docs/methodology.md) · [テーブルと列](contracts/v1.0.0.json) · [Python と SQL](docs/en/query/guide.md)

## 関連資料

- **導入と運用** · [クイックスタート](docs/en/getting-started/quickstart.md) · [日常運用](docs/en/operations/runbook.md)
- **連携** · [読み取り専用 MCP サーバー](docs/en/query/integrations.md#mcp) · [OpenBB](plugins/openbb/README.md) · [Alpaca の株価情報](docs/en/query/integrations.md#quotes)
- **プロジェクト** · [変更履歴](CHANGELOG.md) · [セキュリティ](SECURITY.md) · [中国 A 株向け CNEquity](https://github.com/rootSunc/CNEquity)

コードのライセンスは [Apache 2.0](LICENSE) です。データの共有や商用利用の前に各提供元の利用規約をご確認ください。本プロジェクトは投資助言を提供しません。
