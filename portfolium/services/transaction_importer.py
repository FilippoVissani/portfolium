"""Preview, validate, and safely append plugin transactions to account YAML."""

from __future__ import annotations

import hashlib
import json
import math
import os
import stat
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Iterable

import yaml

from ..models.account import Account, Transaction
from .import_plugins import (
    NormalizedTransaction,
    PluginExecutionError,
    PluginRegistry,
    RowError,
    discover_plugins,
    parse_with_plugin,
)
from .yaml_loader import load_account


ACCOUNT_TYPES = {"base", "investment", "planned", "emergency"}
CASH_TYPES = {"deposit", "withdrawal"}
ASSET_TYPES = {"asset_buy", "asset_sell"}
TRANSACTION_TYPES = CASH_TYPES | ASSET_TYPES


class TransactionImportError(Exception):
    """Base error for a preview or transaction import failure."""


class ImportPreviewError(TransactionImportError):
    """Raised when an import preview cannot be created."""


class ImportCommitError(TransactionImportError):
    """Raised when a preview cannot be committed safely."""


class StaleImportPlanError(ImportCommitError):
    """Raised when the account YAML changed since the preview was made."""


class ImportPersistenceError(ImportCommitError):
    """Raised when backup or atomic replacement could not be completed."""


@dataclass(frozen=True)
class ImportPreviewRow:
    source_row: int
    transaction: NormalizedTransaction
    included: bool


@dataclass(frozen=True)
class DuplicateMatch:
    source_row: int
    existing_transaction: int | None = None
    earlier_source_row: int | None = None


@dataclass(frozen=True)
class ImportPlan:
    plugin_id: str
    csv_path: Path
    target_path: Path
    account_type: str
    excluded_rows: frozenset[int]
    rows: tuple[ImportPreviewRow, ...]
    row_errors: tuple[RowError, ...]
    duplicate_matches: tuple[DuplicateMatch, ...]
    target_fingerprint: str
    fingerprint: str


