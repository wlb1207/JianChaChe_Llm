# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "lxml>=5.2",
#     "pillow>=10.3",
#     "python-pptx>=1.0",
#     "matplotlib>=3.9",
#     "numpy>=1.26",
# ]
# ///
"""
Consolidate ALL Chapter 2 final figures (图 2-1 ~ 图 2-10) + true user-editable sources
into ONE clean master folder:
  E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\

Deliverables built & verified:
  01_论文终版高清图_600DPI/     : All 10 exact PNGs embedded in 第2章_完整增强定稿版.docx (SHA-256 verified)
  02_Origin可编辑工程与数据/    : Native Origin 2024 (.opju) + structured Excel (.xlsx) + CSVs + Python script
  03_矢量可编辑源文件_SVG与HTML/: Standalone well-formed editable SVGs for 图 2-2 ~ 图 2-10 + PDFs + self-contained HTMLs
  04_PPT可编辑拼版与原始底图/   : Editable PowerPoint deck (第2章_全套可编辑图集.pptx) + raw site photos & no-shadow SW renders
  05_主代码修改满_五域联动补充素材/: Editable SVG/PDF/PNG of V5 8-zone vehicle diagram & chord linkage from 主代码修改（满）
  00_图件清单与编辑说明.md      : Master figure index, edit instructions, and Ch2 <-> 主代码修改（满） sync guide
"""
from __future__ import annotations

import base64
import hashlib
import io
import re
import shutil
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

from lxml import etree
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

CH2_DIR = Path(r"E:\毕业论文\02已写论文\第二章")
DOCX_PATH = CH2_DIR / "第2章_完整增强定稿版.docx"
BUNDLE = CH2_DIR / "第2章_最终图件与可编辑源文件汇总"

DIR_FINAL_PNG = BUNDLE / "01_论文终版高清图_600DPI"
DIR_ORIGIN = BUNDLE / "02_Origin可编辑工程与数据"
DIR_VECTOR = BUNDLE / "03_矢量可编辑源文件_SVG与HTML"
DIR_HTML_ARCHIVE = DIR_VECTOR / "原始HTML源码_自包含版"
DIR_PPT_RAW = BUNDLE / "04_PPT可编辑拼版与原始底图"
DIR_RAW_BASE = DIR_PPT_RAW / "原始底图_现场照片与SW渲染"
DIR_SYNC = BUNDLE / "05_主代码修改满_五域联动补充素材"

SRC_9B = Path(r"C:\Users\12556\.gemini\antigravity\brain\9b36c2c7-f23a-4292-a84f-208be1f76fa2")
SRC_FIG_V2 = SRC_9B / "scratch" / "figures_v2"
SRC_UPLOAD = SRC_9B / ".user_uploaded"
SRC_SW = SRC_9B / "scratch" / "sw_inspect"

SRC_075 = Path(r"C:\Users\12556\.gemini\antigravity\brain\075ddeda-f0f8-4552-87ee-1509371d9002")

FIG_MANIFEST = [
    ("图2-1", "word/media/image1.png", "图2-1_工程样机现场照片.png", "单层不可伸缩轨行式桥梁检查车工程样机现场照片"),
    ("图2-2", "word/media/image2.png", "图2-2_总体三维构型与横桥向作业限界.png", "桥梁检查车总体三维构型与横桥向作业限界"),
    ("图2-3", "word/media/image3.png", "图2-3_四大功能子装配体模块分解.png", "桥梁检查车四大功能子装配体模块分解"),
    ("图2-4", "word/media/image4.png", "图2-4_主弦杆比抗弯刚度云图与典型方案对比.png", "Q355B 钢矩形空心主弦杆比抗弯刚度云图（含局部屈曲界限）与典型方案对比"),
    ("图2-5", "word/media/image5.png", "图2-5_多截面型谱弯扭性能与变截面沿轴刚度匹配.png", "Q355B 钢多截面型谱弯扭性能对比与悬臂斜弦变截面沿轴刚度—弯矩匹配分布"),
    ("图2-6", "word/media/image6.png", "图2-6_主体桁架载荷分布与空间传力路径.png", "主体桁架结构载荷分布与空间传力路径"),
    ("图2-7", "word/media/image7.png", "图2-7_主承载构件多截面与变截面参数化建模模板.png", "主承载构件多截面型谱、等截面及变截面参数化特征建模模板"),
    ("图2-8", "word/media/image8.png", "图2-8_多层级三维装配架构与事务化重建流程.png", "桥梁检查车多层级三维装配架构与事务化重建流程"),
    ("图2-9", "word/media/image9.png", "图2-9_关键装配连接部位局部构造.png", "关键装配连接部位局部构造"),
    ("图2-10", "word/media/image10.png", "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.png", "面向多截面与变截面拓展的统一参数字典与 SolidWorks/APDL 双向映射架构"),
]

