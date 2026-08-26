from spend_memory.enrichment.statement_labels import statement_label


def test_statement_label_extracts_a_card_merchant_without_banking_boilerplate() -> None:
    assert statement_label("POS SALE - MASTERCARD AT SAMPLE CAFE LAHORE PAK") == "Sample Cafe Lahore"


def test_statement_label_stops_before_a_generic_bank_notice() -> None:
    assert statement_label(
        "POS SALE - CARD AT SAMPLE CAFE KARACHI PAK OF CHARGES, KINDLY VISIT YOUR BRANCH OR BANK APP"
    ) == "Sample Cafe Karachi"


def test_statement_label_extracts_a_transfer_counterparty_without_guessing_a_category() -> None:
    assert statement_label("ATM-IBFT FUNDS TRANSFER, FR: EXAMPLE PAYMENTS LTD BANK") == "Example Payments Ltd Bank"


def test_statement_label_falls_back_to_a_readable_source_description() -> None:
    assert statement_label("ATM CASH WITHDRAWAL 8831") == "Atm Cash Withdrawal 8831"
