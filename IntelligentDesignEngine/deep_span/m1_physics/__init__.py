"""A1. Local research runs. No network services or engineering release."""
from pathlib import Path
from .. import elevation_v1  # detached checkout: read-only bridge definitions
ROOT = Path(__file__).resolve().parents[3]
RUN = Path(r'E:\ANSYS_APDL_Workspace\runs\deep_span_m1_physics_20261225')
DOC = ROOT / 'docs' / 'm1_physics'
