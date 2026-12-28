"""Mechanism hypotheses attached to actual interventions. Utility is historical retrieval utility only."""
from dataclasses import dataclass,asdict
from pathlib import Path
from . import RUN,DOC,initialize
from .active_mf_agent import ACTIONS,OPS,apply,dsl,ac,call,require,Chief
from .native_graph_repair import NAMES,A1
from ..m1_physics.run_m1_physics_verify import integrity

BOOK=DOC/'causal_playbook.json'
FROZEN=RUN/'distilled.json'


def describe(s):
    return dict(rail_count=len(s.rails.positions),asymmetric=bool(s.bridge.offset or
        s.bridge.barriers[0]!=s.bridge.barriers[1] or s.arms[0]!=s.arms[1] or s.towers[0]!=s.towers[1]),
        material='hybrid' if any(s.registry()[x].family=='aluminum' for k,x in s.zones) else 'steel',
        span_gauge=s.bridge.span/(s.rails.positions[-1]-s.rails.positions[0]))


def abstract(key,s):
    op,k,x=ACTIONS[key]
    if k=='bottom':
        direction=x
    elif op=='material':
        direction=s.registry()[x].family
    elif op=='arms_and_towers':
        direction='increase'
    else:
        old=s.rails.kn_mm if op=='equalizers' else s.portal.width if op=='portal' else getattr(s,k)
        if isinstance(old,tuple):
            x,old=x[0]-old[0] or x[2]-old[2],0
        direction='increase' if x>old else 'decrease' if x<old else 'hold'
    return dict(operator=op,field=k,direction=direction)


def sources():
    for label in NAMES:
        found=[]
        for p in sorted((RUN/'traces').glob(label+'_*.result.json')):
            result=ac.read(p)
            if result['passed']:
                trace=ac.read(p.with_name(p.name.replace('.result','')))
                require(result['trace']==ac.sha(p.with_name(p.name.replace('.result',''))) and
                        result['pending']==0 and all(result['checks'].values()),'unverified example')
                found.append((label,trace,result))
        require(len(found)==1,'missing or ambiguous repair '+label)
        yield found[0]


def training():
    fleet=dsl.fleet()
    stock=[dict(base=fleet[0],family='chain_35_4',recipe=['root_160','tie_100','sway_100'])]
    for label,t,r in sources():
        s=next(v for v in fleet if v.name==t['origin'])
        stock.append(dict(base=s,family=s.name,recipe=t['rows'][t['index']]['recipe']))
    return stock


def history(data):
    a=data['summary']
    return dict(sha=data['files_sha256']['modal.rst'],kg=data['mass_kg'],util=a['peak_util'],
        live=max(a['live_arm']['ratio'],a['live_bay']['ratio']),buckling=a['lambda_cr'],
        frf={k:data['frf'][k+'2']['m36'] for k in 'ZY'})


def evidence():
    a1=ac.read(A1)
    integrity(a1)
    def old(s):
        return history(a1['jobs'][s.name]['result'])
    traces={t['origin']:(t,r) for _,t,r in sources()}
    packet={}
    for row in training():
        s,f=row['base'],row['family']
        sequence=[abstract(k,s) for k in row['recipe']]
        if f=='chain_35_4':
            series=[old(v) for v in dsl.fleet()[:5]]
            nuisance='P3 removes both five-layer ballast packs. No ballast rewrite is available.'
            negatives=[dict(recipe=[sequence[0]],level='native',metric='Z2',before=series[0]['frf']['Z']['acc'],
                            after=series[1]['frf']['Z']['acc'])]
            interactions=[]
        else:
            t,r=traces[f]
            series=[old(s),history(ac.read(Path(r['target'])/'audit.json'))]
            nuisance='Joint recipe, no native single-factor attribution. Traps are L1 only.'
            base=t['rows'][0]
            negatives=[]
            for b in t['rows'][1:]:
                if len(b['recipe'])==1 and not b['feasible']:
                    negatives.append(dict(recipe=[abstract(b['recipe'][0],s)],level='L1',metric='risk',
                                          before=base['objectives'][2],after=b['objectives'][2]))
            interactions=[dict(recipe=[abstract(k,s) for k in t['rows'][v['indices'][3]]['recipe']],
                               I_Z=v['effect']['FRF_Z']) for v in t['interactions']]
        packet[f]=dict(domain=describe(s),native=series,recipe=sequence,anti_candidates=negatives,
                       interactions=interactions,qualification=nuisance)
    return packet


@dataclass(frozen=True)
class CausalRule:
    rule_id:str
    source_bridge_family:str
    applicable_domain:dict
    causal_mechanism:str
    graph_rewrite_recipe:list
    anti_patterns:list
    bayesian_stats:dict

    def check(self):
        d=self.applicable_domain
        require(self.rule_id and self.source_bridge_family and len(self.causal_mechanism)>20,'rule text')
        require(set(d)=={'rail_count','asymmetric','material','span_gauge','violation'} and
                d['rail_count'] in (2,3,4) and type(d['asymmetric']) is bool and
                d['material'] in ('hybrid','steel') and d['violation'] in ('FRF','strength','buckling','arm')
                and len(d['span_gauge'])==2 and 1<=d['span_gauge'][0]<d['span_gauge'][1],'domain')
        require(self.graph_rewrite_recipe and self.anti_patterns,'empty intervention')
        for p in self.anti_patterns:
            require(p['level'] in ('native','L1') and p['after']>1 and p['trap'],'unsupported veto')
        for a in self.graph_rewrite_recipe+[v for p in self.anti_patterns for v in p['recipe']]:
            require(set(a)=={'operator','field','direction'} and a['operator'] in OPS
                    and any((a['operator'],a['field'])==x[:2] for x in ACTIONS.values())
                    and a['direction'] in ('increase','decrease','all','landing','alternate','ramps','portal',
                                           'steel','aluminum','hold'),'recipe')
        b=self.bayesian_stats
        require(set(b)=={'alpha','beta','utility','recalled','anti_patterns_blocked','false_blocks'} and
                all(type(v)==int and v>=0 for k,v in b.items() if k!='utility') and min(b['alpha'],b['beta'])>=1
                and b['utility']==b['alpha']/(b['alpha']+b['beta']) and b['false_blocks']<=b['anti_patterns_blocked'],
                'Bayesian tally')
        return self