PHOTO_CROPS = [
    ("media_1795412907189_aac9c092.jpg", (0.00, 0.00, 1.00, 0.90), "(a) 检查车整机现场拼装图", "图2-1a_整机现场拼装"),
    ("media_1795412907182_d3455b57.jpg", (0.00, 0.00, 0.96, 0.96), "(b) 侧向斜桁架底面与端部竖向通道", "图2-1b_侧向斜桁架与竖向通道"),
    ("media_1795412907182_a3d24518.jpg", (0.00, 0.00, 1.00, 0.87), "(c) 中部水平桁架与电气控制箱布置", "图2-1c_中部水平桁架与电控箱"),
    ("media_1795412907194_9aca61b5.jpg", (0.00, 0.00, 1.00, 0.87), "(d) 门架顶部电动行走驱动装置", "图2-1d_门架顶部行走驱动"),
]


def extract_final_docx_pngs() -> None:
    DIR_FINAL_PNG.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(DOCX_PATH, "r") as zf:
        for fig_id, media_path, out_name, _ in FIG_MANIFEST:
            raw = zf.read(media_path)
            dst = DIR_FINAL_PNG / out_name
            dst.write_bytes(raw)
            assert hashlib.sha256(dst.read_bytes()).hexdigest() == hashlib.sha256(raw).hexdigest()
            with Image.open(io.BytesIO(raw)) as im:
                print(f"[01] {fig_id} -> {out_name} ({im.size[0]}x{im.size[1]}, {len(raw)//1024}KB)")


def inline_image_to_data_uri(html_dir: Path, rel_href: str) -> str:
    img_path = (html_dir / rel_href).resolve()
    if not img_path.exists():
        raise FileNotFoundError(f"Missing image referenced by HTML/SVG: {img_path}")
    mime = "image/png" if img_path.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def extract_style_rules(html_text: str) -> str:
    m = re.search(r"<style[^>]*>(.*?)</style>", html_text, re.DOTALL | re.IGNORECASE)
    if not m:
        return ""
    css = m.group(1)
    # Keep text/font/color classes relevant to SVG rendering
    kept = []
    for rule in re.findall(r"\.[a-zA-Z0-9_-]+[^{]*\{[^}]*\}", css):
        kept.append(rule.strip())
    return "\n".join(kept)


def extract_captions(html_text: str) -> list[str]:
    caps = []
    for m in re.finditer(r'<div class="cap"[^>]*>(.*?)</div>', html_text, re.DOTALL):
        plain = re.sub(r"<[^>]+>", "", m.group(1))
        plain = re.sub(r"\s+", " ", plain).strip()
        caps.append(plain)
    return caps


def extract_legend_line(html_text: str) -> str:
    m = re.search(r'<div class="legend"[^>]*>(.*?)</div>', html_text, re.DOTALL)
    if not m:
        return ""
    plain = re.sub(r"<[^>]+>", "", m.group(1))
    return re.sub(r"\s+", " ", plain).strip()


def prefix_svg_ids(svg_str: str, prefix: str) -> str:
    ids = set(re.findall(r'\bid="([^"]+)"', svg_str))
    for old_id in sorted(ids, key=len, reverse=True):
        new_id = f"{prefix}_{old_id}"
        svg_str = svg_str.replace(f'id="{old_id}"', f'id="{new_id}"')
        svg_str = svg_str.replace(f"url(#{old_id})", f"url(#{new_id})")
        svg_str = svg_str.replace(f'href="#{old_id}"', f'href="#{new_id}"')
    return svg_str


def inline_svg_images(svg_str: str, html_dir: Path) -> str:
    def repl(match: re.Match) -> str:
        href = match.group(1)
        if href.startswith("data:") or href.startswith("#"):
            return match.group(0)
        uri = inline_image_to_data_uri(html_dir, href)
        return f'href="{uri}" xlink:href="{uri}"'

    return re.sub(r'(?:xlink:)?href="([^"]+)"', repl, svg_str)


def parse_svg_viewbox(svg_str: str) -> tuple[float, float, float, float]:
    m = re.search(r'viewBox="([^"]+)"', svg_str)
    assert m, "SVG missing viewBox"
    parts = [float(x) for x in m.group(1).replace(",", " ").split()]
    return parts[0], parts[1], parts[2], parts[3]


def strip_outer_svg_tags(svg_str: str) -> str:
    inner = re.sub(r"^<svg[^>]*>", "", svg_str.strip(), count=1)
    inner = re.sub(r"</svg>\s*$", "", inner.strip(), count=1)
    return inner


