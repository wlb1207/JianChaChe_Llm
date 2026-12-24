"""Native Origin Automation. All graph objects, curves and exports live in Origin."""
from contextlib import contextmanager
import gc
from importlib.metadata import version
from pathlib import Path
import tempfile
import time

from .data_prep import require

NAVY = (31, 78, 121)
CORAL = (214, 69, 61)
AMBER = (232, 155, 45)
SAGE = (42, 140, 110)
PLUM = (122, 81, 149)
GRAY = (140, 150, 160)
GOLD = (242, 183, 5)
INK = (26, 26, 26)
RULE = (74, 78, 84)


def rgb(c):
    return "color(%d,%d,%d)" % c


def staging():
    root = tempfile.gettempdir()
    return Path(tempfile.mkdtemp(prefix="origin_step3_", dir=root if root.isascii() else "E:\\"))


def processes():
    import psutil
    return {p.pid for p in psutil.process_iter(["name"]) if p.info["name"].lower() == "origin64.exe"}


@contextmanager
def origin(info):
    import psutil
    import win32com.client
    require(version("pywin32") == "312", "pywin32 312 required")
    before = processes()
    # Application is multi-instance. Avoid attaching to an interactive SI session.
    prog = "Origin.Application" if before else "Origin.ApplicationSI"
    app = win32com.client.DispatchEx(prog)
    owned = set()
    try:
        app.Visible = 1
        ver = app.LTVar("@V")
        owned = processes() - before
        require(len(owned) == 1 and 10.1 <= ver < 10.11, "Origin 2024 SR1 process")
        exe = Path(psutil.Process(next(iter(owned))).exe()).resolve()
        require(exe.samefile(r"E:\Origin2024\Origin2024SR1\Origin64.exe"), "unexpected Origin server")
        info.update(version=ver, executable=str(exe), pid=next(iter(owned)),
                    progid=prog, visible=1, pywin32=version("pywin32"))
        yield app
    finally:
        app.Exit()
        gc.collect()
        for _ in range(150):
            if not (processes() & owned):
                break
            time.sleep(.2)
        info["remaining"] = sorted(processes() & owned)
        require(not info["remaining"], "Origin did not exit")


