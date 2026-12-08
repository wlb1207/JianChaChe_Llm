# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "python-pptx>=1.0",
#     "pillow>=10.3",
#     "numpy>=1.26",
# ]
# ///
"""
Build Chapter 1 Round-2 finalized architecture & technical roadmap figures:
  - Fig 1-8: Dual-Task ("Explicit Edit" + "Goal-Driven Optimization") unified entry into
             Col 1 (Controlled Semantic Translation & Proposal) ->
             Col 2 (Dual Engineering Controllability Gates: 6-Layer Deterministic Rules + PI-GP Chance-Constrained Gate) ->
             Col 3 (Dual-Model Version Sync: SolidWorks + ANSYS APDL) ->
             Bottom (Deterministic Mechanical Evaluation, Closed-Loop Feedback & Engineering Delivery).
             Fixes the Round-1 Task-2 downward arrow routing so Task 2 strictly traverses Col 1 -> Col 2 -> Col 3!
  - Fig 1-9: Clean 6-Chapter Overall Technical Roadmap (removes internal "A+B" shorthand,
             trims repetitive low-level counts, aligns exact 74 parts / 451 instances / 113 material-synced parts,
             and enforces ASME V&V 10 numerical verification vs physical validation wording).
Outputs:
  1. Pure-vector editable SVG (Illustrator / Inkscape / Visio)
  2. Crisp 600-DPI PNG (via headless Edge for Word insertion)
  3. 100% Native Editable PowerPoint (.pptx) where every box, arrow, connector, and label is a native PPTX shape.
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
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

CH1_BUNDLE = Path(r"E:\毕业论文\02已写论文\第一章\第1章_最终图件与可编辑源文件汇总")
DIR_PNG = CH1_BUNDLE / "01_论文终版高清图_600DPI"
DIR_SVG = CH1_BUNDLE / "02_纯矢量可编辑源文件_SVG"
DIR_PPT = CH1_BUNDLE / "03_原生可编辑PPTX图集"
TMP_DIR = Path(r"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch0_CalibAndRefs\ch1_fig_tmp")

for d in (DIR_PNG, DIR_SVG, DIR_PPT, TMP_DIR):
    d.mkdir(parents=True, exist_ok=True)


def rgb_hex(h: str) -> RGBColor:
    h = h.lstrip("#")
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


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
    tmp_html = TMP_DIR / f"_{svg_path.stem}.html"
    tmp_html.write_text(
        f"""<!doctype html><html><head><meta charset="utf-8"><style>
        *{{margin:0;padding:0;box-sizing:border-box;}}
        html,body{{width:{w_px}px;height:{h_px}px;background:#ffffff;overflow:hidden;}}
        svg{{display:block;width:{w_px}px;height:{h_px}px;}}
        </style></head><body>{svg_text}</body></html>""",
        encoding="utf-8",
    )
    raw_png = TMP_DIR / f"_{svg_path.stem}_raw.png"
    cmd = [
        browser, "--headless=new", "--disable-gpu", "--hide-scrollbars",
        "--force-device-scale-factor=3",
        f"--window-size={w_px},{h_px + 20}",
        f"--screenshot={raw_png}",
        "file:///" + str(tmp_html).replace("\\", "/"),
    ]
    subprocess.run(cmd, check=True, timeout=45, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    im = Image.open(raw_png).convert("RGB")
    np_im = np.asarray(im)
    mask = np.any(np_im < 250, axis=2)
    ys, xs = np.where(mask)
    if len(ys) > 0:
        pad = 24
        im = im.crop((max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad),
                      min(im.width, int(xs.max()) + pad), min(im.height, int(ys.max()) + pad)))
    im.save(png_path, dpi=(600, 600))
    print(f"RENDERED PNG -> {png_path.name} ({im.size[0]}x{im.size[1]})")


# ==============================================================================
# PURE-VECTOR SVG 1: FIG 1-8 (Dual-Task Strictly Routed via Col 1 -> Col 2 -> Col 3)
# ==============================================================================
FIG1_8_SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 660" width="1200" height="660">
  <defs>
    <style>
      .cn { font-family: "SimSun", "STSong", serif; }
      .en { font-family: "Times New Roman", serif; }
      .b  { font-weight: 700; }
    </style>
    <marker id="arrN" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M0,1 L9,5 L0,9 z" fill="#1B365D"/>
    </marker>
    <marker id="arrT" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M0,1 L9,5 L0,9 z" fill="#0F766E"/>
    </marker>
    <marker id="arrR" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M0,1 L9,5 L0,9 z" fill="#A63429"/>
    </marker>
  </defs>

  <rect width="1200" height="660" fill="#FFFFFF"/>

  <!-- Top Row: Dual Natural Language Design Tasks -->
  <rect x="30" y="16" width="1140" height="84" rx="4" fill="#F8FAFC" stroke="#1B365D" stroke-width="1.6"/>
  <rect x="30" y="16" width="1140" height="26" rx="4" fill="#1B365D"/>
  <text x="600" y="34" text-anchor="middle" class="cn b" font-size="13.5" fill="#FFFFFF">自然语言双类工程变型任务输入（不伸缩单层大跨桥梁检查车 · 八结构域与多材料设计空间）</text>

  <rect x="48" y="50" width="525" height="42" rx="3" fill="#EEF4FA" stroke="#3B6EA5" stroke-width="1.2"/>
  <text x="310" y="67" text-anchor="middle" class="cn b" font-size="12.5" fill="#1B365D">任务一：显式指令精确解析与跨软件执行</text>
  <text x="310" y="84" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">如“主弦壁厚减薄 1 mm，走道板换 6 mm 5052 铝板，其余独立参数保持不变”</text>

  <rect x="627" y="50" width="525" height="42" rx="3" fill="#EDF7F6" stroke="#0F766E" stroke-width="1.2"/>
  <text x="890" y="67" text-anchor="middle" class="cn b" font-size="12.5" fill="#0F766E">任务二：目标驱动的受约束仿真反馈闭环寻优</text>
  <text x="890" y="84" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">如“提载至 2400 kg 且抗 7 级风，在满足强度/挠度/踩踏与疲劳约束下尽量减重”</text>

  <!-- Unified Entry Routing: BOTH Task 1 and Task 2 STRICTLY enter Col 1 first (NO bypassing Col 1/Col 2!) -->
  <path d="M 175 92 V 146" fill="none" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>
  <path d="M 890 92 V 120 H 255 V 146" fill="none" stroke="#0F766E" stroke-width="1.8" marker-end="url(#arrT)"/>
  <rect x="435" y="109" width="380" height="20" rx="3" fill="#FFFFFF" stroke="#0F766E" stroke-width="0.9"/>
  <text x="625" y="123" text-anchor="middle" class="cn b" font-size="11.0" fill="#0F766E">两类任务均先进入语义转译与候选生成，绝不跳过规则与代理门禁</text>

  <!-- Middle Layer: 3 Core Research Problems (Left -> Middle -> Right) -->
  <!-- Col 1: Semantic Parsing & Candidate Proposal (Problem 1) -->
  <rect x="30" y="150" width="352" height="252" rx="4" fill="#F8FAFC" stroke="#1B365D" stroke-width="1.6"/>
  <rect x="30" y="150" width="352" height="30" rx="4" fill="#EBF1F6" stroke="#1B365D" stroke-width="1.2"/>
  <text x="206" y="170" text-anchor="middle" class="cn b" font-size="13.2" fill="#1B365D">核心问题一：受控语义转译与候选层（第 4 章）</text>

  <rect x="46" y="192" width="320" height="54" rx="3" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.1"/>
  <text x="206" y="212" text-anchor="middle" class="cn b" font-size="12.2" fill="#1B365D">领域知识检索（BM25 / RAG 路由）</text>
  <text x="206" y="232" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">按需注入行业规范条款、八域词典与相似历史案例锚点</text>

  <rect x="46" y="256" width="320" height="56" rx="3" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.1"/>
  <text x="206" y="276" text-anchor="middle" class="cn b" font-size="12.2" fill="#1B365D">状态快照继承与结构化 JSON Diff 输出</text>
  <text x="206" y="296" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">显式区分独立变量、派生联动量与锁定拓扑，不写原生脚本</text>

  <rect x="46" y="322" width="320" height="66" rx="3" fill="#EEF4FA" stroke="#3B6EA5" stroke-width="1.1"/>
  <text x="206" y="342" text-anchor="middle" class="cn b" font-size="12.2" fill="#1B365D">多轮意图消歧与目标驱动候选提议</text>
  <text x="206" y="360" text-anchor="middle" class="cn" font-size="10.9" fill="#334155">任务一：精确转译相对/组合指令；任务二：LLM-ReAct 生成候选</text>
  <text x="206" y="376" text-anchor="middle" class="cn" font-size="10.6" fill="#475569">（离线评估严格解耦：原始生成正确率 vs 校验拦截防护率）</text>

  <!-- Arrows Col 1 <-> Col 2 -->
  <line x1="382" y1="242" x2="418" y2="242" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>
  <!-- Gate rejection fast self-correction feedback from Col 2 back to Col 1 -->
  <line x1="422" y1="354" x2="386" y2="354" stroke="#A63429" stroke-width="1.5" stroke-dasharray="4,2.5" marker-end="url(#arrR)"/>
  <text x="402" y="344" text-anchor="middle" class="cn b" font-size="9.6" fill="#A63429">拦截</text>
  <text x="402" y="369" text-anchor="middle" class="cn b" font-size="9.6" fill="#A63429">纠偏</text>

  <!-- Col 2: Deterministic Gate + PI-GP Gate (Problem 3) -->
  <rect x="422" y="150" width="356" height="252" rx="4" fill="#FDF8F7" stroke="#A63429" stroke-width="1.6"/>
  <rect x="422" y="150" width="356" height="30" rx="4" fill="#F9E5E3" stroke="#A63429" stroke-width="1.2"/>
  <text x="600" y="170" text-anchor="middle" class="cn b" font-size="13.2" fill="#A63429">核心问题三：双重工程可控门禁（第 3～4 章）</text>

  <rect x="438" y="192" width="324" height="84" rx="3" fill="#FFFFFF" stroke="#C96A63" stroke-width="1.1"/>
  <text x="600" y="211" text-anchor="middle" class="cn b" font-size="12.2" fill="#A63429">第一闸门：六层确定性程序规则校验（双任务必经）</text>
  <text x="600" y="230" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">格式 → 语义字段 → 量纲单位 → 四级取值域 →</text>
  <text x="600" y="247" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">派生几何约束（内腔/宽厚比/横管）→ 拓扑权限拦截</text>
  <text x="600" y="264" text-anchor="middle" class="cn" font-size="10.4" fill="#A63429">越权或关键参数缺失 → 阻断执行并触发交互澄清</text>

  <!-- Down arrow Gate 1 -> Gate 2 (for Task 2) -->
  <line x1="600" y1="276" x2="600" y2="294" stroke="#0F766E" stroke-width="1.5" marker-end="url(#arrT)"/>
  <text x="676" y="289" text-anchor="middle" class="cn" font-size="10.0" fill="#0F766E">任务二进入代理预筛</text>

  <rect x="438" y="298" width="324" height="92" rx="3" fill="#EDF7F6" stroke="#0F766E" stroke-width="1.3"/>
  <text x="600" y="317" text-anchor="middle" class="cn b" font-size="12.1" fill="#0F766E">第二闸门：PI-GP 物理引导代理与机会约束预筛</text>
  <text x="600" y="336" text-anchor="middle" class="cn" font-size="11.0" fill="#1E293B">融合第 3 章无量纲力学先验与走道板局部踩踏规则</text>
  <text x="600" y="353" text-anchor="middle" class="cn" font-size="11.0" fill="#1E293B">毫秒级输出均值与不确定度 σ，执行机会约束置信过滤</text>
  <text x="600" y="370" text-anchor="middle" class="cn" font-size="10.6" fill="#0F766E">高风险越界候选退回前端修正，合规候选放行至有限元</text>
  <text x="600" y="384" text-anchor="middle" class="cn" font-size="10.2" fill="#475569">（兼顾低仿真预算与跨材料域外泛化可靠性审计）</text>

  <!-- Arrows Col 2 -> Col 3 (Explicit Task 1 from Gate 1 + Task 2 from Gate 2) -->
  <line x1="778" y1="234" x2="814" y2="234" stroke="#1B365D" stroke-width="1.7" marker-end="url(#arrN)"/>
  <text x="796" y="224" text-anchor="middle" class="cn b" font-size="9.5" fill="#1B365D">任务一</text>
  <line x1="778" y1="344" x2="814" y2="344" stroke="#0F766E" stroke-width="1.7" marker-end="url(#arrT)"/>
  <text x="796" y="334" text-anchor="middle" class="cn b" font-size="9.5" fill="#0F766E">任务二</text>

  <!-- Col 3: Dual-Model Sync & Verification (Problem 2) -->
  <rect x="818" y="150" width="352" height="252" rx="4" fill="#F8FAFC" stroke="#1B365D" stroke-width="1.6"/>
  <rect x="818" y="150" width="352" height="30" rx="4" fill="#EBF1F6" stroke="#1B365D" stroke-width="1.2"/>
  <text x="994" y="170" text-anchor="middle" class="cn b" font-size="13.2" fill="#1B365D">核心问题二：双模型版本同步层（第 2、5 章）</text>

  <rect x="834" y="192" width="320" height="56" rx="3" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.1"/>
  <text x="994" y="212" text-anchor="middle" class="cn b" font-size="12.2" fill="#1B365D">统一语义参数字典与版本快照库</text>
  <text x="994" y="232" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">单一数据源管理八结构域尺寸、钢/铝材质与派生联动量</text>

  <rect x="834" y="258" width="320" height="60" rx="3" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.1"/>
  <text x="994" y="278" text-anchor="middle" class="cn b" font-size="12.2" fill="#1B365D">SolidWorks 隔离副本事务重建与读回核验</text>
  <text x="994" y="298" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">参数写入—读回验收、全量材质同步与 B-rep 逐对干涉审计</text>

  <rect x="834" y="328" width="320" height="60" rx="3" fill="#FFFFFF" stroke="#94A3B8" stroke-width="1.1"/>
  <text x="994" y="348" text-anchor="middle" class="cn b" font-size="12.2" fill="#1B365D">ANSYS APDL 指纹模板批处理与响应提取</text>
  <text x="994" y="368" text-anchor="middle" class="cn" font-size="10.9" fill="#334155">梁—壳混合显式铺板模型 · 静力/踩踏/模态/疲劳自动校核</text>

  <!-- Single Clean Output Arrow Col 3 -> Bottom Layer -->
  <line x1="994" y1="402" x2="994" y2="438" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>

  <!-- Bottom Layer: Deterministic Mechanical Evaluation & Closed-Loop Feedback -->
  <rect x="30" y="442" width="1140" height="104" rx="4" fill="#F1F5F9" stroke="#334155" stroke-width="1.5"/>
  <text x="600" y="464" text-anchor="middle" class="cn b" font-size="13.5" fill="#0F172A">多维力学规范确定性评价、闭环反馈修正与一致性工程交付（全链路版本可追溯）</text>

  <rect x="48" y="476" width="340" height="56" rx="3" fill="#FFFFFF" stroke="#475569" stroke-width="1.1"/>
  <text x="218" y="497" text-anchor="middle" class="cn b" font-size="12.0" fill="#1B365D">多维硬/软约束程序自动判据</text>
  <text x="218" y="517" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">静力强度挠度 · 局部踩踏 · 模态避振 · 热点疲劳</text>

  <rect x="412" y="476" width="376" height="56" rx="3" fill="#EDF7F6" stroke="#0F766E" stroke-width="1.2"/>
  <text x="600" y="497" text-anchor="middle" class="cn b" font-size="12.0" fill="#0F766E">未达标/可继续减重 → 反馈修正 &amp; 回流校准</text>
  <text x="600" y="517" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">诊断主动约束转移方向，驱动 LLM-ReAct 下一轮受约束寻优</text>

  <rect x="812" y="476" width="340" height="56" rx="3" fill="#EEF4FA" stroke="#1B365D" stroke-width="1.2"/>
  <text x="982" y="497" text-anchor="middle" class="cn b" font-size="12.0" fill="#1B365D">全项通过 → 一致性工程成果自动交付</text>
  <text x="982" y="517" text-anchor="middle" class="cn" font-size="11.0" fill="#334155">更新三维总装 · 2D 工艺图 · 校核报告 · 人工复核</text>

  <!-- Feedback Loop Arrow from Bottom back to Col 1 & PI-GP Update -->
  <path d="M 600 546 V 586 H 14 V 276 H 26" fill="none" stroke="#A63429" stroke-width="1.6" stroke-dasharray="6,3" marker-end="url(#arrR)"/>
  <path d="M 600 442 V 406" fill="none" stroke="#0F766E" stroke-width="1.6" stroke-dasharray="5,3" marker-end="url(#arrT)"/>
  <text x="315" y="579" text-anchor="middle" class="cn b" font-size="11.4" fill="#A63429">不合规/违约反馈与版本快照回传前端（触发受约束迭代或人工接管）</text>
  <text x="720" y="427" text-anchor="middle" class="cn b" font-size="10.4" fill="#0F766E">ANSYS 计算结果回流校准 PI-GP</text>

  <!-- Bottom Role Boundary Bar -->
  <rect x="30" y="604" width="1140" height="36" rx="3" fill="#1B365D"/>
  <text x="600" y="627" text-anchor="middle" class="cn" font-size="11.8" fill="#FFFFFF">职责边界原则：大语言模型仅负责语义转译、知识组织与候选提议；规则校验、代理预测、三维重建、有限元求解及合规判定均由确定性程序与专业软件执行</text>
</svg>"""


# ==============================================================================
# PURE-VECTOR SVG 2: FIG 1-9 (Clean Academic 6-Chapter Technical Roadmap)
# ==============================================================================
FIG1_9_SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 680" width="1200" height="680">
  <defs>
    <style>
      .cn { font-family: "SimSun", "STSong", serif; }
      .en { font-family: "Times New Roman", serif; }
      .b  { font-weight: 700; }
    </style>
    <marker id="arrN" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M0,1 L9,5 L0,9 z" fill="#1B365D"/>
    </marker>
    <marker id="arrT" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M0,1 L9,5 L0,9 z" fill="#0F766E"/>
    </marker>
  </defs>

  <rect width="1200" height="680" fill="#FFFFFF"/>

  <!-- Stage 1: Chapter 1 -->
  <rect x="28" y="18" width="152" height="74" rx="4" fill="#1B365D"/>
  <text x="104" y="48" text-anchor="middle" class="cn b" font-size="13.5" fill="#FFFFFF">第 1 章 绪论</text>
  <text x="104" y="70" text-anchor="middle" class="cn" font-size="11.4" fill="#DCE6F1">问题凝练与总体定位</text>

  <rect x="196" y="18" width="976" height="74" rx="4" fill="#F8FAFC" stroke="#1B365D" stroke-width="1.4"/>
  <rect x="212" y="30" width="295" height="50" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="359" y="51" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">工程痛点与双类任务界定</text>
  <text x="359" y="69" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">显式修改执行 + 目标驱动受约束闭环寻优</text>

  <rect x="536" y="30" width="295" height="50" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="683" y="51" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">文献评述与方法增量界定</text>
  <text x="683" y="69" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">梳理物理引导代理、受约束 BO 与跨软件智能体缺口</text>

  <rect x="860" y="30" width="295" height="50" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="1007" y="51" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">分层验证与中性评价体系</text>
  <text x="1007" y="69" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">独立变量保持 · 生成/拦截解耦 · 门禁可靠性与三流程对比</text>
  <line x1="507" y1="55" x2="532" y2="55" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>
  <line x1="831" y1="55" x2="856" y2="55" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>

  <line x1="600" y1="92" x2="600" y2="118" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>

  <!-- Stage 2: Chapter 2 -->
  <rect x="28" y="122" width="152" height="92" rx="4" fill="#234E70"/>
  <text x="104" y="154" text-anchor="middle" class="cn b" font-size="13.5" fill="#FFFFFF">第 2 章 基准建模</text>
  <text x="104" y="176" text-anchor="middle" class="cn" font-size="11.2" fill="#DCE6F1">构型力学与跨模型</text>
  <text x="104" y="194" text-anchor="middle" class="cn" font-size="11.2" fill="#DCE6F1">统一参数体系</text>

  <rect x="196" y="122" width="976" height="92" rx="4" fill="#F8FAFC" stroke="#234E70" stroke-width="1.4"/>
  <rect x="212" y="136" width="295" height="64" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="359" y="156" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">构型力学与多口径基准统一</text>
  <text x="359" y="174" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">分层辨析单管/桁架/整车刚度 · 空间刚架虚功推导</text>
  <text x="359" y="190" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">统一风压、悬臂/活载挠度与走道板踩踏校核口径</text>

  <rect x="536" y="136" width="295" height="64" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="683" y="156" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">SolidWorks 自顶向下参数化建模</text>
  <text x="683" y="174" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">实装模板 A/B 与八域白名单（覆盖 74 零件 / 451 实例）</text>
  <text x="683" y="190" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">横管中心距补偿 · 四级参数边界 · 概念预留模板 C/D</text>

  <rect x="860" y="136" width="295" height="64" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="1007" y="156" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">统一参数字典与双软件映射</text>
  <text x="1007" y="174" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">区分单次锁定与跨工况切换 · 双向参数写入—读回核验</text>
  <text x="1007" y="190" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">代表性变更实运行实例与“范围—实现—证据”清单</text>
  <line x1="507" y1="168" x2="532" y2="168" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>
  <line x1="831" y1="168" x2="856" y2="168" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>

  <line x1="600" y1="214" x2="600" y2="240" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>

  <!-- Stage 3: Chapter 3 -->
  <rect x="28" y="244" width="152" height="98" rx="4" fill="#0F766E"/>
  <text x="104" y="276" text-anchor="middle" class="cn b" font-size="13.5" fill="#FFFFFF">第 3 章 力学边界</text>
  <text x="104" y="298" text-anchor="middle" class="cn" font-size="11.2" fill="#E0F2F1">多物理有限元与</text>
  <text x="104" y="316" text-anchor="middle" class="cn" font-size="11.2" fill="#E0F2F1">主动约束转移规律</text>

  <rect x="196" y="244" width="976" height="98" rx="4" fill="#F0FDFA" stroke="#0F766E" stroke-width="1.5"/>
  <rect x="212" y="258" width="295" height="70" rx="3" fill="#FFFFFF" stroke="#0F766E"/>
  <text x="359" y="277" text-anchor="middle" class="cn b" font-size="12" fill="#0F766E">多级独立数值与模型核验</text>
  <text x="359" y="295" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">梁—壳混合显式铺板建模与网格收敛性核验</text>
  <text x="359" y="312" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">解析支反力平衡 · 边界敏感性 · 实体焊趾子模型标定</text>

  <rect x="536" y="258" width="295" height="70" rx="3" fill="#FFFFFF" stroke="#0F766E"/>
  <text x="683" y="277" text-anchor="middle" class="cn b" font-size="12" fill="#0F766E">多物理包络与主动约束转移</text>
  <text x="683" y="295" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">风×动载包络、几何非线性与线性屈曲稳定边界</text>
  <text x="683" y="312" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">走道板踩踏幂律解耦、二维可行域相图与局部补强</text>

  <rect x="860" y="258" width="295" height="70" rx="3" fill="#FFFFFF" stroke="#0F766E"/>
  <text x="1007" y="277" text-anchor="middle" class="cn b" font-size="12" fill="#0F766E">模态避振、热点疲劳与先验交付</text>
  <text x="1007" y="295" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">预应力模态避振分析与钢/铝焊接热点疲劳寿命评估</text>
  <text x="1007" y="312" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">向第 4 章交付量化约束判据与无量纲力学先验公式</text>
  <line x1="507" y1="293" x2="532" y2="293" stroke="#0F766E" stroke-width="1.4" marker-end="url(#arrT)"/>
  <line x1="831" y1="293" x2="856" y2="293" stroke="#0F766E" stroke-width="1.4" marker-end="url(#arrT)"/>

  <line x1="600" y1="342" x2="600" y2="368" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>

  <!-- Stage 4: Chapter 4 (Formal Academic Title, NO internal "A+B" shorthand) -->
  <rect x="28" y="372" width="152" height="104" rx="4" fill="#A63429"/>
  <text x="104" y="405" text-anchor="middle" class="cn b" font-size="13.5" fill="#FFFFFF">第 4 章 核心方法</text>
  <text x="104" y="427" text-anchor="middle" class="cn" font-size="11.2" fill="#FDECEB">物理引导代理与</text>
  <text x="104" y="445" text-anchor="middle" class="cn" font-size="11.2" fill="#FDECEB">大模型受约束协同</text>
  <text x="104" y="463" text-anchor="middle" class="cn" font-size="10.6" fill="#FDECEB">智能设计方法</text>

  <rect x="196" y="372" width="976" height="104" rx="4" fill="#FDF8F7" stroke="#A63429" stroke-width="1.6"/>
  <rect x="212" y="386" width="295" height="76" rx="3" fill="#FFFFFF" stroke="#C96A63"/>
  <text x="359" y="406" text-anchor="middle" class="cn b" font-size="12" fill="#A63429">RAG 检索与受控 JSON Diff 解析</text>
  <text x="359" y="424" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">领域知识路由注入规范条款与历史案例上下文</text>
  <text x="359" y="440" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">多轮快照继承、未指定独立变量保持与相对增减解析</text>
  <text x="359" y="456" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">六层确定性程序校验与越权/歧义交互澄清</text>

  <rect x="536" y="386" width="295" height="76" rx="3" fill="#FFFFFF" stroke="#C96A63"/>
  <text x="683" y="406" text-anchor="middle" class="cn b" font-size="12" fill="#A63429">PI-GP 物理引导代理与机会约束门禁</text>
  <text x="683" y="424" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">空间桁架对数物理残差映射 + 复合核高斯过程建模</text>
  <text x="683" y="440" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">交叉验证、跨材料域外泛化与不确定度覆盖率审计</text>
  <text x="683" y="456" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">联动走道板解析规则执行毫秒级机会约束风险预筛</text>

  <rect x="860" y="386" width="295" height="76" rx="3" fill="#FFFFFF" stroke="#C96A63"/>
  <text x="1007" y="406" text-anchor="middle" class="cn b" font-size="12" fill="#A63429">LLM-ReAct 闭环寻优与对照消融</text>
  <text x="1007" y="424" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">代理预筛与有限元计算反馈驱动受约束多轮寻优</text>
  <text x="1007" y="440" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">建立规则解析基线与多维度离线解析消融对照</text>
  <text x="1007" y="456" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">开展门禁触发场景等预算对照，量化漏报/误拒与代价</text>
  <line x1="507" y1="424" x2="532" y2="424" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>
  <line x1="831" y1="424" x2="856" y2="424" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>

  <line x1="600" y1="476" x2="600" y2="502" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>

  <!-- Stage 5: Chapter 5 -->
  <rect x="28" y="506" width="152" height="90" rx="4" fill="#1B365D"/>
  <text x="104" y="538" text-anchor="middle" class="cn b" font-size="13.5" fill="#FFFFFF">第 5 章 系统验证</text>
  <text x="104" y="560" text-anchor="middle" class="cn" font-size="11.2" fill="#DCE6F1">原型平台实现与</text>
  <text x="104" y="578" text-anchor="middle" class="cn" font-size="11.2" fill="#DCE6F1">多场景软件实运行</text>

  <rect x="196" y="506" width="976" height="90" rx="4" fill="#F8FAFC" stroke="#1B365D" stroke-width="1.4"/>
  <rect x="212" y="520" width="295" height="62" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="359" y="540" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">C#/WPF 智能设计原型平台集成</text>
  <text x="359" y="558" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">版本快照 · SolidWorks 隔离事务 · APDL 批处理</text>
  <text x="359" y="574" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">自动生成 2D 工艺图（含防电偶注记）与校核报告</text>

  <rect x="536" y="520" width="295" height="62" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="683" y="540" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">多方案软件实运行与逐对干涉审计</text>
  <text x="683" y="558" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">全 8 域重建与全量 113 件材质同步零错误审计</text>
  <text x="683" y="574" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">跨软件质量趋势一致性分析与 B-rep 干涉对分类定位</text>

  <rect x="860" y="520" width="295" height="62" rx="3" fill="#FFFFFF" stroke="#94A3B8"/>
  <text x="1007" y="540" text-anchor="middle" class="cn b" font-size="12" fill="#1B365D">三流程效率与端到端案例对照</text>
  <text x="1007" y="558" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">传统人工 vs 表单参数 vs 自然语言智能体三流程</text>
  <text x="1007" y="574" text-anchor="middle" class="cn" font-size="10.8" fill="#334155">解耦统计人工操作时间、求解等待、返工与总耗时</text>
  <line x1="507" y1="551" x2="532" y2="551" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>
  <line x1="831" y1="551" x2="856" y2="551" stroke="#1B365D" stroke-width="1.4" marker-end="url(#arrN)"/>

  <line x1="600" y1="596" x2="600" y2="618" stroke="#1B365D" stroke-width="1.8" marker-end="url(#arrN)"/>

  <!-- Stage 6: Chapter 6 -->
  <rect x="28" y="622" width="1144" height="42" rx="4" fill="#334155"/>
  <text x="600" y="648" text-anchor="middle" class="cn b" font-size="12.8" fill="#FFFFFF">第 6 章 总结与展望：凝练双任务受控智能设计核心结论，客观界定适用边界并展望复杂构型拓展与实车试验标定</text>
</svg>"""


# ==============================================================================
# NATIVE EDITABLE POWERPOINT (.PPTX) BUILDER (REAL EDITABLE SHAPES & TEXT!)
# ==============================================================================
def add_box(slide, left_in, top_in, w_in, h_in, title="", lines=None,
            fill_hex="FFFFFF", border_hex="1B365D", title_hex="1B365D",
            title_pt=10.5, body_pt=9.0, header_fill_hex=None, header_txt_hex="FFFFFF"):
    if header_fill_hex:
        outer = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
        outer.adjustments[0] = 0.03
        outer.fill.solid()
        outer.fill.fore_color.rgb = rgb_hex(fill_hex)
        outer.line.color.rgb = rgb_hex(border_hex)
        outer.line.width = Pt(1.2)
        hdr_h = 0.28
        hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(hdr_h))
        hdr.fill.solid()
        hdr.fill.fore_color.rgb = rgb_hex(header_fill_hex)
        hdr.line.color.rgb = rgb_hex(border_hex)
        hdr.line.width = Pt(1.0)
        tf = hdr.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf.margin_left = tf.margin_right = Inches(0.06)
        tf.margin_top = tf.margin_bottom = Inches(0.02)
        p = tf.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = title
        r.font.name = "SimSun"
        r.font.size = Pt(title_pt)
        r.font.bold = True
        r.font.color.rgb = rgb_hex(header_txt_hex)
        return outer

    shp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
    shp.adjustments[0] = 0.04
    shp.fill.solid()
    shp.fill.fore_color.rgb = rgb_hex(fill_hex)
    shp.line.color.rgb = rgb_hex(border_hex)
    shp.line.width = Pt(1.0)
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
        r.font.color.rgb = rgb_hex(title_hex)
        first = False
    for ln in (lines or []):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = ln
        r.font.name = "SimSun"
        r.font.size = Pt(body_pt)
        r.font.color.rgb = rgb_hex("1E293B") if fill_hex not in ("1B365D", "334155") else rgb_hex("FFFFFF")
    return shp


def add_arrow_badge(slide, left_in, top_in, w_in, h_in, direction="right", fill_hex="1B365D"):
    st = {
        "right": MSO_SHAPE.RIGHT_ARROW,
        "down": MSO_SHAPE.DOWN_ARROW,
        "left": MSO_SHAPE.LEFT_ARROW,
        "up": MSO_SHAPE.UP_ARROW,
    }[direction]
    arr = slide.shapes.add_shape(st, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
    arr.fill.solid()
    arr.fill.fore_color.rgb = rgb_hex(fill_hex)
    arr.line.fill.background()
    return arr


def add_bar(slide, left_in, top_in, w_in, h_in, fill_hex="0F766E"):
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(left_in), Inches(top_in), Inches(w_in), Inches(h_in))
    bar.fill.solid()
    bar.fill.fore_color.rgb = rgb_hex(fill_hex)
    bar.line.fill.background()
    return bar


def build_ch1_native_pptx(out_pptx: Path) -> None:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---- Slide 1: 图 1-8 (Corrected Routing: Both Tasks -> Col 1 -> Col 2 -> Col 3) ----
    s1 = prs.slides.add_slide(blank)
    add_box(s1, 0.35, 0.16, 12.63, 0.94,
            title="自然语言双类工程变型任务输入（不伸缩单层大跨桥梁检查车 · 八结构域与多材料设计空间）",
            fill_hex="F8FAFC", border_hex="1B365D", header_fill_hex="1B365D", title_pt=11.0)
    add_box(s1, 0.55, 0.52, 5.85, 0.50,
            title="任务一：显式指令精确解析与跨软件执行",
            lines=["如“主弦壁厚减薄 1 mm，走道板换 6 mm 5052 铝板，其余独立参数保持不变”"],
            fill_hex="EEF4FA", border_hex="3B6EA5", title_hex="1B365D", title_pt=10.2, body_pt=8.5)
    add_box(s1, 6.93, 0.52, 5.85, 0.50,
            title="任务二：目标驱动的受约束仿真反馈闭环寻优",
            lines=["如“提载至 2400 kg 且抗 7 级风，在满足强度/挠度/踩踏与疲劳约束下尽量减重”"],
            fill_hex="EDF7F6", border_hex="0F766E", title_hex="0F766E", title_pt=10.2, body_pt=8.5)

    # Routing bus: BOTH Task 1 and Task 2 enter Col 1 top!
    add_arrow_badge(s1, 1.85, 1.12, 0.22, 0.44, "down", "1B365D")
    add_bar(s1, 9.85, 1.10, 0.05, 0.22, "0F766E")
    add_bar(s1, 2.75, 1.28, 7.15, 0.05, "0F766E")
    add_arrow_badge(s1, 2.66, 1.28, 0.22, 0.28, "down", "0F766E")
    add_box(s1, 4.70, 1.17, 4.30, 0.25,
            lines=["两类任务均先进入语义转译与候选生成，绝不跳过规则与代理门禁"],
            fill_hex="FFFFFF", border_hex="0F766E", title_hex="0F766E", body_pt=8.4)

    # Col 1
    add_box(s1, 0.35, 1.60, 3.92, 2.94, title="核心问题一：受控语义转译与候选层（第 4 章）",
            fill_hex="F8FAFC", border_hex="1B365D", header_fill_hex="EBF1F6", header_txt_hex="1B365D", title_pt=10.5)
    add_box(s1, 0.50, 1.98, 3.62, 0.70, title="领域知识检索（BM25 / RAG 路由）",
            lines=["按需注入行业规范条款、八域词典与相似历史案例锚点"], fill_hex="FFFFFF", border_hex="94A3B8", title_pt=9.8, body_pt=8.5)
    add_box(s1, 0.50, 2.76, 3.62, 0.72, title="状态快照继承与结构化 JSON Diff 输出",
            lines=["显式区分独立变量、派生联动量与锁定拓扑，不写原生脚本"], fill_hex="FFFFFF", border_hex="94A3B8", title_pt=9.8, body_pt=8.5)
    add_box(s1, 0.50, 3.56, 3.62, 0.86, title="多轮意图消歧与目标驱动候选提议",
            lines=["任务一：精确转译相对/组合指令；任务二：LLM-ReAct 生成候选", "（离线评估严格解耦：原始生成正确率 vs 校验拦截防护率）"],
            fill_hex="EEF4FA", border_hex="3B6EA5", title_pt=9.8, body_pt=8.2)

    add_arrow_badge(s1, 4.33, 2.52, 0.30, 0.20, "right", "1B365D")
    add_arrow_badge(s1, 4.33, 3.74, 0.30, 0.20, "left", "A63429")

    # Col 2
    add_box(s1, 4.70, 1.60, 3.93, 2.94, title="核心问题三：双重工程可控门禁（第 3～4 章）",
            fill_hex="FDF8F7", border_hex="A63429", header_fill_hex="F9E5E3", header_txt_hex="A63429", title_pt=10.5)
    add_box(s1, 4.85, 1.98, 3.63, 1.06, title="第一闸门：六层确定性程序规则校验（双任务必经）",
            lines=["格式 → 语义字段 → 量纲单位 → 四级取值域 →", "派生几何约束（内腔/宽厚比/横管）→ 拓扑权限拦截", "越权或关键参数缺失 → 阻断执行并触发交互澄清"],
            fill_hex="FFFFFF", border_hex="C96A63", title_hex="A63429", title_pt=9.6, body_pt=8.2)
    add_arrow_badge(s1, 6.56, 3.06, 0.20, 0.16, "down", "0F766E")
    add_box(s1, 4.85, 3.24, 3.63, 1.18, title="第二闸门：PI-GP 物理引导代理与机会约束预筛",
            lines=["融合第 3 章无量纲力学先验与走道板局部踩踏规则", "毫秒级输出均值与不确定度 σ，执行机会约束过滤", "高风险越界候选退回前端修正，合规候选放行至有限元"],
            fill_hex="EDF7F6", border_hex="0F766E", title_hex="0F766E", title_pt=9.6, body_pt=8.2)

    add_arrow_badge(s1, 8.70, 2.42, 0.30, 0.20, "right", "1B365D")
    add_arrow_badge(s1, 8.70, 3.74, 0.30, 0.20, "right", "0F766E")

    # Col 3
    add_box(s1, 9.06, 1.60, 3.92, 2.94, title="核心问题二：双模型版本同步层（第 2、5 章）",
            fill_hex="F8FAFC", border_hex="1B365D", header_fill_hex="EBF1F6", header_txt_hex="1B365D", title_pt=10.5)
    add_box(s1, 9.21, 1.98, 3.62, 0.72, title="统一语义参数字典与版本快照库",
            lines=["单一数据源管理八结构域尺寸、钢/铝材质与派生联动量"], fill_hex="FFFFFF", border_hex="94A3B8", title_pt=9.8, body_pt=8.5)
    add_box(s1, 9.21, 2.78, 3.62, 0.76, title="SolidWorks 隔离副本事务重建与读回核验",
            lines=["参数写入—读回验收、全量材质同步与 B-rep 逐对干涉审计"], fill_hex="FFFFFF", border_hex="94A3B8", title_pt=9.8, body_pt=8.4)
    add_box(s1, 9.21, 3.62, 3.62, 0.80, title="ANSYS APDL 指纹模板批处理与响应提取",
            lines=["梁—壳混合显式铺板模型", "静力 / 3.5 kN 踩踏 / 模态 / 热点疲劳全量自动校核"],
            fill_hex="FFFFFF", border_hex="94A3B8", title_pt=9.8, body_pt=8.4)

    # Col 3 -> Bottom & Bottom -> Col 2 PI-GP calibration arrow
    add_arrow_badge(s1, 10.90, 4.58, 0.24, 0.26, "down", "1B365D")
    add_arrow_badge(s1, 6.56, 4.58, 0.22, 0.26, "up", "0F766E")

    # Bottom Evaluation Layer
    add_box(s1, 0.35, 4.88, 12.63, 1.36, title="多维力学规范确定性评价、闭环反馈修正与一致性工程交付（全链路版本可追溯）",
            fill_hex="F1F5F9", border_hex="334155", header_fill_hex="E2E8F0", header_txt_hex="0F172A", title_pt=10.8)
    add_box(s1, 0.55, 5.28, 3.85, 0.82, title="多维硬/软约束程序自动判据",
            lines=["静力强度挠度 · 局部踩踏 · 模态避振 · 热点疲劳"], fill_hex="FFFFFF", border_hex="475569", title_pt=9.8, body_pt=8.5)
    add_box(s1, 4.70, 5.28, 3.93, 0.82, title="未达标/可减重 → 反馈修正 & 回流校准",
            lines=["诊断主动约束转移方向，驱动 LLM-ReAct 受约束迭代"], fill_hex="EDF7F6", border_hex="0F766E", title_hex="0F766E", title_pt=9.8, body_pt=8.5)
    add_box(s1, 8.93, 5.28, 3.85, 0.82, title="全项通过 → 一致性工程成果自动交付",
            lines=["三维总装 · 2D 工艺图 · 校核报告 · 人工复核"], fill_hex="EEF4FA", border_hex="1B365D", title_pt=9.8, body_pt=8.5)

    add_box(s1, 0.35, 6.38, 12.63, 0.38,
            lines=["闭环回传：不合规/违约反馈与版本快照回传前端，触发受约束迭代、PI-GP 增量更新或人工接管"],
            fill_hex="F9E5E3", border_hex="A63429", title_hex="A63429", body_pt=9.0)
    add_box(s1, 0.35, 6.84, 12.63, 0.44,
            lines=["职责边界原则：大模型仅负责语义转译、知识组织与候选提议；规则校验、代理预测、三维重建、有限元求解及合规判定均由确定性程序与专业软件执行"],
            fill_hex="1B365D", border_hex="1B365D", body_pt=9.2)

    # ---- Slide 2: 图 1-9 (Clean Academic 6-Chapter Technical Roadmap) ----
    s2 = prs.slides.add_slide(blank)
    stages = [
        ("第 1 章 绪论", "问题凝练与总体定位", "1B365D", "F8FAFC", [
            ("工程痛点与双类任务界定", ["显式修改执行 + 目标驱动受约束闭环寻优"]),
            ("文献评述与方法增量界定", ["梳理物理引导代理、受约束 BO 与跨软件智能体缺口"]),
            ("分层验证与中性评价体系", ["独立变量保持 · 生成/拦截解耦 · 门禁可靠性与三流程对比"]),
        ]),
        ("第 2 章 基准建模", "构型力学与统一参数体系", "234E70", "F8FAFC", [
            ("构型力学与多口径基准统一", ["分层辨析单管/桁架/整车刚度 · 空间刚架虚功推导", "统一风压、悬臂/活载挠度与走道板踩踏校核口径"]),
            ("SolidWorks 自顶向下建模", ["实装模板 A/B 与八域白名单（覆盖 74 零件 / 451 实例）", "横管中心距补偿 · 四级参数边界 · 概念预留模板 C/D"]),
            ("统一参数字典与双软件映射", ["区分单次锁定与跨工况切换 · 双向参数写入—读回核验", "代表性变更实运行实例与“范围—实现—证据”清单"]),
        ]),
        ("第 3 章 力学边界", "多物理有限元与约束转移", "0F766E", "F0FDFA", [
            ("多级独立数值与模型核验", ["梁—壳混合显式铺板建模与网格收敛性核验", "解析支反力平衡 · 边界敏感性 · 实体焊趾子模型标定"]),
            ("多物理包络与主动约束转移", ["风×动载包络、几何非线性与线性屈曲稳定边界", "走道板踩踏幂律解耦、二维可行域相图与局部补强"]),
            ("模态避振、热点疲劳与先验", ["预应力模态避振分析与钢/铝焊接热点疲劳寿命评估", "向第 4 章交付量化约束判据与无量纲力学先验公式"]),
        ]),
        ("第 4 章 核心方法", "物理引导代理与大模型协同", "A63429", "FDF8F7", [
            ("RAG 检索与受控 JSON Diff", ["领域知识路由注入规范条款与历史案例上下文", "多轮快照继承、未指定变量保持与六层确定性校验"]),
            ("PI-GP 代理与机会约束门禁", ["空间桁架对数物理残差映射 + 复合核高斯过程建模", "交叉验证、跨材料域外泛化与不确定度覆盖率审计"]),
            ("LLM-ReAct 闭环寻优与消融", ["代理预筛与有限元计算反馈驱动受约束多轮寻优", "规则解析基线对照 · 门禁触发等预算对照与误杀审计"]),
        ]),
        ("第 5 章 系统验证", "原型平台与多场景实运行", "1B365D", "F8FAFC", [
            ("C#/WPF 原型平台集成", ["版本快照 · SW 隔离事务 · APDL 批处理", "自动导出 2D 工艺图与结构校核报告"]),
            ("多方案实运行与逐对干涉审计", ["全 8 域重建与全量 113 件材质同步零错误审计", "跨软件质量趋势一致性分析与 B-rep 干涉对分类定位"]),
            ("三流程效率与端到端对照", ["传统人工 vs 表单参数 vs 自然语言智能体三流程", "解耦统计人工操作时间、求解等待、返工与总耗时"]),
        ]),
    ]

    y = 0.22
    row_h = 1.16
    gap = 0.14
    for idx, (st_title, st_sub, accent, bg, cards) in enumerate(stages):
        add_box(s2, 0.30, y, 1.80, row_h, title=st_title, lines=[st_sub],
                fill_hex=accent, border_hex=accent, title_hex="FFFFFF", title_pt=11.0, body_pt=8.8)
        panel = s2.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(2.22), Inches(y), Inches(10.80), Inches(row_h))
        panel.adjustments[0] = 0.03
        panel.fill.solid()
        panel.fill.fore_color.rgb = rgb_hex(bg)
        panel.line.color.rgb = rgb_hex(accent)
        panel.line.width = Pt(1.2)
        for j, (ct, clines) in enumerate(cards):
            cx = 2.38 + j * 3.55
            add_box(s2, cx, y + 0.12, 3.30, row_h - 0.24, title=ct, lines=clines,
                    fill_hex="FFFFFF", border_hex=accent, title_hex=accent, title_pt=9.6, body_pt=8.1)
            if j < 2:
                add_arrow_badge(s2, cx + 3.34, y + row_h / 2 - 0.08, 0.17, 0.16, "right", accent)
        if idx < len(stages) - 1:
            add_arrow_badge(s2, 7.50, y + row_h + 0.01, 0.20, 0.12, "down", "1B365D")
        y += row_h + gap

    add_box(s2, 0.30, y + 0.02, 12.72, 0.48,
            lines=["第 6 章 总结与展望：凝练双任务受控智能设计核心结论，客观界定适用边界并展望复杂构型拓展与实车试验标定"],
            fill_hex="334155", border_hex="334155", body_pt=9.8)

    prs.save(out_pptx)
    print(f"SAVED NATIVE EDITABLE CH1 PPTX -> {out_pptx}")


def main() -> None:
    svg18 = DIR_SVG / "图1-8_双任务受控语义解析与PI-GP门禁核心架构.svg"
    png18 = DIR_PNG / "图1-8_双任务受控语义解析与PI-GP门禁核心架构.png"
    svg18.write_text(FIG1_8_SVG_CONTENT, encoding="utf-8")
    render_svg_to_png(svg18, png18, 1200, 660)

    # Clean formal filename (and remove legacy A加B file if present so folder stays pristine)
    old_svg19 = DIR_SVG / "图1-9_本文A加B融合六章制总体研究技术路线.svg"
    old_png19 = DIR_PNG / "图1-9_本文A加B融合六章制总体研究技术路线.png"
    for p in (old_svg19, old_png19):
        if p.exists():
            p.unlink()

    svg19 = DIR_SVG / "图1-9_桥梁检查车受控智能变型设计总体技术路线.svg"
    png19 = DIR_PNG / "图1-9_桥梁检查车受控智能变型设计总体技术路线.png"
    svg19.write_text(FIG1_9_SVG_CONTENT, encoding="utf-8")
    render_svg_to_png(svg19, png19, 1200, 680)

    build_ch1_native_pptx(DIR_PPT / "第1章_核心架构与技术路线_原生可编辑图集.pptx")


if __name__ == "__main__":
    main()
