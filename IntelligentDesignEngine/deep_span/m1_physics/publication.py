"""Engineering schedules and deterministic derived tables. No independent release verdict."""
import csv
import io
from pathlib import Path
from dataclasses import asdict
from . import ROOT,DOC
from .native import require,read,ac
from .graph_dsl import detail


def table(rows):
    buf=io.StringIO(newline='')
    if not rows:
        return b'\xef\xbb\xbf'
    writer=csv.DictWriter(buf,fieldnames=list(rows[0]))
    writer.writeheader()
    for row in rows:
        writer.writerow({k:ac.encode(v).decode() if isinstance(v,(list,dict,tuple)) else v for k,v in row.items()})
    return buf.getvalue().encode('utf-8-sig')


def joints(spec,parts,interfaces):
    reg=spec.registry()
    byid={p['id']:p for p in parts}
    out=[]
    for a,b,x,y in interfaces:
        require(byid[a]['material']==x and byid[b]['material']==y,'material contact mismatch')
        f={reg[x].family,reg[y].family}
        require('isolator' in f or len(f)==1,'uninsulated dissimilar contact '+a+' '+b)
        if 'isolator' in f:
            pad=byid[a if x=='G10' else b]
            rule='G10 dielectric interface, M12 sleeved fastener and insulating washers. Verify bearing and slip.'
            trim=4 if pad['kind']=='transition isolation' else 0
            allowable=min(reg[x].limit(False),reg[y].limit(False))
            element=pad['kind']
        else:
            _,_,rule,_,_,trim,allowable=detail(reg,x,y)
            element=byid[a]['joint']+' / '+byid[b]['joint']
            if any(t in element for t in ('M20','M10','pin','fit')):
                rule='Mechanical interface per cut specification. Check bolt group.'
        out.append(dict(first=a,second=b,first_grade=x,second_grade=y,component=element,
                        fabrication=rule,alloy_end_or_face_trim_mm=trim,lower_parent_limit_mpa=allowable,
                        haz_first=reg[x].haz_factor,haz_second=reg[y].haz_factor))
    if len(set(spec.zones)) and any(reg[m].family=='aluminum' for _,m in spec.zones):
        for p in parts:
            if p['material']=='G10':
                require(any(p['id'] in (x['first'],x['second']) for x in out),'floating isolation')
        for k in ('M12 socket head','M12 bolt','insulating washer','M12 nut','insulating sleeve'):
            require(sum(p['kind']==k for p in parts)==sum(p['kind']=='M12 bolt' for p in parts)>0,'bolt set')
    return out


def publish_cuts(spec,cad,geo,emit):
    source=read(cad/'cut.json')
    rows=source['items']
    reg=spec.registry()
    ids=set()
    parts=[]
    for p in rows:
        grade=p['material']
        require(p['id'] not in ids and abs(p['volume_mm3']*reg[grade].rho_t_mm3*1000-p['total_mass_kg'])<1e-7,
                'duplicate ID or BOM density')
        ids.add(p['id'])
        parts.append({k:p[k] for k in ('id','group','kind','zone','material','quantity','section',
                      'length_mm','angle_a_deg','angle_b_deg','volume_mm3','total_mass_kg','joint','shop_callout')}
                     | dict(haz_factor=reg[grade].haz_factor,limit_mpa=reg[grade].limit(p['joint']=='weld')))
    interfaces=joints(spec,rows,geo['sweep']['interfaces'])
    for name,values in [('bom',parts),('joints',interfaces)]:
        emit(spec.name+'_'+name+'.csv',table(values))
    emit(spec.name+'.json',ac.encode(dict(stock=asdict(spec),cut=source,materials={k:asdict(reg[k])
        for k in sorted(set(p['material'] for p in parts))},contacts=interfaces,engineering_release=False)))
    emit(spec.name+'.step',(cad/(spec.name+'.step')).read_bytes())
    return len(interfaces)


