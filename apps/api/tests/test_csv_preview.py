import unittest
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.csv_preview import MAX_UPLOAD_BYTES, preview_csv


FILL_MAPPING = {
    "record_type": "Kind",
    "instrument_symbol": "Ticker",
    "side": "Side",
    "quantity": "Qty",
    "price": "Price",
    "price_currency": "CCY",
    "occurred_at": "Time",
    "fee_amount": "Fee",
    "fee_currency": "FeeCCY",
    "external_id": "Execution",
}


def preview(content: str, **kwargs):
    return preview_csv(
        content.encode("utf-8"),
        account_id=uuid4(),
        mapping=kwargs.pop("mapping", FILL_MAPPING),
        source_timezone=kwargs.pop("source_timezone", "Europe/Rome"),
        decimal_separator=kwargs.pop("decimal_separator", "."),
        **kwargs,
    )


class CsvPreviewTests(unittest.TestCase):
    def test_fill_row_is_normalized_without_losing_explicit_fee_and_id(self):
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,EURUSD,buy,1000.25,1.0812,USD,2026-11-16T10:00:00+01:00,2.50,USD,exec-1\n"
        )
        self.assertEqual(result.status, "valid")
        self.assertEqual(result.accepted_count, 1)
        self.assertEqual(result.rejected_count, 0)
        row = result.rows[0]
        self.assertEqual(row.data["occurred_at"], "2026-11-16T09:00:00Z")
        self.assertEqual(row.data["quantity"], "1000.25")
        self.assertEqual(row.data["external_id"], "exec-1")

    def test_explicit_european_number_format_is_parsed(self):
        result = preview(
            "Kind;Ticker;Side;Qty;Price;CCY;Time;Fee;FeeCCY;Execution\n"
            "fill;ABC;buy;1.234;12,50;EUR;2026-11-16T10:00:00Z;;;\n",
            decimal_separator=",",
            thousands_separator=".",
            delimiter=";",
        )
        self.assertEqual(result.status, "valid")
        self.assertEqual(result.rows[0].data["quantity"], "1234")
        self.assertEqual(result.rows[0].data["price"], "12.50")

    def test_cash_movement_can_be_previewed_with_separate_mapping(self):
        mapping = {
            "record_type": "Kind",
            "cash_movement_type": "Movement",
            "amount": "Amount",
            "currency": "CCY",
            "occurred_at": "Time",
            "description": "Note",
            "external_id": "External",
        }
        result = preview(
            "Kind,Movement,Amount,CCY,Time,Note,External\ncash_movement,withdrawal,-20.00,EUR,2026-11-16T10:00:00Z,bank transfer,cash-1\n",
            mapping=mapping,
        )
        self.assertEqual(result.status, "valid")
        self.assertEqual(result.rows[0].data["amount"], "-20.00")
        self.assertEqual(result.rows[0].data["external_id"], "cash-1")

    def test_naive_time_uses_iana_rules_and_rejects_dst_ambiguity(self):
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1,1,EUR,2026-10-25T02:30:00,,,\n"
        )
        self.assertEqual(result.status, "invalid")
        try:
            ZoneInfo("Europe/Rome")
        except ZoneInfoNotFoundError:
            expected = "timezone_data_unavailable"
        else:
            expected = "timestamp_ambiguous_local_time"
        self.assertEqual(result.errors[0].code, expected)
        self.assertEqual(result.errors[0].field, "occurred_at")

    def test_nonexistent_dst_time_rejected_when_iana_rules_exist(self):
        try:
            ZoneInfo("Europe/Rome")
        except ZoneInfoNotFoundError:
            self.skipTest("IANA timezone data is not installed in this Python environment")
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1,1,EUR,2026-03-29T02:30:00,,,\n"
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "timestamp_nonexistent_local_time")

    def test_invalid_timezone_identifier_is_a_sanitized_error(self):
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1,1,EUR,2026-11-16T10:00:00,,,\n",
            source_timezone="../Rome",
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "timezone_invalid")

    def test_timestamp_utc_conversion_overflow_is_rejected(self):
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1,1,EUR,0001-01-01T00:00:00+01:00,,,\n"
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "timestamp_out_of_range")

    def test_naive_timestamp_dst_roundtrip_overflow_is_rejected(self):
        try:
            ZoneInfo("Europe/Rome")
        except ZoneInfoNotFoundError:
            self.skipTest("IANA timezone data is not installed in this Python environment")
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1,1,EUR,0001-01-01T00:00:00,,,\n"
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "timestamp_out_of_range")

    def test_reports_bad_values_without_echoing_client_data(self):
        secret = "PRIVATE-CELL-CONTENT"
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            f"fill,{secret},buy,NaN,1,EUR,2026-11-16T10:00:00Z,,,\n"
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].field, "quantity")
        self.assertNotIn(secret, repr(result.errors))
        self.assertEqual(result.errors[0].code, "number_format")

    def test_rejects_exponents_before_decimal_expansion(self):
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1e1000000,1,EUR,2026-11-16T10:00:00Z,,,\n"
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "number_format")

    def test_mixed_mapping_rejects_fields_from_other_record_type(self):
        mapping = {
            **FILL_MAPPING,
            "cash_movement_type": "Movement",
            "amount": "Amount",
            "currency": "CashCCY",
        }
        result = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution,Movement,Amount,CashCCY\n"
            "fill,ABC,buy,1,1,EUR,2026-11-16T10:00:00Z,,,exec-1,,20,EUR\n",
            mapping=mapping,
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "record_type_field_conflict")
        self.assertEqual(result.errors[0].field, "amount")

    def test_rejects_duplicate_headers_invalid_utf8_and_size_limit(self):
        dup = preview("Kind,Kind\nfill,fill\n")
        self.assertEqual(dup.errors[0].code, "header_ambiguous")
        invalid_utf8 = preview_csv(
            b"\xff", account_id=uuid4(), mapping=FILL_MAPPING,
            source_timezone="UTC", decimal_separator="."
        )
        self.assertEqual(invalid_utf8.errors[0].code, "encoding_invalid")
        oversized = preview_csv(
            b"x" * (MAX_UPLOAD_BYTES + 1), account_id=uuid4(), mapping=FILL_MAPPING,
            source_timezone="UTC", decimal_separator="."
        )
        self.assertEqual(oversized.errors[0].code, "upload_size_limit")

    def test_rejects_invalid_cash_sign_and_does_not_claim_commit(self):
        mapping = {
            "record_type": "Kind", "cash_movement_type": "Movement", "amount": "Amount",
            "currency": "CCY", "occurred_at": "Time",
        }
        result = preview(
            "Kind,Movement,Amount,CCY,Time\ncash_movement,withdrawal,20,EUR,2026-11-16T10:00:00Z\n",
            mapping=mapping,
        )
        self.assertEqual(result.status, "invalid")
        self.assertEqual(result.errors[0].code, "amount_sign_invalid")
        self.assertFalse(hasattr(result, "committed"))

    def test_rejects_fee_currency_without_fee_amount_and_header_only_file(self):
        fee = preview(
            "Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n"
            "fill,ABC,buy,1,1,EUR,2026-11-16T10:00:00Z,,USD,\n"
        )
        self.assertEqual(fee.status, "invalid")
        self.assertEqual(fee.errors[0].code, "fee_amount_required")
        empty = preview("Kind,Ticker,Side,Qty,Price,CCY,Time,Fee,FeeCCY,Execution\n")
        self.assertEqual(empty.status, "invalid")
        self.assertEqual(empty.errors[0].code, "file_empty")


if __name__ == "__main__":
    unittest.main()
