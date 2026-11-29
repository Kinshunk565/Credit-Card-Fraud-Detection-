"""
Service Orchestration Layer for Payment Fraud Detection.

Orchestrates input sanitization, ML probability scoring, rule-based reasoning,
PCI DSS compliant card masking, and SQLite persistence.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import pandas as pd

import config
from src.database import insert_transaction
from src.explainer import (
    calculate_credit_score,
    explain_transaction,
    generate_decline_and_remediation_guidance,
)
from src.model import extract_features, get_or_load_model, infer_merchant_category
from src.schemas import (
    TransactionSubmissionRequest,
    hash_card_number,
    mask_card_number,
)

logger = logging.getLogger(__name__)


class FraudScoringService:
    def __init__(self):
        self._model = None

    @property
    def model(self):
        if self._model is None:
            self._model = get_or_load_model()
        return self._model

    def score_transaction(self, request: TransactionSubmissionRequest) -> Dict[str, Any]:
        """
        Score a single transaction request.
        
        1. Sanitizes card info (PCI DSS masking and salted hash).
        2. Engineers features.
        3. Predicts fraud probability via the ML model pipeline.
        4. Calculates explainability reasons and risk factors.
        5. Assigns verdict, action, and initial audit status.
        6. Persists to SQLite.
        """
        # Determine card mask and hash without ever storing raw card number
        if request.card_number:
            masked_card = mask_card_number(request.card_number)
            card_hash = hash_card_number(request.card_number)
        elif request.card_last4:
            masked_card = f"****-****-****-{request.card_last4}"
            card_hash = hash_card_number(request.card_last4)
        else:
            masked_card = "****-****-****-9999"
            card_hash = ""

        merchant_cat = infer_merchant_category(request.merchant)

        # Prepare single row DataFrame for feature extraction
        raw_df = pd.DataFrame([{
            "amount": request.amount,
            "merchant": request.merchant,
            "merchant_category": merchant_cat,
            "timestamp": request.timestamp,
            "location": request.location,
            "card_present": request.card_present,
        }])

        X_input = extract_features(raw_df)

        # Compute probability of fraud (class 1)
        proba = self.model.predict_proba(X_input)[0, 1]
        risk_score = float(proba)
        risk_percentage = int(round(risk_score * 100))

        # Assign verdict and recommended action based on configured thresholds
        if risk_score >= config.RISK_THRESHOLD_HIGH:
            verdict = "FRAUDULENT - DECLINED"
            risk_level = "HIGH"
            recommended_action = "BLOCK"
            status = "BLOCKED"
        elif risk_score >= config.RISK_THRESHOLD_MEDIUM:
            verdict = "SUSPICIOUS - REVIEW REQUIRED"
            risk_level = "MEDIUM"
            recommended_action = "FLAG_FOR_MANUAL_REVIEW"
            status = "FLAGGED_FOR_REVIEW"
        else:
            verdict = "LEGITIMATE"
            risk_level = "LOW"
            recommended_action = "APPROVE"
            status = "AUTO_APPROVED"

        raw_tx_dict = {
            "amount": request.amount,
            "merchant": request.merchant,
            "merchant_category": merchant_cat,
            "timestamp": request.timestamp,
            "location": request.location,
            "card_present": request.card_present,
        }

        # Generate human-readable reasons, credit/trust score, and decline remediation guidance
        reasons, factors = explain_transaction(raw_tx=raw_tx_dict, risk_score=risk_score)
        credit_score, credit_rating = calculate_credit_score(raw_tx=raw_tx_dict, risk_score=risk_score)
        guidance = generate_decline_and_remediation_guidance(raw_tx=raw_tx_dict, risk_score=risk_score, verdict=verdict)

        tx_id = f"tx_{uuid.uuid4().hex[:12]}"
        now_utc = datetime.now(timezone.utc).isoformat()

        record = {
            "id": tx_id,
            "amount": request.amount,
            "currency": request.currency or "USD",
            "merchant": request.merchant,
            "merchant_category": merchant_cat,
            "timestamp": request.timestamp,
            "location": request.location,
            "card_present": request.card_present,
            "masked_card": masked_card,
            "card_hash": card_hash,
            "risk_score": round(risk_score, 4),
            "risk_percentage": risk_percentage,
            "risk_level": risk_level,
            "verdict": verdict,
            "recommended_action": recommended_action,
            "reasons": reasons,
            "risk_factors": factors,
            "credit_score": credit_score,
            "credit_rating": credit_rating,
            "decline_code": guidance["decline_code"],
            "decline_reason": guidance["decline_reason"],
            "how_to_improve": guidance["how_to_improve"],
            "merchant_recommendations": guidance["merchant_recommendations"],
            "status": status,
            "created_at": now_utc,
        }

        # Store in SQLite safely; failure to persist to disk must not prevent scoring response
        try:
            insert_transaction(record)
        except Exception as e:
            logger.warning(f"Could not persist transaction to SQLite: {e}")

        return record


# Global singleton instance
scoring_service = FraudScoringService()
