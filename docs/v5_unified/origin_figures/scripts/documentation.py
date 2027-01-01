"""Make the paper captions, source map and detailed Markdown tables from the same sealed observations."""
from pathlib import Path
from statistics import fmean
from collections import Counter
import json
from evidence import *
from panels import PAGES,frequency,walk_label,walk_err,B01_SHIFT

load=lambda p:json.loads(p.read_text('utf-8'))
q=load(OUT/'audit/figure_checks.json')
qa=q['summary']
ref={k:q['targeted_checks'][v] for k,v in FIG.items() if v in q['targeted_checks']}
x=load(OUT/'audit/workbook.json')
g=load(OUT/'audit/origin_project.json')
items=[]
def para(body):
    items.append(str(body).strip()+'\n')

def val(v):
    if v is None or v=='':return '—'
    if isinstance(v,bool):return '是' if v else '否'
    if isinstance(v,float):
        if 0<abs(v)<.00001:return f'{v:.6e}'
        return f'{v:.9f}'.rstrip('0').rstrip('.')
    return str(v).replace('\r','').replace('\n',' ').replace('|','&#124;').replace('<','&lt;').replace('>','&gt;')

def grid(headers,rows,numeric=()):
    if isinstance(headers,str):headers=headers.split('|')
    rows=list(rows)
    line=lambda seq:'| '+' | '.join(seq)+' |'
    body=[line(headers),line(['---:' if i in numeric else '---' for i in range(len(headers))])]
    for r in rows:
        assert len(r)==len(headers),(r,headers)
        body.append(line([val(v) for v in r]))
    para('\n'.join(body))
def direct(name,idx=None):
    t=tables[name]
    ix=list(range(len(t.headers))) if idx is None else idx
    nums=[j for j,k in enumerate(ix) if any(type(row[k]) in (int,float) for row in t.rows)]
    grid([t.headers[i] for i in ix],[[r[i] for i in ix] for r in t.rows],nums)
def head(title):para('### '+title)
def code(s):return '`'+s+'`'
def link(path,txt=None):return f'[{txt or path}]({path})'
def figlinks(k):
    return ' · '.join(link(('vectors/' if ext=='svg' and k not in ('50','55') else '')+FIG[k]+'.'+ext,ext.upper()) for ext in ('pdf','png','svg'))
def ratio(r):return f'{r[2]}/{r[3]}'
def combo(r):return f'{ratio(r)}（{r[4]:.2f}%）'
def ci(r):return f'{r[5]:.2f}–{r[6]:.2f}'
def title(k):return '图 '+k[0]+'-'+k[1]+'　'+TITLE[k]
def textmeta(k,desc):para(f"**{title(k)}**  \n{desc}  \n{figlinks(k)}　数据表来源 {BY_FIG[k]}")

para('# 第 4–6 章论文插图与逐项数据')
para('`engineering_release: false`　研究验证稿。实验统计、静态装配和数值复核的适用范围分别列明。')
para(f"使用 {link(OPJU,'Origin 2024 可编辑工程')} 查看原生坐标、图层和曲线，使用 {link(XLSX,'Excel 源数据')} 筛选、复算和定位原始文件。排版优先插入 PDF，需位图时用同名 600 DPI PNG。八张总图均有可编辑 SVG，六张定量图位于 `vectors` 子目录。独立图和局部放大图的 PDF、PNG、SVG 均在 `panels`。文末附核验方法和文件完整性清单。")
para('## 插图索引')
grid('图号及完整图题|插图|像素（宽 × 高）|尺寸（mm）|来源编号',
     [[title(k),figlinks(k),' × '.join(map(str,row['pixels'])),' × '.join(f'{a:.2f}' for a in row['physical_mm']),
       BY_FIG[k]+(' + IMG1–5' if k=='55' else ' + P.grammar' if k=='50' else '')]
       for k,row in zip(FIG,q['figures'])])
