"""
Explainability engine for Credit Card Fraud Risk Scoring.

Surfaces human-understandable reason codes and decision factors for compliance,
dispute resolution, and fraud analyst triage.
"""
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd
from src.model import HIGH_RISK_CATEGORIES, infer_merchant_category, classify_location


def explain_transaction(
    raw_tx: Dict[str, Any],
    risk_score: float,
) -> Tuple[List[str], List[Dict[str, Any]]]:
    """
    Generate human-readable reason codes and structured factor weights for a scored transaction.
    
    Returns:
        reasons: List of clear descriptive strings explaining the risk verdict.
        factors: List of structured factor contributions with severity ('HIGH', 'MEDIUM', 'LOW', 'BENIGN').
    """
    reasons: List[str] = []
    factors: List[Dict[str, Any]] = []

    amount = float(raw_tx.get("amount", 0.0))
    card_present = bool(raw_tx.get("card_present", False))
    merchant = str(raw_tx.get("merchant", ""))
    merchant_category = raw_tx.get("merchant_category") or infer_merchant_category(merchant)
    location = str(raw_tx.get("location", ""))
    loc_tier = classify_location(location)

    # Parse timestamp
    ts_val = raw_tx.get("timestamp")
    if isinstance(ts_val, str):
        try:
            ts = datetime.fromisoformat(ts_val.replace("Z", "+00:00"))
        except Exception:
            ts = datetime.now(timezone.utc)
    elif isinstance(ts_val, datetime):
        ts = ts_val
    else:
        ts = datetime.now(timezone.utc)

    hour = ts.hour
    is_night = (hour >= 23 or hour <= 5)

    # 1. Card Present vs Card-Not-Present
    if not card_present:
        reasons.append("Card-Not-Present (CNP) transaction initiated online without physical EMV chip verification.")
        factors.append({
            "factor": "Channel Risk",
            "detail": "Card-Not-Present (e-commerce)",
            "impact": "INCREASES_RISK",
            "severity": "MEDIUM",
        })
    else:
        factors.append({
            "factor": "Channel Risk",
            "detail": "Card Present (POS Chip/PIN)",
            "impact": "DECREASES_RISK",
            "severity": "BENIGN",
        })

    # 2. Transaction Amount Checks
    if amount >= 1500.0:
        reasons.append(f"Transaction amount (${amount:,.2f}) is exceptionally high, exceeding the 99th percentile baseline.")
        factors.append({
            "factor": "High Value Transaction",
            "detail": f"${amount:,.2f} exceeds typical card spending limit",
            "impact": "INCREASES_RISK",
            "severity": "HIGH",
        })
    elif amount >= 500.0:
        reasons.append(f"Elevated transaction amount (${amount:,.2f}) compared to typical consumer average ($45.00).")
        factors.append({
            "factor": "Elevated Amount",
            "detail": f"${amount:,.2f} requires extra authentication tier",
            "impact": "INCREASES_RISK",
            "severity": "MEDIUM",
        })
    elif amount <= 3.50 and not card_present:
        reasons.append(f"Low nominal amount (${amount:,.2f}) on CNP channel matches automated card testing / BIN-probing patterns.")
        factors.append({
            "factor": "Card Testing Pattern",
            "detail": "Potential micro-authorization probe",
            "impact": "INCREASES_RISK",
            "severity": "HIGH",
        })
    else:
        factors.append({
            "factor": "Transaction Amount",
            "detail": f"${amount:,.2f} within standard normal distribution",
            "impact": "DECREASES_RISK",
            "severity": "BENIGN",
        })

    # 3. Time of Transaction
    if is_night:
        reasons.append(f"Initiated during high-risk hours ({hour:02d}:00 local time) when account takeover velocity peaks.")
        factors.append({
            "factor": "Temporal Anomaly",
            "detail": f"High-risk overnight window ({hour:02d}:00)",
            "impact": "INCREASES_RISK",
            "severity": "MEDIUM",
        })
    else:
        factors.append({
            "factor": "Temporal Pattern",
            "detail": f"Daytime purchase ({hour:02d}:00)",
            "impact": "DECREASES_RISK",
            "severity": "BENIGN",
        })

    # 4. Merchant Category Risk
    if merchant_category in HIGH_RISK_CATEGORIES or any(w in merchant.lower() for w in ["crypto", "gift", "rolex", "western union"]):
        reasons.append(f"Merchant '{merchant}' operates in high-risk liquidation category ({merchant_category}).")
        factors.append({
            "factor": "Merchant Category Vulnerability",
            "detail": f"Category '{merchant_category}' experiences elevated chargeback velocity",
            "impact": "INCREASES_RISK",
            "severity": "HIGH",
        })
    else:
        factors.append({
            "factor": "Merchant Category",
            "detail": f"Standard merchant tier ({merchant_category})",
            "impact": "DECREASES_RISK",
            "severity": "BENIGN",
        })

    # 5. Geographic & Regional Risk
    if loc_tier == "INTERNATIONAL_HIGH_RISK":
        reasons.append(f"Transaction originates from a high-risk cross-border corridor ({location}).")
        factors.append({
            "factor": "Geographic Corridor",
            "detail": f"High-risk cross-border region: {location}",
            "impact": "INCREASES_RISK",
            "severity": "HIGH",
        })
    elif loc_tier == "INTERNATIONAL_STANDARD":
        reasons.append(f"Cross-border transaction detected ({location}).")
        factors.append({
            "factor": "Geographic Corridor",
            "detail": f"International transaction: {location}",
            "impact": "INCREASES_RISK",
            "severity": "LOW",
        })
    else:
        factors.append({
            "factor": "Geographic Corridor",
            "detail": f"Standard domestic location ({location})",
            "impact": "DECREASES_RISK",
            "severity": "BENIGN",
        })

    # Fallback if no specific high risk triggered but overall model is elevated
    if risk_score >= 0.70 and not reasons:
        reasons.append("Multiple ensemble decision trees flagged non-linear risk interactions across attributes.")
    elif risk_score < 0.35:
        # For legitimate transactions, provide clear positive confirmation
        if not reasons:
            reasons.append("Standard transaction pattern matching normal cardholder behavior.")
        reasons.insert(0, "Transaction passed risk checks across amount, merchant, and location baselines.")

    return reasons, factors
