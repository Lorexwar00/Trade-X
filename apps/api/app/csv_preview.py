"""Bounded, in-memory CSV preview normalization for manual account imports.

This module deliberately does not read files, persist staging data, resolve
instruments, deduplicate, or commit ledger events. Callers must provide an
already-authorized account ID and explicit column mapping.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
MAX_COLUMNS = 64
MAX_CELL_CHARS = 4_096
MAX_DECIMAL_CHARS = 128

FILL_REQUIRED = frozenset(
    {"instrument_symbol", "side", "quantity", "price", "price_currency", "occurred_at"}
)
CASH_REQUIRED = frozenset({"cash_movement_type", "amount", "currency", "occurred_at"})
ALLOWED_FIELDS = frozenset(
    {
        "record_type",
        "instrument_symbol",
        "venue",
        "side",
        "quantity",
        "price",
        "price_currency",
        "occurred_at",
        "fee_amount",
        "fee_currency",
        "external_id",
        "cash_movement_type",
        "amount",
        "currency",
        "description",
    }
)


@dataclass(frozen=True)
class CsvPreviewError:
    code: str
    message: str
    row: int | None = None
    field: str | None = None


@dataclass(frozen=True)
class CsvPreviewRow:
    source_row: int
    record_type: Literal["fill", "cash_movement"]
    data: dict[str, str]


@dataclass(frozen=True)
class CsvPreview:
    status: Literal["valid", "partial", "invalid"]
    accepted_count: int
    rejected_count: int
    rows: tuple[CsvPreviewRow, ...]
    errors: tuple[CsvPreviewError, ...]


def _error(code: str, message: str, row: int | None = None, field: str | None = None) -> CsvPreviewError:
    return CsvPreviewError(code=code, message=message, row=row, field=field)


def _decimal_text(raw: str, decimal_separator: str, thousands_separator: str | None) -> str:
    value = raw.strip()
    if not value:
        raise ValueError("required")
    if len(value) > MAX_DECIMAL_CHARS:
        raise ValueError("number_precision_limit")
    if (
        decimal_separator not in {".", ","}
        or thousands_separator == decimal_separator
        or (thousands_separator is not None and (len(thousands_separator) != 1 or thousands_separator.isdigit() or thousands_separator in "+-"))
    ):
        raise ValueError("number_format")
    if thousands_separator is not None:
        integer, separator, fraction = value.partition(decimal_separator)
        sign = ""
        if integer.startswith(("+", "-")):
            sign, integer = integer[0], integer[1:]
        groups = integer.split(thousands_separator)
        if len(groups) > 1 and (not groups[0].isdigit() or not 1 <= len(groups[0]) <= 3 or any(len(g) != 3 or not g.isdigit() for g in groups[1:])):
            raise ValueError("number_format")
        if any(thousands_separator in group for group in groups):
            raise ValueError("number_format")
        value = sign + "".join(groups) + (decimal_separator + fraction if separator else "")
    if decimal_separator == ",":
        if value.count(",") > 1 or "." in value:
            raise ValueError("number_format")
        value = value.replace(",", ".")
    elif "," in value:
        raise ValueError("number_format")
    if len(value) > MAX_DECIMAL_CHARS or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value):
        raise ValueError("number_format")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("number_format") from exc
    if not number.is_finite():
        raise ValueError("number_not_finite")
    return format(number, "f")


def _currency(raw: str) -> str:
    value = raw.strip()
    if len(value) != 3 or not value.isascii() or not value.isalpha() or value.upper() != value:
        raise ValueError("currency_format")
    return value


def _timestamp(raw: str, source_timezone: ZoneInfo | None) -> str:
    value = raw.strip()
    if not value:
        raise ValueError("required")
    normalized = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("timestamp_format") from exc
    if parsed.tzinfo is None:
        if source_timezone is None:
            raise ValueError("timezone_data_unavailable")
        candidate0 = parsed.replace(tzinfo=source_timezone, fold=0)
        candidate1 = parsed.replace(tzinfo=source_timezone, fold=1)
        try:
            roundtrip = candidate0.astimezone(timezone.utc).astimezone(source_timezone).replace(tzinfo=None)
        except OverflowError as exc:
            raise ValueError("timestamp_out_of_range") from exc
        if roundtrip != parsed:
            raise ValueError("timestamp_nonexistent_local_time")
        if candidate0.utcoffset() != candidate1.utcoffset():
            raise ValueError("timestamp_ambiguous_local_time")
        parsed = candidate0
    try:
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except OverflowError as exc:
        raise ValueError("timestamp_out_of_range") from exc


def _validate_mapping(mapping: dict[str, str], headers: list[str]) -> str | None:
    if not mapping or any(key not in ALLOWED_FIELDS for key in mapping):
        return "mapping_invalid"
    if len(set(mapping.values())) != len(mapping) or any(source not in headers for source in mapping.values()):
        return "mapping_invalid"
    if "record_type" not in mapping:
        return "mapping_missing_record_type"
    mapped = set(mapping)
    fills_valid = FILL_REQUIRED.issubset(mapped)
    cash_valid = CASH_REQUIRED.issubset(mapped)
    return None if fills_valid or cash_valid else "mapping_missing_required_fields"


def preview_csv(
    payload: bytes,
    *,
    account_id: UUID,
    mapping: dict[str, str],
    source_timezone: str,
    delimiter: str = ",",
    decimal_separator: str,
    thousands_separator: str | None = None,
) -> CsvPreview:
    """Validate a small CSV payload without touching disk or an account ledger.

    Input values are returned only for accepted preview rows. Diagnostics never
    echo source cells, headers, filename, or account identifiers.
    """
    if not isinstance(account_id, UUID):
        return CsvPreview("invalid", 0, 0, (), (_error("account_required", "È richiesto un conto valido."),))
    if not isinstance(payload, bytes) or len(payload) > MAX_UPLOAD_BYTES:
        return CsvPreview("invalid", 0, 0, (), (_error("upload_size_limit", "Il file supera il limite consentito."),))
    if (
        decimal_separator not in {".", ","}
        or thousands_separator == decimal_separator
        or (thousands_separator is not None and (len(thousands_separator) != 1 or thousands_separator.isdigit() or thousands_separator in "+-"))
    ):
        return CsvPreview("invalid", 0, 0, (), (_error("number_format", "Separatore numerico non valido."),))
    if len(delimiter) != 1 or delimiter in {"\r", "\n", '"'}:
        return CsvPreview("invalid", 0, 0, (), (_error("delimiter_invalid", "Separatore CSV non valido."),))
    if not isinstance(source_timezone, str) or not source_timezone.strip():
        return CsvPreview("invalid", 0, 0, (), (_error("timezone_invalid", "Fuso orario di origine non valido."),))
    try:
        zone: ZoneInfo | None = ZoneInfo(source_timezone)
    except (ZoneInfoNotFoundError, TypeError):
        # Explicit-offset timestamps remain unambiguous. Naive local timestamps
        # are rejected below unless a verified IANA database is available.
        zone = None
    except ValueError:
        return CsvPreview("invalid", 0, 0, (), (_error("timezone_invalid", "Fuso orario di origine non valido."),))
    try:
        text = payload.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return CsvPreview("invalid", 0, 0, (), (_error("encoding_invalid", "Il file deve essere codificato in UTF-8."),))

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        headers = next(reader)
        if not headers or len(headers) > MAX_COLUMNS or any(len(header) > MAX_CELL_CHARS for header in headers):
            return CsvPreview("invalid", 0, 0, (), (_error("header_invalid", "Intestazione CSV non valida."),))
        if len(set(headers)) != len(headers) or any(not header.strip() for header in headers):
            return CsvPreview("invalid", 0, 0, (), (_error("header_ambiguous", "Le intestazioni devono essere univoche e non vuote."),))
        map_error = _validate_mapping(mapping, headers)
        if map_error:
            return CsvPreview("invalid", 0, 0, (), (_error(map_error, "La mappatura delle colonne non è completa o valida."),))

        accepted: list[CsvPreviewRow] = []
        errors: list[CsvPreviewError] = []
        rejected = 0
        for source_row, cells in enumerate(reader, start=2):
            if source_row - 1 > MAX_ROWS:
                errors.append(_error("row_limit", "Il file supera il numero massimo di righe."))
                rejected += 1
                break
            if not cells or (len(cells) == 1 and not cells[0].strip()):
                continue
            if len(cells) != len(headers):
                errors.append(_error("column_count", "Il numero di colonne non corrisponde all’intestazione.", source_row))
                rejected += 1
                continue
            if any(len(cell) > MAX_CELL_CHARS for cell in cells):
                errors.append(_error("cell_size_limit", "Una cella supera il limite consentito.", source_row))
                rejected += 1
                continue
            source = dict(zip(headers, cells, strict=True))
            row = {key: source[column].strip() for key, column in mapping.items()}
            kind = row.get("record_type", "").lower()
            if kind not in {"fill", "cash_movement"}:
                errors.append(_error("record_type_invalid", "Tipo di riga non supportato.", source_row, "record_type"))
                rejected += 1
                continue
            cross_type_fields = (
                {"cash_movement_type", "amount", "currency"}
                if kind == "fill"
                else {"instrument_symbol", "venue", "side", "quantity", "price", "price_currency", "fee_amount", "fee_currency"}
            )
            cross_type_value = next((field for field in sorted(cross_type_fields) if row.get(field)), None)
            if cross_type_value:
                errors.append(_error("record_type_field_conflict", "La riga contiene campi di un tipo incompatibile.", source_row, cross_type_value))
                rejected += 1
                continue
            required = FILL_REQUIRED if kind == "fill" else CASH_REQUIRED
            missing = next((field for field in required if not row.get(field)), None)
            if missing:
                errors.append(_error("required", "Campo obbligatorio mancante.", source_row, missing))
                rejected += 1
                continue
            active_field = "occurred_at"
            try:
                row["occurred_at"] = _timestamp(row["occurred_at"], zone)
                if kind == "fill":
                    active_field = "side"
                    row["side"] = row["side"].lower()
                    if row["side"] not in {"buy", "sell"}:
                        raise _RowValueError("side_invalid", "side")
                    active_field = "quantity"
                    row["quantity"] = _decimal_text(row["quantity"], decimal_separator, thousands_separator)
                    if Decimal(row["quantity"]) <= 0:
                        raise _RowValueError("quantity_nonpositive", "quantity")
                    active_field = "price"
                    row["price"] = _decimal_text(row["price"], decimal_separator, thousands_separator)
                    if Decimal(row["price"]) <= 0:
                        raise _RowValueError("price_nonpositive", "price")
                    active_field = "price_currency"
                    row["price_currency"] = _currency(row["price_currency"])
                    if row.get("fee_amount"):
                        active_field = "fee_amount"
                        row["fee_amount"] = _decimal_text(row["fee_amount"], decimal_separator, thousands_separator)
                        if Decimal(row["fee_amount"]) < 0:
                            raise _RowValueError("fee_negative", "fee_amount")
                    if row.get("fee_currency"):
                        active_field = "fee_currency"
                        row["fee_currency"] = _currency(row["fee_currency"])
                    if row.get("fee_amount") and not row.get("fee_currency"):
                        raise _RowValueError("fee_currency_required", "fee_currency")
                    if row.get("fee_currency") and not row.get("fee_amount"):
                        raise _RowValueError("fee_amount_required", "fee_amount")
                else:
                    active_field = "cash_movement_type"
                    row["cash_movement_type"] = row["cash_movement_type"].lower()
                    if row["cash_movement_type"] not in {"deposit", "withdrawal", "unallocated_fee", "other"}:
                        raise _RowValueError("cash_movement_type_invalid", "cash_movement_type")
                    active_field = "amount"
                    row["amount"] = _decimal_text(row["amount"], decimal_separator, thousands_separator)
                    active_field = "currency"
                    row["currency"] = _currency(row["currency"])
                    if row["cash_movement_type"] == "deposit" and Decimal(row["amount"]) <= 0:
                        raise _RowValueError("amount_sign_invalid", "amount")
                    if row["cash_movement_type"] in {"withdrawal", "unallocated_fee"} and Decimal(row["amount"]) >= 0:
                        raise _RowValueError("amount_sign_invalid", "amount")
                accepted.append(CsvPreviewRow(source_row=source_row, record_type=kind, data=row))
            except _RowValueError as exc:
                errors.append(_error(exc.code, "Valore o combinazione di campi non valida.", source_row, exc.field))
                rejected += 1
            except ValueError as exc:
                code = str(exc) if str(exc) in {"required", "number_format", "number_precision_limit", "number_not_finite", "currency_format", "timestamp_format", "timestamp_nonexistent_local_time", "timestamp_ambiguous_local_time", "timestamp_out_of_range", "timezone_data_unavailable"} else "value_invalid"
                errors.append(_error(code, "Valore o combinazione di campi non valida.", source_row, active_field))
                rejected += 1
    except (StopIteration, csv.Error):
        return CsvPreview("invalid", 0, 0, (), (_error("csv_invalid", "Il contenuto CSV non è valido."),))
    except csv.Error:
        return CsvPreview("invalid", 0, 0, (), (_error("csv_invalid", "Il contenuto CSV non è valido."),))

    if not accepted and not errors:
        return CsvPreview("invalid", 0, 0, (), (_error("file_empty", "Il file non contiene righe da importare."),))
    status: Literal["valid", "partial", "invalid"] = "valid" if not errors else "partial" if accepted else "invalid"
    return CsvPreview(status, len(accepted), rejected, tuple(accepted), tuple(errors))


class _RowValueError(ValueError):
    def __init__(self, code: str, field: str):
        super().__init__(code)
        self.code = code
        self.field = field
