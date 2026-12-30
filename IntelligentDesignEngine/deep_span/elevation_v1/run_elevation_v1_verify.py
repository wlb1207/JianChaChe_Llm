"""Offline readback is credential-free. Publication binds completed, external E: runs."""
from .ansys_multi_mat import *
from .attribution_bench import BR,ARMS,jobs,stats,proposals,BUDGET
from .settlement_study import study,stiffness_limits,native_comparison
from . import ROOT,MAIN
import argparse,csv,io,hashlib

EVIDENCE=DOC.parent/'deep_span_elevation_v1_evidence.json'
REPORT=DOC.parent/'deep_span_elevation_v1_report.md'
TABLES=['el_fig1_35m_factorial_frf_mass','el_fig2_45m_4rail_settlement_equalizer',
        'el_fig3_attribution_and_multimaterial']

def table(rows):
    f=io.StringIO(newline='')
    w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)),lineterminator='\r\n')
    w.writeheader()
    w.writerows(rows)
    return f.getvalue().encode('utf-8-sig')

def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not isinstance(data,bytes):data=encode(data)
    if path.exists() and path.read_bytes()==data:return
    require(not path.is_symlink() and path.resolve()==path.absolute(),'redirect')
    path.write_bytes(data)

def receipt(path):
    rec=read(path)
    r=ll.read_record(path,path.stem,rec['request'])
    require(r['request']['stream'] is True and r['response_model']=='gpt-6.1-sol' and
            r['finish_reason']=='stop','SSE')
    return r

def bench():
    rows=[]
    for i,a,s in jobs():
        run=read(RUN/'bench'/f'{i}_{a}_{s}.json')
        require((run['bridge'],run['arm'],run['seed'])==(BR[i].name,ARMS[a],s) and len(run['rows'])==BUDGET,'budget')
        for r in run['rows']:
            require(r['passed']==(r['cv']==0) and abs(1-max(r['ratios'].values())-r['robust'])<2e-6,'criteria')
        if a in (0,3):
            codes,k=proposals(BR[i],s,4 if a else BUDGET,run['rows'][:4] if a else None,False)
            require(run['refs']==[k] and codes==[r['code'] for r in run['rows'] if
                r['source'] in ('model-only','tool-assisted')],'model attribution')
        else:require(not run['refs'],'unpermitted model')
        rows.append(run)
    return rows

def export_bom(i,x):
    job=JOBS[i]
    folder=Path(x['cad'])
    cut=read(folder/'cut.json')
    parts=read(folder/'parts.json')
    c=clearance(parts['parts'])
    v,z=vehicle(i)
    cut.update(headroom=c,interfaces=interface_schedule(z),zones=asdict(z),stock=v.record(),
        contact_components=len(read(folder/'contacts.json')['sizes']),
        material_data={k:asdict(REG[k]) for k in sorted({p['material'] for p in cut['items']})})
    cut['purchased_joint_sets']=[]
    for pad in cut['items']:
        if pad['kind']=='tower isolation':
            cut['purchased_joint_sets'].append(dict(at=pad['id'],hardware='M12 insulated bolt set',
                quantity=1,representation='purchase callout only'))
    mass=sum(r['total_mass_kg'] for r in cut['items'])
    require(abs(x['report']['mass_kg']/mass-1)<.005,'BOM mass')
    save(DOC/(job+'.step'),(folder/(job+'.step')).read_bytes())
    save(DOC/(job+'.json'),cut)
    fields='id group zone kind section length_mm quantity material joint shop_callout total_mass_kg volume_mm3'.split()
    save(DOC/(job+'.csv'),table([{k:p[k] for k in fields} for p in cut['items']]))
    x.update(clearance=c,bom_kg=mass,contacts=cut['contact_components'],zones=asdict(z))
    return x

def vehicles():
    result=[]
    for i in range(4):
        x=audit(i,False)
        require(x['metrics']['passed'] and not x['archive']['pending'],'native failure')
        result.append(export_bom(i,x))
    return result

