# Verification log

The checked-in files are synthetic. Ground truth comes from the values used to generate each file in [samples/generate.py](../samples/generate.py). The [HTTP runner](../tests/verify.py) uploads real files through the same API route used by the browser and asserts the review status and relevant value or warning. The [observed output](verification-output.jsonl) contains the extracted values, item rows, review reasons and source modes. Run with a fresh registry so the first submission starts clean.

| Test | Expected and observed | What the tool got wrong or could not resolve | How it was checked |
| --- | --- | --- | --- |
| 01 Clean text PDF | Ready for clerk check; all eight fields and both item rows match | None observed on this sample | Compared the fields and both rows with the values used to generate the PDF. |
| 01 Exact re-upload | Held with exact-file warning | Registry sees that it was uploaded; payment status is unknown | Resubmitted the same bytes and checked the exact-file warning. |
| 02 Re-exported duplicate | Held despite different bytes, vendor punctuation and invoice-number formatting | Matching names and numbers establish a possible duplicate only | Submitted after 01. Checked that the identity warning appeared and differed from the exact-file warning. |
| 03 Incorrect total | Held; stated 115.00 remains visible, expected 110.00 | The tool leaves the source amount for the clerk to resolve | Compared 100.00 subtotal + 10.00 tax with the stated 115.00. Checked that the app displayed the 5.00 difference. |
| 04 Missing invoice number and ambiguous date | Held for both reasons; no invented invoice number | The supplied date format is unsupported for automatic checks | Compared the missing value and 12/31/26 to the source and checked both flags. |
| 05 Wrapped description | Held for an unparsed item-table line; numeric amounts still match | The second description becomes “roadside use”; its preceding words are lost | Compared the second extracted description with the original and checked the unparsed-line warning. |
| 06 Raster-only PDF | OCR extracted eight fields and two rows; held for clerk verification | None observed on this clean scan, but OCR is still treated as provisional | Checked the OCR source in the response and compared all fields/rows against the scan's generation values. |
| 07 Blurry JPEG | Held; every header field was missing and no items were returned in this run | The scan was too degraded for useful extraction | Compared the response with the original invoice used to make the JPEG. Checked the review decision. |
| 08 Two-page PDF | Ready for clerk check; one item on each source page | None observed when page two repeats the table header | Checked both item rows and page numbers. |
| 09 Column-based service invoice | Extracted vendor, invoice number, dates, monetary totals and the multi-line service row. Held for missing explicit currency. | The dollar symbol alone does not identify currency. | Asserted each expected field, the full service description, and the currency warning. |
| 10 Commercial invoice with reordered columns | Ready for clerk check. SKU column ignored, two rows mapped by headings, USD read from an amount, dates normalized. | None observed. | Checked the extracted values and both item rows against the fixture. |
| 11 Stacked labels and quantity-first table | Ready for clerk check. Number, currency and dates taken from the row beneath the labels. | None observed. | Checked dates, currency and the quantity-first row. |
| 12 EUR and ambiguous issue date | Held for unsupported workflow currency and ambiguous issue date. Amounts, tax and the item row were extracted. | Month and day cannot be determined from 04/05/2026 without a locale. | Asserted EUR, original date, line item and both hold reasons. |
| 13 Conflicting line-item currency | Held even though the arithmetic matched. The item was in EUR and the invoice says USD. | The discrepancy requires a clerk decision. | Asserted USD, the item row, and the currency conflict warning. |
| 14 Unlabelled vendor letterhead | Suggested the supplier from the top of the page and held for confirmation. The buyer company was ignored. | A letterhead suggestion cannot establish supplier identity or establish a vendor-based duplicate key. | Asserted the proposed supplier, invoice reference, source label and both review safeguards. |
| 15 Correction reveals a duplicate | The reference appears under an unfamiliar label. The clerk enters NB-2026-041, and the app matches the original approved invoice. | The first extraction missed the number; the corrected upload is still held. | Asserted the matching filename and approved status, no approval token, and one updated history row with a before/after audit entry. |
| 16 Correction resolves a unique invoice | The clerk enters the reference shown on the PDF. Checks pass and the clerk can mark it approved. | The first extraction missed the reference. | Asserted approval after correction and the updated history row. |
| Invalid file with PDF filename | HTTP 422 and a readable error | None observed | Sent plain text with a PDF filename to check that content is validated. |

### Independently authored PDFs

These tests used the original PDF files over the same upload API. They were checked against the printed invoice and, where available, the publisher's answer key. The source PDFs are separate from the bundled synthetic fixtures.

| Source | First-pass finding | Retest |
| --- | --- | --- |
| [ExamplePDF fictional invoice](https://examplepdf.com/assets/pdf/examples/invoice-sample.pdf) | Four line items and totals were found. The separated invoice number, two dates on one line, and unlabelled vendor were missed. | Extracted the vendor suggestion, invoice number, dates, four items and USD 158.75 total. Held for vendor verification. |
| [Filedone CC0 specimen invoice](https://filedone.ai/sample-files/sample-invoice-pdf) | Six line items were found. The vendor and GST label were missed. | Extracted the vendor suggestion, dates, invoice number, six items, GST and INR 17,348.36 total. Held for vendor verification and the non-USD workflow. |
| WordPress Sliced Invoices sample supplied separately | The earlier prototype missed the layout. | Extracted the vendor, invoice number, dates, totals and the service row. Held because the dollar sign leaves currency ambiguous. |

With those files available locally and the app running against a fresh registry:

```bash
python tests/verify_external.py examplepdf-invoice.pdf filedone-invoice.pdf wordpress-pdf-invoice-plugin-sample.pdf
```

I also ran the desktop browser upload flow with clean, duplicate, incorrect-total, scanned, blurry, wrapped-description and correction cases. I checked the review states and JSON export.

The optional local model was tested with a stub response. The tests cover evidence-backed suggestions, invented quotes, wrong pages, incorrect quantities, an unavailable endpoint, and the default mode that makes no model call. No live model or OCR accuracy claim is based on the stub.

Approval checks: uploaded a clean invoice and submitted its token with confirmation turned off (HTTP 400), tried an unknown token (404), confirmed the clean invoice (200 with a UTC timestamp), and repeated the approval (same timestamp). Exact and re-exported duplicates reported the prior local approval. No flagged upload returned an approval token. The browser walkthrough also confirmed the button starts disabled and becomes available only after checking the confirmation box.

Upload history checks: the approved invoice and its later duplicate appear as separate rows. The approved row preserves its timestamp; the held row shows its review reasons and has no approval timestamp. The API history omits approval tokens and document hashes. Browser checks exercised drag-and-drop, the approval and JSON export flow, status filtering, search, and a 390-pixel history viewport without page overflow.

Workflow regression checks: a repeated request identifier is rejected without logging a second event; a deliberate re-upload still goes through duplicate detection. An exact duplicate stays held after editing its number. Stale edits and corrections of approved originals are rejected. Sample PDFs one and eight returned one and two inline page images respectively. The browser walkthrough checks the preview page buttons, disables the completed review action, and verifies the correction flow and matching prior decision.

These samples measure behaviour for selected cases. They do not estimate a production accuracy rate. The wrapped item and blurry scan are two examples of why the tool exposes the document text and requires a clerk to review flagged invoices.
