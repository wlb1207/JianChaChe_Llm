"""Offline study browser, generated only from the sealed R1 evidence. No network assets."""
import argparse
import csv
import html
import json
from pathlib import Path
import hashlib
from . import ROOT,RUN,DOC,EVIDENCE,ac,require
from ..m2_core import EVIDENCE as M2
from ..m2_core.t3_artifacts import put,publish


def sealed(path):
    record=ac.read(path)
    digest=record.pop('sha256')
    require(ac.seal(record)==digest and record['engineering_release'] is False,'unsealed '+path.name)
    return dict(record,sha256=digest)


def dataset():
    study=sealed(EVIDENCE)
    m2=sealed(M2)
    require(study['status']==m2['status']=='PASS' and study['m2_evidence_sha256']==ac.sha(M2),
            'verified studies required')
    for filename,digest in study['artifacts_sha256'].items():
        require(ac.sha(DOC/filename)==digest,'study artifact drift '+filename)
    tables=study['tables']
    flag=ac.read(DOC/'flagship_6_3_1_trajectory.json')
    probe=sealed(DOC/'reference_check.json')
    audit=sealed(DOC/'supplementary_audit.json')
    require(probe['protocol_sha256']==audit['protocol_sha256']==study['protocol_sha256'],'supplement identity')
    compare=tables['ledger_b_statistics']
    extras=DOC/'offline_recheck.json'
    accept=DOC/'acceptance.json'
    links=['../deep_span_m3_blind_report.md','../deep_span_m3_blind_evidence.json',
           '../deep_span_m2_core_report.md','../deep_span_m2_core_evidence.json',
           '../m2_core/initial_topology_prescreen.csv','../m2_core/surrogate_baseline_comparison.csv',
           '../m2_core/pigp_out_of_fold_predictions.json','../m2_core/pigp_group_by_bridge_loo.csv','../m2_core/pigp_prescreen_ablation.csv',
           'protocol_frozen.json','reference_check.json','supplementary_audit.json',
           *sorted(audit['csv_sha256']),*sorted(study['artifacts_sha256'])]
    body=dict(engineering_release=False,schema=study['schema'],study=study['sha256'],
        protocol=study['protocol_sha256'],promotion=study['lock_sha256'],arms=tables['arm_summary'],
        a=tables['ledger_a_trial_summary'],b=tables['ledger_b_streaming_memory'],contrasts=compare,
        nominal=tables['ledger_a_uq_robustness'],native_uq=tables['native_nominee_uq'],
        native=tables['l2_vs_l3_fidelity_table'],launches=tables['native_solver_attempts'],
        baselines=m2['tables']['surrogate_baseline_comparison'],
        routes=m2['tables']['pigp_prescreen_ablation'],prospective=audit['tables']['pigp_prospective_summary'],
        flagship=dict(bridge=flag['bridge_id'],start=flag['baseline']['broadband_frf_z'],
                      hypothesis=flag['hypothesis'],turn=flag['selected_turn'],slot=flag['selected_slot'],
                      recipe=flag['chief_recipe'],update=flag['selected_update']['status'],
                      peak=flag['selected_candidate']['broadband_frf_z'],native=flag['native']['l3']['broadband_frf_z']),
        probe={k:probe['f03_user_supplied']['observation'][k] for k in ('mass_t','k_nom','k_105')},
        receipts=study['live_receipts'],pending=study['pending'],deviations=study['continuation_deviations'],
        wireSurplus=sum(q['budget_exhausted'] for q in tables['live_proposal_slots']))
    fields=('bridge_id','arm','seed','index','source','topology_family','mass_t','stress_mpa','broadband_frf_z',
            'broadband_frf_y','verified','failures','recipe','physics_sha256','f1_walk_hz','lambda_cr','k_nom',
            'k_105','wheel_kn','l2_verdict','surrogate_status','internal_mm3','turn','seconds')
    body['designs']=[{k:x[k] for k in fields} for x in tables['ledger_a_independent_4arm']]
    if extras.exists():
        report=sealed(extras)
        require(report['evidence_sha256']==ac.sha(EVIDENCE),'wrong recheck snapshot')
        body['recheck']={k:report[k] for k in ('rows','mismatch_count','exact_distance_count','status',
                                                'diagnostic_turns','bitwise_corner_match')}
        links.extend([extras.name,'offline_recheck_rows.csv','offline_recheck_costs.csv'])
    if (DOC/'governing_load_labels.json').exists():
        uq=sealed(DOC/'offline_uq_recheck.json')
        ties=sealed(DOC/'governing_load_labels.json')
        require(uq['evidence_sha256']==ac.sha(EVIDENCE) and
                ties['source_sha256']==ac.sha(DOC/'offline_uq_recheck.json') and
                all(ac.sha(DOC/name)==sha for name,sha in uq['exports'].items()) and
                ties['csv_sha256']==ac.sha(DOC/'governing_load_labels.csv'),'perturbation replay identity')
        body['uq_repeat']={k:uq[k] for k in ('cases','changed_decisions','load_hash_matches','status','mismatches')}
        body['labels']={k:ties[k] for k in ('original_extreme','at_least_one_tie','same_as_first_hash','total')}
        links.extend(['offline_uq_recheck.json',*sorted(uq['exports']),'governing_load_labels.json',
                      'governing_load_labels.csv'])
    if (DOC/'uq_execution_context.json').exists():
        context=sealed(DOC/'uq_execution_context.json')
        require(context['rows_sha256']==ac.sha(DOC/'uq_execution_context.csv') and
                context['first_replay_sha256']==ac.sha(DOC/'offline_uq_recheck.json'),'UQ context report')
        body['contexts']=context['groups']
        links.extend(['uq_execution_context.json','uq_execution_context.csv'])
    if (DOC/'uq_context_labels.json').exists():
        worker=sealed(DOC/'uq_context_labels.json')
        require(worker['context_sha256']==ac.sha(DOC/'uq_execution_context.json') and
                worker['csv_sha256']==ac.sha(DOC/'uq_context_labels.csv'),'UQ worker label report')
        body['worker']={k:worker[k] for k in ('original_extreme','samples','hash_matches_worker')}
        links.extend(['uq_context_labels.json','uq_context_labels.csv'])
    if (DOC/'r1_reproduction.md').exists():
        def csv_rows(name):
            with (DOC/name).open(encoding='utf-8-sig',newline='') as src:
                data=list(csv.DictReader(src))
            require(data and all(q['engineering_release']=='False' for q in data),'release lock')
            return data
        body['nominal_checks']=csv_rows('offline_recheck_counts.csv')
        body['proposals']=csv_rows('live_proposal_breakdown.csv')
        body['arrivals']=csv_rows('ledger_b_prefix_exposure.csv')
        links.extend(['ledger_b_prefix_exposure.csv','ledger_b_lesson_pairs.csv','ledger_b_evaluations.csv'])
        body['heldout']=csv_rows('held_out_by_channel.csv')
        links.extend(['r1_reproduction.md','ledger_a_bridge_outcomes.csv','fidelity_channel_summary.csv',
                      'offline_recheck_counts.csv','live_proposal_breakdown.csv','held_out_by_channel.csv'])
    if accept.exists():
        receipt=sealed(accept)
        require(receipt['after']['evidence_raw'][EVIDENCE.name]==ac.sha(EVIDENCE),'wrong acceptance snapshot')
        body['checks']=receipt['runs'][-2]['observed']['summary']
        body['offline']=[dict(module=r['name'],status=r['observed']['status'],elapsed=r['elapsed_s'])
                         for r in receipt['runs'][:3]]
        links.append(accept.name)
    body['links']={label:ac.sha(DOC/label) for label in links}
    return body