def reference_rows(x):
    parent=RUN.parent/'deep_span_step2_intel_20261224'/'ansys'
    before,heavy=[native_comparison(parent/s,s) for s in ('REPAIR_BEFORE','REPAIR_AFTER')]
    folder=Path(x['folder'])
    g=read(folder/'graph.json')
    g['nodes']=np.array(g['nodes'])
    modal=reader.read_binary(str(folder/'frame.rst'))
    modes=np.stack([ac._dof(modal,k,len(g['nodes'])) for k in range(12)],axis=2)
    r=x['metrics']
    new=dict(series='Autonomous',mass_kg=r['kg'],cost_rmb=r['rmb'],stress_mpa=r['stress'],
        stress_ratio=r['ratios']['stress'],live_arm_mm=r['live_mm'],live_arm_ratio=r['ratios']['live_arm'],
        total_ratio=r['ratios']['total_arm'],rail_kn=r['rail'])
    for pct in (1,2,3):
        peak,z,y=frf(g,modes,modal.time_values,pct/100)
        new.update({f'frf_{pct}pct':peak[0],f'freq_{pct}pct':peak[1],f'Z_{pct}pct':z[0],f'Y_{pct}pct':y[0]})
    require(new['mass_kg']<heavy['mass_kg'],'mass')
    return [before,heavy,new]

def tables(doc):
    t3=[]
    for c in BR:
        for arm in ARMS:
            s=stats([r for r in doc['runs'] if r['bridge']==c.name and r['arm']==arm])
            s.pop('by_source')
            t3.append(dict(series='arm',bridge=c.name,span_mm=c.fields['span_mm'],arm=arm,
                           solve_rate=s['solved']/s['runs'],**s))
    for x in doc['vehicles']:
        r=x['metrics']
        t3.append(dict(series='native',bridge=x['report']['job'],mass_kg=r['kg'],cost_rmb=r['rmb'],
            stress_mpa=r['stress'],live_mm=r['live_mm'],frf_Z=r['frf_Z'],frf_Y=r['frf_Y'],
            min_rail_kn=r['rail'],tread_mm=x['clearance']['tread'],clear_mm=x['clearance']['clear'],**x['zones']))
    return [[dict(series=r['series'],**{k:v for k,v in r.items() if k!='series'}) for r in doc['factorial']+doc['comparison']],
            [dict(offset_mm=r['offset_mm'],k_kn_mm=r['k_kn_mm'],**{k:v for k,v in r.items() if k not in ('offset_mm','k_kn_mm')})
             for r in doc['settlement']],t3]

def adjoints():
    rows={}
    for i in (0,3):
        c,v,z=BRIDGES[i],base(i),ZMAP[i]
        g=graph(c,v,z)
        a=solve(g)
        changes={'root_wall':(replace(v,root_chord=(*v.root_chord[:2],8)),z),
                 'root_material':(v,replace(z,root_truss='Q460C')),
                 'lower_tie':(replace(v,lower_tie=(80,60,5)),z)}
        for name,(u,w) in changes.items():
            q=graph(c,u,w)
            try:rows[c.name+'_'+name]=adjoint(g,a,q)
            except ValueError as exc:
                if 'topology' not in str(exc):raise
                rows[c.name+'_'+name]=dict(discrete_reanalysis=summary(q,solve(q)))
    return rows

def files():
    src=Path(__file__).parent
    paths=list(src.glob('*.py'))+[ROOT/'IntelligentDesignEngine/tests/test_elevation_v1.py',REPORT]
    paths+=list(DOC.rglob('*'))
    return {p.relative_to(ROOT).as_posix():sha(p) for p in paths if p.is_file()}

