# 快速开始

## 无需供应商密钥即可体验

准备 Python 3.11 或以上和 [uv](https://docs.astral.sh/uv/)，在仓库根目录执行以下命令。
首次安装或建湖可能要下载依赖和 DuckDB 扩展。

```sh
uv sync --locked
uv run python examples/momentum.py
uv run useq --root sample-lake serve --open
```

示例在当前目录创建或复用 `sample-lake/`，用虚构数据演示 2024 年 1 月的交易和退市。
在「总览」中打开 `daily_bars`，查看 `WIN`。运维页会按真实时钟核对这个历史样本，
因此可能提示交易日历落后。用 Ctrl+C 关闭控制台。

可以接着在同一座湖上试用 [Python 与 SQL](../query/guide.md)。

## 另建真实湖

先[选择数据源](configuration.md)。以下命令省略 `--root sample-lake`，默认位置为
`~/usequity`，也可以用 `USEQUITY_ROOT` 指定。

```sh
uv run useq init
uv run useq doctor
uv run useq sources
uv run useq sync
uv run useq status
uv run useq serve --open
```

空目录只需初始化一次。同步会访问启用的来源并写入快照。首次全量加载 SEC 可能下载约 3 GB。
安装定时器前先阅读[日常更新](../operations/runbook.md)。
