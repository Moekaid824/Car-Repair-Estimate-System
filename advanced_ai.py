"""Phase 4: validate untrusted AI output and prepare temporary damage photos."""
import io
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from PIL import Image, ImageOps, UnidentifiedImageError

PRICE_SOURCES = ("Manual / unverified", "Gemini estimate", "Database reference", "Supplier quote", "Legacy / unverified", "Prior supplier quote")
MAX_PHOTO_BYTES = 4 * 1024 * 1024
MAX_PHOTOS = 3
MAX_PIXELS = 20_000_000


def text(value, limit=500):
    return value.strip()[:limit] if isinstance(value, str) else ""


def number(value, maximum, default=None, whole=False):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n < 0 or n > Decimal(str(maximum)):
            return default
        if whole:
            return int(n) if n >= 1 and n == n.to_integral_value() else default
        return float(n.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (ValueError, TypeError, InvalidOperation):
        return default


def decode_json(raw):
    if not isinstance(raw, str) or len(raw) > 100_000:
        raise ValueError("Invalid AI output")
    raw = raw.strip()
    if raw.startswith("```") and raw.endswith("```"):
        raw = raw.split("\n", 1)[1].rsplit("\n", 1)[0]
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def clean_plan(data, rates, part_types, source="Gemini estimate"):
    if not isinstance(data, dict) or not isinstance(data.get("parts"), list) or not isinstance(data.get("operations"), list):
        raise ValueError("Missing estimate arrays")
    parts, operations = [], []
    for item in data["parts"][:30]:
        if not isinstance(item, dict):
            continue
        name = text(item.get("part_name"), 160)
        qty = number(item.get("quantity"), 10000, whole=True)
        cost = number(item.get("part_cost"), 100000000)
        if not name or qty is None or cost is None:
            continue
        kind = item.get("part_type")
        parts.append(dict(part_name=name, part_type=kind if kind in part_types else "Unspecified", quantity=qty, part_cost=cost, price_source=source))
    for item in data["operations"][:40]:
        if not isinstance(item, dict):
            continue
        name = text(item.get("description"), 200)
        category = item.get("category")
        hours = number(item.get("hours"), 10000)
        if not name or not isinstance(category, str) or category not in rates or hours is None:
            continue
        operations.append(dict(description=name, category=category, hours=hours, rate=rates[category]))
    if not parts and not operations:
        raise ValueError("No usable estimate items")
    checks = data.get("checks", [])
    checks = [text(c, 350) for c in checks[:12] if text(c, 350)] if isinstance(checks, list) else []
    return dict(parts=parts, operations=operations, extra_costs=number(data.get("extra_costs"), 100000000, 0), extra_cost_notes=text(data.get("extra_cost_notes"), 500), checks=checks)


def missing_amounts(plan):
    """Identify unresolved amounts without changing the accepted repair scope."""
    return {
        "parts": [{"index": i, "part_name": row["part_name"], "part_type": row["part_type"]}
                  for i, row in enumerate(plan["parts"]) if row["part_cost"] == 0],
        "operations": [{"index": i, "description": row["description"], "category": row["category"]}
                       for i, row in enumerate(plan["operations"]) if row["hours"] == 0],
    }


def fill_missing_amounts(plan, estimates):
    """Accept only positive estimates for unresolved fields; never change scope or rates."""
    if not isinstance(estimates, dict):
        return plan
    for group, field, maximum in (("parts", "part_cost", 100000000), ("operations", "hours", 10000)):
        rows = estimates.get(group)
        if not isinstance(rows, list):
            continue
        for entry in rows[:len(plan[group])]:
            if not isinstance(entry, dict):
                continue
            index = entry.get("index")
            if type(index) is not int or not 0 <= index < len(plan[group]):
                continue
            value = number(entry.get(field), maximum)
            if value is not None and value > 0 and plan[group][index][field] == 0:
                plan[group][index][field] = value
    return plan


def clean_photo(storage):
    raw = storage.stream.read(MAX_PHOTO_BYTES + 1)
    if not raw or len(raw) > MAX_PHOTO_BYTES:
        raise ValueError("Each photo must be 4 MB or smaller.")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ("JPEG", "PNG", "WEBP") or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Upload a still JPEG, PNG or WebP photo.")
            if image.width * image.height > MAX_PIXELS:
                raise ValueError("Photo exceeds 20 megapixels. Resize it first.")
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((1600, 1600))
            # A fresh image strips EXIF, GPS and other metadata.
            clean = Image.new("RGB", image.size)
            clean.paste(image)
            buffer = io.BytesIO()
            clean.save(buffer, format="JPEG", quality=85)
            return buffer.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid or unreadable photo.") from exc


def clean_observations(data):
    result = {}
    for key in ("visible_damage", "possible_checks", "limitations"):
        values = data.get(key, [])
        result[key] = [text(v, 350) for v in values[:12] if text(v, 350)] if isinstance(values, list) else []
    result["description"] = text(data.get("description"), 2000)
    if not result["description"] and not result["visible_damage"]:
        raise ValueError("No usable photo analysis")
    return result