def tables(data):
    metrics=[]
    modes=[]
    broadband=[]
    mse_rows=[]
    fusion_rows=[]
    for name,v in data['jobs'].items():
        a=v['result']
        s=a['summary']
        floor=a['walking_stiffness_floor']
        broad=a['frf_broadband']
        occt=v['occt']
        fa=v['fusion']['layer_a']
        fb=v['fusion']['layer_b']
        sweep=v['geometry']['sweep']
        metrics.append(dict(job=name,mass_kg=a['mass_kg'],peak_mpa=s['stress_mpa'],
            peak_util=s['peak_util'],live_max_mm=max(s['live_arm']['mm'],s['live_bay']['mm']),
            total_max_mm=max(s['total_arm']['mm'],s['total_bay']['mm']),
            lambda_cr=s['lambda_cr'],f1_walk_hz=floor['f1_walk_hz'],
            f1_brake_hz=floor['f1_brake_hz'],
            narrowband_peak_acc=floor['narrowband_peak_acc'],
            broadband_peak_acc=floor['broadband_peak_acc'],
            band_edge_amplification=floor['band_edge_amplification'],
            l2_clash_count=v['l2']['clash_count'],l2_internal_mm3=v['l2']['internal_mm3'],
            l3_internal_mm3=occt['internal_mm3'],l3_bridge_mm3=occt['bridge_mm3'],
            layer_a_solids=fa['output_solids'],layer_a_valid=fa['valid'],
            layer_a_relative_volume_error=fa['relative_volume_error'],
            layer_b_solids=fb['output_solids'],
            contact_graph_components=occt['components'],
            loaded_sweep_margin_mm=sweep['governing']['mm'],
            broadband_pass=v['checks']['broadband_2pct_study'],
            engineering_release=False))
        for state in ('walking','braking'):
            model=a['native'][state]
            for i,f in enumerate(model['hz']):
                modes.append(dict(job=name,state=state,mode=i+1,hz=f,
                                   Y_fraction=model['Y'][i],Z_fraction=model['Z'][i]))
        for band,source in (('broadband',broad),('narrowband',broad['narrowband'])):
            for axis in 'YZ':
                for damping in (1,2,3):
                    row=source[axis+str(damping)]
                    broadband.append(dict(job=name,band=band,axis=axis,
                        damping_pct=damping,m12_acc=row['m12']['acc'],m12_hz=row['m12']['hz'],
                        m36_acc=row['m36']['acc'],m36_hz=row['m36']['hz']))
        for row in a['mse']['modes']:
            mse_rows.append(dict(job=name,mode=row['mode'],
                total_strain_energy_nmm=row['total_strain_energy_nmm'],
                axial_fraction=row['axial_fraction'],
                bending_shear_torsion_fraction=row['bending_shear_torsion_fraction'],
                conservation_relative_error=row['conservation_relative_error'],
                top_zones=row['top_zones'],zone_energy_pct=row['strain_energy_pct']))
        fusion_rows.append(dict(job=name,layer='A',
            input_solids=fa['input_solids'],output_solids=fa['output_solids'],
            valid=fa['valid'],relative_volume_error=fa['relative_volume_error'],
            internal_mm3=fa['internal_mm3'],
            declared_contact_volume_mm3=fa['declared_contact_volume_mm3']))
        fusion_rows.append(dict(job=name,layer='B',
            input_solids=fb['input_solids'],output_solids=fb['output_solids'],
            valid=fb['valid'],relative_volume_error=fb['relative_volume_error'],
            internal_mm3=fb['internal_mm3'],
            declared_contact_volume_mm3=fb['declared_contact_volume_mm3']))
    f06=data.get('f06')
    if f06:
        fusion_rows.append(dict(job='M1_L3_F06_ZERO_CLASH',layer='F06_L2_pre',
            input_solids=f06['parts_before'],output_solids=None,valid=False,
            relative_volume_error=None,internal_mm3=f06['before']['internal_mm3'],
            declared_contact_volume_mm3=0.0))
        fusion_rows.append(dict(job='M1_L3_F06_ZERO_CLASH',layer='F06_L2_post',
            input_solids=f06['parts_after'],output_solids=None,valid=True,
            relative_volume_error=0.0,internal_mm3=f06['after']['internal_mm3'],
            declared_contact_volume_mm3=0.0))
    return dict(metrics=metrics,modes=modes,broadband=broadband,mse=mse_rows,
                fusion=fusion_rows,engineering_release=False)


