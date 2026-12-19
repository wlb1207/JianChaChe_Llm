"""Instance -> structural family -> RST mass reconciliation. Never creates solver loads."""
from collections import defaultdict
import math
from pathlib import Path
import re

from section_materials import resolve_profile, ZONES


def classification(name):
    """Classify an active leaf in its assembly context, not by filename dimensions."""
    root, *parents, leaf = name.split("/")
    index = leaf.split("-")[0]
    if "门架图总装配" in root:
        return "portal", "external_portal", "external_portal"
    for token, category in (("驱动","drive"),("减速机","drive"),("电机","drive"),("配重","counterweight"),
                            ("铭牌","nonstructural"),("贴花","nonstructural")):
        if token in name:
            return "truss",category,category
    if parents and root.startswith("桁架3"):
        return ("plate" if "花纹铝板" in leaf else "truss"),"access_and_covers",None
    if "花纹板" in leaf:
        if root.startswith("桁架1") and index=="35":
            return "plate","middle_deck",None
        if root.startswith("桁架2") and index in {"17","11","18"}:
            return "plate","step_and_landings",None
        if root.startswith("桁架3") and index=="16":
            return "plate","platform",None
        return "plate","kick_and_side_plates",None
    if "法兰" in leaf or root.startswith("桁架3") and index=="1":
        return "truss","flanges",None
    if "30×30" in leaf or "护栏" in leaf or root.startswith("桁架1") and index in {"24","25"}:
        return "guard","guard",None
    if root.startswith("桁架1") and index=="17":
        return "truss","bearing_plates",None
    if "筋板" in leaf or "连接板" in leaf or "加强板" in leaf or "方管" not in leaf and "central-bay" not in leaf:
        return "truss","stiffeners_and_other_fittings",None
    if root.startswith("桁架3"):
        return "truss","tower",None
    if (root.startswith("桁架1") and index in {"2","3","4","33","34"} or
            root.startswith("桁架2") and index in {"1","2","5","10"}):
        return "truss","chords",None
    return "truss","webs_posts_and_transverses",None


def material_for(name, cards):
    zone, _, _ = classification(name)
    # Preserve the specified accessory families. Codes are declared modelling
    # assumptions where the OEM part has no material property.
    if "花纹铝板" in name:
        return "5052-H32",2700.
    if "不锈钢" in name:
        return "304",7930.
    return cards[zone]["code"],cards[zone]["densityKgPerM3"]


def native_cards(d):
    return resolve_profile(d.get("material_profile") or dict.fromkeys(ZONES, d["material"]))


def cad_ledger(instances, design, *, require_written=False, assembly_volume_mm3=None, native_mass_kg=None):
    cards = native_cards(design)
    names, groups, materials = set(), defaultdict(float), defaultdict(float)
    excluded = {k:[] for k in ("external_portal","drive","counterweight","nonstructural")}
    rows = []
    if not instances:
        raise ValueError("No resolved CAD solids")
    for part in instances:
        name, v = part["name"],part["volume_mm3"]
        if not name or name in names or not math.isfinite(v) or v<=0:
            raise ValueError("Invalid or duplicate instance")
        names.add(name)
        zone, group, removal = classification(name)
        material, density = material_for(name,cards)
        if require_written and part.get("material")!=material:
            raise ValueError(("Material readback differs",name,part.get("material"),material))
        kg = v*density*1.e-9
        row = dict(part, zone=zone, group=group, exclusion=removal, assigned_code=material,
                   density_kg_m3=density, mass_kg=kg)
        rows.append(row)
        materials[material]+=kg
        if removal:
            excluded[removal].append(dict(name=name,mass_kg=kg))
        else:
            groups[group]+=kg
    volume = math.fsum(p["volume_mm3"] for p in rows)
    if assembly_volume_mm3 is not None and not math.isclose(volume,assembly_volume_mm3,rel_tol=2.e-6,abs_tol=.1):
        raise ValueError(("Independent assembly volume mismatch",volume,assembly_volume_mm3))
    total = math.fsum(materials.values())
    if require_written and (native_mass_kg is None or not math.isclose(total,native_mass_kg,rel_tol=2.e-6,abs_tol=.002)):
        raise ValueError(("SOLIDWORKS aggregate mass differs from B-rep sum",total,native_mass_kg))
    net=math.fsum(groups.values())
    return dict(cad_total_kg=total, suspended_net_kg=net, excluded_kg=total-net, exclusions=excluded,
                native_assembly_mass_kg=native_mass_kg, native_assembly_volume_mm3=assembly_volume_mm3,
                summed_volume_mm3=volume, material_readback_verified=require_written,
                basis=("SOLIDWORKS saved material properties and B-rep" if require_written else
                       "SOLIDWORKS B-rep volumes normalized to declared card densities"),
                accessory_assumptions={"花纹铝板":"5052-H32","不锈钢":"304"},
                groups_kg=dict(groups), materials_kg=dict(materials), instance_count=len(rows), instances=rows)


