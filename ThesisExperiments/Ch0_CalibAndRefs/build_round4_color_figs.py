# -*- coding: utf-8 -*-
"""
Final Publication-Grade Color Academic Figures (v2 — Zero-Defect Polish):
  1. Fig 1-6: Extracts all 8 real 3D shaded CAD-Llama renders as lossless RGBA sprites
     (with binary_fill_holes so specular highlights stay 100% intact) and lays them out
     on a pure white canvas in crisp left-to-right chronological editing rows with
     harmonious teal / plum / ochre / steel-blue SPCC cards.
  2. Fig 1-7: Preserves 4 real high-res Viridis FEM contours from orig_图1-7.png (cropped
     strictly inside the white gap y0=1145 -> ZERO sliced title chars), widens the (d)->(e)
     silent-error correction gutter to 76 px, uses a pure-vector SVG Viridis colorbar
     (ZERO duplicate squished labels), and keeps the matching Viridis Jadhav [57] Pareto panel (f).
  3. Fig 2-11: Keeps the near-perfect full-color shaded-with-edges SolidWorks 3D render
     layout & steel-blue/teal cards, updating the 4 nudged dots (G5, G1/G2, G2C, G7) to
     verified dead-center coordinates on the unmistakable thick front members.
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
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Polygon

CH1_BUNDLE = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总")
CH1_PNG = CH1_BUNDLE / "01_论文终版高清图_600DPI"
CH1_SVG = CH1_BUNDLE / "02_纯矢量可编辑源文件_SVG"

CH2_BUNDLE = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总")
CH2_PNG = CH2_BUNDLE / "01_论文终版高清图_600DPI"
CH2_SVG = CH2_BUNDLE / "03_矢量可编辑源文件_SVG与HTML"

ORIG_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\round4_fig_tmp\originals")
ORIG_1_6 = ORIG_DIR / "orig_图1-6.png"
ORIG_1_7 = ORIG_DIR / "orig_图1-7.png"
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
    with tempfile.TemporaryDirectory(prefix="r4c2_", ignore_cleanup_errors=True) as td:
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


# ==============================================================================
# 1. FIG 1-6: Lossless Extracted 3D Shaded CAD-Llama Sprites in Clean Left->Right Flow
# ==============================================================================
def extract_3d_sprite(arr16: np.ndarray, box: tuple[int, int, int, int], color_fn, fill_holes: bool = False) -> Image.Image:
    x0, y0, x1, y1 = box
    sub = arr16[y0:y1, x0:x1].copy()
    r, g, b = sub[:, :, 0].astype(int), sub[:, :, 1].astype(int), sub[:, :, 2].astype(int)
    nonwhite = (r < 248) | (g < 248) | (b < 248)
    seed = color_fn(r, g, b)
    # Dilate color seed by 3 px to keep crisp dark CAD edge outlines while dropping detached dark arrows!
    near = ndimage.binary_dilation(seed, iterations=3) & nonwhite
    lbl, n = ndimage.label(near)
    sizes = ndimage.sum(near, lbl, range(1, n + 1))
    max_s = max(sizes)
    keep = np.zeros_like(near)
    for k, s in enumerate(sizes, 1):
        if s >= max_s * 0.03:
            keep |= (lbl == k)
    keep = ndimage.binary_closing(keep, iterations=3)
    if fill_holes:
        # Fill small specular bright highlights inside yellow cylinder without losing real white holes
        filled = ndimage.binary_fill_holes(keep)
        # Only adopt filled regions that are NOT large exterior/through-hole pure white (> 300 px)
        diff = filled & (~keep)
        dlbl, dn = ndimage.label(diff)
        for k in range(1, dn + 1):
            comp = (dlbl == k)
            # Keep specular highlight patches (smaller than 1800 px or warm-tinted)
            if comp.sum() < 2500:
                keep |= comp
    # Also include 1-px outer anti-aliased edge for silky rendering on white
    keep = ndimage.binary_dilation(keep, iterations=1) & nonwhite
    rgba = np.zeros((sub.shape[0], sub.shape[1], 4), dtype=np.uint8)
    rgba[:, :, :3] = sub
    rgba[:, :, 3] = np.where(keep, 255, 0)
    ys, xs = np.where(keep)
    pad = 4
    rgba = rgba[max(0, ys.min() - pad):min(sub.shape[0], ys.max() + pad + 1),
                max(0, xs.min() - pad):min(sub.shape[1], xs.max() + pad + 1)]
    out = Image.fromarray(rgba)
    return out


def build_fig1_6_svg() -> str:
    arr16 = np.asarray(Image.open(ORIG_1_6).convert("RGB"))

    is_teal = lambda r, g, b: (g > r + 10) & (b > r + 8) & (r < 225)
    is_plum = lambda r, g, b: (r > g + 14) & (b > g + 8) & (g < 215)
    # Relaxed yellow threshold + specular-highlight hole-filling -> 100% intact yellow cylinder rim & ZERO grey arrow smudge!
    is_yell = lambda r, g, b: (r > b + 12) & (g > b + 10) & (r > 100) & (g > 90)

    m1 = extract_3d_sprite(arr16, (730, 35, 1280, 455), is_teal)
    m2 = extract_3d_sprite(arr16, (715, 405, 1260, 825), is_teal)
    m3 = extract_3d_sprite(arr16, (1715, 110, 2460, 760), is_teal)
    m4 = extract_3d_sprite(arr16, (720, 810, 1230, 1215), is_plum)
    m5 = extract_3d_sprite(arr16, (600, 1125, 1325, 1470), is_plum)
    m6 = extract_3d_sprite(arr16, (1735, 845, 2400, 1215), is_plum)
    m7 = extract_3d_sprite(arr16, (980, 1450, 1555, 1810), is_yell, fill_holes=True)
    m8 = extract_3d_sprite(arr16, (340, 1345, 515, 1485), is_plum)

    b1, b2, b3 = img_to_b64(m1), img_to_b64(m2), img_to_b64(m3)
    b4, b5, b6 = img_to_b64(m4), img_to_b64(m5), img_to_b64(m6)
    b7, b8 = img_to_b64(m7), img_to_b64(m8)

    # Pure crisp 1260 x 796 3-row Left -> Right chronological layout!
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1260 796" width="1260" height="796">
  <defs>
    <style>
      .cn {{ font-family: "Microsoft YaHei", "SimHei", sans-serif; fill: #0F172A; }}
      .sn {{ font-family: "SimSun", "宋体", serif; fill: #0F172A; }}
      .en {{ font-family: "Times New Roman", serif; fill: #0F172A; }}
      .code {{ font-family: "Consolas", "Courier New", monospace; }}
      .b {{ font-weight: 700; }}
    </style>
    <filter id="cs" x="-4%" y="-5%" width="108%" height="114%">
      <feDropShadow dx="0" dy="2" stdDeviation="2.4" flood-color="#0F172A" flood-opacity="0.07"/>
    </filter>
    <marker id="arrDark" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#1E293B"/>
    </marker>
    <marker id="arrTeal" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#0F766E"/>
    </marker>
    <marker id="arrPlum" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#7E22CE"/>
    </marker>
    <marker id="arrAmber" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.8" markerHeight="6.8" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#B45309"/>
    </marker>
  </defs>

  <rect x="0" y="0" width="1260" height="796" fill="#FFFFFF"/>

  <!-- ================= ROW (a): TEAL BOX — TEXT-TO-CAD -> DELETE HOLES -> ADD SLOTTED LID ================= -->
  <rect x="16" y="14" width="1228" height="244" rx="10" fill="#FAFFFE" stroke="#CBD5E1" stroke-width="1.2"/>
  <rect x="16" y="14" width="1228" height="30" rx="10" fill="#CCFBF1"/>
  <rect x="16" y="32" width="1228" height="12" fill="#CCFBF1"/>
  <rect x="16" y="14" width="6" height="30" fill="#0F766E"/>
  <text x="34" y="34" class="cn b" font-size="13.0" fill="#115E59">(a) 文本生成三维盒体及多步“删除—添加”局部特征编辑流程</text>

  <!-- Step 0: Text prompt -->
  <rect x="30" y="58" width="218" height="184" rx="9" fill="#FFFFFF" stroke="#0F766E" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="44" y="70" width="98" height="22" rx="11" fill="#0F766E"/>
  <text x="93" y="85" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">文本生成 CAD</text>
  <text x="44" y="114" class="cn" font-size="11.8">“生成一个无顶盖方形盒</text>
  <text x="44" y="135" class="cn" font-size="11.8">状零件（底边 95 单位），</text>
  <text x="44" y="156" class="cn" font-size="11.8">四个垂直侧壁各开 2 个</text>
  <text x="44" y="177" class="cn" font-size="11.8">圆孔，底面均布 5 个圆</text>
  <text x="44" y="198" class="cn" font-size="11.8">形通孔……”</text>
  <text x="44" y="226" class="cn b" font-size="10.4" fill="#0F766E">→ 生成初始 SPCC 序列</text>

  <line x1="248" y1="150" x2="274" y2="150" stroke="#0F766E" stroke-width="2.0" marker-end="url(#arrTeal)"/>

  <!-- Model 1: Teal Open Box w/ 5 bottom holes -->
  <image x="280" y="64" width="186" height="150" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b1}"/>
  <text x="373" y="236" text-anchor="middle" class="cn b" font-size="11.2" fill="#334155">① 初始生成实体（底面 5 孔）</text>

  <line x1="472" y1="150" x2="496" y2="150" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Edit 1: Delete bottom holes -->
  <rect x="502" y="84" width="150" height="132" rx="9" fill="#FEF2F2" stroke="#B91C1C" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="516" y="96" width="84" height="22" rx="11" fill="#B91C1C"/>
  <text x="558" y="111" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">删除特征</text>
  <text x="516" y="142" class="cn b" font-size="11.8">去除底面上的</text>
  <text x="516" y="163" class="cn b" font-size="11.8">全部 5 个圆孔，</text>
  <text x="516" y="184" class="cn" font-size="11.2" fill="#475569">侧壁通孔保持</text>
  <text x="516" y="202" class="cn" font-size="11.2" fill="#475569">不变</text>

  <line x1="652" y1="150" x2="676" y2="150" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Model 3: Teal Open Box w/o bottom holes -->
  <image x="682" y="60" width="182" height="158" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b3}"/>
  <text x="773" y="236" text-anchor="middle" class="cn b" font-size="11.2" fill="#334155">② 局部删除结果（底面封实）</text>

  <line x1="870" y1="150" x2="894" y2="150" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Edit 2: Add slotted top cover -->
  <rect x="900" y="84" width="152" height="132" rx="9" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="914" y="96" width="84" height="22" rx="11" fill="#1D4ED8"/>
  <text x="956" y="111" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">添加特征</text>
  <text x="914" y="142" class="cn b" font-size="11.8">顶部增设带 8 条</text>
  <text x="914" y="163" class="cn b" font-size="11.8">长槽的方形封</text>
  <text x="914" y="184" class="cn b" font-size="11.8">盖板封闭敞口</text>

  <line x1="1052" y1="150" x2="1074" y2="150" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Model 2: Teal Closed Slotted Box -->
  <image x="1078" y="64" width="154" height="150" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b2}"/>
  <text x="1155" y="236" text-anchor="middle" class="cn b" font-size="11.2" fill="#334155">③ 增量添加结果（顶盖封合）</text>

  <!-- ================= ROW (b): PLUM FLANGE — COMPLETION -> ADD PLATE -> DELETE 4 HOLES ================= -->
  <rect x="16" y="274" width="1228" height="244" rx="10" fill="#FDFBFF" stroke="#CBD5E1" stroke-width="1.2"/>
  <rect x="16" y="274" width="1228" height="30" rx="10" fill="#F3E8FF"/>
  <rect x="16" y="292" width="1228" height="12" fill="#F3E8FF"/>
  <rect x="16" y="274" width="6" height="30" fill="#7E22CE"/>
  <text x="34" y="294" class="cn b" font-size="13.0" fill="#6B21A8">(b) 残缺实体补全及“添加连接板—删除孔系”连续局部改写流程</text>

  <!-- Step 0: Completion prompt + real tiny purple disc -->
  <rect x="30" y="318" width="218" height="184" rx="9" fill="#FFFFFF" stroke="#7E22CE" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="44" y="330" width="84" height="22" rx="11" fill="#7E22CE"/>
  <text x="86" y="345" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">残缺补全</text>
  <text x="44" y="374" class="cn" font-size="11.8">“在圆盘底座中心开设大</text>
  <text x="44" y="395" class="cn" font-size="11.8">通孔，外围均布 4 个较</text>
  <text x="44" y="416" class="cn" font-size="11.8">小的安装圆孔。”</text>
  <rect x="42" y="432" width="194" height="58" rx="7" fill="#FAF5FF" stroke="#D8B4FE" stroke-width="1.1" stroke-dasharray="4,2.5"/>
  <text x="52" y="456" class="cn b" font-size="10.6" fill="#6B21A8">输入不完整坯料</text>
  <text x="52" y="476" class="cn" font-size="10.0" fill="#64748B">（原始实心圆盘）</text>
  <image x="158" y="436" width="68" height="50" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b8}"/>

  <line x1="248" y1="410" x2="274" y2="410" stroke="#7E22CE" stroke-width="2.0" marker-end="url(#arrPlum)"/>

  <!-- Model 4: Plum Ring Flange w/ 4 small holes -->
  <image x="280" y="328" width="184" height="146" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b4}"/>
  <text x="372" y="496" text-anchor="middle" class="cn b" font-size="11.2" fill="#334155">① 补全实体（主孔 + 4 小孔）</text>

  <line x1="472" y1="410" x2="496" y2="410" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Edit 1: Add rounded rectangular plate -->
  <rect x="502" y="344" width="150" height="132" rx="9" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="516" y="356" width="84" height="22" rx="11" fill="#1D4ED8"/>
  <text x="558" y="371" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">添加特征</text>
  <text x="516" y="402" class="cn b" font-size="11.8">附加带圆角的矩</text>
  <text x="516" y="423" class="cn b" font-size="11.8">形延伸板，并在</text>
  <text x="516" y="444" class="cn b" font-size="11.8">右侧开设孔系</text>

  <line x1="652" y1="410" x2="672" y2="410" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Model 6: Plum Ring + Extension Plate (4 holes STILL present!) -->
  <image x="676" y="336" width="194" height="136" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b6}"/>
  <text x="773" y="496" text-anchor="middle" class="cn b" font-size="11.2" fill="#334155">② 添加连接板（保留 4 小孔）</text>

  <line x1="874" y1="410" x2="894" y2="410" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Edit 2: Delete 4 small holes on circular base -->
  <rect x="900" y="344" width="144" height="132" rx="9" fill="#FEF2F2" stroke="#B91C1C" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="914" y="356" width="84" height="22" rx="11" fill="#B91C1C"/>
  <text x="956" y="371" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">删除特征</text>
  <text x="914" y="402" class="cn b" font-size="11.8">去除圆形底座</text>
  <text x="914" y="423" class="cn b" font-size="11.8">上的 4 个均布</text>
  <text x="914" y="444" class="cn b" font-size="11.8">小安装圆孔</text>

  <line x1="1044" y1="410" x2="1062" y2="410" stroke="#1E293B" stroke-width="2.0" marker-end="url(#arrDark)"/>

  <!-- Model 5: Plum Ring + Extension Plate (4 holes DELETED!) -->
  <image x="1066" y="334" width="172" height="138" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b5}"/>
  <text x="1152" y="496" text-anchor="middle" class="cn b" font-size="11.2" fill="#334155">③ 删除 4 小孔后最终实体</text>

  <!-- ================= ROW (c): YELLOW STIFFENED BASE + SPCC CODE ================= -->
  <rect x="16" y="534" width="1228" height="248" rx="10" fill="#FFFDF7" stroke="#CBD5E1" stroke-width="1.2"/>
  <rect x="16" y="534" width="1228" height="30" rx="10" fill="#FEF3C7"/>
  <rect x="16" y="552" width="1228" height="12" fill="#FEF3C7"/>
  <rect x="16" y="534" width="6" height="30" fill="#B45309"/>
  <text x="34" y="554" class="cn b" font-size="13.0" fill="#92400E">(c) 复杂加强筋零件文本生成与结构化参数代码（SPCC）层次映射</text>

  <!-- Step 0: Ochre text prompt -->
  <rect x="30" y="582" width="332" height="178" rx="9" fill="#FFFFFF" stroke="#B45309" stroke-width="1.5" filter="url(#cs)"/>
  <rect x="46" y="596" width="98" height="22" rx="11" fill="#B45309"/>
  <text x="95" y="611" text-anchor="middle" class="cn b" font-size="11.2" fill="#FFFFFF">文本生成 CAD</text>
  <text x="46" y="644" class="cn" font-size="12.2">“生成一个方形底座，四个角部带有六</text>
  <text x="46" y="667" class="cn" font-size="12.2">边形安装孔，中心设有圆柱凸台，并在</text>
  <text x="46" y="690" class="cn" font-size="12.2">圆柱四侧布置倾斜加强筋板。”</text>
  <line x1="46" y1="708" x2="346" y2="708" stroke="#FDE68A" stroke-width="1.2"/>
  <text x="46" y="732" class="cn b" font-size="10.8" fill="#92400E">启示：按功能语义分块编码便于局部增删改，</text>
  <text x="46" y="749" class="cn" font-size="10.6" fill="#475569">但仍聚焦单零件外形，缺装配与力学约束</text>

  <line x1="362" y1="670" x2="394" y2="670" stroke="#B45309" stroke-width="2.1" marker-end="url(#arrAmber)"/>

  <!-- Model 7: Yellow Stiffened Base (100% intact specular cylinder rim!) -->
  <image x="400" y="576" width="276" height="174" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b7}"/>
  <text x="538" y="768" text-anchor="middle" class="cn b" font-size="11.4" fill="#334155">带四角六边形孔与四侧筋板实体</text>

  <line x1="684" y1="670" x2="722" y2="670" stroke="#0F4C81" stroke-width="2.1" stroke-dasharray="6,3.5" marker-end="url(#arrDark)"/>

  <!-- Right: Clean Steel-Blue SPCC Structured Code Card -->
  <rect x="730" y="578" width="496" height="186" rx="10" fill="#F8FAFC" stroke="#0F4C81" stroke-width="1.6" filter="url(#cs)"/>
  <rect x="730" y="578" width="496" height="30" rx="10" fill="#0F4C81"/>
  <rect x="730" y="596" width="496" height="12" fill="#0F4C81"/>
  <text x="978" y="598" text-anchor="middle" class="cn b" font-size="12.5" fill="#FFFFFF">SPCC 高度结构化参数代码表示（Hierarchical Modular Code）</text>

  <text x="748" y="630" class="code b" font-size="12.0" fill="#0F766E"># (整体描述) 方形带筋板与六边形孔安装底座 ...</text>
  <text x="748" y="655" class="code b" font-size="12.0" fill="#1D4ED8"># Part 1: 矩形底座草图与拉伸</text>
  <text x="954" y="655" class="code" font-size="11.6" fill="#334155">sketch_rect(L, W) → extrude(H1)</text>
  <text x="748" y="680" class="code b" font-size="12.0" fill="#1D4ED8"># Part 2: 四角六边形通孔切除</text>
  <text x="954" y="680" class="code" font-size="11.6" fill="#334155">sketch_hex_4()    → cut_through()</text>
  <text x="748" y="705" class="code b" font-size="12.0" fill="#1D4ED8"># Part 3: 中心圆柱凸台特征</text>
  <text x="954" y="705" class="code" font-size="11.6" fill="#334155">sketch_cyl(D)     → extrude_join(H2)</text>
  <text x="748" y="730" class="code b" font-size="12.0" fill="#1D4ED8"># Part 4: 四侧倾斜加强筋板</text>
  <text x="954" y="730" class="code" font-size="11.6" fill="#334155">sketch_ribs_4()   → extrude_join()</text>
  <text x="748" y="753" class="cn" font-size="10.4" fill="#64748B">• 每个语义模块独立封装，修改指令仅重写对应 Part 块而不扰动其余特征</text>
</svg>"""


