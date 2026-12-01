from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...controllers.portfolio_controller import AssetInfo
from ..theme import ThemeManager
from .pie_chart_utils import render_pie_chart


class KpiCard(QFrame):
    """Themed title/value card shared by the account dashboards."""

    def __init__(self, title: str) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(2)
        self._title_lbl = QLabel(title)
        self._value_lbl = QLabel("-")
        layout.addWidget(self._title_lbl)
        layout.addWidget(self._value_lbl)
        self._apply_theme(ThemeManager().current)
        ThemeManager().changed.connect(self._apply_theme)

    def _apply_theme(self, _theme: str) -> None:
        c = ThemeManager().colors()
        self.setStyleSheet(f"background-color: {c['bg_alt']}; border-radius: 8px;")
        self._title_lbl.setStyleSheet(f"color: {c['subtext']}; font-size: 8pt;")
        self._value_lbl.setStyleSheet(
            f"color: {c['text']}; font-size: 12pt; font-weight: bold;"
        )

    def set_value(self, text: str, color: str | None = None) -> None:
        c = ThemeManager().colors()
        style = "font-size: 12pt; font-weight: bold;"
        style += f" color: {color if color else c['text']};"
        self._value_lbl.setStyleSheet(style)
        self._value_lbl.setText(text)


class AllocationPieChart(QWidget):
    """Allocation pie that redraws its last data when the theme changes."""

    def __init__(
        self, title: str = "Allocation", empty_text: str = "No allocation data"
    ) -> None:
        super().__init__()
        self._title = title
        self._empty_text = empty_text
        c = ThemeManager().colors()
        self._fig = Figure(figsize=(4, 4), facecolor=c["bg"])
        self._ax = self._fig.add_subplot(111)
        self._canvas = FigureCanvas(self._fig)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._canvas)
        self._last_data: dict[str, float] = {}
        ThemeManager().changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _theme: str) -> None:
        self.update_data(self._last_data)

    def update_data(self, data: dict[str, float]) -> None:
        self._last_data = data
        c = ThemeManager().colors()
        self._fig.set_facecolor(c["bg"])
        render_pie_chart(
            self._ax, data, c, title=self._title, empty_text=self._empty_text
        )
        self._canvas.draw()


def section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    c = ThemeManager().colors()
    lbl.setStyleSheet(f"color: {c['subtext']}; font-size: 8pt; font-weight: bold;")
    return lbl


def configure_table(table: QTableWidget, columns: list[str]) -> None:
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for col in range(1, len(columns)):
        table.horizontalHeader().setSectionResizeMode(
            col, QHeaderView.ResizeMode.ResizeToContents
        )
    table.verticalHeader().setVisible(False)


def set_cell(
    table: QTableWidget,
    row: int,
    col: int,
    text: str,
    color: str | None = None,
    align_right: bool = True,
) -> None:
    item = QTableWidgetItem(text)
    if align_right:
        item.setTextAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
    if color:
        item.setForeground(QColor(color))
    table.setItem(row, col, item)


class HoldingsTableWidget(QTableWidget):
    """Compact holdings table used by planned and emergency accounts."""

    def __init__(self) -> None:
        super().__init__()
        configure_table(
            self,
            [
                "Name",
                "Ticker",
                "Price (€)",
                "Qty",
                "G/L (€)",
                "G/L (%)",
                "Intraday G/L (€)",
            ],
        )

    def update_data(self, assets: list[AssetInfo]) -> None:
        c = ThemeManager().colors()
        self.setRowCount(len(assets))
        for row, info in enumerate(assets):
            gl_color = c["green"] if info.gain_loss_eur >= 0 else c["red"]
            intraday_color = (
                c["green"] if info.intraday_gain_loss_eur >= 0 else c["red"]
            )
            set_cell(self, row, 0, info.name)
            set_cell(self, row, 1, info.symbol)
            set_cell(self, row, 2, f"{info.current_price:,.2f}")
            set_cell(self, row, 3, f"{info.quantity:,.4f}")
            set_cell(self, row, 4, f"{info.gain_loss_eur:+,.2f}", gl_color)
            set_cell(self, row, 5, f"{info.gain_loss_pct:+.2f}%", gl_color)
            set_cell(
                self, row, 6, f"{info.intraday_gain_loss_eur:+,.2f}", intraday_color
            )
