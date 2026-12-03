"""Interactive poster editor with independent graphics items."""
from base64 import b64encode
from copy import deepcopy
from dataclasses import replace
from functools import partial
import json
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QLineF,QRectF,QThreadPool,Qt,QTimer,QSignalBlocker
from PyQt6.QtGui import QColor,QKeySequence,QPen
from PyQt6.QtWidgets import (QAbstractItemView,QCheckBox,QColorDialog,QComboBox,QDialog,
                             QFileDialog,QFormLayout,QGraphicsItem,QGraphicsScene,QGraphicsView,
                             QHBoxLayout,QInputDialog,QLabel,QLineEdit,QListWidget,QMenu,QMessageBox,
                             QPlainTextEdit,QScrollArea,QSplitter,QToolBar,QToolButton,QVBoxLayout,QWidget)

from editors.calculation_report_workspace import Job
from editors.poster_sources import PosterSources
from rendering.poster_document import (ACCENT,HEIGHT,LINKS,NAVY,PANEL,WIDTH,Element,asset,decode,
                                       document,export,paint_element,payload,save,template)


class PosterItem(QGraphicsItem):
    def __init__(self,editor,e):
        super().__init__()
        self.editor,self.element=editor,e
        self.loaded=asset(e)
        self.resizing=False
        self.setPos(e.x,e.y)
        self.setTransformOriginPoint(e.w/2,e.h/2)
        self.setRotation(e.rotation)
        self.setVisible(e.visible)
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
                      QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable,not e.locked)

    def boundingRect(self):
        return QRectF(-3,-3,self.element.w+6,self.element.h+6)

    def paint(self,p,*_):
        paint_element(p,self.element,self.loaded)
        if self.isSelected():
            p.setPen(QPen(QColor(ACCENT),.7))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(0,0,self.element.w,self.element.h))
            if not self.element.locked:
                p.setBrush(QColor(ACCENT))
                p.drawRect(QRectF(self.element.w-4,self.element.h-4,7,7))

    def mousePressEvent(self,event):
        self.editor.before_drag=self.editor.state()
        p=event.pos()
        self.resizing=(self.isSelected() and not self.element.locked and
                       abs(p.x()-self.element.w)<8 and abs(p.y()-self.element.h)<8)
        if self.resizing:
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if not self.resizing:
            super().mouseMoveEvent(event)
            if self.isSelected() and not self.element.locked:
                self.editor.guides_for(self)
            return
        self.prepareGeometryChange()
        self.element.w=max(8,round(event.pos().x()))
        self.element.h=max(8,round(event.pos().y()))
        self.update()

    def mouseReleaseEvent(self,event):
        if not self.resizing:
            super().mouseReleaseEvent(event)
        self.resizing=False
        self.setTransformOriginPoint(self.element.w/2,self.element.h/2)
        for guide in self.editor.guides:
            guide.hide()
        if self.editor.before_drag is not None:
            for item in self.editor.items.values():
                x,y=item.pos().x(),item.pos().y()
                item.element.x,item.element.y=round(x),round(y)
                item.setPos(item.element.x,item.element.y)
            self.editor.checkpoint(self.editor.before_drag)
            self.editor.before_drag=None
            self.editor.populate_fields()

    def mouseDoubleClickEvent(self,event):
        if not self.element.locked:
            text,accepted = QInputDialog.getMultiLineText(self.editor,"Edit poster text",
                                                         self.element.name,self.element.text)
            if accepted:
                before = self.editor.state()
                self.element.text = text
                self.editor.checkpoint(before)
                self.editor.populate_fields()
                self.update()
        event.accept()


class PosterView(QGraphicsView):
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.MiddleButton:
            self.pan_origin=event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self,event):
        if getattr(self,"pan_origin",None) is not None:
            d=event.position()-self.pan_origin
            self.pan_origin=event.position()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-round(d.x()))
            self.verticalScrollBar().setValue(self.verticalScrollBar().value()-round(d.y()))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.MiddleButton:
            self.pan_origin=None
            self.unsetCursor()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self,event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            scale=1.15 if event.angleDelta().y()>0 else 1/1.15
            self.scale(scale,scale)
            event.accept()
        else:
            super().wheelEvent(event)


