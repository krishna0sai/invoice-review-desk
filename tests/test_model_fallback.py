"""Use a stub model endpoint to test grounding independently of a model install."""
import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import URLError

from extraction import apply_validation, extract
from model_fallback import apply_model_fallback

TEXT = """INVOICE
Harbor Lighting Inc.
Reference X-725
Desk lamp 2 15.00 30.00
Subtotal: 30.00
Tax: 0.00
Total: 30.00
"""

def fake_response(reply):
    return io.BytesIO(json.dumps({"message": {"content": json.dumps(reply)}}).encode())


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.result = extract([("PDF text", TEXT, None)])

    @patch.dict(os.environ, {"OLLAMA_MODEL": "test-model"})
    @patch("model_fallback.urlopen")
    def test_grounded_recovery_requires_review(self, request):
        request.return_value = fake_response({
            "fields": [
                {"key": "vendor", "value": "Harbor Lighting Inc.", "page": 1, "quote": "Harbor Lighting Inc."},
                {"key": "number", "value": "X-725", "page": 1, "quote": "Reference X-725"},
                {"key": "currency", "value": "USD", "page": 1, "quote": "Total: 30.00"},
                {"key": "total", "value": "0.00", "page": 1, "quote": "Tax: 0.00"},
            ],
            "line_items": [{"description": "Desk lamp", "quantity": "2", "unit_price": "15.00",
                            "amount": "30.00", "page": 1, "quote": "Desk lamp 2 15.00 30.00"}],
        })
        apply_model_fallback(self.result)
        apply_validation(self.result)
        self.assertEqual(self.result["fields"]["vendor"], "Harbor Lighting Inc.")
        self.assertEqual(self.result["fields"]["number"], "X-725")
        self.assertEqual(self.result["fields"]["total"], "30.00")
        self.assertIsNone(self.result["fields"]["currency"])
        self.assertEqual(len(self.result["line_items"]), 1)
        self.assertIn("Model suggestions used.", self.result["checks"]["source"][0])
        payload = json.loads(request.call_args.args[0].data)
        self.assertFalse(payload["stream"])
        self.assertIn("PAGE 1", payload["messages"][1]["content"])

    @patch.dict(os.environ, {"OLLAMA_MODEL": "test-model"})
    @patch("model_fallback.urlopen")
    def test_invented_quote_and_wrong_page_are_rejected(self, request):
        request.return_value = fake_response({
            "fields": [
                {"key": "vendor", "value": "Fake Vendor", "page": 1, "quote": "Fake Vendor"},
                {"key": "number", "value": "X-725", "page": 2, "quote": "Reference X-725"},
            ],
            "line_items": [{"description": "Desk lamp", "quantity": "8", "unit_price": "15.00",
                            "amount": "30.00", "page": 1, "quote": "Desk lamp 2 15.00 30.00"}],
        })
        apply_model_fallback(self.result)
        self.assertIsNone(self.result["fields"]["vendor"])
        self.assertIsNone(self.result["fields"]["number"])
        self.assertEqual(self.result["line_items"], [])

    @patch.dict(os.environ, {"OLLAMA_MODEL": "test-model"})
    @patch("model_fallback.urlopen", side_effect=URLError("offline"))
    def test_service_failure_keeps_rule_output(self, _request):
        apply_model_fallback(self.result)
        self.assertEqual(self.result["fields"]["total"], "30.00")
        self.assertIn("unavailable", self.result["checks"]["source"][0])

    @patch.dict(os.environ, {"OLLAMA_MODEL": ""})
    @patch("model_fallback.urlopen")
    def test_default_does_not_send_document(self, request):
        apply_model_fallback(self.result)
        request.assert_not_called()
        self.assertEqual(self.result["checks"]["source"], [])


if __name__ == "__main__":
    unittest.main()
