"""真实调用指定的审计工具，保留原生报告；另核验成品尺寸、字形、字体、数据与文件指纹。"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import itertools
from pathlib import Path
import re
import runpy
import subprocess
import sys
from xml.etree import ElementTree

import fitz
import matplotlib
from PIL import Image

from figure_sources import OUT, ROOT, STEMS, digest, check, near

find_vendor_markers = runpy.run_path(str(ROOT / "IntelligentDesignEngine/deep_span/l4_delivery/schema.py"))[
    "find_vendor_markers"]
SCRIPTS = ("plot_figures_cn.py", "figure_sources.py", "replay_manufacturing.py", "figure_audit.py")


def write_json(filename, data):
    (OUT/filename).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n",
                              encoding="utf-8")


def invoke(toolbox, name, *args):
    cmd = [sys.executable, "-B", "-X", "utf8", str(toolbox/name), *map(str,args)]
    return subprocess.run(cmd, cwd=OUT, encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def source_check(toolbox, stem):
    source = "plot_figures_cn.py"
    audit = invoke(toolbox, "validate_figure.py", source)
    raw = invoke(toolbox, "validate_figure.py", source, "--json")
    if not raw.stdout:
        raise RuntimeError(raw.stderr)
    result = json.loads(raw.stdout)
    write_json(stem+".source-audit.json", result)
    print(stem, "source", result["summary"]["counts"], flush=True)
    for finding in result["findings"]:
        if finding["level"] != "PASS":
            print(finding)
    check(audit.returncode == raw.returncode == 0 and result["summary"]["counts"]["FAIL"] == 0 and
          result["summary"]["counts"]["WARN"] == 0,
          audit.stdout+audit.stderr)
    return result["summary"]["counts"]


def check_panel_text(page, alignment):
    """Check final PDF label boxes in points, including whitespace inside each panel."""
    layout = alignment["layout"]
    panels = layout["panels"]
    check(alignment["auditable"] and alignment["verdict"] == "PASS" and
          alignment["summary"]["exemptions"] == alignment["summary"]["warn"] ==
          alignment["summary"]["fail"] == 0, "面板审计未完全通过")
    check([p["panel_label"] for p in panels] == list("abc"), "面板标签顺序不符")
    boxes = []
    for p in panels:
        x0, y0, x1, y1 = p["bbox_pt"]
        tx,ty = p["panel_label_anchor_pt"]
        near(tx, x0, "面板标签横向偏移不一致", .001)
        near(ty, y1-5.5, "面板标签纵向偏移不一致", .001)
        boxes.append(fitz.Rect(x0, page.rect.height-y1, x1, page.rect.height-y0))
    spans = page.get_texttrace()
    occupied = [fitz.Rect(span["bbox"]) for span in spans]
    counts = Counter()
    for span, box in zip(spans,occupied,strict=True):
        contained = [k for k,r in enumerate(boxes)
                     if min(box.x0-r.x0, box.y0-r.y0, r.x1-box.x1, r.y1-box.y1) >= -.05]
        check(len(contained) == 1, "文字超出所属面板 " + "".join(chr(c[0]) for c in span["chars"]))
        counts[panels[contained[0]]["id"]] += 1
    horizontal,vertical = [],[]
    for box,r in itertools.combinations(occupied,2):
        dx = max(box.x0,r.x0)-min(box.x1,r.x1)
        dy = max(box.y0,r.y0)-min(box.y1,r.y1)
        if dy < 0:
            horizontal.append(dx)
        if dx < 0:
            vertical.append(dy)
    check(min(horizontal) >= 3 and min(vertical) >= 1.5, "标签净间距过小")
    return dict(text_boxes=dict(counts), min_horizontal_pt=round(min(horizontal),3),
                min_vertical_pt=round(min(vertical),3), label_offset_pt=[0,5.5])


def inspect_exports(stem, width, height, text_artists, raster, alignment):
    page_name = stem+".pdf"
    with fitz.open(OUT/page_name) as document:
        check(len(document) == 1, "每图仅限一页")
        page = document[0]
        mm = [x*25.4/72 for x in (page.rect.width,page.rect.height)]
        near(mm[0],width,"成品宽度改变",.001)
        near(mm[1],height,"成品高度改变",.001)
        fonts = page.get_fonts()
        check(fonts and all(f[2] == "Type0" and len(document.extract_font(f[0])[-1])>0
                           for f in fonts), "字体未嵌入或已转曲")
        faces = sorted(set(f[3].split("+")[-1] for f in fonts))
        panel_text = check_panel_text(page, alignment)
        pdf_text = page.get_text()
        traces = [ch for span in page.get_texttrace() for ch in span["chars"]]
        check(all(c[0] not in (0,0xfffd) and c[1] != 0 for c in traces), "PDF 缺字")
        margins = [min(c[3][0] for c in traces), min(c[3][1] for c in traces),
                   page.rect.width-max(c[3][2] for c in traces),page.rect.height-max(c[3][3] for c in traces)]
        check(min(margins) > 3, "成品边距不足")
        check(len(page.get_images()) == 0, "矢量成品不应含栅格化面板")
    svg = ElementTree.parse(OUT/(stem+".svg")).getroot()
    tags = svg.findall(".//{http://www.w3.org/2000/svg}text")
    texts = ["".join(n.itertext()) for n in tags]
    for dim, value in (("width",width),("height",height)):
        near(float(svg.attrib[dim].removesuffix("pt"))*25.4/72, value, "SVG 尺寸改变",.001)
    check(texts == text_artists, "SVG 原文或文本节点顺序不符")
    check("".join(chr(chunk[0]) for chunk in traces) == "".join(texts), "PDF 字形序列与 SVG 不符")
    clean = lambda s: Counter("".join(s.split()))
    check(clean(pdf_text) == clean("".join(texts)), "PDF 与 SVG 的可提取字形不一致")
    combined = "\n".join(texts)
    check(not re.search(r"[A-Za-z]:[\\/]|[a-zA-Z]_[a-zA-Z]|\.py\b|\.json\b|\.md\b",combined),
          "图中存在内部路径或代码标识")
    check(not find_vendor_markers(combined+pdf_text), "图中发现厂商标记")
    with Image.open(OUT/(stem+".png")) as img:
        check(img.format=="PNG", "未导出 PNG")
        for pixels, size in zip(img.size,(width,height),strict=True):
            check(abs(pixels-size/25.4*600)<1.01,"位图像素与物理尺寸不符")
        for dpi in img.info["dpi"]:
            near(dpi,600,"PNG 分辨率不足",.02)
        check(img.getpixel((0,0))[:3] == (255,255,255), "图像背景异常")
        check(hashlib.sha256(img.convert("RGBA").tobytes()).hexdigest() == raster,
              "两种无损光栅的像素不一致")
        resolution = list(img.size)
    return dict(pdf_mm=[round(v,5) for v in mm], svg_texts=len(texts), pdf_fonts=faces,
                panel_text=panel_text,
                glyph_margin_pt=[round(m,3) for m in margins], pixel_size=resolution,
                png_dpi=600, lossless_pixel_match=True, raster_rgba_sha256=raster,
                svg_pdf_text_sequence_equal=True, glyphs=len(traces),
                latin_tokens=sorted(set(re.findall(r"[a-zA-Z]+(?:[-./][a-zA-Z]+)*",combined))),
                vendor_markers=[])


def final_gates(toolbox, index, alignment, source_counts, width, height, artist_text, raster, evidence):
    from audit_figure_collisions import write_overlay_pdf
    stem = STEMS[index-1]
    pdf = stem+".pdf"
    text_result = invoke(toolbox,"audit_pdf_text.py",pdf,"--min-pt","5","--json")
    name, overlay = stem+".collision-audit.json",stem+".collision-audit.pdf"
    collision_result = invoke(toolbox, "audit_figure_collisions.py",pdf,
                              "--json-out",name,"--overlay-pdf",overlay)
    if not text_result.stdout or collision_result.returncode not in (0,1):
        raise RuntimeError(text_result.stderr+collision_result.stderr)
    glyphs = json.loads(text_result.stdout)
    write_json(stem+".text-audit.json", glyphs)
    collision = json.loads((OUT/name).read_text(encoding="utf-8"))
    if not collision["findings"]:
        # The CLI only writes an overlay if there are findings. Use its own
        # writer with the actual empty list to preserve a current clean copy.
        write_overlay_pdf(OUT/pdf,OUT/overlay,collision["findings"])
    print(stem, "alignment", alignment["verdict"], "type",glyphs["minimum_found_pt"],
          "collision",collision["verdict"],collision["summary"],flush=True)
    for f in collision["findings"][:12]:
        print(json.dumps(f,ensure_ascii=False)[:450])
    check(text_result.returncode == 0 and glyphs["auditable"] and glyphs["below_minimum_count"]==0
          and not glyphs["warnings"] and glyphs["spacing_issue_count"]==0,
          "PDF 字号校核失败")
    check(collision_result.returncode == 0 and collision["verdict"]=="PASS" and
          collision["summary"]["fail"]==collision["summary"]["warn"]==0,"PDF 需要调整")
    quality = inspect_exports(stem,width,height,artist_text,raster,alignment)
    files = sorted(p for p in OUT.glob(stem+".*") if p.name != stem+".qa.json")
    for p in files + [OUT/name for name in SCRIPTS]:
        if p.suffix in {".svg",".json",".csv",".py"}:
            check(not find_vendor_markers(p.read_text("utf-8-sig")), "文件发现厂商标记 "+p.name)
    sources = evidence["source_sha256"] | evidence.get("registry_sha256", {})
    check(all(digest(ROOT/k)==v for k,v in sources.items()),"生成后输入已改变")
    report = dict(engineering_release=False, figure=stem,
                  versions=dict(python=sys.version.split()[0],matplotlib=matplotlib.__version__,
                                pymupdf=fitz.VersionBind), data=evidence, exports=quality,
                  alignment=alignment["verdict"], validation=source_counts,
                  text_min_pt=glyphs["minimum_found_pt"], text_fail=glyphs["below_minimum_count"],
                  collision=collision["summary"], return_codes=dict(alignment=0,validator=0,
                    pdf_text=text_result.returncode,collision=collision_result.returncode),
                  files_sha256={p.name:digest(p) for p in files},
                  scripts_sha256={name:digest(OUT/name) for name in SCRIPTS})
    write_json(stem+".qa.json",report)
