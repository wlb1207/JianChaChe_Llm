"""Deterministic report. Unrounded data reside in the evidence ledger."""
from .pilot_bench import ARMS


def render(d):
    p=d['pilot']
    champ=p['champion']
    names=('M2_G1_REPAIRED','M2_G2_REPAIRED','M2_16_41M_REPAIRED','M2_PILOT_CHAMPION')
    jobs=d['jobs']
    book=d['playbook']['rules']
    cost=d['cost']
    lines=['# B1 桥梁检查车结构改图与跨桥型试验','',
        '**engineering_release: false**','',
        '三辆 A1 车的带内 Z 向加速度频响均降至限值以内。采购运输费与工时仍强相关。'
        '本轮不能宣称三目标正交，也没有证据表明加入规则库能提高平均超体积。','',
        '## 原生对照','',
        '表中 Z、Y 为 2% 阻尼、1.5–3.0 Hz 的加速度频响峰值，单位 mm/s²/N。'
        'Z 沿走行方向，Y 竖直。挠度列为同风、同坡、同沉降、同约束下逐节点扣除空载后的最大比值。'
        '轨反力按同轨两座合计。K 列先列名义工况，再列 105% 载荷。缺测项以空线表示。','',
        '|车与状态|质量 kg|峰值 MPa|利用率|臂 / 跨挠度比|最小屈曲因子|最小轨反力 kN|最大轮载 kN|K / K105|Z / Y|',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name in names:
        job=jobs[name]
        for key,tag in [('before','改前'),('metrics','改后')]:
            m=job[key]
            proof='—' if m['k_105'] is None else f"{m['k_105']:.6f}"
            lines.append(f"|{job['origin']} {tag}|{m['kg']:.3f}|{m['stress_mpa']:.3f}|{m['peak_util']:.6f}|"
                  f"{m['live_arm']:.6f} / {m['live_bay']:.6f}|{m['lambda_cr']:.6f}|"
                  f"{m['rail_kn']:.6f}|{m['wheel_kn']:.6f}|{m['k_nom']:.6f} / {proof}|"
                  f"{m['frf']['Z']['acc']:.6f} / {m['frf']['Y']['acc']:.6f}|")
    lines+=['','A1 改前数据来自原封存证据。B1 对每个载荷组施加 0、+0.4、−0.4 mm 交替轨沉降，'
            '刚性支座直接施加竖向位移，弹性支座移动弹簧锚点。风向与横坡独立组合，零横坡合并。'
            '全部车型考虑 105% 额定工作荷载，包括制动与差动牵引。改前后静力包络覆盖范围有差别。'
            '局部集中载荷仍取 3.5 kN。模态使用零沉降额定预载，未对每一扰动重算预应力模态。','',
            '各批 ANSYS 18.0 均完成 36 阶走行、12 阶制动模态及逐工况双根特征屈曲。'
            '扩频列为选型后将频带扩至 1.35–3.30 Hz 的诊断。G1 在低频边界外仍有接近限值的峰。','',
            '|车型|静力集|错误 / 警告|扫掠余量 mm|轮架 / 结构净距 mm|G10 接触对|扩频 Z / Y|WLB 读回|',
            '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name in (*names,'M2_PILOT_CONTROL'):
        r=jobs[name]
        z,y=[r['band'][k]['expanded']['acc'] for k in 'ZY']
        lines.append(f"|{name}|{r['sets']}|{r['errors']} / {r['warnings']}|{r['walk_mm']:.4f}|"
           f"{r['gap_truck']:.4f} / {r['gap_structure']:.4f}|{r['g10']}|{z:.5f} / {y:.5f}|{r['archived']}|")
    lines+=['',f"全局 WLB 待归档数为 {d['pending']}。未通过筛查的原生对照或尝试为 {', '.join(d['nonpassing']) or '无'}。"
             '同桥初始车仅供比较。每辆改后车的 STEP 重导入均为零内部与桥体干涉，接触图单一连通分量。'
             '这不能证明多零件已经布尔融合为单一实体。接头表列出连通性所用的同材边和全部异材接触。'
             '全钢方案无钢铝隔离需求。','',
             '## 改图与成本','',
             '|车型|原子操作参数|L0 / L1 / L2 / L3|记录用时 s|关联 token|',
             '|---|---|---:|---:|---:|']
    for name in names:
        r=jobs[name]
        counts=' / '.join(str(r['first_counts'][k]) for k in ('L0','L1','L2','L3'))
        lines.append(f"|{name}|{', '.join(r['recipe'])}|{counts}|{r['executed_s']:.3f}|{r['transport']['total_tokens']}|")
    lines+=['','L0 统计提案，L1 统计单次搜索中不同物理哈希的梁解，L2 统计晋级，L3 统计原生尝试。'
            '用时为成功留档的搜索进程用时加对应 L3 用时，含求解锁排队。'
            '早期三次视觉接口因旧门架断言中断，改为读取实测底面后重启，复用原 SSE 并重放快速计算。'
            '秒数不含重启前的调试时段，不能据此推算连续冷启动用时。'
            '首个原生通过者是 G1。首轮进程启动于 01:24:24，首个结果写入于 01:38:33，含重启在内约 849 秒（本机时间，精度为秒）。'
            '冠军仅统计所属试次与晋级，其 token 与试验表有交集。','',
            'G1 保留钢铝分区，加大外弦和腹杆。G2 去除上部横向交叉撑，并调整下系杆和门腿。'
            '16.41 m 车保留两层配重，塔高增加 1000 mm，两臂各延长 450 mm，调整根弦、外弦和横撑。'
            '登车标高发生改变，需复核实际登车接口。','',
            '## 四臂试验','',
            '六种合成断面，种子 211 和 977，独立冷缓存，每次 24 个不同物理设计，起点与交互探测均计费。'
            '各臂共用同一组动作、约束和初值。可行率按 L1 统计，有解试次各送一个候选到 L2。'
            '首次可行取有解试次的中位数。无解试次的 HV 计零。按 (650000 元, 1400 小时, 1.2) 归一化，'
            '用精确矩形并集计算最小化 HV。不同试次并发，累计耗时为完成试次计时之和。','',
            '|方法|可行数 / 288|可行率|有解 / 12|首次可行|均值 HV|L2 通过|去重|拦截|请求 / 失败|token|SSE 秒|累计秒|',
            '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for k,r in p['arms'].items():
        c=r['sse']
        lines.append(f"|{k}|{r['feasible']}|{r['rate']:.2%}|{r['solved']}|{r['median_first']}|{r['mean_hv']:.9f}|"
                     f"{r['L2_pass']}|{r['duplicates']}|{r['vetoes']}|{c['calls']} / {c['errors']}|"
                     f"{c['total_tokens']}|{c['latency_ms']/1000:.3f}|{r['summed_seconds']:.3f}|")
    lines+=['',f"冠军来自 {champ['family']}，{ARMS[champ['arm']]}，种子 {champ['seed']}，"
            f"第 {champ['promoted']+1} 次评价。按归一化采购、工时、风险的 0.15、0.15、0.70 加权和选取 L2 通过者。"
            '该结果只验证一个未参与规则蒸馏的桥型。空规则库组的一次运行因上游中断而续跑，原始错误仍计入 SSE 成本。'
            '详见 [pilot_runs.json](m2_core/pilot_runs.json)。','',
            '## 三目标删减试验','',
            '按采购运输费、制造维护工时、扰动风险排列。Spearman 并列值采用平均秩，留存数按三维前沿的设计身份计。']
    for k,title in [('all_observations','全部可行记录'),('unique','物理哈希去重')]:
        a=p[k]
        lines+=['',f"**{title}**，n = {a['n']}。",'','|ρ|费用|工时|风险|','|---|---:|---:|---:|']
        for label,row in zip(('费用','工时','风险'),a['rho']):
            lines.append('|'+label+'|'+'|'.join(f'{x:.9f}' for x in row)+'|')
        lines+=['','依次删去单项目标的前沿留存为 '+'、'.join(f"{x['retained']}/{a['front']}" for x in a['drops'])+'。']

    lines+=['','合并不同需求时小车容易支配大车。下表分别在同一断面内求前沿，最后累加留存数。'
            'HV 差为规则库组减去无规则库组，按两次配对运行取均值。','',
            '|桥型|去重可行|前沿|删费用|删工时|删风险|召回次数|HV 差|','|---|---:|---:|---:|---:|---:|---:|---:|']
    for pair in p['matched_effects']:
        family=pair['family']
        a=p['by_family'][family]
        keep='|'.join(str(v['retained']) for v in a['drops'])
        lines.append(f"|{family}|{a['n']}|{a['front']}|{keep}|{pair['recalled']}|{pair['delta_hv']:+.8f}|")
    lines+=['','分桥型留存依次为 '+'、'.join(f"{x['retained']}/{x['front']}（{x['retained']/x['front']:.2%}）"
                 for x in p['family_stratified'])+'。这说明部分任务存在取舍，样本不足以证明正交或统计显著性。','',
            '## 规则与证据边界','',
            '规则从 35.4 m 五点链和三次原生修复中蒸馏。按轨数、非对称性、材料族、桥面宽与外轨间距之比、主控失效族筛选，'
            '同源族强制排除。检索前冻结，全部试验结束后更新。'
            'Beta(1,1) 加入一个来源任务成功记录。每次召回以直接采用的模型提案中是否有 L1 可行解记一次成败。'
            'α/(α+β) 仅描述历史任务效用，不能解释为结构安全概率或规则的因果贡献。','',
            '|规则|α|β|效用|召回|拦截|误拦|','|---|---:|---:|---:|---:|---:|---:|']
    for v in book:
        b=v['bayesian_stats']
        lines.append(f"|{v['rule_id']}|{b['alpha']}|{b['beta']}|{b['utility']:.6f}|{b['recalled']}|"
                     f"{b['anti_patterns_blocked']}|{b['false_blocks']}|")
    lines+=['','反例只拦截精确匹配的孤立修改。本轮未触发拦截，无法估计误拦率。'
            '多因素联合修改只能提供机制假设。35.4 m 的配重变化未被转换成不可用的第七个算子。'
            '即使没有召回规则，在线模型两次回答也可能不同。','',
            f"在线模型 gpt-6.1-sol 共 {cost['calls']} 次请求，{cost['errors']} 次上游错误、"
            f"{cost['unparsed']} 次返回无法解析的 JSON。完成流共 {d['successful_sse']['total_tokens']} token，"
            f"错误流另报告 {d['failed_sse']['total_tokens']} token。合计输入 {cost['prompt_tokens']}、输出 "
            f"{cost['completion_tokens']}、总计 {cost['total_tokens']}，累计请求延时 {cost['latency_ms']/1000:.3f} 秒。"
            '按接口 usage 计数，含重试，不能视为实际账单。','',
            '采购模型按材质与截面分组，对 6、9、12 m 棒材采用降序最佳适配和整支缩档，板材按 1.5 m 宽矩形毛坯旋转排样，'
            '锯缝 3 mm。超 12 m 连续件按整米定制加价，未假定额外拼接。运费按既有分段和 5 t 吊装阈值估算。'
            '工时取切口周长及假定焊缝路径、4 mm/s、30% 作业率、十次检修和一次绝缘件更换。'
            '费率、焊缝与维护计划均属研究假设，缺少厂家报价、工艺评定和现场工时校准。','',
            'L1 采用集中质量梁、两套约束、压缩几何功 Ritz 投影和离散改图差分。伴随量仅为固定拓扑额定节点竖向位移对根弦壁厚的导数。'
            'L2 对开放拓扑拒用代理预测，使用 Navier 板、三维变形包络及门架筛查。视觉意见仅供核查。'
            'L3 未覆盖焊趾疲劳、局部屈曲、非线性失稳、紧固件承载、轮轨接触细节、人体步态及现场试验。','',
            '## 复核','',
            '补充存储检查中，归档测试通过 26/26。入口清单测试通过 9/10，已有的 run_step1_pigp_v4.py 在扫描范围内，但未列入既有清单。保留原脚本和测试。','',
            '连接 WLB，在仓库根目录用求解环境执行 '+chr(96)+'python -B -X utf8 -m IntelligentDesignEngine.deep_span.m2_core.run_m2_core_verify --offline'+chr(96)+'。'
            '原始回执和原生结果位于 '+chr(96)+str(d['run_root'])+chr(96)+'。'
            '证据索引见 [deep_span_m2_core_evidence.json](deep_span_m2_core_evidence.json)。','']
    return '\n'.join(lines)