def produce():
    runs=bench()
    vs=vehicles()
    g=graph(BRIDGES[3],base(3),ZMAP[3])
    doc=obj(contract=asdict(NORM),consistency=consistency(),contradictions=0,legacy=diagnose(),
        runs=runs,statistics={a:stats([r for r in runs if r['arm']==a]) for a in ARMS},
        pooled=stats(runs),vehicles=vs,comparison=reference_rows(vs[0]),
        factorial=read(RUN/'factorial.json'),settlement=study(g),stiffness=stiffness_limits(g),
        initial=read(RUN/'repair_final.json'),agent=read(RUN/'resumed.json'),adjoints=adjoints(),
        interactions=read(RUN/'coupled.json'),receipts={p.stem:receipt(p) for p in sorted((RUN/'receipts').glob('*.json'))},
        excluded={p.parent.name:dict(audit=read(p.parent/'audit.json'),archive=read(p)) for p in
            (RUN/'ansys').glob('*/archive.json') if str(p.parent) not in {x['folder'] for x in vs}},
        worktree=str(ROOT),parent='5c1769ed59574dbc0789381f6fb190bd5c41ed1d')
    return doc

def publish():
    doc=json.loads(encode(produce()))
    for name,data in zip(TABLES,tables(doc)):save(DOC/'origin_csv'/(name+'.csv'),table(data))
    save(REPORT,report(doc).encode('utf8'))
    doc['files']=files()
    doc['sha256']=seal(doc)
    save(EVIDENCE,doc)
    print(doc['sha256'])

def _replay_binary(x):
    """Re-extract the signed historical result with its own graph and case order."""
    path=Path(x["folder"])
    cad=Path(x["cad"])
    g=read(path/"graph.json")
    require(g["engineering_release"] is False and seal(g)==x["report"]["graph_sha256"]
            and g["step"]==x["occt"]["step_sha256"] and g["bom"]==x["occt"]["cut_sha256"],
            "archived graph binding")
    parts=read(cad/"parts.json")
    require(sha(cad/"parts.json")==x["occt"]["parts_sha256"] and
            sha(cad/"cut.json")==g["bom"] and sha(cad/(g["job"]+".step"))==g["step"]
            and parts["engineering_release"] is False and read(cad/"contacts.json")["step"]==g["step"],
            "archived CAD binding")
    # JSON sorted the case keys. The original result-set numbers define their order.
    order=list(dict.fromkeys(row["case"].split("/",1)[1] for row in x["report"]["cases"]))
    require(set(order)==set(g["cases"]),"archived load cases")
    g["nodes"]=np.asarray(g["nodes"])
    g["cases"]={k:np.asarray(g["cases"][k]) for k in order}
    require(seal(extract(g,path))==seal(x["report"]),"binary replay")


def _replay_tool_records(d):
    """Bind every stored tool call and result to the next sealed request."""
    for name,filename in (("initial","repair_final.json"),("agent","resumed.json")):
        run=d[name]
        require(run==read(RUN/filename) and run["result"]["passed"] and
                len(run["refs"])==len(run["history"])+1,"historical tool run")
        calls=[entry["call"] for entry in run["history"]]+[run["finish"]]
        for i,(key,call) in enumerate(zip(run["refs"],calls,strict=True)):
            rec=d["receipts"][key]
            prompt=json.loads(rec["request"]["messages"][-1]["content"])
            require(json.loads(ll.strip_fence(rec["raw"]))==call and
                    prompt["history"]==run["history"][:i],"historical tool trace")


