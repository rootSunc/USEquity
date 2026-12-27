# Cross-source monitor

Use this optional monitor to compare Alpaca and Massive daily prices and
inspect intraday trades. It shares your sync credentials and rate limits.
Reports contain market data. Keep them local. An alert leaves your stored
prices and quality flags unchanged.

## Operating the monitor

Use a dedicated virtual environment and keep it installed for the lifetime of the timer.
The timer stores the absolute path of its Python interpreter. Daily sync upgrades
can delete older environments in `tool-pins/usequity` even while a timer is
registered, so the monitor refuses to install there. Use the same environment
for status checks and removal. Choose the first completed session for `--since`.

```sh
python -I -m usequity.monitor --root "$HOME/usequity" install --since 2026-12-21
python -I -m usequity.monitor --root "$HOME/usequity" status
python -I -m usequity.monitor --root "$HOME/usequity" remove
```

The timer checks the previous session from 07:30 New York time and
catches up after sleep. Early-close days skip the 15:42 check. To check a
due session once, use `tick --since YYYY-MM-DD` with the same interpreter
and root. Removing the timer preserves your reports.

Read `logs/cross-source/latest.json` for the latest attempt and `YYYY-MM-DD.json` in the same folder for each completed session. On macOS, the timer also writes a one-line summary to `monitor.log`. Use `status` for the timer state and outstanding dates.

If `status` reports `timer.interpreter_error`, check the registered interpreter
even if the scheduler reports the timer as active. Before moving a timer,
record its `since` date and remove the old registration. If its interpreter
has disappeared, verify the command and lake in the system scheduler and
remove only the matching monitor entry. Install from the new environment
with the original start date. Completed reports are reused.

| Result | Exit on check | Meaning |
| --- | --- | --- |
| clear | 0 | No discrepancy found. An idle tick also exits 0 without publishing a report. |
| alert | 1 | Review the dated report. The monitor does not alter prices, counts or flags. |
| incomplete | 2 | A source, coverage or consistency check failed. Check again in 30 minutes. Status also returns 2 if the timer is missing, inactive or behind. |

## Interpreting a report

In **Operations**, select **Alert** on the latest cross-source check to expand the details. Search by ticker, switch between daily prices and 15:42 trades, or filter by price field. The tabs count matching symbols. A symbol can have several price discrepancies.

- **Prices** shows Alpaca minus Massive for each daily price. Compare
  the last sale separately from the official close. For a discrepancy,
  check the first matching minute and the 09:28–09:31 New York window.
  The first match cannot confirm which trade a provider used.
- **Volume** compares eligible Alpaca SIP trades with the 15:42 minute
  bar across all daily symbols. Keep missing minutes separate from zero
  trades. Check the [Alpaca conditions](https://docs.alpaca.markets/us/docs/market-data-faq)
  and [Massive's aggregation notes](https://massive.com/knowledge-base/article/how-does-massive-create-aggregate-bars)
  before comparing fractional volumes.
- **Overlap** lists symbols with both kinds of discrepancies.

Refresh **Operations** if a report changed. Review the dated report before
deciding whether to repair the lake.

## Auditing consecutive sessions

Run this read-only script from the checkout with an interpreter that has the monitor installed. The first session on or after the start date anchors the window. The default length is 20 trading sessions.

```sh
python scripts/monitor_window.py --root "$HOME/usequity" --since 2026-12-21
python scripts/monitor_window.py --root "$HOME/usequity" --since 2026-12-21 --full
```

A short session requires a report with an explicit early close. It contributes no 15:42 observation. With `--full`, the end date extends until there are 20 regular sessions. No date is skipped for a missing observation. Use `--days N` to change the window size.

Exit 0 means every expected report passed the coverage and volume consistency checks. Both clear reports and completed alerts count. Exit 2 means the window is incomplete. Check the per-day state for dates that are not due yet, retries, missing files or invalid reports. Totals for an incomplete window cover checked regular sessions only. The pooled rate weights each compared symbol and day equally. The median rate weights each day equally. A repeated symbol may have different coverage across sessions.

For an offline volume replay, replace `--root` with `--historical DIRECTORY`. Supply one `YYYY-MM-DD.json` per session with the monitor's `day`, `volume` and `status` fields and an explicit `"mode": "historical-volume"`. Keep these files outside production logs. The script never requests market data or modifies either directory.
