"""P1-A and P1-B acceptance. FD probes rebuild graphs from independent specs."""
from dataclasses import replace
import math
import time
import unittest

import numpy as np
from IntelligentDesignEngine.deep_span import (
    CANONICAL_P1_CASES, DeepSpanSpec, Profile, LoadCase,
    build_graph, evaluate, validate_structural_graph, inventory,
    properties, buckling_phi, local_stability, RESPONSES)
from IntelligentDesignEngine.section_geometry_parser import parse_section,Contour,box_section


def perturb(g,key,value):
    s = g.spec
    if key=="plate_mm":
        return replace(s,plate_mm=value)
    group,dim = key.rsplit(".",1)
    if group=="depth":
        h = s.depth_profile_mm
        if isinstance(h,dict):
            h = dict(h,**{dim:value})
        elif isinstance(h,(list,tuple)):
            h = [(x,value if i==int(dim) else y) for i,(x,y) in enumerate(h)]
        else:
            h = value
        return replace(s,depth_profile_mm=h)
    p = next(m.profile for m in g.members if m.design_key==group)
    new = replace(p,**{dim:value})
    if group.startswith("stay."):
        stays = list(s.stays)
        idx = int(group.split(".")[1])
        stays[idx] = dict(stays[idx],profile=new)
        return replace(s,stays=tuple(stays))
    return replace(s,sections={**s.sections,group:new})


def finite_differences(g,r):
    sens = r.sensitivity
    fd = []
    for key,v in zip(sens.parameters,sens.values):
        step = v*1.e-6
        def probe(x):
            other = build_graph(g.bridge,perturb(g,key,x))
            return evaluate(other,sensitivities=False).responses
        fd.append((probe(v+step)-probe(v-step))/(2*step))
    return np.array(fd).T



def double_box():
    def box(label,x):
        return dict(id=label,vertices=[(x-1800,0),(x+1800,0),(x+5000,3500),(x-5000,3500)],
                    zones=["soffit","web","skip","web"])
    b = parse_section(dict(soffit_y=0,rail_mid_x=0,kind="double_box",rail_gauge_mm=12000,
                           walkway_to_soffit_mm=2400,contours=[box("L",-6000),box("R",6000)],obstacles=[]))
    s = DeepSpanSpec(rail_positions_mm=(-7200.,-4800.,4800.,7200.),wheel_count=8,
                     depth_profile_mm=((0.,1500.),(.5,1650.),(1.,1550.)),
                     portal_style="portal_knees",horizontal_bracing="k_plan",
                     segment_topology={"left_arm":(4,"k_brace"),"mid":(6,"x_brace")},
                     end_towers={"left":"none"},sections={"mid.upper_chord":Profile("I",100,150,tw=8,tf=10)},
                     counterweights=({"mass_kg":55,"x_mm":130.},))
    return b,s


