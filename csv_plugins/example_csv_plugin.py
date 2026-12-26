"""Illustrative plugin for a deliberately generic bank-export CSV format."""

import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from portfolium.services.import_plugins import (
    NormalizedTransaction,
    ParseResult,
    ParsedTransaction,
    RowError,
)


class ExampleCsvPlugin:
    api_version = 1
    id = "example-csv"
    display_name = "Example bank CSV"

    def parse(self, csv_path: Path) -> ParseResult:
        records = []
        errors = []
        required_headers = {"date", "type"}

        with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.reader(csv_file, strict=True)
            try:
                raw_headers = next(reader)
            except csv.Error as error:
                return ParseResult(errors=(RowError(1, f"malformed CSV: {error}"),))
            except StopIteration:
                return ParseResult(errors=(RowError(1, "CSV file is empty"),))

            headers = [header.strip() for header in raw_headers]
            if len(headers) != len(set(headers)):
                return ParseResult(
                    errors=(RowError(1, "CSV header names must be unique"),)
                )
            missing_headers = required_headers - set(headers)
            if missing_headers:
                missing = ", ".join(sorted(missing_headers))
                return ParseResult(
                    errors=(RowError(1, f"missing required CSV header(s): {missing}"),)
                )

            try:
                while True:
                    source_row = reader.line_num + 1
                    try:
                        values = next(reader)
                    except StopIteration:
                        break
                    if not values:
                        continue
                    if len(values) > len(headers):
                        errors.append(
                            RowError(source_row, "row has more values than the header")
                        )
                        continue
                    values.extend([None] * (len(headers) - len(values)))
                    raw = dict(zip(headers, values))
                    if all(value in (None, "") for value in raw.values()):
                        continue
                    try:
                        transaction = self._parse_row(raw)
                    except (InvalidOperation, ValueError) as error:
                        errors.append(RowError(source_row, str(error)))
                        continue
                    records.append(ParsedTransaction(source_row, transaction))
            except csv.Error as error:
                errors.append(RowError(source_row, f"malformed CSV: {error}"))

        return ParseResult(tuple(records), tuple(errors))

    @staticmethod
    def _parse_row(raw: dict[str, str | None]) -> NormalizedTransaction:
        def text(field: str) -> str | None:
            value = raw.get(field)
            return value.strip() if value is not None and value.strip() else None

        date_text = text("date")
        if date_text is None:
            raise ValueError("date is required")
        try:
            transaction_date = datetime.strptime(date_text, "%Y-%m-%d").date()
        except ValueError as error:
            raise ValueError("date must use YYYY-MM-DD format") from error

        transaction_type = (text("type") or "").lower()
        if transaction_type not in {"deposit", "withdrawal", "asset_buy", "asset_sell"}:
            raise ValueError(
                f"unsupported transaction type: {transaction_type or '(empty)'}"
            )

        def decimal(field: str, *, required: bool = False) -> Decimal | None:
            value = text(field)
            if value is None:
                if required:
                    raise ValueError(f"{field} is required")
                return None
            try:
                result = Decimal(value)
            except InvalidOperation as error:
                raise ValueError(f"{field} must be a decimal number") from error
            if not result.is_finite():
                raise ValueError(f"{field} must be finite")
            return result

        amount = None
        symbol = text("symbol")
        name = text("name")
        quantity = None
        price = None
        commission = None

        if transaction_type in {"deposit", "withdrawal"}:
            amount = decimal("amount", required=True)
            if amount <= 0:
                raise ValueError("amount must be greater than zero")
        else:
            if not symbol:
                raise ValueError("symbol is required for asset transactions")
            quantity = decimal("quantity", required=True)
            price = decimal("price", required=True)
            commission = decimal("commission")
            if quantity <= 0:
                raise ValueError("quantity must be greater than zero")
            if price < 0:
                raise ValueError("price cannot be negative")
            if commission is not None and commission < 0:
                raise ValueError("commission cannot be negative")

        return NormalizedTransaction(
            date=transaction_date,
            type=transaction_type,
            amount=amount,
            description=text("description"),
            category=text("category"),
            symbol=symbol,
            name=name,
            quantity=quantity,
            price=price,
            commission=commission,
        )


plugin = ExampleCsvPlugin()
