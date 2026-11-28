from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

import inventory
import orders
from parser import ExtractionError
import storage
import voice


def item(name, quantity=1, unit=None, sku=None, brand=None, notes=""):
    return {"name": name, "quantity": quantity, "unit": unit, "sku": sku,
            "brand": brand, "original_text": name, "notes": notes}


def parsed(*items, warnings=None):
    return {"language": "Hinglish", "items": list(items), "warnings": warnings or [], "delivery_notes": ""}


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.patches = [patch.object(storage, "DATA_DIR", base / "orders"),
                        patch.object(inventory, "INVENTORY_PATH", base / "inventory.json"),
                        patch("orders.compose_reply", side_effect=ExtractionError("Offline"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def reconcile(self, *items, warnings=None):
        return inventory.reconcile(parsed(*items, warnings=warnings), inventory.stock_view())

    def test_store_defaults(self):
        result = self.reconcile(item("milk", 1, "L"), item("toned milk", 1, "L"),
                                item("Maggi", 2), item("Campa", 1))
        self.assertEqual([i["sku"] for i in result["items"]], ["milk-full-cream", "milk-toned", "maggi-basic", "campa-cola"])
        self.assertEqual(result["availability_status"], "ready")
        self.assertEqual(result["items"][3]["name"], "Campa Cola")

    def test_explicit_toned_source_overrides_generic_label(self):
        milk = item("milk", 1, "L", sku="milk-full-cream")
        milk["original_text"] = "1 litre toned milk"
        self.assertEqual(self.reconcile(milk)["items"][0]["sku"], "milk-toned")

    def test_no_unknown_or_different_brand_substitution(self):
        result = self.reconcile(item("Pepsi", 1), item("milk", 1, "L", brand="Mother Dairy"))
        self.assertEqual(result["allocations"], {})
        self.assertTrue(all(i["availability"] == "unmatched" for i in result["items"]))

    def test_metric_conversion_and_dozen(self):
        result = self.reconcile(item("Sugar", 500, "g"), item("milk", 500, "ml"), item("Eggs", 1, "dozen"))
        self.assertEqual(result["allocations"], {"sugar": .5, "milk-full-cream": .5, "eggs": 12})

    def test_duplicate_lines_are_aggregated_before_checking_stock(self):
        inventory.set_available("campa-cola", 1)
        result = self.reconcile(item("Campa", 1), item("Campa", 1))
        self.assertEqual(result["allocations"], {})
        self.assertTrue(all(i["availability"] == "unavailable" for i in result["items"]))

    def test_ambiguous_or_missing_quantity_is_draft(self):
        result = self.reconcile(item("Maggi", None, "packet"), warnings=["Two packets or two twin-packs?"])
        self.assertEqual(result["availability_status"], "needs_clarification")
        self.assertEqual(result["allocations"], {})

    def test_sold_out_line_blocks_partial_reservation(self):
        result = self.reconcile(item("milk", 1, "L"), item("Fresh Coriander", 1, "bunch", "coriander"))
        self.assertEqual(result["allocations"], {})
        self.assertIn("only 0", " ".join(result["warnings"]))

    def test_clarification_updates_same_order_and_reserves_once(self):
        with patch("orders.extract_order", return_value=(parsed(item("Maggi", None, "packet")), "test-open-model")):
            draft = orders.process_message("2 packets of 2 Maggi")
        self.assertEqual(inventory.stock_view()[2]["available"], 30)
        with patch("orders.extract_order", return_value=(parsed(item("Maggi", 2, "packet")), "test-open-model")) as extract:
            ready = orders.process_message("Just two single packets", order_id=draft["id"])
        self.assertEqual(draft["id"], ready["id"])
        self.assertEqual(ready["availability_status"], "ready")
        self.assertEqual(len(ready["conversation"]), 4)
        self.assertEqual(len(extract.call_args.kwargs["history"]), 2)
        self.assertEqual(len(storage.list_orders()), 1)
        self.assertEqual(inventory.stock_view()[2]["available"], 28)
        with self.assertRaises(orders.ConflictError):
            orders.process_message("another one", order_id=ready["id"])

    def test_cancellation_releases_stock_but_completed_stays_consumed(self):
        with patch("orders.extract_order", return_value=(parsed(item("Campa", 2)), "test-open-model")):
            order = orders.process_message("2 Campa")
        self.assertEqual(next(p for p in inventory.stock_view() if p["sku"] == "campa-cola")["available"], 8)
        storage.update_status(order["id"], "cancelled")
        self.assertEqual(next(p for p in inventory.stock_view() if p["sku"] == "campa-cola")["available"], 10)
        with self.assertRaises(ValueError): storage.update_status(order["id"], "confirmed")
        with patch("orders.extract_order", return_value=(parsed(item("Campa", 2)), "test-open-model")):
            order = orders.process_message("2 Campa")
        storage.update_status(order["id"], "completed")
        self.assertEqual(next(p for p in inventory.stock_view() if p["sku"] == "campa-cola")["available"], 8)
        with self.assertRaises(ValueError): storage.update_status(order["id"], "cancelled")

    def test_restock_sets_free_stock_without_changing_allocations(self):
        with patch("orders.extract_order", return_value=(parsed(item("Campa", 2)), "test-open-model")):
            orders.process_message("2 Campa")
        result = inventory.set_available("campa-cola", 5)
        product = next(p for p in result if p["sku"] == "campa-cola")
        self.assertEqual((product["available"], product["committed"], product["stock"]), (5, 2, 7))

    def test_concurrent_last_item_cannot_be_overbooked(self):
        inventory.set_available("campa-cola", 1)
        barrier = threading.Barrier(2)
        def reply(result):
            barrier.wait(timeout=5)
            return "Received"
        with patch("orders.extract_order", side_effect=lambda *a, **k: (parsed(item("Campa", 1)), "test-open-model")), patch("orders.compose_reply", side_effect=reply):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: orders.process_message("1 Campa"), range(2)))
        self.assertEqual(sum(o["availability_status"] == "ready" for o in results), 1)
        self.assertEqual(next(p for p in inventory.stock_view() if p["sku"] == "campa-cola")["available"], 0)
        loser = next(o for o in results if o["availability_status"] != "ready")
        self.assertEqual(loser["reply_source"], "template_stock_changed")

    def test_inventory_validation_and_new_product(self):
        for value in (True, -1, float("nan"), float("inf"), "2", 1.5):
            with self.assertRaises(ValueError): inventory.set_available("campa-cola", value)
        result = inventory.add_product({"name":"Parle-G 80g", "unit":"packet", "available":5, "aliases":["parle g"]})
        self.assertEqual(result[-1]["available"], 5)
        self.assertEqual(self.reconcile(item("parle g", 2))["availability_status"], "ready")

    def test_category_migration_preserves_stock_and_custom_items(self):
        legacy = inventory.catalog()
        for product in legacy:
            product.pop("category", None)
            product.pop("variant", None)
        legacy[0]["stock"] = 3
        legacy.append({"sku":"custom", "name":"Custom item", "brand":None, "stock":7,
                       "unit":"piece", "aliases":[], "description":"Synthetic"})
        storage.atomic_write(inventory.INVENTORY_PATH, legacy)
        migrated = inventory.catalog()
        self.assertEqual(migrated[0]["category"], "Dairy & bread")
        self.assertEqual(migrated[0]["stock"], 3)
        self.assertEqual(migrated[-1]["category"], "Uncategorized")
        self.assertEqual(migrated[-1]["stock"], 7)

    def test_manual_variants_and_metadata_validation(self):
        data = {"name":"Milk", "category":"New dairy category", "brand":"Synthetic Dairy",
                "variant":"Low-fat", "unit":"L", "available":4}
        inventory.add_product(data)
        products = inventory.add_product({**data, "variant":"High-fat", "available":6})
        self.assertEqual(products[-1]["brand"], "Synthetic Dairy")
        with self.assertRaises(ValueError): inventory.add_product(data)
        for field in ("category", "brand", "variant"):
            with self.assertRaises(ValueError): inventory.add_product({**data, field:[]})
        sku = products[-1]["sku"]
        updated = inventory.update_product({"sku":sku, "category":"Chilled", "brand":"Synthetic Dairy", "variant":"High-fat"})
        self.assertEqual(updated[-1]["category"], "Chilled")
        self.assertEqual(updated[-1]["available"], 6)

    def test_demo_import_is_repeat_safe_and_orders_deduct_new_variants(self):
        inventory.set_available("milk-full-cream", 3)
        products = inventory.add_examples()
        milk = next(p for p in products if p["sku"] == "mother-dairy-low-fat")
        self.assertEqual(milk["category"], "Dairy & bread")
        matched = self.reconcile(item("milk", 1, "L", milk["sku"], "Mother Dairy"))
        self.assertEqual(matched["allocations"], {milk["sku"]:1})
        with patch("orders.extract_order", return_value=(parsed(item(milk["name"], 2, "L", milk["sku"], milk["brand"])), "test-open-model")):
            order = orders.process_message("2 L Mother Dairy low-fat milk")
        self.assertEqual(order["availability_status"], "ready")
        again = inventory.add_examples()
        self.assertEqual(len(again), len(products))
        self.assertEqual(next(p for p in again if p["sku"] == milk["sku"])["available"], 10)
        self.assertEqual(next(p for p in again if p["sku"] == "milk-full-cream")["available"], 3)
        storage.update_status(order["id"], "cancelled")
        self.assertEqual(next(p for p in inventory.stock_view() if p["sku"] == milk["sku"])["available"], 12)


class VoiceTests(unittest.TestCase):
    def test_invalid_voice_requests(self):
        for audio, language in ((b"", "auto"), (b"x", "bad"), (b"x" * (voice.MAX_AUDIO_BYTES+1), "auto")):
            with self.assertRaises(ValueError): voice.transcribe(audio, language)

    @patch.dict("os.environ", {"OPENROUTER_API_KEY": ""})
    def test_missing_key_is_clear(self):
        with self.assertRaisesRegex(voice.VoiceError, "OPENROUTER_API_KEY"):
            voice.transcribe(b"audio")

    @patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-only", "OPENROUTER_VOICE_MODEL": voice.DEFAULT_MODEL})
    def test_hosted_transcription_contract_and_review(self):
        response = {"text": "१ लीटर दूध और 2 Maggi", "language": "hi"}
        with patch("voice.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as call:
            result = voice.transcribe(b"audio", "hi", "webm")
        request = call.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://openrouter.ai/api/v1/audio/transcriptions")
        self.assertEqual(payload["model"], voice.DEFAULT_MODEL)
        self.assertEqual(payload["input_audio"], {"data":"YXVkaW8=", "format":"webm"})
        self.assertEqual(payload["language"], "hi")
        self.assertIn("Maggi", result["text"])
        self.assertTrue(result["needs_confirmation"])

    @patch.dict("os.environ", {"OPENROUTER_API_KEY":"test-only", "OPENROUTER_VOICE_MODEL":"proprietary/model"})
    def test_non_open_voice_model_rejected(self):
        with self.assertRaisesRegex(voice.VoiceError, "open-weight"):
            voice.transcribe(b"audio")


if __name__ == "__main__":
    unittest.main()
