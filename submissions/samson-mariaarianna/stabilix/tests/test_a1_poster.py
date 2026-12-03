import json
from pathlib import Path
import re
from struct import unpack
from tempfile import TemporaryDirectory
import unittest

from PyQt6.QtGui import QImageReader
from PyQt6.QtWidgets import QApplication

from rendering.poster_document import Element,decode,export,save,template


class PosterDocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_editable_document_round_trip(self):
        elements = template()
        title = next(e for e in elements if e.name == "Project title")
        title.text = "Bridge design study"
        title.x, title.w, title.bold = 36., 520., False
        title.font = "Arial"
        title.ink = "#beedeb"
        with TemporaryDirectory() as temp:
            path = Path(temp)/"project.a1poster"
            save(path,elements,"#ffffff")
            read, background = decode(json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(read,elements)
        self.assertEqual(background,"#ffffff")

    def test_physical_pdf_and_300dpi_png(self):
        layers = [Element("Title","Heading",15,15,700,38,text="Traceable technical data",size=16,bold=True),
                  Element("Divider","Divider",15,60,650,5)]
        with TemporaryDirectory() as temp:
            path = Path(temp)/"print.pdf"
            export(path,layers,"#ffffff")
            data = path.read_bytes()
            media = re.search(rb"/MediaBox\s*\[0 0 (\d+(?:\.\d+)?) (\d+(?:\.\d+)?)\]",data)
            self.assertIsNotNone(media)
            self.assertAlmostEqual(float(media[1]),841*72/25.4,delta=1)
            self.assertAlmostEqual(float(media[2]),594*72/25.4,delta=1)
            self.assertIn(b"/Font",data)
            self.assertNotIn(b"/Subtype /Image",data)
            png = Path(temp)/"print.png"
            export(png,layers,"#ffffff",300)
            size = QImageReader(str(png)).size()
            self.assertEqual((size.width(),size.height()),(9933,7016))
            contents = png.read_bytes()
            offset = contents.index(b"pHYs") + 4
            self.assertEqual(unpack(">IIB",contents[offset:offset+9]),(11811,11811,1))


if __name__ == "__main__":
    unittest.main()
