"""Tests for transaction import validation and safe YAML persistence."""

import csv
import os
import stat
from datetime import date
from pathlib import Path

import pytest
import yaml

from portfolium.models.portfolio import Portfolio
from portfolium.services.transaction_importer import (
    ImportCommitError,
    ImportPersistenceError,
    StaleImportPlanError,
    TransactionImporter,
)
from portfolium.services.yaml_loader import load_account


HEADERS = [
    "date",
    "type",
    "amount",
    "description",
    "category",
    "symbol",
    "name",
    "quantity",
    "price",
    "commission",
]


def _write_csv(tmp_path: Path, rows: list[list[str]]) -> Path:
    csv_path = tmp_path / "transactions.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(HEADERS)
        writer.writerows(rows)
    return csv_path


def _write_account(
    tmp_path: Path,
    account_type: str,
    transactions: list[dict] | None = None,
) -> Path:
    data = {
        "name": "Import Test Account",
        "type": account_type,
        "initialBalance": 1000.0,
        "customMetadata": {"keep": "this value"},
        "transactions": transactions or [],
    }
    if account_type == "planned":
        data["plannedExpenses"] = [
            {
                "name": "Goal",
                "expirationDate": date(2030, 1, 1),
                "estimatedAmount": 50.0,
            }
        ]
    if account_type == "emergency":
        data["targetCapital"] = 5000.0
    target_path = tmp_path / "account.yaml"
    target_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return target_path


@pytest.mark.parametrize("account_type", ["base", "investment", "planned", "emergency"])
def test_cash_transactions_round_trip_for_every_account_type(
    tmp_path: Path, account_type: str, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, account_type)
    csv_path = _write_csv(
        tmp_path,
        [
            [
                "2025-01-02",
                "deposit",
                "100.25",
                "Monthly contribution",
                "income",
                "",
                "",
                "",
                "",
                "",
            ],
            [
                "2025-01-03",
                "withdrawal",
                "20.25",
                "Small expense",
                "food",
                "",
                "",
                "",
                "",
                "",
            ],
        ],
    )
    target_path.chmod(0o640)
    original_mode = stat.S_IMODE(target_path.stat().st_mode)
    if os.name == "posix":
        assert original_mode == 0o640
    original_bytes = target_path.read_bytes()

    importer = TransactionImporter(example_plugin_dir)
    plan = importer.preview("example-csv", csv_path, target_path)
    assert not plan.row_errors
    assert (
        plan.fingerprint
        == importer.preview("example-csv", csv_path, target_path).fingerprint
    )

    result = importer.commit(plan)

    account = load_account(target_path)
    assert [transaction.type for transaction in account.transactions] == [
        "deposit",
        "withdrawal",
    ]
    if account_type == "base":
        assert [transaction.amount for transaction in account.transactions] == [
            100.25,
            -20.25,
        ]
    else:
        assert [transaction.amount for transaction in account.transactions] == [
            100.25,
            20.25,
        ]
    assert Portfolio([account]).get_account_cash_balance(account) == pytest.approx(
        1080.0
    )
    assert stat.S_IMODE(target_path.stat().st_mode) == original_mode
    assert result.imported_rows == (2, 3)
    assert result.backup_path.name.endswith(".yaml.bak")
    assert result.backup_path.read_bytes() == original_bytes
    assert yaml.safe_load(target_path.read_text(encoding="utf-8"))[
        "customMetadata"
    ] == {"keep": "this value"}


@pytest.mark.parametrize("account_type", ["investment", "planned", "emergency"])
def test_asset_transactions_round_trip_and_update_cash_and_holdings(
    tmp_path: Path, account_type: str, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, account_type)
    csv_path = _write_csv(
        tmp_path,
        [
            [
                "2025-01-02",
                "asset_buy",
                "",
                "Opening buy",
                "",
                "VT",
                "Global ETF",
                "2",
                "10",
                "1",
            ],
            [
                "2025-01-03",
                "asset_sell",
                "",
                "Partial sale",
                "",
                "VT",
                "Global ETF",
                "1",
                "12",
                "0.5",
            ],
        ],
    )
    importer = TransactionImporter(example_plugin_dir)

    plan = importer.preview("example-csv", csv_path, target_path)
    assert not plan.row_errors
    importer.commit(plan)

    account = load_account(target_path)
    portfolio = Portfolio([account])
    assert portfolio.get_account_cash_balance(account) == pytest.approx(990.5)
    assert portfolio.get_account_holdings(account)["VT"].quantity == pytest.approx(1.0)
    stored_transactions = yaml.safe_load(target_path.read_text(encoding="utf-8"))[
        "transactions"
    ]
    assert (
        stored_transactions[0]["ticker" if account_type != "investment" else "symbol"]
        == "VT"
    )
    assert (
        stored_transactions[0]["fees" if account_type != "investment" else "commission"]
        == 1.0
    )
    assert account.transactions[0].name == "Global ETF"


