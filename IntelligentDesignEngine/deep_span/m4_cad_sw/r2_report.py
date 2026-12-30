"""Generate the two-vehicle inspection bundle from actual native receipts."""
from __future__ import annotations

import csv
from html import escape
import io
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from .bundle import digest,read
from .hierarchy import require
from .r2_campaign import (validate_control, verify_case, write_doc, check_engineering_release,
                          VEHICLES, DOCS, serialized_gate, ROOT, check_idle)
from .session import lock_temp

LABELS = dict(kg="MTOT,X · kg", f1="f₁ · Hz", f2="f₂ · Hz", f3="f₃ · Hz",
              peak="1.35–3.30 Hz 峰值 · 2% 阻尼",stress_mpa="最大正应力 MPa",
              arm_mm="活载悬臂挠度 mm",bay_mm="活载跨中挠度 mm",live_arm="悬臂活载挠度比",
              live_bay="跨中活载挠度比",rail_kn="最小单轨反力 kN",seat_kn="最小座反力 kN",
              lambda_cr="空间梁线性屈曲 λcr")


def pytest_record():
    path=DOCS/"pytest.xml"
    suite=ET.parse(path).getroot()
    files={}
    for case in suite.iter("testcase"):
        name=case.get("classname").split(".")[-1]
        require(not any(case.find(k) is not None for k in ("skipped","failure","error")),
                "test did not pass "+case.get("name"))
        files[name]=files.get(name,0)+1
    require({"test_m4_cad_sw","test_r1_ssot_geom_fea","test_m1_physics","test_r2_flagships"}<=set(files),
            "missing test suite")
    return dict(files=files,passed=sum(files.values()),failed=0,skipped=0,
                xml_sha256=digest(path),engineering_release=False)


def storage_record():
    checks=read(DOCS/"storage_checks.json")
    for key in ("archive_checks","storage_entry_checks"):
        test=checks[key]
        require(digest(ROOT/test["suite"])==test["sha256"] and
                test["total"]==test["passed"]+len(test["failed_tests"])+test["skipped"]
                and all(digest(ROOT/p)==v for p,v in test["flagged_sha256"].items()),
                "stale offline storage checks "+key)
    return checks