FE_GROUPS = {
    "chords":("11","12"), "webs_posts_and_transverses":("13","18","19","21","22","23"),
    "tower":("14",), "guard":("15",), "flanges":("16","17"), "middle_deck":("31",),
    "step_and_landings":("32","33","35"), "platform":("34",), "bearing_plates":("R26",),
    "kick_and_side_plates":("R22","R23"), "access_and_covers":("R24","R25"),
}


def reconcile(cad, fe):
    """Family budgets explain signed differences. No correction MASS21 or hidden balance item."""
    sections = fe["by_section"]
    mapping = {key:group for group, keys in FE_GROUPS.items() for key in keys}
    rows = defaultdict(float)
    totals = dict(BEAM188=0., SHELL181=0., MASS21=0.)
    for key, entry in sections.items():
        mass = entry["mass_kg"]
        if not math.isfinite(mass) or mass < 0 or key not in mapping:
            raise ValueError(("Unaccounted section",key))
        rows[mapping[key]] += mass
        element = "MASS21" if key.startswith("R") else "SHELL181" if entry["domain"]=="SHELL181" else "BEAM188"
        totals[element]+=mass
    cad_groups = cad["groups_kg"]
    by_group = {}
    for name in sorted(set(cad_groups)|set(rows)):
        a,b = cad_groups.get(name,0.),rows.get(name,0.)
        by_group[name] = dict(cad_kg=a, fea_kg=b, residual_kg=a-b,
                              fe_sections=[k for k in FE_GROUPS.get(name,()) if k in sections])
    net, total, model = cad["suspended_net_kg"], cad["cad_total_kg"], fe["fea_kg"]
    residual = net-model
    errors = [sum(cad_groups.values())-net, sum(totals.values())-model,
              total-net-cad["excluded_kg"], sum(x["residual_kg"] for x in by_group.values())-residual,
              sum(x["mass_kg"] for l in cad["exclusions"].values() for x in l)-cad["excluded_kg"]]
    if not all(math.isfinite(x) and abs(x)<1.e-6 for x in errors):
        raise ValueError("Mass ledger does not close")
    return dict(cad_total_kg=total,suspended_net_kg=net,fea_kg=model,unmapped_residual_kg=residual,
                excluded_kg=total-net, instance_count=cad["instance_count"], exclusions=cad["exclusions"],
                source=cad["basis"], by_element_kg=totals, by_section=sections, by_group=by_group,
                residual_applied_to_fea=False, max_closure_error_kg=max(map(abs,errors)))


