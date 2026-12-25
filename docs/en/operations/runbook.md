# Daily updates

## Read the console

Run `uv run useq serve --open` and select **Operations**. The default local address is
`http://127.0.0.1:8765/ops`. The console reads local state. Refresh after a sync.
In a checkout prefix the commands below with `uv run`. Select a different lake with
`useq --root DIRECTORY` before the subcommand.

1. Check the New York date, timer and write queue. The scheduled job and a manual sync can run at different times. [Check waiting and retries](troubleshooting.md#network).
2. Compare the target session with daily bars, official closes and FINRA volume. Allow 30 minutes after the scheduled close, including short sessions. SEC dissemination covers calendar days through yesterday UTC. A missing calendar or disabled source needs attention.
3. Review the latest run separately from older gaps. Open **Runs** for the step records and **Overview** for dataset history.
4. Compare the last whole-lake check with the current snapshot. Scheduled syncs run the check automatically. Use `useq check` after a manual sync or repair changes the snapshot.

[Diagnose a problem](troubleshooting.md) or inspect the independent [cross-source monitor](cross-source-monitor.md).
Monitor alerts are independent of sync exit codes.

## Daily whole-lake check

The timer runs one whole-lake check after the last sync attempt. It waits for pending network retries and checks what was written even if the final attempt reports gaps or failures. Other writes wait in the queue until the check finishes.

**Today's schedule** and **Recent syncs** use the same sync completion time. The check has its own completion time. When the job cannot be matched to a unique sync, the timeline retains the job end time.

Open **Runs** to inspect the separate `check` record. Findings appear in `logs/verify.json` and leave the sync exit code unchanged. If the check is interrupted, the previous complete report remains available. Check the snapshot number and `logs/update.log`.

### Interpret replay results

- Replay selects official closes independently from archived Alpaca prints. The largest closing auction determines the venue when present. Otherwise, replay prefers the complete Massive directory and individual listings for the session. Conflicting session records leave the venue unresolved.
- If the session directory omits the venue, the ticker, share class FIGI and composite FIGI must all match the latest active directory captured by that date. Without a complete session directory, replay looks up the security valid on that day in the earlier directory, then falls back to the local map. An inactive listing must match both the share class and its last trading date.
- An unpublished close means replay found an official close with no corresponding stored row. The daily bar may use the last sale even when the two prices agree. The check warns by default and leaves prices unchanged.
- Daily bars report how many placeholders were excluded. Replay excludes an unpublished bar only when both volume and trade count are zero and a complete Massive session shows no trading for that symbol. Every stored zero-volume bar still has to match its source.

### Verified last sales

Expand **Closing price evidence** under **Whole-lake check** in Operations to compare the last sale and listing venue marker, their times and sizes, the cross-source evidence and the review time. Check that the report and the lake have the same snapshot number.

The lake stores decisions by session and ticker in `reviews/official_closes.json`. Only an exact match to the reviewed evidence clears an unpublished-close warning. Checks continue offline after the session leaves the five-session window. A change to the daily bar, listing, reference close, closing prints or selected price triggers another review. Missing evidence and a newly published close also trigger review. Other dates and tickers follow the usual checks.

## Awaiting sync and gaps

With the daily timer enabled, **Awaiting sync** marks new session data or a new SEC index still due
for its first sync. It stays visible while the sync is queued, running or waiting for a network retry.
Refresh after the sync finishes to see **Covered** or **Gap**. If the scheduled time passes without a job,
check **Today's schedule**.

A morning sync can only process sessions that have already closed. A new target after the close usually
waits until the next morning. Older gaps, confirmed partial coverage and marked losses remain visible.

The whole-lake check lists daily bars, official closes and short volume as **Awaiting sync** until
their first eligible sync finishes. Corporate actions are checked by whole-table refresh. The period
is the calendar day before the last settled session. A new refresh can wait if the previous one was
covered. Its date does not imply that individual events for that day are missing.

The report records what was pending at check time. The automatic check after the sync warns about
any remaining gaps. Without an active timer or readable scheduling records, gaps still trigger warnings.

## Review repairs

**Sync failed, now repaired** means successful later `repair` runs linked by `origin_run`
together cover the failed and incomplete steps. Operations also checks the affected
sessions and the SEC index where applicable. Partial or unlinked repairs leave the original status in place.

**Repair details** shows data dates, execution times, affected datasets and snapshot changes.
Select a time to inspect the repair steps or **Original sync** for the original error and exit code.
The next target session and the whole-lake check have their own status.

## Schedule a daily sync

```sh
useq schedule install
useq schedule status
useq status
```

Installation registers a system timer for this lake, by default at 06:30 New York time.
A checkout installs a pinned copy of its current commit. Reinstall after an upgrade to
switch the timer to the new code. `useq schedule remove` removes the timer and keeps the lake.
Use `useq sync` to update manually. A write waits for other writers and can expire old snapshots.

## Where to look

| What to check | Where to look |
| --- | --- |
| A sync finished with gaps (exit 2) or a step failed (exit 3) | `uv run useq status`, **Runs** and `logs/update.log` |
| Missing identities, estimated payouts or source replay coverage | `quality` and `replay` in the lake's `logs/verify.json` |
| A daily run is waiting or retrying | `uv run useq schedule status` and `logs/schedule.json` |
| When bars, closes and short volume first arrived | `uv run useq readiness report` |

## Maintenance commands

Prefix these commands with `uv run` in a checkout.

| Task | Commands |
| --- | --- |
| Start from an SEC copy | `useq sec export DIR` creates a five-table copy. Use `useq sec verify DIR` to check files against a trusted manifest, then `useq sec import DIR` in a new lake before syncing. The index must be no more than 30 days old. |
| Switch price sources | Review `useq sources` first. `useq sync --start 2016-01-01 --replace` covers every stored session and replaces affected tables in one snapshot. |
| Stop requesting permanently unavailable data | Preview with `useq mark-lost DATASET --start DATE --end DATE --reason "..."`. Add `--apply` to record the loss or `--withdraw --apply` to reopen the period. |
| Sample data availability | `useq readiness plan --start DATE` lists a 28-day survey. Run `useq readiness probe --start DATE --journal FILE` every five minutes with a fixed start date. Use `useq readiness report --journal FILE --trial 05:30` to evaluate an earlier schedule. |
| Review storage changes | `useq clean --dry-run` previews cleanup. `useq upgrade` lists pending migrations. `useq upgrade --apply` backs up the catalog and applies them. |