para('统一白底，坐标轴采用四边黑框，边宽 0.91 pt，主刻度向内 3.15 pt。中文用宋体，拉丁字母、单位、数字和数学符号用 Times New Roman。成图按原幅宽 182.88 mm 核验，最小字号出现在局部放大图。缩放插入时应同时检查实印字号。')
para('科研图的数据系列和机理图连线限用深海蓝 `#0F4D92`、砖红 `#B64342`、青碧绿 `#2A8C82`、浅冰蓝 `#A9C8E2` 和紫罗兰 `#7C3AED`。黑色用于坐标、框线及文字。白底、空心标记和线条间留白用于缩印辨识。实景保留原始颜色。')
para('## 建议图注与结论边界')
textmeta('41',f"""（a）{R['pack_count']} 套规范包共 {R['rule_count']} 条规则，单规范查找 {ragn} 题。词项重叠与 BM25F 的首位命中率分别为 {rag_stats[0][3]:.2f}% 和 {rag_stats[1][3]:.2f}%，平均倒数排名分别为 {rag_stats[0][-1]:.6f} 和 {rag_stats[1][-1]:.6f}。图中将平均倒数排名乘 100，连续量不加二项区间。非法放宽拦截 {il['blocked']}/{il['attempts']}，原表未提供词项法拦截基线。规范包含国家标准与行业标准，同一包可以含多项标准。
（b）各方法都使用同一组 30 题。单模型采用砖红底浅冰蓝斜纹，图例保留同向纹理。神经符号方法在严格匹配、下游通过、规范仲裁三个判据上分别为 27/30、29/30、30/30。三列为不同判据，不能解释为同一准确率连续提升。误差棒表示二项比例的 Wilson 95% 置信区间。""")
textmeta('50',f"""规范检索与约束仲裁为图语法提供边界。拓扑、支承、截面与材料、障碍净空四层共含 {sum(a[1] for a in layers)} 个字段，按独立选项计得 {size:,} 个理论组合。该数由预注册 JSON 的 `module_sha256["grammar.py"]` 锁定原语目录后按字段基数相乘，封存 JSON 没有直接列出组合总数。该组合空间尚未过滤相容性、几何和力学约束，演进试验还另有限定的可编辑字段。
马氏距离超过 {switch['tau_ood']:.1f}、标准差超过 {switch['tau_sigma']:.2f}、安全概率低于 {1-switch['alpha']:.2f}，三者任一成立或硬约束、同桥拓扑锚点条件不满足时走外环。域内高置信候选由 PI-GP 筛选后仍需实评。V5.0 与 V5.1 单轮代理筛选最大观测值分别为 {screen[0]:.4f} 和 {screen[1]:.4f} ms。3.55 ms 是 V5.0 数据的舍入上界，不能用于 V5.1 或全流程耗时。主流程和门控框为深海蓝，双环汇流和原生复核为青碧绿。“入选方案原生复核”仅覆盖封存的选定方案，末端箭头表示复核结果反馈至构型检查。""")
textmeta('51',f"""（a）按 B01–B14 共 {len(bridges)} 座桥完整配对。NSGA-II 用浅冰蓝底正斜线，无记忆用紫罗兰底反斜线，打乱记忆用浅冰蓝实心。自由提案的可行率为零，按原比例标数，未人为抬高。在线因果臂可行 {arm_stats[4][1]}/{len(bridges)}，强规则 {arm_stats[5][1]}/{len(bridges)}。在线因果相对自由提案的可行性配对比较经 Holm 校正后 p = {p_holm:.8f}。相对无记忆、打乱记忆和强规则的可行性差异均未达到显著水平。首次可行分为首次通过的实评槽号，未通过记 {E['registration']['failed_score']}，均分越低越好。预注册 {V['preregistered_n']} 桥，B15 在请求预算用尽时未完成。仅报告可用配对的补充分析，未作失败填补。两版无效动作率按三条双环的全部已占用请求汇总，包含未完成桥已消耗的请求。提示格式和解析均有变动，不能把全部差异归于解析修复。
（b）左轴只用在线因果臂桥后快照，首桥至末桥活跃因果边 {learning[0][2]} 至 {learning[-1][2]}，反模式数量 {learning[0][3]} 至 {learning[-1][3]}。反模式的 {prior_anti} 条为首桥前的先验。右轴合并三条双环，触发 {tot[0]} 次，实评 {tot[1]} 次，通过 {tot[2]} 次，实评通过率为 {tot[2]*100/tot[1]:.1f}%。在线因果臂单独计为触发 {arm_stats[4][5]} 次、实评 {arm_stats[4][6]} 次、通过 {arm_stats[4][7]} 次。仅在 B01 类别内将活跃边、反模式、触发和通过的符号沿横轴依次错开 {'、'.join(f'{v:+.2f}' for v in B01_SHIFT.values())} 个桥序间距。四者的桥号和纵坐标均按表 5-6 保留。""")
textmeta('52',f"""（a）质量、采购运输费、制造工时、扰动风险、屈曲系数五目标前沿在质量与费用平面上的投影。原表 {len(F)} 行，按场景与候选及物理输入去除三臂重复后 {len(front)} 行，投影为 {len(frequency)} 组不同坐标。同一点跨场景重合时优先显示选中解，其余以青碧绿圆点标单场景、砖红方块标多场景。蓝色倒三角标出 N01、N02、N04、N05 的谈判选中解，紫色正三角标出 N03。两幅局部放大图分别展开选中解附近的 6 个位置和 34 万元附近的 3 个位置。密集区只缩小符号，大小不编码性能。所有点使用实测质量和费用，不跨场景连线。
（b）仅纳入 N01–N05 三臂均有推荐的场景，按场景等权计算平均标量后悔值，越低越好。固定 NSGA-II 对应紫罗兰柱。V5 谈判、规则加权和固定 NSGA-II 依次为 {regrets[0]:.9f}、{regrets[1]:.9f}、{regrets[2]:.9f}，后两者分别是谈判的 {factor[1]:.2f} 和 {factor[2]:.2f} 倍。N06 谈判提案无效，单列两条基线的结果。N07 拦截非法放宽，N08 待用户决策。缺值均未填零。""")
textmeta('53',f"""固定规则正确处理 9/16，V4.3 神经符号热重构 16/16。两者有 {T['mcnemar'][tkeys[0]]['discordant']} 个不一致对，精确配对检验经 Holm 校正 p = {steer_p:.5f}。单轮模型同样为 16/16，与热重构比较 p = {T['mcnemar'][tkeys[2]]['holm_adjusted_p']:.1f}。正确处理包含按要求转人工授权或请求进一步决策。八类主题按变更语义事后归并，每类两例，仅作描述，区间为 Wilson 95%。""")
textmeta('54',f"""（a）{len(m1)} 个法兰站按 CSV 原行序排列，简化利用率 {min(r[2] for r in m1):.6f}–{max(r[2] for r in m1):.6f}，全部高于 {gate:.1f}。ANSYS 18.0 SHELL181 接触复核的单栓综合利用率为 {min(r[3] for r in m1):.6f}–{max(r[3] for r in m1):.6f}，均低于该门槛。两者为筛查指标与局部复核指标，不能将差值当作结构减载幅度。单栓采用 `shell181_bolt_util`，法兰名义应力和局部峰值分列。
（b）相对误差按 100 ×（原生结果 − V5 评估值）/ V5 评估值计算。峰值应力和活载悬臂挠度的最大绝对偏差为 {static_max:.6f}%。两车质量偏差均小于 0.000001%，以近零标注。N05 步行基频原始偏差为 {walk_err:.9f}%，引线标数 {walk_label}。细柱按纵轴比例绘制，零线位于柱下。B12、N05 的屈曲系数偏差分别为 {vv[3][-1]:.3f}%、{vv[8][-1]:.3f}%，意味着这两个样本中评估器高估屈曲系数，应用时需作保守复核。两车结果不足以确定通用折减系数。""")
textmeta('55',f"""（a）B12 以在线因果臂的原始实评槽号为序。第 1 槽同时出现 {bpath[0][3]} 项失效，第 2 槽联合缩窄端塔、调整支承、增设空间支撑并加强弦杆后满足所列硬约束，后续四个内环候选均更重。折线为当槽候选质量，保留质量在首次可行后保持不变。原生装配质量 {obstacles[0][3]:,.1f} kg，右塔管槽静态净空 {obstacles[0][5]:.1f} mm。
（b）N05 仅有 {len(preferences)} 轮偏好输入，深海蓝细虚线连接 {len(npath)} 个候选的真实实评次序。选中第 3 个候选，较第 2 个减重 {npath[1][4]-npath[2][4]:.1f} kg，工时减少 {npath[1][6]-npath[2][6]:.1f} h，扰动风险指标从 {npath[1][8]:.4f} 升至 {npath[2][8]:.4f}。原生装配质量 {obstacles[1][3]:,.1f} kg，两处 OCCT 静态净空分别为 {obstacles[1][5]:.1f} 和 {obstacles[2][5]:.1f} mm。右侧均为已封存的 SolidWorks 2018 原生视图，净空取自几何记录。三组青碧绿点为障碍面与构件的最近点，蓝色双向箭头沿三维最近点连线的投影绘制。左翼使用正投影视图，量取挑檐底角到踢脚板顶角的斜距。静态净空门槛 {witnesses[0]['limit_mm']:g} mm，未覆盖受载变形、动态扫掠与工程放行。""")
textmeta('61',f"""（a）{D['part_count']} 件零件与 {D['subassembly_count']} 个子装配。原生关联尺寸匹配 108/114，开源 STEP 三视图 76/114，语义 IR 51/114。单项按各自有效分母统计，无重叠率为 1 减记录的重叠率。图中的 BOM 一致指封存的属性一致性判据，未额外推断制造可用性。
（b）每个点为一个有计时的目标，组内横向展开按目标顺序，青碧绿空心圆、浅冰蓝空心方块配深海蓝描边、深海蓝空心倒三角依次对应原生关联、STEP 三视图和语义 IR。底层砖红细线表示算术均值。三路有效计时分别为 {times[0][2]}、{times[1][2]}、{times[2][2]}。语义 IR 有 {times[2][3]} 个目标缺图，其中 5 件零件和 2 个子装配。毫秒值只表示已有记录的单目标计时，不能直接用于整包加速比。源档称 `semantic_ir_mfg_pack`，未明示本次为 V5 独立重测，图中据实保留“语义 IR”名称。""")


