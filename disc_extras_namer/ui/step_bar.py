"""Step bar: Source, Movie, Extras list, Analyze, Review, Apply."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

STEPS = ("1 Source", "2 Title", "3 Extras list", "4 Analyze", "5 Review", "6 Apply")


class StepBar(QWidget):
    step_clicked = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for i, label in enumerate(STEPS):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setMinimumHeight(30)
            self.group.addButton(btn, i)
            layout.addWidget(btn)
            self.buttons.append(btn)
        self.group.idClicked.connect(self.step_clicked)

    def set_current(self, index: int) -> None:
        self.buttons[index].setChecked(True)

    def set_reachable(self, reachable: list[bool]) -> None:
        for btn, ok in zip(self.buttons, reachable):
            btn.setEnabled(ok)
