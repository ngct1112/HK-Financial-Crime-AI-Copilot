"""Real watchlist database built from free official sanctions sources.

Sources (no API key, no cost):
- US OFAC SDN + Consolidated (non-SDN) lists (public domain)
- UN Security Council Consolidated List XML
- EU Consolidated Financial Sanctions List (FSF), reuse with attribution
- UK Sanctions List (FCDO), Open Government Licence v3.0
- Canada Consolidated Autonomous Sanctions List, Open Government Licence - Canada
- Australia DFAT Consolidated List (XLSX), CC BY
- Switzerland SECO consolidated list XML

The pipeline downloads both, normalises them into SQLite, and the flagging
engine screens names against every primary name and alias with explainable
scores. Refresh daily — designations change several times a week.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import zipfile
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from .screening import band_for, canonical_tokens, normalise, score_name

OFAC_SDN = "https://sanctionslistservice.ofac.treas.gov/api/publicationpreview/exports/sdn.csv"
OFAC_ALT = "https://sanctionslistservice.ofac.treas.gov/api/publicationpreview/exports/alt.csv"
UN_LIST = "https://scsanctions.un.org/resources/xml/en/consolidated.xml"
OFAC_CONSOLIDATED = "https://sanctionslistservice.ofac.treas.gov/api/publicationpreview/exports/consolidated.xml"
EU_LIST = "https://webgate.ec.europa.eu/fsd/fsf/public/files/xmlFullSanctionsList_1_1/content?token=dG9rZW4tMjAxNw"
UK_LIST = "https://sanctionslist.fcdo.gov.uk/docs/UK-Sanctions-List.xml"
CANADA_LIST = ("https://www.international.gc.ca/world-monde/assets/office_docs/"
               "international_relations-relations_internationales/sanctions/sema-lmes.xml")
AUSTRALIA_LIST = "https://www.dfat.gov.au/sites/default/files/Australian_Sanctions_Consolidated_List.xlsx"
SWITZERLAND_LIST = ("https://www.sesam.search.admin.ch/sesam-search-web/pages/"
                    "downloadXmlGesamtliste.xhtml?lang=en&action=downloadXmlGesamtlisteAction")
USER_AGENT = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36 "  # some gov servers reject non-browser UAs
              "HK-Financial-Crime-AI-Copilot/7.0")

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
  id TEXT PRIMARY KEY, source TEXT, name TEXT, entity_type TEXT,
  program TEXT, remarks TEXT, listed_on TEXT
);
CREATE TABLE IF NOT EXISTS names (
  entity_id TEXT, name TEXT, normalised TEXT, is_alias INTEGER,
  FOREIGN KEY(entity_id) REFERENCES entities(id)
);
CREATE INDEX IF NOT EXISTS idx_names_normalised ON names(normalised);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS flags (
  id INTEGER PRIMARY KEY AUTOINCREMENT, screened_name TEXT, entity_id TEXT,
  matched_name TEXT, score REAL, band TEXT, reasons TEXT, created_at TEXT
);
"""


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 - fixed official URLs
        return resp.read()


def _clean(value: str | None) -> str:
    value = (value or "").strip()
    return "" if value in {"-0-", "na", "NA"} else value


def parse_ofac(sdn_csv: bytes, alt_csv: bytes) -> tuple[list[dict], list[dict]]:
    entities, names = [], []
    # SDN.CSV columns: ent_num, SDN_Name, SDN_Type, Program, Title, Call_Sign,
    # Vess_type, Tonnage, GRT, Vess_flag, Vess_owner, Remarks
    for row in csv.reader(io.StringIO(sdn_csv.decode("utf-8", "replace"))):
        if len(row) < 4 or not row[0].strip().isdigit():
            continue
        ent_id = f"ofac:{row[0].strip()}"
        entities.append({"id": ent_id, "source": "OFAC SDN", "name": _clean(row[1]),
                         "entity_type": _clean(row[2]), "program": _clean(row[3]),
                         "remarks": _clean(row[11]) if len(row) > 11 else "", "listed_on": ""})
        names.append({"entity_id": ent_id, "name": _clean(row[1]), "is_alias": 0})
    # ALT.CSV columns: ent_num, alt_num, alt_type, alt_name, alt_remarks
    for row in csv.reader(io.StringIO(alt_csv.decode("utf-8", "replace"))):
        if len(row) < 4 or not row[0].strip().isdigit() or not _clean(row[3]):
            continue
        names.append({"entity_id": f"ofac:{row[0].strip()}", "name": _clean(row[3]), "is_alias": 1})
    return entities, names


