from datetime import date

import pytest
from matplotlib.colors import to_rgba
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QTableWidget

from portfolium.controllers.portfolio_controller import AssetInfo, PortfolioController
from portfolium.models.account import Account, PlannedExpense, Transaction
from portfolium.models.portfolio import Portfolio
from portfolium.views.theme import ThemeManager
from portfolium.views.widgets.all_accounts_page import AllAccountsPage
from portfolium.views.widgets.base_account_page import BaseAccountPage
from portfolium.views.widgets.dashboard_widgets import (
    AllocationPieChart,
    HoldingsTableWidget,
    KpiCard,
)
from portfolium.views.widgets.emergency_fund_page import EmergencyFundPage
from portfolium.views.widgets.planned_expenses_page import PlannedExpensesPage


@pytest.fixture
def dashboard_controller(mock_market_data):
    accounts = [
        Account(
            name=account_type.capitalize(),
            type=account_type,
            initial_balance=1000,
            transactions=[
                Transaction(
                    type="asset_buy",
                    date=date(2024, 1, 1),
                    symbol="ETF",
                    name="Example ETF",
                    quantity=2,
                    price=100,
                )
            ]
            if account_type != "base"
            else [],
            planned_expenses=[PlannedExpense("Holiday", date(2099, 1, 1), 2000)]
            if account_type == "planned"
            else [],
            target_capital=2000 if account_type == "emergency" else None,
        )
        for account_type in ["investment", "base", "planned", "emergency"]
    ]
    return PortfolioController(Portfolio(accounts), mock_market_data)


def test_kpi_value_and_theme_updates(qtbot):
    card = KpiCard("Balance")
    qtbot.addWidget(card)
    assert card._title_lbl.text() == "Balance"
    assert card._value_lbl.text() == "-"
    assert card.layout().contentsMargins().left() == 12
    assert card.layout().contentsMargins().top() == 10
    card.set_value("100", "#123456")
    assert card._value_lbl.text() == "100"
    assert "#123456" in card._value_lbl.styleSheet()
    card.set_value("200")
    assert ThemeManager().colors()["text"] in card._value_lbl.styleSheet()
    theme = ThemeManager()
    original = theme.current
    try:
        theme.set_theme("light" if original == "dark" else "dark")
        assert theme.colors()["bg_alt"] in card.styleSheet()
        assert theme.colors()["subtext"] in card._title_lbl.styleSheet()
        assert theme.colors()["text"] in card._value_lbl.styleSheet()
        assert card._value_lbl.text() == "200"
    finally:
        theme.set_theme(original)


@pytest.mark.parametrize(
    ("title", "empty_text"),
    [
        ("Allocation", "No allocation data"),
        ("Value by Account Type", "No account data"),
        ("All Assets and Cash", "No holdings or cash"),
    ],
)
def test_allocation_pie_empty_populated_and_theme_redraw(qtbot, title, empty_text):
    chart = AllocationPieChart(title, empty_text)
    qtbot.addWidget(chart)
    assert tuple(chart._fig.get_size_inches()) == (4, 4)
    assert chart.layout().contentsMargins().left() == 0
    assert chart.minimumHeight() == 0
    chart.update_data({})
    assert [text.get_text() for text in chart._ax.texts] == [empty_text]
    chart.update_data({"ETF": 200, "Cash": 800})
    assert chart._ax.get_title() == title
    assert [text.get_text() for text in chart._ax.get_legend().get_texts()] == [
        "ETF",
        "Cash",
    ]
    theme = ThemeManager()
    original = theme.current
    try:
        theme.set_theme("light" if original == "dark" else "dark")
        assert chart._last_data == {"ETF": 200, "Cash": 800}
        assert chart._fig.get_facecolor() == to_rgba(theme.colors()["bg"])
        assert chart._ax.get_title() == title
        assert len(chart._ax.patches) == 2
    finally:
        theme.set_theme(original)
    chart.update_data({})
    assert len(chart._ax.patches) == 0
    assert [text.get_text() for text in chart._ax.texts] == [empty_text]


def test_holdings_table_preserves_formatting_and_defaults(qtbot):
    table = HoldingsTableWidget()
    qtbot.addWidget(table)
    assert [table.horizontalHeaderItem(i).text() for i in range(7)] == [
        "Name",
        "Ticker",
        "Price (€)",
        "Qty",
        "G/L (€)",
        "G/L (%)",
        "Intraday G/L (€)",
    ]
    assert table.editTriggers() == QTableWidget.EditTrigger.NoEditTriggers
    assert table.selectionBehavior() == QTableWidget.SelectionBehavior.SelectRows
    assert not table.isSortingEnabled()
    assert not table.alternatingRowColors()
    assert table.verticalHeader().isHidden()
    assert (
        table.horizontalHeader().sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
    )
    assert all(
        table.horizontalHeader().sectionResizeMode(i)
        == QHeaderView.ResizeMode.ResizeToContents
        for i in range(1, 7)
    )
    table.update_data(
        [
            AssetInfo("ETF", "Example ETF", 2, 120, 100, 130),
            AssetInfo("LOSS", "Loss", 1, 90, 100, 80),
            AssetInfo("ZERO", "Zero", 1, 100, 100, 100),
        ]
    )
    assert [table.item(0, i).text() for i in range(7)] == [
        "Example ETF",
        "ETF",
        "120.00",
        "2.0000",
        "+40.00",
        "+20.00%",
        "-20.00",
    ]
    assert all(
        table.item(0, i).textAlignment() == Qt.AlignRight | Qt.AlignVCenter
        for i in range(7)
    )
    colors = ThemeManager().colors()
    for row, gl, intraday in [
        (0, "green", "red"),
        (1, "red", "green"),
        (2, "green", "green"),
    ]:
        for col in (4, 5):
            assert table.item(row, col).foreground().color().name() == colors[gl]
        assert table.item(row, 6).foreground().color().name() == colors[intraday]
    table.update_data([])
    assert table.rowCount() == 0


