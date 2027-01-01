"""Recreate the assets locally. This file makes no changes to machine-wide preferences."""
from pathlib import Path
import os, sys, subprocess
SCRIPTS=Path(__file__).resolve().parent
os.environ.update(TEMP=r'E:\AntigravityData\tmp_v5_origin',TMP=r'E:\AntigravityData\tmp_v5_origin',
                  UV_CACHE_DIR=r'E:\Cache\uv',UV_OFFLINE='1',UV_NO_PROJECT='1',UV_PYTHON_DOWNLOADS='never',
                  PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',UV_NO_PROGRESS='1',PYTHONNOUSERSITE='1')
Path(os.environ['TEMP']).mkdir(parents=True,exist_ok=True)
from delivery import origins
env=['uv','run','--offline','--no-project','--with','originpro','--with','openpyxl','--with','pandas','--with','numpy','python']
def stage(file,*args):
    runtime=env if file in ['origin_pages','workbook'] else [sys.executable]
    subprocess.run(runtime+['-B','-X','utf8','-u',str(SCRIPTS/(file+'.py')),*args],check=True)
if __name__=='__main__':
    if origins()['active_entries']:raise RuntimeError('Origin is already active. No existing session was changed.')
    stage('guard','--begin')
    for name in ['evidence','workbook','origin_pages','vector_layout','mechanism','figure_audit','documentation','guard','delivery']:
        stage(name)