class Graph:
    """One graph and one workbook. Physical positions use 1/200 inch, top down."""
    def __init__(self, app, n):
        self.app, self.name = app, f"Fig{n}"
        self.book = f"Data{n}"
        self.sheet = f"[{self.book}]Sheet1"
        self.col = self.layer = self.labels = 0
        self.datasets = []
        self.visibility = []
        self.legends = []
        self.panels = []
        self.run(f"newbook name:={self.book} option:=lsname;")
        self.run(f"win -t plot Origin {self.name};")
        self.run("page.kar=0;page.width=6.4*page.resx;page.height=3.2*page.resy;")
        require(app.LTStr("%H") == self.name, "graph name")

    def run(self, script):
        require(self.app.Execute(script), "Origin failed " + script)

    def panel(self, rect, x, y, right=False, inset=False, custom=False, hidden=False):
        self.layer += 1
        if self.layer > 1:
            self.run("layer -n;")
        self.rect, self.x, self.y = rect, x, y
        self.right, self.inset, self.custom = right, inset, custom
        self.panels.append(dict(rect=list(rect), x=list(x), y=list(y), right=right, inset=inset, hidden=hidden))
        self.hidden = hidden
        self.plot = 0
        self.run(f"page.active={self.layer};layer.unit=1;layer.left={rect[0]/12.8};"
                 f"layer.top={rect[1]/6.4};layer.width={rect[2]/12.8};"
                 f"layer.height={rect[3]/6.4};layer.factor=1;layer.color=0;")

    def series(self, name, x, y, color, kind=202, marker=2, size=5, width=1.8,
               dash=0, colors=None, error=None):
        # Use typed COM arrays to avoid locale-dependent CSV conversion.
        rows = list(zip(x, y, *([error] if error is not None else []), strict=True))
        rows = [list(map(float, r)) for r in rows]
        i = self.col + 1
        self.col += len(rows[0])
        self.datasets.append((name, i, rows))
        require(self.app.PutWorksheet(self.sheet, rows, 0, i-1), name)
        self.plot += 1
        columns = f"{i},{i+1}" + (f",{i+2}" if error is not None else "")
        self.run(f"plotxy iy:={self.sheet}!({columns}) plot:={kind} ogl:={self.layer};")
        self.run(f"page.active={self.layer};layer.plot={self.plot};")
        if kind == 203:
            self.run(f"set %C -pfb {rgb(color)};set %C -pbc {rgb(INK)};")
            for j, c in enumerate(colors or (), 1):
                if c != color:
                    self.run(f"set %C {j} -pfb {rgb(c)};")
        else:
            self.run(f"set %C -c {rgb(color)};set %C -w {round(500*width)};set %C -d {dash};")
            if kind in (201, 202):
                self.run(f"set %C -k {marker};set %C -z {size};")
        if error is not None:
            self.plot += 1

    def line(self, name, value, color=RULE):
        self.series(name, self.x[:2], [value]*2, color, 200, width=1.15, dash=1)

    def axes(self):
        self.run("label -r legend;label -r XB;label -r YL;label -r YR;label -r XT;")
        for axis, (lo, hi, step) in zip("xy", (self.x, self.y)):
            a = "layer." + axis
            side = (0 if axis == "x" else 2) if self.right else (3 if self.inset else 1)
            if self.hidden:
                side = 0
            show = (0 if axis == "x" and self.custom else min(side, 1))
            if self.right:
                show = side
            self.run(f"{a}.from={lo};{a}.to={hi};{a}.inc={step};{a}.minorTicks=0;"
                     f"{a}.showAxes={side};{a}.showLabels={show};"
                     f"{a}.color={rgb(INK)};{a}.thickness={.75 if self.inset else 1.2};"
                     f"{a}.ticks={0 if self.custom and axis=='x' else 1};{a}2.ticks=1;"
                     f"{a}2.color={rgb(INK)};{a}2.thickness={.75 if self.inset else 1.2};"
                     f"{a}.label.font=font(Times New Roman);{a}.label.pt=9;"
                     f"{a}2.label.font=font(Times New Roman);{a}2.label.pt=9;")
            self.visibility.append((self.layer, a, side, show))
        self.run("layer.tickl=3;")

    def px(self, x):
        return self.rect[0]+self.rect[2]*(x-self.x[0])/(self.x[1]-self.x[0])

    def py(self, y):
        return self.rect[1]+self.rect[3]*(self.y[1]-y)/(self.y[1]-self.y[0])

    def coordinates(self, x, y):
        left, top, w, h = self.rect
        xx = self.x[0]+(x-left)/w*(self.x[1]-self.x[0])
        yy = self.y[1]-(y-top)/h*(self.y[1]-self.y[0])
        return f"{xx:.10f}", f"{yy:.10f}"

    def segment(self, x1, y1, x2, y2, color=RULE, width=.8, dash=0):
        """Editable LabTalk annotation, independent of the worksheet plots."""
        self.labels += 1
        obj = f"Stroke{self.labels}"
        points = ",".join((*self.coordinates(x1, y1), *self.coordinates(x2, y2)))
        self.run(f"draw -n {obj} -w {width} -d {dash} -l {{{points}}};{obj}.color={rgb(color)};")

    def legend(self, box, rows, size=8):
        """Each row gives (sample center relative to box, label, RGB, sample type)."""
        x, y, w, h = box
        l, t, width, height = self.rect
        require(x > l+5 and y > t+5 and x+w < l+width-5 and y+h < t+height-5,
                self.name+" legend outside axes")
        self.legends.append(dict(layer=self.layer, box=list(box), rows=rows, size=size))

    def key(self, x, y, color, style):
        if style == "rule":
            for dx in (-19, 4):
                self.segment(x+dx, y, x+dx+15, y, color, 1.15)
        elif style == "bar":
            self.text(x, y, "■", 8.2, color)
        else:
            shape = style[-1]
            self.text(x, y-1 if shape == "●" else y, shape,
                      {"●": 11, "▲": 8, "▼": 8, "◆": 7, "■": 6.1}[shape], color)
            if style.startswith("line"):
                self.segment(x-19, y, x+19, y, color, 1.7)
            elif style.startswith("dash"):
                for side in (-1, 1):
                    self.segment(x+side*10, y, x+side*20, y, color, 1.6)

    def draw_legends(self):
        for i, spec in enumerate(self.legends, 1):
            layer = spec["layer"]
            self.run(f"page.active={layer};")
            config = self.panels[layer-1]
            self.rect, self.x, self.y = config["rect"], config["x"], config["y"]
            x, y, w, h = spec["box"]
            rows = spec["rows"]
            aligned = all(len(row) == 1 for row in rows) and any(row[0][-1] == "rule" for row in rows)
            for j, row in enumerate(rows):
                cy = y+5+(j+.5)*(h-10)/len(rows)
                for offset, label, color, style in row:
                    self.key(x+offset, cy, color, style)
                    gap = 28 if style.startswith(("dash", "line", "rule")) else (23 if aligned else 18)
                    self.text(x+offset+gap, cy, label, spec["size"], left_align=True)
            # Origin inserts new drawing objects behind earlier objects.
            # Add the opaque rectangle last, so the entries stay in front.
            obj = f"LegendBox{i}"
            cx, cy = self.coordinates(x+w/2, y+h/2)
            dx = w*(self.x[1]-self.x[0])/self.rect[2]
            dy = h*(self.y[1]-self.y[0])/self.rect[3]
            self.run(f"draw -n {obj} -w 0.75 -b;{obj}.dx={dx:.10f};{obj}.dy={dy:.10f};"
                     f"{obj}.x={cx};{obj}.y={cy};{obj}.color={rgb(INK)};"
                     f"{obj}.fillColor=color(255,255,255);{obj}.transparency=0;{obj}.lineWidth=.75;")
        self.run("page.active=1;")

    def text(self, x, y, text, size=8.5, color=INK, angle=0, left_align=False, math=False):
        self.labels += 1
        obj = f"Note{self.labels}"
        xx, yy = self.coordinates(x, y)
        # The local text renderer overlines plain labels. Native equation text
        # remains editable and keeps CJK glyphs in the installed Song face.
        body = text if math else r"\text{"+text+"}"
        value = rf"\q({body})"
        self.run(f"label -n {obj} {value};{obj}.background=0;{obj}.font=font(Times New Roman);"
                 f"{obj}.fsize={size};{obj}.color={rgb(color)};{obj}.rotate={angle};"
                 f"{obj}.x={xx};{obj}.y={yy};")

        if left_align:
            self.run(f"{obj}.x={xx}+{obj}.dx/2;")

    def xtick(self, x):
        bottom = self.rect[1]+self.rect[3]
        self.segment(x, bottom, x, bottom-8, INK, 1.2)

    def caption(self, center, caption, title=None, math=False):
        if title:
            self.text(center, 545, title, 9.5, math=math)
        self.text(center, 604, caption, 10)

    def raster(self, directory, stem):
        require(str(directory).isascii(), "ASCII staging required")
        self.run(f'expGraph type:=png path:="{directory}" filename:="{stem}" overwrite:=replace '
                 'tr1.unit:=2 tr1.width:=3840 tr2.png.dotsperinch:=600;')

    def finish(self, tables, stage=None):
        self.run(f"win -a {self.book};")
        for name, col, rows in self.datasets:
            for j, suffix in enumerate(("X", "Y", "SEM")[:len(rows[0])]):
                self.run(f'wks.col{col+j}.lname$="{name} {suffix}";')
        self.tables = {key: value for key, value in tables.items() if key.startswith(self.name)}
        for key, table in self.tables.items():
            self.run(f"newsheet name:={key};")
            require(self.app.PutWorksheet(f"[{self.book}]{key}", table[1:], 0, 0), key)
            for j, field in enumerate(table[0], 1):
                self.run(f'wks.col{j}.lname$="{field}";')
        self.run(f"win -a {self.name};page.active=1;")
        self.run("doc -uw;")
        self.restore_axes()
        if stage:
            self.raster(stage, self.name+"_bare")
        self.draw_legends()
        self.restore_axes()
        require(self.app.LTVar("page.nlayers") == self.layer, "layer count")

    def restore_axes(self):
        # Setting worksheet column metadata can reset secondary axis visibility.
        self.run("page.active=1;")
        for _ in range(5):
            for layer, axis, side, labels in self.visibility:
                a = axis.replace("layer", f"layer{layer}")
                self.run(f"{a}.showAxes={side};{a}.showLabels={labels};")
            time.sleep(.3)
            if self.axis_check():
                return
        raise RuntimeError("unstable axis visibility")

    def axis_check(self):
        for layer, axis, side, labels in self.visibility:
            a = axis.replace("layer", f"layer{layer}")
            if self.app.LTVar(a+".showAxes") != side or self.app.LTVar(a+".showLabels") != labels:
                return False
        return True

    def export(self, directory, stem, preview=False):
        require(str(directory).isascii(), "ASCII staging required")
        self.raster(directory, stem)
        self.run(f'expGraph type:=emf path:="{directory}" filename:="{stem}" overwrite:=replace;')
        require(self.axis_check(), "axis changed during export")
        if preview:
            self.run(f'expGraph type:=png path:="{directory}" filename:="{self.name}" overwrite:=replace '
                     'tr1.unit:=2 tr1.width:=1280 tr2.png.dotsperinch:=200;')
