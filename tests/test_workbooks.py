from decimal import Decimal

import pytest

from usequity import LakeError
from usequity.public_workbooks import Cell, numeric, read_sheets


def test_missing_cells_and_exact_zero():
    assert numeric(Cell()) == (None, False)
    assert numeric(Cell("n", "0")) == (Decimal(0), False)
    with pytest.raises(LakeError):
        read_sheets(b"", [])
