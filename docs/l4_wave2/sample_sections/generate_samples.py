"""Rebuild the two deterministic vector sheets with ReportLab. No CAD or solver dependency."""
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).resolve().parent
INK, BLUE, TEAL, AMBER = "#183348", "#175A87", "#007B74", "#B6541F"
RULE, NOTE, SOLID, WHITE = "#9EB4C2", "#496579", "#DEEBF1", "#FFFFFF"
FONT = "SectionSans"


def sheet(box):
    width, depth = (32000, 3680) if box else (28000, 3200)
    rails = [-6000, 0, 6000] if box else [-5600, 5600]
    name = "sample_box_girder_32m.pdf" if box else "sample_five_rib_t_beam_28m.pdf"
    title = "斜腹板单箱双室箱梁" if box else "五肋 T 梁与梁下管廊"
    ref = "01" if box else "02"
    c = Canvas(str(HERE / name), pagesize=(1080, 540), invariant=1, pageCompression=1)
    c.setTitle(title + "  |  桥梁横断面")
    c.setAuthor("Bridge section study")
    c.setLineJoin(1)

    def label(x, y, text, size=11, color=INK, align="left"):
        c.setFillColor(HexColor(color))
        c.setFont(FONT, size)
        {"left": c.drawString, "mid": c.drawCentredString, "right": c.drawRightString}[align](x, y, text)

    def line(x, y, u, v, color=RULE, w=.65):
        c.setStrokeColor(HexColor(color))
        c.setLineWidth(w)
        c.line(x, y, u, v)

    def tick(x, y, color=BLUE):
        line(x-2.5, y-4, x+2.5, y+4, color, 1.3)

    def dim(x, u, y, base, text, color=BLUE):
        for a in (x, u):
            line(a, base, a, y + (7 if y > base else -7))
            tick(a, y, color)
        line(x-5, y, u+5, y, color, .8)
        label((x+u)/2, y+7, text, 11, color, "mid")

    def xy(x, y):
        return 540 + x/40, 242 + y/40

    def poly(points, fill=SOLID, stroke=INK, w=1.5):
        p = c.beginPath()
        p.moveTo(*xy(*points[0]))
        for point in points[1:]:
            p.lineTo(*xy(*point))
        p.close()
        c.setFillColor(HexColor(fill))
        c.setStrokeColor(HexColor(stroke))
        c.setLineWidth(w)
        c.drawPath(p, fill=1, stroke=1)

    # Closed sheet border, captions and dimensions are independent of the section.
    c.setStrokeColor(HexColor(RULE))
    c.setLineWidth(.8)
    c.rect(18, 18, 1044, 504)
    line(42, 438, 1038, 438, INK, .9)
    line(42, 438, 165, 438, TEAL, 2.6)
    label(42, 496, "桥梁检查车    /    断面导入样图", 10, TEAL)
    label(42, 457, title, 24)
    label(1038, 490, "横断面    A – A", 13, INK, "right")
    label(1038, 461, f"SECTION    {ref}    /    02", 11, NOTE, "right")
    left, bottom = xy(-width/2, 0)
    right, top = xy(width/2, depth)
    dim(left, right, 389, top+5, f"桥宽  {width} mm")
    dimx = right + 36
    for y, x in ((bottom, xy(8000 if box else 6900, 0)[0]), (top, right)):
        line(x+5, y, dimx+6, y)
        tick(dimx, y)
    line(dimx, bottom-6, dimx, top+6, BLUE, .8)
    c.saveState()
    c.translate(dimx+17, (bottom+top)/2)
    c.rotate(90)
    label(0, 0, f"梁高  {depth} mm", 10.5, BLUE, "mid")
    c.restoreState()
    if box:
        poly([(-8000, 0), (8000, 0), (11940, 3030), (16000, 3230), (16000, 3680),
              (-16000, 3680), (-16000, 3230), (-11940, 3030)])
        void = [(300, 700), (650, 350), (7490, 350), (8120, 660),
                (10920, 2910), (10550, 3250), (750, 3250), (300, 2830)]
        for sign in (-1, 1):
            poly([(sign*x, y) for x, y in void], WHITE, BLUE, 1.)
            label(540+sign*128, 283, "箱室 " + ("A" if sign < 0 else "B"), 11, NOTE, "mid")
        line(540, 290, 560, 358, NOTE)
        line(560, 358, 618, 358, NOTE)
        label(624, 354, "中腹板", 10, NOTE)
    else:
        rib = [(-6900, 0)]
        for center in (-4200, -1400, 1400, 4200):
            rib.extend([(center-750, 0), (center-750, 2100), (center-480, 2500),
                        (center+480, 2500), (center+750, 2100), (center+750, 0)])
        poly(rib + [(6900, 0), (10210, 2550), (14000, 2750), (14000, 3200),
                    (-14000, 3200), (-14000, 2750), (-10210, 2550)])
        for i in range(5):
            label(400+i*70, 271, f"T{i+1}", 9, BLUE, "mid")
        poly([(800, -215), (2000, -215), (2000, -15), (800, -15)], "#F6DAC3", AMBER, 1.2)
        line(575, 235, 607, 214, AMBER)
        line(607, 214, 628, 214, AMBER)
        label(634, 210, "管廊  1200 × 200", 10, AMBER)
    for i, seat in enumerate(rails):
        x, y = xy(seat, 0)
        c.setStrokeColor(HexColor(TEAL))
        c.setFillColor(HexColor(WHITE))
        c.setLineWidth(1.6)
        c.circle(x, y, 4.7, fill=1, stroke=1)
        line(x-2, y, x+2, y, TEAL, .9)
        line(x, y-2, x, y+2, TEAL, .9)
        label(x-8, y-23, f"R{i+1}", 10, TEAL, "right")
        if i:
            prev = rails[i-1]
            dim(xy(prev, 0)[0], x, 164, y-10, f"轨距  {seat-prev} mm", TEAL)
    line(42, 113, 1038, 113, INK, .85)
    for x, title, detail in (
        (42, "01    几何基准", "梁底最低点为零，横向原点取桥面中线。"),
        (384, "02    轨位与净距", "青色圆心标记轨位。箱室为空腔。" if box else "青色圆心标记轨位。橙色外框为管廊障碍物。"),
        (752, "03    工程复核", "单位为毫米。请按标注核对比例与支承面。")):
        label(x, 90, title, 10, BLUE)
        label(x, 69, detail, 10, NOTE)
    line(42, 54, 1038, 54)
    label(42, 33, "仅供解析和复核演示    /    不可用于施工或制造", 9.5, AMBER)
    label(1038, 33, "engineering_release: false", 9.5, NOTE, "right")
    c.showPage()
    c.save()


if __name__ == "__main__":
    pdfmetrics.registerFont(TTFont(FONT, r"C:\Windows\Fonts\msyh.ttc", subfontIndex=0))
    for is_box in (True, False):
        sheet(is_box)
