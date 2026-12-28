"""T3 m2_core contract tests with no native solver or network launch."""
from pathlib import Path
import csv
import json
import pytest
from IntelligentDesignEngine.deep_span.m2_core.envelope_and_schemes import (
    InspectionEnvelope, generate_initial_schemes, topology_family, graph_sha256)
from IntelligentDesignEngine.deep_span.m2_core.pigp_active_learning import ResidualPIGP
from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import ACTIONS, apply_t3, promote_t3
from IntelligentDesignEngine.deep_span.m2_core.soft_causal_memory import SoftCausalMemory
from IntelligentDesignEngine.deep_span.m3_blind import protocol

def test_envelope_is_frozen_and_readable():
    envelope = InspectionEnvelope.from_fields("F01", protocol.case("F01").fields)
    assert envelope.interface_lock is True
    assert envelope.span_mm == 15200
    assert envelope.envelope_sha256
    with pytest.raises(Exception):
        envelope.span_mm = 1

def test_three_real_topologies_and_interface_lock():
    envelope = InspectionEnvelope.from_fields("F01", protocol.case("F01").fields)
    schemes = generate_initial_schemes(envelope)
    assert len(schemes) >= 3
    assert len({topology_family(scheme) for scheme in schemes}) >= 3
    assert all(scheme.interface_lock for scheme in schemes)
    assert all(graph_sha256(scheme) for scheme in schemes)

def test_t3_action_vocabulary_and_no_hard_veto():
    required = {
        "framing_portal_straight", "framing_a_frame", "framing_haunched_root",
        "framing_fish_belly", "web_topology_warren", "web_topology_x_brace",
        "web_topology_k_brace", "portal_stays_spatial_xz",
        "root_depth_delta_350", "root_depth_delta_180", "root_depth_delta_300",
        "root_depth_delta_450", "stay_section_60x60x5", "stay_section_79x59x5",
        "stay_section_40x40x4", "stay_section_20x20x2", "ballast_0",
        "web_topology_k_x_x", "web_topology_k_x_w", "web_topology_w_x_k",
        "root_120", "mid_100_4", "outer_100_5", "leg_120", "leg_140",
        "sway_zones_none", "bottom_zones_none"}
    assert required <= ACTIONS.keys()
    graph = promote_t3(protocol.brief("F01")[0])
    edited = apply_t3(graph, ["framing_fish_belly", "portal_stays_spatial_xz"])
    assert edited.interface_lock is True
    memory = SoftCausalMemory()
    memory.add({"bridge_id": "F01", "topology_family": "fishbelly",
                "verified": True, "diagnosis": {"failure_mode": "buckling"}})
    retrieved = memory.retrieve(bridge_id="F02", topology_family="portal", limit=4)
    assert retrieved["candidate_vetoes"] == []
    assert retrieved["hard_kill_vetoes"] is False

def test_pigp_safety_gate_and_online_event():
    gp = ResidualPIGP()
    x = [15200, .10, 1900, 0, 2, 7.0, 0, 0, 0, 0, 1.5, 2.0]
    y = [[100, .2, 3, 2, 3, 10], [110, .25, 3.5, 2.5, 3.2, 11]]
    gp.fit([x, x], y)
    pred = gp.predict(x).to_dict()
    assert pred["mean"] and pred["std"] and "p_safe" in pred
    assert pred["engineering_release"] is False

def test_m2_prescreen_evidence():
    path = Path("docs/m2_core/initial_topology_prescreen.csv")
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    assert len(rows) >= 36
    assert {row["topology_family"] for row in rows} >= {
        "vertical_portal_warren", "haunched_aframe_spatial_stay",
        "fishbelly_lower_tie_hybrid"}
    assert all(row["engineering_release"] == "False" for row in rows)