def validate_accounts(account):
    """Rebuild all four totals from the archived family, exclusion and section rows."""
    if account["residual_applied_to_fea"] is not False:
        raise ValueError("Residual must stay outside the FE load model")
    groups = account["by_group"]
    if not groups or any(not math.isfinite(g["cad_kg"]) or g["cad_kg"] < 0 for g in groups.values()):
        raise ValueError("Invalid CAD group")
    names = set()
    removals = account["exclusions"]
    if set(removals) != {"external_portal", "drive", "counterweight", "nonstructural"}:
        raise ValueError("Missing exclusion class")
    for category, rows in removals.items():
        for part in rows:
            name, kg = part["name"], part["mass_kg"]
            if (name in names or classification(name)[2] != category or
                    not math.isfinite(kg) or kg <= 0):
                raise ValueError("Wrong or repeated CAD exclusion")
            names.add(name)
    if account["instance_count"] <= len(names):
        raise ValueError("No active suspended instances")
    # Derive family assignments from the section IDs. Do not trust either
    # reported total alone, even if a compensating residual cancels the error.
    sections = account["by_section"]
    if not sections or any(row["count"] <= 0 or
            (row["domain"] == "MASS21") != key.startswith("R") or
            (row["domain"] == "SHELL181") != (key in {"31","32","33","34","35"})
            for key, row in sections.items()):
        raise ValueError("Invalid FE section or element family")
    cad = {k:account[k] for k in ("instance_count","exclusions","excluded_kg","cad_total_kg","suspended_net_kg")}
    cad.update(basis=account["source"], groups_kg={k:g["cad_kg"] for k,g in groups.items()})
    computed = reconcile(cad, {"by_section":sections, "fea_kg":account["fea_kg"]})
    if computed != account:
        raise ValueError("Reported section, element, group or residual differs from the ledger")
    return True


def study_accounts(report):
    """Read the sealed supplement for a run without mutating earlier solver output."""
    rows = {}
    def add(name, record):
        if name in rows:
            raise ValueError("Ambiguous mass record: " + name)
        validate_accounts(record)
        rows[name] = record

    for wave, history in report["historical_mass"].items():
        for name, entry in history["cases"].items():
            add(wave + "/" + name, entry["accounting"])
    add("2B/n47_guard_pcg", report["repeat_4x7"]["historical_accounting"])
    for entry in (*report["initial_cases"].values(), *report["cases"].values(), report["control_4x7_s0"]):
        add("2C/" + entry["run"], entry["mass"]["accounting"])
    return rows


# Keep raw, already archived grouping intact. Resolve the two transition
# column files by the project's role list, even when the filename says gusset.
ROLE_FILE = Path(__file__).resolve().parents[2]/"LlmWpfPrototype/Config/cad-tier1-five-domain-whitelist.json"
INSTANCE_FIELDS = ("name","file","configuration","assigned_code","density_kg_m3",
                   "volume_mm3","mass_kg","exclusion")


def column_files():
    import json
    domains=json.loads(ROLE_FILE.read_bytes())["domains"]
    group,=(x for x in domains if x["domain_id"]=="G1G2_END_COLUMNS")
    return {p["rel_path"].replace("\\","/"):p["qty"] for p in group["parts"]}


def role_budget(account, rows, columns):
    """Derive a second family breakdown, without changing the frozen solver inputs."""
    from collections import Counter
    from section_materials import material_cards
    densities={name:v["densityKgPerM3"] for name,v in material_cards().items()}
    densities.update({"304":7930., "5052-H32":2700.})
    by_id, counts, original, cad, removed = set(), Counter(), defaultdict(float), defaultdict(float), {}
    if len(rows)!=account["instance_count"]:
        raise ValueError("Incomplete component list")
    for row in rows:
        name, file, code = row["name"],row["file"],row["assigned_code"]
        volume, density, mass = row["volume_mm3"],row["density_kg_m3"],row["mass_kg"]
        if (name in by_id or not name or not file or not row["configuration"] or not math.isfinite(volume)
                or volume<=0 or density!=densities.get(code) or abs(volume*density*1.e-9-mass)>1.e-8
                or not math.isfinite(mass)):
            raise ValueError("Duplicate occurrence or incompatible volume, card or mass")
        by_id.add(name)
        _,group,excluded=classification(name)
        if excluded!=row["exclusion"]:
            raise ValueError("Changed suspension boundary")
        if excluded:
            removed[name]=mass
            continue
        original[group]+=mass
        if file in columns:
            counts[file]+=1
            group="end_columns_70"
        cad[group]+=mass
    archived={p["name"]:p["mass_kg"] for parts in account["exclusions"].values() for p in parts}
    if (removed!=archived or counts!=columns or
            any(abs(v["cad_kg"]-original.pop(k,0.))>1.e-6 for k,v in account["by_group"].items()) or original):
        raise ValueError("Instance roll-up and archived CAD families differ")
    sections=account["by_section"]
    if sections["18"]["domain"]!="G2_COL70":
        raise ValueError("Missing SEC18 column group")
    fa=defaultdict(list)
    for group,v in account["by_group"].items():
        for k in v["fe_sections"]:
            fa["end_columns_70" if k=="18" else group].append(k)
    groups={}
    for k in sorted(set(cad)|set(fa)):
        value=math.fsum(sections[n]["mass_kg"] for n in fa[k])
        groups[k]=dict(cad_kg=cad[k],fea_kg=value,residual_kg=cad[k]-value,fe_sections=fa[k])
    for key,total in (("cad_kg","suspended_net_kg"),("fea_kg","fea_kg"),("residual_kg","unmapped_residual_kg")):
        if abs(math.fsum(g[key] for g in groups.values())-account[total])>1.e-6:
            raise ValueError("Family reconciliation changed an account")
    return groups


