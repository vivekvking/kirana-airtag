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


def process_message(message, name="", order_id=None, source="text", preview_only=False):
    previous = storage.read_order(order_id) if order_id else None
    preview_only = previous.get("submitted") is False if previous else preview_only
    if previous and ((previous.get("availability_status") != "needs_clarification" and not preview_only) or previous["status"] == "cancelled"):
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
        if preview_only:
            current["quote"] = None
            if current["availability_status"] == "ready":
                try:
                    current["quote"] = inventory.quote_order(current, inventory.catalog())
                    reply = "Ready. Review the total and tap Confirm order."
                except ValueError as exc:
                    current["warnings"] = [str(exc)]
                    reply = str(exc)
                reply_source = "template_preview"
            current["allocations"] = {}
        now = datetime.now(timezone.utc).isoformat()
        order = {"id": order_id or f"KR-{uuid4().hex}", "created_at": previous["created_at"] if previous else now,
                 **({key: previous[key] for key in ("invoice_extraction_id", "invoice_image_sha256") if key in previous} if previous else {}),
                 "updated_at": now, "customer_name": previous["customer_name"] if previous else name.strip() or "Walk-in customer",
                 "source": "invoice_image" if previous and previous.get("source") == "invoice_image" else "web_voice" if source == "voice" else "web_demo",
                 "original_message": previous["original_message"] if previous else message,
                 "status": "draft" if preview_only else "received", **({"submitted":False} if preview_only else {}), "model": model, "revision": (previous.get("revision", 0) if previous else 0) + 1,
                 **current, "customer_reply": reply, "reply_source": reply_source,
                 "conversation": history + [{"role": "user", "content": message, "source": source},
                                             {"role": "assistant", "content": reply}]}
        return storage.save_order(order)


def confirm_order(order_id, revision):
    """Confirm a reviewed draft once, with current stock and price checks."""
    with storage.LOCK:
        order = storage.read_order(order_id)
        if order.get("submitted") is True and order.get("invoice"):
            return order
        if order.get("submitted") is not False or order["status"] == "cancelled":
            raise ConflictError("This conversation cannot be confirmed.")
        if type(revision) is not int or revision != order["revision"]:
            raise ConflictError("Your list changed. Review the latest preview before confirming.")
        parsed = {**order, "warnings":[]}
        products = inventory.stock_view(exclude_order_id=order_id)
        checked = inventory.reconcile(parsed, products)
        quote = None
        if checked["availability_status"] == "ready":
            try:
                quote = inventory.quote_order(checked, products)
            except ValueError as exc:
                checked["warnings"] = [str(exc)]
        ready = checked["availability_status"] == "ready" and quote is not None
        if not ready or quote != order.get("quote"):
            reply = ("Prices changed. Please review the updated total and confirm again." if ready else
                     inventory.safe_reply(checked) if checked["availability_status"] != "ready" else checked["warnings"][0])
            order.update(items=checked["items"], warnings=checked["warnings"],
                         availability_status=checked["availability_status"], quote=quote,
                         revision=order["revision"]+1, customer_reply=reply)
            order["conversation"].append({"role":"assistant", "content":reply})
        else:
            now = datetime.now(timezone.utc).isoformat()
            invoice = {**quote, "number":"INV-" + order_id[3:].upper(), "issued_at":now}
            reply = "Order created. Thank you! Here is your invoice."
            order.update(status="received", submitted=True, allocations=checked["allocations"],
                         invoice=invoice, confirmed_at=now, customer_reply=reply, revision=order["revision"]+1)
            order["conversation"].extend([{"role":"user", "content":"Confirm order", "source":"text"},
                                          {"role":"assistant", "content":reply}])
        order["updated_at"] = datetime.now(timezone.utc).isoformat()
        return storage.save_order(order)
