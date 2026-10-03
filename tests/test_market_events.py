import io
import zipfile

from usequity.market_events import parse_sec_ftd


def ftd(*rows):
    return (
        "SETTLEMENT DATE|CUSIP|SYMBOL|QUANTITY (FAILS)|DESCRIPTION|PRICE\n" + "\n".join(rows) + "\n"
    ).encode()


def archive(body, name="cnsfails.txt"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr(name, body)
    return buffer.getvalue()


def test_failure_balance():
    txt = ftd(
        "20240102|000000001|TEST|120|Synthetic|10.25", "20240103|000000001|TEST|80|Synthetic|."
    )
    rows = parse_sec_ftd(archive(txt), "synthetic", "2026-01-01T00:00:00Z")[
        "ftd_source_observations"
    ]
    assert [r["balance_shares"] for r in rows] == [120, 80]
    assert rows[0]["cusip"] == "000000001"
