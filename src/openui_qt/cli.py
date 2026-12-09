"""CLI entry point for openui-qt."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="openui-qt",
        description="Native Qt6 (PySide6) streaming renderer for OpenUI Lang 1.0",
    )
    ap.add_argument("--demo", action="store_true", help="Launch the interactive split-screen Qt6 Studio")
    sub = ap.add_subparsers(dest="cmd")

    p_render = sub.add_parser("render", help="Render an .oui file in a native Qt6 window")
    p_render.add_argument("file", type=Path, help="Path to .oui program")

    sub.add_parser("prompt", help="Print the OpenUI Lang 1.0 system prompt for this Qt6 component library")

    args = ap.parse_args(argv)

    if args.cmd == "prompt":
        from .qt import generate_system_prompt

        print(generate_system_prompt())
        return 0

    if args.cmd == "render":
        from PySide6.QtWidgets import QApplication
        from .qt import OPENUI_DARK_QSS, OpenUIQtRenderer

        text = args.file.read_text(encoding="utf-8")
        app = QApplication.instance() or QApplication([])
        app.setStyle("Fusion")
        app.setStyleSheet(OPENUI_DARK_QSS)
        r = OpenUIQtRenderer()
        r.setWindowTitle(f"openui-qt · {args.file.name}")
        r.resize(920, 720)
        r.set_text(text, complete=True)
        r.show()
        return app.exec()

    # Default or --demo
    from .demo.studio import run_demo

    return run_demo()


if __name__ == "__main__":
    sys.exit(main())
