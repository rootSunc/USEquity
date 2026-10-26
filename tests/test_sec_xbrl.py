from usequity.sec_xbrl import archive_path, select_documents

ACCESSION = "0000000001-25-000001"


PRIMARY = "sample.htm"


INSTANCE = "sample_htm.xml"


def index(
    *, accession=ACCESSION, accepted="2025-02-03 07:00:00", cik="0000000001", href=None, extra=""
):
    prefix = archive_path(1, ACCESSION, "")
    return f'''<html><body>Form 10-K - Annual report SEC Accession No. {accession}
    <div>Accepted</div><div>{accepted}</div> Filer CIK : {cik}
    <table><tr><td>1</td><td>10-K</td><td><a href="/ix?doc={prefix}{PRIMARY}">{PRIMARY}</a></td><td>10-K</td></tr>
    <tr><td>10</td><td>EXTRACTED XBRL INSTANCE DOCUMENT</td><td><a href="{href or prefix + INSTANCE}">{INSTANCE}</a></td><td>XML</td></tr>{extra}</table>
    </body></html>'''.encode()


def test_primary_and_instance():
    row = select_documents(
        index(), cik="1", accession=ACCESSION, primary_document=PRIMARY, form="10-K"
    )
    assert row["instance_document"] == INSTANCE
    assert row["acceptance_at"].isoformat() == "2025-02-03T12:00:00+00:00"
