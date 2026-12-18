"""Project-scoped evidence, not a cache of previous acceptance decisions.

A stored record identifies the calculation and its immutable inputs. Current geometry,
locks, objectives, budget and mass limits are checked again by the joint controller.
Neither local paths nor another project's records are exported in a model view.
"""
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
import math
import re
import tempfile
import uuid

ZONES = ("P11", "P16", "P18")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def signature(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             allow_nan=False, separators=(",", ":")).encode())


def numeric(x):
    return type(x) in (float, int) and math.isfinite(x)


def patch_issues(checks, required=ZONES, limit=None):
    issues = []
    for z in required:
        v = checks.get(z) if isinstance(checks, dict) else None
        if not isinstance(v, dict):
            issues.append("DATA_" + z)
            continue
        peak, cap = v.get("peak_mpa"), v.get("screen_limit_mpa")
        if (v.get("evidence_valid") is not True or not numeric(peak) or not numeric(cap)
                or min(peak, cap) <= 0 or (limit is not None and cap != limit)
                or v.get("pass") is not (peak <= cap)):
            issues.append("DATA_" + z)
        elif peak > cap:
            issues.append(z)
    return issues


def recheck(row, cap, mode, zones, limit=None):
    """One release check on each observation, including imported and previously failed rows."""
    from design_search import _recompute_record_feasibility
    _recompute_record_feasibility(row, cap, mode, zones)
    problems = patch_issues(row.get("local_checks"), zones, limit)
    if not numeric(row.get("mass_kg")) or row["mass_kg"] <= 0:
        problems.append("DATA_MASS")
    if row.get("geometry_pass") is not True:
        problems.append("GEOMETRY")
    if not row["mass_requirement_pass"]:
        problems.append("MASS")
    if row.get("mechanics_pass") is not True:
        problems.append("GLOBAL")
    row["review_issues"] = problems
    row["feasible"] = not problems
    return problems


def choose(rows, goal="repair", objective="mass"):
    approved = [r for r in rows if r["feasible"]]
    if goal == "lighten":
        baseline = next((r for r in rows if r.get("baseline")), None)
        if baseline is None:
            return None
        approved = [r for r in approved if r["mass_kg"] < baseline["mass_kg"] - 1e-6]
    def rank(r):
        first = 0
        if objective == "clearance":
            first = -r["geometry_review"]["min_clearance_mm"]
        elif objective == "edits":
            first = r["edit_count"]
        return (first, r["mass_kg"], r["candidate_id"])
    return min(approved, key=rank, default=None)


def proposal_conflict(action, allowed_ids):
    """Free text can veto an inconsistent TEST, but can never authorize another ID."""
    if not isinstance(action, dict) or action.get("action") != "TEST":
        return False
    basis = action.get("basis")
    if not isinstance(basis, str):
        return False
    refs = re.findall(r"(?:优先|决定|提交|改用|改为|选择|改选|试算|测试|选取|选用|选定|采用)"
                      r"[^，。；,;\n]{0,24}?\b([0-9a-fA-F]{8}|K\d+)\b", basis, re.ASCII)
    return any(x in allowed_ids and x != action.get("option") for x in refs)


def physical_params(bridge, n1, n2, spec):
    from project_loads import candidate_params, physical_spec
    inputs = physical_spec(bridge, n1, n2, dict(spec, export_figures=False))
    return candidate_params(n1, n2, inputs, bridge.rated_load_kn, True)