def physics_table(rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    writer.writerow(["vehicle","study","metric","m2","native_rst","error_pct",
                     "limit_pct_exclusive","passed","engineering_release"])
    for v in rows.values():
        for name,record in v["physics"]["studies"].items():
            for key in LABELS:
                r=record["paired"][key]
                writer.writerow([v["vehicle"],name,key,r["m2"],r["native"],r["error_pct"],
                                 r["limit_pct"],r["passed"],False])
    return buf.getvalue()


def signed_table(rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    writer.writerow(["vehicle","study","signed_state","m2","native_rst","error_pct",
                     "m2_minimum","native_minimum","passed","engineering_release"])
    for key,v in rows.items():
        for name,record in v["physics"]["studies"].items():
            states=read(DOCS/(key+"_"+name+".json"))["signed_buckling"]
            summary=record["buckling"]
            for r in states:
                writer.writerow([v["vehicle"],name,r["state"],r["m2"],r["native"],r["error_pct"],
                                 r==summary["m2_min"],r==summary["native_min"],r["error_pct"]<10.,False])
    return buf.getvalue()


def dfm_table(rows):
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    fields=("beam_index","part","kind","owner","occurrence")
    writer.writerow(["vehicle","node","x_mm","y_mm","z_mm","angle_deg","replay_deg",
                     "transport_station",*(f+"_"+s for s in "ij" for f in fields),"engineering_release"])
    for vehicle in rows.values():
        for r in vehicle["physics"]["dfm_joint_map"]["rows"]:
            writer.writerow([vehicle["vehicle"],r["node"],*r["xyz_mm"],r["angle_deg"],r["replay_deg"],
                             r["transport_station"],*(b[f] for b in r["beams"] for f in fields),False])
    return buf.getvalue()


STUDIES = {"native":"Rated HREC","paired":"Linear HREC","integrated":"Integrated RHS"}
NAMES = {"fish":"M1","custom":"C02"}


def peak(v):
    return max(study["paired"]["peak"]["native"] for study in v["physics"]["studies"].values())


def regen_warnings(sw):
    return sum(bool(d["file_open_mask"] & 32) for d in sw["documents"])


def high_errors(study):
    return len(study["buckling"]["outside_10_pct"])


def detail_tables(rows):
    """Machine-readable witnesses retain native sign, state and occurrence IDs."""
    from ..l4_physics.dfm_logistics import plate_flexibility
    def csv_text(records):
        require(bool(records), "empty audit table")
        buf=io.StringIO(newline="")
        writer=csv.DictWriter(buf,fieldnames=list(records[0]),lineterminator="\n")
        writer.writeheader()
        for r in records:
            require(set(r)==set(records[0]),"audit table column mismatch")
            writer.writerow({k:json.dumps(x,ensure_ascii=False,allow_nan=False)
                             if isinstance(x,(list,dict)) else x for k,x in r.items()})
        return buf.getvalue()

    tables={k:[] for k in ("signed_static","member_stability","wind_screens","wind_nodes",
                            "splice_schedule","rhs_schedule","support_gaps","support_states",
                            "transition_angles","rhs_contacts","wind_attribution","frequency_response")}
    for key,record in rows.items():
        m=read(DOCS/(key+"_m2.json"))
        stats=m["metrics"]
        def emit(table,**values):
            tables[table].append(dict(vehicle=record["vehicle"],**values,engineering_release=False))
        for row in stats["stability"]["members"]:
            emit("member_stability",**row)
        for row in m["stock"]["schedule"]:
            emit("rhs_schedule",**row)
        for row in m["transitions_below_30"]:
            emit("transition_angles",**row)
        physical={tuple(sorted([r["part_i"],r["part_j"]])) for r in m["direct_welds"]}
        for row in read(DOCS/(key+"_tube_faces.json"))["pairs"]:
            mapped=tuple(sorted([row["a"],row["b"]])) in physical
            emit("rhs_contacts",direct_fe_pair=mapped,
                 area_mm2=sum(p["area_mm2"] for p in row["patches"]),**row)
        for row in m["splices"]:
            role="transport" if row["x_mm"] in m["cuts"][1:-1] else "elbow"
            emit("splice_schedule",role=role,**plate_flexibility(row),**row)
        for sign,screen in stats["wind"]["screens"].items():
            for row in screen["planes"]:
                emit("wind_screens",sign=sign,drag=screen["drag"],**row)
            for row in screen["nodes"]:
                emit("wind_nodes",sign=sign,share=row["area_m2"]/screen["area_m2"],**row)
        for row in stats["support"]["scenarios"]:
            emit("support_gaps",gap_mm=row["gap_mm"],states=row["states"],open_states=row["open_states"],
                 seat_kn=row["worst_seat"]["min_seat_kn"],seat_state=row["worst_seat"]["state"],
                 rail_kn=row["worst_rail"]["min_rail_kn"],rail_state=row["worst_rail"]["state"],
                 peak_guide_kn=row["max_guide"],max_uplift_mm=row["max_uplift_mm"],
                 max_change_kn=row["max_change_kn"])
        for row in stats["signed_contacts"]:
            emit("support_states",nodes=stats["support"]["seat_node_ids"],**row)
        for row in stats["wind_attribution"]["cases"]:
            emit("wind_attribution",**row)
        for tag in STUDIES:
            for hz,one,two,three in record["physics"]["studies"][tag]["response"]:
                emit("frequency_response",study=tag,hz=hz,one_pct_mm_s2_per_n=one,
                     two_pct_mm_s2_per_n=two,three_pct_mm_s2_per_n=three)
            run=read(DOCS/(key+"_"+tag+".json"))
            native=read(Path(run["folder"])/"audit.json")["cases"]
            comparisons=run["signed_static"]["checks"]
            for a,b,c in zip(stats["signed_static"],native,comparisons,strict=True):
                require(a["state"]==b["case"]==c["state"],"signed state mismatch")
                emit("signed_static",study=tag,mode=a["boundary"],wind_n=a["wind_n"],
                     eigen_residual=stats["spatial_stability"]["root_residuals"][a["state"]],
                     settlement_mm=a["settlement_mm"],impact=a["impact"],force_sha256=a["force_sha256"],
                     force_n=a["force_n"],moment_nmm=a["moment_nmm"],m2_stress_mpa=a["stress_mpa"],
                     rst_stress_mpa=b["stress_mpa"],m2_seat_kn=a["seat_kn"],rst_seat_kn=min(b["seat_kn"]),
                     **c)
    require(len(tables["signed_static"])==1296 and len(tables["support_states"])==1728
            and len(tables["wind_attribution"])==24 and len(tables["frequency_response"])==5526,
            "missing static or contact states")
    return {name+".csv":csv_text(records) for name,records in tables.items()}


def headline(rows):
    out=["# R2-R3 桥梁检查车复核报告","",
         "**M1 与 C02 通过两车几何检查、DFM、原生求解对标及原生装配复开。工程放行保持关闭。**",
         "", "运行批次 `r2r3` · 基线 `b787360` · `engineering_release: false`","",
         "[20 张原生视图](R2_inspection.html) · [结果及哈希](r2_flagships_evidence.json) · "
         "[测试明细](pytest.xml) · [串行记录](serial_history.json) · [基线来源](b787360_baseline.json)","",
         "| 车型 | 纯车 kg | 2% 峰值 M2 / 原生最大 | 距目标余量 | 1% 原生最大 | 原生最小 λcr | 直接焊最小角 | 轮轨贴合 |",
         "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for key,v in rows.items():
        p,s=v["physics"],v["solidworks"]
        minimum=min(st["paired"]["lambda_cr"]["native"] for st in p["studies"].values())
        one=max(st["damping_pct_peaks"]["1"] for st in p["studies"].values())
        limit=5.5 if key=="fish" else 6.
        n=len(s["contacts"])
        out.append(f'| {NAMES[key]} | {s["r1_net_kg"]:,.3f} | {p["metrics"]["peak"]:.4f} / {peak(v):.4f} | '
                   f'{limit-peak(v):.4f} | {one:.4f} | {minimum:.4f} | {p["min_weld_angle_deg"]:.3f}° | {n}/{n} |')
    out+=["","宽频指 1.35–3.30 Hz 内左右平台分别施加单位合力后的同点加速度频响幅值，取 Y、Z 两向最大值，"
          "单位为 mm/s²/N。M1 按本轮目标 5.5 核验，C02 沿用 6.0。原生结果取三组 RST 的 36 阶模态包络。"
          "现场阻尼、激励谱、均衡器力程和轮轨安装误差仍需实测。","",
          "## 与 b787360 的同口径对照","",
          "| 车型 | 指标 | 原值 | 本轮 |","|---|---|---:|---:|"]
    for key,v in rows.items():
        p=v["physics"]
        b,t,w=p["baseline"],p["metrics"],p["wind"]
        screens=list(w["screens"].values())
        for name,x,y in (
            ("质量 kg",b["kg"],t["kg"]),
            ("最大工作风力 kN",b["work_n"]/1000,w["work_n"]/1000),
            ("最大停放风力 kN",b["park_n"]/1000,w["park_n"]/1000),
            ("受风节点数，取两方向较少者",b["wind_nodes"],min(q["node_count"] for q in screens)),
            ("单节点最大份额 %",100*b["largest_fraction"],100*max(q["max_node_fraction"] for q in screens)),
            ("工作重力动力系数",b["impact"],w["impact"]),
            ("停放端塔立柱弯矩 M2，kN·m",b["m2_tower_park"]["moment_knm"],t["tower_park"]["moment_knm"]),
            ("停放端塔立柱弯矩 Integrated RHS，kN·m",b["integrated_tower_park"]["moment_knm"],
             p["studies"]["integrated"]["tower_park"]["moment_knm"]),
            ("全部工况端塔立柱弯矩 Integrated RHS，kN·m",
             p["tower_envelopes"]["b787360"]["all_states"]["moment_knm"],
             p["tower_envelopes"]["r2r3"]["all_states"]["moment_knm"]),
            ("梁端正应力 M2，MPa",b["stress_mpa"],t["stress_mpa"]),
            ("2% 宽频 M2",b["peak"],t["peak"]),
            ("2% 宽频原生最大",b["native_peak"],peak(v)),
            ("1% 宽频原生最大",b["native_1pct"],max(r["damping_pct_peaks"]["1"] for r in p["studies"].values())),
            ("M2 最小 λcr",b["lambda_cr"],t["lambda_cr"]),
            ("原生最小 λcr",b["native_lambda"],min(r["paired"]["lambda_cr"]["native"] for r in p["studies"].values())),
            ("直接焊最小夹角 °",b["direct_min"]["weld_access_angle_deg"],p["min_weld_angle_deg"]),
            ("低于 30° 的直接焊对",b["acute_direct"],len(p["dfm_acute"])),
            ("DFM",b["dfm_passed"],p["dfm_passed"])):
            fmt=lambda x: str(x) if isinstance(x,(bool,int)) else f"{x:,.4f}"
            out.append(f"| {NAMES[key]} | {name} | {fmt(x)} | {fmt(y)} |")
    out+=["","基线取自指定提交的两车结果文件、已存 Integrated RHS 静力 RST 及同版 M2 载荷重放。"
          "停放端塔弯矩取所有 LC5 状态、所有塔柱两端的 √(My²+Mz²) 最大值。按此口径 C02 复现 4.037 kN·m，"
          "未复现 4.42 kN·m。风力、节点分配、动力系数、截面、几何和拼接柔度同时变化，表中差值属于方案整体。","",
          "对两版 Integrated RHS 分别复核全体 216 个工况。终版两车的端塔弯矩改由 105% 偏载控制，"
          "M1 的全工况峰值上升，C02 下降。[塔柱逐步合弯矩及双向弯矩分量](tower_moments.json)。","",
          "M1 的宽频峰值下降，梁端正应力上升。两车最小屈曲系数较基线下降。"
          "原 DFM 混合统计法兰、节点板等连接，原表最小角为 "
          + "、".join(f'{NAMES[k]} {r["physics"]["baseline"]["old_all_pair_min_deg"]:.3f}°'
                     for k,r in rows.items())+"。表内按相同的直接焊口径重列基线。",""]
    return out


def design_section(rows,extra):
    c=rows["custom"]["physics"]
    out=["## 分布风载与工作动力","",
         "按 [GB/T 3811—2008](https://qn1-next.xuetangonline.com/17425225161062.pdf#page=25) "
         "4.2.1.1.6.3 b) 式（9）取一般轨道接缝假设，运行速度 0.20 m/s、接头高差 1.0 mm。"
         "工作自重、对应空载扣除项、额定和 105% 活载使用 φ₄ = 1.1 + 0.058v√h = 1.1116，"
         "停放取 1.0，风、制动及驱动不同步力独立施加。","",
         "沿 ±X 分别计算。把实际切料分到最近节点截面，在 YZ 面对各构件外轮廓求并集。"
         "实面积除以本框外包矩形面积为充实率，平面构件取表 16 的 C = 1.7。"
         "按表 17 由前框充实率和间距比插值挡风系数 η。采用式（14）的分区近似，"
         "每框折减为 1 − r + rηf前，r 为与前框外包矩形重叠比例。两端塔、两斜坡和跨中分别起算，"
         "新露出区域承受全压。该简化可能高估分区交界处分离气流的作用，未做风洞标定。"
         "按受风面积传递轴向力和偏心力矩，并复核总力与压力中心。","",
         "| 车型 / 方向 | 有效面积 m² | 加载节点 | 最大单点 % | 左塔 % | 左坡 % | 跨中 % | 右坡 % | 右塔 % |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for key,v in rows.items():
        for sign,s in v["physics"]["wind"]["screens"].items():
            shares=" | ".join(f'{100*s["zone_fractions"][zone]:.3f}'
                             for zone in ("left tower","left ramp","span","right ramp","right tower"))
            out.append(f'| {NAMES[key]} / {int(sign):+d} | {s["area_m2"]:.4f} | {s["node_count"]} | '
                       f'{100*s["max_node_fraction"]:.3f} | {shares} |')
    out+=["","工作风压为 M1 310 Pa、C02 400 Pa，停放均为 800 Pa。"
          "[逐框面积、充实率和挡风系数](wind_screens.csv) · [节点面积与偏心一阶矩](wind_nodes.csv)","",
          "### 只改变受风节点的对照","",
          "在终版结构上保持风力、压力中心、自重、坡度和支座高差不变。"
          "用静力叠加把分布风力等效移到迎风端塔的两个节点，计入移力偶，复算 12 个 LC5 状态。"
          "下表取塔柱端部合弯矩包络。两点加载只用于 M2 影响分析，六组原生输入均采用分布风。","",
          "| 车型 | 两点等效 kN·m | 分布加载 kN·m | 峰值降幅 |",
          "|---|---:|---:|---:|"]
    for key,v in rows.items():
        w=v["physics"]["metrics"]["wind_attribution"]
        out.append(f'| {NAMES[key]} | {w["pair_knm"]:.4f} | {w["distributed_knm"]:.4f} | '
                   f'{1.-w["distributed_knm"]/w["pair_knm"]:.2%} |')
    out+=["","[同合力与力矩下的逐步对照](wind_attribution.csv)","",
          "## 构件局部稳定与轴压","",
          "按 GB 50017—2017 第 7.3.1 条式（7.3.1-3）分别验算箱形钢管两向净宽厚比。"
          "取 max(B−2t,H−2t)/t ≤ 40√(235/fy)，忽略圆角对平板净宽的缩减。"
          "钢材按表 7.2.1-1 与附录 D 第 D.0.5 条选曲线。两面宽厚比均大于 20 时取 b，"
          "其余取偏保守的 c 与弱轴回转半径，计算长度系数为 1.0。"
          "连续弦杆取最长无腹杆支撑节间，交叉腹杆按整根对角线计算，节点板切分的两半同取整根长度。"
          "轴压利用率取各端各步最大压力除以 φAf。"
          "f 沿用构件材料卡及连接折减值。铝件另用弹模修正板件筛查和 a 曲线估计，未按钢材出具铝构件合格结论。","",
          "| 车型 | 钢 / 铝受检构件 | 控制管壁 | 净宽厚比 / 限值 | 控制压杆 | 长细比 | 控制 φ | 轴力 / 承载力 kN | 压杆利用率 |",
          "|---|---:|---|---:|---|---:|---:|---:|---:|"]
    for key,v in rows.items():
        s=v["physics"]["stability"]
        a,b=s["governing_wall"],s["governing_column"]
        out.append(f'| {NAMES[key]} | {s["steel"]} / {s["aluminium"]} | {a["part"]} | '
                   f'{max(a["clear_width_thickness"]):.3f} / {a["wall_limit"]:.3f} | {b["part"]} | '
                   f'{b["slenderness"]:.2f} | {b["phi"]:.5f} | {b["compression_n"]/1000:.3f} / '
                   f'{b["capacity_n"]/1000:.3f} | {b["column_ratio"]:.4f} |')
    study=c["web_study"]
    chosen="×".join(map(str,study["selected"]))
    out+=["","按 [GB 50017—2017 第 7.4 节](https://gf.cabr-fire.com/m/article-34500.htm)复核受压钢杆。"
          "两车跨度均低于 60 m，按主桁架压杆筛查长细比。轴压利用率超过 50% 时限值取 150，"
          "其余受压杆取 200。利用率按上文的折减强度计算，不依赖将腹杆归入次要支撑。","",
          "| 车型 | 有压力的钢杆 | 最大长细比 | 控制杆 | 控制长细比 / 限值 | 超限数 |",
          "|---|---:|---:|---|---:|---:|"]
    for key,v in rows.items():
        screen=v["physics"]["stability"]["slenderness"]
        q=screen["critical"]
        out.append(f'| {NAMES[key]} | {screen["checked"]} | {screen["maximum"]["slenderness"]:.2f} | '
                   f'{q["part"]} | {q["slenderness"]:.2f} / {q["slenderness_limit"]:.0f} | '
                   f'{len(screen["failed_parts"])} |')
    out+=["","[逐构件有效长度、轴力、工况、φ 及板件](member_stability.csv) · [采购截面明细](rhs_schedule.csv)","",
          "### C02 交叉腹杆选型","",
          f'50×40×4 mm 方案通过数值对标后，附加长细比复核发现 {len(study["rejected"]["failed_parts"])} 件超限。'
          f'这组的 {len(study["prior_native"])} 份原生结果仅作[历史对照](C02_50x40_comparison.json)。'
          "固定桥形、轨位、工况和每轨均衡器刚度，逐组重算自重、投影风载、内力和模态。","",
          "| 规格 mm | 质量 kg | 正应力 MPa | 2% 峰值 | 最大长细比 | 超限件 | 放大后最大利用率 | 放大后超限件 |",
          "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for opt in study["trials"]:
        size="×".join(map(str,opt["size"]))
        out.append(f'| {size} | {opt["kg"]:.2f} | {opt["stress_mpa"]:.2f} | {opt["peak"]:.4f} | '
                   f'{opt["maximum_slenderness"]:.2f} | {opt["outside"]} | {opt["challenge_util"]:.4f} | '
                   f'{opt["challenge_outside"]} |')
    out+=["",f'另将交叉斜腹杆计算长度统一放大到 {study["factor"]:.4f} 倍，复算 φ 和长细比。'
          "放大倍数取式（7.4.2-2）中双杆同压且内力比为 1 时的值。斜坡上两杆可能不等长、交点可能偏离中点，"
          "此列为选型敏感性分析。实际约束和面外稳定需另行验证。"
          f'在同时通过两种筛查的规格中选取质量最小的 {chosen} mm，详见[逐方案记录](C02_web_sections.json)。',"",
          "按 [GB/T 6728—2025](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=D2862F3B35CBDC75C7262BEAEE5B47FD) "
          "冷弯空心型钢名义规格核对，参照[矩形管](https://steel.cnacss.com/zh/gb/cold-j/)与"
          "[方管](https://steel.cnacss.com/zh/gb/cold-f/)尺寸表。两车钢管均命中规格清单，"
          "门架斜撑选用 80×60×5 mm。采购仍须核对产品标准版次、圆角、壁厚偏差、材质证明和实际供货。"
          "铝合金件单列。[名义规格核对来源](steel_schedule_source.json)","",
          "## 单向支座与轮缘游隙","",
          "在行走和制动边界分别静力凝聚到导向和支承节点。竖向仅受压，横向每侧留指定间隙，"
          "接触后限位。用主动集逐步释放拉力约束，按 0、+0.4、−0.4 mm 交替轨面高差复核 216 个状态。"
          "原生对标使用线性支承，表内为附加接触敏感性试算。","",
          "| 车型 | 单侧游隙 mm | 最小座反力 kN | 最小轨反力 kN | 最大侧向力 kN | 开离状态数 | 最不利座工况 |",
          "|---|---:|---:|---:|---:|---:|---|"]
    for key,v in rows.items():
        for s in v["physics"]["metrics"]["support"]["scenarios"]:
            seat,rail=s["worst_seat"],s["worst_rail"]
            out.append(f'| {NAMES[key]} | {s["gap_mm"]:.1f} | {seat["min_seat_kn"]:.3f} | '
                       f'{rail["min_rail_kn"]:.3f} | {s["max_guide"]:.3f} | {s["open_states"]}/{s["states"]} | '
                       f'{seat["state"]} |')
    seed=c["raw_seed"]["metrics"]
    out+=["",f'C02 刚性座对照组最小座反力 {seed["seat_kn"]:.3f} kN，'
          f'线性支座出现拉力的状态有 {seed["support"]["linear_tension_states"]} 个，已淘汰。'
          "[游隙汇总](support_gaps.csv) · [1,728 个状态逐座反力、行程及开离量](support_states.csv) · "
          "[均衡刚度试算](C02_guide_sensitivity.json)","",
          "### C02 均衡器刚度选择","",
          "| 每轨 kN/mm | 单座 N/mm | 全游隙扫描最小轨反力 kN | 最小座反力 kN | 2% 峰值 | 最大平移分量 mm | 悬臂 / 跨中总挠度比 |",
          "|---:|---:|---:|---:|---:|---:|---:|"]
    for a in c["guide_study"]["trials"]:
        out.append(f'| {a["kn_mm"]:g} | {a["spring_n_mm"]:.0f} | {a["worst_rail_kn"]:.3f} | '
                   f'{a["worst_seat_kn"]:.3f} | {a["peak"]:.4f} | {a["max_component_mm"]:.3f} | '
                   f'{a["total_arm_ratio"]:.4f} / {a["total_bay_ratio"]:.4f} |')
    guide=c["guide_study"]
    first=guide["trials"][0]
    selected,=[t for t in guide["trials"] if t["kn_mm"]==guide["selected_kn_mm"]]
    out+=["","固定终版几何、质量、风和沉降，四档均按每轨两座建模。"
          f'25 kN/mm 时，四档游隙中最小单轨反力为 {first["worst_rail_kn"]:.3f} kN。'
          f'选定 {selected["kn_mm"]:g} kN/mm 后最小值为 {selected["worst_rail_kn"]:.3f} kN，'
          f'距 6 kN 门槛尚有 {selected["worst_rail_kn"]-6.:.3f} kN。'
          "均衡器数值为模型目标，须单独验证弹性元件、预载和可用行程。"
          "[原刚度 STEP 记录](C02_guide_candidate_occt.json)对应更换交叉腹杆前的几何。","",
          "## 拼接、焊接与分段","",
          "运输站点逐项读取 CAD 的 cuts 内点。除运输接头外，斜坡折点也设四弦法兰。"
          "每弦按两块端板、四块肋板、四套螺栓杆、头和螺母的净质量分配到两端，先移除原分配，"
          "全车只计一次。塔端贴板保持原支承路径。拼接端共同平动并共用绕 X 的扭转，绕 Y、Z 各设一根相对转动弹簧。"
          "螺栓轴向刚度与两端板悬臂条带的 3EI/a³ 串联后按 Σkr² 汇总。ANSYS 使用 CP、COMBIN14、MASS21，"
          "M2 装配对应的相对转角刚度。腹杆和横梁刚度保持原值。端板预紧、滑移、撬力及接触非线性仍需节点试验。","",
          "| 车型 | CAD 与 DFM 内切点 X，mm | 最长段 mm | 弹性接头数 | 附件 kg | 直接焊对 | 最小角 | 最大壁厚比 | DFM |",
          "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for key,v in rows.items():
        p=v["physics"]
        cuts=" / ".join(f"{val:.3f}" for val in p["dfm_splices_mm"])
        out.append(f'| {NAMES[key]} | {cuts} | {max(p["segment_lengths_mm"]):.2f} | {len(p["splices"])} | '
                   f'{p["splice_kg"]:.3f} | {p["dfm_joint_map"]["fe_pairs"]} | {p["min_weld_angle_deg"]:.3f}° | '
                   f'{p["max_wall_thickness_ratio"]:.2f} | {p["dfm_passed"]} |')
    from ..l4_physics.dfm_logistics import plate_flexibility
    out+=["","以相同螺栓布置、两端板完全刚性为参照。表内比值仅用于解释端板柔度，"
          "不参与梁单元刚度缩放。每一行对应一组实际接头参数。","",
          "| 两侧板厚 mm | 每侧悬臂长 mm | 有效条带宽 mm | 每栓串联刚度 kN/mm | Kθy kN·m/rad | Kθz kN·m/rad | 相对刚性端板 |",
          "|---|---:|---:|---:|---:|---:|---:|"]
    groups=set()
    for v in rows.values():
        for j in v["physics"]["splices"]:
            a,b=j["strips"]
            groups.add(((a["thickness_mm"],b["thickness_mm"]),(a["reach_mm"],b["reach_mm"]),
                        (a["width_mm"],b["width_mm"]),
                        j["series_k_n_mm"],j["kry_nmm_rad"],j["krz_nmm_rad"],
                        plate_flexibility(j)["ratio_to_rigid_plates"]))
    def pair_text(values):
        return " / ".join(f"{x:g}" for x in values)
    for plates,arms,widths,k,ky,kz,factor in sorted(groups):
        out.append(f"| {pair_text(plates)} | {pair_text(arms)} | {pair_text(widths)} | "
                   f"{k/1000:.3f} | {ky/1.e6:.2f} | "
                   f"{kz/1.e6:.2f} | {factor:.2%} |")
    out+=["","运输上限 12,500 mm。管与管直接焊接按锐侧夹角 ≥30°、壁厚比 ≤2.5 检查。"
          "端板、节点板、绝缘座及不同贴合面分开记录。C02 收紧斜坡腹杆节距并外展门架撑脚，"
          "两车最小直接焊角均由门架立柱与斜撑控制。真实焊趾轮廓、焊枪空间和工艺顺序需另行评定。","",
          "[法兰刚度及质量](splice_schedule.csv) · [直接焊逐对回放](dfm_joint_map.csv) · "
          "[低于 30° 的非直接焊连接及构件号](transition_angles.csv)","",
          "### STEP 实际贴合面复核","",
          "将同一 STEP 再导入 OCCT，枚举外包框相交或相距不超过 0.0001 mm 的全部空心矩形管对。"
          "按面法向与管轴夹角区分端面和侧壁，再用共面布尔求交测量贴合面积。"
          "每对有限元直接焊均须找到正面积的端面与侧壁交集。仅共点或共边的管件不作为贴合面。"
          "两端面相接时单列对接及管轴向内夹角。测量面积不代表焊缝有效喉部面积。","",
          "| 车型 | 管件 | 候选对 | 有限元直接焊去重 | 最小贴合 mm² | 端面与侧壁最小角 | 轴线差最大值 |",
          "|---|---:|---:|---:|---:|---:|---:|"]
    for key,v in rows.items():
        f=v["physics"]["tube_faces"]
        out.append(f'| {NAMES[key]} | {f["tubes"]} | {f["tested"]} | {f["fe_distinct"]} | '
                   f'{f["min_primary_contact_mm2"]:.2f} | {f["min_branch_deg"]:.4f}° | '
                   f'{f["max_axis_error_deg"]:.3g}° |')
    out+=["","[全部矩形管贴合面与夹角](rhs_contacts.csv) · "
          "[M1 STEP 测量](fish_tube_faces.json) · [C02 STEP 测量](custom_tube_faces.json)","",
          "## 几何、走行与通道","",
          "| 项目 | M1 | C02 |","|---|---:|---:|"]
    checks=[
        ("纯车实例",lambda p:p["r1"]["total_parts"]),
        ("RHS 规格核查件数",lambda p:p["stock"]["count"]),
        ("端部贴合检查数",lambda p:p["r1"]["ends"]["end_checks"]),
        ("法兰板 / M20 组",lambda p:f'{p["r1"]["flanges"]["flanges"]} / {p["r1"]["flanges"]["m20"]}'),
        ("扶手起点 u，mm",lambda p:min(p["r1"]["finish"]["handrail_starts_mm"])),
        ("杆端至扶手座净距 mm",lambda p:p["r1"]["finish"]["shank_tip_to_seat_mm"]),
        ("格栅外沿与踢脚板最大错台 mm",lambda p:max(p["r1"]["finish"]["rear_toe_offsets_mm"])),
        ("小车开口至吊装路径最小竖向净距 mm",lambda p:p["r1"]["truck"]["hanger_swept_clearance_mm"]),
        ("门架站立净高 / 净宽 mm",lambda p:" / ".join(str(p["r1"]["access"]["portal"][q]) for q in ("standing_mm","width_mm"))),
        ("OCCT 回读实体 / 纯车连通分量",lambda p:f'{p["occt"]["occt"]["solids"]} / {len(p["occt"]["sizes"])}'),
        ("内部 / 车桥 / 参考体相交 mm³",lambda p:" / ".join(f'{p["occt"]["occt"][k]:.1f}'
                for k in ("internal_mm3","bridge_mm3","reference_reference_mm3"))),
        ("加载包络下界，小车 / 结构 mm",lambda p:" / ".join(f'{p["clearance"]["certified_lower_mm"][k]:.2f}'
                for k in ("truck","structure")))]
    for label,fn in checks:
        out.append(f'| {label} | {fn(rows["fish"]["physics"])} | {fn(c)} |')
    ducts=c["occt"]["occt"]["service_clearances"]
    clearance=c["r1"]["access"]["duct_over_body_mm"]
    out+=["","端塔内扶手从 u=100 mm 处起步，PL8 靠座补齐贴合。外端踢脚板和格栅收齐。"
          "吊挂小车上方开口，HN200 上翼缘顶面连续留给吊杆。","",
          "C02 保留完整混凝土悬臂翼板。平移到轨道中心坐标后，左右悬吊管廊分别位于 X = "
          "−14,670 至 −13,670 mm、13,730 至 14,730 mm，Y = 3,920 至 4,270 mm。"
          f'OCCT 对车体的最近距离为 {ducts[0]["distance_mm"]:.2f}、{ducts[1]["distance_mm"]:.2f} mm，'
          f'人员包络上方余量为 {clearance[0]:.2f}、{clearance[1]:.2f} mm。'
          "净空仅覆盖所建姿态、扫掠体和变形假设。","",
          f'[另行核验的 {len(extra["cases"])} 个几何对照](additional_occt.json)与两台主车分开计数。'
          "对照包含刚性座原型、F06、950 mm 端塔翻板及历史构型。历史构型复用已存 STEP 并复核摘要和通道。","",
          "### 门架与底平联对比","",
          "| 车型 | M2 试算 | 门架撑 mm | 底平联 mm | 质量 kg | f₂ Hz | Z / Y 峰值 |",
          "|---|---|---|---|---:|---:|---:|"]
    for key,v in rows.items():
        for r in v["physics"]["bracing"]["rows"]:
            stay=" × ".join(map(str,r["stay_section"]))
            section=" × ".join(map(str,r["sway_section"])) or "原构型"
            out.append(f'| {NAMES[key]} | {r["label"]} | {stay} | {section} | {r["kg"]:,.3f} | '
                       f'{r["hz"][1]:.5f} | {r["frf"]["Z"]["acc"]:.5f} / {r["frf"]["Y"]["acc"]:.5f} |')
    study=rows["fish"]["physics"]["band_study"]
    braces=rows["fish"]["physics"]["bracing"]["rows"]
    out+=["","[支撑变体的完整计算记录](bracing_comparison.json)。"
          f'M1 由平面门架改为空间撑时，规定频带内峰值从 {braces[0]["peak"]:.4f} 降至 '
          f'{braces[-2]["peak"]:.4f}。继续将底平联增至 80×80×6 mm 后，质量增加 '
          f'{braces[-1]["kg"]-braces[-2]["kg"]:.1f} kg，峰值回升至 {braces[-1]["peak"]:.4f}。'
          "增大底平联截面本身没有降低该频带的峰值，终版取值未作最轻化优化。","",
          "### M1 二阶共振与根部加深量","",
          f'首轮三组原生计算满足规定频带。将下限放宽到 1.20 Hz 时，Linear HREC 的 2% 峰值为 '
          f'{study["prior_extended_2pct"]["paired"]:.4f}，超过 5.5。'
          "[该组三份原生结果和原几何](M1_band_comparison.json)保留作对照。","",
          "固定桥形、登车接口、门架斜撑和跨中弦杆，比较根部与外跨弦杆、门架腿的壁厚及根部加深量。"
          "M2 另扫 1.00–3.50 Hz，将二阶共振纳入比较。下表各峰值为两端平台 Y、Z 向单位力加速度包络，"
          "单位为 mm/(s²·N)。","",
          "| 壁厚 mm | 加深量 mm | 质量 kg | f₁ / f₂ Hz | 正应力 MPa | 悬臂挠度比 | 规定带 2% | 扩频 2% | 扩频 1% |",
          "|---:|---:|---:|---|---:|---:|---:|---:|---:|"]
    for t in study["trials"]:
        out.append(f'| {t["wall_mm"]} | {t["root_depth_delta_mm"]} | {t["kg"]:.2f} | '
                   f'{t["f1"]:.4f} / {t["f2"]:.4f} | {t["stress_mpa"]:.2f} | {t["arm_ratio"]:.4f} | '
                   f'{t["peak"]:.4f} | {t["expanded_peak"]:.4f} | {t["expanded_1pct"]:.4f} |')
    chosen=study["trials"][-1]
    out+=["",f'选用 {chosen["wall_mm"]} mm 壁厚、根部加深 {chosen["root_depth_delta_mm"]} mm。'
          f'扩频 2% 的最大响应出现在 {chosen["drive"]:.4f} Hz。'
          "这组在表内的扩频峰值最低，悬臂挠度和应力高于同壁厚的 400 mm 方案。"
          "[M2 逐方案记录](M1_band_sections.json)。",""]
    return out


def native_section(rows):
    studies=[r for v in rows.values() for r in v["physics"]["studies"].values()]
    matched=sum(a["passed"] for s in studies for a in s["paired"].values())
    roots=sum(s["signed_states"] for s in studies)
    require(len(studies)==6 and matched==78 and roots==1296 and not any(map(high_errors,studies)),
            "native comparison inventory")
    out=["## ANSYS 18.0 原生对标","",
         "六组共 78 项指标均满足各自误差限。1,296 项有符号工况屈曲系数按同一状态逐项比较，"
         "每项相对误差严格小于 10%。各组含 216 个静力状态、两段模态加载和 216 段屈曲预加载。"
         "逐项回读 APDL 载荷分量、约束与沉降次序，核对 M2 数组摘要和 RST 反力平衡。","",
         "| 车型 | 方案 | 错 / 警 | 主指标 | 最大相对误差 % | 最小 λcr | 216 步最大屈曲误差 % | 归档文件 / 待归档 |",
         "|---|---|---:|---:|---:|---:|---:|---:|"]
    for key,v in rows.items():
        for tag,label in STUDIES.items():
            a=v["physics"]["studies"][tag]
            m=a["paired"]
            out.append(f'| {NAMES[key]} | {label} | {a["log"]["error_count"]} / {a["log"]["warning_count"]} | '
                       f'{sum(t["passed"] for t in m.values())}/13 | {max(t["error_pct"] for t in m.values()):.5f} | '
                       f'{m["lambda_cr"]["native"]:.4f} | {a["buckling"]["max_error"]["error_pct"]:.5f} | '
                       f'{len(a["archive"]["files"])} / {a["wlb_after"]["pending"]} |')
    rejected=rows["custom"]["physics"]["seat_trial"]
    c=rejected["coefficients"]
    axial=rows["fish"]["physics"]["axial_only"]
    seats=[q for s in rows["custom"]["physics"]["studies"].values() for q in s["seat_check"]["cases"]]
    out+=["","[全部指标与逐项限值](ansys_vs_m2.csv) · [逐步屈曲](signed_buckling.csv) · [逐步静力](signed_static.csv)","",
          "Rated HREC 用额定预应力模态，Linear HREC 使用线性模态，两组均使用空心矩形 HREC。"
          "Integrated RHS 按空心截面积分常数独立计算，以 SMISC 1–3、14–16 的 N、My、Mz 复核端部角点应力。"
          "λcr 为理想结构的线性特征屈曲系数，未纳入初始缺陷、残余应力或局部板壳屈曲。","",
          "### 屈曲模型与被拒试算","",
          f'初次 M1 对标时，仅含轴力的几何刚度使 {axial["outside_10_pct"]}/216 个工况超限，'
          f'最大偏差 {axial["maximum_pct"]:.4f}%。[初算逐项记录](axial_only_diagnostic.json)保留原始偏差。'
          "对照组保留这次 M1 原生输入和 RST，重新计算独立的 M2 解和误差。"
          "调整截面和根部加深量后，终版三组均重新求解。","",
          "M2 以二次插值的三维铁木辛柯梁离散，保留跨中自由度。两点高斯积分处以静力位移"
          "恢复轴力、双向剪力、扭矩及双向弯矩，对旋转随动的剪切、轴向应变和曲率取二阶变分。"
          "刚臂偏置、法兰约束及支座边界沿用静力模型。求解 (K + λKᴳ)u = 0 的最小正根，"
          "不读取原生根值或振型作为计算输入。"
          "[三维梁应变表达式](https://e-archivo.uc3m.es/bitstreams/f0d1ad43-51b1-44ba-9d9b-52059f87b16f/download#page=3) · "
          "积分规则参见《Mechanical APDL Theory Reference》2024 R2 第 13.188 节 BEAM188。"
          "原生版本由每个算例的 18.0 启动日志核实。","",
          "| 车型 | 内部自由度 | 线性凝聚最大误差 | 全部根最大相对残差 | 逐步对标最大误差 % |",
          "|---|---:|---:|---:|---:|"]
    for key,v in rows.items():
        p=v["physics"]
        kg=p["metrics"]["spatial_stability"]
        out.append(f'| {NAMES[key]} | {kg["internal_dofs"]} | {kg["condensation_error"]:.3g} | '
                   f'{max(kg["root_residuals"].values()):.3g} | '
                   f'{max(s["buckling"]["max_error"]["error_pct"] for s in p["studies"].values()):.4f} |')
    out+=["",f'C02 首次试算使用每座一根 7,500 N/mm 弹簧。单元最大矩阵系数之比为 '
          f'{c["ratio"]:.4g}，出现 {rejected["warning_count"]} 条警告。'
          "[该试算单独归档](custom_seat_rejected.json)，不计入六组验收。"
          "正式计算每座用两根 15,000 N/mm 的 COMBIN14 串联，中间节点无质量且无外载，"
          "静力凝聚后仍为 7,500 N/mm。未屏蔽求解器警告。"
          f'三组共 {len(seats)} 步检查每步 8 座，中点相对两端位移平均值的最大偏差 '
          f'{max(v["max_motion_error_mm"] for v in seats):.3g} mm，'
          f'两段内力对支反力最大绝对偏差 {max(v["max_force_error_n"] for v in seats):.3g} N。',"",
          "### 阻尼敏感性与频带边界","",
          "| 车型 | 原生方案 | 1% | 2% | 3% | 2% 主频 Hz / 方向 | 扩频 1% | 扩频 2% |",
          "|---|---|---:|---:|---:|---|---:|---:|"]
    for key,v in rows.items():
        for tag,label in STUDIES.items():
            s=v["physics"]["studies"][tag]
            d,q=s["damping_pct_peaks"],s["extended_peaks"]
            axis,top=max(s["directional_peaks"].items(),key=lambda item:item[1]["acc"])
            out.append(f'| {NAMES[key]} | {label} | {d["1"]:.4f} | {d["2"]:.4f} | {d["3"]:.4f} | '
                       f'{top["hz"]:.4f} / {axis} | {q["1"]:.4f} | {q["2"]:.4f} |')
    out+=["","前三列峰值按 1.35–3.30 Hz 计算。末两列扩至 1.20–3.50 Hz，检视带外近邻模态。"
          f'M1 的 M2 第二阶为 {rows["fish"]["physics"]["metrics"]["hz"][1]:.4f} Hz，'
          "接近扩频下界。低阻尼或激励频率越界时需按实际激励重算，2% 结论仅适用于指定频带。"
          "[原生频响曲线数据](frequency_response.csv)按 0.0025 Hz 输出两端平台 Y、Z 方向包络，"
          "单位为 mm/(s²·N)。峰值计算另用包含原生模态频率的细网格。",""]
    for key,v in rows.items():
        p=v["physics"]
        m=p["metrics"]
        out+=[f'### {NAMES[key]} · {v["vehicle"]}',"",
              "| 指标 | M2 | Rated HREC | Linear HREC | Integrated RHS | 最大误差 % | 严格上限 % |",
              "|---|---:|---:|---:|---:|---:|---:|"]
        for field,title in LABELS.items():
            row=[p["studies"][s]["paired"][field] for s in STUDIES]
            nums=" | ".join(f'{r["native"]:.6f}' for r in row)
            out.append(f'| {title} | {row[0]["m2"]:.6f} | {nums} | '
                       f'{max(r["error_pct"] for r in row):.5g} | {row[0]["limit_pct"]:g} |')
        out+=["",f'M2 最小 λcr 出现在 `{m["kg_state"]}`。梁端正应力控制构件为 {m["hotspot"]["part"]}，'
              f'工况为 `{m["hotspot"]["case"]}`，最大强度利用率 {m["peak_util"]:.4f}。'
              f'独立铺板验算为 {p["deck"]["stress_mpa"]:.3f} MPa、挠度 {p["deck"]["sag_mm"]:.3f} mm。'
              f'额定、超载与停放抗倾覆系数分别为 {m["k_nom"]:.3f}、{m["k_105"]:.3f}、{m["k_park"]:.3f}。',""]
        for tag,label in STUDIES.items():
            a=p["studies"][tag]
            worst=a["buckling"]["max_error"]
            total=a["total_deflection"]
            maxima=a["static_maxima"]
            out.extend([f'- **{label}** 的悬臂及跨中总挠度为 {total["arm"]["mm"]:.3f} / '
                        f'{total["bay"]["mm"]:.3f} mm，制动一阶频率 {a["f1_brake_hz"]:.4f} Hz。'
                        f'最大屈曲偏差 {worst["error_pct"]:.4f}% 出现在 `{worst["state"]}`。'
                        f'逐节点载荷差绝对值最大为 {a["deck_loads"]["max_nodal_abs_n_or_nmm"]:.4g} N 或 N·mm，'
                        f'逐步应力及座反力最大相对差 {maxima["stress_error_pct"]:.4g}% / {maxima["seat_error_pct"]:.4g}%。'
                        f'平衡残差 ≤ {maxima["residual_n"]:.3g} N、{maxima["residual_nmm"]:.3g} N·mm。',
                        f'  运行目录 `{a["folder"]}`'])
        out.append("")
    return out


def material_section():
    from .features import GRADE_DATA, MATERIALS
    out=["## 材质与显示","",
         "主桁架、底平联、踢脚板和扶手统一为金属钢灰，法兰及节点板略深。铝踏面使用拉丝银，"
         "销轴、螺栓与滚轮使用亮银，绝缘垫为暗琥珀灰褐。HN200 深钢蓝与 65% 透明混凝土区分。"
         "M1 声屏障单独采用浅色半透明外观。M1 步道区为 6082-T6，C02 步道区保留 Q355B。"
         "实例外观与零件材料卡分别回读。","",
         "| 材料 | 密度 kg/m³ | E，GPa | ν | 抗拉 MPa | 屈服或等效值 MPa | 显示材质 |",
         "|---|---:|---:|---:|---:|---:|---|"]
    for grade,(e,nu,xt,yld,shader,_) in GRADE_DATA.items():
        out.append(f'| {grade} | {MATERIALS[grade]} | {e/1e9:g} | {nu:g} | {xt/1e6:g} | {yld/1e6:g} | {shader} |')
    out+=["","材料属性为名义值。按[结构钢板厚分组](https://www.narsei.com/wp-content/uploads/2022/03/GB-T-1591-2018.pdf#page=14)、"
          "[铝合金型材](https://erules.veristar.com/dy/data/bv/pdf/561-NR_2021-06.pdf#page=49)和"
          "[不锈钢板](https://info.ornl.gov/sites/publications/Files/Pub175791.pdf#page=141)分别核实交货状态。"
          "G10 采用等效各向同性参数，混凝土的两项强度使用抗拉参考值。二者的屈服栏均为等效字段。"
          "混凝土、轨道及其他桥梁参考体均排除在纯车质量之外。",""]
    return out


def cad_section(rows, controls):
    out=["## SolidWorks 2018 SP0","",
         f'干涉阳性对照的期望体积为 8,000 mm³，实测 {controls["control"]["volume_mm3"]:,.3f} mm³。'
         f'三件装配及复合切口对照分别测得 {controls["smoke"]["volume_mm3"]:.1f} 和 '
         f'{controls["compound"]["volume_mm3"]:.1f} mm³。首个螺栓组复开确认 '
         f'{controls["splice_pilot"]["components"]} 个实例及 {controls["splice_pilot"]["mates"]} 个配合。',"",
         "| 项目 | M1 | C02 |","|---|---:|---:|"]
    checks=[
        ("纯车 / 参考体实例数",lambda s:f'{s["parts"]} / {s["references"]}'),
        ("仅固定一个子项的文档 / 总文档",lambda s:f'{sum(n==1 for n in s["fixed_counts"].values())} / {len(s["documents"])}'),
        ("OpenDoc6 警告 32 文档数",regen_warnings),
        ("ForceRebuild3 后特征错误 / 警告",lambda s:f'{s["rebuild_errors"]} / {s["rebuild_warnings"]}'),
        ("重建后 NeedsRebuild2 非零的文档数",lambda s:sum(d["needs_rebuild_after"]!=0 for d in s["documents"])),
        ("纯车 / 全场景配合数",lambda s:f'{s["mate_count_pure"]} / {s["mate_count_scene"]}'),
        ("纯车内部干涉 (mm³)",lambda s:f'{s["pure_self_interference_mm3"]:.1f}'),
        ("车桥干涉 (mm³)",lambda s:f'{s["vehicle_vs_bridge_interference_mm3"]:.1f}'),
        ("参考体间干涉 (mm³)",lambda s:f'{s["reference_reference_mm3"]:.1f}'),
        ("轮数 / 最大间隙 (mm)",lambda s:f'{len(s["contacts"])} / {max(abs(x["gap_mm"]) for x in s["contacts"]):.6f}'),
        ("吊座贴合数量",lambda s:len(s["hanger_seats"])),
        ("原生零件文件 / 缓存命中",lambda s:f'{s["cache"]["files"]} / {s["cache"]["hits"]}'),
        ("光学属性读回次数",lambda s:s["materials"]["optical_readbacks"]),
        ("复开纯车质量 (kg)",lambda s:f'{s["sw_kg"]:.6f}'),
        ("SW 与 R1 质量偏差 (%)",lambda s:f'{s["mass_error_pct"]:.5g}'),
        ("STEP 回读切料质量 (kg)",lambda s:f'{s["inventory"]["sum_step_vehicle_kg"]:.6f}'),
        ("实测端面数 / 最大残差 (mm)",lambda s:f'{s["end_planes"]["face_count"]} / {s["end_planes"]["max_vertex_error_mm"]:.4g}'),
        ("最大位移漂移 (mm)",lambda s:f'{s["max_translation_mm"]:.4g}'),
        ("法兰或工具座面最大残差 (mm)",lambda s:f'{max(k["max_seat_error_mm"] for a in s["splices"].values() for k in a):.4g}'),
    ]
    for label,fn in checks:
        out.append(f'| {label} | {fn(rows["fish"]["solidworks"])} | {fn(rows["custom"]["solidworks"])} |')
    out+=["","各文档恰好固定一个直接子项。桥梁场景固定参考组，车辆通过配合定位。"
          "复开后读取轮轨接触面、螺栓归属和各级配合。"
          "按 [SolidWorks 2018 打开警告枚举](https://help.solidworks.com/2018/english/api/swconst/"
          "SOLIDWORKS.Interop.swconst~SOLIDWORKS.Interop.swconst.swFileLoadWarning_e.html)，"
          "OpenDoc6 警告 32 表示打开时提示需要重建。逐件调用 ForceRebuild3 后再审计特征树，"
          "并读取 NeedsRebuild2。回执保留首次打开时的警告。零体积干涉只覆盖当前姿态。","",
          "模板复用以局部几何、材料属性、原生模板、版本和特征实现共同标识。"
          "命中项仍核查文件摘要、独立身份、冷开重建、尺寸与质量。",""]
    for key,v in rows.items():
        s=v["solidworks"]
        out+=[f'### {NAMES[key]} 文件',"",f'- 纯车  `{s["pure"]}`',
              f'- 车桥场景  `{s["scene"]}`',
              f'- 纯车 STEP  `{v["step"]["path"]}`',
              f'- 材料库  `{s["materials"]["database"]}`',
              f'- 独立 OCCT STEP  `{v["physics"]["occt"]["step"]}`',"",
              " · ".join(f'[{label}]({v["evidence_files"][suffix]["relative_path"]})'
                         for suffix,label in (("occurrences","切料与实例"),
                                              ("mates_gaps","配合及间隙"),("sw_readback","复开读回"))),""]
    return out


def verification_section(cases,tests,storage,history,serial):
    rows=history["intervals"]
    fe=[r for r in rows if r["engine"]=="ANSYS 18.0" and r.get("accepted",True)]
    rejected=[r for r in rows if r["engine"]=="ANSYS 18.0" and not r.get("accepted",True)]
    cad=[r for r in rows if r["engine"]=="SolidWorks 2018"]
    active=[p for p in serial["processes"] if p["active"]]
    require(not active and len(fe)==6 and cad and serial["pending"]==0 and serial["wlb"],"active process or queue")
    out=["## 回归与证据边界","",
         f'四套回归共通过 {tests["passed"]} 项，跳过 {tests["skipped"]} 项，失败 {tests["failed"]} 项。'
         "[查看逐项测试](pytest.xml)","", "| 套件 | 通过 |","|---|---:|"]
    for name,n in sorted(tests["files"].items()):
        out.append(f'| {name}.py | {n} |')
    out+=["",f'[串行记录](serial_history.json)覆盖 {sum(r["engine"]=="OCCT" for r in rows)} 次 STEP 检查、'
          f'{len(fe)} 次终版原生求解、{len(rejected)} 次未入选原生试算及 {len(cad)} 次私有 CAD 会话。'
          f'最后一份求解回执为 {fe[-1]["end_utc"]}，'
          f'首个 CAD 会话进入时间为 {cad[0]["start_utc"]}。求解与 STEP 区间来自文件时间，CAD 区间来自进程事件。',"",
          f'E 盘计算，归档适配器提交 {history["archive_files"]} 个大型结果文件，含拒收试算的 '
          f'{sum(t["archive_files"] for t in rejected)} 个，合计 {history["archive_bytes"]:,} 字节。'
          "SHA-256 与原路径读回均通过。发布核验时 WLB 在线，待归档数为 0，无活跃 CAD 或求解进程。",""]
    if serial["processes"]:
        out+=["系统仍列出已终止、句柄已触发且线程数为零的进程对象，PID 为 "
              +"、".join(str(p["pid"]) for p in serial["processes"])+"。",""]
    if any(s["completed"] is False or s.get("delivered") is False for s in cad):
        out+=[f'流水记录中有 {sum(s["completed"] is False for s in cad)} 次中断、'
              f'{sum(s.get("delivered") is False for s in cad)} 次被后续导出替换。仅链接最终验证过的文件。',""]
    if history["logs"]["fish"]["rejected_views"]:
        out+=["M1 首次竖幅取景未覆盖塔顶。按实际视口高度、栏杆端盖和底座外廓重新定位相机，"
              "同时降低轮轨视角，分开吊座与侧板的投影。重开原总装导出，初次视图、会话号及摘要"
              "保存在串行记录指向的 diagnostics 目录。",""]
    out+=["[独立存储检查](storage_checks.json)与四套车辆测试分开统计。"
          +"、".join(f'{k} {storage[k]["passed"]}/{storage[k]["total"]}'
                     for k in ("archive_checks","storage_entry_checks"))+"。",""]
    for k in ("archive_checks","storage_entry_checks"):
        if storage[k]["failed_tests"]:
            out+=["存储检查未通过项为 "+ "、".join(storage[k]["failed_tests"])+"。"
                  "涉及的仓库文件及哈希见独立记录，不计入车辆测试通过率。",""]
    if (storage["storage_entry_checks"]["failed_tests"] and
            storage["baseline_inventory"]["matches_baseline_suite_and_findings"]):
        out+=["与 `b787360` 中的存储回执对照，检查脚本、失败项和所列文件的 SHA-256 均与基线一致。"
              "以下路径位于本次改动范围之外。",""]
        out.extend(f"- `{f}`" for f in storage["storage_entry_checks"]["flagged_sha256"])
        out.append("")
    if max(s["damping_pct_peaks"]["1"] for v in cases.values() for s in v["physics"]["studies"].values())>6.:
        out+=["**低阻尼风险**　至少一个原生方案在 1% 阻尼下超过 6.0。现场使用前须核实模态阻尼、"
              "轮轨分载、连接刚度和激励谱。",""]
    out+=["结果适用于所列线性梁模型、几何体与检查工况。焊缝、开孔、加劲肋的局部应力，"
          "节点承载与疲劳、滚动接触、安全防护、工艺次序及实车验证仍需专项复核。"
          "保持 `engineering_release: false`。",""]
    return out


def publish():
    from ..l4_delivery.schema import find_vendor_markers
    from .chronology import trace
    from .r2_geometry_checks import verify as extra_verify
    import re
    from .r2_worker import bundle_for, RUN_ID
    lock_temp()
    serial=serialized_gate()
    history=trace()
    extra=extra_verify()
    write_doc("serial_history.json",history)
    tests=pytest_record()
    storage=storage_record()
    controls={key:validate_control(key) for key in ("smoke","control","compound")}
    cases={}
    for key in VEHICLES:
        print("Checking",key,flush=True)
        cases[key]=verify_case(key,publish=True)
    for rec in cases.values():
        check_engineering_release(rec)
    pilot=bundle_for("fish")
    ev=pilot.load("SubAsm_07_Splice_Bolts_J01",pilot.paths["SubAsm_07_Splice_Bolts_J01"])["evidence"]
    require(ev["interference"]["volume_mm3"]["vehicle"]==0. and len(ev["leaves"])==48,
            "missing 48-component pilot")
    controls["splice_pilot"]=dict(mates=ev["mate_count"],fixed_count=ev["fixed_count"],
                                   interference_mm3=ev["interference"]["volume_mm3"]["vehicle"],
                                   components=len(ev["leaves"]),engineering_release=False)
    write_doc("ansys_vs_m2.csv",physics_table(cases))
    write_doc("signed_buckling.csv",signed_table(cases))
    write_doc("dfm_joint_map.csv",dfm_table(cases))
    for name,contents in detail_tables(cases).items():
        write_doc(name,contents)
    require(sum(r["solidworks"]["cache"]["hits"] for r in cases.values())>0,"template reuse unproven")
    page=inspection_page(cases)
    write_doc("R2_inspection.html",page)
    lines=(headline(cases)+design_section(cases,extra)+native_section(cases)+
           cad_section(cases,controls)+material_section()+verification_section(cases,tests,storage,history,serial)+
           gallery(cases))
    md="\n".join(lines)
    write_doc("R2_report.md",md)
    for link in re.findall(r"\]\(([^)]+)\)",md):
        if not link.startswith("https://"):
            require((DOCS/link).is_file() or link=="r2_flagships_evidence.json","bad link "+link)
    filenames=[p for p in DOCS.iterdir() if p.is_file() and p.suffix in (".json",".md",".xml",".csv",".html")
               and p.name!="r2_flagships_evidence.json"]
    pictures=list((DOCS/"screenshots").glob("*.png"))
    require(len(pictures)==20 and len({digest(p) for p in pictures})==20,"expected 20 unique views")
    require(sorted(re.findall(r'<img src="([^"]+)"',page))==
            sorted(p.relative_to(DOCS).as_posix() for p in pictures), "missing comparison image")
    for url in re.findall(r'<a href="([^"]+)"',page):
        if url.startswith("#"):
            require(f'id="{url[1:]}"' in page, "broken internal view link")
        else:
            require((DOCS/url).resolve().is_relative_to(DOCS) and
                    ((DOCS/url).is_file() or url=="r2_flagships_evidence.json"), "bad evidence link "+url)
    for p in filenames:
        require(not find_vendor_markers(p.read_text("utf8")), "vendor-specific delivery "+p.name)
        if p.suffix==".json":
            check_engineering_release(read(p))
    sources=[p for p in Path(__file__).parent.glob("*.py")]
    sources.append(Path(__file__).with_name("inspection.html"))
    engine=ROOT/"IntelligentDesignEngine"
    for module in ("m1_physics","mfg","elevation_v1"):
        sources.extend((engine/"deep_span"/module).glob("*.py"))
    sources.extend(engine/"deep_span"/"l4_physics"/name for name in
                   ("dfm_logistics.py","run_l4_physics_verify.py"))
    sources.extend(engine/"tests"/(name+".py") for name in tests["files"])
    summary=dict(stage="R2-R3",run_id=RUN_ID,additional_occt=extra,engineering_release=False,inspection_required=True,
                 status="native verification and DFM passed, engineering release withheld",vehicles=cases,
                 controls=controls,serial=serial,pytest=tests,
                 storage_checks=storage,
                 active_processes=[p for p in check_idle() if p["active"]],
                 file_hashes={p.relative_to(DOCS).as_posix():digest(p) for p in filenames+pictures},
                 source_hashes={p.relative_to(ROOT).as_posix():digest(p) for p in sources})
    check_engineering_release(summary)
    write_doc("r2_flagships_evidence.json",summary)
    print("Published",len(summary["file_hashes"]),"artifacts",DOCS,flush=True)


CAPTIONS=("纯车总装 · 轴测","纯车总装 · 正视","车桥关系 · 轴测","车桥关系 · 正视",
          "折点法兰、肋板与紧固件","斜坡与端塔入口","腹杆相贯及节点板","横梁与底平联",
          "开口式吊挂小车与 HN200","塔端平台、爬梯与安全门")

HINTS=(
    "比较两车的斜坡过渡、运输拼接位置与门架布置。主钢构与扶手采用统一钢灰。",
    "沿上、下弦查看弧腹或加腋轮廓，并核对两端塔与斜坡接合位置。",
    "沿深钢蓝轨道查看混凝土梁底和吊座。M1 的浅色声屏障与桥体单独建模。",
    "C02 的两处管廊悬吊于完整的悬臂翼板下方。核对管线和两端斜坡的相对位置。",
    "查看肋板随弦杆坡度贴合、四个 M20 螺栓与套筒预留空间。",
    "查看门柱、内侧扶手靠座与斜坡裙板的连接。上层内侧扶手从 u=100 mm 起步。",
    "查看穿过节点的连续管、分段腹杆与节点板的贴合位置，区分直接焊与板件过渡。",
    "沿下弦查看钢灰色横梁及斜向底平联两端的实际切面。",
    "核对双轮缘、走行带和轨道下翼缘。小车架上部开口，吊座随轨道方向通过。",
    "查看格栅与外端踢脚板的齐平收口，以及爬梯、安全门和上层平台的关系。")


def wind_panel(physics,name):
    """Signed, mirrored station shares. Both vehicles use the same axes."""
    import math
    screens=physics["wind"]["screens"]
    stations=sorted(p["x_mm"] for p in screens["1"]["planes"])
    count=min(s["node_count"] for s in screens.values())
    largest=max(s["max_node_fraction"] for s in screens.values())
    diag=physics["metrics"]["wind_attribution"]
    def x(mm):
        return 309.+mm*.0125
    out=[f'<article><div class="row"><h3>{name}</h3><small>{len(stations)} 个截面 · '
         f'{count} 个受风节点</small></div>',
         f'<svg class="sweep" viewBox="0 0 600 212" role="img" aria-label="{name} 正反风下的截面风力份额">',
         f'<desc>最大单节点份额 {largest:.3%}，上方为正向，下方为反向。</desc>']
    for zone in ("left tower","right tower"):
        positions=[x(p["x_mm"]) for p in screens["1"]["planes"] if p["zone"]==zone]
        out.append(f'<rect x="{min(positions)-4:.2f}" width="{max(positions)-min(positions)+8:.2f}" '
                   'y="10" height="176" fill="var(--selected)"/>')
    for q in (-12,-6,0,6,12):
        y=98-q*6.5
        color="--quiet" if q==0 else "--line"
        out.append(f'<path d="M45 {y}H573" stroke="var({color})"/>'
                   f'<text x="37" y="{y+4}" text-anchor="end">{abs(q)}%</text>')
    for m in (-20,-10,0,10,20):
        out.append(f'<text x="{x(m*1000)}" y="204" text-anchor="middle">{m}</text>')
    for sign,color in ((1,"--steel"),(-1,"--accent")):
        s=screens[str(sign)]
        require(sorted(p["x_mm"] for p in s["planes"])==stations
                and math.isclose(math.fsum(p["area_m2"] for p in s["planes"]),s["area_m2"]),
                "wind chart inventory")
        for p in s["planes"]:
            pos=x(p["x_mm"])
            share=p["area_m2"]/s["area_m2"]
            require(45<=pos<=573 and 0.<share<.135,"wind plot outside axes")
            out.append(f'<path d="M{pos:.2f} 98v{-650*sign*share:.3f}" class="windline" '
                       f'stroke="var({color})"><title>{"+X" if sign==1 else "−X"} 风 · '
                       f'X = {p["x_mm"]/1000:.3f} m · {p["area_m2"]:.3f} m² · {share:.2%}</title></path>')
    out.append(f'</svg><p>单个节点最多承担 <b>{largest:.3%}</b>。在终版 M2 模型上保持停放风合力与'
               f'压力中心不变，端塔立柱弯矩包络由等效两点加载的 {diag["pair_knm"]:.3f} kN·m '
               f'降至分布加载的 <b>{diag["distributed_knm"]:.3f} kN·m</b>。</p></article>')
    return "".join(out)


def response_plot(studies,limit,name):
    """Same axes for both vehicles. Only native RST projections enter the display."""
    grid=[(points[0][0],max(p[1] for p in points),max(p[2] for p in points))
          for points in zip(*(studies[k]["response"] for k in STUDIES),strict=True)]
    require(len(grid)==921,"response plot inventory")
    import math
    tick=max(3,math.ceil(max(max(p[1:]) for p in grid)/4.))
    def x(f):
        return 34+(f-1.20)*540/2.30
    def y(q):
        return 173-39*q/tick
    out=[f'<svg class="sweep" viewBox="0 0 600 205" role="img" aria-label="{name} 两种阻尼下的原生频响包络">',
         '<rect x="34" y="17" width="540" height="156" fill="var(--paper)"/>',
         f'<rect x="{x(1.35):.2f}" y="17" width="{x(3.3)-x(1.35):.2f}" height="156" fill="var(--selected)"/>']
    for q in range(0,5*tick,tick):
        out.append(f'<path d="M34 {y(q)}H574" stroke="var(--line)"/><text x="24" y="{y(q)+4}" text-anchor="end">{q}</text>')
    for f in (1.2,1.35,1.75,2.15,2.55,2.95,3.3,3.5):
        out.append(f'<text x="{x(f):.2f}" y="192" text-anchor="middle">{f:.2f}</text>')
    out.append(f'<path d="M34 {y(limit)}H574" stroke="var(--quiet)" stroke-dasharray="6 4"/>')
    for i,color in ((1,"--flag"),(2,"--steel")):
        points=" ".join(f"{x(p[0]):.2f},{y(p[i]):.2f}" for p in grid)
        out.append(f'<polyline stroke="var({color})" fill="none" stroke-width="2.3" points="{points}"/>')
    return "".join(out)+"</svg>"


def inspection_page(rows):
    """Local comparison index. Each photograph links directly to the verified native pixels."""
    from .views import R2_VIEWS
    template=Path(__file__).with_name("inspection.html").read_text("utf8")
    tabs=("纯车轴测","纯车正视","车桥轴测","车桥正视","折点法兰","端塔入口","腹杆节点","底平联","走行小车","塔端平台")
    nav,selectors,panels,files=[],[],[],[]
    overview,reviews=[],[]
    for i,(caption,tab) in enumerate(zip(CAPTIONS,tabs)):
        tag=f"{i+1:02d}"
        nav.append(f'<a href="#v{tag}"><span>{tag}</span>{tab}</a>')
        selectors.append(f'main:has(#v{tag}:target) nav a[href="#v{tag}"]')
        cards=[]
        for key in ("fish","custom"):
            v=rows[key]
            sw=v["solidworks"]
            shot=v["views"][i]
            require(shot["name"]==R2_VIEWS[i],"wrong inspection order")
            path=escape(shot["copy"])
            w,h=shot["size_px"]
            title=escape(v["vehicle"])
            if i<2:
                label=f'{sw["parts"]:,} 件 · {sw["mate_count_pure"]:,} 配合 · {sw["sw_kg"]:,.3f} kg'
            elif i<4:
                label=(f'{len(sw["contacts"])} 个轮 · {sw["vehicle_vs_bridge_interference_mm3"]:.1f} mm³ '
                       f'车桥干涉 · {len(sw["reference_overlaps"])} 处参考体干涉')
            else:
                focus=shot["camera"]["focus"]
                label=f'{escape(focus["focus"])} · {escape(focus["kind"])}'
            source="BridgeScene" if shot["camera"]["source"]==sw["scene"] else "纯车"
            if i==8:
                require(source=="BridgeScene","bogie image must include rail")
                label=f'{len(sw["contacts"])} 个走行轮 · 最大间隙 {max(abs(r["gap_mm"]) for r in sw["contacts"]):.3f} mm'
            cards.append(f'<article><div class="row"><h3>{title}</h3>'
                         f'<small>{w} × {h}</small></div><figure>'
                         f'<a href="{path}" target="_blank" rel="noopener"><img src="{path}" '
                         f'width="{w}" height="{h}" alt="{title}, {caption}"></a></figure>'
                         f'<div class="data"><span>{source}</span><span>{label}</span></div></article>')
        panels.append(f'<section class="view" id="v{tag}"><div class="row"><h2>{tag} · {caption}</h2>'
                      '<small>点击图像查看原始分辨率 PNG。</small></div>'
                      f'<p class="hint">{escape(HINTS[i])}</p><div class="pair">'+''.join(cards)+'</div></section>')
    for key in ("fish","custom"):
        v=rows[key]
        sw=v["solidworks"]
        p=v["physics"]
        native_peak=peak(v)
        name=NAMES[key]
        limit=5.5 if key=="fish" else 6.
        overview.append(f'<div class="metrics"><strong>{name}</strong><span>{sw["sw_kg"]/1000:.3f} t</span>'
                        f'<span>规定频带 2% 峰值 <b>{native_peak:.3f}</b> / {limit:.1f}</span>'
                        f'<span>车桥干涉 <b>{sw["vehicle_vs_bridge_interference_mm3"]:.1f} mm³</b></span>'
                        f'<span>最小焊角 {p["min_weld_angle_deg"]:.2f}°</span></div>')
        one=max(s["damping_pct_peaks"]["1"] for s in p["studies"].values())
        wider=max(s["extended_peaks"]["2"] for s in p["studies"].values())
        low=max(s["extended_peaks"]["1"] for s in p["studies"].values())
        column=p["stability"]["governing_column"]
        wall=p["stability"]["governing_wall"]
        reviews.append(f'<article><div class="row"><h3>{name}</h3><small>规定频带 2% 限值 {limit:.1f}</small></div>'
                       +response_plot(p["studies"],limit,name)+
                       f'<p>1% 阻尼时，规定频带内的原生峰值为 {one:.3f}。将频带扩至 1.20–3.50 Hz，'
                       f'1% 阻尼峰值为 <b class="flag">{low:.3f}</b>，2% 阻尼峰值为 <b>{wider:.3f}</b>。</p>'
                       f'<p>共回放 {p["dfm_joint_map"]["fe_pairs"]:,} 对有限元杆端，'
                       f'对应 {p["tube_faces"]["fe_distinct"]:,} 对实际管件。'
                       f'直接焊最小角 {p["min_weld_angle_deg"]:.2f}°。板件宽厚比利用率 '
                       f'{wall["wall_ratio"]:.3f}，控制压杆 φ 为 {column["phi"]:.3f}，'
                       f'轴压利用率 {column["column_ratio"]:.3f}。</p>'
                       f'<p>复开时有 {regen_warnings(sw)} 份文档提示需要重建（警告 32）。'
                       f'ForceRebuild3 后特征树有 {sw["rebuild_errors"]} 个错误、'
                       f'{sw["rebuild_warnings"]} 个警告，'
                       f'仍待重建 {sum(d["needs_rebuild_after"]!=0 for d in sw["documents"])} 份。</p></article>')
        paths=[("纯车总装",sw["pure"]),("车桥场景",sw["scene"]),("STEP",v["step"]["path"]),
               ("材料库",sw["materials"]["database"])]
        block="".join(f'<small>{label}</small><code>{escape(p)}</code>' for label,p in paths)
        links=" · ".join(f'<a href="{escape(v["evidence_files"][k]["relative_path"])}">{label}</a>'
                         for k,label in [("occurrences","切料清单"),("mates_gaps","配合及间隙"),
                                         ("sw_readback","复开记录")])
        files.append(f'<article><h3>{escape(v["vehicle"])}</h3>{block}{links}</article>')
    wind="".join(wind_panel(rows[k]["physics"],NAMES[k]) for k in ("fish","custom"))
    for token,data in [("WIND",wind),("SELECTORS",",".join(selectors)),("NAV","".join(nav)),("VIEWS","".join(panels)),
                       ("FILES","".join(files)),("OVERVIEW","".join(overview)),("REVIEWS","".join(reviews))]:
        require(template.count("@@"+token+"@@")==1,"inspection template "+token)
        template=template.replace("@@"+token+"@@",data)
    return template


def gallery(rows):
    """Use only the native, pixel-verified PNGs. Link each preview to the full-size local file."""
    lines=["## 原生视口图","",
           "点击缩略图打开无损 PNG。原始文件路径、像素尺寸及 SHA-256 见证据清单。","",
           "| 视角 | M1 | C02 |","|---|---|---|"]
    for number,caption in enumerate(CAPTIONS):
        row=[f"{number+1:02d} · {caption}"]
        for key,short in (("fish","M1"),("custom","C02")):
            path=rows[key]["views"][number]["copy"]
            row.append(f"[![{short} {caption}]({path})]({path})")
        lines.append("| "+" | ".join(row)+" |")
    return lines+[""]


if __name__=="__main__":
    publish()
