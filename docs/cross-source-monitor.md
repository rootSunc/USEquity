# Cross-source monitor

An optional local timer reads a completed Alpaca daily session, compares it with fresh Massive unadjusted bars, and inspects the SIP. It uses the configured source permissions, credentials, retry policies and shared rate limits. It never writes a dataset, replaces a quality flag or claims a sync. The output is private market data. There is no notification to an external service.

## Operating the monitor

Use the Python interpreter of a stable installation containing this module. The timer keeps its absolute path. Choose the first completed session to inspect for `--since`. The timer runs independently of the lake's ordinary sync.

```sh
python -I -m usequity.monitor --root "$HOME/usequity" install --since 2026-12-21
python -I -m usequity.monitor --root "$HOME/usequity" status
python -I -m usequity.monitor --root "$HOME/usequity" remove
```

At 07:30 New York time each preceding session becomes due. A tick also catches up after sleep, one session at a time. Early-close days skip 15:42 explicitly. Days with no session are skipped. The monitor has a separate lock, label and log. To check a due session once, use `tick --since YYYY-MM-DD` with the same interpreter and root. Completed dates are skipped. Removing the timer preserves all results.

Read `logs/cross-source/latest.json` for the latest attempt and `YYYY-MM-DD.json` in the same folder for each completed session. On macOS, the timer also writes a one-line summary to `monitor.log`. Use `status` for the timer state and outstanding dates.

| Result | Exit on check | Meaning |
| --- | --- | --- |
| clear | 0 | No discrepancy found. An idle tick also exits 0 without publishing a report. |
| alert | 1 | Review the dated report. The monitor does not alter prices, counts or flags. |
| incomplete | 2 | A source, coverage or consistency check failed. A dated `.retry` file preserves progress and schedules another attempt after 30 minutes. Other dates remain eligible. Status also returns 2 if the timer is missing, inactive or behind. |

## Interpreting a report

In **Operations**, select **Alert** on the latest cross-source check to expand the details. Search by ticker, switch between daily prices and 15:42 trades, or filter by price field. The tabs count matching symbols. A symbol can have several price discrepancies.

Daily deltas are Alpaca minus Massive. First match is the first regular-session minute when the same Massive field matched its daily value, in New York time. Trade deltas are eligible Alpaca SIP totals minus the minute bar. Other issues list the symbol and type. Refresh Operations if the report changed while you were reading it.

- `prices` compares the entire daily universe, using the existing daily tick and relative tolerances. The close comparison uses the last trade, separate from the official close. Missing or stale flags are recorded. For the differing fields, the monitor fetches Massive minutes per symbol, identifies the first matching regular-session minute and inspects 09:28–09:29 and 09:30–09:31 New York separately. These windows cover symbols with a daily difference only. A null minute has no comparison. First occurrence does not establish which print the vendor used.
- `volume` inspects 15:42 for all daily symbols, even when daily prices agree. Deltas are counted SIP trades minus Alpaca minute values. Bars without price-eligible trades and unpaired observations are reported separately. An absent bar is never assumed to represent zero trades. One-share venue D odd lots are a diagnostic count only. They are included under the [Alpaca conditions](https://docs.alpaca.markets/us/docs/market-data-faq). See also [Massive's aggregation notes](https://massive.com/knowledge-base/article/how-does-massive-create-aggregate-bars).
- `overlap` identifies symbols in both groups. The volume details include Massive’s 15:42 counts and volume when available. Do not equate fractional volume across sources without verifying their precision.
- A session with many differences may take several minutes or longer, especially at the default five Massive requests per minute. Intraday response bodies are transient. Review the dated JSON before considering a separate data repair.

## Auditing consecutive sessions

Run this read-only script from the checkout with an interpreter that has the monitor installed. The first session on or after the start date anchors the window. The default length is 20 trading sessions.

```sh
python scripts/monitor_window.py --root "$HOME/usequity" --since 2026-12-21
python scripts/monitor_window.py --root "$HOME/usequity" --since 2026-12-21 --full
```

A short session requires a report with an explicit early close. It contributes no 15:42 observation. With `--full`, the end date extends until there are 20 regular sessions. No date is skipped for a missing observation. Use `--days N` to change the window size.

Exit 0 means every expected report passed the coverage and volume consistency checks. Both clear reports and completed alerts count. Exit 2 means the window is incomplete. Check the per-day state for dates that are not due yet, retries, missing files or invalid reports. Totals for an incomplete window cover checked regular sessions only. The pooled rate weights each compared symbol and day equally. The median rate weights each day equally. A repeated symbol may have different coverage across sessions.

For an offline volume replay, replace `--root` with `--historical DIRECTORY`. Supply one `YYYY-MM-DD.json` per session with the monitor's `day`, `volume` and `status` fields and an explicit `"mode": "historical-volume"`. Keep these files outside production logs. The script never requests market data or modifies either directory.