def offline(full=True,*,historical=False):
    d=read(EVIDENCE)
    digest=d.pop('sha256')
    require(seal(d)==digest and d['engineering_release'] is False,'artifact signature')
    if historical:
        from ..mfg.history import verify_bindings
        require(digest=="0d92dacfc176686700f8d950ce2f701a9b093da119be49559daa45bee5c656a2",
                "unrecognized elevation archive")
        binding=verify_bindings(ROOT,d["files"],files(),"182b74981738c3f08ad1bd5abc68eb63e3df3fcb")
    else:
        require(d['files']==files(),'artifact signature')
    require(seal(asdict(NORM))==seal(d['contract']) and consistency()==d['consistency'],'norm')
    for key,rec in d['receipts'].items():
        require(receipt(RUN/'receipts'/(key+'.json'))==rec,'public transcript')
    runs=bench()
    require(runs==d['runs'] and stats(runs)==d['pooled'],'rates')
    for name,rows in zip(TABLES,tables(d)):
        require(table(rows)==(DOC/'origin_csv'/(name+'.csv')).read_bytes(),'Origin data')
    for i,x in enumerate(d['vehicles']):
        path=Path(x['folder'])
        av.check_log(path)
        require(read(path/'audit.json')==x['report'] and read(path/'archive.json')==x['archive']
                and not x['archive']['pending'] and x['metrics']['passed'],'native receipts')
        require(sha(DOC/(JOBS[i]+'.step'))==x['report']['step'] and
            clearance(read(Path(x['cad'])/'parts.json')['parts'],historical=historical)==x['clearance'],'STEP')
        if full and historical:
            _replay_binary(x)
        elif full:
            fresh=audit(i,False)
            require(fresh['archive']==x['archive'] and seal(fresh['report'])==seal(x['report']),'binary replay')
    require(d['factorial']==read(RUN/'factorial.json') and d['interactions']==read(RUN/'coupled.json'),'probe tables')
    require(len(d['factorial'])==64 and len(d['settlement'])==55 and len(d['runs'])==48,'inventory')
    for name,excluded in d['excluded'].items():
        folder=RUN/'ansys'/name
        require(read(folder/'audit.json')==excluded['audit'] and read(folder/'archive.json')==excluded['archive']
            and not excluded['archive']['pending'],'superseded record')
    if full:
        if historical:
            _replay_tool_records(d)
        else:
            require(seal(repair(False))==seal(d['initial']) and seal(resume(False))==seal(d['agent']),'tool replay')
        require(reference_rows(d['vehicles'][0])==d['comparison'],'historical readback')
    return obj(status='PASS',sha256=digest,native=4,receipts=len(d['receipts']),runs=len(runs),pending=0,
               **(dict(historical=True,binding=binding) if historical else {}))