@dataclass(frozen=True)
class ImportResult:
    target_path: Path
    backup_path: Path
    imported_rows: tuple[int, ...]

    @property
    def imported_count(self) -> int:
        return len(self.imported_rows)


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _decimal_text(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def _normalized_payload(transaction: NormalizedTransaction) -> dict[str, object]:
    return {
        "date": transaction.date.isoformat()
        if isinstance(transaction.date, date)
        else str(transaction.date),
        "type": transaction.type,
        "amount": _decimal_text(transaction.amount),
        "description": transaction.description,
        "category": transaction.category,
        "symbol": transaction.symbol,
        "name": transaction.name,
        "quantity": _decimal_text(transaction.quantity),
        "price": _decimal_text(transaction.price),
        "commission": _decimal_text(transaction.commission),
    }


def _safe_float(value: Decimal, field: str) -> tuple[float | None, str | None]:
    if not isinstance(value, Decimal) or not value.is_finite():
        return None, f"{field} must be a finite decimal value"
    try:
        converted = float(value)
    except (OverflowError, ValueError):
        return None, f"{field} cannot be represented by the account loader"
    if not math.isfinite(converted) or (value != 0 and converted == 0):
        return None, f"{field} cannot be represented by the account loader"
    if Decimal(str(converted)) != value:
        return None, f"{field} would lose precision in the account loader"
    return converted, None


def _validate_transaction(
    transaction: NormalizedTransaction, account_type: str
) -> str | None:
    if not isinstance(transaction.date, date) or isinstance(transaction.date, datetime):
        return "date must be a calendar date"
    if (
        not isinstance(transaction.type, str)
        or transaction.type not in TRANSACTION_TYPES
    ):
        return f"unsupported transaction type: {transaction.type!r}"

    for field in ("description", "category", "symbol", "name"):
        value = getattr(transaction, field)
        if value is not None and not isinstance(value, str):
            return f"{field} must be text when provided"

    if transaction.type in CASH_TYPES:
        if transaction.amount is None:
            return "amount is required for cash transactions"
        _, error = _safe_float(transaction.amount, "amount")
        if error:
            return error
        if transaction.amount <= 0:
            return "amount must be greater than zero"
        if any(
            value is not None
            for value in (
                transaction.symbol,
                transaction.name,
                transaction.quantity,
                transaction.price,
                transaction.commission,
            )
        ):
            return "cash transactions cannot include asset fields"
        return None

    if account_type == "base":
        return "asset transactions are not supported by base accounts"
    if not transaction.symbol or not transaction.symbol.strip():
        return "symbol is required for asset transactions"
    if transaction.amount is not None:
        return "asset transactions cannot include a cash amount"
    if transaction.quantity is None:
        return "quantity is required for asset transactions"
    _, error = _safe_float(transaction.quantity, "quantity")
    if error:
        return error
    if transaction.quantity <= 0:
        return "quantity must be greater than zero"
    if transaction.price is None:
        return "price is required for asset transactions"
    _, error = _safe_float(transaction.price, "price")
    if error:
        return error
    if transaction.price < 0:
        return "price cannot be negative"
    if transaction.commission is not None:
        _, error = _safe_float(transaction.commission, "commission")
        if error:
            return error
        if transaction.commission < 0:
            return "commission cannot be negative"
    return None


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def _canonical_transaction(
    transaction: NormalizedTransaction | Transaction, account_type: str
) -> tuple[object, ...]:
    if isinstance(transaction, Transaction):
        txn_type = transaction.type
        amount = transaction.amount
        if account_type == "base" and amount is not None:
            txn_type = "deposit" if amount >= 0 else "withdrawal"
            amount = abs(amount)
        normalized = NormalizedTransaction(
            date=transaction.date,
            type=txn_type or "",
            amount=Decimal(str(amount)) if amount is not None else None,
            description=_optional_text(transaction.description),
            category=_optional_text(transaction.category),
            symbol=_optional_text(transaction.symbol),
            name=_optional_text(transaction.name),
            quantity=Decimal(str(transaction.quantity))
            if transaction.quantity is not None
            else None,
            price=Decimal(str(transaction.price))
            if transaction.price is not None
            else None,
            commission=Decimal(str(transaction.commission))
            if transaction.commission is not None
            else None,
        )
    else:
        normalized = transaction

    amount = normalized.amount
    if account_type == "base" and amount is not None:
        amount = abs(amount)
    symbol = _optional_text(normalized.symbol)
    if symbol is not None:
        symbol = symbol.upper()
    commission = normalized.commission
    if normalized.type in ASSET_TYPES and commission is None:
        commission = Decimal(0)
    name = _optional_text(normalized.name)
    if normalized.type in ASSET_TYPES and name is None:
        name = _optional_text(normalized.description)
    return (
        normalized.date.isoformat(),
        normalized.type,
        amount,
        _optional_text(normalized.description),
        _optional_text(normalized.category),
        symbol,
        name,
        normalized.quantity,
        normalized.price,
        commission,
    )


def _to_yaml_transaction(
    transaction: NormalizedTransaction, account_type: str
) -> dict[str, object]:
    raw: dict[str, object] = {"date": transaction.date.isoformat()}
    if transaction.type in CASH_TYPES:
        amount = float(transaction.amount)
        if account_type == "base":
            raw["amount"] = amount if transaction.type == "deposit" else -amount
        else:
            raw["type"] = transaction.type
            raw["amount"] = amount
        description = _optional_text(transaction.description)
        category = _optional_text(transaction.category)
        if description is not None:
            raw["description"] = description
        if category is not None:
            raw["category"] = category
    else:
        raw["type"] = transaction.type
        name = _optional_text(transaction.name)
        description = _optional_text(transaction.description)
        category = _optional_text(transaction.category)
        if name is not None:
            raw["name"] = name
        if description is not None:
            raw["description"] = description
        if category is not None:
            raw["category"] = category
        raw["ticker" if account_type in {"planned", "emergency"} else "symbol"] = (
            transaction.symbol.strip()
        )
        raw["quantity"] = float(transaction.quantity)
        raw["price"] = float(transaction.price)
        if transaction.commission is not None:
            raw[
                "fees" if account_type in {"planned", "emergency"} else "commission"
            ] = float(transaction.commission)

    return raw


def _read_validated_target(target_path: Path) -> tuple[Path, bytes, dict, Account]:
    try:
        resolved = Path(target_path).resolve(strict=True)
    except OSError as error:
        raise ImportPreviewError(
            f"account YAML does not exist: {target_path}"
        ) from error
    if not resolved.is_file() or resolved.suffix != ".yaml":
        raise ImportPreviewError("target must be an existing .yaml account file")

    try:
        original_bytes = resolved.read_bytes()
        raw_data = yaml.safe_load(original_bytes.decode("utf-8"))
        account = load_account(resolved)
        if resolved.read_bytes() != original_bytes:
            raise ImportPreviewError("account YAML changed while creating the preview")
    except ImportPreviewError:
        raise
    except Exception as error:
        raise ImportPreviewError(
            f"could not load target account YAML: {error}"
        ) from error

    if not isinstance(raw_data, dict):
        raise ImportPreviewError("account YAML must contain a mapping")
    transactions = raw_data.get("transactions", [])
    if not isinstance(transactions, list) or not all(
        isinstance(item, dict) for item in transactions
    ):
        raise ImportPreviewError("account YAML transactions must be a list of mappings")
    if account.type not in ACCOUNT_TYPES:
        raise ImportPreviewError(f"unsupported target account type: {account.type!r}")
    return resolved, original_bytes, raw_data, account


def _backup_path(target_path: Path, timestamp: str, attempt: int) -> Path:
    return target_path.with_name(f"{target_path.name}.{timestamp}.{attempt}.yaml.bak")


def _write_backup(target_path: Path, content: bytes, mode: int) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    attempt = 0
    while True:
        backup_path = _backup_path(target_path, timestamp, attempt)
        try:
            descriptor = os.open(
                backup_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                mode,
            )
        except FileExistsError:
            attempt += 1
            continue
        try:
            with os.fdopen(descriptor, "wb") as backup_file:
                backup_file.write(content)
                backup_file.flush()
                os.fsync(backup_file.fileno())
        except OSError:
            try:
                backup_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return backup_path


def _write_atomic(
    target_path: Path,
    content: bytes,
    expected_target_fingerprint: str,
    mode: int,
) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target_path.name}.", suffix=".tmp", dir=target_path.parent
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as staged_file:
            staged_file.write(content)
            staged_file.flush()
            os.fsync(staged_file.fileno())
        os.chmod(temporary_path, mode)
        try:
            current_bytes = target_path.read_bytes()
        except FileNotFoundError as error:
            raise StaleImportPlanError(
                "account YAML changed since preview; create a new preview"
            ) from error
        if _sha256(current_bytes) != expected_target_fingerprint:
            raise StaleImportPlanError(
                "account YAML changed since preview; create a new preview"
            )
        os.replace(temporary_path, target_path)
    finally:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass


class TransactionImporter:
    """Shared service used by the desktop and command-line import workflows."""

    def __init__(
        self,
        plugins_dir: Path | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        self.plugins_dir = Path(plugins_dir) if plugins_dir is not None else None
        self.plugin_registry = plugin_registry

    def preview(
        self,
        plugin_id: str,
        csv_path: Path,
        target_path: Path,
        excluded_rows: Iterable[int] = (),
    ) -> ImportPlan:
        excluded = frozenset(excluded_rows)
        if any(type(row) is not int or row < 1 for row in excluded):
            raise ImportPreviewError(
                "excluded source row numbers must be positive integers"
            )

        registry = self.plugin_registry or discover_plugins(self.plugins_dir)
        plugin = registry.plugins.get(plugin_id)
        if plugin is None:
            details = "; ".join(item.message for item in registry.diagnostics)
            suffix = f" Plugin diagnostics: {details}" if details else ""
            raise ImportPreviewError(
                f"unknown or unavailable plugin {plugin_id!r}.{suffix}"
            )

        csv_path = Path(csv_path).resolve()
        try:
            if not csv_path.is_file():
                raise ImportPreviewError(f"CSV file does not exist: {csv_path}")
            parse_result = parse_with_plugin(plugin, csv_path)
        except PluginExecutionError as error:
            raise ImportPreviewError(str(error)) from error
        except OSError as error:
            raise ImportPreviewError(f"could not read CSV file: {error}") from error

        resolved_target, original_bytes, _, account = _read_validated_target(
            Path(target_path)
        )
        if account.type not in ACCOUNT_TYPES:
            raise ImportPreviewError(
                f"unsupported target account type: {account.type!r}"
            )

        row_errors = list(parse_result.errors)
        valid_rows: list[ImportPreviewRow] = []
        for parsed in parse_result.records:
            error = _validate_transaction(parsed.transaction, account.type)
            if error is not None:
                row_errors.append(RowError(parsed.source_row, error))
                continue
            valid_rows.append(
                ImportPreviewRow(
                    source_row=parsed.source_row,
                    transaction=parsed.transaction,
                    included=parsed.source_row not in excluded,
                )
            )

        existing_by_key: dict[tuple[object, ...], list[int]] = {}
        for index, transaction in enumerate(account.transactions, start=1):
            try:
                key = _canonical_transaction(transaction, account.type)
            except (ArithmeticError, TypeError, ValueError):
                continue
            existing_by_key.setdefault(key, []).append(index)

        seen_csv_rows: dict[tuple[object, ...], list[int]] = {}
        duplicate_matches: list[DuplicateMatch] = []
        for row in valid_rows:
            if not row.included:
                continue
            key = _canonical_transaction(row.transaction, account.type)
            for existing_index in existing_by_key.get(key, []):
                duplicate_matches.append(
                    DuplicateMatch(row.source_row, existing_transaction=existing_index)
                )
            for earlier_source_row in seen_csv_rows.get(key, []):
                duplicate_matches.append(
                    DuplicateMatch(
                        row.source_row, earlier_source_row=earlier_source_row
                    )
                )
            seen_csv_rows.setdefault(key, []).append(row.source_row)

        target_fingerprint = _sha256(original_bytes)
        fingerprint_payload = {
            "plugin_id": plugin_id,
            "target_fingerprint": target_fingerprint,
            "excluded_rows": sorted(excluded),
            "selected": [
                {
                    "source_row": row.source_row,
                    "transaction": _normalized_payload(row.transaction),
                }
                for row in valid_rows
                if row.included
            ],
            "errors": [
                {"source_row": error.source_row, "message": error.message}
                for error in row_errors
            ],
        }
        fingerprint = _sha256(
            json.dumps(
                fingerprint_payload, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        )
        return ImportPlan(
            plugin_id=plugin_id,
            csv_path=csv_path,
            target_path=resolved_target,
            account_type=account.type,
            excluded_rows=excluded,
            rows=tuple(valid_rows),
            row_errors=tuple(row_errors),
            duplicate_matches=tuple(duplicate_matches),
            target_fingerprint=target_fingerprint,
            fingerprint=fingerprint,
        )

    def commit(self, plan: ImportPlan, allow_duplicates: bool = False) -> ImportResult:
        if not isinstance(plan, ImportPlan):
            raise ImportCommitError("commit requires an ImportPlan created by preview")

        unexcluded_errors = [
            error
            for error in plan.row_errors
            if error.source_row not in plan.excluded_rows
        ]
        if unexcluded_errors:
            rows = ", ".join(str(error.source_row) for error in unexcluded_errors)
            raise ImportCommitError(
                f"invalid rows must be excluded before import: {rows}"
            )
        selected_rows = [row for row in plan.rows if row.included]
        if not selected_rows:
            raise ImportCommitError("no valid transactions are selected for import")
        if plan.duplicate_matches and not allow_duplicates:
            raise ImportCommitError("possible duplicates require explicit confirmation")

        try:
            current_bytes = plan.target_path.read_bytes()
        except FileNotFoundError as error:
            raise StaleImportPlanError(
                "account YAML changed since preview; create a new preview"
            ) from error
        except OSError as error:
            raise ImportPersistenceError(
                f"could not read target YAML: {error}"
            ) from error
        if _sha256(current_bytes) != plan.target_fingerprint:
            raise StaleImportPlanError(
                "account YAML changed since preview; create a new preview"
            )

        try:
            raw_data = yaml.safe_load(current_bytes.decode("utf-8"))
            if not isinstance(raw_data, dict):
                raise ImportCommitError("account YAML must contain a mapping")
            transactions = raw_data.get("transactions", [])
            if not isinstance(transactions, list):
                raise ImportCommitError("account YAML transactions must be a list")
            raw_data["transactions"] = transactions + [
                _to_yaml_transaction(row.transaction, plan.account_type)
                for row in selected_rows
            ]
            replacement_bytes = yaml.safe_dump(
                raw_data, sort_keys=False, allow_unicode=True
            ).encode("utf-8")
            mode = stat.S_IMODE(plan.target_path.stat().st_mode)
        except ImportCommitError:
            raise
        except Exception as error:
            raise ImportPersistenceError(
                f"could not prepare updated account YAML: {error}"
            ) from error

        try:
            backup_path = _write_backup(plan.target_path, current_bytes, mode)
        except OSError as error:
            raise ImportPersistenceError(
                f"could not create account backup: {error}"
            ) from error

        try:
            _write_atomic(
                plan.target_path, replacement_bytes, plan.target_fingerprint, mode
            )
        except StaleImportPlanError:
            raise
        except OSError as error:
            raise ImportPersistenceError(
                f"could not replace account YAML: {error}"
            ) from error

        return ImportResult(
            target_path=plan.target_path,
            backup_path=backup_path,
            imported_rows=tuple(row.source_row for row in selected_rows),
        )
