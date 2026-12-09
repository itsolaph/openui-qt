"""PySide6 offscreen widget tests: identity-preserving edit-merge, focus, streaming table, charts, & interactions."""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from openui_qt.demo.scenarios import SCENARIOS
from openui_qt.demo.studio import OpenUIQtStudio
from openui_qt.lang import merge_statements
from openui_qt.qt import NativeBarChart, NativeLineChart, NativePieChart, OPENUI_DARK_QSS, OpenUIQtRenderer

FIXTURES_DIR = Path(__file__).parent / "fixtures_1_0"
SPEC = json.loads((FIXTURES_DIR / "library.json").read_text(encoding="utf-8"))
SCHEMA = SPEC["schema"]
ROOT_NAME = SPEC["root"]
BINDABLE_PROPS: dict[str, set[str]] = {
    name: set(re.findall(r"(\w+)\??: \$binding<", comp["signature"]))
    for name, comp in SPEC["components"].items()
}


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(OPENUI_DARK_QSS)
    return app


def test_identity_preserving_edit_merge_keeps_focus_and_caret(qapp) -> None:
    """Typing in a QLineEdit while edit-merge inserts a BarChart Card above it preserves widget identity & caret."""
    sc = SCENARIOS[0]
    renderer = OpenUIQtRenderer()
    renderer.resize(960, 760)
    renderer.show()

    # 1. Stream initial program chunk-by-chunk
    text = sc.initial_program
    for i in range(0, len(text), 40):
        renderer.push_chunk(text[i : i + 40], complete=(i + 40 >= len(text)))
    qapp.processEvents()

    inp_container = renderer.widget_for("searchInput")
    assert inp_container is not None
    edit = inp_container.findChild(QLineEdit)
    assert edit is not None
    original_edit_id = id(edit)

    # 2. Focus QLineEdit and simulate user typing "Bolt"
    edit.setFocus()
    edit.setText("Bolt")
    edit.setCursorPosition(4)
    edit.textEdited.emit("Bolt")
    qapp.processEvents()

    assert renderer.runtime.store.get("$query") == "Bolt"
    tbl = renderer.widget_for("tbl")
    assert tbl is not None
    # 3 parts contain "Bolt" (Titanium Bolt M6, Brass Bolt M8, Stainless Bolt M4)
    assert tbl.model.rowCount() == 3

    # 3. Apply live edit-merge injecting summaryCard (Metrics + BarChart) ABOVE controls!
    merged = merge_statements(text, sc.edit_patch)
    renderer.set_text(merged, complete=True)
    qapp.processEvents()

    # Assert new summaryCard & BarChart mounted cleanly
    assert renderer.widget_for("summaryCard") is not None
    assert renderer.widget_for("latChart") is not None

    # CRITICAL ASSERTION: Exact same QLineEdit object survived with text & caret intact!
    inp_after = renderer.widget_for("searchInput")
    assert inp_after is inp_container
    edit_after = inp_after.findChild(QLineEdit)
    assert id(edit_after) == original_edit_id
    assert edit_after.text() == "Bolt"
    assert edit_after.cursorPosition() == 4

    # Continue typing " M6" without re-focusing -> reactive table narrows to 1 row!
    edit_after.setText("Bolt M6")
    edit_after.textEdited.emit("Bolt M6")
    qapp.processEvents()
    assert tbl.model.rowCount() == 1
    renderer.close()


def test_streaming_table_incremental_rows(qapp) -> None:
    """Streaming additional rows appends via QAbstractTableModel without resetting the widget."""
    renderer = OpenUIQtRenderer()
    p1 = '''root = Stack([t])
t = Table([Col("Name", ["A", "B"]), Col("Score", [10, 20], "number")])'''
    renderer.set_text(p1, complete=False)
    tbl = renderer.widget_for("t")
    assert tbl is not None
    model_id = id(tbl.model)
    assert tbl.model.rowCount() == 2

    p2 = '''root = Stack([t])
t = Table([Col("Name", ["A", "B", "C", "D"]), Col("Score", [10, 20, 30, 40], "number")])'''
    renderer.set_text(p2, complete=True)
    assert id(renderer.widget_for("t").model) == model_id
    assert tbl.model.rowCount() == 4


