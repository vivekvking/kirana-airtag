"""Synthetic images and mocked providers only; never customer data."""
import base64
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import app
import inventory
import invoices
import storage

# Synthetic 1x1 PNG. OCR accuracy is intentionally not asserted by mocked tests.
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a5WQAAAAASUVORK5CYII=')
EXTRACTION = {"language": "Hindi", "items": [
    {"name": "Wheat flour", "original_text": "आटा २ किलो", "quantity": 2,
     "unit": "kg", "brand": None, "notes": "", "sku": None}],
    "delivery_notes": "Deliver in the evening", "warnings": []}


def provider_response(data=None, finish="stop", usage=None):
    return io.BytesIO(json.dumps({
        "choices": [{"finish_reason": finish, "message": {"content": json.dumps(EXTRACTION if data is None else data)}}],
        "usage": usage}).encode())


class InvoiceIsolation:
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for target, name, value in ((invoices, "RUNS_DIR", Path(self.temp.name)/"runs"),
                                    (storage, "DATA_DIR", Path(self.temp.name)/"orders"),
                                    (inventory, "INVENTORY_PATH", Path(self.temp.name)/"inventory.json")):
            patcher = patch.object(target, name, value)
            patcher.start(); self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {"OPENROUTER_API_KEY": "synthetic-test-key", "OPENROUTER_INVOICE_MODEL": invoices.DEFAULT_MODEL})
        env.start(); self.addCleanup(env.stop)


class InvoiceTests(InvoiceIsolation, unittest.TestCase):
    def test_30b_multimodal_contract_and_schema(self):
        for model in invoices.MODELS:
            with self.subTest(model=model), patch("invoices.urlopen", return_value=provider_response(usage={"total_tokens": 112, "cost": 0.001})) as mock:
                run = invoices.extract_image(PNG, model)
                request = mock.call_args.args[0]
                payload = json.loads(request.data)
                self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/chat/completions")
                self.assertEqual(payload["model"], model)
                self.assertEqual(payload["response_format"], {"type": "json_object"})
                self.assertEqual(payload["temperature"], 0)
                self.assertNotIn("models", payload)
                self.assertIn(json.dumps(invoices.SCHEMA), payload["messages"][0]["content"])
                self.assertIn("English", payload["messages"][0]["content"])
                image_part = payload["messages"][1]["content"][1]
                self.assertEqual(image_part["image_url"]["url"], "data:image/png;base64," + base64.b64encode(PNG).decode())
                self.assertEqual(mock.call_args.kwargs["timeout"], 180)
                self.assertEqual(run["extraction"], EXTRACTION)
                self.assertEqual(run["model"], model)
                self.assertEqual(run["output_language"], "English")
                self.assertEqual(run["validation_status"], "ready")
                self.assertEqual(run["usage"]["cost"], 0.001)

    @patch("invoices.urlopen")
    def test_invalid_inputs_fail_before_provider_call(self, mock):
        for image in (b"", b"not an image", b"%PDF-1.4", b"a" * (invoices.MAX_IMAGE_BYTES+1)):
            with self.subTest(image_length=len(image)), self.assertRaises(ValueError):
                invoices.extract_image(image)
        for model in ("google/gemini-test", "qwen/qwen3-vl-8b-thinking", "", "all"):
            with self.assertRaises(ValueError):
                invoices.extract_image(PNG, model)
        mock.assert_not_called()

    def test_missing_key(self):
        with patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}), self.assertRaisesRegex(invoices.ExtractionError, "OPENROUTER_API_KEY"):
            invoices.extract_image(PNG)
        self.assertEqual(invoices.list_runs(), [])

    def test_fixed_30b_model_ignores_legacy_environment_override(self):
        with patch.dict(os.environ, {"OPENROUTER_INVOICE_MODEL": "qwen/qwen3-vl-8b-instruct"}), patch("invoices.urlopen", return_value=provider_response()):
            self.assertEqual(invoices.extract_image(PNG)["model"], "qwen/qwen3-vl-30b-a3b-instruct")

    def test_runs_are_isolated_and_no_image_or_stock_writes(self):
        initial = inventory.stock_view()
        with patch("invoices.urlopen", return_value=provider_response()):
            first = invoices.extract_image(PNG)
        with patch("invoices.urlopen", return_value=provider_response()):
            second = invoices.extract_image(PNG)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["image_sha256"], second["image_sha256"])
        self.assertEqual(invoices.read_run(first["id"]), first)
        self.assertEqual([run["id"] for run in invoices.list_runs()], [second["id"],first["id"]])
        self.assertEqual(storage.list_orders(), [])
        self.assertEqual(inventory.stock_view(), initial)
        files = list(Path(self.temp.name).rglob("*.*"))
        self.assertEqual(len(files), 3)  # catalogue seed + two extraction records
        self.assertTrue(all(file.suffix == ".json" for file in files))
        self.assertNotIn(base64.b64encode(PNG).decode(), json.dumps(first))
        self.assertNotIn("synthetic-test-key", json.dumps(first))

    def test_bad_provider_output_does_not_save(self):
        bad_sku = copy.deepcopy(EXTRACTION); bad_sku["items"][0]["sku"] = "made-up"
        for data in ([], {}, {**EXTRACTION, "items": [{}]}, bad_sku):
            with self.subTest(data=data), patch("invoices.urlopen", return_value=provider_response(data)), self.assertRaises(invoices.ExtractionError):
                invoices.extract_image(PNG)
        self.assertEqual(invoices.list_runs(), [])

    def test_truncation_refusal_and_non_json_are_not_saved(self):
        for finish in ("length", "content_filter", None):
            with patch("invoices.urlopen", return_value=provider_response(finish=finish)), self.assertRaisesRegex(invoices.ExtractionError, "incomplete"):
                invoices.extract_image(PNG)
        response = {"choices":[{"finish_reason":"stop", "message":{"content":"not JSON"}}]}
        with patch("invoices.urlopen", return_value=io.BytesIO(json.dumps(response).encode())), self.assertRaises(invoices.ExtractionError):
            invoices.extract_image(PNG)
        self.assertEqual(invoices.list_runs(), [])

    def test_provider_errors_are_sanitized_and_not_saved(self):
        errors = [HTTPError("url", code, "private provider body", {}, None) for code in (400,401,402,404,429,500)]
        errors += [URLError("private network error"), TimeoutError()]
        for error in errors:
            with patch("invoices.urlopen", side_effect=error), self.assertRaises(invoices.ExtractionError) as caught:
                invoices.extract_image(PNG)
            self.assertNotIn("private", str(caught.exception))
        self.assertEqual(invoices.list_runs(), [])

    def test_missing_metrics_are_unknown_and_zero_cost_is_preserved(self):
        self.assertTrue(all(value is None for value in invoices.usage_metrics(None).values()))
        self.assertEqual(invoices.usage_metrics({"cost":0})["cost"], 0)
        for value in (True, -1, "10", float("nan"), float("inf")):
            self.assertIsNone(invoices.usage_metrics({"cost": value})["cost"])
        self.assertIsNone(invoices.usage_metrics({"total_tokens":1.5})["total_tokens"])

    def test_unreadable_or_uncertain_extraction_can_be_saved_for_review(self):
        uncertain = copy.deepcopy(EXTRACTION); uncertain["items"][0]["quantity"] = None
        for data in (uncertain, {**EXTRACTION, "items":[], "warnings":["Image is unreadable."]}):
            with patch("invoices.urlopen", return_value=provider_response(data)):
                run = invoices.extract_image(PNG)
                self.assertEqual(run["validation_status"], "needs_review")
                self.assertTrue(run["extraction"]["warnings"])

    def test_run_id_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            invoices.read_run("../../.env")