def test_surrogate_benchmark_is_grouped_out_of_sample():
    rows = list(csv.DictReader(Path("docs/m2_core/surrogate_baseline_comparison.csv").open(
        encoding="utf-8-sig")))
    assert {row["model"] for row in rows} == {"Raw_Analytical_Basis", "Pure_GP_NoPrior",
        "Ridge_Poly", "RandomForest", "PI-GP"}
    assert all(row["validation"] == "group_by_bridge_LOBO" for row in rows)
    values = {row["model"]: float(row["RMSE"]) for row in rows}
    assert values["Pure_GP_NoPrior"] != values["PI-GP"]


def test_every_new_t1_action_and_no_interface_escape():
    from IntelligentDesignEngine.deep_span.m2_core.active_mf_agent import T3_ACTIONS
    base=protocol.brief('F03')[0]
    cases={'ballast_0':('ballast',0),'root_120':('root',(120,80,5)),
           'mid_100_4':('mid',(100,80,4)),'outer_100_5':('outer',(100,80,5)),
           'leg_120':('leg',(120,80,8)),'leg_140':('leg',(140,80,10)),
           'sway_zones_none':('sway_zones',()),'bottom_zones_none':('bottom_zones',()),
           'web_topology_k_x_x':('web_topology',('k_brace','x_brace','x_brace')),
           'web_topology_k_x_w':('web_topology',('k_brace','x_brace','warren')),
           'web_topology_w_x_k':('web_topology',('warren','x_brace','k_brace'))}
    for dims in ((79,59,5),(40,40,4),(20,20,2)):
        cases['stay_section_'+'x'.join(map(str,dims))]=('stay_section',dims)
    for delta in (180,300,450):
        cases['root_depth_delta_'+str(delta)]=('root_depth_delta_mm',delta)
    for key,(field,value) in cases.items():
        assert key in T3_ACTIONS
        candidate=apply_t3(base,[key])
        assert getattr(candidate,field)==value
        assert candidate.interface_lock and candidate.access==base.access
        assert (candidate.arms,candidate.towers)==(base.arms,base.towers)
    for recipe in (['raise_120'],['extend_150'],['sway_0','sway_100'],['unknown_action']):
        with pytest.raises(ValueError):
            apply_t3(base,recipe)


def test_lobo_oof_coverage_and_numerical_identity():
    import numpy as np
    from IntelligentDesignEngine.deep_span.m2_core import EVIDENCE,DOC
    from IntelligentDesignEngine.deep_span.m2_core import pigp_active_learning as gp
    evidence=json.loads(EVIDENCE.read_bytes())
    records=json.loads((DOC/'pigp_out_of_fold_predictions.json').read_bytes())['rows']
    index={r['physics_sha256']:r for r in evidence['tables']['initial_topology_prescreen']}
    examples=evidence['samples']
    folds=evidence['tables']['pigp_group_by_bridge_loo']
    assert len(folds)==len(protocol.IDS)*len(gp.CHANNELS)
    assert {r['bridge_id'] for r in folds}==set(protocol.IDS)
    assert all(r['bridge_id'] not in r['train_bridge_ids'].split('|') for r in folds)
    assert len(records)==5*len(examples)
    for item in records:
        cases={index[examples[i]['physics_sha256']]['bridge_id'] for i in item['train_indices']}
        assert cases==set(protocol.IDS)-{item['bridge_id']}
        assert set(item['train_bridge_ids'])==cases
        assert index[item['physics_sha256']]['l2_verdict']=='PASS'
        assert all(v>0 and np.isfinite(v) for v in item['prediction']['std'].values())
    by_model={}
    for row in evidence['tables']['surrogate_baseline_comparison']:
        rec=sorted((x for x in records if x['model']==row['model']),key=lambda x:x['row_index'])
        mu=np.array([[x['prediction']['mean'][k] for k in gp.CHANNELS] for x in rec])
        sd=np.array([[x['prediction']['std'][k] for k in gp.CHANNELS] for x in rec])
        y=np.array([x['target'] for x in rec])
        assert np.allclose(y,[q['y'] for q in examples])
        assert np.isclose(np.sqrt(np.mean((mu-y)**2)),row['RMSE'])
        assert np.isclose(np.mean(abs(mu-y)<=1.96*sd),row['PICP_95'])
        assert np.isclose(np.mean(abs(mu-y)),row['MAE'])
        assert np.isclose(1-((mu-y)**2).sum()/((y-y.mean(axis=0))**2).sum(),row['R2'])
        by_model[row['model']]=mu
    assert not np.allclose(by_model['Pure_GP_NoPrior'],by_model['PI-GP'])
    assert not np.allclose(by_model['Ridge_Poly'],by_model['Raw_Analytical_Basis'])
    assert np.allclose(by_model['Raw_Analytical_Basis'],gp.physics_prior([q['x'] for q in examples]))