def compatible(rule,family,descriptor,active):
    if rule['source_bridge_family']==family:
        return False
    p=rule['applicable_domain']
    lo,hi=p['span_gauge']
    return (all(k in descriptor and descriptor[k]==p[k] for k in ('rail_count','material','asymmetric'))
            and lo<=descriptor.get('span_gauge',0)<=hi and p['violation']==active.split('_')[0])


def recall(s,active):
    rules=ac.read(FROZEN)['rules']
    d=describe(s)
    return [r for r in rules if compatible(asdict(CausalRule(**r).check()),s.name,d,active)]


def soft_caution(rules,s,recipe):
    # Historical isolated interventions are advisory.
    abstracted=[abstract(k,s) for k in recipe]
    for rule in rules:
        if any(abstracted==v['recipe'] for v in rule['anti_patterns']):
            return rule['rule_id']
    return None


DISTILL="""Distill one testable mechanism hypothesis per supplied family. Return JSON only with key
rules (array). Each entry must contain source_bridge_family (exact input key), causal_mechanism
(brief specific physics, flag confounding, never assert identification), violation ("FRF" for
directional accelerance, "strength" for a strength intervention), graph_rewrite_recipe (copy
the supplied abstract recipe exactly, retaining order), trap_index (zero-based integer into that
family's anti_candidates), trap (describe why this isolated move failed and any measured interaction).
Use only the supplied evidence. Prioritize worsening single moves. Do not equate a band shift with
broadband improvement. Never introduce numeric template identifiers or claim safety probabilities."""


def compile_rules(packet,reply):
    require(isinstance(reply.get('rules'),list) and len(reply['rules'])==len(packet)
            and {r['source_bridge_family'] for r in reply['rules']}==set(packet),'families')
    rules=[]
    for v in reply['rules']:
        key=v['source_bridge_family']
        src=packet[key]
        require(v['graph_rewrite_recipe']==src['recipe'],'invented intervention')
        i=v['trap_index']
        require(type(i)==int and 0<=i<len(src['anti_candidates']),'anti evidence')
        anti=dict(src['anti_candidates'][i],trap=v['trap'])
        domain=src['domain'].copy()
        ratio=domain['span_gauge']
        domain.update(violation=v['violation'],span_gauge=[max(1.,.75*ratio),1.25*ratio])
        stats=dict(alpha=2,beta=1,utility=2/3,recalled=0,anti_patterns_blocked=0,false_blocks=0)
        rule=CausalRule('R_'+key,key,domain,v['causal_mechanism'],v['graph_rewrite_recipe'],[anti],stats)
        rules.append(asdict(rule.check()))
    return rules


def distill():
    initialize()
    packet=evidence()
    for i in range(3):
        out,rec=call(f'distill_{i}',DISTILL,packet)
        try:
            rules=compile_rules(packet,out)
        except (KeyError,TypeError,ValueError) as e:
            print('schema rejected',str(e),flush=True)
            continue
        book=dict(rules=rules,receipt=rec['seal'],input_sha256=ac.seal(packet),engineering_release=False,
                  interpretation='Beta(1,1) plus one successful native source per rule. Utility measures historical task utility only, never structural safety probability.')
        ac.put(FROZEN,book)
        print('frozen',len(rules),flush=True)
        return
    raise ValueError('distillation failed validation')


def posterior(trials,live):
    from .pilot_bench import bridges
    book=ac.read(FROZEN)
    rules={x['rule_id']:x for x in book['rules']}
    for t in trials:
        if t['arm']!=3:
            continue
        s,cap=bridges()[t['number']]
        ids=[r['rule_id'] for r in recall(s,t['rows'][0]['active'])]
        require(ids==t['meta']['rules'],'domain leakage')
        for k in ids:
            b=rules[k]['bayesian_stats']
            b['recalled']+=1
            # One held-out task outcome per retrieval. Freeze until all arms finish.
            success=any(t['rows'][i]['feasible'] for i in t['meta']['used'])
            b['alpha' if success else 'beta']+=1
            b['utility']=b['alpha']/(b['alpha']+b['beta'])
        for block in t['meta']['blocks']:
            k=block['rule']
            require(k in ids and soft_caution([rules[k]],s,block['recipe'])==k,'unsupported block')
            b=rules[k]['bayesian_stats']
            b['anti_patterns_blocked']+=1
            probe=RUN/('shadow_'+ac.seal([s.name,block['recipe']])+'.json')
            if live and not probe.exists():
                row=Chief(s,cap).propose(block['recipe'])
                ac.put(probe,dict(recipe=block['recipe'],family=s.name,row=row))
            shadow=ac.read(probe)
            require(shadow['recipe']==block['recipe'] and shadow['family']==s.name,'counterfactual')
            b['false_blocks']+=int(bool(shadow['row'] and shadow['row']['feasible']))
    for r in rules.values():
        CausalRule(**r).check()
    return book


if __name__=='__main__':
    distill()
