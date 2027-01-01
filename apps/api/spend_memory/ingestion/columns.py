"""The column names banks use, mapped to what each column holds."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence

from spend_memory.ingestion.values import CURRENCIES, currency_from_token

DATE, VALUE_DATE, DESCRIPTION, REFERENCE, KIND = (
    "date",
    "value_date",
    "description",
    "reference",
    "kind",
)
DEBIT, CREDIT, AMOUNT, BALANCE = "debit", "credit", "amount", "balance"
CURRENCY, ACCOUNT, STATUS, IGNORED = "currency", "account", "status", "ignored"
NUMERIC = (DEBIT, CREDIT, AMOUNT, BALANCE)

# "Payments" means money out on an account and money in on a card, so its meaning
# is settled by the columns beside it.
PAYMENTS = "payments"
# A card prints the foreign amount beside the one it billed, and only the second counts.
BILLED, FOREIGN = "billed", "foreign"
# "Local" is the account's country on some banks and the shop's country on others.
LOCAL, LOCAL_CURRENCY = "local", "local_currency"
ACCOUNT_CURRENCY, ORIGINAL_CURRENCY = "account_currency", "original_currency"
# Amount columns that lost to a better one, or to one that is no better.
DISPLACED, RIVAL = "displaced", "rival"
OTHER_AMOUNTS = (DISPLACED, RIVAL, FOREIGN)
UNKNOWN = "unknown"

# Spellings are reduced to one form first, so each name is listed once.
_WORDS = {
    "amt": "amount", "amnt": "amount", "bal": "balance", "tran": "transaction",
    "trans": "transaction", "txn": "transaction", "trx": "transaction",
    "trn": "transaction", "transactions": "transaction", "dt": "date",
    "desc": "description", "descriptions": "description", "detail": "details",
    "particular": "particulars", "remark": "remarks", "chq": "cheque", "check": "cheque",
    "chk": "cheque", "cheques": "cheque", "checks": "cheque", "num": "number",
    "no": "number", "nr": "number", "ref": "reference", "val": "value",
    "debits": "debit", "credits": "credit", "withdrawals": "withdrawal",
    "withdrawl": "withdrawal", "wdl": "withdrawal", "deposits": "deposit",
    "dep": "deposit", "charges": "charge", "receipts": "receipt", "dr": "dr", "cr": "cr",
    "dor": "dr",  # how a scanned Dr can read
    "curr": "currency", "ccy": "currency", "acct": "account", "acc": "account",
    "sr": "serial", "sno": "serial", "posted": "posting", "post": "posting",
    "amounts": "amount", "lodgements": "lodgement", "fees": "fee",
}  # fmt: skip

_NAMES = {
    DATE: """date|transaction date|posting date|posting|booking date|booked|entry date|
        date of transaction|date of entry|transaction on|date posting|posting on|
        completed date|created on|process date|processing date|date and time|date time|
        transaction date and time|sale date|trade date|operation date""",
    VALUE_DATE: "value date|effective date|effective|started date|value",
    DESCRIPTION: """description|particulars|narration|narrative|details|transaction details|
        transaction description|transaction|remarks|memo|payee|merchant|merchant name|
        description of transaction|details of transaction|transaction particulars|
        payment details|payment type and details|transaction narration|name|counter party|
        counterparty|beneficiary|transaction remarks|description details|activity|text|
        transaction information|transaction text|transaction narrative|reference details""",
    REFERENCE: """reference|reference number|cheque|cheque number|cheque reference number|
        cheque reference|instrument number|instrument|inst number|transaction id|
        transaction number|transaction reference|doc number|document number|voucher number|
        serial number|serial|number|branch|branch code|branch name|reference cheque number|
        stan|tid|id|auth code|s number|code|transaction code""",
    KIND: """type|transaction type|dr cr|cr dr|debit credit|d c|c d|indicator|drcr|crdr|
        debit credit indicator|credit debit indicator|direction""",
    DEBIT: """debit|debit amount|withdrawal|withdrawal amount|paid out|money out|dr|
        dr amount|amount debited|debited|payments out|amount withdrawn|spent|
        debit transaction|outflow|withdrawn|charge|subtractions|amount out|out|paid|
        purchases|money sent|sent""",
    CREDIT: """credit|credit amount|deposit|deposit amount|paid in|money in|cr|cr amount|
        amount credited|credited|payments in|amount deposited|receipt|lodgement|
        credit transaction|inflow|deposited|additions|amount in|in|received|
        money received""",
    PAYMENTS: "payments|payment|payment amount",
    AMOUNT: "amount|transaction amount|net amount|gross amount|total amount",
    BILLED: """billing amount|billed amount|amount billed|amount in account currency|
        account currency amount|settlement amount|settled amount|charged amount""",
    LOCAL: "local amount|local currency amount|amount lcy|lcy amount",
    LOCAL_CURRENCY: "local currency",
    FOREIGN: """original amount|foreign amount|foreign currency amount|amount foreign|
        amount in foreign currency|original currency amount|
        amount fcy|fcy amount""",
    ORIGINAL_CURRENCY: "transaction currency",
    BALANCE: """balance|running balance|closing balance|available balance|account balance|
        ledger balance|balance amount|balance after|balance after transaction|
        outstanding balance|current balance|book balance|new balance|end balance""",
    CURRENCY: "currency|currency code",
    ACCOUNT_CURRENCY: "account currency|billing currency|settlement currency",
    ACCOUNT: "account|account number|account id|iban|a c number|card number",
    STATUS: "status|state|transaction status",
    IGNORED: """original currency|foreign currency|fee|fee amount|vat|tax|exchange rate|fx rate|rate|time|category|notes|
        sort code|product|location|city|country|cheque or slip|emoji|address|
        tags|notes and tags|category split""",
}


# Gulf banks that print no English names. Both spellings of "the" and of alef occur.
_ARABIC_NAMES = {
    DATE: "تاريخ|تاريخ المعاملة|تاريخ العملية|تاريخ القيد",
    VALUE_DATE: "تاريخ القيمة|تاريخ الاستحقاق",
    DESCRIPTION: "البيان|الوصف|التفاصيل|تفاصيل المعاملة|وصف المعاملة|تفاصيل العملية",
    REFERENCE: "المرجع|رقم المرجع|رقم الشيك",
    DEBIT: "مدين|المدين|سحب|السحوبات|مبلغ السحب|خصم",
    CREDIT: "دائن|الدائن|ايداع|الايداعات|مبلغ الايداع|اضافة",
    AMOUNT: "المبلغ|قيمة المعاملة|مبلغ المعاملة",
    BALANCE: "الرصيد|رصيد|الرصيد الجاري",
    CURRENCY: "العملة",
}


def _arabic(text: str) -> str:
    """Reduce joined letter shapes and spelling variants to plain letters."""
    letters = re.sub(r"[^\u0620-\u064a ]", "", unicodedata.normalize("NFKC", text))
    letters = letters.translate(str.maketrans("أإآىة", "ااايه"))
    return " ".join(word.removeprefix("ال") for word in letters.split())


def _reduce(name: str) -> str:
    return " ".join(_WORDS.get(word, word) for word in name.split())


VOCABULARY: dict[str, str] = {
    _reduce(name): role for role, names in _NAMES.items() for name in names.split("|")
}
# Some PDFs lose the l of the joined "al", and some store Arabic words back to front.
VOCABULARY |= {
    spelling: role
    for role, names in _ARABIC_NAMES.items()
    for name in names.split("|")
    for plain in [_arabic(name)]
    for spelling in (plain, f"ا{plain}", plain[::-1], f"ال{plain}"[::-1])
}
LONGEST_NAME = max(len(name.split()) for name in VOCABULARY)

# Units such as "(AED)" or "in £" qualify a column name without changing it.
_UNIT = re.compile(
    rf"\b(?:in )?(?:{'|'.join(sorted(CURRENCIES)).lower()}|dhs?|rs)\b"
    r"|(?:\b(?:us|a|c|s|hk|nz))?\$|[£€₹₨]",
)


def normalize_name(text: str) -> str:
    lowered = text.lower().replace("&", " and ")
    lowered = re.sub(r"[^a-z£€$₹₨ ]+", " ", lowered)
    return _reduce(lowered)


_HEADER_WORDS = {word for name in VOCABULARY for word in name.split()} | {"total", "this"}
_KEYWORDS = (
    (r"balance", BALANCE),
    (r"withdraw|debit|paid out|money out|\bdr\b", DEBIT),
    (r"deposit|credit|paid in|money in|\bcr\b", CREDIT),
    (r"value date", VALUE_DATE),
    (r"\bdate\b", DATE),
    (r"cheque|reference", REFERENCE),
    (r"amount", AMOUNT),
    (r"description|particulars|narration|details", DESCRIPTION),
)


def column_role(text: str, *, is_whole_cell: bool = False) -> str | None:
    """Name the column a heading describes.

    A whole cell may combine familiar words in a new order. Words picked out of a
    line may not, because they could straddle two columns.
    """
    name = normalize_name(text)
    bare = re.sub(r"\s+", " ", _UNIT.sub(" ", name)).strip()
    role = VOCABULARY.get(name) or VOCABULARY.get(bare)
    if role is None and not bare:
        role = VOCABULARY.get(_arabic(text))
    if role is None and is_whole_cell and bare and set(bare.split()) <= _HEADER_WORDS:
        roles = [role for pattern, role in _KEYWORDS if re.search(pattern, bare)]
        if DEBIT in roles and CREDIT in roles:
            return None
        return roles[0] if roles else None
    return role


def is_split_name(left: str, right: str) -> bool:
    return normalize_name(left) in {"paid", "money"} and normalize_name(right) in {"in", "out"}


def named_currency(title: str) -> str | None:
    """The currency a heading such as "Amount (AED)" gives its own unit in."""
    found = {
        currency
        for word in re.split(r"[\s()\[\],/:]+", title)
        if (currency := currency_from_token(word))
    }
    return found.pop() if len(found) == 1 else None


def settle_roles(
    roles: Sequence[str | None], currencies: Sequence[str | None]
) -> list[str | None]:
    """Settle the names whose meaning depends on the columns beside them.

    One amount column is kept. It is the one that says it holds the billed amount, then
    the one that names a currency, then the first.
    """
    # A bank that names the local currency apart keeps its own beside the plain amount.
    local_is_foreign = {AMOUNT, LOCAL, LOCAL_CURRENCY} <= set(roles)
    roles = [
        (FOREIGN if local_is_foreign else AMOUNT) if role == LOCAL else role for role in roles
    ]
    settled = list(roles)
    amounts = [index for index, role in enumerate(roles) if role in {AMOUNT, BILLED}]
    billed = [index for index in amounts if roles[index] == BILLED]
    in_currency = [index for index in amounts if currencies[index]]
    best = billed or (in_currency if len(in_currency) == 1 else amounts)
    for index in amounts:
        settled[index] = RIVAL if index in best else DISPLACED
    if best:
        settled[best[0]] = AMOUNT
    has_other_currency = FOREIGN in roles or DISPLACED in settled
    meanings = {
        PAYMENTS: CREDIT if DEBIT in roles else DEBIT,
        ACCOUNT_CURRENCY: CURRENCY,
        LOCAL_CURRENCY: IGNORED,
        # Beside two amounts, a plain currency column may belong to either of them.
        ORIGINAL_CURRENCY: IGNORED if has_other_currency else CURRENCY,
    }
    if has_other_currency and ORIGINAL_CURRENCY not in roles and not local_is_foreign:
        meanings[CURRENCY] = IGNORED
    return [meanings.get(role, role) for role in settled]


def pick_amount(cells: Mapping[str, str]) -> tuple[str, bool]:
    """The row's single amount, and whether another column casts doubt on it."""
    amount, rival = cells.get(AMOUNT, ""), cells.get(RIVAL, "")
    if amount:
        return amount, bool(rival) and rival != amount
    if cells.get(DEBIT) or cells.get(CREDIT):
        return "", False
    other = rival or cells.get(DISPLACED, "")
    return other, bool(other)
