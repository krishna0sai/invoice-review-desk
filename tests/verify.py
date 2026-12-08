"""Run against the service over HTTP: INVOICE_DB must point to an empty registry."""
from base64 import b64decode
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import uuid

ROOT = Path(__file__).resolve().parents[1]
BASE = os.environ.get("INVOICE_TEST_URL", "http://127.0.0.1:8765")

def upload(name, raw=None, key=None):
    data = (ROOT / "samples" / name).read_bytes() if raw is None else raw
    boundary = f"invoice-{uuid.uuid4().hex}"
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n').encode() + data + f"\r\n--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    if key:
        headers["Idempotency-Key"] = key
    req = Request(f"{BASE}/api/review", data=body, headers=headers)
    try:
        with urlopen(req, timeout=65) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)

def approve(token, confirmed=True):
    req = Request(f"{BASE}/api/approve",
                  data=json.dumps({"token": token, "confirmed": confirmed}).encode(),
                  headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def recheck(invoice, **updates):
    fields = {**invoice["fields"], **updates}
    rows = [{key: item[key] for key in ("description", "quantity", "unit_price", "amount")}
            for item in invoice["line_items"]]
    req = Request(f"{BASE}/api/recheck", data=json.dumps({
        "token": invoice["review_token"], "confirmed": True, "revision": invoice["revision"],
        "fields": fields, "line_items": rows,
    }).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, json.load(error)


def check(name, status, *, fields=None, item_count=None, flags=(), source=None, key=None):
    code, result = upload(name, key=key)
    assert code == 200, (name, code, result)
    print(json.dumps({"sample": name, "status": result["status"], "fields": result["fields"],
                      "items": result["line_items"], "issues": result["issues"],
                      "checks": result["checks"], "amount_comparison": result["amount_comparison"],
                      "sources": [page["source"] for page in result["pages"]]}, ensure_ascii=False))
    assert result["status"] == status, (name, result)
    assert isinstance(result["history_id"], int)
    assert ("approval_token" in result) == (status == "ready_for_clerk_check"), (name, result)
    assert set(result["checks"]) == {"history", "fields", "totals", "source"}
    assert result["issues"] == [issue for group in result["checks"].values() for issue in group]
    for key, expected in (fields or {}).items():
        assert result["fields"][key] == expected, (name, key, result["fields"])
    if item_count is not None:
        assert len(result["line_items"]) == item_count, (name, result["line_items"])
    for text in flags:
        assert any(text in issue for issue in result["issues"]), (name, result["issues"])
    if source:
        assert source in [page["source"] for page in result["pages"]]
    return result

def main():
    clean = check("01-clean.pdf", "ready_for_clerk_check", fields={
        "vendor": "Northbank Supply LLC", "number": "NB-2026-041", "issued": "2026-12-01",
        "due": "2026-12-31", "currency": "USD", "subtotal": "100.00", "tax": "10.00", "total": "110.00",
    }, item_count=2, source="PDF text")
    assert [(item["description"], item["quantity"], item["unit_price"], item["amount"])
            for item in clean["line_items"]] == [("Traffic cones", "4", "20.00", "80.00"),
                                                  ("Reflective tape", "2", "10.00", "20.00")]
    assert not any(clean["checks"].values())
    assert len(clean["previews"]) == 1 and b64decode(clean["previews"][0]).startswith(b"\xff\xd8")
    assert clean["evidence"]["vendor"]["text"] == "Vendor: Northbank Supply LLC"
    token = clean["approval_token"]
    assert approve(token, confirmed=False)[0] == 400
    assert approve("a" * 43)[0] == 404
    code, approved = approve(token)
    assert code == 200 and approved["status"] == "approved" and approved["approved_at"].endswith("Z")
    assert approve(token) == (200, approved)
    assert recheck(clean, number="REVISED")[0] == 409
    repeated = check("01-clean.pdf", "needs_review", flags=["Exact file", "already marked approved"])
    assert repeated["checks"]["history"] == repeated["issues"]
    reexport = check("02-duplicate-reexport.pdf", "needs_review", flags=["vendor and invoice number", "already marked approved"])
    assert reexport["duplicate_match"]["status"] == "approved"
    assert reexport["duplicate_match"]["filename"] == "01-clean.pdf"
    exact_code, exact_result = recheck(repeated, number="NB-CHANGED")
    assert exact_code == 200 and exact_result["status"] == "needs_review"
    assert "approval_token" not in exact_result and "Exact file" in exact_result["issues"][0]
    action_key = uuid.uuid4().hex
    mismatch = check("03-total-mismatch.pdf", "needs_review", fields={"total": "115.00"},
                     flags=["does not match the stated total"], key=action_key)
    assert upload("03-total-mismatch.pdf", key=action_key)[0] == 409
    assert mismatch["checks"]["totals"] == mismatch["issues"]
    assert mismatch["amount_comparison"] == {
        "calculated_total": "110.00", "invoice_total": "115.00", "difference": "5.00",
    }
    check("04-missing-number.pdf", "needs_review", fields={"number": None, "due": "12/31/26"},
          flags=["Invoice number is missing", "Due date is missing or ambiguous"])
    check("05-wrapped-line.pdf", "needs_review", flags=["Unparsed line"])
    check("06-scanned.pdf", "needs_review", source="AI OCR", flags=["Compare the transcription"])
    check("07-blurry.jpg", "needs_review", source="AI OCR")
    two = check("08-two-pages.pdf", "ready_for_clerk_check", item_count=2, fields={"number": "NB-2026-048"})
    assert [item["page"] for item in two["line_items"]] == [1, 2]
    assert len(two["previews"]) == 2
    service = check("09-service-layout.pdf", "needs_review", fields={
        "vendor": "Willow Web Studio", "number": "SV-0942", "issued": "2026-01-25",
        "due": "2026-01-31", "subtotal": "$85.00", "tax": "$8.50", "total": "$93.50",
        "currency": None,
    }, item_count=1, flags=["Currency is missing"], source="PDF text")
    assert service["line_items"][0]["description"] == "Website maintenance Monthly service"
    assert service["line_items"][0]["quantity"] == "1.00"
    assert not service["checks"]["totals"]
    reordered = check("10-commercial-reordered.pdf", "ready_for_clerk_check", fields={
        "vendor": "Beacon Office Products", "number": "BP-0042", "issued": "2026-01-25",
        "due": "2026-01-31", "currency": "USD", "total": "USD 70.00",
    }, item_count=2, source="PDF text")
    assert reordered["line_items"][1]["description"] == "Binder pack"
    stacked = check("11-stacked-labels.pdf", "ready_for_clerk_check", fields={
        "vendor": "Orchard Maintenance", "number": "OM-0110", "issued": "2026-02-05",
        "due": "2026-02-27", "currency": "USD",
    }, item_count=1, source="PDF text")
    assert stacked["line_items"][0]["quantity"] == "3"
    foreign = check("12-eur-ambiguous-date.pdf", "needs_review",
                    fields={"currency": "EUR", "issued": "04/05/2026", "tax": "EUR 12.00"},
                    item_count=1, flags=["Invoice uses EUR", "Invoice date is missing or ambiguous"])
    assert not foreign["checks"]["totals"]
    check("13-conflicting-currencies.pdf", "needs_review", fields={"currency": "USD"},
          item_count=1, flags=["amount shows a currency that differs"])
    letterhead = check("14-letterhead.pdf", "needs_review", fields={
        "vendor": "Silver Birch Hardware LLC", "number": "H-1400",
    }, item_count=1, flags=["Vendor inferred from letterhead"])
    assert letterhead["evidence"]["vendor"]["source"] == "Letterhead suggestion"
    assert any("needed to check for re-exported duplicates" in warning for warning in letterhead["checks"]["history"])
    missing = check("15-correction-duplicate.pdf", "needs_review", flags=["Invoice number is missing"])
    status, corrected = recheck(missing, number="NB-2026-041")
    assert status == 200 and corrected["history_id"] == missing["history_id"]
    assert corrected["status"] == "needs_review" and corrected["duplicate_match"]["status"] == "approved"
    assert corrected["corrections"] == [{"field": "number", "before": None, "after": "NB-2026-041"}]
    assert recheck(missing, number="NB-2026-041")[0] == 409
    unique = check("16-correction-unique.pdf", "needs_review", flags=["Invoice number is missing"])
    status, ready = recheck(unique, number="NW-2026-016")
    assert status == 200 and ready["status"] == "ready_for_clerk_check" and ready["approval_token"]
    assert approve(ready["approval_token"])[0] == 200
    code, result = upload("invalid.pdf", b"This is not an invoice.")
    assert code == 422, result
    with urlopen(f"{BASE}/api/history", timeout=10) as response:
        history = json.load(response)
    assert history["total"] == 17 and len(history["entries"]) == 17
    assert history["counts"] == {"approved": 2, "needs_review": 12, "ready_for_clerk_check": 3}
    entries = {entry["id"]: entry for entry in history["entries"]}
    assert [entry["id"] for entry in history["entries"]] == sorted(entries, reverse=True)
    first = entries[clean["history_id"]]
    duplicate = entries[repeated["history_id"]]
    assert first["status"] == "approved" and first["approved_at"] == approved["approved_at"]
    assert duplicate["status"] == "needs_review" and duplicate["approved_at"] is None
    assert duplicate["filename"] == "01-clean.pdf" and duplicate["issues"] == repeated["issues"]
    assert all("approval_token" not in entry and "digest" not in entry for entry in entries.values())
    assert entries[corrected["history_id"]]["correction_count"] == 1
    assert entries[corrected["history_id"]]["latest_correction"] == corrected["corrections"]
    assert entries[ready["history_id"]]["status"] == "approved"
    assert sum(entry["filename"] == "03-total-mismatch.pdf" for entry in entries.values()) == 1
    print("PASS: seventeen submissions, correction, idempotency, preview, duplicate comparison and approval checks.")

if __name__ == "__main__":
    main()
