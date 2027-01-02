"""Frozen V5.2 inputs only. No solver, proposal or CAD session is created here."""
from __future__ import annotations
from dataclasses import dataclass
from collections import Counter
from statistics import NormalDist,mean
from pathlib import Path
import hashlib,math,csv,json,sys
from guard import OUT,SRC,ROOT,AUDIT,WORK,sha,load,jwrite,digest
OPJU='V52_Ch4_Ch6_ThesisFigures_Origin2024.opju'
XLSX='V52_Ch4_Ch6_SourceData.xlsx'
FIG=dict(zip(('51','52','53','54','55'),(
    'Fig5_1_V52_Evolution15_FairAblation','Fig5_2_V52_Blind6_FourIntent_5Axis',
    'Fig5_3_V52_OpenNegotiation8','Fig5_4_V52_M1_NLGEOM_BucklingAttr',
    'Fig5_5_V52_NonUniform_4K_Clearance_Composite')))
TITLE=dict(zip(FIG,('十五桥六组配对消融、内环接收与跨桥归因','未见桥泛化及同桥多意图的工程差异',
    '开放图语法候选的前沿归属与偏好反转','屈曲偏差分解、法兰站校核与局部敏感性',
    '变高桁架与混合腹杆构型的几何和受载净距复核')))
L=SRC/'v52_live'
A=SRC/'v52_native_cae'
C=SRC/'v52_native_cad'
K=A/'buckling_attribution'
M=A/'m1_nlgeom_unified'
SOURCES={'E':L/'v52_evolution15/v5_evolution_results.json','V':L/'stage2_v52_verification.json',
 'O':SRC/'evolution15_v51/v5_evolution_results.json','B':L/'v52_blind6/v52_blind6_results.json',
 'N':L/'v52_negotiation8/v5_negotiation_results.json','F':L/'v52_negotiation8/v5_pareto_frontier.csv',
 'A':A/'stage3a_v52_native_cae_summary.json','K':K/'envelopes.csv','P':K/'by_state.csv','R':K/'attribution.json',
 'M':M/'stations.csv','G':M/'factory_groups.csv','X':M/'factory_checks.json','Y':M/'verdict.json','S':M/'sensitivity.csv',
 'C':C/'stage3b_v52_native_cad_summary.json','D':C/'geometry_comparison.csv','I':C/'render_index.json',
 'H':A/'non_uniform_native/native_vs_python.csv','T':A/'deformed_clearance/obstacles.csv'}
def source_registry():
    return {k:dict(path=p.relative_to(ROOT).as_posix(),sha256=sha(p),size=p.stat().st_size)
            for k,p in SOURCES.items()}
def near(a,b):
    assert math.isclose(a,b,abs_tol=1e-10,rel_tol=2e-10),(a,b)
def js(k):
    d=load(SOURCES[k])
    assert d['engineering_release'] is False,k
    return d
def rows(k):
    with SOURCES[k].open(encoding='utf-8-sig',newline='') as f:
        rr=list(csv.DictReader(f))
    assert rr and all(r.get('engineering_release','').lower()=='false' for r in rr),k
    return rr
def unique(items):
    seq=list(items)
    assert len(seq)==1,len(seq)
    return seq[0]
@dataclass
class Table:
    name:str
    title:str
    source:str
    headers:list
    rows:list
    note:str
    code:str
tables={}
def add(code,name,title,source,headers,data,note):
    records=[list(row) for row in data]
    headings=headers.split('|')
    assert records and all(len(row)==len(headings) for row in records),name
    assert all(key in SOURCES for key in source.split()),source
    assert name not in tables and name.isascii() and len(name)<=18
    assert all(not isinstance(x,float) or math.isfinite(x) for row in records for x in row)
    tables[name]=Table(name,title,source,headings,records,note,code)
    return records
E,V,O,B,N,A0=map(js,('E','V','O','B','N','A'))
assert E['status']==B['status']==N['status']=='complete'
assert not E['mock_llm'] and not B['mock_llm'] and V['mode']=='live'
assert not V['blind_strict_success'] and V['all_trials_verified']
old_record=unique(r for r in V['historical'] if r['version']=='V5.1')
assert hashlib.sha256(SOURCES['O'].read_bytes().replace(b'\r\n',b'\n')).hexdigest()==old_record['evolution_file_sha256_lf']
rule,collab,causal,nomemory,nsga,free=arms=(
    'Strong_Rule','V52_NeuroSymbolic_Collab','V5_OnlineCausal_DualLoop',
    'Standardized_NoMemory_LLM','Hybrid_NSGA_II','FreeForm_NoGrammar_LLM')
arm_name=dict(zip(arms,['强规则','神经符号协同','在线因果双环','标准化无记忆','混合 NSGA-II','自由提案']))
cases=sorted({t['case_id'] for t in E['trials']})
assert len(cases)==15 and V['evolution']['b15_complete']
assert len(E['trials'])==len(arms)*len(cases)
assert {(r['case_id'],r['arm']) for r in E['trials']}=={(c,a) for a in arms for c in cases}
paired=add('51','Paired','十五桥配对试验记录','E','桥号|方法|可行标记|首可行槽|入选槽|最优合格效用|实际评价数|内环实评|严格改善',
    ([r['case_id'],r['arm'],int(r['feasible']),r['first_feasible'],r['selected_slot'],r['best_feasible_utility'],
        r['evaluated_designs'],r['inner_loop_confirmations'],r['inner_loop_improvements']] for r in E['trials']),
    '每桥六组各一行。可行标记取 1 或 0。无可行解时不填效用，入选槽保留原记录。')
def wilson(k,n):
    z=NormalDist().inv_cdf(.975)
    p=k/n
    d=z*math.sqrt((p*(1-p)+z*z/(4*n))/n)
    return (0. if k==0 else (p+z*z/(2*n)-d)/(1+z*z/n),1. if k==n else (p+z*z/(2*n)+d)/(1+z*z/n))
def arm_row(arm):
    x=E['summary'][arm]
    k,n=x['successes'],x['n']
    assert n==len(cases) and k==sum(r[2] for r in paired if r[1]==arm)
    lo,hi=x['wilson_95']
    for u,r in zip((lo,hi),wilson(k,n)):near(u,r)
    near(x['success_rate'],k/n)
    return [arm,arm_name[arm],k,n,x['success_rate']*100,100*lo,100*hi]
