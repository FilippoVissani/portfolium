"""Importer for Fineco Bank's account movements CSV export."""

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


class FinecoCsvPlugin:
    api_version = 1
    id = "fineco-csv"
    display_name = "Fineco Bank CSV"

    headers = (
        "Data_Operazione",
        "Data_Valuta",
        "Entrate",
        "Uscite",
        "Descrizione",
        "Descrizione_Completa",
        "Stato",
        "Moneymap",
    )

    def parse(self, csv_path: Path) -> ParseResult:
        records = []
        errors = []
        header_row = None

        with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.reader(csv_file, strict=True)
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
                if set(normalized).intersection(self.headers):
                    header_row = reader.line_num
                    break

            if header_row is None:
                return ParseResult(
                    errors=(RowError(1, "Fineco transaction header not found"),)
                )

            if len(normalized) != len(set(normalized)):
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
                errors.append(RowError(source_row, f"malformed CSV: {error}"))

        return ParseResult(tuple(records), tuple(errors))

    @classmethod
    def _parse_row(cls, raw: dict[str, str]) -> NormalizedTransaction:
        def text(field: str) -> str | None:
            value = raw.get(field, "").strip()
            return value or None

        status = text("Stato")
        if status is None:
            raise ValueError("booking status is required")
        if status.casefold() != "contabilizzato":
            raise ValueError(f"movement is not booked (Stato: {status})")

        operation_date = text("Data_Operazione")
        if operation_date is None:
            raise ValueError("Data_Operazione is required")
        if not re.fullmatch(r"\d{2}/\d{2}/\d{4}", operation_date):
            raise ValueError("Data_Operazione must use DD/MM/YYYY format")
        try:
            transaction_date = datetime.strptime(operation_date, "%d/%m/%Y").date()
        except ValueError as error:
            raise ValueError("Data_Operazione must use a valid DD/MM/YYYY date") from error

        incoming = text("Entrate")
        outgoing = text("Uscite")
        if (incoming is None) == (outgoing is None):
            raise ValueError("exactly one of Entrate or Uscite must contain an amount")

        field, amount_text, transaction_type = (
            ("Entrate", incoming, "deposit")
            if incoming is not None
            else ("Uscite", outgoing, "withdrawal")
        )
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", amount_text):
            raise ValueError(
                f"{field} must use a decimal number with '.' as the decimal separator"
            )
        amount = Decimal(amount_text)
        if not amount.is_finite() or amount == 0:
            raise ValueError(f"{field} must be a finite non-zero amount")
        if transaction_type == "deposit" and amount < 0:
            raise ValueError("Entrate must be greater than zero")
        if transaction_type == "withdrawal" and amount > 0:
            raise ValueError("Uscite must be less than zero")

        description = text("Descrizione")
        complete_description = text("Descrizione_Completa")
        if description and complete_description and description != complete_description:
            description = f"{description} — {complete_description}"
        else:
            description = description or complete_description

        return NormalizedTransaction(
            date=transaction_date,
            type=transaction_type,
            amount=amount if transaction_type == "deposit" else abs(amount),
            description=description,
            category=text("Moneymap"),
        )


plugin = FinecoCsvPlugin()