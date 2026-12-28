# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["cadquery==2.6.1", "cadquery-ocp==7.8.1.1.post1", "manifold3d==3.3.2"]
# ///
"""Run the unmodified T1 Boolean audit on the actual stock STEP, both layers."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def run(folder):
    source=Path(__file__).resolve().parents[1]/'m1_physics'/'_fusion_occt.py'
    spec=importlib.util.spec_from_file_location('t1_verified_boolean_audit',source)
    engine=importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode=True
    spec.loader.exec_module(engine)
    stock=json.loads((folder/'occt.json').read_bytes())
    start=time.monotonic()
    measured=engine.audit(folder)
    if measured['source']!=stock['step_sha256'] or measured['worker']!=digest(source):
        raise ValueError('native STEP or Boolean source mismatch')
    # Retain measured topology, volume residuals, every positive pairwise overlap,
    # and failed Boolean diagnostics. Bridge collision belongs to the stock receipt.
    A=measured['layer_a']
    B=measured['layer_b']
    result=dict(source=measured['source'],worker=digest(Path(__file__)),t1_worker=digest(source),
        occt_sha256=digest(folder/'occt.json'),engine_criterion=measured['criterion'],
        layer_a=A,layer_b=B,diagnosis=measured['diagnosis'],gate_kinds=measured['gate_kinds'],
        stock_occt_internal_mm3=stock['internal_mm3'],stock_occt_bridge_mm3=stock['bridge_mm3'],
        layer_a_pass=bool(A['one_solid'] and A['valid'] and A['output_solids']==1
                          and A['internal_mm3']==0 and A['error'] is None),
        layer_b_four_valid_solids=bool(B['valid'] and B['output_solids']==4 and B['internal_mm3']==0
                                     and B['relative_volume_error']<=1e-6 and B['error'] is None),
        elapsed_s=time.monotonic()-start,engineering_release=False)
    path=folder/'fusion.json'
    with path.open('xb') as out:
        out.write(json.dumps(result,allow_nan=False,sort_keys=True).encode())
    path.chmod(0o444)


if __name__=='__main__':
    run(Path(sys.argv[1]))