arm_stats=add('51','Arms','六种方法的可行率与区间','E V','方法|简称|可行桥数|完整桥数|可行率 (%)|下限 (%)|上限 (%)',
    map(arm_row,arms),'Wilson 95% 二项区间由原始成功数独立复核。各组共享同一批桥，区间不表示组间差值。')
tests=V['statistics']['rows']
primary=unique(r for r in tests if r['arm_a']==collab and r['arm_b']==free and r['endpoint']=='feasible')
p_holm=primary['holm_p']
assert V['statistics']['design']['exploratory'] and primary['significant']
ordered=sorted((r for r in tests if r['p_raw'] is not None),key=lambda r:r['p_raw'])
assert len(ordered)==V['statistics']['tested']
running=0.
for i,r in enumerate(ordered):
    running=max(running,min(1.,(len(tests)-i)*r['p_raw']))
    near(running,r['holm_p'])
add('51','Holm','配对比较与多重检验校正','V','前组|后组|终点|配对数|非零差|原始 p|Holm p|显著标记',
    ([r['arm_a'],r['arm_b'],r['endpoint'],r['n'],r['nonzero'],r['p_raw'],r['holm_p'],int(r['significant']) if r['p_raw'] is not None else None] for r in tests),
    '按全部探索性比较一起校正，空层仅校正时按 1 计。可行率的协同对自由提案比较不能解释为优于强规则。')
inner=[]
for version,trialset in [('V5.1',O),('V5.2',E)]:
    for t in trialset['trials']:
        if t['arm'] not in ([causal] if version=='V5.1' else [causal,collab]):continue
        for r in t['trace']:
            if r['loop_mode']!='INNER_LOOP_PIGP_LOCAL' or not r['evaluated']:continue
            pre,post=r['metrics_before'],r['metrics_after']
            ok=post['hard_gates_passed']
            if version=='V5.1':
                before,after=pre['mass_kg'],post['mass_kg']
                metric='质量 (kg)'
                status='过门槛后增重' if ok and after>before else '过门槛后减重' if ok and after<before else '同质量' if ok else '硬门槛未过'
                accepted=None
                # The old log has no acceptance flag. Validate subsequent parent use separately.
                later=[q for q in t['trace'] if q['slot']>r['slot']]
                follows=None if not later else int(later[0]['parent_slot']==r['slot'])
            else:
                before,after=pre['intent_utility'],post['intent_utility']
                metric='五维效用'
                accepted=int(r['accepted'])
                follows=None
                near(after-before,r['actual_utility_delta'])
                assert bool(accepted)==bool(r['strict_improvement'])==bool(ok and after<before)
                status='严格改善' if accepted else '实评拒收'
            inner.append([version,t['arm'],t['case_id'],r['slot'],r['parent_slot'],int(ok),metric,before,after,
                          after-before,status,accepted,follows])
add('51','InnerLog','内环实评与父方案对照','O E','版本|组别|桥号|槽号|父槽号|过门槛|评价量|父方案|新候选|变化量|判定|接收标记|下一槽承接',
    inner,'旧版仅取在线因果组，日志无接收字段。下一槽承接按父槽号核实，末槽留空。新版仅含两学习组实评。')
oldpass=[r for r in inner if r[0]=='V5.1' and r[5]]
oldbad=[r for r in oldpass if r[9]>0]
new_eval=[r for r in inner if r[0]=='V5.2']
allarm=V['evolution']['by_arm']
def inner_case(a):
    d=allarm[a]
    sub=[r for r in new_eval if a=='all' or r[1]==a]
    assert d['inner_confirmations']==len(sub) and d['strict_improvements']==sum(r[11] for r in sub)
    assert d['accepted_without_benefit']==sum(r[11] and r[9]>=0 for r in sub)
    near(d['inner_loop_strict_improvement_rate'],d['strict_improvements']/len(sub))
    return [d['strict_improvements'],len(sub)]
def fraction(label,meaning,k,n):return [label,meaning,k,n,k/n*100]
oldn=len({r['case_id'] for r in O['trials']})
d0=allarm['all']
pi=add('51','Inner','内环接收条件与改善率','O E V','范围|统计口径|次数|分母|比例 (%)',[
    fraction('V5.1 在线因果','过门槛后相对父方案增重',len(oldbad),len(oldpass)),
    fraction('V5.2 两组','无收益接收 / 实评',d0['accepted_without_benefit'],len(new_eval)),
    fraction('V5.2 两组','严格改善 / 实评',*inner_case('all')),
    fraction('V5.2 协同','严格改善 / 实评',*inner_case(collab)),
    fraction('V5.2 在线因果','严格改善 / 实评',*inner_case(causal))],
    '旧版按质量比较过门槛的候选，新版按五维效用比较全部实评。两版评价量与分母不同，不能直接相减。')
def attributes(label,d,n):
    single=d['measured_single']
    control=d.get('measured_single_control')
    loo=d['measured_leave_one_out']
    direct=single+(control or 0)+loo
    addi=d['conditional_additive_estimate']
    total=direct+addi
    assert total==sum(d.values())
    return [label,n,single,control,loo,direct,addi,total,100*direct/total,100*addi/total]
attr=add('51','Attribution','跨桥原子归因构成','O E V','版本|完整桥|单动作|单动作对照|留一|直接|加性|总计|直接 (%)|加性 (%)',
    [attributes('V5.1',O['attribution_counts'],oldn),attributes('V5.2',E['attribution_counts'],len(cases))],
    '直接项含单动作、单动作对照、留一实测。旧版无单动作对照字段。条件加性分配不等于独立效应。')
near(attr[0][8],old_record['direct_share']*100)
near(attr[1][8],E['direct_counterfactual_share']*100)
assert attr[1][5]==d0['attribution']['direct'] and attr[1][7]==d0['attribution']['total']
rise=attr[1][8]-attr[0][8]

# Blind records. There are lists of 216 load IDs, plus minima by obstacle, not 216 measured distances.
vb=V['blind']
blindcases=sorted({t['case_id'] for t in B['trials']})
assert len(blindcases)==vb['bridges']==6 and len(B['trials'])==vb['all_cells']==15
assert not vb['balanced_results_filled_from_other_intents'] and not vb['retuned_after_outcomes']
intents={'balanced':'均衡','lightweight':'轻量化','economy_efficiency':'经济效率','high_wind_reserve':'高风储备'}
represent=B['one_bridge_four_intents'][0]
rep=represent['case_id']
def blind_key(t):
    return t['case_id'],t['arm'],t['intent']['name'] if isinstance(t['intent'],dict) else t['intent']
