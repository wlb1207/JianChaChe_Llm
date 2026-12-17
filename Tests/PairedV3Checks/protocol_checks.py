"""Exercise only op=check and malformed requests. No inference or MAPDL runs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


def validate():
    module = Path(__file__).resolve().parents[2] / 'LlmWpfPrototype/Research/Paired'
    root = Path(r'E:\Codex\ChatGPT\main-code-20261215')
    refs = json.loads((module / 'Evidence/solver-reference.json').read_bytes())
    row = refs['302']
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('SANLIU_LLM_', 'JC_LLM_', 'OPENAI_', 'AZURE_OPENAI_', 'DASHSCOPE_'))
           and not k.upper().endswith(('_API_KEY', '_PROXY'))}
    for k in ('TEMP', 'TMP', 'TMPDIR', 'ANSYS_TMP', 'ANSYS_SCRATCH'):
        env[k] = str(root / 'runtime/Temp')
    env['LOCALAPPDATA'] = str(root / 'runtime')
    env['MPLCONFIGDIR'] = str(root / 'runtime/mpl')
    token = uuid.uuid4().hex
    request = dict(id=302, study=row['study'], design=row['design'], group='plate100',
                   deck=row['jobs']['plate100']['deck'], token=token, op='check')
    count = 0

    def test(expect, changes, overrides=None):
        nonlocal count
        body = {**request, **changes}
        if body.get('op') == 'solve':
            raise ValueError('This test must never submit a solve')
        proc = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(module/'Solver/recheck.py')],
                             input=json.dumps(body).encode('ascii'), capture_output=True, timeout=45, check=True,
                             env={**env, **(overrides or {})}, creationflags=subprocess.CREATE_NO_WINDOW)
        result = json.loads(proc.stdout)
        if result.get('ok') is not expect or result.get('solves', 0) != 0:
            raise AssertionError((count, result))
        count += 1
    for key, car in refs.items():
        for tag, data in car['jobs'].items():
            test(True, dict(id=int(key), study=car['study'], design=car['design'], group=tag, deck=data['deck']))
    for bad in (dict(id=301), dict(id=9999), dict(id=True), dict(id='302'), dict(token='../bad'),
                dict(token='a'*33), dict(deck='0'*64), dict(study=refs['301']['study']),
                dict(design='0'*64), dict(group='../plate100'), dict(group='nodes75'),
                dict(op='unregistered'), dict(path='file.inp'), dict(extra=1)):
        test(False, bad)
    test(False, {}, dict(ANSYS_SCRATCH=str(root)))
    if (root / 'artifacts/host_design_20261217/v3_recheck' / token).exists():
        raise AssertionError('check created a solver result')
    print(json.dumps(dict(passed=count, registered=sum(len(x['jobs']) for x in refs.values()),
                          requests=0, solves=0)))


if __name__ == '__main__':
    validate()
