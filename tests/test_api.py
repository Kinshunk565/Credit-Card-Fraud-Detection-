"""
Integration unit tests for FastAPI REST Endpoints and Validation.
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient
from app import app
from src.database import init_db


class TestFraudAPIEndpoints(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)

    def test_score_legitimate_transaction(self):
        """Submit a normal daytime grocery transaction."""
        payload = {
            "amount": 34.20,
            "merchant": "Walmart Supercenter",
            "timestamp": "2026-11-28T14:15:00Z",
            "location": "Dallas, US",
            "card_present": True,
            "card_number": "4111222233331111",
            "currency": "USD"
        }
        response = self.client.post("/api/v1/score", json=payload)
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertIn("id", data)
        self.assertEqual(data["amount"], 34.20)
        self.assertEqual(data["masked_card"], "****-****-****-1111")
        self.assertNotIn("411122223333", str(data))  # Strict PCI sanitization
        self.assertEqual(data["verdict"], "LEGITIMATE")
        self.assertEqual(data["recommended_action"], "APPROVE")
        self.assertIsInstance(data["reasons"], list)
        self.assertGreaterEqual(len(data["reasons"]), 1)

    def test_score_high_risk_transaction(self):
        """Submit a late-night high-value overseas CNP transaction."""
        payload = {
            "amount": 2850.00,
            "merchant": "Binance Crypto Voucher",
            "timestamp": "2026-11-28T03:30:00Z",
            "location": "Lagos, NG",
            "card_present": False,
            "card_number": "5500000011119999",
            "currency": "USD"
        }
        response = self.client.post("/api/v1/score", json=payload)
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertIn("id", data)
        self.assertIn(data["verdict"], ["FRAUDULENT - DECLINED", "SUSPICIOUS - REVIEW REQUIRED"])
        self.assertIn(data["recommended_action"], ["BLOCK", "FLAG_FOR_MANUAL_REVIEW"])
        self.assertGreaterEqual(data["risk_score"], 0.35)

    def test_validation_error_negative_amount(self):
        """Reject negative amount with clean 422 error structure."""
        payload = {
            "amount": -50.00,
            "merchant": "Target",
            "timestamp": "2026-11-28T12:00:00Z",
            "location": "Austin, US",
            "card_present": True
        }
        response = self.client.post("/api/v1/score", json=payload)
        self.assertEqual(response.status_code, 422)
        data = response.json()
        self.assertEqual(data["error"], "Malformed Transaction Payload")
        self.assertTrue(any("amount" in d["field"] for d in data["details"]))

    def test_validation_error_invalid_timestamp(self):
        """Reject unparseable timestamp."""
        payload = {
            "amount": 100.00,
            "merchant": "Apple Store",
            "timestamp": "not-a-valid-date",
            "location": "New York, US",
            "card_present": False
        }
        response = self.client.post("/api/v1/score", json=payload)
        self.assertEqual(response.status_code, 422)
        data = response.json()
        self.assertEqual(data["error"], "Malformed Transaction Payload")
        self.assertTrue(any("timestamp" in d["field"] for d in data["details"]))

    def test_list_transactions_and_filtering(self):
        """Verify listing transactions and status filtering."""
        response = self.client.get("/api/v1/transactions?limit=10")
        self.assertEqual(response.status_code, 200)
        items = response.json()
        self.assertIsInstance(items, list)
        self.assertGreater(len(items), 0)

        # Filter by status
        response_filtered = self.client.get("/api/v1/transactions?status=AUTO_APPROVED")
        self.assertEqual(response_filtered.status_code, 200)
        for tx in response_filtered.json():
            self.assertEqual(tx["status"], "AUTO_APPROVED")

    def test_get_and_patch_transaction_review_workflow(self):
        """Verify transaction lookup and reviewer status transition."""
        # 1. Create a transaction
        create_res = self.client.post("/api/v1/score", json={
            "amount": 120.00,
            "merchant": "Best Buy Online",
            "timestamp": "2026-11-28T18:00:00Z",
            "location": "Chicago, US",
            "card_present": False,
            "card_last4": "8877"
        })
        tx_id = create_res.json()["id"]

        # 2. Retrieve single transaction
        get_res = self.client.get(f"/api/v1/transactions/{tx_id}")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.json()["id"], tx_id)

        # 3. Patch status to FLAGGED_FOR_REVIEW
        patch_res = self.client.patch(
            f"/api/v1/transactions/{tx_id}/status",
            json={"status": "FLAGGED_FOR_REVIEW", "reviewer_notes": "Unusual pattern, flagged by analyst."}
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(patch_res.json()["status"], "FLAGGED_FOR_REVIEW")

        # 4. Resolve status to RESOLVED_LEGITIMATE
        resolve_res = self.client.patch(
            f"/api/v1/transactions/{tx_id}/status",
            json={"status": "RESOLVED_LEGITIMATE", "reviewer_notes": "Cardholder confirmed purchase via SMS 2FA."}
        )
        self.assertEqual(resolve_res.status_code, 200)
        self.assertEqual(resolve_res.json()["status"], "RESOLVED_LEGITIMATE")

    def test_get_nonexistent_transaction_returns_404(self):
        """Lookup of unknown transaction ID returns 404."""
        response = self.client.get("/api/v1/transactions/tx_nonexistent999")
        self.assertEqual(response.status_code, 404)

    def test_dashboard_summary_endpoint(self):
        """Verify dashboard summary metrics aggregations."""
        # Ensure at least one transaction exists
        self.client.post("/api/v1/score", json={
            "amount": 20.00,
            "merchant": "Target Store",
            "timestamp": "2026-11-28T10:00:00Z",
            "location": "Boston, US",
            "card_present": True
        })
        response = self.client.get("/api/v1/dashboard/summary")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("total_transactions", data)
        self.assertIn("flagged_count", data)
        self.assertIn("fraud_blocked_count", data)
        self.assertIn("approved_count", data)
        self.assertIn("average_risk_score", data)
        self.assertGreater(data["total_transactions"], 0)

    def test_model_info_endpoint(self):
        """Verify model metadata endpoint returns training evaluation metrics."""
        response = self.client.get("/api/v1/model/info")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("model", data)
        self.assertIn("evaluation_metrics", data)
        self.assertIn("roc_auc", data["evaluation_metrics"])
        self.assertIn("pr_auc", data["evaluation_metrics"])


if __name__ == "__main__":
    unittest.main()
