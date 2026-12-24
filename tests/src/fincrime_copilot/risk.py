"""Transaction risk scoring: transparent rules + behavioural anomaly signal."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict

HIGH_RISK_COUNTRIES = {"KP", "IR", "SY", "MM", "RU", "BY"}
STRUCTURING_BAND = (90_000, 100_000)  # just below a HK$100k reporting threshold


@dataclass
class RiskAssessment:
    score: int
    band: str
    signals: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def assess_transaction(tx: dict, history_amounts: list[float] | None = None) -> RiskAssessment:
    score = 0
    signals: list[str] = []
    amount = float(tx.get("amount_hkd", 0))

    if STRUCTURING_BAND[0] <= amount < STRUCTURING_BAND[1]:
        score += 35
        signals.append("amount just below HK$100k threshold (possible structuring)")
    elif amount >= 500_000:
        score += 20
        signals.append("high-value transaction (>= HK$500k)")
    elif amount >= 100_000:
        score += 10
        signals.append("amount above HK$100k")

    country = str(tx.get("counterparty_country", "")).upper()
    if country in HIGH_RISK_COUNTRIES:
        score += 30
        signals.append(f"counterparty in high-risk jurisdiction ({country})")

    if tx.get("counterparty_type") == "shell_company":
        score += 20
        signals.append("counterparty flagged as shell-company-like")
    if int(tx.get("tx_count_24h", 0)) >= 10:
        score += 15
        signals.append("velocity: 10+ transactions in 24h")
    if tx.get("new_counterparty"):
        score += 10
        signals.append("first payment to this counterparty")

    # Behavioural anomaly: log-amount z-score versus the customer's own history.
    if history_amounts and len(history_amounts) >= 5 and amount > 0:
        logs = [math.log(a) for a in history_amounts if a > 0]
        mean = sum(logs) / len(logs)
        var = sum((x - mean) ** 2 for x in logs) / len(logs)
        sd = math.sqrt(var) or 1.0
        z = (math.log(amount) - mean) / sd
        if z >= 3:
            score += 25
            signals.append(f"amount is a behavioural outlier (log z-score {z:.1f})")
        elif z >= 2:
            score += 12
            signals.append(f"amount above customer's usual pattern (log z-score {z:.1f})")

    score = min(score, 100)
    band = "ESCALATE" if score >= 70 else "REVIEW" if score >= 40 else "MONITOR" if score >= 20 else "CLEAR"
    return RiskAssessment(score, band, signals or ["no risk signals triggered"])