@pytest.mark.parametrize(
    "page_class",
    [BaseAccountPage, PlannedExpensesPage, EmergencyFundPage, AllAccountsPage],
)
def test_pages_use_shared_kpis(qtbot, dashboard_controller, page_class):
    page = page_class(dashboard_controller)
    qtbot.addWidget(page)
    page.refresh()
    assert len(page.findChildren(KpiCard)) == 5
    assert all(card._value_lbl.text() != "-" for card in page.findChildren(KpiCard))
    values = [card._value_lbl.text() for card in page.findChildren(KpiCard)]
    theme = ThemeManager()
    original = theme.current
    try:
        theme.set_theme("light" if original == "dark" else "dark")
        assert [card._value_lbl.text() for card in page.findChildren(KpiCard)] == values
        assert all(
            chart._fig.get_facecolor() == to_rgba(theme.colors()["bg"])
            for chart in page.findChildren(AllocationPieChart)
        )
    finally:
        theme.set_theme(original)


@pytest.mark.parametrize(
    ("page_class", "account_type"),
    [(PlannedExpensesPage, "planned"), (EmergencyFundPage, "emergency")],
)
def test_holdings_pages_refresh_without_stale_rows(
    qtbot, dashboard_controller, page_class, account_type
):
    page = page_class(dashboard_controller)
    qtbot.addWidget(page)
    assert isinstance(page._table, HoldingsTableWidget)
    assert page._pie.minimumHeight() == 220
    for _ in range(2):
        page.refresh()
        assert page._table.rowCount() == 1
        assert page._table.item(0, 0).text() == "Example ETF"
        assert page._pie._last_data == {"ETF": 200, "Cash": 800}
    if account_type == "planned":
        assert page._kpi_saved._value_lbl.text() == "€1,000.00"
        assert page._kpi_needed._value_lbl.text() == "€2,000.00"
        assert page._kpi_coverage._value_lbl.text() == "50.0%"
        assert page._goals_layout.count() == 2
    else:
        assert page._kpi_value._value_lbl.text() == "€1,000.00"
        assert page._kpi_coverage._value_lbl.text() == "50.0%"
        assert page._progress_card._status_badge.text() == "IN PROGRESS"
    for account in dashboard_controller.portfolio.accounts:
        if account.type == account_type:
            account.transactions.clear()
            account.planned_expenses.clear()
            account.initial_balance = 0
    page.refresh()
    assert page._table.rowCount() == 0
    assert page._pie._last_data == {}
    if account_type == "planned":
        assert page._goals_layout.count() == 1
        assert page._kpi_goals._value_lbl.text() == "0"


def test_all_accounts_breakdown_formatting(qtbot, dashboard_controller):
    page = AllAccountsPage(dashboard_controller)
    qtbot.addWidget(page)
    for _ in range(2):
        page.refresh()
        assert page._table.rowCount() == 4
        assert page._kpi_total._value_lbl.text() == "€4,000.00"
        assert page._kpi_cash._value_lbl.text() == "€3,400.00"
        assert page._kpi_assets._value_lbl.text() == "€600.00"
        assert page._kpi_accounts._value_lbl.text() == "4"
        assert page._kpi_types._value_lbl.text() == "4"
        assert [page._table.item(0, i).text() for i in range(6)] == [
            "Investment",
            "Investment",
            "800.00",
            "200.00",
            "1,000.00",
            "25.00%",
        ]
    assert [page._table.horizontalHeaderItem(i).text() for i in range(6)] == [
        "Account",
        "Type",
        "Cash (€)",
        "Assets (€)",
        "Total (€)",
        "Share (%)",
    ]
    assert page._table.item(0, 0).textAlignment() == 0
    assert page._table.item(0, 1).textAlignment() == 0
    assert page._table.item(0, 2).textAlignment() == Qt.AlignRight | Qt.AlignVCenter
    assert page._pie_by_type.minimumHeight() == 0
    assert page._pie_allocation.minimumHeight() == 0
    assert page._pie_by_type._ax.get_title() == "Value by Account Type"
    assert page._pie_allocation._ax.get_title() == "All Assets and Cash"


@pytest.mark.parametrize(
    "page_class", [PlannedExpensesPage, EmergencyFundPage, AllAccountsPage]
)
def test_empty_dashboard(qtbot, mock_market_data, page_class):
    page = page_class(PortfolioController(Portfolio([]), mock_market_data))
    qtbot.addWidget(page)
    page.refresh()
    page.refresh()
    assert page._table.rowCount() == 0
    if page_class is AllAccountsPage:
        assert page._kpi_total._value_lbl.text() == "€0.00"
        assert page._pie_by_type._ax.texts[0].get_text() == "No account data"
        assert page._pie_allocation._ax.texts[0].get_text() == "No holdings or cash"
    else:
        assert page._kpi_coverage._value_lbl.text() == "0.0%"
        assert page._pie._ax.texts[0].get_text() == "No allocation data"