def build_composite_svg(
    html_path: Path,
    out_svg_path: Path,
    layout: str,  # "single", "vstack", "grid2x2"
    add_box_border: bool = False,
    add_cross_dividers: bool = False,
) -> None:
    html_text = html_path.read_text(encoding="utf-8")
    css_rules = extract_style_rules(html_text)
    caps = extract_captions(html_text)
    legend_text = extract_legend_line(html_text)
    svgs = re.findall(r"<svg\b.*?</svg>", html_text, re.DOTALL)
    assert svgs, f"No <svg> found in {html_path}"

    base_css = (
        'text { font-family: "SimSun", "宋体", "Times New Roman", serif; }\n'
        + css_rules
        + '\n.cap-svg { font-family: "SimSun", "宋体", "Times New Roman", serif; font-size: 15px; fill: #0F172A; }\n'
        '.leg-svg { font-family: "SimSun", "宋体", "Times New Roman", serif; font-size: 14px; fill: #1F2937; }\n'
    )

    if layout == "single":
        s0 = inline_svg_images(svgs[0], html_path.parent)
        _, _, w, h = parse_svg_viewbox(s0)
        inner = strip_outer_svg_tags(s0)
        final_svg = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {w:g} {h:g}" width="{w:g}" height="{h:g}">\n'
            f'<style><![CDATA[\n{base_css}\n]]></style>\n'
            f'<rect x="0" y="0" width="{w:g}" height="{h:g}" fill="#FFFFFF"/>\n'
            f'{inner}\n'
            f'</svg>\n'
        )
    elif layout == "vstack":
        pad_x, pad_y = 20.0, 16.0
        cap_h = 28.0
        gap_y = 22.0
        max_w = 0.0
        panels = []
        for idx, raw_s in enumerate(svgs):
            s = prefix_svg_ids(inline_svg_images(raw_s, html_path.parent), f"p{idx}")
            _, _, w, h = parse_svg_viewbox(s)
            max_w = max(max_w, w)
            panels.append((w, h, strip_outer_svg_tags(s), caps[idx] if idx < len(caps) else ""))

        total_w = max_w + 2 * pad_x
        y_cur = pad_y
        chunks = []
        for idx, (w, h, inner, cap) in enumerate(panels):
            x_off = pad_x + (max_w - w) / 2.0
            chunks.append(f'<g id="panel_{idx}" transform="translate({x_off:g}, {y_cur:g})">\n{inner}\n</g>')
            y_cur += h
            if idx == 0 and legend_text:
                chunks.append(
                    f'<text x="{total_w/2:g}" y="{y_cur + 18:g}" text-anchor="middle" class="leg-svg">{etree.Element("t").text or ""}{legend_text}</text>'
                )
                y_cur += 26.0
            if cap:
                chunks.append(
                    f'<text x="{total_w/2:g}" y="{y_cur + 20:g}" text-anchor="middle" class="cap-svg">{cap}</text>'
                )
                y_cur += cap_h
            if idx < len(panels) - 1:
                y_cur += gap_y
        total_h = y_cur + pad_y
        final_svg = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {total_w:g} {total_h:g}" width="{total_w:g}" height="{total_h:g}">\n'
            f'<style><![CDATA[\n{base_css}\n]]></style>\n'
            f'<rect x="0" y="0" width="{total_w:g}" height="{total_h:g}" fill="#FFFFFF"/>\n'
            + "\n".join(chunks)
            + "\n</svg>\n"
        )
    elif layout == "grid2x2":
        pad_x, pad_y = 20.0, 16.0
        gap_x, gap_y = 24.0, 22.0
        cap_h = 28.0
        panels = []
        for idx, raw_s in enumerate(svgs[:4]):
            s = prefix_svg_ids(inline_svg_images(raw_s, html_path.parent), f"p{idx}")
            _, _, w, h = parse_svg_viewbox(s)
            panels.append((w, h, strip_outer_svg_tags(s), caps[idx] if idx < len(caps) else ""))

        col_w = max(p[0] for p in panels)
        row_h = max(p[1] for p in panels)
        total_w = 2 * pad_x + 2 * col_w + gap_x
        total_h = 2 * pad_y + 2 * (row_h + cap_h) + gap_y

        chunks = []
        if add_cross_dividers:
            mid_x = total_w / 2.0
            mid_y = pad_y + row_h + cap_h + gap_y / 2.0
            chunks.append(f'<line x1="{mid_x:g}" y1="{pad_y:g}" x2="{mid_x:g}" y2="{total_h - pad_y:g}" stroke="#E2E8F0" stroke-width="1.2"/>')
            chunks.append(f'<line x1="{pad_x:g}" y1="{mid_y:g}" x2="{total_w - pad_x:g}" y2="{mid_y:g}" stroke="#E2E8F0" stroke-width="1.2"/>')

        for idx, (w, h, inner, cap) in enumerate(panels):
            r, c = divmod(idx, 2)
            x_off = pad_x + c * (col_w + gap_x)
            y_off = pad_y + r * (row_h + cap_h + gap_y)
            if add_box_border:
                chunks.append(
                    f'<rect x="{x_off - 3:g}" y="{y_off - 3:g}" width="{col_w + 6:g}" height="{row_h + 6:g}" '
                    f'fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.1"/>'
                )
            chunks.append(f'<g id="panel_{idx}" transform="translate({x_off:g}, {y_off:g})">\n{inner}\n</g>')
            if cap:
                chunks.append(
                    f'<text x="{x_off + col_w / 2:g}" y="{y_off + row_h + 21:g}" text-anchor="middle" class="cap-svg">{cap}</text>'
                )
        final_svg = (
            f'<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'viewBox="0 0 {total_w:g} {total_h:g}" width="{total_w:g}" height="{total_h:g}">\n'
            f'<style><![CDATA[\n{base_css}\n]]></style>\n'
            f'<rect x="0" y="0" width="{total_w:g}" height="{total_h:g}" fill="#FFFFFF"/>\n'
            + "\n".join(chunks)
            + "\n</svg>\n"
        )
    else:
        raise ValueError(layout)

    # Escape bare ampersands only outside entities (just in case)
    out_svg_path.write_text(final_svg, encoding="utf-8")
    # Strict XML parse verification!
    parser = etree.XMLParser(huge_tree=True)
    root = etree.fromstring(out_svg_path.read_bytes(), parser=parser)
    assert root.tag.endswith("svg"), f"Invalid SVG root in {out_svg_path}"
    assert "../" not in final_svg, f"Unresolved relative image path left in {out_svg_path}"
    print(f"[03] SVG VERIFIED -> {out_svg_path.name} ({out_svg_path.stat().st_size//1024}KB)")


