from usequity.sec_xbrl import archive_path, select_exhibit

ACCESSION = "0001045810-26-000073"


EXHIBIT = "q2fy27pr.htm"


def index(*, accepted="2026-08-26 16:21:19", form="8-K", rows=None):
    prefix = archive_path(1045810, ACCESSION, "")
    rows = rows or [
        ("1", "8-K", "nvda-20260826.htm", "8-K"),
        ("2", "PRESS RELEASE", EXHIBIT, "EX-99.1"),
        ("3", "CFO COMMENTARY", "q2fy27cfo.htm", "EX-99.2"),
    ]
    body = "".join(
        f'<tr><td>{s}</td><td>{d}</td><td><a href="{prefix}{f}">{f}</a></td><td>{k}</td></tr>'
        for s, d, f, k in rows
    )
    return f"""<html><body>Form {form} - Current report SEC Accession No. {ACCESSION}
    <div>Accepted</div><div>{accepted}</div> Filer CIK : 0001045810
    <table>{body}</table></body></html>""".encode()


def test_selects_the_one_requested_exhibit_type():
    result = select_exhibit(index(), cik=1045810, accession=ACCESSION, form="8-K")
    assert result["exhibit_document"] == EXHIBIT
    assert result["acceptance_at"].isoformat() == "2026-08-26T20:21:19+00:00"
    other = select_exhibit(
        index(), cik=1045810, accession=ACCESSION, form="8-K", exhibit_type="EX-99.2"
    )
    assert other["exhibit_document"] == "q2fy27cfo.htm"