selected={blind_key(r):r['audit'] for r in B['selected_clearance']}
bkeys={blind_key(t):t for t in B['trials']}
ref={blind_key(t):t for t in vb['designs']}
failures={blind_key(t):t['last_measured_failures'] for t in vb['failures']}
assert set(bkeys)==set(ref)==(set(selected)|set(failures)) and not (set(selected)&set(failures))
assert failures[rep,collab,'balanced']==['FRF_Z']
assert vb['balanced_wins']==0 and vb['balanced_losses']==vb['balanced_joint_feasible']
metric_keys=['mass_kg','cost_rmb','fab_hours','safety_reserve']
def blind_row(key):
    t=bkeys[key]
    metrics=t['selected_metrics'] or {}
    values=[metrics.get(k) for k in metric_keys]
    low=selected[key]['min_loaded_clearance_mm'] if key in selected else None
    assert low==ref[key].get('loaded_min_mm')
    assert t['feasible']==ref[key]['passed']==(key in selected)
    if t['feasible']:
        for k in metric_keys+['intent_utility']:
            near(metrics[k],ref[key]['metrics'][k])
        near(t['best_feasible_utility'],metrics['intent_utility'])
        assert metrics['structural_graph_sha256']==selected[key]['structural_graph_sha256']
    else:
        assert all(w is None for w in values) and t['best_feasible_utility'] is None
    return [*key,int(t['feasible']),t['best_feasible_utility'],*values,low,','.join(failures.get(key,[])) or None]
blindrows=add('52','Blind','六桥盲测与代表桥追加意图','B V','桥号|组别|意图|可行标记|效用|质量 (kg)|采购运输费 (元)|制造维保工时 (h)|安全储备|受载下界 (mm)|末次失效',
       [blind_row(t) for t in bkeys],'效用越低越好。原效用以净空储备计分。受载下界在决策后另算，空白表示无障碍物或无入选方案。')
balanced=[]
for c in blindcases:
    ra,ca=(bkeys[c,a,'balanced'] for a in [rule,collab])
    vr,vc=ra['best_feasible_utility'],ca['best_feasible_utility']
    delta=None if vc is None else vc-vr
    if delta is not None:
        near(delta,unique(r['delta'] for r in vb['six_balanced_pairs'] if r['bridge_id']==c))
        assert delta>0
    balanced.append([c,vr,vc,delta,int(ra['feasible']),int(ca['feasible']),','.join(failures.get((c,collab,'balanced'),[])) or None])
add('52','Balanced','同桥均衡权重配对效用','B V','桥号|规则效用|协同效用|协同减规则|规则可行|协同可行|末次失效',balanced,
    '均衡权重固定，各轴等权。可行时正差表示协同效用较差。未通过者无排名。')
assert sum(r[4] for r in balanced)==vb['rule_pass'] and sum(r[5] for r in balanced)==vb['adaptive_pass']
fivekeys=[(rep,rule,'balanced')]+[(rep,collab,ii) for ii in list(intents)[1:]]
def intentname(t):
    return '固定规则' if t[1]==rule else intents[t[2]]
axes=[]
for key in fivekeys:
    values=blind_row(key)[5:10]
    denom=blind_row(fivekeys[0])[5:10]
    assert all(v>0 for v in values)
    axes.append([intentname(key),*values,*[100*q/p for p,q in zip(denom,values)]])
add('52','FiveAxes',rep+' 的四个可行方案','B V',
    '方案|质量 (kg)|采购运输费 (元)|制造维保工时 (h)|安全储备|受载下界 (mm)|质量指数|费用指数|工时指数|储备指数|净距指数',
    axes,'各轴取 100 × 实测值 / 同桥固定规则值。前三轴越小越好，后两轴越大越好。指数仅作展示，不参与原效用计算。')
cross=add('52','IntentScores','同桥四意图交叉计分','B V','评价权重|轻量化|经济效率|高风储备|均衡|固定规则|本意图减规则|本意图胜出',
    ([intents[i],*[represent['utilities'][i].get(k) for k in ('lightweight','economy_efficiency','high_wind_reserve','balanced',rule)],
      represent['by_intent'][i]['delta_to_rule'],int(represent['by_intent'][i]['beats_fixed']) if represent['by_intent'][i]['utility'] is not None else None]
      for i in intents),'同一行采用相同权重，仅可在行内比较。均衡意图无合格方案，本意图三组可比者均未胜过固定规则。')
assert sum(r[-1] for r in cross if r[-1] is not None)==0 and not represent['all_intents_distinct_and_feasible']
boxkeys=sorted([k for k,q in selected.items() if q['per_obstacle']],key=lambda k:(k[0],k[1]!=rule,list(intents).index(k[2])))
boxshort={k:k[0][-2:]+('规则' if k[1]==rule else {'balanced':'均衡','lightweight':'轻量','economy_efficiency':'经济','high_wind_reserve':'高风'}[k[2]]) for k in boxkeys}
bc=vb['clearance']
assert len(boxkeys)==bc['with_survey_boxes']==bc['passed_with_boxes'] and not bc['dynamic_travel_sweep_covered']
blimit=unique({w['clearance_margin_mm'] for key in boxkeys for w in selected[key]['per_obstacle']})
nstates=bc['states_per_verified_selection']
obs=[]
gaps=[]
for key in boxkeys:
    g=selected[key]
    assert len(set(g['case_ids']))==len(g['case_ids'])==g['states']==nstates
    assert g['all_static_design_cases_covered'] and g['all_clear'] and not g['dynamic_travel_sweep_covered']
    for w in g['per_obstacle']:
        assert w['worst_case_id'] in g['case_ids'] and w['passed']
        near(w['loaded_clearance_mm'],w['controlling_static_clearance_mm']-w['max_deflection_toward_obstacle_mm'])
        near(w['loaded_clearance_mm']-blimit,w['margin_to_60_mm'])
        obs.append([boxshort[key],w['name'],w['zone'],w['worst_case_id'],w['controlling_part_id'],w['controlling_static_clearance_mm'],
                 w['max_deflection_toward_obstacle_mm'],w['loaded_clearance_mm'],blimit,w['margin_to_60_mm']])
    critical=min(g['per_obstacle'],key=lambda w:w['loaded_clearance_mm'])
    near(g['min_loaded_clearance_mm'],critical['loaded_clearance_mm'])
    gaps.append([boxshort[key],*key,len(g['per_obstacle']),g['states'],g['min_loaded_clearance_mm'],blimit,g['min_margin_mm'],critical['worst_case_id']])
