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

A scheduled sync runs a whole-lake check after the last attempt, even if some data is missing.
In **Runs**, open the separate `check` record. Its findings appear in `logs/verify.json`.
If the check stopped early, you may still see an older report. Compare its snapshot number
with the current lake and check `logs/update.log`.

### Interpret replay results

- An unpublished close means the replay found an official price that is absent from
  `official_closes`. The daily bar may use the last sale. A warning leaves the price unchanged.
- For an unresolved listing venue, verify the ticker, exchange and trading date.
- Check excluded placeholders separately from stored bars with zero volume.

### Verified last sales

In **Operations**, expand **Closing price evidence** under **Whole-lake check**.
Confirm the snapshot number, then compare the closing marker with the last sale.
Review their times, quantities and the cross-source evidence. If a previously
reviewed warning returns, check the evidence again for that ticker and session.

## Awaiting sync and gaps

With the daily timer enabled, **Awaiting sync** marks new session data or a new SEC index still due
for its first sync. It stays visible while the sync is queued, running or waiting for a network retry.
Refresh after the sync finishes to see **Covered** or **Gap**. If the scheduled time passes without a job,
check **Today's schedule**.

A morning sync can only process sessions that have already closed. A new target after the close usually
waits until the next morning. Older gaps, confirmed partial coverage and marked losses remain visible.

For corporate actions, the refresh date covers the whole table. A pending
refresh does not tell you whether an individual action is missing. Check the
latest report after the scheduled sync to see which gaps remain.

## Review repairs

**Sync failed, now repaired** means a later repair covered the failed or
incomplete steps. If only some gaps were repaired, check the original run
for outstanding issues.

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
switch the timer to the new code. The new copy must read the lake before it replaces the
timer; if the system refuses it, the previous timer stays. `useq schedule remove` removes the timer and keeps the lake.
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
