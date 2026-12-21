"""Native Windows shell for original TextRework 5.0 interface (no external browser)."""
import os, sys, threading, socket, time
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QStandardPaths
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
import uvicorn
from desktop_api import app

PORT=18771

def main():
    qt=QApplication(sys.argv)
    qt.setApplicationName("TextRework AI")
    qt.setOrganizationName("TextRework")
    store=Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    store.mkdir(parents=True,exist_ok=True)
    profile=QWebEngineProfile("TextReworkPersistent",qt)
    profile.setPersistentStoragePath(str(store/"profile"))
    profile.setCachePath(str(store/"cache"))
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
    window=QMainWindow()
    window.setWindowTitle("TextRework AI — Научный редактор 7.1")
    window.resize(1450,950)
    window.setMinimumSize(900,580)
    view=QWebEngineView(window)
    page=QWebEnginePage(profile,view)
    view.setPage(page)
    window.setCentralWidget(view)
    config=uvicorn.Config(app,host="127.0.0.1",port=PORT,log_config=None,access_log=False)
    server=uvicorn.Server(config)
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(0.08)
    if not server.started:
        QMessageBox.warning(window,"Не удалось запустить","Сервер приложения не запустился. Возможно, программа уже открыта.")
        return 1
    view.load(QUrl("http://127.0.0.1:%d/" % PORT))
    window.show()
    if os.environ.get("TEXTREWORK_SMOKE_TEST")=="1":
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1800,qt.quit)
    result=qt.exec()
    server.should_exit=True
    return result

if __name__=="__main__":
    sys.exit(main())
