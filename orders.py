"""Inventory-grounded orders and multi-turn clarification conversations."""
from datetime import datetime, timezone
from uuid import uuid4

import inventory
from parser import ExtractionError, extract_order, compose_reply
import storage


class ConflictError(ValueError):
    pass


class NoOrderError(ValueError):
    pass


def process_message(message, name="", order_id=None, source="text"):
    previous = storage.read_order(order_id) if order_id else None
    if previous and (previous.get("availability_status") != "needs_clarification" or previous["status"] == "cancelled"):
        raise ConflictError("This order is already submitted or cancelled. Start a new order.")
    history = previous.get("conversation", []) if previous else []
    if len(history) >= 30:
        raise ValueError("This conversation is too long. Please start a new order with a complete list.")
    products = inventory.stock_view(exclude_order_id=order_id)
    parsed, model = extract_order(message, catalog=products, history=history)
    if not parsed["items"] and not previous:
        raise NoOrderError("No new grocery order found. " + " ".join(parsed["warnings"]))
    checked = inventory.reconcile(parsed, products)
    # Empty draft after removing all items: do not create a ready empty order.
    if not checked["items"]:
        checked["warnings"] = ["Your list is empty. What would you like to order?"]
    try:
        reply = compose_reply(checked)
        reply_source = "model"
    except ExtractionError:
        reply = inventory.safe_reply(checked)
        reply_source = "template_fallback"
    with storage.LOCK:
        # The model runs outside the lock. Re-check stock and draft revision before saving.
        if previous and storage.read_order(order_id).get("revision", 0) != previous.get("revision", 0):
            raise ConflictError("This draft changed while you replied. Reload it and try again.")
        if previous and storage.read_order(order_id)["status"] == "cancelled":
            raise ConflictError("This draft was cancelled. Start a new order.")
        current = inventory.reconcile(parsed, inventory.stock_view(exclude_order_id=order_id))
        if not current["items"]:
            current["warnings"] = checked["warnings"]
        if current != checked:
            reply = inventory.safe_reply(current)
            reply_source = "template_stock_changed"
        now = datetime.now(timezone.utc).isoformat()
        order = {"id": order_id or f"KR-{uuid4().hex}", "created_at": previous["created_at"] if previous else now,
                 "updated_at": now, "customer_name": previous["customer_name"] if previous else name.strip() or "Walk-in customer",
                 "source": "web_voice" if source == "voice" else "web_demo",
                 "original_message": previous["original_message"] if previous else message,
                 "status": "received", "model": model, "revision": (previous.get("revision", 0) if previous else 0) + 1,
                 **current, "customer_reply": reply, "reply_source": reply_source,
                 "conversation": history + [{"role": "user", "content": message, "source": source},
                                             {"role": "assistant", "content": reply}]}
        return storage.save_order(order)