para('## 文件、数据与复核入口')
head('图形页及原生数据')
para(f"Origin {g['origin_version']} 只读重开确认 2 个工作簿、{sum(len(v) for v in g['books'].values())} 张工作表和 {len(g['graphs'])} 张原生图形页。`Evidence` 存放 {len(tables)} 张观察表。`PlotData` 以图页短名命名 {len(PAGES)} 张制图坐标表。区间端点用带空行分隔的原生 XY 折线表示，颜色值位于独立列，双轴页采用两个关联图层。`PlotData` 中分类图的横轴小数是组内排布位置。原生折线也用于可编辑斜纹、区间留白和近零柱引线，这些辅助坐标不计作实验观测。")
grid('图形页与同名坐标表|图页内容|证据表|图层数|绘图系列数|单图文件',
     [[k,b.heading,b.source,len(info['layers']),len(b.plots),
       ' · '.join(link(f'panels/{k}.{s}',s.upper()) for s in ('pdf','png','svg')) if k!='G53' else figlinks('53')]
      for (k,b),info in zip(PAGES.items(),g['graphs'],strict=True)],(3,4))
para('`G52zoom`、`G52cost` 和 `G54zoom` 在合图中分别展开选中解、34 万元邻域和静力偏差。`G55a` 和 `G55b` 保留两张轨迹原图。`G53` 本身是全幅单图。单图与合图来自同一套原生数据路径、符号和边框。')
head('源表目录')
para(f"Excel 共 {len(x['sheets'])} 表。前两张为可跳转的“索引”和“来源”，其余同 `Evidence`。封存数值不截断回写。蓝色公式格共 {x['formulas']} 个，含独立复算的初始缓存，打开时刷新。")
grid('工作表|内容|行数|源文件编号',[[t.name,t.title,len(t.rows),t.source] for t in tables.values()],(2,))
head('封存数据及视图路径')
para('数据文件路径相对于项目根目录。原生图像位于独立导出区。完整摘要见 [输入清单](audit/sources.json) 和 Excel“来源”页。')
grid('编号|文件|SHA-256 前 16 位',[[k,code(d['path']),code(d['sha256'][:16])] for k,d in source_registry().items()])
para('同口径复核还参阅 `docs/v4_norms/v4_rag_benchmark_report.md` 和 `docs/v5_unified/stage2_v51_comparison_report.md`。计算直接读取上表的结构化记录。Suite A 使用归档汇总 JSON 的同模型对照，热重构使用 `v43_steering16`。')
para('六张定量图和图 5-0 都使用可编辑文本与矢量路径。图 5-5 的五个视图以无损图像嵌入自包含 SVG 及 PDF，坐标、数据线和标注保留矢量。单独的 [图 5-5 纯矢量层](layers/'+FIG['55']+'_vector.svg) 去除所有照片并保持原画布坐标，便于换图或二次排版。PDF 与 SVG 均嵌入实际使用的字体子集。SVG 保留可修改的文字，部分编辑器可能忽略内嵌样式，宜安装宋体和 Times New Roman，终稿以 PDF 为准。')
imgs=next(s['images'] for s in q['figures'] if s['images'])
grid('原图|原尺寸（px）|裁剪框（左、上、右、下，px）|版面有效 ppi|原图裁剪区与嵌入图',
     [[code(r['name']),' × '.join(map(str,r['original_px'])),', '.join(map(str,r['crop_px'])),f"{r['effective_ppi']:.1f}",'RGB 相同'] for r in imgs],(3,))

