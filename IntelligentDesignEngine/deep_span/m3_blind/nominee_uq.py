"""Post-lock L1/L2 perturbations for the four actual native designs.

Ledger A picks one UQ subject per solved bridge by its search objective. The
stratified native lock instead ranks eligible Chief interventions and risk.
Keep these cohorts and their computational costs separate. The additional
experiment has no path to nomination, the LLM, or native launch.
"""
import argparse
from pathlib import Path
from datetime import datetime, timezone

from . import RUN, ac, protocol, screen, require
from . import t3_campaign, t3_physics, t3_uq, t3_integrity, native_t3 as nt
from ..m2_core.t3_artifacts import put


ROOT = RUN/'nominee_uq'
PLAN = ROOT/'plan.json'


def path(fid):
    return ROOT/(fid+'.json')


def experiment(lock):
    return dict(schema=protocol.SCHEMA, protocol_sha256=lock['protocol_sha256'],
                cohort='exploratory locked native nominees', lock_sha256=ac.sha(nt.LOCK),
                designs={c['bridge_id']:c['physics_sha256'] for c in lock['champions']},
                perturbations=t3_physics.perturbations(), implementation=ac.sha(Path(__file__)),
                design_rule='All locked designs in lock order, alternatives are L1/L2 only',
                hardening_rule='Same registered 40 points, trigger and search as the Ledger A UQ study',
                max_workers=1, engineering_release=False)


def subject(champion,trials):
    matches=[(t,t['rows'][champion['index']]) for t in trials if t['trial_id']==champion['trial_id']]
    require(len(matches)==1, 'missing or duplicate UQ nominee')
    t,r=matches[0]
    require(len(trials)==8 and t['ledger']=='A' and t['sha256']==champion['trace_digest']
            and r['verified'] and r['recipe']==champion['recipe']
            and r['physics_sha256']==champion['physics_sha256'], 'changed UQ nominee')
    return t,r


def checked(lock,trials):
    nt.immutable(PLAN)
    plan=ac.read(PLAN)
    require(plan['design']==experiment(lock) and plan['engineering_release'] is False
            and lock['locked_utc']<plan['started_utc'], 'post-lock nomination or code drift')
    files={path(c['bridge_id']) for c in lock['champions']}|{PLAN}
    require(set(ROOT.glob('*.json'))==files, 'incomplete supplemental UQ')
    rows=[]
    for c in lock['champions']:
        fid=c['bridge_id']
        source=path(fid)
        nt.immutable(source)
        require(datetime.fromtimestamp(source.stat().st_ctime,timezone.utc)>=datetime.fromisoformat(plan['started_utc']),
                'supplemental UQ predates analysis plan')
        t,r=subject(c,[x for x in trials if x['bridge_id']==fid])
        log=ac.read(source)
        seal=log.pop('sha256')
        require(log['protocol_sha256']==lock['protocol_sha256'] and ac.seal(log)==seal,'perturbation seal')
        t3_integrity.release_lock(log)
        t3_integrity.verify_ensemble(log,t,r)
        original=ac.read(t3_uq.path(fid))['summary']
        rows.append(dict(log['summary'], stratum=c['stratum'], study='post_lock_exploratory',
                         plan_sha256=ac.sha(PLAN), trace_sha256=seal, trace_path=str(source),
                         promotion_sha256=ac.sha(nt.LOCK), ledger_a_uq_hash=original['nominal_physics_sha256'],
                         same_as_ledger_a_uq=(original['nominal_physics_sha256']==c['physics_sha256'])))
    return rows


def run():
    with t3_campaign.exclusive():
        digest=protocol.frozen()
        trials=t3_campaign.load_a(digest)
        lock=nt.load_lock(digest,trials)
        # A pre-existing proof is required for every nominee. No admission or
        # feedback is possible even when the measured perturbations fail.
        nt.native_records(lock)
        if not PLAN.exists():
            require(not ROOT.exists(), 'unexpected prior UQ data')
            put(RUN,PLAN,dict(design=experiment(lock),started_utc=nt.timestamp(),engineering_release=False))
        require(ac.read(PLAN)['design']==experiment(lock), 'changed analysis plan')
        for c in lock['champions']:
            fid=c['bridge_id']
            group=[t for t in trials if t['bridge_id']==fid]
            # Only the cohort and destination change. The frozen exact solver,
            # 40 perturbations, threshold and hardening operations run unaltered.
            nominee=subject(c,group)
            def pool(trials_for_bridge):
                require(trials_for_bridge is group, 'UQ cohort leak')
                return [nominee]
            evaluate=screen.bind(t3_uq.investigate,path=path,champions=pool)
            summary=evaluate(fid,group,digest)
            print('post-lock UQ',fid,summary,flush=True)
        checked(lock,trials)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',action='store_true',required=True)
    parser.parse_args()
    run()