class Sections(unittest.TestCase):
    def test_properties_and_derivatives(self):
        for p in (Profile("RHS",100,160,6),Profile("CHS",d=108,t=6),
                  Profile("I",100,160,tw=6,tf=8),Profile("CSOLID",d=32),
                  Profile("BOX",100,160,tw=6,tf=8)):
            q = properties(p)
            if p.d:
                inner = p.d-2*p.t if p.t else 0
                area = math.pi*(p.d**2-inner**2)/4
                iy = iz = math.pi*(p.d**4-inner**4)/64
                j = iy+iz
                self.assertEqual(q.wind_cx,.75)
            else:
                b,h,w,f = p.b,p.h,p.t or p.tw,p.t or p.tf
                web = h-2*f
                area = 2*b*f
                iy = f*b**3/6
                iz = b*f**3/6+2*b*f*((h-f)/2)**2
                for offset in ([0] if p.family=="I" else [-(b-w)/2,(b-w)/2]):
                    area += w*web
                    iy += web*w**3/12+w*web*offset**2
                    iz += w*web**3/12
                j = ((2*b*f**3+web*w**3)/3 if p.family=="I" else
                     4*((h-f)*(b-w))**2/(2*(h-f)/w+2*(b-w)/f))
                self.assertEqual(q.wind_cx,1.30)
            np.testing.assert_allclose([q.area,q.iy,q.iz,q.j_torsion],[area,iy,iz,j],rtol=1.e-13)
            np.testing.assert_allclose([q.wy,q.wz,q.ry,q.rz],[2*iy/(p.d or p.b),2*iz/(p.d or p.h),
                                       math.sqrt(iy/area),math.sqrt(iz/area)])
            self.assertTrue(0<q.shear_ky<=1 and 0<q.shear_kz<=1)
            for i,dim in enumerate(p.dimensions):
                step = getattr(p,dim)*1.e-6
                def at(delta):
                    other = properties(replace(p,**{dim:getattr(p,dim)+delta}))
                    return np.array([other.area,other.iy,other.iz,other.j_torsion])
                fd = (at(step)-at(-step))/(2*step)
                np.testing.assert_allclose(fd,q.gradient[:4,i],rtol=1.e-7,atol=1.e-7)

    def test_stability(self):
        samples = [Profile("RHS",100,100,5),Profile("CHS",d=90,t=4),
                   Profile("BOX",200,220,tw=9,tf=10),Profile("I",100,150,tw=8,tf=10)]
        for p in samples:
            self.assertTrue(local_stability(p,355)["passed"])
            phi = [buckling_phi(p,t,206000,355) for t in (0,30,100,200,400)]
            self.assertTrue(phi[0]==1 and min(phi)>0 and np.all(np.diff(phi)<0))
        for p in (Profile("RHS",300,100,3),Profile("CHS",d=300,t=3),
                  Profile("BOX",100,500,tw=4,tf=6),Profile("BOX",500,100,tw=8,tf=5),
                  Profile("I",300,300,tw=4,tf=5)):
            self.assertFalse(local_stability(p,355)["passed"])
        with self.assertRaises(ValueError):
            Profile("CHS",d=30,t=16)


