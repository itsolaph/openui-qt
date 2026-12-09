"""Minimal 25-line example: embed OpenUIQtRenderer in any PySide6 desktop app."""

from PySide6.QtWidgets import QApplication
from openui_qt.qt import OPENUI_DARK_QSS, OpenUIQtRenderer

PROGRAM = """
$threshold = 70
metrics = [
  {svc: "auth-api", p99: 42},
  {svc: "billing-worker", p99: 88},
  {svc: "search-index", p99: 114}
]
slow = @Filter(metrics, "p99", ">=", $threshold)

root = Stack([hdr, sl, tbl, btn], "column", "m")
hdr = CardHeader("Live Service P99 Monitor", "Drag the slider — zero LLM calls required")
sl = Slider("threshold", 20, 120, 5, $threshold, "Alert Threshold (ms)")
tbl = Table([Col("Service", slow.svc), Col("P99 (ms)", slow.p99, "number")])
btn = Button("Reset Threshold", @Reset($threshold), "secondary")
"""

if __name__ == "__main__":
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(OPENUI_DARK_QSS)

    renderer = OpenUIQtRenderer()
    renderer.setWindowTitle("openui-qt · Minimal Example")
    renderer.resize(680, 520)
    renderer.actionTriggered.connect(lambda ev: print("Action:", ev))
    renderer.set_text(PROGRAM, complete=True)
    renderer.show()
    app.exec()
