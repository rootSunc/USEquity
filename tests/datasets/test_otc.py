"""Public formats are tested with invented issuers and short example tapes."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from usequity.datasets.otc_settlements import finra

DATA = Path(__file__).parents[1] / "fixtures" / "finra"
PAGE = (DATA / "otc-daily-list.json").read_bytes()


class Tape:
    def _each(self, requests, answer):
        return [answer(request) for request in requests]


def test_daily_list_revisions_and_filtering(monkeypatch):
    (item,) = finra.parse_page(PAGE)
    assert item.move and not item.successor
    revised = replace(item, revision=date(2021, 6, 24), comment="Revised")
    assert finra.latest([revised, item, item]) == [revised]
    with pytest.raises(ValueError, match="Conflicting"):
        finra.latest([item, replace(item, successor="B")])
    seen = []

    class Server(Tape):
        def fetch(self, req):
            data = json.loads(req.body)
            field = data["domainFilters"][0]
            seen.append((field["fieldName"], data["offset"]))
            assert field["values"] == ["EXMPQ"]
            return PAGE if len(seen) == 1 else b"[]"

    monkeypatch.setattr(finra, "PAGE", 1)
    assert finra.notices(Server(), ["EXMPQ", "EXMPQ"]) == [item]
    assert seen == [("oldSymbolCode", 0), ("oldSymbolCode", 1), ("newSymbolCode", 0)]
    seen.clear()
    with pytest.raises(ValueError, match="Unfiltered"):
        finra.notices(type("Server", (Tape,), {"fetch": lambda *_: PAGE})(), ["B"])


def test_historical_daily_list_preserves_multiline_comments_and_dates():
    (item,) = finra.parse_archive((DATA / "otc-archive.psv").read_bytes())
    assert (
        item.symbol == "EXMP" and item.successor == "EXMPQ" and item.effective == date(2017, 4, 21)
    )
    assert item.comment == "Update to the listed symbol"
    assert finra.archive_request(item.announced.date()).url.endswith("DL_04202017.txt")
    with pytest.raises(ValueError):
        finra.parse_archive(b"<html>not an archive</html>")
    with pytest.raises(ValueError):
        finra.parse_page(b'{"error":"unavailable"}')


def test_otc_volume_is_not_an_exchange_price_or_a_short_sale_count():
    day = date(2022, 2, 1)
    body = (
        b"Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n20220201|ABCQ|4|0|18|O\n1\n"
    )
    assert finra.orf_request(day).url.endswith("/FORFshvol20220201.txt")
    assert finra.traded_volume(body, day, "ABCQ") == 18
    assert finra.traded_volume(body, day, "ABC") is None
    with pytest.raises(ValueError):
        finra.traded_volume(body.replace(b"|O", b"|Q"), day, "ABCQ")
    with pytest.raises(ValueError):
        finra.traded_volume(body, date(2022, 2, 2), "ABCQ")


def test_http_no_content_ends_one_side_of_the_lookup_only():
    from equitylake_core.source import FetchError

    class Server(Tape):
        def fetch(self, req):
            key = json.loads(req.body)["domainFilters"][0]["fieldName"]
            if key == "newSymbolCode":
                raise FetchError(req, "no data", 204)
            return PAGE

    assert finra.notices(Server(), ["EXMPQ"]) == finra.parse_page(PAGE)


def test_plan_cancellation_needs_evidence_and_unsettled_rights_veto_zero():
    import polars as pl

    from usequity.datasets.otc_settlements.review import validate_review

    (move,) = finra.parse_page(PAGE)
    final = replace(
        move,
        reference="43",
        reason="Bankruptcy Plan Effective/Shares Cancelled",
        comment="",
        effective=date(2022, 1, 7),
    )
    row = {
        "security_id": "old-id",
        "last_trade": date(2021, 6, 22),
        "symbol": "EXMP",
        "first_otc": move.effective,
        "first_symbol": move.symbol,
        "otc_symbol": final.symbol,
        "notice_date": final.effective,
        "notice_id": "43",
        "outcome": "no_recovery",
        "evidence": "FINRA 42",
        "proceeds": 0.0,
        "new_shares": None,
        "new_symbol": None,
        "recipient_id": None,
        "published": final.effective,
        "source": "finra",
    }
    with pytest.raises(ValueError, match="Unresolved rights"):
        validate_review(pl.DataFrame([row]), [move, final])
    reviewed = pl.DataFrame([row | {"evidence": "FINRA 42 | SEC 0000000001-22-000001"}])
    validate_review(reviewed, [move, final])
    for comment in ("Electing holders receive new warrants", "Contingent trust interests"):
        with pytest.raises(ValueError, match="Unresolved rights"):
            validate_review(reviewed, [move, replace(final, comment=comment)])
    with pytest.raises(ValueError, match="Wrong terminal"):
        validate_review(reviewed, [move, replace(final, reason=final.reason + "/Distribution")])
    with pytest.raises(ValueError, match="Duplicate"):
        validate_review(pl.concat([reviewed, reviewed]), [move, final])


def test_http_error_after_full_page_does_not_return_a_partial_tape(monkeypatch):
    from equitylake_core.source import FetchError

    class Server(Tape):
        def fetch(self, req):
            if json.loads(req.body)["offset"]:
                raise FetchError(req, "unavailable", 503)
            return PAGE

    monkeypatch.setattr(finra, "PAGE", 1)
    with pytest.raises(FetchError):
        finra.notices(Server(), ["EXMPQ"])
