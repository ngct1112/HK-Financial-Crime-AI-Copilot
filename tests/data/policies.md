# Synthetic AML Policy Extracts (demo data — not real policy)

## Name screening and escalation

Customers must be screened against sanctions, PEP and adverse-media lists at onboarding and whenever lists are updated. A name-match score of 0.90 or above must be escalated to Financial Crime Compliance before any transaction is processed. Scores between 0.78 and 0.90 require analyst review with documented rationale for clearing or escalating the alert.

## Romanisation variants in Hong Kong KYC

Hong Kong customer names appear in both Cantonese and Mandarin romanisation, for example Chan and Chen, Wong and Wang, or Cheung and Zhang. Screening must canonicalise known romanisation variants and consider surname-first and given-name-first ordering before deciding that a match is a false positive.

## Structuring and threshold monitoring

Transactions just below the HK$100,000 reporting threshold require review for possible structuring, especially when repeated within a short period or split across accounts. Analysts should examine the customer's overall pattern rather than a single transaction in isolation, and document the business rationale for any decision to clear the alert.

## High-risk jurisdictions and counterparties

Payments involving high-risk jurisdictions or shell-company-like counterparties require enhanced due diligence, including source-of-funds evidence and senior approval. Velocity of ten or more transactions within 24 hours to a new counterparty is a review trigger even when individual amounts are small.

## Behavioural anomaly review

Where a transaction amount is a statistical outlier against the customer's own history, analysts should contact the customer or relationship manager to confirm the purpose of payment. Anomaly scores support prioritisation only and must never be the sole basis for exiting a customer relationship.

## Model governance and human oversight

AI-assisted screening and risk scoring are decision-support tools. Final decisions to block, report or exit must be made by accountable human reviewers. Model thresholds, false-positive rates and override reasons must be logged, reviewed quarterly, and approved through model risk governance before changes are deployed.
