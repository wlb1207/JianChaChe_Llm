"""Immutable C2-T3 population, strict feasibility gate and ledgers."""
from dataclasses import asdict, replace
from datetime import datetime, timezone
from functools import lru_cache
import random
import sys

import numpy as np

from . import RUN, DOC, PLAN, ROOT, ac, require, save
from ..step2_intel import bridge_suite_22 as old
from ..m2_core import active_mf_agent as a, pilot_bench as b, causal_playbook as play
from ..m1_physics import graph_dsl as dsl

FIELDS = ('family_tag kind span_mm bottom_mm height_mm gauge_mm rails wind_pa rated_kn '
          'wheel_kn offset_mm left_mm right_mm slope_pct cap_kg material_regime sway ballast web_top_mm').split()
BRIEFS = [
    ('canal_low_clearance','box',15200,7590,2630,4950,2,205,15,18,0,0,0,1.1,11500,'steel',0,2,0),
    ('upland_sound_wall','box',17850,8630,2950,5650,2,225,15,18,180,1280,0,1.7,12900,'hybrid',100,2,0),
    ('pinched_urban_viaduct','box',19860,10500,3100,4630,2,285,16,17,-210,0,950,0,12200,'steel',100,2,0),
    ('ribbed_river_crossing','五肋T梁',22950,11500,3180,9200,2,240,16,16,0,0,0,1.3,10500,'hybrid',0,0,0),
    ('paired_shipping_cells','双箱阶梯底',26850,14700,3450,8250,2,310,17,17,0,880,880,0,11800,'steel',100,0,0),
    ('east_sound_cut','box',30250,17850,3580,14350,2,295,18,19,-730,0,1980,2.6,15300,'hybrid',100,0,25650),
    ('estuary_storm_fascia','box',32350,15600,4480,12850,2,455,20,20,610,2070,630,3.1,16200,'steel',0,0,26000),
    ('ridge_twin_parapets','box',35250,23150,3830,18350,2,345,18,21,0,1820,1820,1.4,17100,'custom_hybrid',100,0,0),
    ('canted_median','box',37850,21850,4460,17750,3,265,17,17,-410,0,1390,1.9,16600,'steel',100,0,0),
    ('delta_equalized','box',40550,28950,3640,21400,3,335,21,18,0,0,0,2.7,17900,'hybrid',0,0,0),
    ('marine_quad_screen','box',43750,29150,4010,22650,4,405,20,17,320,1150,0,2.4,18400,'hybrid',100,0,0),
    ('freight_quad_long_wings','box',49000,31450,4860,27750,4,270,22,18,0,0,0,1.6,21600,'steel',0,0,0)]
FAMILIES = {f'F{i:02}':dict(zip(FIELDS,x,strict=True)) for i,x in enumerate(BRIEFS,1)}
IDS = list(FAMILIES)
STRATA = dict(compact=IDS[:3], asymmetric=['F06','F07'], triple=IDS[8:10], quad=IDS[10:])
SEEDS = [313,719]
ARMS = ['A1_NSGA2','A2_Strong_Rule_Heuristic','A3_SingleShot_Blind_LLM','A4_Chief_6Tool_Surgical_LLM']
LAYERS = ['M0_NoMemory','M1_Recent3_FlatRecipe','M2_PhysicsDist_NoUpdate',
          'M3_BayesCausal_UpdateOnly','M4_BayesCausal_Plus_AntiPattern']
ORDERS = {'Order_A': random.Random(20261225).sample(IDS, 12)}
PAIRS = [(3,1),(3,2),(4,1),(4,2),(4,3)]
REF = b.REF
HV_REF_T3 = (24.0, 300.0, 6.6)
N = 24
SECONDARY = ['rate','hv','first25','elapsed_s','rho12','rho13','rho23','keep1','keep2','keep3']
PROMPT = b.PROMPT + """
Use only this bridge and the supplied prior sources. Match the provided action vocabulary.
The 1.35-3.30 Hz band at 2 percent damping is a hard constraint on both Z and Y.
Do not infer safety from a previous bridge. Give hypotheses, not approval."""
MODEL = 'gpt-6.1-sol'
SCHEMA = 'C2-T3-R1'
BROADBAND_BAND_HZ = (1.35, 3.30)
BROADBAND_LIMIT = 6.0
DAMPING_PCT = 2.0
INTERFACE_LOCK = True


