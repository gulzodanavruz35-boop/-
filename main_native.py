"""TextRework AI 8.0 — fully native Qt Widgets application.
No HTML, WebEngine, browser, embedded server or local HTTP UI.
"""
from __future__ import annotations
import io, json, os, re, sys, urllib.request, urllib.error, urllib.parse
import subprocess, shutil, threading, time
from pathlib import Path

from PySide6.QtCore import Qt, QObject, QThread, Signal, QTimer
from PySide6.QtGui import QAction, QFont, QTextCursor, QTextCharFormat, QTextListFormat, QTextBlockFormat
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QSplitter, QTabWidget, QGroupBox, QToolBar, QTextEdit, QLineEdit, QLabel,
    QComboBox, QPushButton, QCheckBox, QMessageBox, QFileDialog, QDialog,
    QDialogButtonBox, QSpinBox, QProgressBar, QStatusBar, QScrollArea,
    QFontComboBox, QInputDialog
)
import keyring

NAME = "TextRework AI"
KEYRING_SERVICE = "TextReworkAI"
MODEL_DEFAULT = "qwen2.5:3b"
APP_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "TextReworkAI"
APP_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_FILE = APP_DIR / "native-settings.json"

def settings_read():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def settings_write(data):
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_FILE)

def req_json(url, payload, headers=None, timeout=140):
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
         headers={"Content-Type": "application/json", **(headers or {})}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            msg = exc.read().decode("utf-8")[:850]
        except Exception:
            msg = ""
        raise RuntimeError("Ошибка сервера " + str(exc.code) + ": " + msg) from exc

def ollama_models():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as response:
            return [x["name"] for x in json.load(response).get("models", []) if x.get("name")]
    except Exception:
        return []

def ollama_binary():
    possibles = [shutil.which("ollama")]
    for env, tail in [
       ("LOCALAPPDATA", ("Programs", "Ollama", "ollama.exe")),
       ("PROGRAMFILES", ("Ollama", "ollama.exe")),
       ("PROGRAMFILES(X86)", ("Ollama", "ollama.exe"))
    ]:
        if os.environ.get(env):
            possibles.append(str(Path(os.environ[env]).joinpath(*tail)))
    return next((p for p in possibles if p and Path(p).is_file()), None)

def rewritten_lite(text):
    # A clearly labelled deterministic text transformation; not an LLM.
    replacements = [
        (r"\bв настоящее время\b", "сейчас"),
        (r"\bследует отметить, что\b", "важно учитывать, что"),
        (r"\bв связи с тем, что\b", "поскольку"),
        (r"\bс целью\b", "для"),
        (r"\bпредставляется возможным\b", "можно"),
        (r"\bна основании полученных данных\b", "согласно результатам"),
        (r"\bв рамках данного исследования\b", "в этой работе"),
    ]
    result = text
    for pattern, replacement in replacements:
        result = re.sub(pattern, replacement, result, flags=re.I)
    return re.sub(r"[ \t]{2,}", " ", result).strip()

def internet_grammar(text):
    payload=urllib.parse.urlencode({"text":text,"language":"ru"}).encode("utf-8")
    request=urllib.request.Request("https://api.languagetool.org/v2/check",data=payload,
        headers={"User-Agent":"TextReworkAI/8.0","Content-Type":"application/x-www-form-urlencoded"}, method="POST")
    with urllib.request.urlopen(request,timeout=50) as r:
        matches=json.load(r).get("matches", [])
    original=text
    for m in sorted(matches,key=lambda m:m.get("offset",0),reverse=True):
        repl=m.get("replacements", [])
        start=m.get("offset", 0)
        length=m.get("length", 0)
        if repl and start >= 0 and start+length <= len(original):
            original=original[:start]+repl[0].get("value","")+original[start+length:]
    return original

TASKS = {
 "Перефразирование": "Перефразируй текст с сохранением смысла, фактов, чисел, терминов и ссылок. Изменяй структуру предложений, не добавляй новых фактов.",
 "Глубокая переработка": "Глубоко переработай текст, сохранив точность и смысл. Перестрой порядок и связи предложений, сделай формулировки существенно иными. Не выдумывай факты.",
 "Анализ текста": "Проанализируй исходный текст без его переписывания: структура, логика, ясность, повторы, терминология, стиль, проблемные места. Дай конкретные рекомендации.",
 "Улучшение стиля": "Отредактируй стиль и связность текста. Избавься от канцеляризмов и повторов, сохрани факты и научную точность."
}

