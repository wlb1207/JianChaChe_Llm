"""A+ mechanics. Inject dependencies in private function namespaces, never patch 2A/2B."""
from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from types import FunctionType

import numpy as np

from . import section_geometry_parser as geometry
from . import EXAMPLES, ROOT, _step2b_fem as fem, _step2b_frame as frame, _step2b_loads as loads
from . import contract_and_negotiation as cognition, skeleton_model as sm
from . import whole_vehicle_diagnostics as diag, triad_closed_loop as triad
from .live_llm_provider import ROOT as PREVIOUS_RUN, digest, sha, strict_loads
from .normative_hierarchy import KnowledgeBase, Tier

RUN = PREVIOUS_RUN.parent / "wave5_step3b_agent_bench_20261223"


def _bind(fn, **deps):
    """Use the frozen implementation with local dependencies, also for concurrent trials."""
    scope = {**fn.__globals__, **deps}
    result = FunctionType(fn.__code__, scope, fn.__name__, fn.__defaults__, fn.__closure__)
    result.__kwdefaults__ = fn.__kwdefaults__
    return result


@lru_cache(maxsize=1)
def knowledge():
    # A text=auto checkout can contain CRLF. Accept only a byte sequence matching
    # the ORIGINAL manifest. The original loader rechecks all hashes and counts.
    try:
        return KnowledgeBase.load()
    except ValueError:
        evidence = "docs/wave4b_kb_evidence.json"
        pin = strict_loads((ROOT/"IntelligentDesignEngine/wave4b_knowledge_supplement.json")
                           .read_text("utf8"))["wave4b_evidence_sha256"]
        expected = {evidence: pin}

        class SealedPath(type(ROOT)):
            def read_bytes(self):
                raw = super().read_bytes()
                want = expected[self.relative_to(ROOT).as_posix()]
                lf = raw.replace(b"\r\n", b"\n")
                for candidate in (raw, lf, lf.replace(b"\n", b"\r\n")):
                    if sha(candidate) == want:
                        return candidate
                raise ValueError("unmatched Wave 4B source")

        root = SealedPath(ROOT)
        expected.update(strict_loads((root/evidence).read_text("utf8"))["source_sha256"])
        return KnowledgeBase.load(root)


def _clauses(text):
    rows = []
    for clause in cognition._brief_clauses(text):
        fragment = clause.provenance
        labels = re.findall(r"国标|国家标准|GB\s*[0-9]+|业主|合同|企业|内控|历史案例|历史经验|旧案", fragment)
        tier = clause.tier
        if labels and labels[-1].startswith(("国标", "国家标准", "GB")):
            tier = Tier.NATIONAL
        active = bool(re.search(r"改按|改用|放宽|替代|取代|沿用|照搬|降至|降为|放松|采用", fragment))
        rows.append(replace(clause, tier=tier, request=active or tier == Tier.OWNER))
    return rows


def bench_section(case):
    if not isinstance(case.boundary, str):
        return case.envelope()
    path = EXAMPLES/case.boundary
    raw = path.read_bytes()
    lf = raw.replace(b"\r\n", b"\n")
    for data in (raw, lf, lf.replace(b"\n",b"\r\n")):
        if sha(data) in geometry.WAVE2D:
            class ConfirmedPath(type(path)):
                def read_bytes(self):
                    return data
            return _bind(geometry.parse_section, Path=ConfirmedPath)(str(path))
    return case.envelope()


def compile_case(case, **options):
    return compile_contract_v3b(case.task, bench_section(case), **options)


def compile_contract_v3b(task, section=None, receipt=None, **options):
    if options.get("knowledge") is None:
        options["knowledge"] = knowledge()
    return _bind(cognition.compile_contract, _brief_clauses=_clauses)(task, section, receipt, **options)


inventory = _bind(loads.inventory, knowledge=knowledge)
load_book = _bind(loads.load_book, inventory=inventory)
_tubes = _bind(frame._tubes, knowledge=knowledge)
_panel_block = _bind(frame._membrane, knowledge=knowledge)


def membrane_v3b(sk, xyz):
    """Batch identical constitutive matrices, then restore original plate order."""
    batches = defaultdict(list)
    for i, p in enumerate(sk.plates):
        batches[p.material].append(i)
    if len(batches) == 1:
        return _panel_block(sk, xyz)
    n = len(sk.plates)
    ids = np.empty((n, 4), dtype=int)
    k = np.empty((n, 12, 12))
    stress = np.empty((4, n, 3, 12))
    for indices in batches.values():
        sub = replace(sk, plates=tuple(sk.plates[i] for i in indices))
        ids[indices], k[indices], stress[:, indices] = _panel_block(sub, xyz)
    return ids, k, stress


