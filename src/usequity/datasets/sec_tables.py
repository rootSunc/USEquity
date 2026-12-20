"""Reading the tab-separated tables of SEC's data set zips with DuckDB.

The insider transactions and Form 13F data sets share a shape: text cells,
no quoting, dates like ``30-SEP-2026``. Each value is read as text and cast
here, so a malformed cell becomes null rather than failing the quarter.
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import polars as pl

#: ``read_csv`` options for one of the tables.
OPTIONS = (
    "delim='\t', header=true, quote='', escape='', all_varchar=true, "
    "strict_mode=false, null_padding=true"
)


def value(column: str | None, kind: pl.DataType) -> str:
    """SQL reading *column* (a text cell) as *kind*; ``NULL`` for no column."""
    if column is None:
        return "NULL"
    text = f"nullif(trim({column}), '')"
    if kind == pl.Date:
        return f"try_strptime({text}, '%d-%b-%Y')::DATE"
    if kind == pl.Float64:
        return f"TRY_CAST(replace({text}, ',', '') AS DOUBLE)"
    if kind in (pl.Int32, pl.Int64):
        return f"TRY_CAST({text} AS BIGINT)"
    if kind == pl.Boolean:
        return (
            f"CASE lower({text}) WHEN '1' THEN true WHEN 'true' THEN true WHEN 'y' THEN true "
            "WHEN '0' THEN false WHEN 'false' THEN false WHEN 'n' THEN false END"
        )
    return text


def unpack(path: Path, members: tuple[str, ...], folder: Path) -> None:
    """Write *members* of the zip at *path* into *folder*, found by file name.

    SEC sometimes puts a package's tables in a folder inside the zip
    (``01JUN2025-31AUG2025_form13f/INFOTABLE.tsv``), sometimes at its top.
    """
    with zipfile.ZipFile(path) as archive:
        found = {}
        for info in archive.infolist():
            name = info.filename.rsplit("/", 1)[-1]
            if name in members and not info.is_dir():
                found.setdefault(name, info)
        missing = [member for member in members if member not in found]
        if missing:
            raise ValueError(f"{path.name} lacks {', '.join(missing)}")
        for name, info in found.items():
            with archive.open(info) as source, open(folder / name, "wb") as target:
                shutil.copyfileobj(source, target, length=1 << 20)
