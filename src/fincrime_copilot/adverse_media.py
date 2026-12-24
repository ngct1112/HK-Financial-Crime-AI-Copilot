"""Adverse-media & entity research (v4).

Pipeline: free news retrieval (GDELT DOC 2.0, no key) -> relevance/risk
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
from datetime import datetime, timezone

GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
USER_AGENT = "HK-Financial-Crime-AI-Copilot/4.0 (portfolio project; contact via GitHub)"

RISK_TERMS = {
    "fraud": 3, "money laundering": 3, "sanction": 3, "bribery": 3, "corruption": 3,
    "terror": 3, "trafficking": 3, "embezzle": 3, "ponzi": 3, "scam": 2,
    "arrested": 2, "charged": 2, "indicted": 3, "convicted": 3, "investigation": 2,
    "lawsuit": 1, "fine": 1, "penalty": 2, "bankruptcy": 1, "default": 1,
    "洗錢": 3, "詐騙": 3, "貪污": 3, "制裁": 3, "被捕": 2, "起訴": 2, "調查": 1,
}


def fetch_news(entity: str, context: str = "", max_records: int = 50, timespan: str = "3months",
               opener=None) -> list[dict]:
    """Search free news (Bing News RSS primary, GDELT fallback) for adverse media."""
    if opener is None:
        articles = _fetch_bing_rss(entity, context, max_records)
        if articles:
            return articles
    return _fetch_gdelt(entity, context, max_records, timespan, opener)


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
        articles.append({
            "title": title, "url": real,
            "domain": urllib.parse.urlparse(real).hostname or "",
            "language": "", "seen_date": (item.findtext("pubDate") or "").strip(),
            "risk_score": sum(w for term, w in RISK_TERMS.items() if term in title.lower()),
        })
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
        articles.append({
            "title": title, "url": a.get("url", ""), "domain": a.get("domain", ""),
            "language": a.get("language", ""), "seen_date": a.get("seendate", ""),
            "risk_score": score,
        })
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
        f"[{i + 1}] {a['title']} — {a['domain']} ({a['seen_date']}) {a['url']}"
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
