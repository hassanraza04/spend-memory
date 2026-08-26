from __future__ import annotations

import re


_CARD_PURCHASE = re.compile(
    r"\b(?:POS(?:\s+(?:SALE|PURCHASE))?|CARD\s+PURCHASE|ECOM(?:MERCE)?)\b.*?\bAT\s+(?P<label>.+)",
    re.IGNORECASE,
)
_TRANSFER_PARTY = re.compile(
    r"\b(?:IBFT|TRANSFER)\b.*?\b(?:FROM|FR|TO)\s*:?\s*(?P<label>.+)",
    re.IGNORECASE,
)
_BANK_NOTICE = re.compile(
    r"\s+(?:OF\s+CHARGES|KINDLY\s+VISIT|FOR\s+(?:MORE\s+)?DETAILS)\b.*$",
    re.IGNORECASE,
)


def statement_label(description: str) -> str:
    """Return a readable source-derived label without changing the source record."""
    source = " ".join(description.split()).strip(" -,:;")
    for pattern in (_CARD_PURCHASE, _TRANSFER_PARTY):
        match = pattern.search(source)
        if match is not None and (label := _clean_label(match.group("label"))):
            return label
    return _clean_label(source) or "Statement entry"


def _clean_label(value: str) -> str:
    value = " ".join(value.split()).strip(" -,:;")
    value = _BANK_NOTICE.sub("", value).strip(" -,:;")
    value = re.sub(r"\s+(?:PAK|PK)\.?$", "", value, flags=re.IGNORECASE)
    return value.title()
