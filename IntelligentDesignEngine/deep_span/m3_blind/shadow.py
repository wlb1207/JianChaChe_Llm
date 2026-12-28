"""Never imported by any search. An offline counterfactual per distinct veto per run."""
from concurrent.futures import ProcessPoolExecutor,as_completed
from datetime import datetime,timezone
import sys

from . import ac, RUN, require, save
from .protocol import brief, frozen
from .statistics import tag
from .memory_ablation_5layer import Replay


def file(trial,sha):
    return RUN/'shadow'/f'{tag(trial)}_{sha}.json'


def investigate(fid,recipe,sha):
    s,cap=brief(fid)
    o=Replay(s,cap)
    row=o.propose(recipe)
    require(row and row['physics_sha256']==sha and o.counts['L1']==1,'veto replay')
    return dict(row=row,counts=o.counts,utc=datetime.now(timezone.utc).isoformat())


def run(workers,ablation_only=False):
    digest=frozen()
    tasks={}
    with ProcessPoolExecutor(workers) as pool:
        paths=sorted((RUN/'ablation').glob('*_M4_*.json'))
        require(len(paths)==72 and len(list((RUN/'ablation').glob('*.json')))==360,'open ablation')
        if not ablation_only:
            require(len(list((RUN/'blind').glob('*.json')))==96,'open benchmark')
            paths+=sorted((RUN/'blind').glob('A4_*.json'))
        for loc in paths:
            trial=ac.read(loc)
            require(trial['protocol_sha256']==digest,'wrong shadow source')
            for sha,block in trial['vetoes'].items():
                p=file(trial,sha)
                if not p.exists():
                    f=pool.submit(investigate,trial['family'],block['recipe'],sha)
                    tasks[f]=p,ac.sha(loc),block
        print('post-hoc distinct blocks',len(tasks),flush=True)
        for f in as_completed(tasks):
            p,source,block=tasks[f]
            save(p,dict(f.result(),protocol_sha256=digest,trial_sha256=source,block=block))


if __name__=='__main__':
    run(int(sys.argv[1]),'--ablation-only' in sys.argv)
