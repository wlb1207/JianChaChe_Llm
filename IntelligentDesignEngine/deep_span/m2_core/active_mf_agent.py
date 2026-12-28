"""Budgeted search on A1 rewrites. A cache hit never adds a selection or an L1 charge."""
import json
import time
from dataclasses import asdict,replace,fields as dataclass_fields
from functools import lru_cache
import numpy as np
from . import RUN
from .mechanics import dsl,ac,h,md,prepare,analyze,require
from .objectives_v2 import (f1_procurement_transport_rmb,f2_fab_maint_hours,f3_disturbance_risk,
                            utilization,frontier)
from ..m1_governance.verdict_engine import Check,VerdictState as State,aggregate
from ..m1_governance.surrogate_gate import Domain,SurrogateGatekeeper
from ..m1_physics import deformed_clearance as dc
from ..m1_physics.native import states
from ..m1_physics.walkway_swept import portal
from ..elevation_v1.materials_and_joints import deck_plate_gate
from ..m3_nlp_nego import ledger

# Same action vocabulary in all arms. Every action compiles to exactly one A1 rewrite.
OPS=('arms_and_towers','portal','bracing','equalizers','material','stiffening')
STOCK=dict(root=[(140,80,6),(160,80,10),(180,80,12),(200,80,16)],
           outer=[(100,80,4),(120,80,6),(160,80,12),(180,80,16)],
           mid=[(100,80,5),(140,80,10),(180,80,14)],
           leg=[(100,80,6),(160,80,12)],tie=[(60,50,4),(80,80,6),(100,80,8)],
           diaphragm=[0,10],doubler=[0,8])
ACTIONS={f'{k}_{x[0] if isinstance(x,tuple) else x}':('stiffening',k,x)
         for k,v in STOCK.items() for x in v}
ACTIONS.update({f'sway_{x}':('bracing','sway_bays',x) for x in (0,4,12,100)})
ACTIONS.update({f'bottom_{x}':('bracing','bottom',x) for x in ('landing','all','alternate','ramps','portal')})
ACTIONS.update({f'web_{x}':('bracing','web',(50,80,x)) for x in (4,8,10)})
ACTIONS.update({f'header_{w}':('portal','width',w) for w in (200,280,340)})
ACTIONS.update({f'seat_{k}':('equalizers','kn_mm',k) for k in (10,25,50,80)})
ACTIONS.update({f'deck_{x}':('material','deck_walkway',x) for x in ('Q355B','6082-T6')})
ACTIONS.update({f'grade_{x}':('material','root_truss',x) for x in ('Q355B','Q460C')})
ACTIONS.update({f'extend_{x}':('arms_and_towers','arms',x) for x in (150,450)})
ACTIONS.update({f'raise_{x}':('arms_and_towers','towers',x) for x in (120,400,1000)})
PROBES=['extend_150','header_280','bottom_all','seat_25','deck_6082-T6','root_180',
        'tie_100','sway_0','web_10','outer_160','tie_60','bottom_alternate','leg_160','root_140']

