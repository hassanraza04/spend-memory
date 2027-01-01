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

_NAMES = {
    DATE: """date|transaction date|trans date|txn date|tran date|trx date|trn date|posting date|
        posted date|post date|booking date|entry date|date of transaction|transaction on|
        date posted|posted on|completed date|created on|process date|processing date|
        date and time|date time|transaction date and time|sale date|trade date""",
    VALUE_DATE: "value date|value dt|val date|effective date|started date|value",
    DESCRIPTION: """description|particulars|narration|narrative|details|transaction details|
        transaction description|transaction|transactions|remarks|memo|payee|merchant|
        merchant name|description of transaction|details of transaction|transaction particulars|
        payment details|payment type and details|transaction narration|name|counter party|
        transaction remarks|description details|activity|transaction information""",
    REFERENCE: """reference|ref|ref no|reference no|reference number|cheque|cheque no|
        cheque number|chq no|chq|check|check no|check number|chq ref no|cheque ref no|
        instrument no|instrument|inst no|transaction id|transaction no|transaction reference|
        trans ref|doc no|document no|voucher no|sr no|s no|serial no|sno|sr|no|branch|
        branch code|ref chq no|stan|tid|id|auth code|transaction number""",
    KIND: """type|transaction type|dr cr|cr dr|debit credit|d c|c d|indicator|drcr|crdr|
        debit credit indicator|credit debit indicator|direction""",
    DEBIT: """debit|debits|debit amount|withdrawal|withdrawals|withdrawal amt|
        withdrawal amount|withdrawals amount|paid out|money out|dr|dr amount|amount debited|
        debited|payments out|debit amt|spent|debit transactions|outflow|withdrawn|charges""",
    CREDIT: """credit|credits|credit amount|deposit|deposits|deposit amt|deposit amount|
        paid in|money in|cr|cr amount|amount credited|credited|payments in|credit amt|
        receipts|lodgement|lodgements|credit transactions|inflow|deposited""",
    AMOUNT: """amount|transaction amount|amt|net amount|billing amount|billed amount|
        amount in account currency|settlement amount|local amount|gross amount|
        total amount|transaction amt""",
    BALANCE: """balance|running balance|closing balance|available balance|account balance|
        ledger balance|balance amount|balance after|balance amt|outstanding balance|
        current balance|book balance""",
    CURRENCY: "currency|ccy|curr|account currency|currency code",
    ACCOUNT: "account|account number|account no|account id|iban|a c no|card number|card no",
    STATUS: "status|state|transaction status",
    IGNORED: """original amount|foreign amount|foreign currency amount|original currency|
        foreign currency|fee|fees|fee amount|vat|exchange rate|fx rate|rate|time|
        category|notes|sort code|product|location|city|country|check or slip|emoji|address|
        amount foreign|tags|receipt|local currency|notes and tags|category split""",
}
VOCABULARY: dict[str, str] = {
    re.sub(r"\s+", " ", name).strip(): role
    for role, names in _NAMES.items()
    for name in names.split("|")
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
    return re.sub(r"\s+", " ", lowered).strip()


def column_role(text: str) -> str | None:
    name = normalize_name(text)
    if name in VOCABULARY:
        return VOCABULARY[name]
    bare = re.sub(r"\s+", " ", _UNIT.sub(" ", name)).strip()
    return VOCABULARY.get(bare) if bare else None
