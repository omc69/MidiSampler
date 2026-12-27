#!/usr/bin/env python3
"""MidiSampler: sampelt Synthesizer, Keyboards und Soundmodule per MIDI."""
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from sampler.ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("MidiSampler")
    window = MainWindow(Path(__file__).resolve().parent / "config.ini")
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
