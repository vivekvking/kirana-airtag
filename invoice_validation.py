"""Catalogue/unit validation with ranked suggestions and explicit selections."""
from copy import deepcopy
from datetime import datetime, timezone
from difflib import SequenceMatcher
import re
import unicodedata

import inventory
from parser import validate_result

VERSION = "invoice-catalogue-v2"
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


def closest_products(item, products, limit=3):
    """Rank real catalogue entries; a suggestion never becomes an allocation."""
    requested = text_key(item["name"])
    tokens = set(requested.split())
    def score(product):
        names = [product["name"], *product.get("aliases", [])]
        keys = [text_key(name) for name in names]
        similarity = max((SequenceMatcher(None, requested, key).ratio() for key in keys), default=0)
        overlap = max((len(tokens & set(key.split())) / max(1, len(tokens | set(key.split()))) for key in keys), default=0)
        brand_bonus = .08 if item.get("brand") and text_key(item["brand"]) == text_key(product.get("brand")) else 0
        unit_bonus = .03 if inventory.stock_quantity(1, unit_name(item.get("unit")), product["unit"]) is not None else 0
        return .7 * similarity + .3 * overlap + brand_bonus + unit_bonus
    ranked = sorted(products, key=lambda product: (-score(product), product["name"].casefold(), product["sku"]))
    return [{key: product.get(key) for key in ("sku", "name", "brand", "variant", "unit", "available", "price")}
            for product in ranked[:limit]]


def validate_extraction(extraction, products, selections=None):
    parsed = validate_result(deepcopy(extraction))
    selections = selections or {}
    by_sku = {product["sku"]: product for product in products}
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
        selected_sku = selections.get(str(line))
        product = by_sku.get(selected_sku) if selected_sku else find_product(item, products)
        if product and not selected_sku and product["unit"] in COUNT_UNITS:
            requested_sizes = pack_sizes(item["name"] + " " + item["notes"])
            catalogue_sizes = pack_sizes(" ".join(str(product.get(key) or "") for key in ("name", "variant", "description")))
            if requested_sizes and (not catalogue_sizes or not requested_sizes.issubset(catalogue_sizes)):
                product = None
        if product is None:
            item["suggestions"] = closest_products(item, products)
            issue(line, "not_in_catalogue", f"Line {line}: {item['name']} is not part of the inventory catalogue with this name, brand or pack size. Add the exact product to inventory or clarify the item.")
            if item["unit"] not in set(UNIT_NAMES.values()):
                issue(line, "unknown_unit", f"Line {line}: the unit for {item['name']} is missing or unsupported. Confirm its unit.")
            continue
        item["sku"] = product["sku"]
        if selected_sku:
            item["selected_by_customer"] = True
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
    result = inventory.reconcile(parsed, products, matcher=lambda item, _: by_sku.get(item.get("sku")))
    for index in missing_units:
        # Existing text orders may infer SKU units. Invoice weights/volumes require
        # an explicit unit, so retain the omission and its review warning here.
        result["items"][index]["unit"] = None
        result["items"][index]["availability"] = "needs_clarification"
        result["items"][index].pop("stock_quantity", None)
        result["items"][index].pop("stock_unit", None)
    # Price every known, quantified line, even while other lines need review.
    # Partial totals are explicitly labelled and excluded lines are retained.
    priced, excluded = {}, []
    for index, item in enumerate(result["items"]):
        product = by_sku.get(item.get("sku"))
        quantity = item.get("stock_quantity")
        if product is None or quantity is None or quantity <= 0 or item["availability"] == "needs_clarification":
            excluded.append(index + 1)
            continue
        if product.get("price") is None:
            message = f"Line {index+1}: set an inventory price for {product['name']} to calculate the complete total."
            issues.append({"line": index+1, "code": "missing_price", "message": message})
            result["warnings"].append(message)
            excluded.append(index + 1)
            continue
        priced[product["sku"]] = round(priced.get(product["sku"], 0) + quantity, 6)
    result["quote"] = inventory.quote_order({"allocations": priced}, products) if priced else None
    result["quote_complete"] = bool(result["items"]) and not excluded
    result["quote_excluded_lines"] = excluded
    if any(issue["code"] == "missing_price" for issue in issues):
        result.update(needs_review=True, availability_status="needs_clarification", allocations={})
    return {"version": VERSION, "checked_at": datetime.now(timezone.utc).isoformat(),
            "status": "ready" if result["availability_status"] == "ready" else "needs_review",
            "issues": issues, "corrections": corrections, "result": result}