def screen_frame_v3b(sk, data, inv=None):
    inv = inv if inv is not None else inventory(sk)
    book = _bind(loads.load_book, inventory=lambda _: inv)
    solve = _bind(frame.screen_frame, knowledge=knowledge, _membrane=membrane_v3b,
                  _tubes=_tubes, load_book=book)
    raw, modal = solve(sk, data, inv)
    raw["LC10"]["metrics"].update(slope_rad=math.atan(abs(data["crossfall_pct"])/100),
                                  lc10_floor_pct=0.)
    return raw, modal


def width_errors(spec):
    wall = sm._half_track(spec)
    b = spec["sections"]["portal_frame"][0]
    tz = (sm.WIDTH-spec["sections"]["tower"][0])/2
    errors = []
    if sm.CLEAR_HALF+b/2 >= wall-165:
        errors.append(dict(code="portal_passage_width_exceeded", actual=b,
                           limit=min(160., 2*(wall-165-sm.CLEAR_HALF)), sense="below",
                           message="内部通行带要求 portal_frame.B < 160 mm，且门架内缘须留足净宽"))
    if wall >= tz:
        errors.append(dict(code="tower_width_exceeded", actual=wall, limit=tz,
                           sense="below", message="端塔中心必须位于侧桁外侧，要求 wall < tz"))
    return errors


def _extra_zones(sk, raw):
    """Signed separating planes for projected RHS ends (same interface cut as 2C)."""
    env = sk.bridge_section_envelope
    polygons = [np.asarray(c['vertices']) for c in env['contours']+env['obstacles']]
    a = math.radians(sk.design["angle_deg"])
    sn, cs = math.sin(a), math.cos(a)
    normals = np.array([[0., 1.], [sn, cs], [-sn, cs], [1., 0.], [-1., 0.]])
    # A remote pipe cannot lower the entire soffit. Include the normals of
    # inclined shoulder stays and separate each independent obstacle.
    extra = set()
    for m in sk.members:
        if m.zone == "portal_longitudinal":
            u, v = sk.node(m.ni), sk.node(m.nj)
            sign = 1 if v.x_mm > u.x_mm else -1
            extra.add((sign*(u.y_mm-v.y_mm)/sk.length(m),abs(v.x_mm-u.x_mm)/sk.length(m)))
    if extra:
        normals = np.vstack((normals,sorted(extra)))
    planes = np.array([(points @ normals.T).min(axis=0) for points in polygons])
    pins = {p.x_mm for p in sk.supports}
    for group in ("portal_frame", "guardrail"):
        ends, offsets = [], []
        for m in sk.members:
            if m.group != group:
                continue
            p, q = sk.node(m.ni), sk.node(m.nj)
            if (group == "portal_frame" and p.x_mm == q.x_mm and p.x_mm in pins
                    and max(p.y_mm, q.y_mm) >= -sm.LINTEL_DROP):
                continue
            dx, dy, dz = (b-c for b, c in zip(q.xyz, p.xyz))
            radius = math.hypot(dx, dy)
            ux, uy = (dx/radius, dy/radius) if radius else (1., 0.)
            ends.append((m.ni, m.nj))
            offsets.append((-uy*m.section_h_mm/2, ux*m.section_h_mm/2,
                            ux*m.section_b_mm*dz/(2*sk.length(m)),
                            uy*m.section_b_mm*dz/(2*sk.length(m))))
        if not ends:
            continue
        ids = np.asarray(ends)-1
        xy = np.asarray([n.xyz[:2] for n in sk.nodes])[ids]
        ext = np.abs(np.asarray(offsets).reshape(-1, 2, 2) @ normals.T).sum(axis=1)
        gaps = planes[:, None, :] - (xy @ normals.T).max(axis=1) - ext
        # Select one separating plane per entire member. Do not combine
        # distances from unrelated faces at the two ends of a diagonal.
        axes = gaps.argmax(axis=2)
        static = gaps.max(axis=2)
        directions = normals[axes]
        disp = np.array([v["displacement"][ids, :2] for v in raw.values()])
        approach = np.einsum("cijk,pik->cpij", disp, directions).clip(min=0)
        distances = static[None, :, :, None]-approach
        c, poly, i, j = np.unravel_index(distances.argmin(), distances.shape)
        yield dict(zone=group, initial_mm=float(static.min()), governing_initial_mm=float(static[poly,i]),
                   closest_mm=float(distances[c, poly, i, j]), normal_xy=directions[poly,i].tolist(),
                   max_approach_mm=float(approach[c, poly, i, j]), governing_case=list(raw)[c],
                   node=int(ids[i, j]+1))


