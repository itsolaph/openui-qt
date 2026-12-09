"""Native HiDPI QPainter chart widgets for openui-qt (zero WebEngine)."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

PALETTE = [
    QColor("#FF5A2C"),  # Ember Coral
    QColor("#2F80ED"),  # Cobalt
    QColor("#10B981"),  # Emerald
    QColor("#F59E0B"),  # Amber
    QColor("#8B5CF6"),  # Violet
    QColor("#EC4899"),  # Rose
]


def _normalize_series(series: Any) -> list[tuple[str, list[float]]]:
    if not isinstance(series, list):
        return []
    out: list[tuple[str, list[float]]] = []
    if series and all(isinstance(x, (int, float)) for x in series):
        out.append(("Value", [float(x) for x in series]))
        return out
    for idx, item in enumerate(series):
        if isinstance(item, dict):
            name = str(item.get("category") or item.get("name") or item.get("label") or f"Series {idx + 1}")
            raw_vals = item.get("values") or item.get("data") or []
            vals = [float(v) if isinstance(v, (int, float)) else 0.0 for v in raw_vals] if isinstance(raw_vals, list) else []
            out.append((name, vals))
        elif isinstance(item, list):
            vals = [float(v) if isinstance(v, (int, float)) else 0.0 for v in item]
            out.append((f"Series {idx + 1}", vals))
    return out


class NativeBarChart(QWidget):
    """Crisp native QPainter bar chart with live streaming updates & hover tooltips."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._labels: list[str] = []
        self._series: list[tuple[str, list[float]]] = []
        self._variant: str = "grouped"
        self._x_label: str = ""
        self._y_label: str = ""
        self._bar_rects: list[tuple[QRectF, str]] = []
        self._hover_idx: int = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(210)

    def set_data(
        self,
        labels: list[Any],
        series: Any,
        variant: str = "grouped",
        x_label: str = "",
        y_label: str = "",
        height: int = 220,
    ) -> None:
        new_labels = [str(x) for x in (labels or [])]
        new_series = _normalize_series(series)
        h = max(160, min(520, int(height or 220)))
        if (
            new_labels == self._labels
            and new_series == self._series
            and variant == self._variant
            and x_label == self._x_label
            and y_label == self._y_label
            and self.minimumHeight() == h
        ):
            return
        self._labels = new_labels
        self._series = new_series
        self._variant = variant or "grouped"
        self._x_label = x_label or ""
        self._y_label = y_label or ""
        self.setMinimumHeight(h)
        self.setMaximumHeight(h)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        hit = -1
        for i, (rect, tip) in enumerate(self._bar_rects):
            if rect.contains(pos):
                hit = i
                QToolTip.showText(event.globalPosition().toPoint(), tip, self)
                break
        if hit == -1:
            QToolTip.hideText()
        if hit != self._hover_idx:
            self._hover_idx = hit
            self.update()

    def leaveEvent(self, event) -> None:
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()

        # Card interior background
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#141820"))
        p.drawRoundedRect(QRectF(0, 0, w, h), 10, 10)

        self._bar_rects.clear()
        if not self._labels or not self._series:
            p.setPen(QColor("#6E7788"))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, "Streaming chart data...")
            p.end()
            return

        pad_left = 54
        pad_right = 18
        pad_top = 34 if len(self._series) > 1 else 20
        pad_bottom = 34
        plot = QRectF(pad_left, pad_top, max(40, w - pad_left - pad_right), max(40, h - pad_top - pad_bottom))

        # Legend
        if len(self._series) > 1:
            lx = pad_left
            font_leg = QFont("Segoe UI", 8)
            p.setFont(font_leg)
            for s_idx, (sname, _) in enumerate(self._series):
                col = PALETTE[s_idx % len(PALETTE)]
                p.setBrush(col)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(lx, 10, 10, 10), 2, 2)
                p.setPen(QColor("#C6CDD9"))
                p.drawText(QRectF(lx + 14, 7, 140, 16), Qt.AlignmentFlag.AlignVCenter, sname)
                lx += min(130, p.fontMetrics().horizontalAdvance(sname) + 28)

        # Max value
        n_cats = len(self._labels)
        if self._variant == "stacked":
            max_v = max(
                (sum(vals[i] if i < len(vals) else 0.0 for _, vals in self._series) for i in range(n_cats)),
                default=1.0,
            )
        else:
            all_vals = [v for _, vals in self._series for v in vals[:n_cats]]
            max_v = max(all_vals, default=1.0)
        max_v = max(max_v, 1e-6) * 1.12

        # Gridlines & Y ticks
        font_axis = QFont("Segoe UI", 8)
        p.setFont(font_axis)
        grid_steps = 4
        for step in range(grid_steps + 1):
            frac = step / grid_steps
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor("#242B38"), 1, Qt.PenStyle.DashLine if step > 0 else Qt.PenStyle.SolidLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            tick_val = max_v * frac
            lbl = f"{tick_val:,.0f}" if tick_val >= 10 else f"{tick_val:.1f}"
            p.setPen(QColor("#7E8799"))
            p.drawText(QRectF(4, y - 8, pad_left - 10, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, lbl)

        # Bars
        slot_w = plot.width() / max(1, n_cats)
        group_w = slot_w * 0.72
        n_ser = max(1, len(self._series))

        rect_counter = 0
        for i, cat in enumerate(self._labels):
            cx = plot.left() + i * slot_w + (slot_w - group_w) / 2.0
            if self._variant == "stacked":
                acc_h = 0.0
                for s_idx, (sname, vals) in enumerate(self._series):
                    val = vals[i] if i < len(vals) else 0.0
                    bh = (max(0.0, val) / max_v) * plot.height()
                    rect = QRectF(cx, plot.bottom() - acc_h - bh, group_w, bh)
                    col = QColor(PALETTE[s_idx % len(PALETTE)])
                    if rect_counter == self._hover_idx:
                        col = col.lighter(120)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(col)
                    p.drawRoundedRect(rect, 3, 3)
                    self._bar_rects.append((rect, f"{cat} · {sname}: {val:g}"))
                    rect_counter += 1
                    acc_h += bh
            else:
                bar_w = max(4.0, (group_w - (n_ser - 1) * 4.0) / n_ser)
                for s_idx, (sname, vals) in enumerate(self._series):
                    val = vals[i] if i < len(vals) else 0.0
                    bh = (max(0.0, val) / max_v) * plot.height()
                    bx = cx + s_idx * (bar_w + 4.0)
                    rect = QRectF(bx, plot.bottom() - bh, bar_w, max(2.0, bh))
                    col = QColor(PALETTE[s_idx % len(PALETTE)])
                    if rect_counter == self._hover_idx:
                        col = col.lighter(122)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(col)
                    p.drawRoundedRect(rect, 4, 4)
                    self._bar_rects.append((rect, f"{cat} · {sname}: {val:g}"))
                    rect_counter += 1

            # X label
            p.setPen(QColor("#A7B0C0"))
            elided = p.fontMetrics().elidedText(cat, Qt.TextElideMode.ElideRight, int(slot_w) - 4)
            p.drawText(
                QRectF(plot.left() + i * slot_w, plot.bottom() + 6, slot_w, 20),
                Qt.AlignmentFlag.AlignCenter,
                elided,
            )

        p.end()


class NativeLineChart(QWidget):
    """Crisp native QPainter multi-series line chart."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._labels: list[str] = []
        self._series: list[tuple[str, list[float]]] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(210)

    def set_data(self, labels: list[Any], series: Any, height: int = 220) -> None:
        new_labels = [str(x) for x in (labels or [])]
        new_series = _normalize_series(series)
        h = max(160, min(520, int(height or 220)))
        if new_labels == self._labels and new_series == self._series and self.minimumHeight() == h:
            return
        self._labels = new_labels
        self._series = new_series
        self.setMinimumHeight(h)
        self.setMaximumHeight(h)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#141820"))
        p.drawRoundedRect(QRectF(0, 0, w, h), 10, 10)

        if not self._labels or not self._series:
            p.setPen(QColor("#6E7788"))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, "Streaming line data...")
            p.end()
            return

        pad_left, pad_right, pad_top, pad_bottom = 52, 20, 26, 32
        plot = QRectF(pad_left, pad_top, max(40, w - pad_left - pad_right), max(40, h - pad_top - pad_bottom))
        all_vals = [v for _, vals in self._series for v in vals]
        min_v = min(all_vals, default=0.0)
        max_v = max(all_vals, default=1.0)
        if math.isclose(min_v, max_v):
            max_v = min_v + 1.0
        span = (max_v - min_v) * 1.15
        low = min(0.0, min_v)

        font_axis = QFont("Segoe UI", 8)
        p.setFont(font_axis)
        for step in range(5):
            frac = step / 4.0
            y = plot.bottom() - frac * plot.height()
            p.setPen(QPen(QColor("#242B38"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            val = low + span * frac
            p.setPen(QColor("#7E8799"))
            p.drawText(QRectF(4, y - 8, pad_left - 10, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{val:,.1f}")

        n_pts = len(self._labels)
        for s_idx, (_, vals) in enumerate(self._series):
            col = PALETTE[s_idx % len(PALETTE)]
            path = QPainterPath()
            pts: list[QPointF] = []
            for i in range(min(n_pts, len(vals))):
                x = plot.left() + (i / max(1, n_pts - 1)) * plot.width() if n_pts > 1 else plot.center().x()
                y = plot.bottom() - ((vals[i] - low) / span) * plot.height()
                pt = QPointF(x, y)
                pts.append(pt)
                if i == 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
            p.setPen(QPen(col, 2.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            p.setBrush(col)
            for pt in pts:
                p.drawEllipse(pt, 3.5, 3.5)

        slot = plot.width() / max(1, n_pts)
        p.setPen(QColor("#A7B0C0"))
        for i, lbl in enumerate(self._labels):
            x = plot.left() + (i / max(1, n_pts - 1)) * plot.width() if n_pts > 1 else plot.center().x()
            p.drawText(QRectF(x - slot / 2, plot.bottom() + 6, slot, 18), Qt.AlignmentFlag.AlignCenter, lbl)
        p.end()


class NativePieChart(QWidget):
    """Crisp native QPainter donut/pie chart."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._slices: list[tuple[str, float]] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(210)

    def set_data(self, slices: Any, height: int = 220) -> None:
        parsed: list[tuple[str, float]] = []
        if isinstance(slices, list):
            for idx, item in enumerate(slices):
                if isinstance(item, dict):
                    lbl = str(item.get("category") or item.get("label") or item.get("name") or f"Slice {idx + 1}")
                    val = float(item.get("value") or 0.0)
                    parsed.append((lbl, max(0.0, val)))
        h = max(160, min(420, int(height or 220)))
        if parsed == self._slices and self.minimumHeight() == h:
            return
        self._slices = parsed
        self.setMinimumHeight(h)
        self.setMaximumHeight(h)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#141820"))
        p.drawRoundedRect(QRectF(0, 0, w, h), 10, 10)

        total = sum(v for _, v in self._slices)
        if not self._slices or total <= 0:
            p.setPen(QColor("#6E7788"))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, "No slice data")
            p.end()
            return

        diam = min(h - 32, w * 0.45)
        pie_rect = QRectF(24, (h - diam) / 2, diam, diam)
        start_angle = 90 * 16
        for idx, (lbl, val) in enumerate(self._slices):
            span = int(round((val / total) * 360 * 16))
            p.setBrush(PALETTE[idx % len(PALETTE)])
            p.drawPie(pie_rect, start_angle, -span)
            start_angle -= span

        # Donut cutout
        inner = diam * 0.48
        p.setBrush(QColor("#141820"))
        p.drawEllipse(QRectF(pie_rect.center().x() - inner / 2, pie_rect.center().y() - inner / 2, inner, inner))

        # Legend
        lx = pie_rect.right() + 24
        ly = 24
        p.setFont(QFont("Segoe UI", 9))
        for idx, (lbl, val) in enumerate(self._slices):
            p.setBrush(PALETTE[idx % len(PALETTE)])
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(lx, ly + 3, 10, 10), 2, 2)
            p.setPen(QColor("#D8DEE9"))
            pct = (val / total) * 100
            p.drawText(QRectF(lx + 16, ly, w - lx - 24, 18), Qt.AlignmentFlag.AlignVCenter, f"{lbl} ({pct:.0f}%)")
            ly += 22
        p.end()
