"""Shared observation schema, corrected deterministic policy, and safe decisions.

Policies see only the current tool observation and prior queried observations.
Neither the answer key nor cache inventory nor globally recommended layouts is
available. The global geometry status/count is an explicit shared tool output.
"""
from copy import deepcopy
from dataclasses import asdict
import hashlib
import json

from envelope_solver import ALLOWED_N1, ALLOWED_N2
from envelope_solver_v2 import build_car_half_geometry_v2
from run_step2_independent_benchmark import _eval_single_layout_v2
from llm_closed_loop_engine import build_repair_system_prompt

VERSION = "2.3.0-fair-repair"
MAX_DECISIONS = 12
TASK_KEYS = ('id','customer_text','bridge','initial_n1','initial_n2','initial_spec','mass_cap_kg','mass_waivable','budget')
GUARD_KNOWLEDGE = '''
【v2.3所有方法共用的执行约定】
下列硬质量冲突条款优先于上文对“锁定布局”的通用简述。
1. 最多12轮决策、6次候选力学评价；每次候选包含名义与实测腹杆两套结果。缓存命中仍占一次评价预算。
2. 不重复提议已访问的完整候选(N1,N2,spec_id)；换规格不是重复布局。无效提议占决策轮次，不重复求解。
3. 当前反馈额外给出端塔允许标高区间与桥面顶标高：桥面低于区间时减小N2，高于区间时增大N2。
4. 固定轨距不可改N1；几何通过且仅力学失败时锁定(N1,N2)。已观测到不可豁免质量超限时允许重选更轻布局，再核验几何。模型与规则都受相同拦截。
5. ACCEPT必须指向已经实测力学与质量条件均合格的候选，软质量目标超限需显式说明让步；不得放宽硬质量上限。
6. DECLARE_INFEASIBLE只有模板几何穷举工具状态可直接认证。仅预算耗尽或当前布局未找到截面不等于整个域无解。
7. 未穷尽更轻规格不声称最轻。找不到候选可STOP_SEARCH，但必须保留未解决状态；规则与模型均无全局推荐布局答案。
'''


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode('utf-8')).hexdigest()


def sanitize_task(task):
    return {k:deepcopy(task[k]) for k in TASK_KEYS}


def system_prompt(catalog):
    return build_repair_system_prompt(catalog) + GUARD_KNOWLEDGE


def geometry_feedback(bridge,n1,n2,spec):
    diagnostic=_eval_single_layout_v2(bridge,n1,n2,chord_h_mm=spec['chord_h_mm'])
    car=build_car_half_geometry_v2(n1,n2,chord_h_mm=spec['chord_h_mm'])
    diagnostic['tower_vertical_envelope_y_mm']=[car['inner_steel_polyline'][-2][1]-500.,car['inner_steel_polyline'][-1][1]]
    diagnostic['deck_top_y_mm']=float(bridge.walkway_to_soffit_mm)+float(bridge.girder_height_mm)
    diagnostic['template_status_credit']='deterministic finite-domain geometry tool, not policy inference'
    return diagnostic


def observation(task,current,geometry,geometry_history,mechanics_history,visited,locked_layout,errors,catalog):
    return {'customer_requirements':deepcopy(task), 'current_state':{'n1':current[0],'n2':current[1],'spec_id':current[2]},
            'current_v2_geometry_diagnostic':deepcopy(geometry),'geometry_attempt_history':deepcopy(geometry_history),
            'evaluated_apdl_history':deepcopy(mechanics_history),'visited_full_candidates':[list(x) for x in sorted(visited)],
            'remaining_budget_apdl':max(0,task['budget']-len(mechanics_history)),
            'remaining_decision_budget':MAX_DECISIONS-len(geometry_history),
            'layout_locked_after_geometry':list(locked_layout) if locked_layout else None,
            'guard_feedback':deepcopy(errors),'catalog':deepcopy(catalog)}


def decision(action,layer,n1=None,n2=None,spec=None,reason='',waiver=False):
    return {'action':action,'fault_layer':layer,'n1':n1,'n2':n2,'spec_id':spec,
            'waive_soft_mass_cap':waiver,'reasoning':reason}


