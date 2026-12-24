"""Chinese engineering record generated from the sealed analysis objects."""


def report(data):
    fleet=data["vehicles"]
    rows=data["global_batches"]
    tags=["16.41","23.5","34 名义","34 MPP","42.6"]
    c=data["comparison"]
    def fmt(values,digits=3):
        return " / ".join(f"{x:.{digits}f}" for x in values)
    lines=[
        "# 升级第一步｜四种桥宽的同源整车结构复核","",
        "**研究判据通过，engineering_release = false。** 四台名义车及 34 m 组合角点均通过本次约定的整车门槛。"
        "34 m 右门架根部加强后，计入左右端塔满载的 200 万次 Z14 筛查系数为 "
        f"**{c['fatigue'][1]['Z14']:.4f}**，高于 1.0，低于目标 1.15。16.41 m 工作抗倾覆系数接近 1.50。"
        "这两处余量小，实际焊缝等级、风压分布及载荷谱须优先复核。禁止直接作为载人、制造或现场放行依据。","",
        "![四桥总布置](fig_mfg_cad_v2_4spans_profiles.png)","",
        "## 1　从设计记录到制造与分析","",
        "四份既有简报按原始解析回执回放。VehicleDesign 生成零件指令，OCCT 导出 AP214 后重新导入，按实体体积、材料和重心编制清单。"
        "分析器沿清单中的真实切口建立轴线和偏心刚臂。快速解和原生解共用节点、截面、附属质量账和 15 组载荷。"
        "设计、STEP、JSON、CSV、求解图、输入文件和结果分别校验 SHA-256。四台名义车不含轨道和桥体参考件。","",
        "|桥宽 m|轨数与门架|下弦低于走道 mm|根 / 中 / 外弦 RHS，mm|可行 / 试算|质量 kg|交付文件|",
        "|---|---|---:|---|---:|---:|---|"]
    for name,item in fleet.items():
        v=item["design"]
        sections=" / ".join("×".join(map(str,v[z+"_chord"])) for z in ("root","mid","outer"))
        lines.append(f"|{v['fields']['span_mm']/1000:g}|{v['rails']} 轨，{'A 形' if v['portal_style']=='a_frame' else '直立'}|"
            f"{v['truss_depth_mm']-1200}|{sections}|{item['counts'][1]} / {item['counts'][0]}|{item['kg']:.3f}|"
            f"[STEP](cad_step/{name}.step) · [清单](bom/{name}.csv) · [实体](bom/{name}.json)|")
    lines+=["","各车采用 Q355B。型材选用项目整数毫米规格，切割长度、斜切角和异形板轮廓保留实数。"
        "走道标高 −2250 mm，上弦轴线 −1050 mm。每车采用等桁高，不同区段改变弦杆截面。"
        "16.41 m 设走道下横向交叉撑，23.5 m 采用斜腿及 YZ 腋板，34 m 和 42.6 m 仅在端部平段布置底面交叉撑。"
        "四车开顶，车桥和内部交体积均为 0 mm³，车体各一个接触连通分量。几何接触允许线接触。"
        "塔侧距 400 mm，钩隙 6 mm，导向叉间隙至少 12 mm，最长运输模块不超过 12.5 m。"
        "34 m 两塔分别为 2.0 和 3.8 m，右塔有五条笼带。门架下静态净高 1805 mm，动态通行需复核。","",
        "搜索采用分桥有限候选和加权目标，包含质量、悬臂挠度利用率、应力，34 m 另计根部壁厚储备，沿海车限定 A 形门架，直立门架仅作对照。"
        "由二阶频率对根弦壁厚的导数选择相邻规格，再按反力、轮压、名义应力、挠度和频带筛选。"
        "候选阶段用净截面和包围盒近似质量分布，最终逐车以导入实体重新计算。该搜索未证明全局最优。"
        "23.5 m 每轨在 Z = ±650 mm 各设一对 RHS 100×80×6 斜腿。腿脚距轨中 390 mm，腿顶距轨中 70 mm，"
        "沿 X 内收 320 mm，升高 539 mm，与竖向夹角 30.70°。H160 下设 300×16×80 mm 承托板，腋板随腿倾斜。"
        "承托板作为附属质量，刚臂传力，局部弯曲和焊缝需另验。坡段底撑改布在交替跨。快算按 H 梁翼缘和腹板分别估算两向剪切面积。","",
        f"23.5 m 和 42.6 m 各采用一层实体配重，取消整套托盘后，前者工作抗倾覆系数为 {fleet['mfg_23_5m_coastal']['untrimmed_k']:.3f}，后者最小轨反力为 5.232 kN。"
        "双纵梁落在下横梁和托梁上。未用虚拟质量补齐系列顺序。四轨、CHS 和混合材料分支另有建模测试，未作同级原生实车验证。","",
        "## 2　研究载荷与边界","",
        "X 横桥向，Y 向上，Z 顺桥向。LC1 仅自重。LC2L/R 将 50% 载荷分配在外轨距中央一半范围，另 50% 由对应端塔四点承担。"
        "LC3 的跨中、左、右份额为 50%、25%、25%，LC4 沿两片主桁再按 80% 和 20% 分配。"
        "LC5 为空载 800 Pa 风暴。LC6L/R 将全部额载等分到一侧 P16 四个支承，合力通过平台中心。"
        "除 LC1 外均取正负风和同向横坡。横桥向风合力按 1.3qA 近似，A 及竖向压力中心由各件 YZ 包围投影并集的面积与一阶矩计算。"
        "端塔框架等效承接风力和力矩。未计流场、孔隙和遮挡变化，压力中心邻近轨面时抗倾覆比值对假设特别敏感。","",
        "每轨两处均衡支点约束 UX、UY，首支点另约束 UZ。水平反力折算到轨面。每组四轮的最大支点反力按 1.15/4 换算轮压。"
        "抗倾覆按两外轨取矩，重心合力计自重。逐轨接触下限取 6 kN 和平均轨反力的 8% 中较大者。"
        "按臂长/250、相邻轨距/400 分别核对整段最大竖向位移。预应力模态及屈曲采用 LC3 正向静力状态，单独对照预加载位移。"
        "MPP 按既有角点定义将管壁及 H 板厚减 0.3 mm，铺面组、踏步、格栅附属质量与额载增加 5%。"
        "角点沿用名义几何外廓，质量随偏差变化，未经概率可靠度寻优。","",
        "参照[GB/T 3811—2008](https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno=4F6CEE797EBFF2A3E3B96DC198AE18DA)"
        "和[JT/T 1430—2022](https://std.samr.gov.cn/hb/search/stdHBDetailedCNF?id=E3D422193A516ACDE05397BE0A0A1120)。"
        "本表限值来自任务约定。项目知识块另列钢桁架额载跨中 L/800、悬臂 L′/400。本次未作条文逐项审定。"
        "载荷分配参考 _step2b_loads.py，未照搬其制动、局部踏载等全部工况。","",
        "## 3　ANSYS 18.0 整车读回","",
        "五批均为 BEAM188 与 MASS21，原生 .rst 提取梁端轴向及双向弯曲最不利组合、位移、反力和特征值。"
        "表中臂、跨两列为最大位移与本次限值之比。","",
        "|车型 m|质量 kg|应力 MPa|355/应力|端部 / 中部 mm|臂 / 跨利用率|λ₁|力残差 N|",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for tag,row in zip(tags,rows):
        r=row["native"]
        lines.append(f"|{tag}|{r['mass_kg']:.2f}|{r['stress_mpa']:.3f}|{355/r['stress_mpa']:.2f}|"
            f"{r['tip_mm']:.3f} / {r['mid_mm']:.3f}|{r['tip_ratio']:.3f} / {r['mid_ratio']:.3f}|"
            f"{min(r['lambda_cr']):.3f}|{r['max_force_n']:.3g}|")
    lines+=["","|车型 m|最小轨反力 kN|最大轮压 / 限值 kN|工作 K|风暴 K|f₁ / f₂ Hz|带内阶次、频率、最大参与率|",
            "|---|---:|---:|---:|---:|---:|---|"]
    for tag,row in zip(tags,rows):
        r=row["native"]
        work,storm=[min(x["k_ot"] for x in r["cases"] if x["case"].startswith("LC5")==flag) for flag in (False,True)]
        band="，".join(f"第 {i} 阶，{r['frequencies_hz'][i-1]:.4f} Hz，{max(r['empf_pct'][i-1]):.3f}%" for i in r["in_band"])
        lines.append(f"|{tag}|{r['min_rail_kn']:.3f}|{r['wheel_n']/1000:.3f} / {r['wheel_limit_kn']}|"
                     f"{work:.4f}|{storm:.3f}|{fmt(r['frequencies_hz'][:2],4)}|{band or '无'}|")
    lines+=["","按第 1 阶和任一平动方向有效质量达到 10% 的各阶筛查闭区间 1.5–3.0 Hz。"
        "原生 .out 读取三个方向相对总质量的比值，逐阶核对 .rst 的前 12 阶频率。"
        "四个带内次模态的位移峰值都在右塔。按质量账分配至节点，振幅超过各阶峰值一半的质量占比依次为 "
        +fmt([s["mass_above_half_amplitude_pct"] for row in rows for s in row["localization"]],2)+"%。"
        "该诊断说明高振幅区域集中，不代表其余位置静止，也不能代替步行激励加速度和舒适性试验。","",
        "## 4　34 m 右门架局部壳模型","",
        "![构造](fig_mfg_cad_v2_flagship34_details.png)","",
        "右轨负 Z 桁交点为 (6600, −1050, −650) mm。弦杆左右各 330 mm、柱上方 255 mm 处取名义车 15 组六自由度原生位移，"
        "切边位移按 u + θ × r 传递并回读。两种构造共用该边界，比较的是同一外部运动下的局部响应。"
        "基线保留 16 mm 根弦壁厚，取消隔板和补板。加强构造含两片 12 mm 内隔板、两块侧板和一块顶板，"
        "补板厚 12 mm、长 540 mm、端部 1∶3 削薄。全局按等体积偏心梁计补板刚度，隔板计质量。"
        "局部按共享节点和带偏置的变厚壳表示连续组合，未模拟焊脚、缺陷、滑移和切边外局部体力。","",
        "**车间焊接可达性（CSV 的 shop_callout 栏）**　RHS 180×80×16 净腔仅 148×48 mm，禁止从管端深处盲焊。"
        "拟在封端前用工装从开口端将两片 PL12 隔板送至轨中 ±50 mm，利用两侧管壁预制槽孔从外部施焊，"
        "检验定位、熔合及变形后再覆盖侧板和顶板。槽孔尺寸、净截面、热影响区、传力和疲劳需经工艺评定和开槽模型复核。"
        "STEP 与 SHELL181 保留理想连续连接，未建槽孔和焊缝。下列系数不能用于放行槽焊细节。","",
        "|构造|网格 mm|SHELL181 数|热点 MPa|原始峰值 MPa|纵向范围 MPa|K3 / K4 / Z14|",
        "|---|---:|---:|---:|---:|---:|---:|"]
    for label,pair in zip(("无加强","加强"),data["shells"]):
        for entry in pair:
            r=entry["result"]
            sf=fmt([r["fatigue"][k]["safety_factor"] for k in ("K3","K4","Z14")],4)
            lines.append(f"|{label}|{r['h']}|{r['shell181']}|{r['hotspot_mpa']:.3f}|{r['raw_peak_mpa']:.3f}|"
                         f"{r['fatigue']['delta_mpa']:.3f}|{sf}|")
    lines+=["",f"细网格热点降低 **{c['hotspot_reduction_pct']:.3f}%**，每节点增加 {c['added_kg_joint']:.6f} kg，"
        f"四处合计 {c['added_kg_vehicle']:.6f} kg。基线与加强热点粗细差分别为 {fmt(c['convergence_pct'],4)}%。"
        "收敛判据仅针对外推热点。两侧焊趾各七条路径，在距柱外缘 0.4t、1.0t 处取双面应力张量，线性外推后求等效应力。"
        "疲劳按同侧同点有符号纵向应力范围计算，包含 LC1、LC2、LC3、LC4、LC6，排除驻车风暴。"
        "K3、K4 采用项目 p16_submodel_verify 实现，Z14 按 36 MPa 参考范围。未确认实物焊接类别和现场循环谱。"
        f"若仅计 LC1–LC4，细网格加强节点 K3 / K4 / Z14 为 {fmt(c['routine_lc1_4'].values(),4)}。","",
        "保留了首轮仅将补板折算为附属质量的试算，其加强细网格 Z14 约 0.713。"
        "最终模型以补板等体积偏心梁与弦杆在中心和两端共同变形，移除对应集中质量后重算名义车、角点及四组子模型。"
        "结论对组合刚度敏感，需验证焊接传力能否实现这一假设。","",
        "## 5　快速解与原生值偏差","",
        "相对误差为 100 × (快速解 / 原生值 − 1)，单位 %。快速解按三维剪切柔性梁、刚臂和集中质量求解，无预应力。","",
        "|车型 m|应力|端部|中部|f₁|f₂|轮压|","|---|---:|---:|---:|---:|---:|---:|"]
    for tag,a in zip(tags,data["gp"]["anchors"]):
        lines.append("|"+tag+"|"+"|".join(f"{x:+.4f}" for x in a["signed_relative_pct"])+"|")
    fd=max(max(x["relative"]) for x in rows[2]["sensitivity"].values())
    lines+=["","五个同源锚点使用 Matérn 3/2 对数残差模型。按表头顺序，名义 95% 留一区间的实际覆盖率为 "
            +fmt(100*data["gp"]["loo"]["coverage95"],0)+"%。每折仅四个训练点，名义与角点相关，不能据此承诺新桥覆盖率。"
            "逐阶配对未做模态跟踪。","",
            f"34 m 名义车以根弦壁厚和下弦深度为连续扰动量。Fox–Kapoor 频率导数和静力伴随导数与中心差分对照的最大相对误差为 {fd:.3g}。"
            "单元算子用复步求导，固定连接拓扑、集中设备账和控制分支，校核前三阶、竖向位移、轮压及应力。该导数不跨越规格切换。","",
            "## 6　软件与复核边界","",
            f"九个正式批次均为 ANSYS 18.0，0 错误、0 警告。归档回执共 {data['archived']} 个大文件，WLB 待处理 {data['pending']}。"
            "原生计算及回读路径记录在[封印证据](deep_span_unified_step1_evidence.json)。复核命令为 "
            "`python -B -X utf8 -m IntelligentDesignEngine.deep_span.unified.run_step1_verify --offline`，"
            "需保留 E 盘原运行目录及 WLB 归档。附加 `--full-readback` 可逐单元重新提取结果。","",
            "Origin 只读探测约 5 秒。`E:/Origin2024/Origin2024SR1/Origin64.exe` 存在，虚拟环境可导入 win32com.client，"
            f"pywin32 {data['origin']['pywin32']}，未安装 originpro 和 CadQuery。Origin.ApplicationSI、Origin.Application 已注册，"
            "第三步可优先测试前者。未启动 Origin、未验证许可证或实际出图。","",
            "隔离构建 0 警告、0 错误。SolidWorks 互操作引用来自正式目录同版本依赖，RagEntryChecks 使用正式参数脚本路径和按清单匹配换行的知识包副本，77 项通过。"
            "P1–P4 串联离线封印及 49 项测试通过。归档入口清单测试仍报告受保护目录中的 run_step1_pigp_v4.py 未列入既有清单。"
            "本轮未改该脚本或测试。","",
            "AP214 由离线 OCCT 回读，未操作 SolidWorks 2018。未验证驱动、制动、轮轨非线性、拼接滑移、焊接施工质量或实车样机。"
            "新交付物替换旧制造文件后，历史 Stage A 的制造哈希应与独立备份 v21_original 比对。",""]
    return "\n".join(lines)
