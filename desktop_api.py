"""Local API for TextRework v5 desktop user interface."""
from __future__ import annotations
import io, os, json, re, urllib.request, urllib.error, urllib.parse, pathlib, html, keyring
from collections import Counter
from fastapi import FastAPI, HTTPException, UploadFile, File, Header, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from pypdf import PdfReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.units import cm
from html.parser import HTMLParser

ROOT=pathlib.Path(__file__).resolve().parent
app=FastAPI(docs_url=None,redoc_url=None)
def error(message,status=400): raise HTTPException(status_code=status,detail=message)
def json_request(url,payload,headers=None,timeout=120):
    req=urllib.request.Request(url,json.dumps(payload,ensure_ascii=False).encode("utf-8"),{"Content-Type":"application/json",**(headers or {})},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=timeout) as resp: return json.load(resp)
    except urllib.error.HTTPError as exc:
        detail=exc.read().decode("utf-8","replace")[:600]
        error("Ошибка сервиса (%s): %s"%(exc.code,detail),502)
    except urllib.error.URLError as exc: error("Не удалось подключиться к сервису: "+str(exc.reason),502)

class Req(BaseModel):
    source:str
    base:str|None=None
    mode:str="paraphrase"
    style:str="academic"
    depth:int=65
    count:int=1
    feedback:str=""
    style_reference:str=""
    locked:list[str]=[]
    prior:list[str]=[]
    from_current:bool=False
    preserve_terms:bool=True
    remove_cliches:bool=True
    vary_structure:bool=True
    model:str="gpt-4.1-mini"
    engine:str="ai"
    ollama_model:str=""
    format_instructions:str=""

def check(r,t):
    num=lambda s:sorted(re.findall(r"(?<!\w)\d+(?:[.,]\d+)*",s))
    refs=re.findall(r"\[\d+(?:[,;\s–-]+\d+)*\]",r.source)
    return {"numbers_preserved":num(r.source)==num(t),"references_preserved":all(x in t for x in refs),"locked_preserved":all(x in t for x in r.locked)}

def instructions(r):
    modes={"paraphrase":"Изложи каждую мысль иначе, меняй синтаксис и порядок частей, не только синонимы.",
      "deep":"Существенно перестрой текст, сохранив аргументацию и факты.",
      "polish":"Улучши ясность и стиль, сохраняя структуру.",
      "shorten":"Сократи без потери ключевой информации.",
      "expand":"Разъясни уже представленные идеи, не добавляя вымышленных фактов.",
      "simplify":"Сделай проще, не теряя смысла.",
      "analyze":"Выдели стилистические недостатки, повторы, проблемы логики. Не переписывай без запроса."}
    sty={"academic":"Естественный русский научный стиль.","clear":"Ясный живой литературный русский.","business":"Точный деловой стиль.","literary":"Нейтральный выразительный стиль."}
    p="Ты — внимательный научный редактор. Не придумывай результаты исследования, источники, статистику. Сохрани числа, цитирования, терминологию и факты. "+modes.get(r.mode,modes["paraphrase"])+" "+sty.get(r.style,sty["academic"])
    p+="\nВерни JSON объект с ключом variants: массив из "+str(max(1,min(3,r.count)))+" разных текстовых вариантов. Никаких пояснений вне JSON."
    if r.preserve_terms: p+="\nСохраняй отраслевые термины."
    if r.remove_cliches:p+="\nИзбегай клише."
    if r.vary_structure:p+="\nРазнообразь структуру предложений."
    if r.locked:p+="\nОбязательно дословно сохрани: "+", ".join(r.locked[:20])
    if r.feedback:p+="\nЗамечания автора: "+r.feedback[:1000]
    if r.style_reference:p+="\nОбразец авторского стиля (не копируй): "+r.style_reference[:6000]
    if r.format_instructions:p+="\nДополнительные правила: "+r.format_instructions[:6000]
    return p

def parse_variants(raw,count):
    if raw.startswith("```"):
        raw=re.sub(r"^```(?:json)?\s*|\s*```$","",raw).strip()
    try:
        obj=json.loads(raw)
        variants=obj.get("variants",[]) if isinstance(obj,dict) else []
        result=[x.strip() for x in variants if isinstance(x,str) and x.strip()]
        if result:return result[:count]
    except Exception:pass
    if count==1 and raw.strip():return [raw.strip()]
    error("ИИ вернул некорректный формат. Попробуйте ещё раз.",502)