PAGE="""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="engineering_release" content="false"><meta http-equiv="Content-Security-Policy"
content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'">
<title>Bridge inspection vehicles · T3-R1 study</title>
<style>
:root{--paper:#f5f5ef;--ink:#172d38;--blue:#194a64;--green:#066857;--warn:#8d3819;--line:#c8d5d6;--pale:#e8efef}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.52 "Segoe UI",sans-serif}
header{background:#112e40;color:#fff}header>div,main,nav div{max-width:1240px;padding:24px 4%;margin:auto}
header>div{padding-top:40px;padding-bottom:34px}h1{font:500 clamp(28px,4vw,48px)/1.1 Georgia,serif;margin:16px 0}
h2{font:500 29px/1.25 Georgia,serif;margin:0 0 12px}h3{font-size:19px;margin:24px 0 8px}
p{max-width:95ch;margin:8px 0 14px}.eyebrow{font-size:13px;letter-spacing:1.4px;font-weight:700;text-transform:uppercase;color:#94daca}
nav{position:sticky;top:0;z-index:2;background:#fff;border-bottom:1px solid var(--line)}
nav div{display:flex;gap:18px;padding-top:11px;padding-bottom:11px;overflow:auto;white-space:nowrap}
a{color:var(--blue);text-underline-offset:3px}nav a{font-weight:600;font-size:14px;text-decoration:none}
section{padding:25px 0;border-bottom:1px solid var(--line);scroll-margin-top:50px}
small,.note{color:#465b67;font-size:14px}.note{border-left:4px solid var(--blue);background:#e8eff3;padding:11px 15px;margin:14px 0}
.warn{border-left-color:var(--warn);background:#f7e9de;color:#65341c}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:14px;margin-top:25px}
.kpis>div{border-top:2px solid #7295a3;font-size:14px;padding-top:10px;color:#dbebef}
.kpis b{display:block;font-size:27px;line-height:1.35;color:white}
.scroll{overflow-x:auto;border:1px solid var(--line);background:white;border-radius:6px;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap;font-variant-numeric:tabular-nums}
th,td{text-align:right;padding:9px 11px;border-bottom:1px solid #e2e8e8}
tr:last-child td{border-bottom:none}td:first-child,th:first-child{text-align:left}
th{background:var(--pale);font-size:13px;color:#24485d}tr:hover{background:#f0f8fb}
.stats td{padding:7px;text-align:center}.hit{color:var(--green);background:#d6f0e5}.double{color:#fff;background:var(--green)}
.caution{color:var(--warn);font-weight:600}.good{color:var(--green);font-weight:600}
code,.hash{font-family:Consolas,monospace;font-size:13px;overflow-wrap:anywhere}
button,select{font:inherit;color:var(--ink);padding:6px 10px;background:#fff;border:1px solid #a0b1b6;border-radius:4px;cursor:pointer}
button.link{padding:1px 4px;font-size:13px;color:var(--blue);border:1px solid var(--line)}
.stats button.link{min-width:42px;font-weight:650}.stats button.link.double{color:#fff}.stats button.link.hit{color:#064c3e}
button[aria-pressed=true],button:focus-visible{background:var(--blue);color:#fff}label{font-size:14px}
.controls{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin:10px 0}
#detail{background:white;border-left:4px solid var(--green);padding:14px;margin:6px 0}
#plot{position:relative;background:white;border:1px solid var(--line);border-radius:5px;padding:4px}
#plot svg{width:100%;height:auto;display:block}svg text{font-family:"Segoe UI",sans-serif;font-size:14px;fill:var(--ink)}
circle{cursor:pointer}circle:hover,circle:focus{stroke:#000;stroke-width:2.5}#cases{max-height:390px;overflow:auto}
#cases th{position:sticky;top:0}#detail h3{margin-top:0}.linklist{columns:2;overflow-wrap:anywhere}
.linklist a{display:block;margin:5px 0;font-size:14px}.refs{font-size:14px}
@media(max-width:650px){.linklist{columns:1}body{font-size:15px}th,td{padding:7px}header>div{padding-top:24px}}
@media print{nav,.controls,#cases{display:none}section{break-inside:avoid}.scroll{overflow:visible}
table{font-size:10px}th,td{font-size:10px;padding:5px}header{background:white}header *{color:var(--ink)!important}}
</style></head>
<body><header><div><div class="eyebrow">C2-T3-R1 &nbsp; / &nbsp; Research only &nbsp; / &nbsp; engineering_release = false</div>
<h1>Bridge inspection vehicle study</h1>
<p>Single-layer, non-telescopic vehicles on rails. Both broadband response peaks must be ≤ 6.0 from 1.35 to 3.30 Hz at 2% damping. The boarding geometry stays locked.</p>
<div id="kpis" class="kpis"></div></div></header>
<nav><div><a href="#ledger">Independent trials</a><a href="#explore">Candidate explorer</a>
<a href="#memory">Streaming memory</a><a href="#learning">Surrogates</a>
<a href="#robust">Robustness</a><a href="#native">Native evidence</a><a href="#files">Audit files</a></div></nav>
<main><section id="ledger"><h2>Ledger A · Independent trials</h2><div id="a"></div></section>
<section id="explore"><h2>Candidate explorer</h2>
<p>The chart shows the larger of the measured Z and Y responses. A design below the dashed line can still fail another gate. Select a point or a row to see its recipe.</p>
<div class="controls"><label>Bridge <select id="fid"></select></label><label>Arm <select id="arm"></select></label>
<label>Seed <select id="seed"></select></label><label><input type="checkbox" id="only"> Verified only</label>
<button id="reset">Reset</button></div>
<div id="counts" class="note"></div><div id="plot"></div><div id="detail" aria-live="polite"></div>
<div id="cases"></div></section>
<section id="memory"><h2>Ledger B · Prefix-only memory</h2><div id="b"></div></section>
<section id="learning"><h2>Surrogates and online verification</h2><div id="gp"></div></section>
<section id="robust"><h2>Simultaneous uncertainty</h2><div id="uq"></div></section>
<section id="native"><h2>Four locked designs</h2><div id="n"></div></section>
<section id="files"><h2>Reproducibility and evidence</h2><div id="sources"></div></section>
</main>
<script type="application/json" id="payload">__PAYLOAD__</script>
<script>
'use strict';
const d=JSON.parse(document.getElementById('payload').textContent);
const el=id=>document.getElementById(id),put=(id,x)=>el(id).innerHTML=x;
const esc=x=>String(x).replace(/[&<>"']/g,c=>'&#'+c.charCodeAt(0)+';');
const fmt=(v,n=4)=>v==null?'—':Number(v).toFixed(n);
const pct=(v,n=1)=>v==null?'—':fmt(v*100,n)+'%';
const sum=(arr,key)=>arr.reduce((s,r)=>s+Number(r[key]),0);
const table=(head,rows,cl='')=>'<div class="scroll"><table class="'+cl+'"><thead><tr>'+head.map(t=>'<th>'+esc(t)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(t=>'<td>'+t+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const note=(s,w=false)=>'<div class="note'+(w?' warn':'')+'">'+s+'</div>';
const unique=a=>Array.from(new Set(a)),bridges=unique(d.a.map(r=>r.bridge_id)).sort();
const group=(a)=>table(['Arm','Solved','Verified / L1','First25','Mean HV','Efficiency','Live calls','Tokens','Seconds'],
a.map(r=>[esc(r.arm_name.replaceAll('_',' ')),r.solved+' / '+r.trials,r.verified+' / '+r.L1,fmt(r.mean_first25,3),fmt(r.mean_hv,6),
pct(r.eval_efficiency),r.live_calls,r.total_tokens.toLocaleString('en-US'),fmt(r.elapsed_s,1)]));
put('kpis',[[d.a.length+' + '+d.b.length,'A + B trials'],[sum(d.arms,'L1').toLocaleString('en-US'),'L1 evaluations in trials'],
[d.receipts,'Live SSE receipts'],[sum(d.native,'native_ansys_pass')+' / '+d.native.length,'Native decisions passed'],
[d.pending,'Pending archives']].map(([n,t])=>'<div><b>'+n+'</b>'+t+'</div>').join(''));
const aa=d.arms.slice(0,4),bb=d.arms.slice(4);
put('a','<p>Each arm received two paired seeds per bridge and 24 distinct physical designs per trial. A failed trial scores 25 on first25. Higher hypervolume and lower first25 are favorable.</p>'+
group(aa)+(d.proposals?'<h3>Direct live proposals</h3>'+table(['Arm','Returned','Surplus','Direct L1','Direct clashes','Verified direct','Verified overall'],
d.proposals.filter(r=>r.ledger==='A').sort((x,y)=>x.arm.localeCompare(y.arm)).map(r=>[r.arm,r.returned_slots,r.surplus,r.direct_solves,r.direct_clashes,r.direct_verified,r.verified_all_sources]))+
'<p class="refs">Direct L1 counts only distinct recipes charged from live replies. Overall totals also include factorial probes and seeded mutations.</p>':'')+'<h3>Solved trials by bridge · out of two</h3>'+table(['Arm',...bridges],aa.map(r=>[r.arm,...bridges.map(b=>{
const n=sum(d.a.filter(t=>t.arm===r.arm&&t.bridge_id===b),'solved');return '<button class="link '+(n===2?'double':n?'hit':'')+'" data-select="'+b+'|'+r.arm+'">'+n+'</button>'})]),'stats')+
note('The Chief solved more trials than the strong rule search. The rule search produced more verified candidates and a lower mean first25. Their exploratory paired contrasts did not reach the Holm threshold.')+
note('The A3 continuation policy changed after preregistration in '+d.deviations.length+' trials. Two used legal fragments of live recipes when no complete recipe was usable. The remaining affected trials broadened the parent pool. See the ancestry CSV.',true));
"""

