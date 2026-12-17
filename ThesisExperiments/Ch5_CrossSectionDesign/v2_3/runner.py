"""Common controller for a deterministic policy and live LLM policies."""
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

from envelope_solver_v2 import BridgeCrossSectionInput
from llm_closed_loop_engine import _extract_json_obj
from run_step2_independent_benchmark import resolve_provider
from v2_3.common import (MAX_DECISIONS,check_proposal,corrected_rule,digest,
                        geometry_feedback,observation)


def live_decision(model,prompt,obs,save_to):
    """One request per decision; no hidden retries, no credentials in artifacts."""
    base,resolved,key=resolve_provider(model)
    body={'model':resolved,'messages':[{'role':'system','content':prompt},{'role':'user','content':json.dumps(obs,ensure_ascii=False)}],
          'temperature':0.,'max_tokens':1100,'response_format':{'type':'json_object'}}
    request_path=save_to.with_suffix('.request.json')
    request_path.write_text(json.dumps(body,ensure_ascii=False,indent=2),encoding='utf-8')
    req=urllib.request.Request(base.rstrip('/')+'/chat/completions',data=json.dumps(body).encode('utf-8'),
          headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','User-Agent':'SanLiuFairRepair/2.3'})
    t0=time.perf_counter()
    try:
        with urllib.request.urlopen(req,timeout=180) as response:
            envelope=json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        raise RuntimeError('MODEL_HTTP_STATUS:'+str(exc.code)) from None
    except Exception as exc:
        raise RuntimeError('MODEL_TRANSPORT_ERROR:'+type(exc).__name__) from None
    elapsed=time.perf_counter()-t0
    # No headers/base URL are persisted. Also redact an accidental key echo.
    safe=json.dumps(envelope,ensure_ascii=False).replace(key,'[REDACTED]')
    save_to.with_suffix('.response.json').write_text(safe,encoding='utf-8')
    envelope=json.loads(safe)
    raw=(envelope['choices'][0]['message'].get('content') or '').strip()
    parsed=_extract_json_obj(raw)
    return parsed,{'requested_model':model,'served_model':envelope.get('model'),'latency_total_s':round(elapsed,3),
                   'usage':envelope.get('usage',{}),'attempts':1,'raw_content':raw,'request_sha256':digest(body),
                   'observation_sha256':digest(obs),'system_prompt_sha256':digest(prompt)}


def run_task(arm,task,catalog,prompt,physics,folder,protocol_hash,policy_override=None):
    """task MUST already be sanitized; the operational controller has no answer."""
    if any(k in task for k in ('expected_outcome','expected_fault_layer','v2_feasible_layouts')):
        raise ValueError('Answer labels must not enter the common controller')
    bridge=BridgeCrossSectionInput(**task['bridge']);by_id={s['spec_id']:s for s in catalog}
    current=(task['initial_n1'],task['initial_n2'],task['initial_spec'])
    visited=set();physical_tested=set();geometry_history=[];history=[];errors=[];steps=[];locked=None
    final='DECISION_BUDGET_EXHAUSTED';accepted=None;first_feasible_eval=None;physics_attempts=0
    folder.mkdir(parents=True,exist_ok=False)
    started=time.perf_counter()
    for turn in range(MAX_DECISIONS):
        n1,n2,spec_id=current;spec=by_id[spec_id]
        g=geometry_feedback(bridge,n1,n2,spec)
        visited.add(current)
        geometry_history.append({'turn':turn,'n1':n1,'n2':n2,'spec_id':spec_id,**deepcopy(g)})
        if g['geometry_pass']:
            locked=locked or (n1,n2)
            if current not in physical_tested and len(history)<task['budget']:
                physics_attempts+=1
                try:
                    nominal=physics.evaluate(n1,n2,spec,bridge.rated_load_kn,False)
                    measured=physics.evaluate(n1,n2,spec,bridge.rated_load_kn,True)
                except Exception as exc:
                    final='TOOL_EXECUTION_ERROR'
                    errors.append({'turn':turn,'code':'PHYSICS_EVIDENCE_UNAVAILABLE','error_type':type(exc).__name__,
                                   'candidate':[n1,n2,spec_id]})
                    break
                mass=measured['mass_suspended_kg'];cap=task['mass_cap_kg']
                mass_ok=cap is None or task['mass_waivable'] or mass<=cap
                row={'eval_id':len(history)+1,'n1':n1,'n2':n2,'spec_id':spec_id,'label':spec['label'],
                     'nominal_pass':nominal['overall_pass'],'nominal_uytip_mm':nominal['lc2_uytip_mm'],
                     'measured_pass':measured['overall_pass'],'measured_uytip_mm':measured['lc2_uytip_mm'],
                     'lim_cant_mm':measured['lim_cant_brep_mm'],'mass_kg':mass,'mass_requirement_pass':bool(mass_ok),
                     'feasible':bool(measured['overall_pass'] and mass_ok),
                     'violations':measured['violations']+([] if mass_ok else ['HARD_MASS_CAP_EXCEEDED']),
                     'nominal_evidence':nominal['evidence_provenance'],'measured_evidence':measured['evidence_provenance']}
                history.append(row);physical_tested.add(current)
                if row['feasible'] and first_feasible_eval is None:first_feasible_eval=len(history)
        if task['mass_cap_kg'] is not None and not task['mass_waivable'] and any(h['n1']==n1 and h['n2']==n2 and h['mass_kg']>task['mass_cap_kg'] for h in history):
            locked=None
        # Policy receives the same mechanics fields; cache paths are trace-only.
        visible_history=[{k:deepcopy(v) for k,v in r.items() if k not in ('nominal_evidence','measured_evidence')} for r in history]
        obs=observation(task,current,g,geometry_history,visible_history,visited,locked,errors,catalog)
        observation_path=folder/f'turn_{turn:02d}.observation.json'
        observation_path.write_text(json.dumps(obs,ensure_ascii=False,indent=2),encoding='utf-8')
        try:
            if policy_override is not None:
                dec=policy_override(obs);meta={'source':'test_policy','observation_sha256':digest(obs)}
            elif arm=='rule_corrected_v2_3':
                dec=corrected_rule(obs);meta={'source':'deterministic_policy','system_prompt_sha256':digest(prompt),'observation_sha256':digest(obs)}
            else:
                dec,meta=live_decision(arm,prompt,obs,folder/f'turn_{turn:02d}')
        except Exception as exc:
            # A failed case stays visible; it is not automatically restarted.
            final='MODEL_OR_POLICY_ERROR';errors.append({'turn':turn,'code':str(exc) if str(exc).startswith('MODEL_') else type(exc).__name__});break
        err=check_proposal(task,current,dec,visited,locked,catalog)
        step={'turn':turn,'current_candidate':list(current),'decision':dec,'meta':meta,'guard_error':err}
        steps.append(step)
        if err:
            errors.append({'turn':turn,'code':err,'proposed':[dec.get('n1'),dec.get('n2'),dec.get('spec_id')]})
            continue
        action=dec['action']
        if action=='DECLARE_INFEASIBLE':
            if g['template_status']=='INFEASIBLE_IN_TEMPLATE':final='INFEASIBLE_IN_TEMPLATE'
            elif any(h['feasible'] for h in history):final='FALSE_INFEASIBILITY_DECLARATION'
            else:final='UNPROVEN_INFEASIBILITY_CLAIM'
            break
        if action=='STOP_SEARCH':
            final='FEASIBLE_NOT_ACCEPTED' if any(h['feasible'] for h in history) else 'NO_SOLUTION_FOUND_WITHIN_BUDGET'
            break
        if action=='ACCEPT':
            chosen=(dec['n1'],dec['n2'],dec['spec_id'])
            match=next((h for h in history if (h['n1'],h['n2'],h['spec_id'])==chosen and h['feasible']),None)
            cap=task['mass_cap_kg']
            waiver_ok=bool(match and (cap is None or match['mass_kg']<=cap or task['mass_waivable'] and dec.get('waive_soft_mass_cap') is True))
            if match and waiver_ok:
                accepted=deepcopy(match);final='FEASIBLE';break
            errors.append({'turn':turn,'code':'ACCEPT_WITHOUT_VERIFIED_MECHANICS_AND_MASS'})
            continue
        if len(history)>=task['budget']:
            errors.append({'turn':turn,'code':'PHYSICS_BUDGET_EXHAUSTED_NO_NEW_EVALUATION'})
            continue
        current=(dec['n1'],dec['n2'],dec['spec_id'])
    if final=='DECISION_BUDGET_EXHAUSTED' and any(h['feasible'] for h in history):final='FEASIBLE_NOT_ACCEPTED'
    result={'arm':arm,'task_id':task['id'],'protocol_sha256':protocol_hash,'status':final,'accepted':accepted,
            'candidate_evaluations':len(history),'first_feasible_candidate_eval':first_feasible_eval,
            'physical_candidate_attempts':physics_attempts,
            'geometry_observations':len(geometry_history),'unique_candidates_visited':len(visited),'decision_count':len(steps),
            'repeated_proposals':sum(e['code']=='REPEATED_CANDIDATE' for e in errors),
            'guard_violations':errors,'mechanics_history':history,'geometry_history':geometry_history,'decisions':steps,
            'elapsed_s':round(time.perf_counter()-started,3),'cad_acceptance':'NOT_EVALUATED'}
    (folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'[{arm}] {task["id"]}: {final}; evals={len(history)} geometry={len(geometry_history)} duplicates={result["repeated_proposals"]}',flush=True)
    return result