assert len(obs)==bc['box_tests']
lowest=min(r[6] for r in gaps)
near(lowest,bc['minimum_loaded_clearance_mm'])
add('52','GapMin','含障碍方案的受载净距包络','B V','方案|桥号|组别|意图|障碍数|每案静载数|下界 (mm)|要求 (mm)|余量 (mm)|控制工况',gaps,
    '每个点是一个入选方案覆盖全部静载状态和全部已列障碍后的最小下界。无障碍和未入选方案不画点。')
add('52','Obstacles','逐个障碍的控制记录','B','方案|障碍名称|区域|控制工况|控制构件|控制静距 (mm)|向障碍位移 (mm)|受载下界 (mm)|要求 (mm)|余量 (mm)',obs,
    '核查控制静距扣除向障碍方向的最大位移。保守下界与变形后最近点见证距离分列于原档。')
add('52','LoadIDs','含障碍方案的静力工况编号','B','序位|'+'|'.join(boxshort.values()),
    ([i+1,*[selected[k]['case_ids'][i] for k in boxkeys]] for i in range(nstates)),
    '按源记录逐列保留工况编号。原档给出各障碍的控制下界，未提供每个工况独立的净距序列。')


# Shared Pareto sets are verified per arm and per physical candidate, before projection.
neg=V['negotiation']
nrule,nfixed,ntalk=narms=N['arms']
nmap={ (t['case_id'],t['arm']):t for t in N['trials'] }
nscenes=[t['case_id'] for t in neg['scenarios']]
custom=unique(neg['custom'])
custom_id=custom['candidate_id']
op_list={a['field']:a['value'] for a in custom['custom_edit_program']['ops']}
assert custom['on_shared_front'] and not custom['selected_by'] and custom['distinct_physics_vs_menu']
assert neg['n07']['zero_model_calls'] and neg['n07']['zero_physics'] and neg['n07']['normative_veto']
assert neg['n08']['owner_referral'] and neg['n08']['no_recommendation']
assert len(nmap)==len(narms)*len(nscenes)==24
nobjective=['mass_kg','cost_rmb','fab_hours','disturbance_risk','buckling_lambda']
nobs=[]
for t in N['trials']:
    s=t['selected']
    assert (s is not None)==(t['status']=='PASS')==(t['scalarized_regret'] is not None)
    nobs.append([t['case_id'],t['arm'],t['status'],s['candidate_id'] if s else None,t['scalarized_regret'],
        *[s['objectives'][k] if s else None for k in nobjective]])
add('53','Negotiation','开放协商的八场景三组比较','N V',
    '场景|方法|结论|推荐|标量遗憾|质量 (kg)|费用 (元)|工时 (h)|扰动风险|屈曲系数',nobs,
    '每个场景三组方法共享候选集。规范否决和转业主决策的场景不填推荐、不计遗憾。')
ncommon=[c for c in nscenes if all(nmap[c,a]['status']=='PASS' for a in narms)]
regrets=add('53','Regret','共同推荐场景的标量遗憾','N V','场景|规则加权|固定 NSGA-II|开放协商',
    ([c,*[nmap[c,a]['scalarized_regret'] for a in narms]] for c in ncommon),
    '在各自场景内按同一参考权重计算，数值越小越好。原始零值保留。')
means=[mean(r[i] for r in regrets) for i in range(1,4)]
for z,a in zip(means,narms):near(z,N['summary'][a]['mean_regret'])
fr_csv=rows('F')
front=[]
for sc in neg['scenarios']:
    cid=sc['case_id']
    for a in narms:
        sub=[r for r in fr_csv if r['case_id']==cid and r['arm']==a]
        assert len(sub)==len(sc['shared_front']) and {r['candidate_id'] for r in sub}==set(sc['shared_front'])
        for r in sub:
            s=nmap[cid,a]['selected']
            assert bool(int(r['selected']))==(s is not None and r['candidate_id']==s['candidate_id'])
    for cand in sc['shared_front']:
        tr=[r for r in fr_csv if r['case_id']==cid and r['candidate_id']==cand]
        assert len(tr)==3 and len({r['physics_sha256'] for r in tr})==1
        assert len({tuple(r[k] for k in nobjective) for r in tr})==1
        vals=[float(tr[0][k]) for k in nobjective]
        if cand==custom_id:
            assert tr[0]['physics_sha256']==custom['physics_sha256']
            for k,val in zip(nobjective,vals):near(custom['objectives'][k],val)
        sel=[int(unique(r for r in tr if r['arm']==a)['selected']) for a in narms]
        front.append([cid,cand,*vals,*sel,int(cand==custom_id),tr[0]['physics_sha256']])
assert len(front)*len(narms)==len(fr_csv)
add('53','Front','三组共用的五目标非支配集','N F V','场景|候选|质量 (kg)|费用 (元)|工时 (h)|扰动风险|屈曲系数|规则选中|固定选中|协商选中|自主合成|物理指纹',
    front,'按场景与候选归并三组同一物理记录，逐组核实前沿成员和五个原始目标。图中投影只取 N03。')
n03=[r for r in front if r[0]==custom['case_id']]
newpoint=unique(r for r in n03 if r[10])
chosen=unique(r for r in n03 if r[9])
other=unique(r for r in n03 if r[7] and r[8])
assert not any(newpoint[7:10])
add('53','Synthesis','菜单外图编辑的物理实测','V F','场景|候选|门架撑型式|截面 (mm)|实评状态|共有前沿组数|选中组数|物理指纹',
    [[custom['case_id'],custom_id,op_list['portal_stays'],'×'.join(map(str,op_list['stay_section'])),custom['physical_states'],len(narms),len(custom['selected_by']),custom['physics_sha256']]],
    '原始图编辑字段为 portal_stays 和 stay_section。进入共同前沿和被选为最终推荐是两个独立结果。')