PAGE+="""
const options=(id,a)=>put(id,a.map(v=>'<option>'+v+'</option>').join(''));
options('fid',bridges);options('arm',['All',...aa.map(r=>r.arm)]);options('seed',['Both',313,719]);
let chosen=[];
function inspect(i){
 const q=chosen[i];
 if(!q){put('detail','No candidate matches these filters.');return;}
 document.querySelectorAll('circle[data-point]').forEach(c=>{c.setAttribute('stroke',Number(c.dataset.point)===i?'#112e40':'white');c.setAttribute('stroke-width',Number(c.dataset.point)===i?'2.8':'0.65')});
 put('detail','<h3>'+[q.bridge_id,q.arm,'seed '+q.seed,'evaluation '+(q.index+1)].join(' · ')+'</h3><strong class="'+(q.verified?'good':'caution')+'">'+
 (q.verified?'Verified':esc(q.failures.join(', ')))+'</strong> &nbsp; '+esc(q.source)+' · '+esc(q.topology_family)+
 table(['Mass, t','Z','Y','Stress, MPa','λcr','f1, Hz','Wheel, kN','k nominal','k 105','L2'],
 [[fmt(q.mass_t),fmt(q.broadband_frf_z),fmt(q.broadband_frf_y),fmt(q.stress_mpa,3),fmt(q.lambda_cr),fmt(q.f1_walk_hz),fmt(q.wheel_kn),fmt(q.k_nom),fmt(q.k_105),esc(q.l2_verdict)]])+
 '<p><code>'+esc(q.recipe.join(' · ')||'Original brief')+'</code></p><small>Physics SHA-256 &nbsp;<code>'+esc(q.physics_sha256)+'</code></small>');
}
function show(){
 const f=el('fid').value,a=el('arm').value,s=el('seed').value,pass=el('only').checked;
 chosen=d.designs.filter(q=>q.bridge_id===f&&(a==='All'||q.arm===a)&&(s==='Both'||String(q.seed)===s)&&(!pass||q.verified));
 const peak=q=>Math.max(q.broadband_frf_z,q.broadband_frf_y);
 const count=chosen.filter(q=>q.verified).length;
 put('counts',chosen.length+' evaluations shown · '+count+' verified · '+unique(chosen.map(r=>r.physics_sha256)).length+
 ' distinct hashes across these trials &nbsp; <b class="good">● Verified</b> &nbsp; <b class="caution">● Failed</b>');
 let svg='<svg viewBox="0 0 970 304" role="group" aria-label="Mass and maximum broadband peak scatter plot">';
 if(chosen.length){
 const masses=chosen.map(r=>r.mass_t),lo=Math.floor(Math.min(...masses)*2)/2-.1,hi=Math.ceil(Math.max(...masses)*2)/2+.1;
 const top=Math.ceil(Math.max(7,...chosen.map(peak))/4)*4,X=m=>56+879*(m-lo)/(hi-lo),Y=z=>253-220*z/top;
 svg+='<text x="56" y="17">Peak Z / Y</text><text x="432" y="298">Mass (tonnes)</text>';
 for(let k=0;k<=4;k++){let z=top*k/4;svg+='<path d="M56 '+Y(z)+' H935" stroke="#dae2e3"/><text text-anchor="end" x="45" y="'+(Y(z)+5)+'">'+fmt(z,0)+'</text>'}
 for(let k=0;k<=8;k++){let m=lo+(hi-lo)*k/8;svg+='<text x="'+X(m)+'" y="273" text-anchor="middle">'+fmt(m,1)+'</text>'}
 svg+='<path d="M56 '+Y(6)+' H935" stroke="#194a64" stroke-dasharray="6,4"/><text x="941" y="'+(Y(6)+4)+'">6</text>';
 chosen.forEach((q,i)=>{let label=q.arm+' · '+q.seed+' · #'+(q.index+1)+' · '+fmt(q.mass_t)+' t · '+fmt(peak(q))+' · '+(q.verified?'verified':q.failures.join(', '));
 svg+='<circle cx="'+X(q.mass_t)+'" cy="'+Y(peak(q))+'" tabindex="0" role="button" aria-label="'+esc(label)+'" data-point="'+i+'" r="5.4" fill="'+(q.verified?'#047562':'#b45324')+'" fill-opacity=".79"><title>'+esc(label)+'</title></circle>'});
 }
 put('plot',svg+'</svg>');
 put('cases',table(['Arm · seed · evaluation','Origin','Mass, t','Z','Y','Stress, MPa','Elapsed, s','Result'],
 chosen.map((q,i)=>['<button class="link" data-point="'+i+'">'+q.arm+' · '+q.seed+' · '+(q.index+1)+'</button>',esc(q.source),fmt(q.mass_t),fmt(q.broadband_frf_z),fmt(q.broadband_frf_y),fmt(q.stress_mpa,2),fmt(q.seconds,1),q.verified?'<b class="good">Verified</b>':esc(q.failures.join(', '))])));
 document.querySelectorAll('[data-point]').forEach(node=>{
  node.onclick=()=>inspect(Number(node.dataset.point));
  node.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();node.onclick()}}
 });
 const lock=d.native.find(r=>r.bridge_id===f),preferred=chosen.findIndex(q=>q.physics_sha256===lock?.physics_sha256);
 inspect(preferred>=0?preferred:Math.max(0,chosen.findIndex(q=>q.verified)));
}
function select(f,a='All'){el('fid').value=f;el('arm').value=a;el('seed').value='Both';el('only').checked=false;show()}
document.querySelectorAll('[data-select]').forEach(node=>node.onclick=()=>{select(...node.dataset.select.split('|'));el('explore').scrollIntoView()});
for(let id of ['fid','arm','seed','only'])el(id).onchange=show;
el('reset').onclick=()=>select(d.flagship.bridge);select(d.flagship.bridge);
put('b','<p>Order_A only, seed 313. Every memory source came from a completed earlier control bridge. The shuffled arm permuted the same set of remedies. Each mode used its own live calls.</p>'+
 group(bb)+(d.arrivals?note('First-turn prompt token counts matched at '+d.arrivals.filter(r=>Number(r.initial_token_difference)===0).length+' of '+d.arrivals.length+' arrivals. Of '+sum(d.arrivals,'changed_action_sets')+' altered pairings, '+sum(d.arrivals,'across_source_bridge')+' crossed source bridges. The others swapped remedies within a single prior bridge. <a href="ledger_b_lesson_pairs.csv">Check donor pairs</a>'):'')+table(['Contrast','Metric','Difference','95% bootstrap interval','Exact p','Holm p'],
 d.contrasts.map(r=>[esc(r.contrast),esc(r.metric),fmt(r.estimate,6),r.bootstrap_ci_95.map(v=>fmt(v,5)).join(' to '),fmt(r.p,6),fmt(r.holm,4)]))+
 note('All 4,096 sign flips were enumerated for each outcome. None of the twelve adjusted tests established a causal-memory benefit. The true-memory mean HV was lower than shuffled memory. One order and shared prefixes limit generalization.',true));
put('gp','<p>Each of 12 bridge groups was held out as a unit. Aggregate errors pool six channels measured in different units. The per-channel CSV is linked below.</p>'+
 table(['Held-out model','MAE','RMSE','R²','95% coverage','Predicted safe','False passes / unsafe'],d.baselines.map(r=>[esc(r.model),fmt(r.MAE),fmt(r.RMSE),fmt(r.R2),pct(r.PICP_95,2),r.conservative_pass_count,r.conservative_false_pass_count+' / '+r.unsafe_count]))+
 note('No model passed a candidate through the conservative six-channel gate in the held-out study. The matched screen saved '+d.routes[1].real_solver_calls_saved+' full solves. Zero observed false passes here offers little information about precision.',true)+
 (d.heldout?'<h3>PI-GP by target · 36 held-out observations per channel</h3>'+table(['Target','MAE','RMSE','R²','95% coverage','Interval width'],
 d.heldout.filter(r=>r.model==='PI-GP').map(r=>[esc(r.channel),fmt(r.MAE),fmt(r.RMSE),fmt(r.R2),pct(r.PICP_95),fmt(r.mean_interval_width)])):'')+
 '<h3>Within-trial prospective checks</h3>'+
 table(['Arm','Screened','Abstained','Predicted safe','Six-channel errors','Full-vehicle errors','Errors given positive'],
 d.prospective.map(r=>[esc(r.arm),r.predictions,r.abstained,r.prescreen_positive,r.six_channel_false_passes,r.full_gate_false_passes,pct(r.full_gate_error_given_positive)]))+
 '<p>All candidates in the matched trial budget received the actual solve and the L2 geometry gate. A surrogate score never grants acceptance.</p>');
const uqtable=rows=>table(['Bridge','Points','Starting survival','After search','Δ mass, t','Result'],rows.map(r=>[r.bridge_id,r.M,pct(r.nominal_p_feasible),pct(r.hardened_p_feasible),fmt(r.mass_delta_t,6),!r.M?'No verified winner':r.robust_target_met?'Target met':'<b class="caution">Below 95%</b>']));
put('uq','<p>Each measured design uses 16 corners and 24 Latin hypercube points with simultaneous settlement, damping, wind and live-load changes. The same points selected and assessed the alternatives.</p>'+
 '<h3>Ledger A winners</h3>'+uqtable(d.nominal)+'<h3>Post-lock checks on the actual native nominees</h3>'+uqtable(d.native_uq)+
 note('Selection for native verification used a different rule. These additional perturbations are L1/L2 checks performed after the native lock. No alternative replaced a nominee.'));
const ci=d.native[0].l2_to_l3_false_pass_wilson_95;
const metrics=[['Stress, MPa','stress_mpa'],['Live arm ratio','live_arm_ratio'],['First walking mode, Hz','f1_walk_hz'],['Z peak','broadband_frf_z'],['Y peak','broadband_frf_y'],['Buckling factor','lambda_cr'],['Wheel, kN','wheel_kn']];
const f=d.flagship;
put('n',table(['Bridge','Stratum','Stress, MPa','Z','Y','λcr','Layer A / B','Loaded sweep, mm','Archive files'],d.native.map(r=>[r.bridge_id,r.stratum,fmt(r.l3_stress_mpa,3),fmt(r.l3_broadband_frf_z),fmt(r.l3_broadband_frf_y),fmt(r.l3_lambda_cr),r.layer_a_solids+' / '+r.layer_b_solids,fmt(r.loaded_sweep_margin_mm),r.archived_files]))+
 '<div class="controls"><label>Fidelity channel <select id="channel"></select></label></div><div id="paired"></div>'+
 note('Observed L2 to L3 false-pass rate '+pct(d.native[0].l2_to_l3_false_pass_rate)+' with Wilson 95% interval '+ci.map(v=>pct(v,2)).join(' to ')+'. The sample is small and selected. The compact nominee exceeds 6 at the separate 1% damping check.',true)+
 '<h3>6.3.1 · '+esc(f.bridge)+' intervention</h3><p>Baseline Z '+fmt(f.start)+' → selected L2 '+fmt(f.peak)+' → native '+fmt(f.native)+'. Chief turn '+f.turn+', slot '+f.slot+'. The online update was '+esc(f.update)+'.</p>'+
 '<p><code>'+esc(f.recipe.join(' · '))+'</code></p><h3>All native invocations</h3>'+
 table(['Bridge','Units','MAPDL, s','Warnings','Errors','Archived .esav','Disposition'],d.launches.map(r=>[r.bridge_id,r.units,r.elapsed_s,r.warnings,r.errors,r.esav_archived,r.disposition]))+
 note('Three F11 launches were rejected for matrix coefficient warnings. A change of units on the locked graph passed the original log checks and the sealed cross-unit comparison. The earlier equilibrium finding was withdrawn after restoring the load-book order. <a href="native_failure_F11.md">Diagnostic correction</a>',true));
options('channel',metrics.map(m=>m[0]));
el('channel').onchange=()=>{const k=metrics[el('channel').selectedIndex][1];
put('paired',table(['Bridge','L2','Native L3','Absolute error relative to L3'],d.native.map(r=>[r.bridge_id,fmt(r['l2_'+k],7),fmt(r['l3_'+k],7),fmt(r[k+'_relative_error_pct'],4)+'%'])))};
el('channel').selectedIndex=5;el('channel').onchange();
put('sources',note('The separately supplied F03 recipe produced '+fmt(d.probe.mass_t,4)+' t. Its nominal and 105% overturn factors were '+fmt(d.probe.k_nom)+' and '+fmt(d.probe.k_105)+', both below 1.50. This reference was excluded from the campaign.',true)+
 (d.checks?'<h3>Required checks</h3>'+table(['Offline verifier','Result','Seconds'],d.offline.map(r=>[esc(r.module),esc(r.status),fmt(r.elapsed,2)]))+'<p>Five-suite regression · '+esc(d.checks)+'</p>':'')+
 (d.uq_repeat?'<h3>Supplemental physical repeats</h3>'+note('Main-process UQ repeat · '+esc(d.uq_repeat.status)+' · '+d.uq_repeat.mismatches+' exact governing-label differences across '+d.uq_repeat.cases+' perturbations. All '+d.uq_repeat.load_hash_matches+' load hashes matched. Changed decisions · '+d.uq_repeat.changed_decisions+'. The original load was still tied at the extreme in '+d.labels.original_extreme+' of '+d.labels.total+' cases. <a href="governing_load_labels.csv">Load-by-load reconstruction</a>',d.uq_repeat.mismatches>0):'')+
 (d.contexts?'<h3>UQ replay by execution context</h3>'+table(['Cohort','Points','Main hash matches','Worker hash matches','Identical decisions'],d.contexts.map(r=>[esc(r.cohort),r.cases,r.main_equals_original,r.spawn_equals_original,r.same_decision]))+
 '<p class="refs">Hashes compare each repeat to the original response. The original campaign ran the Ledger A UQ study in workers and the post-lock nominees in the main process. All outcomes remain available in the <a href="uq_execution_context.csv">context comparison</a>.</p>':'')+
 (d.worker?note('Worker replay · '+d.worker.samples+' exact label differences. Original case retained at the extreme in '+d.worker.original_extreme+' of '+d.worker.samples+'. <a href="uq_context_labels.csv">Load-by-load reconstruction</a>',d.worker.samples>0):'')+
 (d.recheck?note('Independent L1/L2 repeat · '+esc(d.recheck.status)+' · '+d.recheck.rows+' observations · '+d.recheck.mismatch_count+' discrepancies · '+d.recheck.exact_distance_count+' exact clearance checks. Raw floating-point digests and numerical tolerances are recorded separately.',d.recheck.mismatch_count>0):'')+
 (d.nominal_checks?table(['Nominal check','Matched','Examined','Discrepancies'],d.nominal_checks.filter(r=>['compiled_hash','status','scalar_thresholds','collisions','frequencies'].includes(r.check)||Number(r.mismatched)>0).map(r=>[esc(r.check),r.matching,r.examined,r.mismatched]))+'<p><a href="r1_reproduction.md">Detailed findings and replay limits</a></p>':'')+
 '<p class="refs">The wire ledger has '+d.wireSurplus+' unbudgeted recipe slots. Their supplemental static audit is separate from the 24 charged observations per trial. Earlier probes and the prior F06 example limit the meaning of blindness.</p>'+
 ['study','protocol','promotion'].map(k=>'<div>'+k+' SHA-256 &nbsp;<code>'+esc(d[k])+'</code></div>').join('')+
 '<div class="linklist">'+Object.entries(d.links).map(([p,h])=>'<a href="'+esc(p)+'" title="SHA-256 '+esc(h)+'">'+esc(p)+'</a>').join('')+'</div>');
</script></body></html>
"""


def render():
    body=dataset()
    content=json.dumps(body,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    return PAGE.replace('__PAYLOAD__',content.replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')).encode()


def main(build):
    raw=render()
    digest=hashlib.sha256(raw).hexdigest()
    root=RUN/'review'/digest
    name='r1_review.html'
    if build:
        put(RUN,root/name,raw)
        publish(RUN,DOC/name,raw)
    require(ac.sha(root/name)==ac.sha(DOC/name)==digest,'offline review drift')
    print(json.dumps(dict(path=str(DOC/name),sha256=digest,engineering_release=False)))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--build',action='store_true')
    mode.add_argument('--offline',action='store_true')
    main(parser.parse_args().build)
