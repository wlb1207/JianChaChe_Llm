"""Step 2C. Bind immutable Step 2B receipts to a separate CadQuery process."""
from __future__ import annotations

import gzip
import hashlib
import numpy as np
import math
import os
import re
import subprocess
from pathlib import Path

from . import ROOT
from ._step2b_fem import ROOT as GLOBAL, check_log, file_sha, require
from ._step2b_loads import inventory, knowledge
from .skeleton_model import StructureSkeleton, canonical, digest, strict_loads

DOCS = ROOT / 'docs'
RUNS = GLOBAL.parent / 'wave5_step2c_p16_v2_20261223'
UV = Path(r'E:\python3.12.0\Scripts\uv.exe')
WORKER = Path(__file__).with_name('_cadquery_step_worker.py')
CASES = {'L4_01': 'L4_01_V_lock', 'L1_01': 'L1_01_final'}
GROUP_NAMES = ('01_Upper_Chord','02_Lower_Chord','03_Vertical_Web','04_Diag_Web',
               '05_K_Or_X_Brace','06_Portal_Hanger','07_End_Tower_Frame','08_Transverse_Tie',
               '09_Guardrail','10_Walkway_And_P16_Plates','11_Bridge_Box_Envelope')
STEPS = {'L4_01_custom_kbrace_vehicle.step': 'L4_01',
         'L4_01_custom_kbrace_with_bridge.step': 'L4_01',
         'L1_01_mother_baseline_vehicle.step': 'L1_01'}
MESH = 'step2c_readback_views.json.gz'
STEEL, CONCRETE = '#C2CDD8', '#E8EBEE'
GROUP_COLORS = (STEEL,) * 10 + (CONCRETE,)


def create(path: Path, data: bytes):
    with path.open('xb') as out:
        out.write(data)


def local(path: Path):
    require(path.is_absolute() and path.resolve() == path and not path.is_symlink()
            and not path.is_junction(), f'redirected path {path}')
    if path.is_file():
        require(path.stat().st_nlink == 1, f'linked file {path}')
    return path


def sources():
    """Also check Step 2B's content-addressed binding to each static11 result."""
    models, records = {}, {}
    step2b = strict_loads(local(DOCS/'wave5_step2b_closed_loop_evidence.json').read_text('utf8'))
    require(step2b['schema_version']=='2B.2' and step2b['engineering_release'] is False
            and step2b['cloud_calls']==0 and step2b['verification_summary']['verified_batches']==4,
            'unverified 2B publication')
    for filename in ('skeleton_model.py','whole_vehicle_diagnostics.py','triad_closed_loop.py',
                     'run_step2b_demo.py','_step2b_fem.py','_step2b_frame.py','_step2b_loads.py',
                     '_step2b_publication.py'):
        require(file_sha(local(Path(__file__).with_name(filename)))==step2b['source_sha256'][filename],
                '2B code has changed since publication')
    for key, case in CASES.items():
        job = step2b['jobs'][case]
        published = (step2b['lock_and_resolve'] if key=='L4_01' else step2b['question_ledgers'][key])['versions'][-1]
        require(re.fullmatch(re.escape(case)+r'(?:_\d{3,})?',job['case_id']) and job['root']==str(GLOBAL)
                and published['status']=='CRITIC_ACCEPTED' and published['diagnostics']['receipt']==job
                and published['diagnostics']['whole_vehicle']['passed'] and job['f1_hz']>3.
                and job['error_count']==job['warning_count']==0,'invalid 2B job')
        stamp = job['receipt_sha256']
        folder = local(GLOBAL / job['case_id'])
        fn = local(DOCS / f'skeleton_{key}_final.json')
        sk = StructureSkeleton.from_dict(strict_loads(fn.read_text('utf8')))
        audit = strict_loads(local(folder / 'audit.json').read_text('utf8'))
        export = step2b['exports'][key]
        require(audit==step2b['jobs'][case] and export['sha256']==file_sha(fn)
                and export['skeleton_sha256']==sk.skeleton_sha256 and export['engineering_release'] is False,
                'unpublished 2B source')
        require(audit.pop('receipt_sha256') == stamp == digest(audit), '2B receipt changed')
        require(audit['case_id'] == job['case_id'] and sk.skeleton_sha256 == audit['skeleton_sha256']
                and audit['engineering_release'] is False and audit['badge'] == 'ANSYS_VERIFIED',
                'unbound 2B case')
        for f in ('static11.rst','preload.rst','frame.rst','skeleton.json','frame.inp','launch.json',
                  'frame.out','frame.err','sene.txt','freq.txt'):
            require(file_sha(local(folder / f)) == audit['files_sha256'][f], 'stale 2B '+f)
        require(file_sha(fn) == audit['files_sha256']['skeleton.json']
                and check_log(folder)['error_count'] == 0, '2B source mismatch')
        inv = inventory(sk)
        models[key] = sk
        records[key] = dict(case=case, batch=job['case_id'], skeleton_sha256=sk.skeleton_sha256, json_sha256=file_sha(fn),
                            receipt_sha256=stamp, global_rst_sha256=audit['rst_sha256'],
                            static_set_order=audit['static_set_order'], structural_kg=inv['structural_kg'],
                            total_kg=inv['mass_kg'], added_kg=inv['mass_kg']-inv['structural_kg'],
                            member_count=len(sk.members), plate_count=len(sk.plates),
                            plate_by_zone_kg=inv['plate_by_zone_kg'],layout=sk.layout,
                            reference_count=len(sk.bridge_section_envelope["contours"]+sk.bridge_section_envelope["obstacles"]),
                            engineering_release=False)
    return models, records