class ProjectEvidence:
    """Append-only index. Persist source references, never a model response or automatic approval."""
    def __init__(self, root, project, bridge):
        self.root = Path(root).resolve()
        if not isinstance(project, str) or not project.strip():
            raise ValueError("A project or isolated session identifier is required")
        scope = {k:float(v) if type(v) in (int,float) else v for k,v in asdict(bridge).items()
                 if k not in ("name","min_clearance_mm","max_reach_mm","inspection_targets")}
        self.bridge = bridge
        base = Path(__file__).resolve().parent
        from apdl_geometry_kernel import CONVENTION_VERSION
        version = [CONVENTION_VERSION] + [digest((base/f).read_bytes()) for f in
                   ("build_parametric_apdl.py", "joint_footprint.py", "section_materials.py",
                    "fixed_span.py", "outer_flat.py", "design_space_contract.py", "design_space_contract.json",
                    "apdl_geometry_kernel.py", "p16_roof_support.py", "wind_distribution.py",
                    "load_cases.py", "fea_post_audit.py", "project_loads.py", "design_memory.py")]
        self.folder = self.root/"desktop_shared"/"decision_memory_v3"/signature(project)/signature([scope,version])
        self.index = {}
        self.discarded = 0
        for f in sorted(self.folder.glob("*.json"), reverse=True):
            try:
                raw = f.read_bytes()
                if digest(raw) != f.stem.split("_")[-1]:
                    raise ValueError("Modified index")
                e = json.loads(raw)
                self.index.setdefault(e["identity"], e)
            except (OSError, ValueError, KeyError, TypeError):
                self.discarded += 1

    def identity(self, n1, n2, spec):
        p = asdict(physical_params(self.bridge,n1,n2,spec))
        if spec.get("topology_tag"):
            p["topology_tag"] = spec["topology_tag"]
        # 5 and 5.0 encode identical dimensions.
        def canonical(x):
            if isinstance(x, dict):
                return {k:canonical(v) for k,v in x.items()}
            if isinstance(x, (list, tuple)):
                return [canonical(v) for v in x]
            return float(x) if type(x) in (int,float) else x
        return signature(canonical(p))

    def file(self, name):
        p = (self.root/name).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError("Evidence outside the solver workspace")
        return p

    def _load(self, entry, n1, n2, spec):
        from llm_closed_loop_engine import summarize_apdl_audit
        from build_parametric_apdl import ApdlDesignParams, generate_apdl_macro
        from section_materials import resolve_profile
        params = physical_params(self.bridge,n1,n2,spec)
        paths = [self.file(f) for f in entry["files"]]
        audit, patch, macro, local_macro = paths
        bodies = [p.read_bytes() for p in paths]
        if [digest(b) for b in bodies] != entry["hashes"]:
            raise ValueError("Evidence changed")
        obj, loc = [json.loads(b) for b in bodies[:2]]
        if (obj.get("ok") is not True or obj["ansys_errors"] or loc["warnings"]
                or loc["mesh_mm"] != 37.5 or loc["macro_sha256"] != digest(bodies[3])
                or self.file(obj["meta"]["mac_path"]) != macro or patch.with_name("foot.mac") != local_macro):
            raise ValueError("Invalid or incomplete solver output")
        for source in (obj, loc):
            if asdict(ApdlDesignParams(**source["params"]).resolved()) != asdict(params):
                raise ValueError("Solver input mismatch")
        with tempfile.TemporaryDirectory() as folder:
            match = Path(folder)/"expected.mac"
            generate_apdl_macro(ApdlDesignParams(**obj["params"]), match)
            if match.read_bytes() != bodies[2]:
                raise ValueError("Global command stream mismatch")
        measured = summarize_apdl_audit(obj,str(audit),"project_verified_evidence",True)
        limit = resolve_profile(params.material_profile)["plate"]["allowableComboAMpa"] if params.material_profile else 239.9
        checks = loc["zones"]
        if set(checks)!=set(ZONES) or any(c.startswith("DATA_") for c in patch_issues(checks,ZONES,limit)):
            raise ValueError("Local evidence missing or inconsistent")
        for v in checks.values():
            if (not all(numeric(v.get(n)) for n in ("area_mm2","target_area_mm2","delta_reaction_n","top_mpa","bot_mpa"))
                    or v["peak_mpa"] != max(v["top_mpa"], v["bot_mpa"])
                    or min(v["top_mpa"], v["bot_mpa"], v["target_area_mm2"]) <= 0
                    or abs(v["area_mm2"]-v["target_area_mm2"]) >= .1
                    or abs(v["delta_reaction_n"]-3500) >= 1):
                raise ValueError("Invalid local load balance or stress")
        return dict(apdl_measured_webs=measured,mechanics_pass=measured["overall_pass"],
                    geometry_pass=True, mass_kg=obj["metrics"]["mass_tot_kg"], local_checks=checks,
                    evidence_id=entry["identity"],cad_status="AWAITING_CURRENT_ASSEMBLY_EVIDENCE")

    def remember(self, n1, n2, spec, record):
        import time
        audit = self.file(record["apdl_measured_webs"]["audit_path"])
        patch = self.file(record["local_checks"]["P16"]["report"])
        paths = [audit,patch,self.file(json.loads(audit.read_bytes())["meta"]["mac_path"]),patch.with_name("foot.mac")]
        key = self.identity(n1,n2,spec)
        e = dict(identity=key, files=[str(p.relative_to(self.root)) for p in paths],
                 hashes=[digest(p.read_bytes()) for p in paths])
        fresh = self._load(e,n1,n2,spec)
        if fresh["local_checks"] != record["local_checks"]:
            raise ValueError("Mismatched local checks")
        self.folder.mkdir(exist_ok=True,parents=True)
        if self.index.get(key) != e:
            blob = json.dumps(e,ensure_ascii=False,sort_keys=True).encode()
            path = self.folder/f"{time.time_ns()}_{uuid.uuid4().hex}_{digest(blob)}.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(blob)
            tmp.replace(path)
            self.index[key] = e
        record.update(fresh)

    def recall(self, n1, n2, spec, identity):
        if identity != self.identity(n1,n2,spec):
            return None
        if identity not in self.index:
            return None
        try:
            data = self._load(self.index[identity],n1,n2,spec)
            return dict(data,memory_reused=True,new_solver_runs=0,cache_reads=0)
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError, AttributeError):
            self.discarded += 1
            return None