def corrected_rule(obs):
    task=obs['customer_requirements'];g=obs['current_v2_geometry_diagnostic'];state=obs['current_state']
    n1,n2=state['n1'],state['n2'];visited={tuple(x) for x in obs['visited_full_candidates']}
    history=obs['evaluated_apdl_history'];catalog=obs['catalog'];fixed=task['bridge']['rail_mode']=='fixed'
    if g['template_status']=='INFEASIBLE_IN_TEMPLATE':
        return decision('DECLARE_INFEASIBLE','LAYOUT_LAYER',reason='共享几何工具在有限模板内全无解，按工具证据拒判。')
    feasible=[h for h in history if h['feasible']]
    if feasible:
        best=min(feasible,key=lambda h:h['mass_kg'])
        waiver=bool(task['mass_cap_kg'] is not None and best['mass_kg']>task['mass_cap_kg'] and task['mass_waivable'])
        return decision('ACCEPT','NONE',best['n1'],best['n2'],best['spec_id'],'按实测反馈接受已测试合格候选；不外推未测试空间最优性。',waiver)
    if obs['remaining_budget_apdl']<=0:
        return decision('STOP_SEARCH','MEMBER_SECTION_LAYER',reason='候选预算耗尽；未获得全域无解证书。')
    cap=task['mass_cap_kg']
    overweight=cap is not None and not task['mass_waivable'] and any(h['n1']==n1 and h['n2']==n2 and h['mass_kg']>cap for h in history)
    if g['geometry_pass'] and overweight and obs['layout_locked_after_geometry'] is None:
        candidates=[(n1,n2-1)]+([(n1-1,n2)] if not fixed else [])
        candidates += sorted([(i,j) for i in ALLOWED_N1 for j in ALLOWED_N2 if (not fixed or i==n1)],key=lambda p:(abs(p[0]-n1)+abs(p[1]-n2),p[1],p[0]))
        for i,j in candidates:
            if i in ALLOWED_N1 and j in ALLOWED_N2 and (i,j,'S0') not in visited:
                return decision('PROPOSE_LAYOUT','LAYOUT_LAYER',i,j,'S0','观测到硬质量冲突，改用未访问的更轻/相邻布局并重新核验几何。')
        return decision('STOP_SEARCH','LAYOUT_LAYER',reason='硬质量冲突下无未访问布局；未取得整个目录无解证书。')
    if not g['geometry_pass'] and obs['layout_locked_after_geometry'] is None:
        codes={v['code'] for v in g['violations']}
        proposed=[]
        if cap is not None and not task['mass_waivable'] and not fixed and 'BRIDGE_COLLISION' not in codes and g['tower_edge_gap_mm']>1800 and codes & {'RAIL_GAUGE_EXCEEDS_SOFFIT','INSPECTION_UNREACHABLE'}:
            proposed.append((n1-1,n2-1,'hard mass goal with excessive rail width/coverage and tower offset -> reduce both bay counts, then recheck'))
        if 'RAIL_GAUGE_EXCEEDS_SOFFIT' in codes and not fixed:
            proposed.append((n1-1,n2,'free rail width -> reduce N1'))
        if 'BRIDGE_COLLISION' in codes:
            proposed.append((n1,n2+1,'bridge collision -> extend N2'))
        if 'INSPECTION_UNREACHABLE' in codes and 'BRIDGE_COLLISION' not in codes and not fixed:
            proposed.append((n1-1,n2,'free rail uncovered web -> reduce N1, do not increase N2 first'))
        if 'TOWER_EDGE_MISALIGNED' in codes:
            low,high=g['tower_vertical_envelope_y_mm'];deck=g['deck_top_y_mm']
            if deck<low:proposed.append((n1,n2-1,'deck below tower interval -> shorten N2'))
            elif deck>high:proposed.append((n1,n2+1,'deck above tower interval -> extend N2'))
            elif g['tower_edge_gap_mm']>1800:proposed.append((n1,n2-1,'tower outside lateral envelope -> shorten N2'))
        # Deterministic fallback needs no extra geometry probes or oracle.
        all_layouts=[(i,j) for i in ALLOWED_N1 for j in ALLOWED_N2 if not fixed or i==n1]
        all_layouts.sort(key=lambda p:(abs(p[0]-n1)+abs(p[1]-n2),abs(p[1]-n2),p[0],p[1]))
        proposed += [(i,j,'unvisited local/deterministic fallback') for i,j in all_layouts]
        for i,j,reason in proposed:
            if i in ALLOWED_N1 and j in ALLOWED_N2 and (not fixed or i==n1) and (i,j,'S0') not in visited:
                return decision('PROPOSE_LAYOUT','LAYOUT_LAYER',i,j,'S0',reason)
        return decision('STOP_SEARCH','LAYOUT_LAYER',reason='无未访问的合法布局；不重复回访，不声称全域力学无解。')
    for spec in catalog:
        candidate=(n1,n2,spec['spec_id'])
        if candidate not in visited:
            return decision('PROPOSE_SPEC','MEMBER_SECTION_LAYER',*candidate,'按共享从轻到重目录检查下一个未测规格。')
    return decision('STOP_SEARCH','MEMBER_SECTION_LAYER',reason='当前布局目录已测完；不将局部目录结果当作全布局无解。')


def check_proposal(task,current,proposal,visited,locked_layout,catalog):
    """Same fail-closed action gate for deterministic and LLM policies."""
    action=proposal.get('action')
    if proposal.get('waive_soft_mass_cap') and not task['mass_waivable']:
        return 'UNAUTHORIZED_HARD_MASS_WAIVER'
    if action not in ('PROPOSE_LAYOUT','PROPOSE_SPEC','COMPARE_SPEC','ACCEPT','DECLARE_INFEASIBLE','STOP_SEARCH'):
        return 'UNKNOWN_ACTION'
    if action in ('DECLARE_INFEASIBLE','STOP_SEARCH'):return None
    n1,n2,spec=proposal.get('n1'),proposal.get('n2'),proposal.get('spec_id')
    if type(n1) is not int or type(n2) is not int or n1 not in ALLOWED_N1 or n2 not in ALLOWED_N2:return 'OUT_OF_TEMPLATE'
    if spec not in {s['spec_id'] for s in catalog}:return 'UNKNOWN_SPEC'
    if task['bridge']['rail_mode']=='fixed' and abs(4200+1050*(n1-4)-task['bridge']['rail_gauge_mm'])>1:return 'FIXED_RAIL_MUTATED'
    if locked_layout and (n1,n2)!=tuple(locked_layout):return 'LAYOUT_LOCKED_AFTER_GEOMETRY'
    if action!='ACCEPT' and (n1,n2,spec) in visited:return 'REPEATED_CANDIDATE'
    return None
