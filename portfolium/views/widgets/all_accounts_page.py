from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from ...controllers.portfolio_controller import (
    AggregatedAccountInfo,
    PortfolioController,
)
from ..theme import ThemeManager
from .dashboard_widgets import (
    AllocationPieChart,
    KpiCard,
    configure_table,
    section_label,
    set_cell,
)


class AllAccountsPage(QWidget):
    """Dashboard tab aggregating all accounts into one overview."""

    def __init__(self, controller: PortfolioController) -> None:
        super().__init__()
        self._ctrl = controller
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        title = QLabel("All Accounts Overview")
        title.setStyleSheet(
            f"font-size: 12pt; font-weight: bold; color: {ThemeManager().colors()['text']};"
        )
        root.addWidget(title)
        self._title = title

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_total = KpiCard("Total Value")
        self._kpi_cash = KpiCard("Total Cash")
        self._kpi_assets = KpiCard("Invested Assets")
        self._kpi_accounts = KpiCard("Accounts")
        self._kpi_types = KpiCard("Account Types")
        for card in (
            self._kpi_total,
            self._kpi_cash,
            self._kpi_assets,
            self._kpi_accounts,
            self._kpi_types,
        ):
            kpi_row.addWidget(card, 1)
        root.addLayout(kpi_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)
        left_layout.addWidget(section_label("Allocation by Type"))
        self._pie_by_type = AllocationPieChart(
            title="Value by Account Type",
            empty_text="No account data",
        )
        left_layout.addWidget(self._pie_by_type)

        left_layout.addWidget(section_label("Allocation by Asset + Cash"))
        self._pie_allocation = AllocationPieChart(
            title="All Assets and Cash",
            empty_text="No holdings or cash",
        )
        left_layout.addWidget(self._pie_allocation)

        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(6)
        right_layout.addWidget(section_label("Account Breakdown"))
        self._table = QTableWidget()
        configure_table(
            self._table,
            ["Account", "Type", "Cash (€)", "Assets (€)", "Total (€)", "Share (%)"],
        )
        right_layout.addWidget(self._table)
        splitter.addWidget(right)

        splitter.setSizes([380, 620])
        root.addWidget(splitter, 1)

        ThemeManager().changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _theme: str) -> None:
        c = ThemeManager().colors()
        self._title.setStyleSheet(
            f"font-size: 12pt; font-weight: bold; color: {c['text']};"
        )

    def refresh(self) -> None:
        infos = self._ctrl.get_all_accounts_infos()
        total_value = self._ctrl.get_all_accounts_total_value()
        total_cash = self._ctrl.get_all_accounts_total_cash()
        total_assets = self._ctrl.get_all_accounts_total_assets_value()
        type_counts = self._ctrl.get_all_accounts_type_counts()
        non_empty_types = sum(1 for count in type_counts.values() if count > 0)

        self._kpi_total.set_value(f"€{total_value:,.2f}")
        self._kpi_cash.set_value(f"€{total_cash:,.2f}")
        self._kpi_assets.set_value(f"€{total_assets:,.2f}")
        self._kpi_accounts.set_value(str(len(infos)))
        self._kpi_types.set_value(str(non_empty_types))

        self._pie_by_type.update_data(self._ctrl.get_all_accounts_breakdown_by_type())
        self._pie_allocation.update_data(self._ctrl.get_all_accounts_allocation_data())
        self._fill_table(infos, total_value)

    def _fill_table(
        self, infos: list[AggregatedAccountInfo], total_value: float
    ) -> None:
        c = ThemeManager().colors()
        self._table.setRowCount(len(infos))

        for row, info in enumerate(infos):
            share = (info.total_value / total_value * 100) if total_value else 0.0
            total_color = c["green"] if info.total_value >= 0 else c["red"]

            set_cell(self._table, row, 0, info.name, align_right=False)
            set_cell(
                self._table, row, 1, info.account_type.capitalize(), align_right=False
            )
            set_cell(self._table, row, 2, f"{info.cash_balance:,.2f}")
            set_cell(self._table, row, 3, f"{info.assets_value:,.2f}")
            set_cell(self._table, row, 4, f"{info.total_value:,.2f}", total_color)
            set_cell(self._table, row, 5, f"{share:.2f}%")
