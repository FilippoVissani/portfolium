"""Qt tests for CSV import review and post-write refresh handling."""

import csv
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import yaml
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMainWindow, QMessageBox

from portfolium.services.import_plugins import discover_plugins
from portfolium.services.transaction_importer import ImportResult, TransactionImporter
from portfolium.views.import_dialog import ImportDialog
from portfolium.views.main_window import MainWindow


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


def _write_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(HEADERS)
        writer.writerows(rows)


def _make_dialog(
    tmp_path: Path,
    qtbot,
    target_data: dict,
    rows: list[list[str]],
    example_plugin_dir: Path,
):
    target_path = tmp_path / "account.yaml"
    target_path.write_text(yaml.safe_dump(target_data), encoding="utf-8")
    csv_path = tmp_path / "bank.csv"
    _write_csv(csv_path, rows)
    controller = SimpleNamespace(data_directory=tmp_path)
    plugin_registry = discover_plugins(example_plugin_dir)
    dialog = ImportDialog(
        controller,
        importer=TransactionImporter(
            example_plugin_dir, plugin_registry=plugin_registry
        ),
        plugin_registry=plugin_registry,
    )
    qtbot.addWidget(dialog)
    example_plugin_index = dialog.plugin_combo.findData("example-csv")
    assert example_plugin_index >= 0
    dialog.plugin_combo.setCurrentIndex(example_plugin_index)
    dialog.csv_path_edit.setText(str(csv_path))
    return dialog, target_path


def test_invalid_rows_require_explicit_exclusion_and_import_success(
    qtbot, tmp_path: Path, monkeypatch, example_plugin_dir: Path
):
    dialog, target_path = _make_dialog(
        tmp_path,
        qtbot,
        {
            "name": "Base",
            "type": "base",
            "initialBalance": 0,
            "transactions": [],
        },
        [
            ["2025-01-02", "deposit", "10", "Valid", "income", "", "", "", "", ""],
            ["invalid-date", "deposit", "5", "Bad date", "income", "", "", "", "", ""],
        ],
        example_plugin_dir,
    )
    original_bytes = target_path.read_bytes()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))

    dialog._preview()

    assert dialog.rows_table.rowCount() == 2
    dialog._commit()
    assert warnings
    assert target_path.read_bytes() == original_bytes

    dialog.rows_table.item(1, 0).setCheckState(Qt.Checked)
    assert not dialog.import_button.isEnabled()
    dialog._preview()
    assert dialog.import_plan.excluded_rows == frozenset({3})
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)

    dialog._commit()

    assert dialog.import_result is not None
    assert dialog.import_result.imported_rows == (2,)
    assert (
        len(yaml.safe_load(target_path.read_text(encoding="utf-8"))["transactions"])
        == 1
    )


def test_possible_duplicates_require_acknowledgment_and_cancel_writes_nothing(
    qtbot, tmp_path: Path, monkeypatch, example_plugin_dir: Path
):
    existing = {
        "date": date(2025, 1, 2),
        "description": "Deposit",
        "category": "income",
        "amount": 10.0,
    }
    dialog, target_path = _make_dialog(
        tmp_path,
        qtbot,
        {
            "name": "Base",
            "type": "base",
            "initialBalance": 0,
            "transactions": [existing],
        },
        [["2025-01-02", "deposit", "10", "Deposit", "income", "", "", "", "", ""]],
        example_plugin_dir,
    )
    original_bytes = target_path.read_bytes()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    dialog._preview()

    assert dialog.import_plan.duplicate_matches
    assert dialog.duplicate_acknowledgment.isEnabled()
    dialog._commit()
    assert warnings
    assert target_path.read_bytes() == original_bytes

    dialog.duplicate_acknowledgment.setChecked(True)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Cancel)
    dialog._commit()
    assert target_path.read_bytes() == original_bytes
    assert dialog.import_result is None


def test_reload_failure_is_reported_as_post_write_failure(
    qtbot, tmp_path: Path, monkeypatch
):
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    qtbot.addWidget(window)
    messages = []
    status_messages = []
    window.controller = SimpleNamespace(
        reload_portfolio=lambda: (_ for _ in ()).throw(ValueError("bad YAML"))
    )
    window._status = SimpleNamespace(showMessage=status_messages.append)
    refresh_calls = []
    window._refresh = lambda: refresh_calls.append(True)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args))
    result = ImportResult(
        target_path=tmp_path / "account.yaml",
        backup_path=tmp_path / "account.yaml.backup.yaml.bak",
        imported_rows=(2,),
    )

    window._handle_import_result(result)

    assert status_messages == ["Import saved; account reload failed"]
    assert messages
    assert "transactions were written" in messages[0][2]
    assert "bad YAML" in messages[0][2]
    assert not refresh_calls
    window.close()


def test_successful_reload_refreshes_pages_after_import(
    qtbot, tmp_path: Path, monkeypatch
):
    window = MainWindow.__new__(MainWindow)
    QMainWindow.__init__(window)
    qtbot.addWidget(window)
    reload_calls = []
    refresh_calls = []
    information = []
    window.controller = SimpleNamespace(
        reload_portfolio=lambda: reload_calls.append(True)
    )
    window._status = SimpleNamespace(showMessage=lambda _message: None)
    window._refresh = lambda: refresh_calls.append(True)
    monkeypatch.setattr(
        QMessageBox, "information", lambda *args: information.append(args)
    )

    window._handle_import_result(
        ImportResult(
            target_path=tmp_path / "account.yaml",
            backup_path=tmp_path / "account.yaml.backup.yaml.bak",
            imported_rows=(2, 3),
        )
    )

    assert reload_calls == [True]
    assert refresh_calls == [True]
    assert information
    assert "Imported 2 transaction(s)" in information[0][2]
    window.close()