class PosterWorkspace(QDialog):
    def __init__(self,window):
        super().__init__(window)
        self.window=window
        self.sources=PosterSources(window)
        self.elements,self.background=template(),"#ffffff"
        self.undo_stack,self.redo_stack=[],[]
        self.before_drag=None
        self.items={}
        self.path=None
        self.export_job=None
        self.saved_selection=None
        self.setWindowTitle("A1 Landscape Final Poster")
        self.resize(1390,850)
        root=QVBoxLayout(self)
        toolbar=QToolBar()
        root.addWidget(toolbar)
        for name,callback in (("New",self.new),("Open",self.load),("Save Poster",self.save),
                              ("Export Poster",self.export),("Undo",self.undo),("Redo",self.redo)):
            action=toolbar.addAction(name,callback)
            if name in ("Undo","Redo"):
                action.setShortcut(QKeySequence(QKeySequence.StandardKey.Undo if name=="Undo" else QKeySequence.StandardKey.Redo))
        self.menu(toolbar,"Add",[(name,partial(self.add,name)) for name in (
            "Text","Heading","Image",*LINKS,"Information Panel","Legend","Divider","Shape")])
        self.menu(toolbar,"Arrange",[(name,partial(self.arrange,name)) for name in
            ("Align Left","Align Top","Distribute Horizontally","Distribute Vertically","Bring Forward","Send Backward",
             "Duplicate","Delete Selected")])
        self.menu(toolbar,"Zoom",[(name,partial(self.zoom,name)) for name in
            ("Fit Page","Actual Size","Zoom In","Zoom Out","Custom Zoom")])
        toolbar.addAction("Page color",self.page_color)
        controls=QHBoxLayout()
        root.addLayout(controls)
        controls.addWidget(QLabel("Analysis source"))
        self.run=QComboBox()
        controls.addWidget(self.run,1)
        refresh=QToolButton()
        refresh.setText("Refresh linked content")
        refresh.clicked.connect(self.refresh_links)
        controls.addWidget(refresh)
        self.status=QLabel()
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.run.currentIndexChanged.connect(self.review_status)

        split=QSplitter()
        root.addWidget(split,1)
        left=QWidget()
        ll=QVBoxLayout(left)
        ll.addWidget(QLabel("Layers"))
        self.layers=QListWidget()
        self.layers.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.layers.itemSelectionChanged.connect(self.layer_selection)
        ll.addWidget(self.layers)
        split.addWidget(left)
        self.scene=QGraphicsScene(self)
        self.scene.setSceneRect(-35,-35,WIDTH+70,HEIGHT+70)
        self.scene.selectionChanged.connect(self.scene_selection)
        self.view=PosterView(self.scene)
        self.view.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.view.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        split.addWidget(self.view)
        self.fields={}
        inspector=QWidget()
        grid=QFormLayout(inspector)
        self.name=QLineEdit()
        self.text=QPlainTextEdit()
        self.text.setFixedHeight(105)
        grid.addRow("Layer name",self.name)
        grid.addRow("Text / caption",self.text)
        for label,attr in (
            ("X (mm)","x"),("Y (mm)","y"),("Width (mm)","w"),("Height (mm)","h"),
            ("Rotation (°)","rotation"),("Font family","font"),("Text size (mm)","size"),("Line spacing","spacing"),
            ("Text color","ink"),("Fill color","fill"),("Border color","border"),("Corner radius (mm)","radius"),
            ("Padding (mm)","padding"),("Border width (mm)","border_width"),
            ("Crop X (−1 to 1)","crop_x"),("Crop Y (−1 to 1)","crop_y")):
            widget=QLineEdit()
            self.fields[attr]=widget
            if attr in ("ink","fill","border"):
                pick=QToolButton()
                pick.setText("Pick")
                pick.clicked.connect(partial(self.pick_color,widget))
                row=QHBoxLayout()
                row.addWidget(widget)
                row.addWidget(pick)
                grid.addRow(label,row)
            else:
                grid.addRow(label,widget)
        self.align=QComboBox()
        self.align.addItems(("Left","Center","Right"))
        grid.addRow("Text alignment",self.align)
        self.fit=QComboBox()
        self.fit.addItems(("Contain","Crop"))
        grid.addRow("Asset fitting",self.fit)
        self.border_style=QComboBox()
        self.border_style.addItems(("Solid","Dashed"))
        grid.addRow("Border style",self.border_style)
        self.checks={}
        for name in ("bold","italic","visible","locked","caption"):
            check=QCheckBox()
            self.checks[name]=check
            grid.addRow(name.title(),check)
        for label,func in (("Apply properties",self.apply_fields),("Replace image",self.image),
                           ("Choose drawing / diagram",self.variant),("Source details",self.source_details)):
            button=QToolButton()
            button.setText(label)
            button.clicked.connect(func)
            grid.addRow(button)
        scroll=QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inspector)
        split.addWidget(scroll)
        split.setSizes([175,960,245])
        split.setStretchFactor(1,1)
        self.timer=QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.review_status)
        self.rebuild()

    @staticmethod
    def menu(toolbar,title,commands):
        button=QToolButton()
        button.setText(title)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu=QMenu(button)
        for name,action in commands:
            menu.addAction(name,action)
        button.setMenu(menu)
        toolbar.addWidget(button)

    def open(self):
        self.update_runs()
        self.show()
        self.raise_()
        self.timer.start()
        QTimer.singleShot(0,lambda:self.zoom("Fit Page"))

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def state(self):
        return deepcopy(payload(self.elements,self.background))

    def checkpoint(self,before):
        if before!=payload(self.elements,self.background):
            self.undo_stack.append(before)
            self.undo_stack=self.undo_stack[-35:]
            self.redo_stack.clear()
            self.review_status()

    def undo(self):
        if self.undo_stack:
            self.redo_stack.append(self.state())
            self.restore(self.undo_stack.pop())

    def redo(self):
        if self.redo_stack:
            self.undo_stack.append(self.state())
            self.restore(self.redo_stack.pop())

    def restore(self,state):
        self.elements,self.background=decode(state)
        self.rebuild()

    def rebuild(self,ids=()):
        with QSignalBlocker(self.scene),QSignalBlocker(self.layers):
            self.scene.clear()
            self.items={}
            self.layers.clear()
            page=self.scene.addRect(QRectF(0,0,WIDTH,HEIGHT),QPen(QColor("#bac9d3"),.4),QColor(self.background))
            page.setZValue(-10000)
            pen=QPen(QColor(ACCENT),.4,Qt.PenStyle.DashLine)
            self.guides=[self.scene.addLine(QLineF(),pen) for _ in range(2)]
            for guide in self.guides:
                guide.setZValue(10000)
                guide.hide()
            for i,e in enumerate(self.elements):
                item=PosterItem(self,e)
                item.setZValue(i)
                self.scene.addItem(item)
                self.items[e.id]=item
                self.layers.addItem(e.name+(" [locked]" if e.locked else "")+(" [hidden]" if not e.visible else ""))
                if e.id in ids:
                    self.layers.item(i).setSelected(True)
                    if e.visible:
                        item.setSelected(True)
        self.populate_fields()
        self.review_status()

    def guides_for(self,item):
        others=[candidate for candidate in self.items.values() if candidate.isVisible() and not candidate.isSelected()]
        x,y=item.pos().x(),item.pos().y()
        xs=[candidate.pos().x() for candidate in others]
        ys=[candidate.pos().y() for candidate in others]
        gx=min(xs,key=lambda value:abs(value-x),default=x+10)
        gy=min(ys,key=lambda value:abs(value-y),default=y+10)
        self.guides[0].setLine(gx,0,gx,HEIGHT)
        self.guides[1].setLine(0,gy,WIDTH,gy)
        self.guides[0].setVisible(abs(x-gx)<2.5)
        self.guides[1].setVisible(abs(y-gy)<2.5)

    def selected(self):
        return [self.elements[i.row()] for i in self.layers.selectedIndexes()]

    def current(self):
        selection=self.selected()
        return selection[0] if len(selection)==1 else None

    def layer_selection(self):
        with QSignalBlocker(self.scene):
            ids={e.id for e in self.selected()}
            for key,item in self.items.items():
                item.setSelected(key in ids and item.element.visible)
        self.populate_fields()

    def scene_selection(self):
        if sip.isdeleted(self.layers) or sip.isdeleted(self.scene):
            return
        selected={item.element.id for item in self.scene.selectedItems() if isinstance(item,PosterItem)}
        with QSignalBlocker(self.layers):
            for i,e in enumerate(self.elements):
                self.layers.item(i).setSelected(e.id in selected)
        self.populate_fields()

    def populate_fields(self):
        e=self.current()
        if not e:
            self.name.clear()
            self.text.clear()
            for widget in self.fields.values():
                widget.clear()
            return
        self.name.setText(e.name)
        self.text.setPlainText(e.text)
        for attr,widget in self.fields.items():
            widget.setText(str(getattr(e,attr)))
        self.align.setCurrentText(e.alignment)
        self.fit.setCurrentText(e.fit)
        self.border_style.setCurrentText(e.border_style)
        for attr,check in self.checks.items():
            check.setChecked(getattr(e,attr))

    def apply_fields(self):
        e=self.current()
        if not e:
            return
        if e.locked:
            if not self.checks["locked"].isChecked():
                before=self.state()
                e.locked=False
                self.checkpoint(before)
                self.rebuild([e.id])
            return
        before=self.state()
        values={}
        try:
            for attr,field in self.fields.items():
                val=field.text()
                original=getattr(e,attr)
                values[attr]=val if isinstance(original,str) else float(val)
            for attr in ("ink","fill","border"):
                if not QColor(values[attr]).isValid():
                    raise ValueError("Use valid colors, such as #142d44 or #00000000.")
            proposed=replace(e,**values,name=self.name.text() or e.name,text=self.text.toPlainText(),
                             alignment=self.align.currentText(),fit=self.fit.currentText(),border_style=self.border_style.currentText(),
                             **{key:box.isChecked() for key,box in self.checks.items()})
            decode(payload([proposed],self.background))
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.elements[self.elements.index(e)]=proposed
        self.checkpoint(before)
        self.rebuild([e.id])

    def pick_color(self,field,*_):
        value=QColorDialog.getColor(QColor(field.text()),self,"Poster color",QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if value.isValid():
            field.setText(value.name(QColor.NameFormat.HexArgb))

    def page_color(self):
        value=QColorDialog.getColor(QColor(self.background),self,"Poster background")
        if value.isValid():
            old=self.state()
            self.background=value.name()
            self.checkpoint(old)
            self.rebuild()

    def image(self):
        e=self.current()
        if not e or e.locked:
            return
        filename,_=QFileDialog.getOpenFileName(self,"Replace poster asset","","Images (*.png *.jpg *.jpeg *.webp *.svg)")
        if not filename:
            return
        try:
            raw=Path(filename).read_bytes()
            candidate=replace(e,data=b64encode(raw).decode("ascii"),
                source={"format":"svg" if Path(filename).suffix.lower()==".svg" else "raster","file":str(filename)})
            preview=asset(candidate)
            if (hasattr(preview,"isValid") and not preview.isValid()) or (hasattr(preview,"isNull") and preview.isNull()):
                raise ValueError("This image cannot be read.")
        except (OSError,ValueError) as error:
            self.status.setText(str(error))
            return
        before=self.state()
        self.elements[self.elements.index(e)]=candidate
        self.checkpoint(before)
        self.rebuild([e.id])

    def add(self,name):
        before=self.state()
        kind="Linked" if name in LINKS else "Panel" if name=="Information Panel" else name
        center=self.view.mapToScene(self.view.viewport().rect().center())
        e=Element(name,kind,min(WIDTH-175,max(12,center.x()-82)),
                  min(HEIGHT-70,max(12,center.y()-30)),165,58,
                  text="" if kind in ("Image","Shape","Divider","Linked") else name,
                  fill=PANEL if kind in ("Panel","Shape") else "#00000000",option=name if name in LINKS else "")
        self.elements.append(e)
        self.checkpoint(before)
        self.rebuild([e.id])
        if kind=="Image":
            self.image()

    def arrange(self,operation):
        selection=self.selected()
        if not selection:
            return
        unlocked=[e for e in selection if not e.locked]
        if not unlocked:
            return
        before=self.state()
        ids=[e.id for e in unlocked]
        if operation=="Delete Selected":
            self.elements=[e for e in self.elements if e.id not in ids]
        elif operation=="Duplicate":
            for e in unlocked:
                from uuid import uuid4
                copy=replace(e,id=uuid4().hex,x=e.x+5,y=e.y+5,name=e.name+" copy")
                self.elements.append(copy)
        elif operation in ("Bring Forward","Send Backward"):
            for e in unlocked:
                i=self.elements.index(e)
                j=min(len(self.elements)-1,i+1) if operation=="Bring Forward" else max(0,i-1)
                self.elements[i],self.elements[j]=self.elements[j],self.elements[i]
        elif operation.startswith("Align"):
            attr="x" if operation=="Align Left" else "y"
            val=min(getattr(e,attr) for e in unlocked)
            for e in unlocked:
                setattr(e,attr,val)
        else:
            attr="x" if operation.endswith("Horizontally") else "y"
            order=sorted(unlocked,key=lambda e:getattr(e,attr))
            if len(order)>2:
                first,last=getattr(order[0],attr),getattr(order[-1],attr)
                for i,e in enumerate(order[1:-1],1):
                    setattr(e,attr,first+i*(last-first)/(len(order)-1))
        self.checkpoint(before)
        self.rebuild(ids)

    def zoom(self,mode):
        if mode=="Fit Page":
            self.view.fitInView(QRectF(-8,-8,WIDTH+16,HEIGHT+16),Qt.AspectRatioMode.KeepAspectRatio)
        elif mode=="Actual Size":
            self.view.resetTransform()
            factor=self.logicalDpiX()/25.4
            self.view.scale(factor,factor)
        elif mode in ("Zoom In","Zoom Out"):
            scale=1.2 if mode=="Zoom In" else 1/1.2
            self.view.scale(scale,scale)
        else:
            val,ok=QInputDialog.getDouble(self,"Custom poster zoom","Percent of actual size",100,5,400,1)
            if ok:
                self.view.resetTransform()
                scale=val/100*self.logicalDpiX()/25.4
                self.view.scale(scale,scale)

    def update_runs(self):
        panel=self.window.load_assignment
        old=self.run.currentData() or self.saved_selection or panel.selection.currentData()
        with QSignalBlocker(self.run):
            self.run.clear()
            self.run.addItem("Model only",None)
            for i in range(panel.selection.count()):
                key=panel.selection.itemData(i)
                if key:
                    self.run.addItem(panel.selection.itemText(i),key)
                    if key==old:
                        self.run.setCurrentIndex(self.run.count()-1)

    def variant(self):
        e=self.current()
        if not e or e.locked:
            return
        try:
            if e.option in ("Plan Drawing","Elevation Drawing","Section Drawing"):
                package,_=self.sources.sheets(self.sources.source()["fingerprint"])
                choices=self.sources.drawing_choices(package,e.option)
                options=[f"{s.number} · {s.title}" for s in choices]
            elif e.option.endswith("Render"):
                options=["Poster isometric","Saved solid camera"]
            else:
                options={"Shear Diagram":["Vy","Vz"],"Moment Diagram":["My","Mz"]}.get(e.option,[])
            if not options:
                self.status.setText("No alternative source views are available for this item.")
                return
            chosen,ok=QInputDialog.getItem(self,"Select poster source","Drawing or force component",options,0,False)
            if ok:
                before=self.state()
                e.variant=chosen.split(" · ",1)[0]
                self.checkpoint(before)
                self.refresh_links(only={e.id})
        except (OSError,ValueError,RuntimeError) as error:
            self.status.setText(str(error))

    def source_details(self):
        e=self.current()
        if e:
            message=json.dumps({k:v for k,v in e.source.items() if k!="generated_text"},indent=2,ensure_ascii=False)
            QMessageBox.information(self,"Poster source",message if e.source else "This element is manually editable.")

    def refresh_links(self,_checked=False,only=None):
        before=self.state()
        key=self.run.currentData()
        source=self.sources.source(key)
        errors=[]
        links=[e for e in self.elements if e.kind=="Linked" and not e.locked and (only is None or e.id in only)]
        requested={(e.option,e.variant) for e in links if e.option.endswith("Render")}
        renders={}
        try:
            if requested:
                renders=self.sources.capture_renders(requested)
        except (OSError,ValueError,RuntimeError) as error:
            errors.append(str(error))
        for e in links:
            old=e.data
            try:
                self.sources.refresh(e,key,source,renders)
            except (KeyError,OSError,ValueError,RuntimeError,StopIteration) as error:
                e.data=old
                errors.append(f"{e.name}: {error}")
        self.checkpoint(before)
        self.rebuild([e.id for e in self.selected()])
        if errors:
            self.status.setText(" · ".join(dict.fromkeys(errors))[:600])

    def issues(self):
        current=self.sources.source()
        warnings=[]
        shown=[e for e in self.elements if e.visible]
        stale=any(self.sources.stale(e,self.run.currentData(),current) for e in shown)
        if stale:
            warnings.append("Some poster elements are linked to an older model or analysis run.")
        if any("[" in e.text and "]" in e.text for e in shown):
            warnings.append("Replace remaining title, team, project or findings placeholders.")
        for name in ("Architectural Render","Structural Render","Plan Drawing","Elevation Drawing",
                     "Loads + Method","Deformed Shape","Validation Evidence"):
            if not any(e.option==name and (e.data or e.source.get("generated_text")) for e in shown):
                warnings.append(f"{name} is missing")
        for e in shown:
            item=self.items[e.id]
            bounds=item.mapRectToScene(QRectF(0,0,e.w,e.h))
            if not QRectF(0,0,WIDTH,HEIGHT).contains(bounds):
                warnings.append(f"{e.name} extends outside the page")
            text="\n".join(filter(None,(e.source.get("generated_text"),e.text)))
            if text and not e.data:
                doc=document(replace(e,text=text),e.w-2*min(e.padding,e.w/3,e.h/3))
                if doc.size().height()/10>e.h-2*min(e.padding,e.w/3,e.h/3):
                    warnings.append(f"{e.name} text overflows")
                if e.size<3:
                    warnings.append(f"{e.name} text is smaller than 3 mm")
        overlap = []
        candidates = [(e,self.items[e.id].mapRectToScene(QRectF(0,0,e.w,e.h))) for e in shown
                      if e.kind not in ("Panel","Shape","Divider")]
        for i,(a,ra) in enumerate(candidates):
            for b,rb in candidates[i+1:]:
                r = ra.intersected(rb)
                if r.width()>3 and r.height()>3:
                    overlap.append(f"{a.name} overlaps {b.name}")
        return warnings+overlap[:8],stale

    def review_status(self,*_):
        if not self.items:
            return
        source=self.sources.source()
        if any(self.sources.stale(e,self.run.currentData(),source) for e in self.elements if e.visible):
            self.status.setText("Some poster elements are linked to an older model or analysis run.")
        else:
            self.status.setText(f"A1 landscape · 841 × 594 mm · {len(self.elements)} layers. Drag to move. Ctrl+wheel to zoom. Middle-drag to pan.")

    def new(self):
        old=self.state()
        self.elements,self.background=template(),"#ffffff"
        self.path=None
        self.checkpoint(old)
        self.rebuild()
        self.zoom("Fit Page")

    def save(self):
        path,_=QFileDialog.getSaveFileName(self,"Save editable poster",str(self.path or "Final-Poster.a1poster"),"A1 poster (*.a1poster)")
        if not path:
            return
        try:
            path=Path(path).with_suffix(".a1poster")
            data=self.state()
            key=self.run.currentData()
            data["selected_run"]=list(key) if key else None
            from rendering.poster_document import atomic_write
            atomic_write(path,lambda p:p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8"))
            self.path=path
            self.status.setText(f"Saved {path}")
        except OSError as error:
            self.status.setText(str(error))

    def load(self):
        name,_=QFileDialog.getOpenFileName(self,"Open editable poster","","A1 poster (*.a1poster)")
        if not name:
            return
        try:
            path=Path(name)
            data=json.loads(path.read_text(encoding="utf-8"))
            self.restore(data)
            self.saved_selection=tuple(data["selected_run"]) if data.get("selected_run") else None
            self.run.setCurrentIndex(0)
            self.update_runs()
            self.path=path
            self.undo_stack.clear()
            self.redo_stack.clear()
        except (OSError,ValueError,TypeError,KeyError) as error:
            QMessageBox.warning(self,"Open poster",str(error))

    def export(self):
        if self.export_job is not None:
            return
        warnings,stale=self.issues()
        notice=""
        if warnings:
            answer=QMessageBox.question(self,"Poster preflight","\n".join("• "+w for w in warnings[:18])+
                                        "\n\nExport with an incomplete or outdated content notice?")
            if answer!=QMessageBox.StandardButton.Yes:
                return
            notice="REVIEW REQUIRED — "+("OUTDATED LINKED CONTENT" if stale else "INCOMPLETE POSTER CONTENT")
        name,kind=QFileDialog.getSaveFileName(self,"Export A1 poster","Final-Poster.pdf","A1 vector PDF (*.pdf);;Print PNG (*.png)")
        if not name:
            return
        suffix=".png" if "PNG" in kind else ".pdf"
        dpi=300
        if suffix==".png":
            dpi,ok=QInputDialog.getInt(self,"PNG resolution","DPI",300,72,400)
            if not ok:
                return
        path=Path(name).with_suffix(suffix)
        elements,background=decode(self.state())
        self.export_job=Job(lambda:export(path,elements,background,dpi,notice) or path)
        self.export_job.completion.finished.connect(self.export_finished)
        self.status.setText(f"Exporting {path.name}…")
        QThreadPool.globalInstance().start(self.export_job)

    def export_finished(self,path,error):
        self.export_job=None
        if error:
            QMessageBox.warning(self,"Export poster",error)
        else:
            self.status.setText(f"Exported {path}")