def instance_index(report, *, rebuild=False):
    """One portable list per distinct measured assembly. Never invent a CG for unmatched metal."""
    import hashlib
    import json
    source={}
    for wave,parent in report["historical_mass"].items():
        for label in parent["cases"]:
            source[wave+"/"+label]=parent["mass_instances"]
    source["2B/n47_guard_pcg"]=report["repeat_4x7"]["mass_source"]
    for item in (*report["initial_cases"].values(),*report["cases"].values(),report["control_4x7_s0"]):
        source["2C/"+item["run"]]=item["mass"]["inputs"]["cad_mass.json"]
    columns=column_files()
    instances={}
    detail={}
    for label,account in study_accounts(report).items():
        ref=source[label]
        digest=ref["sha256"]
        if digest not in instances:
            if rebuild:
                raw=Path(ref["path"]).read_bytes()
                if hashlib.sha256(raw).hexdigest()!=digest:
                    raise ValueError("CAD ledger changed")
                rows=[{k:row[k] for k in INSTANCE_FIELDS} for row in json.loads(raw)["instances"]]
            else:
                rows=report["instance_accounts"]["by_sha256"][digest]
            instances[digest]=rows
        detail[label]=dict(cad_sha256=digest,by_role=role_budget(account,instances[digest],columns))
    return dict(column_inventory=columns,role_source_sha256=hashlib.sha256(ROLE_FILE.read_bytes()).hexdigest(),
                by_sha256=instances,cases=detail,
                scope="SEC18 mapped to G1G2_END_COLUMNS by part path. Archived by_group is unchanged.")


def validate_cad(cad, design, extrema):
    from design_contract import design_hash
    import hashlib
    p=Path(extrema)
    if cad["design_sha256"]!=design_hash(design):
        raise ValueError("Mismatched CAD mass design")
    if cad["extremes_sha256"]!=hashlib.sha256(p.read_bytes()).hexdigest():
        raise ValueError("Unexpected B-rep mass source")
    observed=defaultdict(int)
    for line in p.read_text("utf16").splitlines():
        if line.startswith("BODY\t"):
            observed[line.split("\t")[1]]+=1
    if {row["name"]:len(row["bodies"]) for row in cad["instances"]}!=dict(observed):
        raise ValueError("Active instance coverage differs from CAD")
    rebuilt=cad_ledger(cad["instances"],design,require_written=bool(design.get("material_profile"))
                       or cad["material_readback_verified"],
                       assembly_volume_mm3=cad["measurement"]["volume_mm3"],native_mass_kg=cad["measurement"]["mass_kg"])
    for key,value in rebuilt.items():
        if value!=cad[key]:
            raise ValueError(("Stale mass accounting",key))
    if not cad["plates"] or not all(row["ok"] for row in cad["plates"]):
        raise ValueError("Plate proof missing")


