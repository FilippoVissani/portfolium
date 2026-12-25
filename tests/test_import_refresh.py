"""Tests that active background refreshes cannot publish pre-import data."""

import threading
from datetime import date

import pandas as pd

from portfolium.views.widgets.historical_chart import HistoricalChartWidget
from portfolium.views.widgets.investments_page import InvestmentsPage


class _BlockingInvestmentController:
    def __init__(self) -> None:
        self.portfolio_generation = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def refresh_market_data(self, expected_generation: int | None = None) -> None:
        if expected_generation == 0:
            self.started.set()
            self.release.wait(timeout=5)

    def get_investment_asset_infos(self):
        return []

    def get_investment_allocation_data(self):
        return {}

    def get_total_investment_value(self) -> float:
        return self.portfolio_generation * 100.0

    def get_total_investment_gain_loss(self):
        return float(self.portfolio_generation), float(self.portfolio_generation)


def test_investments_page_discards_old_worker_result_after_reload(qtbot, monkeypatch):
    controller = _BlockingInvestmentController()
    page = InvestmentsPage(controller)
    qtbot.addWidget(page)
    monkeypatch.setattr(page._historical_chart, "refresh", lambda: None)
    updated_values = []
    monkeypatch.setattr(
        page._summary_bar,
        "update_values",
        lambda *values: updated_values.append(values),
    )

    page.refresh()
    qtbot.waitUntil(controller.started.is_set)
    controller.portfolio_generation = 1
    page.refresh()
    controller.release.set()

    qtbot.waitUntil(lambda: updated_values == [(100.0, 1.0, 1.0)])
    qtbot.waitUntil(lambda: page._worker is not None and not page._worker.isRunning())


class _BlockingHistoricalController:
    def __init__(self) -> None:
        self.portfolio_generation = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def get_investment_historical_performance(self, _start: date, _end: date):
        generation = self.portfolio_generation
        if generation == 0:
            self.started.set()
            self.release.wait(timeout=5)
        return pd.Series(
            [generation * 10.0 + 1.0, generation * 10.0 + 2.0],
            index=pd.date_range("2025-01-01", periods=2),
        )


def test_historical_chart_discards_old_worker_result_after_reload(qtbot):
    controller = _BlockingHistoricalController()
    chart = HistoricalChartWidget(controller)
    qtbot.addWidget(chart)

    chart.refresh()
    qtbot.waitUntil(controller.started.is_set)
    controller.portfolio_generation = 1
    chart.refresh()
    controller.release.set()

    qtbot.waitUntil(lambda: chart._last_series is not None)
    qtbot.waitUntil(lambda: chart._last_series.iloc[-1] == 12.0)
    qtbot.waitUntil(lambda: chart._worker is not None and not chart._worker.isRunning())
