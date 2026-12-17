#!/usr/bin/env python3
"""Python-only figure from v2.2 geometry/results; no refit or regenerated CAD."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.patches import Circle

SKILL_SCRIPTS=Path('C:/Users/12556/.codex/skills/nature-figure/scripts')
sys.path.insert(0,str(SKILL_SCRIPTS))
from audit_panel_alignment import require_matplotlib_panel_alignment


def main(folder):
    read=lambda name:json.loads((folder/name).read_text(encoding='utf-8'))
    bridge=read('original_drawing_geometry_v2_2.json')
    cars=read('installed_case_geometry_v2_2.json')
    results=read('geometry_verification_results_v2_2.json')
    plt.rcParams.update({'font.family':'sans-serif','font.sans-serif':['Microsoft YaHei','Arial','DejaVu Sans'],
                         'font.size':8,'axes.unicode_minus':False,'pdf.fonttype':42,'svg.fonttype':'none',
                         'axes.linewidth':.5,'savefig.dpi':300})
    gray='#6A747D';blue='#28698E';red='#AD3A34';amber='#946817'
    fig=plt.figure(figsize=(297/25.4,380/25.4),dpi=300)
    axes=[fig.add_axes([.10,.58,.82,.305]),fig.add_axes([.10,.19,.82,.305])]
    excluded={'桥-消隐线','尺寸线','DEFPOINTS','细虚线','点划线','桥-综合标注'}
    visible=[r['points_mm'] for r in bridge['segments'] if r['layer'] not in excluded]
    displayed_by_layer=Counter(r['layer'] for r in bridge['segments'] if r['layer'] not in excluded)
    omitted_by_layer=Counter(r['layer'] for r in bridge['segments'] if r['layer'] in excluded)
    for ax in axes:
        ax.add_collection(LineCollection(visible,colors=gray,linewidths=.25,alpha=.74,zorder=1))
        ax.add_collection(LineCollection(cars['auxiliary_boundary_segments'],colors='#A9AFB3',linewidths=.4,linestyles='dashed',alpha=.7,zorder=1))
        ax.add_collection(PolyCollection([p['polygon_mm'] for p in bridge['identified_material_regions']],facecolors='#8F979F',edgecolors='none',alpha=.12,zorder=0))
        for t in bridge['tracks']:
            ax.add_collection(LineCollection(t['profile_segments_mm'],colors='#343D44',linewidths=.9,zorder=4))
        ax.set_xlim(-11000,11000);ax.set_ylim(-1600,8800);ax.set_aspect('equal',adjustable='box')
        ax.set_xticks([-10000,-5000,0,5000,10000]);ax.set_yticks([0,2000,4000,6000,8000])
        ax.set_xlabel('横向 s / mm',labelpad=3);ax.set_ylabel('相对原图踏板参考 y / mm',labelpad=5)
        ax.tick_params(labelsize=7,length=3,width=.5)
        ax.spines['top'].set_visible(False);ax.spines['right'].set_visible(False)
    axes[0].add_collection(LineCollection([r['points_mm'] for r in cars['positive']['drawing_segments']],colors=blue,linewidths=.24,alpha=.85,zorder=2))
    axes[1].add_collection(PolyCollection([r['polygon_mm'] for r in cars['negative']['display_body_hulls']],
                                        facecolors=blue,edgecolors=blue,linewidths=.32,alpha=.18,zorder=2))
    for ax,key in zip(axes,['positive','negative']):
        ps=np.asarray(cars[key]['mount_points_mm'])
        ax.scatter(ps[:,0],ps[:,1],s=28,facecolors='white',edgecolors=blue if key=='positive' else red,linewidths=1,zorder=5)
    for hit in results['cases'][1]['unique_projected_overlap_zones']:
        axes[1].add_patch(Circle(hit['center_s_y_mm'],radius=185,fill=False,edgecolor=red,linewidth=1.15,zorder=6))
    for r in results['cases'][1]['installation_residuals']:
        left,right=sorted([r['rail_center_s_mm'],r['car_reference_mm'][0]])
        axes[1].annotate('',xy=(left,-1050),xytext=(right,-1050),
                         arrowprops={'arrowstyle':'<->','linewidth':.8,'color':red})
        axes[1].text((left+right)/2,-1450,'525 mm',ha='center',va='center',fontsize=7,color=red)
    fig.text(.10,.95,'原图几何接入后的车—桥复核',fontsize=15,weight='bold',color='#263A48')
    fig.text(.10,.925,'两例共用同一断面、轨道与坐标；桥梁坐标未缩放，车体仅作刚性定位。',fontsize=9,color=gray)
    fig.text(.10,.900,'a  原厂二维参考：安装关系复现',fontsize=10,weight='bold',color=blue)
    fig.text(.10,.545,'轨道轮廓：124×280 mm；轨顶 y=1847.203，吊孔参考 y=1326.153。',fontsize=8,color=gray)
    fig.text(.10,.528,'待确认：完整通行、安装链及三维扫掠；本例不输出整车适配通过。',fontsize=8,color=amber)
    fig.text(.10,.512,'b  紧凑车原生投影：当前接口映射下不适配',fontsize=10,weight='bold',color=red)
    fig.text(.10,.155,'门架代理间距3150 mm；对两轨约525 mm/侧错位；固定侧推算吊孔仍高20 mm。',fontsize=8,color=red)
    fig.text(.10,.138,'红圈为4个二维投影区域（2腹板＋2顶板）；保留8对构件—板带原始记录。',fontsize=8,color=red)
    fig.text(.10,.121,'车体全包络用于显示；交叠计算仅用已识别凸直柱与板带，未作三维实体干涉。',fontsize=8,color=amber)
    fig.text(.10,.104,'待确认：行走机构横向转接能力；2026±1标注与约2022尺寸界线投影的差异。',fontsize=8,color=amber)
    fig.text(.10,.078,'图例：灰—原图桥体/轨道；蓝—车体；红圈/箭头—局部交叠及错位；虚线—归属待核边界。',fontsize=7.7,color=gray)
    fig.text(.10,.059,'原图局部190/250/288及~2000含义保持原样；未使用新设桥宽或登临阈值促成适配。',fontsize=7.7,color=gray)
    fig.text(.10,.040,'证据范围：二维几何与既有实体投影。原型项目、标准适用、人员可达及受载状态仍需确认。',fontsize=7.7,color=amber)
    require_matplotlib_panel_alignment(fig,json_out=str(folder/'geometry_check.alignment.json'),
        overlay_svg=str(folder/'geometry_check.alignment.svg'),panel_ids=['a','b'],
        column_groups=[{'id':'original-fixed-bridge-pair','panels':['a','b']}],
        tolerance_pt=1.5,gutter_tolerance_pt=1.5,strict=True)
    stem=folder/'原图接入_一正一反复核'
    fig.savefig(str(stem)+'.pdf');fig.savefig(str(stem)+'.svg');fig.savefig(str(stem)+'.png',dpi=300)
    plt.close(fig)
    (folder/'figure_display_policy.json').write_text(json.dumps({'all_original_bridge_vectors_retained':len(bridge['segments']),
        'displayed_bridge_segments':len(visible),'displayed_by_layer':dict(displayed_by_layer),
        'context_only_exclusions':dict(omitted_by_layer),'reason':'suppress hidden/dimension/center annotation lines only; source JSON and verification inputs are not downsampled',
        'comparison':'same exact bridge coordinates and equal aspect in both panels',
        'body_hulls':'696 hulls for visualization only; holes/notches not preserved; collision restricted to identified convex posts',
        'uncertainty':'no statistical uncertainty; drawing curve flattening tolerance 0.2mm; mounting/3D pending'},ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'figure':str(stem),'bridge_segments':len(bridge['segments']),'visible_segments':len(visible)},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True)
    main(p.parse_args().input.resolve())
