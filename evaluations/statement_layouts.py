"""Draw made-up bank statements in many layouts, with the ledger they contain.

No layout copies a real bank's document or data. Each one combines features that
real statements use: column names, date and number formats, wrapping and scanning.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from io import BytesIO

import fitz
from PIL import Image, ImageChops, ImageFilter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

_MERCHANTS = (
    "CARREFOUR HYPERMARKET", "SHELL STATION 114", "TOTAL PARCO PUMP", "NETFLIX.COM",
    "CITY PHARMACY", "K ELECTRIC BILL", "UBER TRIP", "AMAZON MKTPLACE", "GYM MEMBERSHIP",
    "BOOKSHOP 24", "HOME RENT", "WATER AND POWER",
)  # fmt: skip
_CARD_MERCHANTS = {
    "SALARY TRANSFER": "PAYMENT THANK YOU",
    "CASH DEPOSIT BRANCH 12": "AUTOPAY RECEIVED",
}
_INCOME = ("SALARY TRANSFER", "REFUND AMAZON", "CASH DEPOSIT BRANCH 12")


@dataclass(frozen=True)
class Entry:
    posted: date
    description: str
    minor: int
    balance: int


@dataclass(frozen=True)
class Col:
    role: str
    title: str
    x: float
    align: str = "left"
    title_align: str | None = None
    title_x: float | None = None
    arabic: str = ""  # a second heading, or the only one when there is no title


@dataclass(frozen=True)
class Layout:
    name: str
    columns: tuple[Col, ...]
    currency: str
    date_format: str
    preamble: tuple[str, ...]
    money: Callable[[int], str] = lambda minor: f"{minor / 100:,.2f}"
    signed: Callable[[int, Callable[[int], str]], str] = (
        lambda minor, money: ("-" if minor < 0 else "") + money(abs(minor))
    )
    balance: Callable[[int, Callable[[int], str]], str] = (
        lambda minor, money: ("-" if minor < 0 else "") + money(abs(minor))
    )
    blank: str = ""
    decimals: int = 2
    whole_units: bool = False  # every amount is a round number, printed without cents
    newest_first: bool = False
    header_every_page: bool = True
    date_once_per_day: bool = False
    wrap: str = "none"  # none, below or centered
    grid: bool = False
    opening_row: str | None = None
    closing_rows: tuple[str, ...] = ()
    footer: str | None = "Page {page} of {pages}"
    dark_heading: bool = False  # white names on a filled band
    wide: bool = False
    size: float = 9
    row_height: float = 20
    rows_per_page: int = 14
    count: int = 26
    upper_dates: bool = False
    seed: int = 1
    opening_minor: int = 2_500_000
    font: str = "Helvetica"
    style: str = "table"  # table, sections or list
    extra: dict[str, Callable[[Entry, int], str]] = field(default_factory=dict)
    merchants: dict[str, str] = field(default_factory=dict)  # descriptions to replace


def ledger(layout: Layout) -> list[Entry]:
    rng = random.Random(layout.seed)
    posted = date(2025, 12, 17)
    scale = 10**layout.decimals
    balance = layout.opening_minor * scale // 100
    entries = []
    for _ in range(layout.count):
        posted += timedelta(days=rng.choice((0, 1, 1, 2, 3)))
        income = rng.random() < 0.2
        description = rng.choice(_INCOME if income else _MERCHANTS)
        description = layout.merchants.get(description, description)
        minor = rng.randint(3 * scale, (4_000 if income else 900) * scale)
        if layout.decimals == 3:
            minor = minor // 5 * 5
        if layout.whole_units:
            minor = minor // scale * scale
        minor = minor if income else -minor
        balance += minor
        entries.append(Entry(posted, description, minor, balance))
    return entries


def _format_date(layout: Layout, posted: date) -> str:
    text = posted.strftime(layout.date_format)
    return text.upper() if layout.upper_dates else text


def _cell(layout: Layout, col: Col, entry: Entry, number: int) -> str:
    money = layout.money
    if col.role == "date":
        return _format_date(layout, entry.posted)
    if col.role == "value_date":
        return _format_date(layout, entry.posted + timedelta(days=1))
    if col.role == "description":
        return entry.description
    if col.role == "debit":
        return money(-entry.minor) if entry.minor < 0 else layout.blank
    if col.role == "credit":
        return money(entry.minor) if entry.minor > 0 else layout.blank
    if col.role == "amount":
        return layout.signed(entry.minor, money)
    if col.role == "balance":
        return layout.balance(entry.balance, money)
    return layout.extra[col.role](entry, number)


def _draw(canvas: Canvas, text: str, x: float, y: float, align: str, size: float) -> None:
    width = stringWidth(text, canvas._fontname, size)
    offset = {"left": 0, "right": width, "center": width / 2}[align]
    canvas.drawString(x - offset, y, text)


def draw_statement(layout: Layout) -> bytes:
    if layout.style != "table":
        return _draw_without_one_table(layout)
    entries = ledger(layout)
    if layout.newest_first:
        entries = entries[::-1]
    output = BytesIO()
    width, height = landscape(A4) if layout.wide else A4
    canvas = Canvas(output, pagesize=(width, height))
    pages = [
        entries[start : start + layout.rows_per_page]
        for start in range(0, len(entries), layout.rows_per_page)
    ]
    number = 0
    arabic: list[tuple[int, Col, float]] = []
    previous: date | None = None
    for page_index, page in enumerate(pages):
        y = height - 45
        canvas.setFont(layout.font, layout.size)
        for text in layout.preamble if page_index == 0 else layout.preamble[:1]:
            canvas.drawString(40, y, text)
            y -= 14
        y -= 12
        if page_index == 0 or layout.header_every_page:
            canvas.setFont(layout.font.removesuffix("-Roman") + "-Bold", layout.size)
            lines = max(col.title.count("\n") + 1 for col in layout.columns)
            if layout.dark_heading:
                canvas.setFillGray(0.25)
                canvas.rect(36, y - 11 * (lines - 1) - 5, width - 72, 11 * lines + 7, fill=1, stroke=0)
                canvas.setFillGray(1)
            for col in layout.columns:
                for line_index, title in enumerate(col.title.split("\n")):
                    _draw(
                        canvas, title, col.x if col.title_x is None else col.title_x,
                        y - line_index * 11,
                        col.title_align or col.align, layout.size,
                    )  # fmt: skip
            y -= 11 * (lines - 1)
            canvas.setFillGray(0)
            canvas.setFont(layout.font, layout.size)
            if any(col.arabic for col in layout.columns):
                arabic += [
                    (page_index, col, height - y + (3 if any(c.title for c in layout.columns) else -9))
                    for col in layout.columns
                ]
                y -= 13
            canvas.line(36, y - 5, width - 36, y - 5)
        y -= layout.row_height
        if page_index == 0 and layout.opening_row:
            _draw_balance_row(canvas, layout, layout.opening_row, layout.opening_minor, y)
            y -= layout.row_height
        for entry in page:
            number += 1
            for col in layout.columns:
                text = _cell(layout, col, entry, number)
                if col.role == "date" and layout.date_once_per_day and entry.posted == previous:
                    text = ""
                if col.role == "description" and layout.wrap != "none":
                    parts = (text, f"REF {7000 + number} CARD XX{1000 + number}")
                    offsets = (0, -9) if layout.wrap == "below" else (4.5, -4.5)
                    for part, offset in zip(parts, offsets, strict=True):
                        _draw(canvas, part, col.x, y + offset, col.align, layout.size - 1)
                else:
                    _draw(canvas, text, col.x, y, col.align, layout.size)
            previous = entry.posted
            if layout.grid:
                rule = y - min(6, 0.3 * layout.row_height)
                canvas.line(36, rule, width - 36, rule)
            y -= layout.row_height
        if page_index == len(pages) - 1:
            for label in layout.closing_rows:
                _draw_balance_row(canvas, layout, label, ledger(layout)[-1].balance, y)
                y -= layout.row_height
        if layout.footer:
            canvas.drawString(
                40, 30, layout.footer.format(page=page_index + 1, pages=len(pages))
            )
        canvas.showPage()
        previous = None
    canvas.save()
    return _add_arabic(output.getvalue(), arabic, layout.size) if arabic else output.getvalue()


def _add_arabic(
    document: bytes, headings: list[tuple[int, Col, float]], size: float
) -> bytes:
    """Draw Arabic headings with MuPDF, because ReportLab cannot join the letters."""
    with fitz.open(stream=document, filetype="pdf") as pdf:
        for page, col, top in headings:
            if not col.arabic:
                continue
            left = col.x - {"left": 0, "right": 80, "center": 40}[col.align]
            pdf[page].insert_htmlbox(
                fitz.Rect(left, top, left + 80, top + 2 * size),
                f'<p style="font-size:{size}px;margin:0;text-align:{col.align}">{col.arabic}</p>',
            )
        return pdf.tobytes()


def _draw_without_one_table(layout: Layout) -> bytes:
    """Separate money in and money out tables, or an app-style list of cards."""
    output = BytesIO()
    canvas = Canvas(output, pagesize=A4)
    canvas.setFont(layout.font, layout.size)
    y = 800.0

    def write(*cells: tuple[float, str]) -> None:
        nonlocal y
        for x, text in cells:
            canvas.drawString(x, y, text)
        y -= 14
        if y < 50:
            canvas.showPage()
            canvas.setFont(layout.font, layout.size)
            y = 800.0

    for text in layout.preamble:
        write((40, text))
    entries = ledger(layout)
    if layout.style == "sections":
        for title, sign in (("DEPOSITS AND ADDITIONS", 1), ("WITHDRAWALS AND DEBITS", -1)):
            write((40, title))
            write((40, "DATE"), (110, "DESCRIPTION"), (480, "AMOUNT"))
            for entry in entries:
                if entry.minor * sign > 0:
                    write(
                        (40, _format_date(layout, entry.posted)),
                        (110, entry.description),
                        (480, layout.money(abs(entry.minor))),
                    )
    else:
        for entry in entries:
            write((40, entry.description), (480, layout.signed(entry.minor, layout.money)))
            write((40, _format_date(layout, entry.posted)), (480, "Completed"))
    canvas.save()
    return output.getvalue()


def _draw_balance_row(
    canvas: Canvas, layout: Layout, label: str, minor: int, y: float
) -> None:
    for col in layout.columns:
        if col.role == "description":
            _draw(canvas, label, col.x, y, col.align, layout.size)
        elif col.role == "balance":
            _draw(canvas, layout.balance(minor, layout.money), col.x, y, col.align, layout.size)


def scan(
    document: bytes, *, dpi: int = 200, tilt: float = 0.0, blur: float = 0.0,
    noise: int = 0, turn: int = 0, quality: int = 75, seed: int = 7, shadow: float = 0.0,
) -> bytes:  # fmt: skip
    """Replace each page with a picture of itself, as a scanner or phone would."""
    generator = random.Random(seed)
    output = fitz.open()
    with fitz.open(stream=document, filetype="pdf") as source:
        for page in source:
            pixmap = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
            image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
            if tilt:
                image = image.rotate(tilt, expand=True, fillcolor=255, resample=Image.BICUBIC)
            if shadow:
                shade = Image.linear_gradient("L").rotate(90).resize(image.size)
                shade = shade.point(lambda value: round(255 - shadow * value))
                image = ImageChops.multiply(image, shade)
            if blur:
                image = image.filter(ImageFilter.GaussianBlur(blur))
            if noise:
                speckle = Image.frombytes("L", image.size, generator.randbytes(image.width * image.height))
                image = Image.blend(image, speckle, noise / 100)
            if turn:
                image = image.rotate(turn, expand=True)
            encoded = BytesIO()
            image.save(encoded, "JPEG", quality=quality)
            target = output.new_page(
                width=image.width * 72 / dpi, height=image.height * 72 / dpi
            )
            target.insert_image(target.rect, stream=encoded.getvalue())
    return output.tobytes()


def _european(minor: int) -> str:
    return f"{minor / 100:,.2f}".translate(str.maketrans(",.", ".,"))


def _indian(minor: int) -> str:
    whole, cents = divmod(minor, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*groups, tail]) + f".{cents:02d}"


DEVELOPMENT_LAYOUTS: tuple[Layout, ...] = (
    Layout(
        "debit credit balance",
        (Col("date", "DATE", 40), Col("description", "PARTICULARS", 120),
         Col("debit", "DEBIT", 380, "right"), Col("credit", "CREDIT", 460, "right"),
         Col("balance", "BALANCE", 550, "right")),
        "PKR", "%d-%b-%Y",
        ("Account Statement", "Account No: 0012-345678-01", "Currency: PKR"),
        blank="-", opening_row="Opening Balance", wrap="below", row_height=26,
    ),
    Layout(
        "value date with dr cr balance",
        (Col("date", "Transaction\nDate", 40), Col("value_date", "Value\nDate", 105),
         Col("description", "Description", 170), Col("debit", "Debits", 400, "right"),
         Col("credit", "Credits", 480, "right"), Col("balance", "Balance", 565, "right")),
        "AED", "%d/%m/%Y",
        ("Statement of Account", "IBAN: AE070331234567890123456", "From 15/12/2025 To 31/01/2026"),
        balance=lambda minor, money: money(abs(minor)) + (" Cr" if minor >= 0 else " Dr"),
        size=8, grid=True, closing_rows=("Closing Balance",),
    ),
    Layout(
        "paid out paid in, date once a day",
        (Col("date", "Date", 40), Col("description", "Payment type and details", 110),
         Col("debit", "Paid out", 390, "right"), Col("credit", "Paid in", 470, "right"),
         Col("balance", "Balance", 555, "right")),
        "GBP", "%d %b %y",
        ("Your Current Account Statement", "Sort code 40-00-01 Account number 12345678",
         "15 December 2025 to 31 January 2026"),
        date_once_per_day=True, opening_row="BALANCE BROUGHT FORWARD",
        closing_rows=("BALANCE CARRIED FORWARD",),
    ),
    Layout(
        "signed amount, no year",
        (Col("date", "DATE", 40), Col("description", "DESCRIPTION", 100),
         Col("amount", "AMOUNT", 470, "right"), Col("balance", "BALANCE", 560, "right")),
        "USD", "%m/%d",
        ("CHECKING SUMMARY", "December 15, 2025 through January 31, 2026",
         "Account Number: 000000123456789", "All amounts in USD"),
    ),
    Layout(
        "withdrawal deposit, lakh grouping",
        (Col("date", "Date", 40), Col("description", "Narration", 100),
         Col("ref", "Chq./Ref.No.", 290), Col("value_date", "Value Dt", 375),
         Col("debit", "Withdrawal Amt.", 520, "right"), Col("credit", "Deposit Amt.", 630, "right"),
         Col("balance", "Closing Balance", 760, "right")),
        "INR", "%d/%m/%y",
        ("Statement of account", "Account No : 50100012345678", "IFSC : ABCD0001234"),
        money=_indian, wide=True, opening_minor=45_000_000,
        extra={"ref": lambda entry, number: f"0000{532211 + number}"},
    ),
    Layout(
        "decimal comma, newest first",
        (Col("date", "Date", 40), Col("description", "Details", 130),
         Col("amount", "Amount EUR", 470, "right"), Col("balance", "Balance EUR", 560, "right")),
        "EUR", "%d.%m.%Y", ("Account movements", "IBAN DE89370400440532013000"),
        money=_european, newest_first=True,
    ),
    Layout(
        "one amount with dr cr column",
        (Col("serial", "S.No", 40), Col("date", "Txn Date", 75),
         Col("description", "Transaction Remarks", 150), Col("amount", "Amount (INR)", 440, "right"),
         Col("kind", "Dr/Cr", 455), Col("balance", "Balance (INR)", 560, "right")),
        "INR", "%d-%m-%Y", ("Detailed statement", "A/C No. 123401234567"),
        signed=lambda minor, money: money(abs(minor)), newest_first=True,
        extra={"serial": lambda entry, number: str(number),
               "kind": lambda entry, number: "DR" if entry.minor < 0 else "CR"},
    ),
    Layout(
        "credit card, credits marked CR",
        (Col("date", "Transaction Date", 40), Col("posting", "Posting Date", 130),
         Col("description", "Description", 220), Col("amount", "Amount (AED)", 540, "right")),
        "AED", "%d %b %Y",
        ("Credit Card Statement", "Card Number 4444 XXXX XXXX 1234",
         "Minimum Payment Due 150.00", "Credit Limit 20,000.00"),
        signed=lambda minor, money: money(abs(minor)) + (" CR" if minor > 0 else ""),
        extra={"posting": lambda entry, number: entry.posted.strftime("%d %b %Y")},
    ),
    Layout(
        "three decimals",
        (Col("date", "Date", 40), Col("description", "Description", 120),
         Col("debit", "Debit", 380, "right"), Col("credit", "Credit", 460, "right"),
         Col("balance", "Balance", 550, "right")),
        "KWD", "%d/%m/%Y", ("Account Statement", "IBAN KW81CBKU0000000000001234560101"),
        money=lambda minor: f"{minor / 1000:,.3f}", decimals=3,
    ),
    Layout(
        "centred rows, header on first page only",
        (Col("date", "Date", 40), Col("description", "Description", 130),
         Col("debit", "Money out", 370, "center"), Col("credit", "Money in", 450, "center"),
         Col("balance", "Running balance", 535, "center")),
        "PKR", "%b %d, %Y", ("Wallet statement", "Account number 03001234567", "Karachi, Pakistan"),
        header_every_page=False, wrap="centered", row_height=26,
    ),
    Layout(
        "brackets for money out",
        (Col("date", "Posting Date", 40), Col("description", "Transaction Details", 130),
         Col("amount", "Transaction Amount", 455, "right"), Col("balance", "Running Balance", 555, "right")),
        "SAR", "%Y-%m-%d", ("Statement", "Currency: SAR", "Account No. 1234567890"),
        signed=lambda minor, money: f"({money(-minor)})" if minor < 0 else money(minor),
    ),
    Layout(
        "unsigned amount, direction from balance",
        (Col("date", "Date", 40), Col("description", "Description", 120),
         Col("amount", "Amount", 450, "right"), Col("balance", "Balance", 550, "right")),
        "AED", "%d-%m-%Y", ("Account statement", "Currency: AED", "Account No 1012345678901"),
        signed=lambda minor, money: money(abs(minor)), opening_row="Opening Balance",
    ),
)  # fmt: skip

# Written after the reader first worked. Its failures here led to fixes.
SECOND_LAYOUTS: tuple[Layout, ...] = (
    Layout(
        "typewriter font, trailing minus",
        (Col("date", "DATE", 40), Col("description", "TRANSACTION DETAILS", 110),
         Col("amount", "AMOUNT", 440, "right"), Col("balance", "BALANCE", 545, "right")),
        "PKR", "%d%b%y", ("STATEMENT OF ACCOUNT", "A/C NO 0101-2345-678901", "CURRENCY PKR"),
        signed=lambda minor, money: money(abs(minor)) + ("-" if minor < 0 else " "),
        font="Courier", upper_dates=True, size=8,
    ),
    Layout(
        "currency printed in every cell",
        (Col("date", "Date", 40), Col("description", "Description", 120),
         Col("debit", "Money Out", 330), Col("credit", "Money In", 410), Col("balance", "Balance", 490)),
        "AED", "%d %B %Y", ("Monthly statement", "Account number 9876543210"),
        money=lambda minor: f"AED {minor / 100:,.2f}", size=8,
    ),
    Layout(
        "numbers before the description",
        (Col("date", "Entry Date", 40), Col("debit", "Debit", 170, "right"),
         Col("credit", "Credit", 250, "right"), Col("balance", "Ledger Balance", 340, "right"),
         Col("description", "Narrative", 370)),
        "QAR", "%d/%m/%Y", ("Account activity", "IBAN QA58DOHB00001234567890ABCDEFG"), blank="0.00",
    ),
    Layout(
        "signs in the column names",
        (Col("date", "Booking Date", 40), Col("description", "Details", 130),
         Col("debit", "Debit (-)", 380, "right"), Col("credit", "Credit (+)", 460, "right"),
         Col("balance", "Balance (=)", 550, "right")),
        "CHF", "%d.%m.%y", ("Account statement", "IBAN CH9300762011623852957"),
        money=lambda minor: f"{minor / 100:,.2f}".replace(",", "'"),
    ),
    Layout(
        "three line column names",
        (Col("date", "Date\nof\nEntry", 40), Col("ref", "Cheque\nNumber", 100),
         Col("description", "Particulars", 165), Col("debit", "Amount\nWithdrawn", 390, "right"),
         Col("credit", "Amount\nDeposited", 470, "right"), Col("balance", "Available\nBalance", 555, "right")),
        "BDT", "%d-%b-%y", ("Statement", "Account Number: 1234567890123", "Currency: BDT"),
        extra={"ref": lambda entry, number: str(900100 + number) if number % 3 == 0 else ""},
    ),
    Layout(
        "small crowded columns",
        (Col("date", "Date", 30), Col("value_date", "Value Date", 75),
         Col("description", "Description", 122), Col("ref", "Ref No", 260),
         Col("debit", "Debit", 385, "right"), Col("credit", "Credit", 433, "right"),
         Col("balance", "Balance", 490, "right")),
        "PKR", "%d/%m/%y", ("Account Statement", "Account No 00427901234503", "Karachi Pakistan"),
        size=6.5, row_height=11, rows_per_page=40, count=60, grid=True, opening_minor=98_765_432,
        extra={"ref": lambda entry, number: f"FT26{100200 + number}"},
    ),
    Layout(
        "card with foreign amounts",
        (Col("date", "Trans Date", 40), Col("posting", "Post Date", 105),
         Col("description", "Merchant", 170), Col("foreign", "Foreign Amount", 420, "right"),
         Col("amount", "Amount in AED", 540, "right")),
        "AED", "%d/%m/%Y", ("Card statement", "Card No. 5555 XXXX XXXX 9876", "Total payment due 2,110.45"),
        signed=lambda minor, money: money(abs(minor)) + ("CR" if minor > 0 else ""),
        extra={"posting": lambda entry, number: entry.posted.strftime("%d/%m/%Y"),
               "foreign": lambda entry, number: "USD 12.50" if number % 4 == 0 else ""},
    ),
    Layout(
        "weekday dates, newest first",
        (Col("date", "Date", 40), Col("description", "Transaction", 160),
         Col("amount", "Amount", 450, "right"), Col("balance", "Balance", 550, "right")),
        "GBP", "%a %d %b %Y", ("Recent transactions", "Sort code 20-00-00 Account no. 87654321"),
        money=lambda minor: f"£{minor / 100:,.2f}", newest_first=True,
    ),
    Layout(
        "no column names, balance proves the layout",
        (Col("date", "", 40), Col("description", "", 130), Col("amount", "", 450, "right"),
         Col("balance", "", 550, "right")),
        "SAR", "%Y/%m/%d", ("Statement", "Account 608010167519", "IBAN SA0380000000608010167519"),
    ),
    Layout(
        "unfamiliar column names",
        (Col("date", "When", 40), Col("description", "What", 130), Col("debit", "Gone", 380, "right"),
         Col("credit", "Came", 460, "right"), Col("balance", "Left", 550, "right")),
        "OMR", "%d %b %Y", ("Statement", "Currency: OMR", "Account No 0313000123450012"),
        money=lambda minor: f"{minor / 1000:,.3f}", decimals=3,
    ),
    Layout(
        "separate money in and money out tables",
        (), "USD", "%m/%d/%Y", ("CHECKING STATEMENT", "Account Number 000123456789", "All amounts in USD"),
        style="sections",
    ),
    Layout(
        "app list without a table",
        (), "PKR", "%d %b %Y", ("Wallet history", "Account 03001234567", "Currency: PKR"), style="list",
    ),
)  # fmt: skip

# Written third. Its failures also led to fixes.
THIRD_LAYOUTS: tuple[Layout, ...] = (
    Layout(
        "units under the names",
        (Col("serial", "Sr.\nNo.", 40), Col("date", "Txn.\nDate", 70),
         Col("description", "Narration", 145), Col("credit", "Deposits\n(Rs.)", 385, "right"),
         Col("debit", "Withdrawals\n(Rs.)", 470, "right"), Col("balance", "Balance\n(Rs.)", 555, "right")),
        "PKR", "%d-%b-%Y", ("STATEMENT OF ACCOUNT", "A/C # 1234-5678-9012", "Lahore, Pakistan"),
        font="Times-Roman", size=10, extra={"serial": lambda entry, number: str(number)}, grid=True,
    ),
    Layout(
        "spaces between thousands",
        (Col("date", "Booking date", 40), Col("description", "Text", 130),
         Col("amount", "Amount SEK", 440, "right"), Col("balance", "Balance SEK", 550, "right")),
        "SEK", "%Y-%m-%d", ("Account transactions", "IBAN SE4550000000058398257466"),
        money=lambda minor: f"{minor / 100:,.2f}".replace(",", " ").replace(".", ","),
    ),
    Layout(
        "no decimals",
        (Col("date", "Date", 40), Col("description", "Description", 130),
         Col("debit", "Payments", 380, "right"), Col("credit", "Deposits", 460, "right"),
         Col("balance", "Balance", 550, "right")),
        "JPY", "%Y/%m/%d", ("Ordinary deposit account", "Account No. 1234567", "Currency: JPY"),
        money=lambda minor: f"{minor:,}", decimals=0, opening_minor=250_000_00,
    ),
    Layout(
        "abbreviated names, wrapped text, ruled",
        (Col("date", "Tran Date", 40), Col("value_date", "Val Date", 105),
         Col("description", "Tran Particulars", 170), Col("debit", "Dr Amt", 400, "right"),
         Col("credit", "Cr Amt", 475, "right"), Col("balance", "Bal", 560, "right")),
        "LKR", "%d.%m.%Y", ("A/C statement", "Account: 0089 1234 5678", "Ccy: LKR"),
        balance=lambda minor, money: money(abs(minor)) + "Cr", wrap="below", row_height=26, grid=True,
    ),
    Layout(
        "month and day beside value date",
        (Col("date", "Posted", 40), Col("value_date", "Effective", 90),
         Col("description", "Transaction Description", 150), Col("credit", "Additions", 390, "right"),
         Col("debit", "Subtractions", 470, "right"), Col("balance", "Balance", 555, "right")),
        "USD", "%b %d", ("Everyday Checking", "Statement period 12/15/2025 - 01/31/2026", "Account ending in 4321 USD"),
    ),
    Layout(
        "wide page, two dates and a branch",
        (Col("date", "TRANSACTION DATE", 40), Col("value_date", "VALUE DATE", 150),
         Col("branch", "BRANCH", 230), Col("description", "TRANSACTION DETAILS", 300),
         Col("debit", "DEBIT AMOUNT", 590, "right"), Col("credit", "CREDIT AMOUNT", 695, "right"),
         Col("balance", "RUNNING BALANCE", 800, "right")),
        "AED", "%d/%m/%Y", ("E-STATEMENT", "ACCOUNT NUMBER 101-234567-001 CURRENCY AED"),
        wide=True, newest_first=True, extra={"branch": lambda entry, number: f"0{number % 7 + 101}"},
    ),
    Layout(
        "card with charges and payments columns",
        (Col("date", "Date", 40), Col("description", "Details of transaction", 120),
         Col("debit", "Charges", 450, "right"), Col("credit", "Payments", 550, "right")),
        "SGD", "%d %b", ("Credit card statement", "Statement date 31 Jan 2026", "Card number 4111 XXXX XXXX 1111", "Currency SGD"),
    ),
    Layout(
        "centred numbers and no repeated names",
        (Col("date", "Date & Time", 40), Col("description", "Merchant Name", 150),
         Col("kind", "Type", 300), Col("amount", "Amount (PKR)", 430, "center"),
         Col("balance", "Closing Balance (PKR)", 530, "center")),
        "PKR", "%d %b %Y 14:05", ("Digital account", "Account No: 03451234567"),
        signed=lambda minor, money: money(abs(minor)), header_every_page=False, size=8,
        extra={"kind": lambda entry, number: "Debit" if entry.minor < 0 else "Credit"},
    ),
)  # fmt: skip


def _whole(minor: int) -> str:
    return f"{minor // 100:,}"


# Column names and order as publicly described for banks in Pakistan and the UAE: the
# extra columns come from a guide by Allied Bank, and the Arabic ones from write-ups on
# reading UAE statements. The page design, the names and the figures are made up.
REGIONAL_LAYOUTS: tuple[Layout, ...] = (
    Layout(
        "channel and beneficiary columns, whole rupees",
        (Col("date", "Posting\nDate", 30), Col("value_date", "Value\nDate", 95),
         Col("description", "Particulars", 160), Col("channel", "EFT Type /\nChannel", 300),
         Col("name", "Originator /\nBeneficiary Name", 385), Col("bank", "Originator /\nBeneficiary Bank", 485),
         Col("debit", "Debit (Dr)", 650, "right"), Col("credit", "Credit (Cr)", 720, "right"),
         Col("balance", "Balance", 800, "right")),
        "PKR", "%d-%b-%Y",
        ("Statement of Account", "Account No: 0010012345670018  Currency: PKR",
         "Statement period 15 December 2025 to 15 February 2026"),
        money=_whole, whole_units=True, wide=True, size=8, opening_row="Opening Balance",
        closing_rows=("Closing Balance",),
        extra={"channel": lambda entry, number: ("1LINK IBFT", "POS", "RAAST", "ATM")[number % 4],
               "name": lambda entry, number: ("M IMRAN", "", "SANA TRADERS", "")[number % 4],
               "bank": lambda entry, number: ("OTHER BANK", "", "HBL", "")[number % 4]},
    ),
    Layout(
        "names in English above Arabic",
        (Col("date", "Posting Date", 40, arabic="تاريخ القيد"), Col("value_date", "Value Date", 110, arabic="تاريخ القيمة"),
         Col("description", "Description", 180, arabic="الوصف"),
         Col("debit", "Debit (AED)", 400, "right", arabic="مدين"), Col("credit", "Credit (AED)", 475, "right", arabic="دائن"),
         Col("balance", "Balance (AED)", 560, "right", arabic="الرصيد")),
        "AED", "%d/%m/%Y", ("Account Statement", "IBAN AE070331234567890123456", "Statement period 15/12/2025 to 15/02/2026"),
        wrap="below", row_height=26, size=8, grid=True,
    ),
    Layout(
        "mirrored columns with names in English and Arabic",
        (Col("balance", "Balance", 110, "right", arabic="الرصيد"), Col("credit", "Credit", 190, "right", arabic="دائن"),
         Col("debit", "Debit", 270, "right", arabic="مدين"), Col("description", "Description", 300, arabic="البيان"),
         Col("date", "Date", 500, arabic="التاريخ")),
        "AED", "%d/%m/%Y", ("Statement of Account", "Account No 1012345678901", "Currency: AED"),
    ),
    Layout(
        "names in Arabic only",
        (Col("date", "", 40, arabic="التاريخ"), Col("description", "", 130, arabic="البيان"),
         Col("debit", "", 380, "right", arabic="مدين"), Col("credit", "", 460, "right", arabic="دائن"),
         Col("balance", "", 555, "right", arabic="الرصيد")),
        "AED", "%d/%m/%Y", ("Statement of Account", "Account No 1012345678901", "Currency: AED"),
    ),
    Layout(
        "card with a foreign amount and Arabic names",
        (Col("date", "Transaction Date", 40, arabic="تاريخ المعاملة"), Col("posting", "Posting Date", 125, arabic="تاريخ القيد"),
         Col("description", "Description", 200, arabic="الوصف"),
         Col("foreign", "Foreign Currency\nAmount", 430, "right"), Col("amount", "Amount (AED)", 550, "right", arabic="المبلغ")),
        "AED", "%d/%m/%Y",
        ("Credit Card Statement", "Card Number 4444 XXXX XXXX 1234", "Minimum Payment Due 150.00", "Statement Date 15/02/2026"),
        signed=lambda minor, money: money(abs(minor)) + (" CR" if minor > 0 else ""), merchants=_CARD_MERCHANTS,
        extra={"posting": lambda entry, number: (entry.posted + timedelta(days=1)).strftime("%d/%m/%Y"),
               "foreign": lambda entry, number: "USD 12.50" if number % 4 == 0 else ""},
    ),
    Layout(
        "branch code and cheque number, balance marked Cr",
        (Col("date", "Date", 40), Col("branch", "Br. Code", 100), Col("description", "Transaction Particulars", 150),
         Col("ref", "Chq/Inst No", 320), Col("debit", "Debit", 430, "right"), Col("credit", "Credit", 490, "right"),
         Col("balance", "Balance", 565, "right")),
        "PKR", "%d/%m/%Y", ("ACCOUNT STATEMENT", "IBAN PK36SCBL0000001123456702", "From 15/12/2025 To 15/02/2026"),
        balance=lambda minor, money: money(abs(minor)) + (" Cr" if minor >= 0 else " Dr"), size=7.5,
        row_height=15, rows_per_page=40, count=50, opening_row="B/F", font="Times-Roman",
        extra={"branch": lambda entry, number: f"0{number % 7 + 101}",
               "ref": lambda entry, number: str(44810000 + number) if number % 5 == 0 else ""},
    ),
)  # fmt: skip


_DATE_FORMATS = (
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y", "%d-%b-%Y", "%d-%b-%y", "%d %b %Y",
    "%d %B %Y", "%Y-%m-%d", "%Y/%m/%d", "%b %d, %Y", "%d%b%Y", "%a %d %b %Y", "%d %b", "%m/%d/%Y",
)  # fmt: skip
_COLUMN_NAMES = {
    "date": ("Date", "Transaction Date", "Txn Date", "Posting Date", "DATE", "Tran Date",
             "Booking Date", "Trans. Date", "Entry Date", "Post Date"),
    "value_date": ("Value Date", "VALUE DATE", "Val Date", "Effective Date"),
    "description": ("Description", "Particulars", "Narration", "Details", "Transaction Details",
                    "DESCRIPTION", "Remarks", "Transaction Description", "PARTICULARS", "Narrative"),
    "debit": ("Debit", "Withdrawals", "Paid out", "Money Out", "DEBIT", "Dr", "Debit Amount",
              "Withdrawal Amt.", "Debits", "Payments"),
    "credit": ("Credit", "Deposits", "Paid in", "Money In", "CREDIT", "Cr", "Credit Amount",
               "Deposit Amt.", "Credits", "Receipts"),
    "amount": ("Amount", "AMOUNT", "Transaction Amount", "Amt", "Net Amount"),
    "balance": ("Balance", "BALANCE", "Running Balance", "Closing Balance", "Available Balance",
                "Ledger Balance", "Bal."),
    "ref": ("Reference", "Ref No", "Cheque No", "Chq/Ref No.", "Transaction ID"),
}  # fmt: skip
_CURRENCY_LINES = {
    "AED": ("Currency: AED", "IBAN AE070331234567890123456", "All amounts in AED"),
    "PKR": ("Currency: PKR", "IBAN PK36SCBL0000001123456702", "Account Currency PKR"),
    "GBP": ("Currency: GBP", "Sort code 20-00-00", "IBAN GB29NWBK60161331926819"),
    "SAR": ("Currency: SAR", "IBAN SA0380000000608010167519"),
    "INR": ("Currency: INR", "IFSC ABCD0001234"),
    "EUR": ("Currency: EUR", "IBAN DE89370400440532013000"),
    "USD": ("Currency: USD", "All amounts in USD"),
}


KINDS = ("running balance", "no balance", "credit card", "currency not named")


def layout_of_kind(seed: int, kind: str) -> Layout:
    """Take away one thing that the reader could otherwise rely on."""
    layout = random_layout(seed)
    if kind == "running balance":
        return layout
    rng = random.Random(f"{kind}-{seed}")
    name = f"{kind} {seed}"
    if kind == "currency not named":
        dollars = rng.random() < 0.5
        money = layout.money
        return replace(
            layout,
            name=name,
            preamble=tuple(
                line for line in layout.preamble if line not in _CURRENCY_LINES[layout.currency]
            ),
            currency="USD" if dollars else layout.currency,
            money=(lambda minor: f"${Layout.money(minor)}") if dollars else money,
        )
    layout = replace(
        layout,
        name=name,
        columns=tuple(col for col in layout.columns if col.role != "balance"),
        opening_row=None,
        closing_rows=(),
    )
    if kind == "no balance":
        return layout
    convention = rng.choice(("credits marked CR", "payments printed with a minus", "two columns"))
    amounts = [col for col in layout.columns if col.role in {"debit", "credit", "amount", "kind"}]
    others = tuple(col for col in layout.columns if col not in amounts)
    first, last = amounts[0], amounts[-1]
    if convention == "two columns":
        placed = (
            replace(first, role="debit", title=rng.choice(("Charges", "Purchases", "Debits"))),
            Col("credit", rng.choice(("Payments", "Credits")), first.x + 75, first.align),
        )
    else:
        placed = (replace(first, role="amount", title=rng.choice(("Amount", "Transaction Amount"))),)
    signed = {
        "credits marked CR": lambda minor, show: show(abs(minor)) + (" CR" if minor > 0 else ""),
        "payments printed with a minus": lambda minor, show: ("-" if minor > 0 else "") + show(abs(minor)),
    }.get(convention, layout.signed)
    title = rng.choice(("Credit Card Statement", "Your credit card account", "Card statement"))
    return replace(
        layout,
        columns=(*others, *placed),
        signed=signed,
        preamble=(title, "Card Number 4444 XXXX XXXX 1234", *layout.preamble[2:]),
        wide=layout.wide or last.x > 430,
        merchants=_CARD_MERCHANTS,
    )


def random_layout(seed: int) -> Layout:
    """Combine independent choices into a layout that nobody designed."""
    rng = random.Random(f"layout-{seed}")
    currency = rng.choice(tuple(_CURRENCY_LINES))
    decimal_comma = currency == "EUR" and rng.random() < 0.7
    money = _european if decimal_comma else _indian if currency == "INR" else Layout.money
    date_format = rng.choice(_DATE_FORMATS[:-1] if currency != "USD" else _DATE_FORMATS)
    shape = rng.choice(("split", "split", "signed", "kind"))
    size = rng.choice((7, 8, 8, 9, 9, 10))
    font = rng.choice(("Helvetica", "Helvetica", "Times-Roman", "Courier"))
    wrap = rng.choice(("none", "none", "below", "centered"))

    amounts = ["debit", "credit"] if shape == "split" else ["amount"]
    if shape == "split" and rng.random() < 0.2:
        amounts.reverse()
    middle = ["description"] + (["ref"] if rng.random() < 0.3 else [])
    if rng.random() < 0.2:
        middle.reverse()
    roles = ["date"] + (["value_date"] if rng.random() < 0.35 else []) + middle + amounts
    if shape == "kind":
        roles.append("kind")
    roles.append("balance")

    sign = rng.choice(("minus", "trailing", "brackets", "marks"))
    signed = {
        "minus": lambda minor, show: ("-" if minor < 0 else "") + show(abs(minor)),
        "trailing": lambda minor, show: show(abs(minor)) + ("-" if minor < 0 else ""),
        "brackets": lambda minor, show: f"({show(-minor)})" if minor < 0 else show(minor),
        "marks": lambda minor, show: show(abs(minor)) + (" DR" if minor < 0 else " CR"),
    }[sign]
    if shape == "kind":
        signed = lambda minor, show: show(abs(minor))
    marked_balance = rng.random() < 0.25
    balance = (
        (lambda minor, show: show(abs(minor)) + (" CR" if minor >= 0 else " DR"))
        if marked_balance
        else Layout.balance
    )
    titles = {role: rng.choice(names) for role, names in _COLUMN_NAMES.items()}
    titles["kind"] = rng.choice(("Dr/Cr", "Type", "CR/DR"))
    numeric_align = rng.choice(("right", "right", "right", "left", "center"))
    title_align = rng.choice((numeric_align, numeric_align, "left"))

    sample = date(2025, 12, 28).strftime(date_format)
    widths = {
        "date": stringWidth(sample, font, size) + 4,
        "value_date": stringWidth(sample, font, size) + 4,
        "description": stringWidth("CARREFOUR HYPERMARKET X", font, size),
        "ref": stringWidth("FT26100200", font, size),
        "kind": stringWidth("DR", font, size),
        "balance": stringWidth("12,34,567.89 CR", font, size),
    } | dict.fromkeys(("debit", "credit", "amount"), stringWidth("(12,345.67) ", font, size))
    bold = font.removesuffix("-Roman") + "-Bold"
    for role in roles:
        words = titles[role].split()
        if len(words) > 1 and stringWidth(titles[role], bold, size) > widths[role]:
            titles[role] = f"{words[0]}\n{' '.join(words[1:])}"
        widths[role] = max(
            widths[role], *(stringWidth(line, bold, size) for line in titles[role].split("\n"))
        )
    wide = sum(widths[role] for role in roles) + 8 * len(roles) > A4[0] - 72
    room = (landscape(A4) if wide else A4)[0] - 72 - sum(widths[role] for role in roles)
    gap = max(6.0, min(30.0, room / len(roles)) * rng.uniform(0.6, 1.0))
    x = 36.0
    placed = []
    for role in roles:
        align = numeric_align if role in {"debit", "credit", "amount", "balance"} else "left"
        offset = {"left": 0, "right": widths[role], "center": widths[role] / 2}
        title = title_align if align != "left" else align
        placed.append(Col(role, titles[role], x + offset[align], align, title, x + offset[title]))
        x += widths[role] + gap

    short_year = date_format == "%d %b"
    period = "Statement period 15 Dec 2025 to 15 Feb 2026"
    return Layout(
        f"random {seed}",
        tuple(placed),
        currency,
        date_format,
        ("Account statement", f"Account No: {rng.randint(10**9, 10**12)}",
         rng.choice(_CURRENCY_LINES[currency]),
         *((period,) if short_year or rng.random() < 0.5 else ())),
        money=money, signed=signed, balance=balance,
        blank=rng.choice(("", "", "-", "0,00" if decimal_comma else "0.00")),
        newest_first=rng.random() < 0.25,
        header_every_page=rng.random() < 0.7,
        date_once_per_day=rng.random() < 0.1,
        wrap=wrap, grid=rng.random() < 0.35,
        opening_row=rng.choice((None, "Opening Balance", "Balance B/F", "BALANCE BROUGHT FORWARD")),
        closing_rows=rng.choice(((), ("Closing Balance",), ("Balance C/F", "Total"))),
        footer=rng.choice((None, "Page {page} of {pages}", "This is a computer generated statement")),
        wide=wide, size=size, font=font,
        row_height=(2.9 if wrap != "none" else rng.choice((1.7, 2.1, 2.5))) * size,
        rows_per_page=14, count=rng.randint(8, 24), upper_dates=rng.random() < 0.2, seed=seed,
        opening_minor=rng.randint(800_000, 90_000_000),
        extra={"ref": lambda entry, number: f"FT26{100200 + number}",
               "kind": lambda entry, number: "DR" if entry.minor < 0 else "CR"},
    )  # fmt: skip