def report(d):
    lines=['# Elevation 1 | Suspended bridge inspection vehicles','',
        '**Research only.** `engineering_release: false`. Four accepted ANSYS 18.0 batches. '
        'The revised 35.4 m vehicle removed 4,138.11 kg (23.80%) relative to the historical repair. '
        'Its peak acceleration per unit force fell from 7.916 to 2.912 mm/s²/N. '
        'Both stress and incremental cantilever deflection increased relative to that heavier vehicle.','',
        '## Accepted native batches','',
        '|Vehicle|kg|Peak MPa|Max stress ratio|Working arm mm / ratio|Working bay mm / ratio|Total arm mm / ratio|Z / Y mm/s²/N|Min rail kN|Headroom mm|Errors / warnings|',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for x in d['vehicles']:
        r=x['metrics']
        a=x['summary']
        z=x['report']
        lines.append(f"|{z['job']}|{z['mass_kg']:.3f}|{r['stress']:.3f}|{r['ratios']['stress']:.4f}|"
            +''.join(f"{a[k][1]:.3f} / {a[k][0]:.4f}|" for k in ('arm','bay','total'))
            +f"{r['frf_Z']:.4f} / {r['frf_Y']:.4f}|{r['rail']:.3f}|2180 / 1800|{z['error_count']} / {z['warning_count']}|")
    lines+=['','Each STEP was reimported in isolated CadQuery/OCCT. Vehicle vs bridge and internal common volumes were zero. '
        'A spanning tree connected all vehicle solids. The clearance check uses the vertical gap over overlapping footprints. '
        'All four have 6 mm retaining lip and 14 mm guide clearance. The 445 mm stack required 2245 mm. '
        'A 120 mm deep RHS header centered at Y = −320 and two 25 mm side seats per truck remove 65 mm. '
        'The center passage between knee plates has 880 mm at the top. Standing height has zero tolerance allowance. '
        'Rigid offsets and elastic seats idealize the bogies. Contact connectivity cannot establish weld capacity or wheel kinetics.','',
        '## Norm and materials','',
        'The [standard listing](https://std.samr.gov.cn/hb/search/stdHBDetailedCNF?id=E3D422193A516ACDE05397BE0A0A1120) '
        'identifies JT/T 1430—2022. Numerical gates follow the supplied interpretation and locally verified KnowledgeBase records. '
        'For LC2, LC3, LC4 and LC6 subtract LC1 at each node under the same support offset before taking extrema. '
        'LC5_live applies rated payload alone, split between the outer platforms. LC5± remains parking wind. '
        'The steel arm and bay divisors are 400 and 800. All-aluminum uses 250 and 500. A steel truss zone keeps steel limits. '
        'Secondary total limits use 250 and 400. All 16 cross-path comparisons agree, including 15 mm over 5000 mm giving 1.20. '
        'These results apply to the elevation entry points. Legacy callers still have their original behavior.','',
        'The BOM gives per-part material, mass, cuts, joint callouts and the zone interface schedule. '
        'The steel and aluminum data use catalog properties and conservative combination A, undoing pre-applied T6 HAZ derating before applying the welded factor once. '
        'Q690D and G10 properties and prices are study assumptions. Fixed isotropic properties and filler requirements require procurement review. '
        'BEAM188 end stresses use the worst absolute axial plus biaxial bending corner for each element. Non-beam items enter as distributed attachments via MASS21. '
        'G10 is a physical isolator with no beam stiffness credit. Mixed tower interfaces trim 4 mm of chord and shift the tower 8 mm for the adapter. '
        'M12 deck sleeves and hardware are explicit. Tower fasteners are specified in the assembly callout. '
        'Only the exported steel and hybrid layouts have OCCT evidence. Other material transitions require a new detail and clash check.','',
        'The Navier simply supported panel uses 570 × 475 mm, centered 3.5 kN over 200 × 200 mm and 10 mm relative sag. '
        'Steel checker is 4 mm. Recessed fasteners use the thicker 16 mm alloy panel. The separate 4/5/6 mm aluminum coupons test the thickness gate. '
        'Stair treads, cutouts, bearing, fatigue, buckling, connection strength, ride acceptance and full code compliance require separate review.','',
        '## Repair and dynamics','',
        '|Native geometry|kg|MPa|Working arm mm|Peak at 2% mm/s²/N|','|---|---:|---:|---:|---:|']
    for r in d['comparison']:
        lines.append(f"|{r['series']}|{r['mass_kg']:.3f}|{r['stress_mpa']:.3f}|{r['live_arm_mm']:.3f}|{r['frf_2pct']:.3f}|")
    lines+=['','The historical rows use archived Step 2 binaries with their original portal and fifteen combinations. '
        'They lack the new pure-payload set. The separate 64-run, two-level factorial on the compact frame varies root, tie, bearer, ballast, diaphragm and doubler. '
        'The first 14-turn preliminary repair exhausted its budget on superseded deck geometry. '
        'After geometry correction, ten streamed turns reached 17.061 t in native verification, but longitudinal accelerance was 6.746 against the research gate of 6. '
        'A further 168 interaction probes and nine streamed turns, including repeated proposals, led to a 160×80×10 root, 100×80×8 tie, no ballast and sway X bracing throughout. '
        'The model selected among observed interactions after native feedback. This is tool-assisted evidence.','',
        'Peak accelerance is computed by postprocessing 12 mass-normalized modes, summing complex modal responses at 2% damping. '
        'Apply one newton distributed over the landing bearer nodes on each side separately. Measure collocated average acceleration in Z and Y independently. '
        'Use 1.5–3 Hz at 0.0025 Hz plus in-band eigenfrequencies. The 6 mm/s²/N limit is an assumed screening threshold. '
        'ANSYS supplied prestressed modes, with no direct harmonic transient or field test. '
        'Static adjoints use active branches. Bordered eigensystem adjoints include modal shape and normalization changes. '
        'Overturning and plate changes are direct. S_i uses full reanalysis of discrete actions, violation reduction divided by 1 + |Δkg| + |ΔRMB|/10. '
        'The baseline sway-only probe raised stress utilization from 2.528 to 2.547. Tie stiffness changes also move longitudinal resonances.','',
        '## Rail contact','',
        'The active set releases negative seat forces and closes penetrated gaps. Alternate both polarities over 15 combined cases. '
        'At ±0.5 mm the rigid minimum is 5.911 kN. All four tested elastic settings pass. At ±1 mm only 20 and 40 kN/mm pass. '
        f"Numerical 6 kN crossings on this model are {d['stiffness']['0.5']:.3f} and {d['stiffness']['1.0']:.3f} kN/mm per rail respectively. "
        'These high-stiffness extrapolations are model dependent. The 40 kN/mm implementation splits into two coincident UY COMBIN14 springs per rail. '
        'Native minima were 19.893 kN nominal and 14.676 kN at ±0.4 mm. No seat released in those cases. '
        'A superseded trial had 24 noncoincident-node warnings. The two rejected batches and two superseded zoning studies have separate archive receipts.','',
        '## Attribution','',
        '|Arm|Feasible|Solved|Mean normalized HV|Spearman ρ|','|---|---:|---:|---:|---:|']
    for arm in ARMS:
        r=d['statistics'][arm]
        lines.append(f"|{arm}|{r['feasible']}/144|{r['solved']}/12|{r['hv']:.6f}|{r['rho']:.4f}|")
    lines+=['','Six bridges, two seeds (31 and 73), twelve fast evaluations per run, including the sensitivity probes. '
        'Seeds control numerical variation and are supplied in prompts. They do not make the live endpoint deterministic. '
        'Early screening and agent probes group bracing with the root purchasing lot and group ramp joists with the deck alloy. Final hybrid shop models assign the webs by chord cut plane and integrate ramp joists with the steel truss. The two new cases were withheld from the design study. They are synthetic tests. '
        'Model-only returned 7/144 feasible. In cooperation the initial numerical probes contributed 19/48, tool-informed model proposals 34/48 and search 33/48. '
        'The full arm solved nine runs. The rule-prior arm had higher HV and solved ten. Repeated designs consume budget. '
        'No inference of model superiority follows from two seeds.','',
        'NSGA-II uses feasibility-first selection, fronts and crowding. Hypervolume integrates feasible boxes to (1,1,0) in (kg/30000, RMB/500000, −reserve). '
        'Reserve is one minus the worst utilization including the 6 kN rail shortfall and directional FRF. '
        'The RMB proxy sums zone stock, estimated weld labor, section and cutting setup, splice and insulation charges, shop premiums and bogies. '
        'The pooled mass-cost rank correlation is 0.8342, compared with the supplied historical 0.9974. Samples differ and these objectives remain correlated.','',
        '## Evidence boundary','',
        'The JSON contains native per-element checks, case envelopes, WLB receipts, candidate rows, all public SSE exchanges including preliminary attempts, and artifact hashes. '
        'The offline command checks the sealed evidence, reconstructs the final input decks and tool exchanges and rereads local ANSYS binaries through the verified WLB links. '
        'Keep the main reference checkout, E-drive study and attached WLB available. No credentials are required. '
        'A separate repository storage inventory check flags the pre-existing Chapter 5 run_step1_pigp_v4.py outside the editable paths.','']
    return '\n'.join(lines)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--offline',action='store_true')
    mode.add_argument('--publish',action='store_true')
    args=parser.parse_args()
    if args.publish:publish()
    else:print(encode(offline()).decode())