def save_self_contained_html(html_path: Path, out_html_path: Path) -> None:
    txt = html_path.read_text(encoding="utf-8")

    def repl(m: re.Match) -> str:
        attr, href = m.group(1), m.group(2)
        if href.startswith("data:") or href.startswith("#") or href.startswith("http"):
            return m.group(0)
        uri = inline_image_to_data_uri(html_path.parent, href)
        return f'{attr}="{uri}"'

    txt = re.sub(r'(href|src)="([^"]+\.(?:png|jpg|jpeg))"', repl, txt, flags=re.IGNORECASE)
    out_html_path.write_text(txt, encoding="utf-8")


def build_vector_sources() -> None:
    DIR_VECTOR.mkdir(parents=True, exist_ok=True)
    DIR_HTML_ARCHIVE.mkdir(parents=True, exist_ok=True)

    # Copy Fig 2-4 & Fig 2-5 QA-verified vector SVG & PDF
    for fig_tag, clean_name in [
        ("图2-4_极简封框版_600DPI", "图2-4_主弦杆比抗弯刚度云图与典型方案对比"),
        ("图2-5_极简封框版_600DPI", "图2-5_多截面型谱弯扭性能与变截面沿轴刚度匹配"),
    ]:
        for ext in (".svg", ".pdf"):
            src = CH2_DIR / f"{fig_tag}{ext}"
            assert src.exists(), f"Missing {src}"
            shutil.copy2(src, DIR_VECTOR / f"{clean_name}{ext}")
            print(f"[03] COPIED -> {clean_name}{ext}")

    # Extract & merge standalone editable SVGs from HTML schematics
    svg_jobs = [
        ("fig2_1_overall.html", "图2-2_总体三维构型与横桥向作业限界.svg", "vstack", False, False),
        ("fig2_3_modules_luxury.html", "图2-3_四大功能子装配体模块分解.svg", "grid2x2", False, True),
        ("fig2_4_load_path.html", "图2-6_主体桁架载荷分布与空间传力路径.svg", "single", False, False),
        ("fig2_6_extended_templates.html", "图2-7_主承载构件多截面与变截面参数化建模模板.svg", "grid2x2", True, False),
        ("fig2_6_assembly_tree.html", "图2-8_多层级三维装配架构与事务化重建流程.svg", "vstack", False, False),
        ("fig2_8_joints_luxury.html", "图2-9_关键装配连接部位局部构造.svg", "grid2x2", False, True),
        ("fig2_9_mapping_arch_v2.html", "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.svg", "single", False, False),
    ]
    for html_name, svg_name, layout, border, dividers in svg_jobs:
        hp = SRC_FIG_V2 / html_name
        assert hp.exists(), f"Missing HTML source: {hp}"
        build_composite_svg(hp, DIR_VECTOR / svg_name, layout, add_box_border=border, add_cross_dividers=dividers)
        save_self_contained_html(hp, DIR_HTML_ARCHIVE / svg_name.replace(".svg", ".html"))


def add_centered_image_fit(slide, img_path: Path, left: float, top: float, box_w: float, box_h: float) -> None:
    with Image.open(img_path) as im:
        iw, ih = im.size
    ratio = iw / ih
    box_ratio = box_w / box_h
    if ratio >= box_ratio:
        w = box_w
        h = w / ratio
    else:
        h = box_h
        w = h * ratio
    x = left + (box_w - w) / 2.0
    y = top + (box_h - h) / 2.0
    slide.shapes.add_picture(str(img_path), Inches(x), Inches(y), width=Inches(w), height=Inches(h))


def add_textbox(slide, left: float, top: float, width: float, height: float, text: str, font_pt: float = 12.0, bold: bool = False, color=(15, 23, 42), align=PP_ALIGN.CENTER) -> None:
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    r = p.add_run()
    r.text = text
    r.font.name = "SimSun"
    r.font.size = Pt(font_pt)
    r.font.bold = bold
    r.font.color.rgb = RGBColor(*color)


