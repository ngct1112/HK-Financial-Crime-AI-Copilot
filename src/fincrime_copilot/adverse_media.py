"""Adverse-media & entity research (v6).

Pipeline: Guardian API (optional free key) + HKMA regulator press releases
(keyless) + Bing/GDELT/Hacker News/Wikipedia fallbacks -> relevance/risk
pre-filter -> DeepSeek LLM structured due-diligence report with citations.

Guardrails:
- The LLM only summarises retrieved articles; every claim must cite a source.
- Allegations are labelled as allegations; identity matches are graded, never assumed.
- The API key is read from the DEEPSEEK_API_KEY environment variable only.
  Never commit it, never put it in the web page — use the proxy in worker/.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
GUARDIAN = "https://content.guardianapis.com/search"
HKMA = "https://api.hkma.gov.hk/public/press-releases"
ADVERSE_TERMS = "(fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)"
TYPE_RANK = {"regulator": 0, "news": 1, "community": 2, "encyclopaedia": 3}
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
USER_AGENT = "HK-Financial-Crime-AI-Copilot/6.0 (portfolio project; contact via GitHub)"

RISK_TERMS = {
    "fraud": 3, "money laundering": 3, "sanction": 3, "bribery": 3, "corruption": 3,
    "terror": 3, "trafficking": 3, "embezzle": 3, "ponzi": 3, "scam": 2,
    "arrested": 2, "charged": 2, "indicted": 3, "convicted": 3, "investigation": 2,
    "lawsuit": 1, "fine": 1, "penalty": 2, "bankruptcy": 1, "default": 1,
    "洗錢": 3, "詐騙": 3, "貪污": 3, "制裁": 3, "被捕": 2, "起訴": 2, "調查": 1,
}


def _source(title, url, publisher, date, type_, snippet=""):
    return {"title": title, "url": url, "domain": urllib.parse.urlparse(url).hostname or "",
            "publisher": publisher, "date": date, "seen_date": date, "type": type_,
            "language": "", "snippet": snippet[:300],
            "risk_score": sum(w for term, w in RISK_TERMS.items()
                              if term in (title + " " + snippet).lower())}


def _get_json(url, opener=None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    open_fn = opener or (lambda r: urllib.request.urlopen(r, timeout=30))
    with open_fn(req) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def fetch_guardian(entity, context="", max_records=20, api_key=None, opener=None):
    """Guardian Open Platform (free developer key). Optional: no key -> []."""
    api_key = api_key or os.environ.get("GUARDIAN_API_KEY", "")
    if not api_key:
        return []
    query = f'"{entity}" {context} AND {ADVERSE_TERMS}'.strip()
    params = urllib.parse.urlencode({
        "q": query, "show-fields": "trailText", "order-by": "relevance",
        "page-size": min(max_records, 50), "api-key": api_key})
    try:
        data = _get_json(f"{GUARDIAN}?{params}", opener)
    except Exception:
        return []
    out = []
    for r in data.get("response", {}).get("results", []):
        snippet = re.sub(r"<[^>]+>", "", (r.get("fields") or {}).get("trailText", ""))
        out.append(_source(r.get("webTitle", ""), r.get("webUrl", ""), "The Guardian",
                           (r.get("webPublicationDate") or "")[:10], "news", snippet))
    return [a for a in out if a["title"]]


def fetch_hkma(entity, max_records=10, opener=None):
    """HKMA press releases (keyless official API), titles mentioning the entity."""
    tokens = [t for t in re.findall(r"[a-z0-9]+", entity.lower()) if len(t) > 2]
    if not tokens:
        return []
    need = 2 if len(tokens) >= 2 else 1
    from_date = (datetime.now(timezone.utc) - timedelta(days=730)).strftime("%Y-%m-%d")
    records = []
    for offset in range(0, 500, 100):  # pagesize=100, up to ~2 years of releases
        params = urllib.parse.urlencode(
            {"lang": "en", "from_date": from_date, "pagesize": 100, "offset": offset})
        try:
            batch = _get_json(f"{HKMA}?{params}", opener).get("result", {}).get("records", [])
        except Exception:
            break
        records += batch
        if len(batch) < 100:
            break
    out = []
    for r in records:
        title = r.get("title", "")
        if sum(t in title.lower() for t in tokens) >= need:
            out.append(_source(title, r.get("link", ""), "HKMA (Hong Kong Monetary Authority)",
                               r.get("date", ""), "regulator"))
    return out[:max_records]


def _fetch_hn(entity):
    try:
        data = _get_json("https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode(
            {"query": entity + " fraud sanctions investigation", "tags": "story", "hitsPerPage": 15}))
    except Exception:
        return []
    return [_source(h["title"], h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
                    "Hacker News", (h.get("created_at") or "")[:10], "community")
            for h in data.get("hits", []) if h.get("title")]


def _fetch_wikipedia(entity):
    try:
        data = _get_json("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "list": "search", "srsearch": entity, "format": "json", "srlimit": 10}))
    except Exception:
        return []
    return [_source(r["title"], f"https://en.wikipedia.org/wiki/{urllib.parse.quote(r['title'].replace(' ', '_'))}",
                    "Wikipedia", (r.get("timestamp") or "")[:10], "encyclopaedia",
                    re.sub(r"<[^>]+>", "", r.get("snippet", "")))
            for r in data.get("query", {}).get("search", [])]


def sort_sources(sources):
    """Regulator/news first, encyclopaedia last; newest first within a type."""
    return sorted(sources, key=lambda a: (TYPE_RANK.get(a.get("type", "news"), 1),
                                          _neg_date(a.get("date", "")), -a.get("risk_score", 0)))


def _neg_date(date):
    digits = re.sub(r"\D", "", str(date))[:8].ljust(8, "0")
    return -int(digits) if digits.strip("0") else 0


def fetch_news(entity: str, context: str = "", max_records: int = 50, timespan: str = "3months",
               opener=None) -> list[dict]:
    """Aggregate solid sources first; fallbacks only fill gaps (<5 sources)."""
    if opener is not None:  # injected opener (tests): legacy GDELT path
        return _fetch_gdelt(entity, context, max_records, timespan, opener)
    sources = fetch_guardian(entity, context) + fetch_hkma(entity)
    if len(sources) < 5:
        sources += _fetch_bing_rss(entity, context, max_records)
    if len(sources) < 5:
        sources += _fetch_gdelt(entity, context, max_records, timespan)
    if len(sources) < 5:
        sources += _fetch_hn(entity)
    if len(sources) < 5:
        sources += _fetch_wikipedia(entity)
    seen, unique = set(), []
    for a in sources:
        key = re.sub(r"\W+", "", a["title"].lower())[:80]
        if key and key not in seen:
            seen.add(key); unique.append(a)
    return sort_sources(unique)[:30]


def _fetch_bing_rss(entity: str, context: str = "", max_records: int = 50) -> list[dict]:
    import html as html_lib
    import xml.etree.ElementTree as ET
    query = f'"{entity}" {context} (fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)'
    url = "https://www.bing.com/news/search?" + urllib.parse.urlencode({"q": query, "format": "rss"})
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            root = ET.fromstring(resp.read())
    except Exception:
        return []
    articles = []
    for item in root.iter("item"):
        title = html_lib.unescape((item.findtext("title") or "").strip())
        link = (item.findtext("link") or "").strip()
        real = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
        if not title:
            continue
        articles.append(_source(title, real, urllib.parse.urlparse(real).hostname or "Bing News",
                                (item.findtext("pubDate") or "").strip(), "news"))
        if len(articles) >= max_records:
            break
    return sorted(articles, key=lambda x: -x["risk_score"])


def _fetch_gdelt(entity: str, context: str = "", max_records: int = 50, timespan: str = "3months",
                 opener=None) -> list[dict]:
    terms = "(fraud OR corruption OR sanctions OR investigation OR arrested OR lawsuit OR scam OR bribery)"
    query = f'"{entity}" {context} {terms}'.strip()
    params = urllib.parse.urlencode({
        "query": query, "mode": "artlist", "format": "json",
        "maxrecords": max_records, "timespan": timespan, "sort": "hybridrel",
    })
    req = urllib.request.Request(f"{GDELT}?{params}", headers={"User-Agent": USER_AGENT})
    open_fn = opener or (lambda r: urllib.request.urlopen(r, timeout=60))
    raw = ""
    for attempt in range(2):  # GDELT throttles: one polite retry, then degrade gracefully
        try:
            with open_fn(req) as resp:
                raw = resp.read().decode("utf-8", "replace")
            break
        except (urllib.error.URLError, OSError):
            if attempt == 1:
                return []
            time.sleep(6)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []  # GDELT returns plain-text rate-limit messages with HTTP 200
    articles = []
    for a in data.get("articles", []):
        title = (a.get("title") or "").strip()
        if not title:
            continue
        score = sum(w for term, w in RISK_TERMS.items() if term in title.lower())
        art = _source(title, a.get("url", ""), a.get("domain", ""), a.get("seendate", ""), "news")
        art["language"] = a.get("language", ""); art["risk_score"] = score
        articles.append(art)
    # Deduplicate by normalised title, riskiest first.
    seen, unique = set(), []
    for a in sorted(articles, key=lambda x: -x["risk_score"]):
        key = re.sub(r"\W+", "", a["title"].lower())[:80]
        if key not in seen:
            seen.add(key)
            unique.append(a)
    return unique


SYSTEM_PROMPT = """You are an AML due-diligence analyst assistant. You receive retrieved news
articles about an entity and produce a structured adverse-media report.

