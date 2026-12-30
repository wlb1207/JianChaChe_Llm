"""Use L4 delivery's deterministic native Word and Markdown writers with actual case counts."""
from __future__ import annotations

from ..l4_delivery import calc_book as book
from .contracts import PROVENANCE_KEYS


def calculation_book(bundle, bom, design, folder, *, norm_contract=None, factory_checks=None, manufacturing_pack=None):
    """Summarize a sealed custom run with its actual reaction ledger and load corners."""
    body, markdown = [], []
    c = design["selected"]
    m, ledger = c["metrics"], c["reaction_gate"]

    def paragraph(text, **style):
        xml = book._w_paragraph(text, **style)
        if body and body[-1].endswith("</w:tbl>"):
            gap = '<w:spacing w:before="110"/>'
            if "<w:pPr>" in xml:
                xml = xml.replace("<w:pPr>", "<w:pPr>" + gap, 1)
            else:
                xml = xml.replace("<w:p>", "<w:p><w:pPr>" + gap + "</w:pPr>", 1)
        body.append(xml)
        markdown.append(text + "\n")

    def heading(text, level=1):
        body.append(book._w_paragraph(text, style=f"Heading{level}"))
        markdown.append("#" * (level + 1) + " " + text + "\n")

    def table(headers, rows):
        body.append(book._w_table(headers, rows))
        markdown.append(book._md_table(headers, rows) + "\n")

    def page():
        body.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')

    title = "桥梁检查车结构设计计算书"
    body.append(book._w_paragraph(title, style="Title"))
    markdown.append("# " + title + "\n")
    paragraph(f"{bundle.bridge_name}　　方案 {bundle.design_id}", align="center", bold=True)
    paragraph("研究级辅助设计，禁止直接用于制造或施工。engineering_release: false",
              align="center", bold=True, color_hex="991B1B")
    heading("1　断面、荷载与支承条件")
    n = len(bundle.rail_positions_mm)
    paragraph(f"本次计算按实际断面建立 {n} 轨空间梁系模型，保留 {len(bundle.obstacles_xy_mm)} 处障碍物。"
              f"坐标原点取最外两轨中线与梁底基准面的交点，横向为 X，竖向为 Y，行走方向为 Z。")
    table(("项目", "计算输入", "单位或说明"), [
        ("跨度", f"{bundle.span_mm / 1000:g}", "m"),
        ("轨位", "，".join(f"{x:g}" for x in bundle.rail_positions_mm), "mm"),
        ("走道至梁底基准面", f"{bundle.clear_headroom_mm:g}", "mm，局部障碍另核"),
        ("梁底支承范围 / 梁高", f"{bundle.bridge_bottom_width_mm:g} / {bundle.bridge_height_mm:g}", "mm"),
        ("作业 / 额定荷载", f"{bundle.operating_load_kn:g} / {bundle.rated_capacity_kn:g}", "kN"),
        ("工作 / 停放风压", f"{bundle.wind_work_pa:g} / {bundle.wind_park_pa:g}", "Pa"),
        ("横坡", f"{bundle.slope_pct:g}%", "输入值"),
        ("单座弹簧刚度", f"{ledger['spring_n_mm'] / 1000:g}", "kN/mm"),
        ("支承沉降偏差", "0，+0.4，−0.4", "mm，相邻轨交替取号"),
    ])
    heading("2　轨道反力与抗倾覆")
    paragraph(f"对 {ledger['states']} 个荷载与沉降组合，按 R = k(δ − uᵧ) 计算各支座竖向反力。"
              "k 为支座刚度，δ 为施加的沉降，uᵧ 为节点竖向位移。单轨反力为同轨两座之和。"
              "抗倾覆系数为稳定力矩与倾覆力矩之比。表内各项分别取最小值。")
    controls = []
    for label, key, unit in (("单轨合力", "rail_kn", " kN"), ("单座反力", "seat_kn", " kN"),
                             ("额定抗倾覆系数", "k_nom", ""), ("105% 抗倾覆系数", "k_105", ""),
                             ("停放抗倾覆系数", "k_park", "")):
        if unit:
            row = min(ledger["cases"], key=lambda r: min(r[key]))
        else:
            row = min((r for r in ledger["cases"] if r["overturning_group"] == key),
                      key=lambda r: r["overturning_factor"])
        limit = ("> " if key == "seat_kn" else "≥ ") + f"{ledger['limits'][key]:g}" + unit
        controls.append((label, f"{m[key]:.3f}" + unit, limit, row["label"]))
    table(("校核项目", "最小值", "判据", "控制组合"), controls)
    paragraph(f"与刚度方程 Ku − F 的支座残差逐项对照，最大偏差为 {ledger['max_residual_error_kn']:.2e} kN。"
              "逐工况反力见 design.json 的 reaction_gate.cases。")

    page()
    media = book._figures_and_checks(bundle, body, markdown)
    if c.get("obstacle_checks"):
        governing = min(c["obstacle_checks"], key=lambda row: row["residual_mm"])
        heading("临时障碍净距", 2)
        table(("控制障碍", "静态净距", "所需净距", "剩余净距"), [
            (governing["obstacle_id"], f"{governing['available_mm']:.1f} mm",
             f"{governing['required_mm']:g} mm", f"{governing['residual_mm']:.1f} mm")])
        paragraph(f"按区域假定参考线，表中列出 {len(c['obstacle_checks'])} 处临时障碍中余量最小的一处。"
                  "二维检查按构件投影计算，现场坐标与运动扫掠待核。")
    page()
    heading("3　结构、稳定性与动力响应")
    topology = {"uniform": "等高桁架", "haunched_root": "根部加腋桁架", "fish_belly": "鱼腹式桁架",
                "spatial_xz": "空间交叉斜撑", "transverse_x": "横向交叉斜撑", "none": "无斜撑",
                "k_brace": "K 型", "x_brace": "X 型", "warren": "Warren 式", "pratt": "Pratt 式"}

    def describe(name):
        return topology.get(name.lower(), name)

    webs = [describe(c["zones"]["web_topology"][k]) for k in ("root", "mid", "outer")]
    web_text = (f"各区腹杆均为 {webs[0]}" if len(set(webs)) == 1 else
                f"根部、中部与外部腹杆依次为 {'、'.join(webs)}")
    paragraph(f"主桁采用{describe(bundle.framing_mode)}，门架为{describe(bundle.portal_stays)}。"
              f"{web_text}，截面为 {c['zones']['web_bracing']}，尺寸单位为 mm。")
    table(("校核项目", "控制值", "本次判据"), [
        ("峰值应力", f"{m['max_stress_mpa']:.2f} MPa", "≤ 250 MPa"),
        ("强度利用率", f"{m['strength_util']:.3f}", "≤ 0.90"),
        ("活载挠度与限值之比", f"{m['deflection_ratio']:.3f}", "≤ 1.00"),
        ("一致几何刚度屈曲系数", f"{m['buckling_lambda']:.3f}", "≥ 2.20"),
        ("最大轮压", f"{m['wheel_load_kn']:.2f} kN", f"≤ {design['request']['wheel_limit_kn']:g} kN"),
        ("一阶固有频率", f"{m['first_natural_freq_hz']:.3f} Hz", "行走边界"),
        ("受载最小净距或下界", f"{m['min_clearance_mm']:.2f} mm", "台车与结构分别校核"),
    ])
    paragraph(f"屈曲控制组合为 {c['buckling']['critical_case']}。用有符号轴力组装几何刚度矩阵，"
              f"逐一复核 {c['buckling']['evaluated_states']} 个组合的全部自由度。碰撞和受载净空检查均通过。")
    heading("1.35–3.30 Hz 宽频响应", 2)
    table(("阻尼比", "Z 向峰值", "Y 向峰值", "用途"), [
        (f"{i}%", f"{m[f'broadband_z_acc_{i}pct']:.3f}", f"{m[f'broadband_y_acc_{i}pct']:.3f}",
         "双向均须 ≤ 6.0" if i == 2 else "敏感性分析") for i in (1, 2, 3)])
    paragraph("峰值单位为 mm/s²/N。2% 阻尼用于筛选，1% 与 3% 用于说明输入敏感性。"
              + ("1% 阻尼下存在超过 6.0 的响应，须另行复核实际阻尼。" if m["broadband_acc_1pct"] > 6 else ""))
    heading("4　代理初筛、荷载扰动与人工干预")
    pred = c["surrogate_screen"]
    panel = design["evolution_panel"]
    action = "域外弃权（ABSTAIN_OOD）" if pred["action"] == "ABSTAIN_OOD" else pred["action"]
    paragraph(f"ModalSpacePIGP 对本方案的初筛结果为{action}，概率评分 {pred['p_safe']:.3f} 不代表结构可靠度。"
              f"演化面板汇总 {panel['accepted_count']} 条事件，状态为 {panel['overall_status']}。")
    uq = bundle.uq_100_summary
    if uq["status"] == "COMPLETED":
        paragraph(f"荷载角点复核共计算 {uq['states_evaluated']} 个组合，通过 {uq['survival_count']} / "
                  f"{uq['sample_count']} 个角点。最大应力 {uq['worst_stress_mpa']:.2f} MPa，"
                  f"最小单座反力 {uq['min_seat_kn']:.2f} kN。{uq['oos_protocol']}")
        if warning := book._corner_alert(uq):
            paragraph(warning, bold=True, color_hex="991B1B")
    else:
        paragraph(uq["reason"], color_hex="991B1B")
    card = design["steering_diff_card"]
    labels = {"framing_mode": "主桁外形", "portal_stays": "门架斜撑", "web_topology": "腹杆布置",
              "brace_topology": "腹杆布置", "inner_chord": "内弦杆", "outer_chord": "外弦杆",
              "web_bracing": "腹杆截面", "lower_tie": "下拉杆", "tower_column": "端塔立柱",
              "stay_section": "斜撑截面", "root_truss": "根部主桁", "mid_truss": "中部主桁",
              "outer_truss": "外部主桁", "material_zones": "分区用材"}
    changes = list(dict.fromkeys(labels[k] for k, v in card["zone_diff"].items() if v["changed"] and k in labels))
    paragraph(f"共评估 {card['evaluated_candidate_count']} 个候选，{card['compliant_candidate_count']} 个满足本轮全部约束。"
              + ("调整了" + "、".join(changes) + "。" if changes else "") +
              f"当前方案与本轮基准方案的质量差为 {card['metric_deltas'].get('mass_kg', 0):+.2f} kg。"
              "逐项改动及各轮排序见 design.json。")
    if design.get("has_unrecognized_clauses"):
        paragraph("尚未纳入验算的要求包括" + "、".join(design["unrecognized_clauses"]) + "。", color_hex="991B1B")

    page()
    heading("5　制造分段与材料清单")
    dfm = c["dfm_audit"]
    materials = c["material_zones"]
    grades = set(materials.values())
    specification = (f"各结构分区均采用 {next(iter(grades))}" if len(grades) == 1 else
                     f"根部主桁采用 {materials['root_truss']}，门架采用 {materials['portal']}，"
                     f"走道采用 {materials['deck_walkway']}")
    paragraph("主桁运输段长度依次为 " + "、".join(f"{s:.1f}" for s in bundle.segment_lengths_mm) +
              " mm。" + specification + "。各分区完整清单见 BOM。")
    table(("项目", "结果", "依据"), [
        ("最大段长", f"{bom.max_segment_length_mm:.1f} mm", "≤ 12,500 mm"),
        ("最小焊接操作角", f"{dfm['min_weld_angle_deg']:.2f}°", "≥ 30°"),
        ("相邻壁厚最大比", f"{dfm['max_wall_thickness_ratio']:.2f}", "≤ 2.50"),
        ("结构计算质量", f"{m['mass_kg']:.2f} kg", f"{len(bundle.members)} 个 CAD 实例"),
        ("清单构件质量", f"{bom.total_member_mass_kg:.2f} kg", "按构件逐项汇总"),
        ("另计拼接与绝缘件", f"{bom.total_splice_hardware_mass_kg + bom.total_insulation_joint_mass_kg:.2f} kg", "按分段及连接估算"),
        ("清单总质量", f"{bom.total_mass_kg:.2f} kg", f"共 {bom.total_line_count} 项"),
        ("估算总成本", f"{bom.total_estimated_cost_cny:,.2f} 元", "材料、加工及运输"),
        ("估算隐含碳排放", f"{bom.total_embodied_carbon_kgco2e:,.2f} kgCO₂e", "按参考系数估算"),
    ])
    paragraph(f"候选排序采用采购与运输指标，模型估值为 {m['cost_cny']:,.2f} 元。表中估算成本按清单分项计价，两者不相加。"
              "清单另计的拼接和绝缘件尚未回代校核。"
              "采购预算与碳排放采用通用参考值，未取得供应商报价或产品环境声明。")
    heading("6　证据标识与使用限制")
    paragraph("下列 SHA-256 标识分别绑定结构图、几何、物理模型与决策证据。"
              "请保留整个目录并验证 L4-REPLAY-1 清单。回放只核验归档文件的一致性。")
    for name, key in zip(("结构图", "几何", "物理模型", "决策证据"), PROVENANCE_KEYS):
        paragraph(name + "　" + design[key], size_half_pt=18)
    paragraph("本次未执行实体样机试验、原生 CAD 关闭重开验证或外部有限元求解。"
              "尚需复核节点、疲劳、制造公差与现场条件。", bold=True, color_hex="991B1B")

    book.append_review(bundle, body, markdown, norm_contract=norm_contract, factory_checks=factory_checks,
                       manufacturing_pack=manufacturing_pack)
    md_path = folder / "calculation.md"
    docx_path = folder / "calculation.docx"
    text = "\n".join(markdown)
    if book.find_vendor_markers(text):
        raise ValueError("non-neutral Markdown content")
    md_path.write_text(text, encoding="utf-8")
    sect = ('<w:sectPr><w:headerReference w:type="default" r:id="rId2"/>'
            '<w:headerReference w:type="even" r:id="rId2"/><w:footerReference w:type="even" r:id="rId3"/>'
            '<w:footerReference w:type="default" r:id="rId3"/><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1270" w:right="1260" w:bottom="1270" w:left="1260" '
            'w:header="610" w:footer="610" w:gutter="0"/></w:sectPr>')
    doc = (f'<w:document xmlns:w="{book._W_NS}" xmlns:r="{book._R_NS}"><w:body>' +
           "".join(body) + sect + "</w:body></w:document>")
    head = book._w_paragraph("桥梁检查车　研究级辅助设计　　　　　　　　　" + bundle.design_id,
                             color_hex="475569", size_half_pt=18)
    foot = book._w_paragraph("研究验证稿　engineering_release: false", align="center",
                             color_hex="991B1B", size_half_pt=18)
    page_fields = ('<w:r><w:t xml:space="preserve">　　</w:t></w:r><w:fldSimple w:instr=" PAGE "/>'
                   '<w:r><w:t xml:space="preserve"> / </w:t></w:r><w:fldSimple w:instr=" NUMPAGES "/>')
    foot = foot.replace("</w:p>", page_fields + "</w:p>")
    book._write_deterministic_docx(docx_path, {
        **media,
        "[Content_Types].xml": book._build_content_types_xml(),
        "_rels/.rels": book._build_root_rels_xml(),
        "docProps/core.xml": book._build_core_props_xml(bundle),
        "word/_rels/document.xml.rels": book._build_document_rels_xml(),
        "word/styles.xml": book._build_styles_xml(),
        "word/header1.xml": f'<w:hdr xmlns:w="{book._W_NS}">{head}</w:hdr>',
        "word/footer1.xml": f'<w:ftr xmlns:w="{book._W_NS}">{foot}</w:ftr>',
        "word/document.xml": doc,
    })
    return md_path, docx_path
