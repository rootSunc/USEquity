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
如果希望免供应商密钥并跳过首次 3 GB 批量下载，可在首次同步前从本地目录或 HTTPS 链接
校验并导入五表 SEC 预构建副本：

```sh
uv run useq sec verify <目录或链接>
uv run useq sec import <目录或链接>
uv run useq sync
```

副本的索引日期须在最近 30 天内。安装定时器前先阅读[日常更新](../operations/runbook.md)。

## 补齐历史行情

日常同步会检查近期交易日，重试之前未补齐的请求。要获取更早的行情，先在 `status` 输出中确认 `security_attributes` 已有数据，再按日期回补 Alpaca 日线和官方收盘价。下面以交易代码从 FB 改为 META 的那个月为例。

```sh
uv run useq sync --start 2022-06-01 --end 2022-06-30
uv run useq sync --official-closes --start 2022-06-01 --end 2022-06-30
uv run useq check
```

要从 2016 年开始逐月回补日线，运行 `uv run useq sync --start 2016-01-01`。加上 `--detach` 可转到后台执行，用 `uv run useq status` 查看进度。