n06=neg['n06']
tr6=unique(s for s in neg['scenarios'] if s['case_id'].endswith('N06'))
assert n06['preference_reversal'] and not n06['second_pick_feasible'] and n06['second_pick_failures']==['cut_mass']
assert n06['selected_meets_revised_request'] and n06['grounded_reselection']
turns=[]
for t,reason in zip(tr6['model_turns'],['工时优先','改为减重，增重拦截','按新约束复选'],strict=True):
    cand=unique(r for r in nmap[tr6['case_id'],ntalk]['candidates'] if r['candidate_id']==t['candidate_id'])
    val=cand['objectives']
    turns.append([t['turn'],t['candidate_id'],reason,*[val[k] for k in nobjective],(val['mass_kg']/n06['baseline']['mass_kg']-1)*100])
near(turns[0][3],n06['baseline']['mass_kg'])
near(turns[1][3],n06['second_pick_objectives']['mass_kg'])
near(turns[2][3],n06['outcome']['mass_kg'])
near(turns[2][-1],n06['mass_change_pct'])
add('53','Turns','N06 业主需求反转与实测复选','V N','请求轮次|候选|阶段|质量 (kg)|费用 (元)|工时 (h)|风险|屈曲系数|相对初始 (%)',
    turns,'前两次请求提取偏好，第三次基于实测复选。第一轮质量与登记基线相同，费用与基线不同。')
stop7,stop8=(nmap[c,ntalk]['status'] for c in nscenes[-2:])
add('53','Boundary','未进入遗憾比较的两类决策','N V','场景|状态|物理评价数|推荐数|处理',
    [[c,nmap[c,ntalk]['status'],nmap[c,ntalk]['physics_evaluations'],int(nmap[c,ntalk]['selected'] is not None),desc]
     for c,desc in zip(nscenes[-2:],['规范否决，无模型调用','保留反事实选项，转业主决策'])],
    'N07 和 N08 均无推荐。N07 零物理评价，N08 检查了候选但不擅自放宽约束。')


# Paired native calibrations. Keep the two cancelling terms available individually.
buck=A0['A_buckling']
R=js('R')
fenv,fpoint=R['screening_factor'],R['pointwise_screening_factor']
assert fenv==buck['screening_factor'] and fpoint==buck['pointwise_screening_factor']
buck_rows=[]
for r in rows('K'):
    cid=r['case_id']
    z=buck['vehicles'][cid]
    x,y,old,rem,inter,shear,seat,poisson,total=map(lambda k:float(r[k]),('python_min','B_min','archive_min','unresolved_pp',
        'beam_interpolation_pp','shear_default_pp','seat_discretization_pp','poisson_pp','native_error_pct'))
    near(100*(y/x-1),total)
    near(rem+inter+shear+seat+poisson,total)
    near(rem+inter,z['same_setting_axial']['total_pp'])
    near(total,z['B_error_pct'])
    buck_rows.append([cid,x,y,old,rem,inter,rem+inter,shear,seat,poisson,total,z['matched_B_control_MAC'],
                      z['same_setting_axial']['N_effect_pp'],z['same_setting_axial']['remaining_pp'],int(r['states'])])
add('54','Buckling','原生与评估器的屈曲偏差分解','A K R',
    '车辆|Python 最小根|原生最小根|历史最小根|线性梁残差 (pp)|梁插值 (pp)|同参梁净差 (pp)|默认剪切 (pp)|支座离散 (pp)|泊松比 (pp)|本轮偏差 (%)|控制态首阶 MAC|代入轴力 (pp)|未解释 (pp)|状态数',
    buck_rows,'线性梁残差加梁插值得同参数梁净差。净差含剩余算子差异，不能唯一归因。分项单位为百分点，分母均为 Python 最小根。')
paired_states=[]
ratios={}
def trunc_factor(x):return math.floor(1000*x)/1000
for br in buck_rows:
    sub=[r for r in rows('P') if r['case_id']==br[0]]
    assert len(sub)==br[-1]
    tmp=[]
    for r in sub:
        py,now,arch=[float(r[k]) for k in ('python_lambda','B','archived_lambda')]
        tmp.append([br[0],int(r['set']),r['load_state'],py,now,arch,now/py,arch/py,min(now,arch)/py])
    tmp.sort(key=lambda x:x[-1],reverse=True)
    ratios[br[0]]=[row[-1] for row in tmp]
    near(tmp[-1][-1],buck['vehicles'][br[0]]['min_pointwise_ratio'])
    paired_states.extend([row+[idx] for idx,row in enumerate(tmp,1)])
add('54','PairedRoots','同工况最小正屈曲根与样本内排序','P A',
    '车辆|状态号|荷载组合|Python|本轮原生|历史原生|本轮比|历史比|逐点取低|车内降序位',paired_states,
    '每车按本轮与历史同工况原生比值中的较小值降序排列。保留原始状态号，排序不表示加载路径。')
m_env=min(min(z[2],z[3])/z[1] for z in buck_rows)
m_point=min(z[8] for z in paired_states)
near(m_env,R['paired_minima_lower_ratio'])
near(m_point,R['paired_pointwise_lower_ratio'])
assert trunc_factor(m_env)==fenv and trunc_factor(m_point)==fpoint
add('54','Screening','两种样本内折减口径','P K R A','范围|样本数|最低比值|向下截位系数',
    [['逐车包络',len(buck_rows),m_env,fenv],['同状态逐点',len(paired_states),m_point,fpoint]],
    '原生取本轮及历史较小值。系数向下截至千分位，只适用于这两辆样车，不能作为通用设计安全系数。')
m1=A0['B_m1']
stations=add('54','Stations','几何非线性法兰子模型','A M','站号|NLGEOM|工况对|原始比值|撬力系数|螺栓利用率|法兰名义 (MPa)|法兰峰值 (MPa)|来源',
    ([r['station_id'],r['nlgeom'],int(r['load_pairs']),*[float(r[k]) for k in ('raw_ratio','shell181_prying_q','shell181_bolt_util','flange_nominal_mpa','flange_peak_mpa')],r['source_batch']] for r in rows('M')),
    '各站取两条路径中控制撬力系数，原始比值按规则设下限。来源列区分历史复用与本轮复算。')
