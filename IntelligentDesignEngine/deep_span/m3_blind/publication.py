"""Full-precision tables for Origin. Display rounding only in the narrative."""
import io
import csv
from . import require
from .statistics import tag
from .protocol import IDS


def csv_bytes(rows):
    buf=io.StringIO(newline='')
    writer=csv.DictWriter(buf,fieldnames=list(rows[0]),lineterminator='\r\n')
    writer.writeheader()
    for r in rows:
        require(r.keys()==rows[0].keys(),'CSV schema')
        writer.writerow({k:int(v) if type(v) is bool else v for k,v in r.items()})
    return buf.getvalue().encode('utf-8-sig')


def flatten(r):
    return {k:v for k,v in r.items() if not isinstance(v,(list,dict))}


def tests(t):
    return dict({k:v for k,v in t.items() if k not in ('ci','delta')},lo=t['ci'][0] if t['ci'] else None,hi=t['ci'][1] if t['ci'] else None,
                **dict(zip(IDS,t['delta'])))


def drop(name,row):
    return dict(scope=name,n=row['n'],front=row['front'],
                **{f'rho{i+1}{j+1}':x for i,r in enumerate(row['rho']) for j,x in enumerate(r)},
                **{f'kept{i+1}':v['retained'] for i,v in enumerate(row['drops'])},
                **{f'loss{i+1}':1-v['fraction'] if v['fraction'] is not None else None
                   for i,v in enumerate(row['drops'])})


def short(t):
    return dict(tag=tag(t),family=t['family'],seed=t['seed'],**t['summary'],**t['counts'],
                vetoed=len(t['vetoes']),elapsed_s=t['elapsed_s'])


def frequencies(r):
    return {f'{band}_{k}_{u}':v[u] for k in 'ZY' for band,v in
            [('primary',r['metrics']['frf'][k]),('expanded',r['metrics']['wide'][k])] for u in ('acc','drive')}


def tables(data,trials,local,shadows,emit):
    def write(name,rows):
        emit('origin_csv/'+name+'.csv',csv_bytes(rows))
    blind=data['blind']
    write('arms',[flatten(v) for v in blind['arms']])
    write('bridge_arm',blind['family'])
    write('runs',[dict(arm=t['arm'],pre_model_evaluations=t.get('probe_count'),
                       direct_model_evaluations=len(t['meta'].get('used',[])),**short(t)) for t in trials])
    write('paired_holm',[tests(r) for r in blind['comparisons']])
    write('tradeoffs',[drop(k,v) for k,v in dict(pooled=blind['pooled'],pooled_unique=blind['pooled_unique'],
                                **blind['within'],**blind['arm_within']).items()])
    write('candidates',[dict(run=tag(t),index=r['index']+1,physics_sha256=r['physics_sha256'],
          stage='control' if t['arm']<3 else 'probe' if r['index']<t['probe_count'] else
                'model' if r['index'] in t['meta']['used'] else 'mutation',
          recipe='|'.join(r['recipe']),L1=r['feasible'],L2=r['l2']['verdict'] if r['l2'] else 'NA',
          active=r['active'],f1=r['objectives'][0],f2=r['objectives'][1],f3=r['objectives'][2],
          seconds=r['seconds'],**frequencies(r)) for t in trials for r in t['rows']])
    write('sequential',[dict(order=t['order'],position=t['position']+1,layer=t['layer'],**short(t)) for t in local])
    mem=[]
    pairs=[]
    for r in data['memory']:
        v=flatten(r)
        for ref in ('M0','M1'):
            for k in ('hv','rate','first25'):
                t=r[k+'_vs_'+ref]
                pairs.append(dict(order=r['order'],layer=r['layer'],metric=k,vs=ref,
                                  **tests({i:t[i] for i in ('delta','estimate','p','extreme','ci','n')})))
                if k=='hv':
                    v.update({j+'_vs_'+ref:x for j,x in flatten(t).items()})
        mem.append(v)
    write('memory',mem)
    write('memory_paired',pairs)
    if shadows:
        write('veto_audit',[dict(run=run,physics_sha256=sha,recipe='|'.join(row['recipe']),
              L1=row['feasible'],false_block=row['verified'],active=row['active'],f3=row['objectives'][2],
              **frequencies(row)) for (run,sha),row in shadows.items()])
    write('native',[dict(family=q['family'],stratum=q['stratum'],arm=q['arm'],seed=q['seed'],index=q['index']+1,
          L1=q['L1'],L2=q['L2'],L3=q['L3'],fused_solids=q['fusion']['output_solids'],
          valid_union=q['fusion']['valid'],one_solid=q['fusion']['one_solid'],
          physics_sha256=q['physics_sha256'],recipe='|'.join(q['recipe']),
          **{k:q[k] for k in ('static_sets','walking','braking','errors','warnings','pending','components',
            'vehicle_solids','g10','internal_mm3','bridge_mm3','walk_mm','portal_mm','truck_mm','structure_mm','hits')},
          **{k:q['metrics'][k] for k in ('kg','peak_util','stress_mpa','rail_kn','wheel_kn','lambda_cr','k_nom','k_105')},
          **{f'{band}_{axis}_{k}':q['band'][axis][band][k] for axis in 'ZY'
             for band in ('nominal','expanded') for k in ('acc','hz')},
          **{'check_'+k:v for k,v in q['checks'].items()}) for q in data['native']])
    write('sse',[flatten(r) for r in data['receipts']])
    conflicts=[]
    for v in data['native']:
        for a,b,k,l,volume in v['internal_pairs']:
            conflicts.append(dict(family=v['family'],kind='internal',first=a,second=b,
                                  first_type=k,second_type=l,volume_mm3=volume))
        for a,b,volume in v['bridge_pairs']:
            conflicts.append(dict(family=v['family'],kind='bridge',first=a,second=b,
                                  first_type=None,second_type=None,volume_mm3=volume))
        for i,part,k,volume in v['sweep_hits']:
            conflicts.append(dict(family=v['family'],kind='sweep',first=i,second=part,
                                  first_type='envelope',second_type=k,volume_mm3=volume))
    if conflicts:
        write('native_conflicts',conflicts)


