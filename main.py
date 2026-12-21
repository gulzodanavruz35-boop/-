# TextRework AI — Windows desktop editor
# API keys are stored in Windows Credential Manager using keyring.
import json
import os
import sys
import urllib.request
import urllib.error
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QSplitter, QTextEdit, QPushButton, QLabel, QLineEdit, QComboBox,
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QMessageBox,
    QTabWidget, QFileDialog
)
import keyring

APP_NAME = "TextRework AI"
SERVICE = "TextReworkAI"


def appdir():
    p = Path(os.environ.get("APPDATA", str(Path.home()))) / "TextReworkAI"
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_settings():
    try:
        return json.loads((appdir() / "settings.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(data):
    (appdir() / "settings.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")


class EnterEditor(QTextEdit):
    submit = Signal()
    def __init__(self, get_enter_mode):
        super().__init__()
        self.get_enter_mode = get_enter_mode

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.get_enter_mode() == "submit" and not (event.modifiers() & Qt.ShiftModifier):
                self.submit.emit()
                return
            if self.get_enter_mode() == "newline" and (event.modifiers() & Qt.ControlModifier):
                self.submit.emit()
                return
        super().keyPressEvent(event)


class Worker(QThread):
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, text, key, model, instructions, previous):
        super().__init__()
        self.text, self.key, self.model = text, key, model
        self.instructions, self.previous = instructions, previous

    def run(self):
        prompt = ("Перефразируй предоставленный текст по-русски. "
                  "Сохрани факты, научные термины, ссылки и числа. "
                  "Предложи действительно иную структуру и формулировки, а не только пунктуацию. "
                  "Верни только новую редакцию, без вводных слов. "
                  + self.instructions)
        if self.previous:
            prompt += "\nНе повторяй прошлые варианты:\n" + "\n".join(self.previous[-4:])
        payload = json.dumps({
            "model": self.model,
            "messages": [{"role": "system", "content": prompt},
                         {"role": "user", "content": self.text}],
            "temperature": 0.85
        }).encode("utf-8")
        request = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=payload,
            headers={"Authorization": "Bearer " + self.key, "Content-Type": "application/json"},
            method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=100) as response:
                obj = json.loads(response.read().decode("utf-8"))
            value = obj["choices"][0]["message"]["content"]
            if not value or not value.strip():
                raise ValueError("ИИ вернул пустой текст.")
            self.ready.emit(value.strip())
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8")[:500]
            except Exception:
                detail = ""
            self.failed.emit(f"Ошибка API {exc.code}: {detail}")
        except Exception as exc:
            self.failed.emit(str(exc))


class SettingsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(500, 260)
        data = parent.settings
        layout = QFormLayout(self)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        try:
            self.key.setText(keyring.get_password(SERVICE, "openai") or "")
        except Exception:
            pass
        self.model = QLineEdit(data.get("model", "gpt-4.1-mini"))
        self.mode = QComboBox()
        self.mode.addItem("Enter — перефразировать; Shift+Enter — новая строка", "submit")
        self.mode.addItem("Enter — новая строка; Ctrl+Enter — перефразировать", "newline")
        self.mode.setCurrentIndex(0 if data.get("enter_mode", "submit") == "submit" else 1)
        self.auto = QCheckBox("Перефразировать автоматически после вставки")
        self.auto.setChecked(data.get("auto", False))
        self.instructions = QTextEdit(data.get("instructions",
            "Научный стиль, естественный язык; не добавлять неподтверждённых утверждений."))
        self.instructions.setMaximumHeight(75)
        layout.addRow("Ключ OpenAI API", self.key)
        layout.addRow("Модель", self.model)
        layout.addRow("Клавиша Enter", self.mode)
        layout.addRow("", self.auto)
        layout.addRow("Правила", self.instructions)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def accept(self):
        try:
            if self.key.text().strip():
                keyring.set_password(SERVICE, "openai", self.key.text().strip())
            else:
                try:
                    keyring.delete_password(SERVICE, "openai")
                except Exception:
                    pass
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка хранения ключа", str(exc))
            return
        self.parent().settings.update({
            "model": self.model.text().strip(),
            "enter_mode": self.mode.currentData(),
            "auto": self.auto.isChecked(),
            "instructions": self.instructions.toPlainText()
        })
        save_settings(self.parent().settings)
        super().accept()


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = read_settings()
        self.variants = []
        self.index = -1
        self.worker = None
        self.setWindowTitle("TextRework AI — Научный редактор")
        self.resize(1260, 810)
        self.setMinimumSize(850, 570)
        tabs = QTabWidget()
        self.setCentralWidget(tabs)

        rewrite = QWidget()
        root = QVBoxLayout(rewrite)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Движок: OpenAI"))
        bar.addStretch()
        options = QPushButton("⚙ Настройки")
        options.clicked.connect(self.open_settings)
        bar.addWidget(options)
        root.addLayout(bar)

        splitter = QSplitter(Qt.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("ИСХОДНЫЙ ТЕКСТ"))
        self.source = EnterEditor(lambda: self.settings.get("enter_mode", "submit"))
        self.source.setPlaceholderText("Вставь текст сюда. Enter — перефразировать…")
        self.source.submit.connect(self.start)
        ll.addWidget(self.source)
        control = QHBoxLayout()
        self.start_btn = QPushButton("✨ Перефразировать")
        self.start_btn.clicked.connect(self.start)
        control.addWidget(self.start_btn)
        control.addStretch()
        ll.addLayout(control)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(QLabel("НОВАЯ РЕДАКЦИЯ"))
        self.result = QTextEdit()
        self.result.setPlaceholderText("Здесь появится результат — его можно редактировать.")
        rl.addWidget(self.result)
        nav = QHBoxLayout()
        self.prev_btn = QPushButton("◀ Предыдущий")
        self.next_btn = QPushButton("Следующий ▶")
        self.more_btn = QPushButton("↻ Ещё вариант")
        self.prev_btn.clicked.connect(lambda: self.show_variant(self.index - 1))
        self.next_btn.clicked.connect(lambda: self.show_variant(self.index + 1))
        self.more_btn.clicked.connect(self.start)
        nav.addWidget(self.prev_btn)
        nav.addWidget(self.next_btn)
        nav.addWidget(self.more_btn)
        rl.addLayout(nav)
        self.count = QLabel("Вариантов: 0")
        rl.addWidget(self.count)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([620, 620])
        root.addWidget(splitter)
        move_btn = QPushButton("⬇ Добавить результат в статью")
        move_btn.clicked.connect(self.add_to_article)
        root.addWidget(move_btn)
        tabs.addTab(rewrite, "Перефразирование")

        article = QWidget()
        al = QVBoxLayout(article)
        al.addWidget(QLabel("Название статьи"))
        self.title = QLineEdit()
        self.title.setText(self.settings.get("article_title", ""))
        self.title.textChanged.connect(self.sync_title)
        al.addWidget(self.title)
        al.addWidget(QLabel("Редактор статьи — редактируй текст напрямую"))
        self.article = QTextEdit()
        self.article.setAcceptRichText(True)
        self.article.setHtml(self.settings.get("article_html", ""))
        self.article.textChanged.connect(self.save_article)
        al.addWidget(self.article)
        actions = QHBoxLayout()
        export = QPushButton("Экспорт DOCX")
        export.clicked.connect(self.export_docx)
        actions.addWidget(export)
        actions.addStretch()
        al.addLayout(actions)
        tabs.addTab(article, "Написать статью")

        self.statusBar().showMessage("Готово")
        self.source.installEventFilter(self)
        self._last_text = ""
        self.update_nav()
        self.setStyleSheet("""
          QMainWindow,QWidget {background:#111827;color:#e5e7eb;font-size:14px;}
          QTextEdit,QLineEdit {background:#1f2937;border:1px solid #374151;border-radius:9px;
                              padding:12px;color:#f9fafb;selection-background-color:#7c3aed;}
          QPushButton {background:#6d28d9;border:0;border-radius:8px;padding:11px 16px;
                       color:white;font-weight:600;}
          QPushButton:hover {background:#7c3aed;}
          QPushButton:disabled {background:#374151;color:#9ca3af;}
          QTabBar::tab {padding:12px 22px;background:#1f2937;color:white;}
          QTabBar::tab:selected {background:#6d28d9;}
          QLabel {padding:3px;}
        """)

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if obj == self.source and event.type() == QEvent.KeyRelease and self.settings.get("auto"):
            from PySide6.QtGui import QKeyEvent
            if isinstance(event, QKeyEvent) and event.matches(QKeySequence.Paste):
                from PySide6.QtCore import QTimer
                QTimer.singleShot(350, self.start)
        return super().eventFilter(obj, event)

    def open_settings(self):
        SettingsDialog(self).exec()

    def start(self):
        if self.worker and self.worker.isRunning():
            return
        source = self.source.toPlainText().strip()
        if not source:
            QMessageBox.information(self, "Нет текста", "Вставь или напиши текст.")
            return
        if source != self._last_text:
            self.variants = []
            self._last_text = source
        try:
            key = keyring.get_password(SERVICE, "openai") or ""
        except Exception as exc:
            QMessageBox.warning(self, "Ключ", str(exc))
            return
        if not key:
            QMessageBox.information(self, "Нужен ключ API", "Открой Настройки и введи ключ OpenAI API.")
            return
        self.start_btn.setEnabled(False)
        self.more_btn.setEnabled(False)
        self.statusBar().showMessage("ИИ перефразирует текст…")
        self.worker = Worker(source, key, self.settings.get("model", "gpt-4.1-mini"),
                             self.settings.get("instructions", ""), self.variants[:])
        self.worker.ready.connect(self.on_ready)
        self.worker.failed.connect(self.on_failed)
        self.worker.start()

    def on_ready(self, text):
        self.variants.append(text)
        self.show_variant(len(self.variants) - 1)
        self.start_btn.setEnabled(True)
        self.more_btn.setEnabled(True)
        self.statusBar().showMessage("Готово. Можно запросить ещё один вариант.")

    def on_failed(self, message):
        self.start_btn.setEnabled(True)
        self.more_btn.setEnabled(True)
        self.statusBar().showMessage("Ошибка запроса")
        QMessageBox.warning(self, "Не удалось перефразировать", message)

    def show_variant(self, i):
        if 0 <= i < len(self.variants):
            self.index = i
            self.result.setPlainText(self.variants[i])
        self.update_nav()

    def update_nav(self):
        self.prev_btn.setEnabled(self.index > 0)
        self.next_btn.setEnabled(0 <= self.index < len(self.variants) - 1)
        self.count.setText(f"Вариант {self.index+1 if self.index>=0 else 0} из {len(self.variants)}")

    def sync_title(self, text):
        self.settings["article_title"] = text
        save_settings(self.settings)

    def save_article(self):
        self.settings["article_html"] = self.article.toHtml()
        save_settings(self.settings)

    def add_to_article(self):
        text = self.result.toPlainText().strip()
        if not text:
            return
        cursor = self.article.textCursor()
        cursor.movePosition(QTextCursor.End)
        if not self.article.document().isEmpty():
            cursor.insertBlock()
        cursor.insertText(text)
        self.save_article()
        self.statusBar().showMessage("Текст добавлен в статью")

    def export_docx(self):
        from docx import Document
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить статью", "Статья.docx", "Word (*.docx)")
        if not path:
            return
        if not path.lower().endswith(".docx"):
            path += ".docx"
        doc = Document()
        if self.title.text().strip():
            doc.add_heading(self.title.text().strip(), 0)
        for paragraph in self.article.toPlainText().split("\n"):
            doc.add_paragraph(paragraph)
        try:
            doc.save(path)
            self.statusBar().showMessage("Документ сохранён")
        except Exception as exc:
            QMessageBox.warning(self, "Ошибка сохранения", str(exc))


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = Main()
    window.show()
    if os.environ.get("TEXTREWORK_SMOKE_TEST") == "1":
        QTimer.singleShot(900, app.quit)
    sys.exit(app.exec())
