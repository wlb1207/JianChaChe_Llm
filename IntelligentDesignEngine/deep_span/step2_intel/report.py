"""Human-readable companion to the unrounded ledger."""
from .audit import *

def report(d):
    lines=[]
    def add(*s):
        if s and s[0].startswith('```'):lines.extend([*s,''])
        else:
            for para in s:lines.extend([para,''])
    def table(titles,body):
        lines.append('| '+' | '.join(titles.split())+' |')
        lines.append('|'+'---|'*len(titles.split()))
        for row in body:
            lines.append('| '+' | '.join(str(v) for v in row)+' |')
        lines.append('')
    def wl(s):return f"{s['w']}/{s['t']}/{s['l']}"
    def f(x):return f'{x:.6f}'
    def metric(a):return [f(a[k]) for k in ('hv36','hv60','hv96','first','rate')]
    ids=['固定母型','无引导','灵敏度','协同']
    names=dict(zip(ARMS,ids))
    a=d['ablation']
    add('# 桥梁检查车单源设计的协同搜索、跨桥记忆与原生复核',
        '研究状态为 **engineering_release: false**。基线为 '+d['base']+'。')
    add('## 1 主要发现',
        f"在 16 座桥、3 个随机种子下，协同组最终平均超体积为 {f(a[3]['hv96'])}，无引导组为 {f(a[1]['hv96'])}，二者桥级置换检验 p=0.85056。协同组可行率提高 {(a[3]['rate']-a[1]['rate'])*100:.2f} 个百分点。与灵敏度组相比，协同组最终超体积在 14 座桥上较高，2 座较低，桥级 p=0.03622，运行级 p=0.05744。早期超体积与首次可行时间没有显示一致优势。各检验均未作多重比较校正。",
        '35.4 m 双屏障桥的根弦杆超限、悬臂变形与行人频段主模态问题在联合修复后均通过复核。20.6 m 双箱与 45.2 m 四轨方案均只执行一次原生求解。样本只能支持这两次迁移的可行性。')
    add('## 2 断面、合同与单源计算',
        '样本为按工程量级构造的参数化研究算例。桥宽指横断面全宽。B06 的几何只描述桥梁背景，伸缩双层需求在入口拒绝。双箱与五肋断面显式给出承轨底缘和凹槽，槽内高处未计入外侧步道的可达性。几何栏记录旧母型初筛结果，部分大偏心断面在旧母型下不通过。实际通行按分段构造重新调用 auto_envelope 与 walkability_gate 判定。')
    table('编号 桥宽m 断面 梁高mm 外轨距mm 轨数 偏心mm 左/右屏障mm 风压Pa 载荷/轮限kN 母型初筛',
          [[c.name,c.fields['span_mm']/1000,c.kind,*[c.fields[k] for k in ('height_mm','gauge_mm','rails','offset_mm')],
            f"{c.fields['left_barrier_mm']}/{c.fields['right_barrier_mm']}",c.fields['wind_pa'],
            f"{c.fields['payload_kn']}/{c.fields['wheel_kn']}",c.envelope.status] for c in ALL.values()])
    add('每个候选均由 VehicleDesign 生成。构型目录包括直立门架、A 形门架、矩形管与圆管、钢铝分区、不同底撑、配重及节点。固定母型保持两轨，统一截面规格和壁厚档，根部半档向上取整。多轨合同中两轨方案因轨数锁定计为不可行。因此母型差异包含体系适用域影响。其余组均按业主轨数选型。所有组保留底部支撑，不采用跨越步道的上部交叉撑。',
        '快速计算由制造清单构建刚性偏置梁系，复用外轮廓、拓扑、投影及分配权重。壁厚改变后重新计算截面、梁重、隔板质量、15 个荷载组合与模态。冷建模与热评估分开计时。初测原始 trial 加求解约 0.45–0.78 s，热评估抽测约 0.08–0.21 s，宽桥仍有超过 120 ms 的记录。快速取料忽略部分切孔扣重，原生样本使用 STEP 回读清单。全体候选没有逐一执行 OCCT 实体相交检验。',
        'Q355B、6061-T6 名义应力上限分别为 235、160 MPa。悬臂及跨间变形比分别按 L/250 与 L/400 归一。第一阶或任一方向有效质量参与比不小于 10% 的模态须避开闭区间 [1.5,3.0] Hz。工作和暴风抗倾覆系数下限分别为 1.50、1.25。轮载须满足合同，轮组接触力为正，最小轨反力不低于 6 kN 及平均轨反力的 8%。',
        '最小化质量、估算成本、峰值轮载比、悬臂比加跨间比加最大分材料应力比。成本代理量取 7.6 元/kg 基价、铝件每千克加 24 元、焊接件每件加 16 元、每轨行走机构 12500 元、补强板每件加 165 元。以桥宽 W（mm）设 M=8000+0.72W，各组共用参考点 (M,16M+130000,1.25,3.5)。用精确切片法计算归一化支配体积。以上成本系数用于比较，未经市场询价。')
    add('## 3 四组配对试验',
        '每次计入 96 个不同的设计及目标向量，种群为 12，共 8 代。初轮审计发现短桥不设中弦段，仅变动该段壁厚可形成无效重复。正式结果剔除该自由度后重跑 C01–C03，并从零重启顺序试验。所有探针、热启动、修复候选均占预算。无效 JSON、越界规格或重复提案整批退回，未作性能评估。各代共用精英选择与拥挤距离，首次可行记作 E，预算内无解按 97 右删失。表中 E 为采用该记分后的均值。',
        f"协同组从独立的第一步验证记录中排除同桥，按签名检索。gpt-6.1-sol 读取第一笔探针、合同及邻域处方，生成三个完整目录编码。后七代与灵敏度组共享 Fox–Kapoor 和静力伴随计算。计算根弦壁厚与桁高切线，离散引导沿壁厚方向，桁高由构型决定。在第 32 次仍无可行解或连续两代 HV 增量低于 0.002 时，最多增援一次、两项。本次 {d['rescue_runs']} 次运行触发增援。旧验证记录没有独立的可迁移失效对，空反例列表保留为空。四组对比识别的是协同策略整体差异，未单独识别语言模型或记忆的净效应。C09 一次增援重试的附加提示出现编码损失，原始目录、探针与验收条件完整保留，最终返回值通过目录校验。")
    table('方法 HV36 HV60 HV96 E 可行率 删失次数',[[names[t['arm']],*metric(t),t['censored']] for t in a])
    add('各行按协同组相对参照组列出胜、平、负。最后一列从 C01 到 C16 顺排，W、T、L 分别表示胜、平、负。E 越小越好。桥级先对三种子取均值，穷举 65536 组符号。运行级按同桥同种子配对，以分半计数或子集和动态规划精确统计 2⁴⁸ 种符号。超体积仅在检验中取 12 位小数，可行率使用整数计数。Wilcoxon 删除零差并用并列中秩的条件精确分布。重复种子有桥内相关性，推断以桥级为主。')
    table('参照 指标 桥胜/平/负 桥置换p 桥秩p 运行胜/平/负 运行置换p 运行秩p 逐桥',
        [[names[t['comparator']],t['metric'],wl(t['bridges']),*[f"{t['bridges'][k]:.7g}" for k in ('permutation_p','wilcoxon_p')],
          wl(t['runs']),*[f"{t['runs'][k]:.7g}" for k in ('permutation_p','wilcoxon_p')],t['outcomes']] for t in d['statistics']])
    add('各桥超体积与可行率为三个种子的均值。')
    rows=d['tables'][FILES[0]]
    table('桥号 母型HV96 无引导HV96 灵敏度HV96 协同HV96 协同可行率',
      [[c.name,*[f(np.mean([r[key] for r in rows if r['bridge']==c.name and r['arm']==arm and r['evals']==96]))
                 for key,arm in [('HV',a) for a in ARMS]+[('feasible_rate',ARMS[3])]]] for c in CORE_16])
    add('## 4 跨会话学习',
        '签名依次为宽高比、最大外臂与轨距比、绝对偏心与桥宽比、风压与 300 Pa 之比、最高屏障与梁高比、额定载荷与轮限比。各维距离尺度为 (3,1,0.04,0.65,0.65,0.45)。距离 d 超过 1.55 或可信度 p 低于 0.35 时不召回，其他规则按 exp(−d²/2)p 排序，最多三条。p=α/(α+β)，新规则先验为 (1.5,1.5)，独立验证种子为 (2,1)。',
        '顺序试验从空库启动，顺序见下表。每桥新进程，只读前一桥快照。冷启动、最近配方和贝叶斯三轨使用相同种子 19 与灵敏度算子，以直接注入配方隔离记忆作用。这里没有逐桥再调用语言模型。平铺组只保存可行解配方，不按距离或可信度筛选。新桥合同始终覆盖源配方的轨数和材料许可。',
        '以同位置替换冷组前缀中的单个候选评估边际贡献。可行且提高 HV 时 α 加一，不可行或降低 HV 时 β 加一，持平不更新。总参数至少 4 且 p 低于 0.35 时归档。反例记录失败编码与该桥通过校核的替代方案，邻桥禁止相同失败编码。此类配对只提供回避经验，不能识别单项因果效应。',
        '正、负迁移按每桥 HV36 相对冷组的符号计算，以每阶段全部五桥为分母。阶段列为该阶段均值，规则数与反例数取阶段末。')
    short=dict(zip(TRACKS,['冷','平铺','贝叶斯']))
    table('区间 组 HV36 HV60 HV96 E 可行率 活跃 提升 归档 反例 正迁移 负迁移',
        [[r['stage'],short[r['track']],*metric(r),*[r[k] for k in ('active','promoted','archived','failures','positive','adverse')]] for r in d['stages']])
    seq=d['tables'][FILES[1]]
    table('序号 桥号 冷HV36 平铺HV36 贝叶斯HV36 贝叶斯HV60 贝叶斯HV96 贝叶斯E 可行率 活跃/提升/归档',
        [[i+1,r['bridge'],f(seq[i*3]['hv36']),f(seq[i*3+1]['hv36']),*metric(r),
          f"{r['active']}/{r['promoted']}/{r['archived']}"] for i,r in enumerate(seq[2::3])])
    pos=sum(r['positive'] for r in seq[2::3])
    neg=sum(r['adverse'] for r in seq[2::3])
    add(f"相对冷组，贝叶斯轨在 {pos} 座桥上提高 HV36，{neg} 座降低，{20-pos-neg} 座持平。各段桥型不同，阶段均值含样本难度差异，不能由单次序列推断一般性单调改进。C02 的首次可行评估由冷组的 37 延后到 84，说明 E 恶化。该桥两组在 36 次时均无可行解，故 HV36 计为持平。",
        '独立污染试验中，初试薄壁矩形管未在所有目标桥触发失效。改用 4 mm 圆管薄壁处方后，C09 和 C10 均出现应力、变形和主模态违例，可信度依次由 0.50 降至 0.375、0.30，错误规则自动归档。正常处方的内容摘要保持一致。')

    add('## 5 盲测、需求协商与原生复核',
        '盲桥不写入四组试验或顺序学习的训练库。B02 在独立维修库中记录失效与修复，用于随后 B01、B03 的首轮原生验证。盲测过程因此存在先后次序。B02 已经返工一次。')
    for key,val in d['intake'].items():
        add('**'+key+'**  '+val['answer'])
    for v in d['negotiations']:
        add('### '+v['case'],
            f"原约束下 {v['n']} 个不同候选有 {v['initial']} 个可行解。使用三个种子的灵敏度搜索构建候选池，在综合损失的最大值、中位数和第十百分位三档上，先最小化轮限或质量限值的放宽量，向上取至 0.01，再在该范围内最小化成本。未证明目录外全局无解。")
        table('损失上限 新上限 增量 单位 成本元',[[f(t['loss_ceiling']),f(t['limit']),f(t['delta']),t['unit'],f(t['cost'])] for t in v['options']])
        add('首轮模型答复　'+v['first']['reply'],'模拟工程师第二轮　'+v['engineer'],'约束回读　'+v['second']['reply'],
            f"同一放宽上限下，锁定前后非支配方案数分别为 {len(v['before'])}、{len(v['after'])}，HV 由 {f(v['hv_before'])} 变为 {f(v['hv_after'])}。放宽前的不可行集 HV 为零，不参与锁定单调性比较。复求解在原候选池内执行约束筛选与非支配排序，没有追加物理评估。第二轮上限取本批结构合格候选所需限值的向上取整最大值，属于模拟协商输入。四种偏好通过归一化加权损失的一对一分配选取，避免重复推荐。")
        table('偏好 方案摘要 质量kg 成本元 轮载kN 综合损失',
            [[k,r['id'][:12],f(r['axes'][0]),f(r['axes'][1]),f(r['peak']),f(r['axes'][3])]
             for k,vv in v['picks'].items() for r in v['after'] if vv==r['id']])
    add('### 原生 ANSYS 18.0',
        '本次共三座桥、四次批处理。每次均先完成 AP214 输出及回读、桥体与内部交叠检查、接触图连通性检查，再由同一切料清单生成 BEAM188/MASS21 模型。按 15 个静力组合、12 阶模态和 4 阶屈曲结果核验。')
    table('批次 轨数 结论 MPa 悬臂比 跨间比 f1_Hz 禁带主模态数 λ1 轮压kN 最小轨反力kN 错/警 归档',
        [[r['job'],r['rails'],r['status'],*[f(r[k]) for k in ('stress_mpa','arm','bay','f1_hz')],r['dominant_in_band'],
          *[f(r[k]) for k in ('lambda1','peak_kn','rail_min_kn')],f"{r['errors']}/{r['warnings']}",r['archived']] for r in d['native']])
    add('B02 故意选用 100×80×4 mm 根弦杆与薄下横联。LC6R+ 下单元 208、节点 218 峰值 295.45 MPa，第六阶 2.855 Hz，最大有效质量参与比 21.433%。模型初答混淆单元与节点号，按二进制结果的具名字段复核后更正。根弦杆由模型在三个候选规格中选择 180×80×16 mm。配套修复预先约束下横联为 100×80×8 mm、托梁为 140×100×8 mm、隔板和颊板均为 12 mm，配重从五层降为三层。应力降至 125.06 MPa，禁带内主模态清零。多变量联合变更无法分离各项贡献，梁系结果不能替代节点壳疲劳试验。',
        'B01、B03 在全新进程中读取维修库，排除根弦壁厚不超过 4 mm 的处方，先作快速计算再选取有安全余量的轻量方案。两桥各一次原生通过。零返工指原生验证次数，不表示无需快速筛选。两桥缺少禁用维修记忆的原生对照，不能单独归因于记忆。',
        '### 多保真残差校准',
        '只纳入单源模型。原五对包含同车名义与扰动工况，新增四对包括 B02 失败与修复状态。九个锚点并非九座独立桥。采用 Matérn 3/2 核拟合原生值与快速值的对数比，噪声项 0.12²。逐点留一估计残差幅值与观测区间。每增加一对均保存后验与曲线。')
    table('锚点数 响应 原始RMSE 校正RMSE 95%覆盖率 平均区间宽度',[[r['n'],r['metric'],*[f(r[k]) for k in ('raw','rmse','coverage','width')]] for r in d['gp']])
    add('从五对到九对，前两阶频率和端部位移的留一误差下降，应力、跨间位移和轮载误差上升。应力区间仅覆盖 6/9 个观测。小样本下不宜将名义 95% 解释为已验证的覆盖保证。')
    add('## 6 证据与复现',
        '原始试验目录为 `'+str(RUN)+'`。文本摘要统一 LF，原生二进制按字节校验。在线请求使用 gpt-6.1-sol 与 SSE，保存公开请求和回执，离线重放不读取凭据。正式统计按证据清单寻址，早期试算和退回的提案不作为独立样本。',
        f"消融及顺序试验共 24192 次计费，协商探针、污染检查及原生验证另列。制造通行检查记录为 {dict(d['walk'])}。几何检查失败的候选仍占预算，禁止入选。原生结果由 WLB 回执核对，累计 {sum(t['archived'] for t in d['native'])} 份，待归档为零。归档单元测试 26 项通过。额外入口清单检查 10 项中 1 项失败，基线的 ThesisExperiments/Ch5_CrossSectionDesign/run_step1_pigp_v4.py 未列入清单，未改动受保护的脚本或测试。",
        '运行环境使用 ANSYS 工作区 Python，数值搜索限制 BLAS 为单线程。旧版封存按原默认线程配置复核。工作树按旧证据的混合换行格式建立，配置存于试验目录 checkout.attributes。离线检查需要保留本机试验目录，深度读回还需要连接 WLB。',
        '```powershell',
        "& 'E:\\ANSYS_APDL_Workspace\\.venv\\Scripts\\python.exe' -B -X utf8 -m IntelligentDesignEngine.deep_span.step2_intel.run_step2_verify --offline",
        "& 'E:\\ANSYS_APDL_Workspace\\.venv\\Scripts\\python.exe' -B -X utf8 -m IntelligentDesignEngine.deep_span.step2_intel.run_step2_verify --offline --full-readback",
        '```')
    table('表 文件 行数',[[i+1,'origin_data/'+k+'.csv',len(d['tables'][k])] for i,k in enumerate(FILES)])
    table('上游证据 SHA-256',d['parents'].items())
    return '\n'.join(lines)
