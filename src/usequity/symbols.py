"""How a ticker is written, and which tickers are not securities at all.

The lake writes a symbol in upper case with a dot before a share class
(``BRK.B``). Common stocks, ADRs, ETFs and closed-end funds are written the
same way by every source used here. Preferred shares, warrants, rights and
units are not (``ABRpD``, ``ABR.PRD``, ``ABR-D``), and have no bars in this
version: a symbol that is not :func:`plain` is left out.

Exchanges also run test issues through the live tape: symbols that trade so
systems can be checked, at prices like 10, 25 or 10,000, and that are no
security. Vendors pass them on (2026-11-16 had twenty), and the reference
list does not know them. :func:`test_issue` recognises them by Nasdaq
Trader's own list (its "Test Issue" flag, 2026-11-17) and by the naming
the exchanges use for them, which also covers ones no longer listed
(``ZZZTS``, ``MTEST.A``, ``NTEST.A`` traded 2016 to 2019).
"""

from __future__ import annotations

import re

_PLAIN = re.compile(r"^[A-Z]+(\.[A-Z])?$")

#: Every symbol Nasdaq Trader's traded-symbol directory flagged as a test issue on 2026-11-17.
TEST_ISSUES = frozenset(
    "ATEST ATEST.A ATEST.B ATEST.C CBO CBX CTEST CTEST.E CTEST.G CTEST.L CTEST.O CTEST.S "
    "CTEST.V IGZ MTEST NTEST NTEST.A NTEST.B NTEST.C PTEST ZAZZT ZBZX ZBZZT ZCZZT ZEXIT "
    "ZIEXT ZJZZT ZTEST ZVV ZVZZT ZWZZT ZXIET ZXYZ.A ZXZZT ZZZTA ZZZTE ZZZTT ZZZTX".split()
)
#: The exchanges' test naming: NYSE's ATEST/CTEST/MTEST/NTEST/PTEST families with any
#: class, Nasdaq's Z?ZZT and ZZZT? series.
_TEST = re.compile(r"^(?:[ACMNP]TEST(?:\.[A-Z])?|Z[A-Z]ZZT|ZZZT[A-Z])$")


def plain(symbol: str) -> bool:
    """Whether every source spells *symbol* this way, and it is a security, not a test issue."""
    return bool(_PLAIN.match(symbol)) and not test_issue(symbol)


def test_issue(symbol: str) -> bool:
    """Whether *symbol* is an exchange's test issue rather than a security."""
    return symbol in TEST_ISSUES or bool(_TEST.match(symbol))
