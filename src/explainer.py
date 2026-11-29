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


def calculate_credit_score(raw_tx: Dict[str, Any], risk_score: float) -> Tuple[int, str]:
    """
    Calculate an estimated cardholder trust & credit risk score on the standard 300 - 850 scale.
    
    Returns:
        score: int between 300 and 850.
        rating: 'EXCELLENT' (750-850), 'GOOD' (670-749), 'FAIR' (580-669), or 'HIGH_RISK' (300-579).
    """
    amount = float(raw_tx.get("amount", 0.0))
    card_present = bool(raw_tx.get("card_present", False))
    location = str(raw_tx.get("location", ""))
    loc_tier = classify_location(location)

    # Base score calculated inversely from fraud risk probability
    # risk_score 0.0 -> base 820; risk_score 1.0 -> base 350
    base_score = 820 - int(risk_score * 470)

    # Positive modifiers
    if card_present:
        base_score += 20  # Physical EMV chip/PIN verification
    if loc_tier == "DOMESTIC_LOW_RISK":
        base_score += 15  # Known domestic corridor
    if 10.0 <= amount <= 200.0:
        base_score += 10  # Optimal everyday spending band

    # Negative modifiers
    if loc_tier == "INTERNATIONAL_HIGH_RISK":
        base_score -= 40
    if amount >= 1500.0:
        base_score -= 30
    elif amount <= 3.50 and not card_present:
        base_score -= 35

    score = max(300, min(850, base_score))

    if score >= 750:
        rating = "EXCELLENT"
    elif score >= 670:
        rating = "GOOD"
    elif score >= 580:
        rating = "FAIR"
    else:
        rating = "HIGH_RISK"

    return score, rating


def generate_decline_and_remediation_guidance(
    raw_tx: Dict[str, Any],
    risk_score: float,
    verdict: str
) -> Dict[str, Any]:
    """
    Generate comprehensive diagnostics explaining:
    1. Why the credit card transaction was declined or held for review.
    2. How the cardholder can resolve it and get approved.
    3. How the merchant can accept the payment safely.
    """
    amount = float(raw_tx.get("amount", 0.0))
    card_present = bool(raw_tx.get("card_present", False))
    merchant = str(raw_tx.get("merchant", ""))
    merchant_category = raw_tx.get("merchant_category") or infer_merchant_category(merchant)
    location = str(raw_tx.get("location", ""))
    loc_tier = classify_location(location)

    # Parse hour
    ts_val = raw_tx.get("timestamp")
    try:
        if isinstance(ts_val, str):
            ts = datetime.fromisoformat(ts_val.replace("Z", "+00:00"))
        else:
            ts = ts_val or datetime.now(timezone.utc)
    except Exception:
        ts = datetime.now(timezone.utc)
    hour = ts.hour
    is_night = (hour >= 23 or hour <= 5)

    is_declined = "FRAUDULENT" in verdict
    is_review = "SUSPICIOUS" in verdict

    if not is_declined and not is_review:
        # Legitimate transaction
        return {
            "decline_code": None,
            "decline_reason": None,
            "how_to_improve": [
                "Transaction authorized successfully with optimal trust metrics.",
                "Keep contact information updated with your bank for instant fraud text alerts.",
                "Enable biometric two-factor authentication for frictionless online checkouts."
            ],
            "merchant_recommendations": [
                "Authorization approved. Settlement can proceed under standard payment rails."
            ]
        }

    # Determine primary decline reason & code
    if amount <= 3.50 and not card_present:
        decline_code = "DEC_01_CARD_TESTING_SUSPECTED"
        decline_reason = (
            f"Transaction declined due to potential automated card testing (BIN-probing). "
            f"The micro-amount (${amount:.2f}) on a Card-Not-Present channel matches syndicates testing stolen card lists."
        )
    elif loc_tier == "INTERNATIONAL_HIGH_RISK":
        decline_code = "DEC_02_HIGH_RISK_GEO_CORRIDOR"
        decline_reason = (
            f"Transaction blocked due to cross-border jurisdiction restrictions ({location}). "
            f"The originating IP or merchant terminal is outside your normal domestic operating region."
        )
    elif amount >= 1000.0 and not card_present:
        decline_code = "DEC_03_HIGH_VALUE_CNP_UNVERIFIED"
        decline_reason = (
            f"Transaction held because the amount (${amount:,.2f}) significantly exceeds typical single-order baselines "
            f"on an unverified online checkout (Card-Not-Present) without 3D Secure authentication."
        )
    elif is_night and not card_present:
        decline_code = "DEC_04_OVERNIGHT_VELOCITY_ANOMALY"
        decline_reason = (
            f"Transaction flagged during high-risk overnight hours ({hour:02d}:00 local time). "
            f"Unusual temporal activity triggers fraud holds to prevent unauthorized account takeover."
        )
    elif merchant_category in HIGH_RISK_CATEGORIES:
        decline_code = "DEC_05_RESTRICTED_MERCHANT_CATEGORY"
        decline_reason = (
            f"Transaction restricted because merchant '{merchant}' operates in a high chargeback liquidation sector "
            f"({merchant_category}) frequently targeted for fraudulent cash conversion."
        )
    else:
        decline_code = "DEC_06_COMPOSITE_RISK_THRESHOLD"
        decline_reason = (
            f"Transaction exceeded automated risk safety thresholds ({risk_score:.0%}). "
            f"Multiple non-linear factors across device, amount, and location triggered precautionary protection."
        )

    # Actionable steps for cardholder to fix it
    how_to_improve = [
        "Complete 3D Secure (3DS) Verification: Check your mobile banking app or SMS for a one-time verification code (OTP) to authenticate this purchase.",
        "Pre-Authorize with Your Bank: Call the customer service number on the back of your card and inform them you are making this purchase so they can remove the fraud lock.",
        "Use a Digital Wallet or Chip & PIN: Switch to Apple Pay, Google Pay, or physical chip & PIN checkout. Tokenized biometrics eliminate Card-Not-Present vulnerability.",
        "Match Billing Address (AVS): Verify that your billing street address and postal code exactly match the address printed on your credit card statement.",
        "Lower or Split Order Amount: For high-value purchases, consider splitting the order or contacting the merchant's customer service for an invoiced payment link."
    ]

    # Actionable steps for merchant
    merchant_recommendations = [
        "Deploy 3-D Secure 2.2 (3DS): Enforce 3DS challenge on orders over $500 to shift chargeback liability to the issuing bank.",
        "Require CVV2 & Postal Code Verification: Ensure Address Verification Service (AVS) full match before clearing goods.",
        "Enable Velocity Rate-Limiting: Throttle repeated checkout attempts from identical IP addresses or device fingerprints."
    ]

    return {
        "decline_code": decline_code,
        "decline_reason": decline_reason,
        "how_to_improve": how_to_improve,
        "merchant_recommendations": merchant_recommendations
    }