grows=add('54','BoltGroups','全车螺栓群与子模型回填','G M','站号|状态数|简化利用率|撬力系数|最终利用率|升级状态|通过标记',
    ([r['station_id'],int(r['states']),float(r['simplified']),float(r['q']),float(r['bolt_util']),r['upgraded'],int(r['passed']=='true')] for r in rows('G')),
    '全车范围大于局部子模型的站点集合。未升级站使用本组封存规则结果。')
assert len(stations)==m1['unified_stations']==m1['unified_station_target']
assert len(grows)==m1['bolt_groups'] and m1['NLGEOM']=='ON'
for s in stations:
    assert s[1]=='ON' and s[4]==max(m1['q_floor'],s[3])==m1['prying_q_by_station'][s[0]]
    near(s[5],unique(g[4] for g in grows if g[0]==s[0]))
verdict=js('Y')['verdict']
fx=js('X')
cgroup=max(grows,key=lambda g:g[4])
assert cgroup[0]==verdict['station_id']==fx['bolt_group_gb50017']['station_id']
assert cgroup[0] not in {r[0] for r in stations}
assert m1['unconditional_in_factory_checks'] and not m1['physical_factory_acceptance'] and not m1['release_authorized']
near(cgroup[4],verdict['controlling_utilization'])
assert all(verdict['checks'].values()) and fx['overall_pass'] and verdict['passed_count']==m1['passed_count']==m1['total_checks']
hang=fx['hanger_interface_envelope']
xnames=['动载','静载','螺栓群','焊缝','吊挂抗拔']
xkeys=['dynamic_1_25x','static_1_5x','bolt_group_gb50017','weld_gb50661','hanger_interface_envelope']
util=[fx[xkeys[0]]['utilization'],fx[xkeys[1]]['utilization'],fx[xkeys[2]]['governing_util'],fx[xkeys[3]]['stress_util'],
      hang['required_safety_factor']/hang['pullout_safety_factor']]
num=[fx[xkeys[0]]['max_stress_mpa'],fx[xkeys[1]]['max_stress_mpa'],None,None,hang['required_safety_factor']]
den=[fx[xkeys[0]]['allowable_mpa'],fx[xkeys[1]]['yield_mpa'],None,None,hang['pullout_safety_factor']]
for i in [0,1,4]:near(util[i],num[i]/den[i])
add('54','Factory','五项出厂计算规则与抗拔比值','X Y A','计算项|取值字段|分子|分母|利用比|通过标记|取值说明',
    ([xnames[i],k,num[i],den[i],util[i],int(fx[k]['passed']),['动载应力 / 许用','静载应力 / 屈服',cgroup[0],fx[xkeys[3]]['station_id'],'要求 / 实算安全系数'][i]] for i,k in enumerate(xkeys)),
    '吊挂列仅展示抗拔比值，原档无吊挂综合利用率。五项计算结论的适用范围不含实物出厂验收。')
sraw=rows('S')
sbase=unique(r for r in sraw if r['variant']=='base')
sorder=['base','fine','minus10','plus10']
def sensitivity(r):
    nums=[float(r[k]) for k in ('mesh_refinement','preload_n','preload_ratio','preload_abs_moment_nmm','preload_reference_nmm',
          'nominal_flange_mpa','peak_flange_mpa','delta_preload_ratio_pct','delta_peak_flange_mpa_pct','prying_factor')]
    for k,j in [('preload_ratio',7),('peak_flange_mpa',8)]:
        near((float(r[k])/float(sbase[k])-1)*100,nums[j])
    near(nums[2],nums[3]/nums[4])
    return [r['variant'],int(r['shell_elements']),*nums,r['near'],r['station_id'],r['scenario']]
sensitivity_rows=add('54','Sensitivity','预紧力与网格敏感性','S A',
    '方案|壳单元数|加密倍率|预紧 (N)|预紧相对矩差|绝对矩差 (N mm)|归一分母 (N mm)|名义应力 (MPa)|角点峰值 (MPa)|矩差变化 (%)|峰值变化 (%)|撬力系数|邻近特征|站号|工况',
    (sensitivity(unique(r for r in sraw if r['variant']==k)) for k in sorder+['archived']),
    '前四行相对本轮基准，最后一行为历史对照。加密改变了角点峰值，不据此宣称应力收敛。')
sens=sensitivity_rows[:len(sorder)]
sensname=sens[0][-2]+'/'+sens[0][-1]
slabels=['基准',f'网格 {sens[1][2]:g}×',*[f'预紧 {(s[3]/sens[0][3]-1)*100:+.0f}%'.replace('-','−') for s in sens[2:]]]
moment=m1['moment_summary']['preload']
diag=m1['moment_diagnostic_threshold']
add('54','Diagnostics','统一预紧路径的相对矩差诊断','A','阶段|路径数|诊断线|超线数|最不利相对差|最不利作业',
    ([k,d['count'],diag,d['above_1e_minus4'],d['worst_FSUM_ratio'],d['worst_job']] for k,d in m1['moment_summary'].items()),
    '预紧矩差诊断项单列。其余加载与回空载步的数字来自同一批局部模型。')


# Native imagery is used as photographic evidence. Only orthographic witnesses are dimensioned.
D=js('C')
cad={q['case_id']:q for q in D['cases']}
cae=A0['C_structures']
cadcsv=rows('D')
native=rows('H')
fish=unique(x['case_id'] for x in cadcsv if x['framing_mode']=='fish_belly')
mixed=unique(x['case_id'] for x in cadcsv if x['framing_mode']=='uniform')
blocked=D['deferred']
grade_hold=blocked['reason']['out_of_scope_grade']
assert blocked['case_id']==fish and not blocked['executed'] and not cae['Q460C_executed'] and not cae['materials_gate_bypassed']
geom={}
for r in cadcsv:
    cid=r['case_id']
    cc=cad[cid]
    ca=cae['compatible_graphs'][cid]
    assert ca['structural_graph_sha256']==cc['measured_framing']['structural_graph_sha256']==r['structural_graph_sha256']
    for key in ('structural_graph_sha256','physics_sha256','analysis_input_sha256'):
        assert ca[key]==cc['replay'][key],(cid,key)
    assert ca['source_version']==cc['source_version'] and ca['native_fea_verified'] and cc['native_cad_verified'] and cc['native_occt_verified']
    assert r['frame_grade']==blocked['reason']['restricted_to']
    assert r['geometry_review_only']=='true' and cc['stage3a_gate']['decision']['geometry_review_only']
    total=sum(t['volume_mm3'] for name,t in cc['occt']['interference']['groups'].items() if name.startswith('vehicle_'))
    near(total,sum(float(r[key] or '0') for key in ['vehicle_intersection_mm3','bridge_intersection_mm3','rail_intersection_mm3','obstacle_intersection_mm3']))
    assert not cc['occt']['interference']['hits']
    metrics={s['metric']:float(s['native']) for s in native if s['case_id']==cid}
    near(metrics['f1_walk_hz'],float(r['walking_hz']))
    near(float(r['span_mm']),ca['span_mm'])
    geom[cid]=[cid,cc['source_version'],r['frame_grade'],float(r['span_mm'])/1000,r['web_topology'],
       metrics['lambda_cr'],metrics['f1_walk_hz'],float(r['walking_floor_hz']),int(r['stage3a_checks_passed']),int(r['stage3a_checks_total']),
       total,int(r['obstacle_count']),cae['states_per_case'],r['structural_graph_sha256']]
