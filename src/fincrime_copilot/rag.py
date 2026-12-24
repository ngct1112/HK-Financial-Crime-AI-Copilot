"""RAG-lite policy assistant: TF-IDF retrieval with cited, extractive answers.

No LLM API key and no cost. The retrieval + citation pattern is the same one a
production RAG system uses; swapping the extractive answerer for an LLM is a
one-function change, and the citations keep answers auditable either way.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, asdict

STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "for", "is", "are", "what", "when", "how", "should", "must", "with", "on", "by"}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP and len(t) > 2]


@dataclass
class Passage:
    doc: str
    text: str
    score: float

    def to_dict(self) -> dict:
        return asdict(self)


class PolicyIndex:
    def __init__(self, documents: dict[str, str]):
        self.chunks: list[tuple[str, str, Counter]] = []
        doc_freq: Counter = Counter()
        for name, text in documents.items():
            for para in [p.strip() for p in text.split("\n\n") if len(p.strip()) > 40]:
                counts = Counter(_tokens(para))
                self.chunks.append((name, para, counts))
                doc_freq.update(counts.keys())
        n = max(len(self.chunks), 1)
        self.idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in doc_freq.items()}

    def search(self, question: str, k: int = 3) -> list[Passage]:
        q = Counter(_tokens(question))
        scored = []
        for name, para, counts in self.chunks:
            score = sum(q[t] * counts.get(t, 0) * self.idf.get(t, 1.0) for t in q)
            norm = math.sqrt(sum((c * self.idf.get(t, 1.0)) ** 2 for t, c in counts.items())) or 1.0
            if score > 0:
                scored.append(Passage(name, para, round(score / norm, 4)))
        return sorted(scored, key=lambda p: p.score, reverse=True)[:k]

    def answer(self, question: str) -> dict:
        hits = self.search(question)
        if not hits:
            return {"answer": "No matching policy passage found. Escalate to Compliance rather than guessing.", "citations": []}
        top = hits[0]
        return {
            "answer": top.text,
            "citations": [{"doc": h.doc, "score": h.score} for h in hits],
            "note": "Extractive answer from the cited policy passage — verify against the source document before acting.",
        }