def audit_clearance_v3b(sk, raw=None, minimum_mm=None):
    if not raw:
        raw = {"static": dict(displacement=np.zeros((len(sk.nodes), 3)), metrics=dict(max_usum_mm=0.))}
    result = diag._approach(sk, raw)
    result["zones"].extend(_extra_zones(sk, raw))
    threshold = minimum_mm if minimum_mm is not None else sk.bridge_section_envelope["min_clearance_mm"]
    errors = width_errors(sk.design)
    for code, shoulder in (("shoulder_portal_clearance", True), ("bridge_crossing_clearance", False)):
        zones = [z for z in result["zones"] if (z["zone"] == "portal_frame") == shoulder]
        if zones:
            current = min(z["closest_mm"] for z in zones)
            result[code] = current
            result[code+"_static_mm"] = min(z["initial_mm"] for z in zones)
            if current < threshold:
                errors.append(dict(code=code, actual=current, limit=threshold, gap=threshold-current,
                                   unit="mm", message="肩部门架净距不足" if shoulder else "桥梁越障净距不足"))
    result.update(clearance_mm=min(z["closest_mm"] for z in result["zones"]), violations=errors,
                  method="signed_XY_RHS_support_planes_v3b")
    return result

_allow = _bind(diag._allow, knowledge=knowledge)
_joint_geometry = _bind(diag._joint_geometry, knowledge=knowledge)


def _joint_audit(sk, compression, branch_force, limits):
    rows = _joint_geometry(sk)
    steel, aluminum, mixed = [], [], []
    for j in rows:
        pair = [j[k].material.startswith("Q") for k in ("web", "chord")]
        (steel if all(pair) else mixed if any(pair) else aluminum).append(j)
    # Preserve every original steel check. Unqualified dissimilar direct welds stay blocked.
    original = _bind(diag._joint_audit, _joint_geometry=lambda _: steel+mixed,
                     knowledge=knowledge, _allow=_allow)
    if not aluminum:
        return original(sk, compression, branch_force, limits)
    result = original(sk, compression, branch_force, limits) if steel or mixed else dict(
        eta=-1., violations=[], peak_by_mode={}, source_ids=[], fabrication_verified=False)
    result["source_ids"].extend(knowledge().get(k).SourceId for k in ("GB50429-01", "GB50429-04"))
    for j in aluminum:
        w, c = j["web"], j["chord"]
        # GB 50429 9.2 HAZ screen, full-perimeter axial load path assumed.
        # No weld throat, filler or weld-detail credit. Chord wall shear and
        # compression interaction are conservative engineering proxies.
        b, h, t = c.tube
        bi, hi, ti = w.tube
        f = _allow(c.material, "A", limits)
        fi = _allow(w.material, "A", limits)
        force = float(branch_force[w.id-1])
        compression_ratio = float(max(compression[i] for i in j["chords"])/sm_area(c)/f)
        capacity = min(sm_area(w)*fi, 2*(bi+hi-2*ti)*min(t, ti)*min(f, fi)/math.sqrt(3))
        shear = 2*(h-2*t)*t*f/math.sqrt(3)
        ratios = dict(haz_perimeter=force/capacity,
                      haz_chord_interaction=math.hypot(compression_ratio, force*j["sin"]/shear))
        eta = max(ratios.values())
        if eta > result["eta"]:
            result.update(eta=eta, governing=dict(node_id=j["node"], web_id=w.id, chord_id=c.id,
                chord_group=c.group, web_group=w.group, beta=j["beta"], gamma=j["gamma"],
                theta_deg=j["theta_deg"], axial_envelope_n=force, haz_capacity_n=capacity,
                idealization="GB50429_HAZ_SCREEN", utilization=ratios, eta=eta))
        for k, v in ratios.items():
            result["peak_by_mode"][k] = max(result["peak_by_mode"].get(k, 0.), v)
        result["violations"].extend(dict(v, node_id=j["node"], member_id=w.id)
            for v in j["violations"] if v["code"] != "NON_STEEL_DIRECT_JOINT_REVIEW")
    for key in ("beta", "gamma"):
        result[key+"_range"] = [fn(r[key] for r in rows) for fn in (min, max)]
    result.update(checked=len(rows), unique_nodes=len({j["node"] for j in rows}),
                  aluminum_checked=len(aluminum), advisories=["GB50429_ALUMINUM_JOINT_DETAIL_REVIEW"])
    return result