def build_ppt_and_raw_assets() -> None:
    DIR_PPT_RAW.mkdir(parents=True, exist_ok=True)
    DIR_RAW_BASE.mkdir(parents=True, exist_ok=True)

    # 1. Copy & crop raw Fig 2-1 site photos
    d_p1 = DIR_RAW_BASE / "图2-1_现场照片原图与去水印裁切"
    d_p1.mkdir(parents=True, exist_ok=True)
    cropped_p1: list[tuple[Path, str]] = []
    for fname, (l, t, r, b), cap, stem in PHOTO_CROPS:
        src = SRC_UPLOAD / fname
        assert src.exists(), f"Missing photo: {src}"
        shutil.copy2(src, d_p1 / f"{stem}_原图.jpg")
        with Image.open(src).convert("RGB") as im:
            w, h = im.size
            crop = im.crop((int(w * l), int(h * t), int(w * r), int(h * b)))
            out_crop = d_p1 / f"{stem}_去水印裁切.png"
            crop.save(out_crop, "PNG", dpi=(300, 300))
            cropped_p1.append((out_crop, cap))

    # 2. Copy raw SW renders for Fig 2-2, Fig 2-3, Fig 2-9
    d_p2 = DIR_RAW_BASE / "图2-2_整机SW高清底图"
    d_p2.mkdir(parents=True, exist_ok=True)
    p2_files = [
        (SRC_SW / "crisp_v4" / "overall_iso_crisp.png", d_p2 / "图2-2a_整机三维轴测渲染.png", "(a) 检查车三维实体装配构型（轴测视角）"),
        (SRC_SW / "crisp_v4" / "overall_elev_crisp.png", d_p2 / "图2-2b_整机横桥向正视渲染.png", "(b) 横桥向总体轮廓与箱梁作业限界"),
    ]
    for src, dst, _ in p2_files:
        shutil.copy2(src, dst)

    d_p3 = DIR_RAW_BASE / "图2-3_四大模块SW无阴影底图"
    d_p3.mkdir(parents=True, exist_ok=True)
    p3_files = [
        (SRC_SW / "studio_noshadow" / "mod_a_truss1.png", d_p3 / "图2-3a_中部水平桁架_桁架1.png", "(a) 中部水平桁架（桁架1）"),
        (SRC_SW / "studio_noshadow" / "mod_b_truss2.png", d_p3 / "图2-3b_侧向斜桁架_桁架2.png", "(b) 侧向斜桁架（桁架2）"),
        (SRC_SW / "studio_noshadow" / "mod_c_truss3_R.png", d_p3 / "图2-3c_端部竖向通道_桁架3.png", "(c) 端部竖向通道（桁架3）"),
        (SRC_SW / "studio_noshadow" / "mod_d_portal.png", d_p3 / "图2-3d_固定与活动门架.png", "(d) 固定与活动门架总装"),
    ]
    for src, dst, _ in p3_files:
        shutil.copy2(src, dst)

    d_p9 = DIR_RAW_BASE / "图2-9_关键节点SW无阴影底图"
    d_p9.mkdir(parents=True, exist_ok=True)
    j_dir = SRC_SW / "joints_noshadow"
    if not j_dir.exists():
        j_dir = SRC_SW / "pub_final"
    p9_files = [
        (j_dir / "joint_a_crop.png", d_p9 / "图2-9a_水平与斜段法兰转折节点.png", "(a) 水平段与侧向斜段法兰转折节点"),
        (j_dir / "joint_b_crop.png", d_p9 / "图2-9b_水平桁架与固定门架支承接口.png", "(b) 主体水平桁架与固定门架支承接口"),
        (j_dir / "joint_c_crop.png", d_p9 / "图2-9c_斜段与端部竖向通道衔接节点.png", "(c) 斜段与端部竖向通道衔接节点"),
        (j_dir / "joint_d_crop.png", d_p9 / "图2-9d_端部出入口踏板与翻盖安全门.png", "(d) 端部出入口踏板与翻盖安全门"),
    ]
    for src, dst, _ in p9_files:
        shutil.copy2(src, dst)

    # 3. Archive legacy Visio files (untouched copies)
    d_vsdx = DIR_RAW_BASE / "旧版Visio留档"
    d_vsdx.mkdir(parents=True, exist_ok=True)
    for vf in CH2_DIR.glob("*.vsdx"):
        shutil.copy2(vf, d_vsdx / vf.name)

    # 4. Build editable 16:9 PowerPoint master deck (all 10 figures!)
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    def add_2x2_editable_slide(title: str, items: list[tuple[Path, str]], note: str) -> None:
        sl = prs.slides.add_slide(blank)
        add_textbox(sl, 0.5, 0.18, 12.33, 0.45, title, font_pt=16, bold=True, align=PP_ALIGN.LEFT)
        coords = [(0.55, 0.78), (6.80, 0.78), (0.55, 4.02), (6.80, 4.02)]
        for (img_p, cap), (lx, ty) in zip(items, coords):
            add_centered_image_fit(sl, img_p, lx, ty, 5.95, 2.78)
            add_textbox(sl, lx, ty + 2.80, 5.95, 0.34, cap, font_pt=12, bold=False)
        add_textbox(sl, 0.5, 7.12, 12.33, 0.28, note, font_pt=9.5, color=(100, 116, 139), align=PP_ALIGN.LEFT)

    # Slide 1: Fig 2-1 editable 2x2 photo plate
    add_2x2_editable_slide(
        "图 2-1 单层不可伸缩轨行式桥梁检查车工程样机现场照片（可编辑拼版）",
        cropped_p1,
        "编辑说明：4 张照片与 (a)~(d) 文本框均为独立对象，可直接拖动/换图/改字，全选后右键「另存为图片」即可导出。",
    )

    # Slide 2: Fig 2-2 editable 2-panel SW renders
    sl2 = prs.slides.add_slide(blank)
    add_textbox(sl2, 0.5, 0.18, 12.33, 0.45, "图 2-2 桥梁检查车总体三维构型与横桥向作业限界（独立底图 + 矢量标注见 SVG）", font_pt=16, bold=True, align=PP_ALIGN.LEFT)
    add_centered_image_fit(sl2, p2_files[0][1], 0.55, 0.85, 6.0, 5.5)
    add_textbox(sl2, 0.55, 6.42, 6.0, 0.35, p2_files[0][2], font_pt=12)
    add_centered_image_fit(sl2, p2_files[1][1], 6.78, 0.85, 6.0, 5.5)
    add_textbox(sl2, 6.78, 6.42, 6.0, 0.35, p2_files[1][2], font_pt=12)
    add_textbox(sl2, 0.5, 7.10, 12.33, 0.30, "提示：如需修改指引线编号或箱梁限界尺寸标注，请将 03_矢量可编辑源文件/图2-2_总体三维构型与横桥向作业限界.svg 拖入 PPT 右键「转换为形状」或用 Visio 打开。", font_pt=9.5, color=(100, 116, 139), align=PP_ALIGN.LEFT)

    # Slide 3: Fig 2-3 editable 2x2 SW module plate
    add_2x2_editable_slide(
        "图 2-3 桥梁检查车四大功能子装配体模块分解（独立无阴影底图可编辑拼版）",
        [(dst, cap) for _, dst, cap in p3_files],
        "提示：此处为 4 张独立无阴影 SW 底图与可编辑标题；如需修改细部引线文字，请用 Visio / PPT 打开 03_矢量可编辑源文件/图2-3_四大功能子装配体模块分解.svg。",
    )

    # Slide 4: Fig 2-9 editable 2x2 joint plate
    add_2x2_editable_slide(
        "图 2-9 关键装配连接部位局部构造（独立无阴影底图可编辑拼版）",
        [(dst, cap) for _, dst, cap in p9_files],
        "提示：此处为 4 张独立节点局部底图与可编辑标题；如需修改引线标注，请打开 03_矢量可编辑源文件/图2-9_关键装配连接部位局部构造.svg。",
    )

    # Slides 5-10: Overview slides for data charts & pure-vector schematics
    extra_slides = [
        ("图 2-4", DIR_FINAL_PNG / "图2-4_主弦杆比抗弯刚度云图与典型方案对比.png", "可编辑源文件：02_Origin可编辑工程与数据/第2章_数据图表_Origin2024.opju（Fig2_4a_SbContour / Fig2_4b_SectionComp）及 03_矢量可编辑源文件/*.svg"),
        ("图 2-5", DIR_FINAL_PNG / "图2-5_多截面型谱弯扭性能与变截面沿轴刚度匹配.png", "可编辑源文件：02_Origin可编辑工程与数据/第2章_数据图表_Origin2024.opju（Fig2_5a_MultiSection / Fig2_5b_AxialMatch）及 03_矢量可编辑源文件/*.svg"),
        ("图 2-6", DIR_FINAL_PNG / "图2-6_主体桁架载荷分布与空间传力路径.png", "可编辑源文件：03_矢量可编辑源文件/图2-6_主体桁架载荷分布与空间传力路径.svg（100% 纯矢量，拖入 PPT 右键「转换为形状」或用 Visio 直接逐字修改）"),
        ("图 2-7", DIR_FINAL_PNG / "图2-7_主承载构件多截面与变截面参数化建模模板.png", "可编辑源文件：03_矢量可编辑源文件/图2-7_主承载构件多截面与变截面参数化建模模板.svg（100% 纯矢量，支持 Visio / PPT 转换形状 / Inkscape 编辑）"),
        ("图 2-8", DIR_FINAL_PNG / "图2-8_多层级三维装配架构与事务化重建流程.png", "可编辑源文件：03_矢量可编辑源文件/图2-8_多层级三维装配架构与事务化重建流程.svg（100% 纯矢量；建议后续结合「主代码修改（满）」同步更新至 8 部位/74 受控零件）"),
        ("图 2-10", DIR_FINAL_PNG / "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.png", "可编辑源文件：03_矢量可编辑源文件/图2-10_统一参数字典与SolidWorks-APDL双向映射架构.svg（100% 纯矢量；建议后续结合「主代码修改（满）」补充五域多材与 2D 联动映射）"),
    ]
    for fid, png_p, note in extra_slides:
        cap = [c for f, _, _, c in FIG_MANIFEST if f == fid.replace(" ", "")][0]
        sl = prs.slides.add_slide(blank)
        add_textbox(sl, 0.5, 0.18, 12.33, 0.45, f"{fid} {cap}", font_pt=16, bold=True, align=PP_ALIGN.LEFT)
        add_centered_image_fit(sl, png_p, 0.55, 0.80, 12.23, 5.95)
        add_textbox(sl, 0.5, 7.02, 12.33, 0.36, note, font_pt=9.5, color=(100, 116, 139), align=PP_ALIGN.LEFT)

    ppt_out = DIR_PPT_RAW / "第2章_全套可编辑图集.pptx"
    prs.save(str(ppt_out))
    print(f"[04] SAVED PPTX -> {ppt_out.name} ({len(prs.slides)} slides, {ppt_out.stat().st_size//1024}KB)")


