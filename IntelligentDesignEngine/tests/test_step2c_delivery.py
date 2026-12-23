"""Read-only Step 2C acceptance and negative controls. No native launchers."""
import ast
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from IntelligentDesignEngine import p16_submodel_verify as fe
from IntelligentDesignEngine import run_step2c_demo as demo
from IntelligentDesignEngine import step_generator as cad
from IntelligentDesignEngine._step2c_publication import L1, L4, BOTH, report
from IntelligentDesignEngine.skeleton_model import StructureSkeleton, canonical, digest, strict_loads

DOCS = cad.DOCS
OUTPUT = DOCS/'cad_step'


@lru_cache(None)
def evidence():
    return strict_loads((DOCS/demo.EVIDENCE).read_text('utf8'))


@lru_cache(None)
def inputs():
    return cad.sources()


@lru_cache(None)
def mesh():
    return cad.read_mesh(OUTPUT)


def job(name='fine'):
    return evidence()['p16']['jobs'][name]


def files():
    return evidence()['cad']['files']


class Exchange(unittest.TestCase):
    def test_01_frozen_exports(self):
        models,records = inputs()
        self.assertEqual(records,evidence()['cad']['sources'])
        self.assertEqual(set(models),{'L1_01','L4_01'})
        self.assertEqual(records['L4_01']['case'],'L4_01_V_lock')
        self.assertEqual(models['L4_01'].design['angle_deg'],35.)
        self.assertEqual(models['L4_01'].design['topology'],'K_BRACE')
        self.assertNotEqual(models['L4_01'].layout['left_arm_mm'],models['L4_01'].layout['right_arm_mm'])

    def test_02_foreign_skeleton(self):
        raw = inputs()[0]['L4_01'].to_dict()
        raw['nodes'][0]['x_mm']+=.125
        with self.assertRaisesRegex(ValueError,'digest mismatch'):
            StructureSkeleton.from_dict(raw)

    def test_03_no_production_route(self):
        data = evidence()
        self.assertEqual(data['cloud_calls'],0)
        self.assertEqual(data['storage'],'E_ONLY_NO_SUBMIT')
        self.assertFalse(data['engineering_release'])
        self.assertFalse(data['assessment']['weld_certified'])
        self.assertFalse(data['assessment']['native_solidworks_verified'])
        for f in demo.SCRIPTS:
            src = Path(cad.__file__).with_name(f).read_bytes()
            self.assertEqual(data['source_sha256'][f],hashlib.sha256(src).hexdigest())
            self.assertNotIn(b'--submit',src)

    def test_04_isolated_worker(self):
        worker = cad.WORKER.read_text('utf8')
        self.assertTrue(worker.startswith('# /// script'))
        self.assertIn('cadquery==',worker)
        self.assertIn('cq.importers.importStep',worker)
        for file in set(demo.SCRIPTS)-{cad.WORKER.name}:
            tree = ast.parse(Path(cad.__file__).with_name(file).read_text('utf8'))
            imports = {s.name for t in ast.walk(tree) if isinstance(t,ast.Import) for s in t.names}
            self.assertNotIn('cadquery',imports)
        self.assertEqual(cad.UV,Path(r'E:\python3.12.0\Scripts\uv.exe'))

    def test_05_fresh_paths_only(self):
        for bad in (cad.GLOBAL/'L4_01_V_lock',cad.RUNS/'trial01',Path(r'F:\ANSYS_Archive')/'x'):
            with self.assertRaises(ValueError):
                demo.project_path(bad)
        self.assertEqual(demo.identify(DOCS).parent,cad.RUNS)

    def test_06_ap214_products(self):
        for name,n,groups in ((L4,1267,10),(BOTH,1268,11),(L1,948,10)):
            data = (OUTPUT/name).read_bytes()
            self.assertIn(b'AUTOMOTIVE_DESIGN',data[:1024])
            self.assertIn(b"'),'2;1');\nFILE_NAME(",data[:1024])
            # OCCT uses SHAPE_REPRESENTATION with multiple B-Rep items per
            # compound. Only the single-solid bridge has the specialised type.
            self.assertEqual(data.count(b'= SHAPE_DEFINITION_REPRESENTATION('),groups+1)
            self.assertEqual(data.count(b'= SHAPE_REPRESENTATION(')+
                             data.count(b'= ADVANCED_BREP_SHAPE_REPRESENTATION('),groups+1)
            faces = data.count(b'= ADVANCED_FACE(')
            self.assertGreater(faces,n*5)
            self.assertEqual(data.count(b'= PLANE('),faces)
            self.assertEqual(data.count(b'= FACE_BOUND(')-faces,
                             2*len(inputs()[0][cad.STEPS[name]].members))
            self.assertEqual(data.count(b'NEXT_ASSEMBLY_USAGE_OCCURRENCE'),groups)
            self.assertLessEqual(groups,11)
            self.assertEqual(data.count(b'= PRODUCT('),groups+1)
            self.assertEqual(data.count(b'COLOUR_RGB('),groups-9)
            self.assertEqual(files()[name]['colour_rgb_count'],groups-9)
            self.assertEqual(data.count(b'STYLED_ITEM('),n)
            self.assertEqual(data.count(b'CLOSED_SHELL('),n)
            self.assertEqual(files()[name]['component_count'],groups)
            self.assertEqual(tuple(c['name'] for c in files()[name]['components']),cad.GROUP_NAMES[:groups])
            self.assertEqual(n,{L4:1267,BOTH:1268,L1:948}[name])
            self.assertEqual(files()[name]['xcaf']['free_roots'],1)
            self.assertEqual(files()[name]['xcaf']['visible_components'],groups)
            self.assertEqual(files()[name]['xcaf']['nested_assemblies'],0)
            for i,c in enumerate(files()[name]['components'],1):
                self.assertTrue(c['xcaf_visible'])
                self.assertEqual(c['color'],'#C2CDD8' if i<=10 else '#E8EBEE')
                self.assertEqual(c['xcaf_color'],c['color'])
                self.assertEqual(c['xcaf_bodies'],c['solids'])
                self.assertGreater(c['solids'],0)
            self.assertEqual(data.count(b'MANIFOLD_SOLID_BREP'),n)
            self.assertNotIn(b'FACETED_BREP',data)
            self.assertEqual(files()[name]['valid_count'],n)
            self.assertEqual(files()[name]['solid_count'],n)
            self.assertEqual(files()[name]['sha256'],hashlib.sha256(data).hexdigest())

    def test_monochrome_enforcement(self):
        from copy import deepcopy
        data=(OUTPUT/BOTH).read_bytes()
        parts=mesh()['files'][BOTH]
        for i in (0,4,9,10):
            row=deepcopy(files()[BOTH])
            row['components'][i].update(color='#010101',xcaf_color='#010101')
            with self.assertRaisesRegex(ValueError,'XCAF'):
                cad.check_assembly(data,BOTH,row,parts)
        with self.assertRaisesRegex(ValueError,'sRGB'):
            cad.check_assembly(data.replace(b"COLOUR_RGB('',0.",b"COLOUR_RGB('',0.0",1),
                               BOTH,files()[BOTH],parts)
        with self.assertRaisesRegex(ValueError,'colour entity count'):
            cad.check_assembly(data+b"COLOUR_RGB('',0.,0.,0.)",BOTH,files()[BOTH],parts)

    def test_07_all_member_profiles(self):
        for name in (L4,L1):
            sk = inputs()[0][cad.STEPS[name]]
            parts = mesh()['files'][name]
            for m,p in zip(sk.members,parts):
                self.assertEqual(p['name'],f'M{m.id:04d}_{m.group}')
                a = np.asarray(sk.node(m.ni).xyz)
                u = np.asarray(sk.node(m.nj).xyz)-a
                length = np.linalg.norm(u)
                u /= length
                y = np.cross([0.,0.,1.],u)
                y = y/np.linalg.norm(y) if np.linalg.norm(y)>1.e-8 else np.array([0.,1.,0.])
                rel = np.asarray(p['xyz'])-a
                b,h,t = m.tube
                self.assertTrue(np.allclose(np.sort(rel@u),np.repeat([0.,length],8),atol=1.e-5,rtol=0))
                profile = np.abs(rel@np.vstack((y,np.cross(u,y))).T).round(5)
                self.assertEqual({tuple(c) for c in profile},{(h/2,b/2),(h/2-t,b/2-t)})
                self.assertEqual(len(p['xyz']),16)

    def test_08_plates(self):
        for name in (L4,L1):
            sk = inputs()[0][cad.STEPS[name]]
            parts = [q for q in mesh()['files'][name] if q['group']=='plate']
            for plate,p in zip(sk.plates,parts,strict=True):
                a,b,c,d = [np.asarray(sk.node(i).xyz) for i in plate.corner_node_ids]
                normal = np.cross(b-a,d-a)
                offsets = (np.asarray(p['xyz'])-a)@normal/np.linalg.norm(normal)
                self.assertTrue(np.allclose(sorted(offsets),[-plate.thickness_mm]*4+[0.]*4,atol=1.e-6))
                self.assertAlmostEqual(float(np.mean(offsets)),-plate.thickness_mm/2.,places=6)
                self.assertEqual(p['component'],10)
                if p['zone'].startswith('p16_'):
                    np.testing.assert_allclose(np.ptp(p['xyz'],axis=0),[950.,4.,1350.],rtol=0,atol=1.e-6)
                    self.assertAlmostEqual(max(q[1] for q in p['xyz']),sk.layout['tower_top_mm'],places=5)

    def test_09_assembly_same_vehicle(self):
        a,b = mesh()['files'][L4],mesh()['files'][BOTH]
        self.assertEqual(len(a)+1,len(b))
        self.assertEqual(b[-1]['group'],'bridge')
        self.assertEqual(files()[L4]['geometry_sha256'],files()[BOTH]['geometry_sha256'])
        for i,j in zip(a,b[:-1],strict=True):
            self.assertEqual(i['xyz'],j['xyz'])
            self.assertEqual(i['triangles'],j['triangles'])

    def test_10_bbox_from_import(self):
        for name in cad.STEPS:
            row = files()[name]
            xyz = np.vstack([p['xyz'] for p in mesh()['files'][name]])
            self.assertTrue(np.allclose(np.r_[xyz.min(0),xyz.max(0)],row['overall_bbox_mm'],atol=1e-6,rtol=0))
            self.assertLess(row['max_bbox_error_mm'],1.e-4)
            self.assertTrue(any(abs(i)>1 for i in row['bbox_minus_node_mm']))
            self.assertAlmostEqual(row['reference_z_mm'][1]-row['vehicle_bbox_mm'][5],500.,places=4)

    def test_11_mass_excludes_equipment(self):
        for name,key in cad.STEPS.items():
            row=files()[name]
            src=inputs()[1][key]
            self.assertAlmostEqual(row['skeleton_gross_mass_kg'],src['structural_kg'],places=5)
            self.assertAlmostEqual(row['skeleton_gross_mass_kg']+src['added_kg'],src['total_kg'],places=5)
            steps = [p for p in mesh()['files'][name] if p['group']=='p17']
            extra = sum(p['volume_mm3'] for p in steps)*7.85e-6
            self.assertGreater(extra,0.)
            self.assertAlmostEqual(row['p17_increment_kg'],extra,places=6)
            self.assertAlmostEqual(row['gross_mass_kg']-extra,src['structural_kg'],places=5)
            self.assertGreater(src['added_kg'],0.)
            self.assertGreater(row['overlap_mass_kg'],0.)
            self.assertAlmostEqual(row['net_mass_kg']+row['overlap_mass_kg'],row['gross_mass_kg'],places=6)
            self.assertAlmostEqual(row['overlap_mm3']*7850.e-9,row['overlap_mass_kg'],places=6)

    def test_12_complete_boolean_pairs(self):
        for name in cad.STEPS:
            vehicle = [r for r in mesh()['files'][name] if r['group']!='bridge']
            self.assertEqual(files()[name]['pairs_tested'],len(vehicle))
            self.assertEqual(files()[name]['intersection_mm3'],0.)
            self.assertTrue(all(p['intersection_mm3']==0. for p in vehicle))
            for p in vehicle:
                self.assertAlmostEqual(math.dist(*p['points_mm']),p['distance_mm'],places=5)

    def test_13_contact_is_not_clearance(self):
        verdict=evidence()['assessment']
        self.assertTrue(verdict['zero_interference'])
        self.assertFalse(verdict['full_vehicle_150mm'])
        self.assertTrue(verdict['crossing_150mm'])
        for name in cad.STEPS:
            r=files()[name]
            self.assertEqual(r['min_3d_clearance_mm'],0.)
            self.assertEqual(len(r['contacts']),4)
            self.assertTrue(set(r['below_limit'])<=set(r['interface']))
            self.assertEqual(r['non_pin_closest']['distance_mm'],35.)
            self.assertEqual(r['non_interface_closest']['distance_mm'],153.)
            self.assertTrue(all(v['distance_mm']>=150 for v in r['end_towers'].values()))
            self.assertEqual(r['vehicle_bbox_mm'][2::3],[-675.,675.])
            self.assertEqual(r['portal_headroom_mm'],1807.)
            self.assertEqual(r['portal_clear_width_checked_mm'],700.)
            self.assertTrue(r['crossing_pass'])
            self.assertFalse(r['clearance_pass'])
            self.assertAlmostEqual(r['crossing_closest']['distance_mm'],800. if name==L1 else 164.93349806,places=4)

    def test_14_projections(self):
        for matrix in mesh()['projections'].values():
            m=np.asarray(matrix)
            self.assertTrue(np.allclose(m@m.T,np.eye(2)))
        cad.validate_cad(OUTPUT,evidence()['cad'],inputs()[1])

    def test_15_bad_hash_rejected(self):
        d=dict(evidence()['cad'],mesh_sha256='0'*64)
        with self.assertRaises(ValueError):
            cad.validate_cad(OUTPUT,d,inputs()[1])


    def test_15b_reject_nested_and_renamed_body(self):
        data = (OUTPUT/L4).read_bytes()
        parts = mesh()['files'][L4]
        # Exercise the actual Part 21 parser independently of the file fingerprint.
        for bad in (data.replace(b'NEXT_ASSEMBLY_USAGE_OCCURRENCE',b'BROKEN',1),
                    data.replace(b'01_Upper_Chord',b'01_Unknown',1),
                    data.replace(b"MANIFOLD_SOLID_BREP('M",b"MANIFOLD_SOLID_BREP('W",1)):
            with self.assertRaises(ValueError):
                cad.check_assembly(bad,L4,files()[L4],parts)
        invisible = dict(files()[L4],xcaf=dict(files()[L4]['xcaf'],visible_components=9))
        with self.assertRaises(ValueError):
            cad.check_assembly(data,L4,invisible,parts)

    def test_15c_p17_geometry_and_shoulder_bracing(self):
        for name in (L1,L4):
            parts = mesh()['files'][name]
            brace = [p for p in parts if p['component']==5]
            self.assertEqual(len(brace),8 if name==L1 else 24)
            self.assertTrue(all(p['zone']=='plan_x' if name==L1 else p['group']=='k_brace' for p in brace))
            for side in ('left','right'):
                t = files()[name]['p17'][side]
                steps = [p for p in parts if p['group']=='p17' and p['zone']==side]
                self.assertEqual(len(steps),t['count'])
                for j,p in enumerate(steps):
                    pts=np.asarray(p['xyz'])
                    top=pts[pts[:,1]==pts[:,1].max()]
                    self.assertEqual(len(top),4)
                    self.assertEqual(p['component'],10)
                    self.assertAlmostEqual(top[0,1],-2000+(j+1)*t['rise_mm']+t['t_mm'],places=5)
                    np.testing.assert_allclose(np.ptp(top,axis=0),[t['pitch_mm'],0.,760.],atol=1e-6)

    def test_15d_rail_interface_only(self):
        for name,key in cad.STEPS.items():
            sk = inputs()[0][key]
            half = sk.bridge_section_envelope['rail_gauge_mm']/2.
            for p in mesh()['files'][name]:
                if p['group']=='bridge':
                    continue
                self.assertLessEqual(max(abs(v[2]) for v in p['xyz']),675.00001)
                if p['distance_mm']<150.:
                    self.assertTrue(p['interface'])
                    self.assertEqual(p['component'],6)
                    self.assertTrue(all(abs(abs(v[0])-half)<=75.00001 for v in p['xyz']))
                if p['distance_mm']==0.:
                    self.assertEqual(p['zone'],'rail_lug')


