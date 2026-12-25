"""Contracts and discovery for trusted local CSV import plugins."""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Protocol


PLUGIN_API_VERSION = 1


@dataclass(frozen=True)
class NormalizedTransaction:
    """A bank-independent transaction returned by an import plugin."""

    date: date
    type: str
    amount: Decimal | None = None
    description: str | None = None
    category: str | None = None
    symbol: str | None = None
    name: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    commission: Decimal | None = None


@dataclass(frozen=True)
class ParsedTransaction:
    """A normalized transaction and its source CSV record number."""

    source_row: int
    transaction: NormalizedTransaction


@dataclass(frozen=True)
class RowError:
    """A user-actionable problem associated with a source CSV record."""

    source_row: int
    message: str


@dataclass(frozen=True)
class ParseResult:
    """Valid records and row-level errors returned by a plugin."""

    records: tuple[ParsedTransaction, ...] = ()
    errors: tuple[RowError, ...] = ()


class CsvImportPlugin(Protocol):
    """Public interface implemented by a local import plugin."""

    api_version: int
    id: str
    display_name: str

    def parse(self, csv_path: Path) -> ParseResult:
        """Parse a CSV file into normalized transactions and row errors."""


@dataclass(frozen=True)
class PluginDiagnostic:
    """A plugin discovery or execution issue safe to display to the user."""

    path: str
    message: str
    plugin_id: str | None = None


@dataclass
class PluginRegistry:
    """Discovered plugins keyed by ID, plus issues found while loading them."""

    plugins: dict[str, CsvImportPlugin] = field(default_factory=dict)
    diagnostics: list[PluginDiagnostic] = field(default_factory=list)


class PluginError(Exception):
    """Raised when a plugin fails to load or violates its API contract."""


class PluginExecutionError(PluginError):
    """Raised when a plugin fails while parsing a file or returns bad data."""


def _plugin_contract_error(plugin: object) -> str | None:
    api_version = getattr(plugin, "api_version", None)
    if type(api_version) is not int or api_version != PLUGIN_API_VERSION:
        return f"unsupported plugin API version {api_version!r}; expected {PLUGIN_API_VERSION}"

    plugin_id = getattr(plugin, "id", None)
    if not isinstance(plugin_id, str) or not plugin_id.strip():
        return "plugin must provide a non-empty string id"

    display_name = getattr(plugin, "display_name", None)
    if not isinstance(display_name, str) or not display_name.strip():
        return "plugin must provide a non-empty string display_name"

    if not callable(getattr(plugin, "parse", None)):
        return "plugin must provide a callable parse(csv_path)"

    return None


def _load_external_plugin(path: Path) -> object:
    module_name = "portfolium_import_plugin_" + hashlib.sha256(
        str(path.resolve()).encode("utf-8")
    ).hexdigest()[:16]
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError("could not create a module loader")

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise

    if not hasattr(module, "plugin"):
        raise PluginError("module must export an object named 'plugin'")
    return module.plugin


def discover_plugins(plugins_dir: Path | None = None) -> PluginRegistry:
    """Discover the built-in reference plugin and explicit local ``*.py`` files.

    External modules execute with the current user's permissions. Only install
    plugins from sources the user trusts.
    """
    if plugins_dir is None:
        plugins_dir = Path.home() / ".portfolium" / "plugins"
    else:
        plugins_dir = Path(plugins_dir)

    registry = PluginRegistry()
    candidates: list[tuple[object, str]] = []

    try:
        from .example_csv_plugin import plugin as example_plugin

        candidates.append((example_plugin, "<built-in example>"))
    except Exception as error:
        registry.diagnostics.append(
            PluginDiagnostic("<built-in example>", f"could not load plugin: {error}")
        )

    if plugins_dir.is_dir():
        for path in sorted(plugins_dir.glob("*.py")):
            if path.name == "__init__.py":
                continue
            try:
                candidates.append((_load_external_plugin(path), str(path)))
            except Exception as error:
                registry.diagnostics.append(
                    PluginDiagnostic(str(path), f"could not load plugin: {error}")
                )

    valid_candidates: list[tuple[CsvImportPlugin, str]] = []
    for candidate, source in candidates:
        error = _plugin_contract_error(candidate)
        if error:
            registry.diagnostics.append(PluginDiagnostic(source, error))
            continue
        valid_candidates.append((candidate, source))

    by_id: dict[str, list[tuple[CsvImportPlugin, str]]] = {}
    for candidate, source in valid_candidates:
        by_id.setdefault(candidate.id, []).append((candidate, source))

    for plugin_id, matches in by_id.items():
        if len(matches) > 1:
            for _, source in matches:
                registry.diagnostics.append(
                    PluginDiagnostic(
                        source,
                        f"duplicate plugin id {plugin_id!r}; none of the matching plugins were loaded",
                        plugin_id,
                    )
                )
            continue
        registry.plugins[plugin_id] = matches[0][0]

    return registry


def parse_with_plugin(plugin: CsvImportPlugin, csv_path: Path) -> ParseResult:
    """Run a plugin and verify its returned values satisfy the public contract."""
    try:
        result = plugin.parse(Path(csv_path))
    except Exception as error:
        raise PluginExecutionError(f"plugin {plugin.id!r} failed to parse CSV: {error}") from error

    if not isinstance(result, ParseResult):
        raise PluginExecutionError(
            f"plugin {plugin.id!r} returned {type(result).__name__}, expected ParseResult"
        )

    if not isinstance(result.records, (tuple, list)):
        raise PluginExecutionError("ParseResult.records must be a sequence")
    if not isinstance(result.errors, (tuple, list)):
        raise PluginExecutionError("ParseResult.errors must be a sequence")

    for record in result.records:
        if (
            not isinstance(record, ParsedTransaction)
            or type(record.source_row) is not int
            or record.source_row < 1
            or not isinstance(record.transaction, NormalizedTransaction)
        ):
            raise PluginExecutionError("plugin returned an invalid parsed transaction")
    for row_error in result.errors:
        if (
            not isinstance(row_error, RowError)
            or type(row_error.source_row) is not int
            or row_error.source_row < 1
            or not isinstance(row_error.message, str)
        ):
            raise PluginExecutionError("plugin returned an invalid row error")

    return result