"""Editorial dark-graphite QSS stylesheet for openui-qt native widgets."""

OPENUI_DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0E1117;
    color: #E6EDF3;
    font-family: "Segoe UI", "Inter", -apple-system, sans-serif;
    font-size: 13px;
}

QWidget#openuiCanvas {
    background-color: #0E1117;
}

QScrollArea {
    background-color: #0E1117;
    border: none;
}

QFrame[openuiRole="card"] {
    background-color: #161B24;
    border: 1px solid #262E3D;
    border-radius: 12px;
}

QFrame[openuiRole="card"][openuiVariant="sunk"] {
    background-color: #11151C;
    border: 1px solid #1E2532;
}

QFrame[openuiRole="card"][openuiVariant="accent"] {
    background-color: #1B1718;
    border: 1px solid #FF5A2C;
}

QFrame[openuiRole="metric"] {
    background-color: #161B24;
    border: 1px solid #262E3D;
    border-radius: 10px;
}

QLabel[openuiRole="title"] {
    font-size: 16px;
    font-weight: 700;
    color: #F4F7FB;
    background: transparent;
}

QLabel[openuiRole="subtitle"] {
    font-size: 12px;
    color: #8B96A8;
    background: transparent;
}

QLabel[openuiSize="large-heavy"] {
    font-size: 18px;
    font-weight: 700;
    color: #F4F7FB;
}

QLabel[openuiSize="large"] {
    font-size: 15px;
    font-weight: 600;
    color: #E6EDF3;
}

QLabel[openuiSize="heavy"] {
    font-size: 13px;
    font-weight: 700;
    color: #F4F7FB;
}

QLabel[openuiSize="small"] {
    font-size: 11px;
    color: #8B96A8;
}

QLabel[openuiRole="metricLabel"] {
    font-size: 11px;
    font-weight: 600;
    color: #8B96A8;
    text-transform: uppercase;
    background: transparent;
}

QLabel[openuiRole="metricValue"] {
    font-size: 22px;
    font-weight: 700;
    color: #F8FAFC;
    background: transparent;
}

QLabel[openuiRole="metricDelta"] {
    font-size: 11px;
    font-weight: 600;
    color: #10B981;
    background: transparent;
}

QLabel[openuiRole="badge"] {
    background-color: #232A38;
    color: #CBD5E1;
    border: 1px solid #323C4F;
    border-radius: 10px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}

QLabel[openuiRole="badge"][openuiVariant="info"] {
    background-color: #17253B;
    color: #60A5FA;
    border-color: #1E3A5F;
}

QLabel[openuiRole="badge"][openuiVariant="success"] {
    background-color: #102A22;
    color: #34D399;
    border-color: #174E3E;
}

QLabel[openuiRole="badge"][openuiVariant="warning"] {
    background-color: #2E2312;
    color: #FBBF24;
    border-color: #543D17;
}

QLabel[openuiRole="badge"][openuiVariant="danger"] {
    background-color: #33171B;
    color: #FB7185;
    border-color: #61232C;
}

QFrame[openuiRole="callout"] {
    background-color: #142033;
    border: 1px solid #243C61;
    border-left: 4px solid #3B82F6;
    border-radius: 8px;
}

QFrame[openuiRole="callout"][openuiVariant="warning"] {
    background-color: #261E12;
    border-color: #4D3B1D;
    border-left-color: #F59E0B;
}

QFrame[openuiRole="callout"][openuiVariant="success"] {
    background-color: #11241E;
    border-color: #1F473A;
    border-left-color: #10B981;
}

QFrame[openuiRole="callout"][openuiVariant="danger"] {
    background-color: #2B1518;
    border-color: #52232A;
    border-left-color: #F43F5E;
}

QLabel[openuiRole="calloutTitle"] {
    font-weight: 700;
    color: #F4F7FB;
    background: transparent;
}

QLabel[openuiRole="calloutDesc"] {
    color: #B4BECE;
    background: transparent;
}