para('## 第 4 章三线表')
para('以下表格使用 Markdown 表头、分隔行和数据行。排版时保留顶线、表头底线与底线，取消竖线和行内横线。长表可在附录续排并重复表头。空白值统一用“—”表示，不作零值填补。')
head('表 4-1　检索与放宽拦截')
grid('方法或任务|分子/分母|比率（%）|Wilson 95% 区间（%）|平均倒数排名',
     [[r[0],f'{r[1]}/{r[2]}',f'{r[3]:.4f}',f'{r[4]:.4f}–{r[5]:.4f}',r[6]] for r in rag_stats],(1,2,3,4))
para('首位命中以目标规则排名为 1 计数。平均倒数排名对各题目标名次取倒数后求均值，缺失记零。Wilson 区间用双侧 95% 标准正态分位数计算，Suite A 各判据和变更总体还与封存区间核对。每种方法的比率区间不能替代配对检验。')
head('表 4-2　三种需求解析方法的分项通过率')
grid('判据|方法|通过/题数|通过率（%）|Wilson 95% 区间（%）',
     [[r[0],r[1],ratio(r),f'{r[4]:.3f}',ci(r)] for lab in ep_zh for r in suite_stats if r[0]==lab],(2,3,4))
para('两种使用模型的方法均取 `gpt-6-astra` 同题记录。规则解析取 `Rule_Only`。几何签名作为补充判据保留在表内。')
head('表 4-3　Suite A 逐题判据差异')
para('每格仅列该方法未通过的判据。多项同时出现时全部列出。表中“全部通过”限于上表四个判据。')
bytask={(r[0],r[2]):r for r in suite_raw}
def failures(row):
    return '、'.join(ep_zh[i] for i,ok in enumerate(row[3:7]) if not ok) or '全部通过'
