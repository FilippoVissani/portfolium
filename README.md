<p align="center">
  <img src="portfolium-logo.png" alt="Portfolium logo" width="220" />
</p>

# Portfolium

Portfolium is a desktop personal finance application built with Python and PySide6.
It reads account data from YAML files, computes analytics in a model layer, and renders multiple finance dashboards in a GUI.

The application follows a clear Model-View-Controller (MVC) architecture:
- **Models**: domain entities and portfolio calculations
- **Views**: PySide6 widgets and pages
- **Controllers**: orchestration and view-model generation
- **Services**: YAML loading, transaction imports, and market data retrieval

## Features

### Investment tracking
- Holdings table with P/L and intraday P/L
- Allocation pie chart
- Historical portfolio performance chart

### Base account analytics
- Income, expenses, savings, average monthly expenses
- Expense breakdown by category
- Monthly cashflow chart
- Movement table by period

### Planned expenses goals
- Goal progress cards with time remaining
- Funding coverage and goal-level progress metrics
- Planned account allocation and holdings table

### Emergency fund monitoring
- Emergency fund target-capital coverage
- Remaining amount to fund
- Emergency allocation and holdings details

### All accounts overview
- Aggregated total value, cash, and invested-assets KPIs
- Account-type allocation breakdown
- Per-account value table with portfolio share

### General
- Multi-account support via YAML files
- Automatic market data refresh (every 60 seconds)
- Local CSV transaction import with trusted bank plugins
- Unit tests for models, services, and controllers

## Tech stack

- Python 3.14+
- PySide6
- pandas, numpy
- pyqtgraph, matplotlib
- yfinance
- PyYAML
- pytest, pytest-qt

## Project structure

```text
portfolium/
  example_yaml_transactions/
    example_bank_transactions.csv
    investment_bank_account.yaml
    main_bank_account.yaml
    planned_expenses_bank_account.yaml
    emergency_fund_bank_account.yaml
  portfolium/
    __main__.py
    cli.py
    controllers/
    models/
    services/
      example_csv_plugin.py
      import_plugins.py
      transaction_importer.py
    views/
      import_dialog.py
  tests/
  requirements.txt
```

## Installation

1. Create and activate a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

## Run the app

Run and choose a data directory from the startup folder picker:

```bash
python -m portfolium
```

Run with a custom data directory passed as an argument:

```bash
python -m portfolium /path/to/your/yaml-directory
```

## Import CSV transactions

CSV import is local: Portfolium reads a file through a selected plugin and writes to one existing account YAML. It does not connect to a bank, call an LLM, or send transaction data over the network. The desktop entry is **File → Import CSV…**; choose a plugin, CSV, and account file, then review each transaction, row error, and possible duplicate before confirming.

Deposits and withdrawals are supported for every account type. Base accounts store them as positive/negative `amount` values; investment, planned, and emergency accounts store positive `amount` values with an explicit `type`. Asset buys and sells are supported in investment, planned, and emergency accounts only. Unsupported transactions are reported as row errors; they are not converted into another accounting type. Planned and emergency trade fields are written as `ticker` and `fees`, while investment trades use `symbol` and `commission`.

Invalid rows must be corrected in the CSV or explicitly excluded. Possible duplicate matches are warnings, not proof: choose whether to exclude each matching row or explicitly allow selected matches. No YAML is written until you confirm. On success, the original is saved as a unique sibling backup ending in `.yaml.bak`, then the account file is atomically replaced. The backup does not match the app's `*.yaml` account-file pattern. YAML comments and formatting may be lost because the file is safely re-serialized; other root fields and existing transactions are retained. The importer detects account-file changes since preview and asks for a new preview, but cannot lock out unrelated programs during the final check-and-replace window.

### Console workflow

The console command previews by default and prints a fingerprint. Repeat the same arguments to confirm that exact selection:

```bash
python -m portfolium import \
  --plugin example-csv \
  --csv example_yaml_transactions/example_bank_transactions.csv \
  --target /path/to/your/investment-account.yaml \
  --exclude-row 5
```

Copy the printed fingerprint into a second invocation, keeping the plugin, files, plugin directory, and row exclusions identical:

```bash
python -m portfolium import \
  --plugin example-csv \
  --csv example_yaml_transactions/example_bank_transactions.csv \
  --target /path/to/your/investment-account.yaml \
  --exclude-row 5 \
  --confirm \
  --expect-preview FINGERPRINT_FROM_PREVIEW
```

The sample's row 5 intentionally has an invalid date to demonstrate a row error. If a preview reports possible duplicates, either exclude those rows and preview again or add `--include-duplicates` to the confirmed invocation. To exclude several rows, repeat `--exclude-row N`. Use `python -m portfolium import --help` for all options. Errors, invalid unexcluded rows, stale previews, and unconfirmed duplicates return a nonzero exit code; preview mode never writes the account YAML.

