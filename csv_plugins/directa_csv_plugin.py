"""Importer for Directa's account movements CSV export."""

import csv
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from portfolium.services.import_plugins import (
    NormalizedTransaction,
    ParseResult,
    ParsedTransaction,
    RowError,
)


class DirectaCsvPlugin:
    api_version = 1
    id = "directa-csv"
    display_name = "Directa CSV"

    headers = (
        "Data operazione",
        "Tipo operazione",
        "Ticker",
        "Descrizione",
        "Quantità",
        "Importo euro",
    )

    def parse(self, csv_path: Path) -> ParseResult:
        records = []
        errors = []
        header_row = None

        with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.reader(csv_file, delimiter=";", strict=True)
            while True:
                source_row = reader.line_num + 1
                try:
                    values = next(reader)
                except StopIteration:
                    break
                except csv.Error as error:
                    return ParseResult(
                        errors=(RowError(source_row, f"malformed CSV: {error}"),)
                    )

                normalized = [value.strip() for value in values]
                if len(set(normalized).intersection(self.headers)) >= 2:
                    header_row = reader.line_num
                    break

            if header_row is None:
                return ParseResult(
                    errors=(RowError(1, "Directa transaction header not found"),)
                )

            nonempty_headers = [header for header in normalized if header]
            if len(nonempty_headers) != len(set(nonempty_headers)):
                return ParseResult(
                    errors=(RowError(header_row, "CSV header names must be unique"),)
                )

            missing_headers = set(self.headers) - set(normalized)
            if missing_headers:
                missing = ", ".join(sorted(missing_headers))
                return ParseResult(
                    errors=(
                        RowError(
                            header_row,
                            f"missing required CSV header(s): {missing}",
                        ),
                    )
                )

            try:
                while True:
                    source_row = reader.line_num + 1
                    try:
                        values = next(reader)
                    except StopIteration:
                        break
                    except csv.Error as error:
                        errors.append(RowError(source_row, f"malformed CSV: {error}"))
                        break
                    if not values or all(not value.strip() for value in values):
                        continue
                    if len(values) > len(normalized):
                        errors.append(
                            RowError(source_row, "row has more values than the header")
                        )
                        continue

                    values.extend([""] * (len(normalized) - len(values)))
                    raw = dict(zip(normalized, values))
                    try:
                        transaction = self._parse_row(raw)
                    except (InvalidOperation, ValueError) as error:
                        errors.append(RowError(source_row, str(error)))
                        continue
                    records.append(ParsedTransaction(source_row, transaction))
            except csv.Error as error:
                source_row = reader.line_num + 1
                errors.append(RowError(source_row, f"malformed CSV: {error}"))

        return ParseResult(tuple(records), tuple(errors))

    @classmethod
    def _parse_row(cls, raw: dict[str, str]) -> NormalizedTransaction:
        def text(field: str) -> str | None:
            value = raw.get(field, "").strip()
            return value or None

        operation = text("Tipo operazione")
        if operation is None:
            raise ValueError("Tipo operazione is required")
        operation_types = {"acquisto": "asset_buy", "vendita": "asset_sell"}
        transaction_type = operation_types.get(operation.casefold())
        if transaction_type is None:
            raise ValueError(f"unsupported operation type: {operation}")

        operation_date = text("Data operazione")
        if operation_date is None:
            raise ValueError("Data operazione is required")
        if not re.fullmatch(r"\d{2}-\d{2}-\d{4}", operation_date):
            raise ValueError("Data operazione must use DD-MM-YYYY format")
        try:
            transaction_date = datetime.strptime(operation_date, "%d-%m-%Y").date()
        except ValueError as error:
            raise ValueError("Data operazione must use a valid DD-MM-YYYY date") from error

        symbol = text("Ticker")
        if symbol is None:
            raise ValueError("Ticker is required")

        quantity_text = text("Quantità")
        if quantity_text is None:
            raise ValueError("Quantità is required")
        quantity = cls._decimal(quantity_text, "Quantità")
        if not quantity.is_finite() or quantity <= 0:
            raise ValueError("Quantità must be greater than zero")

        amount_text = text("Importo euro")
        if amount_text is None:
            raise ValueError("Importo euro is required")
        amount = cls._decimal(amount_text, "Importo euro")
        if not amount.is_finite() or amount == 0:
            raise ValueError("Importo euro must be a finite non-zero amount")
        if transaction_type == "asset_buy" and amount >= 0:
            raise ValueError("Acquisto must have a negative Importo euro")
        if transaction_type == "asset_sell" and amount <= 0:
            raise ValueError("Vendita must have a positive Importo euro")

        return NormalizedTransaction(
            date=transaction_date,
            type=transaction_type,
            symbol=symbol,
            name=text("Descrizione"),
            quantity=quantity,
            price=abs(amount) / quantity,
        )

    @staticmethod
    def _decimal(value: str, field: str) -> Decimal:
        if not re.fullmatch(r"[+-]?(?:\d+(?:,\d+)?|,\d+)", value):
            raise ValueError(
                f"{field} must use a decimal number with ',' as the decimal separator"
            )
        return Decimal(value.replace(",", "."))


plugin = DirectaCsvPlugin()