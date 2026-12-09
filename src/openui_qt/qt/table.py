"""Native Qt Model/View table backed by QAbstractTableModel + QSortFilterProxyModel."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import QHeaderView, QSizePolicy, QTableView, QVBoxLayout, QWidget


class OpenUITableModel(QAbstractTableModel):
    """Streaming-friendly table model that uses beginInsertRows/dataChanged without resetting scroll."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._headers: list[str] = []
        self._col_types: list[str] = []
        self._rows: list[list[Any]] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._headers)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < len(self._headers):
                return self._headers[section]
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        r, c = index.row(), index.column()
        if r >= len(self._rows) or c >= len(self._rows[r]):
            return None
        val = self._rows[r][c]
        if role == Qt.ItemDataRole.DisplayRole:
            if val is None:
                return ""
            if isinstance(val, bool):
                return "true" if val else "false"
            return str(val)
        if role == Qt.ItemDataRole.UserRole:
            # Raw numeric/comparable value for QSortFilterProxyModel sorting
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val)
            return str(val or "").lower()
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if c < len(self._col_types) and self._col_types[c] == "number":
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return None

    def update_columns(self, columns: list[dict[str, Any]]) -> None:
        """Incrementally diff incoming OpenUI Col(...) nodes against current table rows."""
        new_headers: list[str] = []
        new_types: list[str] = []
        col_data: list[list[Any]] = []
        for col in columns:
            if not isinstance(col, dict):
                continue
            props = col.get("props") if col.get("type") == "element" else col
            if not isinstance(props, dict):
                continue
            new_headers.append(str(props.get("label") or ""))
            new_types.append(str(props.get("type") or "string"))
            raw = props.get("data")
            col_data.append(list(raw) if isinstance(raw, list) else [])

        max_rows = max((len(cd) for cd in col_data), default=0)
        new_rows: list[list[Any]] = [
            [col_data[c][r] if r < len(col_data[c]) else None for c in range(len(col_data))]
            for r in range(max_rows)
        ]

        # Schema change -> full model reset
        if new_headers != self._headers:
            self.beginResetModel()
            self._headers = new_headers
            self._col_types = new_types
            self._rows = new_rows
            self.endResetModel()
            return

        self._col_types = new_types
        old_n = len(self._rows)
        new_n = len(new_rows)
        common = min(old_n, new_n)

        # Update existing changed rows in place (preserves scroll & selection)
        for r in range(common):
            if self._rows[r] != new_rows[r]:
                self._rows[r] = new_rows[r]
                if self._headers:
                    self.dataChanged.emit(self.index(r, 0), self.index(r, len(self._headers) - 1))

        # Append streaming rows via beginInsertRows (zero flicker!)
        if new_n > old_n:
            self.beginInsertRows(QModelIndex(), old_n, new_n - 1)
            self._rows.extend(new_rows[old_n:])
            self.endInsertRows()
        elif new_n < old_n:
            self.beginRemoveRows(QModelIndex(), new_n, old_n - 1)
            del self._rows[new_n:]
            self.endRemoveRows()


class NativeOpenUITable(QWidget):
    """Native QTableView with QSortFilterProxyModel sorting and streaming append support."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = OpenUITableModel(self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.proxy.setDynamicSortFilter(True)

        self.view = QTableView(self)
        self.view.setModel(self.proxy)
        self.view.setSortingEnabled(True)
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.view.verticalHeader().setVisible(False)
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.view.horizontalHeader().setHighlightSections(False)
        self.view.setShowGrid(False)
        self.view.setWordWrap(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def update_columns(self, columns: list[dict[str, Any]]) -> None:
        self.model.update_columns(columns)
        rows = self.model.rowCount()
        row_h = 34
        header_h = 36
        target_h = min(360, max(96, header_h + max(1, rows) * row_h + 6))
        self.view.setMinimumHeight(target_h)
        self.view.setMaximumHeight(target_h)
