"""One JSON file per order, atomically replaced; no database."""
import json
import os
from pathlib import Path
import re
import tempfile
import threading

DATA_DIR = Path(__file__).resolve().parent / "data" / "orders"
LOCK = threading.RLock()
STATUSES = ("received", "confirmed", "packed", "completed", "cancelled")


def order_path(order_id):
    if not re.fullmatch(r"KR-[a-f0-9]{32}", order_id):
        raise ValueError("Invalid order ID.")
    return DATA_DIR / f"{order_id}.json"


def save_order(order):
    return atomic_write(order_path(order["id"]), order)


def atomic_write(path, data):
    with LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
                temp = file.name
                json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, path)
        finally:
            if temp and os.path.exists(temp):
                os.unlink(temp)
    return data


def read_order(order_id):
    with LOCK:
        return json.loads(order_path(order_id).read_text(encoding="utf-8"))


def list_orders():
    with LOCK:
        orders = []
        for path in DATA_DIR.glob("KR-*.json"):
            # A corrupt record must surface; never silently hide customer orders.
            orders.append(json.loads(path.read_text(encoding="utf-8")))
        return sorted(orders, key=lambda order: order["created_at"], reverse=True)


def update_status(order_id, status):
    if status not in STATUSES:
        raise ValueError("Invalid order status.")
    with LOCK:
        order = read_order(order_id)
        if order.get("submitted") is False and status != "cancelled":
            raise ValueError("The customer must confirm this draft before fulfilment.")
        if order.get("availability_status") and order["availability_status"] != "ready" and status != "cancelled":
            raise ValueError("Resolve this draft with the customer before changing fulfilment status.")
        if order["status"] == "cancelled" and status != "cancelled":
            raise ValueError("A cancelled order cannot be reopened. Create a new order.")
        if order["status"] == "completed" and status != "completed":
            raise ValueError("A completed order cannot be reopened or cancelled.")
        order["status"] = status
        return save_order(order)
