"""Generate the figure index and interpretation notes from actual data and saved audits."""
import sys,statistics
from collections import Counter
from guard import OUT,AUDIT,load
from evidence import FIG,TITLE,OPJU,XLSX,BY_FIG,tables,trace_depth
from panels import GROUPS
DOC=OUT/'README_ORIGIN_FIGURES_V52.md'
def rows(k):return tables[k].rows
def read(k):return load(AUDIT/(k+'.json'))
def note():
    a=read('figure_checks')
    stats=a['summary']
    revision=read('revision_pixels')
    caps,minimum,tower,midpoint,web=[revision['cases'][k] for k in ('FAIL-01','FAIL-02','FAIL-03','WARN-01','P2-02')]
    support=tower['continuous_supports']['P02197']
    tail_rank=read('origin_project')['revision_readback']['P54R']['solid_tail_from']
    def crop(name,caption):
        return '['+caption+']('+revision['zoom_proofs'][name]['file']+')'
    delta_note=''
    if revision['prior_bundle_comparison']:
        delta_note='[返工前后差分](audit/revision_delta.json) 按 600 DPI 逐像素对照，指定区域外变化为零。图 5-2 的 PDF、PNG、SVG 与首版逐字节相同。33 张证据表中，只有 `Views` 的文件指纹和采样信息更新。'
    pr=read('print_review')
    project=read('origin_project')
    w=read('workbook')
    wl=read('workbook_layout')
    g=read('input_guard')
    assert g['before']==g['after']
    g=g['before']
    e=read('origin_exit')
    src=read('sources')
    d=src['domains']
    ink=sum(q['label_boxes_with_ink'] for q in pr['figures'].values())
    b=project['books']
    index=[]
    for code,item in zip(FIG,a['figures'],strict=True):
        svg=next(k['file'] for k in a['svg'] if k['file'].endswith(FIG[code]+'.svg'))
        links=f"[PDF]({item['pdf']}) · [PNG]({item['png']}) · [SVG]({svg})"
        x,y=item['pixels']
        u,v=item['physical_mm']
        index.append(f"| 5-{code[-1]}　{TITLE[code]} | {links} | {x} × {y} | {u:.2f} × {v:.2f} | {' '.join(GROUPS[code])} | {BY_FIG[code]} |")
    index='\n'.join(index)
    arm='\n'.join(f'| `{k}` | {name} | {n}/{m} | {100*n/m:.2f}% | {lo:.2f}% – {hi:.2f}% |' for k,name,n,m,rate,lo,hi in rows('Arms'))
    old,nb,rate,collab,_=rows('Inner')
    prev,curr=rows('Attribution')
    test,=[u for u in rows('Holm') if u[2]=='feasible' and u[6]==d['holm_feasibility']]
    blind=len(rows('Balanced'))
    mass='、'.join(f'{r[0]} {r[1]:,.0f} kg' for r in rows('FiveAxes'))
    limit=rows('GapMin')[0][7]
    avg='、'.join(f'{statistics.mean(row[j] for row in rows("Regret")):.5f}' for j in (1,2,3))
    turn=' → '.join(f'`{r[1]}` {r[3]:,.1f} kg' for r in rows('Turns'))
    point=rows('Synthesis')[0]
    buck=rows('Buckling')
    buck_rows='\n'.join(f'| {r[0]} | {r[6]:+.4f} | {r[7]:+.4f} | {r[8]:+.5f} | {r[9]:+.4f} | {r[10]:+.3f}% | {r[11]:.4f} |' for r in buck)
    screen,paired=rows('Screening')
    ctrl=rows('Factory')[2]
    hanger=rows('Factory')[-1]
    station=Counter(r[-1] for r in rows('Stations'))
    base,mesh,l,h,arch=rows('Sensitivity')
    diag=rows('Diagnostics')[0]
    fish,mix=rows('Structures')
    cable=rows('Cable')[0]
    height=[y for x,y in trace_depth]
    comp=a['targeted_checks']['55']['composite']
    counts=Counter(x['static_tool_level'] for x in read('source_preflight')['static_findings'])
    compared=sum(x.get('verified_source_digests',0) for x in g['subsets'].values())
    corrected=load(AUDIT/'layouts'/(FIG['55']+'.layout.json'))['origin']['P55A'].get('join_corrections',[])
    join='图 5-5 的等高相邻节点间，按实测等高关系恢复了原生裁切后过短的一段水平连线，两端测点位置不变。' if corrected else ''
    return f"""# V5.2 第 4–6 章论文配图

`engineering_release: false`　研究验证稿。阶段 4B 首审提出的五处问题已返工并通过自动化复验，待独立视觉官复审。

论文排版优先使用 **PDF**，位图使用同名 **{stats['dpi']} DPI PNG**。在 [Origin 2024 工程]({OPJU}) 中编辑原生数据、坐标和曲线，在 [Excel 工作簿]({XLSX}) 中核对来源、分母和公式。全套索引见 [交付清单](origin_v52_manifest.json)。

## 插图索引

| 图号与图题 | 成图 | 像素 | 尺寸（mm） | 原生图形页 | 来源编号 |
| --- | --- | --- | --- | --- | --- |
{index}

图 5-5 的主 SVG 将四幅原生 4K 视图的原色裁片内嵌在矢量排版中。另附一份[无位图的纯矢量图层](layers/{FIG['55']}_vector.svg)，保留文字、尺寸、引线和定量图。图 5-1 至 5-4 的 PDF 与 SVG 均为全矢量。

### 阶段 4B 复审入口

打开[局部复核总览](audit/build_records/intermediate_views/zoom_review.png)或[逐项像素记录](audit/revision_pixels.json)。下表读数来自已保存的 600 DPI PNG，另用 PDFium 将 PDF 独立渲染至相同尺寸，重复全部五项检查。局部证据按整数倍最近邻放大，已逐像素回读。{delta_note}

| 位置 | 复验结果 | 放大图 |
| --- | --- | --- |
| 5-1 (a)、(b) | 纵轴下界 {caps['axis'][0]}%，主刻度从零起，柱底仍为零。自由提案 Wilson 95% 区间为 0%–{caps['ci_percent'][1]:.4f}%。下端帽至底框、内刻度分别有 {caps['clear_rows_frame']}、{caps['clear_rows_tick']} 行纯白。协同改善标签使用 {caps['label_71_43_color']}。 | {crop('01_Wilson_0','零值端帽')} · {crop('01b_PI_GP','协同改善')} |
| 5-4 (a2) | V5-N05 的 {minimum['rank']} 个位次逐项回读。第 {int(tail_rank)} 位起沿实测点连续连线，最低值 {minimum['ratio']:.10f} 标为 min = {minimum['ratio']:.4f}。实心点内检出 {minimum['disk_exact_green_pixels']:,} 个精确青绿色像素。 | {crop('02_N05_terminal','终点及折减线')} |
| 5-5 (a) | P02197 和 P02198 在源图各连续 {support['source_rows']} 行，映射至成图各覆盖 {support['distinct_printed_rows']} 个不同像素行，纯白断空 {tower['all_white_gap_rows']} 行。P02201 与两根立杆四邻接连通。 | {crop('03a_B08_source','源图')} · {crop('03b_B08_print','成图')} |
| 5-3 (a2) | N03 共享数值 {midpoint['value']:.4f} 位于规则方点和固定算法三角点的水平中点。矢量中心误差 {midpoint['layout_midpoint_error_pt']:g} pt，字符墨迹中心误差 {midpoint['ink_midpoint_error_px']:g} px。 | {crop('04_N03_shared','共同标注')} |
| 5-5 (b) | Warren、双 X、Warren 依实景定位。双 X 短括号按 {'、'.join(web['post_ids'])} 的原生投影对齐。标注和线段在原图上四周至少留白 {web['underlying_white_padding_at_least_pt']:.2f} pt，构件及文字碰撞均为零。 | {crop('05_B07_web','腹杆分区')} |

原生图形页 `P54R` 将虚线与末段实线放在两个可编辑序列中。两段只共用第 {int(tail_rank)} 位连接点，另用独立散点标记第 {minimum['rank']} 位，统计时每个位次只计一次。逐点折减线保持 {minimum['conservative_factor']:.3f}，在实心点周围断开留白。折减线、最低值和二者的文字分别检查。

B08 正立面读取自当前渲染索引。`SS` 对应的封存证据记载 {tower['tiles']} 块原生图像和 {tower['scale_per_axis']}×{tower['scale_per_axis']} 全幅面积采样。二次排版直接裁取解析后的 4K 图片，核对 PDF 与 SVG 解码像素。源文件 SHA-256 为 `{tower['source_sha256']}`，裁片 RGB 的 SHA-256 为 `{tower['photo_crop_rgb_sha256']}`。`Z` 是 B07 构件清单，仅用其几何数据定位腹杆。

### 编辑和追溯

- **Origin**　`Evidence` 下有 {len(b['Evidence'])} 张数据表，`PlotData` 下有 {len(b['PlotData'])} 张一一对应的绘图表。{len(project['graphs'])} 个原生图形页共 {project['layer_count']} 层、{project['native_plot_count']} 条绘图序列，含置信区间、留白和参考线。修改绘图坐标应进入同名的 `PlotData` 表。`Evidence`、绘图表和 XLSX 分别保存生成时的数值，跨文件不会自动联动。整版组合、中文排字和视图标注在矢量文件中编辑。
- **工作簿**　{len(w['sheets'])} 张表包含“索引”“来源”和 {len(tables)} 张原始或派生数据表，共 {sum(w['table_rows'].values())} 行数据。单击索引中的表名可跳转，列头带单位。蓝色数字对应 {w['formulas']:,} 个公式，空白代表未记录、未入选或不适用，实际零值保留。打开时重算。
- **输入**　[来源登记](audit/sources.json) 逐一列出 {len(src['sources'])} 份输入的仓库相对路径、字节数、SHA-256、图号和表名。图 5-1 的旧版对照取自 `evolution15_v51`，本版记录来自 `v52_live`、`v52_native_cae` 和 `v52_native_cad`。本次只读既有求解和渲染记录，未启动求解器或三维建模程序。

## 各图的读法与证据边界

### 图 5-1　同桥配对、接收判据与归因

同一批 {d['full_bridges']} 座桥共 {d['paired_trials']} 条分组记录。`Paired` 保留逐桥数据，`Arms` 由原始成功数复核 Wilson 95% 区间。单组区间描述可行率，组间推断使用配对检验。

| 方法编号 | 图中简称 | 可行桥 | 比例 | Wilson 95% 区间 |
| --- | --- | --- | --- | --- |
{arm}

`Holm` 收录 {d['holm_planned']} 项探索性比较，其中 {d['holm_testable']} 项有可检验记录。协同组对自由提案组的可行性比较，原始 p = {test[5]:.9f}，Holm 校正后 p = {test[6]:.9f}，图中取 {test[6]:.3f}。此比较不能支持协同组优于强规则。

**内环分母不同。** `InnerLog` 中，旧版在线因果组 {sum(r[0]=='V5.1' for r in rows('InnerLog'))} 次实评有 {old[3]} 次过门槛，其中 {old[2]} 次相对父方案增重。{d['old_increase_parent_confirmed']} 次有下一槽承接记录，另 {d['old_terminal_increases']} 次处于末槽。旧档没有逐笔接收字段，图中以“旧版增重”标示，不能把 {old[2]}/{old[3]} 当作已证实的最终接收率。新版两组共 {rate[3]} 次实评，无收益接收 {nb[2]} 笔，合格且五维效用严格改善 {rate[2]}/{rate[3]}（{rate[4]:.2f}%），其中协同组 {collab[2]}/{collab[3]}（{collab[4]:.2f}%）。

`Attribution` 中，旧版与新版分别完成 {prev[1]}、{curr[1]} 座桥。直接反事实由 {prev[5]}/{prev[7]}（{prev[8]:.2f}%）升至 {curr[5]}/{curr[7]}（{curr[8]:.2f}%），增加 {curr[8]-prev[8]:.2f} 个百分点。其余条件加性估计由 {prev[9]:.2f}% 变为 {curr[9]:.2f}%。直接项包括单动作、可用的单动作对照和留一实测，构成变化不代表所有效应都已单独辨识。

### 图 5-2　未见桥的效用与净距

- `Balanced` 覆盖 {blind} 座未见桥。固定规则 {d['blind_rule']}/{blind} 可行，均衡协同 {d['blind_pass']}/{blind} 可行。效用越小越好，双方均可行的 {d['blind_paired']} 座桥中，协同组胜出 {d['blind_wins']} 座。`V52-BLIND03` 的均衡方案未通过竖向频响，`V52-BLIND05` 未通过轨道与支座约束。缺失效用留空。
- `FiveAxes` 按同桥固定规则归一为 100。{mass}。前三轴为质量、`cost_rmb` 采购运输费用和 `fab_hours` 制造维保工时，越小越好。档案没有独立的全寿命成本轴。后两轴为安全储备和受载净距下界，越大越好。原始效用使用净空储备，受载下界在选择后复核，图中指数不回填效用。`IntentScores` 中三套可行协同方案按各自意图权重均未胜过固定规则。
- `GapMin` 展示 {d['gap_envelopes']} 套含障碍入选方案各自跨 {d['gap_load_ids_per_envelope']} 静载工况的最小下界，最小值 {d['minimum_mm']:.2f} mm，超过 {limit:g} mm 限值 {d['minimum_mm']-limit:.2f} mm。`LoadIDs` 逐项核对工况编号，`Obstacles` 记录 {len(rows('Obstacles'))} 个障碍控制项。原档保留包络和控制工况，没有逐工况净距序列，散点统计单位为方案。

### 图 5-3　共同前沿和业主偏好反转

`Front` 将三组 {d['common_front_csv_rows']} 条前沿记录按场景和候选归并为 {d['distinct_front_members']} 个成员。N03 的 {sum(x[0]==point[0] for x in rows('Front'))} 个成员按五目标确定，图中只投影屈曲系数与工时。菜单外候选采用 `{point[2]}` 空间斜撑，截面 {point[3]} mm，经 {point[4]} 个状态实评，进入 {point[5]} 组共同前沿，获选 {point[6]} 次。开放协商选中 `base`，其余两组选中 `warren`。`Regret` 只对 N01–N06 比较，规则加权、固定 NSGA-II 和开放协商的平均标量遗憾分别为 {avg}。

`Turns` 记录 N06 的 {turn}。第二轮改为减重，候选增重 {rows('Turns')[1][-1]:.2f}% 被拦截，第三轮复选后相对首轮减重 {abs(d['n06_change_pct']):.2f}%。`Boundary` 中 N07 因违规放宽要求直接否决，模型调用和物理评价均为零。N08 评价 {rows('Boundary')[1][2]} 个候选后未推荐，状态为 `{d['n08']}`。

### 图 5-4　屈曲归因与局部模型

`Buckling` 以各车 Python 最小屈曲根为分母。下表前四项为百分点，末项 MAC 仅对应控制态首阶振型。支座项保留符号和小数，未按零处理。

| 车辆 | 同参梁净差 | 默认剪切 | 支座离散 | 泊松比 | 总偏差 | MAC |
| --- | --- | --- | --- | --- | --- | --- |
{buck_rows}

同参梁净差合并线性梁残差和插值影响，仍有未分离的梁算子差异。`PairedRoots` 保留原状态编号，作图时在各车内按比值降序排列。`Screening` 在本轮及历史原生根中取低值，按车包络下截为 {screen[3]:.3f}，按 {paired[1]} 个配对状态下截为 {paired[3]:.3f}。仅适用于两车样本内筛查，不能外推为通用安全系数。

- `Stations` 中 {d['prying_stations']} 站均为 `NLGEOM,ON`，原生验证阶段复用 {station['V5-3A']} 站并复算 {station['V5.2-3A']} 站。各站撬力系数均取下限 {rows('Stations')[0][4]:.1f}，原始比值单列。`BoltGroups` 的全车 {d['factory_groups']} 组中由 {ctrl[-1]} 主控，利用率 {ctrl[4]:.4f}，该组在上述站点之外。
- `Factory` 的 {d['factory_checks_passed']}/{len(rows('Factory'))} 项计算规则均无条件通过，范围不含实物验收。吊挂项只给出抗拔安全系数要求值与实算值之比 {hanger[2]:g}/{hanger[3]:.6f} = {hanger[4]:.4f}，原档未提供吊挂综合利用率。
- `Sensitivity` 中 {base[-2]}/{base[-1]} 在 {base[3]/1000:g} kN 基准预紧力下，加密 {mesh[2]:g} 倍使预紧步相对矩差降低 {abs(mesh[9]):.2f}%，角点峰值升高 {mesh[10]:.2f}%，尚未证明应力收敛。预紧力减、增 10% 时矩差分别变化 {l[9]:+.2f}% 和 {h[9]:+.2f}%，峰值分别变化 {l[10]:+.3f}% 和 {h[10]:+.3f}%。`Diagnostics` 记录统一样本中 {diag[3]}/{diag[1]} 条路径的预紧步矩差超过 {diag[2]:g} 诊断线。

### 图 5-5　实景、截面高度与障碍净距

- `{fish[0]}` 跨度 {fish[3]:.2f} m，`Depth` 用两侧弦杆轴线坐标复核外段由 {min(height):.0f} mm 增高至 {max(height):.0f} mm。原生屈曲根 λ₁ = {fish[5]:.3f}，该车行走筛选线为 {fish[7]:.2f} Hz，原生筛查 {fish[8]}/{fish[9]} 通过。结果来自 {fish[1]} 的 {fish[2]} 兼容图。`MaterialGate` 记录 V5.2 主提案的 {d['material_deferred']} 受材料门禁暂缓，未作原生执行。
- `{mix[0]}` 跨度 {mix[3]:.2f} m，腹杆为 `{mix[4]}`。两车的车体相关 OCCT 干涉体积均为 {mix[10]:.1f} mm³。该车行走基频 **{mix[6]:.4f} Hz < {mix[7]:.2f} Hz**，原生筛查 {mix[8]}/{mix[9]} 通过，仅作几何复核。
- `Cable` 中 {cable[2]} 控制给定车位的电缆槽净距。{cable[-1]} 工况保守下界为 {cable[3]:.2f} − {cable[4]:.2f} = **{cable[5]:.2f} mm**，高于 {cable[6]:g} mm 限值。变形见证距离 {cable[8]:.2f} mm 单列。复核范围不含行走扫掠。`Witness` 的三维见证点依照 `Views` 的相机参数投影，图中箭头沿投影方向绘制，端点可能受遮挡，不能用屏幕水平像素直接量取静距。

## 排版、实测与复验

**印刷路径**　沿用已封存 V5 的原生矢量提取流程。先建立 Origin 图形，在同一实例内保存、只读重开并导出。按原生图框变换数据路径，统一为 {next(iter(a['figures'][0]['frames'].values()))['width_pt']:.2f} pt 封闭黑框、四边向内主刻度。绕开原生中文导出的上划线，按最终尺寸重排可选文字，嵌入 SimSun、Times New Roman 和 STIXGeneral 字形子集。小于一磅的细柱按原始轴坐标恢复高度。{join}

**颜色与实景**　数据和标注使用 {'、'.join(a['palette']['series_palette'])}，轴框和常规文字用纯黑，纸面和局部留白用纯白。灰度下辅以形状、线型或文字区分。四幅原生图像仅裁去外围区域，色板审计单独保留照片像素及抗锯齿。逐幅核对原图和 PDF、SVG 内嵌裁片的 RGB，最低有效分辨率 {comp['minimum_effective_ppi']:.2f} ppi。

| 复查内容 | 实测结果与凭据 |
| --- | --- |
| Origin 2024 | [只读重开记录](audit/origin_project.json) 核对 {project['nonempty_evidence_cells_read_back']:,} 个非空数据单元、{project['native_plot_coordinates_read_back']:,} 个绘图坐标值和 {project['native_color_codes_checked']} 个颜色码。差异 {project['evidence_mismatches']} 项。 |
| 工作簿 | [回读和独立复算](audit/workbook.json) 覆盖 {w['source_cells']:,} 个源数据单元，含空值与输入扰动复验。[版式检查](audit/workbook_layout.json) 按 Windows 字体和已保存的行高列宽检查 {wl['cell_count']:,} 个有内容单元与 {wl['internal_links']} 个内部链接，溢出标记 {len(wl['overflow_flags'])} 个。未启动 Excel。 |
| 成图 | [成品检查](audit/figure_checks.json) 对 {stats['pdf_png_pairs']} 对 PDF/PNG 和 {stats['svg']} 份 SVG 检查字形、颜色、边界、图例和图面数据。{stats['main_glyphs']:,} 个字符，字号 {stats['minimum_font_pt']:.2f}–{stats['maximum_font_pt']:.2f} pt，最近文字距纸边 {stats['minimum_page_clearance_pt']:.3f} pt。碰撞 {stats['collisions']}、裁切 {stats['clipping']}、系列越色 {stats['palette_violations']}。 |
| 几何 | {stats['main_plot_frames']} 个图框，{stats['axes_sides']} 条轴边，{stats['interior_major_ticks']} 个朝内主刻度。{stats['aligned_groups']} 项对齐比较，最大共边或面板标号误差 {stats['maximum_shared_edge_or_anchor_error_pt']:.2f} pt，容差 1.5 pt。最小符号间隔 {stats['minimum_symbol_gap_pt']:.3f} pt，原生锚点或区间最大误差 {stats['max_anchor_error_pt']:.4f} pt。 |
| 灰度 | [独立 PDFium 复核](audit/print_review.json) 将 PDF 以 300 DPI 灰度重绘，与 PNG 缩印双向比较。{ink} 个标签区域均检出墨迹。灰度复核不代替印刷打样。 |
| 工具适用性 | [静态源码预检](audit/source_preflight.json) 保留 {counts['FAIL']} 个 FAIL 和 {counts['WARN']} 个 WARN。该工具寻找 Matplotlib 的字体、可编辑文本配置和 TIFF 等静态标记。此处由 Origin 与矢量排版器出图，判据取自成品的字体嵌入、可选文本、实际字号、物理尺寸及 PNG 分辨率。 |
| 进程 | [退出记录](audit/origin_exit.json) 记录单一私有进程，`op.exit()` 已返回，退出后新增活跃 Origin 进程 {len(e['new_active_pids'])}。 |
| 写入边界 | [输入保护](audit/input_guard.json) 记录 {g['sealed']['files']:,} 个封存区文件、{g['repository_locks']['files']} 个锁文件和 {g['ledgers']['files']} 份账本类文件前后指纹相同，另查 {compared:,} 条输入摘要。扫描不跟随目录重解析点。[交付审计](audit/delivery.json) 核验厂商标识、本机路径、工作簿内部 XML 和进程。 |

### 审计附件与定稿的区别

[过程文件登记](audit/build_records.json) 列出保留的 {read('build_records')['count']} 份复核材料。`audit/build_records/native` 的 {read('build_records')['native_pairs']} 对原生 PDF/PNG 用于复查轴框、色码和测点，可见原生导出阶段的文字排版。`preview`、`grayscale` 为缩览和灰度复核图，`sheet_views` 为字体测量预览，`intermediate_views` 保存本轮局部巡检和总览，`inputs` 保存版面和工作簿检查输入。`snapshots` 中工程备份与交付工程哈希相同，工作簿备份对应填入公式缓存前的版本。[缩览图压缩核验](audit/review_png.json) 记录 {read('review_png')['count']} 张本地审计缩览图的无损重压缩，解压扫描线和 RGB 像素均保持一致。审计附件仅供追溯，论文请使用上方插图索引中的文件。

### 只读命令

在本目录用 Python 3.12 执行。快速模式逐字节核对 [SHA256SUMS_LF](SHA256SUMS_LF)，清单覆盖除自身外的全部文件。完整模式需在原仓库和原字体环境下运行，还会读取既有输入、原生导出图页及版面记录，复查各成品和七份局部像素证据。两项均不启动 Origin，不重写交付物。

```powershell
python -B -X utf8 scripts/rebuild.py --hash
python -B -X utf8 scripts/rebuild.py --verify
```

**重建范围**　仅在同一基线的独立副本中，保留本目录下的 `scripts` 子目录作为起点。`rebuild.py --build` 遇到现有交付物会停止。入口固定项目盘缓存和临时目录，按 `uv run --with originpro --with openpyxl --with pandas --with numpy` 单路建立 Origin 2024 工程，随后退出并查进程。成图与复核依赖本机字体、PyMuPDF、FontTools、Pillow、NumPy、PDFium 和本地 `nature-figure` 检查脚本。版本记录见[交付审计](audit/delivery.json)。本次基线为 `{g['head'][:7]}`。
"""
if __name__=='__main__':
    body=note().encode('utf8')
    if sys.argv[1:]==['--verify']:
        assert DOC.read_bytes()==body
    elif sys.argv[1:]==['--write']:
        assert not (OUT/'SHA256SUMS_LF').exists()
        DOC.write_bytes(body)
    else:raise SystemExit('Choose --write or --verify.')
    print(DOC.name,len(body),'bytes')
