"""
Unit tests for Fraud Scoring and Explainability Logic.
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.explainer import (
    calculate_credit_score,
    explain_transaction,
    generate_decline_and_remediation_guidance,
)
from src.model import classify_location, extract_features, get_or_load_model, infer_merchant_category
from src.schemas import (
    TransactionSubmissionRequest,
    hash_card_number,
    mask_card_number,
)
from src.service import FraudScoringService


class TestScoringAndExplainability(unittest.TestCase):

    def setUp(self):
        self.service = FraudScoringService()

    def test_pci_card_masking(self):
        """Verify PCI DSS card masking leaves only the last 4 digits visible."""
        raw_card = "4532789123459876"
        masked = mask_card_number(raw_card)
        self.assertEqual(masked, "****-****-****-9876")
        self.assertNotIn("453278912345", masked)

        # Short card input handling
        short_masked = mask_card_number("12")
        self.assertEqual(short_masked, "****-****-****-0000")

    def test_card_hashing_consistency(self):
        """Salted hash must be deterministic and never expose card digits."""
        pan = "4111222233334444"
        hash1 = hash_card_number(pan)
        hash2 = hash_card_number(pan)
        self.assertEqual(hash1, hash2)
        self.assertEqual(len(hash1), 64)  # SHA-256 length
        self.assertNotIn(pan, hash1)

    def test_merchant_category_inference(self):
        """Infers appropriate category from merchant text."""
        self.assertEqual(infer_merchant_category("Walmart Supercenter"), "grocery")
        self.assertEqual(infer_merchant_category("Apple Store Online"), "electronics")
        self.assertEqual(infer_merchant_category("Binance Crypto Exchange"), "crypto_giftcards")
        self.assertEqual(infer_merchant_category("Starbucks Coffee"), "food_beverage")
        self.assertEqual(infer_merchant_category("Chevron Gas #42"), "gas_station")

    def test_location_risk_classification(self):
        """Classifies locations according to risk tiers."""
        self.assertEqual(classify_location("Lagos, NG"), "INTERNATIONAL_HIGH_RISK")
        self.assertEqual(classify_location("Kyiv, UA"), "INTERNATIONAL_HIGH_RISK")
        self.assertEqual(classify_location("Toronto, CA"), "INTERNATIONAL_STANDARD")
        self.assertEqual(classify_location("New York, US"), "DOMESTIC_METRO")
        self.assertEqual(classify_location("Austin, US"), "DOMESTIC_LOW_RISK")

    def test_explain_transaction_legitimate(self):
        """Standard legitimate purchase generates benign reasons and low severity factors."""
        reasons, factors = explain_transaction(
            raw_tx={
                "amount": 25.50,
                "merchant": "CVS Pharmacy",
                "merchant_category": "pharmacy",
                "timestamp": "2026-11-28T14:30:00Z",
                "location": "Boston, US",
                "card_present": True,
            },
            risk_score=0.08,
        )
        self.assertTrue(any("passed" in r.lower() or "standard" in r.lower() for r in reasons))
        # Ensure card present decreased risk
        channel_factor = next(f for f in factors if f["factor"] == "Channel Risk")
        self.assertEqual(channel_factor["impact"], "DECREASES_RISK")

    def test_explain_transaction_fraud_factors(self):
        """High-value night CNP purchase in high-risk corridor surfaces critical reasons."""
        reasons, factors = explain_transaction(
            raw_tx={
                "amount": 2400.00,
                "merchant": "Binance Crypto Voucher",
                "merchant_category": "crypto_giftcards",
                "timestamp": "2026-11-28T03:15:00Z",
                "location": "Lagos, NG",
                "card_present": False,
            },
            risk_score=0.92,
        )
        # Should flag high amount
        self.assertTrue(any("$2,400.00" in r for r in reasons))
        # Should flag CNP
        self.assertTrue(any("Card-Not-Present" in r for r in reasons))
        # Should flag overnight hours
        self.assertTrue(any("03:00" in r for r in reasons))
        # Should flag high-risk corridor
        self.assertTrue(any("Lagos, NG" in r for r in reasons))

    def test_end_to_end_scoring_service(self):
        """End-to-end scoring pipeline produces bounded risk scores and persists correctly."""
        req = TransactionSubmissionRequest(
            amount=45.00,
            merchant="Starbucks Store",
            timestamp=datetime.now(timezone.utc).isoformat(),
            location="Seattle, US",
            card_present=True,
            card_last4="4321",
            currency="USD"
        )
        res = self.service.score_transaction(req)
        self.assertIn("id", res)
        self.assertTrue(0.0 <= res["risk_score"] <= 1.0)
        self.assertEqual(res["masked_card"], "****-****-****-4321")
        self.assertEqual(res["verdict"], "LEGITIMATE")
        self.assertEqual(res["recommended_action"], "APPROVE")
        self.assertEqual(res["status"], "AUTO_APPROVED")
        self.assertGreaterEqual(res["credit_score"], 300)
        self.assertLessEqual(res["credit_score"], 850)
        self.assertIn(res["credit_rating"], ["EXCELLENT", "GOOD", "FAIR", "HIGH_RISK"])
        self.assertIsInstance(res["how_to_improve"], list)
        self.assertIsInstance(res["merchant_recommendations"], list)

    def test_credit_score_calculation(self):
        """Cardholder credit/trust score stays within 300-850 and maps tiers accurately."""
        # Low risk transaction -> High score
        score_high, rating_high = calculate_credit_score({
            "amount": 50.0,
            "card_present": True,
            "location": "Austin, US"
        }, risk_score=0.05)
        self.assertGreaterEqual(score_high, 750)
        self.assertEqual(rating_high, "EXCELLENT")

        # High risk transaction -> Low score
        score_low, rating_low = calculate_credit_score({
            "amount": 2500.0,
            "card_present": False,
            "location": "Lagos, NG"
        }, risk_score=0.95)
        self.assertLess(score_low, 580)
        self.assertEqual(rating_low, "HIGH_RISK")

    def test_decline_and_remediation_guidance(self):
        """Declined or high-risk transaction yields diagnostic code and actionable recovery steps."""
        # Fraudulent micro-probe
        guidance = generate_decline_and_remediation_guidance(
            raw_tx={"amount": 1.99, "card_present": False, "merchant": "Test Shop", "location": "Kyiv, UA"},
            risk_score=0.88,
            verdict="FRAUDULENT"
        )
        self.assertEqual(guidance["decline_code"], "DEC_01_CARD_TESTING_SUSPECTED")
        self.assertIn("micro-amount", guidance["decline_reason"])
        self.assertGreater(len(guidance["how_to_improve"]), 0)
        self.assertGreater(len(guidance["merchant_recommendations"]), 0)

        # Legitimate transaction
        legit_guidance = generate_decline_and_remediation_guidance(
            raw_tx={"amount": 40.0, "card_present": True, "merchant": "Grocery", "location": "Boston, US"},
            risk_score=0.04,
            verdict="LEGITIMATE"
        )
        self.assertIsNone(legit_guidance["decline_code"])
        self.assertIsNone(legit_guidance["decline_reason"])


if __name__ == "__main__":
    unittest.main()