def test_withheld_bridge_perturbation_cannot_change_that_folds_predictions():
    import numpy as np
    from IntelligentDesignEngine.deep_span.m2_core import EVIDENCE
    from IntelligentDesignEngine.deep_span.m2_core.pigp_active_learning import grouped_benchmark
    evidence=json.loads(EVIDENCE.read_bytes())
    index={r['physics_sha256']:r for r in evidence['tables']['initial_topology_prescreen']}
    small=evidence['samples'][:12]
    x=np.array([r['x'] for r in small])
    y=np.array([r['y'] for r in small])
    groups=np.asarray([index[r['physics_sha256']]['bridge_id'] for r in small])
    bridge=groups[0]
    original=grouped_benchmark(x,y,groups)[2]
    y[groups==bridge]*=9
    changed=grouped_benchmark(x,y,groups)[2]
    kept=lambda batch:[r['prediction'] for r in batch if r['bridge_id']==bridge]
    assert kept(original)==kept(changed)


def test_gp_only_admits_converged_l2_clear_observations():
    import numpy as np
    from copy import deepcopy
    from IntelligentDesignEngine.deep_span.m2_core import RUN
    from IntelligentDesignEngine.deep_span.m2_core.pigp_active_learning import ActiveLearningLoop
    record=json.loads(next((RUN/'measurements').glob('F01*.json')).read_bytes())
    x=np.asarray(record['features'])
    for defect in ('solver','clash','none'):
        loop=ActiveLearningLoop('gate_unit_test')
        row=deepcopy(record['observation'])
        if defect=='solver':
            row['solver_converged']=False
        if defect=='clash':
            row['l2']['clash_guard']['zero_clash']=False
        before=loop.model.predict(x)
        loop.observe(row,x,before)
        assert len(loop.events)==len(loop.model.Y)==int(defect=='none')
        if loop.events:
            event=loop.events[0]
            assert event['status']=='CALIBRATING'
            assert all(np.isfinite(event[k+'_'+side]) for k in ('sigma','mae','p_safe')
                       for side in ('before','after'))


def test_matched_ablation_counts_come_from_observations():
    from IntelligentDesignEngine.deep_span.m2_core import EVIDENCE,RUN
    ev=json.loads(EVIDENCE.read_bytes())
    off,on=ev['tables']['pigp_prescreen_ablation']
    assert off['real_solver_calls']==on['total']==len(ev['routes'])==36
    assert on['real_solver_calls']==on['pigp_abstained']==sum(x['solver_called'] for x in ev['routes'])
    assert on['real_solver_calls_saved']==36-on['real_solver_calls']
    assert on['wall_seconds']==sum(r['seconds'] for r in ev['routes'])
    for record in ev['routes']:
        assert record['bridge_id'] not in record['train_bridge_ids']
        assert record['prediction']['ood']==record['solver_called']
        matching=RUN/'measurements'/(record['bridge_id']+'_'+record['topology_family']+'.json')
        assert json.loads(matching.read_bytes())['observation']['physics_sha256']==record['physics_sha256']

