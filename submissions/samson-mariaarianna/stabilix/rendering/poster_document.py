"""Editable A1 poster documents and a shared screen/print renderer."""
from dataclasses import asdict, dataclass, field, replace
import json
from math import isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from PyQt6.QtCore import QByteArray, QLineF, QMarginsF, QRectF, Qt
from PyQt6.QtGui import (QColor,QFont,QImage,QPageLayout,QPageSize,QPainter,QPdfWriter,
                         QPen,QTextBlockFormat,QTextCursor,QTextDocument,QTextOption)
from PyQt6.QtSvg import QSvgRenderer

WIDTH,HEIGHT = 841,594
NAVY, PANEL, ACCENT = "#142d44","#edf4f6","#18848b"
LINKS = ("Architectural Render","Structural Render","Plan Drawing","Elevation Drawing","Section Drawing",
         "Axial Diagram","Shear Diagram","Moment Diagram","Deformed Shape","Chart","Loads + Method","Validation Evidence")


@dataclass
class Element:
    name: str
    kind: str
    x: float
    y: float
    w: float
    h: float
    text: str = ""
    data: str = ""
    source: dict = field(default_factory=dict)
    fill: str = "#00000000"
    ink: str = NAVY
    border: str = "#00000000"
    border_width: float = .35
    border_style: str = "Solid"
    crop_x: float = 0.
    crop_y: float = 0.
    radius: float = 4.
    padding: float = 4.
    font: str = "Arial"
    size: float = 8.
    spacing: float = 1.10
    bold: bool = False
    italic: bool = False
    alignment: str = "Left"
    fit: str = "Contain"
    rotation: float = 0.
    visible: bool = True
    locked: bool = False
    id: str = field(default_factory=lambda:uuid4().hex)
    option: str = ""
    variant: str = ""
    caption: bool = True


def template():
    elements = []

    def add(name,kind,x,y,w,h,**kwargs):
        elements.append(Element(name,kind,x,y,w,h,**kwargs))

    add("Title banner","Shape",14,14,813,90,fill=NAVY)
    add("Project title","Heading",25,22,575,27,text="[Project title]",ink="#ffffff",size=19,bold=True)
    add("Project subtitle","Text",25,53,570,17,text="[Project subtitle]",ink="#e3eff7",size=9)
    add("Team members","Text",25,73,565,22,text="[Team members]",ink="#ffffff",size=8)
    add("Institution and course","Text",604,21,156,76,
        text="[Institution]\n[Department]\n[Course]\n[Instructor]\n[Project date]",ink="#ffffff",size=7)
    add("Institution logo","Image",766,30,47,52,text="[Logo]",ink="#ffffff",size=6)
    for name,x in (("Architectural Render",14),("Structural Render",425)):
        add(name,"Panel",x,116,402,226,fill=PANEL)
        add(name+" heading","Heading",x+8,123,386,15,text=name.upper(),ink=ACCENT,size=8,bold=True)
        add(name,"Linked",x+8,142,386,193,option=name)
    for title,x in (("PLAN + ELEVATION",14),("RESULTS + METHOD",289),("VALIDATION + LIMITS",564)):
        add(title,"Panel",x,354,263,222,fill=PANEL)
        add(title+" heading","Heading",x+7,360,249,15,text=title,ink=ACCENT,size=8,bold=True)
    add("Plan Drawing","Linked",21,381,249,83,option="Plan Drawing")
    add("Elevation Drawing","Linked",21,470,249,99,option="Elevation Drawing")
    add("Loads + Method","Linked",296,381,249,88,option="Loads + Method",size=5.5)
    add("Deformed Shape","Linked",296,474,249,95,option="Deformed Shape")
    add("Validation Evidence","Linked",571,381,249,115,option="Validation Evidence",size=5.5)
    add("Findings and limits","Text",571,500,249,69,text="[Findings and interpretation]\n"
        "Analytical model for academic review. Verified member capacity and construction detailing are unavailable.",size=6.3)
    return elements


