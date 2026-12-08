# -*- coding: utf-8 -*-
"""
Build 3 publication-grade monochrome vector SVGs + 600-DPI PNGs for Round-4 polish:
  1. Fig 1-6: CAD-Llama SPCC parametric CAD text-driven editing (single clean case, ref [31] Fig 6)
  2. Fig 1-7: Dual-panel MechAgents silent semantic error (ref [42] Fig 2) + Jadhav 2D truss FEM loop & Pareto front (ref [57] Fig 1 & 8)
  3. Fig 2-11 (NEW): G1-G8 8-Domain Parametric Assembly Map (clean cropped 3D CAD wireframe, 74/113 parts, 451/714 instances, 91.76% baseline mass) + Real Natural Language Instruction Mapping & Clarification Example
"""
from __future__ import annotations

import base64
import io
import os
import subprocess
import tempfile
from pathlib import Path
import numpy as np
from PIL import Image

CH1_BUNDLE = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总")
CH1_PNG = CH1_BUNDLE / "01_论文终版高清图_600DPI"
CH1_SVG = CH1_BUNDLE / "02_纯矢量可编辑源文件_SVG"

CH2_BUNDLE = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总")
CH2_PNG = CH2_BUNDLE / "01_论文终版高清图_600DPI"
CH2_SVG = CH2_BUNDLE / "03_矢量可编辑源文件_SVG与HTML"

TMP_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\round4_fig_tmp")
TMP_DIR.mkdir(parents=True, exist_ok=True)

RAW_ZONES_PNG = Path(r"E:\反力架\反力架\三六重工v2\LlmWpfPrototype\Assets\FiveDomain\fig_vehicle_editable_zones.png")


