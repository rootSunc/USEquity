import json

import pytest

from usequity import LakeError
from usequity.holdings import parse_13f


def info_table(put_call="", voting=True):
    return f"""<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
    <infoTable><nameOfIssuer>Example</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>000000000</cusip>
    <value>25</value><shrsOrPrnAmt><sshPrnamt>100</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
    {f"<putCall>{put_call}</putCall>" if put_call else ""}<investmentDiscretion>SOLE</investmentDiscretion>
    {"<votingAuthority><Sole>100</Sole><Shared>0</Shared><None>0</None></votingAuthority>" if voting else ""}
    </infoTable></informationTable>""".encode()


def test_13f_requires_units_and_keeps_option_and_amendment_semantics():
    args = {
        "manager_cik": "1",
        "accession": "0000000001-24-000001",
        "report_date": "2024-03-31",
        "amendment_type": "new_holdings",
    }
    with pytest.raises(LakeError):
        parse_13f(info_table(), "e", "2024-05-15T00:00:00Z", value_unit="guess", **args)
    old = parse_13f(info_table(), "e", "2024-05-15T00:00:00Z", value_unit="USD_thousands", **args)
    new = parse_13f(
        info_table("Call", voting=False), "e", "2024-05-15T00:00:00Z", value_unit="USD", **args
    )
    a = old["institutional_holding_observations"][0]
    b = new["institutional_holding_observations"][0]
    assert a["reported_value_usd"] == 25000 and b["reported_value_usd"] == 25
    assert b["put_call"] == "Call" and b["amendment_type"] == "new_holdings"
    assert json.loads(b["metadata_json"])["voting_authority"]["Sole"] is None
    assert "security_id" not in b and b.get("market_available_at") is None
