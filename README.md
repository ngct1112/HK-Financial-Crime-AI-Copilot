# HK Financial Crime AI Copilot

**Explainable name screening, transaction risk scoring and a cited policy assistant for Hong Kong financial crime teams — built with zero paid APIs and zero runtime dependencies.**

By **Alex Ng** — Data Analytics / AI Transformation, Hong Kong. PMP · CFA Level II Candidate · Databricks Certified Generative AI Engineer · Microsoft Fabric & Azure certified.

> All data in this repository is synthetic. No employer, customer or watchlist data is used. This is a portfolio demonstration of method, not a production screening system.

## Why this project

Financial crime analytics is where data science meets accountability: a model that cannot explain itself cannot be used. This project shows three production patterns in miniature, each designed the way a bank would need it — explainable, thresholded, auditable, and honest about its limits.

| Capability | What it demonstrates | Production equivalent |
|---|---|---|
| **Name screening** | Romanisation-alias canonicalisation (Chan/Chen, Wong/Wang, Cheung/Zhang), order-insensitive token matching, fuzzy scoring, ESCALATE / REVIEW / MONITOR bands with reasons | Sanctions, PEP and adverse-media screening with tuned thresholds and false-positive management |
| **Transaction risk scoring** | Transparent rules (structuring band, high-risk jurisdictions, velocity, shell-company flags) plus a behavioural log-amount z-score against the customer's own history | AML transaction monitoring with rules + ML anomaly detection and alert prioritisation |
| **Policy assistant (RAG-lite)** | TF-IDF retrieval over policy documents, extractive answers with citations, and refusal to guess when nothing matches | Enterprise RAG chatbot over compliance policy, with grounding and audit trail |

## Quick start (free, 30 seconds)

```bash
git clone https://github.com/ngct1112/HK-Financial-Crime-AI-Copilot.git
cd HK-Financial-Crime-AI-Copilot
PYTHONPATH=src python3 -m fincrime_copilot.cli demo
```

No installs, no API keys, no cloud account. Python 3.10+ standard library only.

Try the individual capabilities:

```bash
# Mandarin romanisation still matches the Cantonese watchlist entry
PYTHONPATH=src python3 -m fincrime_copilot.cli screen "Chen Tai Man"

# Structuring-band amount, high-risk jurisdiction, velocity, new counterparty
PYTHONPATH=src python3 -m fincrime_copilot.cli risk --amount 98500 --country MM --tx-24h 12 --new-counterparty

# Cited policy answer — or an honest "no match" instead of a hallucination
PYTHONPATH=src python3 -m fincrime_copilot.cli ask "When must a name match be escalated?"
```

## Interactive demo

Open [`docs/index.html`](docs/index.html) in a browser, or enable GitHub Pages on the `docs/` folder for a free hosted demo. The page re-implements the screening and policy-search logic in vanilla JavaScript — no build step, no tracking, no cost.

## Design decisions

- **Explainability first.** Every score ships with human-readable reasons an analyst can paste into a case file.
- **Thresholds are policy, not magic.** Bands map to actions (escalate, review, monitor, clear) and are documented in the synthetic policy file the assistant retrieves from.
- **Hong Kong specifics.** Cantonese/Mandarin romanisation variants and surname-first ordering are first-class matching concerns, not afterthoughts.
- **Human oversight.** The policy corpus itself states that AI scoring is decision support; blocking, reporting and exit decisions stay with accountable reviewers.
- **Free by construction.** Standard-library Python and vanilla JS mean anyone can run, fork and audit this at zero cost. The RAG answerer is extractive by design; swapping in an LLM is a one-function change that keeps the citation layer intact.

## Tests

```bash
python3 -m pytest tests/ -q   # or: PYTHONPATH=src python3 -m pytest tests/ -q
```

GitHub Actions runs the suite on every push (`.github/workflows/ci.yml`).

## Roadmap

- [ ] Embedding-based retrieval option (sentence-transformers) alongside TF-IDF, with retrieval evaluation
- [ ] Screening evaluation harness: precision/recall across threshold bands on a larger synthetic name set
- [ ] Relationship-graph features for counterparty networks
- [ ] Streamlit / Fabric / Databricks deployment notes for enterprise environments

## Licence

MIT — see [`LICENSE`](LICENSE).
