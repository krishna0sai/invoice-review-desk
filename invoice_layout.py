"""Layout-independent vocabulary and conservative parsing of invoice text."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

CURRENCY = r"USD|EUR|GBP|AUD|CAD|NZD|INR|JPY|CHF|SGD|ZAR|AED"
NUMBER = r"(?:\d{1,3}(?:,\d{3}){1,3}|\d{1,12})\.\d{2}"
MONEY = rf"-?(?:(?:{CURRENCY})\s*|[$€£₹]\s*)?{NUMBER}(?:\s*(?:{CURRENCY}))?"
QUANTITY = r"\d{1,9}(?:\.\d{1,4})?"
ITEM = re.compile(rf"^(.+?)\s+({QUANTITY})\s+({MONEY})\s+({MONEY})$", re.I)
LABELS = {
    "vendor": r"(?:(?:vendor|supplier|seller|merchant)(?:\s+name)?|bill\s+from|sold\s+by|issued\s+by)",
    "number": r"(?:invoice\s*(?:number|no\.?|#|id|ref(?:erence)?)|document\s*(?:number|no\.?))",
    "issued": r"(?:invoice\s+date|issue\s+date|date\s+issued|issued\s+on|billing\s+date)",
    "due": r"(?:due\s+date|payment\s+due(?:\s+date)?|pay\s+by|due\s+on)",
    "currency": r"(?:currency(?:\s+code)?|invoice\s+currency|billing\s+currency)",
    "subtotal": r"(?:sub\s*total|net\s+total|(?:total\s+)?(?:before|excluding)\s+(?:tax|vat|gst))",
    "tax": r"(?:(?:total\s+)?(?:tax|vat|gst)|(?:sales|value\s+added)\s+tax)(?:\s*(?:\(\d+(?:\.\d+)?%\)|at\s+\d+(?:\.\d+)?%))?",
    "total": r"(?:invoice\s+total|total\s+due|grand\s+total|total\s+payable|amount\s+due|balance\s+due|total)",
}
TABLE_COLUMNS = {
    "description": r"(?:product(?:\s+name)?|item(?:\s+description)?|description|service(?:\s+description)?|details)",
    "quantity": r"(?:qty\.?|quantity|units|hours|hrs/qty)",
    "unit_price": r"(?:unit\s+(?:price|cost|rate)|rate/price|rate|price|price\s+each)",
    "amount": r"(?:line\s+(?:total|amount)|extended\s+(?:price|amount)|amount|total|sub\s*total|extension)",
    "other": r"(?:sku|item\s+code|product\s+code|uom|unit|discount|adjust|tax|vat|gst)",
}
TABLE_HEADER = re.compile(r"\s{2,}")

def amount(value):
    if value is None or not re.fullmatch(MONEY, value, re.I):
        return None
    cleaned = re.sub(rf"(?i){CURRENCY}|[$€£₹,\s]", "", value)
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_date(value):
    if not value:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    if re.fullmatch(r"(?:[A-Za-z]+ \d{1,2},? |\d{1,2}[ -][A-Za-z]+[ -])\d{4}", value):
        for pattern in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y",
                        "%d %B %Y", "%d %b %Y", "%d-%B-%Y", "%d-%b-%Y"):
            try:
                return datetime.strptime(value, pattern).date()
            except ValueError:
                continue
    numeric = re.fullmatch(r"(\d{1,2})([/.\-])(\d{1,2})\2(\d{4})", value)
    if numeric:
        left, right, year = (int(numeric[i]) for i in (1, 3, 4))
        if (left > 12) != (right > 12):
            day, month = (left, right) if left > 12 else (right, left)
            try:
                return date(year, month, day)
            except ValueError:
                return None
    return None


def field_value(key, value):
    value = value.strip()
    if key in {"subtotal", "tax", "total"}:
        return value if amount(value) is not None else None
    if key == "currency":
        code = re.fullmatch(rf"(?:{CURRENCY})", value, re.I)
        return code[0].upper() if code else None
    if key == "number":
        return value if re.fullmatch(r"[\w#][\w# ./-]{0,62}", value) and re.search(r"\d", value) else None
    if key in {"issued", "due"}:
        parsed = parse_date(value)
        return parsed.isoformat() if parsed else value if re.search(r"\d", value) and len(value) <= 45 else None
    return value if 1 <= len(value) <= 140 and re.search(r"[A-Za-z]", value) and ":" not in value else None


def letterhead_vendor(pages):
    """Suggest one clearly named company above the customer block."""
    if not pages:
        return None
    company = r"\b(?:LLC|LLP|Inc\.?|Ltd\.?|PLC|Corporation|Corp\.?|Co\.|GmbH|Pty\s+Ltd\.?|Pvt\.?\s+Ltd\.?)$"
    candidates = {}
    lines = (line.strip() for line in pages[0]["text"].splitlines() if line.strip())
    for index, line in enumerate(lines):
        if index >= 12 or re.match(r"^(?:bill\s+to|ship\s+to|customer|to)\b", line, re.I):
            break
        cells = TABLE_HEADER.split(line, maxsplit=1)
        heading = cells[0]
        title_to_right = (len(cells) == 2 and re.fullmatch(r"(?:tax\s+)?invoice", cells[1], re.I))
        named_company = re.search(company, heading, re.I)
        if (len(heading) <= 105 and re.fullmatch(r"[A-Za-z][A-Za-z .,&'-]+", heading)
                and (named_company or title_to_right)):
            candidates[heading.casefold()] = heading
    return next(iter(candidates.values())) if len(candidates) == 1 else None


def field_cells(line):
    cells = TABLE_HEADER.split(line)
    if len(cells) == 2 and re.fullmatch(r"(?:tax\s+)?invoice", cells[0], re.I):
        ref = re.fullmatch(r"(?:no\.?|#)\s*:?[ 	]*(.+)", cells[1], re.I)
        if ref and (value := field_value("number", ref[1])):
            yield "number", value, line
    dates = re.findall(r"(?:^|\s)(Date|Due):\s*(\d{4}-\d{2}-\d{2})(?=\s|$)", line, re.I)
    if len(dates) == 2 and {label.lower() for label, _ in dates} == {"date", "due"}:
        for label, value in dates:
            if parsed := parse_date(value):
                yield "issued" if label.lower() == "date" else "due", parsed.isoformat(), f"{label}: {value}"
    for index, cell in enumerate(cells):
        reference = re.fullmatch(r"invoice\s*#\s*([\w-]+)", cell, re.I)
        if reference and (value := field_value("number", reference[1])):
            yield "number", value, cell
            continue
        for key, pattern in LABELS.items():
            delimiter = ":" if key == "vendor" else r"(?::|\s)"
            match = re.fullmatch(rf"{pattern}\s*{delimiter}\s*(.+)", cell, re.I)
            if match and (value := field_value(key, match[1])):
                yield key, value, cell
                break
            if not re.fullmatch(rf"{pattern}\s*:?", cell, re.I):
                continue
            if index + 1 < len(cells) and (value := field_value(key, cells[index + 1])):
                source = re.search(rf"{re.escape(cell)}\s+{re.escape(cells[index + 1])}", line)
                yield key, value, source[0] if source else cells[index + 1]
            break


def stacked_header(line):
    cells = TABLE_HEADER.split(line)
    if len(cells) < 2:
        return None
    keys = tuple(next((key for key, pattern in LABELS.items()
                       if re.fullmatch(rf"{pattern}\s*:?", cell, re.I)), None) for cell in cells)
    if all(keys) and len(set(keys)) == len(keys):
        return keys
    return None


def stacked_fields(line, keys):
    values = TABLE_HEADER.split(line)
    if len(values) != len(keys):
        return []
    candidates = [(key, field_value(key, raw), raw) for key, raw in zip(keys, values)]
    return candidates if all(value is not None for _, value, _ in candidates) else []


def table_spec(line):
    """Infer which columns contain required item data, independent of their order."""
    if re.fullmatch(r"hrs/qty\s+service\s+rate/price\s+adjust\s+sub\s*total", line, re.I):
        return None
    chunks = TABLE_HEADER.split(line)
    if len(chunks) == 1 and re.fullmatch(
        r"(?:description|item)\s+(?:qty|quantity)\s+(?:unit\s+price|rate)\s+(?:amount|total)", line, re.I
    ):
        return ("description", "quantity", "unit_price", "amount")
    columns = tuple(next((key for key, pattern in TABLE_COLUMNS.items()
                          if re.fullmatch(pattern, chunk, re.I)), None) for chunk in chunks)
    required = ("description", "quantity", "unit_price", "amount")
    if all(columns.count(key) == 1 for key in required):
        return columns
    return None


def table_item(line, spec, page):
    chunks = TABLE_HEADER.split(line)
    if len(chunks) != len(spec):
        standard = spec == ("description", "quantity", "unit_price", "amount")
        match = ITEM.fullmatch(line) if standard else None
        if not match:
            return None
        chunks = match.groups()
    values = {key: value for key, value in zip(spec, chunks) if key in
              {"description", "quantity", "unit_price", "amount"}}
    if not re.fullmatch(QUANTITY, values["quantity"]) or any(
            amount(values[key]) is None for key in ("unit_price", "amount")):
        return None
    return {**values, "page": page, "text": line}


def currency_from_amount(text):
    match = re.search(rf"(?i)\b(?:{CURRENCY})\b", text)
    if match:
        return match[0].upper()
    if "₹" in text:
        return "INR"
    if "€" in text:
        return "EUR"
    return None