def test_native_qpainter_charts_render_non_blank(qapp) -> None:
    """All three native QPainter chart widgets paint cleanly offscreen without errors."""
    for chart in (NativeBarChart(), NativeLineChart(), NativePieChart()):
        chart.resize(480, 220)
        if isinstance(chart, NativePieChart):
            chart.set_data([{"category": "A", "value": 60}, {"category": "B", "value": 40}])
        else:
            chart.set_data(["Q1", "Q2", "Q3"], [{"category": "Load", "values": [24, 68, 45]}])
        pm = chart.grab()
        assert not pm.isNull()
        assert pm.width() == 480 and pm.height() == 220


def test_qt_widget_level2_interactions(qapp) -> None:
    """Verify real QLineEdit typing & QPushButton clicking pass official state & action interaction cases."""
    cases = ["state/002-binding-two-way", "state/003-form-scope", "state/004-form-page-level", "actions/001-several-actions"]
    for cid in cases:
        cdir = FIXTURES_DIR / cid
        prog = (cdir / "input.oui").read_text(encoding="utf-8")
        inter = json.loads((cdir / "interactions.json").read_text(encoding="utf-8"))
        events: list[dict[str, Any]] = []
        renderer = OpenUIQtRenderer(schema=SCHEMA, root_name=ROOT_NAME, bindable_props=BINDABLE_PROPS)
        renderer.actionTriggered.connect(lambda ev, _e=events: _e.append(ev))
        renderer.set_text(prog, complete=True)
        qapp.processEvents()

        for step in inter["interactions"]:
            if "type" in step:
                sid, text = step["type"]
                w = renderer.widget_for(sid)
                assert w is not None, f"{cid}: missing widget for {sid}"
                edit = w if isinstance(w, QLineEdit) else w.findChild(QLineEdit)
                assert edit is not None
                edit.setText(text)
                edit.textEdited.emit(text)
            elif "click" in step:
                sid = step["click"]
                btn = renderer.widget_for(sid)
                assert isinstance(btn, QPushButton), f"{cid}: missing QPushButton for {sid}"
                btn.click()
            qapp.processEvents()

        want_events = inter["expected"].get("events") or []
        assert len(events) == len(want_events), f"{cid}: {events} vs {want_events}"
        for k, w_ev in enumerate(want_events):
            for ek, ev in w_ev.items():
                assert events[k].get(ek) == ev, f"{cid} event[{k}].{ek}: {events[k].get(ek)} != {ev}"
        for sk, sv in (inter["expected"].get("state") or {}).items():
            assert renderer.runtime.store.get(sk) == sv, f"{cid} state[{sk}]"


def test_reset_then_stream_preserves_store_listeners_and_defaults(qapp) -> None:
    """Calling renderer.reset() and streaming again must re-init $state defaults and reactive listeners."""
    sc = SCENARIOS[0]
    renderer = OpenUIQtRenderer()
    renderer.set_text(sc.initial_program, complete=True)
    assert renderer.widget_for("tbl").model.rowCount() == 6

    renderer.reset()
    for i in range(0, len(sc.initial_program), 35):
        renderer.push_chunk(sc.initial_program[i : i + 35], complete=(i + 35 >= len(sc.initial_program)))
    qapp.processEvents()

    assert renderer.runtime.store.get("$maxMs") == 250
    assert renderer.widget_for("tbl").model.rowCount() == 6
    edit = renderer.widget_for("searchInput").findChild(QLineEdit)
    edit.setText("Bolt")
    edit.textEdited.emit("Bolt")
    qapp.processEvents()
    assert renderer.widget_for("tbl").model.rowCount() == 3


def test_studio_renders_and_captures_screenshot(qapp, tmp_path: Path) -> None:
    """Render the full Split-Screen Studio with edit-merge applied and verify screenshot capture."""
    win = OpenUIQtStudio()
    win.render_instant()
    win.apply_edit_merge()
    win.show()
    qapp.processEvents()
    pm = win.grab()
    out = tmp_path / "studio_preview.png"
    assert pm.save(str(out))
    assert out.stat().st_size > 15_000
    win.close()
