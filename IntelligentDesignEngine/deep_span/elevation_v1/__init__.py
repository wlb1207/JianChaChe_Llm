"""Elevation research only. Read-only parent at 5c1769e for this detached checkout."""
from pathlib import Path
from .. import __path__ as _paths
import os

MAIN=Path(r'E:\反力架\反力架\三六重工v2')
ROOT=Path(__file__).resolve().parents[3]
RUN=Path(r'E:\ANSYS_APDL_Workspace\runs\elevation_v1_20261224')
DOC=ROOT/'docs'/'elevation_v1'
if not (ROOT/'IntelligentDesignEngine/deep_span/step2_intel').exists():
    _paths.append(str(MAIN/'IntelligentDesignEngine/deep_span'))
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[key]='1'
