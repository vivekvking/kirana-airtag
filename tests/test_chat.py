"""Confirmation and invoice contracts with temporary data and mocked models."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import inventory
import orders
import storage
from parser import ExtractionError
from test_inventory import item, parsed


class ChatTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        for p in (patch.object(inventory, 'INVENTORY_PATH', base/'inventory.json'),
                  patch.object(storage, 'DATA_DIR', base/'orders'),
                  patch('orders.compose_reply', side_effect=ExtractionError('Offline'))):
            p.start()
            self.addCleanup(p.stop)

    def send(self, *items, previous=None, source='text'):
        with patch('orders.extract_order', return_value=(parsed(*items), 'mock-open-model')):
            return orders.process_message('Synthetic grocery request', order_id=previous and previous['id'],
                                          source=source, preview_only=True)

    def test_preview_confirmation_invoice_and_duplicate_confirmation(self):
        draft = self.send(item('milk', 500, 'ml'), item('Maggi', 2))
        self.assertFalse(draft['submitted'])
        self.assertEqual(draft['allocations'], {})
        self.assertEqual(inventory.stock_view()[0]['available'], 20)
        self.assertEqual(draft['quote']['total_paise'], 6400)
        self.assertNotIn('reserved:', draft['customer_reply'])
        confirmed = orders.confirm_order(draft['id'], draft['revision'])
        self.assertTrue(confirmed['submitted'])
        self.assertEqual(confirmed['invoice']['total_paise'], 6400)
        self.assertEqual(inventory.stock_view()[0]['available'], 19.5)
        self.assertEqual(orders.confirm_order(draft['id'], draft['revision']), confirmed)
        storage.update_status(draft['id'], 'cancelled')
        self.assertEqual(inventory.stock_view()[0]['available'], 20)

    def test_ready_draft_can_be_edited_and_old_revision_cannot_confirm(self):
        draft = self.send(item('Maggi', 2))
        updated = self.send(item('Maggi', 3), previous=draft)
        self.assertEqual(updated['id'], draft['id'])
        with self.assertRaises(orders.ConflictError): orders.confirm_order(draft['id'], draft['revision'])
        self.assertEqual(orders.confirm_order(updated['id'],updated['revision'])['allocations'], {'maggi-basic':3})

    def test_stock_change_requires_clarification_without_partial_allocation(self):
        draft = self.send(item('Campa', 2), item('milk', 1, 'L'))
        inventory.set_available('campa-cola', 1)
        checked = orders.confirm_order(draft['id'], draft['revision'])
        self.assertFalse(checked['submitted'])
        self.assertIsNone(checked['quote'])
        self.assertEqual(checked['allocations'], {})
        self.assertIn('only 1', checked['customer_reply'])
        self.assertEqual(inventory.stock_view()[0]['available'], 20)

    def test_price_change_requires_another_explicit_confirmation(self):
        draft = self.send(item('Campa', 2))
        inventory.update_product({'sku':'campa-cola', 'price':25})
        checked = orders.confirm_order(draft['id'], draft['revision'])
        self.assertFalse(checked['submitted'])
        self.assertEqual(checked['quote']['total_paise'],5000)
        confirmed = orders.confirm_order(checked['id'],checked['revision'])
        inventory.update_product({'sku':'campa-cola','price':30})
        self.assertEqual(storage.read_order(confirmed['id'])['invoice']['total_paise'],5000)

    def test_missing_price_blocks_invoice_and_fulfilment_bypass(self):
        products=inventory.add_product({'name':'Synthetic oats','unit':'packet','available':5})
        product=products[-1]
        draft=self.send(item(product['name'],1,'packet',product['sku']))
        self.assertIsNone(draft['quote'])
        self.assertIn('set a price',draft['customer_reply'])
        with self.assertRaises(ValueError): storage.update_status(draft['id'],'confirmed')
        checked=orders.confirm_order(draft['id'],draft['revision'])
        self.assertFalse(checked['submitted'])

    def test_concurrent_confirmation_does_not_oversell(self):
        inventory.set_available('campa-cola',1)
        first=self.send(item('Campa',1))
        second=self.send(item('Campa',1))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda d:orders.confirm_order(d['id'],d['revision']),[first,second]))
        self.assertEqual(sum(r['submitted'] for r in results),1)
        self.assertEqual(next(p for p in inventory.stock_view() if p['sku']=='campa-cola')['available'],0)

    def test_voice_source_is_preserved_and_confirm_needs_no_model(self):
        draft=self.send(item('Maggi',1),source='voice')
        self.assertEqual(draft['conversation'][0]['source'],'voice')
        with patch('orders.extract_order',side_effect=AssertionError('No model at confirmation')):
            confirmed=orders.confirm_order(draft['id'],draft['revision'])
        self.assertEqual(confirmed['invoice']['total_paise'],1500)

    def test_price_validation_and_currency_rounding(self):
        for price in (True,-1,'10',float('nan'),12.345):
            with self.assertRaises(ValueError): inventory.update_product({'sku':'sugar','price':price})
        inventory.update_product({'sku':'sugar','price':44.01})
        draft=self.send(item('Sugar',.5,'kg'))
        self.assertEqual(draft['quote']['total_paise'],2201)

    def test_missing_items_lead_short_fallback_without_available_item_recap(self):
        draft=self.send(item('Paneer',200,'g'), item('Potatoes',1,'kg'), item('Maggi',1))
        self.assertTrue(draft['customer_reply'].startswith("We don't have Paneer, Potatoes."))
        self.assertNotIn('Maggi',draft['customer_reply'])
        self.assertLess(len(draft['customer_reply']),150)
        self.assertEqual(draft['allocations'],{})
        resolved=self.send(item('Maggi',1),previous=draft)
        self.assertIsNotNone(resolved['quote'])
        self.assertEqual(resolved['warnings'],[])

    def test_zero_stock_reply_does_not_offer_a_smaller_quantity(self):
        draft=self.send(item('Fresh Coriander',1,'bunch','coriander'))
        self.assertTrue(draft['customer_reply'].startswith("We don't have"))
        self.assertNotIn('less',draft['customer_reply'])

    def test_overlong_generated_reply_uses_short_factual_fallback(self):
        from parser import compose_reply
        checked=inventory.reconcile(parsed(item('Paneer',200,'g')),inventory.stock_view())
        with patch('parser.request_json',return_value=({'reply':'Too long ' * 100},'mock-open-model')):
            with self.assertRaises(ExtractionError): compose_reply(checked)
        self.assertEqual(inventory.safe_reply(checked),"We don't have Paneer. Remove them and continue?")