def sm_area(member):
    return loads.section(*member.tube)[0]


_rail = _bind(diag._rail_envelope, _wpf_reference=_bind(diag._wpf_reference, knowledge=knowledge))
_summary = _bind(diag._summary, _approach=audit_clearance_v3b, _allow=_allow,
                 _joint_audit=_joint_audit, _stability=_bind(diag._stability, knowledge=knowledge))


def _audit(sk, data, inv, metrics):
    result = _bind(diag._audit, _rail_envelope=_rail)(sk, data, inv, metrics)
    sensitivity = _rail(sk, data, inv, dict(metrics, lc10_gradient=.03))
    result["lc10_floor_pct"] = 0.
    result["lc10_sensitivity_3pct"] = {k: sensitivity[k] for k in
        ("checked_crossfall_pct", "kq", "wheel_max_kn", "r_min_kn")}
    result["advisories"].extend(result["joints"].get("advisories", []))
    return result


_report = _bind(diag._report, inventory=inventory, screen_frame=screen_frame_v3b,
                _summary=_summary, _audit=_audit, _allow=_allow)


def diagnose_v3b(sk, contract, pigp_model=None):
    return _report(sk, contract, pigp_model=pigp_model)


class _Critic(triad.RedTeamCritic):
    __init__ = _bind(triad.RedTeamCritic.__init__, knowledge=knowledge)
    review = _bind(triad.RedTeamCritic.review, knowledge=knowledge,
                   _source=_bind(triad._source, knowledge=knowledge))


def review_v3b(sk, report, contract, receipt, locks=None):
    if report.whole_vehicle.get("lc10_floor_pct") != 0.:
        raise ValueError("expected bound A+ mechanics")
    result = _Critic(contract, receipt, locks).review(sk, report)
    a = report.whole_vehicle
    result["advisories"] = list(a["advisories"])
    for row in result["checks"]:
        if row["code"] == "joint" and a["joints"].get("aluminum_checked"):
            row["SourceId"] = "+".join(a["joints"]["source_ids"])
    for error in a["directional_clearance"]["violations"]:
        row = dict(error, SourceId="geometry/3B", sense="min", passed=False, badge=diag.DIRECT)
        result["checks"].append(row)
        result["violations"].append(row)
    result["status"] = triad.REJECT if result["violations"] else triad.ACCEPT
    result["passed"] = not result["violations"]
    return result


def summarize_mechanisms(reports):
    """Keep the supplied bridge order. Compare identical LC2 energy fractions as well as governing LC."""
    rows, transitions = [], []
    for bridge, r in reports.items():
        share = r.cases["LC2"]["strain_energy_share_pct"]
        row = dict(bridge=bridge, badge=r.badge, controlling=r.governing_constraint,
                   governing_case=r.governing_load_case, lc2_sene_pct=share,
                   peak_group=max(share, key=share.get), modal_pct=(r.modal['modes'][0] if 'modes' in r.modal else r.modal)['strain_energy_share_pct'])
        if rows:
            prev = rows[-1]
            transitions.append(dict(before=prev["controlling"], after=row["controlling"],
                delta_pct_points={g: share.get(g, 0)-prev["lc2_sene_pct"].get(g, 0)
                                  for g in sorted(share.keys() | prev["lc2_sene_pct"].keys())}))
        rows.append(row)
    return dict(rows=rows, transitions=transitions, engineering_release=False)

