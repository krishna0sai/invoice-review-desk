# The Invoice That Almost Got Paid: G Krishna Kumar Sai

## The problem, in my words

Accounts staff should spend their time checking invoices instead of retyping them. The tool takes a supplier invoice, extracts its details and tells a clerk which issues need attention before the invoice goes into the existing payment process. A possible duplicate should be obvious even when the supplier sends a new copy of the same invoice.

## Questions I asked (and the answers), and questions I'd still ask

The brief establishes that the council receives PDFs and scans, rekeys them into its payment system, and has had a duplicate payment. It provides no answers about vendor IDs, date formats, payment history, approval rules or data retention. My proposed customer questions and the decisions they could change are in [Questions & Assumptions](docs/QUESTIONS_AND_ASSUMPTIONS.md).

## Assumptions I made

- The prototype is designed around English, USD invoices. It recognizes ISO dates, English month names and unambiguous four-digit numeric dates. It expects labeled totals and an explicit currency, and handles up to three PDF pages and 8 MB per upload.
- A passing check means **Ready for clerk check**. The app lets the clerk record approval after confirming the original. Actual payment remains in the existing payment system. Scans always require a human check.
- Repeated uploads and a repeated normalized vendor name plus invoice number are warning signals. This prototype cannot see whether the council actually paid an invoice.
- A demonstration uses only synthetic invoices. The app has no user accounts or access separation.

## What I built and how to run it

The workspace has a drag-and-drop review desk and a searchable Upload History. The review screen shows fields, line items, totals and source excerpts beside an inline preview. Use the page buttons or a field source to navigate the preview. A matching upload is shown alongside the current vendor, reference, total and prior status. The clerk can open the original, inspect extracted document text, and download structured JSON. The review checklist separates upload history, invoice details, items and totals, and document source. Each field can reveal its exact extracted line. For a totals mismatch, the summary shows the calculated total, the stated total and the difference. For a review-ready upload, the clerk confirms the comparison and clicks **Mark approved**. The decision appears in the JSON download and the SQLite registry. **Correct and recheck** lets a clerk verify and revise fields or item rows against the original. The app reruns validation and duplicate matching, records before/after values and updates the existing history row. An exact re-upload stays flagged even after edits. A confirmed approval is locked.

- **Read:** Poppler reads text from digital PDFs. Digital invoices can put labels inline, beside their values, or in a header row above the values. The app infers item column positions from recognized headings and reads a service-table layout with multi-line descriptions when the PDF stores the values in row order. Tesseract's neural OCR runs locally on images and pages that appear to lack usable text. This avoids sending invoice documents to a third-party model. By default, AI in this tool is the OCR engine. Field extraction and validation use deterministic rules, with an optional local model for gaps the rules leave. A single company name on the letterhead can be shown as a vendor suggestion, always requiring confirmation.
- **Validate:** Required fields, date format/order, per-line arithmetic, subtotal and grand total are checked. Monetary calculations use decimal arithmetic. Document amounts are preserved if the checks fail.
- **Check repeats:** SQLite stores a SHA-256 file fingerprint, a normalized vendor/invoice key and a timestamp. A database transaction keeps simultaneous uploads from missing each other. Only an eligible upload that passes all checks gets an approval token. The browser locks the processed selection until the clerk chooses a file again. The server also rejects a repeated request identifier without inserting a new upload; deliberately selecting the same file again is a separate attempt and triggers the duplicate checks. The approval endpoint verifies the token server-side and saves a UTC timestamp. Repeating an approval request returns the original decision. The registry can miss aliases or OCR errors and can flag reissued invoices. The first upload also populates the registry even if it needs review.
- **Retain:** Processing uses a temporary directory. The SQLite registry also holds approval timestamps, hashed approval tokens, and upload-history summaries. History shows the latest 100 processed uploads, their most recent correction and total rechecks, and searches those records by filename, vendor or invoice number. Rejected files do not create a log entry. Older installs keep their duplicate fingerprints; their prior upload summaries were never stored. It persists under `data/` by default. It needs a persistent volume or a shared store if deployed.

### Run on Windows with Docker Desktop

1. Install and start [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/).
2. Extract the ZIP. Open the folder that directly contains `Dockerfile` and `app.py`. In File Explorer, type `powershell` in that folder's address bar and press Enter.
3. Run these commands one at a time. The first build needs an internet connection to download dependencies.

```powershell
docker build -t invoice-review .
docker run --rm -p 127.0.0.1:8765:8000 -v invoice-history:/app/data invoice-review
```