def document(element,width):
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    f = QFont(element.font)
    f.setPixelSize(max(1,round(element.size*10)))
    f.setBold(element.bold)
    f.setItalic(element.italic)
    doc.setDefaultFont(f)
    option = QTextOption()
    option.setAlignment({"Left":Qt.AlignmentFlag.AlignLeft,"Center":Qt.AlignmentFlag.AlignHCenter,
                         "Right":Qt.AlignmentFlag.AlignRight}.get(element.alignment,Qt.AlignmentFlag.AlignLeft))
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    doc.setDefaultTextOption(option)
    doc.setPlainText(element.text)
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.SelectionType.Document)
    fmt = QTextBlockFormat()
    fmt.setLineHeight(element.spacing*100,QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
    cursor.mergeBlockFormat(fmt)
    doc.setTextWidth(max(1,width*10))
    return doc


def draw_text(p,element,rect):
    doc = document(element,rect.width())
    doc.setDefaultStyleSheet("")
    cursor = QTextCursor(doc)
    cursor.select(QTextCursor.SelectionType.Document)
    fmt = cursor.charFormat()
    fmt.setForeground(QColor(element.ink))
    cursor.mergeCharFormat(fmt)
    p.save()
    p.translate(rect.x(),rect.y())
    p.scale(.1,.1)
    doc.drawContents(p,QRectF(0,0,rect.width()*10,rect.height()*10))
    p.restore()


def asset(element):
    if not element.data:
        return None
    raw = QByteArray.fromBase64(element.data.encode("ascii"))
    return QSvgRenderer(raw) if element.source.get("format")=="svg" else QImage.fromData(raw)


def paint_element(p,e,loaded=None):
    p.save()
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(0,0,e.w,e.h)
        p.setBrush(QColor(e.fill))
        border_style = Qt.PenStyle.DashLine if e.border_style=="Dashed" else Qt.PenStyle.SolidLine
        p.setPen(QPen(QColor(e.border),e.border_width,border_style))
        if e.kind=="Divider":
            p.setPen(QPen(QColor(e.ink),.65))
            p.drawLine(QLineF(box.left(),box.top(),box.right(),box.top()))
            return
        p.drawRoundedRect(box,e.radius,e.radius)
        inset = min(e.padding,e.w/3,e.h/3)
        room = box.adjusted(inset,inset,-inset,-inset)
        p.setClipRect(room)
        if loaded is not None and not (isinstance(loaded,QImage) and loaded.isNull()):
            caption_text = "\n".join(filter(None,(e.source.get("label","") if e.caption else "",e.text)))
            if caption_text:
                caption = replace(e,text=caption_text,size=min(e.size,4.8))
                depth=min(room.height()/3,document(caption,room.width()).size().height()/10+1.)
                draw_text(p,caption,QRectF(room.x(),room.bottom()-depth,room.width(),depth))
                room.setBottom(room.bottom()-depth-1.)
            source = loaded.defaultSize() if isinstance(loaded,QSvgRenderer) else loaded.size()
            if source.width()<=0 or source.height()<=0 or room.isEmpty():
                return
            ratio = (max if e.fit=="Crop" else min)(room.width()/source.width(),room.height()/source.height())
            target = QRectF(0,0,source.width()*ratio,source.height()*ratio)
            target.moveCenter(room.center())
            if e.fit=="Crop":
                target.translate(e.crop_x*max(0,target.width()-room.width())/2,
                                 e.crop_y*max(0,target.height()-room.height())/2)
            p.setClipRect(room,Qt.ClipOperation.IntersectClip)
            if isinstance(loaded,QSvgRenderer):
                loaded.render(p,target)
            else:
                p.drawImage(target,loaded)
        elif e.text or e.source.get("generated_text"):
            text = "\n".join(filter(None,(e.source.get("generated_text"),e.text)))
            draw_text(p,replace(e,text=text),room)
        elif e.kind=="Linked":
            empty = Element("Unavailable","Text",0,0,e.w,e.h,text="Select Refresh linked content",size=6,ink="#687e8b")
            draw_text(p,empty,room)
    finally:
        p.restore()


def payload(elements,background):
    return dict(version=1,page_mm=[WIDTH,HEIGHT],background=background,elements=[asdict(e) for e in elements])


def decode(payload):
    if payload.get("version")!=1 or payload.get("page_mm")!=[WIDTH,HEIGHT]:
        raise ValueError("This file is not an A1 landscape poster project.")
    elements = [Element(**data) for data in payload["elements"]]
    if len({e.id for e in elements})!=len(elements):
        raise ValueError("The poster contains duplicate layer IDs.")
    for e in elements:
        if not all(isfinite(v) for v in (e.x,e.y,e.w,e.h,e.rotation,e.size,e.spacing,e.padding,e.radius,e.border_width,e.crop_x,e.crop_y)) or min(e.w,e.h,e.size,e.spacing)<=0 or min(e.padding,e.radius,e.border_width)<0 or max(abs(e.crop_x),abs(e.crop_y))>1:
            raise ValueError("The poster contains an invalid element size or position.")
    return elements,payload.get("background","#ffffff")


def atomic_write(path,operation):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent,suffix=path.suffix,delete=False) as temporary:
        target = Path(temporary.name)
    try:
        operation(target)
        target.replace(path)
    finally:
        target.unlink(missing_ok=True)


def save(path,elements,background):
    atomic_write(path,lambda target:target.write_text(json.dumps(payload(elements,background),ensure_ascii=False,indent=2),encoding="utf-8"))


def export(path,elements,background,dpi=300,warning=""):
    def print_page(target):
        pdf = path.suffix.lower()==".pdf"
        if pdf:
            output = QPdfWriter(str(target))
            output.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A1),QPageLayout.Orientation.Landscape,
                                             QMarginsF(),QPageLayout.Unit.Millimeter))
            output.setResolution(254)
            output.setTitle("A1 Landscape Final Poster")
            scale = 10
        else:
            scale = dpi/25.4
            output = QImage(round(WIDTH*scale),round(HEIGHT*scale),QImage.Format.Format_RGB32)
            if output.isNull():
                raise OSError("Unable to allocate the requested print resolution.")
            output.setDotsPerMeterX(round(dpi/.0254))
            output.setDotsPerMeterY(round(dpi/.0254))
        p = QPainter(output)
        if not p.isActive():
            raise OSError("Could not open the poster export.")
        try:
            p.scale(scale,scale)
            p.fillRect(0,0,WIDTH,HEIGHT,QColor(background))
            p.setClipRect(QRectF(0,0,WIDTH,HEIGHT))
            for e in elements:
                if e.visible:
                    p.save()
                    p.translate(e.x+e.w/2,e.y+e.h/2)
                    p.rotate(e.rotation)
                    p.translate(-e.w/2,-e.h/2)
                    paint_element(p,e,asset(e))
                    p.restore()
            if warning:
                p.fillRect(0,580,WIDTH,14,QColor("#fff2d0"))
                badge = Element("Export notice","Text",0,0,WIDTH,14,text=warning,ink="#823d22",size=6,bold=True)
                draw_text(p,badge,QRectF(10,582,WIDTH-20,12))
        finally:
            p.end()
        if pdf:
            del p,output
        elif not output.save(str(target),"PNG"):
            raise OSError("Could not write the PNG.")
    path = Path(path)
    atomic_write(path,print_page)