# T3 Level-3 vocabulary.  ``a_frame`` is retained as a user-facing action
# label.  The immutable T1-R2 constructor currently realizes that action with
# its validated ``haunched_root`` framing mode, so no unvalidated graph value is
# sent into the physics layer.
TOPOLOGY_ACTIONS = {
    'framing_portal_straight': ('topology', 'framing_mode', 'portal_straight'),
    'framing_a_frame': ('topology', 'framing_mode', 'a_frame'),
    'framing_haunched_root': ('topology', 'framing_mode', 'haunched_root'),
    'framing_fish_belly': ('topology', 'framing_mode', 'fish_belly'),
    'web_topology_warren': ('topology', 'web_topology', ('warren', 'warren', 'warren')),
    'web_topology_x_brace': ('topology', 'web_topology', ('x_brace', 'x_brace', 'x_brace')),
    'web_topology_k_brace': ('topology', 'web_topology', ('k_brace', 'k_brace', 'k_brace')),
    'portal_stays_none': ('topology', 'portal_stays', 'none'),
    'portal_stays_transverse_x': ('topology', 'portal_stays', 'transverse_x'),
    'portal_stays_longitudinal_z': ('topology', 'portal_stays', 'longitudinal_z'),
    'portal_stays_spatial_xz': ('topology', 'portal_stays', 'spatial_xz'),
    'root_depth_delta_0': ('topology', 'root_depth_delta_mm', 0.0),
    'root_depth_delta_350': ('topology', 'root_depth_delta_mm', 350.0),
    'root_depth_delta_550': ('topology', 'root_depth_delta_mm', 550.0),
    # T3-R1 compact-stratum repair vocabulary.  These are legal T1 graph
    # rewrites and are deliberately explicit so the budget cannot hide a
    # no-op section or topology alias.
    'root_depth_delta_180': ('topology', 'root_depth_delta_mm', 180.0),
    'root_depth_delta_300': ('topology', 'root_depth_delta_mm', 300.0),
    'root_depth_delta_450': ('topology', 'root_depth_delta_mm', 450.0),
    'stay_section_60x60x5': ('topology', 'stay_section', (60, 60, 5)),
    'stay_section_70x50x5': ('topology', 'stay_section', (70, 50, 5)),
    'stay_section_79x59x5': ('topology', 'stay_section', (79, 59, 5)),
    'stay_section_40x40x4': ('topology', 'stay_section', (40, 40, 4)),
    'stay_section_20x20x2': ('topology', 'stay_section', (20, 20, 2)),
    'web_topology_k_x_x': ('topology', 'web_topology', ('k_brace', 'x_brace', 'x_brace')),
    'web_topology_k_x_w': ('topology', 'web_topology', ('k_brace', 'x_brace', 'warren')),
    'web_topology_w_x_k': ('topology', 'web_topology', ('warren', 'x_brace', 'k_brace')),
    'sway_zones_all': ('topology', 'sway_zones', ('root', 'mid', 'outer')),
    'bottom_zones_all': ('topology', 'bottom_zones', ('root', 'mid', 'outer')),
    'tower_clash_clearance_on': ('topology', 'clash_clear_tower', True),
    'ballast_0': ('topology', 'ballast', 0),
    'root_140_5': ('stiffening', 'root', (140, 80, 5)),
    'mid_120': ('stiffening', 'mid', (120, 80, 6)),
    'root_120': ('stiffening', 'root', (120, 80, 5)),
    'mid_100_4': ('stiffening', 'mid', (100, 80, 4)),
    'outer_100_5': ('stiffening', 'outer', (100, 80, 5)),
    'leg_120': ('stiffening', 'leg', (120, 80, 8)),
    'leg_140': ('stiffening', 'leg', (140, 80, 10)),
    'sway_zones_none': ('topology', 'sway_zones', ()),
    'bottom_zones_none': ('topology', 'bottom_zones', ()),
}
ACTIONS.update(TOPOLOGY_ACTIONS)


