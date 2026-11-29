"""
Pydantic Schemas for Request Validation and API Responses.

Enforces strict input validation, payment industry field sanitization,
and PCI-DSS data protection rules (masking PAN, preventing plain-text card storage).
"""

import hashlib
import re
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator
import config


def mask_card_number(pan: str) -> str:
    """
    Mask payment card Primary Account Number (PAN) according to PCI DSS Requirements.
    Format: ************1234 (keeping only the last 4 digits visible).
    """
    digits = re.sub(r"\D", "", pan)
    if len(digits) < 4:
        return "****-****-****-0000"
    last4 = digits[-4:]
    return f"****-****-****-{last4}"


def hash_card_number(pan: str) -> str:
    """Generate salted SHA-256 hash of PAN for velocity checks without storing raw data."""
    digits = re.sub(r"\D", "", pan)
    salted = f"{config.TOKENIZATION_SALT}:{digits}".encode("utf-8")
    return hashlib.sha256(salted).hexdigest()


class TransactionSubmissionRequest(BaseModel):
    amount: float = Field(
        ...,
        gt=0.0,
        le=500000.0,
        description="Transaction amount in currency units (must be > 0.00 and <= 500,000.00)",
        examples=[149.99]
    )
    merchant: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Name of merchant or store",
        examples=["Best Buy Online"]
    )
    timestamp: str = Field(
        ...,
        description="ISO 8601 formatted timestamp of the transaction (e.g. 2026-11-28T14:30:00Z)",
        examples=["2026-11-28T02:45:00Z"]
    )
    location: str = Field(
        ...,
        min_length=2,
        max_length=100,
        description="City, Country / Geographic region of transaction",
        examples=["New York, US"]
    )
    card_present: bool = Field(
        ...,
        description="True for Card-Present (POS Chip/PIN, tap), False for Card-Not-Present (e-commerce, phone)",
        examples=[False]
    )
    # Optional card reference fields (PCI DSS sanitized)
    card_number: Optional[str] = Field(
        None,
        description="Optional full or partial card number. Plaintext is NEVER stored or logged; it is masked immediately.",
        examples=["4111222233334567"]
    )
    card_last4: Optional[str] = Field(
        None,
        min_length=4,
        max_length=4,
        pattern=r"^\d{4}$",
        description="Last 4 digits of card number if card_number is not provided",
        examples=["4567"]
    )
    currency: Optional[str] = Field(
        "USD",
        min_length=3,
        max_length=3,
        description="3-letter ISO-4217 currency code",
        examples=["USD"]
    )

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        try:
            # Accepts standard ISO format
            clean_v = v.replace("Z", "+00:00")
            datetime.fromisoformat(clean_v)
            return v
        except Exception:
            raise ValueError("Timestamp must be a valid ISO-8601 formatted string (e.g. 2026-11-28T14:30:00Z)")

    @field_validator("merchant")
    @classmethod
    def sanitize_merchant(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Merchant name cannot be empty or blank")
        return cleaned

    @field_validator("location")
    @classmethod
    def sanitize_location(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Location cannot be empty or blank")
        return cleaned


class RiskFactor(BaseModel):
    factor: str
    detail: str
    impact: Literal["INCREASES_RISK", "DECREASES_RISK", "NEUTRAL"]
    severity: Literal["HIGH", "MEDIUM", "LOW", "BENIGN"]


class TransactionResponse(BaseModel):
    id: str
    amount: float
    currency: str
    merchant: str
    merchant_category: str
    timestamp: str
    location: str
    card_present: bool
    masked_card: str
    risk_score: float = Field(..., ge=0.0, le=1.0)
    risk_percentage: int = Field(..., ge=0, le=100)
    risk_level: Literal["LOW", "MEDIUM", "HIGH"]
    verdict: Literal["LEGITIMATE", "SUSPICIOUS - REVIEW REQUIRED", "FRAUDULENT - DECLINED"]
    recommended_action: Literal["APPROVE", "FLAG_FOR_MANUAL_REVIEW", "BLOCK"]
    reasons: List[str]
    risk_factors: List[RiskFactor]
    credit_score: int = Field(..., ge=300, le=850, description="Cardholder trust & credit risk score (300-850)")
    credit_rating: Literal["EXCELLENT", "GOOD", "FAIR", "HIGH_RISK"]
    decline_code: Optional[str] = Field(None, description="Diagnostic decline code if transaction was declined or held")
    decline_reason: Optional[str] = Field(None, description="Detailed explanation of why the card was declined")
    how_to_improve: List[str] = Field(default_factory=list, description="Remediation steps for cardholder to get payment approved")
    merchant_recommendations: List[str] = Field(default_factory=list, description="Guidance for merchant to accept payment securely")
    status: Literal["AUTO_APPROVED", "FLAGGED_FOR_REVIEW", "BLOCKED", "RESOLVED_LEGITIMATE", "CONFIRMED_FRAUD"]
    created_at: str


class StatusUpdateRequest(BaseModel):
    status: Literal["FLAGGED_FOR_REVIEW", "RESOLVED_LEGITIMATE", "CONFIRMED_FRAUD"]
    reviewer_notes: Optional[str] = Field(None, max_length=500)


class DashboardSummaryResponse(BaseModel):
    total_transactions: int
    flagged_count: int
    fraud_blocked_count: int
    approved_count: int
    average_risk_score: float
