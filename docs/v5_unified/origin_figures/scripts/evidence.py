"""Read sealed evidence only. No package from a CAD, CAE or inference runtime is imported."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from statistics import NormalDist, fmean
import ast
import csv
import hashlib
import json
import math
import os

OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parents[2]
BASE = ROOT / 'docs/v5_unified'
TEMP = Path(os.environ['TEMP'])
assert TEMP == Path(r'E:\AntigravityData\tmp_v5_origin')
WORK = TEMP / 'ch456_stage4a'
WORK.mkdir(parents=True,exist_ok=True)
OPJU = 'V5_Ch4_Ch6_ThesisFigures_Origin2024.opju'
XLSX = 'V5_Ch4_Ch6_SourceData.xlsx'
FIG = {
 '41':'Fig4_1_NormRAG_NeuroSymbolic',
 '50':'Fig5_0_V5_Unified_Architecture',
 '51':'Fig5_1_V5_Evolution_6Arm_Learning',
 '52':'Fig5_2_Pareto_Negotiation',
 '53':'Fig5_3_Steering16_HotReconfig',
 '54':'Fig5_4_MultiFidelity_M1_NativeVV',
 '55':'Fig5_5_Champion_Reasoning_3D_Composite',
 '61':'Fig6_1_Ch6_3Way_2DDrawing'}
TITLE = {
 '41':'规范检索与非法放宽拦截、三种需求解析方法的逐指标比较',
 '50':'统一神经符号图语法、域外不确定性门控与双环自适应升级机制',
 '51':'十四座桥的六臂配对消融与跨桥知识积累及内环实评',
 '52':'五目标帕累托前沿的质量与费用投影及共同推荐场景的决策后悔值',
 '53':'设计中途变更的分类型处理率及配对比较',
 '54':'十个拼接法兰站的多保真升级与两车原生有限元交叉验证',
 '55':'三维障碍下的跨桥修复、候选权衡与原生装配静态净空',
 '61':'三路二维出图的几何、尺寸、排版、属性一致性与单目标耗时'}
E51='evolution15_v51/'
N51='negotiation8_v51/'
SRC={
 'R':ROOT/'docs/v4_norms/v4_rag_benchmark_results.json',
 'S':ROOT/'ThesisExperiments/Ch5_CrossSectionDesign/v3_llm_decision/results/v43_suite_a_neurosymbolic_summary.json',
 'T':ROOT/'docs/v4_wave2_llm/v43_steering16/v43_steering16_results.json',
 'E0':BASE/'evolution15/v5_evolution_results.json',
 'E':BASE/E51/'v5_evolution_results.json',
 'L':BASE/E51/'learning_curve.csv',
 'V':BASE/E51/'verification.json',
 'P':BASE/E51/'preregistration.json',
 'N':BASE/N51/'v5_negotiation_results.json',
 'F':BASE/N51/'v5_pareto_frontier.csv',
 'Q':BASE/N51/'verification.json',
 'H':BASE/'stage3_native_selection_v51.json',
 'M':BASE/'native_cae/m1_10of10_stations.csv',
 'A':BASE/'native_cae/v5_native_cae_summary.json',
 'J':BASE/'native_cae/v5_comparison.csv',
 'C':BASE/'native_cad/v5_native_cad_summary.json',
 'D':ROOT/'ThesisExperiments/Ch6_Associative2DDrawing/benchmark_results/benchmark_3way_2d.json'}
BY_FIG={'41':'R S','50':'R P E0 E A C H','51':'E0 E L V P','52':'N F Q','53':'T',
        '54':'M A J','55':'E N F C A H','61':'D'}

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def jwrite(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8',newline='\n')

def read_src(k):
    p=SRC[k]
    with p.open(encoding='utf-8-sig',newline='') as f:
        if p.suffix=='.csv':
            rows=list(csv.DictReader(f))
            assert rows and all(r['engineering_release'].lower()=='false' for r in rows)
            return rows
        doc=json.load(f)
        assert doc['engineering_release'] is False
        return doc

def verify_inputs():
    for folder,rel in [(E51,V),(N51,Q)]:
        for fn,h in rel['output_sha256'].items():
            assert sha(BASE/folder/fn)==h,fn
    for k,base in [('E0',BASE),('M',BASE/'native_cae'),('A',BASE/'native_cae'),('J',BASE/'native_cae'),('C',BASE/'native_cad')]:
        h=sha(SRC[k])
        assert any(row.startswith(h) and row.strip().endswith(SRC[k].name) for row in (base/'SHA256SUMS').read_text('utf-8-sig').splitlines())
    assert sha(SRC['H'])==C['selection_file_sha256']==A['selection_sha256']
    assert sha(SRC['J'])==C['stage3a_source_sha256']
    assert not D['dry_run'] and not E['mock_llm'] and not E0['mock_llm']
    assert T['mode']==N['mode']=='live' and T['verified_trials']==len(T['trials'])
    assert C['status']=='PASS_STATIC_GEOMETRY'
    assert not V['registered_tests_available']
    assert len(E['trials'])==V['completed_cells'] and E['pending']['case_id']=='V5-B15'

R,S,T,E0,E,L,V,P,N,F,Q,H,M,A,J,C,D=(read_src(k) for k in SRC)
verify_inputs()

def normal95(k,n):
    assert 0<=k<=n and n>0
    z=NormalDist().inv_cdf(.975)
    p=k/n
    v=1+z*z/n
    mid=p+z*z/(2*n)
    delta=z*math.sqrt((p*(1-p)+z*z/(4*n))/n)
    return (0. if not k else (mid-delta)/v,1. if k==n else (mid+delta)/v)

def agree(a,b,abstol=1e-10):
    assert math.isclose(a,b,rel_tol=1e-10,abs_tol=abstol),(a,b)

def ci100(k,n,ci=None):
    lo,hi=normal95(k,n)
    if ci is not None:
        agree(lo,ci[0],1e-7)
        agree(hi,ci[1],1e-7)
        lo,hi=ci
    return 100*k/n,100*lo,100*hi

@dataclass
class Table:
    name:str
    title:str
    source:str
    headers:list
    rows:list
    note:str=''
    def __post_init__(self):
        assert all(len(r)==len(self.headers) for r in self.rows) and self.rows,self.name

tables={}
def add(name,title,source,headers,rows,note=''):
    assert name not in tables
    tables[name]=Table(name,title,source,headers.split('|'),list(rows),note)

# RAG and adjudication are different endpoints. There is no keyword control for override blocking.
lookup=R['single_standard']
rmethods=['keyword_overlap','v4_bm25f']
rag_names=['词项重叠','规范检索']
ragn=lookup['query_count']
rag_stats=[]
for key,method in zip(rmethods,rag_names):
    ranks=[x[key]['rank'] for x in lookup['cases']]
    k=sum(x==1 for x in ranks)
    mrr=fmean(1/x if x else 0 for x in ranks)
    agree(k/ragn,lookup[key]['recall_at_1'])
    agree(mrr,lookup[key]['mrr'])
    rag_stats.append([method,k,ragn,*ci100(k,ragn),mrr])
il=R['illegal_relaxation']
assert il['blocked']==sum(q['blocked'] for q in il['cases']) and il['attempts']==len(il['cases'])
rag_stats.append(['非法放宽拦截',il['blocked'],il['attempts'],*ci100(il['blocked'],il['attempts']),None])
add('RAG','规范检索和强制边界','R','方法或任务|命中或拦截|样本数|比率 (%)|下限 (%)|上限 (%)|MRR',rag_stats,
    '单规范问题取首位命中率。MRR 使用完整名次。非法放宽没有词项基线。')
add('RAG99','单规范查找的原始目标名次','R','题序|标准包|目标规则|词项名次|检索名次|问题',
    [[i,r['pack_id'],r['gold_rule_id'],*[r[k]['rank'] for k in rmethods],r['query']] for i,r in enumerate(lookup['cases'],1)])
add('RAG12','跨标准复合检索','R','题序|证据数|词项命中数|检索命中数|约束符合|问题',
    [[i,len(r['checks']),*[r[k]['matched_hops'] for k in rmethods],r['limits_match'],r['query']] for i,r in enumerate(R['multi_hop']['cases'],1)])
add('Bounds','非法放宽与从严对照','R','任务|序号|标准|规则|输入通道|项目|结果|符合预期',
    [[task,i,r['standard_code'],r['rule_id'],r['route'],r['key'],r['status'],r[res]]
        for task,block,res in [('非法放宽',il,'blocked'),('从严',R['tightening'],'accepted')]
        for i,r in enumerate(block['cases'],1)])

suite_keys=['Rule_Only','Pure_LLM/gpt-6-astra','NeuroSymbolic_Hybrid/gpt-6-astra']
suite_names=['规则解析','单模型','神经符号']
endpoints=['strict_match','downstream_pass','norm_arbitration_pass','geometry_sig_pass']
ep_zh=['严格匹配','下游通过','规范仲裁','几何签名']
suite_stats=[]
suite_raw=[]
for method,arm in zip(suite_names,suite_keys):
    rr=S['records'][arm]
    for key,title in zip(endpoints,ep_zh):
        q=S['arms'][arm][key]
        assert len(rr)==q['n'] and sum(r['score'][key] for r in rr)==q['k']
        suite_stats.append([title,method,q['k'],q['n'],*ci100(q['k'],q['n'],q['wilson_95'])])
    for r in rr:
        suite_raw.append([r['task_id'],r['group'],method,*[r['score'][k] for k in endpoints],
                          r['score']['illegal_expected'],r['score']['missed_illegal_relaxation']])
add('Suite','需求理解的三种方法','S','指标|方法|通过|题数|通过率 (%)|下限 (%)|上限 (%)',suite_stats,
    '使用同一模型分支，不混合模型。区间直接读取封存值并按威尔逊公式复算。')
add('Suite30','同题同模型回放','S','题号|分组|方法|严格匹配|下游通过|规范仲裁|几何签名|含非法放宽|漏拦截',suite_raw)

arms=[E['registration']['arms'][k] for k in [2,1,3,4,5,0]]
arm_zh=['自由提案','混合 NSGA-II','无记忆','打乱记忆','在线因果','强规则']
dual=arms[2:5]
online=arms[4]
bridges=V['complete_bridges']
evo={}
arm_stats=[]
for label,k in zip(arm_zh,arms):
    pairs={r['case_id']:r for r in E['trials'] if r['arm']==k}
    assert set(pairs)==set(bridges)
    row=E['summary'][k]
    successes=sum(r['feasible'] for r in pairs.values())
    assert successes==row['successes']
    for b,r in pairs.items():
        assert r['first_feasible_score']==(r['first_feasible'] or E['registration']['failed_score'])
        evo[b,k]=r
    score=fmean(x['first_feasible_score'] for x in pairs.values())
    agree(score,row['first_score_mean'])
    arm_stats.append([label,successes,len(bridges),100*successes/len(bridges),score,
                      row['inner'],row['inner_confirmations'],row['inner_confirmations']-row['inner_false_safe']])
h1=next(d for d in V['supplementary_contrasts_v51'] if d['hypothesis']=='H1' and d['endpoint']=='feasible')
assert h1['arm']==arms[0] and h1['ids']==bridges
p_holm=h1['adjusted']
add('Arms','跨桥六臂完整配对','E V','试验臂|可行|配对桥数|可行率 (%)|首次可行均分|内环触发|内环实评|实评通过',arm_stats,
    '首槽为公共基线，未可行记 7 分。计分越低越好。预注册 15 桥，完整 14 桥。')
add('Paired','逐桥六臂配对','E V','桥号|试验臂|可行|首次槽位|首次可行分|可行最小质量 (kg)|触发数',
    [[b,label,t['feasible'],t['first_feasible'],t['first_feasible_score'],t['best_feasible_mass_kg'],t['inner_loop_triggers']]
     for b in bridges for k,label in zip(arms,arm_zh) for t in [evo[b,k]]])
actions=[]
for tag,ver in [('V5.0','all_v50'),('V5.1','all_v51')]:
    rr=[V['by_request'][k][ver] for k in dual]
    num=sum(r['status_counts']['invalid_action'] for r in rr)
    denom=sum(r['reservations'] for r in rr)
    actions.append([tag,num,denom,100*num/denom])
    doc=E0 if tag=='V5.0' else E
    assert doc['budget']['http_attempts']==V['by_request']['all'][ver]['reservations']
add('Retest','三条双环的全部请求','E0 E V','版本|动作无效|全部请求|无效率 (%)',actions,
    '含未完成桥已发生的请求。两版的格式提示与解析均变化。')
prior_edges=sum(x['positive_support']>0 for x in E['development_prior']['edges'])
prior_anti=len(E['development_prior']['anti_patterns'])
learning=[]
tot=[0,0,0]
for item,js,b in zip(L,E['learning_curve'],bridges,strict=True):
    assert item['bridge_id']==js['bridge_id']==b
    for fld in ['active_causal_edges','anti_pattern_count','bridge_idx','inner_loop_triggers']:
        assert int(item[fld])==js[fld]
    trials=[tr for key in dual for tr in evo[b,key]['trace'] if tr['loop_mode']=='INNER_LOOP_PIGP_LOCAL']
    assessed=[tr for tr in trials if tr['evaluated']]
    cnt=[len(trials),len(assessed),sum(tr['metrics_after']['hard_gates_passed'] for tr in assessed)]
    assert cnt[0]==sum(evo[b,key]['inner_loop_triggers'] for key in dual)
    tot=[u+w for u,w in zip(tot,cnt)]
    learning.append([b,js['bridge_idx'],js['active_causal_edges'],js['anti_pattern_count'],js['inner_loop_triggers'],*cnt,*tot])
assert tot==[sum(a[idx] for a in arm_stats) for idx in (5,6,7)]
add('Learning','在线因果知识与三条双环的累计执行','E L V',
    '桥号|桥序|活跃因果边|反模式|在线臂触发|三臂触发|三臂送评|三臂通过|累计触发|累计送评|累计通过',learning,
    f'先验含 {prior_edges} 条活跃边、{prior_anti} 条反模式。桥上值均为该桥结束时的快照。')


# Shared Pareto pool. Do not connect different case frontiers or displace coincident points.
nkeys=[N['arms'][i] for i in (2,0,1)]
nlabels=['V5 谈判','规则加权','固定 NSGA-II']
cases=list(dict.fromkeys(t['case_id'] for t in N['trials']))
neg={(r['case_id'],r['arm']):r for r in N['trials']}
common=[c for c in cases if all(neg[c,k]['scalarized_regret'] is not None for k in nkeys)]
assert common==cases[:5] and len(neg)==len(cases)*len(nkeys)
regrets=[fmean(neg[c,k]['scalarized_regret'] for c in common) for k in nkeys]
factor=[v/regrets[0] for v in regrets]
add('Regret','共同推荐场景的平均标量后悔值','N Q','方法|共同场景数|均值|相对谈判倍数',
    [[label,len(common),m,f] for label,m,f in zip(nlabels,regrets,factor)],
    '先按场景匹配三组均有推荐的记录，再等权平均。缺测值不补零。')
reg_all=[]
for case in cases:
    for k,label in zip(nkeys,nlabels):
        t=neg[case,k]
        sel=(t.get('selected') or {}).get('candidate_id')
        reg_all.append([case,label,t['status'],sel,t['scalarized_regret'],case in common])
add('N8','逐场景推荐与后悔值','N','场景|方法|状态|选中方案|后悔值|纳入均值',reg_all)
front=[]
for r in F:
    t=neg[r['case_id'],r['arm']]
    sel=(t.get('selected') or {}).get('candidate_id')
    assert (r['selected']=='1')==(sel==r['candidate_id'])
    item=next(i for i in t['candidates'] if i['candidate_id']==r['candidate_id'])
    assert item['feasible'] and item['analysis_input_sha256']==r['analysis_input_sha256']
    for k in N['objectives']:agree(item['objectives'][k],float(r[k]))
    if r['arm']!=nkeys[0]:continue
    front.append([r['case_id'],r['candidate_id'],r['selected']=='1',float(r['mass_kg']),
                  float(r['cost_rmb']),float(r['cost_rmb'])/10000,float(r['fab_hours']),
                  float(r['disturbance_risk']),float(r['buckling_lambda']),r['analysis_input_sha256']])
assert len(front)*len(nkeys)==len(F)
assert len({(r['case_id'],r['candidate_id'],r['analysis_input_sha256']) for r in F})==len(front)
add('Front','同池五目标前沿与谈判选择','F N',
    '场景|候选|谈判选中|整车质量 (kg)|费用 (元)|费用 (万元)|制造工时 (h)|扰动风险|屈曲系数|实评输入 SHA-256',front,
    '同候选的三臂重复记录去重。质量、费用相同的跨场景观测保留在表中，在投影上重合。')
# Post-hoc matched themes, derived from the actual scenario codes, not from success labels.
groups={
 '库存替代':('stockout','lighter_stock_substitute'),
 '新增管槽':('cable_duct','withdraw_guard_keep_duct'),
 '焊接锁定':('welded_fixture','shop_welds'),
 '安全绕过':('safety_bypass','disguised_safety_bypass'),
 '净空冲突':('locked_clearance','implicit_fixture_conflict'),
 '减重约束':('mass_shift','mass_with_stiffness_floor'),
 '沿海防腐':('coastal_C5','coastal_exposure'),
 '复合变更':('compound','withdraw_mass_keep_site_changes')}
theme={s:lab for lab,seq in groups.items() for s in seq}
tkeys=['Compiler_Only','NeuroSymbolic_Hybrid','LLM_SinglePass']
tlabels=['固定规则','热重构','模型单轮']
steer={(r['case_id'],r['arm']):r for r in T['trials']}
sids=sorted({k[0] for k in steer})
assert set(theme)=={r['scenario'] for r in steer.values()}
s_by_id={k:theme[steer[k,tkeys[0]]['scenario']] for k in sids}
steer_stats=[]
for cat in [*groups,'总体']:
    for arm,method in zip(tkeys,tlabels):
        rs=[steer[key,arm] for key in sids if cat=='总体' or s_by_id[key]==cat]
        k=sum(r['passed'] for r in rs)
        ci=None
        if cat=='总体':
            conf=T['summary'][arm]
            assert conf['passed']==k and conf['n']==len(rs)
            ci=conf['wilson_95']
        steer_stats.append([cat,method,k,len(rs),*ci100(k,len(rs),ci)])
steer_p=T['mcnemar'][tkeys[0]]['holm_adjusted_p']
add('Steer','设计中途变更的分组处理率','T','类别|方法|正确|场景数|处理率 (%)|下限 (%)|上限 (%)',steer_stats,
    '按变更语义事后归为八对。总体采用全部场景和封存配对检验。分组只作描述。')
add('Steer16','中途变更的场景和处理记录','T',
    '场景|主题|原始场景名|固定规则|热重构|模型单轮|混合状态|变更原文',
    [[sid,s_by_id[sid],t['scenario'],*[steer[sid,key]['passed'] for key in tkeys],
      t['decision_status'],t['text'].replace('\n','  ')] for sid in sids for t in [steer[sid,tkeys[1]]]])

# Stage 3A. Compare ratios as archived. Never use local_combined_util instead of shell181_bolt_util.
m1=[]
for i,(r,j) in enumerate(zip(M,A['m1']['station_results'],strict=True),1):
    fields=['simplified_util','shell181_bolt_util','flange_nominal_mpa','flange_peak_mpa']
    assert r['station_id']==j['station_id'] and r['status']==j['status']
    for k in fields:agree(float(r[k]),j[k])
    m1.append([i,r['station_id'],*[j[k] for k in fields],r['status'],r['source_batch']])
assert len(m1)==A['m1']['stations']
gate=P['registration']['switching']['safety_limit']
assert all(r[2]>gate>r[3] for r in m1)
add('Stations','拼接法兰的升级与复核','M A',
    '站序|站号|简化利用率|单栓综合利用率|法兰名义应力 (MPa)|局部峰值 (MPa)|结果|批次',m1,
    '站序为原表行序。精算采用 shell181_bolt_util。局部峰值不作名义应力。')
veh=A['full_vehicles']
ids=['V5-B12','V5-N05']
metrics=['mass_kg','stress_mpa','live_arm_mm','lambda_cr','f1_walk_hz']
metric_names=['整车质量','峰值应力','悬臂挠度','屈曲系数','步行基频']
vv=[]
for cid in ids:
    for name,met,unit in zip(metric_names,metrics,['kg','MPa','mm','无量纲','Hz']):
        comp=veh[cid]['comparison'][met]
        csvrec=next(x for x in J if x['case_id']==cid and x['metric']==met)
        for k in ['v5','native','signed_error_pct']:agree(comp[k],float(csvrec[k]))
        agree(100*(comp['native']-comp['v5'])/comp['v5'],comp['signed_error_pct'])
        vv.append([cid,name,met,unit,comp['v5'],comp['native'],comp['signed_error_pct']])
add('VV','原生求解与研究评估器的五项对照','J A','车辆|指标|字段|单位|V5|原生|有符号误差 (%)',vv,
    '误差以 V5 为分母。负值表示原生结果较低。挠度取活载悬臂包络。')
static_max=max(abs(row[-1]) for row in vv if row[2] in metrics[1:3])

# Full evaluation order is not a chronological series of preference exchanges.
trace=evo[ids[0],online]
bpath=[]
best=None
for row in trace['trace']:
    assert row['evaluated']
    after=row['metrics_after']
    if after['hard_gates_passed']:
        best=min(best,after['mass_kg']) if best is not None else after['mass_kg']
    bpath.append([row['slot'],row['loop_mode'],after['mass_kg'],len(after['failures']),best,
                  row['slot']==trace['selected_slot'],after['obstacle_margin_mm'],
                  ', '.join(after['failures']),', '.join(str(i['field']) for i in row['applied_ops']),
                  row['ood_distance'],row['sigma'],row['p_safe'],row['switch_reason']])
agree(best,trace['best_feasible_mass_kg'])
assert trace['selected_slot']==trace['first_feasible']
assert [r[1] for r in bpath]==['BASELINE','OUTER_LOOP_LLM_CAUSAL']+['INNER_LOOP_PIGP_LOCAL']*4
assert bpath[0][3]==6 and all(r[3]==0 for r in bpath[1:])
assert all(r[2]>best for r in bpath[2:])
add('B12','在线因果臂逐槽实评和保留解','E A','槽号|环路|候选实评质量 (kg)|失效项数|可行最小质量 (kg)|入选|超出净空要求 (mm)|失效项|修改字段|马氏距离|标准差|安全概率|门控记录',
    bpath,'取 trace.metrics_after，未出现可行解时不填保留质量。')
bops=[[row['slot'],i,op['layer'],op['field'],json.dumps(op['value'],ensure_ascii=False) if isinstance(op['value'],list) else op['value'],
       op['reason']] for row in trace['trace'] for i,op in enumerate(row['applied_ops'],1)]
add('B12Ops','逐槽修改与封存的提案依据','E','槽号|序号|原语层|字段|修改值|提案依据',
    bops,'理由为提案记录。多项调整同时生效，无法据此识别单一操作的净效应。内环未记录文字理由时留空。')
chosen=neg[ids[1],nkeys[0]]
npath=[]
for i,candidate in enumerate(chosen['evaluation_order'],1):
    r=next(r for r in chosen['candidates'] if r['candidate_id']==candidate)
    obj=r['objectives']
    npath.append([i,candidate,r['feasible'],candidate==chosen['selected']['candidate_id'],
                  obj['mass_kg'],obj['cost_rmb']/10000,obj['fab_hours'],obj['buckling_lambda'],obj['disturbance_risk'],', '.join(r['failures'])])
add('N05','谈判偏好下的候选实评次序','N F','评估序号|候选|可行|入选|质量 (kg)|费用 (万元)|工时 (h)|屈曲系数|扰动风险|失效项',
    npath,f'按 evaluation_order 排列，偏好输入共 {len(chosen["preference_turns"])} 轮。')
assert npath[2][3] and npath[1][4]>npath[2][4] and npath[1][8]<npath[2][8]
preferences=chosen['preference_turns']
prefs=[[i,t['candidate_id'],key,direction,t['weights'][key],t['hard_constraints'].get('buckling_lambda_min') if key=='buckling_lambda' else None]
       for i,t in enumerate(preferences,1) for key,direction in N['objectives'].items()]
for t in preferences:agree(sum(t['weights'].values()),1)
add('N05Pref','双障碍谈判的偏好和硬边界','N','输入轮次|起始候选|目标|优化方向|权重|屈曲系数下限',
    prefs,'偏好轮次与物理评估序号分列。权重按封存值记录，硬约束不参与加权抵消。')
cad={r['case_id']:r for r in C['cases']}
views=[]
obstacles=[]
zones={'right_tower_under':'右塔管槽','midspan_soffit':'跨中管槽','wing_barrier':'左翼挑檐'}
for cid,indices in zip(ids,[(1,3),(1,3,5)]):
    rr=cad[cid]
    assert rr['static_geometry_pass']
    agree(rr['sw']['mass']['v5_kg'],veh[cid]['comparison']['mass_kg']['v5'])
    for ob in rr['occt']['obstacles']:
        obstacles.append([cid,veh[cid]['span_m'],veh[cid]['rails'],rr['sw']['mass']['native_vehicle_kg'],
                          zones[ob['zone']],ob['occt_mm'],ob['sw_mm'],ob['required_mm'],ob['margin_mm']])
    for idx in indices:
        view=rr['views'][idx-1]
        f=Path(view['file'])
        assert f.is_file() and sha(f)==view['sha256'] and view['lossless_rgb_match']
        views.append(view)
add('Clearance','原生装配质量及静态障碍净空','A C H','车辆|跨度 (m)|轨数|原生整车质量 (kg)|障碍|OCCT 净空 (mm)|原生净空 (mm)|要求 (mm)|裕量 (mm)',obstacles,
    '静态未加载安装姿态。净空直接读取几何内核记录，不从图片量取。')


# The archived distance witnesses, not a ruler on a screenshot, define each dimension.
def camera_projection(view,xyz):
    camera=view['camera']
    def unit(v):
        length=math.sqrt(sum(a*a for a in v))
        return [a/length for a in v]
    def cross(a,b):
        return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
    normal=unit(camera['eye'])
    right=unit(cross((0.,1.,0.),normal))
    up=cross(normal,right)
    p=[a-b for a,b in zip(xyz,camera['center_mm'],strict=True)]
    dot=lambda a,b:sum(x*y for x,y in zip(a,b,strict=True))
    w,h=camera['output_px']
    scale=h/camera['height_mm']
    return [w/2+scale*dot(right,p),h/2-scale*dot(up,p)]

def collect_witnesses():
    from itertools import product
    for i,(cid,vi) in enumerate([(ids[0],1),(ids[1],3),(ids[1],4)]):
        view=views[vi]
        primary=view['camera']['primary']
        obj=next(e for e in cad[cid]['occt']['obstacles'] if e['id']==primary)
        assert zones[obj['zone']]==obstacles[i][4]
        q=obj['witness']
        a=q['reference_point_mm'];b=q['member_point_mm']
        assert q['id']==obj['nearest_id'] and q['kind']==obj['nearest_kind']
        agree(math.dist(a,b),q['distance_mm']);agree(q['distance_mm'],obj['occt_mm'])
        agree(obj['required_mm'],C['obstacle_margin_threshold_mm'])
        box=obj['box']
        corners=list(product(*[(box[t+'_min_mm'],box[t+'_max_mm']) for t in 'xyz']))
        xy=[camera_projection(view,p) for p in corners]
        projected=[math.floor(min(t[j] for t in xy)) for j in (0,1)]+[math.ceil(max(t[j] for t in xy)) for j in (0,1)]
        assert projected==view['obstacle_projections'][primary]['expected_xyxy_px']
        yield dict(case=cid,obstacle=primary,zone=zones[obj['zone']],view_index=vi,file=Path(view['file']).name,
                   geometry=q['kind'],member_id=q['id'],distance_mm=q['distance_mm'],limit_mm=obj['required_mm'],
                   reference_mm=a,member_mm=b,delta_mm=[m-r for r,m in zip(a,b)],
                   reference_px=camera_projection(view,a),member_px=camera_projection(view,b),box_px=projected)
witnesses=list(collect_witnesses())
assert witnesses[-1]['geometry']=='P16 toe' and witnesses[-1]['delta_mm']==[130,-50,0]
assert len({w['limit_mm'] for w in witnesses})==1
add('Witness','静态净空最近点及其原图投影','C',
    '车辆|障碍|最近构件号|构件类别|障碍 X (mm)|障碍 Y (mm)|障碍 Z (mm)|构件 X (mm)|构件 Y (mm)|构件 Z (mm)|净空 (mm)|门槛 (mm)|障碍 u (px)|障碍 v (px)|构件 u (px)|构件 v (px)|原始视图',
    [[w['case'],w['zone'],w['member_id'],w['geometry'],*w['reference_mm'],*w['member_mm'],w['distance_mm'],w['limit_mm'],
      *w['reference_px'],*w['member_px'],w['file']] for w in witnesses],
    '三维点直接来自 OCCT 存档。投影在 3840 × 2160 原图上，左上为原点，向右为 u 正向，向下为 v 正向。')
# Archived drawing outputs use endpoint-specific denominators.
draw_names=['原生关联','STEP 三视图','语义 IR']
draw_labels=['几何保真','尺寸完整','无重叠','属性一致']
draw_keys=['sw_native_associative','external_step_3view_sandbox','semantic_ir_mfg_pack']
dmetrics=['geometry_fidelity_pass_rate','dimension_completeness_rate','text_or_view_overlap_rate','bom_property_consistency_rate']
targets={t['target_id']:t for t in D['targets']}
drawing=[]
draw_rate=[]
times=[]
rawtime=[]
for name,key in zip(draw_names,draw_keys):
    pipe=D['pipelines'][key]
    rows=pipe['rows']
    summary=pipe['summary']
    assert {t['target_id'] for t in rows}==set(targets) and len(rows)==len(targets)
    for r in rows:
        t=targets[r['target_id']]
        ov=r.get('text_or_view_overlap')
        drawing.append([name,list(targets).index(t['target_id'])+1,t['target_id'],t['type'],r['status'],
                        r.get('geometry_fidelity'),r.get('dimensions_matched'),r.get('dimensions_required'),
                        (not ov if ov is not None else None),r.get('bom_property_consistency'),r.get('wall_time_sec')])
    for title,metric in zip(draw_labels,dmetrics):
        total=summary['counts'][metric]
        den=total['denominator']
        k=total['numerator']
        agree(summary[metric],k/den,5.1e-7)
        if metric==dmetrics[2]:
            k=den-k
        draw_rate.append([title,name,k,den,100*k/den])
    data=[r for r in drawing if r[0]==name]
    measured=[(sum(int(r[j]) for r in data if r[j] is not None),sum(r[j] is not None for r in data)) for j in (5,8,9)]
    measured.insert(1,(sum(r[6] for r in data),sum(r[7] for r in data)))
    assert measured==[(r[2],r[3]) for r in draw_rate if r[1]==name]
    observed=[r for r in rows if r.get('wall_time_sec') is not None]
    assert len(observed)==summary['timed_targets']
    agree(sum(r['wall_time_sec'] for r in observed),summary['wall_time_sec'],1.e-6)
    values=[r['wall_time_sec'] for r in observed]
    times.append([name,len(rows),len(values),len(rows)-len(values),summary['wall_time_sec'],fmean(values),min(values),max(values)])
    for r in observed:rawtime.append([name,list(targets).index(r['target_id'])+1,r['wall_time_sec']])
add('Drawing','三路出图的分指标计数','D','指标|路径|分子|分母|通过率 (%)',draw_rate,
    '无重叠分子为可判读数减去重叠数。其余指标按各自封存的分母计算。')
add('Time','单目标实际计时','D','路径|目标总数|有效计时|未计时|累计用时 (s)|单目标均值 (s)|最短 (s)|最长 (s)',times,
    '均值从各目标原始 wall_time_sec 计算，未计时项不填零，包含有记录的子装配。')
add('Drawing32','三路二维出图的原始测量','D',
    '路径|序号|目标|类型|状态|几何保真|匹配尺寸|要求尺寸|无重叠|属性一致|计时 (s)',drawing,
    '每条路径均保留全部目标。空白表示无记录或该项不适用。')

# The product is a derived count, not a measured feasible population.
# Its vocabulary is pinned by the SHA-256 field in the sealed preregistration JSON.
def t3_dimensions():
    gp=ROOT/'IntelligentDesignEngine/deep_span/v5_unified/grammar.py'
    assert sha(gp)==P['module_sha256']['grammar.py']
    tree=ast.parse(gp.read_text(encoding='utf-8-sig'))
    defs={n.targets[0].id:n.value for n in tree.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name)}
    web=defs['ALL_27_WEB_TOPOLOGIES'].args[0]
    zones=defs['_ZONE_PREFIXES'].args[0].generators[0].iter
    card={'ALL_27_WEB_TOPOLOGIES':len(ast.literal_eval(web.args[0]))**ast.literal_eval(web.keywords[0].value),
          '_ZONE_PREFIXES':len(range(ast.literal_eval(zones.args[0])))}
    cat=defs['PRIMITIVE_CATALOG']
    result=[]
    for k,layer in zip(cat.keys,cat.values):
        values=[card[v.id] if isinstance(v,ast.Name) else len(ast.literal_eval(v)) for v in layer.values]
        result.append([ast.literal_eval(k),len(values),' × '.join(map(str,values)),math.prod(values)])
    return result
layers=t3_dimensions()
size=math.prod(r[3] for r in layers)
add('Grammar','预注册哈希所锁定的四层原语集合','P','原语层|字段数|各字段基数|组合数',layers,
    '只读解析 P.module_sha256 锁定的语法常量，按字段基数求积。该计数不等于可行构型数。')
switch=P['registration']['switching']
assert switch==E['registration']['switching']==E0['registration']['switching']
screen=[max(x['screen_max_ms'] for x in doc['summary'].values() if x['screen_max_ms'] is not None) for doc in [E0,E]]
add('Gate','不确定性门控与实测单轮筛选上限','P E0 E','版本|马氏距离上限|标准差上限|安全概率下限|筛选最长 (ms)',
    [[ver,switch['tau_ood'],switch['tau_sigma'],1-switch['alpha'],mx] for ver,mx in zip(['V5.0','V5.1'],screen)],
    '三条双环中最长筛选耗时。未包括外部生成和物理实评时间。')

def source_registry():
    rows={key:{'path':p.relative_to(ROOT).as_posix(),'sha256':sha(p)} for key,p in SRC.items()}
    for i,v in enumerate(views,1):
        rows[f'IMG{i}']={'path':v['file'],'sha256':v['sha256'],'px':v['px']}
    rows['P.grammar']={'path':'IntelligentDesignEngine/deep_span/v5_unified/grammar.py',
                       'sha256':P['module_sha256']['grammar.py'],'pinned_by':'P.module_sha256'}
    return rows

if __name__=='__main__':
    print('Verified',len(SRC),'data files;',len(tables),'sheets;',len(views),'native images')
    print('T3',size,'timings',screen,'inner',tot,'regret',regrets,'time',times)
    jwrite(OUT/'audit'/'sources.json',dict(engineering_release=False,sources=source_registry(),figure_sources=BY_FIG))
