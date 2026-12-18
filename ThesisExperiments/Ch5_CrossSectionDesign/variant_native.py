"""Explicit fresh, isolated research runs for the section designer. No result cache."""
from pathlib import Path
import json, os, re, time, hashlib, sys, subprocess
from design_contract import normalize_design, design_bytes, design_hash, joint_acceptance
from adaptive_layout import component_schedule
from build_parametric_apdl import ApdlDesignParams, run_parametric_apdl
from solver_execution_lock import solver_execution_lock

SW = Path(r'E:\SolidWorks_CAD_Workspace')
AA = Path(r'E:\ANSYS_APDL_Workspace')
RUNS = AA/'runs'
MODELS = SW/'models'
EXPORT = SW/'exports/oem_span_v1'

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def fresh_tag():
    return 'BI_'+time.strftime('%Y%m%d_%H%M%S_')+os.urandom(4).hex()

def valid_tag(tag):
    require(re.fullmatch('BI_[A-Za-z0-9_]{2,49}',tag),'需要独立的新算例编号')
    for root in (RUNS,MODELS,EXPORT):
        require((root/tag).resolve().parent==root.resolve(),"目录超出研究范围")
    return tag

def load(path):
    return json.loads(path.read_bytes())

def save(path, value):
    data=json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode()
    with path.open('xb') as handle:
        handle.write(data)

def params_for(d, measured, *, export_figures=False):
    d=normalize_design(d)
    from project_loads import bridge_wind
    b,h,t=d['chord_mm']
    return ApdlDesignParams(n1=d['n1'],n2=d['n2'],inner_delta_mm=d.get('fixed_span',{}).get('inner_delta_mm',0.),
        custom_outer_flat_mm=d.get('custom_outer_flat_mm',0.),
        portal7_offset_mm=d.get('portal7_offset_mm',0.),
        arm_delta_mm=d.get('arm_delta_mm',0.),upper_b=b,upper_h=h,upper_t=t,lower_b=b,lower_h=h,lower_t=t,
        web_t=d['web_mm'],col70_t=d['col70_mm'],material=d['material'],material_profile=d.get('material_profile'),
        wind_q_pa=bridge_wind(d['bridge']),
        live_total_n=d['bridge']['rated_load_kn']*1000,do_modal=1,modal_prestress=1,do_fatigue=1,
        do_png=1 if (measured and export_figures) else 0,measured_web_override=measured)

def solver_environment():
    runtime=AA/'tools/v180_flat_runtime_20261211/ANSYS.exe'
    require(runtime.is_file(),'本机缺少已配置的 MAPDL 运行程序')
    os.environ['ANSYS_MAPDL_EXE']=str(runtime)
    for key in ('TMP','TEMP','ANSYS_SCRATCH'):
        os.environ[key]=str(AA/'tmp')

def solve_fe(d, tag, *, comparison=True, export_figures=False):
    d=normalize_design(d)
    directory=RUNS/valid_tag(tag)
    require(not directory.exists(),'分析目录已存在，不允许覆盖')
    plan=component_schedule(d)
    from design_space_contract import mapping_review
    from design_status import MappingRequired
    mapping = mapping_review(d)
    if not mapping["apdl_geometry_passed"]:
        raise MappingRequired(d, mapping)
    solver_environment()
    directory.mkdir(exist_ok=False)
    (directory/'design.json').write_bytes(design_bytes(d))
    save(directory/'component_schedule.json', plan)
    evidence={}
    with solver_execution_lock(RUNS):
        for calibrated in ((False,True) if comparison else (True,)):
            name='calibrated' if calibrated else 'nominal'
            case=directory/name
            job='bi_'+name
            print('MAPDL',tag,name,d['n1'],d['n2'],d.get('arm_delta_mm',0),d['chord_mm'],d['bridge']['rated_load_kn'],flush=True)
            result=run_parametric_apdl(params_for(d,calibrated,export_figures=export_figures),case,jobname=job)
            outfile=case/(job+'.out')
            require(result.get('ok') and outfile.is_file() and 'ANSYS RUN COMPLETED' in outfile.read_text(encoding='utf8',errors='replace') and not result.get('ansys_errors'),
                    'MAPDL 无完整结束记录，请查看 '+str(case))
            evidence[name]={'status':result['audit']['overall_pass'],'audit':str(case/'apdl_audit.json'),
                            'warnings':result['ansys_warnings'],'macro_sha256':hashlib.sha256((case/(job+'.mac')).read_bytes()).hexdigest(),
                            'out_sha256':hashlib.sha256(outfile.read_bytes()).hexdigest()}
            print(name, evidence[name]['status'], 'warnings',result['ansys_warnings'],str(result['audit'].get('violations',[]))[:300],flush=True)
    if export_figures:
        from section_figures import bind_figures
        bind_figures(result, directory)
    result.update(design_sha256=design_hash(d),design_file=str(directory/'design.json'),source='LIVE_MAPDL',runs=evidence)
    save(directory/'apdl_audit.json',result)
    return result

def model_path(d,tag):
    from design_space_contract import study_native
    from wave2c_native import ROOT
    return (ROOT if study_native(d) else MODELS)/valid_tag(tag)


