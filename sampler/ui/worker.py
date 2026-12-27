"""Führt eine lange Aufgabe außerhalb des UI-Threads aus."""
from collections.abc import Callable

from PySide6.QtCore import QThread, Signal


class Worker(QThread):
    progressed = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, job: Callable[[Callable[[object], None]], object], parent=None):
        super().__init__(parent)
        self._job = job

    def run(self) -> None:
        try:
            result = self._job(self.progressed.emit)
        except Exception as error:  # jede Ursache soll als Meldung im Fenster landen
            self.failed.emit(str(error) or type(error).__name__)
        else:
            self.succeeded.emit(result)
