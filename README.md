# USEquity

开源、自托管的美股数据湖，面向个人投资研究。它是 [EquityLake Core](https://github.com/rootSunc/CNEquity/tree/main/src/equitylake_core) 上的美股市场包，与 [CNEquity](https://github.com/rootSunc/CNEquity) 共用同一个引擎。

> 0.2 基于 EquityLake Core，目前只有交易日历一个数据集。

## 原则

**宽松接入、明确质量、保留来源、谨慎推导。** 目标是可信地使用不完美的免费数据，而不是提供专业终端级别的保证。

- 缺失就是缺失：不补造、不插值，来源暂时不可用时保留旧数据。
- 只有结构性错误才拒收一行数据（主键缺失、类型损坏、`high < low` 一类的悖论）；其余问题作为标记随数据保存。
- 质量等级是使用建议，不是入库门槛。详见[共享数据质量契约](https://github.com/rootSunc/CNEquity/blob/main/docs/zh/architecture/data-quality-contract.md)。

## 第一版范围

全市场（NMS 上市的普通股、ADR、ETF、封闭式基金）、日频、2016 年起，全部来自免费来源。

| 数据集 | 内容 | 状态 |
|---|---|---|
| `trading_calendar` | 交易日、开收盘时间、半日市 | 可用 |
| `securities`、`symbol_history` | 证券身份，代码在哪段时间指向哪只证券 | 计划中 |
| `daily_bars` | 未复权日线 | 计划中 |
| `corporate_actions`、`adj_factors` | 拆股、分红及复权因子 | 计划中 |
| `issuers`、`filings`、`financial_facts`、`fundamentals` | SEC 申报与 XBRL 财务 | 计划中 |

不做：盘前盘后、分钟线、逐笔、OTC、实时行情。

## 安装

需要 Python 3.11 及以上和 [uv](https://docs.astral.sh/uv/)。内核目前随 CNEquity 仓库一起开发，按路径依赖：把 CNEquity 检出到本仓库的相邻目录（`../CNEquity`），然后在本仓库里

```sh
uv sync
```

## 使用

```sh
uv run usequity init      # 建一个空湖，默认在 data/us-lake
uv run usequity update    # 把所有数据集更新到今天；没有变化就不产生新版本
uv run usequity status    # 每个数据集有多少行、覆盖哪段时间
uv run usequity load trading_calendar --start 2026-11-01 --end 2026-11-30
```

湖目录依次取自 `--root`、环境变量 `USEQUITY_ROOT`、`data/us-lake`。

```python
from usequity import open_lake

lake = open_lake()
calendar = lake.load("trading_calendar", start="2026-01-01")   # Polars DataFrame
lake.load("trading_calendar", snapshot=3)                      # 钉住湖的一个版本
```

## 开发

```sh
uv run ruff check src tests && uv run ruff format --check src tests
uv run pytest
```

一个数据集一个目录（`src/usequity/datasets/<名>/`）：`spec.py` 声明列、主键、分区和硬性检查，其余文件说明数据从哪来。新增数据集不需要改引擎。
