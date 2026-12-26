"""Bound the working set without truncating lookbacks, handovers or acquirer prices."""

from __future__ import annotations

from collections import defaultdict

import polars as pl

from usequity.datasets.corporate_actions.disclosures import RECEIPTS

#: Aim for about a year of the US large-cap universe in each group.
BATCH_ROWS = 650_000


def groups(
    history: pl.DataFrame,
    actions: pl.DataFrame,
    sizes: dict[str, int],
    limit: int,
    *,
    otc: pl.DataFrame | None = None,
) -> list[list[str]]:
    """Connected components of tickers, including reused symbols and stock deals."""
    edges = defaultdict(set)
    for symbol, sid in history.select("symbol", "security_id").iter_rows():
        if sid:
            # Namespace identifiers separately from tickers.
            edges[symbol].add((sid,))
            edges[(sid,)].add(symbol)
    for symbol, other in (
        actions.filter(pl.col("action_type") == "stock_merger")
        .select("symbol", "new_symbol")
        .iter_rows()
    ):
        if other:
            edges[symbol].add(other)
            edges[other].add(symbol)
    if otc is not None:
        for symbol, other in (
            otc.filter(outcome="stock_merger").select("symbol", "new_symbol").iter_rows()
        ):
            edges[symbol].add(other)
            edges[other].add(symbol)
    for r in RECEIPTS:
        if r.recipient and r.symbol in sizes:
            edges[r.symbol].add(r.recipient)
            edges[r.recipient].add(r.symbol)
    seen = set()
    batch = []
    total = 0
    result = []
    for symbol in sorted(sizes):
        if symbol in seen:
            continue
        queue = [symbol]
        while queue:
            node = queue.pop()
            if node in seen:
                continue
            seen.add(node)
            if isinstance(node, str):
                batch.append(node)
                total += sizes.get(node, 0)
            queue.extend(edges[node] - seen)
        if total >= limit:
            result.append(sorted(batch))
            batch = []
            total = 0
    if batch:
        result.append(sorted(batch))
    return result


def compute(
    bars,
    factors,
    history,
    events,
    actions,
    filings,
    types,
    *,
    otc: pl.DataFrame | None = None,
    limit=BATCH_ROWS,
) -> pl.DataFrame:
    """Derive each complete chain once, releasing joins before the next group."""
    from usequity.datasets.returns.derive import derive

    if bars.height <= limit:
        return derive(bars, factors, history, events, actions, filings, types, otc=otc)
    sizes = dict(bars.group_by("symbol").len().iter_rows())
    blocks = groups(history, actions, sizes, limit, otc=otc)
    lookup = {symbol: i for i, group in enumerate(blocks) for symbol in group}
    numbered = bars.with_columns(
        _batch=pl.col("symbol").replace_strict(lookup, return_dtype=pl.Int32)
    )
    parts = numbered.partition_by("_batch", as_dict=True, include_key=False)
    del numbered
    frames = []
    for i, group in enumerate(blocks):
        frame = parts.pop((i,))
        held = pl.col("symbol").is_in(group)
        spans = history.filter(held)
        own = pl.col("security_id").is_in(spans["security_id"].implode())
        part = derive(
            frame,
            factors.filter(held),
            spans,
            events.filter(own),
            actions.filter(held),
            filings,
            types.filter(own),
            otc=otc.filter(own) if otc is not None else None,
        )
        if part.height != frame.height:
            raise ValueError("returns: expected one row per bar")
        frames.append(part)
    return pl.concat(frames).sort("trade_date", "symbol")
