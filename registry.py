"""Upload history and one-time clerk approvals for review-ready invoices."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3

from extraction import apply_validation, identity_key

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "history.sqlite3"


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def registry(write=False):
    path = Path(os.environ.get("INVOICE_DB", DEFAULT_DB))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=12)
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS seen (
                digest TEXT PRIMARY KEY, identity_key TEXT, first_seen TEXT DEFAULT CURRENT_TIMESTAMP
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS seen_identity ON seen(identity_key)")
            db.execute("""CREATE TABLE IF NOT EXISTS clerk_approvals (
                digest TEXT PRIMARY KEY, identity_key TEXT NOT NULL UNIQUE,
                token_hash TEXT NOT NULL UNIQUE, approved_at TEXT
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS upload_log (
                id INTEGER PRIMARY KEY, digest TEXT NOT NULL, filename TEXT NOT NULL,
                vendor TEXT, invoice_number TEXT, total TEXT, currency TEXT,
                status TEXT NOT NULL, issues_json TEXT NOT NULL,
                uploaded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS review_sessions (
                upload_id INTEGER PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE,
                request_key TEXT UNIQUE, exact_duplicate INTEGER NOT NULL,
                revision INTEGER NOT NULL DEFAULT 0, values_json TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS correction_log (
                upload_id INTEGER NOT NULL, revision INTEGER NOT NULL,
                changed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
                changes_json TEXT NOT NULL, PRIMARY KEY(upload_id, revision)
            )""")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


class AlreadyProcessed(ValueError):
    """The same review action already committed."""


class StaleReview(ValueError):
    """The review was changed, approved, or is unavailable."""


def duplicate_review(db, digest, key, exact, upload_id=0):
    warnings = []
    match = None
    if exact:
        warnings.append("Exact file was already uploaded. Check the payment record before proceeding.")
        condition, args = "u.digest = ?", (digest,)
    elif key and db.execute(
        """SELECT 1 FROM seen WHERE identity_key = ? AND digest <> ?
           UNION SELECT 1 FROM clerk_approvals WHERE identity_key = ? AND digest <> ?""",
        (key, digest, key, digest),
    ).fetchone():
        warnings.append("This vendor and invoice number were already uploaded. Check the payment record before proceeding.")
        condition = """u.digest IN (
            SELECT digest FROM seen WHERE identity_key = ? AND digest <> ?
            UNION SELECT digest FROM clerk_approvals WHERE identity_key = ? AND digest <> ?
        )"""
        args = (key, digest, key, digest)
    else:
        if not key:
            warnings.append("A verified vendor and invoice number are needed to check for re-exported duplicates.")
        return warnings, None
    db.row_factory = sqlite3.Row
    row = db.execute(f"""SELECT u.filename, u.vendor, u.invoice_number, u.total, u.currency,
               u.uploaded_at, a.approved_at,
               CASE WHEN a.approved_at IS NOT NULL THEN 'approved' ELSE u.status END AS status
        FROM upload_log u
        LEFT JOIN clerk_approvals a ON u.digest = a.digest AND u.status = 'ready_for_clerk_check'
        WHERE {condition} AND u.id <> ?
        ORDER BY (a.approved_at IS NOT NULL) DESC, u.id ASC LIMIT 1""", (*args, upload_id)).fetchone()
    if row:
        match = dict(row)
        match["type"] = "exact_file" if exact else "invoice_identity"
    if db.execute(
        "SELECT 1 FROM clerk_approvals WHERE approved_at IS NOT NULL AND (digest = ? OR identity_key = ?)",
        (digest, key),
    ).fetchone():
        warnings.append("A prior upload was already marked approved in this review desk.")
    return warnings, match


def finish_review(db, result, digest, key, exact, upload_id=0):
    warnings, match = duplicate_review(db, digest, key, exact, upload_id)
    result["checks"] = {"history": warnings, **result["checks"]}
    result["duplicate_match"] = match
    result["issues"] = [issue for group in result["checks"].values() for issue in group]
    result["status"] = "needs_review" if result["issues"] else "ready_for_clerk_check"
    if not result["issues"]:
        token = secrets.token_urlsafe(32)
        db.execute("INSERT INTO clerk_approvals(digest, identity_key, token_hash) VALUES (?, ?, ?)",
                   (digest, key, fingerprint(token.encode())))
        result["approval_token"] = token


def summary_values(result):
    fields = result["fields"]
    return fields["vendor"], fields["number"], fields["total"], fields["currency"], result["status"], json.dumps(result["issues"], ensure_ascii=False)


def editable_values(result):
    fields = result["fields"]
    item_keys = ("description", "quantity", "unit_price", "amount")
    rows = [{key: row[key] for key in item_keys} for row in result["line_items"]]
    return {"fields": fields, "line_items": rows}


def register(data, fields, result, filename, request_key=None):
    key = identity_key(fields["vendor"], fields["number"])
    digest = fingerprint(data)
    with registry(write=True) as db:
        if request_key and db.execute("SELECT 1 FROM review_sessions WHERE request_key = ?", (request_key,)).fetchone():
            raise AlreadyProcessed("This review was already recorded. Check Upload history.")
        exact = bool(db.execute("SELECT 1 FROM seen WHERE digest = ?", (digest,)).fetchone())
        db.execute("INSERT OR IGNORE INTO seen(digest, identity_key) VALUES (?, ?)", (digest, key))
        finish_review(db, result, digest, key, exact)
        entry = db.execute("""INSERT INTO upload_log(
            digest, filename, vendor, invoice_number, total, currency, status, issues_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (digest, filename, *summary_values(result)))
        token = secrets.token_urlsafe(32)
        db.execute("""INSERT INTO review_sessions(upload_id, token_hash, request_key, exact_duplicate, values_json)
            VALUES (?, ?, ?, ?, ?)""", (entry.lastrowid, fingerprint(token.encode()), request_key,
                                        int(exact), json.dumps(editable_values(result), ensure_ascii=False)))
        result.update(history_id=entry.lastrowid, review_token=token, revision=0)


def changed_values(before, after):
    changes = [{"field": key, "before": prior, "after": after["fields"][key]}
               for key, prior in before["fields"].items() if prior != after["fields"][key]]
    if before["line_items"] != after["line_items"]:
        changes.append({"field": "line_items", "before": before["line_items"], "after": after["line_items"]})
    return changes


def correct_review(token, revision, fields, items):
    with registry(write=True) as db:
        db.row_factory = sqlite3.Row
        state = db.execute("""SELECT s.*, u.digest, a.approved_at
            FROM review_sessions s JOIN upload_log u ON s.upload_id = u.id
            LEFT JOIN clerk_approvals a ON u.digest = a.digest
            WHERE s.token_hash = ?""", (fingerprint(token.encode()),)).fetchone()
        if not state:
            raise StaleReview("This review session is unavailable.")
        if state["revision"] != revision:
            raise StaleReview("This review changed. Reopen the result before editing again.")
        exact = bool(state["exact_duplicate"])
        if state["approved_at"] and not exact:
            raise StaleReview("This invoice has already been approved.")
        result = {"fields": fields, "line_items": items, "checks": {"fields": [], "totals": [], "source": []}}
        apply_validation(result)
        key = identity_key(fields["vendor"], fields["number"])
        digest = state["digest"]
        if not exact:
            db.execute("DELETE FROM clerk_approvals WHERE digest = ? AND approved_at IS NULL", (digest,))
        finish_review(db, result, digest, key, exact, state["upload_id"])
        if not exact:
            db.execute("UPDATE seen SET identity_key = ? WHERE digest = ?", (key, digest))
        new_revision = revision + 1
        values = editable_values(result)
        changes = changed_values(json.loads(state["values_json"]), values)
        db.execute("""INSERT INTO correction_log(upload_id, revision, changes_json) VALUES(?, ?, ?)""",
                   (state["upload_id"], new_revision, json.dumps(changes, ensure_ascii=False)))
        db.execute("UPDATE review_sessions SET revision = ?, values_json = ? WHERE upload_id = ?",
                   (new_revision, json.dumps(values, ensure_ascii=False), state["upload_id"]))
        db.execute("""UPDATE upload_log SET vendor=?, invoice_number=?, total=?, currency=?, status=?, issues_json=?
            WHERE id=?""", (*summary_values(result), state["upload_id"]))
        result.update(history_id=state["upload_id"], revision=new_revision, corrections=changes)
        return result


def record_approval(token):
    token_hash = fingerprint(token.encode())
    with registry(write=True) as db:
        db.execute("""UPDATE clerk_approvals
            SET approved_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            WHERE token_hash = ? AND approved_at IS NULL""", (token_hash,))
        row = db.execute("SELECT approved_at FROM clerk_approvals WHERE token_hash = ?", (token_hash,)).fetchone()
    return row[0] if row else None


def upload_history():
    display_state = "CASE WHEN a.approved_at IS NOT NULL THEN 'approved' ELSE u.status END"
    source = """FROM upload_log u
        LEFT JOIN clerk_approvals a ON u.digest = a.digest AND u.status = 'ready_for_clerk_check'"""
    with registry() as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        counts = {row["state"]: row["count"] for row in db.execute(
            f"SELECT {display_state} AS state, COUNT(*) AS count {source} GROUP BY state"
        )}
        rows = db.execute(f"""SELECT u.id, u.filename, u.vendor, u.invoice_number, u.total, u.currency,
            u.issues_json, u.uploaded_at, a.approved_at, {display_state} AS status,
            (SELECT MAX(c.revision) FROM correction_log c WHERE c.upload_id = u.id) AS correction_count,
            (SELECT c.changes_json FROM correction_log c WHERE c.upload_id = u.id
             ORDER BY c.revision DESC LIMIT 1) AS latest_correction_json {source}
            ORDER BY u.id DESC LIMIT 100""").fetchall()
    entries = []
    for row in rows:
        entry = dict(row)
        entry["issues"] = json.loads(entry.pop("issues_json"))
        entry["latest_correction"] = json.loads(entry.pop("latest_correction_json") or "[]")
        entry["correction_count"] = entry["correction_count"] or 0
        entries.append(entry)
    return {"entries": entries, "counts": counts, "total": sum(counts.values())}
