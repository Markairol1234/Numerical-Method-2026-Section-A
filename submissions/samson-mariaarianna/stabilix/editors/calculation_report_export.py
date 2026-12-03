"""Render the same report data as a preview, PDF, editable Word or CSV tables."""
import csv
from html import escape
from io import StringIO
import json
from numbers import Integral, Real
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

from PyQt6.QtCore import QByteArray, QBuffer, QIODevice, QMarginsF, QRectF, QUrl
from PyQt6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextDocument
from PyQt6.QtSvg import QSvgRenderer

from core.calculation_report import MISSING, Table


def formatted(value, exact=False):
    if value is None or value == "":
        return MISSING
    if isinstance(value,bool):
        return "Yes" if value else "No"
    if isinstance(value,Real) and not isinstance(value,Integral):
        if exact:
            return str(value)
        return f"{value:.3e}" if 0 < abs(value) < .0005 else f"{value:.3f}"
    if isinstance(value,(list,tuple,dict)):
        return json.dumps(value,ensure_ascii=False,default=str) if exact else summarize(value)
    return str(value)


def summarize(value):
    if isinstance(value,dict):
        return "; ".join(f"{key} = {formatted(item)}" for key,item in value.items()) or MISSING
    return ", ".join(map(formatted,value)) or MISSING


def blocks(report, limit):
    yield "Structural Calculation Report", [*report.cover, f"{report.status} | Report {report.id}", f"Generated {report.created}"]
    for index,(title,items) in enumerate(report.sections,1):
        section = []
        for item in items:
            if isinstance(item,Table):
                rows = item.rows[:limit] if item.detailed else item.rows
                section.extend((item.title, (item.columns,rows)))
                if len(rows) < len(item.rows):
                    section.append(f"Showing {len(rows)} of {len(item.rows)} rows. See the detailed CSV archive for all rows.")
            elif item:
                section.append(item)
        yield f"{index}. {title}", section


def report_html(report, limit=4, width=None):
    def cell(value):
        text = escape(formatted(value))
        if width:
            # QTextDocument does not reliably wrap long identifiers in narrow cells.
            text = " ".join(part if len(part)<23 else "&#8203;".join(part[i:i+16]
                            for i in range(0,len(part),16)) for part in text.split(" "))
        return text.replace("\n","<br>")
    parts = ['<html><head><style>body { font-family: Arial; font-size: 9pt; color: #21354b; } '
             'h1 { color: #113c68; font-size: 25pt; } h2 { color: #113c68; font-size: 16pt; } '
             'table { border-collapse: collapse; margin-bottom: 9px; } '
             'td, th { padding: 3px; border: 1px solid #c4d5e2; } th { background-color:#e1edf6; }'
             '</style></head><body>']
    for index,(title,section) in enumerate(blocks(report,limit)):
        heading = "h1" if index==0 else "h2"
        page_break = ' style="page-break-before:always"' if width and index==1 else ""
        parts.append(f"<{heading}{page_break}>{escape(title)}</{heading}>")
        for item in section:
            if isinstance(item,str):
                parts.append(f"<p>{cell(item)}</p>")
                continue
            columns,rows = item
            if not rows:
                parts.append(f"<p>{MISSING}</p>")
                continue
            # Stack very wide print tables so units and values can still be read.
            if width and len(columns)>8:
                groups = [(columns[:6], [row[:6] for row in rows])]
                groups.extend(((columns[:2]+columns[i:i+5]),
                               [tuple(row[:2])+tuple(row[i:i+5]) for row in rows])
                              for i in range(6,len(columns),5))
            else:
                groups = [(columns,rows)]
            for headings,readings in groups:
                parts.append('<table cellspacing="0" cellpadding="3" width="100%"><thead><tr>' +
                             "".join(f"<th>{cell(v)}</th>" for v in headings)+"</tr></thead>")
                parts.extend("<tr>"+"".join(f"<td>{cell(v)}</td>" for v in row)+"</tr>" for row in readings)
                parts.append("</table><p></p>")
    if report.figures:
        parts.append("<h2>Figures from the selected analysis</h2>")
        for i,(caption,_) in enumerate(report.figures):
            parts.append(f'<p><img src="figure-{i}.png" width="580" height="215"></p>'
                         f'<p>Figure {i+1}. {cell(caption)}</p>')
    return "".join([*parts,"</body></html>"])


def figure_image(graphic):
    renderer = QSvgRenderer(QByteArray(graphic.encode()))
    image = QImage(700,260,QImage.Format.Format_RGB32)
    image.fill(0xffffffff)
    painter = QPainter(image)
    renderer.render(painter)
    painter.end()
    return image


def load_figures(document, report):
    for i,(_,graphic) in enumerate(report.figures):
        document.addResource(QTextDocument.ResourceType.ImageResource,QUrl(f"figure-{i}.png"),figure_image(graphic))


def pdf(path, report, detailed=False):
    writer = QPdfWriter(str(path))
    writer.setTitle(f"Structural Calculation Report | {report.status} | {report.id}")
    writer.setCreator("Bridge Dashboard 1.1")
    writer.setResolution(96)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Landscape,
                                     QMarginsF(12,12,12,12)))
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    load_figures(doc,report)
    doc.setHtml(report_html(report,None if detailed else 12,width=True))
    from PyQt6.QtCore import QSizeF
    header,footer = 28,30
    width,height = writer.width(),writer.height()-header-footer
    doc.setPageSize(QSizeF(width,height))
    painter = QPainter(writer)
    if not painter.isActive():
        raise OSError("Could not open PDF for writing.")
    try:
        for page in range(doc.pageCount()):
            if page and not writer.newPage():
                raise OSError("Could not create PDF page.")
            painter.drawText(0,15,f"BRIDGE DASHBOARD 1.1  |  {report.status}  |  {report.id}")
            painter.drawText(0,height+header+22,f"Structural Calculation Report  |  Page {page+1} of {doc.pageCount()}")
            painter.save()
            painter.setClipRect(QRectF(0,header,width,height))
            painter.translate(0,header-page*height)
            doc.drawContents(painter,QRectF(0,page*height,width,height))
            painter.restore()
    finally:
        painter.end()


