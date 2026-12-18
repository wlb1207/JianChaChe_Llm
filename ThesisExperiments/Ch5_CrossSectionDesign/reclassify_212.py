"""Offline two-sided geometry and command-stream replay. No CAD or solver processes."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

from apdl_geometry_kernel import CONVENTION_VERSION
from bridge_design import design_for, rank, solve
from design_space_contract import mapping_review
from design_space_contract import APDL, SEARCH, _geometry

WINDOWS = {"legacy": SEARCH["legacy_window"], "generator": [APDL["n1"], APDL["n2"]],
           "expanded": SEARCH["comparison_window"]}
# Sensitivity only: S1/S2/S3 share H=80; S5/S6 share H=100 in the planar model.
EXTRA = dict(spec_ids=["S0","S1","S4","S5"], max_arm_mm=200.)
SOURCES = ("212组断面比较.csv", "输入断面.json", "统计.json")
DOCS = Path(__file__).resolve().parents[2]/"docs"


def prior(row):
    if row["二维状态"] != "GEOMETRY_CANDIDATE":
        return row["二维状态"]
    if row["布轨"] == "free":
        return "FREE"
    return "FIXED_45" if (row["中跨节数"], row["每侧斜臂节数"]) == ("4", "5") else "FIXED_OTHER"


def classify(task):
    old, request = task
    if old["名称"] != request["bridge"]["name"] or old["布轨"] != request["bridge"]["rail_mode"]:
        raise ValueError("CSV/input identity mismatch")
    result = dict(index=int(old["序号"]), name=old["名称"], old=prior(old),
                  old_phase=old["二维状态"], rail_mode=old["布轨"],
                  original={k:old[k] for k in ("中跨节数","每侧斜臂节数","每侧斜臂调长mm","初选规格","选定轨距mm")})
    for stage, (n1, n2) in WINDOWS.items():
        r = solve(dict(request, options=dict(n1_range=n1, n2_range=n2)), trace=stage=="expanded")
        if r["status"] not in ("NO_LAYOUT", "LAYOUT_REVIEW", "GEOMETRY_CANDIDATE"):
            raise ValueError((result["name"], r["message"]))
        if stage=="legacy" and any(r[k]!=int(old[v]) for k,v in (
                ("tried","评估数"),("feasible","允许微调可行数"),("integer_feasible","仅整节可行数"))):
            raise ValueError("Legacy candidate counts changed for "+result["name"])
        mapping = r.get("mapping", {})
        decision = r["level_c"]
        result[stage] = dict(phase=r["status"], evaluated=r["tried"], hits=r["feasible"],
                             integer_hits=r["integer_feasible"], mapping_status=r.get("mapping_status"),
                             audit_passed=mapping.get("apdl_geometry_passed"),
                             cad_parameter_witness=mapping.get("cad_parameter_witness"),
                             **decision)
        if stage == "expanded":
            result[stage]["audit_detail"] = mapping.get("audit_detail")
            if mapping and not mapping["apdl_geometry_passed"]:
                options = r["request"]["options"]
                ordered = sorted((c for c in r["trace"] if not c["errors"]), key=lambda c:rank(c,options))
                for candidate in ordered:
                    check = mapping_review(design_for(r["request"], candidate))
                    if check["apdl_geometry_passed"]:
                        result[stage]["first_mapped_alternative"] = dict(
                            mapping=check, **{k:candidate[k] for k in ("n1","n2","spec","arm_mm",
                                                                     "clearance_mm","radial_margin_mm")})
                        break
    a,b=WINDOWS["expanded"]
    extra=solve(dict(request,options=dict(n1_range=a,n2_range=b,**EXTRA)))
    if extra["status"] not in ("NO_LAYOUT","LAYOUT_REVIEW","GEOMETRY_CANDIDATE"):
        raise ValueError((result["name"],extra["message"]))
    result["sensitivity"]=dict(phase=extra["status"],evaluated=extra["tried"],hits=extra["feasible"],
                               integer_hits=extra["integer_feasible"],mapping_status=extra.get("mapping_status"),
                               audit_passed=extra.get("mapping",{}).get("apdl_geometry_passed"),
                               cad_parameter_witness=extra.get("mapping",{}).get("cad_parameter_witness"),
                               **extra["level_c"])
    return result


def counts(values):
    return dict(sorted(Counter(values).items()))


def totals(rows, stage):
    data = [r[stage] for r in rows]
    return dict(evaluated=sum(r["evaluated"] for r in data),
                layouts=sum(r["hits"] > 0 for r in data),
                integer_layouts=sum(r["integer_hits"] > 0 for r in data),
                geometry=counts(r["phase"] for r in data), level_c=counts(r["status"] for r in data),
                admission=counts(r["mapping_status"] or "NO_LAYOUT" for r in data),
                admitted_with_radius=counts(r["mapping_status"] for r in data if r["phase"] == "GEOMETRY_CANDIDATE"),
                nominal_geometry_audits_passed=sum(r["audit_passed"] is True for r in data),
                exact_parameter_witnesses=sum(bool(r["cad_parameter_witness"]) for r in data),
                reason_codes=counts(code for r in data for code in r["reason_codes"]))


def probes():
    nominal, failures = [], []
    for a, b in product(*(range(lo, hi+1) for lo, hi in WINDOWS["generator"])):
        code, _ = _geometry(a, b, (70., 70., 5., 5., 5.), 0., 0., "null")
        nominal.append([a, b, code or "PASS"])
    for b, h, arm in product((4, 5, 6), (70, 80, 85), range(-100, 101, 10)):
        code, detail = _geometry(4, b, (min(h, 80), h, 5., 5., 5.), 0., arm, "null")
        if code:
            failures.append(dict(n2=b, h=h, arm=arm, code=code, detail=detail))
    return dict(nominal=nominal, variant_count=189, failures=failures)


def replay(source, workers):
    paths = [source/name for name in SOURCES]
    with paths[0].open(encoding="utf-8-sig", newline="") as f:
        old = list(csv.DictReader(f))
    requests, stats = (json.loads(path.read_bytes()) for path in paths[1:])
    if (len(requests) != len(old) or len(old) != stats["total"] or len(old) != 212 or
            counts(r["二维状态"] for r in old) != stats["status"]):
        raise ValueError("Source count mismatch")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(classify, zip(old, requests)))
    groups = {k: [r for r in rows if r["old"] == k] for k in sorted(set(map(prior, old)))}
    flat = next(req["bridge"] for req in requests if req["bridge"]["name"]=="Flat-28")
    tests = {"Test-2A": flat,
             "Test-2B": dict(flat, name="Test-2B", rail_mode="free", rail_gauge_mm=None),
             "T6": dict(flat, name="T6", bottom_width_mm=16000, rated_load_kn=20)}
    n1,n2=WINDOWS["expanded"]
    checks = {name: dict(bridge=b, **solve(dict(bridge=b,options=dict(n1_range=n1,n2_range=n2)))["level_c"])
              for name,b in tests.items()}
    contract = Path(__file__).with_name("design_space_contract.json")
    return dict(convention_version=CONVENTION_VERSION, extreme_cases=checks,
        contract_sha256=hashlib.sha256(contract.read_bytes()).hexdigest(), source_sha256={
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths},
        old=stats, windows=WINDOWS, controls=dict(sections=["S0", "S1"],
        arm_radius_mm=SEARCH["default_arm_radius_mm"], step_mm=SEARCH["default_step_mm"],
        rail_margin_mm=SEARCH["rail_margin_mm"], native_checks=0, mapdl_solves=0,
        physical_infeasibility_proved=False, engineering_release=False),
        totals={s: totals(rows, s) for s in WINDOWS},
        sensitivity=dict(controls=EXTRA, totals=totals(rows,"sensitivity"),
                         new_hits=[r["name"] for r in rows if r["sensitivity"]["hits"] and not r["expanded"]["hits"]]),
        legacy_differences=[r["name"] for r in rows if r["legacy"]["phase"] != r["old_phase"]],
        transitions={k: dict(count=len(v), **totals(v, "expanded")) for k, v in groups.items()},
        probes=probes(), rows=rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--workers", type=int, default=4)
    args = cli.parse_args()
    report = replay(args.source, args.workers)
    file = DOCS/"wave2_2a_212_reclass.json"
    # One row per line keeps the complete per-section comparison diffable.
    body = json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2, ensure_ascii=False)
    rows = ",\n".join("    "+json.dumps(r, ensure_ascii=False, allow_nan=False) for r in report["rows"])
    file.write_text(body[:-2]+',\n  "rows": [\n'+rows+'\n  ]\n}\n', encoding="utf8")
    print(report["totals"], "legacy differences", report["legacy_differences"])
