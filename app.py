"""Clerk-facing HTTP entry point and SQLite duplicate registry."""
from pathlib import Path
import sqlite3
import re
from typing import Annotated

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool, StringConstraints
from starlette.concurrency import run_in_threadpool

from extraction import MAX_BYTES, UnreadableInvoice, apply_validation, extract, invoice_previews, read_pages
from invoice_layout import LABELS, QUANTITY, amount, letterhead_vendor, parse_date
from model_fallback import apply_model_fallback
from registry import AlreadyProcessed, StaleReview, correct_review, record_approval, register, upload_history

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Invoice Review Desk", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def review(data, filename="Invoice", request_key=None):
    result = extract(read_pages(data))
    registry_fields = result["fields"].copy()
    if not result["fields"]["vendor"] and (name := letterhead_vendor(result["pages"])):
        result["fields"]["vendor"] = name
        result["evidence"]["vendor"] = {"page": 1, "text": name, "source": "Letterhead suggestion"}
        result["checks"]["fields"].append("Vendor inferred from letterhead. Confirm the supplier name against the original.")
    apply_model_fallback(result)
    apply_validation(result)
    register(data, registry_fields, result, filename, request_key)
    result["previews"] = invoice_previews(data)
    return result


@app.middleware("http")
async def request_limit(request: Request, call_next):
    if request.method == "POST":
        size = request.headers.get("content-length", "")
        if not size.isdigit():
            return JSONResponse({"detail": "A known upload length is required."}, status_code=411)
        if int(size) > MAX_BYTES + 65536:
            return JSONResponse({"detail": "Choose a file up to 8 MB."}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.post("/api/review")
async def upload(
    file: UploadFile = File(...),
    idempotency_key: Annotated[str | None, Header(pattern=r"^[a-f0-9]{32}$")] = None,
):
    name = (file.filename or "Invoice").replace("\\", "/").rsplit("/", 1)[-1]
    filename = "".join(char for char in name if char.isprintable()).strip()[:180] or "Invoice"
    data = await file.read(MAX_BYTES + 1)
    await file.close()
    if not data:
        raise HTTPException(400, "The file is empty.")
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Choose a file up to 8 MB.")
    try:
        return await run_in_threadpool(review, data, filename, idempotency_key)
    except AlreadyProcessed as error:
        raise HTTPException(409, str(error)) from error
    except UnreadableInvoice as error:
        raise HTTPException(422, str(error)) from error
    except (sqlite3.Error, OSError) as error:
        raise HTTPException(503, "The review service is temporarily unavailable.") from error


class ApprovalRequest(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    confirmed: StrictBool


@app.post("/api/approve")
def approve(approval: ApprovalRequest):
    if not approval.confirmed:
        raise HTTPException(400, "Compare the extracted details with the original invoice first.")
    try:
        approved_at = record_approval(approval.token)
    except (sqlite3.Error, OSError) as error:
        raise HTTPException(503, "The review service is temporarily unavailable.") from error
    if not approved_at:
        raise HTTPException(404, "This upload is not eligible for approval.")
    return {"status": "approved", "approved_at": approved_at}


@app.get("/api/history")
def history():
    try:
        return upload_history()
    except (sqlite3.Error, OSError) as error:
        raise HTTPException(503, "Upload history is temporarily unavailable.") from error


ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)]


class CorrectedItem(BaseModel):
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    quantity: ShortText
    unit_price: ShortText
    amount: ShortText


class CorrectionRequest(BaseModel):
    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    revision: int = Field(ge=0, strict=True)
    confirmed: StrictBool
    fields: dict[str, ShortText | None] = Field(max_length=8)
    line_items: list[CorrectedItem] = Field(max_length=200)


@app.post("/api/recheck")
def recheck(update: CorrectionRequest):
    if not update.confirmed:
        raise HTTPException(400, "Confirm that you compared all edited values with the original.")
    if set(update.fields) != set(LABELS):
        raise HTTPException(422, "Send all eight invoice fields.")
    fields = {key: value or None for key, value in update.fields.items()}
    for key in ("issued", "due"):
        if parsed := parse_date(fields[key]):
            fields[key] = parsed.isoformat()
    if fields["currency"]:
        fields["currency"] = fields["currency"].upper()
    items = []
    for index, item in enumerate(update.line_items, 1):
        if not re.fullmatch(QUANTITY, item.quantity) or any(amount(value) is None for value in (item.unit_price, item.amount)):
            raise HTTPException(422, f"Line {index}: enter a valid quantity, unit price and amount.")
        items.append(item.model_dump())
    try:
        return correct_review(update.token, update.revision, fields, items)
    except StaleReview as error:
        raise HTTPException(409, str(error)) from error
    except (sqlite3.Error, OSError) as error:
        raise HTTPException(503, "The review service is temporarily unavailable.") from error
