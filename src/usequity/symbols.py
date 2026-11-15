"""How a ticker is written.

The lake writes a symbol in upper case with a dot before a share class
(``BRK.B``). Common stocks, ADRs, ETFs and closed-end funds are written the
same way by every source used here. Preferred shares, warrants, rights and
units are not (``ABRpD``, ``ABR.PRD``, ``ABR-D``), and have no bars in this
version: a symbol that is not :func:`plain` is left out.
"""

from __future__ import annotations

import re

_PLAIN = re.compile(r"^[A-Z]+(\.[A-Z])?$")


def plain(symbol: str) -> bool:
    """Whether every source spells *symbol* this way."""
    return bool(_PLAIN.match(symbol))
