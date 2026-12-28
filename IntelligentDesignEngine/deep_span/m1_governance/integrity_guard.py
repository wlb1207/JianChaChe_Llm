"""Separate contradictions in the graph from evidence for a different graph."""

import math
from collections import Counter, defaultdict

from .verdict_engine import VerdictState as V
from .verdict_engine import rated_capacity


def inertia(m):
    """Centroidal principal second moments, and projection on the original section axis."""
    h, b, t = m.section_H_B_t
    f = m.flange_mm or t
    if m.family in ("CHS", "CSOLID"):
        i = j = math.pi * (h**4 - (h - 2 * t) ** 4) / 64
        if m.family == "CSOLID":
            i = j = math.pi * h**4 / 64
    elif m.family == "I":
        i = (b * h**3 - (b - t) * (h - 2 * f) ** 3) / 12
        j = (2 * f * b**3 + (h - 2 * f) * t**3) / 12
    else:
        i, j = b * h**3 / 12, h * b**3 / 12
        if t:
            i -= (b - 2 * t) * (h - 2 * f) ** 3 / 12
            j -= (h - 2 * f) * (b - 2 * t) ** 3 / 12
    theta = math.radians(m.local_axis_angle_deg)
    return {
        "angle_deg": m.local_axis_angle_deg,
        "local_z": m.local_z,
        "section": m.section_H_B_t,
        "I1_mm4": i,
        "I2_mm4": j,
        "I_projected_mm4": i * math.cos(theta) ** 2 + j * math.sin(theta) ** 2,
    }


def topology(phys, ref):
    errors = []

    def flag(code, **details):
        errors.append(dict(code=code, **details))

    ids = {m.member_id: m for m in phys.members}
    if len(ids) != len(phys.members):
        flag("DUPLICATE_MEMBER_ID")
    nodes = set(range(1, len(phys.nodes) + 1))
    adj = defaultdict(set)
    edges = Counter()
    for m in phys.members:
        i, j = m.end_nodes
        if i not in nodes or j not in nodes or phys.nodes[i - 1] == phys.nodes[j - 1]:
            flag("INVALID_EDGE", member_id=m.member_id, panel=m.panel)
            continue
        edges[tuple(sorted((i, j)))] += 1
        adj[i].add(j)
        adj[j].add(i)
        if m.local_z:
            d = [b - a for a, b in zip(phys.nodes[i - 1], phys.nodes[j - 1])]
            if abs(sum(a * b for a, b in zip(d, m.local_z))) > 1e-5 * math.hypot(*d):
                flag("INVALID_ORIENTATION", member_id=m.member_id)
    for e, n in edges.items():
        if n > 1:
            flag("DUPLICATE_EDGE", end_nodes=e)
    for i, j in phys.rigid_links:
        if i not in nodes or j not in nodes or i == j:
            flag("INVALID_RIGID_LINK", edge=(i, j))
            continue
        adj[i].add(j)
        adj[j].add(i)
    if len({s.node_id for s in phys.supports}) != len(phys.supports):
        flag("DUPLICATE_SUPPORT")
    if len({s.station_mm for s in phys.supports}) < 2:
        flag("INSUFFICIENT_STATIONS")
    for s in phys.supports:
        if s.node_id not in nodes or not math.isclose(
            phys.nodes[s.node_id - 1][0], s.station_mm, abs_tol=1e-5
        ):
            flag("INVALID_SUPPORT", node=s.node_id)
    reached = set()
    stack = [phys.supports[0].node_id]
    while stack:
        i = stack.pop()
        if i not in reached:
            reached.add(i)
            stack.extend(adj[i] - reached)
    if reached != nodes:
        flag("DISCONNECTED_GRAPH", nodes=sorted(nodes - reached))
    if ref is not None:
        for old in ref.members:
            m = ids.get(old.member_id)
            details = {
                "member_id": old.member_id,
                "panel": old.panel,
                "group": old.group,
                "end_nodes": old.end_nodes,
            }
            if m is None:
                flag("MISSING_MEMBER", **details)
                continue
            if old.end_nodes != m.end_nodes:
                flag("REWIRED_MEMBER", **details, new_end_nodes=m.end_nodes)
            h, b, _ = old.section_H_B_t
            if (
                old.local_axis_angle_deg != m.local_axis_angle_deg
                or old.local_z != m.local_z
                or (h != b and m.section_H_B_t[:2] == (b, h))
            ):
                flag("ORIENTATION_TAMPERING", **details, old=inertia(old), new=inertia(m))
        for k in sorted(set(ids) - {m.member_id for m in ref.members}):
            flag("UNEXPECTED_MEMBER", member_id=k)
    return errors