QLabel[openuiRole="fieldLabel"] {
    font-size: 12px;
    font-weight: 600;
    color: #CBD5E1;
    background: transparent;
}

QLabel[openuiRole="fieldHint"] {
    font-size: 11px;
    color: #7E8799;
    background: transparent;
}

QLabel[openuiRole="fieldError"] {
    font-size: 11px;
    color: #FB7185;
    background: transparent;
}

QLabel[openuiRole="sliderReadout"] {
    font-family: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
    font-size: 12px;
    font-weight: 700;
    color: #FF784F;
    background: transparent;
}

QLineEdit, QPlainTextEdit, QComboBox {
    background-color: #0D1016;
    color: #F4F7FB;
    border: 1px solid #2B3445;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #FF5A2C;
}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
    border: 1.5px solid #FF5A2C;
    background-color: #11151E;
}

QPushButton {
    background-color: #FF5A2C;
    color: #FFFFFF;
    border: none;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #FF6F47;
}

QPushButton:pressed {
    background-color: #E0481D;
}

QPushButton[openuiVariant="secondary"] {
    background-color: #1F2633;
    color: #E2E8F0;
    border: 1px solid #303A4D;
}

QPushButton[openuiVariant="secondary"]:hover {
    background-color: #293242;
}

QPushButton[openuiVariant="tertiary"] {
    background-color: transparent;
    color: #A7B0C0;
    border: 1px solid transparent;
}

QPushButton[openuiVariant="tertiary"]:hover {
    background-color: #1B2230;
    color: #F4F7FB;
}

QPushButton[openuiVariant="danger"] {
    background-color: #DC2626;
    color: #FFFFFF;
}

QTableView {
    background-color: #12161E;
    alternate-background-color: #161C26;
    color: #E6EDF3;
    border: 1px solid #262E3D;
    border-radius: 8px;
    gridline-color: #202735;
    selection-background-color: #26344B;
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: #1A202C;
    color: #9AA5B8;
    border: none;
    border-bottom: 1px solid #2A3344;
    padding: 7px 10px;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
}

QSlider::groove:horizontal {
    height: 6px;
    background: #232B39;
    border-radius: 3px;
}

QSlider::sub-page:horizontal {
    background: #FF5A2C;
    border-radius: 3px;
}

QSlider::handle:horizontal {
    background: #F8FAFC;
    border: 2px solid #FF5A2C;
    width: 15px;
    height: 15px;
    margin: -5px 0;
    border-radius: 8px;
}

QProgressBar {
    background-color: #1B2230;
    border: 1px solid #2A3344;
    border-radius: 6px;
    text-align: center;
    height: 18px;
    color: #F4F7FB;
    font-size: 11px;
}

QProgressBar::chunk {
    background-color: #FF5A2C;
    border-radius: 5px;
}

QTabWidget::pane {
    border: 1px solid #262E3D;
    border-radius: 8px;
    background: #12161E;
    padding: 8px;
}

QTabBar::tab {
    background: #161B24;
    color: #8B96A8;
    border: 1px solid #262E3D;
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    padding: 6px 14px;
    margin-right: 4px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background: #222938;
    color: #FF784F;
    border-color: #FF5A2C;
}

QFrame[openuiRole="listItem"] {
    background-color: #161B24;
    border: 1px solid #242C3B;
    border-radius: 8px;
}

QLabel[openuiRole="listTitle"] {
    font-weight: 600;
    color: #F1F5F9;
    background: transparent;
}

QFrame[openuiRole="divider"] {
    color: #262E3D;
    background-color: #262E3D;
    max-height: 1px;
}

QPlainTextEdit[openuiRole="codeBlock"] {
    font-family: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
    font-size: 12px;
    background-color: #0B0E14;
    border: 1px solid #242C3B;
}

QSplitter::handle {
    background-color: #222938;
    width: 2px;
}
"""