@app.get("/")
def index(): return FileResponse(ROOT/"static"/"index.html",media_type="text/html")
@app.get("/api/status")
def status():return {"online":True,"has_env_key":bool(os.getenv("OPENAI_API_KEY")),"version":"7.0"}
@app.post("/api/rewrite")
def ai_rewrite(r:Req,x_openai_key:str|None=Header(default=None)):
    key=(x_openai_key or os.getenv("OPENAI_API_KEY") or "").strip()
    if not key:error("Укажите API-ключ OpenAI в настройках.")
    text=(r.base if r.from_current and r.base else r.source).strip()
    if len(text)<10:error("Введите не менее 10 символов.")
    if len(text)>24000:error("Слишком длинный текст.")
    count=max(1,min(3,r.count))
    inp=json.dumps({"original":r.source,"text_to_edit":text,"avoid_previous_variants":r.prior[-5:]},ensure_ascii=False)
    data=json_request("https://api.openai.com/v1/chat/completions",{
        "model":r.model or "gpt-4.1-mini","temperature":0.8,
        "response_format":{"type":"json_object"},
        "messages":[{"role":"system","content":instructions(r)},{"role":"user","content":inp}]},
        {"Authorization":"Bearer "+key})
    try:raw=data["choices"][0]["message"]["content"]
    except Exception:error("Нейросеть не вернула текст.",502)
    variants=parse_variants(raw,count)
    return {"variants":variants,"checks":[check(r,t) for t in variants],"engine":"ai","model":r.model}

@app.get("/api/secret")
def secret():
    try:return {"key":keyring.get_password("TextRework AI","openai") or ""}
    except Exception:return {"key":""}

@app.post("/api/secret")
def secret_save(data:dict):
    key=str(data.get("key","")).strip()
    try:
        if key:keyring.set_password("TextRework AI","openai",key)
        else:
            try:keyring.delete_password("TextRework AI","openai")
            except Exception:pass
    except Exception as exc:error("Не удалось сохранить ключ: "+str(exc))
    return {"ok":True}

@app.get("/api/local-models")
def local_models():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags",timeout=3) as res:obj=json.load(res)
        return {"available":True,"models":[x.get("name","") for x in obj.get("models",[])]}
    except Exception:return {"available":False,"models":[],"message":"Локальная модель ещё не установлена. Нажмите «Установить локальный ИИ»."}


# Local model installer is explicitly initiated by the user in the settings panel.
# It is never triggered automatically on startup or during text editing.
import threading, subprocess, shutil, time
_LOCAL_SETUP={"state":"idle","message":"Локальная модель не установлена","progress":0}
_LOCAL_LOCK=threading.Lock()
def _find_ollama():
    paths=[
        shutil.which("ollama"),
        str(pathlib.Path(os.environ.get("LOCALAPPDATA",""))/"Programs"/"Ollama"/"ollama.exe"),
        str(pathlib.Path(os.environ.get("PROGRAMFILES",""))/"Ollama"/"ollama.exe")
    ]
    return next((p for p in paths if p and pathlib.Path(p).exists()),None)

def _set_local(state,message,progress=0):
    with _LOCAL_LOCK:
        _LOCAL_SETUP.update({"state":state,"message":message,"progress":progress})

