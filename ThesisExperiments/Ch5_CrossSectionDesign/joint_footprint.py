"""Isolated 3.5 kN research loads. Do not replace LC7 or claim access certification."""
import hashlib, json, csv, subprocess, math
from pathlib import Path
from dataclasses import asdict
from build_parametric_apdl import archive_completed_results, generate_apdl_macro, stair_mapping, MAPDL_RUNNER, ANSYS_PY
from solver_execution_lock import solver_execution_lock
from llm_closed_loop_engine import RUNS_ROOT
from section_materials import resolve_profile


def run_footprint(p, out, mesh=37.5):
 out=Path(out)
 if out.drive.upper() != "E:" or out.resolve() != out or mesh not in (18.75,37.5):
     raise ValueError("Unsupported work directory or mesh")
 out.mkdir(parents=True,exist_ok=False)
 db=out/"geometry.mac"
 generate_apdl_macro(p,db)
 mapping=stair_mapping(p)
 a,b,_=mapping.p18()
 width18=min(120.,abs(a[0]-b[0])-4)
 if width18 <= 0: raise ValueError("P18 projected width not positive")
 zones=[(11,(mapping.transition_beams()[1][0]+mapping.rungs()[-1][0])/2,675.),
        (16,-5590.+mapping.tower_shift[0],400.),(18,(a[0]+b[0])/2,675.)]
 prefix,marker,_=db.read_text(encoding="ascii").partition("! --- [8]")
 if not marker or prefix.count("DECK_ESIZE = 75.00")!=1:raise ValueError("Unexpected APDL deck")
 prefix=prefix.replace("DECK_ESIZE = 75.00",f"DECK_ESIZE = {mesh:.2f}")
 lines = [prefix,'/SOLU','ANTYPE,STATIC,NEW','NLGEOM,OFF','OUTRES,ALL,ALL','ALLSEL,ALL','FDELE,ALL,ALL','SFEDELE,ALL,ALL,PRES','ACEL,0,GRAV_Y,0','TIME,1','SOLVE']
 for step,(zone,x,z) in enumerate(zones,2):
     width = width18 if zone == 18 else 200.0
     lines += ['ALLSEL,ALL','FDELE,ALL,ALL',f'CMSEL,S,EL_DK_P{zone}',
               f'ESEL,R,CENT,X,{x-135},{x+135}',f'ESEL,R,CENT,Z,{z-135},{z+135}',
               'NSLE,S','*GET,NEC,ELEM,0,COUNT','IE=0','ACOV=0','FCUM,ADD','*DO,KK,1,NEC',
               'IE=ELNEXT(IE)','N1=NELEM(IE,1)','N2=NELEM(IE,2)','N3=NELEM(IE,3)','N4=NELEM(IE,4)',
               'XA=MIN(NX(N1),NX(N2),NX(N3))','XA=MIN(XA,NX(N4))',
               'XB=MAX(NX(N1),NX(N2),NX(N3))','XB=MAX(XB,NX(N4))',
               'ZA=MIN(NZ(N1),NZ(N2),NZ(N3))','ZA=MIN(ZA,NZ(N4))',
               'ZB=MAX(NZ(N1),NZ(N2),NZ(N3))','ZB=MAX(ZB,NZ(N4))',
               f'XL=MAX(XA,{x-width/2})',f'XH=MIN(XB,{x+width/2})',
               f'ZL=MAX(ZA,{z-100})',f'ZH=MIN(ZB,{z+100})',
               'DA=MAX(0,XH-XL)*MAX(0,ZH-ZL)','*IF,DA,GT,0,THEN',
               'ACOV=ACOV+DA','XM=(XL+XH)/2','ZM=(ZL+ZH)/2','*DO,JJ,1,4',
               'NI=NELEM(IE,JJ)','WX=1-ABS(NX(NI)-XM)/(XB-XA)','WZ=1-ABS(NZ(NI)-ZM)/(ZB-ZA)',
               f'FF=-3500*DA*WX*WZ/{width*200}','F,NI,FY,FF','*ENDDO','*ENDIF','*ENDDO',
               'FCUM,REPL','ALLSEL,ALL',f'AREA{zone}=ACOV',f'TIME,{step}','SOLVE']
 lines+=['FINISH','/POST1','FILE,foot,rst','*CFOPEN,zone_results,csv','*VWRITE',"('step,zone,area_mm2,rfy_n,top_mpa,bot_mpa')"]
 for step in range(1,5):
     for zone,x,z in zones:
         lines += [f'SET,{step}','ALLSEL,ALL','NSEL,S,D,UY,0','*GET,NC,NODE,0,COUNT','NI=0','RF=0','*DO,KK,1,NC','NI=NDNEXT(NI)','*GET,RFY,NODE,NI,RF,FY','RF=RF+RFY','*ENDDO','ALLSEL,ALL',
                   f'CMSEL,S,EL_DK_P{zone}','NSLE,S','SHELL,TOP','NSORT,S,EQV,0,1','*GET,ST,SORT,0,MAX','SHELL,BOT','NSORT,S,EQV,0,1','*GET,SB,SORT,0,MAX',f'SID={step}',f'ZID={zone}',f'*VWRITE,SID,ZID,AREA{zone},RF,ST,SB',"(F4.0,',',F4.0,4(',',E19.10))"]
 lines+=['*CFCLOS','*CFOPEN,results_summary,txt','*VWRITE',"('P11, P16 and P18 isolated vertical loads. See zone_results.csv.')",'*CFCLOS','FINISH','/EXIT,NOSAVE']
 macro=out/'foot.mac'
 macro.write_text('\n'.join(lines)+'\n',encoding='ascii')

 with solver_execution_lock(RUNS_ROOT):
     proc=subprocess.run([str(ANSYS_PY),"-B",str(MAPDL_RUNNER),"run",str(macro),"--jobname","foot","--workdir",str(out),"--np","2","--tmp-dir",str(out)],stdin=subprocess.DEVNULL,capture_output=True)
 (out/"solver.log").write_bytes(proc.stdout+proc.stderr)
 text=(out/"foot.out").read_text(errors="replace") if (out/"foot.out").exists() else ""
 if proc.returncode or "*** ERROR ***" in text or not text:
     raise RuntimeError(f"Footprint solve failed: {out}")
 rows=list(csv.DictReader((out/"zone_results.csv").read_text().splitlines()))
 data={(int(float(r["step"])),int(float(r["zone"]))):{k:float(v) for k,v in r.items()} for r in rows}
 if len(rows)!=12 or len(data)!=12:raise ValueError("Unexpected zone data")
 limit=(resolve_profile(p.material_profile)["plate"]["allowableComboAMpa"] if p.material_profile else 239.9)
 if not p.material_profile and p.plate_mat_ratio < 0.5:raise ValueError("Need explicit plate card")
 report=dict(params=asdict(p),mesh_mm=mesh,macro_sha256=hashlib.sha256(macro.read_bytes()).hexdigest(),
             warnings=text.count("*** WARNING ***"),zones={})
 for step,(zone,x,z) in enumerate(zones,2):
     r=data[step,zone]
     peak=max(r["top_mpa"],r["bot_mpa"])
     rf=r["rfy_n"]-data[1,zone]["rfy_n"]
     target=200*(width18 if zone==18 else 200)
     valid=abs(r["area_mm2"]-target)<0.1 and abs(rf-3500)<1 and all(math.isfinite(v) and v>0 for v in (r["bot_mpa"],r["top_mpa"])) and not report["warnings"]
     report["zones"][f"P{zone}"]={**r,"centre_xz_mm":[x,z],"target_area_mm2":target,"delta_reaction_n":rf,
             "peak_mpa":peak,"screen_limit_mpa":limit,"evidence_valid":valid,"pass":valid and peak<=limit,
             "scope":"research_patch_only","report":str(out/"footprint.json")}
 (out/"footprint.json").write_text(json.dumps(report,ensure_ascii=False,indent=1,allow_nan=False),encoding="utf8")
 if "ANSYS RUN COMPLETED" in text:
     archive_completed_results(out, "foot", "footprint")
 return report["zones"]
