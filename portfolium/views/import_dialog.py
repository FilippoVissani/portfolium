"""Desktop review and confirmation dialog for plugin-based CSV imports."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..controllers.portfolio_controller import PortfolioController
from ..services.import_plugins import PluginRegistry, discover_plugins
from ..services.transaction_importer import (
    ImportPlan,
    ImportResult,
    TransactionImporter,
)


class ImportDialog(QDialog):
    """Select inputs, review each CSV row, and explicitly commit the import."""

    def __init__(
        self,
        controller: PortfolioController,
        parent: QWidget | None = None,
        importer: TransactionImporter | None = None,
        plugin_registry: PluginRegistry | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.plugin_registry = plugin_registry or discover_plugins()
        self.importer = importer or TransactionImporter(
            plugin_registry=self.plugin_registry
        )
        self.import_plan: ImportPlan | None = None
        self.import_result: ImportResult | None = None
        self._display_rows: list[tuple[str, int]] = []
        self._selection_dirty = False
        self._inputs_changed = False

        self.setWindowTitle("Import CSV Transactions")
        self.resize(1000, 620)
        self._build_ui()
        self._populate_plugins()
        self._populate_targets()
        self._update_controls()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.plugin_combo = QComboBox()
        form.addRow("Bank plugin:", self.plugin_combo)

        csv_row = QHBoxLayout()
        self.csv_path_edit = QLineEdit()
        self.csv_path_edit.setReadOnly(True)
        self.csv_browse_button = QPushButton("Choose CSV…")
        self.csv_browse_button.clicked.connect(self._choose_csv)
        self.csv_path_edit.textChanged.connect(self._mark_preview_dirty)
        csv_row.addWidget(self.csv_path_edit, stretch=1)
        csv_row.addWidget(self.csv_browse_button)
        csv_container = QWidget()
        csv_container.setLayout(csv_row)
        form.addRow("CSV file:", csv_container)

        self.target_combo = QComboBox()
        form.addRow("Account file:", self.target_combo)
        layout.addLayout(form)

        self.plugin_diagnostics = QPlainTextEdit()
        self.plugin_diagnostics.setReadOnly(True)
        self.plugin_diagnostics.setMaximumHeight(72)
        layout.addWidget(self.plugin_diagnostics)

        self.status_label = QLabel(
            "Choose a CSV file and account, then preview the rows."
        )
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.rows_table = QTableWidget(0, 6)
        self.rows_table.setHorizontalHeaderLabels(
            ["Include / exclude", "CSV row", "Date", "Type", "Transaction", "Review"]
        )
        self.rows_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.rows_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.rows_table.verticalHeader().setVisible(False)
        self.rows_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.ResizeToContents
        )
        self.rows_table.horizontalHeader().setSectionResizeMode(
            5, QHeaderView.ResizeMode.Stretch
        )
        self.rows_table.itemChanged.connect(self._on_row_selection_changed)
        layout.addWidget(self.rows_table, stretch=1)

        self.duplicate_acknowledgment = QCheckBox(
            "I reviewed possible duplicates and explicitly allow selected matches"
        )
        self.duplicate_acknowledgment.setEnabled(False)
        layout.addWidget(self.duplicate_acknowledgment)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.preview_button = QPushButton("Preview")
        self.preview_button.clicked.connect(self._preview)
        self.import_button = QPushButton("Import selected")
        self.import_button.clicked.connect(self._commit)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.preview_button)
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

    def _populate_plugins(self) -> None:
        for plugin_id, plugin in sorted(
            self.plugin_registry.plugins.items(),
            key=lambda item: item[1].display_name.lower(),
        ):
            self.plugin_combo.addItem(plugin.display_name, plugin_id)
        if self.plugin_registry.diagnostics:
            self.plugin_diagnostics.setPlainText(
                "Plugin diagnostics (external plugins are trusted local Python code):\n"
                + "\n".join(
                    f"{item.path}: {item.message}"
                    for item in self.plugin_registry.diagnostics
                )
            )
        else:
            self.plugin_diagnostics.setPlainText(
                "Only install plugins from sources you trust; they run with your user permissions."
            )
        self.plugin_combo.currentIndexChanged.connect(self._mark_preview_dirty)

    def _populate_targets(self) -> None:
        directory = self.controller.data_directory
        if directory is not None and directory.is_dir():
            for path in sorted(directory.glob("*.yaml")):
                self.target_combo.addItem(path.name, str(path))
        self.target_combo.currentIndexChanged.connect(self._mark_preview_dirty)
        if not self.target_combo.count():
            self.status_label.setText(
                "No account YAML files were found in the configured data directory."
            )

    def _choose_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose bank CSV",
            str(Path.cwd()),
            "CSV files (*.csv);;All files (*)",
        )
        if path:
            self.csv_path_edit.setText(path)

    def _mark_preview_dirty(self, *_args) -> None:
        self._selection_dirty = self.import_plan is not None
        self._inputs_changed = True
        self._update_controls()

    def _update_controls(self) -> None:
        self.preview_button.setEnabled(
            bool(self.plugin_combo.currentData())
            and bool(self.csv_path_edit.text())
            and bool(self.target_combo.currentData())
        )
        self.import_button.setEnabled(
            self.import_plan is not None and not self._selection_dirty
        )

    def _selected_excluded_rows(self) -> set[int]:
        excluded_rows: set[int] = set()
        for table_row, (row_kind, source_row) in enumerate(self._display_rows):
            item = self.rows_table.item(table_row, 0)
            selected = item is not None and item.checkState() == Qt.Checked
            if row_kind == "valid" and not selected:
                excluded_rows.add(source_row)
            elif row_kind == "error" and selected:
                excluded_rows.add(source_row)
        return excluded_rows

    def _preview(self) -> None:
        excluded_rows = (
            self._selected_excluded_rows()
            if self.import_plan is not None and not self._inputs_changed
            else set()
        )
        try:
            plan = self.importer.preview(
                self.plugin_combo.currentData(),
                Path(self.csv_path_edit.text()),
                Path(self.target_combo.currentData()),
                excluded_rows=excluded_rows,
            )
        except Exception as error:
            self.import_plan = None
            self._selection_dirty = False
            self._inputs_changed = False
            self._display_rows = []
            self.rows_table.setRowCount(0)
            self.duplicate_acknowledgment.setChecked(False)
            self.duplicate_acknowledgment.setEnabled(False)
            self.status_label.setText(f"Preview failed: {error}")
            self._update_controls()
            return

        self.import_plan = plan
        self._selection_dirty = False
        self._inputs_changed = False
        self._render_plan(plan)
        self.duplicate_acknowledgment.setChecked(False)
        self.duplicate_acknowledgment.setEnabled(bool(plan.duplicate_matches))
        self._update_controls()

    def _render_plan(self, plan: ImportPlan) -> None:
        duplicates_by_row: dict[int, list[str]] = {}
        for match in plan.duplicate_matches:
            if match.existing_transaction is not None:
                description = f"existing transaction {match.existing_transaction}"
            else:
                description = f"CSV row {match.earlier_source_row}"
            duplicates_by_row.setdefault(match.source_row, []).append(description)

        display_rows = [(row.source_row, "valid", row) for row in plan.rows] + [
            (error.source_row, "error", error) for error in plan.row_errors
        ]
        display_rows.sort(key=lambda item: (item[0], item[1]))
        self._display_rows = [
            (kind, source_row) for source_row, kind, _ in display_rows
        ]

        self.rows_table.blockSignals(True)
        self.rows_table.setRowCount(len(display_rows))
        for table_row, (source_row, kind, value) in enumerate(display_rows):
            checkbox_item = QTableWidgetItem()
            checkbox_item.setFlags(
                Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
            )
            if kind == "valid":
                checkbox_item.setCheckState(
                    Qt.Checked if value.included else Qt.Unchecked
                )
                transaction = value.transaction
                date_text = transaction.date.isoformat()
                type_text = transaction.type
                if transaction.amount is not None:
                    detail = f"{transaction.amount} — {transaction.description or ''}"
                else:
                    detail = f"{transaction.quantity} × {transaction.symbol} @ {transaction.price}"
                    if transaction.name:
                        detail += f" — {transaction.name}"
                review = "; ".join(duplicates_by_row.get(source_row, [])) or "Ready"
            else:
                checkbox_item.setCheckState(
                    Qt.Checked if source_row in plan.excluded_rows else Qt.Unchecked
                )
                date_text = ""
                type_text = "Row error"
                detail = value.message
                review = "Check to explicitly exclude this row before importing"

            self.rows_table.setItem(table_row, 0, checkbox_item)
            self.rows_table.setItem(table_row, 1, QTableWidgetItem(str(source_row)))
            self.rows_table.setItem(table_row, 2, QTableWidgetItem(date_text))
            self.rows_table.setItem(table_row, 3, QTableWidgetItem(type_text))
            self.rows_table.setItem(table_row, 4, QTableWidgetItem(detail))
            self.rows_table.setItem(table_row, 5, QTableWidgetItem(review))
        self.rows_table.blockSignals(False)

        self.status_label.setText(
            f"Preview {plan.fingerprint[:12]} — {len(plan.rows)} valid transaction(s), "
            f"{len(plan.row_errors)} row error(s), {len(plan.duplicate_matches)} possible duplicate match(es)."
        )

    def _on_row_selection_changed(self, item: QTableWidgetItem) -> None:
        if item.column() == 0 and self.import_plan is not None:
            self._selection_dirty = True
            self.import_button.setEnabled(False)
            self.status_label.setText(
                "Selection changed; preview again to update the import plan."
            )

    def _commit(self) -> None:
        plan = self.import_plan
        if plan is None or self._selection_dirty:
            QMessageBox.warning(
                self, "Import", "Preview the current selection before importing."
            )
            return

        unexcluded_errors = [
            error
            for error in plan.row_errors
            if error.source_row not in plan.excluded_rows
        ]
        if unexcluded_errors:
            rows = ", ".join(str(error.source_row) for error in unexcluded_errors)
            QMessageBox.warning(
                self,
                "Invalid rows",
                f"Check the selection box for every invalid row to explicitly exclude it: {rows}.",
            )
            return

        if not any(row.included for row in plan.rows):
            QMessageBox.warning(self, "Import", "No valid transactions are selected.")
            return

        allow_duplicates = self.duplicate_acknowledgment.isChecked()
        if plan.duplicate_matches and not allow_duplicates:
            QMessageBox.warning(
                self,
                "Possible duplicates",
                "Review the duplicate matches and explicitly allow them or uncheck those rows.",
            )
            return

        message = (
            f"Import {sum(row.included for row in plan.rows)} transaction(s) into "
            f"{plan.target_path.name}? A backup will be created first."
        )
        if plan.duplicate_matches:
            message += " Possible duplicate rows are included."
        if (
            QMessageBox.question(
                self,
                "Confirm import",
                message,
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return

        try:
            self.import_result = self.importer.commit(
                plan, allow_duplicates=allow_duplicates
            )
        except Exception as error:
            self.import_plan = None
            self._update_controls()
            QMessageBox.critical(self, "Import failed", str(error))
            return
        self.accept()
