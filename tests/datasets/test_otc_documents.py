"""Public court attachments use stable URLs and never a vendor credential."""

from dataclasses import replace

import pytest
from equitylake_core.source import Fetcher, Response

from usequity.datasets.otc_settlements.documents import exhibit_fetcher, public_pdf

VIEW = "https://www.pacermonitor.com/view/abc/Case__123.0.pdf"
PDF = b"%PDF-1.6\nbody\n%%EOF\n"
ASSET = "https://assets2.pacermonitor.com/filings/Case/Case__123.0.pdf"


def exhibit(bodies):
    calls = []

    def transport(url, headers, timeout, body=None):
        calls.append(url)
        return Response(200, bodies[len(calls) - 1])

    rules = {k: replace(v, min_interval=0) for k, v in exhibit_fetcher().policies.items()}
    return Fetcher(rules, transport=transport), calls


def viewer(link):
    return f'<object type="application/pdf" data="{link}"></object>'.encode()


def test_only_follow_the_link_to_the_requested_public_attachment():
    fetcher, calls = exhibit([viewer(ASSET + "?a=1&amp;b=2#view=Fit"), PDF])
    assert public_pdf(fetcher, VIEW) == PDF
    assert calls == [VIEW, ASSET + "?a=1&b=2"]


@pytest.mark.parametrize(
    "body",
    [
        b"<html>not available</html>",
        viewer(ASSET.replace("123", "124")),
        viewer(ASSET.replace(".com/", ".com.example.org/")),
        viewer(ASSET) * 2,
    ],
)
def test_unavailable_or_mismatched_court_document_stops_at_viewer(body):
    fetcher, calls = exhibit([body])
    with pytest.raises(ValueError):
        public_pdf(fetcher, VIEW)
    assert calls == [VIEW]


def test_monitor_and_agent_attachments_must_be_complete_and_public():
    fetcher, calls = exhibit([PDF, PDF[:-6]])
    with pytest.raises(ValueError):
        public_pdf(fetcher, "https://not-pwc.example.com/ca/en/car/name/assets/doc.pdf")
    assert not calls
    assert public_pdf(fetcher, "https://www.pwc.com/ca/en/car/name/assets/doc.pdf") == PDF
    with pytest.raises(ValueError, match="complete"):
        public_pdf(
            fetcher,
            "https://document.epiq11.com/document/getdocumentbycode/?docId=42&projectCode=AB",
        )


def test_public_memos_and_trustee_documents_use_stable_links_only():
    urls = [
        "https://infomemo.theocc.com/infomemos?number=49440",
        "https://gwgholdingstrust.com/wp-content/uploads/2023/08/Confirmation-Order.pdf",
        "https://unitcorp.com/wp-content/uploads/2021/07/FAQ.pdf",
        "https://silvergate.com/wp-content/uploads/2026/12/Information.pdf",
        "https://casedocs.omniagentsolutions.com/cmsvol2/pub_47455/abcd-ef_1272.pdf",
        "https://phihelico.com/wp-content/uploads/2022/02/corrected-form-8937.pdf",
        "https://s25.q4cdn.com/1234/files/doc_downloads/irw/irs-form-8937-bank.pdf",
        "https://www.dbs.com.tw/iwov-resources/pdf/foreign-stocks/20260310EQ_TEST.pdf",
    ]
    fetcher, calls = exhibit([PDF] * len(urls))
    for url in urls:
        assert public_pdf(fetcher, url) == PDF
    for url in [
        urls[0] + "&number=12345",
        urls[0][:-5],
        urls[1] + "?token=1",
        urls[4].replace("abcd", "../abcd"),
        urls[3].replace(".com/", ".com.example/"),
    ]:
        with pytest.raises(ValueError):
            public_pdf(fetcher, url)
    assert calls == urls


@pytest.mark.parametrize(
    "url",
    [
        "https://www.govinfo.gov/content/pkg/FR-2018-12-28/pdf/2018-28091.pdf",
        "https://www.otcmarkets.com/file/company/financial-report/282661/content",
    ],
)
def test_public_regulatory_and_issuer_reports(url):
    fetcher, calls = exhibit([PDF])
    assert public_pdf(fetcher, url) == PDF
    assert calls == [url]
    for invalid in [
        url + "?download=1",
        url.replace("www.", ""),
        url.replace("/pdf/", "/html/").replace("/company/", "/other/"),
    ]:
        with pytest.raises(ValueError):
            public_pdf(fetcher, invalid)
    assert calls == [url]
