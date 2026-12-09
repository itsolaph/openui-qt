# openui-qt

**Native Qt6 (PySide6) streaming renderer & zero-dependency pure-Python OpenUI Lang 1.0 runtime.**

Built for **Burn The Chat** (Renderer Track): streams OpenUI Lang 1.0 directly into retained native `QWidget` trees, `QAbstractTableModel`/`QSortFilterProxyModel` tables, and HiDPI `QPainter` charts — **zero WebEngine, zero JavaScript bridge, zero focus loss across live edit-merges**.

## Highlights

- **100% OpenUI Lang 1.0 Conformance:**
  - **59 / 59** official Level-1 Program & Validation conformance fixtures passing
  - **12 / 12** official Level-2 `interactions.json` fixtures passing (verified both headlessly and on live `QLineEdit`/`QPushButton` widgets)
  - **Every-Prefix Byte Chaos Test:** every 1..N character prefix of every fixture stream-parses and evaluates without crashing
- **Identity-Preserving Retained Reconciler:**
  - Keyed `statementId -> QWidget` registry updates widgets in place
  - Forward references resolve smoothly as tokens stream in
  - **Live Edit-Merge Preserves Focus & Caret:** inserting a `BarChart` or `Card` *above* a focused `QLineEdit` mid-typing never destroys the input widget, never drops keyboard focus, and never jumps the cursor
- **Native Qt Model/View & Graphics:**
  - `Table` / `Col` backed by `QAbstractTableModel` + `QSortFilterProxyModel` (`beginInsertRows` streaming appends, native column sorting, preserved scroll offset)
  - `BarChart`, `LineChart`, and `PieChart` drawn natively with anti-aliased `QPainter` and hover tooltips
  - Full reactive `$state`, `@Set`, `@Reset`, `@ToAssistant`, `@OpenUrl`, `@Run`, `@Filter`, `@Sort`, `@Sum`, `@Avg`, `@Min`, `@Max`, `@Count`, `@Round`, `@Each`, and structured form validation
- **Zero-Dependency Core:** `openui_qt.lang` uses only the Python standard library; `openui_qt.qt` depends solely on `PySide6-Essentials`.

## Quickstart

```bash
git clone https://github.com/itsolaph/openui-qt.git
cd openui-qt
uv venv && uv pip install -e ".[dev]"

# Launch the interactive Split-Screen Qt6 Studio
openui-qt --demo

# Run the minimal 25-line embedded example
python examples/minimal.py

# Render any .oui file directly
openui-qt render path/to/screen.oui

# Print the OpenUI Lang 1.0 system prompt for your LLM
openui-qt prompt
```

### Live LLM Streaming (Optional)

Set any OpenAI-compatible key (OpenUI Gateway, Nebius Token Factory, OpenAI, etc.) and type into the studio prompt bar:

```bash
export OPENUI_API_KEY="your-key"
export OPENUI_BASE_URL="https://api.studio.nebius.com/v1"
export OPENUI_MODEL="meta-llama/Meta-Llama-3.1-70B-Instruct"
openui-qt --demo
```

## Embedding in Your PySide6 App

```python
from PySide6.QtWidgets import QApplication
from openui_qt.qt import OPENUI_DARK_QSS, OpenUIQtRenderer

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(OPENUI_DARK_QSS)

renderer = OpenUIQtRenderer()
renderer.actionTriggered.connect(lambda ev: print("Action:", ev))

# Stream chunks token-by-token as they arrive from any LLM
for chunk in llm_stream:
    renderer.push_chunk(chunk)
renderer.push_chunk("", complete=True)

renderer.show()
app.exec()
```

## Running the Conformance & Qt Widget Suite

```bash
pytest -v
```

Includes:
- `tests/test_conformance.py`: all 59 Level-1 fixtures, all 12 Level-2 interaction fixtures, and the every-prefix byte chaos suite
- `tests/test_qt_renderer.py`: identity-preserving edit-merge focus/caret test, incremental `QAbstractTableModel` streaming test, native `QPainter` chart rendering, live `QLineEdit`/`QPushButton` interaction tests, and full studio render verification

## Attribution & License

Licensed under the [MIT License](LICENSE).

Official OpenUI Lang 1.0 conformance fixtures in `tests/fixtures_1_0/` are derived from [thesysdev/openui](https://github.com/thesysdev/openui) (Apache-2.0 / MIT).
