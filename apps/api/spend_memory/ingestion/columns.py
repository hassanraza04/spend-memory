"""The column names banks use, mapped to what each column holds."""

from __future__ import annotations

import re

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
BILLED, ORIGINAL_CURRENCY = "billed", "original_currency"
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
        account currency amount|settlement amount|settled amount|local amount|
        local currency amount""",
    ORIGINAL_CURRENCY: "transaction currency",
    BALANCE: """balance|running balance|closing balance|available balance|account balance|
        ledger balance|balance amount|balance after|balance after transaction|
        outstanding balance|current balance|book balance|new balance|end balance""",
    CURRENCY: "currency|account currency|currency code",
    ACCOUNT: "account|account number|account id|iban|a c number|card number",
    STATUS: "status|state|transaction status",
    IGNORED: """original amount|foreign amount|foreign currency amount|original currency|
        foreign currency|fee|fee amount|vat|tax|exchange rate|fx rate|rate|time|category|notes|
        sort code|product|location|city|country|cheque or slip|emoji|address|
        amount foreign|tags|local currency|notes and tags|category split""",
}


def _reduce(name: str) -> str:
    return " ".join(_WORDS.get(word, word) for word in name.split())


VOCABULARY: dict[str, str] = {
    _reduce(name): role for role, names in _NAMES.items() for name in names.split("|")
}
LONGEST_NAME = max(len(name.split()) for name in VOCABULARY)

# Units such as "(AED)" or "in £" qualify a column name without changing it.
_UNIT = re.compile(
    r"\b(?:in )?(?:aed|pkr|inr|usd|gbp|eur|sar|qar|kwd|bhd|omr|dhs?|rs|lkr|bdt|sgd|aud|cad)\b"
    r"|[£€$₹₨]",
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
    if role is None and is_whole_cell and bare and set(bare.split()) <= _HEADER_WORDS:
        roles = [role for pattern, role in _KEYWORDS if re.search(pattern, bare)]
        if DEBIT in roles and CREDIT in roles:
            return None
        return roles[0] if roles else None
    return role


def is_split_name(left: str, right: str) -> bool:
    return normalize_name(left) in {"paid", "money"} and normalize_name(right) in {"in", "out"}


def settle_roles(roles: list[str]) -> list[str]:
    """Settle the names whose meaning depends on the columns beside them."""
    meanings = {
        PAYMENTS: CREDIT if DEBIT in roles else DEBIT,
        BILLED: AMOUNT,
        ORIGINAL_CURRENCY: CURRENCY,
    }
    if BILLED in roles and AMOUNT in roles:
        meanings |= {AMOUNT: IGNORED, CURRENCY: IGNORED, ORIGINAL_CURRENCY: IGNORED}
    return [meanings.get(role, role) for role in roles]
