"""Tests for the Fineco Bank CSV importer."""

import csv
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from portfolium.services.import_plugins import discover_plugins, parse_with_plugin
from portfolium.services.transaction_importer import TransactionImporter


HEADERS = [
    "Data_Operazione",
    "Data_Valuta",
    "Entrate",
    "Uscite",
    "Descrizione",
    "Descrizione_Completa",
    "Stato",
    "Moneymap",
]


def _write_fineco_csv(path: Path, rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as csv_file:
        csv_file.write("Fineco movements export\nPeriod: anonymized\n\n")
        writer = csv.writer(csv_file)
        writer.writerow(HEADERS)
        writer.writerows(rows)
    return path


def _plugin(plugin_dir: Path):
    return discover_plugins(plugin_dir).plugins["fineco-csv"]


def test_fineco_plugin_parses_metadata_dates_signed_amounts_and_descriptions(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = _write_fineco_csv(
        tmp_path / "fineco.csv",
        [
            [
                "02/12/2026",
                "01/12/2026",
                "125.50",
                "",
                "Bonifico, entrata",
                "Ordinante: Example, Inc.",
                "Contabilizzato",
                "Altre Entrate",
            ],
            [
                "03/12/2026",
                "02/12/2026",
                "",
                "-18.25",
                "Pagamento carta",
                "Negozio di esempio",
                "Contabilizzato",
                "Alimentari",
            ],
        ],
    )

    result = parse_with_plugin(_plugin(example_plugin_dir), csv_path)

    assert not result.errors
    assert [record.source_row for record in result.records] == [5, 6]
    deposit, withdrawal = [record.transaction for record in result.records]
    assert deposit.date == date(2026, 12, 2)
    assert deposit.type == "deposit"
    assert deposit.amount == Decimal("125.50")
    assert deposit.description == "Bonifico, entrata — Ordinante: Example, Inc."
    assert deposit.category == "Altre Entrate"
    assert withdrawal.type == "withdrawal"
    assert withdrawal.amount == Decimal("18.25")
    assert withdrawal.description == "Pagamento carta — Negozio di esempio"
    assert withdrawal.category == "Alimentari"


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (
            ["02/12/2026", "02/12/2026", "10", "", "Incoming", "", "In attesa", ""],
            "movement is not booked",
        ),
        (
            ["02/12/2026", "02/12/2026", "10", "-3", "Both", "", "Contabilizzato", ""],
            "exactly one of Entrate or Uscite",
        ),
        (
            [
                "02/12/2026",
                "02/12/2026",
                "-10",
                "",
                "Negative",
                "",
                "Contabilizzato",
                "",
            ],
            "Entrate must be greater than zero",
        ),
        (
            ["02/12/2026", "02/12/2026", "", "3", "Positive", "", "Contabilizzato", ""],
            "Uscite must be less than zero",
        ),
        (
            [
                "02/12/2026",
                "02/12/2026",
                "1,25",
                "",
                "Comma decimal",
                "",
                "Contabilizzato",
                "",
            ],
            "decimal number with '.'",
        ),
        (
            [
                "2026-12-02",
                "02/12/2026",
                "10",
                "",
                "Wrong date",
                "",
                "Contabilizzato",
                "",
            ],
            "DD/MM/YYYY",
        ),
    ],
)
def test_fineco_plugin_reports_unbooked_and_ambiguous_rows(
    tmp_path: Path,
    example_plugin_dir: Path,
    row: list[str],
    message: str,
):
    csv_path = _write_fineco_csv(tmp_path / "fineco_invalid.csv", [row])

    result = parse_with_plugin(_plugin(example_plugin_dir), csv_path)

    assert not result.records
    assert result.errors[0].source_row == 5
    assert message in result.errors[0].message


def test_fineco_plugin_reports_missing_duplicate_and_malformed_headers(
    tmp_path: Path, example_plugin_dir: Path
):
    plugin = _plugin(example_plugin_dir)
    missing_path = tmp_path / "missing.csv"
    missing_path.write_text(",".join(HEADERS[:-1]) + "\n", encoding="utf-8")
    duplicate_path = tmp_path / "duplicate.csv"
    duplicate_path.write_text(
        ",".join([*HEADERS[:-1], "Data_Operazione"]) + "\n", encoding="utf-8"
    )
    malformed_path = tmp_path / "malformed.csv"
    malformed_path.write_text(
        ",".join(HEADERS) + '\n02/12/2026,02/12/2026,10,,"unterminated\n',
        encoding="utf-8",
    )

    missing = parse_with_plugin(plugin, missing_path)
    duplicate = parse_with_plugin(plugin, duplicate_path)
    malformed = parse_with_plugin(plugin, malformed_path)

    assert missing.errors[0].source_row == 1
    assert "missing required CSV header(s): Moneymap" in missing.errors[0].message
    assert duplicate.errors[0].source_row == 1
    assert duplicate.errors[0].message == "CSV header names must be unique"
    assert malformed.errors[0].source_row == 2
    assert malformed.errors[0].message.startswith("malformed CSV:")


def test_fineco_plugin_is_discoverable_and_imports_transactions(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = _write_fineco_csv(
        tmp_path / "fineco_import.csv",
        [
            [
                "02/12/2026",
                "02/12/2026",
                "120.00",
                "",
                "Salary",
                "Monthly salary",
                "Contabilizzato",
                "Income",
            ]
        ],
    )
    target_path = tmp_path / "account.yaml"
    target_path.write_text(
        yaml.safe_dump(
            {
                "name": "Test account",
                "type": "base",
                "initialBalance": 0,
                "transactions": [],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    importer = TransactionImporter(example_plugin_dir)

    plan = importer.preview("fineco-csv", csv_path, target_path)
    assert not plan.row_errors
    assert [row.source_row for row in plan.rows] == [5]
    result = importer.commit(plan)

    saved_account = yaml.safe_load(target_path.read_text(encoding="utf-8"))
    assert result.imported_rows == (5,)
    assert saved_account["transactions"] == [
        {
            "date": "2026-12-02",
            "amount": 120.0,
            "description": "Salary — Monthly salary",
            "category": "Income",
        }
    ]