def fmt(x,n=5):
    return '—' if x is None else f'{x:.{n}f}'


def wtl(q):
    return '/'.join(str(q[k]) for k in ('wins','ties','losses'))


def report(data):
    b=data['blind']
    safety=data['safety']
    strict=data['strict_union']
    ci=strict['ci']
    interval=f"Wilson 95% 区间 [{ci[0]:.4%}, {ci[1]:.4%}]。" if ci else '无可计算区间。'
    lines=['# C1 独立合成断面盲测与原生核验','','**engineering_release: false**','',
           '协议内容 SHA-256 为 `'+data['protocol_sha256']+'`。冻结时间为 '+data['frozen_utc']+'。'
           '原始索引见 [证据文件](deep_span_m3_blind_evidence.json)，[协议](m3_blind/protocol_frozen.json)和'
           '[全精度表](m3_blind/origin_csv/)保留可复核数值。','',
           '## 四臂盲测','',
           '12 个横向桥面断面与历史几何去重，共用图生成器。每族每臂按 313、719 两个种子冷启动，每次计费 24 个物理哈希。'
           '首次可行在 L1 满足后立即检验 L2，任一种子通过计该族有解。下表中位数只计成功试次，检验另将无解记为第 25 次。'
           '网络等待和共享机器负载会影响时间，四臂分批调度，秒数不宜作硬件无关推断。','',
           '|臂|族 /12|双种子均解|试次 /24|L1 /576|L2 /576|可行率|HV|首次序号中位数|首次秒中位数|平均总秒|扩频超限 / L2|',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for x in b['arms']:
        lines.append(f"|A{x['arm']}|{x['solved']}|{x['both']}|{x['runs']}|{x['L1_pass']}|{x['verified']}|"
                     f"{x['rate']:.2%}|{x['hv']:.8f}|{fmt(x['first'],1)}|{fmt(x['first_s'],3)}|"
                     f"{x['elapsed_s']:.3f}|{x['wide_exceed']} / {x['verified']}|")
    lines+=['']+[f"- A{x['arm']} 为 `{x['name']}`。" for x in b['arms']]
    lines+=['','### 结果解释','',
        '平面规则组 A2 覆盖了全部 12 族，平均 HV 在四臂中最高。A4 比 A3 多解一个桥族，'
        '没有检验在预注册的 Holm 校正后达到 0.05。候选通过率不能替代桥族覆盖率。'
        f"全部 {sum(x['L1_pass'] for x in b['arms']):,} 个 L1 通过记录也都通过了 L2，L2 在本样本中未额外剔除候选。"
        f"其中 {sum(x['wide_exceed'] for x in b['arms'])} 个在扩频诊断中超限，统计单位为候选记录，含跨试次重复的物理设计。",'',
        '按实际在线请求中的探测数量分解首次可行来源，属于执行审计。']
    for x in b['arms'][2:]:
        lines.append(f"- A{x['arm']} 的 {x['runs']} 次成功中，{x['first_before_model']} 次在发起请求前已通过，"
                     f"{x['first_direct']} 次由模型直接提案首次通过，其余来自后续变异。"
                     f"模型提案实际新增 {x['used']} 个评价，其中 {x['direct_verified']} 个通过 L2。")
    lines+=['','A4 在 F01 两个种子上因前置拦截与去重，只取得 5 个有效单变量探测，少于协议目标 7 个。'
            '两次均保留两组四格交互，搜索预算仍为 24。两个在线组在 F01、F02、F04 均未解。'
            'A4 在 F03 的首次通过发生在变异阶段。不能把整个在线臂的首次可行或前沿改善直接归因于模型。']
    lines+=['','各格依次为通过 L2 的候选数（分母 48）、成功试次和平均 HV。','',
            '|桥族|A1|A2|A3|A4|','|---|---:|---:|---:|---:|']
    for fid in IDS:
        lines.append('|'+fid+'|'+''.join(f"{r['verified']} · {r['runs_solved']} · {r['hv']:.7f}|"
                     for r in b['family'] if r['family']==fid))
    lines+=['','所有检验均按桥族配对。12 个差值穷举 4,096 种符号，按双侧绝对均值计尾概率。'
            '95% 区间为 30,000 次桥族重采样的百分位区间。主终点 5 项与次终点 50 项分别作 Holm 校正。'
            '缺失配对保留校正名额，未作插补。单一桥族的双种子设计合并后按物理哈希去重计算秩相关与删项留存。','',
            '|差值|有解族比例|可行率|HV|首次序号|总秒|ρ12|ρ13|ρ23|留存1|留存2|留存3|','|---|'+'---:|'*11]
    for pair in dict.fromkeys(r['contrast'] for r in b['comparisons']):
        lines.append('|'+pair+'|'+''.join(fmt(r['holm'],8)+'|' for r in b['comparisons'] if r['contrast']==pair))
    unavailable=sum(x['p'] is None for x in b['comparisons'])
    significant=[x['contrast']+' '+x['metric'] for x in b['comparisons'] if x['holm'] is not None and x['holm']<=.05]
    lines+=['',f"表内为校正后 p 值。缺失 {unavailable} 项。校正后 p ≤ 0.05 的项目为 "+('、'.join(significant) or '零项')+'。',
            '有解率和候选率、HV 以高为优，首次序号与秒数以低为优。未达显著性不能证明等效。'
            '跨族在线学习引入到达依赖，置换检验穷举是精确的，交换性和自助区间覆盖率仍有条件。','',
            '主要差值与次要差值的 95% 区间均为逐项区间，未做多重区间校正。下表给出同一比较族内的效应量。'
            '首次序号与总秒数均包含无解试次。秩相关和留存的全部差值见 [配对表](m3_blind/origin_csv/paired_holm.csv)。','',
            '|比较|量|均差|95% 区间|极端数 /4096|Holm p|',
            '|---|---|---:|---:|---:|---:|']
    for r in b['comparisons']:
        if r['metric'] in ('solved','rate','hv','first25','elapsed_s'):
            lines.append(f"|{r['contrast']}|{r['metric']}|{r['estimate']:+.8f}|"
                         f"[{r['ci'][0]:.8f}, {r['ci'][1]:.8f}]|{r['extreme']}|{r['holm']:.10f}|")
    lines+=['','## 三目标取舍','',
            'f1 为采购运输估算元，f2 为制造维护估算小时，f3 为最大归一化需求。HV 参考点为 (650000, 1400, 1.2)。'
            '以下给出对称矩阵上三角与逐项删除后的留存数。完整矩阵及损失率见 [取舍表](m3_blind/origin_csv/tradeoffs.csv)。','',
            '|样本|n|ρ12|ρ13|ρ23|三维前沿|删 f1|删 f2|删 f3|','|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name,r in dict(pooled=b['pooled'],unique=b['pooled_unique'],**b['within']).items():
        d=drop(name,r)
        lines.append(f"|{name}|{r['n']}|"+''.join(fmt(d[k])+'|' for k in ('rho12','rho13','rho23'))+
                    f"{r['front']}|"+''.join(str(x['retained'])+'|' for x in r['drops']))
    arm=b['arms'][-1]
    lines+=['','合并不同需求的前沿易由小车主导。不能从合并相关系数推出同桥目标独立。','',
        '## 记忆与误拦','',
        f"A4 前置拦截请求 {arm['requests']} 次，按试次内物理哈希去重后 {arm['blocks']} 个。独立复算显示真拦 "
        f"{arm['true_blocks']} 个、误拦 {arm['false_blocks']} 个。反事实复算不进入搜索预算或记忆。"
        '真拦指复算未通过 L2（含 L1 失败），不证明原生不安全。两次误拦均为 F04 的同一 tie_60 改图，分属两个种子。'
        '该桥族的 A4 没有其他通过记录。误拦证实错失可行候选，不能据此回填一次搜索成功。','',
        '每种顺序逐层按历史前缀检索，种子分离。M0 至 M4 依次为无记忆、最近三条、等权物理距离、贝叶斯更新、更新加拦截。'
        '每次仍计 24 个不同设计，复用同桥同种子已计算的相同物理响应。序号含失败罚值 25。'
        '胜平负、最大贡献和双侧 p 均按桥族 HV 差统计。贡献以绝对差之和为分母，净差分母另列于 CSV。'
        '汇总先对种子和顺序平均，再配对 12 族。记忆检验均属探索性。','',
        '|顺序|层|HV|可行率|序号|对 M0 胜平负|贡献 %|p|对 M1 胜平负|贡献 %|p|反例召回 / 真拦 / 误拦|',
        '|---|---|---:|---:|---:|---|---:|---:|---|---:|---:|---|']
    for r in data['memory']:
        lines.append(f"|{r['order']}|M{r['layer']}|{r['hv']:.7f}|{r['rate']:.2%}|{r['first25']:.3f}|"+
            ''.join(f"{wtl(t)}|{fmt(t['share'],2)}|{fmt(t['p'],7)}|" for t in (r['hv_vs_M0'],r['hv_vs_M1']))+
            f"{r['recalled']} / {r['true_blocks']} / {r['false_blocks']}|")
    m4=[r for r in data['memory'] if r['layer']==4]
    pooled=data['memory'][-5:]
    lines+=['','与 M0 相比，M4 三个顺序的 HV 均差依次为 '+
        '、'.join(f"{r['hv_vs_M0']['estimate']:+.8f}" for r in m4[:3])+'。'
        f"相对 M3，M4 汇总 HV 变化 {pooled[4]['hv']-pooled[3]['hv']:+.8f}，"
        f"候选可行率变化 {100*(pooled[4]['rate']-pooled[3]['rate']):+.3f} 个百分点。"
        '这些差异包含改动后后续检索历史的变化。','',
        '下表列出绝对贡献最大的桥族。若正负相抵，单族变化量与净变化量之比可超过 100%。'
        '没有变化或净差为零时相应占比无定义。','',
        '|层|相对|最大桥族|占绝对变化 %|占净变化绝对值 %|','|---|---|---|---:|---:|']
    for r in pooled:
        for ref in (0,1):
            t=r['hv_vs_M'+str(ref)]
            lines.append(f"|M{r['layer']}|M{ref}|{t['max_family'] or '—'}|{fmt(t['share'],4)}|{fmt(t['net_share'],4)}|")
    lines+=['',f"消融共计 {data['memory_L1']} 个预算内评价，其中 {data['memory_replayed']} 个为相同设计的确定性回放。"
        '回放仅用于消融，后续排序、入库和检索从本层历史独立重建。在线组和消融组的提案器不同，二者不可直接相减解释为语言模型贡献。','',
        '## 原生复核','',
            '按各分层 L2 前沿归一化加权和择优，权重 0.15、0.15、0.70。四项同时锁定，不替补。'
            '2% 阻尼，走行 36 阶、制动 12 阶。按走行预载模态重构左右平台单位力峰值，单位 mm/s²/N，依次为 Z 和 Y。'
            '频带为 1.5–3.0 Hz 和 1.35–3.30 Hz。限值 6 只用于主带。','',
            '|桥族|臂 / 种子 / 序号|集数|主带 Z/Y|扩频 Z/Y|内 / 外干涉 mm³|连通分量|扫掠 mm|结构净距 mm|G10 接触|L3|',
            '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|']
    for r in data['native']:
        bands=['/'.join(fmt(r['band'][a][k]['acc'],6) for a in 'ZY') for k in ('nominal','expanded')]
        lines.append(f"|{r['family']}|A{r['arm']} / {r['seed']} / {r['index']+1}|{r['static_sets']}|{bands[0]}|{bands[1]}|"
                f"{r['internal_mm3']} / {r['bridge_mm3']}|{r['components']}|{r['walk_mm']:.4f}|{r['structure_mm']:.4f}|"
                f"{r['g10']}|"+('PASS' if r['L3'] else 'FAIL '+','.join(k for k,v in r['checks'].items() if not v))+'|')
    diagnostic=next(x['band']['Z'] for x in data['native'] if x['family']=='F06')
    lines+=['',f"F06 的 Z 向带内最大值 {diagnostic['nominal']['acc']:.6f} 位于主带下边界。"
            f"扩频后最大值为 {diagnostic['expanded']['acc']:.6f}，仍落在下边界 {diagnostic['expanded']['hz']:.2f} Hz。"
            '该值已超过 6，无法据此确定更低频率下的真实峰顶。扩频超限不改变主带判据，也不另算一次假通过。','',
            'F06 的 P01602 环形系杆与两根平台立柱、两段栏杆和一处回折段发生干涉。'
            '受载通行组合门槛同时检查静态实体冲突，不能把该门槛失败一概解释为人体扫掠碰撞。'
            '每一处干涉的零件与体积见 [原生冲突表](m3_blind/origin_csv/native_conflicts.csv)。','',
            f"4 名候选均通过 L1 与 L2。硬约束假通过 {safety['k']}/{safety['n']}，Wilson 95% 区间 "
            f"[{safety['ci'][0]:.4%}, {safety['ci'][1]:.4%}]。仅描述分层择优样本。"
            '每批 v180 均为零警告、零错误，WLB 读回后 pending 为 0。各载荷逐项提取两根屈曲特征值，'
            '非零横坡与风向解耦，轨沉降 0、±0.4 mm，另含 105% 工作载荷。','',
            '连通性来自 STEP 重导入后的装配接触图，接触不能证明焊接或紧固承载。附加诊断只在内存中对车辆零件做布尔并集，'
            '不改变多零件交付文件和预注册判据。以下依次列出融合后实体数、拓扑有效性与体积守恒单实体判定。','',
            *[f"- {r['family']} 为 {r['fusion']['output_solids']}、{r['fusion']['valid']}、{r['fusion']['one_solid']}。"
              for r in data['native']],'',
            f"额外要求布尔单实体时，已完成诊断的样本中有 {strict['k']}/{strict['n']} 项未通过。{interval}"
            '该附加分析未预注册。即使接触图连通，也不能据此宣称已得到单一有效实体。','',
            '人体按连续扫掠包络检验，未模拟实际步态。梁模型仍缺少局部屈曲、疲劳、非线性接触、现场试验与成本标定。','',
            '## 模型与复核','']
    for name,c in data['cost'].items():
        lines.append(f"- {name} 共 {c['calls']} 次，失败 {c['errors']} 次，响应不可用 {c['unusable']} 次，"
                     f"输入 {c['prompt_tokens']}、输出 {c['completion_tokens']}、已报告总量 {c['total_tokens']} token，"
                     f"用量未知 {c['unknown_usage']} 次，累计请求 {c['latency_ms']/1000:.3f} 秒。")
    lines+=['',f"中断记录 {len(data['interruptions'])} 份。累计请求时间包含失败响应，与并发墙钟不同。"
            '使用 gpt-6.1-sol 流式响应，模型服务的训练数据不可审计，盲测限于本地证据和可见提示。'
            '贝叶斯效用只描述历史干预结果，联合动作及随机响应不能识别单因素因果效应。','',
            '连接 WLB 后在仓库根目录运行 `python -B -X utf8 -m IntelligentDesignEngine.deep_span.m3_blind.run_m3_blind_verify --offline`。'
            '核验会重放提案、成本与统计，校验封存记录、STEP、扫掠结果、原生二进制与归档回执。无需凭据，不重新启动求解。','']
    return '\n'.join(lines).encode('utf8')