def test_base_account_asset_rows_must_be_excluded_before_commit(
    tmp_path: Path, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, "base")
    csv_path = _write_csv(
        tmp_path,
        [
            [
                "2025-01-02",
                "deposit",
                "100",
                "Valid deposit",
                "income",
                "",
                "",
                "",
                "",
                "",
            ],
            [
                "2025-01-03",
                "asset_buy",
                "",
                "Unsupported trade",
                "",
                "VT",
                "ETF",
                "1",
                "10",
                "0",
            ],
        ],
    )
    importer = TransactionImporter(example_plugin_dir)

    plan = importer.preview("example-csv", csv_path, target_path)

    assert [error.source_row for error in plan.row_errors] == [3]
    with pytest.raises(ImportCommitError, match="invalid rows must be excluded"):
        importer.commit(plan)

    excluded_plan = importer.preview(
        "example-csv", csv_path, target_path, excluded_rows={3}
    )
    result = importer.commit(excluded_plan)
    assert result.imported_rows == (2,)
    assert len(load_account(target_path).transactions) == 1


def test_duplicate_warnings_include_existing_and_earlier_csv_matches(
    tmp_path: Path, example_plugin_dir: Path
):
    existing = {
        "date": date(2025, 1, 2),
        "description": "Coffee, lunch",
        "category": "food",
        "amount": -10.0,
    }
    target_path = _write_account(tmp_path, "base", [existing])
    csv_path = _write_csv(
        tmp_path,
        [
            [
                "2025-01-02",
                "withdrawal",
                "10",
                "Coffee, lunch",
                "food",
                "",
                "",
                "",
                "",
                "",
            ],
            ["2025-01-04", "deposit", "5", "Refund", "other", "", "", "", "", ""],
            ["2025-01-04", "deposit", "5", "Refund", "other", "", "", "", "", ""],
        ],
    )
    importer = TransactionImporter(example_plugin_dir)

    plan = importer.preview("example-csv", csv_path, target_path)

    assert any(
        match.source_row == 2 and match.existing_transaction == 1
        for match in plan.duplicate_matches
    )
    assert any(
        match.source_row == 4 and match.earlier_source_row == 3
        for match in plan.duplicate_matches
    )
    with pytest.raises(ImportCommitError, match="explicit confirmation"):
        importer.commit(plan)
    result = importer.commit(plan, allow_duplicates=True)
    assert result.imported_rows == (2, 3, 4)


def test_excluding_first_csv_match_removes_same_file_duplicate_warning(
    tmp_path: Path, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, "base")
    csv_path = _write_csv(
        tmp_path,
        [
            ["2025-01-04", "deposit", "5", "Refund", "other", "", "", "", "", ""],
            ["2025-01-04", "deposit", "5", "Refund", "other", "", "", "", "", ""],
        ],
    )

    plan = TransactionImporter(example_plugin_dir).preview(
        "example-csv", csv_path, target_path, excluded_rows={2}
    )

    assert not plan.duplicate_matches
    assert [row.source_row for row in plan.rows if row.included] == [3]


def test_target_change_after_preview_is_rejected_without_backup(
    tmp_path: Path, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, "base")
    csv_path = _write_csv(
        tmp_path,
        [["2025-01-02", "deposit", "10", "Deposit", "income", "", "", "", "", ""]],
    )
    importer = TransactionImporter(example_plugin_dir)
    plan = importer.preview("example-csv", csv_path, target_path)
    target_path.write_text(
        target_path.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8"
    )

    with pytest.raises(StaleImportPlanError, match="changed since preview"):
        importer.commit(plan)
    assert not list(tmp_path.glob("*.yaml.bak"))


def test_backup_failure_does_not_claim_import_success(
    tmp_path: Path, monkeypatch, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, "base")
    original_bytes = target_path.read_bytes()
    csv_path = _write_csv(
        tmp_path,
        [["2025-01-02", "deposit", "10", "Deposit", "income", "", "", "", "", ""]],
    )
    importer = TransactionImporter(example_plugin_dir)
    plan = importer.preview("example-csv", csv_path, target_path)

    def fail_backup(*args, **kwargs):
        raise OSError("backup denied")

    monkeypatch.setattr(
        "portfolium.services.transaction_importer._write_backup", fail_backup
    )
    with pytest.raises(ImportPersistenceError, match="could not create account backup"):
        importer.commit(plan)
    assert target_path.read_bytes() == original_bytes


def test_atomic_write_failure_keeps_original_and_created_backup(
    tmp_path: Path, monkeypatch, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, "base")
    original_bytes = target_path.read_bytes()
    csv_path = _write_csv(
        tmp_path,
        [["2025-01-02", "deposit", "10", "Deposit", "income", "", "", "", "", ""]],
    )
    importer = TransactionImporter(example_plugin_dir)
    plan = importer.preview("example-csv", csv_path, target_path)

    def fail_replace(*args, **kwargs):
        raise OSError("disk write failed")

    monkeypatch.setattr(
        "portfolium.services.transaction_importer._write_atomic", fail_replace
    )
    with pytest.raises(ImportPersistenceError, match="could not replace account YAML"):
        importer.commit(plan)
    assert target_path.read_bytes() == original_bytes
    backups = list(tmp_path.glob("*.yaml.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == original_bytes


def test_unrepresentable_decimal_is_a_row_error(
    tmp_path: Path, example_plugin_dir: Path
):
    target_path = _write_account(tmp_path, "base")
    csv_path = _write_csv(
        tmp_path,
        [
            [
                "2025-01-02",
                "deposit",
                "0.123456789012345678901",
                "Precise amount",
                "income",
                "",
                "",
                "",
                "",
                "",
            ]
        ],
    )

    plan = TransactionImporter(example_plugin_dir).preview(
        "example-csv", csv_path, target_path
    )

    assert not plan.rows
    assert plan.row_errors[0].source_row == 2
    assert "lose precision" in plan.row_errors[0].message
