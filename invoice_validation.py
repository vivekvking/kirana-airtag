"""Deterministic catalogue/unit validation; no model or fuzzy substitutions."""
from copy import deepcopy
from datetime import datetime, timezone
import re
import unicodedata

import inventory
from parser import validate_result

VERSION = "invoice-catalogue-v1"
UNIT_NAMES = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "l": "L", "lt": "L", "ltr": "L", "ltrs": "L", "liter": "L", "liters": "L", "litre": "L", "litres": "L",
    "ml": "ml", "milliliter": "ml", "milliliters": "ml", "millilitre": "ml", "millilitres": "ml",
    "piece": "piece", "pieces": "piece", "pc": "piece", "pcs": "piece", "nos": "piece", "no": "piece",
    "packet": "packet", "packets": "packet", "pkt": "packet", "pkts": "packet", "pack": "packet", "packs": "packet",
    "bottle": "bottle", "bottles": "bottle", "bunch": "bunch", "bunches": "bunch",
    "dozen": "dozen", "dozens": "dozen", "dz": "dozen",
}
COUNT_UNITS = {"piece", "packet", "bottle", "bunch"}


def text_key(value):
    value = unicodedata.normalize("NFKC", value or "").casefold()
    return " ".join(re.sub(r"[^\w]+", " ", value).split())


def unit_name(value):
    return UNIT_NAMES.get(text_key(value), value.strip() if isinstance(value, str) else None)


def find_product(item, products):
    """Exact names/aliases and established store defaults only; reject ambiguity."""
    name = text_key(item["name"])
    brand = text_key(item.get("brand"))
    matches = []
    for product in products:
        product_brand = text_key(product.get("brand"))
        if brand and brand != product_brand:
            continue
        keys = {text_key(product["name"]), *(text_key(alias) for alias in product.get("aliases", []))}
        if product_brand:
            keys |= {f"{product_brand} {key}" for key in list(keys)}
        if name in keys:
            matches.append(product)
    # Respect existing milk/toned milk/Maggi/Campa defaults and source variants.
    direct = inventory.match_product({**item, "sku": None}, products)
    if direct:
        return direct
    return matches[0] if len(matches) == 1 else None


def pack_sizes(value):
    sizes = set()
    for number, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l)\b", value.casefold()):
        amount = float(number) * (1000 if unit in ("kg", "l") else 1)
        sizes.add((amount, "mass" if unit in ("kg", "g") else "volume"))
    return sizes


def validate_extraction(extraction, products):
    parsed = validate_result(deepcopy(extraction))
    issues, corrections = [], []
    missing_units = set()

    def issue(line, code, message):
        issues.append({"line": line, "code": code, "message": message})
        parsed["warnings"].append(message)

    for index, item in enumerate(parsed["items"]):
        line = index + 1
        item["sku"] = None  # No extracted/provider SKU is trusted.
        original_unit = item["unit"]
        item["unit"] = unit_name(original_unit)
        product = find_product(item, products)
        if product and product["unit"] in COUNT_UNITS:
            requested_sizes = pack_sizes(item["name"] + " " + item["notes"])
            catalogue_sizes = pack_sizes(" ".join(str(product.get(key) or "") for key in ("name", "variant", "description")))
            if requested_sizes and (not catalogue_sizes or not requested_sizes.issubset(catalogue_sizes)):
                product = None
        if product is None:
            issue(line, "not_in_catalogue", f"Line {line}: {item['name']} is not part of the inventory catalogue with this name, brand or pack size. Add the exact product to inventory or clarify the item.")
            if item["unit"] not in set(UNIT_NAMES.values()):
                issue(line, "unknown_unit", f"Line {line}: the unit for {item['name']} is missing or unsupported. Confirm its unit.")
            continue
        item["sku"] = product["sku"]
        item["name"] = product["name"]
        item["brand"] = product.get("brand")
        if item["quantity"] is None:
            issue(line, "missing_quantity", f"Line {line}: confirm the quantity for {item['name']}.")
        if item["unit"] is None and product["unit"] in COUNT_UNITS and item["quantity"] is not None:
            item["unit"] = product["unit"]
        if item["unit"] is None:
            missing_units.add(index)
            issue(line, "missing_unit", f"Line {line}: confirm the unit for {item['name']}; inventory uses {product['unit']}. A weight or volume unit cannot be assumed.")
        elif item["quantity"] is not None:
            converted = inventory.stock_quantity(item["quantity"], item["unit"], product["unit"])
            if converted is None:
                issue(line, "incompatible_unit", f"Line {line}: {item['name']} uses {item['unit']}, but inventory uses {product['unit']}. Confirm a compatible quantity and unit.")
            elif product["unit"] in COUNT_UNITS and converted % 1:
                issue(line, "fractional_count", f"Line {line}: {item['name']} requires a whole number of {product['unit']}.")
            else:
                old_quantity, old_unit = item["quantity"], item["unit"]
                item["quantity"], item["unit"] = converted, product["unit"]
                if original_unit != item["unit"] or old_quantity != converted:
                    corrections.append({"line": line, "message": f"Line {line}: normalized {old_quantity:g} {original_unit or '(unit omitted)'} to {converted:g} {item['unit']}."})
        if original_unit != item["unit"] and not any(entry["line"] == line for entry in corrections) and item["unit"]:
            corrections.append({"line": line, "message": f"Line {line}: normalized unit {original_unit or '(omitted)'} to {item['unit']}."})
    if not parsed["items"]:
        issue(None, "empty_invoice", "No invoice items were extracted. Upload a readable invoice before adding an order.")
    by_sku = {product["sku"]: product for product in products}
    result = inventory.reconcile(parsed, products, matcher=lambda item, _: by_sku.get(item.get("sku")))
    for index in missing_units:
        # Existing text orders may infer SKU units. Invoice weights/volumes require
        # an explicit unit, so retain the omission and its review warning here.
        result["items"][index]["unit"] = None
        result["items"][index]["availability"] = "needs_clarification"
        result["items"][index].pop("stock_quantity", None)
        result["items"][index].pop("stock_unit", None)
    return {"version": VERSION, "checked_at": datetime.now(timezone.utc).isoformat(),
            "status": "ready" if result["availability_status"] == "ready" else "needs_review",
            "issues": issues, "corrections": corrections, "result": result}