def act(s,key):
    op,k,x=ACTIONS[key]
    if op=='topology':
        from ..m1_physics import reconstruct
        from ..m1_physics.graph_dsl import Level3Graph,StructuralGraph
        if not isinstance(s,Level3Graph):
            values={f.name:getattr(s,f.name) for f in dataclass_fields(StructuralGraph)}
            s=Level3Graph(**values,interface_lock=True)
        if k=='framing_mode':
            # The T1-R2 validator accepts haunched_root and fish_belly.  The
            # public a_frame label is a sanctioned haunched-root realization.
            mode={'portal_straight':'uniform','a_frame':'haunched_root'}.get(x,x)
            return reconstruct.rewrite_framing_and_haunch(s,framing_mode=mode,
                root_depth_delta_mm=(350.0 if x=='a_frame' and not s.root_depth_delta_mm else s.root_depth_delta_mm))[0]
        if k=='portal_stays':
            return reconstruct.rewrite_portal_stays(s,portal_stays=x)[0]
        if k=='web_topology':
            return reconstruct.rewrite_zonal_web_topology(s,web_topology=x)[0]
        return replace(s,**{k:x})
    if op=='bracing':
        return dsl.rewrite_lateral_bracing_topology(s,**(dict(bays=s.sway_bays,bottom=s.bottom,web=s.web)|
              {('bays' if k=='sway_bays' else k):x}))[0]
    if op=='stiffening':
        return dsl.rewrite_local_stiffening(s,**{k:x})[0]
    if op=='material':
        return dsl.rewrite_zone_material_and_joints(s,k,x)[0]
    if op=='portal':
        return dsl.rewrite_portal_header_clearance(s,replace(s.portal,width=x))[0]
    if op=='equalizers':
        return dsl.rewrite_rail_equalizer_system(s,s.rails.positions,x,.4)[0]
    l=dsl.layout(s,s.bindings()[0])
    sides=list(l['sides'].values())
    arms=tuple(abs(v['base_x']-r) for v,r in zip(sides,(l['rails'][0],l['rails'][-1])))
    towers=tuple(v['height'] for v in sides)
    return dsl.rewrite_asymmetric_arms_and_towers(s,tuple(a+x for a in arms) if k=='arms' else s.arms,
                  tuple(t+x for t in towers) if k=='towers' else s.towers)[0]


def apply(s,recipe):
    for key in recipe:
        s=act(s,key)
    return s


def promote_t3(s):
    """Promote an A1 graph to a locked T3 Level-3 graph without editing A1."""
    from ..m1_physics.graph_dsl import Level3Graph,StructuralGraph
    if isinstance(s,Level3Graph):
        if not s.interface_lock:
            return replace(s,interface_lock=True)
        return s
    values={f.name:getattr(s,f.name) for f in dataclass_fields(StructuralGraph)}
    return Level3Graph(**values,interface_lock=True)


def apply_t3(s,recipe):
    """Apply a T3 recipe with an immutable boarding-interface lock."""
    from ..m1_physics.reconstruct import interface_audit,validate_level3
    before=s=promote_t3(s)
    used=set()
    for key in recipe:
        require(isinstance(key,str) and key in ACTIONS,'unknown action')
        op,locus,_=ACTIONS[key]
        require(op!='arms_and_towers','boarding interface lock')
        require(locus not in used,'duplicate locus '+locus)
        used.add(locus)
        s=act(s,key)
    audit=interface_audit(before,s)
    require(s.interface_lock is True and audit['passed'] and not audit['changed']
            and before.access==s.access and not audit['reason'],'boarding interface unlocked')
    validate_level3(s)
    dsl.grammar(s)
    return s


def probes(s):
    return [('deck_Q355B' if dict(s.zones)['deck_walkway']!='Q355B' else key)
            if key=='deck_6082-T6' else ('bottom_landing' if key=='bottom_all' and s.bottom=='all' else key)
            for key in PROBES]


def evaluate(s,data,cap,adjoint=False):
    l,shop,items,g,sha=data
    m,_,_=analyze(s,g,adjoint)
    f1=f1_procurement_transport_rmb(s,items,l)
    f2=f2_fab_maint_hours(s,items)
    ratios=utilization(s,m,cap)
    obj=[f1['rmb'],f2['hours'],f3_disturbance_risk(ratios)]
    return dict(physics_sha256=sha,metrics=m,objectives=obj,ratios=ratios,
                r={k:max(0,v-1) for k,v in ratios.items()},active=max(ratios,key=ratios.get),
                feasible=obj[-1]<=1,components=f1['components'],waste_kg=f1['waste_kg'],labor=f2['totals'])


def signature(s,cap):
    v=asdict(s)
    del v['name']
    return ac.seal([v,cap])


def sensitivity(a,b):
    x,y=a['objectives'],b['objectives']
    return (max(a['r'].values())-max(b['r'].values()))/(1+abs(y[0]/x[0]-1)+abs(y[1]/x[1]-1))


