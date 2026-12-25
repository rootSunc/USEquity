# 数据源与密钥

执行 `uv run useq config` 查看当前设置位置。湖内的 `lake.toml` 控制来源分工、自选清单和 SEC 范围。
将 `configs/credentials.example.toml` 复制到仓库外的 `~/.config/usequity/credentials.toml`。
在 Unix 上先把权限设为 `600` 再填入凭证。环境变量优先。

| 来源 | 用途 | 环境变量 |
| --- | --- | --- |
| Alpaca | 日线、官方收盘、公司行动 | `APCA_API_KEY_ID` 和 `APCA_API_SECRET_KEY` |
| Massive | 市场覆盖、跨源核对、拆股与分红 | `MASSIVE_API_KEY` |
| SEC EDGAR | 申报、发行人、财务事实 | `SEC_USER_AGENT`，写明姓名与联系邮箱 |
| OpenFIGI | 查询证券标识符 | 可选的 `OPENFIGI_API_KEY` |
| FINRA | 场外卖空量与空头持仓 | 无需密钥 |
| 美国财政部 | 收益率曲线 | 无需密钥 |

用 `uv run useq sources` 检查生效的来源分配。全市场同步前确认两个行情源均已配置。
供应商历史数据和跨源报告保留在本地，分享结果前须核对来源条款。

回到[快速开始](quickstart.md)，或查看[来源不可用](../operations/troubleshooting.md#sources)。
