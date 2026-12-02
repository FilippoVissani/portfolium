from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...controllers.portfolio_controller import (
    PlannedExpenseProgress,
    PortfolioController,
)
from ..theme import ThemeManager
from .dashboard_widgets import (
    AllocationPieChart,
    HoldingsTableWidget,
    KpiCard,
    section_label,
)


class _GoalCard(QFrame):
    """Compact card showing a single planned-expense goal with a progress bar."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        header = QHBoxLayout()
        self._name_label = QLabel()
        self._deadline_label = QLabel()
        header.addWidget(self._name_label)
        header.addStretch()
        header.addWidget(self._deadline_label)
        layout.addLayout(header)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(8)
        layout.addWidget(self._progress_bar)

        bottom = QHBoxLayout()
        self._pct_label = QLabel()
        self._amounts_label = QLabel()
        self._days_label = QLabel()
        bottom.addWidget(self._pct_label)
        bottom.addStretch()
        bottom.addWidget(self._amounts_label)
        bottom.addStretch()
        bottom.addWidget(self._days_label)
        layout.addLayout(bottom)

        self._apply_theme(ThemeManager().current)
        ThemeManager().changed.connect(self._apply_theme)

    def _apply_theme(self, _theme: str) -> None:
        c = ThemeManager().colors()
        self.setStyleSheet(f"background-color: {c['bg_alt']}; border-radius: 8px;")
        self._name_label.setStyleSheet(
            f"color: {c['text']}; font-size: 10pt; font-weight: bold;"
        )
        self._deadline_label.setStyleSheet(f"color: {c['subtext']}; font-size: 8pt;")
        self._pct_label.setStyleSheet(f"color: {c['text']}; font-size: 8pt;")
        self._amounts_label.setStyleSheet(f"color: {c['subtext']}; font-size: 8pt;")
        self._progress_bar.setStyleSheet(
            f"QProgressBar {{ background-color: {c['surface']}; border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background-color: {c['accent']}; border-radius: 4px; }}"
        )

    def update_data(self, goal: PlannedExpenseProgress) -> None:
        c = ThemeManager().colors()
        self._name_label.setText(goal.name)
        self._deadline_label.setText(
            f"Due: {goal.expiration_date.strftime('%d %b %Y')}"
        )

        pct = int(goal.progress_pct)
        self._progress_bar.setValue(pct)

        if goal.is_overdue:
            chunk_color = c["red"]
        elif goal.is_completed or goal.progress_pct >= 75:
            chunk_color = c["green"]
        elif goal.progress_pct >= 40:
            chunk_color = c["yellow"]
        else:
            chunk_color = c["accent"]

        self._progress_bar.setStyleSheet(
            f"QProgressBar {{ background-color: {c['surface']}; border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background-color: {chunk_color}; border-radius: 4px; }}"
        )

        self._pct_label.setText(f"{pct}% funded")
        self._amounts_label.setText(
            f"€{goal.total_saved:,.0f} / €{goal.estimated_amount:,.0f}"
        )

        if goal.is_completed:
            days_text = "Goal reached!"
            days_color = c["green"]
        elif goal.is_overdue:
            days_text = "Overdue!"
            days_color = c["red"]
        else:
            days_text = f"{goal.days_remaining} days left"
            days_color = c["subtext"]
        self._days_label.setStyleSheet(f"color: {days_color}; font-size: 8pt;")
        self._days_label.setText(days_text)


class PlannedExpensesPage(QWidget):
    """MVC View – Planned Expenses tab page."""

    def __init__(self, controller: PortfolioController) -> None:
        super().__init__()
        self._ctrl = controller
        self._build_ui()
        self._apply_theme(ThemeManager().current)
        ThemeManager().changed.connect(self._apply_theme)

    def _apply_theme(self, _theme: str) -> None:
        c = ThemeManager().colors()
        self._title_lbl.setStyleSheet(
            f"font-size: 12pt; font-weight: bold; color: {c['text']};"
        )

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        lbl = QLabel("Planned Expenses")
        lbl.setStyleSheet(
            f"font-size: 12pt; font-weight: bold; color: {ThemeManager().colors()['text']};"
        )
        self._title_lbl = lbl
        root.addWidget(lbl)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_saved = KpiCard("Total Saved")
        self._kpi_needed = KpiCard("Total Needed")
        self._kpi_coverage = KpiCard("Overall Coverage")
        self._kpi_cash = KpiCard("Cash Available")
        self._kpi_goals = KpiCard("Goals")
        for card in (
            self._kpi_saved,
            self._kpi_needed,
            self._kpi_coverage,
            self._kpi_cash,
            self._kpi_goals,
        ):
            kpi_row.addWidget(card, 1)
        root.addLayout(kpi_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._goals_container = QWidget()
        self._goals_layout = QVBoxLayout(self._goals_container)
        self._goals_layout.setContentsMargins(0, 0, 0, 0)
        self._goals_layout.setSpacing(8)
        self._goals_layout.addStretch()
        self._scroll.setWidget(self._goals_container)
        splitter.addWidget(self._scroll)

        self._pie = AllocationPieChart()
        self._pie.setMinimumHeight(220)
        splitter.addWidget(self._pie)
        splitter.setSizes([500, 300])
        root.addWidget(splitter, 3)

        root.addWidget(section_label("Holdings"))
        self._table = HoldingsTableWidget()
        root.addWidget(self._table, 2)

        self._apply_container_theme(ThemeManager().current)
        ThemeManager().changed.connect(self._apply_container_theme)

    def _apply_container_theme(self, _theme: str) -> None:
        c = ThemeManager().colors()
        self._scroll.setStyleSheet(
            f"QScrollArea {{ background: {c['bg']}; border: none; }}"
        )
        self._goals_container.setStyleSheet(f"background: {c['bg']};")

    def refresh(self) -> None:
        c = ThemeManager().colors()
        goals = self._ctrl.get_planned_expense_progress()
        asset_infos = self._ctrl.get_planned_asset_infos()
        cash = self._ctrl.get_planned_cash_balance()
        total_saved = self._ctrl.get_total_planned_value()
        total_needed = sum(g.estimated_amount for g in goals)
        allocation = self._ctrl.get_planned_allocation_data()

        coverage = (total_saved / total_needed * 100) if total_needed else 0.0
        cov_color = (
            c["green"]
            if coverage >= 75
            else c["yellow"]
            if coverage >= 40
            else c["red"]
        )
        self._kpi_saved.set_value(f"€{total_saved:,.2f}")
        self._kpi_needed.set_value(f"€{total_needed:,.2f}")
        self._kpi_coverage.set_value(f"{coverage:.1f}%", cov_color)
        self._kpi_cash.set_value(f"€{cash:,.2f}")
        self._kpi_goals.set_value(str(len(goals)))

        while self._goals_layout.count() > 1:
            item = self._goals_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for goal in goals:
            card = _GoalCard()
            card.update_data(goal)
            self._goals_layout.insertWidget(self._goals_layout.count() - 1, card)

        self._pie.update_data(allocation)

        self._table.update_data(asset_infos)
