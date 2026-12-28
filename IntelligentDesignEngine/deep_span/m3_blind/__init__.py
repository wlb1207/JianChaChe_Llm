"""Full Stage T3 blind campaign with a C2-T3 double seal."""
from pathlib import Path
from ..m1_physics import ROOT
from .. import ansys_compiler as ac
from ..m1_governance.identities import require

RUN = Path(r'E:\ANSYS_APDL_Workspace\runs\deep_span_m3_blind_t3_r1_20261227')
DOC = ROOT / 'docs' / 'm3_blind'
PLAN = DOC / 'protocol_frozen.json'
EVIDENCE = DOC.parent / 'deep_span_m3_blind_evidence.json'
REPORT = DOC.parent / 'deep_span_m3_blind_report.md'


def save(path, data):
    require(path.resolve() == path and (path.is_relative_to(RUN) or path.is_relative_to(DOC)
            or path in (EVIDENCE, REPORT)), 'output redirection')
    path.parent.mkdir(exist_ok=True, parents=True)
    ac.put(path, data)

