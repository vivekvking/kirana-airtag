"""Catalogue matching and stock accounting; only JSON files hold durable state."""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import json
import math
from pathlib import Path

import storage

INVENTORY_PATH = Path(__file__).resolve().parent / "data" / "inventory.json"
SEED_PATH = Path(__file__).resolve().parent / "data" / "catalog.seed.json"


def catalog():
    with storage.LOCK:
        if not INVENTORY_PATH.exists():
            storage.atomic_write(INVENTORY_PATH, json.loads(SEED_PATH.read_text(encoding="utf-8")))
        items = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
        defaults = {item["sku"]: item for item in json.loads(SEED_PATH.read_text(encoding="utf-8"))}
        defaults.update({item["sku"]: item for item in json.loads(SEED_PATH.with_name("catalog.examples.json").read_text(encoding="utf-8"))})
        changed = False
        for item in items:
            for field, fallback in (("category", "Uncategorized"), ("variant", ""), ("price", None), ("price_source", "owner")):
                if field not in item:
                    item[field] = defaults.get(item["sku"], {}).get(field, fallback)
                    changed = True
        if changed:
            storage.atomic_write(INVENTORY_PATH, items)
        return items


def stock_view(exclude_order_id=None):
    """Completed allocations are consumed; active allocations are reserved."""
    with storage.LOCK:
        items = catalog()
        used = {}
        for order in storage.list_orders():
            if order["id"] == exclude_order_id or order.get("status") == "cancelled":
                continue
            for sku, quantity in order.get("allocations", {}).items():
                used[sku] = used.get(sku, 0) + quantity
        for item in items:
            item["committed"] = round(used.get(item["sku"], 0), 6)
            item["available"] = round(max(0, item["stock"] - item["committed"]), 6)
        return items


def nonnegative_number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or value > 1_000_000:
        raise ValueError("Stock must be a number between 0 and 1,000,000.")
    return value


def set_available(sku, quantity):
    quantity = nonnegative_number(quantity)
    with storage.LOCK:
        items = catalog()
        view = {item["sku"]: item for item in stock_view()}
        target = next((item for item in items if item["sku"] == sku), None)
        if target is None:
            raise ValueError("Unknown inventory item.")
        if target["unit"] in ("piece", "packet", "bottle", "bunch") and quantity % 1:
            raise ValueError("Counted products need whole-number stock.")
        target["stock"] = quantity + view[sku]["committed"]
        storage.atomic_write(INVENTORY_PATH, items)
        return stock_view()


def product_metadata(data):
    result = {}
    for field, fallback, limit in (("category", "Uncategorized", 80), ("brand", "", 100), ("variant", "", 100)):
        value = data.get(field, fallback)
        if not isinstance(value, str) or len(value.strip()) > limit:
            raise ValueError(f"{field.capitalize()} must be text under {limit} characters.")
        result[field] = value.strip() or (fallback if field == "category" else None)
    if "price" in data:
        price = data["price"]
        if price is not None:
            nonnegative_number(price)
            if Decimal(str(price)).as_tuple().exponent < -2:
                raise ValueError("Price can have at most two decimal places.")
        result.update(price=price, price_source="owner")
    return result