def render_svg_to_png(svg_path: Path, png_path: Path, w_px: int, h_px: int) -> None:
    edge_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    browser = next((p for p in edge_candidates if os.path.exists(p)), None)
    if not browser:
        raise RuntimeError("No headless Chromium/Edge found.")
    svg_txt = svg_path.read_text(encoding="utf-8")
    html = f"""<!doctype html><html><head><meta charset="utf-8"><style>
    *{{margin:0;padding:0;box-sizing:border-box;}}
    html,body{{width:{w_px}px;height:{h_px}px;background:#fff;overflow:hidden;}}
    svg{{display:block;width:{w_px}px;height:{h_px}px;}}
    </style></head><body>{svg_txt}</body></html>"""
    with tempfile.TemporaryDirectory(prefix="r4_svg_", ignore_cleanup_errors=True) as td:
        tdir = Path(td)
        html_path = tdir / "page.html"
        raw_png = tdir / "shot.png"
        profile_dir = tdir / "prof"
        html_path.write_text(html, encoding="utf-8")
        cmd = [
            browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            f"--user-data-dir={profile_dir}",
            f"--window-size={w_px},{h_px + 120}",
            "--force-device-scale-factor=3",
            f"--screenshot={raw_png}",
            html_path.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not raw_png.exists():
            raise RuntimeError(
                f"Headless browser failed ({browser}, rc={res.returncode}, exists={raw_png.exists()}): {res.stderr[:500]}"
            )
        im = Image.open(raw_png).convert("RGB")
        im.load()
    raw_w, raw_h = im.size
    print(f"  raw capture {svg_path.stem}: {raw_w}x{raw_h} (expected >= {w_px*3}x{h_px*3})")
    arr = np.asarray(im)
    mask = np.any(arr < 252, axis=2)
    ys, xs = np.where(mask)
    if len(ys) > 0:
        pad = 24
        y0, y1 = max(0, int(ys.min()) - pad), min(arr.shape[0], int(ys.max()) + pad)
        x0, x1 = max(0, int(xs.min()) - pad), min(arr.shape[1], int(xs.max()) + pad)
        im = im.crop((x0, y0, x1, y1))
    im.save(png_path, dpi=(600, 600))
    print(f"RENDERED 600DPI PNG -> {png_path.name} ({im.size[0]}x{im.size[1]})")


# ==============================================================================
# 1. FIG 1-6: CAD-Llama SPCC Text-Driven Parametric Editing (Single Clean Case)
# ==============================================================================
FIG1_6_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 365" width="1160" height="365">
  <defs>
    <style>
      .cn { font-family: "SimSun", "宋体", serif; fill: #000000; }
      .en { font-family: "Times New Roman", serif; fill: #000000; }
      .code { font-family: "Consolas", "Courier New", monospace; fill: #000000; }
      .b { font-weight: 700; }
      .acc { fill: #B91C1C; }
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
    <pattern id="hatchRed" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="#B91C1C" stroke-width="1.0"/>
    </pattern>
  </defs>

  <!-- Panel 1: Original Parametric Part (Isometric Bracket) -->
  <rect x="20" y="18" width="320" height="328" fill="none" stroke="#000000" stroke-width="1.3"/>
  <line x1="20" y1="46" x2="340" y2="46" stroke="#000000" stroke-width="0.9"/>
  <text x="180" y="37" text-anchor="middle" class="cn b" font-size="13.2">(a) 原始参数化三维零件与 <tspan class="en">SPCC</tspan> 序列</text>

  <!-- Isometric Base Plate + Vertical Flange (Same exact viewpoint as Panel 3!) -->
  <g transform="translate(88, 72)">
    <!-- Base plate isometric prism -->
    <polygon points="10,98 118,136 184,96 76,58" fill="#F8FAFC" stroke="#000000" stroke-width="1.35"/>
    <polygon points="10,98 118,136 118,154 10,116" fill="#FFFFFF" stroke="#000000" stroke-width="1.35"/>
    <polygon points="118,136 184,96 184,114 118,154" fill="#F1F5F9" stroke="#000000" stroke-width="1.35"/>
    <!-- Left vertical lug (unchanged module 1) -->
    <polygon points="28,84 64,97 96,77 60,64" fill="#FFFFFF" stroke="#000000" stroke-width="1.25"/>
    <polygon points="28,84 28,22 64,35 64,97" fill="#FFFFFF" stroke="#000000" stroke-width="1.25"/>
    <polygon points="64,35 96,15 96,77 64,97" fill="#F1F5F9" stroke="#000000" stroke-width="1.25"/>
    <polygon points="28,22 64,35 96,15 60,2" fill="#F8FAFC" stroke="#000000" stroke-width="1.25"/>
    <!-- Existing through hole on vertical lug -->
    <ellipse cx="46" cy="57" rx="8" ry="11" transform="rotate(-18 46 57)" fill="#FFFFFF" stroke="#000000" stroke-width="1.15"/>
    <!-- Dashed coordinate indicator -->
    <text x="92" y="170" text-anchor="middle" class="cn" font-size="11.0">既有基础几何（底板 + 侧耳通孔）</text>
  </g>
  <!-- SPCC code box -->
  <rect x="34" y="256" width="292" height="76" fill="none" stroke="#000000" stroke-width="0.9" stroke-dasharray="4,2.5"/>
  <text x="44" y="274" class="code" font-size="10.2"># Module 1: Base Plate (Extrude)</text>
  <text x="44" y="291" class="code" font-size="10.2">sketch_1 = Rect(0, 0, L=120, W=70)</text>
  <text x="44" y="308" class="code" font-size="10.2"># Module 2: Side Lug &amp; Bore</text>
  <text x="44" y="324" class="code" font-size="10.2">extrude_2(H=62); cut_hole(D=18)</text>

  <!-- Arrow 1 -> 2 -->
  <line x1="340" y1="182" x2="394" y2="182" stroke="#000000" stroke-width="1.5" marker-end="url(#arr)"/>

  <!-- Panel 2: Natural Language Editing Instruction & CAD-Llama-INS -->
  <rect x="398" y="18" width="364" height="328" fill="none" stroke="#000000" stroke-width="1.3" stroke-dasharray="5,3"/>
  <line x1="398" y1="46" x2="762" y2="46" stroke="#000000" stroke-width="0.9"/>
  <text x="580" y="37" text-anchor="middle" class="cn b" font-size="13.2">(b) 文本编辑指令与 <tspan class="en">CAD-Llama-INS</tspan> 局部改写</text>

  <rect x="416" y="64" width="328" height="72" fill="none" stroke="#000000" stroke-width="1.25"/>
  <text x="580" y="84" text-anchor="middle" class="cn b" font-size="12.0">自然语言编辑指令（增设局部特征）</text>
  <text x="580" y="106" text-anchor="middle" class="cn" font-size="11.2">“在右侧底板上表面新增带同心通孔的矩形凸台，</text>
  <text x="580" y="124" text-anchor="middle" class="cn" font-size="11.2">原有底板轮廓与左侧耳板通孔参数保持不变”</text>

  <line x1="580" y1="136" x2="580" y2="162" stroke="#000000" stroke-width="1.35" marker-end="url(#arr)"/>

  <!-- Double-line core model box -->
  <rect x="416" y="166" width="328" height="62" fill="none" stroke="#000000" stroke-width="1.6"/>
  <rect x="419.5" y="169.5" width="321" height="55" fill="none" stroke="#000000" stroke-width="0.7"/>
  <text x="580" y="191" text-anchor="middle" class="cn b" font-size="12.2"><tspan class="en">CAD-Llama-INS</tspan> 指令微调模型</text>
  <text x="580" y="213" text-anchor="middle" class="cn" font-size="11.0">锁定既有 <tspan class="en">Module 1~2</tspan> 代码，仅增量生成目标模块</text>

  <line x1="580" y1="228" x2="580" y2="252" stroke="#000000" stroke-width="1.35" marker-end="url(#arr)"/>

  <rect x="416" y="256" width="328" height="76" fill="none" stroke="#B91C1C" stroke-width="1.2"/>
  <text x="426" y="274" class="code acc" font-size="10.2">+ # Module 3: Added Right Boss (Edited)</text>
  <text x="426" y="291" class="code acc" font-size="10.2">+ sketch_3 = Rect(x=68, y=14, 38, 42)</text>
  <text x="426" y="308" class="code acc" font-size="10.2">+ extrude_3(H=28, op='Join')</text>
  <text x="426" y="324" class="code acc" font-size="10.2">+ cut_hole_3(center=(87,35), D=16)</text>

  <!-- Arrow 2 -> 3 -->
  <line x1="762" y1="182" x2="816" y2="182" stroke="#000000" stroke-width="1.5" marker-end="url(#arr)"/>

  <!-- Panel 3: Edited Parametric Part (Exact Same Isometric Viewpoint + 1 Accent Highlight) -->
  <rect x="820" y="18" width="320" height="328" fill="none" stroke="#000000" stroke-width="1.3"/>
  <line x1="820" y1="46" x2="1140" y2="46" stroke="#000000" stroke-width="0.9"/>
  <text x="980" y="37" text-anchor="middle" class="cn b" font-size="13.2">(c) 同视角编辑结果（强调色标示变化部位）</text>

  <g transform="translate(888, 72)">
    <!-- Unchanged base plate -->
    <polygon points="10,98 118,136 184,96 76,58" fill="#F8FAFC" stroke="#000000" stroke-width="1.35"/>
    <polygon points="10,98 118,136 118,154 10,116" fill="#FFFFFF" stroke="#000000" stroke-width="1.35"/>
    <polygon points="118,136 184,96 184,114 118,154" fill="#F1F5F9" stroke="#000000" stroke-width="1.35"/>
    <!-- Unchanged left vertical lug -->
    <polygon points="28,84 64,97 96,77 60,64" fill="#FFFFFF" stroke="#000000" stroke-width="1.25"/>
    <polygon points="28,84 28,22 64,35 64,97" fill="#FFFFFF" stroke="#000000" stroke-width="1.25"/>
    <polygon points="64,35 96,15 96,77 64,97" fill="#F1F5F9" stroke="#000000" stroke-width="1.25"/>
    <polygon points="28,22 64,35 96,15 60,2" fill="#F8FAFC" stroke="#000000" stroke-width="1.25"/>
    <ellipse cx="46" cy="57" rx="8" ry="11" transform="rotate(-18 46 57)" fill="#FFFFFF" stroke="#000000" stroke-width="1.15"/>

    <!-- ADDED FEATURE (Highlighted in single crisp crimson accent + hatching!) -->
    <polygon points="88,108 130,123 130,89 88,74" fill="url(#hatchRed)" stroke="#B91C1C" stroke-width="1.6"/>
    <polygon points="130,123 164,102 164,68 130,89" fill="#FEE2E2" stroke="#B91C1C" stroke-width="1.6"/>
    <polygon points="88,74 130,89 164,68 122,53" fill="#FEF2F2" stroke="#B91C1C" stroke-width="1.6"/>
    <!-- Concentric hole on top of added boss -->
    <ellipse cx="126" cy="71" rx="12" ry="7.5" fill="#FFFFFF" stroke="#B91C1C" stroke-width="1.5"/>

    <!-- Callout pointing to added boss -->
    <line x1="146" y1="62" x2="176" y2="30" stroke="#B91C1C" stroke-width="1.1"/>
    <text x="178" y="25" text-anchor="end" class="cn b acc" font-size="10.8">新增凸台与通孔</text>
    <text x="92" y="170" text-anchor="middle" class="cn" font-size="11.0">其余基础几何（底板与侧耳）严格不变</text>
  </g>

  <rect x="834" y="256" width="292" height="76" fill="none" stroke="#000000" stroke-width="0.9"/>
  <text x="980" y="278" text-anchor="middle" class="cn b" font-size="11.5">方法能力与对本文的启示</text>
  <text x="980" y="299" text-anchor="middle" class="cn" font-size="10.8">• 验证了自然语言到局部参数代码的精准编辑</text>
  <text x="980" y="319" text-anchor="middle" class="cn" font-size="10.8">• 局限：聚焦单零件外形，缺装配与力学约束</text>
</svg>"""


# ==============================================================================
# 2. FIG 1-7: Dual-Panel MechAgents (Ref [42] Fig 2) + Jadhav (Ref [57] Fig 1, 8)
# ==============================================================================
FIG1_7_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 455" width="1200" height="455">
  <defs>
    <style>
      .cn { font-family: "SimSun", "宋体", serif; fill: #000000; }
      .en { font-family: "Times New Roman", serif; fill: #000000; }
      .it { font-family: "Times New Roman", serif; font-style: italic; fill: #000000; }
      .b  { font-weight: 700; }
      .acc { fill: #B91C1C; }
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
    <marker id="arrRed" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#B91C1C"/>
    </marker>
  </defs>

  <!-- LEFT PANEL (a): MechAgents Silent Semantic Error Case (Ref [42] Fig 2) -->
  <rect x="20" y="16" width="564" height="378" fill="none" stroke="#000000" stroke-width="1.35"/>
  <line x1="20" y1="46" x2="584" y2="46" stroke="#000000" stroke-width="0.9"/>
  <text x="302" y="36" text-anchor="middle" class="cn b" font-size="13.2">(a) <tspan class="en">MechAgents</tspan> 线弹性求解静默语义错误案例（据文献[42]图 2 改绘）</text>

  <!-- Step 1: User Task -->
  <rect x="44" y="62" width="516" height="46" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="302" y="81" text-anchor="middle" class="cn b" font-size="11.8">1. 用户力学求解任务</text>
  <text x="302" y="99" text-anchor="middle" class="cn" font-size="11.0">建立二维线弹性板 <tspan class="en">FEniCS</tspan> 模型，计算并提取<tspan class="b">面内剪应力 <tspan class="it">σ</tspan><tspan dy="2" font-size="8.5" class="it">xy</tspan></tspan></text>

  <line x1="302" y1="108" x2="302" y2="132" stroke="#000000" stroke-width="1.35" marker-end="url(#arr)"/>

  <!-- Step 2: Code Gen & Execution (Silent Error!) -->
  <rect x="44" y="136" width="244" height="82" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="166" y="156" text-anchor="middle" class="cn b" font-size="11.6">2. 多智能体自动生成脚本</text>
  <text x="166" y="176" text-anchor="middle" class="cn" font-size="10.8">编写 <tspan class="en">FEniCS</tspan> 求解与后处理代码</text>
  <text x="166" y="195" text-anchor="middle" class="cn acc b" font-size="10.8">错误：将输出量误写为</text>
  <text x="166" y="211" text-anchor="middle" class="en acc b" font-size="10.8">von Mises 等效应力</text>

  <line x1="288" y1="177" x2="312" y2="177" stroke="#000000" stroke-width="1.35" marker-end="url(#arr)"/>

  <rect x="316" y="136" width="244" height="82" fill="none" stroke="#B91C1C" stroke-width="1.5"/>
  <text x="438" y="156" text-anchor="middle" class="cn b acc" font-size="11.6">3. 静默语义失效（关键隐患）</text>
  <text x="438" y="176" text-anchor="middle" class="cn" font-size="10.8">脚本语法正确、运行<tspan class="b">零报错完成</tspan></text>
  <text x="438" y="195" text-anchor="middle" class="cn" font-size="10.8">智能体误判“任务已成功交付”</text>
  <text x="438" y="211" text-anchor="middle" class="cn acc" font-size="10.5">（物理输出量与需求完全错位）</text>

  <!-- Step 4: Human Intervention -> Re-run -->
  <path d="M 438 218 V 248" fill="none" stroke="#B91C1C" stroke-width="1.3" stroke-dasharray="4,2.5" marker-end="url(#arrRed)"/>
  <text x="448" y="238" class="cn acc" font-size="10.5">人工核查发现物理量错误</text>

  <rect x="44" y="252" width="516" height="54" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <text x="302" y="273" text-anchor="middle" class="cn b" font-size="11.6">4. 人工指正 → 重写后处理脚本并重算提取正确 <tspan class="it">σ</tspan><tspan dy="2" font-size="8.5" class="it">xy</tspan></text>
  <text x="302" y="295" text-anchor="middle" class="cn" font-size="10.8">仅在外部指出错误后才修正代码；缺乏独立确定性物理量校核机制</text>

  <!-- Key takeaway box inside Panel (a) -->
  <rect x="44" y="320" width="516" height="58" fill="none" stroke="#000000" stroke-width="1.4"/>
  <rect x="47" y="323" width="510" height="52" fill="none" stroke="#000000" stroke-width="0.65"/>
  <text x="302" y="343" text-anchor="middle" class="cn b" font-size="11.5">对本文的核心启示（为什么不能让大模型直接写原生求解脚本）</text>
  <text x="302" y="363" text-anchor="middle" class="cn" font-size="10.8">必须严格隔离“脚本可运行”与“力学物理正确”，固化锁定模板并独立校核力学输出</text>

  <!-- RIGHT PANEL (b): Jadhav et al. 2D Truss FEM Feedback Loop & Pareto Front (Ref [57] Fig 1 & 8) -->
  <rect x="616" y="16" width="564" height="378" fill="none" stroke="#000000" stroke-width="1.35"/>
  <line x1="616" y1="46" x2="1180" y2="46" stroke="#000000" stroke-width="0.9"/>
  <text x="898" y="36" text-anchor="middle" class="cn b" font-size="13.2">(b) 二维桁架 <tspan class="en">LLM</tspan>—有限元闭环反馈与 <tspan class="en">Pareto</tspan> 前沿（据文献[57]图 1、图 8 改绘）</text>

  <!-- Top Loop: Propose -> FEM -> Feedback -->
  <rect x="638" y="62" width="152" height="62" fill="none" stroke="#000000" stroke-width="1.25"/>
  <text x="714" y="83" text-anchor="middle" class="cn b" font-size="11.6">1. <tspan class="en">LLM</tspan> 提出方案</text>
  <text x="714" y="102" text-anchor="middle" class="cn" font-size="10.5">生成二维桁架拓扑与</text>
  <text x="714" y="117" text-anchor="middle" class="cn" font-size="10.5">离散杆件截面组合</text>

  <line x1="790" y1="93" x2="820" y2="93" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <rect x="824" y="62" width="152" height="62" fill="none" stroke="#000000" stroke-width="1.25"/>
  <text x="900" y="83" text-anchor="middle" class="cn b" font-size="11.6">2. 有限元定量评价</text>
  <text x="900" y="102" text-anchor="middle" class="cn" font-size="10.5">计算二维杆系总质量</text>
  <text x="900" y="117" text-anchor="middle" class="cn" font-size="10.5">与最大杆件轴向应力</text>

  <line x1="976" y1="93" x2="1006" y2="93" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <rect x="1010" y="62" width="150" height="62" fill="none" stroke="#000000" stroke-width="1.25"/>
  <text x="1085" y="83" text-anchor="middle" class="cn b" font-size="11.6">3. 按反馈迭代修正</text>
  <text x="1085" y="102" text-anchor="middle" class="cn" font-size="10.5">写入历史排序提示词</text>
  <text x="1085" y="117" text-anchor="middle" class="cn" font-size="10.5">引导下一轮减重/降应力</text>

  <!-- Feedback return arrow -->
  <path d="M 1085 124 V 146 H 714 V 128" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3" marker-end="url(#arr)"/>
  <rect x="822" y="137" width="156" height="16" fill="#FFFFFF"/>
  <text x="900" y="149" text-anchor="middle" class="cn" font-size="10.2">历史评价反馈驱动多轮迭代</text>

  <!-- Bottom Split inside (b): Left 2D Truss Schematic | Right Mass vs Max Stress Pareto Front -->
  <!-- Left Mini Schematic: 2D Truss -->
  <rect x="638" y="164" width="234" height="148" fill="none" stroke="#000000" stroke-width="1.0" stroke-dasharray="4,2.5"/>
  <text x="755" y="182" text-anchor="middle" class="cn b" font-size="11.2">研究对象：简化二维平面桁架</text>
  <g transform="translate(656, 200)">
    <!-- 2D Pratt/Warren truss geometry -->
    <line x1="12" y1="74" x2="188" y2="74" stroke="#000000" stroke-width="2.0"/>
    <line x1="48" y1="22" x2="152" y2="22" stroke="#000000" stroke-width="2.0"/>
    <line x1="12" y1="74" x2="48" y2="22" stroke="#000000" stroke-width="1.6"/>
    <line x1="48" y1="22" x2="100" y2="74" stroke="#000000" stroke-width="1.4"/>
    <line x1="100" y1="74" x2="152" y2="22" stroke="#000000" stroke-width="1.4"/>
    <line x1="152" y1="22" x2="188" y2="74" stroke="#000000" stroke-width="1.6"/>
    <line x1="48" y1="22" x2="48" y2="74" stroke="#000000" stroke-width="1.2"/>
    <line x1="152" y1="22" x2="152" y2="74" stroke="#000000" stroke-width="1.2"/>
    <!-- Nodes -->
    <circle cx="12" cy="74" r="3" fill="#000000"/>
    <circle cx="48" cy="74" r="3" fill="#000000"/>
    <circle cx="100" cy="74" r="3" fill="#000000"/>
    <circle cx="152" cy="74" r="3" fill="#000000"/>
    <circle cx="188" cy="74" r="3" fill="#000000"/>
    <circle cx="48" cy="22" r="3" fill="#000000"/>
    <circle cx="152" cy="22" r="3" fill="#000000"/>
    <!-- Supports -->
    <polygon points="12,77 5,89 19,89" fill="none" stroke="#000000" stroke-width="1.2"/>
    <polygon points="188,77 181,89 195,89" fill="none" stroke="#000000" stroke-width="1.2"/>
    <!-- Downward load arrow -->
    <line x1="100" y1="2" x2="100" y2="66" stroke="#B91C1C" stroke-width="1.5" marker-end="url(#arrRed)"/>
    <text x="108" y="14" class="it acc b" font-size="11.5">F</text>
    <text x="100" y="104" text-anchor="middle" class="cn" font-size="10.2">仅二维杆系节点与截面面积，无实体装配</text>
  </g>

  <!-- Right Mini Schematic: Mass vs Max Stress Pareto Front (Ref [57] Fig 8 axes!) -->
  <rect x="886" y="164" width="274" height="148" fill="none" stroke="#000000" stroke-width="1.0" stroke-dasharray="4,2.5"/>
  <text x="1023" y="182" text-anchor="middle" class="cn b" font-size="11.2">多目标权衡：质量—最大应力 <tspan class="en">Pareto</tspan> 前沿</text>
  <g transform="translate(920, 194)">
    <!-- Axes: X = Mass, Y = Max Stress -->
    <line x1="14" y1="90" x2="218" y2="90" stroke="#000000" stroke-width="1.2" marker-end="url(#arr)"/>
    <line x1="14" y1="90" x2="14" y2="4" stroke="#000000" stroke-width="1.2" marker-end="url(#arr)"/>
    <text x="218" y="106" text-anchor="end" class="cn" font-size="10.0">结构质量 <tspan class="it">M</tspan></text>
    <text x="20" y="13" class="cn" font-size="10.0">最大应力 <tspan class="it">σ</tspan><tspan dy="2" font-size="7.5">max</tspan></text>
    <!-- Allowable stress horizontal dashed line -->
    <line x1="14" y1="30" x2="210" y2="30" stroke="#000000" stroke-width="0.85" stroke-dasharray="4,2.5"/>
    <text x="208" y="25" text-anchor="end" class="cn" font-size="9.4">许用应力限值</text>
    <!-- Dominated explored candidates (open circles, cleanly above curve) -->
    <circle cx="86" cy="21" r="2.8" fill="#FFFFFF" stroke="#000000" stroke-width="1.0"/>
    <circle cx="118" cy="36" r="2.8" fill="#FFFFFF" stroke="#000000" stroke-width="1.0"/>
    <circle cx="146" cy="44" r="2.8" fill="#FFFFFF" stroke="#000000" stroke-width="1.0"/>
    <circle cx="174" cy="40" r="2.8" fill="#FFFFFF" stroke="#000000" stroke-width="1.0"/>
    <circle cx="196" cy="54" r="2.8" fill="#FFFFFF" stroke="#000000" stroke-width="1.0"/>
    <!-- Pareto front curve (solid crisp curve + filled points) -->
    <path d="M 46 18 Q 76 58, 128 72 T 198 81" fill="none" stroke="#000000" stroke-width="1.6"/>
    <circle cx="46" cy="18" r="3.4" fill="#000000"/>
    <circle cx="72" cy="46" r="3.4" fill="#B91C1C"/>
    <circle cx="106" cy="64" r="3.4" fill="#000000"/>
    <circle cx="148" cy="75" r="3.4" fill="#000000"/>
    <circle cx="194" cy="80" r="3.4" fill="#000000"/>
    <!-- Clean non-overlapping label in open space below-left of curve -->
    <line x1="69" y1="49" x2="54" y2="66" stroke="#B91C1C" stroke-width="0.9"/>
    <text x="20" y="77" class="cn b acc" font-size="9.6">Pareto 前沿解</text>
  </g>

  <!-- Key takeaway box inside Panel (b) -->
  <rect x="638" y="320" width="522" height="58" fill="none" stroke="#000000" stroke-width="1.4"/>
  <rect x="641" y="323" width="516" height="52" fill="none" stroke="#000000" stroke-width="0.65"/>
  <text x="899" y="343" text-anchor="middle" class="cn b" font-size="11.5">对本文的核心启示（从二维杆系反馈拓展至三维重型装备）</text>
  <text x="899" y="363" text-anchor="middle" class="cn" font-size="10.8">桥梁检查车须同步驱动三维实体总装与有限元，并补充接口干涉、局部踩踏与代理门禁</text>

  <!-- Shared bottom synthesis strip -->
  <rect x="20" y="408" width="1160" height="34" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <text x="600" y="429" text-anchor="middle" class="cn" font-size="11.4"><tspan class="b">对比小结：</tspan>左图说明自由代码生成存在静默力学偏差，右图验证了有限元反馈可引导桁架迭代；二者共同引出本文“参数范围受控 + 独立力学门禁 + 双模型同步”的设计路线</text>
</svg>"""


# ==============================================================================
# 3. FIG 2-11 (NEW): G1-G8 8-Domain Parametric Assembly + Real NL Instruction
# ==============================================================================
def build_fig2_11_svg() -> str:
    # Crop ONLY the crisp gray 3D CAD assembly wireframe from fig_vehicle_editable_zones.png
    im = Image.open(RAW_ZONES_PNG).convert("RGB")
    w, h = im.size  # 1920 x 1080 typically — let's inspect & cleanly crop CAD wireframe
    # Remove top header/cards and bottom cards so ONLY pure 3D wireframe sits on clean white background
    # Let's detect where the wireframe is by masking out the blue/green/white callout boxes cleanly!
    arr = np.asarray(im).copy()
    # Regions of the original image containing UI header/cards (fractional coords):
    # Top banner: y < 0.08*h; Top cards: y < 0.34*h and x > 0.22*w and x < 0.87*w (keep left/right towers!)
    # Bottom cards + footer: y > 0.78*h
    # Even cleaner: turn pixels that are strongly colored (blue/teal/green UI badges & leader dots) or in known card rects to pure white!
    # Let's check exact coordinates dynamically via a clean bounding wipe of the 8 old UI card boxes:
    def wipe(x0f, y0f, x1f, y1f):
        arr[int(y0f * h):int(y1f * h), int(x0f * w):int(x1f * w)] = 255

    wipe(0.00, 0.00, 1.00, 0.085)  # Top navy banner
    wipe(0.21, 0.085, 0.86, 0.215)  # Top 3 cards (4, 1, 7)
    wipe(0.26, 0.215, 0.73, 0.345)  # Mid-top 2 cards (5, 8)
    wipe(0.00, 0.780, 1.00, 1.000)  # Bottom 3 cards (6, 3, 2) + footer strip
    # Also wipe old straight leader lines & colored circles without touching the gray wireframe:
    # Old leader dots/lines had distinctive saturated blue/green colors (|R-B| > 25 or |G-R| > 25)
    r_c, g_c, b_c = arr[:, :, 0].astype(int), arr[:, :, 1].astype(int), arr[:, :, 2].astype(int)
    sat = np.maximum(np.maximum(np.abs(r_c - g_c), np.abs(g_c - b_c)), np.abs(r_c - b_c))
    # Any saturated pixel (colored dot/badge/frame) -> white
    arr[sat > 24] = 255
    # Also wipe vertical black leader segments that extended above/below the wireframe:
    wipe(0.20, 0.14, 0.24, 0.25)   # card 4 stub
    wipe(0.51, 0.19, 0.52, 0.58)   # card 1 vertical stub -> wait keep truss! Let's only wipe pure above-truss gap
    wipe(0.42, 0.34, 0.46, 0.57)   # card 5 vertical stub (between mid-top card and truss)
    wipe(0.51, 0.20, 0.525, 0.52)  # card 1 vertical stub above truss
    wipe(0.60, 0.34, 0.625, 0.57)  # card 8 vertical stub
    wipe(0.70, 0.20, 0.74, 0.55)   # card 7 vertical stub
    wipe(0.28, 0.60, 0.30, 0.78)   # card 6 vertical stub below truss
    wipe(0.40, 0.66, 0.42, 0.78)   # card 3 vertical stub
    wipe(0.71, 0.66, 0.73, 0.78)   # card 2 vertical stub

    # Exact crop & mathematically exact SVG coordinate transform for all 8 real CAD anchors!
    crop_x0, crop_x1 = 400, 2680   # crop_w = 2280
    crop_y0, crop_y1 = 260, 1410   # crop_h = 1150
    crop_w = crop_x1 - crop_x0
    crop_h = crop_y1 - crop_y0
    crop_im = Image.fromarray(arr[crop_y0:crop_y1, crop_x0:crop_x1])
    carr = np.asarray(crop_im).astype(float)
    gray = 0.299 * carr[:, :, 0] + 0.587 * carr[:, :, 1] + 0.114 * carr[:, :, 2]
    dark = np.where(gray < 240, np.clip(gray * 0.78, 0, 255), 255.0).astype(np.uint8)
    clean_im = Image.fromarray(np.stack([dark, dark, dark], axis=-1))

    buf = io.BytesIO()
    clean_im.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    img_x, img_y = 252.0, 114.0
    img_w = 735.0
    img_h = round(img_w * crop_h / crop_w, 1)  # 370.7 px (exact aspect match -> ZERO shrink!)

    def pt(ox: float, oy: float) -> tuple[float, float]:
        return (
            round(img_x + (ox - crop_x0) * (img_w / crop_w), 1),
            round(img_y + (oy - crop_y0) * (img_h / crop_h), 1),
        )

    # Exact pixel anchors extracted from original fig_vehicle_editable_zones.png
    g4x, g4y = pt(566.5, 593.9)     # Left end tower
    g5x, g5y = pt(1386.0, 1048.5)   # Mid-span H150 portal
    g1x, g1y = pt(1583.1, 1171.7)   # Mid-span main chord
    g8x, g8y = pt(1910.1, 1177.9)   # Right bend splice flange
    g7x, g7y = pt(2238.1, 1003.6)   # Right span guardrail
    g6x, g6y = pt(900.9, 1056.5)    # Left inclined walkway plates
    g2x, g2y = pt(1273.9, 1234.5)   # Left bend 70-series transition column
    g3x, g3y = pt(2184.9, 1190.5)   # Right span 50-series web

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 1240 756" width="1240" height="756">
  <defs>
    <style>
      .cn {{ font-family: "SimSun", "宋体", serif; fill: #000000; }}
      .en {{ font-family: "Times New Roman", serif; fill: #000000; }}
      .it {{ font-family: "Times New Roman", serif; font-style: italic; fill: #000000; }}
      .b  {{ font-weight: 700; }}
      .acc {{ fill: #B91C1C; }}
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
    <marker id="dot" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6.5" markerHeight="6.5">
      <circle cx="5" cy="5" r="3.6" fill="#B91C1C"/>
    </marker>
  </defs>

  <!-- TOP FRAME: (a) G1~G8 8-Domain Parametric Assembly Map -->
  <rect x="20" y="14" width="1200" height="538" fill="none" stroke="#000000" stroke-width="1.3"/>
  <line x1="20" y1="42" x2="1220" y2="42" stroke="#000000" stroke-width="0.9"/>
  <text x="620" y="33" text-anchor="middle" class="cn b" font-size="13.2">(a) <tspan class="en">G1～G8</tspan> 八结构域三维总装参数化映射（白名单实控 <tspan class="en">74/113</tspan> 独立零件 · <tspan class="en">451/714</tspan> 实例 · 占总装基准质量 <tspan class="en">91.76%</tspan>）</text>

  <!-- Embedded Clean Grayscale 3D SolidWorks CAD Assembly Wireframe (EXACT Aspect Match!) -->
  <image x="{img_x}" y="{img_y}" width="{img_w}" height="{img_h}" preserveAspectRatio="none" href="data:image/png;base64,{b64}"/>

  <!-- TOP ROW CALLOUTS IN STRICT MONOTONIC LEFT-TO-RIGHT ORDER: G4 | G5 | G1/G2 | G8 | G7 -->
  <!-- 1. G4 Left Tower (routed cleanly below top boxes at y=108, zero crossing with G5!) -->
  <rect x="32" y="52" width="212" height="48" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.15"/>
  <text x="138" y="71" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G4</tspan> 悬臂端塔架（<tspan class="en">11</tspan> 件/<tspan class="en">108</tspan> 实例）</text>
  <text x="138" y="90" text-anchor="middle" class="cn" font-size="10.3">外廓 <tspan class="en">50×50</tspan> 锁定，壁厚 <tspan class="it">t</tspan> 可调</text>
  <polyline points="220,100 220,108 {g4x},108 {g4x},{g4y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- 2. G5 Mid-span Upper Portal H150 -->
  <rect x="260" y="52" width="218" height="48" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.15"/>
  <text x="369" y="71" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G5</tspan> 桥面双门架（<tspan class="en">5</tspan> 件/<tspan class="en">44</tspan> 实例）</text>
  <text x="369" y="90" text-anchor="middle" class="cn" font-size="10.3"><tspan class="en">H150</tspan> 翼缘/腹板可调，轨距 <tspan class="en">4200</tspan> 锁定</text>
  <polyline points="445,100 445,116 {g5x},116 {g5x},{g5y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- 3. G1/G2 Main Chords (Double-line Tier-1 emphasis!) -->
  <rect x="494" y="52" width="250" height="48" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.5"/>
  <rect x="497" y="55" width="244" height="42" fill="none" stroke="#000000" stroke-width="0.65"/>
  <text x="619" y="71" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G1/G2</tspan> 上下主弦杆（<tspan class="en">9</tspan> 件/<tspan class="en">20</tspan> 实例）</text>
  <text x="619" y="90" text-anchor="middle" class="cn" font-size="10.3">外廓 <tspan class="it">b, h</tspan> 与壁厚 <tspan class="it">t</tspan> 可调，联动横管补偿</text>
  <polyline points="{g1x},100 {g1x},{g1y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- 4. G8 Splice Flanges -->
  <rect x="760" y="52" width="212" height="48" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.15"/>
  <text x="866" y="71" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G8</tspan> 分段对接法兰（<tspan class="en">3</tspan> 件/<tspan class="en">24</tspan> 实例）</text>
  <text x="866" y="90" text-anchor="middle" class="cn" font-size="10.3">法兰板厚可调（母型 <tspan class="en">20 mm</tspan>）</text>
  <polyline points="790,100 790,116 {g8x},116 {g8x},{g8y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- 5. G7 Safety Guardrails -->
  <rect x="988" y="52" width="218" height="48" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.15"/>
  <text x="1097" y="71" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G7</tspan> 安全护栏方管（<tspan class="en">4</tspan> 件/<tspan class="en">12</tspan> 实例）</text>
  <text x="1097" y="90" text-anchor="middle" class="cn" font-size="10.3">外廓 <tspan class="en">30～40 mm</tspan>、壁厚可调</text>
  <polyline points="1018,100 1018,116 {g7x},116 {g7x},{g7y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- BOTTOM ROW CALLOUTS IN STRICT MONOTONIC ORDER: G6 | G2C | G3 -->
  <!-- 6. G6 Walkway Plates -->
  <rect x="32" y="490" width="382" height="50" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.35"/>
  <text x="223" y="509" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G6</tspan> 防滑走道铺板与斜梯踏步（<tspan class="en">11</tspan> 件/<tspan class="en">45</tspan> 实例）</text>
  <text x="223" y="529" text-anchor="middle" class="cn" font-size="10.3">三分区板厚与钢/铝材质可调（对应 <tspan class="en">29</tspan> 块显式 <tspan class="en">SHELL181</tspan>）</text>
  <polyline points="380,490 380,456 {g6x},456 {g6x},{g6y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- 7. G2C 70-series End Columns -->
  <rect x="432" y="490" width="322" height="50" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.15"/>
  <text x="593" y="509" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G2C</tspan> 70 系竖向及斜端过渡立柱（<tspan class="en">2</tspan> 件/<tspan class="en">12</tspan> 实例）</text>
  <text x="593" y="529" text-anchor="middle" class="cn" font-size="10.3">外廓 <tspan class="en">70×70</tspan> 锁定，壁厚随主弦协同调整</text>
  <polyline points="{g2x},490 {g2x},{g2y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- 8. G3 50-series Webs -->
  <rect x="772" y="490" width="434" height="50" fill="#FFFFFF" fill-opacity="0.96" stroke="#000000" stroke-width="1.15"/>
  <text x="989" y="509" text-anchor="middle" class="cn b" font-size="11.4"><tspan class="en">G3</tspan> 主桁架 50 系可控腹杆与横撑（<tspan class="en">26</tspan> 件/<tspan class="en">163</tspan> 实例）</text>
  <text x="989" y="529" text-anchor="middle" class="cn" font-size="10.3">外廓 <tspan class="en">50×50</tspan> 锁定，壁厚可调；其余 <tspan class="en">39/113</tspan> 件（标准件/辅件）锁定</text>
  <polyline points="{g3x},490 {g3x},{g3y}" fill="none" stroke="#000000" stroke-width="1.15" marker-end="url(#dot)"/>

  <!-- Down Arrow (a) -> (b) -->
  <line x1="620" y1="552" x2="620" y2="576" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- BOTTOM FRAME: (b) Real Natural Language Instruction Mapping & Clarification Example -->
  <rect x="20" y="580" width="1200" height="164" fill="none" stroke="#000000" stroke-width="1.3" stroke-dasharray="5,3"/>
  <line x1="20" y1="608" x2="1220" y2="608" stroke="#000000" stroke-width="0.9"/>
  <text x="620" y="599" text-anchor="middle" class="cn b" font-size="13.2">(b) 统一语义参数字典驱动的自然语言指令解析示例（可执行字段直通 vs 缺省字段触发澄清）</text>

  <!-- Left: NL Input Box -->
  <rect x="38" y="624" width="296" height="104" fill="none" stroke="#000000" stroke-width="1.3"/>
  <text x="186" y="646" text-anchor="middle" class="cn b" font-size="12.0">设计人员自然语言指令</text>
  <line x1="54" y1="656" x2="318" y2="656" stroke="#000000" stroke-width="0.7" stroke-dasharray="3,2"/>
  <text x="186" y="678" text-anchor="middle" class="cn b" font-size="11.6">“把上弦改成 <tspan class="en">80×80×4</tspan>，</text>
  <text x="186" y="698" text-anchor="middle" class="cn b" font-size="11.6">走道板换成 <tspan class="en">6 mm</tspan> 铝板”</text>
  <text x="186" y="718" text-anchor="middle" class="cn" font-size="10.2">（仅涉及 <tspan class="en">G1</tspan> 与 <tspan class="en">G6</tspan>，其余域未指定）</text>

  <!-- Branch Arrows -->
  <path d="M 334 654 H 376" fill="none" stroke="#000000" stroke-width="1.35" marker-end="url(#arr)"/>
  <path d="M 334 700 H 376" fill="none" stroke="#000000" stroke-width="1.25" stroke-dasharray="4,2.5" marker-end="url(#arr)"/>

  <!-- Middle: Structured Mapping & Rule Gate -->
  <rect x="380" y="624" width="388" height="48" fill="none" stroke="#000000" stroke-width="1.25"/>
  <text x="574" y="644" text-anchor="middle" class="cn b" font-size="11.4">子项 1 → <tspan class="en">G1</tspan> 上主弦（参数完备 · 直接入队）</text>
  <text x="574" y="663" text-anchor="middle" class="cn" font-size="10.5"><tspan class="en">UPPER_B=80, UPPER_H=80, UPPER_T=4 mm</tspan>；自动算内框 <tspan class="en">72×72</tspan></text>

  <rect x="380" y="680" width="388" height="48" fill="none" stroke="#B91C1C" stroke-width="1.35"/>
  <text x="574" y="700" text-anchor="middle" class="cn b acc" font-size="11.4">子项 2 → <tspan class="en">G6</tspan> 走道铺板（缺失合金牌号 · 暂停拦截）</text>
  <text x="574" y="719" text-anchor="middle" class="cn" font-size="10.5"><tspan class="en">T_PLATE=6 mm</tspan>，材质=“铝板”未指明牌号（无法唯一确定 <tspan class="en">[σ]</tspan>）</text>

  <!-- Right Arrows -->
  <path d="M 768 648 H 812" fill="none" stroke="#000000" stroke-width="1.35" marker-end="url(#arr)"/>
  <path d="M 768 704 H 812" fill="none" stroke="#000000" stroke-width="1.25" stroke-dasharray="4,2.5" marker-end="url(#arr)"/>

  <!-- Right: Execution & Clarification Outcome -->
  <rect x="816" y="624" width="386" height="48" fill="none" stroke="#000000" stroke-width="1.25"/>
  <text x="1009" y="644" text-anchor="middle" class="cn b" font-size="11.4">双软件同步动作（未指定独立参数保持不变）</text>
  <text x="1009" y="663" text-anchor="middle" class="cn" font-size="10.5"><tspan class="en">SW</tspan> 联动横管补偿 <tspan class="it">L</tspan><tspan dy="2" font-size="8">link</tspan><tspan dy="-2" class="en">=1270 mm</tspan>；<tspan class="en">APDL</tspan> 同步更新 <tspan class="en">G1</tspan> 截面</text>

  <rect x="816" y="680" width="386" height="48" fill="none" stroke="#000000" stroke-width="1.25" stroke-dasharray="5,3"/>
  <text x="1009" y="700" text-anchor="middle" class="cn b" font-size="11.4">交互澄清回传（绝不擅自猜测材料牌号）</text>
  <text x="1009" y="719" text-anchor="middle" class="cn" font-size="10.5">提示用户在 <tspan class="en">5052-H32 / 5083-H116 / 6061-T6</tspan> 中确认后再统一执行</text>
</svg>"""


def main() -> None:
    s16 = CH1_SVG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.svg"
    p16 = CH1_PNG / "图1-6_CAD-Llama参数化三维模型文本驱动编辑示例.png"
    s16.write_text(FIG1_6_SVG, encoding="utf-8")
    render_svg_to_png(s16, p16, 1160, 365)

    s17 = CH1_SVG / "图1-7_大模型调用有限元工具静默误差与二维桁架迭代反馈对比.svg"
    p17 = CH1_PNG / "图1-7_大模型调用有限元工具静默误差与二维桁架迭代反馈对比.png"
    s17.write_text(FIG1_7_SVG, encoding="utf-8")
    render_svg_to_png(s17, p17, 1200, 455)

    s211 = CH2_SVG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.svg"
    p211 = CH2_PNG / "图2-11_G1-G8八结构域参数化总装与自然语言指令映射示例.png"
    s211.write_text(build_fig2_11_svg(), encoding="utf-8")
    render_svg_to_png(s211, p211, 1240, 756)


if __name__ == "__main__":
    main()
