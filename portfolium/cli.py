"""Console entry point for previewing and confirming CSV transaction imports."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from .services.import_plugins import NormalizedTransaction
    from .services.transaction_importer import ImportPlan


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m portfolium import",
        description="Preview or import transactions from a bank CSV file.",
    )
    parser.add_argument("--plugin", required=True, help="Discovered plugin ID")
    parser.add_argument("--csv", required=True, type=Path, help="Input CSV file")
    parser.add_argument(
        "--target", required=True, type=Path, help="Existing account YAML file"
    )
    parser.add_argument(
        "--plugins-dir",
        type=Path,
        help="Directory containing trusted local Python plugins",
    )
    parser.add_argument(
        "--exclude-row",
        type=int,
        action="append",
        default=[],
        help="Exclude this CSV row; may be supplied more than once",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Commit after regenerating the preview",
    )
    parser.add_argument(
        "--expect-preview",
        help="Required fingerprint from the matching preview invocation",
    )
    parser.add_argument(
        "--include-duplicates",
        action="store_true",
        help="Explicitly allow selected rows that match existing or earlier transactions",
    )
    return parser


def _transaction_summary(transaction: NormalizedTransaction) -> str:
    if transaction.amount is not None:
        return f"{transaction.type} {transaction.amount} {transaction.description or ''}".strip()
    trade = f"{transaction.type} {transaction.quantity} {transaction.symbol} @ {transaction.price}"
    if transaction.commission is not None:
        trade += f" + commission {transaction.commission}"
    if transaction.name:
        trade += f" — {transaction.name}"
    return trade


def _print_plan(plan: ImportPlan) -> None:
    print(f"Plugin: {plan.plugin_id}")
    print(f"Target: {plan.target_path}")
    print(f"Account type: {plan.account_type}")
    print(f"Preview fingerprint: {plan.fingerprint}")
    print("Transactions:")
    if not plan.rows:
        print("  (none valid)")
    for row in plan.rows:
        state = "selected" if row.included else "excluded"
        print(
            f"  row {row.source_row} [{state}] "
            f"{row.transaction.date.isoformat()} {_transaction_summary(row.transaction)}"
        )

    if plan.row_errors:
        print("Row errors:")
        for error in plan.row_errors:
            state = (
                "excluded" if error.source_row in plan.excluded_rows else "not excluded"
            )
            print(f"  row {error.source_row} [{state}]: {error.message}")

    if plan.duplicate_matches:
        print("Possible duplicates:")
        for match in plan.duplicate_matches:
            if match.existing_transaction is not None:
                previous = f"existing transaction {match.existing_transaction}"
            else:
                previous = f"CSV row {match.earlier_source_row}"
            print(f"  row {match.source_row} may match {previous}")


def _unexcluded_error_rows(plan: ImportPlan) -> list[int]:
    return [
        error.source_row
        for error in plan.row_errors
        if error.source_row not in plan.excluded_rows
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.confirm and not args.expect_preview:
        parser.error("--confirm requires --expect-preview from the matching preview")
    if args.expect_preview and not args.confirm:
        parser.error("--expect-preview can only be used with --confirm")
    if args.include_duplicates and not args.confirm:
        parser.error("--include-duplicates can only be used with --confirm")

    try:
        from .services.transaction_importer import (
            TransactionImportError,
            TransactionImporter,
        )
    except ImportError as error:
        print(f"ERROR: a required import dependency is unavailable: {error}")
        return 1

    importer = TransactionImporter(args.plugins_dir)
    try:
        plan = importer.preview(
            args.plugin,
            args.csv,
            args.target,
            excluded_rows=args.exclude_row,
        )
        _print_plan(plan)

        if args.confirm and plan.fingerprint != args.expect_preview:
            print(
                "ERROR: preview fingerprint changed; nothing was written. "
                "Review the new preview and confirm again."
            )
            return 3

        unexcluded_errors = _unexcluded_error_rows(plan)
        if unexcluded_errors:
            rows = ", ".join(str(row) for row in unexcluded_errors)
            print(f"ERROR: invalid rows must be excluded before import: {rows}")
            return 1

        if not any(row.included for row in plan.rows):
            print("ERROR: no valid transactions are selected for import")
            return 1

        if not args.confirm:
            print(
                "Preview only; no data was written. To confirm, repeat the same options with "
                f"--confirm --expect-preview {plan.fingerprint}."
            )
            return 0

        result = importer.commit(plan, allow_duplicates=args.include_duplicates)
    except TransactionImportError as error:
        print(f"ERROR: {error}")
        return 1
    except OSError as error:
        print(f"ERROR: {error}")
        return 1

    print(
        f"Imported {result.imported_count} transaction(s) into {result.target_path}. "
        f"Backup: {result.backup_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