grid(['题号','组别',*suite_names,'涉及非法放宽'],
     [[r[0],r[1],*[failures(bytask[r[0],label]) for label in suite_names],r[7]] for r in suite_raw if r[2]==suite_names[-1]])
head('表 4-4　标准查找逐题名次')
grid('题序|标准|目标规则|词项名次|规范检索名次|查找题',
     [[i,r['standard_code'],r['gold_rule_id'],*[r[k]['rank'] for k in rmethods],r['query']] for i,r in enumerate(lookup['cases'],1)],(0,3,4))
head('表 4-5　跨标准复合检索逐题结果')
direct('RAG12')
head('表 4-6　规范放宽与从严请求明细')
direct('Bounds')

para('## 第 5 章三线表')
head('表 5-1　四层图语法的理论组合数')
direct('Grammar')
para('组合基数按语法文件中各层字段的原顺序列出。四层乘积为 '+' × '.join(f'{r[-1]:,}' for r in layers)+f' = {size:,}。只读解析预注册模块，未执行其依赖库。`primitive_sha256` 对应演进试验的受限动作集，不能等同于完整图语法。')
head('表 5-2　门控条件与单轮筛选观测上限')
direct('Gate')
head('表 5-3　六臂完整配对汇总')
grid('试验臂|可行桥数|可行率（%）|首次可行均分|触发|实评|通过',
     [[r[0],f'{r[1]}/{r[2]}',f'{r[3]:.3f}',f'{r[4]:.6f}',*r[5:]] for r in arm_stats],range(1,7))
head('表 5-4　逐桥首次可行分')
grid(['桥号',*arm_zh],[[b,*[evo[b,k]['first_feasible_score'] for k in arms]] for b in bridges],range(1,7))
para(f'各臂实评预算为每桥 {E["registration"]["eval_budget"]} 槽。{E["registration"]["failed_score"]} 为用尽预算仍未可行的惩罚分。各臂可行最小质量和触发数见 `Paired`。')
head('表 5-5　双环请求中的无效动作')
direct('Retest')
para('分子取 `verification.by_request` 中三臂回执的 `invalid_action`，分母取 `reservations`。模型未获实评的其他情况不并入此项。')
head('表 5-6　逐桥知识快照与双环执行')
direct('Learning',[0,2,3,4,5,6,7,8,9,10])
head('表 5-7　共同推荐场景的平均后悔值')
direct('Regret')
head('表 5-8　共同样本的逐场景推荐与后悔值')
trial_row=lambda c,k:next(r for r in reg_all if r[0]==c and r[1]==k)
def pick(c,k):
    r=trial_row(c,k)
    return f'{r[3]} / {r[4]:.9f}' if r[4] is not None else r[2]
grid(['场景',*nlabels],[[c,*[pick(c,k) for k in nlabels]] for c in common])
head('表 5-9　N06 及非推荐场景单列')
grid('场景|方法|处理状态|方案|后悔值',[[*r[:5]] for r in reg_all if not r[5]],(4,))
head('表 5-10　前沿候选及选中方案')
grid('场景|候选|选择|质量（kg）|费用（万元）|工时（h）|扰动风险|屈曲系数',
     [[r[0],r[1],'选中' if r[2] else '—',f'{r[3]:.4f}',f'{r[5]:.6f}',f'{r[6]:.4f}',f'{r[7]:.6f}',f'{r[8]:.6f}'] for r in front],range(3,8))
head('表 5-11　中途变更按类别的处理率和区间')
grid('类别|方法|正确/总数|处理率（%）|Wilson 95% 区间（%）',
     [[r[0],r[1],ratio(r),f'{r[4]:.2f}',ci(r)] for r in steer_stats],(2,3,4))
