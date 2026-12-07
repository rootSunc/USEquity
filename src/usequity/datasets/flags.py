"""Flags: what is known to be off about a stored row, in words each dataset declares.

A dataset with a ``flags`` column lists every flag it may carry and what it
means. The list is the contract: a row carrying a flag that is not on it is
refused on write, like any row that breaks a rule.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from equitylake_core.spec import Rule

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")


def declared(vocabulary: Mapping[str, str]) -> Rule:
    """The rule that refuses a row carrying a flag *vocabulary* does not list."""
    for name, meaning in vocabulary.items():
        if not _NAME.match(name):
            raise ValueError(f"flag {name!r}: lower-case letters, digits and underscores")
        if not meaning.strip():
            raise ValueError(f"flag {name}: say what it means")
    listed = ", ".join(f"'{name}'" for name in sorted(vocabulary))
    return Rule("flags_declared", f"list_has_all([{listed}]::VARCHAR[], flags)")