def t3_source_map():
    source = ROOT / 'IntelligentDesignEngine'
    names = [
        'live_llm_provider.py',
        'deep_span/m1_physics/run_m1_physics_verify.py',
        'deep_span/m1_physics/dual_boundary.py',
        'deep_span/m1_physics/clash_guard.py',
        'deep_span/m1_physics/deformed_clearance.py',
        'deep_span/m1_physics/graph_dsl.py',
        'deep_span/m1_physics/reconstruct.py',
        'deep_span/m1_physics/walkway_swept.py',
        'deep_span/m2_core/envelope_and_schemes.py',
        'deep_span/m2_core/pigp_active_learning.py',
        'deep_span/m2_core/diagnostic_tools.py',
        'deep_span/m2_core/soft_causal_memory.py',
        'deep_span/m2_core/active_mf_agent.py',
    ]
    names+=['deep_span/'+name+'.py' for name in (
        'm3_blind/__init__','m3_blind/protocol','m3_blind/screen','m3_blind/statistics',
        'm3_blind/t3_search','m3_blind/t3_physics','m3_blind/t3_live','m3_blind/t3_campaign',
        'm3_blind/t3_memory','m3_blind/t3_uq','m3_blind/t3_selection','m3_blind/_fusion_occt',
        'elevation_v1/_occt','elevation_v1/mechanistic_diagnosis','elevation_v1/norm_compiler',
        'mfg/auto_envelope','ansys_compiler')]
    for folder in ('m1_physics','m2_core'):
        names.extend(str(path.relative_to(source)).replace(chr(92),'/')
                     for path in (source/'deep_span'/folder).glob('*.py'))
    return {str(source/name):ac.sha(source/name) for name in sorted(set(names))}


def case(fid):
    p=FAMILIES[fid]
    c=old.case(fid,*(p[k] for k in ('span_mm','bottom_mm','height_mm','gauge_mm','wind_pa',
             'rated_kn','wheel_kn','rails','offset_mm','left_mm','right_mm')),kind=p['kind'],slope=p['slope_pct'])
    c.fields['web_top_mm']=p['web_top_mm']
    return c


@lru_cache(None)
def brief(fid):
    p=FAMILIES[fid]
    n,g,P=p['rails'],p['gauge_mm'],p['rated_kn']
    r=dsl.Rails(tuple(np.linspace(-g/2,g/2,n)),40 if n>2 else 0,.4 if n>2 else 0)
    s=dsl.StructuralGraph(fid,dsl.Bridge.from_fields(case(fid).fields),r,P,P,
                          sway_bays=p['sway'],ballast=p['ballast'])
    if p['material_regime']!='steel':
        s=a.apply(s,['deck_6082-T6'])
    if p['material_regime']=='custom_hybrid':
        s=dsl.rewrite_zone_material_and_joints(s,'root_truss','C1-HS-study',
                    replace(dsl.REG['Q460C'],haz_factor=.87,E_mpa=203000))[0]
    return s,p['cap_kg']


def layout(s,f):
    l=dsl.layout(s,f)
    if s.name in FAMILIES and FAMILIES[s.name]['kind']!='box':
        # Recesses change the bridge solid, not the two external web approaches.
        e=case(s.name).envelope
        require(all(any(u+135<=x<=v-135 for u,v in e.bottom_segments_mm)
                    for x in s.rails.positions),'rail over recess')
        l['contours'][0]=e.contours[0].vertices
    return l