def environment(tmp: Path, *, solver=False):
    keys = ('PATH', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PROGRAMDATA', 'PROGRAMFILES',
            'PROGRAMFILES(X86)', 'APPDATA', 'LOCALAPPDATA', 'USERPROFILE', 'USERNAME',
            'HOMEDRIVE', 'HOMEPATH', 'SYSTEMDRIVE', 'COMPUTERNAME', 'NUMBER_OF_PROCESSORS',
            'PATHEXT', 'PROCESSOR_ARCHITECTURE')
    if solver:
        keys += ('AWP_ROOT180', 'ANSYS180_DIR', 'ANSYSLIC_DIR', 'ANSYSLMD_LICENSE_FILE',
                 'ANSYSLI_SERVERS', 'ANSYS_SYSDIR')
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update(dict.fromkeys(('TEMP','TMP','TMPDIR','ANSYS_TMP','ANSYS_SCRATCH'), str(local(tmp))))
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1', UV_CACHE_DIR=r'E:\Cache\uv',
               UV_OFFLINE='1', UV_PYTHON_DOWNLOADS='never', UV_NO_CONFIG='1')
    return env


def generate(cad_dir: Path, models, records):
    """Only the isolated PEP 723 worker has access to CadQuery."""
    require(cad_dir.parent.parent == RUNS and cad_dir.name == 'cad_step', 'unexpected staging root')
    local(cad_dir).mkdir()
    temp = cad_dir.parent / 'uv_tmp'
    temp.mkdir()
    spec = dict(engineering_release=False, groups=GROUP_NAMES, steps=STEPS, mesh=MESH, sources=records,
                density={m: knowledge().materials[m]['densityKgPerM3']
                         for sk in models.values() for m in sk.design['materials'].values()},
                skeletons={key: sk.to_dict() for key, sk in models.items()})
    create(cad_dir.parent / 'cad_input.json', canonical(spec).encode())
    cmd = [str(UV), 'run', '--offline', '--no-project', '--python', str(UV.parents[1]/'python.exe'),
           '--script', str(WORKER), str(cad_dir)]
    subprocess.run(cmd, cwd=cad_dir.parent, env=environment(temp), check=True,
                   stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    return strict_loads((cad_dir.parent / 'occt_receipt.json').read_text('utf8'))


def read_mesh(cad_dir):
    return strict_loads(gzip.decompress(local(cad_dir / MESH).read_bytes()).decode('utf8'))


def check_assembly(data, name, row, parts):
    """Verify a shallow product graph and per-part B-Rep counts in Part 21."""
    groups = GROUP_NAMES[:10+int('with_bridge' in name)]
    names = tuple(p.decode('ascii') for p in re.findall(rb"= PRODUCT\(\s*'([^']+)'",data))
    occurrences = re.findall(rb"NEXT_ASSEMBLY_USAGE_OCCURRENCE\(\s*'\d+'\s*,\s*'([^']+)'\s*,\s*''\s*,"
                             rb"\s*#(\d+)\s*,\s*#(\d+)\s*,\s*\$\s*\);",data)
    parents = {parent for _,parent,_ in occurrences}
    children = {child for _,_,child in occurrences}
    require(names==(Path(name).stem,*groups) and len(parents)==1 and parents.isdisjoint(children)
            and len(children)==len(occurrences)==data.count(b'NEXT_ASSEMBLY_USAGE_OCCURRENCE')
            ==row['component_count']==len(groups)<=11
            and tuple(n.decode('ascii') for n,_,_ in occurrences)==groups,'AP214 hierarchy drift')
    require(data.count(b'MANIFOLD_SOLID_BREP')==data.count(b'CLOSED_SHELL')
            ==data.count(b'STYLED_ITEM(')==row['solid_count']==len(parts)
            and b'FACETED_BREP' not in data and b'ADVANCED_FACE' in data,'AP214 solid or colour inventory')
    products = data.split(b'= PRODUCT(')[2:]
    manifest = row['components']
    require(row['xcaf']==dict(free_roots=1,top_level=len(groups),nested_assemblies=0,
                             visible_components=len(groups),engineering_release=False),
            'readback assembly structure')
    # OCCT 7.8 writes one sRGB entity per unique colour, one style per solid.
    expected = GROUP_COLORS[:len(groups)]
    triples = re.findall(rb"COLOUR_RGB\(\s*''\s*,([^()]+)\)", data)
    require(len(manifest)==len(groups) and len(triples)==data.count(b'COLOUR_RGB(')
            ==row['colour_rgb_count']==len(set(expected)), 'AP214 colour entity count')
    colors = set()
    for triple in triples:
        values = tuple(map(float,triple.split(b',')))
        require(len(values)==3 and all(0 <= c <= 1 for c in values), 'invalid sRGB triple')
        colors.add('#'+bytes(round(255*c) for c in values).hex().upper())
    require(colors==set(expected),'AP214 sRGB drift')
    for i,(group,record,product) in enumerate(zip(groups,manifest,products,strict=True),1):
        labels = [q.decode('ascii') for q in re.findall(rb"MANIFOLD_SOLID_BREP\('([^']+)'",product)]
        require(labels==[p['name'] for p in parts if p['component']==i],'orphan or misgrouped body')
        require(record['xcaf_visible'] and record['xcaf_bodies']==record['solids']
                and record['xcaf_color']==record['color']==expected[i-1],'XCAF readback drift')
        require(group==record['name'] and product.count(b'MANIFOLD_SOLID_BREP')
                ==record['solids']==sum(p['component']==i for p in parts)>0,'AP214 part '+group)


def validate_cad(cad_dir, cad, records):
    """Replay checks using sealed OCCT measurements, not an offline CAD rebuild."""
    require(cad['engineering_release'] is False and set(cad['files']) == set(STEPS)
            and cad['sources'] == records and file_sha(cad_dir / MESH) == cad['mesh_sha256'],
            'CAD seal or inputs changed')
    mesh = read_mesh(cad_dir)
    require(set(mesh['files']) == set(STEPS) and mesh['engineering_release'] is False, 'mesh inventory')
    for name, key in STEPS.items():
        f = local(cad_dir / name)
        data = f.read_bytes()
        row = cad['files'][name]
        src = records[key]
        require(data.startswith(b'ISO-10303-21;') and b'AUTOMOTIVE_DESIGN' in data[:1024]
                and data.rstrip().endswith(b'END-ISO-10303-21;')
                and b"FILE_DESCRIPTION(('Step 2C | engineering_release: false'),'2;1');\nFILE_NAME(" in data[:1024]
                and len(data) == row['bytes'] and hashlib.sha256(data).hexdigest() == row['sha256'],
                'STEP bytes/header mismatch '+name)
        parts = mesh['files'][name]
        check_assembly(data,name,row,parts)
        count = src['member_count'] + src['plate_count']
        n = count+sum(v['count'] for v in row['p17'].values())
        vehicle = parts[:n]
        require(row['solid_count']==row['valid_count']==n+int('with_bridge' in name)*src['reference_count']
                and row['max_bbox_error_mm']<1e-4 and row['skeleton_sha256']==src['skeleton_sha256']
                and row['engineering_release'] is False and len(set(p['name'] for p in parts))==len(parts)
                and all(p['group']=='p17' for p in vehicle[count:])
                and sum(p['group']=='plate' for p in vehicle)==src['plate_count']
                and all(p['group']=='bridge' for p in parts[n:]),'B-Rep closure')
        require(len(parts) == row['solid_count'] and set(mesh['projections']) == {'front','top','isometric'}
                and all(p['triangles'] and len(p['xyz']) >= 8 for p in parts), 'missing projections')
        xyz = np.vstack([p['xyz'] for p in parts])
        for view,matrix in mesh['projections'].items():
            uv = np.vstack([p['projection_mm'][view] for p in parts])
            require(np.allclose(xyz@np.asarray(matrix).T, uv, rtol=0, atol=1.e-7), 'projection changed')
        coords = np.vstack([p['xyz'] for p in vehicle])
        extents = np.r_[coords.min(axis=0),coords.max(axis=0)]
        require(np.allclose(extents,row['vehicle_bbox_mm'],rtol=0,atol=1e-5)
                and np.allclose(extents[2::3],[-675.,675.],rtol=0,atol=1e-6)
                and np.allclose(np.r_[xyz.min(axis=0),xyz.max(axis=0)],row['overall_bbox_mm'],
                                rtol=0,atol=1e-5),'solid extents')
        steel = knowledge().materials['Q355B']['densityKgPerM3']*1.e-9
        mass = lambda solids: math.fsum(p['volume_mm3'] for p in solids)*steel
        require(abs(row['skeleton_mass_error_kg'])<1e-5
                and abs(row['skeleton_gross_mass_kg']-src['structural_kg'])<1.e-5
                and abs(mass(vehicle[:count])-src['structural_kg'])<1.e-5
                and abs(row['p17_increment_kg']-mass(vehicle[count:]))<1.e-5
                and abs(row['gross_mass_kg']-mass(vehicle))<1.e-5
                and abs(row['gross_minus_centreline_kg']-row['p17_increment_kg'])<1.e-5
                and 0<row['net_mass_kg']<=row['gross_mass_kg'],'structural and tread mass closure')
        for side in ('left','right'):
            steps = [p for p in vehicle[count:] if p['zone']==side]
            t = row['p17'][side]
            require(t['count']==len(steps)>0 and t['t_mm']==4. and t['width_mm']==760.
                    and 240<t['pitch_mm']<=270 and 140<t['rise_mm']<200,'P17 layout')
            for step in steps:
                pts = np.asarray(step['xyz'])
                require(np.allclose(np.ptp(pts,axis=0),[t['pitch_mm'],t['rise_mm']+4.,760.],atol=1e-6)
                        and sum(abs(pts[:,1]-max(pts[:,1]))<1.e-5)==4,'non-horizontal tread')
        def confirm(key, items):
            nearest = min(items,key=lambda p:p['distance_mm'])
            require(row[key]=={k:nearest[k] for k in ('name','distance_mm','points_mm')},key+' mismatch')
            return nearest['distance_mm']
        require(row['solid_format']=='MANIFOLD_SOLID_BREP' and row['faceted_count']==0
                and row['portal_clear_width_checked_mm']==700.
                and abs(row['portal_headroom_mm']-src['layout']['portal_headroom_mm'])<1.e-5
                and row['portal_headroom_mm']>=1800.,'portal geometry')
        for side in ('left','right'):
            tower = [p for p in vehicle if (p['group']=='tower' or p['zone'].startswith('p16_'))
                     and p['zone'].endswith(side)]
            require(row['end_towers'][side]['distance_mm']==min(r['distance_mm'] for r in tower)
                    and row['end_towers'][side]['distance_mm']>=150.,'end tower clearance')
        full = confirm('closest',vehicle)
        confirm('non_pin_closest',[p for p in vehicle if not p['support']])
        free = confirm('non_interface_closest',[p for p in vehicle if not p['interface']])
        crossing = confirm('crossing_closest',[p for p in vehicle if p['group']!='portal_frame'])
        contact = [p['name'] for p in vehicle if p['distance_mm']<1.e-6]
        interface = [p['name'] for p in vehicle if p['interface']]
        below = [p['name'] for p in vehicle if p['distance_mm']<150.]
        require(row['intersection_mm3']==0 and row['pairs_tested']==n*src['reference_count']
                and all(p['intersection_mm3']==0 and p['distance_mm']>=0. for p in vehicle)
                and full==row['min_3d_clearance_mm'] and row['clearance_pass']==(full>=150.)
                and row['crossing_pass'] and min(free,crossing)>=150.
                and contact==row['contacts']==[p['name'] for p in vehicle if p['zone']=='rail_lug']
                and len(contact)==4 and below==row['below_limit'] and interface==row['interface']
                and set(below)<=set(interface)
                and all(p['group']=='portal_frame' for p in vehicle if p['interface']),
                'interference, interface or clearance evidence mismatch')
    return mesh