def parse_un(xml_bytes: bytes) -> tuple[list[dict], list[dict]]:
    root = ET.fromstring(xml_bytes)
    entities, names = [], []

    def text(node, tag):
        child = node.find(tag)
        return _clean(child.text if child is not None else "")

    for section, kind in (("INDIVIDUALS", "individual"), ("ENTITIES", "entity")):
        container = root.find(section)
        if container is None:
            continue
        for node in container:
            ref = text(node, "REFERENCE_NUMBER") or text(node, "DATAID")
            if kind == "individual":
                parts = [text(node, t) for t in ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME")]
                name = " ".join(p for p in parts if p)
            else:
                name = text(node, "FIRST_NAME")
            if not ref or not name:
                continue
            ent_id = f"un:{ref}"
            entities.append({"id": ent_id, "source": "UN Security Council", "name": name,
                             "entity_type": kind, "program": text(node, "UN_LIST_TYPE"),
                             "remarks": _with_identity(text(node, "COMMENTS1"), node), "listed_on": text(node, "LISTED_ON")})
            names.append({"entity_id": ent_id, "name": name, "is_alias": 0})
            for alias in node.findall(".//ALIAS_NAME"):
                alias_name = _clean(alias.text)
                if alias_name:
                    names.append({"entity_id": ent_id, "name": alias_name, "is_alias": 1})
    return entities, names


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(node, name):
    return [c for c in node if _local(c.tag) == name]


def _child_text(node, name):
    for c in node:
        if _local(c.tag) == name:
            return _clean(c.text)
    return ""


def _identity_details(node) -> str:
    """Collect DOB/nationality/citizenship from structured descendant fields/attrs."""
    found = []
    for el in node.iter():
        tag = _local(el.tag).lower()
        items = [(tag, _clean(el.text))]
        items += [(k.lower(), _clean(v)) for k, v in el.attrib.items()]
        for key, value in items:
            if not value or len(value) > 80:
                continue
            if "birth" in key or key in {"dob", "dateofbirth"}:
                found.append(f"DOB {value}")
            elif "nationality" in key or "citizenship" in key or key == "citizen":
                found.append(f"nationality {value}")
    seen, out = set(), []
    for f in found:
        if f.lower() not in seen:
            seen.add(f.lower()); out.append(f)
    return "; ".join(out[:4])


def _with_identity(remarks: str, node) -> str:
    details = _identity_details(node)
    if details and details.split()[0].lower() not in remarks.lower():
        return f"{details}; {remarks}".strip("; ")
    return remarks


def parse_ofac_consolidated(xml_bytes: bytes) -> tuple[list[dict], list[dict]]:
    root = ET.fromstring(xml_bytes)
    entities, names = [], []
    for entry in root.iter():
        if _local(entry.tag) != "sdnEntry":
            continue
        uid = _child_text(entry, "uid")
        first, last = _child_text(entry, "firstName"), _child_text(entry, "lastName")
        name = f"{last}, {first}".strip(", ") if first else last
        if not uid or not name:
            continue
        programs = [ _clean(p.text) for pl in _children(entry, "programList") for p in _children(pl, "program")]
        ent_id = f"ofac-cons:{uid}"
        entities.append({"id": ent_id, "source": "OFAC Consolidated (non-SDN)", "name": name,
                         "entity_type": _child_text(entry, "sdnType"), "program": ";".join(programs),
                         "remarks": _with_identity(_child_text(entry, "remarks"), entry), "listed_on": ""})
        names.append({"entity_id": ent_id, "name": name, "is_alias": 0})
        for aka_list in _children(entry, "akaList"):
            for aka in _children(aka_list, "aka"):
                af, al = _child_text(aka, "firstName"), _child_text(aka, "lastName")
                alias = f"{al}, {af}".strip(", ") if af else al
                if alias:
                    names.append({"entity_id": ent_id, "name": alias, "is_alias": 1})
    return entities, names


def parse_eu(xml_bytes: bytes) -> tuple[list[dict], list[dict]]:
    root = ET.fromstring(xml_bytes)
    entities, names = [], []
    for entry in root.iter():
        if _local(entry.tag) != "sanctionEntity":
            continue
        ref = entry.get("euReferenceNumber") or entry.get("logicalId")
        aliases = []
        for na in _children(entry, "nameAlias"):
            whole = _clean(na.get("wholeName")) or " ".join(
                _clean(na.get(k)) for k in ("firstName", "middleName", "lastName") if _clean(na.get(k)))
            if whole:
                aliases.append((whole, na.get("strong") == "true"))
        if not ref or not aliases:
            continue
        # Prefer a strong alias with a first+last name as the primary display name.
        primary = next((a for a, strong in aliases if strong and " " in a), aliases[0][0])
        programme = ""
        for reg in _children(entry, "regulation"):
            programme = _clean(reg.get("programme")) or programme
        subject = _children(entry, "subjectType")
        ent_id = f"eu:{ref}"
        entities.append({"id": ent_id, "source": "EU Consolidated (FSF)", "name": primary,
                         "entity_type": subject[0].get("code", "") if subject else "",
                         "program": programme, "remarks": _with_identity(_child_text(entry, "remark"), entry), "listed_on": ""})
        seen = set()
        for alias, _strong in aliases:
            if alias.lower() in seen:
                continue
            seen.add(alias.lower())
            names.append({"entity_id": ent_id, "name": alias, "is_alias": 0 if alias == primary else 1})
    return entities, names


def parse_uk(xml_bytes: bytes) -> tuple[list[dict], list[dict]]:
    root = ET.fromstring(xml_bytes)
    entities, names = [], []
    for entry in root.iter():
        if _local(entry.tag) != "Designation":
            continue
        uid = _child_text(entry, "UniqueID")
        parsed = []
        for names_node in _children(entry, "Names"):
            for name_node in _children(names_node, "Name"):
                parts = [_child_text(name_node, f"Name{i}") for i in range(1, 7)]
                full = " ".join(p for p in parts if p)
                if full:
                    parsed.append((full, _child_text(name_node, "NameType")))
        if not uid or not parsed:
            continue
        primary = next((n for n, t in parsed if t == "Primary Name"), parsed[0][0])
        ent_id = f"uk:{uid}"
        entities.append({"id": ent_id, "source": "UK Sanctions List", "name": primary,
                         "entity_type": _child_text(entry, "IndividualEntityShip"),
                         "program": _child_text(entry, "RegimeName"),
                         "remarks": _with_identity(_child_text(entry, "OtherInformation"), entry),
                         "listed_on": _child_text(entry, "DateDesignated")})
        seen = set()
        for alias, _type in parsed:
            if alias.lower() in seen:
                continue
            seen.add(alias.lower())
            names.append({"entity_id": ent_id, "name": alias, "is_alias": 0 if alias == primary else 1})
    return entities, names


def _field(node, *prefixes):
    """First direct-child text whose tag starts with any prefix (bilingual tags)."""
    for c in node:
        tag = _local(c.tag)
        if any(tag.startswith(p) for p in prefixes):
            return _clean(c.text)
    return ""


def parse_canada(xml_bytes: bytes) -> tuple[list[dict], list[dict]]:
    """Canada Consolidated Autonomous Sanctions List (bilingual XML, OGL-Canada)."""
    root = ET.fromstring(xml_bytes)
    entities, names = [], []
    for i, node in enumerate(root.iter()):
        last = _field(node, "LastName")
        entity_name = _field(node, "EntityOrShip", "Entity")
        if not last and not entity_name:
            continue
        given = _field(node, "GivenName", "FirstName")
        name = f"{last}, {given}".strip(", ") if last else entity_name
        regime = _field(node, "Country", "Regulation", "SanctionsRegime")
        schedule = _field(node, "Schedule")
        item = _field(node, "Item")
        dob = _field(node, "DateOfBirth", "DOB")
        # Excel-serial DOBs appear in the file; convert plausible serials.
        if dob.isdigit() and 10000 < int(dob) < 60000:
            from datetime import date, timedelta
            dob = (date(1899, 12, 30) + timedelta(days=int(dob))).isoformat()
        remarks = "; ".join(x for x in [
            f"DOB {dob}" if dob else "",
            f"schedule {schedule}" if schedule else "",
            f"item {item}" if item else "",
            f"IMO {_field(node, 'IMO')}" if _field(node, "IMO") else ""] if x)
        ent_id = f"ca:{i}:{name.lower()[:60]}"
        entities.append({"id": ent_id, "source": "Canada (SEMA)", "name": name,
                         "entity_type": "individual" if last else "entity/ship",
                         "program": regime, "remarks": remarks,
                         "listed_on": _field(node, "DateOfListing")})
        names.append({"entity_id": ent_id, "name": name, "is_alias": 0})
        alias_blob = _field(node, "Aliases", "Alias", "AlsoKnownAs")
        for alias in re.split(r"[;\n]", alias_blob):
            alias = re.sub(r"^[A-Za-z ]+:\s*", "", alias.strip()).strip(" ,")
            # Keep Latin-script aliases (screening is romanised); skip long blobs.
            if alias and len(alias) <= 80 and re.search(r"[A-Za-z]{2}", alias):
                names.append({"entity_id": ent_id, "name": alias, "is_alias": 1})
    return entities, names


def _xlsx_rows(data: bytes) -> list[dict]:
    """Minimal XLSX reader (stdlib zip/XML): first sheet, header-keyed rows."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        for si in ET.fromstring(zf.read("xl/sharedStrings.xml")):
            shared.append("".join(t.text or "" for t in si.iter() if _local(t.tag) == "t"))
    sheet = next(n for n in zf.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml"))
    rows = []
    for row in ET.fromstring(zf.read(sheet)).iter():
        if _local(row.tag) != "row":
            continue
        cells = {}
        for c in row:
            col = re.match(r"[A-Z]+", c.get("r", "")).group()
            v = next((x for x in c if _local(x.tag) == "v"), None)
            inline = next((x for x in c if _local(x.tag) == "is"), None)
            if c.get("t") == "s" and v is not None:
                cells[col] = shared[int(v.text)]
            elif inline is not None:
                cells[col] = "".join(t.text or "" for t in inline.iter() if _local(t.tag) == "t")
            else:
                cells[col] = v.text if v is not None else ""
        rows.append(cells)
    if not rows:
        return []
    headers = rows[0]
    return [{headers.get(col, col): _clean(val) for col, val in r.items()} for r in rows[1:]]


def parse_australia(xlsx_bytes: bytes) -> tuple[list[dict], list[dict]]:
    """Australia DFAT Consolidated List XLSX (CC BY, Australian Government)."""
    entities, names = [], []
    current_id = None
    for row in _xlsx_rows(xlsx_bytes):
        name = row.get("Name of Individual or Entity", "")
        if not name:
            continue
        name_type = row.get("Name Type", "")
        if name_type == "Primary Name" or current_id is None:
            ref = row.get("Reference", "") or str(len(entities))
            current_id = f"au:{ref}:{len(entities)}"
            dob = row.get("Date of Birth", "")
            remarks = "; ".join(x for x in [
                f"DOB {dob}" if dob else "",
                f"nationality {row['Citizenship']}" if row.get("Citizenship") else "",
                row.get("Additional Information", "")[:160]] if x)
            entities.append({"id": current_id, "source": "Australia (DFAT)", "name": name,
                             "entity_type": row.get("Type", ""),
                             "program": row.get("Committees", "") or row.get("Instrument of Designation", ""),
                             "remarks": remarks,
                             "listed_on": row.get("Listing Information", "")[:60]})
            names.append({"entity_id": current_id, "name": name, "is_alias": 0})
        elif name_type == "Alias" and re.search(r"[A-Za-z]{2}", name):
            names.append({"entity_id": current_id, "name": name, "is_alias": 1})
        # Original Script rows are skipped: screening is romanised.
    return entities, names


def parse_switzerland(xml_bytes: bytes) -> tuple[list[dict], list[dict]]:
    """Switzerland SECO consolidated list XML (sesam.search.admin.ch)."""
    programs = {}   # sanctions-set ssid -> English program key
    entities, names = [], []
    for _event, el in ET.iterparse(io.BytesIO(xml_bytes), events=("end",)):
        tag = _local(el.tag)
        if tag == "sanctions-program":
            key = next((_clean(c.text) for c in el
                        if _local(c.tag) == "program-key" and c.get("lang") == "eng"), "")
            for c in el:
                if _local(c.tag) == "sanctions-set" and c.get("lang") == "eng":
                    programs[c.get("ssid")] = key
            el.clear()
        elif tag == "target":
            set_id = _child_text(el, "sanctions-set-id")
            for kind in ("individual", "entity", "object"):
                for holder in _children(el, kind):
                    for identity in _children(holder, "identity"):
                        parsed = []
                        for name_node in _children(identity, "name"):
                            parts = []
                            for part in sorted(_children(name_node, "name-part"),
                                               key=lambda p: int(p.get("order", "99"))):
                                value = _child_text(part, "value")
                                variants = [_clean(v.text) for v in _children(part, "spelling-variant")
                                            if v.get("script") == "LATN"]
                                parts.append((value, variants))
                            primary = " ".join(p[0] for p in parts if p[0])
                            if primary:
                                parsed.append((primary, name_node.get("name-type", ""), parts))
                        if not parsed:
                            continue
                        primary = next((p for p, t, _ in parsed if t == "primary-name"), parsed[0][0])
                        dob_node = next((c for c in identity if _local(c.tag) == "day-month-year"), None)
                        dob = ""
                        if dob_node is not None and dob_node.get("year"):
                            dob = (f"{dob_node.get('year')}-{int(dob_node.get('month', '1')):02d}"
                                   f"-{int(dob_node.get('day', '1')):02d}")
                        nat = ""
                        for n_node in _children(identity, "nationality"):
                            nat = _child_text(n_node, "country") or nat
                        justification = _child_text(holder, "justification")
                        remarks = "; ".join(x for x in [
                            f"DOB {dob}" if dob else "",
                            f"nationality {nat}" if nat else "",
                            justification[:140]] if x)
                        ent_id = f"ch:{el.get('ssid')}:{identity.get('ssid')}"
                        listed = ""
                        for mod in _children(el, "modification"):
                            if mod.get("modification-type") == "listed":
                                listed = mod.get("effective-date", "") or listed
                        entities.append({"id": ent_id, "source": "Switzerland (SECO)",
                                         "name": primary, "entity_type": kind,
                                         "program": programs.get(set_id, ""),
                                         "remarks": remarks, "listed_on": listed})
                        seen = set()
                        for full, _t, parts in parsed:
                            variants = [full]
                            # Latin spelling-variant full names (e.g. Lukashenko for Lukashenka)
                            for idx, (value, vars_) in enumerate(parts):
                                for var in vars_:
                                    alt = [p[0] for p in parts]
                                    alt[idx] = var
                                    variants.append(" ".join(a for a in alt if a))
                            for variant in variants:
                                if variant.lower() not in seen:
                                    seen.add(variant.lower())
                                    names.append({"entity_id": ent_id, "name": variant,
                                                  "is_alias": 0 if variant == primary else 1})
            el.clear()
    return entities, names


def build_database(db_path: str | Path, fetch=_fetch) -> dict:
    """Download OFAC + UN lists and rebuild the SQLite watchlist database."""
    sources = [
        ("OFAC SDN", lambda: parse_ofac(fetch(OFAC_SDN), fetch(OFAC_ALT))),
        ("OFAC Consolidated (non-SDN)", lambda: parse_ofac_consolidated(fetch(OFAC_CONSOLIDATED))),
        ("UN Security Council", lambda: parse_un(fetch(UN_LIST))),
        ("EU Consolidated (FSF)", lambda: parse_eu(fetch(EU_LIST))),
        ("UK Sanctions List", lambda: parse_uk(fetch(UK_LIST))),
        ("Canada (SEMA)", lambda: parse_canada(fetch(CANADA_LIST))),
        ("Australia (DFAT)", lambda: parse_australia(fetch(AUSTRALIA_LIST))),
        ("Switzerland (SECO)", lambda: parse_switzerland(fetch(SWITZERLAND_LIST))),
    ]
    entities, names, source_counts, failures = [], [], {}, {}
    for label, loader in sources:
        try:
            ents, nms = loader()
        except Exception as exc:  # one source down must not kill the daily refresh
            failures[label] = str(exc)
            continue
        entities += ents
        names += nms
        source_counts[label] = len(ents)
    if not entities:
        raise RuntimeError(f"all watchlist sources failed: {failures}")
    names = [n for n in names if n["name"]]
    _seen = set()
    names = [n for n in names if (k := (n["entity_id"], n["name"].lower())) not in _seen
             and not _seen.add(k)]
    known = {e["id"] for e in entities}
    names = [n for n in names if n["entity_id"] in known]

    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript("DROP TABLE IF EXISTS names; DROP TABLE IF EXISTS entities;" + SCHEMA)
        conn.executemany(
            "INSERT OR REPLACE INTO entities VALUES (:id,:source,:name,:entity_type,:program,:remarks,:listed_on)",
            entities)
        conn.executemany(
            "INSERT INTO names VALUES (:entity_id,:name,:normalised,:is_alias)",
            [{**n, "normalised": normalise(n["name"])} for n in names])
        built_at = datetime.now(timezone.utc).isoformat()
        conn.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)",
                         [("built_at", built_at),
                          ("sources", "OFAC SDN + OFAC Consolidated + UN Security Council + EU FSF + UK Sanctions List + Canada SEMA + Australia DFAT + Switzerland SECO"),
                          ("source_failures", json.dumps(failures))])
        conn.commit()
    finally:
        conn.close()
    return {"entities": len(entities), "names": len(names), "by_source": source_counts,
            "failures": failures, "built_at": built_at}


def screen_database(db_path: str | Path, customer: str, threshold: float = 0.78,
                    limit: int = 10, record_flag: bool = True) -> list[dict]:
    """Flag a name against every name/alias in the database, best matches first."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        customer_tokens = set(canonical_tokens(customer))
        candidates = []
        for row in conn.execute(
                "SELECT n.name AS matched_name, n.is_alias, e.* FROM names n JOIN entities e ON e.id=n.entity_id"):
            # Cheap pre-filter: require a shared canonical token before fuzzy scoring.
            if not customer_tokens & set(canonical_tokens(row["matched_name"])):
                continue
            score, reasons = score_name(customer, row["matched_name"])
            if score >= threshold:
                candidates.append((score, row, reasons))
        candidates.sort(key=lambda c: c[0], reverse=True)

        results, seen = [], set()
        for score, row, reasons in candidates:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            result = {"entity_id": row["id"], "source": row["source"], "name": row["name"],
                      "matched_name": row["matched_name"], "is_alias": bool(row["is_alias"]),
                      "entity_type": row["entity_type"], "program": row["program"],
                      "score": score, "band": band_for(score), "reasons": reasons}
            results.append(result)
            if record_flag and result["band"] in {"ESCALATE", "REVIEW"}:
                conn.execute(
                    "INSERT INTO flags (screened_name, entity_id, matched_name, score, band, reasons, created_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (customer, row["id"], row["matched_name"], score, result["band"],
                     json.dumps(reasons), datetime.now(timezone.utc).isoformat()))
            if len(results) >= limit:
                break
        conn.commit()
        return results
    finally:
        conn.close()