head('表 5-12　逐场景变更与处理动作')
status_zh={'READY':'可继续','PENDING_HUMAN_AUTHORIZATION':'待人工授权','NEEDS_USER_DECISION':'待用户决策'}
grid('场景|归类|原始场景代码|固定规则|热重构处置|单轮模型|变更原文',
     [[r[0],r[1],r[2],'正确' if r[3] else '未通过',status_zh[r[6]] if r[4] else '未通过','正确' if r[5] else '未通过',r[7]] for r in tables['Steer16'].rows])
head('表 5-13　M1 法兰站接触复核')
grid('站序|站号|简化利用率|单栓综合利用率|名义应力（MPa）|局部峰值（MPa）|复核结果',
     [[r[0],r[1],*[f'{z:.6f}' for z in r[2:6]],r[6]] for r in m1],(0,2,3,4,5))
head('表 5-14　整车原生求解与评估器交叉验证')
direct('VV',[0,1,3,4,5,6])
head('表 5-15　B12 逐槽实评与保留质量')
grid('槽号|来源|候选质量（kg）|失效项数|保留质量（kg）|选中|净空裕量（mm）|失效字段',
     [[r[0],{'BASELINE':'基线','OUTER_LOOP_LLM_CAUSAL':'外环','INNER_LOOP_PIGP_LOCAL':'内环'}[r[1]],
       f'{r[2]:.4f}',r[3],f'{r[4]:.4f}' if r[4] is not None else None,r[5],f'{r[6]:.3f}',r[7]] for r in bpath],(0,2,3,4,6))
head('表 5-16　B12 门控量与修改记录')
direct('B12',[0,9,10,11,12,8])
para('第 2 槽的原始门控记录同时涉及硬约束、拓扑锚点和安全概率。多项修改联合生效，表中的提案理由不能作为单独移除某一操作的因果效应估计。')
direct('B12Ops')
head('表 5-17　N05 的偏好输入与候选权衡')
direct('N05Pref')
direct('N05')
head('表 5-18　原生装配与静态净空')
direct('Clearance')
head('表 5-19　静态净空的最近点与实景尺寸线')
xyz=lambda a:'（'+'，'.join(f'{z:g}' for z in a)+'）'
grid('车辆|障碍|构件编号|障碍最近点（mm）|构件最近点（mm）|净空（mm）',
     [[u['case'],u['zone'],u['member_id'],xyz(u['reference_mm']),xyz(u['member_mm']),u['distance_mm']] for u in witnesses],(5,))
wing=witnesses[-1]
dx,dy,dz=wing['delta_mm']
para("三维坐标来自原生 CAD 汇总的 `occt.obstacles[].witness`。先用封存相机参数复投障碍包围盒的八个角，再按实景裁剪框换算两个端点。三维最近点和原图像素坐标见 `Witness`，终稿页坐标见 [尺寸线审计](audit/figure_checks.json)。")
para(f"左翼正投影取自 `{wing['file']}`。挑檐底角到踢脚板顶角（{wing['member_id']}）的坐标差为 {xyz(wing['delta_mm'])} mm，斜距 √({abs(dx):g}² + {abs(dy):g}²) = {wing['distance_mm']:.4f} mm，图中保留一位小数。{dx:g} mm 仅是该线段的水平投影。")
grid('部位|原生视图|障碍端点（px）|构件端点（px）',
     [[w['zone'],code(w['file']),xyz([round(v,2) for v in w['reference_px']]),xyz([round(v,2) for v in w['member_px']])] for w in witnesses])
para('像素原点在未裁剪的 3840 × 2160 视图左上角，横向向右、纵向向下。表内像素坐标保留至百分之一像素。')


para('## 第 6 章三线表')
head('表 6-1　三路二维出图的分指标表现')
grid(['判据',*draw_names],[[key,*[combo(next(r for r in draw_rate if r[0]==key and r[1]==label)) for label in draw_names]] for key in draw_labels])
para(f"几何评测使用原档容差 {D['tolerance_mm']} mm。原生关联有 {len([r for r in drawing if r[0]==draw_names[0] and r[5] is None])} 个几何判据缺值。STEP 两个子装配没有几何保真观测值。语义 IR 的无重叠率只覆盖已有图纸，几何保真和尺寸完整继续保留源档对缺图的处理。")
head('表 6-2　有效目标的各路耗时')
direct('Time')
head('表 6-3　零件与子装配分别计时')
bytype=[]
for method in draw_names:
    for typ,label in [('part','零件'),('subassembly','子装配')]:
        subset=[r for r in drawing if r[0]==method and r[3]==typ]
        secs=[r[-1] for r in subset if r[-1] is not None]
        bytype.append([method,label,len(secs),len(subset),f'{fmean(secs):.9f}' if secs else None])