def four_cell(base,a,b,ab):
    return dict(risk=ab['objectives'][2]-a['objectives'][2]-b['objectives'][2]+base['objectives'][2],
                **{k:ab['ratios'][k]-a['ratios'][k]-b['ratios'][k]+base['ratios'][k] for k in base['ratios']})


def verdict(flags):
    return aggregate([Check(k,State.UNVERIFIED if v is None else State.PASS if v else State.FAIL)
                      for k,v in flags.items()])


@lru_cache(None)
def gatekeeper():
    return SurrogateGatekeeper()


def l2(s,row,visual=False):
    l,m,items,g,sha=prepare(s)
    require(sha==row['physics_sha256'],'wrong promotion')
    stats,U,modal=analyze(s,g)
    require(abs(stats['frf']['Z']['acc']-row['metrics']['frf']['Z']['acc'])<1e-8,'L1 replay')
    b=s.bridge
    reg=s.registry()
    families=tuple(sorted({reg[v].family for _,v in s.zones}))
    asym=bool(b.offset or b.barriers[0]!=b.barriers[1] or s.arms[0]!=s.arms[1] or s.towers[0]!=s.towers[1])
    domain=Domain(families,len(g['rails']),'open_portal_truss',asym,b.span/1000)
    features=[b.span/25000,max(g['arms'])/10000,s.depth/1800,len(g['rails'])/2,
              g['kg']/10000,0,stats['hz'][0],stats['hz'][1]/3]
    gate=gatekeeper().assess(features,domain,float(row['objectives'][2]))
    plate=deck_plate_gate(dict(s.zones)['deck_walkway'],m['thickness'],registry=reg)
    clearance,_=dc.evaluate(m['parts'],g,U,[f'{d}/{k}' for d,k in states(g)])
    p=portal(m['parts'])
    flags=dict(fast=row['feasible'],plate=plate['passed'],clearance=clearance['clearance_pass'],
               access=p['standing_mm']>=1825 and p['width_mm']>=880 and min(p['hook_mm'],p['guide_mm'])>0)
    res=dict(gate=gate,plate=plate,clearance=clearance,portal=p,flags=flags,verdict=verdict(flags))
    if visual:
        from ..m2_vision import renderer_3d as renderer, visual_critic
        g.update(design=s.bindings()[1].record(),zones=dict(s.zones))
        amps=np.array([modal['modes'][ids,2].mean(0) for ids in md.platform(g)])
        info=dict(kg=g['kg'],**{'frf_'+k:t['acc'] for k,t in stats['frf'].items()})
        from types import SimpleNamespace
        # The renderer's original helper asserts an obsolete -380 header. Use the measured A1 face.
        helper=SimpleNamespace(**dict(vars(renderer.el),clearance=lambda _:dict(soffit_y=p['standing_mm']-p['tread_mm'])))
        scene=h.bind(renderer.extract,el=helper)((g,modal,info,amps,m,l))
        png=renderer.render(scene)
        ac.put(RUN/(sha+'.png'),png)
        out,record=call('vision_'+sha[:12],visual_critic.SYS,{'audit':'Advisory review, fast beam model.'},png)
        res.update(visual=dict(sha256=ledger.ll.sha(png),reply=out,receipt=record['seal']))
    return res


def call(label,sys,prompt,png=None):
    payload=ledger.request(sys,[ac.encode(prompt).decode()],png)
    key=label+'_'+ac.seal(payload)[:10]
    send=h.bind(ledger.call,RUN=RUN/'sse')
    for i in range(9):
        name=f'{key}_{i}'
        if i>=3 and not (RUN/'sse'/name).exists():
            time.sleep(min(90,5*2**(i-3)))
        output,row=send(name,payload,True)
        if isinstance(output,dict) and (row.get('usage') or {}).get('total_tokens',0)>0:
            return output,row
        print('invalid response',name,row.get('error','unparsed'),flush=True)
    raise RuntimeError('No valid online reply for '+label)


