from __future__ import annotations

import re


def normalize_symbol(symbol):
    """Class-suffix spellings differ by source (BRK.B, BRK-B, BRK/B, BRK B)."""
    return re.sub(r"[.\-/ ]", ".", symbol.strip().upper())
