"""Tests for the Directa CSV importer."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from portfolium.services.import_plugins import discover_plugins, parse_with_plugin
from portfolium.services.transaction_importer import TransactionImporter


HEADERS = [
    "Data operazione",
    "Data valuta",
    "Tipo operazione",
    "Ticker",
    "Isin",
    "Protocollo",
    "Descrizione",
    "Quantità",
    "Importo euro",
    "Importo Divisa",
    "Divisa",
    "Riferimento ordine",
]


def _write_directa_csv(path: Path, rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file, delimiter=";")
        writer.writerow(["Directa movements export"])
        writer.writerow(["Period: anonymized"])
        writer.writerow([])
        writer.writerow(HEADERS)
        writer.writerows(rows)
    return path


def _row(
    operation: str = "Acquisto",
    *,
    transaction_date: str = "16-11-2026",
    ticker: str = "EXAMPLE",
    description: str = "Example security",
    quantity: str = "2,5",
    amount: str = "-123,45",
) -> list[str]:
    return [
        transaction_date,
        transaction_date,
        operation,
        ticker,
        "IT0000000000",
        "123456",
        description,
        quantity,
        amount,
        amount,
        "EUR",
        "123456",
    ]


def _plugin(plugin_dir: Path):
    return discover_plugins(plugin_dir).plugins["directa-csv"]


def test_directa_plugin_parses_metadata_comma_decimals_and_trades(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = _write_directa_csv(
        tmp_path / "directa.csv",
        [
            _row(description="Example; Fund\nClass A"),
            _row(
                "Vendita",
                transaction_date="17-11-2026",
                ticker="SAMPLE",
                description="Sample security",
                quantity="5",
                amount="123,45",
            ),
        ],
    )

    result = parse_with_plugin(_plugin(example_plugin_dir), csv_path)

    assert not result.errors
    assert [record.source_row for record in result.records] == [5, 7]
    purchase, sale = [record.transaction for record in result.records]
    assert purchase.date == date(2026, 11, 16)
    assert purchase.type == "asset_buy"
    assert purchase.symbol == "EXAMPLE"
    assert purchase.name == "Example; Fund\nClass A"
    assert purchase.quantity == Decimal("2.5")
    assert purchase.price == Decimal("49.38")
    assert purchase.commission is None
    assert sale.date == date(2026, 11, 17)
    assert sale.type == "asset_sell"
    assert sale.symbol == "SAMPLE"
    assert sale.quantity == Decimal("5")
    assert sale.price == Decimal("24.69")


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (_row("Dividendo"), "unsupported operation type"),
        (_row(amount="123,45"), "Acquisto must have a negative Importo euro"),
        (
            _row("Vendita", amount="-123,45"),
            "Vendita must have a positive Importo euro",
        ),
        (_row(ticker=""), "Ticker is required"),
        (_row(transaction_date="2026-11-16"), "DD-MM-YYYY"),
        (_row(quantity="0"), "Quantità must be greater than zero"),
        (_row(amount="-1.234,56"), "decimal number with ','"),
    ],
)
def test_directa_plugin_reports_invalid_or_ambiguous_rows(
    tmp_path: Path,
    example_plugin_dir: Path,
    row: list[str],
    message: str,
):
    csv_path = _write_directa_csv(tmp_path / "invalid.csv", [row])

    result = parse_with_plugin(_plugin(example_plugin_dir), csv_path)

    assert not result.records
    assert result.errors[0].source_row == 5
    assert message in result.errors[0].message


def test_directa_plugin_reports_missing_duplicate_and_malformed_input(
    tmp_path: Path, example_plugin_dir: Path
):
    plugin = _plugin(example_plugin_dir)
    missing_path = tmp_path / "missing.csv"
    missing_headers = [header for header in HEADERS if header != "Ticker"]
    with missing_path.open("w", encoding="utf-8", newline="") as csv_file:
        csv.writer(csv_file, delimiter=";").writerow(missing_headers)
    duplicate_path = tmp_path / "duplicate.csv"
    duplicate_headers = [*HEADERS[:-1], "Ticker"]
    with duplicate_path.open("w", encoding="utf-8", newline="") as csv_file:
        csv.writer(csv_file, delimiter=";").writerow(duplicate_headers)
    malformed_path = tmp_path / "malformed.csv"
    with malformed_path.open("w", encoding="utf-8", newline="") as csv_file:
        csv.writer(csv_file, delimiter=";").writerow(HEADERS)
        csv_file.write(
            '16-11-2026;16-11-2026;Acquisto;EXAMPLE;;;;2;-123,45;"unterminated\n'
        )

    missing = parse_with_plugin(plugin, missing_path)
    duplicate = parse_with_plugin(plugin, duplicate_path)
    malformed = parse_with_plugin(plugin, malformed_path)

    assert missing.errors[0].message == "missing required CSV header(s): Ticker"
    assert duplicate.errors[0].message == "CSV header names must be unique"
    assert malformed.errors[0].message.startswith("malformed CSV:")


def test_directa_plugin_is_discoverable_and_imports_asset_transactions(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = _write_directa_csv(tmp_path / "directa_import.csv", [_row()])
    target_path = tmp_path / "investment.yaml"
    target_path.write_text(
        yaml.safe_dump(
            {
                "name": "Test investment account",
                "type": "investment",
                "initialBalance": 0,
                "transactions": [],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    importer = TransactionImporter(example_plugin_dir)

    plan = importer.preview("directa-csv", csv_path, target_path)
    assert not plan.row_errors
    assert [row.source_row for row in plan.rows] == [5]
    result = importer.commit(plan)

    saved_account = yaml.safe_load(target_path.read_text(encoding="utf-8"))
    assert result.imported_rows == (5,)
    assert saved_account["transactions"] == [
        {
            "date": "2026-11-16",
            "type": "asset_buy",
            "symbol": "EXAMPLE",
            "name": "Example security",
            "quantity": 2.5,
            "price": 49.38,
        }
    ]