grid('路径|目标类别|有效计时|全部|单件均值（s）',bytype,(2,3,4))
para('下表另列 `semantic_revisions.full_export_sec`。整包记录与单目标计时覆盖的步骤不同，不能相加，也不将整包用时均摊后冒充逐件观测。')
grid('语义整包|封存的整包导出时间（s）',[[k,r['full_export_sec']] for k,r in D['semantic_revisions'].items()],(1,))
head('表 6-4　30 件零件与 2 个子装配目标清单')
grid('目标序号|类型|封存目标标识',[[i,'零件' if r['type']=='part' else '子装配',code(k)] for i,(k,r) in enumerate(targets.items(),1)],(0,))
for i,method in enumerate(draw_names,5):
    head(f'表 6-{i}　{method}逐目标实测')
    obs=[r for r in drawing if r[0]==method]
    assert len(obs)==len(targets)
    grid('目标序号|状态|几何保真|尺寸匹配/要求|无重叠|属性一致|时间（s）',
         [[r[1],'有图' if r[4]=='OBSERVED' else '缺图',r[5],f'{r[6]}/{r[7]}',r[8],r[9],
           f'{r[10]:.9f}' if r[10] is not None else None] for r in obs],(0,3,6))

para('## 离线复现与质量记录')
head('生成方法')
para("""从仓库根目录运行 `python -B -X utf8 .\\docs\\v5_unified\\origin_figures\\scripts\\rebuild.py`。该命令重建本目录的同名产物。若手工修改了图页，请先将手工版本另存。构建要求本机已安装 Origin 2024、相同字体、离线 uv 缓存和本地审图脚本。排版使用 Python 3.12、PyMuPDF、Pillow、NumPy 与 fontTools。工作临时区为 `E:\\AntigravityData\\tmp_v5_origin`，uv 缓存为 `E:\\Cache\\uv`。脚本关闭网络解析和 Python 自动下载。
1. `evidence.py` 读取结构化证据，核对登记摘要、门控记录、候选输入、原生净空及视图 SHA-256，导出源文件登记。
2. `workbook.py` 用 openpyxl 写入工作簿，重新读取数值、公式缓存和内部导航。`origin_pages.py` 通过离线 uv 环境使用 originpro、pandas、NumPy，在 Origin 内绘制各图。显式设置 `layer.x.ticks=1`、`layer.x2.ticks=1`、`layer.y.ticks=1` 和 `layer.y2.ticks=1`，双轴图的右轴在第二层设置。原生 PNG 和矢量 PDF 先导出至临时区，工程保存后在原生程序中只读重开，最后执行 `op.exit()`。
3. `vector_layout.py` 提取原生 PDF 各序列的绘图路径、黑框与向内刻度，统一印刷尺寸和刻度长度。原生输出会对柱体上下边缘独立取整。N05 步行基频柱在同一纵轴上按源数据差值还原亚点级高度，细柱不加描边。该机原生直接导出时部分自定义文字出现附加上划线，故终稿使用同位置的宋体和 Times New Roman 重新排字。OPJU 中的图层、坐标、数据和说明文字仍可编辑。成稿请使用交付的 PDF 或 PNG，手工从 Origin 直接导出可能复现该字形现象。`mechanism.py` 共用同一版面系统，复合图只裁剪封存视图，不生成替代实景。
4. `figure_audit.py` 对原生临时导出和全部终稿进行独立检查。`refinement_audit.py` 从矢量对象、600 DPI 像素与源记录核查七项定向修订。`documentation.py` 生成此说明及 Markdown 三线表。`guard.py` 复核输入文件的摘要和时间戳，`delivery.py` 检查厂家标识、进程和校验清单。仅复验成品包可运行 `python -B -X utf8 .\\docs\\v5_unified\\origin_figures\\scripts\\delivery.py --verify`，不会启动 Origin。
""")
head('七项定向复核')
verifyrows={
 '41':f"单模型三根柱共 {sum(ref['41']['single_model']['strokes_per_bar'])} 根斜线，图例同纹",
 '50':f"门控 {ref['50']['gate_color']}，汇流 {ref['50']['merge_color']}，标题为“{ref['50']['verification_title']}”",
 '51':f"正反斜纹分组，B01 四点最小轮廓间距 {ref['51']['b01_min_outline_gap_pt']:.3f} pt，逐点核对 {ref['51']['learning']['symbols']} 点",
 '52':f"34 万元附近两点之间有 {ref['52']['white_separator_columns_600dpi']} 列全白像素，局部放大图保留实测坐标，固定算法用紫罗兰",
 '54':f"步行基频 {walk_label}，原比例柱体内有 {ref['54']['visible_green_pixels_600dpi']} 个青碧绿像素",
 '55':f"深海蓝实评次序虚线，三处净空六个端点经复投核对，左翼尺寸线沿图面向右下倾斜 {ref['55']['dimension_pairs'][-1]['angle_on_page_deg']:.3f}°",
 '61':f"三种空心标记共 {ref['61']['measurements']['symbols']} 个，最小轮廓间距 {ref['61']['measurements']['minimum_outline_gap_pt']:.3f} pt，均值线宽 {ref['61']['mean_stroke_pt']:.2f} pt 且先绘制"}