class GraphTests(unittest.TestCase):
    def test_span_bounds_and_explicit_splice(self):
        for width in (12000,48000):
            b = box_section(deck_total_width_mm=width,bottom_width_mm=6000,girder_height_mm=2800,
                            rail_gauge_mm=4200,walkway_to_soffit_mm=2100,obstacle_height_mm=0)
            s = DeepSpanSpec()
            g = build_graph(b,s)
            self.assertTrue(validate_structural_graph(g,b)["valid"])
            self.assertGreater(evaluate(g).f1_hz,0.)
        b,s = CANONICAL_P1_CASES["DS_16_MOTHER"]
        self.assertEqual(len(build_graph(b,s).layout.stations),19)
        spec = replace(s,splice_joints=({"x_mm":0.,"alpha_j":.6,"length_mm":240.},))
        g = build_graph(b,spec)
        self.assertAlmostEqual(sum(g.length(m) for m in g.members if m.alpha_j==.6),4*240)
        self.assertTrue(validate_structural_graph(g,b)["valid"])

    def test_open_layout(self):
        b,s = double_box()
        g = build_graph(b,s)
        self.assertEqual(g.sha256,build_graph(b,s).sha256)
        self.assertNotEqual(g.sha256,build_graph(b,replace(s,car_width_mm=2400)).sha256)
        self.assertFalse(g.to_dict()["engineering_release"])
        self.assertEqual(len(g.supports),8)
        self.assertGreater(validate_structural_graph(g,b)["min_scaled_pivot"],0)
        r = evaluate(g)
        self.assertEqual(sum(c.name.startswith("SETTLE") for c in r.cases),14)
        self.assertIn("mid.upper_chord.tw",r.sensitivity.parameters)
        self.assertIn("depth.1",r.sensitivity.parameters)
        self.assertAlmostEqual(dict(r.takeoff.groups)["counterweights"],55)
        with self.assertRaises(ValueError):
            build_graph(b,replace(s,rail_positions_mm=(-6000,0,6000)))

    def test_missing_web_and_rank(self):
        b,s = CANONICAL_P1_CASES["DS_16_MOTHER"]
        g = build_graph(b,s)
        web = next(m for m in g.members if m.group=="diag_web")
        with self.assertRaisesRegex(ValueError,"missing web"):
            validate_structural_graph(replace(g,members=tuple(m for m in g.members if m!=web)),b)
        with self.assertRaisesRegex(ValueError,"stiffness|mechanism"):
            validate_structural_graph(replace(g,supports=tuple(
                replace(v,restraints=("UY",)) for v in g.supports)),b)
        with self.assertRaisesRegex(ValueError,"duplicate"):
            validate_structural_graph(replace(g,members=g.members+(web,)),b)
        with self.assertRaises(ValueError):
            build_graph(b,replace(s,splice_joints=()))
        with self.assertRaises(ValueError):
            build_graph(b,replace(s,splice_joints=({"x_mm":0.,"alpha_j":.35},)))

    def test_clearance_and_interfaces(self):
        b,s = CANONICAL_P1_CASES["DS_32_STAYED_VAR"]
        g = build_graph(b,s)
        stay = next(m for m in g.members if m.group=="stay")
        a = g.node(stay.ni)
        nodes = tuple(replace(n,y_mm=200.) if n.id==a.id else n for n in g.nodes)
        with self.assertRaisesRegex(ValueError,"bridge"):
            validate_structural_graph(replace(g,nodes=nodes),b)
        # Reroute only the tie to the opposite side's floor. Keep both
        # portal posts in their original positions, clear of the soffit.
        target = g.layout.floor[g.layout.stations.index(g.node(stay.nj).x_mm)][1]
        crossed = tuple(replace(m,nj=target) if m==stay else m for m in g.members)
        with self.assertRaisesRegex(ValueError,"passage"):
            validate_structural_graph(replace(g,members=crossed),b)
        # Small obstruction on a sloping stay, away from both endpoints.
        x,y,_ = (np.array(a.xyz)+g.node(stay.nj).xyz)/2
        obstruction = Contour("pipe",((x-5,y-5),(x+5,y-5),(x+5,y+5),(x-5,y+5)),("",)*4)
        with self.assertRaisesRegex(ValueError,"bridge"):
            validate_structural_graph(g,replace(b,obstacles=(obstruction,)))
        joints = tuple(replace(j,kind="weld") if j.kind=="bolted_insulated" else j for j in g.joints)
        with self.assertRaisesRegex(ValueError,"bolted_insulated"):
            validate_structural_graph(replace(g,joints=joints),b)
        b,s = CANONICAL_P1_CASES["DS_36_BOX_TRUSS"]
        g = build_graph(b,s)
        with self.assertRaisesRegex(ValueError,"end_diaphragm"):
            validate_structural_graph(replace(g,joints=tuple(j for j in g.joints if j.kind!="end_diaphragm")),b)

    def test_cost_and_dfm(self):
        b,s = CANONICAL_P1_CASES["DS_16_MOTHER"]
        baseline = inventory(build_graph(b,s))
        for other in (replace(s,rail_positions_mm=(-2100.,0.,2100.),wheel_count=6),
                      replace(s,sections={"mid.upper_chord":Profile("BOX",100,150,tw=6,tf=8)})):
            alt = inventory(build_graph(b,other))
            self.assertGreater(alt.cost_rmb,baseline.cost_rmb)
            self.assertGreater(alt.dfm,baseline.dfm)
        grid = inventory(build_graph(b,replace(s,deck_type="steel_grating")))
        self.assertLess(grid.mass_kg,baseline.mass_kg)
        self.assertAlmostEqual(grid.plate_drag.sum()/baseline.plate_drag.sum(),.3)
        self.assertGreater(dict(baseline.groups)["splice"],0.)


