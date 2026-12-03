"""Minimal dependency-free VECTOR PDF writer (lines, polylines, rectangles, circles, text) for drawing sheets / reports."""
from __future__ import annotations

import zlib

A3 = (1190.55, 841.89)           # points, landscape
A1 = (2383.94, 1683.78)


def _esc(s):
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class Page:
    def __init__(self, w, h):
        self.w, self.h, self.ops = w, h, []

    @staticmethod
    def _c(c):
        return f"{c[0]:.3f} {c[1]:.3f} {c[2]:.3f}"

    def line(self, x1, y1, x2, y2, width=0.5, color=(0, 0, 0), dash=None):
        d = f"[{dash[0]} {dash[1]}] 0 d " if dash else "[] 0 d "
        self.ops.append(f"q {d}{width:.3f} w {self._c(color)} RG {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q")

    def polyline(self, pts, width=0.5, color=(0, 0, 0), close=False):
        if len(pts) < 2:
            return
        s = f"{pts[0][0]:.2f} {pts[0][1]:.2f} m " + " ".join(f"{x:.2f} {y:.2f} l" for x, y in pts[1:])
        self.ops.append(f"q {width:.3f} w {self._c(color)} RG {s} {'h ' if close else ''}S Q")

    def rect(self, x, y, w, h, stroke=(0, 0, 0), fill=None, width=0.5):
        op = "B" if fill else "S"
        f = f"{self._c(fill)} rg " if fill else ""
        self.ops.append(f"q {width:.3f} w {self._c(stroke)} RG {f}{x:.2f} {y:.2f} {w:.2f} {h:.2f} re {op} Q")

    def circle(self, x, y, r, stroke=(0, 0, 0), fill=None, width=0.5):
        k = 0.5523 * r
        p = (f"{x + r:.2f} {y:.2f} m {x + r:.2f} {y + k:.2f} {x + k:.2f} {y + r:.2f} {x:.2f} {y + r:.2f} c "
             f"{x - k:.2f} {y + r:.2f} {x - r:.2f} {y + k:.2f} {x - r:.2f} {y:.2f} c "
             f"{x - r:.2f} {y - k:.2f} {x - k:.2f} {y - r:.2f} {x:.2f} {y - r:.2f} c "
             f"{x + k:.2f} {y - r:.2f} {x + r:.2f} {y - k:.2f} {x + r:.2f} {y:.2f} c h")
        f = f"{self._c(fill)} rg " if fill else ""
        self.ops.append(f"q {width:.3f} w {self._c(stroke)} RG {f}{p} {'B' if fill else 'S'} Q")

    def text(self, x, y, s, size=8, bold=False, color=(0, 0, 0), anchor="l", rotate=0):
        s = str(s).encode("latin-1", "replace").decode("latin-1")
        w = 0.5 * size * len(s)
        if anchor == "c":
            x -= w / 2
        elif anchor == "r":
            x -= w
        font = "F2" if bold else "F1"
        if rotate:
            import math
            c, sn = math.cos(math.radians(rotate)), math.sin(math.radians(rotate))
            tm = f"{c:.4f} {sn:.4f} {-sn:.4f} {c:.4f} {x:.2f} {y:.2f} Tm"
        else:
            tm = f"1 0 0 1 {x:.2f} {y:.2f} Tm"
        self.ops.append(f"BT /{font} {size} Tf {self._c(color)} rg {tm} ({_esc(s)}) Tj ET")


class Pdf:
    def __init__(self, title="document"):
        self.pages: list[Page] = []
        self.title = title

    def add_page(self, size=A3):
        p = Page(*size)
        self.pages.append(p)
        return p

    def save(self, path):
        objs = []                                           # 1 catalog, 2 pages, 3 F1, 4 F2, then page+content pairs

        def add(b):
            objs.append(b)
            return len(objs)

        add(b"")                                            # placeholder catalog
        add(b"")                                            # placeholder pages
        add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        kids = []
        for pg in self.pages:
            content = zlib.compress("\n".join(pg.ops).encode("latin-1", "replace"))
            cid = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(content) + content + b"\nendstream")
            pid = add(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pg.w:.2f} {pg.h:.2f}] /Contents {cid} 0 R "
                      f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> >>".encode())
            kids.append(pid)
        objs[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
        out = bytearray(b"%PDF-1.4\n")
        offs = []
        for i, b in enumerate(objs, 1):
            offs.append(len(out))
            out += f"{i} 0 obj\n".encode() + b + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
        for o in offs:
            out += f"{o:010d} 00000 n \n".encode()
        out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        with open(path, "wb") as f:
            f.write(out)
        return path