grid('图号|终稿复核|结果',[[f'图 {i[0]}-{i[1]}',txt,ref[i]['verdict']] for i,txt in verifyrows.items()])
para('合图按双栏成图宽度审核。独立子图按合图内的原幅宽度输出，嵌窗也保留原比例。通用 SVG 脚本默认将每个文件与 89 或 183 mm 的整栏预设比较。独立图的预设宽度提示保存在 `journal_preset_notes`，另逐张核查各自目标宽度（容差 0.001 mm）及 PDF、SVG 的矢量位置。')
para('轮廓间距按计入线宽后的符号外接矩形计算。图 5-2 的分隔列要求两点范围内整列为白色。图 5-4 仅在柱体内统计各通道与青碧绿相差至多 4 个色阶的像素。照片像素、白色留白和边缘抗锯齿不作为数据色。')
head('核验结果')
grid('检查项|结果|记录',[
    ['原生工程',f"{len(g['graphs'])} 图页，{g['nonempty_evidence_cells_read_back']:,} 个非空观察值、{g['native_plot_coordinates_read_back']:,} 个坐标记录（含 {g['decoration_coordinates_read_back']} 个绘图辅助记录）、{g['native_color_codes_checked']} 个配色编码一致",link('audit/origin_project.json')],
    ['源工作簿',f"{len(x['sheets'])} 表，{x['source_cells']:,} 个数据格，{x['formulas']} 个公式",link('audit/workbook.json')],
    ['图形文件',f"{qa['main_figures']} 张总图，{qa['standalone_graphs']} 张独立图，共 {qa['pdf_png_pairs']} 对 PDF 和 600 DPI PNG，{qa['svg']} 个 SVG",link('audit/figure_checks.json')],
    ['数据位置',f"{qa['readback_geometry_points_or_bars']} 个点或柱，{qa['nonrendered_zero_height_bars']} 根零高度柱，{qa['exact_interval_shapes']} 个区间图元，最大图面偏差 {qa['max_anchor_error_pt']} pt",link('audit/figure_checks.json')],
    ['坐标与版面',f"{qa['main_plot_frames']} 个封闭黑框，{qa['axes_sides']} 条轴边，{qa['interior_major_ticks']} 个内部朝内主刻度，{qa['aligned_groups']} 组主面板对齐",link('audit/figure_checks.json')],
    ['印刷文字',f"总图核对 {qa['main_glyphs']:,} 个字符，字号最低 {qa['minimum_font_pt']} pt。文字碰撞、越界、错误字体和文字间距警告均为 0",link('audit/figure_checks.json')],
    ['定向复查',f"{qa['targeted_pass']} 组通过，{qa['targeted_fail']} 组失败，{qa['targeted_warn']} 组警告，五色板外的数据与机制路径 {qa['palette_violations']} 个",link('audit/figure_checks.json')],
    ['原始证据',f"{len(SRC)} 个 CSV/JSON，{len(views)} 幅 3840 × 2160 原生图，以及预注册哈希锁定的图语法",link('audit/sources.json')],
    ['输入保护','对照生成前后文件体积、最后写入时间和 SHA-256',link('audit/input_guard.json')],
    ['运行环境与标识','Origin 的系统枚举和活动线程数分别记录，厂家标识检查覆盖整个交付目录',link('audit/delivery.json')],
    ['文件校验','相对路径和二进制摘要，清单本身除外',link('SHA256SUMS')]])
para('本工作使用封存记录离线绘制。未调用在线模型，未重算有限元、重建装配或运行几何内核。图中结果均限于源记录的样本、约束与工况。')
path=OUT/'README_ORIGIN_FIGURES.md'
s='\n'.join(items)
path.write_text(s,encoding='utf-8',newline='\n')
print(path.name,len(s.splitlines()),'lines',sum(ln.startswith('| ') for ln in s.splitlines()),'Markdown table lines')
