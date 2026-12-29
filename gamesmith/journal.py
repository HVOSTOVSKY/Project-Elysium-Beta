"""Keep player notes and discussion context for each game."""
import sqlite3
import time
from html import escape

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from gamesmith import elysium, sessions
from gamesmith import uikit as K
from gamesmith.language import journal as tr


def _stamp(value):
    try:
        return time.strftime('%d.%m %H:%M', time.localtime(float(value)))
    except (OSError, OverflowError, TypeError, ValueError):
        return tr("date")


class GameJournal(QDialog):
    def __init__(self, game, parent):
        super().__init__(parent)
        self.game = game
        self.setWindowTitle(tr("title"))
        self.resize(620, 480)
        page = QVBoxLayout(self)
        page.setContentsMargins(18, 16, 18, 16)
        name = K.label(game['name'], 'brand', wrap=True)
        page.addWidget(name)
        self.history = QTextEdit(readOnly=True)
        self.history.setObjectName('journalText')
        self.history.setAccessibleName(tr("history"))
        page.addWidget(self.history, 1)

        self.input = QPlainTextEdit()
        self.input.setObjectName('journalText')
        self.input.setAccessibleName(tr("note"))
        self.input.setPlaceholderText(tr("placeholder"))
        self.input.setFixedHeight(84)
        page.addWidget(self.input)

        row = QHBoxLayout()
        self.save_button = QPushButton(tr("save"), objectName='primary')
        self.input.textChanged.connect(self._on_edit)
        self.save_button.clicked.connect(self.save_note)
        row.addWidget(self.save_button)
        row.addStretch(1)
        for text, hints in ((tr("ask"), False), (tr("clue"), True)):
            button = QPushButton(text)
            button.clicked.connect(lambda _checked=False, hints=hints: self.draft(hints))
            row.addWidget(button)
        page.addLayout(row)

        self.message = K.label('', 'dim', wrap=True)
        page.addWidget(self.message)
        self.copy_button = QPushButton(tr("copy"))
        self.copy_button.clicked.connect(self._copy)
        page.addWidget(self.copy_button)
        self._on_edit()
        self.refresh()

    def _copy(self):
        if self._pending:
            QApplication.clipboard().setText(self._pending)
            self._pending = None
            self.copy_button.hide()
            self.message.setText(tr("copied"))

    def _on_edit(self):
        self._pending = None
        self.copy_button.hide()
        chars = len(self.input.toPlainText().strip())
        self.save_button.setEnabled(0 < chars <= sessions.NOTE_LIMIT)
        self.message.setText(f'{chars} / {sessions.NOTE_LIMIT}' if chars else '')

    def refresh(self):
        root = self.game['root']
        try:
            self.recent = sessions.history(limit=4, root=root)
            self.notes = sessions.notes(limit=8, root=root)
        except (sqlite3.Error, OSError) as error:
            self.recent, self.notes = [], []
            self.message.setText(tr("unavailable", error=error))
        runs = '<br>'.join(f"{_stamp(run['started'])} · {escape(sessions.describe(run))}"
                           for run in self.recent)
        notes = '<br><br>'.join(f"<span style='color:#b8b0cc'>{_stamp(row['created'])}</span><br>"
                                f"{escape(row['text']).replace(chr(10), '<br>')}" for row in self.notes)
        self.history.setHtml(
            f"<b>{tr('sessions')}</b><br>{runs or tr('empty_runs')}<br><br>"
            f"<b>{tr('notes')}</b><br>{notes or tr('empty_notes')}")

    def reject(self) -> None:
        if self.input.toPlainText().strip():
            choice = QMessageBox.StandardButton
            action = QMessageBox.question(
                self, tr("title"), tr("confirm"),
                choice.Save | choice.Discard | choice.Cancel, choice.Cancel,
            )
            if action != choice.Discard and (action != choice.Save or not self.save_note()):
                self.input.setFocus()
                return
        super().reject()

    def save_note(self) -> bool:
        try:
            sessions.add_note(self.game, self.input.toPlainText())
        except (sqlite3.Error, OSError, ValueError) as error:
            self.message.setText(tr("save_error", error=error))
            return False
        self.input.clear()
        self.refresh()
        self.message.setText(tr("saved"))
        return True

    def draft(self, hints):
        self._on_edit()
        current = self.input.toPlainText().strip()
        if len(current) > sessions.NOTE_LIMIT:
            self.message.setText(tr("length", limit=sessions.NOTE_LIMIT))
            return
        self.refresh()
        notes = ([{'text': current}] if current else []) + self.notes
        text = elysium.discussion(self.game, notes, self.recent, hints=hints)
        try:
            K.run_task(self, tr("opening"), lambda _report: elysium.open_draft(text),
                       cancellable=False)
        except (RuntimeError, OSError, ValueError) as error:
            self._pending = text
            self.copy_button.show()
            self.message.setText(tr("open_error", error=error))
        else:
            self.message.setText(tr("opened"))