def ai_instruction(task, own_rules, previous):
    instruction = (TASKS.get(task, TASKS["Перефразирование"]) +
      "\nПиши на русском языке. Возвращай только результат без пояснений.")
    if own_rules.strip():
        instruction += "\nДополнительные правила: " + own_rules
    if previous and task != "Анализ текста":
        instruction += "\nНе копируй эти предыдущие варианты: \n" + "\n".join(previous[-3:])[:6000]
    return instruction

class TaskWorker(QThread):
    success = Signal(str)
    failure = Signal(str)
    def __init__(self, engine, task, text, instructions, model, key, previous):
        super().__init__()
        self.engine,self.task,self.input,self.instructions = engine,task,text,instructions
        self.model,self.key,self.previous = model,key,previous

    def run(self):
        try:
            prompt=ai_instruction(self.task,self.instructions,self.previous)
            if self.engine=="local_basic":
                if self.task=="Анализ текста":
                    result=("Символов: "+str(len(self.input))+"\nСлов: "+
                       str(len(self.input.split()))+"\nАбзацев: "+
                       str(len([p for p in self.input.split("\n") if p.strip()]))+
                       "\nДля глубокого анализа выберите локальную нейросеть или облачный ИИ.")
                else:
                    result=rewritten_lite(self.input)
            elif self.engine=="internet":
                if self.task=="Анализ текста":
                    result="Этот движок проверяет грамматику. Для анализа выберите локальную нейросеть или облачный ИИ."
                else:
                    result=internet_grammar(self.input)
            elif self.engine=="ollama":
                if not ollama_models():
                    raise RuntimeError("Локальная нейросеть не установлена. Нажмите «Установить локальный ИИ» в настройках.")
                obj=req_json("http://127.0.0.1:11434/api/chat",{
                    "model":self.model or MODEL_DEFAULT,"stream":False,
                    "messages":[{"role":"system","content":prompt},
                                {"role":"user","content":self.input}],
                    "options":{"temperature":0.85}
                },timeout=240)
                result=obj.get("message",{}).get("content","").strip()
            elif self.engine=="openai":
                if not self.key:
                    raise RuntimeError("Укажите API-ключ в настройках.")
                obj=req_json("https://api.openai.com/v1/chat/completions",{
                    "model":self.model or "gpt-4.1-mini",
                    "messages":[{"role":"system","content":prompt},{"role":"user","content":self.input}],
                    "temperature":0.8
                },headers={"Authorization":"Bearer "+self.key},timeout=120)
                result=obj["choices"][0]["message"]["content"].strip()
            else:
                raise RuntimeError("Неизвестный движок")
            if not result:
                raise RuntimeError("Движок вернул пустой ответ.")
            self.success.emit(result)
        except Exception as exc:
            self.failure.emit(str(exc))


class InstallWorker(QThread):
    progress = Signal(str)
    success = Signal()
    failure = Signal(str)

    def run(self):
        try:
            ollama=ollama_binary()
            flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
            if not ollama:
                self.progress.emit("Устанавливается Ollama через Windows Package Manager…")
                winget=shutil.which("winget")
                if not winget:
                    raise RuntimeError("В Windows не найден winget. Установите App Installer из Microsoft Store.")
                done=subprocess.run([winget,"install","--id","Ollama.Ollama","--exact","--silent",
                    "--accept-source-agreements","--accept-package-agreements","--disable-interactivity"],
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=1000,creationflags=flags)
                ollama=ollama_binary()
                if done.returncode != 0 or not ollama:
                    raise RuntimeError("Ollama не установилась (код "+str(done.returncode)+").")
            if not ollama_models():
                self.progress.emit("Запускается локальная служба Ollama…")
                subprocess.Popen([ollama,"serve"],stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,creationflags=flags)
                for i in range(40):
                    if i and ollama_models():break
                    time.sleep(1)
            self.progress.emit("Загружается qwen2.5:3b. Для первого запуска нужен интернет (~2 ГБ).")
            run=subprocess.run([ollama,"pull",MODEL_DEFAULT],stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,timeout=1500,creationflags=flags)
            if run.returncode:
                raise RuntimeError("Ошибка загрузки модели (код "+str(run.returncode)+"): "+
                    run.stdout.decode("utf-8",errors="replace")[-500:])
            self.success.emit()
        except Exception as exc:
            self.failure.emit(str(exc))