def database_stats(db_path: str | Path) -> dict:
    conn = sqlite3.connect(db_path)
    try:
        stats = {"entities": conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
                 "names": conn.execute("SELECT COUNT(*) FROM names").fetchone()[0],
                 "flags_recorded": conn.execute("SELECT COUNT(*) FROM flags").fetchone()[0]}
        stats.update(dict(conn.execute("SELECT key, value FROM meta")))
        stats["by_source"] = dict(conn.execute("SELECT source, COUNT(*) FROM entities GROUP BY source"))
        return stats
    finally:
        conn.close()


def export_web_json(db_path: str | Path, out_path: str | Path) -> dict:
    """Export a compact name index for the static GitHub Pages demo."""
    conn = sqlite3.connect(db_path)
    try:
        raw = conn.execute(
            "SELECT n.name, e.source, e.program, e.name, e.entity_type, e.listed_on, e.remarks"
            " FROM names n JOIN entities e ON e.id=n.entity_id"
        ).fetchall()
        # [name, list, program, entity, entity_type, listed_on, remarks<=200 chars]
        rows = [[r[0], r[1], r[2], r[3], r[4] or "", r[5] or "",
                 " ".join((r[6] or "").split())[:200]] for r in raw]
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    finally:
        conn.close()
    payload = {"built_at": meta.get("built_at", ""), "sources": meta.get("sources", ""), "names": rows}
    Path(out_path).write_text(json.dumps(payload, separators=(",", ":")))
    return {"names": len(rows), "built_at": payload["built_at"]}