class Submodel(unittest.TestCase):
    def test_16_binary_parent(self):
        sk,src=inputs()
        with fe._lock():
            parent=fe.read_global(sk['L4_01'],src['L4_01'])
        self.assertEqual(parent,evidence()['p16']['global_input'])
        s = sk['L4_01']
        plate, = [p for p in s.plates if p.zone=='p16_right']
        self.assertEqual(parent['node_id'],plate.bearing_node_ids[0])
        self.assertEqual(parent['p16_id'],plate.id)
        self.assertEqual(parent['xyz_mm'],list(s.node(parent['node_id']).xyz))
        self.assertEqual(parent['plate_offset_mm'],[0.,34.,0.])
        self.assertEqual(parent['p16_blank_mm'],[950.,1350.])
        self.assertEqual(len(parent['shell_eids']),4)
        self.assertNotEqual(parent['plate_node_id'],parent['node_id'])
        self.assertEqual(parent['global_rst_sha256'],cad.file_sha(cad.GLOBAL/src['L4_01']['batch']/'static11.rst'))
        self.assertEqual(set(parent['incident_beams']),{'header_I','post_J','diagonal_J','guard_I','longitudinal_I'})
        for key,v in parent['incident_beams'].items():
            self.assertEqual(v['nodes'][1 if key.endswith('_J') else 0],parent['node_id'])
            self.assertEqual(v['zone'],s.members[v['member_id']-1].zone)
        self.assertEqual([parent['cases'][k]['set_id'] for k in fe.LCS],[1,11,4,7,8])
        self.assertEqual(parent['cases']['LC2']['external'][1],-2500.)
        self.assertGreater(parent['cases']['LC2']['post_J'][1],2500.)
        self.assertGreater(abs(parent['cases']['LC5']['post_J'][3]),20000.)

    def test_17_global_equilibrium(self):
        for row in evidence()['p16']['global_input']['cases'].values():
            v=np.sum([row[k] for k in ('post_J','header_I','longitudinal_I','diagonal_J','guard_I',
                                        'plate_at_joint','plate_self_weight','external')],axis=0)
            plate = np.array(row['plate_enf'])
            plate[3:] += np.cross([0.,34.,0.],plate[:3])
            np.testing.assert_allclose(plate,row['plate_at_joint'],rtol=0,atol=1e-8)
            np.testing.assert_allclose(v,row['residual'],atol=1e-8)
            self.assertTrue(fe.small(v,1.e-3,.05))
            self.assertAlmostEqual(fe.nominal(row['smisc_36_to_40']),row['sigma_nom_mpa'],places=8)

    def test_17b_actual_plate_self_weight(self):
        a = evidence()['p16']['global_input']
        area = (30+890/12)*(30+1290/18)/4
        self.assertAlmostEqual(a['tributary_kg'],area*4*7.85e-6,places=7)
        for lc,v in a['cases'].items():
            expect = 0. if lc=='LC5' else -9.80665*a['tributary_kg']
            self.assertAlmostEqual(v['plate_self_weight'][1],expect,places=8)
            if lc=='LC2':
                self.assertFalse(fe.small(np.subtract(v['residual'],v['plate_at_joint'])))

    def test_18_wind_signed(self):
        cases=evidence()['p16']['global_input']['cases']
        self.assertGreater(cases['LC8']['external'][0],0.)
        self.assertEqual(cases['LC8']['external'][0],-cases['LC9']['external'][0])

    def test_19_conservative_load_map(self):
        xyz=np.array([[8.,0.,0.],[-4.,5.,0.],[0.,-8.,0.],[5.,9.,0.]])+[80.,12.,25.]
        force=np.array([100.,-700.,90.,600.,-1200.,200.])
        f=fe.spread(xyz,force,np.array([1.,2.,3.,1.]))
        self.assertTrue(np.allclose(np.sum(f,axis=0),force[:3]))
        self.assertTrue(np.allclose(np.sum(np.cross(xyz,f),axis=0),force[3:]))

    def test_20_reject_mismatched_parent(self):
        case=dict(evidence()['p16']['global_input']['cases']['LC2'])
        case['post_J']=[0.]*6
        with self.assertRaisesRegex(ValueError,'global to local transfer'):
            fe.forces(fe.build_mesh('coarse'),case)

    def test_21_wall_and_plate_topology(self):
        for k in fe.CASES:
            j=job(k)
            for part in ('P16','header_web','longitudinal_web','longitudinal_top','header_top'):
                self.assertGreater(j['mesh']['groups'][part],0)
            self.assertGreater(j['mesh']['rigid_offsets'],0)
            self.assertGreater(j['mesh']['groups']['flange'],0)
            self.assertEqual(j['mesh']['plate_mm'],4.)
            self.assertEqual(j['mesh']['flange_mm'],16. if k.startswith('reinforced') else 8.)
            self.assertLess(j['mesh']['max_aspect'],10.)
            self.assertEqual(j['hotspot']['candidate_count'],84)
            self.assertEqual(j['corner']['candidate_count'],8)

    def test_21b_p16_real_offset_and_two_orthogonal_cuts(self):
        m=fe.build_mesh('coarse')
        self.assertEqual(set(m.ports),{'header','longitudinal','diagonal','guard','plate','external'})
        xyz=m.xyz
        np.testing.assert_allclose(xyz[np.array(m.ports['header'])-1,2],300.)
        np.testing.assert_allclose(xyz[np.array(m.ports['longitudinal'])-1,0],300.)
        self.assertEqual(len(m.ties),len({slave for _,slave in m.ties}))
        for master,slave in m.ties:
            np.testing.assert_allclose(xyz[slave-1]-xyz[master-1],[0.,4.5,0.])
            self.assertIn(fe.HALF,abs(xyz[master-1,[0,2]]))
        skin = [q for _,_,q in m.elements]
        self.assertEqual(len({tuple(sorted(q)) for q in skin}),len(skin))
        p16=xyz[np.array([q for k,_,q in m.elements if k=='P16']).ravel()-1]
        np.testing.assert_allclose(p16.min(axis=0),[-30.,32.,-30.])
        np.testing.assert_allclose(p16.max(axis=0),[300.,32.,300.])

    def test_22_refinement_coordinates(self):
        for k in fe.CASES:
            j=job(k)
            self.assertLessEqual(j['mesh']['max_edge_mm'],20. if k=='coarse' else 8.)
            path=np.array(j['hotspot']['path_xyz_mm'])
            self.assertTrue(np.allclose(np.linalg.norm(path-path[0],axis=1),fe.DISTANCES))
            self.assertAlmostEqual(path[0,1]-path[1,1],.4*fe.WALL)
            self.assertAlmostEqual(path[0,1]-path[3,1],fe.WALL)
        self.assertLess(job('coarse')['mesh']['nodes'],job()['mesh']['nodes'])
        self.assertLess(job()['mesh']['nodes'],job('refined')['mesh']['nodes'])

    def test_23_identical_boundary_and_mesh(self):
        batch=demo.identify(DOCS)
        for k,rib in (('fine','reinforced'),('refined','reinforced_refined')):
            a,b=[(batch/n/'p16.inp').read_text('ascii').splitlines() for n in (k,rib)]
            diff=[(s,t) for s,t in zip(a,b,strict=True) if s!=t]
            self.assertEqual(len(diff),2)
            self.assertIn(('SECDATA,8.0,1,0,5','SECDATA,16.0,1,0,5'),diff)

    def test_24_native_deck(self):
        d=demo.identify(DOCS)
        for k in fe.CASES:
            t=(d/k/'p16.inp').read_text('ascii')
            self.assertNotIn('NSEL,R',t)
            self.assertIn('NSEL,S,LOC,Y,-327.5\nD,ALL,ALL,0\nALLSEL,ALL',t)
            self.assertEqual(t.count('\nSOLVE\n'),5)
            self.assertIn('ET,1,SHELL181',t)
            self.assertIn('SHELL,TOP',t)
            self.assertIn('engineering_release: false',t)

    def test_25_native_receipts(self):
        batch=demo.identify(DOCS)
        hashes=set()
        for k in fe.CASES:
            r=job(k)['receipt']
            rc=dict(r)
            self.assertEqual(rc.pop('receipt_sha256'),digest(rc))
            self.assertEqual(r['exit_code'],0)
            self.assertEqual(r['error_count']+r['warning_count'],0)
            self.assertEqual(r['solver'],'ANSYS 18.0')
            self.assertEqual(r['archive'],'E_ONLY_NO_SUBMIT')
            self.assertEqual(cad.file_sha(batch/k/'p16.rst'),r['rst_sha256'])
            self.assertEqual((batch/k/'receipt.json').read_bytes(),canonical(r).encode())
            hashes.add(r['rst_sha256'])
        self.assertEqual(len(hashes),len(fe.CASES))

    def test_26_offline_corrupt_receipt(self):
        folder=demo.identify(DOCS)/'fine'
        with self.assertRaisesRegex(ValueError,'launcher or regenerated'):
            fe.log_audit(folder,b'not a genuine deck')

    def test_27_reactions_all_cases(self):
        for k in fe.CASES:
            for lc in fe.LCS:
                s=job(k)['fields'][lc]
                self.assertTrue(fe.small(np.add(s['reaction'],s['applied'])))
                self.assertTrue(fe.small(s['deviation_from_parent']))
                self.assertGreater(s['max_usum_mm'],0.)
                self.assertLess(s['max_usum_mm'],3.)
                self.assertGreater(s['p16_vm_mpa'],0.)
                self.assertLessEqual(s['p16_vm_mpa'],s['peak_vm_mpa'])

    def test_28_post1_binary_agree(self):
        for k in fe.CASES:
            self.assertEqual(job(k)['receipt']['probe_count'],200)
            self.assertLess(job(k)['receipt']['probe_max_diff_mpa'],1.e-5)

    def test_29_six_component_vm(self):
        tensor=np.array([[22.,22.,22.,0.,0.,0.],[0.,0.,0.,5.,0.,0.],[1.,0.,0.,0.,0.,0.]])
        np.testing.assert_allclose(fe.field_vm(tensor),[0.,math.sqrt(75.),1.])

    def test_30_signed_extrapolation(self):
        self.assertAlmostEqual(fe.extrapolate(-20.,10.),-40.1)
        for k in fe.CASES:
            for data in job(k)['fields'].values():
                for row in data['toe'].values():
                    sy=row['sy_mpa']
                    self.assertAlmostEqual(1.67*sy[1]-.67*sy[3],row['sigma_hs_mpa'],places=7)

    def test_31_superposition(self):
        for k in fe.CASES:
            f=job(k)['fields']
            for key,t in f['LC1+LC5']['toe'].items():
                combined=sum(f[c]['toe'][key]['sigma_hs_mpa'] for c in ('LC1','LC5'))
                self.assertAlmostEqual(combined,t['sigma_hs_mpa'],places=6)
            self.assertNotIn('LC5',job(k)['hotspot']['signed_hs_mpa'])
            self.assertIn('LC5',job(k)['hotspot']['raw_case_envelope']['signed_hs_mpa'])

    def test_32_fixed_station_cycle(self):
        for k in fe.CASES:
            for section in ('hotspot','corner'):
                h=job(k)[section]
                self.assertEqual(h['signed_hs_mpa'],{lc:job(k)['fields'][lc]['toe'][h['path']]['sigma_hs_mpa']
                                                     for lc in fe.STATES})
                self.assertAlmostEqual(h['max_abs_hs_mpa']/h['sigma_nom_mpa'],h['scf'])
                self.assertAlmostEqual(max(h['signed_hs_mpa'].values())-min(h['signed_hs_mpa'].values()),
                                       h['delta_hs_mpa'])

    def test_33_convergence_and_peak_sensitivity(self):
        c=evidence()['p16']['comparisons']
        self.assertLess(abs(c['coarse_to_fine_pct']['hs_mpa']),2.)
        self.assertLess(abs(c['fine_to_refined_pct']['hs_mpa']),1.)
        self.assertLess(abs(c['plated_refinement_pct']['hs_mpa']),1.)
        self.assertGreater(abs(c['fine_to_refined_pct']['peak_vm_mpa']),10.)
        self.assertTrue(evidence()['p16']['convergence_passed'])
        self.assertLess(abs(c['fine_to_refined_pct']['delta_hs_mpa']),1.)
        self.assertLess(abs(c['plated_refinement_pct']['delta_hs_mpa']),1.)
        self.assertLess(c['reinforcement_refined_pct']['delta_hs_mpa'],-40.)
        self.assertEqual(len({job(k)['hotspot']['path'] for k in fe.CASES}),1)

    def test_34_reinforcement_paired(self):
        for v,w in (('fine','reinforced'),('refined','reinforced_refined')):
            a,b=job(v),job(w)
            self.assertEqual(a['hotspot']['path'],b['hotspot']['path'])
            self.assertGreater(a['hotspot']['delta_hs_mpa'],b['hotspot']['delta_hs_mpa'])
            self.assertLess(a['mesh']['mass_kg'],b['mesh']['mass_kg'])
            self.assertAlmostEqual(b['mesh']['mass_kg']-a['mesh']['mass_kg'],145*145*8*7.85e-6)