class SubmitEditor(QTextEdit):
    submit = Signal()
    def __init__(self, get_mode):
        super().__init__()
        self.get_mode=get_mode
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter):
            if self.get_mode() and not (event.modifiers() & Qt.ShiftModifier):
                self.submit.emit()
                return
            if not self.get_mode() and event.modifiers() & Qt.ControlModifier:
                self.submit.emit()
                return
        super().keyPressEvent(event)


class SettingsDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main=main
        self.setWindowTitle("Настройки TextRework AI")
        self.resize(590, 510)
        outer=QVBoxLayout(self)
        form=QFormLayout()
        self.key=QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        try:self.key.setText(keyring.get_password(KEYRING_SERVICE,"openai") or "")
        except Exception:pass
        self.openai_model=QLineEdit(main.settings.get("openai_model","gpt-4.1-mini"))
        self.rules=QTextEdit(main.settings.get("rules","Научный стиль. Не добавлять новые факты."))
        self.rules.setMaximumHeight(110)
        self.enter=QCheckBox("Enter — перефразировать; Shift+Enter — новая строка")
        self.enter.setChecked(main.settings.get("enter_submit",True))
        self.auto=QCheckBox("Запускать перефразирование после вставки текста")
        self.auto.setChecked(main.settings.get("auto_paste",False))
        form.addRow("OpenAI API-ключ:",self.key)
        form.addRow("Модель OpenAI:",self.openai_model)
        form.addRow("Собственные правила:",self.rules)
        form.addRow("",self.enter)
        form.addRow("",self.auto)
        outer.addLayout(form)
        gb=QGroupBox("Локальная нейросеть — без API-ключей")
        gl=QVBoxLayout(gb)
        self.local_label=QLabel("Установленные модели: "+(", ".join(ollama_models()) or "нет"))
        self.local_label.setWordWrap(True)
        gl.addWidget(self.local_label)
        self.install_btn=QPushButton("⬇ Установить локальный ИИ (Ollama + Qwen 3B)")
        self.install_btn.clicked.connect(self.install_ai)
        gl.addWidget(self.install_btn)
        self.progress=QLabel("Нейросеть загружается только после вашего подтверждения.")
        self.progress.setWordWrap(True)
        gl.addWidget(self.progress)
        outer.addWidget(gb)
        buttons=QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.installer=None

    def install_ai(self):
        if self.installer and self.installer.isRunning():return
        if QMessageBox.question(self,"Установка локального ИИ",
            "Установить Ollama и скачать модель Qwen 2.5 3B (~2 ГБ)? "
            "Первоначально нужен интернет; затем текст обрабатывается локально.",
            QMessageBox.Yes|QMessageBox.No)!=QMessageBox.Yes:return
        self.install_btn.setEnabled(False)
        self.installer=InstallWorker()
        self.installer.progress.connect(self.progress.setText)
        self.installer.success.connect(self.done_install)
        self.installer.failure.connect(self.fail_install)
        self.installer.start()

    def done_install(self):
        self.install_btn.setEnabled(True)
        self.local_label.setText("Установлено: "+", ".join(ollama_models()))
        self.progress.setText("Готово! Выберите локальную нейросеть в верхнем меню.")
        self.main.refresh_models()
    def fail_install(self,msg):
        self.install_btn.setEnabled(True)
        self.progress.setText("Ошибка установки: "+msg)
    def save(self):
        try:
            k=self.key.text().strip()
            if k:keyring.set_password(KEYRING_SERVICE,"openai",k)
            else:
                try:keyring.delete_password(KEYRING_SERVICE,"openai")
                except Exception:pass
        except Exception as exc:
            QMessageBox.warning(self,"Не удалось сохранить ключ",str(exc))
            return
        self.main.settings.update({
          "openai_model":self.openai_model.text().strip(),
          "rules":self.rules.toPlainText(),
          "enter_submit":self.enter.isChecked(),
          "auto_paste":self.auto.isChecked()
        })
        self.main.persist()
        super().accept()