def _install_local():
    try:
        ollama=_find_ollama()
        if not ollama:
            _set_local("installing","Устанавливается Ollama. Windows может запросить разрешение.",5)
            winget=shutil.which("winget")
            if not winget:
                raise RuntimeError("Не удалось найти winget. Обновите App Installer через Microsoft Store.")
            args=[winget,"install","--id","Ollama.Ollama","--exact","--silent","--accept-package-agreements","--accept-source-agreements","--disable-interactivity"]
            completed=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=900,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),check=False)
            ollama=_find_ollama()
            if not ollama:
                raise RuntimeError("Ollama не установилась автоматически. Код: "+str(completed.returncode))
        _set_local("downloading","Загружается локальная модель qwen2.5:3b (около 2 ГБ).",25)
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags",timeout=3):pass
        except Exception:
            subprocess.Popen([ollama,"serve"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            for _ in range(30):
                time.sleep(1)
                try:
                    with urllib.request.urlopen("http://127.0.0.1:11434/api/tags",timeout=2):break
                except Exception:pass
        pull=subprocess.Popen([ollama,"pull","qwen2.5:3b"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,errors="replace",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        for line in iter(pull.stdout.readline,""):
            if not line:break
            _set_local("downloading","Загрузка модели: "+line.strip()[:140],45)
        code=pull.wait(timeout=900)
        if code!=0:raise RuntimeError("Не удалось загрузить модель (код "+str(code)+").")
        _set_local("ready","Локальная модель готова. Выберите qwen2.5:3b и нажмите Перефразировать.",100)
    except Exception as exc:
        _set_local("failed","Ошибка установки: "+str(exc)[:300],0)

@app.get("/api/local-setup")
def local_setup_status():
    with _LOCAL_LOCK:return dict(_LOCAL_SETUP)

@app.post("/api/local-setup")
def local_setup_start(x_textrework_confirm:str|None=Header(default=None)):
    if x_textrework_confirm!="yes":error("Требуется подтверждение установки",403)
    with _LOCAL_LOCK:
        if _LOCAL_SETUP["state"] in ("installing","downloading"):
            return dict(_LOCAL_SETUP)
        _LOCAL_SETUP.update({"state":"installing","message":"Подготовка локальной нейросети…","progress":1})
    threading.Thread(target=_install_local,daemon=True).start()
    return {"state":"installing","message":"Установка запущена","progress":1}

@app.post("/api/rewrite-local-deep")
def ollama(r:Req):
    model=r.ollama_model.strip()
    if not model:
        installed=local_models().get("models",[])
        if installed:model=installed[0]
        else:error("Локальная модель не установлена. Откройте настройки и нажмите «Установить локальный ИИ».")
    data=json_request("http://127.0.0.1:11434/api/chat",{
        "model":model,"stream":False,"format":"json",
        "messages":[{"role":"system","content":instructions(r)},
                    {"role":"user","content":r.base if r.from_current and r.base else r.source}]},timeout=180)
    raw=data.get("message",{}).get("content","")
    variants=parse_variants(raw,max(1,min(3,r.count)))
    return {"variants":variants,"checks":[check(r,t) for t in variants],"engine":"local_deep"}

@app.post("/api/rewrite-internet")
def languagetool(r:Req):
    data=urllib.parse.urlencode({"text":r.source,"language":"ru"}).encode()
    req=urllib.request.Request("https://api.languagetool.org/v2/check",data,{"User-Agent":"TextReworkAI/7.0"},method="POST")
    try:
        with urllib.request.urlopen(req,timeout=30) as resp: result=json.load(resp)
    except Exception as exc:error("LanguageTool недоступен: "+str(exc),502)
    matches=result.get("matches",[])
    text=r.source
    applied=0
    for item in sorted(matches,key=lambda x:x.get("offset",0),reverse=True):
        rep=item.get("replacements",[])
        off=item.get("offset",0);length=item.get("length",0)
        if rep and 0<=off<=len(text) and not any(term in text[off:off+length] for term in r.locked):
            text=text[:off]+rep[0].get("value","")+text[off+length:];applied+=1
    return {"variants":[text],"checks":[check(r,text)],"suggestions":len(matches),"applied":applied,"engine":"internet"}

@app.post("/api/import-docx")
async def import_docx(file:UploadFile=File(...)):
    if not file.filename.lower().endswith(".docx"):error("Выберите DOCX.")
    data=await file.read()
    if len(data)>25_000_000:error("Файл слишком большой.")
    doc=Document(io.BytesIO(data))
    return {"text":"\n\n".join(p.text for p in doc.paragraphs if p.text.strip()),"filename":file.filename}

@app.post("/api/import-pdf")
async def import_pdf(file:UploadFile=File(...)):
    data=await file.read()
    if len(data)>25_000_000:error("Файл слишком большой.")
    try:reader=PdfReader(io.BytesIO(data));txt="\n\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception as exc:error("Не удалось прочитать PDF: "+str(exc))
    if not txt.strip():error("В PDF нет текстового слоя. Для сканов нужен OCR.")
    return {"text":txt,"filename":file.filename}

class Layout(BaseModel):
    font:str="Times New Roman"
    font_size:float=14
    line_spacing:float=1.5
    first_line_cm:float=1.25
    margin_left_cm:float=3
    margin_right_cm:float=1.5
    margin_top_cm:float=2
    margin_bottom_cm:float=2
    justify:bool=True
    page_numbers:bool=False

class Export(BaseModel):
    text:str
    title:str="Результат"
    layout:Layout|None=None

def apply_doc_layout(doc,layout):
    if not layout:return
    sec=doc.sections[0]
    for side in ("left","right","top","bottom"):
        setattr(sec,side+"_margin",Cm(getattr(layout,"margin_"+side+"_cm")))
    style=doc.styles["Normal"]
    style.font.name=layout.font
    style.font.size=Pt(layout.font_size)
    style.paragraph_format.line_spacing=layout.line_spacing
    style.paragraph_format.first_line_indent=Cm(layout.first_line_cm)
    if layout.justify:style.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY

def doc_bytes(req):
    doc=Document();apply_doc_layout(doc,req.layout)
    if req.title:doc.add_heading(req.title,0)
    for p in re.split(r"\n\s*\n",req.text):doc.add_paragraph(p.strip())
    out=io.BytesIO();doc.save(out);out.seek(0);return out

def send_file(data,filename,mime):
    return StreamingResponse(data,media_type=mime,headers={"Content-Disposition":"attachment; filename="+filename})

@app.post("/api/export-docx")
def export_docx(req:Export):
    return send_file(doc_bytes(req),"TextRework.docx","application/vnd.openxmlformats-officedocument.wordprocessingml.document")

def pdf_bytes(req):
    out=io.BytesIO()
    fonts=[
      "C:/Windows/Fonts/arial.ttf",
      "C:/Windows/Fonts/calibri.ttf",
      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    for f in fonts:
      if pathlib.Path(f).exists():
        try:pdfmetrics.registerFont(TTFont("Uni",f));break
        except Exception:continue
    name="Uni" if "Uni" in pdfmetrics.getRegisteredFontNames() else "Helvetica"
    lay=req.layout or Layout()
    doc=SimpleDocTemplate(out,pagesize=(21*cm,29.7*cm),
        leftMargin=lay.margin_left_cm*cm,rightMargin=lay.margin_right_cm*cm,
        topMargin=lay.margin_top_cm*cm,bottomMargin=lay.margin_bottom_cm*cm)
    style=ParagraphStyle("Body",fontName=name,fontSize=lay.font_size,leading=lay.font_size*lay.line_spacing,
        alignment=TA_JUSTIFY if lay.justify else 0,firstLineIndent=lay.first_line_cm*cm,spaceAfter=9)
    story=[]
    if req.title:story.append(Paragraph(html.escape(req.title),style));story.append(Spacer(1,12))
    for p in re.split(r"\n\s*\n",req.text):
        if p.strip():story.append(Paragraph(html.escape(p).replace("\n","<br/>"),style))
    if not story:story.append(Paragraph(" ",style))
    doc.build(story);out.seek(0);return out

@app.post("/api/export-pdf")
def export_pdf(req:Export):return send_file(pdf_bytes(req),"TextRework.pdf","application/pdf")

class Block(BaseModel):
    section:str=""
    html:str=""
class ArticleReq(BaseModel):
    kind:str="article"
    title:str=""
    abstract:str=""
    keywords:str=""
    blocks:list[Block]=[]
    layout:Layout|None=None

class TxtHTML(HTMLParser):
    def __init__(self):super().__init__();self.parts=[]
    def handle_data(self,s):self.parts.append(s)
    def handle_starttag(self,t,a):
        if t=="br":self.parts.append("\n")
def strip_markup(src):
    p=TxtHTML();p.feed(src);return "".join(p.parts)

def article_text(r):
    parts=[r.title]
    if r.abstract:parts+=["Аннотация",r.abstract]
    if r.keywords:parts+=["Ключевые слова",r.keywords]
    current=None
    labels={"introduction":"Введение","methods":"Материалы и методы","results":"Результаты",
        "discussion":"Обсуждение","conclusion":"Заключение","references":"Список литературы",
        "main":"Основная часть","theory":"Теоретическая часть"}
    for block in r.blocks:
        label=labels.get(block.section,block.section.title())
        if label!=current:parts.append(label);current=label
        parts.append(strip_markup(block.html))
    return "\n\n".join(x for x in parts if x)

@app.post("/api/article-export-docx")
def article_docx(r:ArticleReq):
    return export_docx(Export(text=article_text(r),title="",layout=r.layout))
@app.post("/api/article-export-pdf")
def article_pdf(r:ArticleReq):
    return export_pdf(Export(text=article_text(r),title="",layout=r.layout))