Rules:
- Use ONLY the provided articles. Never add facts from memory.
- Every finding must cite its source as [n] matching the article list.
- Label unproven claims as allegations. Distinguish charged/convicted/cleared.
- Grade identity confidence: is the article clearly about this entity, possibly, or unclear?
- If articles appear to be about a different person/company with a similar name, say so.
- Regulator and news sources outweigh encyclopaedia/community sources; treat the
  latter as identity background only, and note source dates (newest findings first).
- Output JSON only, with keys: entity, overall_risk (LOW/MEDIUM/HIGH/UNKNOWN),
  identity_confidence (HIGH/MEDIUM/LOW), summary, findings (list of
  {category, description, status, date, citations}), recommended_actions (list),
  limitations (string)."""


def build_report(entity: str, articles: list[dict], api_key: str | None = None,
                 model: str = "deepseek-chat", opener=None) -> dict:
    """Ask DeepSeek for a cited, structured adverse-media report."""
    api_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set (environment variable only — never commit it)")
    numbered = "\n".join(
        f"[{i + 1}] ({a.get('type', 'news')}) {a['title']} — {a.get('publisher') or a['domain']}"
        f" ({a.get('date') or a['seen_date']}) {a.get('snippet', '')} {a['url']}"
        for i, a in enumerate(articles[:30]))
    payload = {
        "model": model, "temperature": 0.1,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Entity: {entity}\n\nArticles:\n{numbered or '(no articles retrieved)'}"},
        ],
    }
    req = urllib.request.Request(
        DEEPSEEK_URL, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}",
                 "User-Agent": USER_AGENT})
    open_fn = opener or (lambda r: urllib.request.urlopen(r, timeout=120))
    with open_fn(req) as resp:
        data = json.loads(resp.read().decode())
    report = json.loads(data["choices"][0]["message"]["content"])
    report["entity"] = entity
    report["articles_reviewed"] = len(articles)
    report["sources"] = articles[:30]
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    report["guardrail"] = "Decision support only — allegations are not proof; verify identity and facts before acting."
    return report


def research(entity: str, context: str = "", **kwargs) -> dict:
    articles = fetch_news(entity, context=context)
    return build_report(entity, articles, **kwargs)