def bound_model(tag,receipt):
    """Resolve a saved research model without inferring its location from today's routing policy."""
    from wave2c_native import ROOT
    from design_contract import isolated_model
    tag=valid_tag(tag)
    design=Path(receipt["design_file"])
    folder=design.parent
    require(folder in (ROOT/tag,MODELS/tag) and isolated_model(folder)
            and design.name=="design.json" and design.resolve()==design and design.is_file()
            and hashlib.sha256(design.read_bytes()).hexdigest()==receipt["design_sha256"],"Wrong native binding")
    return folder


def attach_native(d,tag):
    d=normalize_design(d)
    directory=RUNS/valid_tag(tag)
    from design_space_contract import study_native
    from design_contract import isolated_model
    managed=study_native(d)
    folder=model_path(d,tag)
    proof=folder/"placement_evidence/cad_audit.json" if managed else EXPORT/(tag+'_audit.json')
    raw=design_bytes(d)
    require((directory/'design.json').read_bytes()==raw and isolated_model(folder),'不同的设计文件')
    require(not (directory/'joint_acceptance.json').exists() and not (directory/'native_joined.json').exists(),
            '已有绑定记录')
    if managed:
        from wave2c_native import saved_trial
        receipt=saved_trial(folder,d)
    else:
        require(not (folder/'design.json').exists(),'已有绑定记录')
    analysis=load(directory/'apdl_audit.json')
    if not managed:
        receipt=load(proof)
    require(analysis.get('design_sha256')==receipt['brep_metrology']['design_sha256']==design_hash(d)
        and receipt['out_folder']==tag and (managed or not receipt.get('design_file')),'原生设计标识不一致')
    save(directory/'native_receipt_original.json',load(proof) if managed else receipt)
    if not managed:
        with (folder/'design.json').open("xb") as out:
            out.write(raw)
    receipt.update(design_sha256=design_hash(d),design_file=str(folder/'design.json'),native_datum_required=True,
                   calibrated_apdl_audit=str(directory/'apdl_audit.json'))
    check=joint_acceptance(d,receipt,analysis)
    receipt['joint_acceptance']=check
    save(directory/'joint_acceptance.json',check)
    save(directory/'native_joined.json',receipt)
    return check

def generate_native(d,tag,*,native_trial=False,save_floating=False):
    """Keep the original joint acceptance path. Trial returns CAD evidence only."""
    if native_trial or save_floating:
        from wave2c_native import ROOT
        from design_space_contract import native_trial as admit
        d = normalize_design(d)
        admit(d["n1"],d["n2"],d.get("arm_delta_mm",0.),d.get("fixed_span",{}).get("inner_delta_mm",0.),
              save_floating=save_floating)
        directory = RUNS/ROOT.name/valid_tag(tag)
        require(directory.resolve()==directory, "Invalid trial directory")
        if not directory.exists():
            directory.mkdir(parents=True)
            with (directory/"design.json").open("xb") as stream:
                stream.write(design_bytes(d))
        require((directory/"design.json").read_bytes()==design_bytes(d), "Expected frozen Wave 2C trial design")
        require(len(tag)<=40 and not (ROOT/tag).exists(),"Choose a fresh CAD trial ID")
        args = [str(SW/".venv/Scripts/python.exe"),"-B","-X","utf8","-u",
                str(Path(__file__).with_name("adaptive_cad.py")),str(directory/"design.json"),tag,"--native-trial"]
        if save_floating:
            args.append("--save-floating")
        with (directory/"cad_build.log").open("xb") as log:
            subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,check=True)
        return load(ROOT/tag/"placement_evidence"/"level1.json")
    from adaptive_layout import cad_blockers
    blockers = cad_blockers(d)
    require(not blockers, str(blockers))
    directory=RUNS/valid_tag(tag)
    require((directory/'design.json').read_bytes()==design_bytes(d),'设计参数已改变')
    require(not model_path(d,tag).exists() and not (MODELS/tag).exists()
            and not (EXPORT/(tag+'_audit.json')).exists(),'禁止覆盖原生模型')
    python=SW/'.venv/Scripts/python.exe'
    # Multiple designers may solve mechanics at once, but no concurrent new SW rebuilds.
    with solver_execution_lock(RUNS/'_bridge_native_serial'), (directory/'cad_build.log').open('xb') as log:
        subprocess.run([str(python),'-B','-X','utf8','-u',str(Path(__file__).with_name('adaptive_cad.py')),str(directory/'design.json'),tag],
                       stdout=log,stderr=subprocess.STDOUT,check=True)
    return attach_native(d,tag)

if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode",choices=["fe","attach","native","trial"])
    cli.add_argument("source")
    cli.add_argument("tag")
    cli.add_argument("--save-floating",action="store_true")
    args=cli.parse_args()
    mode,source,tag=args.mode,args.source,args.tag
    if args.save_floating and mode not in ("native","trial"):
        cli.error("--save-floating is a CAD option")
    d=load(Path(source))
    if mode=='fe':
        solve_fe(d,tag)
    elif mode in ('native','trial'):
        print(generate_native(d,tag,native_trial=mode=='trial',save_floating=args.save_floating))
    elif mode=='attach':
        print(attach_native(d,tag)['status'])
    else:
        raise ValueError('未知执行阶段')