NS = "http://schemas.openxmlformats.org/"
W = NS+"wordprocessingml/2006/main"
PKG = NS+"package/2006/"


def paragraph(value, size=18, bold=False):
    text = escape("".join(ch for ch in formatted(value) if ch >= " " or ch in "\n\r\t"))
    return (f'<w:p><w:r><w:rPr><w:sz w:val="{size}"/>{"<w:b/>" if bold else ""}</w:rPr>'
            f'<w:t xml:space="preserve">{text}</w:t></w:r></w:p>')


def docx(path, report, detailed=False):
    body = []
    for index,(title,section) in enumerate(blocks(report,None if detailed else 12)):
        if index == 1:
            body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        body.append(paragraph(title,40 if index==0 else 28,True))
        for item in section:
            if isinstance(item,str):
                body.append(paragraph(item))
                continue
            columns,rows = item
            if not rows:
                body.append(paragraph(MISSING))
                continue
            body.append('<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
                        '<w:tblBorders><w:bottom w:val="single" w:color="CADAE8"/>'
                        '<w:insideH w:val="single" w:color="CADAE8"/></w:tblBorders></w:tblPr>'
                        '<w:tblGrid>'+('<w:gridCol/>'*len(columns))+'</w:tblGrid>')
            for i,row in enumerate([columns,*rows]):
                body.append('<w:tr>'+('<w:trPr><w:tblHeader/></w:trPr>' if not i else '') +
                            "".join(f'<w:tc>{paragraph(value,16,not i)}</w:tc>' for value in row)+'</w:tr>')
            body.append('</w:tbl>')
    files = {}
    links = []
    if report.figures:
        body.append(paragraph("Figures from the selected analysis",28,True))
    for i,(caption,graphic) in enumerate(report.figures,1):
        image = figure_image(graphic)
        stream = QBuffer()
        stream.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(stream,"PNG")
        files[f"word/media/figure{i}.png"] = bytes(stream.data())
        links.append(f'<Relationship Id="rId{i}" Type="{NS}officeDocument/2006/relationships/image" Target="media/figure{i}.png"/>')
        body.append(f'<w:p><w:r><w:drawing><wp:inline><wp:extent cx="5524500" cy="2052000"/>'
                    f'<wp:docPr id="{i}" name="Figure {i}"/><a:graphic><a:graphicData uri="{NS}drawingml/2006/picture">'
                    f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{i}" name="Figure {i}"/><pic:cNvPicPr/></pic:nvPicPr>'
                    f'<pic:blipFill><a:blip r:embed="rId{i}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                    '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="5524500" cy="2052000"/></a:xfrm>'
                    '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic>'
                    '</wp:inline></w:drawing></w:r></w:p>')
        body.append(paragraph(f"Figure {i}. {caption}"))
    document = (f'<w:document xmlns:w="{W}" xmlns:wp="{NS}drawingml/2006/wordprocessingDrawing" '
                f'xmlns:a="{NS}drawingml/2006/main" xmlns:pic="{NS}drawingml/2006/picture" '
                f'xmlns:r="{NS}officeDocument/2006/relationships"><w:body>'+ "".join(body) +
                '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
                '<w:pgMar w:top="850" w:bottom="850" w:left="850" w:right="850"/></w:sectPr></w:body></w:document>')
    with ZipFile(path,"w",ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml",
            f'<Types xmlns="{PKG}content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="png" ContentType="image/png"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels",
            f'<Relationships xmlns="{PKG}relationships"><Relationship Id="rId1" '
            f'Type="{NS}officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml",document)
        if links:
            archive.writestr("word/_rels/document.xml.rels",
                             f'<Relationships xmlns="{PKG}relationships">{"".join(links)}</Relationships>')
        for name,payload in files.items():
            archive.writestr(name,payload)


def csv_archive(path, report):
    with ZipFile(path,"w",ZIP_DEFLATED) as archive:
        archive.writestr("README.txt",f"{report.status}\nReport {report.id}\nGenerated {report.created}\n"
                         "Each CSV includes the report ID and status. Values retain solver-derived precision.")
        for section,(_,items) in enumerate(report.sections,1):
            for index,item in enumerate(items,1):
                if not isinstance(item,Table):
                    continue
                out = StringIO(newline="")
                writer = csv.writer(out)
                writer.writerow(("Report ID","Status",*item.columns))
                for row in item.rows:
                    writer.writerow((report.id,report.status,*map(lambda v: formatted(v,exact=True),row)))
                filename = "".join(c if c.isalnum() else "_" for c in item.title).strip("_")
                archive.writestr(f"{section:02}_{index:02}_{filename}.csv",out.getvalue().encode("utf-8-sig"))


def export_report(path, report, kind, detailed=False):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent,suffix=path.suffix,delete=False) as temporary:
        temp = Path(temporary.name)
    try:
        if kind == "CSV archive":
            csv_archive(temp,report)
        else:
            {"PDF":pdf,"DOCX":docx}[kind](temp,report,detailed)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