def validate_vehicle_source(mass_bytes, design, extrema, original_bytes):
    """Reuse only an immutable, previously measured vehicle on a different bridge.

    Keep the actual mass file and its original design hash. No rewritten evidence
    or inference from a shared bay count, and no CAD claim for the new bridge.
    """
    import hashlib
    import json
    from design_space_contract import cad_record, parameters

    source = json.loads(original_bytes)
    n1,n2,dims,profile,delta,gauge,arm,tag,offset = parameters(design)
    record = cad_record(n1,n2,delta,arm,dims,profile,tag,offset)
    def vehicle(d):
        return {k:v for k,v in d.items() if k not in ("bridge","outline","confirmation")}
    if (not record or record.get("design_sha256") != hashlib.sha256(original_bytes).hexdigest()
            or record.get("mass_sha256") != hashlib.sha256(mass_bytes).hexdigest()
            or record.get("extremes_sha256") != hashlib.sha256(Path(extrema).read_bytes()).hexdigest()
            or gauge is None or parameters(source) != parameters(design) or vehicle(source) != vehicle(design)
            or abs(gauge-record["gauge_mm"]) > .01):
        raise ValueError("Changed vehicle, gauge or unbound CAD source")
    validate_cad(json.loads(mass_bytes), source, extrema)
    return dict(copy=record["copy"], source_design_sha256=record["design_sha256"],
                binding_sha256=record["binding_sha256"], cad_verified=False)


def from_frozen(folder,p,fea):
    """Attach CAD only when the registered, measured geometry and ledger agree."""
    import hashlib
    import json
    folder=Path(folder)
    path=folder/"cad_mass.json"
    if not path.is_file():
        return fea
    if not p.p16_extremes_tsv or Path(p.p16_extremes_tsv).parent!=folder:
        raise ValueError("CAD mass input requires the matching frozen bearing source")
    raw=path.read_bytes()
    cad=json.loads(raw)
    design=json.loads((folder/"design.json").read_bytes())
    original=folder/"cad_source_design.json"
    source={}
    if original.is_file():
        source["vehicle_witness"]=validate_vehicle_source(raw,design,p.p16_extremes_tsv,original.read_bytes())
    else:
        validate_cad(cad,design,p.p16_extremes_tsv)
    data=reconcile(cad,fea)
    return dict(fea,**{k:data[k] for k in ("cad_total_kg","suspended_net_kg","unmapped_residual_kg",
        "by_group","by_element_kg","excluded_kg","instance_count","max_closure_error_kg","residual_applied_to_fea")},
        cad_mass_sha256=hashlib.sha256(raw).hexdigest(),cad_source=data["source"],**source)


if __name__ == "__main__":
    import argparse
    import json
    import hashlib
    parser = argparse.ArgumentParser(description="Read verified mass accounts in kg, without opening SW or MAPDL")
    parser.add_argument("--case", help="Print one full record, for example 2C/h100_axes")
    parser.add_argument("--instances", action="store_true", help="Include the CAD rows for --case")
    args = parser.parse_args()
    if args.instances and not args.case:
        parser.error("--instances requires --case")
    docs = Path(__file__).resolve().parents[2] / "docs"
    manifest = json.loads((docs / "physics_convention_lock.json").read_bytes())["wave2_2c"]
    data = (docs / "wave2_2c_section_material_portal.json").read_bytes()
    if manifest["evidence_sha256"] != hashlib.sha256(data).hexdigest():
        raise ValueError("The evidence file differs from the research manifest")
    report = json.loads(data)
    accounts = study_accounts(report)
    if instance_index(report) != report["instance_accounts"]:
        raise ValueError("Inconsistent component budget")
    if args.case:
        if args.case not in accounts:
            parser.error("Unknown case. Run without --case to list the exact names.")
        detail=report["instance_accounts"]["cases"][args.case]
        result=dict(accounts[args.case],**detail)
        if args.instances:
            result["instances"]=report["instance_accounts"]["by_sha256"][detail["cad_sha256"]]
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    else:
        keys = ("cad_total_kg", "suspended_net_kg", "fea_kg", "unmapped_residual_kg")
        print("case", *keys, sep="\t")
        for name, entry in accounts.items():
            print(name, *(f"{entry[k]:.6f}" for k in keys), sep="\t")
