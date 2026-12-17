"""Layout-aware address and date reading for bills and bank statements.

Every person and address here is invented.
"""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from src.document_ocr.bank_statement.processor import extract_bank_statement_data
from src.document_ocr.proof_of_address import Segment, find_address, find_document_date
from src.document_ocr.utility_bill.processor import extract_utility_bill_data, parse_utility_bill_text


def seg(x, y, text, *, size=24, right=None):
    """Place text the way OCR reports it; `right` aligns it to a right edge."""
    width = len(text) * size * 0.55
    left = right - width if right else x
    return Segment(text, left, y, left + width, y + size)


def test_wrapped_address_beside_its_label_stops_before_the_next_row():
    page = [
        seg(50, 100, "Customer Name"),
        seg(0, 100, "ADA SAMPLE", right=1000),
        seg(50, 180, "Service Address"),
        seg(0, 180, "14 Example Street, Ogba", right=1000),
        seg(0, 212, "Ikeja Lagos", right=1000),
        seg(50, 270, "Token"),
        seg(0, 270, "1234-5678-9012-3456-7890", right=1000),
    ]
    assert find_address(page) == "14 Example Street, Ogba Ikeja Lagos"


def test_wrapped_address_survives_a_tilted_photo():
    page = [
        Segment("Address", 108, 432, 217, 462),
        Segment("22ExampleAmadi Road", 683, 408, 984, 446),
        Segment("Port Harcourt", 790, 442, 984, 475),
        Segment("Amount Paid", 107, 498, 274, 534),
        Segment("5000.00", 857, 481, 981, 516),
    ]
    assert find_address(page) == "22 ExampleAmadi Road Port Harcourt"


def test_address_under_a_name_read_without_spaces():
    page = [
        seg(84, 86, "Example Trust Bank Limited", size=38),
        seg(81, 132, "635IssuerStreet,VictoriaIsland,Lagos"),
        seg(86, 219, "CUSTOMERSTATEMENT"),
        seg(82, 276, "ADASAMPLE"),
        seg(83, 319, "25ExampleWay,LekkiPhase1"),
        seg(79, 360, "Lagos"),
    ]
    assert find_address(page) == "25 ExampleWay, LekkiPhase 1 Lagos"


def test_labelled_address_is_not_joined_with_the_next_column_or_label():
    page = [
        seg(80, 270, "Service Address: 33 Example Street, Surulere, Lagos"),
        seg(80, 310, "Account No: 0000000000"),
        seg(800, 270, "Due Date: 12/12/2026"),
        seg(800, 310, "Billing Period: Oct 2026"),
    ]
    assert find_address(page) == "33 Example Street, Surulere, Lagos"


def test_address_block_under_a_name_is_the_customers_not_the_issuers():
    page = [
        seg(80, 80, "Example Trust Bank Limited", size=38),
        seg(80, 125, "635 Issuer Street, Victoria Island, Lagos", size=20),
        seg(80, 270, "ADA SAMPLE"),
        seg(80, 310, "25 Example Way, Lekki Phase 1"),
        seg(80, 350, "Lagos"),
        seg(700, 270, "Print Date: 28-Nov-2026"),
        seg(700, 310, "Account No: 0000000000"),
        seg(80, 900, "02/09/2026 POS PURCHASE 12 MALL ROAD 12,000.00"),
    ]
    assert find_address(page) == "25 Example Way, Lekki Phase 1 Lagos"


def test_issuer_address_alone_is_not_offered_as_the_customers():
    page = [
        seg(80, 80, "EXAMPLE WATER CORPORATION", size=38),
        seg(80, 125, "12 Issuer Road, Ijora, Lagos", size=20),
        seg(80, 230, "INVOICE"),
    ]
    assert find_address(page) is None


def test_two_possible_customer_addresses_are_not_guessed_between():
    page = [
        seg(80, 100, "ADA SAMPLE"),
        seg(80, 135, "1 First Street, Yaba"),
        seg(80, 400, "BOLA SAMPLE"),
        seg(80, 435, "2 Second Street, Yaba"),
    ]
    assert find_address(page) is None


