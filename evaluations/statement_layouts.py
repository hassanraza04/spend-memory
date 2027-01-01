"""Draw made-up bank statements in many layouts, with the ledger they contain.

No layout copies a real bank's document or data. Each one combines features that
real statements use: column names, date and number formats, wrapping and scanning.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from io import BytesIO

import fitz
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

_MERCHANTS = (
    "CARREFOUR HYPERMARKET", "SHELL STATION 114", "TOTAL PARCO PUMP", "NETFLIX.COM",
    "CITY PHARMACY", "K ELECTRIC BILL", "UBER TRIP", "AMAZON MKTPLACE", "GYM MEMBERSHIP",
    "BOOKSHOP 24", "HOME RENT", "WATER AND POWER",
)  # fmt: skip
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
    newest_first: bool = False
    header_every_page: bool = True
    date_once_per_day: bool = False
    wrap: str = "none"  # none, below or centered
    grid: bool = False
    opening_row: str | None = None
    closing_rows: tuple[str, ...] = ()
    footer: str | None = "Page {page} of {pages}"
    wide: bool = False
    size: float = 9
    row_height: float = 20
    rows_per_page: int = 14
    count: int = 26
    upper_dates: bool = False
    seed: int = 1
    opening_minor: int = 2_500_000
    extra: dict[str, Callable[[Entry, int], str]] = field(default_factory=dict)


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
        minor = rng.randint(3 * scale, (4_000 if income else 900) * scale)
        if layout.decimals == 3:
            minor = minor // 5 * 5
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
    previous: date | None = None
    for page_index, page in enumerate(pages):
        y = height - 45
        canvas.setFont("Helvetica", layout.size)
        for text in layout.preamble if page_index == 0 else layout.preamble[:1]:
            canvas.drawString(40, y, text)
            y -= 14
        y -= 12
        if page_index == 0 or layout.header_every_page:
            canvas.setFont("Helvetica-Bold", layout.size)
            lines = max(col.title.count("\n") + 1 for col in layout.columns)
            for col in layout.columns:
                for line_index, title in enumerate(col.title.split("\n")):
                    _draw(
                        canvas, title, col.x, y - line_index * 11,
                        col.title_align or col.align, layout.size,
                    )  # fmt: skip
            y -= 11 * (lines - 1)
            canvas.setFont("Helvetica", layout.size)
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
                canvas.line(36, y - 6, width - 36, y - 6)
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
    noise: int = 0, turn: int = 0, quality: int = 75, seed: int = 7,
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
