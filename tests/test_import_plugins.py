"""Tests for the local CSV plugin contract and reference parser."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from portfolium.services.import_plugins import (
    PLUGIN_API_VERSION,
    PluginExecutionError,
    discover_plugins,
    parse_with_plugin,
)


EXAMPLE_CSV = (
    Path(__file__).parents[1]
    / "example_csv_transactions"
    / "example_bank_transactions.csv"
)


def test_external_example_plugin_parses_cash_trades_and_row_errors(
    example_plugin_dir: Path,
):
    registry = discover_plugins(example_plugin_dir)

    assert "example-csv" in registry.plugins
    result = parse_with_plugin(registry.plugins["example-csv"], EXAMPLE_CSV)

    assert [record.source_row for record in result.records] == [2, 3, 4]
    assert result.records[0].transaction.date == date(2025, 1, 2)
    assert result.records[0].transaction.amount == Decimal("1250.00")
    assert result.records[0].transaction.description == "Salary, monthly"
    assert result.records[1].transaction.type == "withdrawal"
    assert result.records[1].transaction.amount == Decimal("42.75")
    trade = result.records[2].transaction
    assert trade.type == "asset_buy"
    assert trade.symbol == "VT"
    assert trade.name == "Total World Stock ETF"
    assert trade.quantity == Decimal("2")
    assert trade.price == Decimal("110.50")
    assert trade.commission == Decimal("1.25")
    assert [(error.source_row, error.message) for error in result.errors] == [
        (5, "date must use YYYY-MM-DD format")
    ]


def test_discovery_reports_invalid_and_duplicate_external_plugins(tmp_path: Path):
    (tmp_path / "bad_version.py").write_text(
        "class Plugin:\n"
        "    api_version = 99\n"
        "    id = 'bad-version'\n"
        "    display_name = 'Bad version'\n"
        "    def parse(self, csv_path): pass\n"
        "plugin = Plugin()\n",
        encoding="utf-8",
    )
    (tmp_path / "missing_id.py").write_text(
        "class Plugin:\n"
        f"    api_version = {PLUGIN_API_VERSION}\n"
        "    display_name = 'Missing ID'\n"
        "    def parse(self, csv_path): pass\n"
        "plugin = Plugin()\n",
        encoding="utf-8",
    )
    (tmp_path / "duplicate_one.py").write_text(
        "class Plugin:\n"
        f"    api_version = {PLUGIN_API_VERSION}\n"
        "    id = 'duplicate'\n"
        "    display_name = 'First duplicate'\n"
        "    def parse(self, csv_path): pass\n"
        "plugin = Plugin()\n",
        encoding="utf-8",
    )
    (tmp_path / "duplicate_two.py").write_text(
        "class Plugin:\n"
        f"    api_version = {PLUGIN_API_VERSION}\n"
        "    id = 'duplicate'\n"
        "    display_name = 'Second duplicate'\n"
        "    def parse(self, csv_path): pass\n"
        "plugin = Plugin()\n",
        encoding="utf-8",
    )

    registry = discover_plugins(tmp_path)

    assert "bad-version" not in registry.plugins
    assert "duplicate" not in registry.plugins
    assert "example-csv" not in registry.plugins
    assert any(
        "unsupported plugin API version" in item.message
        for item in registry.diagnostics
    )
    assert any("non-empty string id" in item.message for item in registry.diagnostics)
    assert (
        sum(
            "duplicate plugin id 'duplicate'" in item.message
            for item in registry.diagnostics
        )
        == 2
    )


def test_discovery_reports_module_load_failures(tmp_path: Path):
    (tmp_path / "broken.py").write_text(
        "raise RuntimeError('broken module')\n", encoding="utf-8"
    )

    registry = discover_plugins(tmp_path)

    assert any("broken module" in item.message for item in registry.diagnostics)


def test_reference_parser_reports_missing_headers(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = tmp_path / "missing.csv"
    csv_path.write_text("date,amount\n2025-01-01,10\n", encoding="utf-8")
    plugin = discover_plugins(example_plugin_dir).plugins["example-csv"]

    result = parse_with_plugin(plugin, csv_path)

    assert not result.records
    assert result.errors[0].source_row == 1
    assert "missing required CSV header(s): type" in result.errors[0].message


def test_reference_parser_keeps_physical_row_numbers_after_blank_lines(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = tmp_path / "blank_lines.csv"
    csv_path.write_text(
        "date,type,amount\n2025-01-01,deposit,1\n\nnot-a-date,deposit,2\n",
        encoding="utf-8",
    )
    plugin = discover_plugins(example_plugin_dir).plugins["example-csv"]

    result = parse_with_plugin(plugin, csv_path)

    assert result.records[0].source_row == 2
    assert result.errors[0].source_row == 4


def test_reference_parser_reports_missing_fields_invalid_decimals_and_malformed_csv(
    tmp_path: Path, example_plugin_dir: Path
):
    csv_path = tmp_path / "invalid_rows.csv"
    csv_path.write_text(
        "date,type,amount\n"
        "2025-01-01,deposit,\n"
        "2025-01-02,withdrawal,not-a-number\n"
        '2025-01-03,deposit,8,"unterminated\n',
        encoding="utf-8",
    )
    plugin = discover_plugins(example_plugin_dir).plugins["example-csv"]

    result = parse_with_plugin(plugin, csv_path)

    assert not result.records
    assert result.errors[0].source_row == 2
    assert result.errors[0].message == "amount is required"
    assert result.errors[1].source_row == 3
    assert result.errors[1].message == "amount must be a decimal number"
    assert result.errors[2].source_row == 4
    assert result.errors[2].message.startswith("malformed CSV:")


def test_parse_with_plugin_reports_plugin_exception(tmp_path: Path):
    class BrokenPlugin:
        id = "broken"

        def parse(self, csv_path: Path):
            raise RuntimeError("could not decode")

    with pytest.raises(PluginExecutionError, match="could not decode"):
        parse_with_plugin(BrokenPlugin(), tmp_path / "unused.csv")


def test_parse_with_plugin_rejects_invalid_result(tmp_path: Path):
    class InvalidPlugin:
        id = "invalid"

        def parse(self, csv_path: Path):
            return {"records": [], "errors": []}

    with pytest.raises(PluginExecutionError, match="expected ParseResult"):
        parse_with_plugin(InvalidPlugin(), tmp_path / "unused.csv")
