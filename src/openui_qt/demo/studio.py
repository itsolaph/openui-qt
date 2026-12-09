"""Split-screen native Qt6 Studio for openui-qt (live streaming + edit-merge + conformance proof)."""

from __future__ import annotations

import json
import os
import threading
import urllib.request
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..lang import merge_statements
from ..qt import OPENUI_DARK_QSS, OpenUIQtRenderer, generate_system_prompt
from .scenarios import SCENARIOS, DemoScenario


class OpenUISyntaxHighlighter(QSyntaxHighlighter):
    """Lightweight OpenUI Lang 1.0 syntax highlighter for the live stream pane."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        import re

        self._rules: list[tuple[Any, QTextCharFormat]] = []

        def fmt(color: str, bold: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            return f

        self._rules.append((re.compile(r"\$[A-Za-z_]\w*"), fmt("#FF784F", bold=True)))
        self._rules.append((re.compile(r"@[A-Za-z_]\w*"), fmt("#60A5FA", bold=True)))
        self._rules.append((re.compile(r"\b[A-Z][A-Za-z0-9_]*(?=\()"), fmt("#FBBF24", bold=True)))
        self._rules.append((re.compile(r'"(?:\\.|[^"\\])*"'), fmt("#34D399")))
        self._rules.append((re.compile(r"\b(?:true|false|null)\b"), fmt("#C084FC")))
        self._rules.append((re.compile(r"\b-?\d+(?:\.\d+)?\b"), fmt("#F472B6")))
        self._rules.append((re.compile(r"(?://|#).*$"), fmt("#64748B")))

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)


class OpenUIQtStudio(QMainWindow):
    """Interactive split-screen OpenUI Lang 1.0 Qt6 Studio."""

    _llmChunkArrived = Signal(str)
    _llmStreamDone = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("openui-qt · Native Qt6 OpenUI Lang 1.0 Studio")
        self.resize(1380, 860)

        self._scenario: DemoScenario = SCENARIOS[0]
        self._stream_source = ""
        self._stream_pos = 0
        self._patch_applied = False
        self._timer = QTimer(self)
        self._timer.setInterval(18)
        self._timer.timeout.connect(self._tick_stream)

        self._llmChunkArrived.connect(self._on_llm_chunk)
        self._llmStreamDone.connect(self._on_llm_done)

        self._build_ui()
        self._load_scenario(0, auto_stream=True)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_ly = QVBoxLayout(central)
        root_ly.setContentsMargins(14, 12, 14, 12)
        root_ly.setSpacing(10)

        # Top toolbar
        bar = QFrame(self)
        bar.setProperty("openuiRole", "card")
        bar_ly = QHBoxLayout(bar)
        bar_ly.setContentsMargins(14, 10, 14, 10)
        bar_ly.setSpacing(10)

        brand = QLabel("openui-qt")
        brand.setStyleSheet("font-size: 16px; font-weight: 800; color: #FF5A2C; background: transparent;")
        badge = QLabel("OpenUI Lang 1.0 · Pure Python + PySide6 · 59/59 Conformance")
        badge.setProperty("openuiRole", "badge")
        badge.setProperty("openuiVariant", "success")

        self._scenario_box = QComboBox(bar)
        for sc in SCENARIOS:
            self._scenario_box.addItem(sc.title)
        self._scenario_box.currentIndexChanged.connect(lambda idx: self._load_scenario(idx, auto_stream=True))

        self._btn_replay = QPushButton("Stream Replay", bar)
        self._btn_replay.setProperty("openuiVariant", "secondary")
        self._btn_replay.clicked.connect(self.start_stream)

        self._btn_instant = QPushButton("Instant Render", bar)
        self._btn_instant.setProperty("openuiVariant", "secondary")
        self._btn_instant.clicked.connect(self.render_instant)

        self._btn_patch = QPushButton("Apply Live Edit-Merge", bar)
        self._btn_patch.clicked.connect(self.apply_edit_merge)

        bar_ly.addWidget(brand)
        bar_ly.addWidget(badge)
        bar_ly.addStretch(1)
        bar_ly.addWidget(self._scenario_box)
        bar_ly.addWidget(self._btn_replay)
        bar_ly.addWidget(self._btn_instant)
        bar_ly.addWidget(self._btn_patch)
        root_ly.addWidget(bar)

        # Optional live LLM bar (works with OpenUI Gateway / Nebius / OpenAI-compatible endpoints)
        llm_bar = QHBoxLayout()
        llm_bar.setSpacing(8)
        self._prompt_input = QLineEdit(self)
        self._prompt_input.setPlaceholderText(
            "Optional live LLM prompt (uses OPENUI_API_KEY / OPENAI_API_KEY, or press Enter for built-in stream)..."
        )
        self._prompt_input.returnPressed.connect(self._run_live_llm)
        self._btn_llm = QPushButton("Stream from LLM", self)
        self._btn_llm.setProperty("openuiVariant", "secondary")
        self._btn_llm.clicked.connect(self._run_live_llm)
        llm_bar.addWidget(self._prompt_input, 1)
        llm_bar.addWidget(self._btn_llm)
        root_ly.addLayout(llm_bar)

        # Main split pane: Left = OpenUI Lang stream + inspector | Right = Native Qt6 Renderer
        splitter = QSplitter(Qt.Orientation.Horizontal, self)

        left = QWidget(splitter)
        left_ly = QVBoxLayout(left)
        left_ly.setContentsMargins(0, 0, 8, 0)
        left_ly.setSpacing(8)

        left_hdr = QHBoxLayout()
        lbl_src = QLabel("OPENUI LANG 1.0 STREAM")
        lbl_src.setProperty("openuiRole", "metricLabel")
        self._stream_status = QLabel("Ready")
        self._stream_status.setProperty("openuiRole", "badge")
        self._stream_status.setProperty("openuiVariant", "info")
        left_hdr.addWidget(lbl_src)
        left_hdr.addStretch(1)
        left_hdr.addWidget(self._stream_status)
        left_ly.addLayout(left_hdr)

        self._editor = QPlainTextEdit(left)
        self._editor.setProperty("openuiRole", "codeBlock")
        self._editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._editor.setMaximumHeight(16777215)
        self._editor.textChanged.connect(self._on_editor_changed)
        self._highlighter = OpenUISyntaxHighlighter(self._editor.document())
        left_ly.addWidget(self._editor, 3)

        lbl_state = QLabel("LIVE REACTIVE $STATE & ACTION LOG")
        lbl_state.setProperty("openuiRole", "metricLabel")
        left_ly.addWidget(lbl_state)

        self._inspector = QPlainTextEdit(left)
        self._inspector.setReadOnly(True)
        self._inspector.setProperty("openuiRole", "codeBlock")
        self._inspector.setMaximumHeight(165)
        left_ly.addWidget(self._inspector, 1)

        right = QWidget(splitter)
        right_ly = QVBoxLayout(right)
        right_ly.setContentsMargins(8, 0, 0, 0)
        right_ly.setSpacing(8)

        right_hdr = QHBoxLayout()
        lbl_out = QLabel("NATIVE QT6 RENDERED SURFACE (RETAINED QWIDGET TREE)")
        lbl_out.setProperty("openuiRole", "metricLabel")
        self._widget_count = QLabel("0 QWidgets")
        self._widget_count.setProperty("openuiRole", "badge")
        right_hdr.addWidget(lbl_out)
        right_hdr.addStretch(1)
        right_hdr.addWidget(self._widget_count)
        right_ly.addLayout(right_hdr)

        self.renderer = OpenUIQtRenderer(right)
        self.renderer.actionTriggered.connect(self._on_action)
        self.renderer.stateChanged.connect(lambda _: self._refresh_inspector())
        self.renderer.treeUpdated.connect(lambda _: self._refresh_inspector())
        right_ly.addWidget(self.renderer, 1)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([520, 820])
        root_ly.addWidget(splitter, 1)

        self._events: list[dict[str, Any]] = []
        self._programmatic_edit = False

    def _load_scenario(self, idx: int, *, auto_stream: bool = True) -> None:
        self._timer.stop()
        self._scenario = SCENARIOS[idx]
        self._patch_applied = False
        self._events.clear()
        self.renderer.reset()
        self._btn_patch.setEnabled(True)
        self._btn_patch.setText("Apply Live Edit-Merge")
        if auto_stream:
            self.start_stream()
        else:
            self.render_instant()

    def start_stream(self) -> None:
        self._timer.stop()
        self._patch_applied = False
        self._btn_patch.setEnabled(True)
        self._stream_source = self._scenario.initial_program
        self._stream_pos = 0
        self.renderer.reset()
        self._set_editor_text("")
        self._stream_status.setText("Streaming...")
        self._timer.start()

    def render_instant(self) -> None:
        self._timer.stop()
        self._stream_source = self._scenario.initial_program
        self._stream_pos = len(self._stream_source)
        self._set_editor_text(self._stream_source)
        self.renderer.set_text(self._stream_source, complete=True)
        self._stream_status.setText(f"Complete ({len(self._stream_source)} chars)")
        self._refresh_inspector()

    def apply_edit_merge(self) -> None:
        self._timer.stop()
        current = self._editor.toPlainText() or self._scenario.initial_program
        merged = merge_statements(current, self._scenario.edit_patch)
        self._patch_applied = True
        self._set_editor_text(merged)
        self.renderer.set_text(merged, complete=True)
        self._stream_status.setText("Edit-Merge Applied · Focus Preserved")
        self._events.append({"type": "edit_merge", "detail": self._scenario.patch_description})
        self._refresh_inspector()

    def _tick_stream(self) -> None:
        chunk_size = 18
        nxt = min(len(self._stream_source), self._stream_pos + chunk_size)
        chunk = self._stream_source[self._stream_pos : nxt]
        self._stream_pos = nxt
        done = self._stream_pos >= len(self._stream_source)
        self._set_editor_text(self._stream_source[: self._stream_pos])
        self.renderer.push_chunk(chunk, complete=done)
        self._stream_status.setText(
            f"Complete ({len(self._stream_source)} chars)" if done else f"Streaming {self._stream_pos}/{len(self._stream_source)}"
        )
        if done:
            self._timer.stop()

    def _set_editor_text(self, text: str) -> None:
        self._programmatic_edit = True
        self._editor.setPlainText(text)
        self._programmatic_edit = False

    def _on_editor_changed(self) -> None:
        if self._programmatic_edit:
            return
        self.renderer.set_text(self._editor.toPlainText(), complete=True)

    def _on_action(self, ev: dict[str, Any]) -> None:
        self._events.append(ev)
        self._refresh_inspector()

    def _refresh_inspector(self) -> None:
        snap = self.renderer.runtime.store.get_snapshot()
        pr = self.renderer.runtime.parse_result
        errs = len(pr.meta.errors) if pr else 0
        self._widget_count.setText(f"{self.renderer.mounted_count()} retained QWidgets · {errs} errors")
        payload = {
            "state": snap,
            "recent_actions": self._events[-3:],
        }
        self._inspector.setPlainText(json.dumps(payload, indent=2, default=str))

    def _run_live_llm(self) -> None:
        prompt = self._prompt_input.text().strip()
        if not prompt:
            self.start_stream()
            return
        api_key = os.environ.get("OPENUI_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("NEBIUS_API_KEY")
        if not api_key:
            self._events.append({
                "type": "info",
                "message": "Set OPENUI_API_KEY, NEBIUS_API_KEY, or OPENAI_API_KEY to stream live from an LLM.",
            })
            self._refresh_inspector()
            return
        base_url = os.environ.get("OPENUI_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        model = os.environ.get("OPENUI_MODEL") or "gpt-4o-mini"

        self._timer.stop()
        self.renderer.reset()
        self._set_editor_text("")
        self._stream_status.setText(f"Streaming {model}...")

        def _worker() -> None:
            try:
                body = json.dumps({
                    "model": model,
                    "stream": True,
                    "messages": [
                        {"role": "system", "content": generate_system_prompt()},
                        {"role": "user", "content": prompt},
                    ],
                }).encode("utf-8")
                req = urllib.request.Request(
                    f"{base_url.rstrip('/')}/chat/completions",
                    data=body,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=60) as resp:
                    for raw_line in resp:
                        line = raw_line.decode("utf-8", errors="ignore").strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            obj = json.loads(data_str)
                            delta = obj["choices"][0]["delta"].get("content")
                            if delta:
                                self._llmChunkArrived.emit(delta)
                        except Exception:
                            pass
                self._llmStreamDone.emit("ok")
            except Exception as exc:
                self._llmStreamDone.emit(f"error: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_llm_chunk(self, chunk: str) -> None:
        self._set_editor_text(self._editor.toPlainText() + chunk)
        self.renderer.push_chunk(chunk, complete=False)

    def _on_llm_done(self, status: str) -> None:
        self.renderer.set_text(self._editor.toPlainText(), complete=True)
        self._stream_status.setText("LLM Stream Complete" if status == "ok" else status)


def run_demo() -> int:
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(OPENUI_DARK_QSS)
    win = OpenUIQtStudio()
    win.show()
    return app.exec()