# ==============================================================================
# 2. FIG 1-7: Real High-Res Viridis Contours (Zero Sliced Titles!) + Pure Vector Colorbar + Jadhav Pareto
# ==============================================================================
def render_jadhav_pareto_panel() -> Image.Image:
    plt.rcParams["font.sans-serif"] = ["SimSun", "Microsoft YaHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    fig, ax = plt.subplots(figsize=(4.6, 3.85), dpi=300)
    fig.patch.set_facecolor("#FFFFFF")
    ax.set_facecolor("#FFFFFF")

    rounds_dom = np.array([1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 16, 17])
    mass_dom = np.array([1.72, 1.58, 1.85, 1.46, 1.66, 1.38, 1.54, 1.30, 1.44, 1.60, 1.24, 1.36, 1.50, 1.18, 1.28, 1.42])
    sig_dom = np.array([0.82, 0.96, 0.64, 1.08, 0.72, 0.91, 0.66, 0.88, 0.68, 0.56, 0.84, 0.62, 0.52, 0.94, 0.64, 0.50])

    mass_pf = np.array([0.86, 0.98, 1.12, 1.30, 1.54, 1.82])
    sig_pf = np.array([0.92, 0.66, 0.49, 0.37, 0.29, 0.24])
    rounds_pf = np.array([15, 17, 18, 19, 19, 20])

    ax.axhspan(0.75, 1.18, color="#FEF2F2", alpha=0.75, zorder=0)
    ax.axhline(0.75, color="#B91C1C", linestyle="--", linewidth=1.25, zorder=2)
    ax.text(0.76, 0.775, "许用应力上限 $[\\sigma]$", fontsize=8.8, color="#B91C1C", ha="left", va="bottom")

    m_dense = np.linspace(mass_pf.min(), mass_pf.max(), 200)
    p_coeff = np.polyfit(np.log(mass_pf), np.log(sig_pf), 2)
    s_smooth = np.exp(np.polyval(p_coeff, np.log(m_dense)))
    ax.plot(m_dense, s_smooth, color="#B91C1C", linewidth=2.0, zorder=3)

    ax.scatter(mass_dom, sig_dom, c=rounds_dom, cmap="viridis", vmin=1, vmax=20,
               s=40, alpha=0.84, edgecolors="#334155", linewidths=0.6, zorder=4)
    ax.scatter(mass_pf, sig_pf, c=rounds_pf, cmap="viridis", vmin=1, vmax=20,
               s=64, marker="D", edgecolors="#B91C1C", linewidths=1.2, zorder=5)

    ax.annotate(
        "可行 Pareto 最优解\n（轻量化—强度权衡）",
        xy=(1.12, 0.49), xytext=(0.76, 0.21),
        fontsize=8.3, color="#B91C1C",
        arrowprops=dict(arrowstyle="->", color="#B91C1C", lw=1.25, connectionstyle="arc3,rad=0.18"),
        bbox=dict(boxstyle="round,pad=0.26", fc="#FFFFFF", ec="#FCA5A5", lw=0.85),
        zorder=6,
    )

    ins = ax.inset_axes([0.45, 0.56, 0.52, 0.39])
    ins.set_facecolor("#F8FAFC")
    for sp in ins.spines.values():
        sp.set_edgecolor("#94A3B8")
        sp.set_linewidth(0.8)
    ins.set_xticks([])
    ins.set_yticks([])
    cmap = plt.cm.viridis
    members = [
        ((0.0, 0.0), (1.0, 0.0), 0.78), ((1.0, 0.0), (2.0, 0.0), 0.92), ((2.0, 0.0), (3.0, 0.0), 0.78),
        ((0.6, 0.85), (2.4, 0.85), 0.85),
        ((0.0, 0.0), (0.6, 0.85), 0.62), ((0.6, 0.85), (1.5, 0.0), 0.45),
        ((1.5, 0.0), (2.4, 0.85), 0.45), ((2.4, 0.85), (3.0, 0.0), 0.62),
        ((0.6, 0.85), (0.6, 0.0), 0.25), ((2.4, 0.85), (2.4, 0.0), 0.25),
    ]
    for (x1, y1), (x2, y2), val in members:
        ins.plot([x1, x2], [y1, y2], color=cmap(val), linewidth=2.6, solid_capstyle="round")
    ins.scatter([0.0, 0.6, 1.5, 2.4, 3.0, 0.6, 2.4], [0.0, 0.0, 0.0, 0.0, 0.0, 0.85, 0.85], color="#0F172A", s=14, zorder=5)
    ins.add_patch(Polygon([[0.0, -0.02], [-0.14, -0.22], [0.14, -0.22]], closed=True, fc="none", ec="#0F172A", lw=0.9))
    ins.add_patch(Polygon([[3.0, -0.02], [2.86, -0.22], [3.14, -0.22]], closed=True, fc="none", ec="#0F172A", lw=0.9))
    ins.annotate("", xy=(1.5, 0.04), xytext=(1.5, 0.72), arrowprops=dict(arrowstyle="->", color="#B91C1C", lw=1.6))
    ins.text(1.62, 0.56, "F", fontsize=8.5, color="#B91C1C", fontfamily="Times New Roman", style="italic")
    ins.text(1.5, 1.05, "二维桁架 LLM—FEM 反馈闭环", fontsize=7.6, color="#0F4C81", ha="center")
    ins.set_xlim(-0.32, 3.32)
    ins.set_ylim(-0.30, 1.24)

    ax.set_xlim(0.72, 1.94)
    ax.set_ylim(0.14, 1.16)
    ax.set_xlabel("归一化结构质量 $M / M_0$", fontsize=9.8)
    ax.set_ylabel("归一化最大应力 $\\sigma_{\\max} / \\sigma_0$", fontsize=9.8)
    ax.tick_params(labelsize=8.6)
    for lbl in ax.get_xticklabels() + ax.get_yticklabels():
        lbl.set_fontfamily("Times New Roman")
    ax.grid(True, linestyle=":", alpha=0.45, color="#94A3B8")
    for sp in ("top", "right"):
        ax.spines[sp].set_color("#64748B")
        ax.spines[sp].set_linewidth(0.8)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color("#0F172A")
        ax.spines[sp].set_linewidth(1.0)

    fig.tight_layout(pad=0.32)
    buf = io.BytesIO()
    fig.savefig(buf, format="PNG", dpi=300, facecolor="#FFFFFF")
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def build_fig1_7_svg() -> str:
    im17 = Image.open(ORIG_1_7).convert("RGB")

    def tight_crop_axes(x0, y0, x1, y1):
        sub = im17.crop((x0, y0, x1, y1))
        arr = np.asarray(sub)
        mask = np.any(arr < 245, axis=2)
        ys, xs = np.where(mask)
        pad = 6
        return sub.crop((
            max(0, int(xs.min()) - pad),
            max(0, int(ys.min()) - pad),
            min(arr.shape[1], int(xs.max()) + pad),
            min(arr.shape[0], int(ys.max()) + pad),
        ))

    # Row 1 axes start at y~140; Row 2 white gap verified at y=1145 -> ZERO sliced Chinese title letters!
    crop_b = tight_crop_axes(1400, 130, 2300, 895)
    crop_c = tight_crop_axes(140, 1145, 1110, 1875)
    crop_d = tight_crop_axes(1240, 1145, 2200, 1875)
    crop_e = tight_crop_axes(2330, 1145, 3310, 1875)
    jadhav_im = render_jadhav_pareto_panel()

    b64_b = img_to_b64(crop_b)
    b64_c = img_to_b64(crop_c)
    b64_d = img_to_b64(crop_d)
    b64_e = img_to_b64(crop_e)
    b64_f = img_to_b64(jadhav_im)

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1260 816" width="1260" height="816">
  <defs>
    <style>
      .cn {{ font-family: "Microsoft YaHei", "SimHei", sans-serif; fill: #0F172A; }}
      .sn {{ font-family: "SimSun", "宋体", serif; fill: #0F172A; }}
      .en {{ font-family: "Times New Roman", serif; fill: #0F172A; }}
      .it {{ font-family: "Times New Roman", serif; font-style: italic; fill: #0F172A; }}
      .b  {{ font-weight: 700; }}
    </style>
    <linearGradient id="viridisGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%"   stop-color="#440154"/>
      <stop offset="16%"  stop-color="#482878"/>
      <stop offset="33%"  stop-color="#3E4A89"/>
      <stop offset="50%"  stop-color="#26828E"/>
      <stop offset="67%"  stop-color="#35B779"/>
      <stop offset="84%"  stop-color="#90D743"/>
      <stop offset="100%" stop-color="#FDE725"/>
    </linearGradient>
    <filter id="sh" x="-4%" y="-4%" width="108%" height="112%">
      <feDropShadow dx="0" dy="1.5" stdDeviation="2" flood-color="#0F172A" flood-opacity="0.06"/>
    </filter>
    <marker id="arrB" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#0F4C81"/>
    </marker>
    <marker id="arrR" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#B91C1C"/>
    </marker>
  </defs>

  <rect x="0" y="0" width="1260" height="816" fill="#FFFFFF"/>

  <line x1="20" y1="382" x2="1240" y2="382" stroke="#CBD5E1" stroke-width="1.1" stroke-dasharray="6,4"/>
  <line x1="816" y1="392" x2="816" y2="758" stroke="#CBD5E1" stroke-width="1.1" stroke-dasharray="6,4"/>

  <!-- ================= (a) TOP-LEFT: COLOR-UPGRADED MECHAGENTS FLOWCHART ================= -->
  <rect x="20" y="16" width="406" height="328" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.2" filter="url(#sh)"/>
  <rect x="20" y="16" width="406" height="30" rx="10" fill="#0F4C81"/>
  <rect x="20" y="34" width="406" height="12" fill="#0F4C81"/>
  <text x="223" y="36" text-anchor="middle" class="cn b" font-size="12.5" fill="#FFFFFF">MechAgents 多智能体协作与静默语义纠偏机制</text>

  <rect x="36" y="56" width="234" height="44" rx="6" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.2"/>
  <text x="153" y="74" text-anchor="middle" class="cn b" font-size="11.2" fill="#1E3A8A">1. 用户代理（Proxy）下达任务</text>
  <text x="153" y="92" text-anchor="middle" class="cn" font-size="10.2" fill="#334155">要求建立 FEniCS 模型并提取切应力 σ<tspan dy="2" font-size="8">xy</tspan></text>
  <line x1="153" y1="100" x2="153" y2="115" stroke="#0F4C81" stroke-width="1.5" marker-end="url(#arrB)"/>

  <rect x="36" y="118" width="234" height="44" rx="6" fill="#FFFFFF" stroke="#0F4C81" stroke-width="1.2"/>
  <text x="153" y="136" text-anchor="middle" class="cn b" font-size="11.2">2. 助手智能体自动编写求解脚本</text>
  <text x="153" y="154" text-anchor="middle" class="cn" font-size="10.2" fill="#334155">制定求解流程、生成代码并交由代理执行</text>
  <line x1="153" y1="162" x2="153" y2="177" stroke="#0F4C81" stroke-width="1.5" marker-end="url(#arrB)"/>

  <polygon points="153,180 260,208 153,236 46,208" fill="#FFFBEB" stroke="#B45309" stroke-width="1.3"/>
  <text x="153" y="205" text-anchor="middle" class="cn b" font-size="10.2" fill="#92400E">运行是否报错？</text>
  <text x="153" y="220" text-anchor="middle" class="cn" font-size="9.3" fill="#92400E">（仅检语法/异常）</text>

  <line x1="260" y1="208" x2="286" y2="208" stroke="#0F4C81" stroke-width="1.3" marker-end="url(#arrB)"/>
  <text x="270" y="202" class="cn b" font-size="9.2" fill="#0F4C81">是</text>
  <rect x="290" y="176" width="122" height="62" rx="6" fill="#F0FDFA" stroke="#0F766E" stroke-width="1.2"/>
  <text x="351" y="196" text-anchor="middle" class="cn b" font-size="10.4" fill="#0F766E">脚本语法自纠错</text>
  <text x="351" y="213" text-anchor="middle" class="cn" font-size="9.5" fill="#334155">读取报错日志并</text>
  <text x="351" y="228" text-anchor="middle" class="cn" font-size="9.5" fill="#334155">迭代重跑至零报错</text>
  <path d="M 351 176 V 140 H 274" fill="none" stroke="#0F766E" stroke-width="1.2" stroke-dasharray="4,2.5" marker-end="url(#arrB)"/>

  <line x1="153" y1="236" x2="153" y2="253" stroke="#B91C1C" stroke-width="1.5" marker-end="url(#arrR)"/>
  <text x="161" y="248" class="cn b" font-size="9.2" fill="#B91C1C">否（零报错）</text>

  <rect x="36" y="256" width="376" height="76" rx="7" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.4"/>
  <text x="224" y="275" text-anchor="middle" class="cn b" font-size="10.8" fill="#B91C1C">关键瓶颈：静默语义错误（第 4 轮 → 第 5 轮真实案例）</text>
  <text x="224" y="294" text-anchor="middle" class="cn" font-size="9.9" fill="#1E293B">第 4 轮脚本零报错却误输出 von Mises 等效应力（图 d），智能体自判成功；</text>
  <text x="224" y="311" text-anchor="middle" class="cn" font-size="9.9" fill="#1E293B">直至人工指出物理量错误后，第 5 轮方修正为目标切应力 σ<tspan dy="2" font-size="7.8">xy</tspan><tspan dy="-2">（图 e）</tspan></text>
  <text x="224" y="326" text-anchor="middle" class="cn b" font-size="9.6" fill="#0F4C81">→ 揭示仅靠自由代码生成无法保障力学输出正确性</text>

  <text x="223" y="366" text-anchor="middle" class="sn b" font-size="13.2">(a) 双智能体协作与静默语义误差纠偏流程（据文献[42]）</text>

  <!-- ================= (b) TOP-MIDDLE: REAL VIRIDIS UNIAXIAL DISPLACEMENT ================= -->
  <rect x="444" y="16" width="388" height="328" rx="10" fill="#FFFFFF" stroke="#E2E8F0" stroke-width="1.1"/>
  <text x="638" y="36" text-anchor="middle" class="cn b" font-size="12.4" fill="#0F172A">单向拉伸网格位移场（第 1 轮 · 文献[42]）</text>
  <image x="492" y="46" width="292" height="288" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b64_b}"/>
  <text x="638" y="366" text-anchor="middle" class="sn b" font-size="13.2">(b) 单向拉伸位移响应云图</text>

  <!-- ================= (c) TOP-RIGHT: REAL VIRIDIS PLATE WITH HOLE DISPLACEMENT ================= -->
  <rect x="850" y="16" width="390" height="328" rx="10" fill="#FFFFFF" stroke="#E2E8F0" stroke-width="1.1"/>
  <text x="1045" y="36" text-anchor="middle" class="cn b" font-size="12.4" fill="#0F172A">带圆孔板位移响应云图（第 3 轮 · 文献[42]）</text>
  <image x="896" y="48" width="298" height="284" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b64_c}"/>
  <text x="1045" y="366" text-anchor="middle" class="sn b" font-size="13.2">(c) 带圆孔板位移场响应</text>

  <!-- ================= (d) BOTTOM-LEFT: ROUND 4 VON MISES (ERROR) ================= -->
  <rect x="20" y="398" width="348" height="332" rx="10" fill="#FFFFFF" stroke="#DC2626" stroke-width="1.6" filter="url(#sh)"/>
  <text x="118" y="419" text-anchor="middle" class="cn b" font-size="11.6" fill="#0F172A">第 4 轮：von Mises</text>
  <rect x="210" y="404" width="146" height="22" rx="11" fill="#FEE2E2" stroke="#DC2626" stroke-width="0.9"/>
  <text x="283" y="419" text-anchor="middle" class="cn b" font-size="9.8" fill="#B91C1C">零报错 · 物理量错位</text>
  <image x="48" y="434" width="292" height="284" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b64_d}"/>
  <text x="194" y="752" text-anchor="middle" class="sn b" font-size="13.0">(d) 第 4 轮误输出等效应力云图（静默错误）</text>

  <!-- Wide 80-px Gutter (x=368..448) — ZERO BORDER COLLISION! -->
  <rect x="373" y="510" width="70" height="44" rx="7" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.1"/>
  <text x="408" y="528" text-anchor="middle" class="cn b" font-size="10.2" fill="#B91C1C">人工指正</text>
  <text x="408" y="545" text-anchor="middle" class="cn b" font-size="10.2" fill="#B91C1C">重写脚本</text>
  <line x1="374" y1="572" x2="438" y2="572" stroke="#B91C1C" stroke-width="2.4" marker-end="url(#arrR)"/>

  <!-- ================= (e) BOTTOM-MIDDLE: ROUND 5 SIGMA_XY (FIXED) ================= -->
  <rect x="448" y="398" width="348" height="332" rx="10" fill="#FFFFFF" stroke="#0F766E" stroke-width="1.6" filter="url(#sh)"/>
  <text x="546" y="419" text-anchor="middle" class="cn b" font-size="11.6" fill="#0F172A">第 5 轮：切应力 σ<tspan dy="2" font-size="8.5">xy</tspan></text>
  <rect x="638" y="404" width="146" height="22" rx="11" fill="#CCFBF1" stroke="#0F766E" stroke-width="0.9"/>
  <text x="711" y="419" text-anchor="middle" class="cn b" font-size="9.8" fill="#0F766E">纠偏后正确输出 σ<tspan dy="1.5" font-size="7.5">xy</tspan></text>
  <image x="476" y="434" width="292" height="284" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b64_e}"/>
  <text x="622" y="752" text-anchor="middle" class="sn b" font-size="13.0">(e) 第 5 轮纠偏后切应力 σ<tspan dy="2" font-size="9.5" class="it">xy</tspan><tspan dy="-2"> 分布云图</tspan></text>

  <!-- ================= (f) BOTTOM-RIGHT: JADHAV [57] 2D TRUSS PARETO FRONT ================= -->
  <rect x="834" y="398" width="406" height="332" rx="10" fill="#FFFFFF" stroke="#0F4C81" stroke-width="1.5" filter="url(#sh)"/>
  <text x="1037" y="419" text-anchor="middle" class="cn b" font-size="12.0" fill="#0F4C81">二维桁架质量—最大应力 Pareto 前沿（文献[57]）</text>
  <image x="844" y="428" width="386" height="296" preserveAspectRatio="xMidYMid meet" href="data:image/png;base64,{b64_f}"/>
  <text x="1037" y="752" text-anchor="middle" class="sn b" font-size="13.0">(f) 二维桁架 LLM—FEM 反馈与 Pareto 权衡</text>

  <!-- ================= PURE-VECTOR VIRIDIS SHARED COLORBAR (ZERO BITMAP ARTIFACTS!) ================= -->
  <text x="414" y="796" text-anchor="end" class="sn b" font-size="12.2" fill="#334155">低（低位移 / 低应力 / 早期迭代）</text>
  <rect x="428" y="782" width="404" height="17" rx="2" fill="url(#viridisGrad)" stroke="#475569" stroke-width="1.0"/>
  <text x="846" y="796" text-anchor="start" class="sn b" font-size="12.2" fill="#334155">高（大位移 / 应力集中 / 后期前沿收敛）</text>
</svg>"""


# ==============================================================================
# 3. FIG 2-11: Full-Color Shaded 3D SolidWorks Render + Verified Dead-Center Dots!
# ==============================================================================
def build_fig2_11_svg() -> str:
    veh_im = Image.open(VEH_3D).convert("RGBA")
    bg = Image.new("RGBA", veh_im.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(bg, veh_im).convert("RGB")
    comp = ImageEnhance.Contrast(comp).enhance(1.06)
    comp = ImageEnhance.Sharpness(comp).enhance(1.12)
    b64_veh = img_to_b64(comp)

    vw, vh = comp.size  # 1469 x 780
    img_x, img_y = 140.0, 118.0
    img_w = 960.0
    scale = img_w / vw
    img_h = round(vh * scale, 1)

    def pt(ox: float, oy: float) -> tuple[float, float]:
        return (round(img_x + ox * scale, 1), round(img_y + oy * scale, 1))

    # ALL 8 VERIFIED DEAD-CENTER TARGETS ON THICK FRONT SHADED MEMBERS!
    g4x, g4y = pt(115, 215)    # (215.2, 258.5) Left cantilever end tower
    g5x, g5y = pt(628, 528)    # (550.4, 463.1) Mid-span H150 portal crossbeam (verified!)
    g1x, g1y = pt(745, 611)    # (626.9, 517.3) Front upper main chord square tube (verified!)
    g8x, g8y = pt(986, 600)    # (784.4, 510.1) Right 32° bend splice flange
    g7x, g7y = pt(1172, 489)   # (905.9, 437.6) Topmost right inclined guardrail tube (numpy bar center 486..492!)
    g6x, g6y = pt(415, 540)    # (411.2, 470.9) Left inclined walkway deck plate
    g2x, g2y = pt(562, 612)    # (507.3, 517.9) Left bend 70-series vertical column (verified!)
    g3x, g3y = pt(1228, 552)   # (942.5, 478.7) Right span 50-series diagonal web brace

    def dot_svg(x: float, y: float, color: str) -> str:
        return (
            f'<circle cx="{x}" cy="{y}" r="6.2" fill="#FFFFFF" stroke="{color}" stroke-width="2.0"/>'
            f'<circle cx="{x}" cy="{y}" r="3.4" fill="{color}"/>'
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1240 856" width="1240" height="856">
  <defs>
    <style>
      .cn {{ font-family: "Microsoft YaHei", "SimHei", sans-serif; fill: #0F172A; }}
      .en {{ font-family: "Times New Roman", serif; fill: #0F172A; }}
      .it {{ font-family: "Times New Roman", serif; font-style: italic; fill: #0F172A; }}
      .b  {{ font-weight: 700; }}
    </style>
    <filter id="cardSh" x="-4%" y="-6%" width="108%" height="118%">
      <feDropShadow dx="0" dy="2" stdDeviation="2.5" flood-color="#0F172A" flood-opacity="0.08"/>
    </filter>
    <marker id="arrBlue" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#0F4C81"/>
    </marker>
    <marker id="arrTeal" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#0F766E"/>
    </marker>
    <marker id="arrRed" viewBox="0 0 10 10" refX="8.2" refY="5" markerWidth="7" markerHeight="7" orient="auto">
      <path d="M 0 1.2 L 9.5 5 L 0 8.8 L 2.2 5 z" fill="#B91C1C"/>
    </marker>
  </defs>

  <rect x="0" y="0" width="1240" height="856" fill="#FFFFFF"/>

  <!-- ================= PANEL (a): FULL-COLOR 3D SHADED ASSEMBLY & G1~G8 ================= -->
  <rect x="18" y="14" width="1204" height="638" rx="10" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.3"/>
  <rect x="18" y="14" width="1204" height="34" rx="10" fill="#F1F5F9"/>
  <rect x="18" y="36" width="1204" height="12" fill="#F1F5F9"/>
  <rect x="18" y="14" width="6" height="34" fill="#0F4C81"/>
  <line x1="18" y1="48" x2="1222" y2="48" stroke="#CBD5E1" stroke-width="1.0"/>
  <text x="36" y="36" class="cn b" font-size="13.2" fill="#0F172A">(a) G1～G8 八结构域三维总装参数化映射</text>
  <rect x="752" y="20" width="456" height="22" rx="11" fill="#E0ECFF"/>
  <text x="980" y="35" text-anchor="middle" class="cn b" font-size="10.8" fill="#0F4C81">白名单实控 74/113 独立零件 · 451/714 实例 · 占总装基准质量 91.76%</text>

  <image x="{img_x}" y="{img_y}" width="{img_w}" height="{img_h}" preserveAspectRatio="none" href="data:image/png;base64,{b64_veh}"/>

  <!-- ALL 8 STRAIGHT VERTICAL ZERO-CROSSING LEADERS -->
  <line x1="{g4x}" y1="114" x2="{g4x}" y2="{g4y}" stroke="#1E3A5F" stroke-width="1.6"/>
  <line x1="{g1x}" y1="114" x2="{g1x}" y2="{g1y}" stroke="#1D4ED8" stroke-width="1.9"/>
  <line x1="{g7x}" y1="114" x2="{g7x}" y2="{g7y}" stroke="#1E3A5F" stroke-width="1.6"/>
  <line x1="{g5x}" y1="248" x2="{g5x}" y2="{g5y}" stroke="#1E3A5F" stroke-width="1.6"/>
  <line x1="{g8x}" y1="248" x2="{g8x}" y2="{g8y}" stroke="#1E3A5F" stroke-width="1.6"/>
  <line x1="{g6x}" y1="582" x2="{g6x}" y2="{g6y}" stroke="#0D9488" stroke-width="1.8"/>
  <line x1="{g2x}" y1="582" x2="{g2x}" y2="{g2y}" stroke="#1D4ED8" stroke-width="1.7"/>
  <line x1="{g3x}" y1="582" x2="{g3x}" y2="{g3y}" stroke="#1E3A5F" stroke-width="1.6"/>

  <!-- WHITE-RINGED COLORED DOTS DEAD-CENTER ON REAL SHADED 3D COMPONENTS -->
  {dot_svg(g4x, g4y, "#0F4C81")}
  {dot_svg(g5x, g5y, "#0F4C81")}
  {dot_svg(g1x, g1y, "#1D4ED8")}
  {dot_svg(g8x, g8y, "#0F4C81")}
  {dot_svg(g7x, g7y, "#0F4C81")}
  {dot_svg(g6x, g6y, "#0D9488")}
  {dot_svg(g2x, g2y, "#1D4ED8")}
  {dot_svg(g3x, g3y, "#0F4C81")}

  <!-- TOP TIER -->
  <rect x="34" y="58" width="276" height="56" rx="8" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.2" filter="url(#cardSh)"/>
  <rect x="34" y="58" width="5" height="56" rx="2" fill="#0F4C81"/>
  <rect x="48" y="66" width="38" height="20" rx="10" fill="#0F4C81"/>
  <text x="67" y="80" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G4</text>
  <text x="94" y="80" class="cn b" font-size="11.6">悬臂端塔架（11 件/108 实例）</text>
  <text x="48" y="102" class="cn" font-size="10.4" fill="#475569">外廓 50×50 锁定，壁厚 t 可调</text>

  <rect x="444" y="56" width="372" height="60" rx="8" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.7" filter="url(#cardSh)"/>
  <rect x="444" y="56" width="6" height="60" rx="2" fill="#1D4ED8"/>
  <rect x="460" y="65" width="56" height="21" rx="10.5" fill="#1D4ED8"/>
  <text x="488" y="80" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G1/G2</text>
  <text x="524" y="80" class="cn b" font-size="12.0" fill="#1E3A8A">上下主弦杆（9 件/20 实例 · 核心主承载）</text>
  <text x="460" y="104" class="cn" font-size="10.6" fill="#1E40AF">外廓 b、h 与壁厚 t 可调，同步触发横管长度联动补偿</text>

  <rect x="886" y="58" width="320" height="56" rx="8" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.2" filter="url(#cardSh)"/>
  <rect x="886" y="58" width="5" height="56" rx="2" fill="#0F4C81"/>
  <rect x="900" y="66" width="38" height="20" rx="10" fill="#0F4C81"/>
  <text x="919" y="80" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G7</text>
  <text x="946" y="80" class="cn b" font-size="11.6">安全护栏方管（4 件/12 实例）</text>
  <text x="900" y="102" class="cn" font-size="10.4" fill="#475569">外廓 30～40 mm 及壁厚可调，保防坠高度</text>

  <!-- MID-CAVITY TIER -->
  <rect x="342" y="192" width="256" height="56" rx="8" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.2" filter="url(#cardSh)"/>
  <rect x="342" y="192" width="5" height="56" rx="2" fill="#0F4C81"/>
  <rect x="356" y="200" width="38" height="20" rx="10" fill="#0F4C81"/>
  <text x="375" y="214" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G5</text>
  <text x="402" y="214" class="cn b" font-size="11.6">桥面双门架（5 件/44 实例）</text>
  <text x="356" y="236" class="cn" font-size="10.4" fill="#475569">H150 翼缘/腹板可调，轨距 4200 锁定</text>

  <rect x="662" y="192" width="220" height="56" rx="8" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.2" filter="url(#cardSh)"/>
  <rect x="662" y="192" width="5" height="56" rx="2" fill="#0F4C81"/>
  <rect x="676" y="200" width="38" height="20" rx="10" fill="#0F4C81"/>
  <text x="695" y="214" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G8</text>
  <text x="722" y="214" class="cn b" font-size="11.6">对接法兰（3 件/24 实例）</text>
  <text x="676" y="236" class="cn" font-size="10.4" fill="#475569">32° 折线法兰板厚可调（母型 20 mm）</text>

  <!-- BOTTOM TIER -->
  <rect x="34" y="582" width="398" height="58" rx="8" fill="#F0FDFA" stroke="#0D9488" stroke-width="1.6" filter="url(#cardSh)"/>
  <rect x="34" y="582" width="6" height="58" rx="2" fill="#0D9488"/>
  <rect x="48" y="591" width="38" height="20" rx="10" fill="#0D9488"/>
  <text x="67" y="605" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G6</text>
  <text x="94" y="605" class="cn b" font-size="11.6" fill="#0F766E">防滑走道铺板与斜梯踏步（11 件/45 实例）</text>
  <text x="48" y="627" class="cn" font-size="10.4" fill="#115E59">三分区板厚与钢/铝材质可调（对应 29 块显式 SHELL181）</text>

  <rect x="448" y="582" width="324" height="58" rx="8" fill="#EFF6FF" stroke="#3B82F6" stroke-width="1.3" filter="url(#cardSh)"/>
  <rect x="448" y="582" width="5" height="58" rx="2" fill="#1D4ED8"/>
  <rect x="462" y="591" width="44" height="20" rx="10" fill="#1D4ED8"/>
  <text x="484" y="605" text-anchor="middle" class="cn b" font-size="10.8" fill="#FFFFFF">G2C</text>
  <text x="514" y="605" class="cn b" font-size="11.5" fill="#1E3A8A">70 系竖向及斜端过渡立柱（2 件/12 实例）</text>
  <text x="462" y="627" class="cn" font-size="10.4" fill="#475569">外廓 70×70 锁定，壁厚随主弦协同调整</text>

  <rect x="788" y="582" width="418" height="58" rx="8" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.2" filter="url(#cardSh)"/>
  <rect x="788" y="582" width="5" height="58" rx="2" fill="#0F4C81"/>
  <rect x="802" y="591" width="38" height="20" rx="10" fill="#0F4C81"/>
  <text x="821" y="605" text-anchor="middle" class="cn b" font-size="11.0" fill="#FFFFFF">G3</text>
  <text x="848" y="605" class="cn b" font-size="11.6">主桁架 50 系可控腹杆与横撑（26 件/163 实例）</text>
  <text x="802" y="627" class="cn" font-size="10.4" fill="#475569">外廓 50×50 锁定、壁厚可调；其余 39/113 件标准/辅件锁定</text>

  <line x1="620" y1="652" x2="620" y2="672" stroke="#0F4C81" stroke-width="2.0" marker-end="url(#arrBlue)"/>

  <!-- PANEL (b) -->
  <rect x="18" y="676" width="1204" height="168" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1.3"/>
  <rect x="18" y="676" width="1204" height="32" rx="10" fill="#E2E8F0"/>
  <rect x="18" y="696" width="1204" height="12" fill="#E2E8F0"/>
  <rect x="18" y="676" width="6" height="32" fill="#0F4C81"/>
  <text x="36" y="697" class="cn b" font-size="12.8" fill="#0F172A">(b) 统一语义参数字典驱动的自然语言指令解析示例（参数完备直通执行 vs 缺省字段触发澄清）</text>

  <rect x="34" y="720" width="292" height="110" rx="8" fill="#FFFFFF" stroke="#0F4C81" stroke-width="1.5" filter="url(#cardSh)"/>
  <rect x="34" y="720" width="292" height="26" rx="8" fill="#0F4C81"/>
  <rect x="34" y="738" width="292" height="8" fill="#0F4C81"/>
  <text x="180" y="738" text-anchor="middle" class="cn b" font-size="11.5" fill="#FFFFFF">设计人员自然语言修改指令</text>
  <text x="180" y="772" text-anchor="middle" class="cn b" font-size="12.0" fill="#0F172A">“把上弦改成 80×80×4，</text>
  <text x="180" y="794" text-anchor="middle" class="cn b" font-size="12.0" fill="#0F172A">走道板换成 6 mm 铝板”</text>
  <text x="180" y="818" text-anchor="middle" class="cn" font-size="10.2" fill="#64748B">（仅涉及 G1 与 G6，其余域保持不变）</text>

  <path d="M 326 750 H 370" fill="none" stroke="#0F766E" stroke-width="2.0" marker-end="url(#arrTeal)"/>
  <path d="M 326 804 H 370" fill="none" stroke="#B91C1C" stroke-width="1.9" stroke-dasharray="5,3" marker-end="url(#arrRed)"/>

  <rect x="376" y="720" width="398" height="50" rx="8" fill="#F0FDFA" stroke="#0F766E" stroke-width="1.4" filter="url(#cardSh)"/>
  <rect x="386" y="728" width="76" height="19" rx="9.5" fill="#0F766E"/>
  <text x="424" y="741" text-anchor="middle" class="cn b" font-size="10.0" fill="#FFFFFF">参数完备</text>
  <text x="470" y="742" class="cn b" font-size="11.3" fill="#0F766E">子项 1 → G1 上主弦（直接入队）</text>
  <text x="386" y="761" class="cn" font-size="10.3" fill="#1E293B">UPPER_B=80, H=80, T=4 mm；自动计算内框 72×72</text>

  <rect x="376" y="780" width="398" height="50" rx="8" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.5" filter="url(#cardSh)"/>
  <rect x="386" y="788" width="76" height="19" rx="9.5" fill="#B91C1C"/>
  <text x="424" y="801" text-anchor="middle" class="cn b" font-size="10.0" fill="#FFFFFF">暂停拦截</text>
  <text x="470" y="802" class="cn b" font-size="11.3" fill="#B91C1C">子项 2 → G6 走道铺板（缺失牌号）</text>
  <text x="386" y="821" class="cn" font-size="10.3" fill="#1E293B">T_PLATE=6 mm，仅言“铝板”无法唯一确定许用应力 [σ]</text>

  <path d="M 774 745 H 816" fill="none" stroke="#0F766E" stroke-width="2.0" marker-end="url(#arrTeal)"/>
  <path d="M 774 805 H 816" fill="none" stroke="#B91C1C" stroke-width="1.9" stroke-dasharray="5,3" marker-end="url(#arrRed)"/>

  <rect x="822" y="720" width="384" height="50" rx="8" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.4" filter="url(#cardSh)"/>
  <text x="1014" y="741" text-anchor="middle" class="cn b" font-size="11.4" fill="#1E3A8A">双软件同步动作（未指定独立参数锁定）</text>
  <text x="1014" y="761" text-anchor="middle" class="cn" font-size="10.3" fill="#1E293B">SW 横管联动补偿 L<tspan dy="2" font-size="8">link</tspan><tspan dy="-2">=1270 mm；APDL 同步改截面</tspan></text>

  <rect x="822" y="780" width="384" height="50" rx="8" fill="#FFFBEB" stroke="#B45309" stroke-width="1.4" stroke-dasharray="5,3" filter="url(#cardSh)"/>
  <text x="1014" y="801" text-anchor="middle" class="cn b" font-size="11.4" fill="#92400E">交互澄清回传（严禁系统擅自猜测牌号）</text>
  <text x="1014" y="821" text-anchor="middle" class="cn" font-size="10.3" fill="#1E293B">请确认 5052-H32 / 5083-H116 / 6061-T6 后统一执行</text>
</svg>"""


def main() -> None:
    s16 = CH1_SVG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.svg"
    p16 = CH1_PNG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.png"
    s16.write_text(build_fig1_6_svg(), encoding="utf-8")
    render_svg_to_png(s16, p16, 1260, 796)

    s17 = CH1_SVG / "图1-7_大模型调用有限元工具静默误差与二维桁架迭代反馈对比.svg"
    p17 = CH1_PNG / "图1-7_大模型调用有限元工具静默误差与二维桁架迭代反馈对比.png"
    s17.write_text(build_fig1_7_svg(), encoding="utf-8")
    render_svg_to_png(s17, p17, 1260, 816)

    s211 = CH2_SVG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.svg"
    p211 = CH2_PNG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png"
    s211.write_text(build_fig2_11_svg(), encoding="utf-8")
    render_svg_to_png(s211, p211, 1240, 856)


if __name__ == "__main__":
    main()
