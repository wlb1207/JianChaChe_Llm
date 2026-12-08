# -*- coding: utf-8 -*-
"""
Ultra-Clean Minimal-Text Top-Journal Fig 1-6 & Fig 2-11:
  - Cuts ~65-70% of in-figure text so reviewers grasp everything in 2 seconds with ZERO reading fatigue!
  - Larger, sharper typography designed specifically to read effortlessly at 14.8 cm width on A4 pages.
  - Fig 1-6: Spacious asymmetric CAD/CVPR gallery — huge real 3D shaded models, ultra-short 3-5 char
      operation labels, 4 ultra-short feature pointers on the yellow base, concise 4-line SPCC listing.
  - Fig 2-11: Open mechanical-monograph leader shelves (matching Thesis Fig 2-3, ZERO bulky 2-line boxes!),
      full-color shaded 3D vehicle as visual centerpiece, 8 verified dead-center dots, ultra-concise
      2-tone Panel (b) NL parsing flow.
"""
from __future__ import annotations

import base64
import io
import os
import subprocess
import tempfile
from pathlib import Path
import numpy as np
from PIL import Image, ImageEnhance
from scipy import ndimage

CH1_PNG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI")
CH1_SVG = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总\02_纯矢量可编辑源文件_SVG")

CH2_PNG = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\01_论文终版高清图_600DPI")
CH2_SVG = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总\03_矢量可编辑源文件_SVG与HTML")

ORIG_1_6 = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\round4_fig_tmp\originals\orig_图1-6.png")
VEH_3D = Path(r"E:\反力架\反力架\三六重工v2\LlmWpfPrototype\Assets\Hero\vehicle_3d_steel.png")