### Installing and writing plugins

Plugins are explicit Python files in `~/.portfolium/plugins/`; a custom directory can be passed as `--plugins-dir DIR` in the console workflow. For example, copy a reviewed plugin file into that directory and restart the import dialog or command. Plugin modules are loaded only when an import is requested. They execute with the current user's permissions—there is no sandbox—so install code only from sources you trust.

The Fineco Bank plugin is provided at `csv_plugins/fineco_csv_plugin.py`. Copy it to `~/.portfolium/plugins/` (or point `--plugins-dir` at `csv_plugins/`) and select plugin ID `fineco-csv`. It recognizes Fineco's transaction header after the export preamble, uses `Data_Operazione` as the transaction date, maps positive `Entrate` and negative `Uscite` to deposits and withdrawals, combines `Descrizione` and `Descrizione_Completa`, and uses `Moneymap` as the category. Only rows with `Stato` equal to `Contabilizzato` are importable; other statuses and invalid or ambiguous amounts are reported as row errors for review.

The Directa plugin is provided at `csv_plugins/directa_csv_plugin.py`. Copy it to `~/.portfolium/plugins/` (or point `--plugins-dir` at `csv_plugins/`) and select plugin ID `directa-csv`. It reads the semicolon-delimited export after its metadata preamble, maps `Data operazione`, `Ticker`, `Descrizione`, and `Quantità` to trade fields, and recognizes `Acquisto` with a negative `Importo euro` and `Vendita` with a positive one. Since the export provides only the total euro amount, the plugin derives unit price as the absolute amount divided by quantity; no separate commission is inferred, so the resulting effective price includes any fees already reflected in that total. Unsupported operations and missing, invalid, or ambiguous fields are reported as row errors.

Each module exports an object named `plugin` with `api_version = 1`, a unique non-empty `id`, a `display_name`, and `parse(csv_path: Path) -> ParseResult`. The shared contract is defined in `portfolium/services/import_plugins.py`. A normalized cash transaction has a calendar `date`, explicit `type` (`deposit` or `withdrawal`), and positive `Decimal` `amount`; a trade uses `type` (`asset_buy` or `asset_sell`), `symbol`, positive `Decimal` `quantity`, nonnegative `Decimal` `price`, and optional nonnegative `Decimal` `commission`. `description`, `category`, and trade `name` are optional. Return source row numbers with successful records and `RowError` entries for data that is missing, invalid, or ambiguous. Do not guess date order, decimal separators, signs, or transaction meaning; those rules belong to the bank-specific plugin.

For example, the essential parser structure is:

```python
import csv
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from portfolium.services.import_plugins import (
    NormalizedTransaction,
    ParseResult,
    ParsedTransaction,
    RowError,
)


class MyBankPlugin:
    api_version = 1
    id = "my-bank"
    display_name = "My Bank CSV"

    def parse(self, csv_path: Path) -> ParseResult:
        records = []
        errors = []
        with csv_path.open("r", encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.reader(csv_file, strict=True)
            try:
                headers = next(reader)
            except (StopIteration, csv.Error) as error:
                return ParseResult(errors=(RowError(1, f"Cannot read CSV header: {error}"),))

            while True:
                source_row = reader.line_num + 1
                try:
                    values = next(reader)
                except StopIteration:
                    break
                except csv.Error as error:
                    errors.append(RowError(source_row, f"Malformed CSV: {error}"))
                    break
                if not values:
                    continue
                if len(values) > len(headers):
                    errors.append(RowError(source_row, "Too many values in row"))
                    continue
                values.extend([None] * (len(headers) - len(values)))
                row = dict(zip(headers, values))
                try:
                    transaction = NormalizedTransaction(
                        date=date.fromisoformat(row["date"]),
                        type="deposit",
                        amount=Decimal(row["credit"]),
                        description=row.get("description") or None,
                    )
                except (KeyError, ValueError, InvalidOperation) as error:
                    errors.append(RowError(source_row, f"Cannot interpret row: {error}"))
                    continue
                records.append(ParsedTransaction(source_row, transaction))
        return ParseResult(tuple(records), tuple(errors))


plugin = MyBankPlugin()
```

This is only an interface illustration for an export whose `credit` column is a positive cash amount: replace the field mapping and transaction type with the bank's documented CSV semantics, and report rows whose meaning is unclear. The built-in `example-csv` plugin and `example_csv_transactions/example_bank_transactions.csv` demonstrate cash and trade rows, CSV quoting, and row diagnostics. They are illustrative, not a real-bank integration.