class Mechanics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graphs = {k:build_graph(b,s) for k,(b,s) in CANONICAL_P1_CASES.items()}
        cls.results = {k:evaluate(g) for k,g in cls.graphs.items()}

    def test_mechanics_and_load_contract(self):
        for name,g in self.graphs.items():
            with self.subTest(case=name):
                r = self.results[name]
                report = validate_structural_graph(g,g.bridge)
                self.assertTrue(report["valid"])
                self.assertGreaterEqual(report["clearance_mm"],150)
                self.assertEqual([c.name for c in r.cases[:11]],[f"LC{i}" for i in range(1,12)])
                self.assertAlmostEqual(r.cases[9].slope_rad,math.atan(.02))
                self.assertAlmostEqual(r.cases[11].slope_rad,math.atan(.03))
                self.assertAlmostEqual(r.cases[4].forces.reshape(-1,6)[:,1].sum(),-500*g.spec.rated_payload_kn)
                self.assertAlmostEqual(sum(dict(r.takeoff.groups).values()),r.takeoff.mass_kg)
                self.assertLess(abs(r.residuals[:3]).max(),1.e-4)
                self.assertLess(abs(r.residuals[3:]).max(),1.e-2)
                self.assertEqual(len(r.frequencies),6)
                self.assertTrue(np.all(np.diff(r.frequencies)>0) and r.f1_hz>0)
                self.assertTrue(set(r.classification)<={"lateral","vertical","torsion"})
                np.testing.assert_allclose(r.modes.T@(r.mass_diagonal[:,None]*r.modes),np.eye(6),atol=1.e-8)
                self.assertTrue((r.participation.sum(axis=0)<=1+1.e-10).all())
                np.testing.assert_allclose(r.sene_shares.sum(axis=0),1.,atol=1.e-10)
                self.assertGreater(r.diagnostics["peak_vertical_m_s2"],0)
                self.assertGreater(r.diagnostics["peak_lateral_m_s2"],0)
                self.assertGreater(r.diagnostics["min_contact_n"],0)
                self.assertGreater(r.diagnostics["kq"],1.5)
                self.assertGreater(r.diagnostics["adhesion_reserve_n"],0)
                if r.f1_hz<1.5:
                    self.assertEqual(r.diagnostics["avoidance_modes"],tuple(i+1 for i,hz in
                        enumerate(r.frequencies) if 1.5<=hz<=3 and max(r.participation[i])>=.10))
                self.assertLess(r.diagnostics["max_local_ratio"],1.)
                self.assertLess(r.diagnostics["max_compression_ratio"],1.)
                self.assertLess(r.diagnostics["wheel_ratio"],1.)
                self.assertFalse(r.engineering_release)
                self.assertTrue(r.sensitivity.conflicts["conflict_pairs"])
                self.assertTrue(r.sensitivity.conflicts["win_win"])
                self.assertTrue(r.sensitivity.conflicts["hz_per_kg"])
                self.assertTrue(any(.35<m.alpha_j<1 for m in g.members))
                cuts = [g.layout.stations[0],*[x for x,l,a in g.layout.splices],g.layout.stations[-1]]
                self.assertLessEqual(max(np.diff(cuts)),12500.)
                print(name,"diagnostics",len(r.cases),r.responses, r.diagnostics,
                      "residual",abs(r.residuals[:3]).max(),abs(r.residuals[3:]).max(),flush=True)

    def test_slack_and_rigid_strut(self):
        g = self.graphs["DS_32_STAYED_VAR"]
        f = np.zeros(6*len(g.nodes))
        ids = [m.id-1 for m in g.members if m.mode=="tension_only"]
        for i in ids:
            f[(g.members[i].nj-1)*6+1] = 50000
        uplift = LoadCase("UP",f,np.zeros_like(f))
        r = evaluate(g,[uplift])
        self.assertTrue((r.axial[ids,0]>0).all())
        self.assertTrue((r.axial[ids]>=0).all())
        self.assertFalse(r.active[ids,-1].any())
        self.assertTrue((r.axial[ids,-1]==0.).all())
        self.assertLess(abs(r.residuals[3:,-1]).max(),.01)
        spec = replace(g.spec,stays=tuple(dict(q,mode="rigid_strut") for q in g.spec.stays))
        rigid = evaluate(build_graph(g.bridge,spec),[uplift])
        self.assertTrue((rigid.axial[ids,-1]<0).all())
        self.assertGreater(np.linalg.norm(r.displacement[:,-1]-rigid.displacement[:,-1]),.1)

    def test_moving_load_and_settlement(self):
        key = "DS_44_MULTIRAIL"
        g,r = self.graphs[key],self.results[key]
        names = [c.name for c in r.cases]
        self.assertEqual(sum(n.startswith("SETTLE_") for n in names),6)
        for tag in ("SPAN_1","SPAN_2","CHECKER_0","CHECKER_1","ADJACENT_1"):
            self.assertIn(tag,names)
        a,b = names.index("SPAN_1"),names.index("SPAN_2")
        self.assertGreater(np.linalg.norm(r.reactions[:,a]-r.reactions[:,b]),1000.)
        i,j,k = map(names.index,("SETTLE_+-+","SETTLE_-+-","ADJACENT_1"))
        for p in g.supports:
            d = (p.node_id-1)*6+1
            self.assertEqual(r.displacement[d,i],4 if p.rail!=1 else -4)
            self.assertEqual(r.displacement[d,j],-r.displacement[d,i])
        np.testing.assert_allclose((r.reactions[:,i]+r.reactions[:,j])/2,r.reactions[:,k],atol=1.e-5)
        self.assertGreater(abs(r.reactions[:,i]-r.reactions[:,k]).max(),1000.)
        self.assertGreater(abs(r.end_forces[:,3:6,i]-r.end_forces[:,3:6,k]).max(),1.e5)

    def test_analytical_sensitivities(self):
        for name,g in self.graphs.items():
            with self.subTest(case=name):
                r = self.results[name]
                sens = r.sensitivity
                np.testing.assert_allclose(sens.stiffness_term+sens.mass_term,sens.total[:6])
                fd = finite_differences(g,r)
                # Dimensionless absolute floor only for |d ln q / d ln p| < 1e-4.
                # The corresponding absolute elasticity tolerance is 1e-9.
                scale = sens.values/r.responses[:,None]
                error = abs(sens.total-fd)*scale/np.maximum(abs(fd)*scale,1.e-4)
                maxima = error.max(axis=1)
                print("FD",name,len(sens.parameters),*(f"{v:.9e}" for v in maxima),flush=True)
                i,j = np.unravel_index(error.argmax(),error.shape)
                self.assertLess(error.max(),1.e-5,(RESPONSES[i],sens.parameters[j],fd[i,j],sens.total[i,j]))

    def test_speed(self):
        times = []
        for name,g in self.graphs.items():
            start = time.perf_counter()
            for _ in range(8):
                evaluate(g)
            ms = (time.perf_counter()-start)*1000/8
            print("MS",name,f"{ms:.3f}",flush=True)
            times.append(ms)
        print("MS mean",f"{np.mean(times):.3f}")
        self.assertLessEqual(np.mean(times),80.)
        self.assertLessEqual(max(times[:3]),80.)