class InvoiceAPITests(InvoiceIsolation, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1",0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()

    def request(self, path, body=None):
        request = Request(self.base + path, data=body, headers={"Content-Type":"image/png"})
        try:
            response = urlopen(request)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def test_api_create_list_read_and_config(self):
        model = invoices.DEFAULT_MODEL
        with patch("invoices.urlopen", return_value=provider_response()):
            status, run = self.request("/api/invoice-extractions?model="+model, PNG)
        self.assertEqual(status, 201)
        self.assertEqual(run["model"], model)
        self.assertEqual(self.request("/api/invoice-extractions")[1], [run])
        self.assertEqual(self.request("/api/invoice-extractions/"+run["id"])[1], run)
        config = self.request("/api/config")[1]
        self.assertEqual([entry["id"] for entry in config["invoice_models"]], list(invoices.MODELS))
        self.assertNotIn("synthetic-test-key", json.dumps(config))
        self.assertEqual(self.request("/api/orders")[1], [])
        self.assertEqual(self.request("/api/invoice-extractions/IX-"+"a"*32)[0],404)
        self.assertEqual(self.request("/api/invoice-extractions/invalid")[0],400)

    def test_api_bad_upload_model_and_provider_failures(self):
        for body in (b"", b"not-image"):
            self.assertEqual(self.request("/api/invoice-extractions", body)[0],400)
        self.assertEqual(self.request("/api/invoice-extractions?model=unknown", PNG)[0],400)
        self.assertEqual(self.request("/api/invoice-extractions?model=", PNG)[0],400)
        with patch("invoices.urlopen", side_effect=TimeoutError()):
            self.assertEqual(self.request("/api/invoice-extractions", PNG)[0],502)
        self.assertEqual(invoices.list_runs(), [])


if __name__ == "__main__":
    unittest.main()