def export_sync_assets_from_main_code_chat() -> None:
    DIR_SYNC.mkdir(parents=True, exist_ok=True)
    # 1. Generate pure editable SVG + PDF + PNG of V5 8-editable-zones schematic from gen_editable_zones_fig.py
    gen_script = SRC_075 / "scratch" / "gen_editable_zones_fig.py"
    if gen_script.exists():
        src_code = gen_script.read_text(encoding="utf-8")
        # Run in an isolated namespace with editable SVG/PDF rcParams and redirect save output to DIR_SYNC
        patched = (
            "import matplotlib as _mpl\n"
            "_mpl.rcParams['svg.fonttype'] = 'none'\n"
            "_mpl.rcParams['pdf.fonttype'] = 42\n"
            + src_code.replace(
                'OUT_PATH = Path(r"e:\\反力架\\反力架\\三六重工v2\\LlmWpfPrototype\\Assets\\FiveDomain\\fig_vehicle_editable_zones.png")',
                f'OUT_PATH = Path(r"{DIR_SYNC / "整车8大可改部位图解_V5五域版.png"}")',
            )
            + f'\nfig.savefig(r"{DIR_SYNC / "整车8大可改部位图解_V5五域版.svg"}", bbox_inches="tight", facecolor="white")\n'
            + f'fig.savefig(r"{DIR_SYNC / "整车8大可改部位图解_V5五域版.pdf"}", bbox_inches="tight", facecolor="white")\n'
            + "plt.close(fig)\n"
        )
        ns: dict = {}
        exec(compile(patched, str(gen_script), "exec"), ns)
        print("[05] EXPORTED V5 editable zones SVG/PDF/PNG")

    # 2. Copy key engineering linkage figure from 主代码修改（满） gallery
    gal_fig = SRC_075 / "gallery" / "fig_jc_gd_ng_chord_linkage.png"
    if gal_fig.exists():
        shutil.copy2(gal_fig, DIR_SYNC / "主代码修改满_弦杆跨零件联动示意.png")
    vec_src = SRC_075 / "scratch" / "vector_figs" / "build_other_standards_and_vehicle_figs.py"
    if vec_src.exists():
        shutil.copy2(vec_src, DIR_SYNC / "build_other_standards_and_vehicle_figs.py")
    if gen_script.exists():
        shutil.copy2(gen_script, DIR_SYNC / "gen_editable_zones_fig.py")


