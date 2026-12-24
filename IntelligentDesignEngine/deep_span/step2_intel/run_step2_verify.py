"""Publish immutable tables from completed runs, or replay the bound evidence."""
import argparse
import importlib.util
from .audit import *

def publication():
    from .report import report
    require(not EVIDENCE.exists(),'sealed edition exists')
    require(av.ac.status()['pending']==0,'archive')
    data=produce(True)
    ORIGIN.mkdir(exist_ok=True)
    for name,rows in data['tables'].items():
        put(ORIGIN/(name+'.csv'),csv_bytes(rows))
    put(REPORT,report(data).encode('utf8'))
    data['bindings']=manifest()
    data['sha256']=seal(data)
    put(EVIDENCE,data)
    return dict(status='PUBLISHED',sha256=data['sha256'])

def offline(full=False):
    require(importlib.util.find_spec('cadquery') is None,'solver environment')
    doc=read(EVIDENCE)
    claimed=doc.pop('sha256')
    require(seal(doc)==claimed,'evidence seal')
    require(doc.pop('bindings')==manifest(),'artifact hash mismatch')
    require(doc['parents']==prior_seals() and doc['engineering_release'] is False,'legacy seal')
    for k in FILES:
        require((ORIGIN/(k+'.csv')).read_bytes()==csv_bytes(doc['tables'][k]),'Origin parity')
    if full:
        require(seal(produce(True))==seal(doc),'scientific replay')
    else:
        for p in arm_paths()+curve_paths():
            r=read(p)
            verify_budget(r)
            if 'k' in r:
                if r['arm']==TRACKS[0]:cold=r
                verify_prefix(r,cold)
        for name,s in doc['receipts'].items():
            require(receipt(RUN/'receipts'/(name+'.json'))['seal']==s,'SSE seal')
        require(dialogue()==(doc['negotiations'],doc['intake']),'conversation')
        for job,row in zip(JOBS,doc['native'],strict=True):
            require(verify_native(job)==row,'native parity')
        OnlineGPBank.load(DATA/'gp_9.json')
    return dict(status='PASS',sha256=claimed,ablation=192,sequential=60,evaluations=24192,
        native=len(JOBS),anchors=9,origin=len(FILES),engineering_release=False)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--offline',action='store_true')
    mode.add_argument('--publish',action='store_true')
    parser.add_argument('--full-readback',action='store_true')
    args=parser.parse_args()
    print(encode(publication() if args.publish else offline(args.full_readback)).decode())