def signature(s):
    q=s.bridge
    return [q.span,q.bottom,q.height,s.rails.positions[-1]-s.rails.positions[0],len(s.rails.positions)]


def inventory():
    history={c.name:[c.fields[k] for k in ('span_mm','bottom_mm','height_mm','gauge_mm','rails')]
             for c in old.CORE_16+old.BLIND_6+old.EXTRA}
    history.update({s.name:signature(s) for s in dsl.fleet()})
    history.update({s.name:signature(s) for s,_ in b.bridges()})
    return history


def check():
    past=inventory()
    require(len(past)==41 and len({x['family_tag'] for x in FAMILIES.values()})==12,'catalogue')
    gaps={}
    for fid,p in FAMILIES.items():
        s,_=brief(fid)
        dsl.grammar(s)
        layout(s,s.bindings()[0])
        x=signature(s)
        require(fid not in past and p['family_tag'] not in past,'identity')
        # Reflection and paraphrase invariant. Demand multiple altered physical dimensions.
        distances={k:sorted(abs(np.log(np.array(x[:4])/y[:4])),reverse=True)[1]
                   for k,y in past.items() if x[-1]==y[-1]}
        require(all(x[0]!=y[0] and x[1]!=y[1] and x[3]!=y[3] for y in past.values()),'coordinate reuse')
        require(min(distances.values())>.045,'near duplicate')
        gaps[fid]=min(distances.values())
        past[fid]=x
    return gaps


