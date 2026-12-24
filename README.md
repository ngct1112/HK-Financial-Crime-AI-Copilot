# HK Financial Crime AI Copilot

**Explainable name screening, transaction risk scoring and a cited policy assistant for Hong Kong financial crime teams — built with zero paid APIs and zero runtime dependencies.**

By **Alex Ng** — Data Analytics / AI Transformation, Hong Kong. PMP · CFA Level II Candidate · Databricks Certified Generative AI Engineer · Microsoft Fabric & Azure certified.

> Name screening now runs against **real watchlist data** from eight free official sources (US OFAC SDN + Consolidated, UN Security Council, EU FSF, UK, Canada SEMA, Australia DFAT, Switzerland SECO). Transaction and policy data remain synthetic. No employer or customer data is used. This is a portfolio demonstration of method, not a production screening system — a match is a lead to verify, never proof of identity.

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

## Real watchlist database (v2)

Free official sources, no API key:

- **US OFAC SDN + Consolidated (non-SDN) lists** — public domain, OFAC Sanctions List Service
- **UN Security Council Consolidated List** — XML from scsanctions.un.org
- **EU Consolidated Financial Sanctions List (FSF)** — European Commission, reuse with attribution
- **UK Sanctions List (FCDO)** — Open Government Licence v3.0

If one source is down, the build continues with the others and records the failure.

```bash
# Download both lists and build the SQLite flagging database
PYTHONPATH=src python3 -m fincrime_copilot.cli build-db
PYTHONPATH=src python3 -m fincrime_copilot.cli stats
# -> 35,616 entities · 95,579 names & aliases across 5 lists (24 Dec 2026 build)

# Flag a name against the real database (ESCALATE / REVIEW matches are logged)
PYTHONPATH=src python3 -m fincrime_copilot.cli screen-db "Kim Jong Un"
PYTHONPATH=src python3 -m fincrime_copilot.cli screen-db "Alex Ng"   # -> []

# Or run the free local flagging API
PYTHONPATH=src python3 -m fincrime_copilot.cli serve --port 8000
# GET http://127.0.0.1:8000/screen?name=Vladimir%20Putin
# GET http://127.0.0.1:8000/stats
```

A scheduled GitHub Action (`.github/workflows/refresh-data.yml`) rebuilds the database daily and refreshes the demo index, because designations change several times a week. The SQLite file itself is generated locally and not committed; the compact JSON index for the web demo is.

## Adverse-media & entity research (v4, DeepSeek)

Guardian/HKMA/Bing/GDELT news retrieval + DeepSeek LLM structured due-diligence report:
overall risk, identity-confidence grade, cited findings with allegation status,
recommended actions and limitations. The LLM only summarises retrieved articles
and must cite them; it never decides identity.

```bash
export DEEPSEEK_API_KEY=...   # environment only — never commit this
PYTHONPATH=src python3 -m fincrime_copilot.cli research "Wirecard"
# or via the local API: GET /research?entity=Wirecard
```

For the public demo, deploy the free Cloudflare Worker in `worker/` — it holds
the key as a Worker secret (`wrangler secret put DEEPSEEK_API_KEY`), so the key
never reaches GitHub or the browser. Then set `RESEARCH_API` in `docs/index.html`
to the Worker URL. **Never paste an API key into the repo, the page, or chat;
rotate any key that has been shared in plain text.**

## v6 — solid news, entity details, analyst workflow

- **Solid news first.** Research now tries, in order: **The Guardian API**
  (optional free developer key — proper dated news), **HKMA press releases**
  (keyless official Hong Kong regulator source, titles matched to the entity),
  then Bing News / GDELT / Hacker News / Wikipedia only to fill gaps.
  Regulator and news sources rank before encyclopaedia background, and every
  source shows publisher, date and type. Without a Guardian key everything
  still works via HKMA + fallbacks.
- **Entity details.** The web index now carries entity type, listing date and
  list remarks (incl. DOB/nationality where published) per name. The demo
  groups the same person across lists into one card with list badges.
- **Analyst workflow.** Optional DOB + nationality inputs adjust the score
  with a stated reason (match boosts, mismatch lowers, never auto-clears).
  After research, **Download case report** (self-contained HTML: screened
  name, match details, AI report, sources, timestamp, guardrail) or **Print**.

Guardian key setup (free, optional): register at
https://open-platform.theguardian.com/access/ , then store the key as a
secret — never in the repo or page:

```bash
wrangler secret put GUARDIAN_API_KEY   # Cloudflare Worker (public demo)
export GUARDIAN_API_KEY=...            # local CLI use
```

## v7 — free for everyone, built to be used

Everything remains **$0 to run**: GitHub Pages hosting, free official data,
free Cloudflare Worker tier, browser-side screening.

- **Three more official lists** in the daily pipeline (per-source failure
  tolerance): **Canada** Consolidated Autonomous Sanctions (bilingual XML,
  Open Government Licence - Canada), **Australia DFAT** Consolidated List
  (XLSX parsed with stdlib zip/XML only), **Switzerland SECO** consolidated
  XML (incl. Latin spelling variants, e.g. Lukashenko/Lukashenka).
- **Batch screening**: paste names or upload a CSV
  (`name[, YYYY-MM-DD, nationality]`), results table + downloadable results
  CSV — all client-side, nothing uploaded.
- **Saved monitoring**: ⭐ monitor a name; it is re-screened against the
  current database on every visit and flagged if its band changes. Stored
  only in your browser (localStorage).
- **Shareable links**: `?name=...&dob=...&nat=...` auto-screens on open;
  one-click Copy share link.
- **Chinese support**: expanded Cantonese/Mandarin surname romanisation map
  plus Chinese-character surnames （陳 = Chan/Chen, 黃 = Wong/Huang, 李 = Lee/Li…)
  mapped for screening, with the mapping shown as a note.
- **Trust header**: live name/list counts, last refresh date, and
  "Free · No sign-up · Screening runs in your browser" badges.
- **Cost protection**: the Worker caches research reports for 24h per entity
  (repeat clicks cost nothing) and rate-limits uncached research to
  30/day per IP with a clear 429 message — screening itself is unlimited.

## Interactive demo

Open [`docs/index.html`](docs/index.html) in a browser, or enable GitHub Pages on the `docs/` folder for a free hosted demo. The page loads the real eight-list name index (`docs/watchlist.json`) and screens in vanilla JavaScript — no build step, no tracking, no cost. Live demo: https://ngct1112.github.io/HK-Financial-Crime-AI-Copilot/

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