4. Leave PowerShell running and open [http://127.0.0.1:8765](http://127.0.0.1:8765). Use the `samples` folder from the extracted ZIP when the app asks you to choose a file. Press **Ctrl+C** in PowerShell to stop the app.

### Try the examples

- Upload `samples/01-clean.pdf` first. On a fresh registry, it should show **Ready for clerk check**.
- Upload `samples/02-duplicate-reexport.pdf` in the same app. It should show **Needs human review** because the normalized vendor and invoice number match the first upload.
- Upload `samples/06-scanned.pdf` to see the AI OCR path and its review warning.

The Docker volume retains upload history when the container stops. The history screen shows decision details and approval times. Original files, preview images and OCR page text are temporary. The local database retains the structured invoice fields and item values needed to recheck a review and audit its edits. A browser refresh preserves the history summary; editing of the current review uses the original still open in that browser session. If you want to repeat the examples from a clean registry, use a new volume name. Docker runs the Linux OCR tools inside the container.

### Run directly with Python

Install Python 3.10+, Poppler (`pdfinfo`, `pdftotext`, `pdftoppm`), and Tesseract 5 with English data. The OCR and PDF commands must be on PATH. Run the following from the folder containing `app.py`.

```bash
python -m pip install -r requirements.txt
python -m uvicorn app:app --host 127.0.0.1 --port 8765
```

The standard app runs without any model download or API key. The local Python setup was used for the HTTP tests and browser walkthrough. The Docker build and Windows steps have not been run in this environment.

### Optional local model for unfamiliar layouts

If Ollama is already running locally with a text model installed, set `OLLAMA_MODEL` to its installed model name before you start the app. The app then calls the local Ollama chat endpoint only when it has readable text and one or more fields or all item rows are missing. It sends text, not files. Leave the variable unset to keep this feature off. For setup, see [Ollama's structured outputs documentation](https://docs.ollama.com/capabilities/structured-outputs).

For Docker Desktop on Windows, pass the model name and use the local host bridge. Replace `YOUR_INSTALLED_MODEL` with the name shown by Ollama.

```powershell
docker run --rm -p 127.0.0.1:8765:8000 -v invoice-history:/app/data -e OLLAMA_URL=http://host.docker.internal:11434 -e OLLAMA_MODEL=YOUR_INSTALLED_MODEL invoice-review
```

The app keeps a suggestion only if its quoted passage exists on the supplied source page and contains the proposed value. Suggestions never overwrite rule-extracted values, always require clerk review, and cannot establish a verified duplicate match. If the model service is unavailable, the standard review still works. The integration was tested with a stub endpoint. A live Ollama model was unavailable in the validation environment.

## How I checked it works

See the [verification log](docs/VERIFICATION.md) and [observed output](docs/verification-output.jsonl). I ran sixteen different synthetic invoices plus an exact re-upload and an invalid-file check. The fixtures vary the table column order, labels and how they are positioned, date formats, and currency. I also checked three independently authored PDFs from WordPress, ExamplePDF and Filedone. Those checks revealed additional layout gaps and were rerun after the fixes. The verification log gives the sources, observed results and command to repeat the check. The HTTP checks also verify clerk confirmation, token eligibility, a successful approval, repeat approval behaviour, and separate history entries for the approved invoice and its duplicate. They also check that a retried upload request creates one history row and that corrections can reveal a duplicate or make a genuinely separate invoice eligible for clerk approval. The wrapped description was partially extracted and the blurry image produced no usable fields. Both were flagged.

To rerun the HTTP checks, stop the regular app, start it on port 8765 with `INVOICE_DB` pointing to a **fresh** SQLite filename, then run this in a second terminal:

```bash
python tests/verify.py
python -m unittest discover -s tests -p "test_*.py"
```

## How I used AI tools

I used ChatGPT Codex to draft the design, implementation, synthetic invoices, test runner and documentation, and to run the HTTP and browser checks and prepare the narrated demo. The app itself uses Tesseract neural OCR for scanned inputs. The verification log is based on actual tool output, including failures.

## What I'd do next with more time

I would collect representative redacted supplier invoices from the council, establish field-level accuracy and review rates by layout and scan quality, and address the most frequent failures. Remaining limits include unreadable scans, image-only logos, unsupported regional amount formats, and complex tables with no reliable reading order. Then I would connect to vendor and payment records with read-only access and add named reviewer accounts, retention controls and appropriate upload protections before real use.

## Demo: [Walkthrough](SmartDocs_Invoice_Review_Flexible_Layouts_Demo.mp4)

The demo uses actual browser captures with synthetic narration and shows clerk approval, the invoice preview, correction and duplicate comparison, and the upload history. It walks through a clean invoice, a re-exported duplicate, a totals mismatch, scanned PDFs, a column-based service invoice, the correction of a missing reference, and how the history records the result.
