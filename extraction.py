"""Invoice transcription, field reconciliation, and validation."""
import base64
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps, UnidentifiedImageError

from invoice_layout import (
    LABELS, MONEY, amount, currency_from_amount, field_cells, parse_date,
    stacked_fields, stacked_header, table_item, table_spec,
)

MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 3
MAX_PIXELS = 12_000_000
class UnreadableInvoice(ValueError):
    """A document cannot be processed within the prototype's supported limits."""

def command(*args):
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=18).stdout
    except subprocess.TimeoutExpired as error:
        raise UnreadableInvoice("Processing timed out. Try a smaller or clearer scan.") from error
    except subprocess.CalledProcessError as error:
        raise UnreadableInvoice("Could not read this file. Check that it opens and is not password-protected.") from error

def ocr(path):
    return command("tesseract", str(path), "stdout", "-l", "eng", "--oem", "1", "--psm", "6").decode("utf-8")

def read_pages(data):
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        if data.startswith(b"%PDF-"):
            path = directory / "invoice.pdf"
            path.write_bytes(data)
            info = command("pdfinfo", str(path)).decode("utf-8", errors="replace")
            count = re.search(r"^Pages:\s*(\d+)", info, re.M)
            if not count or not 1 <= int(count[1]) <= MAX_PAGES:
                raise UnreadableInvoice(f"Upload a PDF with 1 to {MAX_PAGES} pages.")
            pages = []
            for number in range(1, int(count[1]) + 1):
                text = command("pdftotext", "-f", str(number), "-l", str(number),
                               "-layout", str(path), "-").decode("utf-8", errors="replace")
                if len(re.findall(r"\w", text)) < 65:
                    prefix = directory / f"page-{number}"
                    command("pdftoppm", "-f", str(number), "-l", str(number), "-scale-to", "2400",
                            "-singlefile", "-png", str(path), str(prefix))
                    pages.append(("AI OCR", ocr(prefix.with_suffix(".png")), None))
                else:
                    raw = command("pdftotext", "-f", str(number), "-l", str(number), "-raw",
                                  str(path), "-").decode("utf-8", errors="replace")
                    pages.append(("PDF text", text, raw))
            return pages
        try:
            with Image.open(BytesIO(data)) as image:
                if image.format not in {"PNG", "JPEG"} or image.width * image.height > MAX_PIXELS:
                    raise UnreadableInvoice("Upload a PNG or JPEG under 12 megapixels, or a PDF.")
                path = directory / "invoice.png"
                ImageOps.exif_transpose(image).convert("RGB").save(path)
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
            raise UnreadableInvoice("Upload a readable PDF, PNG or JPEG invoice.") from error
        return [("AI OCR", ocr(path), None)]

def invoice_previews(data):
    """Make bounded page images for the current browser response only."""
    try:
        if data.startswith(b"%PDF-"):
            with TemporaryDirectory() as tmp:
                directory = Path(tmp)
                path = directory / "invoice.pdf"
                path.write_bytes(data)
                command("pdftoppm", "-f", "1", "-l", str(MAX_PAGES), "-scale-to", "1250", "-jpeg",
                        str(path), str(directory / "page"))
                return [base64.b64encode(image.read_bytes()).decode("ascii")
                        for image in sorted(directory.glob("page-*.jpg"))]
        with Image.open(BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((1250, 1250))
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=82)
            return [base64.b64encode(buffer.getvalue()).decode("ascii")]
    except (UnreadableInvoice, OSError, Image.DecompressionBombError):
        return []


def service_items(raw_text, page):
    """Read service rows when PDF logical text keeps the cells in row order."""
    if not raw_text:
        return [], []
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    header = r"hrs/qty\s+service\s+rate/price\s+adjust\s+sub\s*total"
    start = next((i + 1 for i, line in enumerate(lines) if re.fullmatch(header, line, re.I)), None)
    if start is None:
        return [], []
    money_columns = re.compile(rf"({MONEY})\s+(-?\d{{1,3}}(?:\.\d{{1,4}})?%)\s+({MONEY})")
    quantity_column = re.compile(r"\d{1,9}(?:\.\d{1,4})?")
    items = []
    issues = []
    index = start
    while index < len(lines):
        quantity = lines[index]
        if re.match(r"^(?:sub\s*total|tax|total)\b", quantity, re.I):
            break
        if not quantity_column.fullmatch(quantity):
            issues.append(f"Unparsed service row on page {page}.")
            break
        index += 1
        description = []
        while index < len(lines) and not (values := money_columns.fullmatch(lines[index])):
            if quantity_column.fullmatch(lines[index]) or re.match(r"^(?:sub\s*total|tax|total)\b", lines[index], re.I):
                break
            description.append(lines[index])
            index += 1
        if index == len(lines) or not values or not description:
            issues.append(f"Incomplete service row on page {page}.")
            break
        unit, adjustment, extended = values.groups()
        item_text = "\n".join((quantity, *description, lines[index]))
        items.append({"description": " ".join(description), "quantity": quantity,
                      "unit_price": unit, "amount": extended, "page": page, "text": item_text})
        if Decimal(adjustment[:-1]) != 0:
            issues.append(f"Service item on page {page} has a nonzero adjustment that needs review.")
        index += 1
    return items, issues


