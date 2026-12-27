# Sources and keys

Run `uv run useq config` to locate the active settings. A lake's `lake.toml` controls
source roles, the watchlist and the SEC scope. Keep credentials outside the checkout.
Copy `configs/credentials.example.toml` to `~/.config/usequity/credentials.toml`.
On Unix set permissions to `600` before editing. Environment variables take precedence.

| Source | Use | Environment |
| --- | --- | --- |
| Alpaca | Daily bars, official closes, corporate actions (free tier available) | `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` |
| Massive *(formerly Polygon.io)* | Market coverage, checks, splits and dividends (free tier available) | `MASSIVE_API_KEY` |
| SEC EDGAR | Filings, issuers, financial facts, Form 4 & 13F | `SEC_USER_AGENT` with name and contact address |
| OpenFIGI | Identifier lookup | Optional `OPENFIGI_API_KEY` |
| FINRA | Off-exchange volume and short interest | No key |
| Treasury | Yield curve | No key |
| FRED | VIX, US high-yield spread and effective federal funds rate | No key |

Use `uv run useq sources` to inspect effective assignments. Confirm both price sources
before a full-market sync. Historical vendor data and cross-source reports stay local.
Check the applicable terms before sharing any output.

Return to [Quickstart](quickstart.md) or inspect [missing sources](../operations/troubleshooting.md#sources).
