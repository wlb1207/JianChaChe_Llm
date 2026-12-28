"""T3 research screens, with immutable T1-R2 dependencies."""
from pathlib import Path
from ..m1_physics import ROOT

RUN = Path(r"E:\ANSYS_APDL_Workspace\runs\deep_span_m2_core_t3_20261226") / "r1"
DOC = ROOT / "docs" / "m2_core"
EVIDENCE = DOC.parent / "deep_span_m2_core_evidence.json"
REPORT = DOC.parent / "deep_span_m2_core_report.md"

def initialize():
    for p in (RUN,DOC,RUN/"sse",RUN/"traces"):
        if p.resolve()!=p:
            raise ValueError("redirected output")
        p.mkdir(exist_ok=True)