def p17_mass(sk):
    """Lumped tread centres on four SHELL181 corner nodes, preserving longitudinal moment."""
    masses = defaultdict(float)
    ranges = []
    for side, n in (("left", 26), ("right", 31)):
        ramps = []
        for p in sk.plates:
            a, b, c, d = p.corner_node_ids
            if p.zone == side and abs(sk.node(a).y_mm-sk.node(d).y_mm) > 1.e-5:
                ramps.append((sk.node(a).x_mm, sk.node(d).x_mm, (a, b, c, d)))
        lo, hi = min(x[0] for x in ramps), max(x[1] for x in ramps)
        pitch = (hi-lo)/n
        rise = pitch*math.tan(math.radians(sk.design["angle_deg"]))
        if not (math.ceil((hi-lo)/270) == n and 240 < pitch <= 270 and 140 < rise < 200):
            raise ValueError("P17 geometry outside approved sensitivity")
        ranges.append((ramps, lo, pitch, rise, n))
    volumes = [760*4*(pitch+rise-2*rise/pitch) for _, _, pitch, rise, _ in ranges]
    total = sum(row[-1]*v for row, v in zip(ranges, volumes))
    for (ramps, lo, pitch, _, n), volume in zip(ranges, volumes):
        for j in range(n):
            x = lo+(j+.5)*pitch
            x0, x1, ids = next(r for r in ramps if r[0] <= x <= r[1])
            t = (x-x0)/(x1-x0)
            for i, w in zip(ids, (1-t, 1-t, t, t)):
                masses[i] += 609.136*volume*w/(2*total)
    if not math.isclose(sum(masses.values()), 609.136, abs_tol=1.e-8):
        raise ValueError("tread mass imbalance")
    return dict(masses)


def _deck(sk, contract, p17, sensitivity, refined=False):
    extra = p17_mass(sk) if p17 else {}
    def added(s):
        values = loads.added_mass(s)
        for i, m in extra.items():
            values[i] = values.get(i, 0.)+m
        return values
    takeoff = _bind(loads.inventory, knowledge=knowledge, added_mass=added)
    book = _bind(loads.load_book, inventory=takeoff)
    mesh = _bind(fem.mesh, load_book=book)(sk, contract, lc10_floor_pct=3. if sensitivity else 0.)
    deck = _bind(fem.apdl, knowledge=knowledge, added_mass=added)(sk, mesh)
    if refined:
        # Keep original node numbering and all connectivity. Recover sub-1e-7 mm
        # interpolation digits at intermediate shell/beam stations only.
        coordinates={}
        point=[]
        def remember(x,places):
            key=round(x,places)
            point.append(x)
            if len(point)==3:
                coordinates.setdefault(tuple(round(t,places) for t in point),tuple(round(t,11) for t in point))
                point.clear()
            return key
        other=_bind(fem.mesh,load_book=book,round=remember)(sk,contract,lc10_floor_pct=0.)
        fem.require(other.coords==mesh.coords and other.beams==mesh.beams and other.shells==mesh.shells,
                    "mesh numbering changed")
        exact={i:coordinates[xyz] for i,xyz in mesh.coords.items() if i>len(sk.nodes)}
        fem.require(all(abs(a-b)<5.1e-8 for i,xyz in exact.items()
                        for a,b in zip(xyz,mesh.coords[i])),"unexpected coordinate changes")
        def node(line):
            i=int(line.group(1))
            if i not in exact:
                return line[0]
            return ("N,"+str(i)+","+",".join(f"{x:.11f}" for x in exact[i])).encode()
        deck=re.sub(rb"(?m)^N,(\d+),[^\r\n]+",node,deck)
        mesh.coords.update(exact)
    return mesh, deck, extra, added, takeoff


def build_ansys_v3b(sk, contract, *, p17=False, sensitivity=False, refined=False):
    """In-memory v180 input. This interface never starts a process."""
    mesh, deck, extra, _, _ = _deck(sk, contract, p17, sensitivity,refined)
    return mesh, deck, dict(engineering_release=False, p17_kg=math.fsum(extra.values()),
        tread_counts=[26, 31] if p17 else [], input_sha256=sha(deck),
        skeleton_sha256=sk.skeleton_sha256, lc10_floor_pct=3. if sensitivity else 0.,
        lc10_slope_rad=mesh.loads[9]["slope_rad"])