fishrow,mixrow=geom[fish],geom[mixed]
assert mixrow[6]<mixrow[7] and fishrow[8]==fishrow[9] and mixrow[8]<mixrow[9]
add('55','Structures','兼容构型的原生复核','A C D H','桥号|图来源|材质|跨度 (m)|腹杆组合|原生屈曲根|行走频率 (Hz)|该车筛选线 (Hz)|通过项数|总项数|车体相关干涉 (mm³)|障碍数|静力状态|结构指纹',
    geom.values(),'仅限兼容图的几何复核。行走筛选线按车取值。车体相关干涉按 OCCT 分组汇总，不计参照物相互关系。')
add('55','MaterialGate','材料门禁与原生执行范围','A C D','桥号|提案版本|区域|未验证牌号|状态|原生执行|兼容牌号|原提案指纹',
    [[fish,blocked['source_version'],blocked['reason']['zone'],grade_hold,blocked['status'],int(blocked['executed']),blocked['reason']['restricted_to'],blocked['structural_graph_sha256']]],
    '门禁暂缓的原提案未执行。兼容构型是另一份已封存的结构图，不代表自动替换获准。')
sections=cad[fish]['measured_framing']['sections']
chords=add('55','Depth','鱼腹式桁架上下弦轴线实测','C',
    '下弦编号|上弦编号|弦段|横向坐标 (mm)|起点 x (mm)|终点 x (mm)|起点高 (mm)|终点高 (mm)|下弦倾角 (°)|上弦倾角 (°)',
    ([s['lower'],s['upper'],s['kind'],s['z_mm'],*s['x_mm'],*s['depth_at_module_ends_mm'],s['lower_angle_deg'],s['upper_angle_deg']] for s in sections),
    '以 OCCT 回读的上下弦轴线差量取高度。图取一侧轴线，另一侧所有同坐标读数独立校对。')
def line_of_chords(z):
    d={}
    for s in chords:
        if s[3]!=z:continue
        for x,y in [(s[4],s[6]),(s[5],s[7])]:
            if x in d:near(d[x],y)
            else:d[x]=y
    return d
depths=[line_of_chords(z) for z in sorted({s[3] for s in chords})]
assert len(depths)==2 and depths[0].keys()==depths[1].keys()
for x,y in depths[0].items():near(y,depths[1][x])
trace_depth=sorted((x/1000,y) for x,y in depths[0].items())
dmin,dmax=min(depths[0].values()),max(depths[0].values())
obs7=unique(r for r in rows('T') if r['case_id']==mixed)
assert obs7['dynamic_travel_sweep_covered']=='false' and obs7['passed']=='true'
geom7=unique(r for r in cadcsv if r['case_id']==mixed)
static,loaded,limit,inward,witness7=map(lambda k:float(obs7[k]),('static_mm','native_lower_mm','clearance_required_mm','signed_inward_mm','witness_mm'))
near(static,float(geom7['static_gap_mm']))
near(loaded,float(geom7['loaded_lower_mm']))
near(static-inward,loaded)
near(loaded-limit,float(geom7['loaded_margin_mm']))
near(limit,blimit)
gap7=add('55','Cable','右塔电缆槽的受载净距下界','A C D T',
    '桥号|障碍|控制构件|静距 (mm)|向内位移 (mm)|受载下界 (mm)|要求 (mm)|余量 (mm)|见证距 (mm)|控制序号|控制工况|状态数',
    [[mixed,obs7['obstacle'],obs7['control_part'],static,inward,loaded,limit,loaded-limit,witness7,int(obs7['control_set']),obs7['control_case'],mixrow[12]]],
    '给定车位的静力包络。保守下界为静距减去向障碍投影的位移上界，见证距离不替代保守下界。')
ridx=js('I')['items']
SOURCES['SS']=C/'evidence/V5_B08/front_rerender_4b.json'
SOURCES['Z']=C/'evidence/V5_B07/manifest.json'
resolved=js('SS')
assert resolved['issue']=='FAIL-03' and resolved['status']=='PASS_LOCAL_PIXEL_REVIEW'
assert resolved['case_id']==fish and resolved['structural_graph_sha256']==fishrow[-1]
ssframe=resolved['frames']['car_front']
sscheck=ssframe['connection_check']
web_manifest=js('Z')
assert web_manifest['structural_graph_sha256']==mixrow[-1]
web_codes=web_manifest['topology_tags']['web_topology']
assert '/'.join(web_codes[k] for k in ('outer','mid','root'))==mixrow[4]=='warren/x_brace/warren'
web_posts=sorted([r for r in web_manifest['instances'] if r['kind']=='vertical web' and r['zone']=='mid_truss'
                  and r['world_origin_mm'][-1]>0],key=lambda r:r['world_origin_mm'][0])
