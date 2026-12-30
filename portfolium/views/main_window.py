from datetime import datetime

from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QStatusBar,
    QTabWidget,
    QApplication,
    QDialog,
    QMessageBox,
)
from PySide6.QtGui import QAction, QActionGroup

from ..controllers.portfolio_controller import PortfolioController
from ..services.transaction_importer import ImportResult
from .import_dialog import ImportDialog
from .theme import apply_theme
from .widgets.base_account_page import BaseAccountPage
from .widgets.planned_expenses_page import PlannedExpensesPage
from .widgets.emergency_fund_page import EmergencyFundPage
from .widgets.all_accounts_page import AllAccountsPage
from .widgets.investments_page import InvestmentsPage


class MainWindow(QMainWindow):
    """
    MVC View – the application's main window.
    Composes all sub-widgets and coordinates refreshes via the controller.
    """

    def __init__(self, controller: PortfolioController) -> None:
        super().__init__()
        self.controller = controller

        self._current_theme = "dark"

        self.setWindowTitle("Portfolium")
        self.setMinimumSize(1280, 800)
        self.resize(1440, 900)

        self._build_ui()
        self._build_menu()

        status = QStatusBar()
        self.setStatusBar(status)
        self._status = status

        # Initial load
        self._refresh()

        # Auto-refresh every 60 s
        from PySide6.QtCore import QTimer

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(60_000)

    # ------------------------------------------------------------------ #
    # UI construction                                                      #
    # ------------------------------------------------------------------ #

    def _build_menu(self) -> None:
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")
        self._import_action = QAction("Import CSV…", self)
        self._import_action.setEnabled(
            getattr(self.controller, "data_directory", None) is not None
        )
        self._import_action.triggered.connect(self._open_import_dialog)
        file_menu.addAction(self._import_action)

        view_menu = menu_bar.addMenu("&View")

        theme_menu = view_menu.addMenu("&Theme")
        group = QActionGroup(self)
        group.setExclusive(True)

        dark_action = QAction("🌙 Dark (Catppuccin Mocha)", self, checkable=True)
        dark_action.setChecked(True)
        dark_action.triggered.connect(lambda: self._apply_theme("dark"))
        group.addAction(dark_action)
        theme_menu.addAction(dark_action)

        light_action = QAction("☀️ Light (Catppuccin Latte)", self, checkable=True)
        light_action.triggered.connect(lambda: self._apply_theme("light"))
        group.addAction(light_action)
        theme_menu.addAction(light_action)

        self._theme_actions = {"dark": dark_action, "light": light_action}

    def _apply_theme(self, theme: str) -> None:
        apply_theme(QApplication.instance(), theme)

    def _open_import_dialog(self) -> None:
        dialog = ImportDialog(self.controller, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.import_result is None:
            return

        self._handle_import_result(dialog.import_result)

    def _handle_import_result(self, result: ImportResult) -> None:
        try:
            self.controller.reload_portfolio()
        except Exception as error:
            self._status.showMessage("Import saved; account reload failed")
            QMessageBox.warning(
                self,
                "Import saved, reload failed",
                f"The transactions were written to {result.target_path}, and a backup was created at "
                f"{result.backup_path}. The account data could not be reloaded:\n{error}\n\n"
                "Restart Portfolium after correcting the account files.",
            )
            return

        self._refresh()
        QMessageBox.information(
            self,
            "Import complete",
            f"Imported {result.imported_count} transaction(s).\n"
            f"Backup: {result.backup_path}",
        )

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)

        layout = QVBoxLayout(root)
        layout.setSpacing(8)
        layout.setContentsMargins(12, 12, 12, 12)

        tabs = QTabWidget()
        tabs.addTab(self._build_all_accounts_page(), "All Accounts")
        tabs.addTab(self._build_base_account_page(), "Base Account")
        tabs.addTab(self._build_emergency_fund_page(), "Emergency Fund")
        tabs.addTab(self._build_planned_expenses_page(), "Planned Expenses")
        tabs.addTab(self._build_investments_page(), "Investments")
        layout.addWidget(tabs)

    def _build_investments_page(self) -> QWidget:
        self.investments_page = InvestmentsPage(self.controller)
        return self.investments_page

    def _build_base_account_page(self) -> QWidget:
        self.base_account_page = BaseAccountPage(self.controller)
        return self.base_account_page

    def _build_all_accounts_page(self) -> QWidget:
        self.all_accounts_page = AllAccountsPage(self.controller)
        return self.all_accounts_page

    def _build_planned_expenses_page(self) -> QWidget:
        self.planned_expenses_page = PlannedExpensesPage(self.controller)
        return self.planned_expenses_page

    def _build_emergency_fund_page(self) -> QWidget:
        self.emergency_fund_page = EmergencyFundPage(self.controller)
        return self.emergency_fund_page

    # ------------------------------------------------------------------ #
    # Refresh logic                                                        #
    # ------------------------------------------------------------------ #

    def _refresh(self) -> None:
        self.all_accounts_page.refresh()
        self.base_account_page.refresh()
        self.planned_expenses_page.refresh()
        self.emergency_fund_page.refresh()
        self.investments_page.refresh()

        now = datetime.now().strftime("%H:%M:%S")
        self._status.showMessage(f"Last updated: {now}")
