from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QSplitter,
    QVBoxLayout,
    QWidget,
    QHBoxLayout,
    QLabel,
)

from .allocation_chart import AllocationChartWidget
from .assets_table import AssetsTableWidget
from .historical_chart import HistoricalChartWidget
from .summary_bar import SummaryBar
from ..theme import ThemeManager
from ...controllers.portfolio_controller import (
    PortfolioController,
)


class _DataWorker(QThread):
    """Background worker that fetches market data without blocking the UI."""

    result_ready = Signal(int, object)

    def __init__(self, controller: PortfolioController, generation: int) -> None:
        super().__init__()
        self._ctrl = controller
        self._generation = generation

    def run(self) -> None:
        if self._ctrl.portfolio_generation != self._generation:
            return
        self._ctrl.refresh_market_data(expected_generation=self._generation)
        if self._ctrl.portfolio_generation != self._generation:
            return
        data = {
            "asset_infos": self._ctrl.get_investment_asset_infos(),
            "allocation": self._ctrl.get_investment_allocation_data(),
            "total": self._ctrl.get_total_investment_value(),
            "gain": self._ctrl.get_total_investment_gain_loss()[0],
            "gain_pct": self._ctrl.get_total_investment_gain_loss()[1],
        }
        self.result_ready.emit(self._generation, data)


class InvestmentsPage(QWidget):
    def __init__(self, controller: PortfolioController) -> None:
        super().__init__()
        self._ctrl = controller
        self._build_ui()
        self._worker: _DataWorker | None = None
        self._worker_generation: int | None = None
        self._refresh_pending = False
        self._apply_theme(ThemeManager().current)
        ThemeManager().changed.connect(self._apply_theme)

    def _apply_theme(self, _theme: str) -> None:
        self._title_lbl.setStyleSheet(
            f"font-size: 12pt; font-weight: bold; color: {ThemeManager().colors()['text']};"
        )

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)

        top = QHBoxLayout()
        lbl = QLabel("Investments")
        lbl.setStyleSheet(
            f"font-size: 12pt; font-weight: bold; color: {ThemeManager().colors()['text']};"
        )
        self._title_lbl = lbl
        top.addWidget(self._title_lbl)
        top.addStretch()
        layout.addLayout(top)

        # ── Summary bar ──────────────────────────────────────────────── #
        self._summary_bar = SummaryBar()
        layout.addWidget(self._summary_bar)

        # ── Middle: asset table | pie chart ─────────────────────────── #
        middle = QSplitter(Qt.Horizontal)
        self._assets_table = AssetsTableWidget()
        self._allocation_chart = AllocationChartWidget()
        middle.addWidget(self._assets_table)
        middle.addWidget(self._allocation_chart)
        middle.setSizes([820, 380])
        layout.addWidget(middle, stretch=3)

        # ── Historical performance chart ─────────────────────────────── #
        self._historical_chart = HistoricalChartWidget(self._ctrl)
        layout.addWidget(self._historical_chart, stretch=2)

    def refresh(self) -> None:
        if self._worker and self._worker.isRunning():
            if self._worker_generation != self._ctrl.portfolio_generation:
                self._refresh_pending = True
            return  # already fetching

        self._refresh_pending = False
        self._worker_generation = self._ctrl.portfolio_generation
        self._worker = _DataWorker(self._ctrl, self._worker_generation)
        self._worker.result_ready.connect(self._on_data_ready)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_data_ready(self, generation: int, data: dict) -> None:
        if generation != self._ctrl.portfolio_generation:
            return
        self._summary_bar.update_values(data["total"], data["gain"], data["gain_pct"])
        self._assets_table.update_data(data["asset_infos"])
        self._allocation_chart.update_data(data["allocation"])
        self._historical_chart.refresh()

    def _on_worker_finished(self) -> None:
        if (
            self._refresh_pending
            or self._worker_generation != self._ctrl.portfolio_generation
        ):
            self._refresh_pending = False
            QTimer.singleShot(0, self.refresh)
