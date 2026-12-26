"""Tests for the console transaction import workflow."""

import csv
from datetime import date
from pathlib import Path

import pytest
import yaml

from portfolium.cli import main
from portfolium import __main__ as app_main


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


def _write_csv(path: Path, rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(HEADERS)
        writer.writerows(rows)
    return path


def _write_target(path: Path, transactions: list[dict] | None = None) -> Path:
    path.write_text(
        yaml.safe_dump(
            {
                "name": "CLI Test Account",
                "type": "base",
                "initialBalance": 0,
                "transactions": transactions or [],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def _args(csv_path: Path, target_path: Path, plugins_dir: Path) -> list[str]:
    return [
        "--plugin",
        "example-csv",
        "--csv",
        str(csv_path),
        "--target",
        str(target_path),
        "--plugins-dir",
        str(plugins_dir),
    ]


def _fingerprint(output: str) -> str:
    for line in output.splitlines():
        if line.startswith("Preview fingerprint: "):
            return line.split(": ", 1)[1]
    raise AssertionError("CLI preview did not print a fingerprint")


def test_cli_previews_without_writing_then_confirms_with_matching_fingerprint(
    tmp_path: Path, capsys, example_plugin_dir: Path
):
    csv_path = _write_csv(
        tmp_path / "rows.csv",
        [["2025-01-02", "deposit", "15.50", "Pay", "income", "", "", "", "", ""]],
    )
    target_path = _write_target(tmp_path / "account.yaml")
    original_bytes = target_path.read_bytes()
    arguments = _args(csv_path, target_path, example_plugin_dir)

    assert main(arguments) == 0
    preview_output = capsys.readouterr().out
    fingerprint = _fingerprint(preview_output)
    assert "Preview only; no data was written" in preview_output
    assert target_path.read_bytes() == original_bytes

    assert main(arguments + ["--confirm", "--expect-preview", fingerprint]) == 0
    confirm_output = capsys.readouterr().out
    assert "Imported 1 transaction(s)" in confirm_output
    assert (
        len(yaml.safe_load(target_path.read_text(encoding="utf-8"))["transactions"])
        == 1
    )
    assert len(list(tmp_path.glob("*.yaml.bak"))) == 1


def test_cli_refuses_confirmation_when_preview_fingerprint_changed(
    tmp_path: Path, capsys, example_plugin_dir: Path
):
    csv_path = _write_csv(
        tmp_path / "rows.csv",
        [["2025-01-02", "deposit", "15", "Pay", "income", "", "", "", "", ""]],
    )
    target_path = _write_target(tmp_path / "account.yaml")
    arguments = _args(csv_path, target_path, example_plugin_dir)
    assert main(arguments) == 0
    fingerprint = _fingerprint(capsys.readouterr().out)
    target_path.write_text(
        target_path.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8"
    )

    assert main(arguments + ["--confirm", "--expect-preview", fingerprint]) == 3
    assert "nothing was written" in capsys.readouterr().out
    assert yaml.safe_load(target_path.read_text(encoding="utf-8"))["transactions"] == []


def test_cli_requires_explicit_duplicate_inclusion(
    tmp_path: Path, capsys, example_plugin_dir: Path
):
    existing = {
        "date": date(2025, 1, 2),
        "description": "Pay",
        "category": "income",
        "amount": 15.0,
    }
    csv_path = _write_csv(
        tmp_path / "rows.csv",
        [["2025-01-02", "deposit", "15", "Pay", "income", "", "", "", "", ""]],
    )
    target_path = _write_target(tmp_path / "account.yaml", [existing])
    original_bytes = target_path.read_bytes()
    arguments = _args(csv_path, target_path, example_plugin_dir)
    assert main(arguments) == 0
    fingerprint = _fingerprint(capsys.readouterr().out)

    assert main(arguments + ["--confirm", "--expect-preview", fingerprint]) == 1
    assert "explicit confirmation" in capsys.readouterr().out
    assert target_path.read_bytes() == original_bytes

    assert (
        main(
            arguments
            + ["--confirm", "--expect-preview", fingerprint, "--include-duplicates"]
        )
        == 0
    )
    assert (
        len(yaml.safe_load(target_path.read_text(encoding="utf-8"))["transactions"])
        == 2
    )


def test_cli_invalid_rows_must_be_excluded_for_confirmation(
    tmp_path: Path, capsys, example_plugin_dir: Path
):
    csv_path = _write_csv(
        tmp_path / "rows.csv",
        [
            ["2025-01-02", "deposit", "15", "Pay", "income", "", "", "", "", ""],
            ["invalid-date", "deposit", "5", "Bad", "other", "", "", "", "", ""],
        ],
    )
    target_path = _write_target(tmp_path / "account.yaml")
    arguments = _args(csv_path, target_path, example_plugin_dir)

    assert main(arguments) == 1
    assert "row 3 [not excluded]" in capsys.readouterr().out

    excluded_arguments = arguments + ["--exclude-row", "3"]
    assert main(excluded_arguments) == 0
    fingerprint = _fingerprint(capsys.readouterr().out)
    assert (
        main(excluded_arguments + ["--confirm", "--expect-preview", fingerprint]) == 0
    )
    transactions = yaml.safe_load(target_path.read_text(encoding="utf-8"))[
        "transactions"
    ]
    assert len(transactions) == 1


def test_cli_rejects_confirmation_without_expected_fingerprint():
    with pytest.raises(SystemExit) as error:
        main(
            [
                "--plugin",
                "example-csv",
                "--csv",
                "rows.csv",
                "--target",
                "account.yaml",
                "--confirm",
            ]
        )

    assert error.value.code == 2


def test_module_dispatches_import_subcommand_without_desktop_startup(
    monkeypatch, tmp_path: Path
):
    monkeypatch.chdir(tmp_path)
    received = []
    monkeypatch.setattr(
        "portfolium.cli.main",
        lambda arguments: received.append(arguments) or 17,
    )

    assert app_main.main(["import", "--plugin", "example-csv"]) == 17
    assert received == [["--plugin", "example-csv"]]


def test_module_preserves_existing_desktop_data_directory_argument(monkeypatch):
    received = []
    monkeypatch.setattr(
        app_main,
        "_run_desktop",
        lambda arguments: received.append(arguments) or 0,
    )

    assert app_main.main(["/path/to/data"]) == 0
    assert received == [["/path/to/data"]]