def test_due_date_is_never_the_document_date():
    page = [seg(80, 100, "Due Date: 12/12/2026"), seg(80, 140, "Bill Date: 28/11/2026")]
    assert find_document_date(page) == "2026-11-28"
    assert find_document_date(page[:1]) is None


def test_bill_text_with_only_a_due_date_has_no_document_date():
    data = parse_utility_bill_text("Address 1 Example Street\nDue Date: 12/12/2026").data
    assert data.get("document_date") is None


def test_statement_date_prefers_the_print_date_then_the_period_end():
    period = [seg(80, 100, "Period: 01-Sep-2026 to 20-Nov-2026")]
    assert find_document_date(period) == "2026-11-20"
    assert find_document_date([*period, seg(80, 140, "Print Date: 28-Nov-2026")]) == "2026-11-28"


def test_period_introduced_by_a_phrase():
    assert find_document_date([seg(700, 290, "For the Period of: 01-Aug-2026 to 30-Nov-2026")]) == "2026-11-30"


def test_address_under_a_title_case_name_read_without_spaces():
    page = [seg(80, 220, "Mr.AdaSample"), seg(80, 255, "No6ExampleRoad"), seg(80, 290, "Fagge,Kano")]
    assert find_address(page) == "No 6 ExampleRoad Fagge, Kano"


def test_address_starting_with_a_block_number_read_without_spaces():
    page = [seg(80, 220, "Ada Example Sample"), seg(80, 255, "Block4Flat 12Sample Town")]
    assert find_address(page) == "Block 4 Flat 12 Sample Town"


def test_period_value_under_its_label():
    page = [seg(500, 330, "Statement Period"), seg(500, 362, "01 Sep 2026 - 28 Nov 2026")]
    assert find_document_date(page) == "2026-11-28"


def test_transaction_rows_never_date_a_statement():
    assert find_document_date([seg(80, 900, "27/11/2026 28/11/2026 NIP TRANSFER 5,000.00")]) is None


def test_house_number_suffixes_and_ordinals_keep_their_letters():
    data = parse_utility_bill_text("Service Address 14B, 4th Avenue, Gwarinpa\nTransaction Date 28/11/2026").data
    assert data["service_address"] == "14B, 4TH AVENUE, GWARINPA"


def test_numbers_glued_to_words_are_set_apart():
    assert find_address([seg(80, 100, "Address:Plot101Example Road,4thAvenue")]) == "Plot 101 Example Road, 4th Avenue"


def _scan(lines):
    """A page with no embedded text, as a scanner app saves it."""
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    for y, text in lines:
        draw.text((80, y), text, font=ImageFont.load_default(size=28), fill="black")
    stream = BytesIO()
    image.save(stream, "PDF", resolution=150)
    stream.seek(0)
    return stream


def test_scanned_utility_bill_pdf_is_read():
    scan = _scan(
        [(80, "EXAMPLE ELECTRICITY"), (200, "Service Address: 5 Example Way, Yaba, Lagos"), (260, "Bill Date: 28/11/2026")]
    )
    result = extract_utility_bill_data(scan, is_pdf=True)
    assert result["success"] is True
    assert result["data"]["document_date"] == "2026-11-28"
    assert result["data"]["service_address"].replace(" ", "") == "5EXAMPLEWAY,YABA,LAGOS"


def test_scanned_bank_statement_pdf_is_read():
    scan = _scan(
        [
            (80, "EXAMPLE BANK PLC"),
            (200, "Address: 12 Example Way, Kaduna"),
            (260, "Statement Period: 01/09/2026 to 28/11/2026"),
        ]
    )
    data = extract_bank_statement_data(scan, is_pdf=True)["data"]
    assert data["statement_date"] == "2026-11-28"
    assert "Kaduna" in data["address"]