class Chief:
    def __init__(self,base,cap=None):
        self.base,self.cap=base,cap
        self.cache,self.alias={},{}
        self.rows,self.events,self.interactions=[],[],[]
        self.start=time.monotonic()
        self.counts=dict(L0=0,L1=0,L2=0,L3=0,duplicates=0,tokens=0)
        self.tried=set()

    def propose(self,recipe,adjoint=False):
        recipe=list(recipe)
        self.counts['L0']+=1
        self.tried.update(ACTIONS[k][0] for k in recipe)
        try:
            s=apply(self.base,recipe)
            dsl.grammar(s)
            key=signature(s,self.cap)
            if key not in self.alias:
                data=prepare(s)
                self.alias[key]=data[-1]
            sha=self.alias[key]
        except (ValueError,StopIteration,IndexError,KeyError,AssertionError) as e:
            self.events.append(dict(recipe=recipe,rejected=str(e)))
            return None
        if sha in self.cache:
            self.counts['duplicates']+=1
            hit=self.cache[sha]
            self.events.append(dict(recipe=recipe,hit=hit['index'],solver_cost=0,
                nudge='Avoid repeats. Untried operators: '+', '.join(sorted(set(OPS)-self.tried)),
                untried_actions=sorted(set(ACTIONS)-{k for r in self.rows for k in r['recipe']})))
            return hit
        row=evaluate(s,data,self.cap,adjoint)
        self.counts['L1']+=1
        row.update(index=len(self.rows),recipe=recipe)
        self.cache[sha]=row
        self.rows.append(row)
        return row

    def probe(self,n,cells=2):
        base=self.propose([],True)
        singles=[]
        for key in probes(self.base):
            b=self.propose([key])
            if b and b['index'] and b not in singles:
                b['sensitivity']=sensitivity(base,b)
                singles.append(b)
            if len(singles)>=n:
                break
        ranked=sorted(singles,key=lambda r:r['objectives'][2])
        made=0
        for a in ranked:
            for b in ranked:
                ka,kb=a['recipe'][0],b['recipe'][0]
                if a is b or ACTIONS[ka][1]==ACTIONS[kb][1]:
                    continue
                if any(set(cell['indices'][1:3])=={a['index'],b['index']} for cell in self.interactions):
                    continue
                def tension(q):
                    delta=np.asarray(q['objectives'])-base['objectives']
                    return q['sensitivity']<=0 or min(delta)<0<max(delta)
                if not (tension(a) or tension(b)):
                    continue
                ab=self.propose([ka,kb])
                if ab and ab['index'] not in (0,a['index'],b['index']):
                    self.interactions.append(dict(indices=[0,a['index'],b['index'],ab['index']],
                                                  effect=four_cell(base,a,b,ab)))
                    made+=1
                    if made==cells:
                        return

    def packet(self):
        return dict(bridge=asdict(self.base.bridge),rails=asdict(self.base.rails),cap=self.cap,
            stock={k:v for k,v in asdict(self.base).items() if k not in ('name','bridge','rails','materials','joints')},
            allowed=ACTIONS,adjoint=self.rows[0]['metrics']['adjoint'],
            evaluations=[dict(i=r['index'],recipe=r['recipe'],f=[round(v,5) for v in r['objectives']],
                active=r['active'],S=r.get('sensitivity'),modes=np.round(r['metrics']['hz'][:5],4),
                Z=r['metrics']['frf']['Z'],violations={k:v for k,v in r['r'].items() if v>0})
                         for r in self.rows],interactions=self.interactions,nudges=self.events[-2:])

    def snapshot(self):
        return dict(rows=self.rows,events=self.events,interactions=self.interactions,counts=self.counts,
                    elapsed_s=time.monotonic()-self.start)


T3_ACTIONS = {k:v for k,v in ACTIONS.items() if v[0]!='arms_and_towers'}


class SurgicalChief:
    """The same locked controller is used by both experimental ledgers."""

    def __init__(self, trial):
        self.trial=trial

    def run(self, priors):
        from ..m3_blind.t3_search import surgical_loop
        return surgical_loop(self.trial,priors)
