#!/usr/bin/env python3
"""Revalidate the two original-drawing cases. Never invokes CAD, CAE or LLM APIs."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from v2_2.original_geometry import (VERSION, SOURCE_DIR, STAGE1, build_cases,
                                  digest, load_original_bundle, sha, verify_case)


def save(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")


def run(output):
    if output.exists():
        raise FileExistsError("Refusing to overwrite output: " + str(output))
    t0=time.perf_counter()
    bundle=load_original_bundle()
    original_hashes=bundle["source_hashes"]
    # Protect old source, results and all previously frozen implementation files.
    sealed=json.loads((ROOT/'system_v2_freeze_manifest.json').read_text(encoding='utf-8'))
    protected={str(p):sha(p) for p in ROOT.glob('*') if p.is_file() and p.suffix in ('.py','.json','.md','.csv','.png')}
    for folder in (ROOT/'v2_1',ROOT/'v2_2'):
        for p in folder.iterdir():
            if p.is_file():protected[str(p)]=sha(p)
    for p,h in sealed['files_sha256'].items():
        if sha(p)!=h:raise ValueError('Frozen v2 seal mismatch: '+p)
    bridge=bundle['bridge']; bridge_hash=digest(bridge)
    positive,negative=build_cases(bundle)
    results=[verify_case(bridge,positive),verify_case(bridge,negative)]
    if any(r['bridge_sha256']!=bridge_hash for r in results):
        raise AssertionError('Cases do not share one exact bridge geometry')
    # Coordinate round trip is tested on every original source endpoint.
    raw=json.loads((SOURCE_DIR/'oem_overlay_source_geometry.json').read_text(encoding='utf-8'))
    cx=bridge['coordinate_system']['center_drawing_x_mm'];fy=bridge['coordinate_system']['floor_drawing_y_mm']
    roundtrip=max(abs(original[j]-(local[j]+(cx if j==0 else fy)))
                  for a,b in zip(raw['bridge_segments'],bridge['segments'])
                  for original,local in zip(a['segment'],b['points_mm']) for j in (0,1))
    if roundtrip>1e-7:raise AssertionError('Original coordinate round trip drift')
    # Retain a quantitative comparison with the historical approximate web.
    web=next(p for p in bridge['identified_material_regions'] if p['region']=='web' and p['side']==1)
    a,b=web['outer']['points_mm'];s=7300.
    actual_y=a[1]+(s-a[0])*(b[1]-a[1])/(b[0]-a[0])
    legacy_proxy_y=2027.2+4500-1500
    comparison={'s_mm':s,'original_web_y_mm':actual_y,'legacy_v2_web_y_mm':legacy_proxy_y,
                'legacy_proxy_minus_original_mm':legacy_proxy_y-actual_y,
                'new_adapter_source_line_residual_mm':0.0,
                'legacy_rail_top_y_mm':2027.2,'original_rail_top_y_mm':bridge['tracks'][0]['bounds_mm'][3],
                'legacy_rail_top_error_mm':2027.2-bridge['tracks'][0]['bounds_mm'][3]}
    hashes_after={p:sha(p) for p in {**original_hashes,**protected}}
    before={**original_hashes,**protected}
    if hashes_after!=before:raise AssertionError('A protected source changed')
    output.mkdir(parents=True,exist_ok=False)
    save(output/'original_drawing_geometry_v2_2.json',bridge)
    save(output/'installed_case_geometry_v2_2.json',{'positive':positive,'negative':negative,
                                                  'auxiliary_boundary_segments':bundle['auxiliary_boundary_segments']})
    result={'version':VERSION,'created_at':datetime.now(timezone.utc).isoformat(),
            'evidence_scope':'read-only original vector snapshot and native captured body projection',
            'bridge_geometry_sha256':bridge_hash,'bridge_segment_count':len(bridge['segments']),
            'source_roundtrip_max_residual_mm':roundtrip,'curve_flattening_tolerance_mm':bridge['curve_flattening_tolerance_mm'],
            'native_files_revalidated':bundle['native_files_revalidated'],'cases':results,
            'legacy_approximation_comparison':comparison,'runtime_seconds':round(time.perf_counter()-t0,3)}
    save(output/'geometry_verification_results_v2_2.json',result)
    save(output/'source_preservation.json',{'all_sources_unchanged':True,'source_before_sha256':before,
          'source_after_sha256':hashes_after,'dwg_provenance':bundle['dwg_provenance'],
          'same_bridge_both_cases':True,'bridge_scale':1.0,'rail_positions_changed':False,
          'new_api_calls':0,'new_ansys_runs':0,'new_native_cad_operations':0})
    save(output/'v2_2_manifest.json',{'version':VERSION,'code_sha256':{str(p):sha(p) for p in Path(__file__).parent.iterdir() if p.is_file()},
                                   'geometry_sha256':bridge_hash,'outputs_sha256':{p.name:sha(p) for p in output.iterdir() if p.is_file()}})
    tracks=bridge['tracks'];p,n=results
    table=['| 案例 | 本轮结论 | 可确认范围 |','|---|---|---|',
           '| 正例：原厂二维参考 | 原图关系复现；完整适配待确认 | 原始断面、实际轨道轮廓、吊孔参考位置及局部尺寸 |',
           '| 反例：既有紧凑车 | 沿用当前接口映射时不适配 | 门架代理安装点错位、已识别腹板处二维投影交叠 |']
    text=['# 原图几何接入与一正一反复核', '', '版本：'+VERSION,'',
          '本轮复用由原始DWG只读副本转换得到的矢量数据，并重新核对源DWG、DXF及122个紧凑车CAD文件哈希。未启动AutoCAD/SolidWorks/ANSYS或调用模型API；没有更改桥宽、梁高、轨道位置或车体几何。旧v2/v2.1代码和结果保留。','',
          '## 接入方式','',
          f"- 断面保留全部{len(bridge['segments'])}条桥梁原始矢量线段及源图元句柄，不再用6600/14600/16200/4500等参数拟合的梯形替代原厂断面。",
          f"- 原图统一坐标：s=X−{cx:.9f}，y=Y−{fy:.9f}，mm；所有原图端点回写的最大残差{roundtrip:.9g}mm。曲线仍保留原提取0.2mm离散公差，不能将端点残差0说成所有连续曲线零误差。",
          '- 六处已识别板带（两侧腹板、底板、顶板）由各自原图内外边线构成；板带端点封闭属于局部几何构造。其余材料拓扑与附加块2EC793不作已确认实心障碍，完整净距不报通过。',
          f"- 两条28b轨道来自原图句柄{tracks[0]['source_handle']}/{tracks[1]['source_handle']}，实取轮廓宽{tracks[0]['width_mm']:.6f}、高{tracks[0]['height_mm']:.6f}mm；中心距{p['actual_rail_profile_center_distance_mm']:.9f}mm。",
          f"- 轨顶/轨底标高为{tracks[0]['bounds_mm'][3]:.6f}/{tracks[0]['bounds_mm'][1]:.6f}mm，均相对原图踏板参考；不再把轨顶放到梁底2027.2mm处。",
          f"- 两侧原图吊孔参考标高{bridge['suspension_references'][0]['point_mm'][1]:.6f}mm，轨底至吊孔参考差{tracks[0]['bounds_mm'][1]-bridge['suspension_references'][0]['point_mm'][1]:.6f}mm，仅为原图位置差，不据此虚构连接杆。",'',
          '- 另查出门架详图31A8AB/31AA68：文字显示2026±1，尺寸对象actual_measurement约2022。两者相差4mm；本轮按文字名义2026mm作紧凑车底梁—吊孔推算，明确列为T9，不将2022直接解释成实际孔高。原厂正例采用总图自身位置，不依赖这一推算。','',
          '## 复核结论','',*table,'',
          f"正例两侧吊孔参考相对轨道中心的水平偏差为{p['installation_residuals'][0]['horizontal_residual_mm']:.6f}、{p['installation_residuals'][1]['horizontal_residual_mm']:.6f}mm，完整保留；没有把它们强制归零。1mm仅用于源图数值一致性提示，不是制造或安装允许偏差。",
          f"轨道名义4200mm、轨道轮廓中心距{p['actual_rail_profile_center_distance_mm']:.6f}mm、吊孔参考点间距{p['original_pin_reference_distance_mm']:.6f}mm、4200尺寸界线投影{bridge['rail_dimension_endpoint_projection_mm']:.6f}mm分别记录，不混成同一个实测值。",'',
          f"反例从原生实体顶点重算门架底梁中心距{n['car_reference_distance_mm']:.6f}mm；共桥梁中线、仅按活动侧推算吊孔标高作刚性平移，对两轨横向错位约{abs(n['installation_residuals'][0]['horizontal_residual_mm']):.3f}/{abs(n['installation_residuals'][1]['horizontal_residual_mm']):.3f}mm。两侧推算吊孔仍有{abs(n['installation_residuals'][1]['vertical_residual_mm']-n['installation_residuals'][0]['vertical_residual_mm']):.6f}mm标高差；未倾斜车体消差。",
          f"紧凑车踏板顶面在此定位后为y={negative['floor_y_mm']:.6f}mm，保留相对原厂踏板参考的差值，没有再把踏板强制贴到y=0。",
          f"原生50×50端塔柱与已识别板带共有{n['local_post_plate_overlap_count']}对构件实例—板带投影交叠，按二维位置归为{n['unique_projected_overlap_zone_count']}个区域：两处腹板、两处顶板。每个区域涉及两个纵桥向不同位置的柱实例，原始8对记录全部保留，不能重复算成8个空间碰撞位置。该结果不等于三维实体穿透；3150mm是门架代理间距，不冒称实测轮轨距。",'',
          '| 侧别/区域 | s/mm | y/mm | 投影交叠面积/mm² | 竖向投影跨度/mm |','|---|---:|---:|---:|---:|']
    for hit in n['unique_projected_overlap_zones']:
        text.append(f"| {hit['side']}/{hit['region']} | {hit['center_s_y_mm'][0]:.3f} | {hit['center_s_y_mm'][1]:.3f} | {hit['area_mm2']:.3f} | {hit['vertical_projection_span_mm']:.3f} |")
    text += ['', '注意：末列是y方向投影跨度，不是物理穿透深度或纵桥向长度。', '', '## 对历史简化误差的修正', '',
             f"s=7300mm处，原图右腹板外侧y={actual_y:.6f}mm；旧简化值{legacy_proxy_y:.6f}mm，高估{legacy_proxy_y-actual_y:.6f}mm。新入口直接采用源边线。历史示意轨顶偏高{comparison['legacy_rail_top_error_mm']:.6f}mm，本轮已改用原图轨道轮廓。",'',
             '## 待确认事项','', '| 编号 | 待确认内容 | 当前边界 |','|---|---|---|']
    for item in n['pending_items']:text.append(f"| {item['id']} | {item['item']} | {item['effect']} |")
    text += ['', '## 文件与复现', '',
             '- `original_drawing_geometry_v2_2.json`：可直接输入几何核验的原图断面、板带、轨道和安装基准。',
             '- `installed_case_geometry_v2_2.json`：两案例车体投影及刚性安装变换。',
             '- `geometry_verification_results_v2_2.json`：确定性判定与冲突多边形。',
             '- `source_preservation.json`：源文件及历史实现保留的前后哈希。',
             '- 新入口：`E:\\python3.12.0\\python.exe -X utf8 v2_2\\run_original_drawing_checks.py --output <新目录>`。',
             '- 新版本独立入口已接通；没有改写桌面在线入口，也没有把旧34任务结果重新标为采用原图的新实验。','']
    (output/'原图几何接入与复核报告.md').write_text('\n'.join(text),encoding='utf-8')
    print(json.dumps({'output':str(output),'source_roundtrip_max_residual_mm':roundtrip,
                      'cases':[{'id':r['case_id'],'status':r['status'],'post_plate_overlaps':r['local_post_plate_overlap_count'],
                                'car_reference_distance_mm':r['car_reference_distance_mm']} for r in results],
                      'all_sources_unchanged':True},ensure_ascii=False,indent=2))


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--output',type=Path,required=True)
    run(ap.parse_args().output.resolve())
