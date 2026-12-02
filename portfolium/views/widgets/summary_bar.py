from PySide6.QtWidgets import QWidget, QHBoxLayout, QFrame

from .dashboard_widgets import KpiCard
from ..theme import ThemeManager


class SummaryBar(QFrame):
    """
    MVC View – top banner showing portfolio name, total value and overall G/L.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        kpis = QHBoxLayout(self)
        kpis.setSpacing(12)
        self._balance = KpiCard("Current Balance")
        self._gle = KpiCard("G/L (€)")
        self._glp = KpiCard("G/L (%)")
        for card in [
            self._balance,
            self._gle,
            self._glp,
        ]:
            kpis.addWidget(card, 1)

        self._apply_theme()
        ThemeManager().changed.connect(self._apply_theme)

    def _apply_theme(self) -> None:
        self.setStyleSheet("SummaryBar { background-color: transparent; border: none; }")

    def update_values(self, total: float, gain: float, gain_pct: float) -> None:
        c = ThemeManager().colors()
        sign = "+" if gain >= 0 else ""
        color = c["green"] if gain >= 0 else c["red"]
        self._balance.set_value(f"€{total:,.2f}")
        self._gle.set_value(
            f"<span style='color:{color}; font-weight:bold;'>"
            f"{sign}€{gain:,.2f}"
            f"</span>"
        )
        self._glp.set_value(
            f"<span style='color:{color}; font-weight:bold;'>"
            f"{sign}{gain_pct:.2f}%"
            f"</span>"
        )
