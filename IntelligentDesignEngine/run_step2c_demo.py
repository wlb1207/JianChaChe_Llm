"""Generate a fresh Step 2C batch or reconstruct its published bytes offline."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from IntelligentDesignEngine._step2b_fem import file_sha, require
from IntelligentDesignEngine.skeleton_model import canonical, strict_loads
from IntelligentDesignEngine.step_generator import (
    DOCS, MESH, RUNS, STEPS, GROUP_NAMES, create, generate, local, sources, validate_cad,
)
from IntelligentDesignEngine import p16_submodel_verify as p16
from IntelligentDesignEngine._step2c_publication import FIG, render, report

EVIDENCE = 'wave5_step2c_delivery_evidence.json'
REPORT = 'wave5_step2c_delivery_report.md'
PUBLIC = (REPORT,FIG+'.svg',FIG+'.png',EVIDENCE)
CAD_FILES = (*STEPS,MESH)
SCRIPTS = ('run_step2c_demo.py','step_generator.py','_cadquery_step_worker.py',
           'p16_submodel_verify.py','_step2c_publication.py')


def encode(obj):
    return (json.dumps(obj,ensure_ascii=False,allow_nan=False,sort_keys=True,indent=2)+'\n').encode()


def project_path(batch):
    require(local(batch).parent==RUNS and re.fullmatch(r'batch_[0-9]{8}_[0-9]{6}_[0-9a-f]{8}',batch.name),
            'unexpected batch location')
    return batch


def fresh():
    local(RUNS.parent)
    local(RUNS).mkdir(exist_ok=True)
    batch = project_path(RUNS/('batch_'+datetime.now().strftime('%Y%m%d_%H%M%S_')+os.urandom(4).hex()))
    batch.mkdir()
    (batch/'qa').mkdir()
    return batch


def identify(docs):
    ev = strict_loads(local(docs/EVIDENCE).read_text('utf8'))
    require(ev['schema_version']=='2C.2' and ev['engineering_release'] is False,'invalid release state')
    return project_path(Path(ev['batch']))


def verify_artifacts(docs,output):
    for name,content in output.items():
        require(local(docs/name).read_bytes()==content,'offline comparison failed '+name)


def publish(batch,output,docs=DOCS):
    """Back up the prior deliverables and replace verified files locally, receipt last."""
    project_path(batch)
    require(local(docs)==DOCS and set(output)==set(PUBLIC),'unexpected delivery targets')
    local(docs/'cad_step').mkdir(exist_ok=True)
    for name,content in output.items():
        create(batch/name,content)
    verify_artifacts(batch,output)
    paths = [Path('cad_step')/n for n in CAD_FILES]+[Path(n) for n in PUBLIC]
    backup,queue = local(batch/'previous'),local(batch/'publish')
    for root in (backup,queue):
        root.mkdir()
        (root/'cad_step').mkdir()
    hashes,old = {},{}
    for rel in paths:
        dst,src = local(docs/rel),local(batch/rel)
        if os.path.lexists(dst):
            require(dst.is_file(),'non-regular old delivery')
            old[rel] = file_sha(dst)
            create(backup/rel,dst.read_bytes())
            require(file_sha(backup/rel)==old[rel],'previous file backup failed')
        hashes[rel]=file_sha(src)
        create(queue/rel,src.read_bytes())
        require(file_sha(queue/rel)==hashes[rel],'staging mismatch')
    # Check the output tree again to detect concurrent user edits.
    for rel in paths:
        dst = local(docs/rel)
        require((file_sha(dst) if dst.is_file() else None)==old.get(rel),'publication target changed')
    for rel in paths:
        dst = local(docs/rel)
        if old.get(rel)!=hashes[rel]:
            os.replace(queue/rel,dst)
        require(file_sha(dst)==hashes[rel],'publication readback failed '+rel.name)
    verify_artifacts(docs,output)
    return docs


def publication_path(docs):
    ev = strict_loads(local(docs/EVIDENCE).read_text('utf8'))
    return project_path(Path(ev.get('publication_batch',ev['batch'])))


def verify_refresh(batch,cad,fe):
    """A CAD-only publication cannot change the solver evidence or the imported geometry."""
    old = strict_loads(local(batch/EVIDENCE).read_text('utf8'))
    require(old['batch']==str(batch) and old['engineering_release'] is False
            and fe==old['p16'], 'sealed P16 results changed')
    require(cad['mesh_sha256']==old['cad']['mesh_sha256']
            and cad['sources']==old['cad']['sources'],'readback mesh changed')
    for name,row in cad['files'].items():
        prior = old['cad']['files'][name]
        for k in ('geometry_sha256','vehicle_bbox_mm','overall_bbox_mm','component_count',
                  'solid_count','group_audit','crossing_closest','non_interface_closest',
                  'intersection_mm3','portal_headroom_mm','gross_mass_kg'):
            require(row[k]==prior[k],f'CAD-only change affected {name} {k}')


def build(batch, *, live, docs=DOCS, publication=None, refresh=False):
    project_path(batch)
    if publication is None:
        publication = batch if live else publication_path(docs)
    project_path(publication)
    require(not (live and refresh) and (not refresh or publication!=batch)
            and (not live or publication==batch), 'incompatible CAD/solver modes')
    qa = local(publication/'qa')
    require(qa.is_dir(),'no staging QA directory')
    os.environ['MPLCONFIGDIR']=str(local(qa/'mpl'))
    models,records = sources()
    cad_dir = (publication if live or refresh else docs)/'cad_step'
    local(cad_dir)
    if live or refresh:
        print('CadQuery / AP214 / OCCT readback',flush=True)
        cad = generate(cad_dir,models,records)
    else:
        cad = strict_loads(local(publication/'occt_receipt.json').read_text('utf8'))
    require((publication/'occt_receipt.json').read_bytes()==canonical(cad).encode(),'noncanonical CAD receipt')
    mesh = validate_cad(cad_dir,cad,records)
    require(cad['files'][next(iter(STEPS))]['geometry_sha256']
            ==cad['files']['L4_01_custom_kbrace_with_bridge.step']['geometry_sha256'],
            'vehicle geometry changed in bridge assembly')
    saved = strict_loads(local(publication/'cad_input.json').read_text('utf8'))
    require(saved['groups']==list(GROUP_NAMES) and saved['mesh']==MESH
            and saved['sources']==records and saved['skeletons']=={k:v.to_dict() for k,v in models.items()}
            and saved['engineering_release'] is False and saved['steps']==STEPS, 'unbound CAD inputs')
    if not live:
        print('Verifying v180 input, binary fields, reactions and seals',flush=True)
    fe = p16.evaluate(batch,models['L4_01'],records['L4_01'],live=live)
    if publication!=batch:
        verify_refresh(batch,cad,fe)
    status = dict(zero_interference=all(v['intersection_mm3']==0. for v in cad['files'].values()),
                  full_vehicle_150mm=all(v['clearance_pass'] for v in cad['files'].values()),
                  crossing_150mm=all(v['crossing_closest']['distance_mm']>=150. for v in cad['files'].values()),
                  non_interface_150mm=all(v['non_interface_closest']['distance_mm']>=150.
                                          for v in cad['files'].values()),
                  grouped_ap214=all(v['component_count']==10+int('with_bridge' in k)
                                    for k,v in cad['files'].items()),
                  p16_converged=fe['convergence_passed'],
                  p16_all_clean=all(j['receipt']['error_count']==j['receipt']['warning_count']==0
                                    for j in fe['jobs'].values()),
                  native_solidworks_verified=False, weld_certified=False, engineering_release=False)
    require(all(status[k] for k in ('zero_interference','crossing_150mm','non_interface_150mm',
                                    'grouped_ap214','p16_converged','p16_all_clean')),
            '2C acceptance failed')
    evidence = dict(schema_version='2C.2',engineering_release=False,cloud_calls=0,
                    storage='E_ONLY_NO_SUBMIT',batch=str(batch),publication_batch=str(publication),
                    cad_only_refresh=publication!=batch,cad=cad,p16=fe,assessment=status,
                    source_sha256={k:file_sha(Path(__file__).with_name(k)) for k in SCRIPTS},
                    step2b_evidence_sha256=file_sha(DOCS/'wave5_step2b_closed_loop_evidence.json'),
                    cad_receipt_sha256=file_sha(publication/'occt_receipt.json'),
                    cad_input_sha256=file_sha(publication/'cad_input.json'))
    output = render(evidence,mesh,qa=qa if live or refresh else None)
    output[REPORT] = report(evidence)
    evidence['artifact_sha256'] = {k:hashlib.sha256(b).hexdigest() for k,b in output.items()}
    output[EVIDENCE] = encode(evidence)
    return evidence,output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--run-all',action='store_true',help='Fresh isolated AP214 and MAPDL 18.0 jobs')
    group.add_argument('--refresh-cad',action='store_true',help='New CAD only. Reuse published v180 results.')
    group.add_argument('--offline',action='store_true',help='Read and verify only. No solver or CAD launcher.')
    args = parser.parse_args(argv)
    batch = fresh() if args.run_all else identify(DOCS)
    publication = fresh() if args.refresh_cad else batch if args.run_all else publication_path(DOCS)
    print(f'P16 {batch} | AP214 {publication}',flush=True)
    evidence,output = build(batch,live=args.run_all,publication=publication,refresh=args.refresh_cad)
    if not args.offline:
        # Verify the complete reconstruction before publishing any STEP.
        _,replayed = build(batch,live=False,docs=publication,publication=publication)
        require(replayed==output,'staging replay mismatch')
        target = publish(publication,output)
    else:
        target = DOCS
        verify_artifacts(DOCS,output)
        verify_artifacts(publication,output)
        for name in CAD_FILES:
            require(file_sha(local(publication/'cad_step'/name))==file_sha(local(DOCS/'cad_step'/name)),
                    'retained and published CAD differ')
    # The four lug faces intentionally meet the rail datum.
    print(json.dumps(dict(verification_complete=True,mode='run-all' if args.run_all else
                          'refresh-cad' if args.refresh_cad else 'offline',
                          new_solver_calls=len(p16.CASES) if args.run_all else 0,
                          new_uv_calls=int(not args.offline),new_cloud_calls=0,
                          verified_step_files=len(STEPS),verified_rst_files=len(p16.CASES),
                          output=str(target),evidence_sha256=file_sha(target/EVIDENCE),
                          **evidence['assessment']),ensure_ascii=False),flush=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