def audit_design_and_receipt(
    req, phys, comp, receipt, reference_phys=None, *, artifact_digests=None, trusted_keys=None
):
    """artifact_digests must be independently read by the caller from trusted files.
    Residual maxima use Step 1 strict absolute thresholds, N and N mm.
    """
    findings = topology(phys, reference_phys)
    failed = bool(findings)
    if req.change_log and not req.verify_log(trusted_keys or {}):
        findings.append({"code": "UNTRUSTED_CHANGE_LOG"})
    expected = {
        "requirement_sha256": req.requirement_sha256,
        "physics_sha256": phys.physics_sha256,
        "computation_sha256": comp.computation_sha256,
    }
    if reference_phys is not None and reference_phys.physics_sha256 != expected["physics_sha256"]:
        findings.append(
            {
                "code": "PHYSICS_HASH_MISMATCH",
                "expected": reference_phys.physics_sha256,
                "actual": expected["physics_sha256"],
            }
        )
    if receipt is None:
        findings.append({"code": "MISSING_RECEIPT"})
    elif not receipt.valid_seal:
        findings.append({"code": "INVALID_RECEIPT_SEAL"})
    else:
        mismatch = {
            k: {"expected": h, "stale": getattr(receipt, k)}
            for k, h in expected.items()
            if getattr(receipt, k) != h
        }
        if mismatch:
            findings.append(
                {
                    "code": "STALE_RECEIPT_MISMATCH",
                    "receipt_id": receipt.receipt_id,
                    "receipt_sha256": receipt.receipt_sha256,
                    "mismatches": mismatch,
                }
            )
            if "physics_sha256" in mismatch and reference_phys is None:
                findings.append(dict(code="PHYSICS_HASH_MISMATCH", **mismatch["physics_sha256"]))
        elif artifact_digests is None or receipt.artifact_sha256 != artifact_digests:
            findings.append(
                {"code": "ARTIFACTS_UNVERIFIED" if artifact_digests is None else "ARTIFACT_MISMATCH"}
            )
        else:
            good = True
            if receipt.solver_exit_code != 0 or comp.fidelity == "L0_GEOMETRY":
                findings.append({"code": "NO_VALID_SOLVE"})
                good = False
            for key, limit in (("force_residual_n", 0.1), ("moment_residual_nmm", 50)):
                value = getattr(receipt, key)
                if value is None or not 0 <= value < limit:
                    findings.append(
                        {"code": "EQUILIBRIUM_UNVERIFIED", "field": key, "value": value, "limit": limit}
                    )
                    good = False
            missing = set(comp.mandatory_margins) - receipt.margins.keys()
            if missing:
                findings.append({"code": "MISSING_MARGINS", "items": sorted(missing)})
            if receipt.unverified_items:
                findings.append({"code": "UNVERIFIED_ITEMS", "items": receipt.unverified_items})
            if good:
                for key in comp.mandatory_margins:
                    if receipt.margins.get(key, 0) < 0:
                        failed = True
                        findings.append({"code": "NEGATIVE_MARGIN", "check": key})
                rated = receipt.rated_test_kn
                if not any(
                    hasattr(s, "get") and s.get("rated_test_kn") == rated
                    for s in comp.load_case_schema.values()
                ):
                    rated = None
                capacity = rated_capacity(req, rated)
                if capacity.state != V.PASS:
                    findings.append({"code": "RATED_CAPACITY", "state": capacity.state})
                    failed |= capacity.state == V.FAIL
    state = V.FAIL if failed else V.UNVERIFIED if findings else V.PASS
    return {
        "action": "BLOCKED" if findings else "ACCEPTED",
        "verdict": state,
        "findings": findings,
        "codes": sorted({f["code"] for f in findings}),
        "engineering_release": False,
    }