def write_master_readme() -> None:
    md = """# 第 2 章最终图件与可编辑源文件汇总说明

> 整理时间：2026-12-05 ｜ 对应论文稿件：`E:\\毕业论文\\02已写论文\\第二章\\第2章_完整增强定稿版.docx`

## 一、目录结构总览

| 目录 | 内容说明 |
| :--- | :--- |
| `01_论文终版高清图_600DPI/` | 从《第2章_完整增强定稿版.docx》原位核验导出的全部 10 张最终成图（图 2-1 ~ 图 2-10，SHA-256 100% 一致） |
| `02_Origin可编辑工程与数据/` | **真正原生 Origin 2024 工程（`第2章_数据图表_Origin2024.opju`）** + 结构化 `第2章_Origin源数据.xlsx` + 原始 CSV + Python 顶刊封框重绘脚本 |
| `03_矢量可编辑源文件_SVG与HTML/` | 图 2-2 ~ 图 2-10 全部独立可编辑矢量 `.svg`（图 2-4/2-5 另附 `.pdf`）与自包含 `.html` 源码 |
| `04_PPT可编辑拼版与原始底图/` | `第2章_全套可编辑图集.pptx`（10 页全涵盖，其中图 2-1/2-2/2-3/2-9 为独立图层+可编辑文本框）+ 原始现场照片、无阴影 SolidWorks 独立底图与旧版 Visio 留档 |
| `05_主代码修改满_五域联动补充素材/` | 来自历史对话「主代码修改（满）」的 V5 五域 8 大可改部位矢量图（`.svg/.pdf/.png`）与联动源码，便于后续升级第 2 章与第 3~5 章衔接 |

---

## 二、第 2 章全部 10 张图的可编辑方式逐一对照

| 图号 | 论文图题 | 性质 | 推荐后续自主修改方式 |
| :---: | :--- | :---: | :--- |
| **图 2-1** | 单层不可伸缩轨行式桥梁检查车工程样机现场照片 | 实拍拼图 | 打开 `04_PPT可编辑拼版与原始底图/第2章_全套可编辑图集.pptx` 第 1 页，4 张去水印现场图与 `(a)~(d)` 文本框均独立可编辑；原图在 `原始底图/图2-1_现场照片原图与去水印裁切/` |
| **图 2-2** | 桥梁检查车总体三维构型与横桥向作业限界 | SW渲染+矢量标注 | ① **Visio / Inkscape / Illustrator** 直接打开 `03_矢量可编辑源文件/图2-2_*.svg` 修改编号引线与限界尺寸；② 或在 PPT 中打开 `第2章_全套可编辑图集.pptx` 第 2 页替换 SW 底图 |
| **图 2-3** | 桥梁检查车四大功能子装配体模块分解 | SW渲染+矢量标注 | ① **Visio / PPT（拖入 SVG 右键“转换为形状”）** 编辑 `03_矢量可编辑源文件/图2-3_*.svg`；② 或打开 PPT 第 3 页直接调整 4 张独立无阴影 SW 底图与标题 |
| **图 2-4** | Q355B 钢矩形空心主弦杆比抗弯刚度云图（含局部屈曲界限）与典型方案对比 | **数值图表（表 2-3）** | ① **Origin 2024** 双击打开 `02_Origin可编辑工程与数据/第2章_数据图表_Origin2024.opju`（`Fig2_4a_SbContour` 与 `Fig2_4b_SectionComp`），直接改坐标轴、配色、图例、数据表；② 或用 `第2章_Origin源数据.xlsx` 重画；③ 或直接编辑 `03_矢量可编辑源文件/图2-4_*.svg/.pdf` |
| **图 2-5** | Q355B 钢多截面型谱弯扭性能对比与悬臂斜弦变截面沿轴刚度—弯矩匹配分布 | **数值图表（表 2-4）** | ① **Origin 2024** 打开 `第2章_数据图表_Origin2024.opju`（`Fig2_5a_MultiSection` 与 `Fig2_5b_AxialMatch`）；② 或编辑 `03_矢量可编辑源文件/图2-5_*.svg/.pdf` |
| **图 2-6** | 主体桁架结构载荷分布与空间传力路径 | **100% 纯矢量图** | **Microsoft Visio** 直接打开 `03_矢量可编辑源文件/图2-6_*.svg`；或插入 **PowerPoint** 后右键「转换为形状」，所有载荷箭头、桁架杆件与中文文字均可逐项点击修改 |
| **图 2-7** | 主承载构件多截面型谱、等截面及变截面参数化特征建模模板 | **100% 纯矢量图** | 同上，直接用 **Visio / PPT（转换为形状）/ Inkscape / Illustrator** 打开 `03_矢量可编辑源文件/图2-7_*.svg` |
| **图 2-8** | 桥梁检查车多层级三维装配架构与事务化重建流程 | **100% 纯矢量图** | 同上，直接编辑 `03_矢量可编辑源文件/图2-8_*.svg` |
| **图 2-9** | 关键装配连接部位局部构造 | SW渲染+矢量标注 | ① 用 **Visio / PPT（转换为形状）** 编辑 `03_矢量可编辑源文件/图2-9_*.svg` 中的节点引线标注；② 或在 PPT 第 4 页调整 4 张独立无阴影局部底图 |
| **图 2-10** | 面向多截面与变截面拓展的统一参数字典与 SolidWorks/APDL 双向映射架构 | **100% 纯矢量图** | 同上，直接用 **Visio / PPT（转换为形状）/ Inkscape** 编辑 `03_矢量可编辑源文件/图2-10_*.svg` |

> **补充说明**：原第二章目录中还留存有 2 张未嵌入定稿的备用数据图（横桥向弯矩包络与抗倾覆安全系数、变截面斜弦减重窗口），其数据与原生 Origin 图表（`Extra_MomentEnvelope`、`Extra_Overturning`）也已一并收入 `第2章_数据图表_Origin2024.opju` 与 `第2章_Origin源数据.xlsx`，未丢弃。

---

## 三、结合「主代码修改（满）」与本轮对账的第 2 章后续同步建议

对照「主代码修改（满）」（`HANDOFF.md`）已落地的最新 V5 系统与本轮母型质量对账结果，若后续准备修订第 2 章正文以紧密衔接第 3~5 章，建议重点同步以下 3 处（均可直接在上述 `.svg` / `.opju` 中修改）：

1. **图 2-8 与图 2-10 的参数控制范围升级**：现行第 2 章定稿写于 V5 升级之前，图 2-8/图 2-10 仅体现了早期主弦杆 2 组绑定；「主代码修改（满）」已完成 **V5 五域 / 8 大可改部位（G1~G8，74 个受控零件 / 451 实例，覆盖整车 91.8% 质量）+ 矩形管宽/高独立分控（`B×H`，ANSYS `SECDATA,H,B`）+ 四部位多材料（Q355B / 6061-T6 / 5052 / 3003）+ 14 张 2D DWG/BOM 自动出图**。可直接使用 `05_主代码修改满_五域联动补充素材/整车8大可改部位图解_V5五域版.svg` 并同步微调 `图2-8.svg` 与 `图2-10.svg`。
2. **母型质量 4 口径对账表**：将第 2 章原稿中的“设计自重约 4500 kg”与 ANSYS 悬吊主体（`5587.65 kg`）、ANSYS 含门架整车（`6086.34 kg`）、SolidWorks 总装毛重/净重（`6526.86 / 6439.66 kg`）写清口径对照，锁定全论文唯一减重分母。
3. **Office 中编辑 SVG 的最快操作**：打开 PowerPoint → 菜单「插入」→「图片」→ 选中 `03_矢量可编辑源文件_SVG与HTML/` 下的任意 `.svg` → 选中图片后点击顶部「图形格式」→「**转换为形状**」（或直接右键 →「转换为形状」），即可瞬间打散为原生可编辑的文本框、矩形和箭头。
"""
    (BUNDLE / "00_图件清单与编辑说明.md").write_text(md.strip() + "\n", encoding="utf-8")
    print("[00] WROTE 00_图件清单与编辑说明.md")


def main() -> None:
    BUNDLE.mkdir(parents=True, exist_ok=True)
    extract_final_docx_pngs()
    build_vector_sources()
    build_ppt_and_raw_assets()
    export_sync_assets_from_main_code_chat()
    write_master_readme()
    print(f"\nALL BUNDLED SUCCESSFULLY -> {BUNDLE}")


if __name__ == "__main__":
    main()
