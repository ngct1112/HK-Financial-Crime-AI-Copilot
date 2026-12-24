"""Real watchlist database built from free official sanctions sources.

Sources (no API key, no cost):
- US OFAC SDN list + aliases (public domain): sanctionslistservice.ofac.treas.gov
- UN Security Council Consolidated List XML: scsanctions.un.org

The pipeline downloads both, normalises them into SQLite, and the flagging
engine screens names against every primary name and alias with explainable
scores. Refresh daily — designations change several times a week.
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from .screening import band_for, canonical_tokens, normalise, score_name

OFAC_SDN = "https://sanctionslistservice.ofac.treas.gov/api/publicationpreview/exports/sdn.csv"
OFAC_ALT = "https://sanctionslistservice.ofac.treas.gov/api/publicationpreview/exports/alt.csv"
UN_LIST = "https://scsanctions.un.org/resources/xml/en/consolidated.xml"
USER_AGENT = "HK-Financial-Crime-AI-Copilot/2.0 (portfolio project; contact via GitHub)"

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
                             "remarks": text(node, "COMMENTS1"), "listed_on": text(node, "LISTED_ON")})
            names.append({"entity_id": ent_id, "name": name, "is_alias": 0})
            for alias in node.findall(".//ALIAS_NAME"):
                alias_name = _clean(alias.text)
                if alias_name:
                    names.append({"entity_id": ent_id, "name": alias_name, "is_alias": 1})
    return entities, names


def build_database(db_path: str | Path, fetch=_fetch) -> dict:
    """Download OFAC + UN lists and rebuild the SQLite watchlist database."""
    ofac_entities, ofac_names = parse_ofac(fetch(OFAC_SDN), fetch(OFAC_ALT))
    un_entities, un_names = parse_un(fetch(UN_LIST))
    entities = ofac_entities + un_entities
    names = [n for n in ofac_names + un_names if n["name"]]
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
                         [("built_at", built_at), ("sources", "OFAC SDN + UN Security Council Consolidated List")])
        conn.commit()
    finally:
        conn.close()
    return {"entities": len(entities), "names": len(names),
            "ofac_entities": len(ofac_entities), "un_entities": len(un_entities), "built_at": built_at}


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
        rows = conn.execute(
            "SELECT n.name, e.source, e.program, e.name FROM names n JOIN entities e ON e.id=n.entity_id"
        ).fetchall()
        meta = dict(conn.execute("SELECT key, value FROM meta"))
    finally:
        conn.close()
    payload = {"built_at": meta.get("built_at", ""), "sources": meta.get("sources", ""), "names": rows}
    Path(out_path).write_text(json.dumps(payload, separators=(",", ":")))
    return {"names": len(rows), "built_at": payload["built_at"]}