class Main(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings=settings_read()
        self.setWindowTitle("TextRework AI 8.0 — Научный редактор (нативное приложение)")
        self.resize(1480,900)
        self.setMinimumSize(1040,670)
        self.worker=None
        self.variants=[]
        self.variant_pos=-1
        self.last_source=""
        self._article_loading=True
        self._build()
        self._article_loading=False
        self.setStyleSheet("""
          QMainWindow,QWidget{background:#111426;color:#e7e8f9;font-family:'Segoe UI';font-size:13px;}
          QGroupBox{border:1px solid #343957;border-radius:10px;margin-top:9px;padding-top:12px;font-weight:600;}
          QGroupBox::title{subcontrol-origin:margin;left:12px;color:#cdc8ff;padding:0 6px;}
          QTextEdit,QLineEdit,QComboBox,QSpinBox{background:#1d2238;border:1px solid #3a4164;
              border-radius:8px;padding:9px;color:#f1f2ff;selection-background-color:#664ed4;}
          QPushButton{background:#6946cd;color:white;border:0;border-radius:8px;
              padding:10px 16px;font-weight:600;}
          QPushButton:hover{background:#7f5be1;}
          QPushButton:disabled{background:#383e57;color:#9297ae;}
          QTabBar::tab{background:#222741;border:0;padding:13px 20px;color:#c7cbef;}
          QTabBar::tab:selected{background:#6546c9;color:white;}
          QLabel{color:#d5d7e9;}
          QSplitter::handle{background:#444a72;}
          QScrollBar:vertical{background:#181d33;width:11px;}
          QScrollBar::handle:vertical{background:#414a73;border-radius:5px;}
          QToolBar{background:#1a2036;border:0;spacing:8px;}
        """)
        self.statusBar().showMessage("Готово. Выберите движок и раздел.")

    def persist(self):
        settings_write(self.settings)

    def _build(self):
        self.tabs=QTabWidget()
        self.setCentralWidget(self.tabs)
        self.task_widgets={}
        for task in TASKS:
            widget=self._make_work_tab(task)
            self.tabs.addTab(widget,task)
        self.tabs.addTab(self._make_article_tab(),"Написать статью")
        self.tabs.addTab(self._make_rules_tab(),"Правила и оформление")
        self.tabs.currentChanged.connect(self.on_tab_change)
        m=self.menuBar().addMenu("Файл")
        open_action=QAction("Импортировать DOCX / PDF / TXT",self)
        open_action.triggered.connect(self.import_text)
        m.addAction(open_action)
        save_action=QAction("Экспортировать результат",self)
        save_action.triggered.connect(self.export_result)
        m.addAction(save_action)
        opts=self.menuBar().addMenu("Настройки")
        a=QAction("Движки, клавиши, API и локальная модель",self)
        a.triggered.connect(self.open_settings)
        opts.addAction(a)

    def _make_work_tab(self,task):
        page=QWidget()
        whole=QVBoxLayout(page)
        toolbar=QHBoxLayout()
        toolbar.addWidget(QLabel("Движок:"))
        engine=QComboBox()
        engine.addItem("Локальный базовый (простые правки, без ИИ)","local_basic")
        engine.addItem("Локальный глубокий (нейросеть Ollama)","ollama")
        engine.addItem("Интернет — проверка грамматики","internet")
        engine.addItem("Облачный AI — OpenAI","openai")
        val=self.settings.get("engine","ollama")
        engine.setCurrentIndex(max(0,engine.findData(val)))
        engine.currentIndexChanged.connect(lambda i:self.set_engine(engine.currentData()))
        toolbar.addWidget(engine,3)
        model=QComboBox()
        model.setEditable(True)
        model.addItems(ollama_models() or [MODEL_DEFAULT])
        model.setCurrentText(self.settings.get("ollama_model",MODEL_DEFAULT))
        model.currentTextChanged.connect(self.set_local_model)
        toolbar.addWidget(QLabel("Модель:"))
        toolbar.addWidget(model,2)
        refresh=QPushButton("↻")
        refresh.setToolTip("Обновить список локальных моделей")
        refresh.clicked.connect(self.refresh_models)
        toolbar.addWidget(refresh)
        settings_btn=QPushButton("⚙ Настройки")
        settings_btn.clicked.connect(self.open_settings)
        toolbar.addWidget(settings_btn)
        whole.addLayout(toolbar)

        splitter=QSplitter(Qt.Horizontal)
        input_box=QGroupBox("ИСХОДНЫЙ ТЕКСТ")
        il=QVBoxLayout(input_box)
        inp=SubmitEditor(lambda:self.settings.get("enter_submit",True))
        inp.setPlaceholderText("Вставьте абзац. Enter запускает обработку, Shift+Enter — новая строка.")
        inp.submit.connect(lambda:self.process(task))
        inp.installEventFilter(self)
        il.addWidget(inp)
        buttonrow=QHBoxLayout()
        go=QPushButton("✨ "+("Анализировать" if task=="Анализ текста" else "Перефразировать" if task=="Перефразирование" else task))
        go.clicked.connect(lambda:self.process(task))
        buttonrow.addWidget(go)
        import_btn=QPushButton("Импорт файла")
        import_btn.clicked.connect(self.import_text)
        buttonrow.addWidget(import_btn)
        il.addLayout(buttonrow)
        output_box=QGroupBox("РЕЗУЛЬТАТ — МОЖНО РЕДАКТИРОВАТЬ")
        ol=QVBoxLayout(output_box)
        out=QTextEdit()
        out.setPlaceholderText("Здесь появится результат. Поле полностью редактируется.")
        ol.addWidget(out)
        navigation=QHBoxLayout()
        prev=QPushButton("◀")
        nxt=QPushButton("▶")
        more=QPushButton("↻ Ещё вариант")
        prev.clicked.connect(lambda:self.navigate(task,-1))
        nxt.clicked.connect(lambda:self.navigate(task,1))
        more.clicked.connect(lambda:self.process(task))
        counter=QLabel("Вариантов: 0")
        navigation.addWidget(prev)
        navigation.addWidget(nxt)
        navigation.addWidget(counter)
        navigation.addWidget(more)
        ol.addLayout(navigation)
        transfer=QPushButton("＋ Добавить результат в статью")
        transfer.clicked.connect(lambda:self.append_to_article(out.toPlainText()))
        ol.addWidget(transfer)
        splitter.addWidget(input_box)
        splitter.addWidget(output_box)
        splitter.setSizes([650,650])
        whole.addWidget(splitter)
        self.task_widgets[task]={
           "input":inp,"output":out,"engine":engine,"model":model,"go":go,"more":more,
           "prev":prev,"next":nxt,"counter":counter,"variants":[],"position":-1}
        return page

    def _make_article_tab(self):
        page=QWidget()
        outer=QHBoxLayout(page)
        splitter=QSplitter(Qt.Horizontal)
        setup=QScrollArea()
        setup.setWidgetResizable(True)
        box=QWidget()
        form=QVBoxLayout(box)
        self.article_fields={}
        for key,label in [
             ("title","Название статьи"),("purpose","Цель исследования"),
             ("novelty","Научная новизна"),("abstract","Аннотация"),
             ("keywords","Ключевые слова"),("intro","Введение"),
             ("methods","Материалы и методы"),("results","Результаты"),
             ("discussion","Обсуждение"),("conclusion","Заключение"),
             ("references","Список литературы")]:
            group=QGroupBox(label)
            gl=QVBoxLayout(group)
            fld=QTextEdit()
            fld.setMinimumHeight(72)
            fld.setMaximumHeight(145)
            fld.setPlainText(self.settings.get("paper_fields",{}).get(key,""))
            fld.textChanged.connect(self.save_paper)
            gl.addWidget(fld)
            self.article_fields[key]=fld
            form.addWidget(group)
        generate=QPushButton("Собрать структуру статьи справа →")
        generate.clicked.connect(self.assemble_paper)
        form.addWidget(generate)
        form.addStretch()
        setup.setWidget(box)
        document=QWidget()
        dl=QVBoxLayout(document)
        head=QHBoxLayout()
        head.addWidget(QLabel("РЕДАКТОР СТАТЬИ"))
        docx=QPushButton("Сохранить DOCX")
        docx.clicked.connect(lambda:self.export_paper("docx"))
        pdf=QPushButton("Сохранить PDF")
        pdf.clicked.connect(lambda:self.export_paper("pdf"))
        head.addWidget(docx)
        head.addWidget(pdf)
        dl.addLayout(head)
        formatting=QHBoxLayout()
        bold=QPushButton("B")
        bold.clicked.connect(lambda:self.apply_weight(True))
        italic=QPushButton("I")
        italic.clicked.connect(lambda:self.apply_weight(False))
        self.paper_size=QSpinBox()
        self.paper_size.setRange(8,28)
        self.paper_size.setValue(self.settings.get("font_size",12))
        self.paper_size.valueChanged.connect(self.set_paper_font_size)
        formatting.addWidget(bold)
        formatting.addWidget(italic)
        formatting.addWidget(QLabel("Размер:"))
        formatting.addWidget(self.paper_size)
        formatting.addStretch()
        dl.addLayout(formatting)
        self.paper=QTextEdit()
        self.paper.setAcceptRichText(True)
        self.paper.setHtml(self.settings.get("paper_html",""))
        self.paper.textChanged.connect(self.save_paper)
        dl.addWidget(self.paper)
        splitter.addWidget(setup)
        splitter.addWidget(document)
        splitter.setSizes([460,800])
        outer.addWidget(splitter)
        return page

    def _make_rules_tab(self):
        page=QWidget()
        layout=QVBoxLayout(page)
        layout.addWidget(QLabel("Собственные правила обработки текста и требования научного журнала"))
        self.paper_rules=QTextEdit(self.settings.get("paper_rules",
            "Стиль: научный.\nТермины и ссылки сохранять.\nНельзя выдумывать источники или результаты."))
        self.paper_rules.setPlaceholderText("Например: заголовки 14 pt, основной текст 12 pt, абзацный отступ 1,25 см…")
        self.paper_rules.textChanged.connect(self.save_paper_rules)
        layout.addWidget(self.paper_rules)
        tip=QLabel("Требования сохраняются на компьютере. Для общих правил ИИ используйте ⚙ Настройки.")
        layout.addWidget(tip)
        return page

    def save_paper_rules(self):
        self.settings["paper_rules"]=self.paper_rules.toPlainText()
        self.persist()

    def save_paper(self):
        if self._article_loading:return
        self.settings["paper_fields"]={k:v.toPlainText() for k,v in self.article_fields.items()}
        self.settings["paper_html"]=self.paper.toHtml()
        self.persist()

    def assemble_paper(self):
        order=[
            ("title",""),("abstract","Аннотация"),("keywords","Ключевые слова"),
            ("intro","Введение"),("purpose","Цель исследования"),
            ("novelty","Научная новизна"),("methods","Материалы и методы"),
            ("results","Результаты"),("discussion","Обсуждение"),
            ("conclusion","Заключение"),("references","Список литературы")]
        from docx import Document
        title=self.article_fields["title"].toPlainText().strip()
        lines=[]
        if title:lines.append(title+"\n")
        for key,label in order[1:]:
            data=self.article_fields[key].toPlainText().strip()
            if data:lines.append(label+"\n"+data+"\n")
        if self.paper.toPlainText().strip() and QMessageBox.question(self,
            "Заменить текст статьи?","Собрать структуру заново и заменить текущую редакцию?",
            QMessageBox.Yes|QMessageBox.No)!=QMessageBox.Yes:return
        self.paper.setPlainText("\n".join(lines))
        self.save_paper()

    def apply_weight(self,bold):
        cursor=self.paper.textCursor()
        fmt=QTextCharFormat()
        if bold:fmt.setFontWeight(QFont.Bold)
        else:fmt.setFontItalic(True)
        cursor.mergeCharFormat(fmt)
        self.paper.mergeCurrentCharFormat(fmt)

    def set_paper_font_size(self,val):
        fmt=QTextCharFormat()
        fmt.setFontPointSize(val)
        self.paper.mergeCurrentCharFormat(fmt)
        self.settings["font_size"]=val
        self.persist()

    def on_tab_change(self,index):
        pass

    def set_engine(self,value):
        self.settings["engine"]=value
        self.persist()

    def set_local_model(self,value):
        if value:
            self.settings["ollama_model"]=value
            self.persist()

    def refresh_models(self):
        names=ollama_models()
        for w in self.task_widgets.values():
            c=w["model"]
            curr=c.currentText()
            c.blockSignals(True)
            c.clear()
            c.addItems(names or [MODEL_DEFAULT])
            if curr and (curr in names):c.setCurrentText(curr)
            c.blockSignals(False)
        self.statusBar().showMessage("Локальные модели: "+(", ".join(names) if names else "не найдены"))

    def open_settings(self):
        SettingsDialog(self).exec()
        self.refresh_models()

    def process(self,task):
        w=self.task_widgets[task]
        text=w["input"].toPlainText().strip()
        if not text:
            QMessageBox.information(self,"Нет текста","Вставьте текст в левое поле.")
            return
        if self.worker and self.worker.isRunning():
            self.statusBar().showMessage("Обработка уже выполняется.")
            return
        engine=w["engine"].currentData()
        if w.get("source")!=text:
            w["variants"]=[]
            w["position"]=-1
            w["source"]=text
        model=w["model"].currentText().strip() if engine=="ollama" else self.settings.get("openai_model","gpt-4.1-mini")
        key=""
        if engine=="openai":
            try:key=keyring.get_password(KEYRING_SERVICE,"openai") or ""
            except Exception as exc:
                QMessageBox.warning(self,"Ключ OpenAI",str(exc))
                return
        rules=self.settings.get("rules","")+"\n"+self.settings.get("paper_rules","")
        self.worker=TaskWorker(engine,task,text,rules,model,key,w["variants"][:])
        self.worker.success.connect(lambda result:self.complete(task,result))
        self.worker.failure.connect(lambda message:self.failed(task,message))
        w["go"].setEnabled(False)
        w["more"].setEnabled(False)
        self.statusBar().showMessage("Идёт обработка…")
        self.worker.start()

    def complete(self,task,result):
        w=self.task_widgets[task]
        w["variants"].append(result)
        w["position"]=len(w["variants"])-1
        w["output"].setPlainText(result)
        self._update_variant_buttons(w)
        w["go"].setEnabled(True)
        w["more"].setEnabled(True)
        self.statusBar().showMessage("Обработка завершена")

    def failed(self,task,msg):
        w=self.task_widgets[task]
        w["go"].setEnabled(True)
        w["more"].setEnabled(True)
        self.statusBar().showMessage("Ошибка обработки")
        QMessageBox.warning(self,"Ошибка",msg)

    def navigate(self,task,delta):
        w=self.task_widgets[task]
        new=w["position"]+delta
        if 0<=new<len(w["variants"]):
            w["position"]=new
            w["output"].setPlainText(w["variants"][new])
        self._update_variant_buttons(w)

    def _update_variant_buttons(self,w):
        pos=w["position"]
        w["prev"].setEnabled(pos>0)
        w["next"].setEnabled(0<=pos<len(w["variants"])-1)
        w["counter"].setText("Вариант "+str(pos+1)+" из "+str(len(w["variants"])))

    def append_to_article(self,text):
        text=text.strip()
        if not text:return
        cursor=self.paper.textCursor()
        cursor.movePosition(QTextCursor.End)
        if not self.paper.document().isEmpty():cursor.insertBlock()
        cursor.insertText(text)
        self.save_paper()
        self.statusBar().showMessage("Добавлено в статью")

    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if event.type()==QEvent.KeyPress and self.settings.get("auto_paste",False):
            from PySide6.QtGui import QKeySequence
            for task,w in self.task_widgets.items():
                if obj is w["input"] and event.matches(QKeySequence.Paste):
                    QTimer.singleShot(550,lambda t=task:self.process(t))
        return super().eventFilter(obj,event)

    def _active_input(self):
        name=self.tabs.tabText(self.tabs.currentIndex())
        return self.task_widgets.get(name, self.task_widgets["Перефразирование"])["input"]

    def import_text(self):
        path,_=QFileDialog.getOpenFileName(self,"Импорт текста","","Документы (*.docx *.pdf *.txt);;Все файлы (*)")
        if not path:return
        try:
            if path.lower().endswith(".docx"):
                from docx import Document
                doc=Document(path)
                text="\n\n".join(x.text for x in doc.paragraphs)
            elif path.lower().endswith(".pdf"):
                from pypdf import PdfReader
                text="\n\n".join((p.extract_text() or "") for p in PdfReader(path).pages)
            else:
                text=Path(path).read_text(encoding="utf-8-sig")
            self._active_input().setPlainText(text)
            self.statusBar().showMessage("Импортирован: "+Path(path).name)
        except Exception as exc:
            QMessageBox.warning(self,"Ошибка импорта",str(exc))

    def export_result(self):
        name=self.tabs.tabText(self.tabs.currentIndex())
        if name=="Написать статью":
            self.export_paper("docx")
            return
        content=self.task_widgets.get(name,self.task_widgets["Перефразирование"])["output"].toPlainText()
        if not content:return
        path,_=QFileDialog.getSaveFileName(self,"Экспорт","Результат.docx","Word (*.docx);;Текст (*.txt)")
        if not path:return
        try:
            if path.lower().endswith(".txt"):
                Path(path).write_text(content,encoding="utf-8")
            else:
                from docx import Document
                doc=Document()
                for par in content.split("\n"):doc.add_paragraph(par)
                if not path.lower().endswith(".docx"):path+=".docx"
                doc.save(path)
            self.statusBar().showMessage("Сохранено")
        except Exception as exc:
            QMessageBox.warning(self,"Ошибка экспорта",str(exc))

    def export_paper(self,format):
        path,_=QFileDialog.getSaveFileName(self,"Сохранить статью",
            "Научная статья."+format, ("Word (*.docx)" if format=="docx" else "PDF (*.pdf)"))
        if not path:return
        if not path.lower().endswith("."+format):path+="."+format
        try:
            if format=="docx":
                from docx import Document
                from docx.shared import Pt, Cm
                doc=Document()
                paper_title=self.article_fields["title"].toPlainText().strip()
                if paper_title:doc.add_heading(paper_title,0)
                for line in self.paper.toPlainText().split("\n"):
                    doc.add_paragraph(line)
                normal=doc.styles["Normal"]
                normal.font.name="Times New Roman"
                normal.font.size=Pt(self.settings.get("font_size",12))
                doc.save(path)
            else:
                from reportlab.pdfgen import canvas
                from reportlab.pdfbase.ttfonts import TTFont
                from reportlab.pdfbase import pdfmetrics
                fontfile=Path(os.environ.get("WINDIR","C:\\Windows"))/"Fonts"/"arial.ttf"
                if fontfile.exists():
                    pdfmetrics.registerFont(TTFont("TextReworkArial",str(fontfile)))
                    font="TextReworkArial"
                else:font="Helvetica"
                cv=canvas.Canvas(path,pagesize=(595,842))
                width=480
                y=800
                size=self.settings.get("font_size",12)
                for paragraph in self.paper.toPlainText().split("\n"):
                    line=""
                    for word in paragraph.split():
                        test=line+" "+word if line else word
                        if pdfmetrics.stringWidth(test,font,size)>width and line:
                            cv.setFont(font,size)
                            cv.drawString(55,y,line)
                            y-=size*1.6
                            if y<65:cv.showPage();y=800
                            line=word
                        else:line=test
                    cv.setFont(font,size)
                    cv.drawString(55,y,line)
                    y-=size*1.8
                    if y<65:cv.showPage();y=800
                cv.save()
            self.statusBar().showMessage("Статья сохранена: "+path)
        except Exception as exc:
            QMessageBox.warning(self,"Ошибка экспорта",str(exc))

def run():
    app=QApplication(sys.argv)
    app.setApplicationName(NAME)
    window=Main()
    window.show()
    if os.environ.get("TEXTREWORK_SMOKE_TEST")=="1":
        QTimer.singleShot(1800,app.quit)
    sys.exit(app.exec())

if __name__=="__main__":
    run()
