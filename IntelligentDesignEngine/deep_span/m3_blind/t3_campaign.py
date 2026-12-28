"""Single coordinator. Independent trials in A, a causal prefix barrier at every B arrival."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
import msvcrt
from . import ac,protocol,require,RUN
from .t3_memory import intervention,ORDER,MODES
from .t3_search import run_trial
from ..m2_core.t3_artifacts import put


@contextmanager
def exclusive():
    path=RUN/'coordinator.lock'
    if not path.is_file():
        with path.open('xb') as fp:
            fp.write(ac.encode(dict(engineering_release=False)))
    with path.open('r+b') as handle:
        msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)


def jobs_a():
    return [(fid,seed,arm) for seed in protocol.SEEDS for fid in protocol.IDS
            for arm in ('A4','A3','A1','A2')]


def path_a(fid,seed,arm):
    return RUN/'ledger_a'/f'A_{arm}_{fid}_{seed}.json'


def path_b(fid,mode):
    return RUN/'ledger_b'/f'B_{mode}_{fid}_313.json'


def checked(path,digest):
    data=ac.read(path)
    sha=data.pop('sha256')
    require(sha==ac.seal(data) and data['protocol_sha256']==digest and
            len(data['rows'])==len({r['physics_sha256'] for r in data['rows']})==protocol.N,
            'trial integrity '+path.name)
    return dict(data,sha256=sha)


def load_a(digest):
    return [checked(path_a(*job),digest) for job in jobs_a()]


def load_b(digest):
    return [checked(path_b(fid,mode),digest) for fid in ORDER for mode in MODES]


def execute(args):
    data=run_trial(*args)
    return data['trial_id'],data['sha256']


def batch(pool,items):
    # Submit a single wave. A failed task cannot silently start more experiments.
    futures=[pool.submit(execute,arg) for arg in items]
    return [f.result() for f in futures]


def campaign(phase,workers):
    require(workers in (1,2),'RAM budget')
    digest=protocol.frozen()
    with exclusive(),ProcessPoolExecutor(max_workers=workers) as pool:
        if phase in ('a','search'):
            jobs=[(*job,'A',digest) for job in jobs_a()]
            for start in range(0,len(jobs),workers):
                batch(pool,jobs[start:start+workers])
            require(len(load_a(digest))==96,'A incomplete')
            from .t3_reports import export_a
            export_a(load_a(digest))
        if phase in ('b','search'):
            prefix=[]
            for position,fid in enumerate(ORDER):
                # Construct every prompt intervention before observing ANY same-position outcome.
                jobs=[(fid,313,mode,'B',digest,intervention(prefix,position,mode),position) for mode in MODES]
                for start in range(0,3,workers):
                    batch(pool,jobs[start:start+workers])
                prefix.append(checked(path_b(fid,'M_None'),digest))
            require(len(load_b(digest))==36,'B incomplete')
            from .t3_reports import export_b
            export_b(load_b(digest))
        if phase in ('uq','search'):
            from .t3_uq import investigate
            trials=load_a(digest)
            for start in range(0,len(protocol.IDS),workers):
                todo=protocol.IDS[start:start+workers]
                futures=[pool.submit(investigate,fid,[t for t in trials if t['bridge_id']==fid],digest)
                         for fid in todo]
                for future in futures:
                    print(future.result(),flush=True)
            from .t3_reports import export_uq
            export_uq()
    require(protocol.frozen()==digest,'sources changed during investigation')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--phase',choices=('a','b','uq','search'),required=True)
    parser.add_argument('--workers',choices=(1,2),type=int,default=2)
    args=parser.parse_args()
    campaign(args.phase,args.workers)