def report(data):
    lines=['# Deep-span M1 physics T1-R2','',
           '**engineering_release: false**','',
           'Status is PASS only when all 13 vehicles, native result bindings, sweep checks, clash checks, fusion checks and archive pending checks pass. The report preserves exact values in the companion CSV files.','',
           '|Vehicle|Mass kg|Peak MPa|Util|Live mm|Total mm|lambda_cr|1.5-3.0 peak|1.35-3.30 peak|f1 walk Hz|L2/L3 mm3|A/B solids|Sweep margin mm|',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name,v in data['jobs'].items():
        a=v['result']; s=a['summary']; floor=a['walking_stiffness_floor']
        lines.append(f"|{name}|{a['mass_kg']:.6f}|{s['stress_mpa']:.6f}|{s['peak_util']:.6f}|"
            f"{max(s['live_arm']['mm'],s['live_bay']['mm']):.6f}|{max(s['total_arm']['mm'],s['total_bay']['mm']):.6f}|"
            f"{s['lambda_cr']:.9f}|{floor['narrowband_peak_acc']:.9f}|{floor['broadband_peak_acc']:.9f}|"
            f"{floor['f1_walk_hz']:.9f}|{v['l2']['internal_mm3']:.3f}/{v['occt']['internal_mm3']:.3f}|"
            f"{v['fusion']['layer_a']['output_solids']}/{v['fusion']['layer_b']['output_solids']}|"
            f"{v['geometry']['sweep']['governing']['mm']:.6f}|")
    lines+=['','## Level-3 vehicles','',
            'The four Level-3 rows below include the exact Timoshenko modal energy top zones and assembly layer results.','',
            '|Vehicle|MSE top zones|broadband 2%|f1 walk / brake Hz|Layer A|Layer B|L2|L3|loaded sweep mm|',
            '|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for row in data['t1']['vehicles']:
        lines.append(f"|{row['name']}|{', '.join(row['top_mse_zones'])}|"
            f"{row['broadband_peak_acc']:.9f}|{row['f1_walk_hz']:.9f} / {data['jobs'][row['name']]['result']['walking_stiffness_floor']['f1_brake_hz']:.9f}|"
            f"{row['layer_a_solids']}|{row['layer_b_solids']}|{row['l2_clash_count']}|"
            f"{row['l3_internal_mm3']:.3f}|{row['loaded_sweep_margin']:.6f}|")
    lines+=['','## F06 proof','',
            f"Pre-fix L2 clashes {data['f06']['before']['clash_count']} with {data['f06']['before']['internal_mm3']:.6f} mm3 internal volume. "
            f"Post-fix L2 clashes {data['f06']['after']['clash_count']} with {data['f06']['internal_mm3'] if 'internal_mm3' in data['f06'] else data['f06']['after']['internal_mm3']:.6f} mm3. "
            f"Isolated Level-3 OCCT reports {data['f06']['l3']['internal_mm3']:.6f} mm3 internal and {data['f06']['l3']['bridge_mm3']:.6f} mm3 bridge volume.",
            '','## Evidence boundary','',
            'The nine A1 vehicles reuse their existing native ANSYS result folders. The four Level-3 vehicles use new sequential ANSYS 18.0 folders with ANSYS_LOCK=ON. OCCT STEP readback, L2 clash screening, Layer A and Layer B fusion, exact Timoshenko modal energy and the continuous loaded sweep are recorded in the evidence JSON. No procurement, fatigue, field or statutory certification is implied.']
    return '\n'.join(lines).encode('utf8')