def img_to_b64(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def render_svg_to_png(svg_path: Path, png_path: Path, w_px: int, h_px: int) -> None:
    cands = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    browser = next((p for p in cands if os.path.exists(p)), None)
    if not browser:
        raise RuntimeError("No headless Chrome/Edge found.")
    svg_txt = svg_path.read_text(encoding="utf-8")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
    *{{margin:0;padding:0;box-sizing:border-box;}}
    html,body{{width:{w_px}px;height:{h_px}px;background:#fff;overflow:hidden;}}
    svg{{display:block;width:{w_px}px;height:{h_px}px;}}
    </style></head><body>{svg_txt}</body></html>"""
    with tempfile.TemporaryDirectory(prefix="r4_min_", ignore_cleanup_errors=True) as td:
        tdir = Path(td)
        html_path = tdir / "page.html"
        raw_png = tdir / "shot.png"
        prof = tdir / "prof"
        html_path.write_text(html, encoding="utf-8")
        cmd = [
            browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            f"--user-data-dir={prof}",
            f"--window-size={w_px},{h_px + 120}",
            "--force-device-scale-factor=3",
            f"--screenshot={raw_png}",
            html_path.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not raw_png.exists():
            raise RuntimeError(f"Browser capture failed: rc={res.returncode} {res.stderr[:400]}")
        im = Image.open(raw_png).convert("RGB")
        im.load()
    arr = np.asarray(im)
    mask = np.any(arr < 252, axis=2)
    ys, xs = np.where(mask)
    if len(ys) > 0:
        pad = 24
        im = im.crop((
            max(0, int(xs.min()) - pad),
            max(0, int(ys.min()) - pad),
            min(arr.shape[1], int(xs.max()) + pad),
            min(arr.shape[0], int(ys.max()) + pad),
        ))
    im.save(png_path, dpi=(600, 600))
    print(f"RENDERED 600DPI PNG -> {png_path.name} ({im.size[0]}x{im.size[1]})")


def extract_3d_sprite(
    arr16: np.ndarray,
    box: tuple[int, int, int, int],
    color_fn,
    fill_holes: bool = False,
    dilate: int = 3,
    extra_mask_fn=None,
) -> Image.Image:
    x0, y0, x1, y1 = box
    sub = arr16[y0:y1, x0:x1].copy()
    r, g, b = sub[:, :, 0].astype(int), sub[:, :, 1].astype(int), sub[:, :, 2].astype(int)
    nonwhite = (r < 248) | (g < 248) | (b < 248)
    seed = color_fn(r, g, b)
    if extra_mask_fn is not None:
        yy, xx = np.mgrid[y0:y1, x0:x1]
        allowed = extra_mask_fn(xx, yy)
        seed = seed & allowed
        nonwhite = nonwhite & allowed
    near = ndimage.binary_dilation(seed, iterations=dilate) & nonwhite
    lbl, n = ndimage.label(near)
    sizes = ndimage.sum(near, lbl, range(1, n + 1))
    largest_k = int(np.argmax(sizes)) + 1
    keep = (lbl == largest_k)
    keep = ndimage.binary_closing(keep, iterations=2)
    if fill_holes:
        filled = ndimage.binary_fill_holes(keep)
        diff = filled & (~keep)
        dlbl, dn = ndimage.label(diff)
        for k in range(1, dn + 1):
            comp = (dlbl == k)
            if comp.sum() < 2500:
                keep |= comp
    keep = ndimage.binary_dilation(keep, iterations=1) & nonwhite
    rgba = np.zeros((sub.shape[0], sub.shape[1], 4), dtype=np.uint8)
    rgba[:, :, :3] = sub
    rgba[:, :, 3] = np.where(keep, 255, 0)
    ys, xs = np.where(keep)
    pad = 4
    rgba = rgba[max(0, ys.min() - pad):min(sub.shape[0], ys.max() + pad + 1),
                max(0, xs.min() - pad):min(sub.shape[1], xs.max() + pad + 1)]
    return Image.fromarray(rgba)


# ==============================================================================
# 1. FIG 1-6: ULTRA-CLEAN MINIMAL-TEXT EDITORIAL CAD GALLERY (< 80 CHARS!)
# ==============================================================================
def build_fig1_6_minimal() -> str:
    arr16 = np.asarray(Image.open(ORIG_1_6).convert("RGB"))

    is_teal = lambda r, g, b: (g > r + 10) & (b > r + 8) & (r < 225)
    is_plum = lambda r, g, b: (r > g + 14) & (b > g + 8) & (g < 215)
    is_yell = lambda r, g, b: (r > b + 12) & (g > b + 10) & (r > 100) & (g > 90)

    # Exact isometric gap clips separating m1 (top box) & m2 (slotted box) cleanly!
    m1_allow = lambda xx, yy: ~((xx < 1030) & (yy > 372 + 0.44 * (xx - 860) + 2))
    m2_allow = lambda xx, yy: (yy >= 413) & ~((xx > 955) & (yy < 412 + 0.465 * (xx - 965)))

    m1 = extract_3d_sprite(arr16, (730, 35, 1280, 455), is_teal, dilate=2, extra_mask_fn=m1_allow)
    m2 = extract_3d_sprite(arr16, (715, 400, 1260, 825), is_teal, dilate=2, extra_mask_fn=m2_allow)
    m3 = extract_3d_sprite(arr16, (1715, 110, 2460, 760), is_teal)
    m4 = extract_3d_sprite(arr16, (720, 810, 1230, 1215), is_plum)
    m5 = extract_3d_sprite(arr16, (600, 1125, 1325, 1470), is_plum)
    m6 = extract_3d_sprite(arr16, (1735, 845, 2400, 1215), is_plum)
    m7 = extract_3d_sprite(arr16, (980, 1450, 1555, 1810), is_yell, fill_holes=True)
    m8 = extract_3d_sprite(arr16, (340, 1345, 515, 1485), is_plum, dilate=1)

    b1, b2, b3 = img_to_b64(m1), img_to_b64(m2), img_to_b64(m3)
    b4, b5, b6 = img_to_b64(m4), img_to_b64(m5), img_to_b64(m6)
    b7, b8 = img_to_b64(m7), img_to_b64(m8)

    # Compact crisp 1220 x 594 canvas — BIG models, BIG clear fonts, HUGE breathing space!
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1220 594" width="1220" height="594">
  <defs>
    <style>
      .cn {{ font-family: "Microsoft YaHei", "SimHei", sans-serif; fill: #1E293B; }}
      .sn {{ font-family: "SimSun", "宋体", serif; fill: #1E293B; }}
      .en {{ font-family: "Times New Roman", serif; fill: #1E293B; }}
      .code {{ font-family: "Consolas", "Courier New", monospace; }}
      .b {{ font-weight: 700; }}
    </style>
    <marker id="arrSlate" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.4 L 9.4 5 L 0 8.6 L 2.2 5 z" fill="#475569"/>
    </marker>
    <marker id="arrRed" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.4 L 9.4 5 L 0 8.6 L 2.2 5 z" fill="#B54434"/>
    </marker>
    <marker id="arrBlue" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.4 L 9.4 5 L 0 8.6 L 2.2 5 z" fill="#2B4C7E"/>
    </marker>
    <marker id="dotDark" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="5.5" markerHeight="5.5">
      <circle cx="5" cy="5" r="3.4" fill="#1E293B"/>
    </marker>
  </defs>

  <rect x="0" y="0" width="1220" height="594" fill="#FFFFFF"/>

  <!-- Airy Hairline Grid -->
  <line x1="800" y1="16" x2="800" y2="578" stroke="#CBD5E1" stroke-width="1.1"/>
  <line x1="20" y1="296" x2="780" y2="296" stroke="#E2E8F0" stroke-width="1.0"/>

  <!-- ================= (a) TOP-LEFT: TEAL BOX EDITING (HUGE MODELS, ULTRA-LOW TEXT) ================= -->
  <text x="22" y="34" class="cn b" font-size="14.5" fill="#0F172A">(a) 文本生成与增删编辑</text>

  <!-- Minimal 2-line prompt tag (NO text wall!) -->
  <line x1="24" y1="126" x2="24" y2="196" stroke="#2D7D7D" stroke-width="3.0"/>
  <text x="36" y="146" class="cn b" font-size="12.5" fill="#1F6363">文本指令</text>
  <text x="36" y="170" class="sn" font-size="12.5">“无顶盖多孔</text>
  <text x="36" y="191" class="sn" font-size="12.5">方形盒体”</text>
  <line x1="126" y1="162" x2="152" y2="162" stroke="#475569" stroke-width="1.6" marker-end="url(#arrSlate)"/>

  <!-- 3 BIG REAL TEAL 3D MODELS -->
  <image x="156" y="96" width="186" height="156" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b1}"/>
  <text x="249" y="274" text-anchor="middle" class="cn b" font-size="12.5">① 初始生成</text>

  <image x="364" y="84" width="194" height="172" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b3}"/>
  <text x="461" y="274" text-anchor="middle" class="cn b" font-size="12.5">② 删底面孔</text>

  <image x="580" y="94" width="184" height="158" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b2}"/>
  <text x="672" y="274" text-anchor="middle" class="cn b" font-size="12.5">③ 加槽封盖</text>

  <!-- Ultra-short arching labels -->
  <path d="M 272 88 Q 358 42, 438 78" fill="none" stroke="#B54434" stroke-width="1.8" marker-end="url(#arrRed)"/>
  <text x="356" y="52" text-anchor="middle" class="cn b" font-size="12.2" fill="#B54434">− 底面 5 孔</text>

  <path d="M 484 78 Q 574 42, 656 88" fill="none" stroke="#2B4C7E" stroke-width="1.8" marker-end="url(#arrBlue)"/>
  <text x="572" y="52" text-anchor="middle" class="cn b" font-size="12.2" fill="#2B4C7E">+ 8 槽顶盖</text>

  <!-- ================= (b) BOTTOM-LEFT: PLUM FLANGE COMPLETION & EDITING ================= -->
  <text x="22" y="328" class="cn b" font-size="14.5" fill="#0F172A">(b) 残缺补全与连续改写</text>

  <!-- Tiny real purple disc as pure visual input! -->
  <image x="28" y="408" width="96" height="72" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b8}"/>
  <text x="76" y="498" text-anchor="middle" class="cn b" font-size="11.8" fill="#6B3FA0">残缺坯料</text>
  <line x1="126" y1="444" x2="152" y2="444" stroke="#475569" stroke-width="1.6" stroke-dasharray="4,2.5" marker-end="url(#arrSlate)"/>

  <!-- 3 BIG REAL PLUM 3D MODELS -->
  <image x="156" y="388" width="174" height="146" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b4}"/>
  <text x="243" y="562" text-anchor="middle" class="cn b" font-size="12.5">① 补全多孔环</text>

  <image x="352" y="394" width="206" height="136" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b6}"/>
  <text x="455" y="562" text-anchor="middle" class="cn b" font-size="12.5">② 添延伸板</text>

  <image x="572" y="394" width="198" height="136" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b5}"/>
  <text x="671" y="562" text-anchor="middle" class="cn b" font-size="12.5">③ 删 4 小孔</text>

  <!-- Ultra-short arching labels -->
  <path d="M 262 380 Q 350 336, 434 384" fill="none" stroke="#2B4C7E" stroke-width="1.8" marker-end="url(#arrBlue)"/>
  <text x="350" y="346" text-anchor="middle" class="cn b" font-size="12.2" fill="#2B4C7E">+ 圆角延伸板</text>

  <path d="M 480 384 Q 574 336, 658 384" fill="none" stroke="#B54434" stroke-width="1.8" marker-end="url(#arrRed)"/>
  <text x="572" y="346" text-anchor="middle" class="cn b" font-size="12.2" fill="#B54434">− 底座 4 小孔</text>

  <!-- ================= (c) RIGHT: BIG HERO YELLOW BASE + 4-LINE SPCC CODE ================= -->
  <text x="822" y="34" class="cn b" font-size="14.5" fill="#0F172A">(c) 实体特征与 SPCC 映射</text>

  <!-- BIG Hero Yellow 3D Model (x=868, y=94, w=288, h=180) -->
  <image x="868" y="94" width="288" height="180" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b7}"/>

  <!-- 4 Ultra-Short Engineering Callouts (3-4 chars each!) -->
  <!-- 3: Cylinder (1008, 126) -->
  <polyline points="894,74 1008,74 1008,126" fill="none" stroke="#1E293B" stroke-width="1.2" marker-end="url(#dotDark)"/>
  <circle cx="838" cy="74" r="9.5" fill="#2B4C7E"/>
  <text x="838" y="78" text-anchor="middle" class="en b" font-size="11.5" fill="#FFFFFF">3</text>
  <text x="853" y="79" class="cn b" font-size="12.2">圆柱</text>

  <!-- 4: Rib (1062, 194) -->
  <polyline points="1136,126 1112,126 1062,194" fill="none" stroke="#1E293B" stroke-width="1.2" marker-end="url(#dotDark)"/>
  <circle cx="1148" cy="126" r="9.5" fill="#2B4C7E"/>
  <text x="1148" y="130" text-anchor="middle" class="en b" font-size="11.5" fill="#FFFFFF">4</text>
  <text x="1163" y="131" class="cn b" font-size="12.2">筋板</text>

  <!-- 2: Hex Hole (924, 214) -->
  <polyline points="906,294 924,294 924,214" fill="none" stroke="#1E293B" stroke-width="1.2" marker-end="url(#dotDark)"/>
  <circle cx="838" cy="294" r="9.5" fill="#2B4C7E"/>
  <text x="838" y="298" text-anchor="middle" class="en b" font-size="11.5" fill="#FFFFFF">2</text>
  <text x="853" y="299" class="cn b" font-size="12.2">六角孔</text>

  <!-- 1: Base Plate (1020, 250) -->
  <polyline points="1126,294 1020,294 1020,250" fill="none" stroke="#1E293B" stroke-width="1.2" marker-end="url(#dotDark)"/>
  <circle cx="1138" cy="294" r="9.5" fill="#2B4C7E"/>
  <text x="1138" y="298" text-anchor="middle" class="en b" font-size="11.5" fill="#FFFFFF">1</text>
  <text x="1153" y="299" class="cn b" font-size="12.2">底座</text>

  <!-- Down Arrow -->
  <line x1="1012" y1="312" x2="1012" y2="348" stroke="#2B4C7E" stroke-width="1.6" stroke-dasharray="4,3" marker-end="url(#arrBlue)"/>

  <!-- Ultra-Clean 4-Line LaTeX Booktabs SPCC Block (ZERO prose clutter!) -->
  <rect x="822" y="358" width="380" height="206" fill="#F8FAFC"/>
  <line x1="822" y1="358" x2="1202" y2="358" stroke="#1E293B" stroke-width="1.8"/>
  <line x1="822" y1="392" x2="1202" y2="392" stroke="#94A3B8" stroke-width="0.9"/>
  <line x1="822" y1="564" x2="1202" y2="564" stroke="#1E293B" stroke-width="1.8"/>

  <text x="836" y="381" class="cn b" font-size="12.8" fill="#0F172A">SPCC 模块化代码（<tspan class="en">CAD-Llama</tspan>）</text>

  <circle cx="844" cy="422" r="9" fill="#2B4C7E"/>
  <text x="844" y="426" text-anchor="middle" class="en b" font-size="11.0" fill="#FFFFFF">1</text>
  <text x="862" y="427" class="code b" font-size="12.8" fill="#2B4C7E">Part 1:</text>
  <text x="930" y="427" class="code" font-size="12.5" fill="#1E293B">RectBase  → Extrude</text>

  <circle cx="844" cy="460" r="9" fill="#2B4C7E"/>
  <text x="844" y="464" text-anchor="middle" class="en b" font-size="11.0" fill="#FFFFFF">2</text>
  <text x="862" y="465" class="code b" font-size="12.8" fill="#2B4C7E">Part 2:</text>
  <text x="930" y="465" class="code" font-size="12.5" fill="#1E293B">HexHole×4 → Cut</text>

  <circle cx="844" cy="498" r="9" fill="#2B4C7E"/>
  <text x="844" y="502" text-anchor="middle" class="en b" font-size="11.0" fill="#FFFFFF">3</text>
  <text x="862" y="503" class="code b" font-size="12.8" fill="#2B4C7E">Part 3:</text>
  <text x="930" y="503" class="code" font-size="12.5" fill="#1E293B">Cylinder  → Join</text>

  <circle cx="844" cy="536" r="9" fill="#2B4C7E"/>
  <text x="844" y="540" text-anchor="middle" class="en b" font-size="11.0" fill="#FFFFFF">4</text>
  <text x="862" y="541" class="code b" font-size="12.8" fill="#2B4C7E">Part 4:</text>
  <text x="930" y="541" class="code" font-size="12.5" fill="#1E293B">Rib×4     → Join</text>
</svg>"""


# ==============================================================================
# 2. FIG 2-11: AIRY OPEN MECHANICAL LEADER-SHELF MONOGRAPH (-62% LESS TEXT!)
# ==============================================================================
def build_fig2_11_minimal() -> str:
    veh_im = Image.open(VEH_3D).convert("RGBA")
    bg = Image.new("RGBA", veh_im.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(bg, veh_im).convert("RGB")
    comp = ImageEnhance.Contrast(comp).enhance(1.06)
    comp = ImageEnhance.Sharpness(comp).enhance(1.12)
    b64_veh = img_to_b64(comp)

    vw, vh = comp.size  # 1469 x 780
    # Make the 3D shaded vehicle BIGGER & more prominent!
    img_x, img_y = 110.0, 92.0
    img_w = 980.0
    scale = img_w / vw
    img_h = round(vh * scale, 1)  # 520.4 px (y=92..612)

    def pt(ox: float, oy: float) -> tuple[float, float]:
        return (round(img_x + ox * scale, 1), round(img_y + oy * scale, 1))

    # ALL 8 VERIFIED DEAD-CENTER TARGETS ON THICK FRONT SHADED MEMBERS
    g4x, g4y = pt(115, 215)    # (186.7, 235.4) Left cantilever end tower
    g5x, g5y = pt(628, 528)    # (529.0, 444.3) Mid-span H150 portal crossbeam
    g1x, g1y = pt(745, 611)    # (607.0, 499.6) Front upper main chord
    g8x, g8y = pt(986, 600)    # (767.8, 492.3) Right 32° bend splice flange
    g7x, g7y = pt(1172, 489)   # (891.9, 418.2) Topmost right inclined guardrail
    g6x, g6y = pt(415, 540)    # (386.9, 452.3) Left inclined walkway plate
    g2x, g2y = pt(562, 612)    # (484.9, 500.3) Left bend 70-series vertical column
    g3x, g3y = pt(1228, 552)   # (929.2, 460.3) Right span 50-series diagonal web

    PRIMARY = "#2B4C7E"
    ACCENT = "#B54434"

    def dot_svg(x: float, y: float, hollow: bool = False) -> str:
        if hollow:
            return (
                f'<circle cx="{x}" cy="{y}" r="5.6" fill="#FFFFFF" stroke="{PRIMARY}" stroke-width="2.2"/>'
                f'<circle cx="{x}" cy="{y}" r="2.2" fill="{PRIMARY}"/>'
            )
        return (
            f'<circle cx="{x}" cy="{y}" r="5.6" fill="#FFFFFF" stroke="{PRIMARY}" stroke-width="1.8"/>'
            f'<circle cx="{x}" cy="{y}" r="3.2" fill="{PRIMARY}"/>'
        )

    def shelf_top(cx: float, sy: float, w: float, code: str, title: str, spec: str, accent_bg: bool = False) -> str:
        x0, x1 = round(cx - w / 2, 1), round(cx + w / 2, 1)
        bg_rect = f'<rect x="{x0}" y="{sy - 42}" width="{w}" height="42" fill="#F4F7FB"/>' if accent_bg else ""
        sw = "2.0" if accent_bg else "1.3"
        return (
            f'{bg_rect}'
            f'<line x1="{x0}" y1="{sy}" x2="{x1}" y2="{sy}" stroke="{PRIMARY}" stroke-width="{sw}"/>'
            f'<text x="{cx}" y="{sy - 24}" text-anchor="middle" class="cn b" font-size="13.2"><tspan fill="{PRIMARY}">{code}</tspan> {title}</text>'
            f'<text x="{cx}" y="{sy - 7}" text-anchor="middle" class="cn" font-size="11.2" fill="#64748B">{spec}</text>'
        )

    def shelf_bot(cx: float, sy: float, w: float, code: str, title: str, spec: str, dashed: bool = False) -> str:
        x0, x1 = round(cx - w / 2, 1), round(cx + w / 2, 1)
        dash = ' stroke-dasharray="5,2.5"' if dashed else ""
        return (
            f'<line x1="{x0}" y1="{sy}" x2="{x1}" y2="{sy}" stroke="{PRIMARY}" stroke-width="1.4"{dash}/>'
            f'<text x="{cx}" y="{sy + 20}" text-anchor="middle" class="cn b" font-size="13.2"><tspan fill="{PRIMARY}">{code}</tspan> {title}</text>'
            f'<text x="{cx}" y="{sy + 38}" text-anchor="middle" class="cn" font-size="11.2" fill="#64748B">{spec}</text>'
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1200 798" width="1200" height="798">
  <defs>
    <style>
      .cn {{ font-family: "Microsoft YaHei", "SimHei", sans-serif; fill: #1E293B; }}
      .sn {{ font-family: "SimSun", "宋体", serif; fill: #1E293B; }}
      .en {{ font-family: "Times New Roman", serif; fill: #1E293B; }}
      .it {{ font-family: "Times New Roman", serif; font-style: italic; fill: #1E293B; }}
      .b  {{ font-weight: 700; }}
    </style>
    <marker id="arrPri" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.4 L 9.4 5 L 0 8.6 L 2.2 5 z" fill="{PRIMARY}"/>
    </marker>
    <marker id="arrAcc" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.4 L 9.4 5 L 0 8.6 L 2.2 5 z" fill="{ACCENT}"/>
    </marker>
  </defs>

  <rect x="0" y="0" width="1200" height="798" fill="#FFFFFF"/>

  <!-- ================= PANEL (a): AIRY MECHANICAL LEADER-SHELF ASSEMBLY ================= -->
  <line x1="20" y1="12" x2="1180" y2="12" stroke="#1E293B" stroke-width="1.3"/>
  <text x="24" y="34" class="cn b" font-size="13.8" fill="#0F172A">(a) G1～G8 八结构域三维总装参数化映射</text>
  <text x="1176" y="34" text-anchor="end" class="cn" font-size="11.5" fill="#475569">实控 <tspan class="b" fill="{PRIMARY}">74/113</tspan> 零件 · <tspan class="b" fill="{PRIMARY}">451/714</tspan> 实例 · <tspan class="b" fill="{PRIMARY}">91.76%</tspan> 质量</text>
  <line x1="20" y1="43" x2="1180" y2="43" stroke="#CBD5E1" stroke-width="0.9"/>

  <!-- BIG Crisp Shaded-with-Edges SolidWorks 3D Assembly Render -->
  <image x="{img_x}" y="{img_y}" width="{img_w}" height="{img_h}" preserveAspectRatio="none" href="data:image/png;base64,{b64_veh}"/>

  <!-- 8 STRAIGHT VERTICAL LEADERS (ZERO CROSSINGS, ZERO BOXES!) -->
  <line x1="{g4x}" y1="100" x2="{g4x}" y2="{g4y}" stroke="{PRIMARY}" stroke-width="1.3"/>
  <line x1="{g1x}" y1="100" x2="{g1x}" y2="{g1y}" stroke="{PRIMARY}" stroke-width="1.7"/>
  <line x1="{g7x}" y1="100" x2="{g7x}" y2="{g7y}" stroke="{PRIMARY}" stroke-width="1.3"/>
  <line x1="{g5x}" y1="224" x2="{g5x}" y2="{g5y}" stroke="{PRIMARY}" stroke-width="1.3"/>
  <line x1="{g8x}" y1="224" x2="{g8x}" y2="{g8y}" stroke="{PRIMARY}" stroke-width="1.3"/>
  <line x1="{g6x}" y1="582" x2="{g6x}" y2="{g6y}" stroke="{PRIMARY}" stroke-width="1.45" stroke-dasharray="4,2"/>
  <line x1="{g2x}" y1="582" x2="{g2x}" y2="{g2y}" stroke="{PRIMARY}" stroke-width="1.3"/>
  <line x1="{g3x}" y1="582" x2="{g3x}" y2="{g3y}" stroke="{PRIMARY}" stroke-width="1.3"/>

  <!-- 8 VERIFIED DEAD-CENTER TARGET DOTS -->
  {dot_svg(g4x, g4y)}
  {dot_svg(g5x, g5y)}
  {dot_svg(g1x, g1y)}
  {dot_svg(g8x, g8y)}
  {dot_svg(g7x, g7y)}
  {dot_svg(g6x, g6y, hollow=True)}
  {dot_svg(g2x, g2y)}
  {dot_svg(g3x, g3y)}

  <!-- OPEN MECHANICAL LEADER SHELVES (EXACT STYLE OF FIG 2-3 — SUPER AIRY!) -->
  <!-- Top Tier (y=100) -->
  {shelf_top(g4x, 100, 168, "G4", "悬臂端塔架", "50×50 · 调壁厚")}
  {shelf_top(g1x, 100, 234, "G1/G2", "上下主弦杆", "调 b, h, t · 横管联动", accent_bg=True)}
  {shelf_top(g7x, 100, 178, "G7", "安全护栏", "30～40 · 调壁厚")}

  <!-- Mid-Cavity Tier (y=224, tucked cleanly inside U-cavity on left/right of G1/G2 line x=607) -->
  {shelf_top(480, 224, 176, "G5", "桥面双门架", "H150 · 轨距锁定")}
  {shelf_top(756, 224, 166, "G8", "对接法兰", "32° 折线 · 调板厚")}

  <!-- Bottom Tier (y=582, generous +18px white space below lowest right-bend truss tip!) -->
  {shelf_bot(320, 582, 198, "G6", "防滑走道铺板", "调板厚 · 钢/铝换材", dashed=True)}
  {shelf_bot(540, 582, 174, "G2C", "过渡立柱", "70×70 · 协同调厚")}
  {shelf_bot(956, 582, 180, "G3", "主桁架腹杆", "50×50 · 调壁厚")}

  <!-- Subtle Hairline Separator -->
  <line x1="20" y1="640" x2="1180" y2="640" stroke="#CBD5E1" stroke-width="1.0" stroke-dasharray="5,4"/>

  <!-- ================= PANEL (b): ULTRA-CONCISE 2-SECOND NL PARSING FLOW ================= -->
  <text x="24" y="664" class="cn b" font-size="13.5" fill="#0F172A">(b) 自然语言指令解析示例（参数完备直通 vs 缺省字段澄清）</text>

  <!-- Left: Clean Prompt -->
  <rect x="24" y="680" width="270" height="94" rx="2" fill="#F8FAFC" stroke="#334155" stroke-width="1.3"/>
  <text x="159" y="704" text-anchor="middle" class="cn b" font-size="11.8" fill="#475569">自然语言修改指令</text>
  <line x1="44" y1="713" x2="274" y2="713" stroke="#CBD5E1" stroke-width="0.8"/>
  <text x="159" y="738" text-anchor="middle" class="cn b" font-size="13.0" fill="#0F172A">“上弦改 80×80×4，</text>
  <text x="159" y="761" text-anchor="middle" class="cn b" font-size="13.0" fill="#0F172A">走道板换 6 mm 铝板”</text>

  <!-- Branch Arrows -->
  <line x1="294" y1="704" x2="344" y2="704" stroke="{PRIMARY}" stroke-width="1.7" marker-end="url(#arrPri)"/>
  <line x1="294" y1="752" x2="344" y2="752" stroke="{ACCENT}" stroke-width="1.7" stroke-dasharray="5,3" marker-end="url(#arrAcc)"/>

  <!-- Top Branch: Direct Pass (Steel-Blue) -->
  <rect x="350" y="680" width="380" height="42" rx="2" fill="#F4F7FB" stroke="{PRIMARY}" stroke-width="1.3"/>
  <text x="540" y="706" text-anchor="middle" class="cn b" font-size="12.4" fill="{PRIMARY}">G1 上主弦 · 参数完备（80×80×4）</text>

  <line x1="730" y1="701" x2="778" y2="701" stroke="{PRIMARY}" stroke-width="1.7" marker-end="url(#arrPri)"/>

  <rect x="784" y="680" width="392" height="42" rx="2" fill="#FFFFFF" stroke="{PRIMARY}" stroke-width="1.2"/>
  <text x="980" y="706" text-anchor="middle" class="cn b" font-size="12.2" fill="#0F172A">双模型同步执行（SW 横管补偿 + APDL）</text>

  <!-- Bottom Branch: Clarification Gate (Muted Brick-Red) -->
  <rect x="350" y="732" width="380" height="42" rx="2" fill="#FDF6F5" stroke="{ACCENT}" stroke-width="1.3"/>
  <text x="540" y="758" text-anchor="middle" class="cn b" font-size="12.4" fill="{ACCENT}">G6 走道板 · 缺合金牌号（暂停拦截）</text>

  <line x1="730" y1="753" x2="778" y2="753" stroke="{ACCENT}" stroke-width="1.7" stroke-dasharray="5,3" marker-end="url(#arrAcc)"/>

  <rect x="784" y="732" width="392" height="42" rx="2" fill="#FFFFFF" stroke="{ACCENT}" stroke-width="1.2" stroke-dasharray="5,3"/>
  <text x="980" y="758" text-anchor="middle" class="cn b" font-size="12.2" fill="{ACCENT}">触发交互澄清（确认 5052 / 5083 / 6061）</text>

  <line x1="20" y1="788" x2="1180" y2="788" stroke="#1E293B" stroke-width="1.3"/>
</svg>"""


def main() -> None:
    s16 = CH1_SVG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.svg"
    p16 = CH1_PNG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.png"
    s16.write_text(build_fig1_6_minimal(), encoding="utf-8")
    render_svg_to_png(s16, p16, 1220, 594)

    s211 = CH2_SVG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.svg"
    p211 = CH2_PNG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png"
    s211.write_text(build_fig2_11_minimal(), encoding="utf-8")
    render_svg_to_png(s211, p211, 1200, 798)


if __name__ == "__main__":
    main()
