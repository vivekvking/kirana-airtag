import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

import app
import parser
import storage
import inventory


def extraction():
    return {"language": "Hinglish", "items": [
        {"name": "Wheat flour", "original_text": "2 kilo aata", "quantity": 2,
         "unit": "kg", "brand": None, "notes": "", "sku": "atta"}],
        "delivery_notes": "After 6 pm", "warnings": []}


class ValidationTests(unittest.TestCase):
    def test_missing_quantity_is_flagged(self):
        data = extraction()
        data["items"][0]["quantity"] = None
        self.assertIn("Confirm quantity", parser.validate_result(data)["warnings"][0])

    def test_invalid_quantities_rejected(self):
        for quantity in (-1, 0, True, "2", float("inf"), float("nan")):
            with self.subTest(quantity=quantity):
                data = extraction()
                data["items"][0]["quantity"] = quantity
                with self.assertRaises(parser.ExtractionError):
                    parser.validate_result(data)

    def test_malformed_output_rejected(self):
        for data in ([], {}, {**extraction(), "items": [{}]}):
            with self.assertRaises(parser.ExtractionError):
                parser.validate_result(data)

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-only", "OPENROUTER_MODEL": parser.DEFAULT_MODEL})
    def test_openrouter_contract(self):
        response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(extraction())}}]}
        with patch("parser.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as mock:
            data, model = parser.extract_order("2 kilo aata")
        request = mock.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(model, parser.DEFAULT_MODEL)
        self.assertTrue(payload["provider"]["require_parameters"])
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertEqual(data["items"][0]["quantity"], 2)

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-only", "OPENROUTER_MODEL": "proprietary/model"})
    def test_proprietary_model_rejected(self):
        with self.assertRaisesRegex(parser.ExtractionError, "open-weight"):
            parser.extract_order("rice")

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": ""})
    def test_missing_key(self):
        with self.assertRaisesRegex(parser.ExtractionError, "OPENROUTER_API_KEY"):
            parser.extract_order("rice")

    @patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-only", "OPENROUTER_MODEL": parser.DEFAULT_MODEL})
    def test_provider_failure_is_clear(self):
        with patch("parser.urlopen", side_effect=HTTPError("url", 402, "", {}, None)):
            with self.assertRaisesRegex(parser.ExtractionError, "credits"):
                parser.extract_order("rice")


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch.object(storage, "DATA_DIR", Path(self.temp.name))
        self.patch.start()
        self.inventory_patch = patch.object(inventory, "INVENTORY_PATH", Path(self.temp.name) / "inventory.json")
        self.inventory_patch.start()

    def tearDown(self):
        self.inventory_patch.stop()
        self.patch.stop()
        self.temp.cleanup()

    def request(self, path, body=None):
        request = Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    @patch("orders.extract_order", return_value=(extraction(), parser.DEFAULT_MODEL))
    def test_create_persist_read_and_status(self, mock):
        status, order = self.request("/api/orders", {"message": "2 kilo aata", "customer_name": "अदिति"})
        self.assertEqual(status, 201)
        self.assertEqual(order["customer_name"], "अदिति")
        self.assertEqual(json.loads(storage.order_path(order["id"]).read_text())["original_message"], "2 kilo aata")
        self.assertEqual(self.request("/api/orders")[1][0]["id"], order["id"])
        self.assertEqual(self.request(f"/api/orders/{order['id']}/status", {"status": "packed"})[1]["status"], "packed")
        self.assertEqual(storage.list_orders()[0]["status"], "packed")
        self.assertEqual(self.request(f"/api/orders/{order['id']}/status", {"status": "bad"})[0], 400)

    @patch("orders.extract_order", return_value=({**extraction(), "items": [], "warnings": ["Greeting only."]}, parser.DEFAULT_MODEL))
    def test_non_order_does_not_persist(self, mock):
        self.assertEqual(self.request("/api/orders", {"message": "hello"})[0], 422)
        self.assertEqual(storage.list_orders(), [])

    @patch("orders.extract_order", side_effect=parser.ExtractionError("Provider failed"))
    def test_failed_extraction_does_not_persist(self, mock):
        self.assertEqual(self.request("/api/orders", {"message": "rice"})[0], 502)
        self.assertEqual(storage.list_orders(), [])

    @patch("orders.extract_order", return_value=(extraction(), "mock-open-model"))
    @patch("orders.compose_reply", return_value="Review the list")
    def test_chat_preview_and_confirmation_endpoint(self, reply, extract):
        status, draft = self.request("/api/chats", {"message":"2 kg atta", "source":"voice"})
        self.assertEqual(status,201)
        self.assertFalse(draft["submitted"])
        self.assertEqual(draft["allocations"],{})
        status, confirmed = self.request(f"/api/orders/{draft['id']}/confirm", {"revision":draft["revision"]})
        self.assertEqual(status,200)
        self.assertTrue(confirmed["submitted"])
        self.assertEqual(confirmed["invoice"]["total_paise"],9000)
        status, duplicate = self.request(f"/api/orders/{draft['id']}/confirm", {"revision":draft["revision"]})
        self.assertEqual(duplicate["invoice"],confirmed["invoice"])

    def test_bad_requests_and_private_files(self):
        for message in (" ", 123, "x" * 5001):
            self.assertEqual(self.request("/api/orders", {"message": message})[0], 400)
        self.assertEqual(self.request("/.env")[0], 404)
        self.assertEqual(self.request("/api/orders/../../secret/status", {"status": "packed"})[0], 400)

    def test_inventory_endpoints(self):
        self.assertEqual(len(self.request("/api/inventory")[1]), 10)
        status, products = self.request("/api/inventory", {"sku": "campa-cola", "available": 0})
        self.assertEqual(status, 200)
        self.assertEqual(next(p for p in products if p["sku"] == "campa-cola")["available"], 0)
        self.assertEqual(self.request("/api/inventory/products", {"name": "Parle-G", "unit": "packet", "available": 3, "aliases": ["parle"]})[0], 201)

    @patch("app.voice.transcribe", return_value={"text": "one milk", "needs_confirmation": True})
    def test_voice_endpoint_does_not_create_order(self, transcribe):
        request = Request(self.base + "/api/transcribe?language=hi", data=b"test-audio",
                          headers={"Content-Type": "audio/webm;codecs=opus"})
        with urlopen(request) as response:
            self.assertEqual(json.load(response)["text"], "one milk")
        transcribe.assert_called_once_with(b"test-audio", "hi", "webm")
        self.assertEqual(storage.list_orders(), [])

    def test_clarification_endpoint_updates_existing_draft(self):
        draft = extraction()
        draft["items"][0]["quantity"] = None
        with patch("orders.extract_order", side_effect=[(draft, parser.DEFAULT_MODEL), (extraction(), parser.DEFAULT_MODEL)]):
            status, first = self.request("/api/orders", {"message": "aata chahiye"})
            self.assertEqual(first["availability_status"], "needs_clarification")
            status, updated = self.request(f"/api/orders/{first['id']}/messages", {"message": "2 kilo"})
            self.assertEqual(status, 200)
            self.assertEqual(updated["id"], first["id"])
            self.assertEqual(updated["availability_status"], "ready")
            self.assertEqual(len(storage.list_orders()), 1)


if __name__ == "__main__":
    unittest.main()
