"""Explainable name screening: normalisation, aliases, fuzzy + token scoring.

Deliberately dependency-free so the demo runs anywhere for free. In production
this layer would sit in front of a governed screening engine; here it shows the
matching logic, thresholds and audit trail an analyst needs.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict
from difflib import SequenceMatcher

# Common Cantonese / Mandarin romanisation variants seen in Hong Kong KYC data.
ALIASES = {
    "chan": {"chen", "tan"},
    "wong": {"wang", "huang"},
    "lee": {"li", "lei"},
    "cheung": {"zhang", "chang"},
    "lam": {"lin", "lim"},
    "ng": {"wu", "eng"},
    "ho": {"he", "ha"},
    "kwok": {"guo", "kok"},
    "tse": {"xie", "che"},
    "yiu": {"yao"},
    "sze": {"shi"},
    "au": {"ou"},
    "pang": {"peng"},
    "tang": {"deng", "thang"},
    "lau": {"liu", "low"},
    "chow": {"zhou", "chau"},
    "leung": {"liang"},
    "tsang": {"zeng"},
    "yuen": {"yuan"},
    "mak": {"mai"},
}
_REVERSE = {v: k for k, vs in ALIASES.items() for v in vs}


def normalise(name: str) -> str:
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def canonical_tokens(name: str) -> list[str]:
    return [_REVERSE.get(t, t) for t in normalise(name).split()]


def _token_score(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    # Order-insensitive: HK names appear in both surname-first and given-first order.
    best = []
    for token in a:
        best.append(max(SequenceMatcher(None, token, other).ratio() for other in b))
    return sum(best) / len(best)


@dataclass
class Match:
    watchlist_name: str
    list_name: str
    score: float
    band: str
    reasons: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def band_for(score: float) -> str:
    if score >= 0.90:
        return "ESCALATE"
    if score >= 0.78:
        return "REVIEW"
    if score >= 0.65:
        return "MONITOR"
    return "CLEAR"


def score_name(customer: str, watchlist_name: str) -> tuple[float, list[str]]:
    reasons: list[str] = []
    c_norm, w_norm = normalise(customer), normalise(watchlist_name)
    if c_norm == w_norm and c_norm:
        return 1.0, ["exact normalised name match"]

    c_tokens, w_tokens = canonical_tokens(customer), canonical_tokens(watchlist_name)
    if sorted(c_tokens) == sorted(w_tokens) and c_tokens:
        reasons.append("same tokens after romanisation-alias canonicalisation")
        return 0.97, reasons
    if set(c_tokens) & set(w_tokens):
        reasons.append(f"shared token(s): {', '.join(sorted(set(c_tokens) & set(w_tokens)))}")

    sequence = SequenceMatcher(None, " ".join(c_tokens), " ".join(w_tokens)).ratio()
    token = _token_score(c_tokens, w_tokens)
    score = round(0.55 * token + 0.45 * sequence, 4)
    reasons.append(f"token similarity {token:.2f}; sequence similarity {sequence:.2f}")
    return score, reasons


def screen(customer: str, watchlist: list[dict], threshold: float = 0.65) -> list[Match]:
    matches = []
    for entry in watchlist:
        score, reasons = score_name(customer, entry["name"])
        if score >= threshold:
            matches.append(Match(entry["name"], entry.get("list", "internal"), score, band_for(score), reasons))
    return sorted(matches, key=lambda m: m.score, reverse=True)
