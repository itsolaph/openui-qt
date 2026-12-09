"""Identity-preserving retained Qt6 (PySide6) renderer for OpenUI Lang 1.0."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import QUrl

from ..lang import (
    OpenUIRuntime,
    is_element_node,
    parse_structured_rules,
    resolve_state_field,
    validate,
)
from .charts import NativeBarChart, NativeLineChart, NativePieChart
from .library import DEFAULT_BINDABLE_PROPS, DEFAULT_FUNCTIONS, build_default_library_schema
from .table import NativeOpenUITable

GAP_PX = {"none": 0, "xs": 4, "s": 8, "m": 12, "l": 18, "xl": 24}


def _node_key(node: dict[str, Any], parent_key: str, idx: int) -> str:
    """Stable identity key so retained QWidgets survive streaming & edit-merge."""
    sid = node.get("statementId")
    if sid:
        return f"stmt:{sid}"
    cid = node.get("componentId")
    if cid:
        return f"cid:{cid}"
    tname = node.get("typeName", "Unknown")
    # For named inputs/forms/tabs without statementId, key on their semantic name
    name_prop = node.get("props", {}).get("name")
    if isinstance(name_prop, str) and name_prop:
        return f"{parent_key}/{tname}[name={name_prop}]"
    return f"{parent_key}/{tname}[{idx}]"


@dataclass
class _MountedWidget:
    key: str
    type_name: str
    widget: QWidget
    extra: dict[str, Any] = field(default_factory=dict)


class OpenUIQtRenderer(QWidget):
    """Native Qt6 streaming renderer for OpenUI Lang 1.0.

    Reconciles evaluated OpenUI trees in place against a retained `key -> QWidget` registry,
    preserving keyboard focus, text caret, selection, and scroll offsets across live
    streaming updates and incremental edit-merges.
    """

    actionTriggered = Signal(dict)
    stateChanged = Signal(dict)
    treeUpdated = Signal(object)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        schema: dict[str, Any] | None = None,
        root_name: str = "Stack",
        bindable_props: dict[str, set[str]] | None = None,
        functions: dict[str, dict[str, Any]] | None = None,
        tool_provider: dict[str, Any] | None = None,
        scrollable: bool = True,
    ) -> None:
        super().__init__(parent)
        self._schema = schema or build_default_library_schema()
        self._bindable = bindable_props if bindable_props is not None else DEFAULT_BINDABLE_PROPS
        self._functions = functions if functions is not None else DEFAULT_FUNCTIONS
        self._custom_renderers: dict[str, Callable[[dict[str, Any], _MountedWidget | None], QWidget]] = {}
        self._mounted: dict[str, _MountedWidget] = {}
        self._reconciling = False
        self._action_log: list[dict[str, Any]] = []

        self.runtime = OpenUIRuntime(
            self._schema,
            root_name,
            bindable_props=self._bindable,
            functions=self._functions,
            tool_provider=tool_provider,
            on_action=self._handle_runtime_action,
            on_state_update=self._handle_state_update,
        )
        self.runtime.subscribe(self._on_runtime_update)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._canvas = QWidget(self)
        self._canvas.setObjectName("openuiCanvas")
        self._canvas_layout = QVBoxLayout(self._canvas)
        self._canvas_layout.setContentsMargins(16, 16, 16, 16)
        self._canvas_layout.setSpacing(12)
        self._canvas_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        if scrollable:
            self._scroll = QScrollArea(self)
            self._scroll.setWidgetResizable(True)
            self._scroll.setFrameShape(QFrame.Shape.NoFrame)
            self._scroll.setWidget(self._canvas)
            outer.addWidget(self._scroll)
        else:
            self._scroll = None
            outer.addWidget(self._canvas)

    def register_component(
        self,
        name: str,
        renderer: Callable[[dict[str, Any], _MountedWidget | None], QWidget],
    ) -> None:
        """Register a custom QWidget factory/updater for a component type."""
        self._custom_renderers[name] = renderer

    def set_text(self, full_text: str, *, complete: bool = False) -> dict[str, Any] | None:
        return self.runtime.set_text(full_text, complete=complete)

    def push_chunk(self, chunk: str, *, complete: bool = False) -> dict[str, Any] | None:
        return self.runtime.push_chunk(chunk, complete=complete)

    def reset(self) -> None:
        self.runtime.reset()
        self._clear_mounted()

    def widget_for(self, statement_id: str) -> QWidget | None:
        """Return the retained QWidget mounted for a given OpenUI statementId."""
        m = self._mounted.get(f"stmt:{statement_id}")
        return m.widget if m else None

    def mounted_count(self) -> int:
        return len(self._mounted)

    def _clear_mounted(self) -> None:
        for m in list(self._mounted.values()):
            m.widget.setParent(None)
            m.widget.deleteLater()
        self._mounted.clear()

    def _handle_state_update(self, snap: dict[str, Any]) -> None:
        self.stateChanged.emit(snap)

    def _handle_runtime_action(self, event: dict[str, Any]) -> None:
        self._action_log.append(event)
        atype = event.get("type")
        params = event.get("params") or {}
        if atype == "open_url" and params.get("url"):
            QDesktopServices.openUrl(QUrl(str(params["url"])))
        elif atype == "CopyToClipboard" and params.get("text") is not None:
            cb = QGuiApplication.clipboard()
            if cb is not None:
                cb.setText(str(params["text"]))
        self.actionTriggered.emit(event)

    def _fire_action(self, label: str, form_name: str | None, action: Any) -> None:
        coro = self.runtime.trigger_action(label, form_name, action)
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(coro)
        except RuntimeError:
            asyncio.run(coro)

    def _on_runtime_update(self) -> None:
        if self._reconciling:
            return
        self._reconciling = True
        try:
            tree = self.runtime.tree
            used_keys: set[str] = set()
            if tree is not None:
                root_w = self._reconcile_node(tree, "root", 0, None, used_keys)
                self._sync_layout_children(self._canvas_layout, [root_w] if root_w else [])
            else:
                self._sync_layout_children(self._canvas_layout, [])

            # Prune removed widgets that are no longer in the live tree
            for key in list(self._mounted.keys()):
                if key not in used_keys:
                    mw = self._mounted.pop(key)
                    mw.widget.setParent(None)
                    mw.widget.deleteLater()

            self.treeUpdated.emit(tree)
        finally:
            self._reconciling = False

    def _sync_layout_children(self, layout: QBoxLayout, desired: list[QWidget]) -> None:
        """Reorder/insert widgets inside a QBoxLayout WITHOUT destroying retained instances.

        Preserves Qt keyboard focus, caret position, and selection on surviving QLineEdit /
        QPlainTextEdit / QSlider widgets even when siblings are inserted above them.
        """
        desired_set = set(desired)
        # Detach any widgets in layout that are no longer desired (without deleting retained ones)
        for i in range(layout.count() - 1, -1, -1):
            item = layout.itemAt(i)
            w = item.widget() if item else None
            if w is None or w not in desired_set:
                layout.takeAt(i)

        # Ensure exact order — only call insertWidget when index actually differs!
        for target_idx, w in enumerate(desired):
            cur_idx = layout.indexOf(w)
            if cur_idx == target_idx:
                continue
            if cur_idx != -1:
                layout.takeAt(cur_idx)
            layout.insertWidget(target_idx, w)
            if not w.isVisible():
                w.show()

    def _reconcile_node(
        self,
        node: Any,
        parent_key: str,
        idx: int,
        form_name: str | None,
        used_keys: set[str],
    ) -> QWidget | None:
        if not is_element_node(node):
            return None
        tname = node["typeName"]
        props = node["props"]
        key = _node_key(node, parent_key, idx)
        used_keys.add(key)

        existing = self._mounted.get(key)
        if existing is not None and existing.type_name != tname:
            existing.widget.setParent(None)
            existing.widget.deleteLater()
            del self._mounted[key]
            existing = None

        if tname in self._custom_renderers:
            w = self._custom_renderers[tname](node, existing)
            self._mounted[key] = _MountedWidget(key, tname, w)
            return w

        if tname in ("Stack", "Card"):
            return self._reconcile_container(key, tname, props, form_name, used_keys, existing)
        if tname in ("CardHeader", "Header"):
            return self._reconcile_header(key, tname, props, existing)
        if tname == "TextContent":
            return self._reconcile_text(key, props, existing)
        if tname == "Badge":
            return self._reconcile_badge(key, props, existing)
        if tname in ("Metric", "Stat"):
            return self._reconcile_metric(key, tname, props, existing)
        if tname == "Callout":
            return self._reconcile_callout(key, props, existing)
        if tname == "Divider":
            return self._reconcile_divider(key, props, existing)
        if tname == "Progress":
            return self._reconcile_progress(key, props, existing)
        if tname == "CodeBlock":
            return self._reconcile_code(key, props, existing)
        if tname == "Table":
            return self._reconcile_table(key, props, existing)
        if tname == "BarChart":
            return self._reconcile_bar_chart(key, props, existing)
        if tname == "LineChart":
            return self._reconcile_line_chart(key, props, existing)
        if tname == "PieChart":
            return self._reconcile_pie_chart(key, props, existing)
        if tname == "Tabs":
            return self._reconcile_tabs(key, props, form_name, used_keys, existing)
        if tname == "Form":
            return self._reconcile_form(key, props, used_keys, existing)
        if tname == "FormControl":
            return self._reconcile_form_control(key, props, form_name, used_keys, existing)
        if tname == "Input":
            return self._reconcile_input(key, props, form_name, existing)
        if tname == "TextArea":
            return self._reconcile_textarea(key, props, form_name, existing)
        if tname == "Select":
            return self._reconcile_select(key, props, form_name, existing)
        if tname == "Slider":
            return self._reconcile_slider(key, props, form_name, existing)
        if tname == "Switch":
            return self._reconcile_switch(key, props, form_name, existing)
        if tname == "Button":
            return self._reconcile_button(key, props, form_name, existing)
        if tname == "Buttons":
            return self._reconcile_buttons(key, props, form_name, used_keys, existing)
        if tname == "List":
            return self._reconcile_list(key, props, form_name, used_keys, existing)
        if tname == "ListItem":
            return self._reconcile_list_item(key, props, form_name, existing)

        # Graceful generic fallback for custom/unknown schema components
        return self._reconcile_fallback(key, tname, props, existing)

    def _reconcile_container(
        self,
        key: str,
        tname: str,
        props: dict[str, Any],
        form_name: str | None,
        used_keys: set[str],
        existing: _MountedWidget | None,
    ) -> QWidget:
        direction = props.get("direction") or "column"
        gap = GAP_PX.get(str(props.get("gap") or "m"), 12)
        variant = str(props.get("variant") or "card") if tname == "Card" else "stack"

        if existing is None:
            frame = QFrame(self._canvas)
            frame.setObjectName(f"openui_{tname.lower()}_{variant}")
            frame.setProperty("openuiRole", tname.lower())
            frame.setProperty("openuiVariant", variant)
            layout: QBoxLayout = QHBoxLayout(frame) if direction == "row" else QVBoxLayout(frame)
            if tname == "Card":
                layout.setContentsMargins(16, 14, 16, 14)
            else:
                layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(gap)
            existing = _MountedWidget(key, tname, frame, {"layout": layout, "direction": direction})
            self._mounted[key] = existing
        else:
            frame = existing.widget
            layout = existing.extra["layout"]
            if existing.extra.get("direction") != direction:
                layout.setDirection(
                    QBoxLayout.Direction.LeftToRight if direction == "row" else QBoxLayout.Direction.TopToBottom
                )
                existing.extra["direction"] = direction
            layout.setSpacing(gap)

        children = props.get("children") or []
        child_widgets: list[QWidget] = []
        if isinstance(children, list):
            for ci, child in enumerate(children):
                cw = self._reconcile_node(child, key, ci, form_name, used_keys)
                if cw is not None:
                    child_widgets.append(cw)
        self._sync_layout_children(layout, child_widgets)
        return frame

    def _reconcile_header(
        self, key: str, tname: str, props: dict[str, Any], existing: _MountedWidget | None
    ) -> QWidget:
        if existing is None:
            box = QWidget(self._canvas)
            ly = QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 4)
            ly.setSpacing(2)
            title_lbl = QLabel(box)
            title_lbl.setProperty("openuiRole", "title")
            title_lbl.setWordWrap(True)
            sub_lbl = QLabel(box)
            sub_lbl.setProperty("openuiRole", "subtitle")
            sub_lbl.setWordWrap(True)
            ly.addWidget(title_lbl)
            ly.addWidget(sub_lbl)
            existing = _MountedWidget(key, tname, box, {"title": title_lbl, "sub": sub_lbl})
            self._mounted[key] = existing
        title_text = str(props.get("title") or "")
        sub_text = str(props.get("subtitle") or "")
        if existing.extra["title"].text() != title_text:
            existing.extra["title"].setText(title_text)
        existing.extra["sub"].setVisible(bool(sub_text))
        if existing.extra["sub"].text() != sub_text:
            existing.extra["sub"].setText(sub_text)
        return existing.widget

    def _reconcile_text(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        size = str(props.get("size") or "default")
        if existing is None:
            lbl = QLabel(self._canvas)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            existing = _MountedWidget(key, "TextContent", lbl, {})
            self._mounted[key] = existing
        lbl: QLabel = existing.widget  # type: ignore[assignment]
        if lbl.property("openuiSize") != size:
            lbl.setProperty("openuiSize", size)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)
        txt = str(props.get("text") or "")
        if lbl.text() != txt:
            lbl.setText(txt)
        return lbl

    def _reconcile_badge(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        variant = str(props.get("variant") or "neutral")
        if existing is None:
            lbl = QLabel(self._canvas)
            lbl.setProperty("openuiRole", "badge")
            lbl.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            existing = _MountedWidget(key, "Badge", lbl, {})
            self._mounted[key] = existing
        lbl: QLabel = existing.widget  # type: ignore[assignment]
        if lbl.property("openuiVariant") != variant:
            lbl.setProperty("openuiVariant", variant)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)
        txt = str(props.get("text") or "")
        if lbl.text() != txt:
            lbl.setText(txt)
        return lbl

    def _reconcile_metric(
        self, key: str, tname: str, props: dict[str, Any], existing: _MountedWidget | None
    ) -> QWidget:
        if existing is None:
            card = QFrame(self._canvas)
            card.setProperty("openuiRole", "metric")
            ly = QVBoxLayout(card)
            ly.setContentsMargins(14, 12, 14, 12)
            ly.setSpacing(3)
            lbl = QLabel(card)
            lbl.setProperty("openuiRole", "metricLabel")
            val = QLabel(card)
            val.setProperty("openuiRole", "metricValue")
            delta = QLabel(card)
            delta.setProperty("openuiRole", "metricDelta")
            ly.addWidget(lbl)
            ly.addWidget(val)
            ly.addWidget(delta)
            existing = _MountedWidget(key, tname, card, {"lbl": lbl, "val": val, "delta": delta})
            self._mounted[key] = existing
        existing.extra["lbl"].setText(str(props.get("label") or ""))
        v = props.get("value")
        existing.extra["val"].setText("" if v is None else str(v))
        d = str(props.get("delta") or "")
        existing.extra["delta"].setVisible(bool(d))
        existing.extra["delta"].setText(d)
        return existing.widget

    def _reconcile_callout(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        variant = str(props.get("variant") or "info")
        if existing is None:
            frame = QFrame(self._canvas)
            frame.setProperty("openuiRole", "callout")
            ly = QVBoxLayout(frame)
            ly.setContentsMargins(14, 10, 14, 10)
            ly.setSpacing(3)
            title = QLabel(frame)
            title.setProperty("openuiRole", "calloutTitle")
            title.setWordWrap(True)
            desc = QLabel(frame)
            desc.setProperty("openuiRole", "calloutDesc")
            desc.setWordWrap(True)
            ly.addWidget(title)
            ly.addWidget(desc)
            existing = _MountedWidget(key, "Callout", frame, {"title": title, "desc": desc})
            self._mounted[key] = existing
        frame = existing.widget
        if frame.property("openuiVariant") != variant:
            frame.setProperty("openuiVariant", variant)
            frame.style().unpolish(frame)
            frame.style().polish(frame)
        existing.extra["title"].setText(str(props.get("title") or ""))
        d = str(props.get("description") or "")
        existing.extra["desc"].setVisible(bool(d))
        existing.extra["desc"].setText(d)
        return frame

    def _reconcile_divider(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            line = QFrame(self._canvas)
            line.setFrameShape(QFrame.Shape.HLine)
            line.setProperty("openuiRole", "divider")
            existing = _MountedWidget(key, "Divider", line, {})
            self._mounted[key] = existing
        return existing.widget

    def _reconcile_progress(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            box = QWidget(self._canvas)
            ly = QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(4)
            lbl = QLabel(box)
            lbl.setProperty("openuiRole", "subtitle")
            bar = QProgressBar(box)
            bar.setTextVisible(True)
            ly.addWidget(lbl)
            ly.addWidget(bar)
            existing = _MountedWidget(key, "Progress", box, {"lbl": lbl, "bar": bar})
            self._mounted[key] = existing
        mx = max(1, int(props.get("max") or 100))
        val = max(0, min(mx, int(round(float(props.get("value") or 0)))))
        existing.extra["bar"].setRange(0, mx)
        existing.extra["bar"].setValue(val)
        ltext = str(props.get("label") or "")
        existing.extra["lbl"].setVisible(bool(ltext))
        existing.extra["lbl"].setText(ltext)
        return existing.widget

    def _reconcile_code(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            ed = QPlainTextEdit(self._canvas)
            ed.setReadOnly(True)
            ed.setProperty("openuiRole", "codeBlock")
            ed.setMaximumHeight(200)
            existing = _MountedWidget(key, "CodeBlock", ed, {})
            self._mounted[key] = existing
        ed: QPlainTextEdit = existing.widget  # type: ignore[assignment]
        code = str(props.get("code") or "")
        if ed.toPlainText() != code:
            ed.setPlainText(code)
        return ed

    def _reconcile_table(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            tbl = NativeOpenUITable(self._canvas)
            existing = _MountedWidget(key, "Table", tbl, {})
            self._mounted[key] = existing
        tbl: NativeOpenUITable = existing.widget  # type: ignore[assignment]
        cols = props.get("columns") or []
        if isinstance(cols, list):
            tbl.update_columns(cols)
        return tbl

    def _reconcile_bar_chart(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            chart = NativeBarChart(self._canvas)
            existing = _MountedWidget(key, "BarChart", chart, {})
            self._mounted[key] = existing
        chart: NativeBarChart = existing.widget  # type: ignore[assignment]
        chart.set_data(
            props.get("labels") or [],
            props.get("series") or [],
            variant=str(props.get("variant") or "grouped"),
            x_label=str(props.get("xLabel") or ""),
            y_label=str(props.get("yLabel") or ""),
            height=int(props.get("height") or 220),
        )
        return chart

    def _reconcile_line_chart(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            chart = NativeLineChart(self._canvas)
            existing = _MountedWidget(key, "LineChart", chart, {})
            self._mounted[key] = existing
        chart: NativeLineChart = existing.widget  # type: ignore[assignment]
        chart.set_data(
            props.get("labels") or [],
            props.get("series") or [],
            height=int(props.get("height") or 220),
        )
        return chart

    def _reconcile_pie_chart(self, key: str, props: dict[str, Any], existing: _MountedWidget | None) -> QWidget:
        if existing is None:
            chart = NativePieChart(self._canvas)
            existing = _MountedWidget(key, "PieChart", chart, {})
            self._mounted[key] = existing
        chart: NativePieChart = existing.widget  # type: ignore[assignment]
        chart.set_data(props.get("slices") or [], height=int(props.get("height") or 220))
        return chart

    def _reconcile_tabs(
        self,
        key: str,
        props: dict[str, Any],
        form_name: str | None,
        used_keys: set[str],
        existing: _MountedWidget | None,
    ) -> QWidget:
        if existing is None:
            tw = QTabWidget(self._canvas)
            tw.setDocumentMode(True)
            existing = _MountedWidget(key, "Tabs", tw, {"pages": {}})
            self._mounted[key] = existing
        tw: QTabWidget = existing.widget  # type: ignore[assignment]
        pages: dict[str, tuple[QWidget, QVBoxLayout]] = existing.extra["pages"]
        items = props.get("items") or []
        active_keys: list[str] = []

        for ti, item in enumerate(items):
            if not is_element_node(item):
                continue
            ip = item["props"]
            val = str(ip.get("value") or f"tab-{ti}")
            trigger = str(ip.get("trigger") or val)
            active_keys.append(val)
            if val not in pages:
                page = QWidget(tw)
                ly = QVBoxLayout(page)
                ly.setContentsMargins(0, 12, 0, 0)
                ly.setSpacing(10)
                ly.setAlignment(Qt.AlignmentFlag.AlignTop)
                pages[val] = (page, ly)
                tw.addTab(page, trigger)
            else:
                page, ly = pages[val]
                idx = tw.indexOf(page)
                if idx != -1 and tw.tabText(idx) != trigger:
                    tw.setTabText(idx, trigger)
            content = ip.get("content") or []
            child_ws: list[QWidget] = []
            if isinstance(content, list):
                for ci, child in enumerate(content):
                    cw = self._reconcile_node(child, f"{key}/tab:{val}", ci, form_name, used_keys)
                    if cw is not None:
                        child_ws.append(cw)
            self._sync_layout_children(ly, child_ws)

        for stale in list(pages.keys()):
            if stale not in active_keys:
                page, _ = pages.pop(stale)
                idx = tw.indexOf(page)
                if idx != -1:
                    tw.removeTab(idx)
                page.deleteLater()
        return tw

    def _reconcile_form(
        self, key: str, props: dict[str, Any], used_keys: set[str], existing: _MountedWidget | None
    ) -> QWidget:
        fname = str(props.get("name") or "") or None
        if existing is None:
            box = QFrame(self._canvas)
            box.setProperty("openuiRole", "form")
            ly = QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(12)
            existing = _MountedWidget(key, "Form", box, {"layout": ly})
            self._mounted[key] = existing
        children: list[QWidget] = []
        fields = props.get("fields") or props.get("children") or []
        if isinstance(fields, list):
            for fi, fld in enumerate(fields):
                cw = self._reconcile_node(fld, f"{key}/fields", fi, fname, used_keys)
                if cw is not None:
                    children.append(cw)
        btns = props.get("buttons")
        if is_element_node(btns):
            bw = self._reconcile_node(btns, f"{key}/buttons", 0, fname, used_keys)
            if bw is not None:
                children.append(bw)
        self._sync_layout_children(existing.extra["layout"], children)
        return existing.widget

    def _reconcile_form_control(
        self,
        key: str,
        props: dict[str, Any],
        form_name: str | None,
        used_keys: set[str],
        existing: _MountedWidget | None,
    ) -> QWidget:
        if existing is None:
            box = QWidget(self._canvas)
            ly = QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(4)
            lbl = QLabel(box)
            lbl.setProperty("openuiRole", "fieldLabel")
            slot = QWidget(box)
            slot_ly = QVBoxLayout(slot)
            slot_ly.setContentsMargins(0, 0, 0, 0)
            hint = QLabel(box)
            hint.setProperty("openuiRole", "fieldHint")
            ly.addWidget(lbl)
            ly.addWidget(slot)
            ly.addWidget(hint)
            existing = _MountedWidget(key, "FormControl", box, {"lbl": lbl, "slot_ly": slot_ly, "hint": hint})
            self._mounted[key] = existing
        existing.extra["lbl"].setText(str(props.get("label") or ""))
        htxt = str(props.get("hint") or "")
        existing.extra["hint"].setVisible(bool(htxt))
        existing.extra["hint"].setText(htxt)
        inp = props.get("input")
        cw = self._reconcile_node(inp, f"{key}/input", 0, form_name, used_keys) if is_element_node(inp) else None
        self._sync_layout_children(existing.extra["slot_ly"], [cw] if cw else [])
        return existing.widget

    def _reconcile_input(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        name = str(props.get("name") or "")
        field = resolve_state_field(
            name,
            props.get("value"),
            self.runtime.store,
            self.runtime.make_eval_context(),
            lambda fn: self.runtime.get_field_value(form_name, fn),
            lambda fn, nxt: self.runtime.set_field_value(form_name, "input", fn, nxt),
        )
        rules = parse_structured_rules(props.get("rules"))

        if existing is None:
            box = QWidget(self._canvas)
            ly = QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(2)
            edit = QLineEdit(box)
            err_lbl = QLabel(box)
            err_lbl.setProperty("openuiRole", "fieldError")
            err_lbl.setVisible(False)
            ly.addWidget(edit)
            ly.addWidget(err_lbl)
            state_box: dict[str, Any] = {
                "edit": edit,
                "err": err_lbl,
                "field": field,
                "rules": rules,
                "form_name": form_name,
                "name": name,
                "syncing": False,
            }

            def _on_text_edited(text: str, sb: dict[str, Any] = state_box) -> None:
                if sb["syncing"]:
                    return
                err = validate(text, sb["rules"])
                sb["err"].setVisible(bool(err))
                if err:
                    sb["err"].setText(err)
                f = sb["field"]
                if f.is_reactive:
                    f.set_value(text)
                else:
                    self.runtime.set_field_value(sb["form_name"], "input", sb["name"], text)

            edit.textEdited.connect(_on_text_edited)
            existing = _MountedWidget(key, "Input", box, state_box)
            self._mounted[key] = existing
        else:
            existing.extra["field"] = field
            existing.extra["rules"] = rules
            existing.extra["form_name"] = form_name
            existing.extra["name"] = name

        edit: QLineEdit = existing.extra["edit"]
        ph = str(props.get("placeholder") or "")
        if edit.placeholderText() != ph:
            edit.setPlaceholderText(ph)
        if props.get("type") == "password":
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        else:
            edit.setEchoMode(QLineEdit.EchoMode.Normal)

        # CRITICAL: Never overwrite text if already identical (preserves caret & selection!)
        target_text = "" if field.value is None else str(field.value)
        if edit.text() != target_text:
            existing.extra["syncing"] = True
            cursor_pos = edit.cursorPosition()
            edit.setText(target_text)
            edit.setCursorPosition(min(cursor_pos, len(target_text)))
            existing.extra["syncing"] = False
        return existing.widget

    def _reconcile_textarea(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        name = str(props.get("name") or "")
        field = resolve_state_field(
            name,
            props.get("value"),
            self.runtime.store,
            self.runtime.make_eval_context(),
            lambda fn: self.runtime.get_field_value(form_name, fn),
            lambda fn, nxt: self.runtime.set_field_value(form_name, "textarea", fn, nxt),
        )
        if existing is None:
            ed = QPlainTextEdit(self._canvas)
            ed.setMaximumHeight(max(64, int(props.get("rows") or 3) * 24 + 16))
            sb: dict[str, Any] = {"field": field, "form_name": form_name, "name": name, "syncing": False}

            def _on_changed(sb_ref: dict[str, Any] = sb, widget: QPlainTextEdit = ed) -> None:
                if sb_ref["syncing"]:
                    return
                txt = widget.toPlainText()
                f = sb_ref["field"]
                if f.is_reactive:
                    f.set_value(txt)
                else:
                    self.runtime.set_field_value(sb_ref["form_name"], "textarea", sb_ref["name"], txt)

            ed.textChanged.connect(_on_changed)
            existing = _MountedWidget(key, "TextArea", ed, sb)
            self._mounted[key] = existing
        else:
            existing.extra["field"] = field
            existing.extra["form_name"] = form_name
            existing.extra["name"] = name

        ed = existing.widget  # type: ignore[assignment]
        ed.setPlaceholderText(str(props.get("placeholder") or ""))
        target = "" if field.value is None else str(field.value)
        if ed.toPlainText() != target:
            existing.extra["syncing"] = True
            ed.setPlainText(target)
            existing.extra["syncing"] = False
        return ed

    def _reconcile_select(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        name = str(props.get("name") or "")
        field = resolve_state_field(
            name,
            props.get("value"),
            self.runtime.store,
            self.runtime.make_eval_context(),
            lambda fn: self.runtime.get_field_value(form_name, fn),
            lambda fn, nxt: self.runtime.set_field_value(form_name, "select", fn, nxt),
        )
        raw_items = props.get("items") or []
        options: list[tuple[str, str]] = []
        for it in raw_items:
            if is_element_node(it):
                options.append((str(it["props"].get("value") or ""), str(it["props"].get("label") or "")))
            elif isinstance(it, dict):
                options.append((str(it.get("value") or ""), str(it.get("label") or "")))

        if existing is None:
            cb = QComboBox(self._canvas)
            sb: dict[str, Any] = {
                "field": field,
                "form_name": form_name,
                "name": name,
                "options": [],
                "syncing": False,
            }

            def _on_idx(idx: int, sb_ref: dict[str, Any] = sb) -> None:
                if sb_ref["syncing"] or idx < 0 or idx >= len(sb_ref["options"]):
                    return
                val = sb_ref["options"][idx][0]
                f = sb_ref["field"]
                if f.is_reactive:
                    f.set_value(val)
                else:
                    self.runtime.set_field_value(sb_ref["form_name"], "select", sb_ref["name"], val)

            cb.currentIndexChanged.connect(_on_idx)
            existing = _MountedWidget(key, "Select", cb, sb)
            self._mounted[key] = existing
        else:
            existing.extra["field"] = field
            existing.extra["form_name"] = form_name
            existing.extra["name"] = name

        cb: QComboBox = existing.widget  # type: ignore[assignment]
        if existing.extra["options"] != options:
            existing.extra["syncing"] = True
            cb.clear()
            for _, lbl in options:
                cb.addItem(lbl)
            existing.extra["options"] = options
            existing.extra["syncing"] = False

        cur_val = "" if field.value is None else str(field.value)
        for i, (ov, _) in enumerate(options):
            if ov == cur_val and cb.currentIndex() != i:
                existing.extra["syncing"] = True
                cb.setCurrentIndex(i)
                existing.extra["syncing"] = False
                break
        return cb

    def _reconcile_slider(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        name = str(props.get("name") or "")
        mn = int(round(float(props.get("min") if props.get("min") is not None else 0)))
        mx = int(round(float(props.get("max") if props.get("max") is not None else 100)))
        step = max(1, int(round(float(props.get("step") or 1))))
        field = resolve_state_field(
            name,
            props.get("value"),
            self.runtime.store,
            self.runtime.make_eval_context(),
            lambda fn: self.runtime.get_field_value(form_name, fn),
            lambda fn, nxt: self.runtime.set_field_value(form_name, "slider", fn, nxt),
        )
        if existing is None:
            box = QWidget(self._canvas)
            ly = QHBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(10)
            lbl = QLabel(box)
            lbl.setProperty("openuiRole", "fieldLabel")
            sl = QSlider(Qt.Orientation.Horizontal, box)
            readout = QLabel(box)
            readout.setProperty("openuiRole", "sliderReadout")
            readout.setMinimumWidth(42)
            readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            ly.addWidget(lbl)
            ly.addWidget(sl, 1)
            ly.addWidget(readout)
            sb: dict[str, Any] = {
                "lbl": lbl,
                "sl": sl,
                "readout": readout,
                "field": field,
                "form_name": form_name,
                "name": name,
                "syncing": False,
            }

            def _on_val(val: int, sb_ref: dict[str, Any] = sb) -> None:
                sb_ref["readout"].setText(str(val))
                if sb_ref["syncing"]:
                    return
                f = sb_ref["field"]
                if f.is_reactive:
                    f.set_value(val)
                else:
                    self.runtime.set_field_value(sb_ref["form_name"], "slider", sb_ref["name"], val)

            sl.valueChanged.connect(_on_val)
            existing = _MountedWidget(key, "Slider", box, sb)
            self._mounted[key] = existing
        else:
            existing.extra["field"] = field
            existing.extra["form_name"] = form_name
            existing.extra["name"] = name

        ltxt = str(props.get("label") or "")
        existing.extra["lbl"].setVisible(bool(ltxt))
        existing.extra["lbl"].setText(ltxt)
        sl: QSlider = existing.extra["sl"]
        existing.extra["syncing"] = True
        sl.setRange(mn, mx)
        sl.setSingleStep(step)
        cur = int(round(float(field.value))) if isinstance(field.value, (int, float)) else mn
        if sl.value() != cur:
            sl.setValue(cur)
        existing.extra["readout"].setText(str(sl.value()))
        existing.extra["syncing"] = False
        return existing.widget

    def _reconcile_switch(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        name = str(props.get("name") or "")
        field = resolve_state_field(
            name,
            props.get("value"),
            self.runtime.store,
            self.runtime.make_eval_context(),
            lambda fn: self.runtime.get_field_value(form_name, fn),
            lambda fn, nxt: self.runtime.set_field_value(form_name, "switch", fn, nxt),
        )
        if existing is None:
            chk = QCheckBox(self._canvas)
            sb: dict[str, Any] = {"field": field, "form_name": form_name, "name": name, "syncing": False}

            def _on_toggled(checked: bool, sb_ref: dict[str, Any] = sb) -> None:
                if sb_ref["syncing"]:
                    return
                f = sb_ref["field"]
                if f.is_reactive:
                    f.set_value(checked)
                else:
                    self.runtime.set_field_value(sb_ref["form_name"], "switch", sb_ref["name"], checked)

            chk.toggled.connect(_on_toggled)
            existing = _MountedWidget(key, "Switch", chk, sb)
            self._mounted[key] = existing
        else:
            existing.extra["field"] = field
            existing.extra["form_name"] = form_name
            existing.extra["name"] = name

        chk: QCheckBox = existing.widget  # type: ignore[assignment]
        chk.setText(str(props.get("label") or name))
        checked = bool(field.value)
        if chk.isChecked() != checked:
            existing.extra["syncing"] = True
            chk.setChecked(checked)
            existing.extra["syncing"] = False
        return chk

    def _reconcile_button(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        label = str(props.get("label") or "Button")
        variant = str(props.get("variant") or "primary")
        action = props.get("action")
        if existing is None:
            btn = QPushButton(label, self._canvas)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            sb: dict[str, Any] = {"label": label, "form_name": form_name, "action": action}
            btn.clicked.connect(lambda _=False, s=sb: self._fire_action(s["label"], s["form_name"], s["action"]))
            existing = _MountedWidget(key, "Button", btn, sb)
            self._mounted[key] = existing
        else:
            existing.extra["label"] = label
            existing.extra["form_name"] = form_name
            existing.extra["action"] = action
        btn: QPushButton = existing.widget  # type: ignore[assignment]
        if btn.text() != label:
            btn.setText(label)
        if btn.property("openuiVariant") != variant:
            btn.setProperty("openuiVariant", variant)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        return btn

    def _reconcile_buttons(
        self,
        key: str,
        props: dict[str, Any],
        form_name: str | None,
        used_keys: set[str],
        existing: _MountedWidget | None,
    ) -> QWidget:
        direction = props.get("direction") or "row"
        if existing is None:
            box = QWidget(self._canvas)
            ly: QBoxLayout = QHBoxLayout(box) if direction == "row" else QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(8)
            existing = _MountedWidget(key, "Buttons", box, {"layout": ly})
            self._mounted[key] = existing
        btns = props.get("buttons") or []
        ws: list[QWidget] = []
        if isinstance(btns, list):
            for bi, b in enumerate(btns):
                bw = self._reconcile_node(b, key, bi, form_name, used_keys)
                if bw is not None:
                    ws.append(bw)
        self._sync_layout_children(existing.extra["layout"], ws)
        return existing.widget

    def _reconcile_list(
        self,
        key: str,
        props: dict[str, Any],
        form_name: str | None,
        used_keys: set[str],
        existing: _MountedWidget | None,
    ) -> QWidget:
        if existing is None:
            box = QWidget(self._canvas)
            ly = QVBoxLayout(box)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(6)
            existing = _MountedWidget(key, "List", box, {"layout": ly})
            self._mounted[key] = existing
        items = props.get("items") or []
        ws: list[QWidget] = []
        if isinstance(items, list):
            for li, it in enumerate(items):
                lw = self._reconcile_node(it, key, li, form_name, used_keys)
                if lw is not None:
                    ws.append(lw)
        self._sync_layout_children(existing.extra["layout"], ws)
        return existing.widget

    def _reconcile_list_item(
        self, key: str, props: dict[str, Any], form_name: str | None, existing: _MountedWidget | None
    ) -> QWidget:
        if existing is None:
            row = QFrame(self._canvas)
            row.setProperty("openuiRole", "listItem")
            ly = QHBoxLayout(row)
            ly.setContentsMargins(12, 8, 12, 8)
            ly.setSpacing(10)
            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            t = QLabel(row)
            t.setProperty("openuiRole", "listTitle")
            s = QLabel(row)
            s.setProperty("openuiRole", "subtitle")
            text_col.addWidget(t)
            text_col.addWidget(s)
            b = QLabel(row)
            b.setProperty("openuiRole", "badge")
            ly.addLayout(text_col, 1)
            ly.addWidget(b)
            existing = _MountedWidget(key, "ListItem", row, {"t": t, "s": s, "b": b})
            self._mounted[key] = existing
        existing.extra["t"].setText(str(props.get("title") or ""))
        sub = str(props.get("subtitle") or "")
        existing.extra["s"].setVisible(bool(sub))
        existing.extra["s"].setText(sub)
        bdg = str(props.get("badge") or "")
        existing.extra["b"].setVisible(bool(bdg))
        existing.extra["b"].setText(bdg)
        return existing.widget

    def _reconcile_fallback(
        self, key: str, tname: str, props: dict[str, Any], existing: _MountedWidget | None
    ) -> QWidget:
        if existing is None:
            lbl = QLabel(self._canvas)
            lbl.setWordWrap(True)
            existing = _MountedWidget(key, tname, lbl, {})
            self._mounted[key] = existing
        existing.widget.setText(f"[{tname}] {props}")  # type: ignore[attr-defined]
        return existing.widget