def quote_order(order, products):
    by_sku = {product["sku"]: product for product in products}
    lines = []
    for sku, quantity in order["allocations"].items():
        product = by_sku[sku]
        if product.get("price") is None:
            raise ValueError(f"The store needs to set a price for {product['name']} before you can confirm.")
        rate = int(Decimal(str(product["price"])) * 100)
        amount = int((Decimal(str(quantity)) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        lines.append({"sku":sku, "name":product["name"], "brand":product.get("brand"),
                      "variant":product.get("variant"), "quantity":quantity, "unit":product["unit"],
                      "rate_paise":rate, "amount_paise":amount, "demo_price":product.get("price_source") == "demo"})
    return {"currency":"INR", "lines":lines, "total_paise":sum(line["amount_paise"] for line in lines),
            "note":"Demo invoice · no additional tax or delivery charge applied."}


def update_product(data):
    metadata = {key:value for key,value in product_metadata(data).items()
                if key in data or (key == "price_source" and "price" in data)}
    with storage.LOCK:
        items = catalog()
        target = next((item for item in items if item["sku"] == data.get("sku")), None)
        if target is None:
            raise ValueError("Unknown inventory item.")
        target.update(metadata)
        storage.atomic_write(INVENTORY_PATH, items)
        return stock_view()


def add_examples():
    """Explicit, repeat-safe demo import; never replenish existing products."""
    examples = json.loads(SEED_PATH.with_name("catalog.examples.json").read_text(encoding="utf-8"))
    with storage.LOCK:
        items = catalog()
        skus = {item["sku"] for item in items}
        names = {item["name"].casefold() for item in items}
        items.extend(item for item in examples if item["sku"] not in skus and item["name"].casefold() not in names)
        storage.atomic_write(INVENTORY_PATH, items)
        return stock_view()


def add_product(data):
    metadata = product_metadata(data)
    name, unit = data.get("name"), data.get("unit")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError("Enter a product name under 100 characters.")
    if unit not in ("kg", "g", "L", "ml", "piece", "packet", "bottle", "bunch"):
        raise ValueError("Choose a valid stock unit.")
    aliases = data.get("aliases", [])
    if not isinstance(aliases, list) or len(aliases) > 20 or not all(isinstance(x, str) and 1 <= len(x.strip()) <= 100 for x in aliases):
        raise ValueError("Provide up to 20 aliases, each under 100 characters.")
    quantity = nonnegative_number(data.get("available", 0))
    if unit in ("piece", "packet", "bottle", "bunch") and quantity % 1:
        raise ValueError("Counted products need whole-number stock.")
    from uuid import uuid4
    with storage.LOCK:
        items = catalog()
        if any(item["name"].casefold() == name.strip().casefold() and (item.get("brand") or "").casefold() == (metadata["brand"] or "").casefold() and (item.get("variant") or "").casefold() == (metadata["variant"] or "").casefold() for item in items):
            raise ValueError("This product name is already in inventory.")
        items.append({"sku": "item-" + uuid4().hex[:12], "name": name.strip(), **metadata,
                      "unit": unit, "stock": quantity, "aliases": [x.strip() for x in aliases],
                      "description": "Owner-added product. Match explicit names, brand, type and aliases only."})
        storage.atomic_write(INVENTORY_PATH, items)
        return stock_view()


UNIT_ALIASES = {"litre":"L", "liter":"L", "litres":"L", "liters":"L", "l":"L",
                "kilogram":"kg", "kilograms":"kg", "kilo":"kg", "grams":"g",
                "packets":"packet", "pack":"packet", "packs":"packet", "pieces":"piece",
                "bottles":"bottle", "bunches":"bunch", "pcs":"piece"}


def canonical_unit(unit):
    return UNIT_ALIASES.get(str(unit).lower(), unit)


def stock_quantity(quantity, unit, stock_unit):
    if quantity is None:
        return None
    unit = canonical_unit(unit)
    if unit == stock_unit:
        return quantity
    conversions = {("ml", "L"): .001, ("L", "ml"): 1000,
                   ("g", "kg"): .001, ("kg", "g"): 1000, ("dozen", "piece"): 12}
    factor = conversions.get((unit, stock_unit))
    return round(quantity * factor, 6) if factor else None


def match_product(item, products):
    """Exact store defaults override model suggestions; no fuzzy brand replacement."""
    name = item["name"].strip().casefold()
    defaults = {"milk":"milk-full-cream", "doodh":"milk-full-cream", "दूध":"milk-full-cream",
                "full cream milk":"milk-full-cream", "toned milk":"milk-toned",
                "toned doodh":"milk-toned", "टोंड दूध":"milk-toned",
                "maggi":"maggi-basic", "basic maggi":"maggi-basic", "मैगी":"maggi-basic",
                "campa":"campa-cola", "campa cola":"campa-cola", "कैंपा":"campa-cola"}
    by_sku = {p["sku"]: p for p in products}
    # Explicit variants in source must override a generic extraction label.
    source = item["original_text"].casefold()
    if name in ("milk", "doodh", "दूध", "full cream milk") and any(x in source for x in ("toned", "टोंड")):
        product = by_sku.get("milk-toned")
        if not item.get("brand") or (product and (product.get("brand") or "").casefold() == item["brand"].casefold()):
            return product
        candidate = by_sku.get(item.get("sku"))
        return candidate if candidate and (candidate.get("brand") or "").casefold() == item["brand"].casefold() else None
    if name in defaults:
        product = by_sku.get(defaults[name])
        # An explicitly requested brand cannot silently be replaced.
        if item.get("brand") and (not product or not product.get("brand") or product["brand"].casefold() != item["brand"].casefold()):
            candidate = by_sku.get(item.get("sku"))
            return candidate if candidate and (candidate.get("brand") or "").casefold() == item["brand"].casefold() else None
        return product
    sku = item.get("sku")
    if sku in by_sku:
        product = by_sku[sku]
        if item.get("brand") and (not product.get("brand") or item["brand"].casefold() != product["brand"].casefold()):
            return None
        return product
    matches = [p for p in products if name in [p["name"].casefold(), *(a.casefold() for a in p["aliases"])]]
    if len(matches) == 1:
        product = matches[0]
        if item.get("brand") and (not product.get("brand") or item["brand"].casefold() != product["brand"].casefold()):
            return None
        return product
    return None


def reconcile(parsed, products, *, matcher=match_product):
    """Authoritative stock and quantity checks. A partial draft reserves nothing."""
    result = deepcopy(parsed)
    issues = list(result["warnings"])
    allocations = {}
    for item in result["items"]:
        product = matcher(item, products)
        item["requested_name"] = item["name"]
        if not product:
            item.update(sku=None, availability="unmatched")
            issues.append(f"Which product do you mean by {item['name']}? It has no exact inventory match; please choose an available product or remove it.")
            continue
        item.update(sku=product["sku"], name=product["name"], brand=product["brand"], available_quantity=product["available"], stock_unit=product["unit"])
        # A count with no spoken unit uses the exact SKU's stock unit (1 Campa = 1 bottle).
        if item["unit"] is None and item["quantity"] is not None:
            item["unit"] = product["unit"]
        quantity = stock_quantity(item["quantity"], item["unit"], product["unit"])
        if quantity is None or (product["unit"] in ("packet", "piece", "bottle", "bunch") and quantity % 1):
            item["availability"] = "needs_clarification"
            issues.append(f"How many {product['unit']} of {product['name']} would you like? Please clarify the quantity or pack size.")
            continue
        if quantity <= 0:
            item["availability"] = "needs_clarification"
            issues.append(f"Please give a positive quantity for {product['name']}.")
            continue
        allocations[product["sku"]] = round(allocations.get(product["sku"], 0) + quantity, 6)
        item["stock_quantity"] = quantity
        item["stock_unit"] = product["unit"]
        item["availability"] = "available"
    for item in result["items"]:
        if item.get("availability") != "available":
            continue
        product = next(p for p in products if p["sku"] == item["sku"])
        requested = allocations[item["sku"]]
        if requested > product["available"]:
            item["availability"] = "unavailable"
            question = "Would you like another product, or to remove it?" if product["available"] == 0 else "Would you like a smaller quantity, another product, or to remove it?"
            issues.append(f"{product['name']}: requested {requested:g} {product['unit']}, only {product['available']:g} {product['unit']} available. {question}")
    issues = list(dict.fromkeys(issues))
    ready = bool(result["items"]) and not issues
    result.update(warnings=issues, needs_review=not ready, availability_status="ready" if ready else "needs_clarification",
                  allocations=allocations if ready else {})
    return result


def safe_reply(result):
    """Short factual fallback: lead with missing stock, never a draft preamble."""
    if result["availability_status"] == "ready":
        return "Order received. Stock reserved."
    missing, limited, unclear = [], [], []
    for item in result["items"]:
        name = item.get("requested_name") or item["name"]
        brand = item.get("brand")
        if brand and brand.casefold() not in name.casefold():
            name = f"{brand} {name}"
        name = name[:70]
        state = item.get("availability")
        if state == "unmatched" or (state == "unavailable" and item.get("available_quantity") == 0):
            missing.append(name)
        elif state == "unavailable":
            quantity = item.get("available_quantity")
            limited.append(f"{name}: only {quantity:g} {item['stock_unit']} available" if quantity is not None else f"Not enough {name}")
        elif state == "needs_clarification":
            unclear.append(name)
    if missing:
        names = ", ".join(dict.fromkeys(missing[:3]))
        extra = " and other requested items" if len(missing) > 3 else ""
        question = "Please adjust your list; other items also need clarification." if limited or unclear else "Remove them and continue?"
        return f"We don't have {names}{extra}. {question}"
    if limited:
        return limited[0] + (". Please adjust your list; other items also need clarification." if len(limited) > 1 or unclear else ". Would you like less, or remove it?")
    if unclear:
        return f"Please clarify the quantity or pack size for {unclear[0]}."
    if not result["items"]:
        return "Your list is empty. What would you like to order?"
    return "Please clarify the remaining item details so we can continue."