def target_layers(issues):
    layers = []
    if any(t in issues for t in ("P16","P11","P18","PLATE")):
        layers.extend(["PLATFORM_THICKNESS" if "P16" in issues else "STAIR_THICKNESS", "PLATE_MATERIAL"])
    if any(t in issues for t in ("DEFLECTION","STRESS","GLOBAL","GEOMETRY")):
        layers.extend(["SECTION","LAYOUT"])
    if any(t in issues for t in ("MASS","LIGHTEN")):
        layers.extend(["SECTION","PLATE_MATERIAL","LAYOUT","PLATE_THICKNESS"])
    return list(dict.fromkeys(layers))


def annotate_view(view, rows, best, objective):
    """Guide a fresh model decision, never silently substitute the suggested option."""
    b = next((r for r in rows if r.get("baseline")),None)
    view["decision_state"] = dict(
        objective=objective, baseline_id=b["candidate_id"] if b else None,
        accept_id=best["candidate_id"] if best else None,
        excluded=[dict(id=r["candidate_id"],issues=r["issues"]) for r in view["history"] if not r["feasible"]],
        recalled=[r["candidate_id"] for r in rows if r.get("memory_reused")],
        repair_layers=target_layers(view["latest_targets"]))
    if not view["options"]:
        return
    from decision_v4 import strong_rule
    from decision_desktop import with_plate_estimates
    estimate=with_plate_estimates(view).get("thickness_sensitivity",{}).get("by_option",{})
    # Offer at most one representative for each change layer. Never drop other feasible options.
    c=view["current"]
    s0=c["current_spec_id"]; p0=view["plates"][c["active_plate_id"]]
    groups={}
    for oid,(a,b,s,p) in view["options"].items():
        card=view["plates"][p]
        layers=[]
        if (a,b)!=(c["n1"],c["n2"]):layers.append("LAYOUT")
        if s!=s0:layers.append("SECTION")
        if card["material"]!=p0["material"]:layers.append("PLATE_MATERIAL")
        if card["T_P16"]!=p0["T_P16"]:layers.append("PLATFORM_THICKNESS")
        if card["T_inc"]!=p0["T_inc"]:layers.append("STAIR_THICKNESS")
        if card["T_mid"]!=p0["T_mid"]:layers.append("PLATE_THICKNESS")
        key=layers[0] if len(layers)==1 else "COMBINED"
        groups.setdefault(key,{})[oid]=(a,b,s,p)
    tips=[]
    for layer,options in groups.items():
        # Force a comparison of options only. Previous feedback is kept, but this helper
        # does not issue an execution or override the model's explicit ACCEPT.
        preview=dict(view,options=options,history=[dict(r,feasible=False)for r in view["history"]])
        oid=strong_rule(preview).get("option")
        if oid:
            tips.append(dict(layer=layer,option=oid,approximate_local=estimate.get(oid,{})))
    view["decision_state"]["comparisons_only"]=tips


def check_memory_action(raw, view):
    if not isinstance(raw,dict):
        return None
    if proposal_conflict(raw,view["options"]):
        return "OPTION_BASIS_MISMATCH"
    if raw.get("action")=="ACCEPT" and raw.get("candidate_id")!=view["decision_state"]["accept_id"]:
        return "RECHECK_CURRENT_BEST_AND_EXCLUSIONS"
    if (raw.get("action")=="ASK" and view["decision_state"]["accept_id"] is not None
            and isinstance(raw.get("basis"),str) and re.search("登临|落点|翻板开度",raw["basis"])
            and not view["constraints"].get("landing_required")):
        return "LANDING_NOT_REQUESTED_KEEP_AS_ADVISORY"
    return None