class FatigueAndPublication(unittest.TestCase):
    def test_35_k_classes(self):
        for s in (27.,45.):
            self.assertAlmostEqual(fe.gb3811(10.,-10.,s),2*s)
            self.assertAlmostEqual(fe.gb3811(-10.,10.,s),2*s)
            self.assertAlmostEqual(fe.gb3811(-10.,0.,s),2*s)
            self.assertAlmostEqual(fe.gb3811(10.,0.,s),5*s/3)
            self.assertAlmostEqual(fe.gb3811(-10.,-2.,s),2*s*.8/(1-(1-s/(.45*470.))*.2))

    def test_36_reject_invalid_ranges(self):
        with self.assertRaises(ValueError):
            fe.fatigue({'a':1.,'b':1.})
        with self.assertRaises(ValueError):
            fe.gb3811(-10.,18.,45.)
        with self.assertRaises(ValueError):
            fe.z14_life(0.)

    def test_37_z14_life_branches(self):
        self.assertEqual(fe.z14_life(10.),(1.e8,'lower_bound'))
        self.assertAlmostEqual(fe.z14_life(20.)[0],5.e6*(26./20.)**5)
        self.assertEqual(fe.z14_life(20.)[1],'knee_m5_index_only')
        self.assertEqual(fe.z14_life(26.)[0],5.e6)
        self.assertAlmostEqual(fe.z14_life(34.)[0],9.e10/34.**3)

    def test_38_signed_fatigue_values(self):
        for k in fe.CASES:
            h=job(k)['hotspot']
            screen=h['fatigue_screen']
            self.assertEqual(screen['cycles'],2000000)
            self.assertEqual(screen['K3']['life_kind'],'m3_index_only')
            self.assertEqual(screen['K4']['basic_minus_one_mpa'],27.)
            self.assertEqual(screen['Z14']['allowable_range_mpa'],36.)
            for detail in ('K3','K4','Z14'):
                row=screen[detail]
                self.assertAlmostEqual(row['allowable_range_mpa']/h['delta_hs_mpa'],row['safety_factor'])
                self.assertAlmostEqual(row['margin_pct'],(row['safety_factor']-1)*100)
        self.assertTrue(job('fine')['corner']['fatigue_screen']['Z14']['within_reference'])
        self.assertLess(job('fine')['corner']['fatigue_screen']['Z14']['safety_factor'],
                        job('reinforced')['corner']['fatigue_screen']['Z14']['safety_factor'])
        self.assertTrue(job('reinforced')['corner']['fatigue_screen']['Z14']['within_reference'])

    def test_39_no_double_counting_claim(self):
        data=evidence()['p16']
        self.assertEqual(fe.nominal_fatigue(data['global_input']),data['nominal_fatigue'])
        self.assertLess(data['nominal_fatigue']['largest_delta_mpa'],14.)
        self.assertFalse(data['fatigue_assumptions']['formal_weld_certification'])
        self.assertFalse(data['jobs']['fine']['hotspot']['fatigue_screen']['engineering_release'])
        self.assertGreater(data['nominal_fatigue']['minimum_factor']['Z14'],3.)

    def test_40_no_release_at_any_level(self):
        def check(d):
            if isinstance(d,dict):
                if 'engineering_release' in d:
                    self.assertIs(d['engineering_release'],False)
                for val in d.values():
                    check(val)
            if isinstance(d,list):
                for val in d:
                    check(val)
        check(evidence())

    def test_41_figure_editable(self):
        root=ET.parse(DOCS/(demo.FIG+'.svg')).getroot()
        self.assertGreater(len(root.findall('.//{*}text')),80)
        self.assertFalse(root.findall('.//{*}image'))
        self.assertGreater(len(root.findall('.//{*}path')),5000)
        for key in ('panel_a','panel_b','panel_c','panel_d','isometric_vehicle',
                    'isometric_reference','front_vehicle','front_reference','tower_vehicle','portal_vehicle'):
            self.assertIsNotNone(root.find(f".//*[@id='{key}']"))
        for view in ('front','isometric','tower','portal'):
            vehicle=root.find(f".//*[@id='{view}_vehicle']")
            styles={p.get('style','') for p in vehicle.findall('.//{*}path')}
            width='0.14' if view in ('front','isometric') else '0.24'
            self.assertTrue(any('stroke: #1e252c' in s and 'stroke-width: '+width in s for s in styles))
            for fill in ('#6a747e','#d4e0ec'):
                self.assertTrue(any('fill: '+fill in s for s in styles))
        with Image.open(DOCS/(demo.FIG+'.png')) as image:
            self.assertGreater(image.width,3000)
            self.assertLess(abs(image.info['dpi'][0]-300),.01)
            self.assertIn('engineering_release: false',image.info['Description'])
            image.verify()

    def test_42_report_and_document_hashes(self):
        r=(DOCS/demo.REPORT).read_bytes()
        self.assertEqual((DOCS/demo.EVIDENCE).read_bytes(),demo.encode(evidence()))
        for f,sha in evidence()['artifact_sha256'].items():
            self.assertEqual(cad.file_sha(DOCS/f),sha)
        for label in ('3.3.2','6.2.1','全车最小距离为 0','吊挂接口','未收敛','SolidWorks 2018','P17','XCAF','工程放行','SHELL181','0.4t','Z14','K4'):
            self.assertIn(label,r.decode('utf8'))

    def test_43_offline_reconstruction(self):
        with patch.object(demo,'generate',side_effect=AssertionError('UV in offline')), \
             patch.object(fe,'launch',side_effect=AssertionError('solver in offline')), \
             patch.object(demo,'publish',side_effect=AssertionError('offline output write')):
            data,artifacts=demo.build(demo.identify(DOCS),live=False)
        self.assertEqual(artifacts[demo.REPORT],report(data))
        demo.verify_artifacts(DOCS,artifacts)

    def test_cad_refresh_retains_solver_evidence(self):
        data=evidence()
        if data['cad_only_refresh']:
            b=demo.identify(DOCS)
            self.assertNotEqual(b,demo.publication_path(DOCS))
            demo.verify_refresh(b,data['cad'],data['p16'])
            with self.assertRaisesRegex(ValueError,'sealed P16'):
                demo.verify_refresh(b,data['cad'],{})
        svg=(DOCS/(demo.FIG+'.svg')).read_text('utf8')
        for item in ('正视　中跨 K 撑与斜臂踏步','轴测　浅灰为桥梁包络','四柱塔与 P16','门架端视',
                     'fill: #e8ebee','stroke: #c8d0d8'):
            self.assertIn(item,svg)
        self.assertNotIn('橙色 K 撑',svg)

    def test_44_artifact_tamper(self):
        with self.assertRaisesRegex(ValueError,'offline comparison failed'):
            demo.verify_artifacts(DOCS,{demo.REPORT:b'unverified'})


if __name__=='__main__':
    unittest.main()
