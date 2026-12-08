"""Create synthetic invoices only. Run after installing reportlab."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent

def make(path, *, vendor="Northbank Supply LLC", number="NB-2026-041",
         issued="2026-12-01", due="2026-12-31", total="110.00", rows=None,
         note=None, split=False):
    doc = canvas.Canvas(str(path), pagesize=letter, invariant=1)
    y = 720

    def line(value, size=14):
        nonlocal y
        doc.setFont("Courier", size)
        doc.drawString(55, y, value)
        y -= 27

    def table_header():
        line("Description                  Qty   Unit price     Amount")

    line("SUPPLIER INVOICE", 24)
    y -= 12
    line(f"Vendor: {vendor}")
    if number:
        line(f"Invoice Number: {number}")
    line(f"Invoice Date: {issued}")
    line(f"Due Date: {due}")
    line("Currency: USD")
    y -= 16
    table_header()
    for i, row in enumerate(rows or [
        "Traffic cones                  4        20.00      80.00",
        "Reflective tape                2        10.00      20.00",
    ]):
        if split and i == 1:
            doc.showPage()
            y = 720
            line("INVOICE CONTINUED", 22)
            table_header()
        line(row)
    y -= 12
    line("Subtotal: 100.00")
    line("Tax: 10.00")
    line(f"Total: {total}")
    if note:
        line(note)
    doc.save()

def make_service_invoice():
    """A synthetic column-based invoice with a stacked service description."""
    doc = canvas.Canvas(str(ROOT / "09-service-layout.pdf"), pagesize=letter, invariant=1)
    doc.setFont("Courier", 12)
    doc.drawString(72, 720, "Invoice")
    doc.drawString(300, 700, "Invoice Number     SV-0942")
    doc.drawString(72, 683, "From:")
    doc.drawString(72, 665, "Willow Web Studio")
    doc.drawString(300, 665, "Invoice Date       January 25, 2026")
    doc.drawString(300, 647, "Due Date           January 31, 2026")
    doc.drawString(300, 629, "Total Due          $93.50")
    doc.drawString(72, 565, "Hrs/Qty  Service              Rate/Price  Adjust   Sub Total")
    doc.drawString(72, 535, "1.00")
    doc.drawString(136, 526, "Website maintenance")
    doc.drawString(136, 509, "Monthly service")
    doc.drawString(300, 485, "$85.00      0.00%       $85.00")
    doc.drawString(340, 439, "Sub Total      $85.00")
    doc.drawString(340, 421, "Tax            $8.50")
    doc.drawString(340, 403, "Total          $93.50")
    doc.save()


def make_layout_examples():
    layouts = {
        "10-commercial-reordered.pdf": [
            "Commercial Invoice",
            "Sold by: Beacon Office Products",
            "Invoice Reference: BP-0042",
            "Date Issued: 25 January 2026",
            "Payment Due: 31/01/2026",
            "",
            "Product Name           SKU       Rate         Units        Line Total",
            "Paper cartons          PAP104    12.50        4            50.00",
            "Binder pack            BIN073    7.50         2            15.00",
            "",
            "Net Total    USD 65.00",
            "Sales Tax    USD 5.00",
            "Amount Due   USD 70.00",
        ],
        "11-stacked-labels.pdf": [
            "Billing document",
            "Bill From: Orchard Maintenance",
            "",
            "Document No.       Billing Date       Due On            Currency Code",
            "OM-0110            February 5 2026    27-Feb-2026       USD",
            "",
            "Quantity        Item Description             Unit Cost     Extended Amount",
            "3               Water meter inspection        32.00         96.00",
            "",
            "Total Before Tax: 96.00",
            "Tax: 0.00",
            "Total Payable: 96.00",
        ],
        "12-eur-ambiguous-date.pdf": [
            "Tax Invoice",
            "Seller Name: Riverbridge Services",
            "Invoice ID: RS-1203",
            "Issued On: 04/05/2026",
            "Due On: 25/05/2026",
            "",
            "Qty         Service Description        Unit Rate    Extension",
            "1           Monthly equipment lease    EUR 60.00    EUR 60.00",
            "",
            "Total Excluding Tax: EUR 60.00",
            "VAT (20%): EUR 12.00",
            "Balance Due: EUR 72.00",
        ],
        "13-conflicting-currencies.pdf": [
            "Invoice",
            "Vendor: Northlake Supply",
            "Invoice Number: NS-1310",
            "Invoice Date: 2026-02-11",
            "Due Date: 2026-03-01",
            "Currency: USD",
            "",
            "Item Description       Quantity       Unit Price       Amount",
            "Chair rental           2              EUR 20.00        EUR 40.00",
            "",
            "Subtotal: USD 40.00",
            "Tax: USD 0.00",
            "Total: USD 40.00",
        ],
        "14-letterhead.pdf": [
            "Silver Birch Hardware LLC",
            "Invoice #H-1400",
            "Issued On: 2026-02-05",
            "Pay By: 2026-02-26",
            "Currency Code: USD",
            "",
            "Bill To: Other Buyer Inc.",
            "",
            "Item Description       Qty             Unit Price       Line Total",
            "Workshop gloves        2               12.00            24.00",
            "Before Tax: 24.00",
            "Tax: 0.00",
            "Total Due: 24.00",
        ],
    }
    for name, lines in layouts.items():
        doc = canvas.Canvas(str(ROOT / name), pagesize=letter, invariant=1)
        doc.setFont("Courier", 11)
        for index, line in enumerate(lines):
            doc.drawString(49, 730 - 23 * index, line)
        doc.save()


def generate():
    make(ROOT / "01-clean.pdf")
    make(ROOT / "02-duplicate-reexport.pdf", vendor="Northbank Supply, LLC",
         number="nb 2026-041", note="Re-exported for the clerk.")
    make(ROOT / "03-total-mismatch.pdf", number="NB-2026-043", total="115.00")
    make(ROOT / "04-missing-number.pdf", number=None, due="12/31/26")
    make(ROOT / "05-wrapped-line.pdf", number="NB-2026-045", rows=[
        "Traffic cones                  4        20.00      80.00",
        "Reflective tape, weather-resistant for",
        "    roadside use               2        10.00      20.00",
    ])
    make(ROOT / "08-two-pages.pdf", number="NB-2026-048", split=True)
    make_service_invoice()
    make_layout_examples()
    make(ROOT / "15-correction-duplicate.pdf", number=None, note="Billing ref: NB-2026-041")
    make(ROOT / "16-correction-unique.pdf", vendor="Northlake Workwear", number=None,
         note="Billing ref: NW-2026-016")
    with TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        make(tmp / "original.pdf", vendor="Rivermill Equipment", number="RM-2026-046")
        subprocess.run(["pdftoppm", "-r", "175", "-singlefile", "-png",
                        str(tmp / "original.pdf"), str(tmp / "scan")], check=True)
        with Image.open(tmp / "scan.png") as image:
            # Raster-only PDF, so the app must render the page and use neural OCR.
            image.convert("RGB").save(ROOT / "06-scanned.pdf", "PDF", resolution=175)
        make(tmp / "blur.pdf", vendor="Cedar Freight", number="CF-2026-047")
        subprocess.run(["pdftoppm", "-r", "65", "-singlefile", "-png",
                        str(tmp / "blur.pdf"), str(tmp / "blur")], check=True)
        with Image.open(tmp / "blur.png") as image:
            image.convert("RGB").filter(ImageFilter.GaussianBlur(1.6)).save(ROOT / "07-blurry.jpg", quality=44)

if __name__ == "__main__":
    generate()