The source app and console launcher can load local pure-Python plugins. A frozen executable only guarantees dependencies bundled into that executable; it does not automatically include arbitrary packages installed in the system Python. Keep plugins self-contained or ensure their dependencies are available to the frozen runtime. Importing local CSVs itself requires no network service.

## Build a standalone executable (PyInstaller)

Install dependencies first, then build from the project root:

```bash
python -m PyInstaller --clean --noconfirm portfolium.spec
```

Build outputs are created in `dist/`:
- Linux/macOS: `dist/portfolium`
- Windows: `dist/portfolium.exe`
- Console-capable CSV importer: `dist/portfolium-cli` (or `dist/portfolium-cli.exe` on Windows)

The CLI launcher runs without starting the desktop UI. Use `python run_portfolium_cli.py --help` from source, or run `portfolium-cli --help` with the packaged console executable. Release assets include platform-specific GUI and console executables.

## YAML account formats

Each YAML file represents one account.

Common root fields:
- `name`
- `type`
- `initialBalance`
- `transactions`

### 1) Investment account (`type: investment`)

```yaml
name: "Investment Account"
type: "investment"
initialBalance: 5000.00
transactions:
  - type: deposit
    date: 2024-01-01
    amount: 5000.00
    description: "Initial capital"
  - type: asset_buy
    date: 2024-01-15
    name: "Apple Inc"
    symbol: "AAPL"
    quantity: 10
    price: 150.00
    commission: 5.00
```

### 2) Base account (`type: base`)

```yaml
name: "Main Bank Account"
type: "base"
initialBalance: 2000.00
transactions:
  - date: 2026-02-10
    description: "Salary"
    category: "Salary"
    amount: 3500.00
  - date: 2026-02-14
    description: "Rent"
    category: "Housing"
    amount: -1200.00
```

Notes:
- For base accounts, transaction `type` can be omitted.
- Type is inferred from `amount` sign: positive -> deposit, negative -> withdrawal.

### 3) Planned expenses account (`type: planned`)

```yaml
name: "Planned Expenses"
type: "planned"
initialBalance: 3000.00
plannedExpenses:
  - name: "House Down Payment"
    expirationDate: 2027-12-31
    estimatedAmount: 50000.00
transactions:
  - type: asset_buy
    date: 2024-02-01
    description: "Vanguard Total World Stock ETF"
    ticker: "VT"
    quantity: 20
    price: 95.00
    fees: 5.00
```

Notes:
- `ticker` is mapped internally to `symbol`.
- `fees` is mapped internally to `commission`.

### 4) Emergency fund account (`type: emergency`)

```yaml
name: "Emergency Fund"
type: "emergency"
initialBalance: 1000.00
targetCapital: 4000.00
transactions:
  - type: deposit
    date: 2024-01-15
    amount: 2000.00
    description: "Initial fund"
  - type: asset_buy
    date: 2024-02-01
    name: "iShares Core U.S. Aggregate Bond ETF"
    ticker: "AGG"
    quantity: 10
    price: 100.00
    fees: 5.00
```

Notes:
- `targetCapital` drives emergency-fund coverage analytics.
- `ticker` and `fees` are supported the same way as planned accounts.

## Architecture overview

### Model layer (`portfolium/models`)
- Data classes: `Transaction`, `PlannedExpense`, `Account`
- Core calculator: `Portfolio`
- Responsibilities:
  - Partition accounts by type (`investment`, `base`, `planned`, `emergency`)
  - Compute cash balances, holdings, symbols, and analytics
  - Keep business logic out of views and mostly out of controllers

### Service layer (`portfolium/services`)
- `yaml_loader.py`: parse YAML files into model objects
- `market_data.py`: wrap yfinance access and cache ticker objects
- `import_plugins.py` and `example_csv_plugin.py`: versioned trusted CSV plugin contract and reference parser
- `transaction_importer.py`: preview, validation, duplicate detection, and safe YAML persistence

### Controller layer (`portfolium/controllers`)
- `PortfolioController`: orchestration and view-model generation
- Creates UI-ready structures such as asset info rows and goal/fund progress summaries

### View layer (`portfolium/views`)
- Main window with tabs:
  - Investments
  - All Accounts
  - Base Account
  - Planned Expenses
  - Emergency Fund
- Widget pages render charts, tables, KPI cards, and refresh from controller data

## Testing

Run all tests:

```bash
pytest tests -v
```

Current suite coverage includes:
- Model computations (cash, holdings, account-type isolation)
- YAML loading and schema mapping logic
- Controller-level analytics and view-model behavior
- CSV plugin discovery, row parsing, account-aware imports, duplicate review, and safe persistence
- CLI preview and confirmation behavior, plus Qt dialog and background-refresh handling
