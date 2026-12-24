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
    sdn = b'20157,"KIM, Jong Un",individual,DPRK3,-0-,-0-,-0-,-0-,-0-,-0-,-0-,"DOB 08 Jan 1984; nationality North Korea"\n'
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
    ca = b"""<root><Record><Country-Pays>Russia</Country-Pays>
      <LastName-NomDeFamille>CA TEST</LastName-NomDeFamille>
      <GivenName-Prenom>Person</GivenName-Prenom>
      <Aliases-Alias>CA Alias Person</Aliases-Alias>
      <DateOfBirth-DateDeNaissance>1970-01-01</DateOfBirth-DateDeNaissance>
      <DateOfListing-DateDinscription>2022-02-24</DateOfListing-DateDinscription>
    </Record></root>"""
    import io as _io, zipfile as _zf
    def xlsx(rows):
        shared, index = [], {}
        def sid(v):
            if v not in index: index[v] = len(shared); shared.append(v)
            return index[v]
        sheet_rows = ""
        for r, row in enumerate(rows, 1):
            cells = "".join(f'<c r="{chr(64+i)}{r}" t="s"><v>{sid(v)}</v></c>'
                            for i, v in enumerate(row, 1))
            sheet_rows += f'<row r="{r}">{cells}</row>'
        buf = _io.BytesIO()
        with _zf.ZipFile(buf, "w") as z:
            z.writestr("xl/sharedStrings.xml", "<sst>" + "".join(
                f"<si><t>{v}</t></si>" for v in shared) + "</sst>")
            z.writestr("xl/worksheets/sheet1.xml",
                       f"<worksheet><sheetData>{sheet_rows}</sheetData></worksheet>")
        return buf.getvalue()
    au = xlsx([["Reference","Name of Individual or Entity","Type","Name Type","Date of Birth","Citizenship","Committees"],
               ["1","AU TEST PERSON","Individual","Primary Name","1971","Australia","Test"],
               ["1a","AU Alias Person","Individual","Alias","","",""]])
    ch = b"""<swiss-sanctions-list>
      <sanctions-program><program-key lang="eng">Testland</program-key>
      <sanctions-set ssid="9" lang="eng">annex</sanctions-set></sanctions-program>
      <target ssid="1"><sanctions-set-id>9</sanctions-set-id><individual>
      <identity ssid="2" main="true">
      <name name-type="primary-name"><name-part order="1"><value>CHTEST</value>
      <spelling-variant script="LATN">CH-TEST</spelling-variant></name-part>
      <name-part order="2"><value>Person</value></name-part></name>
      <nationality><country>Switzerland</country></nationality>
      <day-month-year day="2" month="3" year="1972"/></identity></individual>
      <modification modification-type="listed" effective-date="2022-01-01"/></target>
      </swiss-sanctions-list>"""
    def fake_fetch(url):
        if url.endswith("sdn.csv"): return sdn
        if url.endswith("alt.csv"): return alt
        if "consolidated.xml" in url and "ofac" in url: return cons
        if "scsanctions" in url: return un
        if "webgate" in url: return eu
        if "fcdo" in url: return uk
        if "international.gc.ca" in url: return ca
        if "dfat.gov.au" in url: return au
        if "sesam.search.admin.ch" in url: return ch
        raise AssertionError(url)
    with tempfile.TemporaryDirectory() as tmp:
        db = f"{tmp}/watchlist.db"
        summary = build_database(db, fetch=fake_fetch)
        assert summary["entities"] == 8 and summary["names"] == 13, summary
        assert summary["failures"] == {}
        hits = screen_database(db, "Kim Jong Un")
        assert hits and hits[0]["band"] == "ESCALATE" and hits[0]["source"] == "OFAC SDN"
        assert screen_database(db, "Alex Ng") == []
        assert database_stats(db)["flags_recorded"] >= 1
        from fincrime_copilot.database import export_web_json
        out = f"{tmp}/watchlist.json"
        assert export_web_json(db, out)["names"] == 13
        rows = json.loads(Path(out).read_text())["names"]
        assert all(len(r) == 7 for r in rows)  # name,list,program,entity,type,listed,remarks
        kim = next(r for r in rows if r[3] == "KIM, Jong Un")
        assert kim[4] == "individual" and "DOB 08 Jan 1984" in kim[6]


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


def test_guardian_optional_and_hkma_filter():
    import io
    from fincrime_copilot.adverse_media import fetch_guardian, fetch_hkma, sort_sources
    assert fetch_guardian("Example Corp", api_key="") == []  # optional until key added
    guardian = json.dumps({"response": {"results": [
        {"webTitle": "Example Corp fined over fraud", "webUrl": "https://theguardian.com/1",
         "webPublicationDate": "2026-12-20T00:00:00Z",
         "fields": {"trailText": "Regulator <b>fine</b> announced."}}]}}).encode()
    seen = {}
    def fake_guardian(req):
        seen["url"] = req.full_url
        return io.BytesIO(guardian)
    arts = fetch_guardian("Example Corp", api_key="test-key", opener=fake_guardian)
    assert arts[0]["publisher"] == "The Guardian" and arts[0]["type"] == "news"
    assert arts[0]["date"] == "2026-12-20" and "fine" in arts[0]["snippet"]
    assert "show-fields=trailText" in seen["url"] and "order-by=relevance" in seen["url"]

    hkma = json.dumps({"result": {"records": [
        {"title": "HKMA takes action against Example Bank", "link": "https://hkma.gov.hk/1", "date": "2026-12-01"},
        {"title": "Exchange Fund Bills Tender Results", "link": "https://hkma.gov.hk/2", "date": "2026-12-02"},
    ]}}).encode()
    arts = fetch_hkma("Example Bank", opener=lambda req: io.BytesIO(hkma))
    assert len(arts) == 1 and arts[0]["type"] == "regulator" and "HKMA" in arts[0]["publisher"]

    ordered = sort_sources([
        {"type": "encyclopaedia", "date": "2026-12-01", "risk_score": 9},
        {"type": "news", "date": "2020-01-01", "risk_score": 0},
        {"type": "regulator", "date": "2019-01-01", "risk_score": 0}])
    assert [a["type"] for a in ordered] == ["regulator", "news", "encyclopaedia"]