def plan():
    return dict(
        engineering_release=False, schema=SCHEMA, families=FAMILIES,
        graphs={k: asdict(a.promote_t3(brief(k)[0])) for k in IDS}, disjoint=check(),
        historical=inventory(), sources=t3_source_map(), seeds=SEEDS, budget=N,
        physics_evidence_sha256=ac.sha(ROOT/'docs'/'deep_span_m1_physics_evidence.json'),
        m2_evidence_sha256=ac.sha(ROOT/'docs'/'deep_span_m2_core_evidence.json'),
        HV_ref=HV_REF_T3, arms=ARMS,
        minimization=['mass_t','stress_mpa','max(broadband_frf_z,broadband_frf_y)'],
        hv='Normalized exact 3-D union over verified points only. Reference exceeds all three hard caps.',
        orders=ORDERS, order_rng='Python random.Random(20261225).sample(IDS,12)',
        strata=STRATA, model=MODEL, action_vocabulary=a.T3_ACTIONS,
        grammar='One action per locus. Arms, tower elevations and the full boarding access contract locked.',
        alias='a_frame is realized by the T1 haunched_root constructor. Inactive loci do not earn budget.',
        broadband=dict(band_hz=list(BROADBAND_BAND_HZ), damping_pct=DAMPING_PCT,
                       limit=BROADBAND_LIMIT, axes=['Z', 'Y'], hard_constraint=True),
        l2_constraints=dict(interface_lock=True, clash_guard=True,
                            loaded_clearance=True, deck_plate=True,
                            broadband_strict=True),
        mechanics=dict(max_stress_mpa=250,grade_utilization_max=1,buckling_min=2,
                        min_rail_kn=6,seat_positive=True,wheel_limit='brief',mass_cap='brief',
                        k_nom_min=1.50,k_105_min=1.50,k_park_min=1.25,live_arm_and_bay_max=1,
                        standing_min_mm=1825,width_min_mm=880,structure_gap_min_mm=150,
                        walking_floor='span floor 0.55/0.38/0.28 Hz, native T1 additionally checks 90 percent of same-design fast frequency'),
        uq=dict(samples=40,corners=16,lhs=24,seed=20261227,trigger=.95,rail_settlement_mm=[0,.8],
                damping_pct=[1.5,2.5],wind_factor=[1,1.15],live_factor=[1,1.10],
                selection='Lowest maximum utilization verified candidate per bridge across Ledger A. Up to 12 distinct nominal neighbours, 3 verified alternatives receive full ensemble, no changes to trial results.'),
        memory=dict(mode='SoftCausalMemory', hard_kill_vetoes=False,
                    prefix_only=True, same_bridge_reset=True),
        ledger_a=dict(bridges=IDS, per_bridge_reset=True, cross_bridge_memory=False,
                      seeds=SEEDS, budget=N,
                      A1='Deb NSGA-II, population 8, two offspring generations, crowding and tournaments',
                      A2='Mechanism-directed compound neighbourhood with measured sensitivity updates',
                      A3='One live call with brief and action vocabulary only, then seeded mutations',
                      A4='Four measured factorial cells, up to five live turns, then seeded live-parent mutations',
                      gp='All screened interventions verified within fixed N. Bank eligibility requires solver convergence and full L2 geometry pass.'),

        ledger_b=dict(orders=list(ORDERS), prefix_only=True, seed=313,
                      trial_source='36 fresh live trials, zero Ledger A reuse',
                      lessons='Verified earlier M_None controls from Ledger B only, top six by geometric similarity and utilization',
                      placebo='Same ranked contexts, permute recipe assignments within the eligible prefix. Fewer than two lessons does not support mismatching.',
                      arms=['M_None', 'M_Shuffled', 'M_TrueCausalSoft'],
                      permutation_tests=4096, correction='Holm-Bonferroni',
                      bootstrap_ci=0.95),
        native=dict(max_workers=1, champions=4, strata=list(STRATA),
                    selection='Verified Ledger A, prefer actual direct A4 topological switches after baseline broadband failure, then minimize risk tuple in t3_selection.py. Lock all before export. No substitution.',
                    ansys_version='18.0', occt='stock elevation_v1/_occt.py'),
        prompt='Use six read-only mechanistic diagnostics, propose a legal T3 action recipe, and return a physical hypothesis. Never infer safety from memory. Return JSON only.',
        design='Cold start without historical traces. Historical disjointness check covers the 41-item inventory only. Earlier T3 pilots, user probes and T1 F06 exposure preclude a global never-seen claim.',
        stats=dict(pairs=[['M_TrueCausalSoft','M_None'],['M_TrueCausalSoft','M_Shuffled'],['M_Shuffled','M_None']],
                   solved_rate='any verified per bridge',first25='first verified evaluation, 25 if unsolved',
                   eval_efficiency='verified count divided by 24',family_size=12,sign_flip_permutations=4096,
                   correction='Holm-Bonferroni', bootstrap=30000,
                   metrics=['solved_rate', 'first25', 'HV', 'eval_efficiency']))


def frozen():
    x=ac.read(PLAN)
    digest=x.pop('protocol_sha256')
    require(digest==ac.seal(x) and ac.sha(PLAN)==ac.sha(RUN/'protocol_frozen.json'),'protocol seal')
    stable={k:v for k,v in x.items() if k not in ('utc','frozen_utc')}
    require(ac.seal(stable)==ac.seal(plan()),'plan drift')
    return digest


def freeze():
    RUN.mkdir(parents=True, exist_ok=True)
    if PLAN.exists() or (RUN/'protocol_frozen.json').exists():
        return frozen()
    require(not any((RUN/k).exists() for k in
                ('checkpoints','ledger_a','ledger_b','sse','promotions.json','ansys','cad')),'late preregistration')
    value=dict(plan(),utc=datetime.now(timezone.utc).isoformat())
    value['frozen_utc']=value['utc']
    value['protocol_sha256']=ac.seal(value)
    for path in (PLAN,RUN/'protocol_frozen.json'):
        require(path==path.resolve(),'seal redirection')
        path.parent.mkdir(parents=True, exist_ok=True)
        ac.put(path,value)
        path.chmod(0o444)
    return frozen()


if __name__=='__main__':
    if sys.argv[1:]==['--freeze']:
        print(freeze())
    else:
        print(check())
