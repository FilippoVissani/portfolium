"""
Entry point - run with:
    python -m portfolium [data_dir]
"""

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if (
        arguments
        and arguments[0] == "import"
        and (len(arguments) > 1 or not Path(arguments[0]).is_dir())
    ):
        from .cli import main as cli_main

        return cli_main(arguments[1:])
    return _run_desktop(arguments)


def _run_desktop(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="portfolium",
        description="Portfolium - Personal Finance Manager",
    )
    parser.add_argument(
        "data_dir",
        nargs="?",
        help="Directory containing YAML account files",
    )
    args = parser.parse_args(arguments)

    import matplotlib

    matplotlib.use("QtAgg")

    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

    from .services.yaml_loader import load_accounts_from_directory
    from .models.portfolio import Portfolio
    from .services.market_data import MarketDataService
    from .controllers.portfolio_controller import PortfolioController
    from .views.main_window import MainWindow
    from .views.theme import apply_dark_theme

    app = QApplication([sys.argv[0], *arguments])
    app.setApplicationName("Portfolium")
    apply_dark_theme(app)

    if args.data_dir:
        data_dir = Path(args.data_dir)
    else:
        selected_dir = QFileDialog.getExistingDirectory(
            None,
            "Select a directory containing YAML account files",
            str(Path.cwd()),
        )
        if not selected_dir:
            QMessageBox.information(
                None,
                "Portfolium",
                "No data directory selected. Exiting.",
            )
            sys.exit(1)
        data_dir = Path(selected_dir)

    if not data_dir.is_dir():
        QMessageBox.critical(
            None,
            "Portfolium - Error",
            f"Data directory not found:\n{data_dir.resolve()}",
        )
        sys.exit(1)

    try:
        accounts = load_accounts_from_directory(data_dir)
    except Exception as exc:
        QMessageBox.critical(
            None, "Portfolium - Error", f"Failed to load accounts:\n{exc}"
        )
        sys.exit(1)

    if not accounts:
        QMessageBox.warning(
            None,
            "Portfolium - Warning",
            f"No YAML account files found in:\n{data_dir.resolve()}",
        )

    portfolio = Portfolio(accounts)
    market_data = MarketDataService()
    controller = PortfolioController(portfolio, market_data, data_directory=data_dir)

    window = MainWindow(controller)
    window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
