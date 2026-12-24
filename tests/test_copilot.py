import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fincrime_copilot.rag import PolicyIndex
from fincrime_copilot.risk import assess_transaction
from fincrime_copilot.screening import screen, score_name

ROOT = Path(__file__).resolve().parents[1]
WATCHLIST = json.loads((ROOT / "data" / "watchlist.json").read_text())


def test_mandarin_romanisation_matches_cantonese_watchlist_name():
    matches = screen("Chen Tai Man", WATCHLIST)
    assert matches and matches[0].watchlist_name == "Chan Tai Man"
    assert matches[0].band == "ESCALATE"


def test_name_order_does_not_matter():
    score, _ = score_name("Mei Ling Wong", "Wong Mei Ling")
    assert score >= 0.90


def test_unrelated_name_clears():
    assert screen("Alice Smith", WATCHLIST) == []


def test_structuring_and_velocity_escalate():
    tx = {"amount_hkd": 98_500, "counterparty_country": "MM", "tx_count_24h": 12, "new_counterparty": True}
    result = assess_transaction(tx, [2_000, 3_500, 1_800, 4_200, 2_600, 3_100])
    assert result.band == "ESCALATE"
    assert any("structuring" in s for s in result.signals)


def test_ordinary_transaction_clears():
    tx = {"amount_hkd": 3_000, "counterparty_country": "HK", "tx_count_24h": 1}
    assert assess_transaction(tx, [2_000, 3_500, 1_800, 4_200, 2_600]).band == "CLEAR"


def test_policy_answer_is_cited():
    index = PolicyIndex({"policies.md": (ROOT / "data" / "policies.md").read_text()})
    result = index.answer("When must a name match be escalated?")
    assert result["citations"]
    assert "0.90" in result["answer"]


def test_policy_assistant_refuses_to_guess():
    index = PolicyIndex({"policies.md": (ROOT / "data" / "policies.md").read_text()})
    result = index.answer("What is the cafeteria menu on Friday?")
    assert result["citations"] == []


def test_real_database_pipeline_with_fixture_sources(tmp_path=None):
    import tempfile
    from fincrime_copilot.database import build_database, screen_database, database_stats
    sdn = b'20157,"KIM, Jong Un",individual,DPRK3,-0-,-0-,-0-,-0-,-0-,-0-,-0-,-0-\n'
    alt = b'20157,1,aka,"KIM, Jong-un",-0-\n'
    un = b'''<CONSOLIDATED_LIST><INDIVIDUALS><INDIVIDUAL>
      <DATAID>1</DATAID><FIRST_NAME>TEST</FIRST_NAME><SECOND_NAME>PERSON</SECOND_NAME>
      <REFERENCE_NUMBER>QDi.999</REFERENCE_NUMBER><UN_LIST_TYPE>Al-Qaida</UN_LIST_TYPE>
      <LISTED_ON>2020-01-01</LISTED_ON>
      <INDIVIDUAL_ALIAS><ALIAS_NAME>Test Alias</ALIAS_NAME></INDIVIDUAL_ALIAS>
    </INDIVIDUAL></INDIVIDUALS><ENTITIES></ENTITIES></CONSOLIDATED_LIST>'''
    eu = b"""<export xmlns="http://eu.europa.ec/fpi/fsd/export">
      <sanctionEntity euReferenceNumber="EU.1.1" logicalId="1">
        <regulation programme="TST"/><subjectType code="person"/>
        <nameAlias wholeName="EU Test Person" strong="true"/>
      </sanctionEntity></export>"""
    uk = b"""<Designations><Designation><UniqueID>TST0001</UniqueID>
      <Names><Name><Name6>UK TEST PERSON</Name6><NameType>Primary Name</NameType></Name></Names>
      <RegimeName>Test Regulations</RegimeName><IndividualEntityShip>Individual</IndividualEntityShip>
    </Designation></Designations>"""
    cons = b"""<sdnList xmlns="https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/XML">
      <sdnEntry><uid>999</uid><firstName>Cons</firstName><lastName>PERSON</lastName>
      <sdnType>Individual</sdnType><programList><program>NS-TEST</program></programList>
      </sdnEntry></sdnList>"""
    def fake_fetch(url):
        if url.endswith("sdn.csv"): return sdn
        if url.endswith("alt.csv"): return alt
        if "consolidated.xml" in url and "ofac" in url: return cons
        if "scsanctions" in url: return un
        if "webgate" in url: return eu
        if "fcdo" in url: return uk
        raise AssertionError(url)
    with tempfile.TemporaryDirectory() as tmp:
        db = f"{tmp}/watchlist.db"
        summary = build_database(db, fetch=fake_fetch)
        assert summary["entities"] == 5 and summary["names"] == 7, summary
        assert summary["failures"] == {}
        hits = screen_database(db, "Kim Jong Un")
        assert hits and hits[0]["band"] == "ESCALATE" and hits[0]["source"] == "OFAC SDN"
        assert screen_database(db, "Alex Ng") == []
        assert database_stats(db)["flags_recorded"] >= 1


def test_adverse_media_report_with_mocks():
    import io, json
    from fincrime_copilot.adverse_media import build_report, fetch_news

    gdelt = json.dumps({"articles": [
        {"title": "Example Corp CEO arrested in fraud investigation", "url": "https://example.com/1",
         "domain": "example.com", "language": "English", "seendate": "20261220T000000Z"},
        {"title": "Example Corp opens new office", "url": "https://example.com/2",
         "domain": "example.com", "language": "English", "seendate": "20261219T000000Z"},
    ]}).encode()
    articles = fetch_news("Example Corp", opener=lambda req: io.BytesIO(gdelt))
    assert len(articles) == 2 and articles[0]["risk_score"] > articles[1]["risk_score"]

    llm = json.dumps({"choices": [{"message": {"content": json.dumps({
        "overall_risk": "HIGH", "identity_confidence": "MEDIUM",
        "summary": "CEO arrested in fraud investigation [1].",
        "findings": [{"category": "fraud", "description": "Arrest reported", "status": "allegation",
                      "date": "2026-12-20", "citations": [1]}],
        "recommended_actions": ["Verify identity"], "limitations": "Headlines only."})}}]}).encode()
    captured = {}
    def fake_open(req):
        captured["auth"] = req.headers.get("Authorization")
        captured["body"] = json.loads(req.data)
        return io.BytesIO(llm)
    report = build_report("Example Corp", articles, api_key="test-key", opener=fake_open)
    assert report["overall_risk"] == "HIGH" and report["articles_reviewed"] == 2
    assert captured["auth"] == "Bearer test-key"
    assert "ONLY the provided articles" in captured["body"]["messages"][0]["content"]
