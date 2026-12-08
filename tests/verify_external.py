"""Check three independently authored PDFs through the normally running HTTP API.

Run against a fresh registry with paths to the ExamplePDF, Filedone and WordPress
example PDFs in that order. Public source links are in the verification log.
"""
from pathlib import Path
import sys

from verify import upload


def main(paths):
    cases = [
        ("INV-2026-0042", "Acme Widget Co.", "2026-07-15", "2026-08-14", "USD", "146.65", "12.10", "USD 158.75", 4, "letterhead"),
        ("INV-2026-0142", "Larkfield Stationers", "2026-09-18", "2026-10-18", "INR", "₹14,702.00", "₹2,646.36", "₹17,348.36", 6, "Invoice uses INR"),
        ("INV-3337", "DEMO - Sliced Invoices", "2016-01-25", "2016-01-31", None, "$85.00", "$8.50", "$93.50", 1, "Currency is missing"),
    ]
    keys = ("number", "vendor", "issued", "due", "currency", "subtotal", "tax", "total")
    for name, expected in zip(paths, cases):
        path = Path(name)
        code, result = upload(path.name, raw=path.read_bytes())
        assert code == 200 and result["status"] == "needs_review", (path.name, code, result)
        assert tuple(result["fields"][key] for key in keys) == expected[:8], path.name
        assert len(result["line_items"]) == expected[8] and not result["checks"]["totals"], path.name
        assert any(expected[9] in issue for issue in result["issues"]), path.name
        assert len(result["previews"]) == 1 and "approval_token" not in result, path.name
        print(f"{path.name}: {expected[8]} item row(s), text fields and totals checked, held as expected")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("Usage: python tests/verify_external.py EXAMPLEPDF FILEDONE WORDPRESS")
    main(sys.argv[1:])