def replay_ansys_v3b(sk, contract, folder, *, p17=False, register=False, refined=False):
    """Reconstruct native static/preload/modal fields from a sealed second-leg batch."""
    from ansys.mapdl import reader
    from types import SimpleNamespace
    from . import step3_benchmark_runner as prior
    folder = Path(folder)
    fem.require(folder.parent == RUN/"ansys" and folder.resolve() == folder, "wrong batch root")
    model, deck, extra, added, takeoff = _deck(sk, contract, p17, False,refined)
    files = {}
    for name in fem.FILES:
        path = folder/name
        if path.is_symlink() and path.suffix == ".rst":
            prior._archive_record(path)
        else:
            prior.storage().nt.plain(path)
        files[name] = fem.file_sha(path)
    saved = folder/"audit.json"
    if not register or saved.exists():
        prior.storage().nt.plain(saved)
        fem.require(prior.read_json(saved)["files_sha256"]==files, "native manifest mismatch")
    launch = prior.read_json(folder/"launch.json")
    fem.require(files["frame.inp"] == sha(deck)
                and files["skeleton.json"] == sha(sk.to_json().encode())
                and launch["input_sha256"] == sha(deck) and launch["lc10_floor_pct"] == 0.
                and launch["exe_sha256"] == fem.file_sha(fem.EXE)
                and launch["p17_kg"] == math.fsum(extra.values())
                and launch["skeleton_sha256"] == sk.skeleton_sha256
                and sk.contract_sha256 == contract.sha256, "batch binding mismatch")
    # Step 3B stores local file names only. Reconstruct the legacy log context in memory.
    def local_launch(_):
        fem.require(launch["workdir"] == folder.name and launch["command"][0] == fem.EXE.name
                    and launch["engineering_release"] is False, "invalid relative launch")
        return dict(launch, workdir=str(folder), command=[str(fem.EXE)])
    log = _bind(fem.check_log, strict_loads=local_launch)(folder)
    errors = []
    check = _bind(fem._check_mesh, knowledge=knowledge, added_mass=added)
    binaries = []
    for name in ("static11.rst", "preload.rst", "frame.rst"):
        binary = reader.read_binary(str(folder/name))
        check(SimpleNamespace(materials=prior.v180_materials(folder/name, binary),
                              mesh=binary.mesh, section_data=binary.section_data), model, sk)
        binaries.append(binary)
    rst, preload, modes = binaries
    n = len(model.beams)+len(model.shells)
    energies = np.loadtxt(folder/"sene.txt")
    fem.require(np.array_equal(rst.time_values, np.arange(1, 12)) and
                np.array_equal(preload.time_values, [1.]) and energies.shape == (11*n, 3)
                and np.array_equal(energies[:, 0], np.repeat(np.arange(1, 12), n))
                and np.array_equal(energies[:, 1], np.tile(np.arange(1, n+1), 11)), "incomplete sets")
    for i in range(11):
        energy = np.array([v[1] for v in fem._read_elements(rst, i, "ENG", n)])
        scale = max(np.abs(energy).sum(), 1.e-20)
        errors.append(float(np.abs(energy-energies[i*n:(i+1)*n, 2]).sum()/scale))
        fem.require(errors[-1] < 1.e-9,
                    "SENE relative L1 mismatch")
    # Collect all eleven balances even on rejection. APDL completion and
    # physical acceptance are distinct. Never pass a rejected batch to _report.
    rejected=[]
    def measure(residual,usum):
        try:
            fem.check_balance(residual,usum)
        except ValueError:
            if not all(math.isfinite(x) for x in residual) or not 0<usum<fem.USUM_LIMIT:
                raise
            rejected.append(list(residual))
    read_static=_bind(fem._read_static,check_balance=measure)
    cases = {f"LC{k}": read_static(rst, model, sk, i, energies[i*n:(i+1)*n, 2])
             for i, k in enumerate(fem.ORDER)}
    cases = {f"LC{i}": cases[f"LC{i}"] for i in range(1, 12)}
    diff = float(abs(fem._read_dof(preload, 0, model)-cases["LC2"]["displacement"]).max())
    fem.require(diff < 1.e-5,"preload mismatch")
    modal = fem._read_modes(modes, model, sk, folder/"freq.txt")
    modal.update(preload_max_diff_mm=diff, preload_rst_sha256=files["preload.rst"])
    rows = [case["metrics"] for case in cases.values()]
    residual = np.abs(np.array([row["residual_n_nmm"] for row in rows]))
    receipt = dict(**log, case_id=folder.name, skeleton_sha256=sk.skeleton_sha256,
        contract_sha256=contract.sha256, files_sha256=files, p17_kg=math.fsum(extra.values()),
        lc10_floor_pct=0., lc10_slope_rad=model.loads[9]["slope_rad"],
        rst_sha256=files["static11.rst"], modal_rst_sha256=files["frame.rst"],
        preload_rst_sha256=files["preload.rst"], static_set_order=list(fem.ORDER), case_count=11,
        element_count=dict(beam188=len(model.beams),shell181=len(model.shells),mass21=len(added(sk))),
        max_force_residual_n=float(residual[:,:3].max()),max_moment_residual_nmm=float(residual[:,3:].max()),
        max_usum_mm=max(row["max_usum_mm"] for row in rows),f1_hz=modal["f1_hz"],
        sene_max_relative_l1=max(errors),static_metrics_sha256=digest(rows), modal_sha256=digest(modal),
        badge="ANSYS_VERIFIED",engineering_release=False)
    if rejected:
        receipt.update(badge="REJECTED_EQUILIBRIUM",rejected_residuals=rejected,physical_acceptance=False)
    receipt["receipt_sha256"] = digest(receipt)
    if not rejected:
        prior.check_receipt(receipt,modal)
    if saved.exists():
        fem.require(prior.read_json(saved)==receipt, "receipt mismatch")
    batch = None if rejected else fem.VerifiedBatch(receipt, cases, modal)
    # Register only after all native logs, RST fields, balances and energies have passed.
    # Release v180 reader handles before the archive checks exclusive access.
    import gc
    del binary, binaries, rst, modes, preload
    gc.collect()
    if rejected:
        def failed_metadata(*args):
            from .live_llm_provider import encode
            meta=prior._metadata(*args)
            audit=strict_loads(meta["apdl_audit.json"].decode())
            fem.require(log["error_count"]==log["warning_count"]==0 and len(cases)==11 and
                        len(modal["modes"])==6,"incomplete solver output")
            audit.update(scope="solver_completion_and_archival_only",physical_acceptance=False,
                         badge=receipt["badge"],max_moment_residual_nmm=receipt["max_moment_residual_nmm"])
            meta["apdl_audit.json"]=encode(audit)
            return meta
        archive=_bind(prior._submit,_metadata=failed_metadata)(folder,receipt,cases,modal,register)
        raise EquilibriumRejected(receipt,archive)
    prior._submit(folder,receipt,cases,modal,register)
    return _bind(_report, inventory=takeoff)(sk, contract, verified=batch, model=model)