assert len(web_posts)==3
def verify_samples(v):
    ss=v['supersampling']
    assert v['unmodified_native_rgb'] is False and ss['frame']=='car_front'
    assert ss['evidence']==SOURCES['SS'].relative_to(C).as_posix()
    assert ss['antialiasing']=='area' and ss['scale_per_axis']==6 and ss['samples_per_pixel']==36
    assert ss['grid_px']==[v['width']*6,v['height']*6]==resolved['sampling']['effective_grid_px']
    assert ss['tile_count']==ssframe['native_tile_bmps_verified']==144
    assert ss['all_pixels_replayed'] and not ss['manual_pixel_edits']
    assert not resolved['sampling']['selective_pixel_edits'] and not resolved['sampling']['manual_overlays']
    assert ssframe['relative_path']==v['file'] and ssframe['sha256']==v['sha256']
    assert ssframe['source_bmp_sha256']==v['source_bmp_sha256']
    assert ssframe['lossless_bmp_png_equal'] and ssframe['max_abs_resolve_channel_difference']==0
    assert ssframe['rgb_pixels_compared']==v['width']*v['height']
    assert ssframe['resolved_rgb_sha256']==v['native_rgb_sha256']
    assert ssframe['native_grid_rgb_sha256']==ss['native_grid_rgb_sha256']
    assert ssframe['archive_sha256']==ss['archive_sha256']
    assert set(sscheck['continuous_columns'])=={'P02197','P02198'} and 'P02201' in sscheck['projected_parts']
    assert all(x['connected_rows']==48 and x['white_rows_after']==0 for x in sscheck['continuous_columns'].values())
    return f"SSAA {ss['scale_per_axis']}×{ss['scale_per_axis']} 面积采样"
views=[]
for cid,fr in [(fish,'02_elev_front'),(fish,'03_lower_joint'),(mixed,'02_elev_front'),(mixed,'04_cable_gap')]:
    v=unique(x for x in ridx if x['case_id']==cid and x['frame_name']==fr)
    p=C/v['file']
    assert p.resolve().is_relative_to(C/'renders') and sha(p)==v['sha256'] and not v['engineering_release']
    if cid==fish and fr=='02_elev_front':method=verify_samples(v)
    else:
        assert v['unmodified_native_rgb'] is True and 'supersampling' not in v
        method='原生直接采样'
    assert v['width']==3840 and v['height']==2160
    SOURCES['IMG'+str(len(views)+1)]=p
    views.append({**v,'sample_method':method,'file':p,'px':[v['width'],v['height']]})
add('55','Views','原生视图与正投影相机','I SS Z IMG1 IMG2 IMG3 IMG4',
    '桥号|图像|宽 (px)|高 (px)|中心 x (mm)|中心 y (mm)|中心 z (mm)|视向 x|视向 y|视向 z|视域高 (mm)|文件指纹|采样方式',
    ([r['case_id'],r['file'].name,*r['px'],*r['camera']['center_mm'],*r['camera']['eye'],r['camera']['height_mm'],r['sha256'],r['sample_method']] for r in views),
    '文件指纹与相机来自视图索引。SS 记录鱼腹构型正立面的全幅超采样，Z 记录混合腹杆中间区的立杆坐标。')
def camera_projection(view,xyz):
    cam=view['camera']
    def unit(a):
        m=math.sqrt(sum(x*x for x in a))
        return [x/m for x in a]
    def cross(a,b):
        return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
    n=unit(cam['eye'])
    right=unit(cross((0.,1.,0.),n))
    up=cross(n,right)
    p=[a-b for a,b in zip(xyz,cam['center_mm'],strict=True)]
    dot=lambda a,b:sum(x*y for x,y in zip(a,b,strict=True))
    w,h=cam['output_px']
    return [w/2+h*dot(right,p)/cam['height_mm'],h/2-h*dot(up,p)/cam['height_mm']]
obsgeo=unique(cad[mixed]['occt']['obstacles'])
guide=views[3]['static_gap_guide']
wit=obsgeo['witness']
near(math.dist(wit['member_point_mm'],wit['reference_point_mm']),static)
witnesses=[]
for side,cn in [('member','塔柱'),('reference','电缆槽')]:
    xyz=wit[side+'_point_mm']
    uv=camera_projection(views[3],xyz)
    assert xyz==guide[side+'_mm'] and math.dist(uv,guide['nominal_'+side+'_px'])<.011
    witnesses.append([cn,*xyz,*uv,*guide['nominal_'+side+'_px']])
add('55','Witness','塔柱与槽体的静距见证点','I C T','端点|三维 x (mm)|三维 y (mm)|三维 z (mm)|投影 u (px)|投影 v (px)|索引 u (px)|索引 v (px)',
    witnesses,'正投影复核静态尺寸方向。被遮挡的见证点仍采用原三维投影，不对齐至肉眼可见边缘。')
BY_FIG={code:' '.join(dict.fromkeys(key for t in tables.values() if t.code==code for key in t.source.split())) for code in FIG}
assert set(SOURCES)==set(' '.join(BY_FIG.values()).split())
def source_report():
    return dict(engineering_release=False,sources=source_registry(),by_figure=BY_FIG,
        tables={k:dict(title=t.title,rows=len(t.rows),columns=len(t.headers),figure=t.code,source=t.source,note=t.note,content_digest=digest(t.rows)) for k,t in tables.items()},
        domains=dict(paired_trials=len(paired),full_bridges=len(cases),holm_planned=len(tests),holm_testable=len(ordered),holm_feasibility=p_holm,
          old_increase_parent_confirmed=sum(r[12]==1 for r in oldbad),old_terminal_increases=sum(r[12] is None for r in oldbad),
          blind_wins=vb['balanced_wins'],blind_paired=vb['balanced_joint_feasible'],blind_pass=vb['adaptive_pass'],blind_rule=vb['rule_pass'],
          gap_envelopes=len(gaps),gap_load_ids_per_envelope=nstates,per_state_distances_present=False,minimum_mm=lowest,
          common_front_csv_rows=len(fr_csv),distinct_front_members=len(front),n03_synthesized_selected=bool(newpoint[9]),n06_change_pct=turns[-1][-1],
          n07=stop7,n08=stop8,paired_buckling_states=len(paired_states),prying_stations=len(stations),factory_groups=len(grows),
          controller=cgroup[0],controller_in_ten_stations=False,factory_checks_passed=m1['passed_count'],
          physical_factory_acceptance=m1['physical_factory_acceptance'],material_deferred=grade_hold,geometry_only=True))
if __name__=='__main__':
    jwrite(AUDIT/'sources.json',source_report())
    print(len(SOURCES),'files',len(tables),'data sheets',sum(len(t.rows) for t in tables.values()),'rows')