class NativeVerification(unittest.TestCase):
    def test_native_section_axis_and_radius(self):
        from IntelligentDesignEngine.deep_span.ansys_compiler import section
        for p,kind,data in (
            (Profile("BOX",120,220,tw=6,tf=10),"HREC",(220,120,10,10,6,6)),
            (Profile("RHS",80,110,5),"HREC",(110,80,5,5,5,5)),
            (Profile("CHS",d=90,t=4),"CTUBE",(41,45,48)),
            (Profile("CSOLID",d=32),"CSOLID",(16,48,4)),
            (Profile("I",100,180,tw=6,tf=10),"I",(100,100,180,10,10,6))):
            self.assertEqual(section(p),(kind,data))

    def test_deck_materials_and_active_sets(self):
        from IntelligentDesignEngine.deep_span.ansys_compiler import apdl,groups,mesh,added,_bearings
        for case,(b,s) in CANONICAL_P1_CASES.items():
            g = build_graph(b,s)
            r = evaluate(g)
            deck = apdl(g,r).decode("ascii")
            for line in ("KEYOPT,1,3,2","KEYOPT,2,3,2","KEYOPT,3,3,2","SECOFFSET,TOP",
                         "MODOPT,LANB,6","BUCOPT,LANB,4","ETABLE,estore,SENE"):
                self.assertIn(line,deck)
            self.assertNotIn("ACEL,",deck)
            for slack,indices in groups(r):
                _,active,sections,mats,_ = mesh(g,r.takeoff,slack)
                self.assertTrue(any(alpha==.75 for _,alpha,_ in mats))
                self.assertEqual(set(active),set(np.flatnonzero(r.active[:,indices[0]])))
                if s.deck_type=="steel_grating":
                    self.assertIn(("Q355B",.28,.78),mats)
                if slack:
                    self.assertEqual([r.cases[j].name for j in indices],["LC5"])
                    lost = sum(r.takeoff.kg[i] for i in slack)
                    self.assertAlmostEqual(sum(dict(added(g,r.takeoff,slack)).values())-
                                           sum(dict(added(g,r.takeoff,())).values()),lost)
            if len(g.layout.rail_positions_mm)>=3:
                for node in _bearings(g).values():
                    for val in (-4.,4.):
                        self.assertIn(f"D,{node},UY,{val:.14E}",deck)
                self.assertIn("DDELE,ALL,ALL",deck)

    def test_offline_native_and_cad_replay(self):
        from unittest.mock import patch
        from IntelligentDesignEngine.deep_span import run_p1_verify as verify
        from IntelligentDesignEngine.deep_span import ansys_compiler as compiler
        from IntelligentDesignEngine.deep_span.step_exporter import check_step,step_name,UV
        from PIL import Image
        import subprocess
        original = subprocess.run
        def offline(cmd,*args,**kwargs):
            self.assertNotIn(str(cmd[0]),(str(UV),str(compiler.fem.EXE)))
            return original(cmd,*args,**kwargs)
        with patch("subprocess.run",side_effect=offline):
            result = verify.campaign(False)
        self.assertEqual((result["status"],result["pending"],result["cases"]),("PASS",0,5))
        evidence = compiler.read(verify.EVIDENCE)
        for record in evidence["cases"]:
            name = record["case"]
            g = build_graph(*CANONICAL_P1_CASES[name])
            cad = record["cad"]
            path = verify.DOCS/"cad_step"/step_name(name)
            self.assertEqual(cad["common_mm3"],0.)
            self.assertTrue(all(f["readback"] for f in record["archive"]["files"]))
            self.assertEqual(len(record["anchor"]["ansys"]["lambda_cr"]),4)
            self.assertGreaterEqual(record["anchor"]["ansys"]["lambda_cr_1"],4.)
            self.assertLess(record["max_sene_relative_l1"],1.e-12)
            self.assertEqual(len(record["participation"]),6)
            for alteration in (dict(common_mm3=.1),dict(step_sha256="0"*64),
                               dict(min_clearance_mm=149.),dict(engineering_release=True)):
                with self.assertRaises(ValueError):
                    check_step(path,g,dict(cad,**alteration))
        for name in verify.FIGS:
            with Image.open(verify.DOCS/(name+".png")) as image:
                self.assertEqual(image.size,(2580,1800))
                self.assertAlmostEqual(image.info["dpi"][0],300,places=1)
        self.assertNotIn(":\\",verify.REPORT.read_text(encoding="utf8"))


if __name__=="__main__":
    unittest.main()