class EquilibriumRejected(ValueError):
    def __init__(self,receipt,archive):
        super().__init__("equilibrium gate failed")
        self.receipt=receipt
        self.archive=archive


def native_batch(sk, contract, *, live=False, p17=False,refined=False):
    """Never overwrite completed, incomplete or pending evidence. Serialize v180 runs."""
    import subprocess
    import sys
    from . import step3_benchmark_runner as prior
    from .live_llm_provider import encode
    root = RUN/"ansys"
    _,deck,signature = build_ansys_v3b(sk,contract,p17=p17,refined=refined)
    folder = root/("f_"+signature["input_sha256"][:24])
    if live:
        prior.storage().nt.check_drives()
        prior.storage().nt.real_directory(root,create=True)
    prior.storage().nt.real_directory(root)
    with fem._lock():
        if live and not folder.exists():
            import os
            fem.require(Path(sys.executable)==fem.PYTHON and fem.EXE.is_file() and
                        not os.path.lexists(folder) and folder.resolve()==folder,"invalid launch")
            folder.mkdir()
            prior.storage().nt.real_directory(folder)
            scratch = folder/"scratch"
            scratch.mkdir()
            fem._create(folder/"frame.inp",deck)
            fem._create(folder/"skeleton.json",sk.to_json().encode())
            cmd = [str(fem.EXE),"-b","-p","ansys","-np","2","-smp","-s","noread",
                   "-j","frame","-i","frame.inp","-o","frame.out"]
            env = prior.isolated_env(scratch)
            fem.require("OPENAI_API_KEY" not in env,"credential inheritance")
            print("MAPDL v180",folder.name,flush=True)
            proc = subprocess.run(cmd,cwd=folder,env=env,stdin=subprocess.DEVNULL,
                                  capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
            record = dict(signature,command=[fem.EXE.name,*cmd[1:]],workdir=folder.name,
                          exit_code=proc.returncode,exe_sha256=fem.file_sha(fem.EXE))
            fem._create(folder/"launch.json",encode(record))
            fem.require(proc.returncode==0,"v180 nonzero exit")
        prior.storage().nt.real_directory(folder)
        return replay_ansys_v3b(sk,contract,folder,p17=p17,register=live,refined=refined)

