# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "python-pptx>=1.0",
#     "pillow>=10.3",
#     "numpy>=1.26",
# ]
# ///
"""
Top-Journal Monochrome (Pure Black Borders, Transparent Fill, Pure Black Typography)
Academic Architecture & Flowchart Generator for Chapters 1 & 2:
  - Fig 1-8: Dual-Task Controlled Semantic Translation, Dual Gates & Dual-Model Sync Architecture
  - Fig 1-9: 6-Chapter Overall Technical Roadmap
  - Fig 2-8: Multi-Level 3D Assembly Architecture & Transactional Rebuild Flowchart
  - Fig 2-10: Unified Semantic Parameter Dictionary & SolidWorks/APDL Bidirectional Mapping Architecture

Design grammar (IEEE Transactions / ASME JMD / 机械工程学报 publication aesthetic):
  - 100% transparent boxes (fill="none" in SVG; fill.background() in native PowerPoint shapes)
  - Pure #000000 black strokes & typography (SimSun + Times New Roman)
  - Clear structural hierarchy without color fills:
      * Outer stage/module frame: crisp dashed black border (1.15px, dash 5,3) with clean white-masked inline title
      * Standard operational card: crisp solid black border (1.2px)
      * Core innovation / critical gate / dictionary card: classic double-line black border (1.6px outer + 0.75px inner)
      * Forward primary flow: solid black line (1.35px) + sharp stealth arrowhead
      * Feedback / iterative / conditional flow: dashed black line (1.2px, dash 5,3) + sharp stealth arrowhead
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
import numpy as np
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.dml import MSO_LINE_DASH_STYLE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

CH1_BUNDLE = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总")
CH1_PNG = CH1_BUNDLE / "01_论文终版高清图_600DPI"
CH1_SVG = CH1_BUNDLE / "02_纯矢量可编辑源文件_SVG"
CH1_PPT = CH1_BUNDLE / "03_原生可编辑PPTX图集"

CH2_BUNDLE = Path(r"E:\毕业论文\02已写论文\第二章\第2章_最终图件与可编辑源文件汇总")
CH2_PNG = CH2_BUNDLE / "01_论文终版高清图_600DPI"
CH2_SVG = CH2_BUNDLE / "03_矢量可编辑源文件_SVG与HTML"
CH2_PPT = CH2_BUNDLE / "04_PPT可编辑拼版与原始底图"

TMP_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\ch1_fig_tmp")
for d in (CH1_PNG, CH1_SVG, CH1_PPT, CH2_PNG, CH2_SVG, CH2_PPT, TMP_DIR):
    d.mkdir(parents=True, exist_ok=True)

BLACK_RGB = RGBColor(0, 0, 0)
WHITE_RGB = RGBColor(255, 255, 255)


def render_svg_to_png(svg_path: Path, png_path: Path, w_px: int, h_px: int) -> None:
    edge_candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    browser = next((p for p in edge_candidates if os.path.exists(p)), None)
    if not browser:
        raise RuntimeError("No Edge/Chrome found.")

    svg_text = svg_path.read_text(encoding="utf-8")
    tmp_html = TMP_DIR / f"_bw_{svg_path.stem}.html"
    tmp_html.write_text(
        f"""<!doctype html><html><head><meta charset="utf-8"><style>
        *{{margin:0;padding:0;box-sizing:border-box;}}
        html,body{{width:{w_px}px;height:{h_px}px;background:#ffffff;overflow:hidden;}}
        svg{{display:block;width:{w_px}px;height:{h_px}px;}}
        </style></head><body>{svg_text}</body></html>""",
        encoding="utf-8",
    )
    raw_png = TMP_DIR / f"_bw_{svg_path.stem}_raw.png"
    cmd = [
        browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=3",
        f"--window-size={w_px},{h_px + 24}",
        f"--screenshot={raw_png}",
        "file:///" + str(tmp_html).replace("\\", "/"),
    ]
    subprocess.run(cmd, check=True, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    im = Image.open(raw_png).convert("RGB")
    np_im = np.asarray(im)
    mask = np.any(np_im < 248, axis=2)
    ys, xs = np.where(mask)
    if len(ys) > 0:
        pad = 28
        im = im.crop((max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad),
                      min(im.width, int(xs.max()) + pad), min(im.height, int(ys.max()) + pad)))
    im.save(png_path, dpi=(600, 600))
    print(f"RENDERED B&W 600DPI PNG -> {png_path.name} ({im.size[0]}x{im.size[1]})")


# ==============================================================================
# 1. FIG 1-8: Top-Journal Pure B&W Transparent Line-Art Architecture
# ==============================================================================
FIG1_8_BW_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 680" width="1200" height="680">
  <defs>
    <style>
      .cn { font-family: "SimSun", "宋体", "STSong", serif; fill: #000000; }
      .en { font-family: "Times New Roman", serif; fill: #000000; }
      .it { font-family: "Times New Roman", serif; font-style: italic; fill: #000000; }
      .b  { font-weight: 700; }
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
  </defs>

  <!-- TOP LAYER: Dual Natural Language Design Tasks (Continuous dashed frame + crisp IEEE header divider) -->
  <rect x="30" y="16" width="1140" height="88" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <line x1="30" y1="40" x2="1170" y2="40" stroke="#000000" stroke-width="0.9"/>
  <text x="600" y="33" text-anchor="middle" class="cn b" font-size="13.4">自然语言双类工程变型任务输入（不伸缩单层大跨桥梁检查车 · 八结构域多材料空间）</text>

  <!-- Task 1 Box (Solid border, transparent fill) -->
  <rect x="48" y="48" width="522" height="48" fill="none" stroke="#000000" stroke-width="1.3"/>
  <text x="309" y="67" text-anchor="middle" class="cn b" font-size="12.6">任务一：显式指令精确解析与跨软件执行</text>
  <text x="309" y="86" text-anchor="middle" class="cn" font-size="11.2">如“主弦壁厚减薄 <tspan class="en">1 mm</tspan>，走道板换 <tspan class="en">6 mm 5052</tspan> 铝板，其余独立参数保持不变”</text>

  <!-- Task 2 Box (Solid border, transparent fill) -->
  <rect x="630" y="48" width="522" height="48" fill="none" stroke="#000000" stroke-width="1.3"/>
  <text x="891" y="67" text-anchor="middle" class="cn b" font-size="12.6">任务二：目标驱动的受约束仿真反馈闭环寻优</text>
  <text x="891" y="86" text-anchor="middle" class="cn" font-size="11.2">如“提载至 <tspan class="en">2400 kg</tspan> 且抗 <tspan class="en">7</tspan> 级风，在满足强度/挠度/踩踏与疲劳约束下尽量减重”</text>

  <!-- Unified Entry Routing: BOTH Task 1 (solid) & Task 2 (dashed) land FLUSH on Col 1 top border -->
  <path d="M 165 96 V 150" fill="none" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>
  <path d="M 891 96 V 126 H 255 V 150" fill="none" stroke="#000000" stroke-width="1.3" stroke-dasharray="5,3" marker-end="url(#arr)"/>
  <rect x="425" y="116" width="404" height="20" fill="#FFFFFF"/>
  <text x="627" y="130" text-anchor="middle" class="cn" font-size="11.2">两类任务均先经受控语义转译与候选生成（实线：任务一；虚线：任务二）</text>

  <!-- MIDDLE LAYER: 3 Core Research Problem Modules (Continuous dashed borders + crisp header dividers) -->
  <!-- Col 1: Problem 1 -->
  <rect x="30" y="154" width="350" height="262" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <line x1="30" y1="180" x2="380" y2="180" stroke="#000000" stroke-width="0.9"/>
  <text x="205" y="172" text-anchor="middle" class="cn b" font-size="12.8">核心问题一：受控语义转译与候选层（第 4 章）</text>

  <rect x="46" y="190" width="318" height="60" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="205" y="214" text-anchor="middle" class="cn b" font-size="12.2">领域知识检索（<tspan class="en">BM25 / RAG</tspan> 路由）</text>
  <text x="205" y="235" text-anchor="middle" class="cn" font-size="11.0">按需注入行业规范条款、八域别名词典与历史案例锚点</text>

  <rect x="46" y="260" width="318" height="60" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="205" y="284" text-anchor="middle" class="cn b" font-size="12.2">状态快照继承与结构化 <tspan class="en">JSON Diff</tspan> 输出</text>
  <text x="205" y="305" text-anchor="middle" class="cn" font-size="11.0">区分独立变量、派生联动量与锁定拓扑，不写原生脚本</text>

  <rect x="46" y="330" width="318" height="74" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="205" y="352" text-anchor="middle" class="cn b" font-size="12.2">多轮意图消歧与目标驱动候选提议</text>
  <text x="205" y="372" text-anchor="middle" class="cn" font-size="10.8">任务一：转译相对/组合修改；任务二：<tspan class="en">LLM-ReAct</tspan> 提议</text>
  <text x="205" y="390" text-anchor="middle" class="cn" font-size="10.4">（离线评估解耦：原始生成正确率 vs 校验拦截防护率）</text>

  <!-- Col 1 <-> Col 2 Arrows -->
  <line x1="380" y1="244" x2="420" y2="244" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>
  <line x1="424" y1="364" x2="384" y2="364" stroke="#000000" stroke-width="1.2" stroke-dasharray="4,2.5" marker-end="url(#arr)"/>
  <text x="402" y="354" text-anchor="middle" class="cn" font-size="10.0">拦截</text>
  <text x="402" y="379" text-anchor="middle" class="cn" font-size="10.0">纠偏</text>

  <!-- Col 2: Problem 3 Dual Gates (Double-line emphasis on core gate!) -->
  <rect x="424" y="154" width="352" height="262" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <line x1="424" y1="180" x2="776" y2="180" stroke="#000000" stroke-width="0.9"/>
  <text x="600" y="172" text-anchor="middle" class="cn b" font-size="12.8">核心问题三：双重工程可控门禁（第 3～4 章）</text>

  <rect x="440" y="190" width="320" height="88" fill="none" stroke="#000000" stroke-width="1.3"/>
  <text x="600" y="211" text-anchor="middle" class="cn b" font-size="12.2">第一闸门：六层确定性程序规则校验（双任务必经）</text>
  <text x="600" y="231" text-anchor="middle" class="cn" font-size="10.9">格式 → 语义字段 → 量纲单位 → 四级取值域 →</text>
  <text x="600" y="249" text-anchor="middle" class="cn" font-size="10.9">派生几何约束（内腔/宽厚比/横管）→ 拓扑权限拦截</text>
  <text x="600" y="267" text-anchor="middle" class="cn" font-size="10.5">越权或关键参数缺失 → 阻断执行并触发交互澄清</text>

  <line x1="600" y1="278" x2="600" y2="300" stroke="#000000" stroke-width="1.2" stroke-dasharray="4,2.5" marker-end="url(#arr)"/>
  <rect x="610" y="281" width="116" height="16" fill="#FFFFFF"/>
  <text x="668" y="293" text-anchor="middle" class="cn" font-size="10.2">任务二进入代理预筛</text>

  <!-- Double-line black border for Core Innovation Gate 2 (PI-GP) -->
  <rect x="440" y="304" width="320" height="100" fill="none" stroke="#000000" stroke-width="1.6"/>
  <rect x="443.5" y="307.5" width="313" height="93" fill="none" stroke="#000000" stroke-width="0.7"/>
  <text x="600" y="326" text-anchor="middle" class="cn b" font-size="12.2">第二闸门：<tspan class="en">PI-GP</tspan> 物理引导代理与机会约束预筛</text>
  <text x="600" y="345" text-anchor="middle" class="cn" font-size="10.9">融合第 <tspan class="en">3</tspan> 章无量纲力学先验与走道板局部踩踏规则</text>
  <text x="600" y="363" text-anchor="middle" class="cn" font-size="10.9">毫秒级输出均值与不确定度 <tspan class="it">σ</tspan>，执行机会约束置信过滤</text>
  <text x="600" y="381" text-anchor="middle" class="cn" font-size="10.6">高风险越界候选退回前端修正，合规候选放行至有限元</text>
  <text x="600" y="396" text-anchor="middle" class="cn" font-size="10.0">（兼顾低仿真预算与跨材料域外泛化可靠性审计）</text>

  <!-- Col 2 -> Col 3 Arrows -->
  <line x1="776" y1="234" x2="816" y2="234" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>
  <text x="796" y="225" text-anchor="middle" class="cn" font-size="10.0">任务一</text>
  <line x1="776" y1="354" x2="816" y2="354" stroke="#000000" stroke-width="1.3" stroke-dasharray="5,3" marker-end="url(#arr)"/>
  <text x="796" y="345" text-anchor="middle" class="cn" font-size="10.0">任务二</text>

  <!-- Col 3: Problem 2 Dual-Model Sync -->
  <rect x="820" y="154" width="350" height="262" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <line x1="820" y1="180" x2="1170" y2="180" stroke="#000000" stroke-width="0.9"/>
  <text x="995" y="172" text-anchor="middle" class="cn b" font-size="12.8">核心问题二：双模型版本同步层（第 2、5 章）</text>

  <rect x="836" y="190" width="318" height="60" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="995" y="214" text-anchor="middle" class="cn b" font-size="12.2">统一语义参数字典与版本快照库</text>
  <text x="995" y="235" text-anchor="middle" class="cn" font-size="11.0">单一数据源管理八结构域尺寸、钢/铝材质与派生联动量</text>

  <rect x="836" y="260" width="318" height="64" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="995" y="285" text-anchor="middle" class="cn b" font-size="12.2"><tspan class="en">SolidWorks</tspan> 隔离副本事务重建与读回核验</text>
  <text x="995" y="307" text-anchor="middle" class="cn" font-size="10.9">参数写入—读回验收、全量材质同步与 <tspan class="en">B-rep</tspan> 逐对干涉审计</text>

  <rect x="836" y="334" width="318" height="70" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="995" y="359" text-anchor="middle" class="cn b" font-size="12.2"><tspan class="en">ANSYS APDL</tspan> 指纹模板批处理与响应提取</text>
  <text x="995" y="381" text-anchor="middle" class="cn" font-size="10.9">梁—壳混合显式铺板模型 · 静力/踩踏/模态/疲劳自动校核</text>

  <!-- Col 3 -> Bottom & Bottom -> Col 2 PI-GP upward calibration arrow (flush border-to-border!) -->
  <line x1="995" y1="416" x2="995" y2="458" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>
  <line x1="600" y1="462" x2="600" y2="420" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3" marker-end="url(#arr)"/>
  <rect x="610" y="431" width="188" height="18" fill="#FFFFFF"/>
  <text x="704" y="444" text-anchor="middle" class="cn" font-size="10.6"><tspan class="en">ANSYS</tspan> 计算结果回流校准 <tspan class="en">PI-GP</tspan></text>

  <!-- BOTTOM LAYER: Deterministic Evaluation & Delivery (Continuous dashed border + crisp header divider) -->
  <rect x="30" y="462" width="1140" height="104" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3"/>
  <line x1="30" y1="488" x2="1170" y2="488" stroke="#000000" stroke-width="0.9"/>
  <text x="600" y="480" text-anchor="middle" class="cn b" font-size="13.0">多维力学规范确定性评价、闭环反馈修正与一致性工程交付（全链路版本可追溯）</text>

  <rect x="48" y="496" width="340" height="60" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="218" y="520" text-anchor="middle" class="cn b" font-size="12.2">多维硬/软约束程序自动判据</text>
  <text x="218" y="542" text-anchor="middle" class="cn" font-size="11.0">静力强度挠度 · 局部踩踏 · 模态避振 · 热点疲劳</text>

  <rect x="412" y="496" width="376" height="60" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="600" y="520" text-anchor="middle" class="cn b" font-size="12.2">未达标/可继续减重 → 反馈修正与回流校准</text>
  <text x="600" y="542" text-anchor="middle" class="cn" font-size="11.0">诊断主动约束转移方向，驱动 <tspan class="en">LLM-ReAct</tspan> 受约束迭代</text>

  <rect x="812" y="496" width="340" height="60" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="982" y="520" text-anchor="middle" class="cn b" font-size="12.2">全项通过 → 一致性工程成果自动交付</text>
  <text x="982" y="542" text-anchor="middle" class="cn" font-size="11.0">更新三维总装 · <tspan class="en">2D</tspan> 工艺图 · 校核报告 · 人工复核</text>

  <!-- Outer Closed-Loop Feedback Bus back to Col 1 -->
  <path d="M 600 566 V 604 H 12 V 290 H 26" fill="none" stroke="#000000" stroke-width="1.25" stroke-dasharray="6,3" marker-end="url(#arr)"/>
  <rect x="118" y="593" width="420" height="20" fill="#FFFFFF"/>
  <text x="328" y="607" text-anchor="middle" class="cn" font-size="11.2">不合规/违约反馈与版本快照回传前端（触发受约束迭代或人工接管）</text>

  <!-- Bottom Role Boundary Strip -->
  <rect x="30" y="626" width="1140" height="38" fill="none" stroke="#000000" stroke-width="1.4"/>
  <text x="600" y="650" text-anchor="middle" class="cn" font-size="11.6"><tspan class="b">职责边界原则：</tspan>大语言模型仅负责语义转译、知识组织与候选提议；规则校验、代理预测、三维重建、有限元求解及合规判定均由确定性程序与专业软件执行</text>
</svg>"""


# ==============================================================================
# 2. FIG 1-9: Top-Journal Pure B&W 6-Chapter Technical Roadmap
# ==============================================================================
FIG1_9_BW_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 688" width="1200" height="688">
  <defs>
    <style>
      .cn { font-family: "SimSun", "宋体", "STSong", serif; fill: #000000; }
      .en { font-family: "Times New Roman", serif; fill: #000000; }
      .b  { font-weight: 700; }
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
  </defs>

  <!-- Stage 1: Chapter 1 -->
  <rect x="28" y="16" width="152" height="74" fill="none" stroke="#000000" stroke-width="1.5"/>
  <text x="104" y="46" text-anchor="middle" class="cn b" font-size="13.5">第 1 章 绪论</text>
  <text x="104" y="69" text-anchor="middle" class="cn" font-size="11.4">问题凝练与总体定位</text>

  <rect x="196" y="16" width="976" height="74" fill="none" stroke="#000000" stroke-width="1.1" stroke-dasharray="5,3"/>
  <rect x="212" y="28" width="295" height="50" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="359" y="49" text-anchor="middle" class="cn b" font-size="12.0">工程痛点与双类任务界定</text>
  <text x="359" y="67" text-anchor="middle" class="cn" font-size="10.8">显式修改执行 + 目标驱动受约束闭环寻优</text>

  <rect x="536" y="28" width="295" height="50" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="683" y="49" text-anchor="middle" class="cn b" font-size="12.0">文献评述与方法增量界定</text>
  <text x="683" y="67" text-anchor="middle" class="cn" font-size="10.8">梳理物理引导代理、受约束 BO 与跨软件智能体缺口</text>

  <rect x="860" y="28" width="295" height="50" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="1007" y="49" text-anchor="middle" class="cn b" font-size="12.0">分层验证与中性评价体系</text>
  <text x="1007" y="67" text-anchor="middle" class="cn" font-size="10.4">独立变量保持 · 生成/拦截解耦 · 门禁与三流程对比</text>
  <line x1="507" y1="53" x2="532" y2="53" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>
  <line x1="831" y1="53" x2="856" y2="53" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>

  <line x1="600" y1="90" x2="600" y2="116" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- Stage 2: Chapter 2 -->
  <rect x="28" y="120" width="152" height="92" fill="none" stroke="#000000" stroke-width="1.5"/>
  <text x="104" y="152" text-anchor="middle" class="cn b" font-size="13.5">第 2 章 基准建模</text>
  <text x="104" y="175" text-anchor="middle" class="cn" font-size="11.2">构型力学与跨模型</text>
  <text x="104" y="193" text-anchor="middle" class="cn" font-size="11.2">统一参数体系</text>

  <rect x="196" y="120" width="976" height="92" fill="none" stroke="#000000" stroke-width="1.1" stroke-dasharray="5,3"/>
  <rect x="212" y="134" width="295" height="64" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="359" y="154" text-anchor="middle" class="cn b" font-size="12.0">构型力学与多口径基准统一</text>
  <text x="359" y="172" text-anchor="middle" class="cn" font-size="10.8">分层辨析单管/桁架/整车刚度 · 空间刚架虚功推导</text>
  <text x="359" y="188" text-anchor="middle" class="cn" font-size="10.8">统一风压、悬臂/活载挠度与走道板踩踏校核口径</text>

  <rect x="536" y="134" width="295" height="64" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="683" y="154" text-anchor="middle" class="cn b" font-size="12.0"><tspan class="en">SolidWorks</tspan> 自顶向下参数化建模</text>
  <text x="683" y="172" text-anchor="middle" class="cn" font-size="10.8">实装模板 A/B 与八域白名单（覆盖 74 零件 / 451 实例）</text>
  <text x="683" y="188" text-anchor="middle" class="cn" font-size="10.8">横管中心距补偿 · 四级参数边界 · 概念预留模板 C/D</text>

  <rect x="860" y="134" width="295" height="64" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="1007" y="154" text-anchor="middle" class="cn b" font-size="12.0">统一参数字典与双软件映射</text>
  <text x="1007" y="172" text-anchor="middle" class="cn" font-size="10.8">区分单次锁定与跨工况切换 · 双向参数写入—读回核验</text>
  <text x="1007" y="188" text-anchor="middle" class="cn" font-size="10.8">代表性变更实运行实例与“范围—实现—证据”清单</text>
  <line x1="507" y1="166" x2="532" y2="166" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>
  <line x1="831" y1="166" x2="856" y2="166" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>

  <line x1="600" y1="212" x2="600" y2="238" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- Stage 3: Chapter 3 -->
  <rect x="28" y="242" width="152" height="98" fill="none" stroke="#000000" stroke-width="1.5"/>
  <text x="104" y="274" text-anchor="middle" class="cn b" font-size="13.5">第 3 章 力学边界</text>
  <text x="104" y="297" text-anchor="middle" class="cn" font-size="11.2">多物理有限元与</text>
  <text x="104" y="315" text-anchor="middle" class="cn" font-size="11.2">主动约束转移规律</text>

  <rect x="196" y="242" width="976" height="98" fill="none" stroke="#000000" stroke-width="1.1" stroke-dasharray="5,3"/>
  <rect x="212" y="256" width="295" height="70" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="359" y="275" text-anchor="middle" class="cn b" font-size="12.0">多级独立数值与模型核验</text>
  <text x="359" y="294" text-anchor="middle" class="cn" font-size="10.8">梁—壳混合显式铺板建模与网格收敛性核验</text>
  <text x="359" y="312" text-anchor="middle" class="cn" font-size="10.8">解析支反力平衡 · 边界敏感性 · 实体焊趾子模型标定</text>

  <rect x="536" y="256" width="295" height="70" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="683" y="275" text-anchor="middle" class="cn b" font-size="12.0">多物理包络与主动约束转移</text>
  <text x="683" y="294" text-anchor="middle" class="cn" font-size="10.8">风×动载包络、几何非线性与线性屈曲稳定边界</text>
  <text x="683" y="312" text-anchor="middle" class="cn" font-size="10.8">走道板踩踏幂律解耦、二维可行域相图与局部补强</text>

  <rect x="860" y="256" width="295" height="70" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="1007" y="275" text-anchor="middle" class="cn b" font-size="12.0">模态避振、热点疲劳与先验交付</text>
  <text x="1007" y="294" text-anchor="middle" class="cn" font-size="10.8">预应力模态避振分析与钢/铝焊接热点疲劳寿命评估</text>
  <text x="1007" y="312" text-anchor="middle" class="cn" font-size="10.8">向第 4 章交付量化约束判据与无量纲力学先验公式</text>
  <line x1="507" y1="291" x2="532" y2="291" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>
  <line x1="831" y1="291" x2="856" y2="291" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>

  <line x1="600" y1="340" x2="600" y2="366" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- Stage 4: Chapter 4 (Core Innovation: Classic Double-Line Black Emphasis Frame!) -->
  <rect x="28" y="370" width="152" height="106" fill="none" stroke="#000000" stroke-width="1.7"/>
  <rect x="31.5" y="373.5" width="145" height="99" fill="none" stroke="#000000" stroke-width="0.75"/>
  <text x="104" y="404" text-anchor="middle" class="cn b" font-size="13.5">第 4 章 核心方法</text>
  <text x="104" y="427" text-anchor="middle" class="cn" font-size="11.2">物理引导代理与</text>
  <text x="104" y="445" text-anchor="middle" class="cn" font-size="11.2">大模型受约束协同</text>
  <text x="104" y="463" text-anchor="middle" class="cn" font-size="10.6">智能设计方法</text>

  <rect x="196" y="370" width="976" height="106" fill="none" stroke="#000000" stroke-width="1.5"/>
  <rect x="212" y="384" width="295" height="78" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="359" y="404" text-anchor="middle" class="cn b" font-size="12.0"><tspan class="en">RAG</tspan> 检索与受控 <tspan class="en">JSON Diff</tspan> 解析</text>
  <text x="359" y="422" text-anchor="middle" class="cn" font-size="10.8">领域知识路由注入规范条款与历史案例上下文</text>
  <text x="359" y="438" text-anchor="middle" class="cn" font-size="10.8">多轮快照继承、未指定独立变量保持与相对增减解析</text>
  <text x="359" y="454" text-anchor="middle" class="cn" font-size="10.8">六层确定性程序校验与越权/歧义交互澄清</text>

  <rect x="536" y="384" width="295" height="78" fill="none" stroke="#000000" stroke-width="1.5"/>
  <rect x="539" y="387" width="289" height="72" fill="none" stroke="#000000" stroke-width="0.7"/>
  <text x="683" y="404" text-anchor="middle" class="cn b" font-size="12.0"><tspan class="en">PI-GP</tspan> 物理引导代理与机会约束门禁</text>
  <text x="683" y="422" text-anchor="middle" class="cn" font-size="10.8">空间桁架对数物理残差映射 + 复合核高斯过程建模</text>
  <text x="683" y="438" text-anchor="middle" class="cn" font-size="10.8">交叉验证、跨材料域外泛化与不确定度覆盖率审计</text>
  <text x="683" y="454" text-anchor="middle" class="cn" font-size="10.8">联动走道板解析规则执行毫秒级机会约束风险预筛</text>

  <rect x="860" y="384" width="295" height="78" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="1007" y="404" text-anchor="middle" class="cn b" font-size="12.0"><tspan class="en">LLM-ReAct</tspan> 闭环寻优与对照消融</text>
  <text x="1007" y="422" text-anchor="middle" class="cn" font-size="10.8">代理预筛与有限元计算反馈驱动受约束多轮寻优</text>
  <text x="1007" y="438" text-anchor="middle" class="cn" font-size="10.8">建立规则解析基线与多维度离线解析消融对照</text>
  <text x="1007" y="454" text-anchor="middle" class="cn" font-size="10.8">开展门禁触发场景等预算对照，量化漏报/误拒与代价</text>
  <line x1="507" y1="423" x2="532" y2="423" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>
  <line x1="831" y1="423" x2="856" y2="423" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>

  <line x1="600" y1="476" x2="600" y2="502" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- Stage 5: Chapter 5 -->
  <rect x="28" y="506" width="152" height="90" fill="none" stroke="#000000" stroke-width="1.5"/>
  <text x="104" y="538" text-anchor="middle" class="cn b" font-size="13.5">第 5 章 系统验证</text>
  <text x="104" y="560" text-anchor="middle" class="cn" font-size="11.2">原型平台实现与</text>
  <text x="104" y="578" text-anchor="middle" class="cn" font-size="11.2">多场景软件实运行</text>

  <rect x="196" y="506" width="976" height="90" fill="none" stroke="#000000" stroke-width="1.1" stroke-dasharray="5,3"/>
  <rect x="212" y="520" width="295" height="62" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="359" y="540" text-anchor="middle" class="cn b" font-size="12.0"><tspan class="en">C#/WPF</tspan> 智能设计原型平台集成</text>
  <text x="359" y="558" text-anchor="middle" class="cn" font-size="10.8">版本快照 · SolidWorks 隔离事务 · APDL 批处理</text>
  <text x="359" y="574" text-anchor="middle" class="cn" font-size="10.8">自动生成 2D 工艺图（含防电偶注记）与校核报告</text>

  <rect x="536" y="520" width="295" height="62" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="683" y="540" text-anchor="middle" class="cn b" font-size="12.0">多方案软件实运行与逐对干涉审计</text>
  <text x="683" y="558" text-anchor="middle" class="cn" font-size="10.8">全 8 域重建与全量 113 件材质同步零错误审计</text>
  <text x="683" y="574" text-anchor="middle" class="cn" font-size="10.8">跨软件质量趋势一致性分析与 B-rep 干涉对分类定位</text>

  <rect x="860" y="520" width="295" height="62" fill="none" stroke="#000000" stroke-width="1.2"/>
  <text x="1007" y="540" text-anchor="middle" class="cn b" font-size="12.0">三流程效率与端到端案例对照</text>
  <text x="1007" y="558" text-anchor="middle" class="cn" font-size="10.8">传统人工 vs 表单参数 vs 自然语言智能体三流程</text>
  <text x="1007" y="574" text-anchor="middle" class="cn" font-size="10.8">解耦统计人工操作时间、求解等待、返工与总耗时</text>
  <line x1="507" y1="551" x2="532" y2="551" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>
  <line x1="831" y1="551" x2="856" y2="551" stroke="#000000" stroke-width="1.3" marker-end="url(#arr)"/>

  <line x1="600" y1="596" x2="600" y2="622" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- Stage 6: Chapter 6 -->
  <rect x="28" y="626" width="1144" height="44" fill="none" stroke="#000000" stroke-width="1.5"/>
  <text x="600" y="653" text-anchor="middle" class="cn b" font-size="12.8">第 6 章 总结与展望：凝练双任务受控智能设计核心结论，客观界定适用边界并展望复杂构型拓展与实车试验标定</text>
</svg>"""


# ==============================================================================
# 3. FIG 2-8: Top-Journal Pure B&W Assembly Tree & Transactional Rebuild Flow
# ==============================================================================
FIG2_8_BW_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 536" width="1280" height="536">
  <defs>
    <style>
      .cn { font-family: "SimSun", "宋体", "STSong", serif; fill: #000000; }
      .en { font-family: "Times New Roman", serif; fill: #000000; }
      .it { font-family: "Times New Roman", serif; font-style: italic; fill: #000000; }
      .b  { font-weight: 700; }
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
  </defs>

  <!-- PANEL (a): Three-Level Assembly Tree -->
  <g transform="translate(20, 14)">
    <text x="48" y="42" text-anchor="middle" class="cn b" font-size="13.2">总装层</text>
    <text x="48" y="138" text-anchor="middle" class="cn b" font-size="13.2">子装层</text>
    <text x="48" y="242" text-anchor="middle" class="cn b" font-size="13.2">零件层</text>
    <line x1="92" y1="14" x2="92" y2="286" stroke="#000000" stroke-width="1.0" stroke-dasharray="4,3"/>

    <!-- Level 1: Root Assembly (Double-line emphasis) -->
    <rect x="420" y="12" width="480" height="48" fill="none" stroke="#000000" stroke-width="1.6"/>
    <rect x="423.5" y="15.5" width="473" height="41" fill="none" stroke="#000000" stroke-width="0.7"/>
    <text x="660" y="33" text-anchor="middle" class="cn b" font-size="14.0">总装配体<tspan class="en">.SLDASM</tspan></text>
    <text x="660" y="51" text-anchor="middle" class="cn" font-size="11.6">7 套顶层子装 ｜ 总装 113 种零件 / 714 实例（白名单 74 件 / 451 实例）</text>

    <!-- Tree Connectors L1 -> L2 -->
    <path d="M 660 60 V 82 M 248 82 H 1072 M 248 82 V 102 M 522 82 V 102 M 798 82 V 102 M 1072 82 V 102"
          stroke="#000000" stroke-width="1.25" fill="none"/>

    <!-- Level 2: 4 Functional Subassemblies -->
    <rect x="122" y="102" width="252" height="58" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="248" y="125" text-anchor="middle" class="cn b" font-size="13.2">中部水平桁架（桁架1）</text>
    <text x="248" y="147" text-anchor="middle" class="cn" font-size="11.8">×1 套 ｜ 188 组成件</text>

    <rect x="396" y="102" width="252" height="58" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="522" y="125" text-anchor="middle" class="cn b" font-size="13.2">侧向斜桁架（桁架2）</text>
    <text x="522" y="147" text-anchor="middle" class="cn" font-size="11.8">×2 套对称复用 ｜ 115×2 件</text>

    <rect x="672" y="102" width="252" height="58" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="798" y="125" text-anchor="middle" class="cn b" font-size="13.2">端部竖向通道（桁架3）</text>
    <text x="798" y="147" text-anchor="middle" class="cn" font-size="11.8">左/右各 ×1 套 ｜ 94×2 件</text>

    <rect x="946" y="102" width="252" height="58" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="1072" y="125" text-anchor="middle" class="cn b" font-size="13.2">固定与活动门架总装配</text>
    <text x="1072" y="147" text-anchor="middle" class="cn" font-size="11.6">固定 50 件 / 活动 58 件（轨距 4200 mm）</text>

    <!-- Connectors L2 -> L3 -->
    <line x1="248" y1="160" x2="248" y2="190" stroke="#000000" stroke-width="1.25" marker-end="url(#arr)"/>
    <line x1="522" y1="160" x2="522" y2="190" stroke="#000000" stroke-width="1.25" marker-end="url(#arr)"/>
    <line x1="798" y1="160" x2="798" y2="190" stroke="#000000" stroke-width="1.25" marker-end="url(#arr)"/>
    <line x1="1072" y1="160" x2="1072" y2="190" stroke="#000000" stroke-width="1.25" marker-end="url(#arr)"/>

    <!-- Level 3: Component Details -->
    <rect x="122" y="194" width="252" height="90" fill="none" stroke="#000000" stroke-width="1.1"/>
    <text x="248" y="216" text-anchor="middle" class="cn b" font-size="12.2">上/下弦杆（Tier-1 参数化）</text>
    <text x="248" y="237" text-anchor="middle" class="cn" font-size="11.8">横向联系管与过渡弦杆联动</text>
    <text x="248" y="257" text-anchor="middle" class="cn" font-size="11.8">50×50×5 腹杆、端部法兰板</text>
    <text x="248" y="276" text-anchor="middle" class="cn" font-size="11.8">4 mm 防滑走道铺板与安全护栏</text>

    <rect x="396" y="194" width="252" height="90" fill="none" stroke="#000000" stroke-width="1.1"/>
    <text x="522" y="216" text-anchor="middle" class="cn b" font-size="12.2">斜上/下弦杆（32° 参数化）</text>
    <text x="522" y="237" text-anchor="middle" class="cn" font-size="11.8">上弦横管管长 / 下横管截面联动</text>
    <text x="522" y="257" text-anchor="middle" class="cn" font-size="11.8">过渡短弦杆与双端对接法兰</text>
    <text x="522" y="276" text-anchor="middle" class="cn" font-size="11.8">4 mm 斜梯防滑踏步与扶手</text>

    <rect x="672" y="194" width="252" height="90" fill="none" stroke="#000000" stroke-width="1.1"/>
    <text x="798" y="216" text-anchor="middle" class="cn b" font-size="12.2">子装：上下爬梯 / 翻盖门装配体</text>
    <text x="798" y="237" text-anchor="middle" class="cn" font-size="11.8">不锈钢合页与防滑花纹踏板</text>
    <text x="798" y="257" text-anchor="middle" class="cn" font-size="11.8">50×50×5 竖向立柱与横档</text>
    <text x="798" y="276" text-anchor="middle" class="cn" font-size="11.8">底部对接法兰板（螺栓固连）</text>

    <rect x="946" y="194" width="252" height="90" fill="none" stroke="#000000" stroke-width="1.1"/>
    <text x="1072" y="216" text-anchor="middle" class="cn b" font-size="12.2">子装：支撑连接杆与双门架</text>
    <text x="1072" y="237" text-anchor="middle" class="cn" font-size="11.8">H150×150×10×7 型钢门架（Tier-2）</text>
    <text x="1072" y="257" text-anchor="middle" class="cn" font-size="11.8">顶部铰接吊板与 Φ90 加强板</text>
    <text x="1072" y="276" text-anchor="middle" class="cn" font-size="11.8">12 号槽钢底座（轨行接口锁定）</text>
  </g>
  <text x="640" y="330" text-anchor="middle" class="cn" font-size="14.0">(a) 三级装配体树状层级结构</text>

  <!-- PANEL (b): Transactional Rebuild Flowchart -->
  <g transform="translate(20, 358)">
    <rect x="18" y="12" width="206" height="74" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="121" y="36" text-anchor="middle" class="cn b" font-size="13.0">受控设计变量</text>
    <text x="121" y="58" text-anchor="middle" class="cn" font-size="12.0">上/下弦 (<tspan class="it">b</tspan>, <tspan class="it">h</tspan>, <tspan class="it">t</tspan>) 与八域厚度</text>
    <text x="121" y="77" text-anchor="middle" class="cn" font-size="11.2">母型基准 <tspan class="en">70×70×5 mm</tspan></text>

    <line x1="224" y1="49" x2="262" y2="49" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

    <rect x="266" y="12" width="236" height="74" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="384" y="36" text-anchor="middle" class="cn b" font-size="13.0">派生与联动计算</text>
    <text x="384" y="57" text-anchor="middle" class="it" font-size="12.4">b<tspan dy="2" font-size="9" font-style="normal">i</tspan><tspan dy="-2" font-style="normal">=</tspan>b<tspan font-style="normal">−2</tspan>t, h<tspan dy="2" font-size="9" font-style="normal">i</tspan><tspan dy="-2" font-style="normal">=</tspan>h<tspan font-style="normal">−2</tspan>t</text>
    <text x="384" y="77" text-anchor="middle" class="it" font-size="12.4">L<tspan dy="2" font-size="9" font-style="normal">link</tspan><tspan dy="-2" font-style="normal"> = 1280 + (70−</tspan>b<tspan font-style="normal">)</tspan></text>

    <line x1="502" y1="49" x2="540" y2="49" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

    <rect x="544" y="12" width="212" height="74" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="650" y="36" text-anchor="middle" class="cn b" font-size="13.0">预检、写入与逐级重建</text>
    <text x="650" y="57" text-anchor="middle" class="en" font-size="11.8">Preflight → SetSystemValue3</text>
    <text x="650" y="77" text-anchor="middle" class="cn" font-size="11.4">工作副本隔离 + 方程式驱动</text>

    <line x1="756" y1="49" x2="794" y2="49" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

    <rect x="798" y="12" width="206" height="74" fill="none" stroke="#000000" stroke-width="1.3"/>
    <text x="901" y="36" text-anchor="middle" class="cn b" font-size="13.0">保存前/后双读回验收</text>
    <text x="901" y="57" text-anchor="middle" class="en" font-size="11.8">|<tspan class="it">x</tspan><tspan dy="2" font-size="8.8">读回</tspan><tspan dy="-2">− </tspan><tspan class="it">x</tspan><tspan dy="2" font-size="8.8">目标</tspan><tspan dy="-2">| ≤ 10</tspan><tspan dy="-4" font-size="8.8">−5</tspan><tspan dy="4"> mm</tspan></text>
    <text x="901" y="77" text-anchor="middle" class="cn" font-size="11.4">重开校验 / 配合 / 逐对干涉</text>

    <line x1="1004" y1="49" x2="1042" y2="49" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

    <!-- Double-line emphasis on Transaction Commit / Rollback -->
    <rect x="1046" y="12" width="176" height="74" fill="none" stroke="#000000" stroke-width="1.6"/>
    <rect x="1049.5" y="15.5" width="169" height="67" fill="none" stroke="#000000" stroke-width="0.7"/>
    <text x="1134" y="36" text-anchor="middle" class="cn b" font-size="13.0">事务提交 / 逆序回滚</text>
    <text x="1134" y="57" text-anchor="middle" class="cn" font-size="11.6">通过 → 落盘并登记</text>
    <text x="1134" y="76" text-anchor="middle" class="cn" font-size="11.6">失败 → 逆序还原原值</text>

    <!-- Dashed rollback feedback line -->
    <path d="M 901 86 V 114 H 121 V 90" fill="none" stroke="#000000" stroke-width="1.2" stroke-dasharray="5,3" marker-end="url(#arr)"/>
    <rect x="355" y="103" width="310" height="18" fill="#FFFFFF"/>
    <text x="510" y="116" text-anchor="middle" class="cn" font-size="11.4">超差或异常时拒绝更新并回退至基准版本</text>
  </g>
  <text x="640" y="512" text-anchor="middle" class="cn" font-size="14.0">(b) 参数驱动、联动补偿与装配事务化重建核验流程</text>
</svg>"""


# ==============================================================================
# 4. FIG 2-10: Top-Journal Pure B&W Unified Dictionary & Dual-Software Mapping
# ==============================================================================
FIG2_10_BW_SVG = """<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 548" width="1200" height="548">
  <defs>
    <style>
      .cn { font-family: "SimSun", "宋体", "STSong", serif; fill: #000000; }
      .en { font-family: "Times New Roman", serif; fill: #000000; }
      .it { font-family: "Times New Roman", serif; font-style: italic; fill: #000000; }
      .b  { font-weight: 700; }
    </style>
    <marker id="arr" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
    <marker id="arrBi" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
      <path d="M 0 1.5 L 9.5 5 L 0 8.5 L 2.2 5 z" fill="#000000"/>
    </marker>
  </defs>

  <!-- TOP LAYER: Design Intent -->
  <rect x="315" y="14" width="570" height="48" fill="none" stroke="#000000" stroke-width="1.4"/>
  <text x="600" y="34" text-anchor="middle" class="cn b" font-size="13.8">设计需求输入（自然语言 / 参数表单 / 截面与变截面配置）</text>
  <text x="600" y="53" text-anchor="middle" class="cn" font-size="11.6">仅输出规范化参数编码与变化模式，不直接操作软件底层标识</text>

  <line x1="600" y1="62" x2="600" y2="92" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>

  <!-- CENTER LAYER: Unified Semantic Parameter Dictionary (Double-line emphasis) -->
  <rect x="60" y="96" width="1080" height="128" fill="none" stroke="#000000" stroke-width="1.6"/>
  <rect x="63.5" y="99.5" width="1073" height="121" fill="none" stroke="#000000" stroke-width="0.7"/>
  <line x1="63.5" y1="126" x2="1136.5" y2="126" stroke="#000000" stroke-width="1.0"/>
  <text x="600" y="118" text-anchor="middle" class="cn b" font-size="13.8">统一语义参数字典与设计版本快照（单一数据源）</text>

  <line x1="330" y1="126" x2="330" y2="220.5" stroke="#000000" stroke-width="0.9" stroke-dasharray="3,2.5"/>
  <line x1="600" y1="126" x2="600" y2="220.5" stroke="#000000" stroke-width="0.9" stroke-dasharray="3,2.5"/>
  <line x1="870" y1="126" x2="870" y2="220.5" stroke="#000000" stroke-width="0.9" stroke-dasharray="3,2.5"/>

  <text x="195" y="148" text-anchor="middle" class="cn b" font-size="12.6">编码、八域多材与别名</text>
  <text x="195" y="169" text-anchor="middle" class="cn" font-size="11.5">已实装：<tspan class="en">G1~G8</tspan> 闭口管与钢/铝材</text>
  <text x="195" y="189" text-anchor="middle" class="cn" font-size="11.4">概念预留：<tspan class="en">CTUBE/I/CHAN</tspan> 及变截面</text>
  <text x="195" y="209" text-anchor="middle" class="cn" font-size="11.2">复合规格自动拆解，隔离语义歧义</text>

  <text x="465" y="148" text-anchor="middle" class="cn b" font-size="12.6">量纲与四级分层边界</text>
  <text x="465" y="169" text-anchor="middle" class="cn" font-size="11.5">语义/执行域：<tspan class="en">[20,500]/[40,200] mm</tspan></text>
  <text x="465" y="189" text-anchor="middle" class="cn" font-size="11.4">离散装配核验优先：<tspan class="en">b, h ∈ [60, 85] mm</tspan></text>
  <text x="465" y="209" text-anchor="middle" class="cn" font-size="11.2">锁定 <tspan class="en">4200 mm</tspan> 轨距及总跨/总高拓扑</text>

  <text x="735" y="148" text-anchor="middle" class="cn b" font-size="12.6">派生与关联联动规则</text>
  <text x="735" y="169" text-anchor="middle" class="it" font-size="12.0">b<tspan dy="2" font-size="8.8" font-style="normal">i</tspan><tspan dy="-2" font-style="normal">=</tspan>b<tspan font-style="normal">−2</tspan>t, h<tspan dy="2" font-size="8.8" font-style="normal">i</tspan><tspan dy="-2" font-style="normal">=</tspan>h<tspan font-style="normal">−2</tspan>t</text>
  <text x="735" y="189" text-anchor="middle" class="cn" font-size="11.4">上弦横管 <tspan class="it">L</tspan><tspan dy="2" font-size="8.5">link</tspan><tspan dy="-2" class="en">=1280+(70−</tspan><tspan class="it">b</tspan><tspan class="en">)</tspan></text>
  <text x="735" y="209" text-anchor="middle" class="cn" font-size="11.2">分段偏心共面补偿与过渡件联动</text>

  <text x="1005" y="148" text-anchor="middle" class="cn b" font-size="12.6">工作副本与模板校验</text>
  <text x="1005" y="169" text-anchor="middle" class="cn" font-size="11.5">只读母型隔离 / 独立工作副本</text>
  <text x="1005" y="189" text-anchor="middle" class="cn" font-size="11.5">事务原值快照 + 隔离算例目录</text>
  <text x="1005" y="209" text-anchor="middle" class="cn" font-size="11.2">APDL 模板指纹完整性锁定校验</text>

  <!-- Branches to CAD (Left) & CAE (Right) -->
  <path d="M 350 224 V 250 H 295 V 274" fill="none" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>
  <path d="M 850 224 V 250 H 905 V 274" fill="none" stroke="#000000" stroke-width="1.4" marker-end="url(#arr)"/>
  <text x="275" y="244" text-anchor="end" class="cn" font-size="11.6">CAD 尺寸映射（<tspan class="en">×10</tspan><tspan dy="-4" font-size="8.8" class="en">−3</tspan><tspan dy="4" class="en"> m</tspan>）</text>
  <text x="925" y="244" text-anchor="start" class="cn" font-size="11.6">CAE 占位符与截面定义注入（<tspan class="en">mm</tspan>）</text>

  <!-- LEFT: SolidWorks Adapter -->
  <rect x="40" y="278" width="510" height="156" fill="none" stroke="#000000" stroke-width="1.4"/>
  <line x1="40" y1="306" x2="550" y2="306" stroke="#000000" stroke-width="1.0"/>
  <text x="295" y="297" text-anchor="middle" class="cn b" font-size="13.4"><tspan class="en">SolidWorks</tspan> 三维实体模型适配层</text>

  <text x="58" y="328" class="cn" font-size="11.6">• 受控白名单覆盖八域 74 种零件 / 451 实例（总装 113 件 / 714 实例）</text>
  <text x="58" y="350" class="cn" font-size="11.8">• 已实装模板 A/B：单轮廓向内拉伸、双轮廓派生与 113 件材质同步</text>
  <text x="58" y="372" class="cn" font-size="11.8">• 概念预留模板 C：多截面轮廓库切换与特征压缩接口</text>
  <text x="58" y="394" class="cn" font-size="11.8">• 概念预留模板 D：分段阶梯与双断面 <tspan class="it">S</tspan><tspan dy="2" font-size="8.5">0</tspan><tspan dy="-2">/</tspan><tspan class="it">S</tspan><tspan dy="2" font-size="8.5">1</tspan><tspan dy="-2"> 放样接口</tspan></text>
  <text x="58" y="416" class="cn" font-size="11.8">• 原子化事务重建引擎 → 保存前/后写入读回验收与逐对干涉审计</text>

  <!-- RIGHT: ANSYS APDL Adapter -->
  <rect x="650" y="278" width="510" height="156" fill="none" stroke="#000000" stroke-width="1.4"/>
  <line x1="650" y1="306" x2="1160" y2="306" stroke="#000000" stroke-width="1.0"/>
  <text x="905" y="297" text-anchor="middle" class="cn b" font-size="13.4"><tspan class="en">ANSYS APDL</tspan> 有限元模型适配层</text>

  <text x="668" y="328" class="cn" font-size="11.8">• <tspan class="en">SHA-256</tspan> 指纹锁定模板 + 受控占位符定向注入（钢/铝多工况）</text>
  <text x="668" y="350" class="cn" font-size="11.8">• 已实装主模型：<tspan class="en">4,758 BEAM188</tspan> 梁 + <tspan class="en">29 SHELL181</tspan> 显式走道板</text>
  <text x="668" y="372" class="cn" font-size="11.8">• 概念预留多截面：<tspan class="en">SECTYPE, BEAM, CTUBE / I / CHAN</tspan> 接口</text>
  <text x="668" y="394" class="cn" font-size="11.8">• 概念预留变截面：多 <tspan class="en">SECNUM+SECOFFSET</tspan> / <tspan class="en">TAPER</tspan> 接口</text>
  <text x="668" y="416" class="cn" font-size="11.8">• 隔离目录批处理求解 → 自动提取静力、踩踏、模态与疲劳指标</text>

  <!-- Sync Bidirectional Arrow -->
  <line x1="556" y1="356" x2="644" y2="356" stroke="#000000" stroke-width="1.3" stroke-dasharray="4,2.5" marker-start="url(#arrBi)" marker-end="url(#arrBi)"/>
  <text x="600" y="346" text-anchor="middle" class="cn" font-size="11.5">同源参数同步</text>

  <!-- BOTTOM: Consistency Verification Loop -->
  <path d="M 295 434 V 494 H 334" fill="none" stroke="#000000" stroke-width="1.3" stroke-dasharray="5,3" marker-end="url(#arr)"/>
  <path d="M 905 434 V 494 H 866" fill="none" stroke="#000000" stroke-width="1.3" stroke-dasharray="5,3" marker-end="url(#arr)"/>

  <rect x="338" y="458" width="524" height="74" fill="none" stroke="#000000" stroke-width="1.6"/>
  <rect x="341.5" y="461.5" width="517" height="67" fill="none" stroke="#000000" stroke-width="0.7"/>
  <text x="600" y="481" text-anchor="middle" class="cn b" font-size="13.4">跨软件双向回读与六维一致性核验</text>
  <text x="600" y="502" text-anchor="middle" class="cn" font-size="11.6">写入读回验收 <tspan class="en">|<tspan class="it">x</tspan><tspan dy="2" font-size="8.5">c</tspan><tspan dy="-2">− </tspan><tspan class="it">x</tspan><tspan dy="2" font-size="8.5">target</tspan><tspan dy="-2">| ≤ 10</tspan><tspan dy="-4" font-size="8.5">−5</tspan><tspan dy="4"> mm</tspan></tspan>；核验型谱、朝向、起止坐标与量纲</text>
  <text x="600" y="521" text-anchor="middle" class="cn" font-size="11.4">全部通过 → 关联登记有效方案；任一异常 → 事务逆序回滚并阻断合并</text>
</svg>"""


# ==============================================================================
# NATIVE EDITABLE POWERPOINT (.PPTX) HELPERS — 100% TRANSPARENT + BLACK BORDER!
# ==============================================================================
def add_bw_box(slide, left_in, top_in, w_in, h_in, title="", lines=None,
               line_pt=1.2, dashed=False, double_border=False,
               title_pt=10.2, body_pt=8.5, top_title_bar=False):
    shp = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
    shp.fill.background()  # 100% transparent!
    if line_pt <= 0:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = BLACK_RGB
        shp.line.width = Pt(line_pt)
        if dashed:
            shp.line.dash_style = MSO_LINE_DASH_STYLE.DASH

    if double_border:
        inner = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,
                                       Inches(left_in + 0.035), Inches(top_in + 0.035),
                                       Inches(w_in - 0.07), Inches(h_in - 0.07))
        inner.fill.background()
        inner.line.color.rgb = BLACK_RGB
        inner.line.width = Pt(0.6)

    if top_title_bar and title:
        # Clean top horizontal divider bar inside transparent box
        hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(0.28))
        hdr.fill.background()
        hdr.line.color.rgb = BLACK_RGB
        hdr.line.width = Pt(0.9)
        tf = hdr.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = tf.margin_right = Inches(0.05)
        tf.margin_top = tf.margin_bottom = Inches(0.01)
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = title
        r.font.name = "SimSun"
        r.font.size = Pt(title_pt)
        r.font.bold = True
        r.font.color.rgb = BLACK_RGB
        return shp

    tf = shp.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = tf.margin_right = Inches(0.06)
    tf.margin_top = tf.margin_bottom = Inches(0.02)
    first = True
    if title:
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = title
        r.font.name = "SimSun"
        r.font.size = Pt(title_pt)
        r.font.bold = True
        r.font.color.rgb = BLACK_RGB
        first = False
    for ln in (lines or []):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = ln
        r.font.name = "SimSun"
        r.font.size = Pt(body_pt)
        r.font.color.rgb = BLACK_RGB
    return shp


def add_bw_arrow(slide, left_in, top_in, w_in, h_in, direction="right"):
    st = {
        "right": MSO_SHAPE.RIGHT_ARROW,
        "down": MSO_SHAPE.DOWN_ARROW,
        "left": MSO_SHAPE.LEFT_ARROW,
        "up": MSO_SHAPE.UP_ARROW,
    }[direction]
    arr = slide.shapes.add_shape(st, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
    arr.fill.solid()
    arr.fill.fore_color.rgb = BLACK_RGB
    arr.line.fill.background()
    return arr


def add_bw_bar(slide, left_in, top_in, w_in, h_in):
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
    bar.fill.solid()
    bar.fill.fore_color.rgb = BLACK_RGB
    bar.line.fill.background()
    return bar


def build_ch1_bw_pptx(out_pptx: Path) -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---- Slide 1: Fig 1-8 (100% Transparent Black-Border Native Shapes) ----
    s1 = prs.slides.add_slide(blank)
    add_bw_box(s1, 0.35, 0.16, 12.63, 0.96,
               title="自然语言双类工程变型任务输入（不伸缩单层大跨桥梁检查车 · 八结构域多材料空间）",
               line_pt=1.1, dashed=True, title_pt=10.8, top_title_bar=True)
    add_bw_box(s1, 0.55, 0.52, 5.85, 0.50,
               title="任务一：显式指令精确解析与跨软件执行",
               lines=["如“主弦壁厚减薄 1 mm，走道板换 6 mm 5052 铝板，其余独立参数保持不变”"],
               line_pt=1.2, title_pt=10.0, body_pt=8.4)
    add_bw_box(s1, 6.93, 0.52, 5.85, 0.50,
               title="任务二：目标驱动的受约束仿真反馈闭环寻优",
               lines=["如“提载至 2400 kg 且抗 7 级风，在满足强度/挠度/踩踏与疲劳约束下尽量减重”"],
               line_pt=1.2, title_pt=10.0, body_pt=8.4)

    # Routing bus: BOTH Task 1 and Task 2 enter Col 1 top!
    add_bw_arrow(s1, 1.85, 1.14, 0.20, 0.42, "down")
    add_bw_bar(s1, 9.85, 1.12, 0.035, 0.20)
    add_bw_bar(s1, 2.75, 1.28, 7.135, 0.035)
    add_bw_arrow(s1, 2.67, 1.28, 0.20, 0.28, "down")
    add_bw_box(s1, 4.65, 1.17, 4.40, 0.24,
               lines=["两类任务均先进入语义转译与候选生成，不跳过规则与代理门禁"],
               line_pt=0.8, body_pt=8.2)

    # Col 1
    add_bw_box(s1, 0.35, 1.60, 3.92, 2.94,
               title="核心问题一：受控语义转译与候选层（第 4 章）",
               line_pt=1.1, dashed=True, title_pt=10.2, top_title_bar=True)
    add_bw_box(s1, 0.50, 1.98, 3.62, 0.70,
               title="领域知识检索（BM25 / RAG 路由）",
               lines=["按需注入行业规范条款、八域词典与历史案例锚点"], line_pt=1.1, title_pt=9.8, body_pt=8.4)
    add_bw_box(s1, 0.50, 2.76, 3.62, 0.72,
               title="状态快照继承与结构化 JSON Diff 输出",
               lines=["区分独立变量、派生联动量与锁定拓扑，不写原生脚本"], line_pt=1.1, title_pt=9.8, body_pt=8.4)
    add_bw_box(s1, 0.50, 3.56, 3.62, 0.86,
               title="多轮意图消歧与目标驱动候选提议",
               lines=["任务一：转译相对/组合指令；任务二：LLM-ReAct 生成候选", "（离线评估解耦：原始生成正确率 vs 校验拦截防护率）"],
               line_pt=1.1, title_pt=9.8, body_pt=8.1)

    add_bw_arrow(s1, 4.34, 2.50, 0.28, 0.18, "right")
    add_bw_arrow(s1, 4.34, 3.74, 0.28, 0.18, "left")

    # Col 2
    add_bw_box(s1, 4.70, 1.60, 3.93, 2.94,
               title="核心问题三：双重工程可控门禁（第 3～4 章）",
               line_pt=1.1, dashed=True, title_pt=10.2, top_title_bar=True)
    add_bw_box(s1, 4.85, 1.98, 3.63, 1.06,
               title="第一闸门：六层确定性程序规则校验（双任务必经）",
               lines=["格式 → 语义字段 → 量纲单位 → 四级取值域 →", "派生几何约束（内腔/宽厚比/横管）→ 拓扑权限拦截", "越权或关键参数缺失 → 阻断执行并触发交互澄清"],
               line_pt=1.2, title_pt=9.6, body_pt=8.2)
    add_bw_arrow(s1, 6.57, 3.06, 0.18, 0.16, "down")
    add_bw_box(s1, 4.85, 3.24, 3.63, 1.18,
               title="第二闸门：PI-GP 物理引导代理与机会约束预筛",
               lines=["融合第 3 章无量纲力学先验与走道板局部踩踏规则", "毫秒级输出均值与不确定度 σ，执行机会约束过滤", "高风险越界候选退回前端修正，合规候选放行至有限元"],
               line_pt=1.5, double_border=True, title_pt=9.6, body_pt=8.2)

    add_bw_arrow(s1, 8.71, 2.40, 0.28, 0.18, "right")
    add_bw_arrow(s1, 8.71, 3.74, 0.28, 0.18, "right")

    # Col 3
    add_bw_box(s1, 9.06, 1.60, 3.92, 2.94,
               title="核心问题二：双模型版本同步层（第 2、5 章）",
               line_pt=1.1, dashed=True, title_pt=10.2, top_title_bar=True)
    add_bw_box(s1, 9.21, 1.98, 3.62, 0.72,
               title="统一语义参数字典与版本快照库",
               lines=["单一数据源管理八结构域尺寸、钢/铝材质与派生联动量"], line_pt=1.1, title_pt=9.8, body_pt=8.4)
    add_bw_box(s1, 9.21, 2.78, 3.62, 0.76,
               title="SolidWorks 隔离副本事务重建与读回核验",
               lines=["参数写入—读回验收、全量材质同步与 B-rep 逐对干涉审计"], line_pt=1.1, title_pt=9.8, body_pt=8.3)
    add_bw_box(s1, 9.21, 3.62, 3.62, 0.80,
               title="ANSYS APDL 指纹模板批处理与响应提取",
               lines=["梁—壳混合显式铺板模型", "静力 / 3.5 kN 踩踏 / 模态 / 热点疲劳全量自动校核"],
               line_pt=1.1, title_pt=9.8, body_pt=8.3)

    add_bw_arrow(s1, 10.92, 4.58, 0.20, 0.26, "down")
    add_bw_arrow(s1, 6.57, 4.58, 0.20, 0.26, "up")

    # Bottom Layer
    add_bw_box(s1, 0.35, 4.88, 12.63, 1.36,
               title="多维力学规范确定性评价、闭环反馈修正与一致性工程交付（全链路版本可追溯）",
               line_pt=1.1, dashed=True, title_pt=10.5, top_title_bar=True)
    add_bw_box(s1, 0.55, 5.28, 3.85, 0.82,
               title="多维硬/软约束程序自动判据",
               lines=["静力强度挠度 · 局部踩踏 · 模态避振 · 热点疲劳"], line_pt=1.1, title_pt=9.8, body_pt=8.4)
    add_bw_box(s1, 4.70, 5.28, 3.93, 0.82,
               title="未达标/可继续减重 → 反馈修正与回流校准",
               lines=["诊断主动约束转移方向，驱动 LLM-ReAct 受约束迭代"], line_pt=1.1, title_pt=9.8, body_pt=8.4)
    add_bw_box(s1, 8.93, 5.28, 3.85, 0.82,
               title="全项通过 → 一致性工程成果自动交付",
               lines=["三维总装 · 2D 工艺图 · 校核报告 · 人工复核"], line_pt=1.1, title_pt=9.8, body_pt=8.4)

    add_bw_box(s1, 0.35, 6.38, 12.63, 0.36,
               lines=["闭环回传：不合规/违约反馈与版本快照回传前端，触发受约束迭代、PI-GP 增量更新或人工接管"],
               line_pt=1.0, dashed=True, body_pt=8.8)
    add_bw_box(s1, 0.35, 6.82, 12.63, 0.44,
               lines=["职责边界原则：大模型仅负责语义转译、知识组织与候选提议；规则校验、代理预测、三维重建、有限元求解及合规判定均由确定性程序与专业软件执行"],
               line_pt=1.4, body_pt=9.0)

    # ---- Slide 2: Fig 1-9 (100% Transparent Black-Border Native Shapes) ----
    s2 = prs.slides.add_slide(blank)
    stages = [
        ("第 1 章 绪论", "问题凝练与总体定位", False, [
            ("工程痛点与双类任务界定", ["显式修改执行 + 目标驱动受约束闭环寻优"]),
            ("文献评述与方法增量界定", ["梳理物理引导代理、受约束 BO 与跨软件智能体缺口"]),
            ("分层验证与中性评价体系", ["独立变量保持 · 生成/拦截解耦 · 门禁可靠性与三流程对比"]),
        ]),
        ("第 2 章 基准建模", "构型力学与统一参数体系", False, [
            ("构型力学与多口径基准统一", ["分层辨析单管/桁架/整车刚度 · 空间刚架虚功推导", "统一风压、悬臂/活载挠度与走道板踩踏校核口径"]),
            ("SolidWorks 自顶向下建模", ["实装模板 A/B 与八域白名单（覆盖 74 零件 / 451 实例）", "横管中心距补偿 · 四级参数边界 · 概念预留模板 C/D"]),
            ("统一参数字典与双软件映射", ["区分单次锁定与跨工况切换 · 双向参数写入—读回核验", "代表性变更实运行实例与“范围—实现—证据”清单"]),
        ]),
        ("第 3 章 力学边界", "多物理有限元与约束转移", False, [
            ("多级独立数值与模型核验", ["梁—壳混合显式铺板建模与网格收敛性核验", "解析支反力平衡 · 边界敏感性 · 实体焊趾子模型标定"]),
            ("多物理包络与主动约束转移", ["风×动载包络、几何非线性与线性屈曲稳定边界", "走道板踩踏幂律解耦、二维可行域相图与局部补强"]),
            ("模态避振、热点疲劳与先验", ["预应力模态避振分析与钢/铝焊接热点疲劳寿命评估", "向第 4 章交付量化约束判据与无量纲力学先验公式"]),
        ]),
        ("第 4 章 核心方法", "物理引导代理与大模型协同", True, [
            ("RAG 检索与受控 JSON Diff", ["领域知识路由注入规范条款与历史案例上下文", "多轮快照继承、未指定变量保持与六层确定性校验"]),
            ("PI-GP 代理与机会约束门禁", ["空间桁架对数物理残差映射 + 复合核高斯过程建模", "交叉验证、跨材料域外泛化与不确定度覆盖率审计"]),
            ("LLM-ReAct 闭环寻优与消融", ["代理预筛与有限元计算反馈驱动受约束多轮寻优", "规则解析基线对照 · 门禁触发等预算对照与误杀审计"]),
        ]),
        ("第 5 章 系统验证", "原型平台与多场景实运行", False, [
            ("C#/WPF 原型平台集成", ["版本快照 · SW 隔离事务 · APDL 批处理", "自动导出 2D 工艺图与结构校核报告"]),
            ("多方案实运行与逐对干涉审计", ["全 8 域重建与全量 113 件材质同步零错误审计", "跨软件质量趋势一致性分析与 B-rep 干涉对分类定位"]),
            ("三流程效率与端到端对照", ["传统人工 vs 表单参数 vs 自然语言智能体三流程", "解耦统计人工操作时间、求解等待、返工与总耗时"]),
        ]),
    ]

    y = 0.20
    row_h = 1.16
    gap = 0.14
    for idx, (st_title, st_sub, is_core, cards) in enumerate(stages):
        add_bw_box(s2, 0.30, y, 1.80, row_h, title=st_title, lines=[st_sub],
                   line_pt=1.5 if is_core else 1.3, double_border=is_core, title_pt=10.8, body_pt=8.6)
        add_bw_box(s2, 2.22, y, 10.80, row_h, line_pt=1.4 if is_core else 1.0, dashed=(not is_core))
        for j, (ct, clines) in enumerate(cards):
            cx = 2.38 + j * 3.55
            add_bw_box(s2, cx, y + 0.11, 3.30, row_h - 0.22, title=ct, lines=clines,
                       line_pt=1.4 if (is_core and j == 1) else 1.1,
                       double_border=(is_core and j == 1), title_pt=9.6, body_pt=8.0)
            if j < 2:
                add_bw_arrow(s2, cx + 3.34, y + row_h / 2 - 0.07, 0.17, 0.14, "right")
        if idx < len(stages) - 1:
            add_bw_arrow(s2, 7.50, y + row_h + 0.01, 0.18, 0.12, "down")
        y += row_h + gap

    add_bw_box(s2, 0.30, y + 0.02, 12.72, 0.46,
               lines=["第 6 章 总结与展望：凝练双任务受控智能设计核心结论，客观界定适用边界并展望复杂构型拓展与实车试验标定"],
               line_pt=1.4, body_pt=9.6)

    prs.save(out_pptx)
    print(f"SAVED B&W NATIVE EDITABLE CH1 PPTX -> {out_pptx}")


def build_ch2_arch_bw_pptx(out_pptx: Path) -> None:
    """Native 100% transparent black-border editable PowerPoint shapes for Fig 2-8 & Fig 2-10."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---- Slide 1: Fig 2-8 (Assembly Tree + Transactional Rebuild Flow) ----
    s1 = prs.slides.add_slide(blank)
    add_bw_box(s1, 0.25, 0.25, 0.85, 0.65, title="总装层", line_pt=0.0, title_pt=10.5)
    add_bw_box(s1, 0.25, 1.35, 0.85, 0.72, title="子装层", line_pt=0.0, title_pt=10.5)
    add_bw_box(s1, 0.25, 2.55, 0.85, 1.05, title="零件层", line_pt=0.0, title_pt=10.5)

    add_bw_box(s1, 4.35, 0.22, 5.10, 0.68,
               title="总装配体.SLDASM",
               lines=["7 套顶层子装 ｜ 总装 113 种零件 / 714 实例（白名单 74 件 / 451 实例）"],
               line_pt=1.5, double_border=True, title_pt=11.0, body_pt=8.5)
    # Tree trunk & horizontal bar
    add_bw_bar(s1, 6.88, 0.90, 0.025, 0.24)
    add_bw_bar(s1, 2.55, 1.12, 8.70, 0.025)
    for cx in (2.55, 5.45, 8.35, 11.25):
        add_bw_bar(s1, cx - 0.012, 1.12, 0.025, 0.22)

    sub_specs = [
        ("中部水平桁架（桁架1）", ["×1 套 ｜ 188 组成件"],
         "上/下弦杆（Tier-1 参数化）", ["横向联系管与过渡弦杆联动", "50×50×5 腹杆、端部法兰板", "4 mm 防滑走道铺板与安全护栏"]),
        ("侧向斜桁架（桁架2）", ["×2 套对称复用 ｜ 115×2 件"],
         "斜上/下弦杆（32° 参数化）", ["上弦横管管长 / 下横管截面联动", "过渡短弦杆与双端对接法兰", "4 mm 斜梯防滑踏步与扶手"]),
        ("端部竖向通道（桁架3）", ["左/右各 ×1 套 ｜ 94×2 件"],
         "子装：上下爬梯 / 翻盖门装配体", ["不锈钢合页与防滑花纹踏板", "50×50×5 竖向立柱与横档", "底部对接法兰板（螺栓固连）"]),
        ("固定与活动门架总装配", ["固定 50 件 / 活动 58 件（轨距 4200 mm）"],
         "子装：支撑连接杆与双门架", ["H150×150×10×7 型钢门架（Tier-2）", "顶部铰接吊板与 Φ90 加强板", "12 号槽钢底座（轨行接口锁定）"]),
    ]
    for i, (st, sl, pt, pl) in enumerate(sub_specs):
        x = 1.25 + i * 2.90
        add_bw_box(s1, x, 1.34, 2.62, 0.72, title=st, lines=sl, line_pt=1.2, title_pt=9.8, body_pt=8.2)
        add_bw_arrow(s1, x + 1.23, 2.10, 0.16, 0.26, "down")
        add_bw_box(s1, x, 2.40, 2.62, 1.16, title=pt, lines=pl, line_pt=1.0, title_pt=9.2, body_pt=8.0)

    add_bw_box(s1, 3.20, 3.68, 7.00, 0.30, lines=["(a) 三级装配体树状层级结构"], line_pt=0.0, body_pt=10.5)

    # Panel (b) Transactional pipeline
    pipe_specs = [
        ("受控设计变量", ["上/下弦 (b, h, t) 与八域厚度", "母型基准 70×70×5 mm"], False),
        ("派生与联动计算", ["bi = b−2t, hi = h−2t", "Llink = 1280 + (70−b)"], False),
        ("预检、写入与逐级重建", ["Preflight → SetSystemValue3", "工作副本隔离 + 方程式驱动"], False),
        ("保存前/后双读回验收", ["|x读回 − x目标| ≤ 10⁻⁵ mm", "重开校验 / 配合 / 逐对干涉"], False),
        ("事务提交 / 逆序回滚", ["通过 → 落盘并登记", "失败 → 逆序还原原值"], True),
    ]
    px = 0.35
    for idx, (pt, pl, dbl) in enumerate(pipe_specs):
        w = 2.28 if idx < 4 else 2.08
        add_bw_box(s1, px, 4.22, w, 1.12, title=pt, lines=pl,
                   line_pt=1.5 if dbl else 1.2, double_border=dbl, title_pt=9.8, body_pt=8.4)
        if idx < 4:
            add_bw_arrow(s1, px + w + 0.08, 4.70, 0.22, 0.16, "right")
        px += w + 0.38

    add_bw_box(s1, 0.35, 5.56, 12.60, 0.38,
               lines=["异常回滚环路：超差或重建/配合异常时拒绝更新，逆序恢复原值并回退至上一基准版本"],
               line_pt=1.0, dashed=True, body_pt=8.8)
    add_bw_box(s1, 2.60, 6.08, 8.20, 0.32, lines=["(b) 参数驱动、联动补偿与装配事务化重建核验流程"], line_pt=0.0, body_pt=10.5)

    # ---- Slide 2: Fig 2-10 (Unified Parameter Dictionary & Dual-Software Mapping) ----
    s2 = prs.slides.add_slide(blank)
    add_bw_box(s2, 3.20, 0.22, 6.93, 0.68,
               title="设计需求输入（自然语言 / 参数表单 / 截面与变截面配置）",
               lines=["仅输出规范化参数编码与变化模式，不直接操作软件底层标识"],
               line_pt=1.3, title_pt=10.6, body_pt=8.8)
    add_bw_arrow(s2, 6.57, 0.94, 0.20, 0.30, "down")

    add_bw_box(s2, 0.50, 1.28, 12.33, 1.72,
               title="统一语义参数字典与设计版本快照（单一数据源）",
               line_pt=1.5, double_border=True, title_pt=10.8, top_title_bar=True)
    dict_cols = [
        ("编码、八域多材与别名", ["已实装：G1~G8 闭口管与钢/铝材", "概念预留：CTUBE/I/CHAN 及变截面", "复合规格自动拆解，隔离语义歧义"]),
        ("量纲与四级分层边界", ["语义/执行域：[20,500]/[40,200] mm", "离散装配核验优先：b, h ∈ [60, 85] mm", "锁定 4200 mm 轨距及总跨/总高拓扑"]),
        ("派生与关联联动规则", ["bi = b−2t, hi = h−2t", "上弦横管 Llink = 1280 + (70−b)", "分段偏心共面补偿与过渡件联动"]),
        ("工作副本与模板校验", ["只读母型隔离 / 独立工作副本", "事务原值快照 + 隔离算例目录", "APDL 模板指纹完整性锁定校验"]),
    ]
    for j, (ct, cl) in enumerate(dict_cols):
        add_bw_box(s2, 0.66 + j * 3.04, 1.66, 2.90, 1.22, title=ct, lines=cl,
                   line_pt=0.9, dashed=True, title_pt=9.6, body_pt=8.2)

    add_bw_arrow(s2, 3.30, 3.06, 0.20, 0.36, "down")
    add_bw_arrow(s2, 9.83, 3.06, 0.20, 0.36, "down")
    add_bw_box(s2, 0.65, 3.08, 2.55, 0.30, lines=["CAD 尺寸映射（×10⁻³ m）"], line_pt=0.0, body_pt=8.6)
    add_bw_box(s2, 10.12, 3.08, 2.85, 0.30, lines=["CAE 占位符与截面定义注入（mm）"], line_pt=0.0, body_pt=8.6)

    add_bw_box(s2, 0.50, 3.48, 5.55, 2.15,
               title="SolidWorks 三维实体模型适配层",
               line_pt=1.3, title_pt=10.5, top_title_bar=True)
    add_bw_box(s2, 0.62, 3.84, 5.31, 1.70,
               lines=[
                   "• 受控白名单覆盖八域 74 种零件 / 451 实例（总装 113 件 / 714 实例）",
                   "• 已实装模板 A/B：单轮廓向内拉伸、双轮廓派生与 113 件材质同步",
                   "• 概念预留模板 C：多截面轮廓库切换与特征压缩接口",
                   "• 概念预留模板 D：分段阶梯与双断面 S0/S1 放样接口",
                   "• 原子化事务重建引擎 → 保存前/后写入读回验收与逐对干涉审计",
               ], line_pt=0.0, body_pt=8.5)

    add_bw_box(s2, 7.28, 3.48, 5.55, 2.15,
               title="ANSYS APDL 有限元模型适配层",
               line_pt=1.3, title_pt=10.5, top_title_bar=True)
    add_bw_box(s2, 7.40, 3.84, 5.31, 1.70,
               lines=[
                   "• SHA-256 指纹锁定模板 + 受控占位符定向注入（钢/铝多工况）",
                   "• 已实装主模型：4,758 BEAM188 梁 + 29 SHELL181 显式走道板",
                   "• 概念预留多截面：SECTYPE, BEAM, CTUBE / I / CHAN 接口",
                   "• 概念预留变截面：多 SECNUM+SECOFFSET / TAPER 接口",
                   "• 隔离目录批处理求解 → 自动提取静力、踩踏、模态与疲劳指标",
               ], line_pt=0.0, body_pt=8.5)

    add_bw_box(s2, 6.12, 4.30, 1.09, 0.44, lines=["同源参数同步", "◄═════►"], line_pt=0.0, body_pt=8.2)

    add_bw_arrow(s2, 3.30, 5.68, 0.20, 0.34, "down")
    add_bw_arrow(s2, 9.83, 5.68, 0.20, 0.34, "down")

    add_bw_box(s2, 3.40, 6.08, 6.53, 1.08,
               title="跨软件双向回读与六维一致性核验",
               lines=[
                   "写入读回验收 |xc − xtarget| ≤ 10⁻⁵ mm；核验型谱、朝向、起止坐标与量纲",
                   "全部通过 → 关联登记有效方案；任一异常 → 事务逆序回滚并阻断合并",
               ],
               line_pt=1.5, double_border=True, title_pt=10.5, body_pt=8.6)

    prs.save(out_pptx)
    print(f"SAVED B&W NATIVE EDITABLE CH2 PPTX -> {out_pptx}")


def update_ch2_pptx_slides(png28: Path, png210: Path) -> None:
    ch2_pptx = CH2_PPT / "第2章_全套可编辑图集.pptx"
    if not ch2_pptx.exists():
        return
    prs = Presentation(str(ch2_pptx))
    for slide_idx, png_path, label in [(7, png28, "Slide 8 (Fig 2-8)"), (9, png210, "Slide 10 (Fig 2-10)")]:
        if len(prs.slides) > slide_idx and png_path.exists():
            slide = prs.slides[slide_idx]
            for shp in list(slide.shapes):
                if shp.shape_type == 13:  # PICTURE
                    l, t, w = shp.left, shp.top, shp.width
                    shp._element.getparent().remove(shp._element)
                    slide.shapes.add_picture(str(png_path), l, t, width=w)
                    print(f"UPDATED CH2 PPTX {label}")
                    break
    prs.save(str(ch2_pptx))


def main() -> None:
    # 1. Chapter 1 SVGs & 600-DPI PNGs
    svg18 = CH1_SVG / "图1-8_双任务受控语义解析与PI-GP门禁核心架构.svg"
    png18 = CH1_PNG / "图1-8_双任务受控语义解析与PI-GP门禁核心架构.png"
    svg18.write_text(FIG1_8_BW_SVG, encoding="utf-8")
    render_svg_to_png(svg18, png18, 1200, 680)

    svg19 = CH1_SVG / "图1-9_桥梁检查车受控智能变型设计总体技术路线.svg"
    png19 = CH1_PNG / "图1-9_桥梁检查车受控智能变型设计总体技术路线.png"
    svg19.write_text(FIG1_9_BW_SVG, encoding="utf-8")
    render_svg_to_png(svg19, png19, 1200, 688)

    build_ch1_bw_pptx(CH1_PPT / "第1章_核心架构与技术路线_原生可编辑图集.pptx")

    # 2. Chapter 2 SVGs & 600-DPI PNGs (Fig 2-8 & Fig 2-10)
    svg28 = CH2_SVG / "图2-8_多层级三维装配架构与事务化重建流程.svg"
    png28 = CH2_PNG / "图2-8_多层级三维装配架构与事务化重建流程.png"
    svg28.write_text(FIG2_8_BW_SVG, encoding="utf-8")
    render_svg_to_png(svg28, png28, 1280, 536)

    svg210 = CH2_SVG / "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.svg"
    png210 = CH2_PNG / "图2-10_统一参数字典与SolidWorks-APDL双向映射架构.png"
    svg210.write_text(FIG2_10_BW_SVG, encoding="utf-8")
    render_svg_to_png(svg210, png210, 1200, 548)

    update_ch2_pptx_slides(png28, png210)
    build_ch2_arch_bw_pptx(CH2_PPT / "第2章_架构与映射图_原生可编辑图集.pptx")


if __name__ == "__main__":
    main()