def extract(pages):
    fields = {key: None for key in LABELS}
    evidence = {}
    line_items = []
    field_issues = []
    item_issues = []
    sources = []
    for number, (source, text, raw_text) in enumerate(pages, 1):
        sources.append(source)
        previous_items = len(line_items)
        columns = None
        sender_column = None
        pending_fields = None
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if inferred := table_spec(line):
                columns = inferred
                continue
            if columns and (item := table_item(line, columns, number)):
                line_items.append(item)
                continue
            cells = re.split(r"\s{2,}", line)
            candidates = list(field_cells(line))
            if pending_fields and not candidates:
                candidates = stacked_fields(line, pending_fields)
            pending_fields = stacked_header(line) if not columns and not candidates else None
            column = len(raw) - len(raw.lstrip())
            if not columns and sender_column == column and ":" not in cells[0]:
                if not any(evidence == cells[0] or evidence.startswith(cells[0] + "  ")
                           for _, _, evidence in candidates):
                    candidates.append(("vendor", cells[0], cells[0]))
            sender = re.fullmatch(r"(?:from|bill\s+from|supplier|vendor|seller)\s*:\s*(.*)", cells[0], re.I) if not columns else None
            if sender and sender[1]:
                candidates.append(("vendor", sender[1], cells[0]))
            sender_column = column if sender and not sender[1] else None
            if candidates:
                for key, value, source_text in list(candidates):
                    if key in {"subtotal", "tax", "total"} and (code := currency_from_amount(value)):
                        candidates.append(("currency", code, source_text))
                for key, value, source_text in candidates:
                    value = value.strip()
                    if fields[key] is None:
                        fields[key] = value
                        evidence[key] = {"page": number, "text": source_text, "source": source}
                    elif fields[key] != value:
                        if key in {"subtotal", "tax", "total"}:
                            prior, current = amount(fields[key]), amount(value)
                            if prior is not None and prior == current:
                                continue
                        field_issues.append(f"Conflicting {key} on page {number}.")
                    if key in {"subtotal", "tax", "total"}:
                        columns = None
                continue
            if columns:
                item_issues.append(f"Unparsed line in item table on page {number}.")
        if len(line_items) == previous_items:
            items, service_issues = service_items(raw_text, number)
            line_items.extend(items)
            item_issues.extend(service_issues)
    source_issues = ["AI OCR used. Compare the transcription with the original scan."] if "AI OCR" in sources else []
    checks = {
        "fields": field_issues,
        "totals": item_issues,
        "source": source_issues,
    }
    return {"fields": fields, "line_items": line_items, "evidence": evidence,
            "checks": checks,
            "pages": [{"number": i, "source": source, "text": text[:14000]}
                      for i, (source, text, _) in enumerate(pages, 1)]}


def apply_validation(result):
    header, arithmetic, comparison = validate(result["fields"], result["line_items"])
    result["checks"]["fields"].extend(header)
    result["checks"]["totals"].extend(arithmetic)
    result["amount_comparison"] = comparison


def validate(fields, items):
    issues = []
    for key, label in (("vendor", "Vendor"), ("number", "Invoice number")):
        if not fields[key]:
            issues.append(f"{label} is missing.")
    if not fields["currency"]:
        issues.append("Currency is missing or unsupported. Expected explicit USD.")
    elif fields["currency"] != "USD":
        issues.append(f"Invoice uses {fields['currency']}. Confirm currency before proceeding. This workflow expects USD.")
    dates = {}
    for key, label in (("issued", "Invoice date"), ("due", "Due date")):
        parsed = parse_date(fields[key])
        if parsed:
            dates[key] = parsed
        else:
            issues.append(f"{label} is missing or ambiguous. Use YYYY-MM-DD, an unambiguous four-digit-year date, or spell out the month.")
    if len(dates) == 2 and dates["due"] < dates["issued"]:
        issues.append("Due date precedes the invoice date.")
    field_issues, issues = issues, []
    totals = {key: amount(fields[key]) for key in ("subtotal", "tax", "total")}
    for key, value in totals.items():
        if value is None or value < 0:
            issues.append(f"{key.capitalize()} is missing, unsupported, or negative.")
    if not items:
        issues.append("No line items could be verified.")
    money_texts = [fields[key] for key in ("subtotal", "tax", "total")]
    money_texts.extend(item[key] for item in items for key in ("unit_price", "amount"))
    if fields["currency"] and any(
        text and ((code := currency_from_amount(text)) and code != fields["currency"]
                  or fields["currency"] == "USD" and any(symbol in text for symbol in "€£₹"))
        for text in money_texts
    ):
        issues.append("An amount shows a currency that differs from the invoice currency.")
    extended = []
    for index, item in enumerate(items, 1):
        qty = Decimal(item["quantity"])
        unit, line = amount(item["unit_price"]), amount(item["amount"])
        if qty <= 0 or unit < 0 or line < 0 or qty * unit != line:
            issues.append(f"Line {index}: quantity × unit price does not match the stated amount or has an unsupported value.")
        extended.append(line)
    if extended and totals["subtotal"] is not None and sum(extended) != totals["subtotal"]:
        issues.append("Line item amounts do not sum to the stated subtotal.")
    comparison = None
    if all(value is not None and value >= 0 for value in totals.values()):
        expected = totals["subtotal"] + totals["tax"]
        stated = totals["total"]
        if expected != stated:
            issues.append("Subtotal plus tax does not match the stated total.")
        if fields["currency"] == "USD":
            comparison = {
                "calculated_total": f"{expected:.2f}",
                "invoice_total": f"{stated:.2f}",
                "difference": f"{stated - expected:.2f}",
            }
    return field_issues, issues, comparison


def identity_key(vendor, number):
    if not vendor or not number:
        return None
    normal = lambda value: re.sub(r"[^a-z0-9]", "", value.casefold())
    values = [normal(value) for value in (vendor, number)]
    return "|".join(values) if all(values) else None
